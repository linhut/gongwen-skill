# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
"""
修订追踪支持 —— Word 原生 <w:ins>/<w:del> 修订标记。

依据「公文技能提质方案」4.3 设计：
- RSID 管理器：为每次修订操作生成唯一 8 位十六进制 RSID
- 修订标记注入：将旧文本标记为 <w:del>，新文本标记为 <w:ins>
  使用户可在 Word「审阅」模式下逐条接受/拒绝修改。

用法：
  from engine.core.document.tracked_changes import RSIDManager, inject_tracked_change
  rsid = RSIDManager().rsid
  inject_tracked_change(para_node, "旧文本", "新文本", rsid, "公文审校")
"""
from __future__ import annotations
import copy
import io
import random
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import lxml.etree as etree

from engine.utils.logger import logger  # P0-1 修复：except 分支使用 logger 但未导入，异常时二次崩溃

# P2-10 修复：修订 ID 计数器/生成/重置统一从 tracked_common 导入，
# 消除与 tracked_annotator 的重复实现（w:id 全文档唯一语义本就该共享）
from engine.core.document.tracked_common import _next_rev_id, _reset_rev_counter  # noqa: F401
from engine.utils.zip_utils import atomic_write_zip

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
NSMAP = {'w': W}

# NS3 修复：RSID 集合上限，防止无界增长
_RSID_SET_MAX = 4096


def _reset_rsid_tracking() -> None:
    """NS3 修复：重置修订 ID 追踪（新文档会话开始时调用）。"""
    _reset_rev_counter()


class RSIDManager:
    """修订会话 ID 管理器（NEW-S20-2 修复：RSID 集合为实例属性，避免模块级全局竞态）。"""

    def __init__(self, seed: Optional[str] = None):
        self._used_rsids: set = set()
        self._rsid = seed or self._generate_rsid()

    def _generate_rsid(self) -> str:
        """生成 8 位十六进制 RSID（S2 修复：去重，避免冲突）。

        NEW-I2 修复：限制最大重试次数，防止 rsid 空间耗尽时无限循环。
        NEW-I20-2 修复：_RSID_SET_MAX 上限淘汰——集合超限时自动清空，防止无界增长。
        """
        # NEW-I20-2：集合超上限时自动淘汰（避免 _RSID_SET_MAX 形同虚设）
        if len(self._used_rsids) >= _RSID_SET_MAX:
            self._used_rsids.clear()
        max_attempts = 1000
        for _ in range(max_attempts):
            rsid = f"{random.randint(0, 0xFFFFFFFF):08X}"
            if rsid not in self._used_rsids:
                self._used_rsids.add(rsid)
                return rsid
        raise RuntimeError(f"RSID 生成失败：{max_attempts} 次尝试后仍未找到唯一 RSID（集合大小 {len(self._used_rsids)}）")

    @property
    def rsid(self) -> str:
        return self._rsid


def _make_run(text: str, rsid: str, is_deleted: bool = False,
              font_name: str = "", size_val: str = "") -> etree._Element:
    """创建一个 <w:r> run。"""
    r = etree.Element(f'{{{W}}}r')
    r.set(f'{{{W}}}rsidR', rsid)
    rPr = etree.SubElement(r, f'{{{W}}}rPr')
    if font_name:
        rFonts = etree.SubElement(rPr, f'{{{W}}}rFonts')
        rFonts.set(f'{{{W}}}eastAsia', font_name)
    if size_val:
        sz = etree.SubElement(rPr, f'{{{W}}}sz')
        sz.set(f'{{{W}}}val', size_val)
    t = etree.SubElement(r, f'{{{W}}}t')
    if is_deleted:
        t.tag = f'{{{W}}}delText'
        t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')  # S3: 保留空格
    t.text = text
    return r


def _font_from_rpr(rPr) -> str:
    """从 rPr 提取 eastAsia 字体名（B4 修复：保留原 run 字体）。"""
    if rPr is None:
        return ""
    rFonts = rPr.find(f'{{{W}}}rFonts')
    if rFonts is not None:
        return rFonts.get(f'{{{W}}}eastAsia') or rFonts.get(f'{{{W}}}ascii') or ""
    return ""


def _build_diff_ops(original_text: str, optimized_text: str, threshold: float = 0.5) -> list:
    """构建修订操作列表（模块2.1，P0：整段重写路径）。

    若两段文本相似度低于阈值，直接走整段替换路径（原文整体删除 + 修改文整体插入），
    避免字符级 diff 产生碎片化标记（B3）。

    Args:
        original_text: 原文
        optimized_text: 修改文
        threshold: 相似度阈值（默认 0.5）

    Returns:
        ops 列表：[("keep", text), ("delete", text), ("insert", text), ("replace_all", orig, opt)]
    """
    from difflib import SequenceMatcher

    ratio = SequenceMatcher(None, original_text, optimized_text).ratio()
    if ratio < threshold:
        # 整段替换：原文整体删除 + 修改文整体插入（无碎片化）
        return [("replace_all", original_text, optimized_text)]

    # 字符级 diff：仅标记实际变化的部分
    ops = []
    matcher = SequenceMatcher(None, original_text, optimized_text)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            ops.append(("keep", original_text[i1:i2]))
        elif tag == "replace":
            ops.append(("delete", original_text[i1:i2]))
            ops.append(("insert", optimized_text[j1:j2]))
        elif tag == "delete":
            ops.append(("delete", original_text[i1:i2]))
        elif tag == "insert":
            ops.append(("insert", optimized_text[j1:j2]))
    return ops


def _simple_paragraph_runs(para_node) -> list[etree._Element]:
    """校验可安全重建的段落，仅允许 pPr、简单文本 run 和书签。"""
    ppr_tag = f'{{{W}}}pPr'
    run_tag = f'{{{W}}}r'
    allowed = {ppr_tag, run_tag, f'{{{W}}}bookmarkStart', f'{{{W}}}bookmarkEnd'}
    pprs = [child for child in para_node if child.tag == ppr_tag]
    if len(pprs) > 1 or (pprs and para_node[0].tag != ppr_tag):
        raise ValueError("段落 pPr 缺失首位约束，拒绝自动重建")

    runs = []
    for child in para_node:
        if child.tag not in allowed:
            raise ValueError(f"段落含复杂结构 w:{etree.QName(child).localname}，拒绝自动重建")
        if child.tag != run_tag:
            continue
        for node in child:
            if node.tag not in (f'{{{W}}}rPr', f'{{{W}}}t'):
                raise ValueError(f"run 含复杂结构 w:{etree.QName(node).localname}，拒绝自动重建")
        runs.append(child)

    for node in para_node.iter():
        if etree.QName(node).localname in ('pPrChange', 'rPrChange'):
            raise ValueError("段落含属性修订，拒绝自动重建")
    return runs


def _runs_text(runs: list[etree._Element]) -> str:
    return ''.join(t.text or '' for r in runs for t in r.findall(f'{{{W}}}t'))


def inject_tracked_change(para_node, old_text: str, new_text: str,
                          rsid: str, author: str = "公文审校") -> bool:
    """在精确匹配的简单段落中注入修订；复杂结构或不匹配时明确拒绝。"""
    if para_node is None:
        return False
    runs = _simple_paragraph_runs(para_node)
    if not runs:
        raise ValueError("目标段落没有可安全重建的文本 run")
    if _runs_text(runs) != old_text:
        raise ValueError("original_text 与目标段落实际文本不精确匹配")

    ops = _build_diff_ops(old_text, new_text)
    if not ops:
        return False
    now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    source_rPr = next((r.find(f'{{{W}}}rPr') for r in runs
                       if r.find(f'{{{W}}}rPr') is not None), None)

    def _cloned_run(text: str, is_deleted: bool = False) -> etree._Element:
        r = etree.Element(f'{{{W}}}r')
        r.set(f'{{{W}}}rsidR', rsid)
        if source_rPr is not None:
            r.append(copy.deepcopy(source_rPr))
        t = etree.SubElement(r, f'{{{W}}}delText' if is_deleted else f'{{{W}}}t')
        t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
        t.text = text
        return r

    def _revision_element(tag: str, text: str, is_deleted: bool = False) -> etree._Element:
        element = etree.Element(f'{{{W}}}{tag}')
        element.set(f'{{{W}}}id', _next_rev_id())
        element.set(f'{{{W}}}author', author)
        element.set(f'{{{W}}}date', now)
        element.append(_cloned_run(text, is_deleted=is_deleted))
        return element

    new_nodes = []
    for op_tuple in ops:
        op = op_tuple[0]
        if op == "replace_all":
            if op_tuple[1]:
                new_nodes.append(_revision_element('del', op_tuple[1], is_deleted=True))
            if op_tuple[2]:
                new_nodes.append(_revision_element('ins', op_tuple[2]))
        elif op == "keep":
            new_nodes.append(_cloned_run(op_tuple[1]))
        elif op == "delete":
            new_nodes.append(_revision_element('del', op_tuple[1], is_deleted=True))
        elif op == "insert":
            new_nodes.append(_revision_element('ins', op_tuple[1]))

    # pPr 与书签不移动；所有新内容插回原第一个 run 的位置。
    insert_at = next(i for i, child in enumerate(para_node) if child.tag == f'{{{W}}}r')
    for r in runs:
        para_node.remove(r)
    for node in new_nodes:
        para_node.insert(insert_at, node)
        insert_at += 1
    return True


def inject_tracked_changes(docx_path: str | Path | io.BytesIO,
                           output_path: str | Path | io.BytesIO | None,
                           changes: list[dict], author: str = "公文审校") -> Path | io.BytesIO:
    """
    对文档注入一批修订标记（每个 change 对应一个段落）。

    NEW-I3 修复：入口处重置 RSID/修订 ID 追踪，避免多次调用间集合膨胀。
    安全边界：仅支持文件路径；BytesIO 输入或输出会明确抛出 TypeError。

    Args:
        docx_path: 输入 .docx 路径
        output_path: 输出 .docx 路径（None 默认 *_修订版.docx）
        changes: [{para_index, original_text, optimized_text}]
        author: 修订作者

    Returns:
        输出路径
    """
    if isinstance(docx_path, io.BytesIO) or isinstance(output_path, io.BytesIO):
        raise TypeError("inject_tracked_changes 暂不支持 BytesIO，请使用文件路径")
    _reset_rsid_tracking()  # NEW-I3：每次新文档会话重置追踪

    src = Path(docx_path)
    out = Path(output_path) if output_path else src.with_stem(src.stem + "_修订版")

    with zipfile.ZipFile(src, 'r') as z:
        entries = {name: z.read(name) for name in z.namelist()}

    root = etree.fromstring(entries['word/document.xml'])
    body = root.find(f'{{{W}}}body')

    para_nodes = []
    for child in body:
        tag = etree.QName(child.tag).localname if child.tag else ''
        if tag == 'p':
            para_nodes.append(child)

    # 全量预检通过前不修改任何段落；任一失败均不得产出文档。
    validated = []
    for position, c in enumerate(changes, 1):
        if not isinstance(c, dict):
            raise TypeError(f"第 {position} 条修订必须是字典")
        pi = c.get('para_index')
        if type(pi) is not int or not 0 <= pi < len(para_nodes):
            raise ValueError(f"第 {position} 条修订的 paragraph_index 无效：{pi!r}")
        orig = c.get('original_text')
        opt = c.get('optimized_text')
        if not isinstance(orig, str) or not isinstance(opt, str):
            raise ValueError(f"第 {position} 条修订必须提供字符串 original_text/optimized_text")
        para = para_nodes[pi]
        runs = _simple_paragraph_runs(para)
        if not runs:
            raise ValueError(f"第 {position} 条修订的目标段落没有可安全重建的文本 run")
        actual = _runs_text(runs)
        if actual != orig:
            raise ValueError(
                f"第 {position} 条修订 original_text 与段落 {pi} 不精确匹配："
                f"期望 {orig!r}，实际 {actual!r}"
            )
        validated.append((para, orig, opt))

    rsid_mgr = RSIDManager()
    for para, orig, opt in validated:
        if not inject_tracked_change(para, orig, opt, rsid_mgr.rsid, author):
            raise RuntimeError("修订注入失败，已中止且未写出输出")

    entries['word/document.xml'] = etree.tostring(
        root, xml_declaration=True, encoding='UTF-8', standalone=True)

    # 模块2.3（G4 修复）：settings.xml 注入 w:rsids 段（修订会话标识）
    settings_key = 'word/settings.xml'
    if settings_key in entries:
        try:
            sroot = etree.fromstring(entries[settings_key])
            if sroot.find(f'{{{W}}}rsids') is None:
                rsids = etree.SubElement(sroot, f'{{{W}}}rsids')
                rsidRoot = etree.SubElement(rsids, f'{{{W}}}rsidRoot')
                rsidRoot.set(f'{{{W}}}val', rsid_mgr.rsid)
            entries[settings_key] = etree.tostring(
                sroot, xml_declaration=True, encoding='UTF-8', standalone=True)
        except Exception as e:
            logger.debug(f"settings.xml rsids 注入跳过: {e}")

    atomic_write_zip(out, entries)
    return out

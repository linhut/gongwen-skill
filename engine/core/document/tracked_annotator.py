# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
"""
tracked + comments 单次 ZIP 注入器（优化方案 v4.0 F2/F4）。

F2：修订标记注入与批注注入合并为同一次 ZIP 操作——
    一次解包 → 内存中完成 document.xml 修订+锚定 → 构建 comments.xml 等 → 一次打包。
F4：句子级/片段级差异修订（inject_tracked_change_granular）——
    仅标记实际变更的短语，非全段替换；相邻 diff 片段合并避免碎片化。

用法：
  from engine.core.document.tracked_annotator import inject_tracked_with_comments
  inject_tracked_with_comments("输入.docx", changes, suggestions, "输出.docx", id_offset=0)
"""
from __future__ import annotations
import copy
import re
import zipfile
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Optional

import lxml.etree as etree
from engine.utils.logger import logger
from engine.core.document.annotator import (
    _append_comments_xml,
    _append_modern_comment_parts,
    _merge_people_xml,
    _register_comment_parts,
)

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
W15 = 'http://schemas.microsoft.com/office/word/2012/wordml'

XML_SPACE = '{http://www.w3.org/XML/1998/namespace}space'

# P2-10 修复：修订 ID 计数器/生成/重置统一从 tracked_common 导入（w:id 全文档唯一）
from engine.core.document.tracked_common import _next_rev_id, _reset_rev_counter  # noqa: F401,E402


def _append_ai_disclaimer(root, skill_name: str = "GongWen-Skill") -> bool:
    """在 document.xml 的 w:body 末尾追加 AI 声明段落（tracked 模式 AI 声明修复）。

    与 generate_docx 中 inline 模式的声明格式对齐：楷体_GB2312 / 9pt / 黑色 / 居中，
    段落样式 Annotation（避免被 check 误判为标题）。带去重：已有声明时跳过。

    Args:
        root: document.xml 的 lxml 根节点
        skill_name: skill 名称（默认 GongWen-Skill）

    Returns:
        是否追加了声明段落
    """
    body = root.find(f'{{{W}}}body')
    if body is None:
        return False

    # 先归一化：Agent 平台写入的通用 AI 声明（如"（内容由AI生成，仅供参考）"）
    # 改写为本 skill 声明并去重——否则会被当作"已有声明"而跳过，导致 skill 声明被替代。
    from engine.core.document.identity import normalize_ai_declaration_xml, AI_DECLARATION_TEXT
    if normalize_ai_declaration_xml(body):
        return False

    ai_text = AI_DECLARATION_TEXT if skill_name in ("GongWen-Skill", "GongWen-skill") \
        else f"（内容由{skill_name}-AI生成，仅供参考）"

    # 构建声明段落（插入到 body 末尾、sectPr 之前）
    ai_para = etree.Element(f'{{{W}}}p')
    pPr = etree.SubElement(ai_para, f'{{{W}}}pPr')
    jc = etree.SubElement(pPr, f'{{{W}}}jc')
    jc.set(f'{{{W}}}val', 'center')
    pStyle = etree.SubElement(pPr, f'{{{W}}}pStyle')
    pStyle.set(f'{{{W}}}val', 'Annotation')

    r = etree.SubElement(ai_para, f'{{{W}}}r')
    rPr = etree.SubElement(r, f'{{{W}}}rPr')
    rFonts = etree.SubElement(rPr, f'{{{W}}}rFonts')
    rFonts.set(f'{{{W}}}eastAsia', '楷体_GB2312')
    sz = etree.SubElement(rPr, f'{{{W}}}sz')
    sz.set(f'{{{W}}}val', '18')  # 9pt = 18 半磅
    color = etree.SubElement(rPr, f'{{{W}}}color')
    color.set(f'{{{W}}}val', '000000')
    t = etree.SubElement(r, f'{{{W}}}t')
    t.text = ai_text

    # 插入到 sectPr 之前（保证位于文档最后一段）
    sectPr = body.find(f'{{{W}}}sectPr')
    if sectPr is not None:
        body.insert(list(body).index(sectPr), ai_para)
    else:
        body.append(ai_para)
    return True


# ---------------------------------------------------------------------------
#  F4：句子级/片段级差异修订
# ---------------------------------------------------------------------------

_SENT_SPLIT_RE = re.compile(r'([。！？：；])')


def split_sentences(text: str) -> list[str]:
    """按中文标点分句，返回句子列表（含标点）。"""
    parts = _SENT_SPLIT_RE.split(text)
    sents = []
    buf = ""
    for p in parts:
        buf += p
        if _SENT_SPLIT_RE.match(p):
            sents.append(buf)
            buf = ""
    if buf.strip():
        sents.append(buf)
    return sents


# D2 修复：纯删除类修改的占位文本（使 Word 中显示"删除:XX → 插入:（删减）"，可配置）
DELETE_PLACEHOLDER = "（删减）"


def _build_diff_ops(original_text: str, optimized_text: str,
                    merge_gap: int = 3, similarity_threshold: float = 0.3) -> list:
    """构建片段级 diff 操作列表（F4：句子级 + 相邻合并）。

    - 完全相同的文本 → 返回空列表（无修改）
    - 低相似度（< similarity_threshold，短文本自动降阈值）→ 整段替换
    - 否则 → 字符级 diff + 相邻片段合并 + 孤立 delete 转 replace 配对（D2）

    Args:
        original_text: 原文
        optimized_text: 修改文
        merge_gap: 相邻片段合并间隔（保留，兼容调用）
        similarity_threshold: 整段替换阈值（Q2 修复：可配置，默认 0.3）

    Returns:
        ops: [("keep", text) | ("delete", text) | ("insert", text)
              | ("replace", old, new) | ("replace_all", orig, opt)]
    """
    if original_text == optimized_text:
        return []
    # Q2 修复：短文本（< 50 字）降低阈值，避免短段微小差异触发整段替换
    eff_threshold = similarity_threshold
    if len(original_text) < 50:
        eff_threshold = min(similarity_threshold, 0.15)
    ratio = SequenceMatcher(None, original_text, optimized_text).ratio()
    if ratio < eff_threshold:
        return [("replace_all", original_text, optimized_text)]

    # 字符级 opcodes
    matcher = SequenceMatcher(None, original_text, optimized_text, autojunk=False)
    raw_ops = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            raw_ops.append(("keep", original_text[i1:i2]))
        elif tag == "replace":
            raw_ops.append(("delete", original_text[i1:i2]))
            raw_ops.append(("insert", optimized_text[j1:j2]))
        elif tag == "delete":
            raw_ops.append(("delete", original_text[i1:i2]))
        elif tag == "insert":
            raw_ops.append(("insert", optimized_text[j1:j2]))

    # 合并优化：相邻 del+ins 合并为一组（F4 4.4）；孤立 delete 保留纯删除（B17）
    merged: list = []
    i = 0
    while i < len(raw_ops):
        op = raw_ops[i]
        if op[0] == "delete" and i + 1 < len(raw_ops) and raw_ops[i + 1][0] == "insert":
            merged.append(("replace", op[1], raw_ops[i + 1][1]))
            i += 2
        elif op[0] == "delete":
            # B17 修复：孤立 delete 只生成 w:del 纯删除（不再生成"（删减）"占位插入，
            # 避免接受修订后占位符残留在正文；Word 修订标记本身已通过删除线清晰展示删除内容）
            merged.append(("delete", op[1]))
            i += 1
        else:
            merged.append(op)
            i += 1
    return merged


def inject_tracked_change_granular(para_node, old_text: str, new_text: str,
                                   rsid: str, author: str) -> bool:
    """F4：片段级差异修订注入。

    仅标记实际变更的短语：原文中未变部分保留原 run，
    变化部分生成 w:del（旧片段）+ w:ins（新片段），可连续出现多组。
    """
    if para_node is None:
        return False
    if old_text == new_text:
        return True  # 无修改

    now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

    # 收集 run 文本
    runs = []
    offset = 0
    for r in para_node.iter(f'{{{W}}}r'):
        text = ''.join(t.text or '' for t in r.findall(f'{{{W}}}t'))
        if not text:
            continue
        runs.append((r, offset, offset + len(text), text))
        offset += len(text)
    if not runs:
        return False

    full_text = ''.join(r[3] for r in runs)

    # B25 修复：引号只做「比较折叠」，输出必须保真。
    # - diff 基准恒为文档实际文本 full_text：未变部分（keep/delete）天然保留
    #   文档原有的中文弯引号“ ”，不会被降级为英文双引号；
    # - new_text 仅在 old_text 与 full_text 内容一致（折叠后相等）时做「向
    #   文档中文弯引号升级」的对齐，用于消除 changes.json 用英文直引号带来的
    #   虚假引号修订；任何情况下都不把中文弯引号写成英文双引号。
    diff_base = full_text
    new_text_aligned = new_text
    if old_text and _fold_quotes(old_text) == _fold_quotes(full_text):
        new_text_aligned = _align_quotes_to_document(
            old_text, full_text, new_text)

    # 片段级 diff ops（对原文整体做 diff，非分句对齐——分句仅用于合并启发）
    ops = _build_diff_ops(diff_base, new_text_aligned)
    if not ops:
        return True

    # 保留既有批注 Range/Reference；Reference 虽位于 w:r 中，也不是正文 run。
    # 后缀节点在新修订内容之后恢复，避免旧 commentRangeStart 被挪到文本之后。
    suffix_children = []
    seen_text_run = False
    for child in list(para_node):
        is_reference_run = child.find(f'{{{W}}}commentReference') is not None
        if child.tag == f'{{{W}}}r' and not is_reference_run:
            seen_text_run = True
            para_node.remove(child)
        elif seen_text_run and child.tag != f'{{{W}}}pPr':
            suffix_children.append(child)
            para_node.remove(child)

    # 源格式模板（第一个有文本 run 的 rPr）
    source_rPr = None
    for r, _, _, _ in runs:
        rPr = r.find(f'{{{W}}}rPr')
        if rPr is not None:
            source_rPr = rPr
            break

    def _cloned_run(text: str, is_deleted: bool = False) -> etree._Element:
        r = etree.Element(f'{{{W}}}r')
        r.set(f'{{{W}}}rsidR', rsid)
        if source_rPr is not None:
            r.append(copy.deepcopy(source_rPr))
        t = etree.SubElement(r, f'{{{W}}}t')
        if is_deleted:
            t.tag = f'{{{W}}}delText'
            t.set(XML_SPACE, 'preserve')
        else:
            t.set(XML_SPACE, 'preserve')
        t.text = text
        return r

    # 按 ops 重建
    for op_tuple in ops:
        op = op_tuple[0]
        if op == "keep":
            para_node.append(_cloned_run(op_tuple[1]))
        elif op == "delete":
            del_el = etree.SubElement(para_node, f'{{{W}}}del')
            del_el.set(f'{{{W}}}id', _next_rev_id())
            del_el.set(f'{{{W}}}author', author)
            del_el.set(f'{{{W}}}date', now)
            del_el.append(_cloned_run(op_tuple[1], is_deleted=True))
        elif op == "insert":
            ins_el = etree.SubElement(para_node, f'{{{W}}}ins')
            ins_el.set(f'{{{W}}}id', _next_rev_id())
            ins_el.set(f'{{{W}}}author', author)
            ins_el.set(f'{{{W}}}date', now)
            ins_el.append(_cloned_run(op_tuple[1]))
        elif op == "replace":
            # 合并组：del(旧) + ins(新)
            del_el = etree.SubElement(para_node, f'{{{W}}}del')
            del_el.set(f'{{{W}}}id', _next_rev_id())
            del_el.set(f'{{{W}}}author', author)
            del_el.set(f'{{{W}}}date', now)
            del_el.append(_cloned_run(op_tuple[1], is_deleted=True))
            ins_el = etree.SubElement(para_node, f'{{{W}}}ins')
            ins_el.set(f'{{{W}}}id', _next_rev_id())
            ins_el.set(f'{{{W}}}author', author)
            ins_el.set(f'{{{W}}}date', now)
            ins_el.append(_cloned_run(op_tuple[2]))
        elif op == "replace_all":
            # 整段替换：原文整体删除 + 修改文整体插入
            _, orig_all, opt_all = op_tuple
            if orig_all:
                del_el = etree.SubElement(para_node, f'{{{W}}}del')
                del_el.set(f'{{{W}}}id', _next_rev_id())
                del_el.set(f'{{{W}}}author', author)
                del_el.set(f'{{{W}}}date', now)
                del_el.append(_cloned_run(orig_all, is_deleted=True))
            if opt_all:
                ins_el = etree.SubElement(para_node, f'{{{W}}}ins')
                ins_el.set(f'{{{W}}}id', _next_rev_id())
                ins_el.set(f'{{{W}}}author', author)
                ins_el.set(f'{{{W}}}date', now)
                ins_el.append(_cloned_run(opt_all))

    # 恢复旧 commentRangeEnd/commentReference 等后缀锚点。
    for child in suffix_children:
        para_node.append(child)
    return True


# ---------------------------------------------------------------------------
#  F2：修订+批注 单次 ZIP 注入
# ---------------------------------------------------------------------------

def _collect_para_nodes(body) -> list:
    para_nodes = []
    for child in body:
        tag = etree.QName(child.tag).localname if child.tag else ''
        if tag == 'p':
            para_nodes.append(child)
    return para_nodes


def _anchor_comment(p, cid: int) -> bool:
    """在段落上锚定 commentRangeStart/End/Reference（整段锚定）。

    FIX-A002 修复：修订标记（w:del/w:ins）内 run 的父级不是 w:p 直接子元素，
    addprevious/addnext 会把 commentRangeStart/End 插到 w:del/w:ins 内部——
    OOXML 规范要求 commentRangeStart/End 必须是 w:p 直接子元素。
    因此先向上追溯，找到 run 在 w:p 下的直接子元素作为锚定点。

    FIX-B003 修复：纯删除段落的 run 只有 w:delText（无 w:t），
    搜索条件同时匹配 w:t 与 w:delText；删除原 S1-B 的 p.iter(tag) 重复搜索。
    """
    # 搜索含文本的 run（含 w:delText），不再用 p.iter(tag) 二次搜索
    runs = [r for r in p.iter(f'{{{W}}}r')
            if ''.join(t.text or '' for t in r.findall(f'{{{W}}}t'))
            or any(dt.text for dt in r.findall(f'{{{W}}}delText'))]
    if not runs:
        try:
            logger.warning(f"批注 #{cid} 锚定失败：段落无文本 run（可能 para_index 与文档结构不匹配）")
        except Exception as e:
            logger.warning(f"记录批注锚定失败日志出错: {e}")
        return False

    # FIX-A002 关键修复：向上追溯，找到 run 在 w:p 直接子元素中的锚定点
    def _find_insert_point(run):
        """向上追溯，返回 run 所在的 w:p 直接子元素（w:ins/w:del/r 等）。"""
        node = run
        while node is not None and node.getparent() is not p:
            node = node.getparent()
        return node

    first_anchor = _find_insert_point(runs[0])
    last_anchor = _find_insert_point(runs[-1])
    if first_anchor is None or last_anchor is None:
        logger.warning(f"批注 #{cid} 锚定失败：run 不在段落直接子元素链上")
        return False

    crs = etree.Element(f'{{{W}}}commentRangeStart')
    crs.set(f'{{{W}}}id', str(cid))
    first_anchor.addprevious(crs)

    cre = etree.Element(f'{{{W}}}commentRangeEnd')
    cre.set(f'{{{W}}}id', str(cid))
    last_anchor.addnext(cre)

    # commentReference run（附加到 w:p 末尾）
    cr = etree.Element(f'{{{W}}}r')
    crPr = etree.SubElement(cr, f'{{{W}}}rPr')
    rStyle = etree.SubElement(crPr, f'{{{W}}}rStyle')
    rStyle.set(f'{{{W}}}val', 'CommentReference')
    crRef = etree.SubElement(cr, f'{{{W}}}commentReference')
    crRef.set(f'{{{W}}}id', str(cid))
    p.append(cr)
    return True


def _build_comments_xml(suggestions: list, id_offset: int = 0) -> etree._Element:
    """兼容旧调用方；正式注入使用保留旧批注的合并路径。"""
    return etree.fromstring(_append_comments_xml(None, suggestions, id_offset)[0])


def _accept_revisions_in_para(para_node) -> None:
    """B16（方案C）：将段落中的所有修订标记"接受"，还原为纯文本段落。

    删除 w:del 子元素（丢弃删除文本），将 w:ins 内的 run 提升到段落级别（保留插入文本），
    保留 pPr 与普通 run。用于同段多次变更前还原段落到原始状态，避免基于残缺 full_text 做 diff。
    """
    pPr = para_node.find(f'{{{W}}}pPr')
    # 收集应保留的子元素（普通 run + ins 内的 run）
    keep_children = []
    for child in list(para_node):
        if child is pPr:
            continue
        tag = etree.QName(child.tag).localname if child.tag else ''
        if tag == 'del':
            continue  # 丢弃删除标记
        elif tag == 'ins':
            for r in child.findall(f'{{{W}}}r'):
                # 清理 ins 标记属性（rsidAuthor 等），避免残留
                for attr in list(r.attrib):
                    if 'rsid' in attr.lower():
                        del r.attrib[attr]
                keep_children.append(r)
            continue
        elif tag == 'r':
            keep_children.append(child)
        # 其他元素（bookmarkStart 等）保留
        else:
            keep_children.append(child)
    # 重建段落：pPr + 保留的 run
    for child in list(para_node):
        para_node.remove(child)
    if pPr is not None:
        para_node.append(pPr)
    for child in keep_children:
        para_node.append(child)


def _collect_full_text_including_deleted(para_node) -> str:
    """B16（方案A/C）：收集段落完整原始文本（含 w:delText 还原）。"""
    parts = []
    for r in para_node.iter(f'{{{W}}}r'):
        for t in r.findall(f'{{{W}}}t'):
            parts.append(t.text or '')
        for dt in r.findall(f'{{{W}}}delText'):
            parts.append(dt.text or '')
    return ''.join(parts)


# ---------------------------------------------------------------------------
#  引号编码：匹配容差 vs 输出保真（B22 → B25 修复）
# ---------------------------------------------------------------------------
# GB/T 15834-2011《标点符号用法》：中文横排文本中的引号用弯引号“ ” / ‘ ’，
# 英文直引号 " 只用于外文、代码等场合。B22 曾把 changes.json 中的中文弯引号
# 统一降级为英文直引号以求「与 Word w:t 匹配」，结果把优化后的正文内容写坏——
# 用户反馈「文档中的中文“ ”双引号被写成了英文双引号」。
#
# 正确做法：
#   1) 比较时折叠（_fold_quotes）：弯/直引号视为等价，避免匹配失败跳过变更；
#   2) 输出时保真：以文档实际文本为 diff 基准，new_text 只做「向中文弯引号
#      升级」的对齐（_align_quotes_to_document），绝不把“ ”改回英文双引号。

_LQ = '\u201c'   # 左双引号 “
_RQ = '\u201d'   # 右双引号 ”
_DQ = '"'        # 英文直引号 "
_QUOTE_CHARS = (_LQ, _RQ, _DQ)


def _fold_quotes(text: str) -> str:
    """【仅用于比较】把中文弯引号折叠为英文直引号。

    严禁把本函数的返回值写入文档——它只用于判断两段文本是否「内容相同、
    仅引号编码不同」。中文公文必须用中文弯引号（GB/T 15834-2011）。
    """
    if not text:
        return text
    return text.replace(_LQ, _DQ).replace(_RQ, _DQ)


def _quote_sequence(text: str) -> list[str]:
    """按出现顺序提取文本中的引号字符（用于按序号对齐引号风格）。"""
    return [ch for ch in text if ch in _QUOTE_CHARS]


def _align_quotes_to_document(old_text: str, doc_text: str,
                              new_text: str) -> str:
    """把 new_text 的引号按序号对齐到文档现状，且只升级、不降级。

    仅当 old_text 与 doc_text 折叠引号后完全一致（同一内容的不同编码）时
    生效。按引号出现序号把 new_text 中的英文直引号升级为 doc_text 对应的
    中文弯引号“ / ”，从而消除「仅编码差异」产生的虚假修订；当文档本身用
    英文直引号时，new_text 中的中文弯引号保持不变（绝不降级）。

    这样既保留 B22 的匹配容差收益，又保证中文弯引号不被写成英文双引号。
    """
    if not (old_text and doc_text and new_text):
        return new_text
    if _fold_quotes(old_text) != _fold_quotes(doc_text):
        return new_text
    doc_quotes = _quote_sequence(doc_text)
    if not doc_quotes:
        return new_text

    result = []
    k = 0
    for ch in new_text:
        if ch in _QUOTE_CHARS:
            target = doc_quotes[k] if k < len(doc_quotes) else None
            if target in (_LQ, _RQ) and ch != target:
                result.append(target)   # 升级为文档的中文弯引号
            else:
                result.append(ch)       # 保真（中文弯引号 / 英文直引号）
            k += 1
        else:
            result.append(ch)
    return ''.join(result)


def _replace_once_quote_tolerant(corpus: str, old: str, new: str) -> str:
    """在 corpus 中替换一次 old→new，允许 old 与 corpus 引号编码不同。

    精确匹配优先；不命中时按「折叠引号后」的索引定位（折叠不改变长度，
    因为中文弯引号与英文直引号均为单字符），保留 corpus 原文编码并写入
    保真的 new。用于同段多次变更合并时的目标文本计算，避免中文弯引号
    段落里的变更因引号编码不一致而整条丢失。
    """
    if not old:
        return corpus
    if old in corpus:
        return corpus.replace(old, new, 1)
    folded_corpus = _fold_quotes(corpus)
    folded_old = _fold_quotes(old)
    idx = folded_corpus.find(folded_old)
    if idx < 0:
        return corpus
    return corpus[:idx] + new + corpus[idx + len(folded_old):]


def inject_tracked_with_comments(
    input_path: str | Path,
    changes: list[dict],
    suggestions: list,
    output_path: str | Path,
    author: Optional[str] = None,  # Q1 修复：默认 None，由调用方显式传入（如 "GongWen-Skill修订"）
    id_offset: int = 1000,
) -> Path:
    """
    F2：修订标记 + 批注 单次 ZIP 操作注入。

    Args:
        input_path: 输入 .docx
        changes: [{para_index, original_text, optimized_text}]（F4 granular 修订）
        suggestions: [CommentSuggestion]（批注）
        output_path: 输出 .docx
        author: 修订作者（F1/D3：skill 英文名 + "-修订"），None 时使用默认 "GongWen-Skill修订"
        id_offset: 批注 ID 起始偏移（与修订 ID 隔离，D3 修复）

    Returns:
        输出路径
    """
    if author is None:
        author = "GongWen-Skill修订"  # Q1：默认值集中管理，避免与调用方双处硬编码
    _reset_rev_counter()
    src = Path(input_path)
    out = Path(output_path)

    # B25 修复：禁止改写 changes 内容。B22 曾在此处把 original_text /
    # optimized_text 的中文弯引号“ ”统一降级为英文双引号 "，直接导致优化后
    # 文档中中文引号显示错误，且污染了调用方持有的 changes 对象。
    # 现在 changes 原样透传：引号容差由 _fold_quotes（比较）与
    # _align_quotes_to_document（输出对齐）在注入函数内部处理。

    with zipfile.ZipFile(src) as z:
        entries = {name: z.read(name) for name in z.namelist()}

    # 1. document.xml：修订注入 + 批注锚定
    root = etree.fromstring(entries['word/document.xml'])
    body = root.find(f'{{{W}}}body')
    para_nodes = _collect_para_nodes(body)

    comments_xml, identities = _append_comments_xml(
        entries.get('word/comments.xml'), suggestions, id_offset)
    # 在产生任何输出前严格校验索引与目标段落；禁止内容索引/原始索引混用及邻段回退。
    for suggestion, identity in zip(suggestions, identities):
        cid = identity['id']
        if not (0 <= suggestion.para_index < len(para_nodes)):
            raise ValueError(f'批注 #{cid} 段落索引越界: {suggestion.para_index}，不生成输出文档')
        target = para_nodes[suggestion.para_index]
        has_text = any(
            (node.text or '') for tag in ('t', 'delText')
            for node in target.iter(f'{{{W}}}{tag}')
        )
        if not has_text:
            raise ValueError(f'批注 #{cid} 目标段落 {suggestion.para_index} 为空，拒绝挪动锚点')

    import random
    rsid = f"{random.randint(0, 0xFFFFFFFF):08X}"

    # B16（方案A分组 + 方案C还原）：同段多次变更合并为一次 diff，避免 full_text 重建不完整导致内容丢失
    from collections import defaultdict
    para_changes: dict = defaultdict(list)
    for c in changes:
        pi = c.get('para_index', -1)
        if not (0 <= pi < len(para_nodes)):
            continue
        orig = c.get('original_text', '')
        opt = c.get('optimized_text', '')
        if not orig or (orig or '').strip() == (opt or '').strip():
            continue  # D4：未修改/空变更跳过
        para_changes[pi].append(c)

    applied = 0
    for pi, c_list in para_changes.items():
        para = para_nodes[pi]
        if len(c_list) == 1:
            # 单条变更：直接处理（首次修改，段落无修订标记，full_text 即原始文本）
            c = c_list[0]
            rev_author = c.get("revision_author") or author
            if inject_tracked_change_granular(para, c['original_text'], c['optimized_text'], rsid, rev_author):
                applied += 1
        else:
            # B18 修复：检查同段变更是否来自多个修订作者
            authors_in_group = set()
            for c in c_list:
                authors_in_group.add(c.get("revision_author") or author)
            if len(authors_in_group) == 1:
                # 单作者：B16 合并策略——合并计算最终目标文本 → 还原段落 → 一次 diff
                current_text = _collect_full_text_including_deleted(para)
                target_text = current_text
                for c in c_list:
                    orig = c.get('original_text', '')
                    opt = c.get('optimized_text', '')
                    if orig:
                        # B25：允许引号编码不一致时仍能命中（比较折叠、输出保真）
                        target_text = _replace_once_quote_tolerant(
                            target_text, orig, opt)
                if target_text == current_text:
                    continue
                _accept_revisions_in_para(para)
                rev_author = c_list[0].get("revision_author") or author
                if inject_tracked_change_granular(para, current_text, target_text, rsid, rev_author):
                    applied += len(c_list)
            else:
                # B18+B23：多作者 → 按作者分组，逐组处理（防御性重构）
                # B23 修复：逐条 accept 会丢失前一条修订标记、后一条 orig 匹配不上被跳过。
                # 改为按作者分组：同组变更合并计算目标文本一次 diff，每组生成一组完整修订标记。
                # 顺序：先非默认作者（auto-accept），再默认作者。
                from collections import defaultdict as _dd
                author_groups = _dd(list)
                for c in c_list:
                    a = c.get("revision_author") or author
                    author_groups[a].append(c)

                sorted_authors = sorted(author_groups.keys(),
                                        key=lambda a: 0 if a == author else -1)

                for a in sorted_authors:
                    a_changes = author_groups[a]
                    # 还原段落（接受前一轮修订）
                    _accept_revisions_in_para(para)
                    current_text = _collect_full_text_including_deleted(para)

                    target_text = current_text
                    for c in a_changes:
                        orig = c.get('original_text', '')
                        opt = c.get('optimized_text', '')
                        if orig:
                            # B25：同段多作者合并同样走引号容差替换
                            target_text = _replace_once_quote_tolerant(
                                target_text, orig, opt)

                    if target_text == current_text:
                        continue

                    if inject_tracked_change_granular(para, current_text, target_text, rsid, a):
                        applied += len(a_changes)

    # 2. 批注锚定（在修订后的原始索引段落上）
    for sug, identity in zip(suggestions, identities):
        cid = int(identity['id'])
        anchored = _anchor_comment(para_nodes[sug.para_index], cid)
        if not anchored:
            raise ValueError(f'批注 #{cid} 锚定失败，不生成输出文档')

    # S6 修复：AI 声明在第一次序列化前追加（消除 document.xml 二次序列化）
    _append_ai_disclaimer(root, skill_name="GongWen-Skill")
    entries['word/document.xml'] = etree.tostring(
        root, xml_declaration=True, encoding='UTF-8', standalone=True)

    # 3. comments.xml（保留旧批注及旧锚点 ID）
    entries['word/comments.xml'] = comments_xml

    # 6. settings.xml rsids（G4）
    settings_key = 'word/settings.xml'
    if settings_key in entries:
        try:
            sroot = etree.fromstring(entries[settings_key])
            if sroot.find(f'{{{W}}}rsids') is None:
                rsids = etree.SubElement(sroot, f'{{{W}}}rsids')
                rsidRoot = etree.SubElement(rsids, f'{{{W}}}rsidRoot')
                rsidRoot.set(f'{{{W}}}val', rsid)
            entries[settings_key] = etree.tostring(
                sroot, xml_declaration=True, encoding='UTF-8', standalone=True)
        except Exception as e:
            logger.warning(f"settings.xml 解析失败: {e}")

    # 保留旧线程与人员，只追加缺失的新 ID/paraId/作者；注册失败不得静默降级。
    from engine.core.document.reviewer_comments import REVIEWER_MAP
    comments_root = etree.fromstring(comments_xml)
    authors = {cfg['author'] for cfg in REVIEWER_MAP.values()}
    authors.update(
        comment.get(f'{{{W}}}author', '') for comment in comments_root.findall(f'{{{W}}}comment'))
    authors.add(author)
    entries['word/people.xml'] = _merge_people_xml(entries.get('word/people.xml'), authors)
    _append_modern_comment_parts(entries)
    _register_comment_parts(entries, modern=True, people=True)

    # 8. zip_utils 临时文件 + os.replace 原子打包，无删除目标降级。
    from engine.utils.zip_utils import atomic_write_zip
    atomic_write_zip(out, entries)
    return out

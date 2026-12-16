# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
"""
Word 原生批注注入器 —— 将内容优化建议以 <w:comment> 形式写入 .docx。

依据「公文技能提质方案」4.1 设计：路径 B 的内容优化从行内标记升级为
Word 原生批注，用户在 Word 中可通过「审阅 → 接受/拒绝」逐条处理修改建议。

原理：
  .docx 是 ZIP 包，需修改以下部分：
  1. [Content_Types].xml     — 注册 comments part
  2. word/_rels/document.xml.rels — 添加 comment 关系
  3. word/comments.xml       — 新建批注内容
  4. word/document.xml       — 在目标文本范围锚定 commentRangeStart/End + commentReference

用法：
  from annotator import GongwenAnnotator, CommentSuggestion
  ann = GongwenAnnotator()
  ann.inject_comments("输入.docx", suggestions, "输出.docx")
"""
from __future__ import annotations
import copy
import io
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import List

import lxml.etree as etree

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
W14 = 'http://schemas.microsoft.com/office/word/2010/wordml'
W15 = 'http://schemas.microsoft.com/office/word/2012/wordml'
W16CID = 'http://schemas.microsoft.com/office/word/2016/wordml/cid'
W16CEX = 'http://schemas.microsoft.com/office/word/2018/wordml/cex'
NSMAP = {'w': W, 'r': R}

COMMENTS_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments'
PEOPLE_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/people'
COMMENTS_EXTENDED_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/commentsExtended'
COMMENTS_IDS_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/commentsIds'
COMMENTS_EXTENSIBLE_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/commentsExtensible'

_COMMENT_CONTENT_TYPES = {
    '/word/comments.xml': 'application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml',
    '/word/people.xml': 'application/vnd.openxmlformats-officedocument.wordprocessingml.people+xml',
    '/word/commentsExtended.xml': 'application/vnd.openxmlformats-officedocument.wordprocessingml.commentsExtended+xml',
    '/word/commentsIds.xml': 'application/vnd.openxmlformats-officedocument.wordprocessingml.commentsIds+xml',
    '/word/commentsExtensible.xml':
        'application/vnd.openxmlformats-officedocument.wordprocessingml.commentsExtensible+xml',
}


@dataclass
class CommentSuggestion:
    """一条批注建议。"""
    para_index: int                # 段落索引（python-docx 序号）
    start_offset: int              # 批注起始字符偏移
    end_offset: int                # 批注结束字符偏移（不含）
    comment_text: str              # 批注内容
    author: str = "公文审校"        # 作者（五角色审稿时用角色名）
    category: str = ""             # 类别（格式/用语/逻辑/法规/文风）
    severity: str = "中"            # 严重程度（高/中/低）


def _serialize_xml(root) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)


def _next_hex_id(value: int, used: set[str]) -> str:
    """在已有 paraId/durableId 全集合中分配唯一的 32 位十六进制 ID。"""
    candidate = value & 0xFFFFFFFF
    while True:
        text = f'{candidate:08X}'
        if candidate and text not in used:
            used.add(text)
            return text
        candidate = (candidate + 1) & 0xFFFFFFFF


def _comment_para_id(comment) -> str | None:
    paragraph = comment.find(f'{{{W}}}p')
    if paragraph is None:
        return None
    return paragraph.get(f'{{{W14}}}paraId')


def _comment_identities(comments_xml: bytes) -> list[dict[str, int | str]]:
    """读取可供现代批注部件引用的旧/新批注身份，不改写旧节点。"""
    root = etree.fromstring(comments_xml)
    identities = []
    for comment in root.findall(f'{{{W}}}comment'):
        raw_id = comment.get(f'{{{W}}}id', '')
        para_id = _comment_para_id(comment)
        if not raw_id.lstrip('-').isdigit() or not para_id:
            continue
        identities.append({'id': int(raw_id), 'para_id': para_id})
    return identities


def _append_comments_xml(existing_xml: bytes | None, suggestions: List[CommentSuggestion],
                         id_offset: int = 0) -> tuple[bytes, list[dict[str, int | str]]]:
    """保留既有批注，仅追加新批注，并返回新批注的 ID/paraId 映射。"""
    if existing_xml:
        root = etree.fromstring(existing_xml)
    else:
        root = etree.Element(f'{{{W}}}comments', nsmap={'w': W, 'w14': W14, 'w15': W15})

    existing_ids = []
    used_para_ids = set()
    for comment in root.findall(f'{{{W}}}comment'):
        raw_id = comment.get(f'{{{W}}}id', '')
        if raw_id.lstrip('-').isdigit():
            existing_ids.append(int(raw_id))
        for paragraph in comment.findall(f'{{{W}}}p'):
            for namespace in (W14, W15):
                value = paragraph.get(f'{{{namespace}}}paraId')
                if value:
                    used_para_ids.add(value)

    base_id = max([id_offset, *existing_ids])
    identities = []
    now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    for index, suggestion in enumerate(suggestions, start=1):
        cid = base_id + index
        para_id = _next_hex_id(cid, used_para_ids)
        comment = etree.SubElement(root, f'{{{W}}}comment')
        comment.set(f'{{{W}}}id', str(cid))
        comment.set(f'{{{W}}}author', suggestion.author)
        comment.set(f'{{{W}}}date', now)
        paragraph = etree.SubElement(comment, f'{{{W}}}p')
        paragraph.set(f'{{{W14}}}paraId', para_id)
        paragraph.set(f'{{{W14}}}textId', '77777777')
        run = etree.SubElement(paragraph, f'{{{W}}}r')
        text = etree.SubElement(run, f'{{{W}}}t')
        text.text = suggestion.comment_text
        if suggestion.category:
            from engine.core.document.reviewer_comments import SEMANTIC_CATEGORIES
            if suggestion.category in SEMANTIC_CATEGORIES:
                category_run = etree.SubElement(paragraph, f'{{{W}}}r')
                category_text = etree.SubElement(category_run, f'{{{W}}}t')
                category_text.text = f'（修改类别：{suggestion.category}）'
        identities.append({'id': cid, 'para_id': para_id})
    return _serialize_xml(root), identities


def _merge_people_xml(existing_xml: bytes | None, authors: set[str]) -> bytes:
    """保留已有人员及其顺序，只补充缺失作者。"""
    if existing_xml:
        root = etree.fromstring(existing_xml)
    else:
        root = etree.Element(f'{{{W15}}}people', nsmap={'w15': W15})
    existing_authors = {
        person.get(f'{{{W15}}}author')
        for person in root.findall(f'{{{W15}}}person')
    }
    for author in sorted(a for a in authors if a and a not in existing_authors):
        person = etree.SubElement(root, f'{{{W15}}}person')
        person.set(f'{{{W15}}}author', author)
        person.set(f'{{{W15}}}preserve', '1')
        etree.SubElement(person, f'{{{W15}}}presenceInfo')
        name = etree.SubElement(person, f'{{{W15}}}name')
        name.set(f'{{{W15}}}val', author)
        email = etree.SubElement(person, f'{{{W15}}}email')
        email.set(f'{{{W15}}}val', '')
        image = etree.SubElement(person, f'{{{W15}}}img')
        image.set(f'{{{W15}}}val', '')
    return _serialize_xml(root)


def _append_modern_comment_parts(entries: dict[str, bytes]) -> None:
    """按 comments.xml 的 w14:paraId 追加 commentsEx/commentsIds，不删除旧线程。"""
    identities = _comment_identities(entries['word/comments.xml'])

    extended_key = 'word/commentsExtended.xml'
    if entries.get(extended_key):
        extended = etree.fromstring(entries[extended_key])
    else:
        extended = etree.Element(f'{{{W15}}}commentsEx', nsmap={'w15': W15})
    extended_para_ids = {
        node.get(f'{{{W15}}}paraId')
        for node in extended.findall(f'{{{W15}}}commentEx')
    }
    for identity in identities:
        para_id = str(identity['para_id'])
        if para_id not in extended_para_ids:
            node = etree.SubElement(extended, f'{{{W15}}}commentEx')
            node.set(f'{{{W15}}}paraId', para_id)
            node.set(f'{{{W15}}}done', '0')
            extended_para_ids.add(para_id)
    entries[extended_key] = _serialize_xml(extended)

    ids_key = 'word/commentsIds.xml'
    if entries.get(ids_key):
        ids_root = etree.fromstring(entries[ids_key])
    else:
        ids_root = etree.Element(f'{{{W16CID}}}commentsIds', nsmap={'w16cid': W16CID})
    ids_para_ids = set()
    used_durable_ids = set()
    for node in ids_root:
        if etree.QName(node).localname != 'commentId':
            continue
        para_id = node.get(f'{{{W16CID}}}paraId') or node.get(f'{{{W15}}}paraId')
        durable_id = node.get(f'{{{W16CID}}}durableId') or node.get(f'{{{W15}}}durableId')
        if para_id:
            ids_para_ids.add(para_id)
        if durable_id:
            used_durable_ids.add(durable_id)
    for identity in identities:
        para_id = str(identity['para_id'])
        if para_id in ids_para_ids:
            continue
        durable_id = _next_hex_id(int(para_id, 16), used_durable_ids)
        node = etree.SubElement(ids_root, f'{{{W16CID}}}commentId')
        node.set(f'{{{W16CID}}}paraId', para_id)
        node.set(f'{{{W16CID}}}durableId', durable_id)
        ids_para_ids.add(para_id)
    entries[ids_key] = _serialize_xml(ids_root)

    extensible_key = 'word/commentsExtensible.xml'
    if not entries.get(extensible_key):
        extensible = etree.Element(f'{{{W16CEX}}}commentsExtensible', nsmap={'w16cex': W16CEX})
        entries[extensible_key] = _serialize_xml(extensible)


def _register_comment_parts(entries: dict[str, bytes], modern: bool = False,
                            people: bool = False) -> None:
    """幂等注册 Content-Type/关系；关系 Id 使用无命名空间的全集合。"""
    from engine.utils.zip_utils import register_content_type, register_relationship

    ct_key = '[Content_Types].xml'
    rels_key = 'word/_rels/document.xml.rels'
    if ct_key not in entries or rels_key not in entries:
        raise ValueError('DOCX 缺少 Content-Type 或 document.xml.rels，无法注册批注部件')

    relationships = [(COMMENTS_REL, 'comments.xml', '/word/comments.xml')]
    if people:
        relationships.append((PEOPLE_REL, 'people.xml', '/word/people.xml'))
    if modern:
        relationships.extend([
            (COMMENTS_EXTENDED_REL, 'commentsExtended.xml', '/word/commentsExtended.xml'),
            (COMMENTS_IDS_REL, 'commentsIds.xml', '/word/commentsIds.xml'),
            (COMMENTS_EXTENSIBLE_REL, 'commentsExtensible.xml', '/word/commentsExtensible.xml'),
        ])
    for rel_type, target, part_name in relationships:
        entries[ct_key] = register_content_type(
            entries[ct_key], part_name, _COMMENT_CONTENT_TYPES[part_name])
        entries[rels_key] = register_relationship(entries[rels_key], rel_type, target)


class GongwenAnnotator:
    """公文批注注入器。"""

    def __init__(self, author: str = "公文审校"):
        self.author = author

    # ------------------------------------------------------------------
    #  字符级偏移计算（模块3.3，I5 修复）
    # ------------------------------------------------------------------

    @staticmethod
    def calc_offsets(para_full_text: str, modified_text: str,
                     start_offset: int = 0, end_offset: int = 0) -> tuple[int, int]:
        """
        计算批注的字符级锚定偏移。

        若调用方显式提供 start_offset/end_offset 则直接使用；
        否则在段落文本中定位修改区域（modified_text 首次出现位置），
        找不到时回退到整段锚定。

        Args:
            para_full_text: 段落全文
            modified_text: 被修改的原文片段（用于定位）
            start_offset: 显式起始偏移（0 表示未指定）
            end_offset: 显式结束偏移（0 表示未指定）

        Returns:
            (start_offset, end_offset)
        """
        if start_offset > 0 or end_offset > 0:
            return (start_offset, end_offset)
        if modified_text:
            idx = para_full_text.find(modified_text)
            if idx >= 0:
                return (idx, idx + len(modified_text))
        # 回退到整段锚定
        return (0, len(para_full_text))

    # ------------------------------------------------------------------
    #  对外主接口
    # ------------------------------------------------------------------

    def inject_comments(self, input_path: str | Path | "io.BytesIO",
                        suggestions: List[CommentSuggestion],
                        output_path: str | Path | None = None) -> Path:
        """
        将优化建议以 Word 批注形式注入文档。

        Args:
            input_path: 原始 .docx 文件路径，或已打开的文件对象（BytesIO，支持内存中间稿）
            suggestions: 建议列表
            output_path: 输出路径（默认在原文件旁生成 *_批注版.docx）

        Returns:
            标注后的 .docx 文件路径
        """
        is_fileobj = isinstance(input_path, io.BytesIO)

        if is_fileobj:
            src = input_path
            out = Path(output_path) if output_path else Path("批注版.docx")
        else:
            src = Path(input_path)
            out = Path(output_path) if output_path else src.with_stem(src.stem + "_批注版")

        from engine.utils.zip_utils import atomic_write_zip

        # 1. 解包读取全部条目到内存
        with zipfile.ZipFile(src, 'r') as z:
            entries = {name: z.read(name) for name in z.namelist()}

        if not suggestions:
            atomic_write_zip(out, entries)
            return out

        # 2. 保留旧批注并追加新批注；新旧锚点使用同一 ID 映射
        comments_xml_bytes, identities = _append_comments_xml(
            entries.get('word/comments.xml'), suggestions)

        # 3. 修改 document.xml：锚定批注
        doc_xml = entries.get('word/document.xml', b'')
        if not doc_xml:
            raise ValueError('DOCX 缺少 word/document.xml，无法锚定批注')
        comment_ids = [int(identity['id']) for identity in identities]
        entries['word/document.xml'] = self._anchor_comments(doc_xml, suggestions, comment_ids)

        # 4. 幂等注册并一次性原子写出
        entries['word/comments.xml'] = comments_xml_bytes
        comments_root = etree.fromstring(comments_xml_bytes)
        authors = {
            comment.get(f'{{{W}}}author', '')
            for comment in comments_root.findall(f'{{{W}}}comment')
        }
        entries['word/people.xml'] = _merge_people_xml(entries.get('word/people.xml'), authors)
        _append_modern_comment_parts(entries)
        _register_comment_parts(entries, modern=True, people=True)
        atomic_write_zip(out, entries)
        return out

    # ------------------------------------------------------------------
    #  XML 构建
    # ------------------------------------------------------------------

    def _create_comments_xml(self, suggestions: List[CommentSuggestion]) -> etree._Element:
        """兼容旧调用方：创建仅含本次建议的 comments.xml。"""
        return etree.fromstring(_append_comments_xml(None, suggestions)[0])

    @staticmethod
    def _merge_wt_in_run(r) -> str:
        """
        NEW-I1 修复：合并 run 内多个 w:t 为一个（OOXML 规范允许单 run 多 w:t，
        拆分前先合并，避免下游只处理第一个 w:t 导致文本丢失）。
        """
        ts = r.findall(f'{{{W}}}t')
        if len(ts) <= 1:
            return ''.join(t.text or '' for t in ts)
        full = ''.join(t.text or '' for t in ts)
        # 保留第一个 w:t，其余删除；文本合并到第一个
        for t in ts[1:]:
            r.remove(t)
        ts[0].text = full
        return full

    def _split_run_at(self, p, runs: list, char_offset: int) -> list:
        """
        在指定字符偏移处拆分 run（NB1/NI1 修复：复用同一拆分逻辑）。

        若 char_offset 落在某个 run 内部（非边界），将该 run 拆为两个：
          [偏移前文本] + [偏移后文本]（复制原 rPr 格式）。

        NEW-B1 修复：先合并 run 内多 w:t，避免拆分后其余 w:t 文本丢失。

        Args:
            p: <w:p> 节点
            runs: [(r, rstart, rend, rtext), ...] 当前 run 列表
            char_offset: 字符偏移

        Returns:
            拆分后的新 runs 列表（同结构）
        """
        for i, (r, rstart, rend, rtext) in enumerate(runs):
            if rstart < char_offset < rend:
                # NEW-I1：先合并多 w:t，保证下方只操作单个 w:t
                merged = self._merge_wt_in_run(r)
                if merged != rtext:
                    # 合并后文本可能变化，重新计算（防御性）
                    rtext = merged
                    rend = rstart + len(merged)
                if char_offset >= rend:
                    continue
                # 拆成 [偏移前] + [偏移后]
                keep_text = rtext[:char_offset - rstart]
                rest_text = rtext[char_offset - rstart:]
                # 原 run 只保留前缀文本
                for t in r.findall(f'{{{W}}}t'):
                    t.text = None
                if keep_text:
                    ts = r.findall(f'{{{W}}}t')
                    if ts:
                        ts[0].text = keep_text
                # 新建 run 承接剩余文本（复制 rPr 保持格式）
                new_run = etree.Element(f'{{{W}}}r')
                s_rPr = r.find(f'{{{W}}}rPr')
                if s_rPr is not None:
                    new_run.append(copy.deepcopy(s_rPr))
                new_t = etree.SubElement(new_run, f'{{{W}}}t')
                new_t.text = rest_text
                # NS1 修复：保留空格
                new_t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
                r.addnext(new_run)
                # 重新收集 runs
                return self._collect_runs(p)
        return runs

    @staticmethod
    def _collect_runs(p) -> list:
        """收集段落的文本 run（含字符偏移）。NEW-I1：收集时先合并多 w:t。"""
        W_ = W
        runs = []
        offset = 0
        for r in p.findall(f'{{{W_}}}r'):
            texts = [t.text or '' for t in r.findall(f'{{{W_}}}t')]
            run_text = ''.join(texts)
            if not run_text:
                continue
            runs.append((r, offset, offset + len(run_text), run_text))
            offset += len(run_text)
        return runs

    def _anchor_comments(self, doc_xml: bytes, suggestions: List[CommentSuggestion],
                         comment_ids: list[int] | None = None) -> bytes:
        """在 document.xml 的段落中锚定批注范围。"""
        root = etree.fromstring(doc_xml)
        body = root.find(f'{{{W}}}body')
        if body is None:
            raise ValueError('document.xml 缺少 w:body，批注锚定失败')
        if comment_ids is None:
            comment_ids = list(range(1, len(suggestions) + 1))
        if len(comment_ids) != len(suggestions):
            raise ValueError('批注 ID 与建议数量不一致')

        # 建立段落索引 → <w:p> 映射（仅 body 直接子元素，排除表格内段落）
        para_nodes = []
        for child in body:
            tag = etree.QName(child.tag).localname if child.tag else ''
            if tag == 'p':
                para_nodes.append(child)

        for sug, cid_value in zip(suggestions, comment_ids):
            cid = str(cid_value)
            if not (0 <= sug.para_index < len(para_nodes)):
                raise ValueError(f'批注 #{cid} 段落索引越界: {sug.para_index}，不生成输出文档')
            p = para_nodes[sug.para_index]
            runs = self._collect_runs(p)
            if not runs:
                raise ValueError(f'批注 #{cid} 目标段落 {sug.para_index} 为空，拒绝挪动锚点')

            # 计算批注覆盖范围（模块3.3：优先 calc_offsets 字符级定位，回退整段锚定）
            offset_total = runs[-1][2]
            para_full_text = ''.join(r[3] for r in runs)
            start, end = self.calc_offsets(
                para_full_text, sug.comment_text and sug.comment_text.split('：')[-1] if False else "",
                sug.start_offset, sug.end_offset,
            )
            # 若未显式提供偏移且找不到定位文本，回退整段
            if sug.start_offset <= 0 and sug.end_offset <= 0:
                start, end = self.calc_offsets(para_full_text, "", 0, 0)
            start = max(0, start)
            end = min(end if end > 0 else offset_total, offset_total)
            if end <= start:
                end = offset_total  # 未指定范围时覆盖整段

            # ---- 字符级锚定（NB1/NI1 修复）----
            # 1. 拆分 start 边界（若在 run 内部）
            runs = self._split_run_at(p, runs, start)
            # 2. 拆分 end 边界（若在 run 内部；end==offset_total 时无需拆）
            if end < offset_total:
                runs = self._split_run_at(p, runs, end)

            # 3. 定位 start/end 所在 run
            start_run_el = None
            end_run_el = None
            for r, rstart, rend, rtext in runs:
                if start_run_el is None and start < rend:
                    start_run_el = r
                if end <= rend:
                    end_run_el = r
                    break
            # 锚定失败必须明确中止，不能回退到其他 run 或相邻段落。
            if start_run_el is None or end_run_el is None:
                raise ValueError(f'批注 #{cid} 无法定位目标段落 run')
            if start > end:
                raise ValueError(f'批注 #{cid} 数值倒挂（start={start} > end={end}）')
            try:
                if list(p).index(start_run_el) > list(p).index(end_run_el):
                    raise ValueError(f'批注 #{cid} XML 锚点顺序倒挂')
            except ValueError:
                raise ValueError(f'批注 #{cid} 锚定元素不在目标段落中')

            # 4. commentRangeStart 插到 start run 之前
            crs = etree.Element(f'{{{W}}}commentRangeStart')
            crs.set(f'{{{W}}}id', cid)
            start_run_el.addprevious(crs)

            # 5. commentRangeEnd 插到 end run 之后（end 已精确拆分到 run 边界）
            cre = etree.Element(f'{{{W}}}commentRangeEnd')
            cre.set(f'{{{W}}}id', cid)
            end_run_el.addnext(cre)

            # 6. commentReference 追加到段落末尾
            cr = etree.Element(f'{{{W}}}r')
            crPr = etree.SubElement(cr, f'{{{W}}}rPr')
            rStyle = etree.SubElement(crPr, f'{{{W}}}rStyle')
            rStyle.set(f'{{{W}}}val', 'CommentReference')
            crRef = etree.SubElement(cr, f'{{{W}}}commentReference')
            crRef.set(f'{{{W}}}id', cid)
            p.append(cr)

        return etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)

    def _register_content_type(self, ct_xml: bytes) -> bytes:
        """注册 comments.xml 的 Content-Type。"""
        from engine.utils.zip_utils import register_content_type
        return register_content_type(
            ct_xml, '/word/comments.xml', _COMMENT_CONTENT_TYPES['/word/comments.xml'])

    def _add_relationship(self, rels_xml: bytes) -> bytes:
        """添加 comment 关系到 .rels。"""
        from engine.utils.zip_utils import register_relationship
        return register_relationship(rels_xml, COMMENTS_REL, 'comments.xml')

    # ------------------------------------------------------------------
    #  验证
    # ------------------------------------------------------------------

    def verify_comments(self, doc_path: str | Path) -> bool:
        """验证旧/新批注 ID、三类锚点、Content-Type 与关系的完整一致性。"""
        try:
            with zipfile.ZipFile(doc_path) as z:
                comments = etree.fromstring(z.read('word/comments.xml'))
                content_types = etree.fromstring(z.read('[Content_Types].xml'))
                relationships = etree.fromstring(z.read('word/_rels/document.xml.rels'))
                document = etree.fromstring(z.read('word/document.xml'))
            comment_ids = [c.get(f'{{{W}}}id') for c in comments.findall(f'{{{W}}}comment')]
            if not comment_ids or len(comment_ids) != len(set(comment_ids)):
                return False
            for local_name in ('commentRangeStart', 'commentRangeEnd'):
                ids = [n.get(f'{{{W}}}id') for n in document.iter(f'{{{W}}}{local_name}')]
                if len(ids) != len(set(ids)) or set(ids) != set(comment_ids):
                    return False
            reference_ids = [
                n.get(f'{{{W}}}id') for n in document.iter(f'{{{W}}}commentReference')]
            if len(reference_ids) != len(set(reference_ids)) or set(reference_ids) != set(comment_ids):
                return False
            overrides = [
                n for n in content_types
                if etree.QName(n).localname == 'Override' and n.get('PartName') == '/word/comments.xml']
            comment_rels = [
                n for n in relationships
                if etree.QName(n).localname == 'Relationship' and n.get('Type') == COMMENTS_REL]
            rel_ids = [n.get('Id') for n in relationships if etree.QName(n).localname == 'Relationship']
            base_valid = (len(overrides) == 1 and len(comment_rels) == 1
                          and comment_rels[0].get('Target') == 'comments.xml'
                          and len(rel_ids) == len(set(rel_ids)))
            if not base_valid:
                return False
            with zipfile.ZipFile(doc_path) as z:
                names = set(z.namelist())
                if 'word/commentsExtended.xml' not in names and 'word/commentsIds.xml' not in names:
                    return True
                extended = etree.fromstring(z.read('word/commentsExtended.xml'))
                comments_ids = etree.fromstring(z.read('word/commentsIds.xml'))
            para_ids = [_comment_para_id(c) for c in comments.findall(f'{{{W}}}comment')]
            if not all(para_ids):
                return False
            extended_ids = [
                n.get(f'{{{W15}}}paraId') for n in extended.findall(f'{{{W15}}}commentEx')]
            mapped_ids = [
                n.get(f'{{{W16CID}}}paraId')
                for n in comments_ids.findall(f'{{{W16CID}}}commentId')]
            return set(extended_ids) == set(para_ids) and set(mapped_ids) == set(para_ids)
        except Exception:
            return False

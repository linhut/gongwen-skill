# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
"""
Markdown → DocumentModel 转换器。
从 modifier.py 提取（阶梯2 拆分）。
"""
from __future__ import annotations
import re
import logging
try:
    from engine.core.document.models import DocumentModel, Paragraph, Run, RunFormat, ParagraphFormat, Table, TableCell
except ImportError:
    from .models import DocumentModel, Paragraph, Run, RunFormat, ParagraphFormat, Table, TableCell
try:
    from engine.utils.parse import parse_indent
except ImportError:
    from ...utils.parse import parse_indent  # type: ignore[no-redef]

logger = logging.getLogger(__name__)


def _pt(value, default: float) -> float:
    """'18pt' / 18 → float；空值回退 default。"""
    if value is None:
        return float(default)
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace("pt", "").strip())
    except ValueError:
        return float(default)


_MD_HEADING_RE = re.compile(r'^(#{1,6})\s+(.*)')

# markdown 加粗标记 **text** 和 __text__（不含斜体 *text* 避免误伤）
_MD_BOLD_RE = re.compile(r'\*{2}(.+?)\*{2}')
_MD_BOLD_UNDER_RE = re.compile(r'__(.+?)__')

# markdown 行首无序列表标记：- * +
_MD_UL_RE = re.compile(r'^[-*+]\s+')

# markdown 有序列表前缀：1. 2. 3. 或 1、2、3、
# v2.36.1：编号后必须有空格才算 Markdown 有序列表（CommonMark 规范）。
# 公文附件说明续行"2.已逾期二级、三级子项明细表"等无空格编号行此前被当列表
# 吞掉编号，导致该行被落款扫描误判为署名段（用户实测：督办函附件说明第二行错位）。
_MD_OL_RE = re.compile(r'^\d+[.、]\s+')

# markdown 表格行（支持单列：| a |；贪婪匹配到行尾，多列 | a | b | 亦能识别）
_MD_TABLE_RE = re.compile(r'^\|.+\|$')

# markdown 表格分隔行：|----|----|（必须含短横线 -；否则 | | | | 这类全空数据行
# 会被误判为分隔行而被踢出表格、残留成正文段落——用户实测通知样张表格下方漏出
# 一排 "| | | |" 竖线）
_MD_TABLE_SEP_RE = re.compile(r'^\|[\s:\-|]*-[\s:\-|]*\|$')

# markdown 水平分隔线：--- *** ___
_MD_HR_RE = re.compile(r'^[-*_]{3,}$')

# 纯连字符分隔线 --- 用作附件分页标记（SKILL.md 约定）
_MD_PAGEBREAK_RE = re.compile(r'^-{3,}$')

# HTML 标签
_HTML_TAG_RE = re.compile(r'<[^>]+>')

# markdown 链接：[text](url)
_MD_LINK_RE = re.compile(r'\[([^\]]+)\]\([^)]+\)')

# 代码块标记 ```
_MD_CODE_BLOCK_RE = re.compile(r'^`{3,}')

# 行内代码 `code`
_MD_INLINE_CODE_RE = re.compile(r'`([^`]+)`')

# 加粗标记（**text** 或 __text__）
_MD_BOLD_SEG_RE = re.compile(r'(\*\*[^*]+\*\*|__[^_]+__)')


def _reconstruct_bold_segments(raw: str, cleaned: str):
    """把含 **..** 的原始文本映射为 [(文本, 是否加粗), ...] 片段。

    片段拼接结果与 cleaned 一致时才返回片段列表；否则（含链接/代码等被清理、
    或文本被折叠）回退为整段（避免丢失文本）。
    """
    if not raw or ('**' not in raw and '__' not in raw):
        return [(cleaned or "", False)]
    segments = []
    for part in _MD_BOLD_SEG_RE.split(raw):
        if not part:
            continue
        if part.startswith('**') and part.endswith('**') and len(part) > 4:
            segments.append((part[2:-2], True))
        elif part.startswith('__') and part.endswith('__') and len(part) > 4:
            segments.append((part[2:-2], True))
        else:
            segments.append((part, False))
    if ''.join(s[0] for s in segments).strip() == (cleaned or "").strip():
        return segments
    return [(cleaned or "", False)]


def convert_markdown(model: DocumentModel, rules: dict | None = None) -> int:
    """
    识别 Markdown 格式标记并转换为对应的 Word 格式属性。

    转换规则：
    - # 标题     → heading_level=0, 方正小标宋（常规 22pt / 朗读件 24pt）居中（公文标题）
    - ## 一、    → heading_level=1, 黑体（常规 16pt / 朗读件 18pt）（一级标题）
    - ### （一）  → heading_level=2, 楷体（二级标题）
    - #### 1.    → heading_level=3, 仿宋加粗（三级标题）
    - **文字**   → bold=True（加粗）
    - - 列表     → 保留，添加左缩进
    - | 表格 |   → 转为真正的 Word Table 对象
    - ---        → 删除（分隔线）
    - <br>       → 删除（HTML标签）
    - [text](url) → 保留 text

    v2.18：字号/表格样式取自 rules 配置段（rules 为空时回退 GB/T 9704 常规值），
    使讲话稿/主持词等朗读件的大字号规则在 Markdown 路径同样生效。

    返回修改次数。
    """
    changes = 0
    _RULES = rules or {}

    def _sec(key: str, default_size: float) -> tuple[str | None, float]:
        c = _RULES.get(key) or {}
        return c.get("font"), float(_pt(c.get("size"), default_size))

    _body_size = float(_pt((_RULES.get("body") or {}).get("size"), 16))

    def _line_of(key: str) -> float:
        return _pt((_RULES.get(key) or {}).get("line_spacing"), 30.0)

    def _indent_of(key: str, size: float) -> float | None:
        """按规则配置解析标题首行缩进：'2em' → 2×字号；0 → 顶格。

        不同基座口径不同：_common（法定公文）heading_1.first_line_indent=2em；
        _longdoc（非公文长文档）为 0。这里按 rules 取值，绝不硬编码顶格。
        rules 缺该键时回退法定公文常规 2em。
        """
        raw = (_RULES.get(key) or {}).get("first_line_indent")
        if raw is None:
            return round(2.0 * size, 2)
        return parse_indent(raw, size)

    _t_font, _t_size = _sec("doc_title", 22)
    _h1_font, _h1_size = _sec("heading_1", 16)
    _h2_font, _h2_size = _sec("heading_2", 16)
    _h3_font, _h3_size = _sec("heading_3", 16)
    _tcfg = _RULES.get("table") or {}
    _th = _tcfg.get("header") or {}
    _tb = _tcfg.get("body") or {}
    _th_font, _th_size, _th_bold = _th.get("font", "黑体"), float(_pt(_th.get("size"), 14)), bool(_th.get("bold", False))
    _tb_font, _tb_size = _tb.get("font", "仿宋_GB2312"), float(_pt(_tb.get("size"), 14))

    # === 第一步：识别并提取 markdown 表格 ===
    # 连续的 |...| 行构成一个表格，|----| 为分隔行（跳过）
    table_regions = _detect_md_table_regions(model.paragraphs)
    table_para_indices = set()
    # 记录每个表格在原文档中的位置（原始段落索引），删除后需要调整
    table_insert_positions = []  # [(original_insert_after, Table对象)]

    for region in table_regions:
        header_cells = region['header']
        data_rows = region['rows']
        insert_idx = region['insert_after']  # 在这个段落索引之后插入表格

        if not header_cells:
            continue

        # 构建 Table 对象
        num_rows = 1 + len(data_rows)  # header + data
        num_cols = len(header_cells)
        table = Table(
            index=len(model.tables),
            rows=num_rows,
            cols=num_cols,
            cells=[],
        )

        # 填充表头单元格
        for col_idx, cell_text in enumerate(header_cells):
            cell_para = Paragraph(
                index=0, text=cell_text, is_heading=False,
                runs=[Run(index=0, text=cell_text, format=RunFormat(
                    font_name=_th_font, font_size_pt=_th_size, bold=True if _th_bold else None,
                ))],
                format=ParagraphFormat(alignment='center'),
            )
            table.cells.append(TableCell(row=0, col=col_idx, text=cell_text, paragraphs=[cell_para]))

        # 填充数据行单元格
        for row_idx, row_cells in enumerate(data_rows):
            for col_idx in range(num_cols):
                cell_text = row_cells[col_idx] if col_idx < len(row_cells) else ''
                # 清理加粗标记
                clean_bold = False
                if '**' in cell_text:
                    cell_text = _MD_BOLD_RE.sub(r'\1', cell_text)
                    cell_text = _MD_BOLD_UNDER_RE.sub(r'\1', cell_text)
                    clean_bold = True
                cell_text = _HTML_TAG_RE.sub('', cell_text).strip()

                cell_para = Paragraph(
                    index=0, text=cell_text, is_heading=False,
                    runs=[Run(index=0, text=cell_text, format=RunFormat(
                        font_name=_tb_font, font_size_pt=_tb_size,
                        bold=True if clean_bold else None,
                    ))],
                    format=ParagraphFormat(alignment='left'),
                )
                table.cells.append(TableCell(row=row_idx + 1, col=col_idx, text=cell_text, paragraphs=[cell_para]))

        model.tables.append(table)
        table_insert_positions.append((insert_idx, table))

        # 标记所有表格段落为待删除
        for idx in region['all_indices']:
            table_para_indices.add(idx)

        changes += 1

    # === 第二步：处理非表格段落的 markdown 语法 ===
    to_remove: list[int] = []

    for i, para in enumerate(model.paragraphs):
        # 跳过已标记为表格的段落
        if i in table_para_indices:
            to_remove.append(i)
            continue

        original_text = para.text
        if not original_text or not original_text.strip():
            continue

        text = para.text.strip()

        # --- 删除无用行 ---

        # 水平分隔线 --- *** ___
        if _MD_HR_RE.match(text):
            # 纯 --- 作为附件分页标记（SKILL.md：落款后、附件标题前保留 --- 分页）
            if _MD_PAGEBREAK_RE.match(text):
                para.text = ''
                para.runs = []
                para.page_break = True
                changes += 1
                continue
            to_remove.append(i)
            continue

        # 代码块标记 ```
        if _MD_CODE_BLOCK_RE.match(text):
            to_remove.append(i)
            continue

        # --- 识别标题级别并设置格式 ---

        heading_match = _MD_HEADING_RE.match(text)
        if heading_match:
            level = len(heading_match.group(1))
            content = heading_match.group(2).strip()
            text = content

            if level == 1:
                para.is_heading = True
                para.heading_level = 0
                para.role = 'title'
                _apply_heading_format(para, content,
                                      font=_t_font or '方正小标宋简体', size=_t_size, align='center', bold=False,
                                      line=_line_of("doc_title"), indent_pt=0.0)
            elif level == 2:
                para.is_heading = True
                para.heading_level = 1
                _apply_heading_format(para, content,
                                      font=_h1_font or '黑体', size=_h1_size, align='left', bold=False,
                                      line=_line_of("heading_1"), indent_pt=_indent_of("heading_1", _h1_size))
            elif level == 3:
                para.is_heading = True
                para.heading_level = 2
                _apply_heading_format(para, content,
                                      font=_h2_font or '楷体_GB2312', size=_h2_size, align='left', bold=False,
                                      line=_line_of("heading_2"), indent_pt=_indent_of("heading_2", _h2_size))
            elif level >= 4:
                para.is_heading = True
                para.heading_level = 3
                _apply_heading_format(para, content,
                                      font=_h3_font or '仿宋_GB2312', size=_h3_size, align='left', bold=True,
                                      line=_line_of("heading_3"), indent_pt=_indent_of("heading_3", _h3_size))

            changes += 1

        # --- 识别加粗标记 **text** ---

        has_bold = False
        raw_before_bold = text  # 保存剥离 ** 前的原始文本，用于加粗段重构
        if _MD_BOLD_RE.search(text) or _MD_BOLD_UNDER_RE.search(text):
            has_bold = True
            text = _MD_BOLD_RE.sub(r'\1', text)
            text = _MD_BOLD_UNDER_RE.sub(r'\1', text)

        # --- 清理其他 markdown 语法 ---

        text = _MD_LINK_RE.sub(r'\1', text)
        text = _MD_INLINE_CODE_RE.sub(r'\1', text)
        text = _HTML_TAG_RE.sub('', text)

        # --- 处理列表标记 ---

        is_list = False
        list_indent_pt = 0

        ul_match = _MD_UL_RE.match(text)
        if ul_match:
            is_list = True
            text = _MD_UL_RE.sub('', text)
            list_indent_pt = 32  # 2字符缩进

        ol_match = _MD_OL_RE.match(text)
        if ol_match and not para.is_heading:
            is_list = True
            text = _MD_OL_RE.sub('', text)
            list_indent_pt = 32  # 有序列表同样 2 字符缩进（与无序列表一致）

        # --- 应用格式修改到 run ---

        text = re.sub(r' {2,}', ' ', text).strip()

        if text != original_text or has_bold or is_list:
            para.text = text
            if para.runs:
                # P1-3 修复：多 run 段落——清理后的文本按原 run 文本长度比例重新分配，
                # 保留各 run 的格式信息（此前仅写 runs[0]、清空其余 run，丢失加粗等格式）
                if len(para.runs) > 1:
                    orig_len = sum(len(r.text or '') for r in para.runs)
                    if orig_len > 0:
                        allocated = 0
                        for ri, r in enumerate(para.runs):
                            if ri == len(para.runs) - 1:
                                r.text = text[allocated:]
                            else:
                                share = int(len(text) * len(r.text or '') / orig_len)
                                r.text = text[allocated:allocated + share]
                                allocated += share
                    else:
                        para.runs[0].text = text
                        for r in para.runs[1:]:
                            r.text = ""
                else:
                    para.runs[0].text = text
                    for r in para.runs[1:]:
                        r.text = ""

                if has_bold and not para.is_heading:
                    # 仅加粗 **..** 标记的片段，避免整段误加粗（CHK-C030 修复）
                    _segments = _reconstruct_bold_segments(raw_before_bold, para.text)
                    if len(_segments) > 1:
                        # 重建片段时继承原 run 的字体/字号，避免丢失字体（I20 修复）
                        _base_format = None
                        for _r in para.runs:
                            if _r.text and (_r.format.font_name or _r.format.font_size_pt):
                                _base_format = _r.format
                                break
                        _new_runs = []
                        for _t, _b in _segments:
                            if not _t:
                                continue
                            _nr = Run(index=len(_new_runs), text=_t,
                                      format=RunFormat(
                                          font_name=_base_format.font_name if _base_format else None,
                                          font_size_pt=_base_format.font_size_pt if _base_format else _body_size,
                                      ))
                            if _b:
                                _nr.format.bold = True
                            _new_runs.append(_nr)
                        para.runs = _new_runs
                    else:
                        # 单片段：按其自身 bold 标志处理——纯粗体段（**全段**）整段加粗；
                        # raw/cleaned 不匹配回退的单片段 bold=False 保持不加粗（I20 修复：
                        # 此前把回退也整段加粗，导致"加粗+链接/代码"段落整段变粗）
                        if _segments and _segments[0][1]:
                            for r in para.runs:
                                r.format.bold = True

                if is_list and list_indent_pt > 0 and not para.is_heading:
                    para.format.left_indent_pt = list_indent_pt

            changes += 1

    # 删除标记为移除的段落（倒序）
    if to_remove:
        sorted_remove = sorted(to_remove, reverse=True)
        for idx in sorted_remove:
            model.paragraphs.pop(idx)
        # 重新编号段落索引
        for i, p in enumerate(model.paragraphs):
            p.index = i
        # 调整表格的 insert_after_index（扣除被删除的段落数）
        removed_sorted = sorted(to_remove)  # 升序
        for orig_idx, tbl in table_insert_positions:
            if orig_idx < 0:
                tbl.insert_after_index = -1
            else:
                # P2-16 修复：仅统计严格位于插入锚点之前的删除（r < orig_idx），
                # 原实现 r <= orig_idx 会把"锚点本身被删"多算一次，导致索引偏移
                removed_before = sum(1 for r in removed_sorted if r < orig_idx)
                adjusted = orig_idx - removed_before
                # 确保不超过当前段落列表范围
                tbl.insert_after_index = min(adjusted, len(model.paragraphs) - 1)
        changes += 1  # 统一计为 1 次批量删除

    # === 第三步：内联标题分割 ===
    # 当标题和正文在同一段落中时自动拆分
    _split_inline_headings(model)

    return changes


def _split_inline_headings(model: DocumentModel) -> None:
    """内联标题分割：当标题和正文在同一段落中时自动拆分。

    标题段落中包含"。"且后面紧跟正文时，自动拆分为标题+正文两个段落
    - 例如："关于XX的通知。各有关单位：为贯彻落实..."
    → 标题: "关于XX的通知"
    → 正文: "各有关单位：为贯彻落实..."
    """
    # 正则匹配标题+正文在同一段落的情况
    # 模式：标题文本（以。或；结尾）+ 正文文本
    inline_pattern = re.compile(
        r'^(.{2,60}[。；])\s*(.{4,}.*)$', re.DOTALL
    )

    insertions = []
    for i, para in enumerate(model.paragraphs):
        text = para.text.strip()
        if not text or para.is_heading:
            continue

        match = inline_pattern.match(text)
        if match:
            title_text = match.group(1).strip()
            body_text = match.group(2).strip()

            # 确保标题文本确实像一个标题（包含标题关键词）
            title_keywords = [
                "关于", "通知", "请示", "报告", "函", "纪要", "决定", "通告", "公告",
                "的意见", "的方案", "的办法", "的规定", "的决定", "的通知"
            ]
            is_likely_title = any(kw in title_text for kw in title_keywords)
            # P2-7 修复：内联标题分割过于激进——增加两个约束避免误拆正文：
            # 1) 标题文本须以文种词结尾（如"...的通知/请示/报告"），而非仅"包含"关键词
            # 2) 标题文本长度 ≤ 30（公文标题一般不超过 30 字）
            _END_KW = ("通知", "请示", "报告", "函", "纪要", "决定", "通告", "公告",
                       "意见", "方案", "办法", "规定")
            ends_with_doc_kind = title_text.endswith(_END_KW)
            if is_likely_title and ends_with_doc_kind and 4 <= len(title_text) <= 30:
                insertions.append((i, title_text, body_text))

    # 执行拆分（从后往前，避免索引偏移）
    for i, title_text, body_text in reversed(insertions):
        # 创建标题段落
        title_para = Paragraph(
            index=i, text=title_text, is_heading=True, heading_level=0, role='title',
            runs=[Run(index=0, text=title_text, format=RunFormat(
                font_name='方正小标宋简体', font_size_pt=22,
            ))],
            format=ParagraphFormat(alignment='center', line_spacing_pt=30.0),
        )

        # 创建正文段落
        body_para = Paragraph(
            index=i + 1, text=body_text, is_heading=False, heading_level=None, role='body',
            runs=[Run(index=0, text=body_text, format=RunFormat(
                font_name='仿宋_GB2312', font_size_pt=16,
            ))],
            format=ParagraphFormat(
                alignment='justify', line_spacing_pt=30, first_line_indent_pt=32.0,
            ),
        )

        # 替换原段落为两个新段落
        model.paragraphs[i] = title_para
        model.paragraphs.insert(i + 1, body_para)

    # 重新编号
    for i, p in enumerate(model.paragraphs):
        p.index = i


# --- 附件标记正则 ---
RE_ATTACHMENT = re.compile(r'^\s*附件[：:1-9]?\s*(?:说明|清单|内容)?')


def _add_attachment_page_breaks(model: DocumentModel) -> None:
    """在附件标记段落前添加分页标记。

    检测 "附件"、"附件1"、"附件：" 等模式
    - 在附件前设置分页标记（通过 paragraph 前缀标记）
    - 附件标题和副标题保持原有格式
    """
    for i, para in enumerate(model.paragraphs):
        text = para.text.strip()
        if RE_ATTACHMENT.match(text):
            # 在段落文本前插入分页标记
            # generator 会识别这个标记并插入分页符
            if not para.text.startswith('\x0C'):
                para.text = '\x0C' + para.text


def _detect_md_table_regions(paragraphs: list) -> list[dict]:
    """
    检测段落列表中的 markdown 表格区域。
    返回每个表格的 header cells、data rows 和段落索引。
    """
    regions = []
    i = 0
    while i < len(paragraphs):
        text = paragraphs[i].text.strip() if paragraphs[i].text else ''
        # 检测表格起始：以 | 开头和结尾的行
        if _MD_TABLE_RE.match(text) and not _MD_TABLE_SEP_RE.match(text):
            # 找到表格区域的起点
            all_indices = [i]
            header_cells = [c.strip() for c in text.strip('|').split('|')]

            j = i + 1
            # 检查下一行是否是分隔行 |----|----|
            if j < len(paragraphs):
                next_text = paragraphs[j].text.strip() if paragraphs[j].text else ''
                if _MD_TABLE_SEP_RE.match(next_text):
                    all_indices.append(j)
                    j += 1

            # 收集数据行
            data_rows = []
            while j < len(paragraphs):
                row_text = paragraphs[j].text.strip() if paragraphs[j].text else ''
                if _MD_TABLE_RE.match(row_text) and not _MD_TABLE_SEP_RE.match(row_text):
                    all_indices.append(j)
                    cells = [c.strip() for c in row_text.strip('|').split('|')]
                    data_rows.append(cells)
                    j += 1
                else:
                    break

            if header_cells:
                regions.append({
                    'header': header_cells,
                    'rows': data_rows,
                    'all_indices': all_indices,
                    'insert_after': i - 1,  # 在表格前一个段落之后插入
                })

            i = j
        else:
            i += 1

    return regions


def _apply_heading_format(para, text: str, font: str, size: float,
                          align: str, bold: bool, line: float | None = None,
                          indent_pt: float | None = 0.0) -> None:
    """给段落应用标题格式（line：标题行距；indent_pt：首行缩进，按规则文种取值）。

    v2.26.2 修复：此前标题一律写 first_line_indent_pt=0（顶格），导致 optimize 的
    convert_markdown 路径把「## 一、」写成顶格，而 FIX 规则又把同级另一条修成 2em，
    出现同级标题缩进不一致。现由调用方按 rules 的 heading_N.first_line_indent 传入：
    法定公文 2em、非公文长文档 0，均自动跟随规则。
    """
    para.text = text
    para.format.alignment = align
    para.format.first_line_indent_pt = indent_pt
    if line:
        para.format.line_spacing_pt = float(line)
    if para.runs:
        para.runs[0].text = text
        # P2-4 修复：清空文本但保留格式会产生空 run，直接移除空 run 保留首个
        para.runs = [para.runs[0]]
        for r in para.runs:
            r.format.font_name = font
            r.format.font_size_pt = float(size)
            r.format.bold = bold if bold else None

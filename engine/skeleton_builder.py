# This file is part of the Official Document AI Assistant.
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""
Skeleton builder: 按 rules 的 skeleton.sections 生成"可复用长文档骨架" .docx。

适用对象：技术方案、实施方案、导则/指南等有固定章节结构、篇幅较长的非公文类文档。
产出结构（依据《项目技术文档格式规范》四、六、七章）：

    第 1 节  封面（文档编号 / 项目名称 / 文档名称 / 编制单位 / 编制日期，空行 3/4/6 控制间距）
    第 2 节  版本及发布时间 + 修订记录表（宋体五号、1.5 倍行距）
    第 3 节  目　录（TOC 域，层级不超过三级）
    第 4 节  正文骨架（第1章 … 第N章，每章附编写提示），页脚"第 X 页"

封面、目录、修订记录不显示页码；正文页脚显示"第 X 页"，单面右下角。
全部字号/行距/页边距取自规则配置段，因此 style-learn 模板或 --config-overrides
覆盖后重新生成的骨架会自动跟随。
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

from engine.utils.logger import logger

_ALIGN_MAP = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
    "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
}

# 封面占位符（可被 CLI 参数或调用方覆盖）
# ⚠️ 一律用中性占位，不得写入任何真实单位/项目名——这些默认值会印在所有
#    未传参用户的封面上（v2.21.1 前误为某具体项目名，属发布级缺陷）。
_PLACEHOLDER = {
    "doc_no": "XX-XXX-001",
    "project": "XX项目",
    "title": "XX项目技术方案",
    "unit": "编制单位：XX单位",
    "date": "",          # 空则用今天
    "version": "V1.0",
}


def _size_pt(value: Any, default: float) -> float:
    """'10.5pt' / 10.5 → 10.5"""
    if value is None:
        return default
    try:
        if isinstance(value, (int, float)):
            return float(value)
        return float(str(value).replace("pt", "").replace("磅", "").strip())
    except (TypeError, ValueError):
        return default


def _mm(value: Any, default: float) -> float:
    """'3.7cm' / '37mm' / 37 → mm"""
    if value is None:
        return default
    try:
        s = str(value).strip()
        if s.endswith("cm"):
            return float(s[:-2]) * 10
        if s.endswith("mm"):
            return float(s[:-2])
        return float(s)
    except (TypeError, ValueError):
        return default


def _indent_chars(value: Any, font_size: float) -> float:
    """'2em' → 2 字符；'21pt' → 21/font_size 字符；None → 0。"""
    if value is None:
        return 0.0
    s = str(value).strip()
    try:
        if s.endswith("em"):
            return float(s[:-2])
        if s.endswith("pt"):
            return round(float(s[:-2]) / font_size, 2) if font_size else 0.0
        return float(s)
    except (TypeError, ValueError):
        return 0.0


def _line_multiple(value: Any, default: float = 1.5) -> float:
    """'1.5倍' → 1.5；'1.5行' → 1.5；None → default"""
    if value is None:
        return default
    try:
        s = str(value)
        for suffix in ("倍", "行", "行距"):
            s = s.replace(suffix, "")
        return float(s.strip())
    except (TypeError, ValueError):
        return default


def _apply_line(pf, value: Any, default: float = 1.5) -> None:
    """按规则值设置行距：'30pt' → 固定值；'1.5倍' → 倍数（公文用前者，技术文档用后者）。"""
    if value is None:
        value = default
    s = str(value).strip()
    if s.endswith("pt"):
        try:
            pf.line_spacing = Pt(float(s[:-2]))
            return
        except (TypeError, ValueError):
            pass
    pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    pf.line_spacing = _line_multiple(s, default)


def _set_run(run, font: str, size_pt: float, bold: bool = False,
             color: str | None = None) -> None:
    """设置中英文字体（eastAsia 必须显式写，否则中文会回落到默认字体）。"""
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.name = font
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    for attr in ("w:eastAsia", "w:ascii", "w:hAnsi"):
        rfonts.set(qn(attr), font)
    if color:
        try:
            run.font.color.rgb = RGBColor.from_string(str(color).lstrip("#").upper())
        except (ValueError, TypeError):
            pass


def _para(doc, text: str = "", *, font: str = "宋体", size: float = 10.5,
          bold: bool = False, align: str | None = None,
          indent_chars: float = 0, line: Any = 1.5,
          space_before: float = 0, space_after: float = 0,
          color: str | None = None, style: str | None = None):
    p = doc.add_paragraph(style=style) if style else doc.add_paragraph()
    pf = p.paragraph_format
    _apply_line(pf, line)
    pf.space_before = Pt(space_before)
    pf.space_after = Pt(space_after)
    if align:
        p.alignment = _ALIGN_MAP.get(str(align).lower(), WD_ALIGN_PARAGRAPH.LEFT)
    if indent_chars:
        pf.first_line_indent = Pt(indent_chars * size)
    if text:
        _set_run(p.add_run(text), font, size, bold, color)
    else:
        # 空行也写入字体字号，保证行高可控
        _set_run(p.add_run(""), font, size, bold)
    return p


def _heading(doc, text: str, *, font: str, size: float, line: Any,
             align: str | None = None, space_before: float = 12,
             space_after: float = 6, level: int = 1, indent_chars: float = 0):
    """一级标题：套用 Heading 样式（供 Word 生成目录/导航），字体字号仍按规则显式指定。"""
    try:
        p = doc.add_paragraph(style=f"Heading {level}")
    except KeyError:
        p = doc.add_paragraph()
    pf = p.paragraph_format
    _apply_line(pf, line)
    pf.space_before = Pt(space_before)
    pf.space_after = Pt(space_after)
    pf.first_line_indent = Pt(indent_chars * size)
    if align:
        p.alignment = _ALIGN_MAP.get(str(align).lower(), WD_ALIGN_PARAGRAPH.LEFT)
    _set_run(p.add_run(text), font, size, True)
    return p


def _page_break(doc) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.add_run().add_break(WD_BREAK.PAGE)


def _set_page_number_footer(section, wrapped: bool = True,
                            font: str = "宋体", size_pt: float = 10.5,
                            align: str = "right") -> None:
    """页脚页码：正文用"第 X 页"（PAGE 域），居中或右对齐由调用方 paragraph 决定。"""
    footer = section.footer
    footer.is_linked_to_previous = False
    p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    p.alignment = _ALIGN_MAP.get(str(align).lower(), WD_ALIGN_PARAGRAPH.RIGHT)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    for run in list(p.runs):
        run._element.getparent().remove(run._element)
    if wrapped:
        _set_run(p.add_run("第 "), font, size_pt)
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), " PAGE ")
    inner = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    rfonts = OxmlElement("w:rFonts")
    for attr in ("w:eastAsia", "w:ascii", "w:hAnsi"):
        rfonts.set(qn(attr), font)
    rpr.append(rfonts)
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), str(int(round(size_pt * 2))))
    rpr.append(sz)
    inner.append(rpr)
    tnode = OxmlElement("w:t")
    tnode.text = "1"
    inner.append(tnode)
    fld.append(inner)
    p._p.append(fld)
    if wrapped:
        _set_run(p.add_run(" 页"), font, size_pt)


def _clear_footer(section) -> None:
    footer = section.footer
    footer.is_linked_to_previous = False
    for p in footer.paragraphs:
        for run in list(p.runs):
            run._element.getparent().remove(run._element)


def _add_toc_field(doc, font: str = "宋体", size: float = 10.5, line: Any = 1.5) -> None:
    """插入 TOC 域（Word 打开后按 F9 更新；层级不超过三级）。"""
    p = doc.add_paragraph()
    _apply_line(p.paragraph_format, line)
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p.paragraph_format.first_line_indent = Pt(2 * size)
    run = p.add_run()
    _set_run(run, font, size)

    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = r' TOC \o "1-3" \h \z \u '
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    placeholder = OxmlElement("w:t")
    placeholder.text = "（目录：在 Word 中右键选择“更新域”生成，层级不超过三级）"
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    for el in (fld_begin, instr, fld_sep, placeholder, fld_end):
        run._element.append(el)


_TCPR_AFTER_SHD = ("w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText",
                   "w:vAlign", "w:hideMark")


def _shade_cell(cell, fill: str) -> None:
    """设置单元格底纹；按 tcPr 的 schema 顺序插入，避免 Word 报"内容有问题"。"""
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(old)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    _insert_ordered(tc_pr, shd, _TCPR_ORDER)


# OOXML 子元素顺序（Word 对顺序敏感，乱序会报"内容有问题"）
_TBLPR_ORDER = ("w:tblStyle", "w:tblpPr", "w:tblOverlap", "w:bidiVisual",
                "w:tblStyleRowBandSize", "w:tblStyleColBandSize", "w:tblW", "w:jc",
                "w:tblCellSpacing", "w:tblInd", "w:tblBorders", "w:shd", "w:tblLayout",
                "w:tblCellMar", "w:tblLook", "w:tblCaption", "w:tblDescription")
_TCPR_ORDER = ("w:cnfStyle", "w:tcW", "w:gridSpan", "w:hMerge", "w:vMerge", "w:tcBorders",
               "w:shd", "w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText",
               "w:vAlign", "w:hideMark")
_TRPR_ORDER = ("w:cnfStyle", "w:divId", "w:gridBefore", "w:gridAfter", "w:wBefore",
               "w:wAfter", "w:cantSplit", "w:trHeight", "w:tblHeader",
               "w:tblCellSpacing", "w:jc", "w:hidden")


def _insert_ordered(parent, elem, order: tuple) -> None:
    """按 schema 顺序插入子元素：插到第一个"排序在它之后"的兄弟节点前面。"""
    tag = elem.tag.split("}")[-1]
    try:
        pos = order.index("w:" + tag)
    except ValueError:
        parent.append(elem)
        return
    later = set(order[pos + 1:])
    for child in list(parent):
        ctag = "w:" + child.tag.split("}")[-1] if "}" in child.tag else ""
        if ctag in later:
            child.addprevious(elem)
            return
    parent.append(elem)


def _set_table_props(table, margin_twips: int = 100) -> None:
    """表格属性：宽度 100%、单元格左右边距、全部单元格垂直居中、首行重复为表头。"""
    tbl_pr = table._tbl.tblPr
    # 表宽 100%（pct = 5000 表示 100%）
    for old in tbl_pr.findall(qn("w:tblW")):
        tbl_pr.remove(old)
    tbl_w = OxmlElement("w:tblW")
    tbl_w.set(qn("w:w"), "5000")
    tbl_w.set(qn("w:type"), "pct")
    _insert_ordered(tbl_pr, tbl_w, _TBLPR_ORDER)
    # 单元格边距
    for old in tbl_pr.findall(qn("w:tblCellMar")):
        tbl_pr.remove(old)
    mar = OxmlElement("w:tblCellMar")
    for side, val in (("top", 0), ("left", margin_twips),
                      ("bottom", 0), ("right", margin_twips)):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), str(val))
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    _insert_ordered(tbl_pr, mar, _TBLPR_ORDER)
    # 垂直居中
    for row in table.rows:
        for cell in row.cells:
            tc_pr = cell._tc.get_or_add_tcPr()
            for old in tc_pr.findall(qn("w:vAlign")):
                tc_pr.remove(old)
            va = OxmlElement("w:vAlign")
            va.set(qn("w:val"), "center")
            _insert_ordered(tc_pr, va, _TCPR_ORDER)
    # 首行跨页重复
    if table.rows:
        tr_pr = table.rows[0]._tr.get_or_add_trPr()
        if tr_pr.find(qn("w:tblHeader")) is None:
            th = OxmlElement("w:tblHeader")
            th.set(qn("w:val"), "true")
            _insert_ordered(tr_pr, th, _TRPR_ORDER)


def _make_table(doc, header: list[str], sample: list[str],
                font: str, size: float, fill: str,
                header_bold: bool = True, body_font: str | None = None,
                body_size: float | None = None, margin_twips: int = 100) -> None:
    """两行表格：表头（浅灰底、加粗居中）+ 一行示例（左对齐）。"""
    table = doc.add_table(rows=2, cols=len(header))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    _set_table_props(table, margin_twips=margin_twips)
    for ci, text in enumerate(header):
        cell = table.cell(0, ci)
        cell.text = ""
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _set_run(p.add_run(text), font, size, header_bold)
        if fill and str(fill).lower() not in ("none", "auto", ""):
            _shade_cell(cell, fill)
    for ci, text in enumerate(sample):
        cell = table.cell(1, ci)
        cell.text = ""
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        _set_run(p.add_run(text), body_font or font, body_size or size, False)


def build_skeleton_document(rules: dict, *, output: str | Path,
                            title: str | None = None,
                            project: str | None = None,
                            doc_no: str | None = None,
                            unit: str | None = None,
                            version: str | None = None,
                            with_hints: bool = True) -> Path:
    """按 rules 生成骨架 .docx 并返回路径。"""
    sections_cfg = ((rules.get("skeleton") or {}).get("sections")) or []
    if not sections_cfg:
        raise ValueError("规则中没有 skeleton.sections，无法生成骨架文档")

    page = rules.get("page_setup") or {}
    margins = page.get("margins") or {}
    body_cfg = rules.get("body") or {}
    title_cfg = rules.get("doc_title") or rules.get("title") or {}
    h1_cfg = rules.get("heading_1") or {}
    table_cfg = rules.get("table") or {}
    head_cfg = table_cfg.get("header") or {}

    body_font = body_cfg.get("font") or "宋体"
    body_size = _size_pt(body_cfg.get("size"), 10.5)
    body_line = body_cfg.get("line_spacing") or "1.5倍"
    title_line = title_cfg.get("line_spacing") or body_line
    h1_line = h1_cfg.get("line_spacing") or body_line
    indent_chars = _indent_chars(body_cfg.get("first_line_indent", "2em"), body_size)
    title_font = title_cfg.get("font") or "宋体"
    title_size = _size_pt(title_cfg.get("size"), 22)
    h1_font = h1_cfg.get("font") or body_font
    h1_size = _size_pt(h1_cfg.get("size"), 14)
    h1_indent = _indent_chars(h1_cfg.get("first_line_indent", 0), h1_size)
    head_font = head_cfg.get("font") or body_font
    head_size = _size_pt(head_cfg.get("size"), body_size)
    head_fill = str(head_cfg.get("fill") or "D9D9D9").lstrip("#")
    head_bold = bool(head_cfg.get("bold", True))
    body_tbl_cfg = table_cfg.get("body") or {}
    table_body_font = body_tbl_cfg.get("font") or body_font
    table_body_size = _size_pt(body_tbl_cfg.get("size"), head_size)
    cell_margin = (table_cfg.get("cell_margin") or {}).get("left", 100)
    try:
        cell_margin = int(float(str(cell_margin).replace("dxa", "").strip()))
    except (TypeError, ValueError):
        cell_margin = 100

    meta = dict(_PLACEHOLDER)
    if title:
        meta["title"] = title
    if project:
        meta["project"] = project
    if doc_no:
        meta["doc_no"] = doc_no
    if unit:
        meta["unit"] = unit if str(unit).startswith("编制单位") else f"编制单位：{unit}"
    if version:
        meta["version"] = version
    if not meta["date"]:
        today = date.today()
        meta["date"] = f"编制日期：{today.year}年{today.month}月{today.day}日"

    doc = Document()

    # --- 页面设置（封面节）---
    sec0 = doc.sections[0]
    sec0.page_width = Mm(_mm(page.get("paper_width_mm"), 210))
    sec0.page_height = Mm(_mm(page.get("paper_height_mm"), 297))
    sec0.top_margin = Mm(_mm(margins.get("top"), 37))
    sec0.bottom_margin = Mm(_mm(margins.get("bottom"), 35))
    sec0.left_margin = Mm(_mm(margins.get("left"), 28))
    sec0.right_margin = Mm(_mm(margins.get("right"), 26))
    sec0.header_distance = Mm(_mm(page.get("header_distance"), 15))
    sec0.footer_distance = Mm(_mm(page.get("footer_distance"), 17.5))

    # --- Normal 样式：宋体 + 五号，避免空段回落到 Calibri ---
    normal: Any = doc.styles["Normal"]
    normal.font.name = body_font
    normal.font.size = Pt(body_size)
    rpr = normal.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    for attr in ("w:eastAsia", "w:ascii", "w:hAnsi"):
        rfonts.set(qn(attr), body_font)

    # ============ 第 1 节：封面 ============
    _para(doc, f"文档编号：{meta['doc_no']}", font=body_font, size=14, bold=True,
          align="left", line=title_line)
    _para(doc, f"版本号：{meta['version']}", font=body_font, size=14, bold=True,
          align="left", line=title_line)
    for _ in range(3):
        _para(doc, "", font=title_font, size=title_size, align="center", line=title_line)
    _para(doc, meta["project"], font=title_font, size=title_size, bold=True,
          align="center", line=title_line)
    for _ in range(4):
        _para(doc, "", font=title_font, size=title_size, align="center", line=title_line)
    _para(doc, meta["title"], font=title_font, size=title_size, bold=True,
          align="center", line=title_line)
    for _ in range(6):
        _para(doc, "", font=title_font, size=title_size, align="center", line=title_line)
    _para(doc, meta["unit"], font=body_font, size=14, align="center", line=body_line)
    _para(doc, meta["date"], font=body_font, size=14, align="center", line=body_line)
    _clear_footer(sec0)

    # ============ 第 2 节：版本及发布时间 + 修订记录 ============
    sec1 = doc.add_section(WD_SECTION.NEW_PAGE)
    _heading(doc, "版本及发布时间", font=h1_font, size=h1_size, line=h1_line,
             space_before=0, space_after=6,
             indent_chars=h1_indent)
    _make_table(doc,
                ["版本号", "发布日期", "编制人", "审核人", "批准人"],
                [meta["version"], "", "", "", ""],
                head_font, head_size, head_fill, head_bold,
                table_body_font, table_body_size, cell_margin)
    _para(doc, "", font=body_font, size=body_size, line=body_line)
    _heading(doc, "修订记录", font=h1_font, size=h1_size, line=h1_line,
             space_before=0, space_after=6,
             indent_chars=h1_indent)
    _make_table(doc,
                ["版本号", "修订日期", "修订章节", "修订内容", "修订人"],
                [meta["version"], "", "", "初稿编制", ""],
                head_font, head_size, head_fill, head_bold,
                table_body_font, table_body_size, cell_margin)
    _clear_footer(sec1)

    # ============ 第 3 节：目录 ============
    sec2 = doc.add_section(WD_SECTION.NEW_PAGE)
    _heading(doc, "目　录", font=h1_font, size=h1_size, line=h1_line,
             align="center", space_before=0, space_after=6, indent_chars=h1_indent)
    _add_toc_field(doc, body_font, body_size, body_line)
    _clear_footer(sec2)

    # ============ 第 4 节：正文骨架 ============
    sec3 = doc.add_section(WD_SECTION.NEW_PAGE)
    pn_cfg = rules.get("page_number") or {}
    _set_page_number_footer(sec3, wrapped=True,
                            font=pn_cfg.get("font") or body_font,
                            size_pt=_size_pt(pn_cfg.get("size"), body_size),
                            align=pn_cfg.get("align") or "right")

    for idx, item in enumerate(sections_cfg, start=1):
        name = item.get("name") if isinstance(item, dict) else str(item)
        hint = (item.get("hint") if isinstance(item, dict) else "") or ""
        _heading(doc, f"第{idx}章 {name}", font=h1_font, size=h1_size,
                 line=h1_line, space_before=12, space_after=6,
                 indent_chars=h1_indent)
        if with_hints:
            text = f"（本章应包含：{hint}。编写完成后删除本提示行。）" if hint else \
                   "（本章内容编写完成后删除本提示行。）"
            _para(doc, text, font=body_font, size=body_size, line=body_line,
                  align="justify", indent_chars=indent_chars, color="808080")
        else:
            _para(doc, "", font=body_font, size=body_size, line=body_line,
                  align="justify", indent_chars=indent_chars)

    # 附录占位
    _heading(doc, "附录A 名词与缩略语", font=h1_font, size=h1_size,
             align="center", line=h1_line, space_before=12, space_after=6,
             indent_chars=h1_indent)
    if with_hints:
        _para(doc, "（附录标题按规范为宋体四号加粗居中；按需增删附录。）",
              font=body_font, size=body_size, line=body_line,
              align="justify", indent_chars=indent_chars, color="808080")

    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    logger.info(f"骨架文档已生成: {out}（{len(sections_cfg)} 章）")
    return out

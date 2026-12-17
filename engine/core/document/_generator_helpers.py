# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
"""
Generator helper functions: table and page number field creation.
Extracted from generator.py (tier-2 split).
"""
from __future__ import annotations
from docx import Document
from docx.document import Document as DocumentObject
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from engine.core.document._ppr import set_pPr_child

try:
    from engine.core.document.models import Paragraph, Run, Table as TableModel
except ImportError:
    from .models import Paragraph, Run, Table as TableModel

import lxml.etree as etree
from docx.shared import Pt, RGBColor
from engine.core.document.font_utils import (
    set_run_font, BODY_FONT,
    PAGE_NUMBER_FONT, PAGE_NUMBER_SIZE_PT,
)
from engine.utils.logger import logger as _gh_logger

logger = _gh_logger


def _smart_align_cell(cell_text: str, is_header: bool, col_idx: int, total_cols: int) -> str:
    """智能判断单元格对齐方式。

    规则：
    - 表头：居中
    - 序号列（第一列）：居中
    - 短文本（≤4字符）：居中
    - 数字内容（含小数、百分比）：右对齐
    - 其他：左对齐
    """
    text = cell_text.strip()
    if not text:
        return 'left'
    if is_header:
        return 'center'
    # 序号列居中（优先级最高，避免被数字规则覆盖）
    if col_idx == 0:
        return 'center'
    # 短文本居中
    if len(text) <= 4:
        return 'center'
    # 数字右对齐（含小数、百分比、逗号分隔数字）
    import re
    if re.match(r'^[\d.,%‰]+$', text):
        return 'right'
    return 'left'


def _write_cell_shd(cell, fill: str | None) -> None:
    """写入/清除单元格底色；None 表示未修改，必须保留源底纹。"""
    if fill is None:
        return
    tcPr = cell._tc.get_or_add_tcPr()
    shd = tcPr.find(qn('w:shd'))
    if not fill or str(fill).strip().lower() in ('none', 'auto', 'ffffff'):
        if shd is not None:
            tcPr.remove(shd)
        return
    if shd is None:
        shd = tcPr.makeelement(qn('w:shd'), {})
        tcPr.append(shd)
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), str(fill))


def _write_cell_valign(cell, valign: str | None) -> None:
    """写入单元格垂直对齐（w:vAlign）。valign 为空时不动。"""
    if not valign:
        return
    tcPr = cell._tc.get_or_add_tcPr()
    va = tcPr.find(qn('w:vAlign'))
    if va is None:
        va = tcPr.makeelement(qn('w:vAlign'), {})
        tcPr.append(va)
    va.set(qn('w:val'), str(valign))


# 公文表格默认表线：0.5 磅黑色实线（GB/T 9704 单色印制；带文号定稿表格实测均为 single/4/000000）
DEFAULT_TABLE_BORDER = {'val': 'single', 'sz': 4, 'color': '000000'}


def _write_table_borders(table, border: dict | None) -> None:
    """写出六边表线（w:tblBorders），直接格式覆盖表格样式。"""
    b = dict(border or DEFAULT_TABLE_BORDER)
    tblPr = table._tbl.tblPr
    if tblPr is None:
        tblPr = table._tbl._add_tblPr()
    old = tblPr.find(qn('w:tblBorders'))
    if old is not None:
        tblPr.remove(old)
    borders = tblPr.makeelement(qn('w:tblBorders'), {})
    for edge in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
        el = borders.makeelement(qn(f'w:{edge}'), {
            qn('w:val'): str(b.get('val', 'single')),
            qn('w:sz'): str(int(b.get('sz', 4))),
            qn('w:space'): '0',
            qn('w:color'): str(b.get('color', '000000')).upper().replace('#', ''),
        })
        borders.append(el)
    tblPr.append(borders)


def _write_table_header_repeat(table, enabled: bool | None) -> None:
    """首行重复表头（w:tblHeader），跨页时自动重复标题行。"""
    if not enabled or not table.rows:
        return
    trPr = table.rows[0]._tr.get_or_add_trPr()
    if trPr.find(qn('w:tblHeader')) is None:
        trPr.append(trPr.makeelement(qn('w:tblHeader'), {}))


def _write_table_width(table, width_pct: float | None, alignment: str | None) -> None:
    """表宽（百分比）与表格对齐（w:tblW pct / w:jc）。"""
    if width_pct is None and not alignment:
        return
    tblPr = table._tbl.tblPr
    if tblPr is None:
        tblPr = table._tbl._add_tblPr()
    if width_pct:
        tw = tblPr.find(qn('w:tblW'))
        if tw is None:
            tw = tblPr.makeelement(qn('w:tblW'), {})
            tblPr.insert(0, tw)
        tw.set(qn('w:w'), str(int(round(float(width_pct) * 50))))
        tw.set(qn('w:type'), 'pct')
    if alignment:
        jc = tblPr.find(qn('w:jc'))
        if jc is None:
            jc = tblPr.makeelement(qn('w:jc'), {})
            tblPr.append(jc)
        jc.set(qn('w:val'), str(alignment))


# ---------------------------------------------------------------------------
# 表格列宽自适应分配（md2docx 与 generate_docx 两条渲染路径共用）
#
# 历史缺陷：两条建表路径都只设"表宽百分比"，从不设各列宽度 → python-docx 默认
# 等分。6 列表格中"任务名称"与"序号"同宽，长任务名被迫逐字竖排、行高爆炸。
# 本工具按"表头意图 + 各列内容长度"分配列宽，长文本列（名称/内容/任务）获得
# 大部分余量，短字段列（序号/层级/编号）收窄。
# ---------------------------------------------------------------------------
def _display_width(s: str) -> float:
    """按显示宽度估算字符数：中文/全角记 1，ASCII 记 0.55。"""
    w = 0.0
    for ch in (s or ""):
        w += 1.0 if ord(ch) > 0x2E80 else 0.55
    return w


_COL_KEYWORD_FACTOR = (
    ("名称", 2.6), ("内容", 2.6), ("任务", 2.4), ("事项", 2.2), ("项目", 2.0),
    ("说明", 1.8), ("情况", 1.6), ("备注", 1.4),
    ("序号", 0.4), ("层级", 0.5), ("级别", 0.5),
)


def compute_col_widths_cm(header: list[str], rows: list[list[str]], total_cm: float) -> list[float]:
    """按表头意图 + 各列内容长度为表格分配列宽（cm），合计 = total_cm。"""
    n = len(header)
    if n == 0:
        return []
    char_cm = 0.49   # 14pt 中文字宽约 0.49cm
    pad_cm = 0.42    # 单元格左右边距（108+108 twips ≈ 0.38cm）+ 缓冲
    mins: list[float] = []
    weights: list[float] = []
    for c in range(n):
        hdr = header[c] or ""
        hdr_w = _display_width(hdr)
        max_w = hdr_w
        for r in rows:
            if c < len(r):
                max_w = max(max_w, _display_width(r[c] or ""))
        base = min(max(hdr_w, max_w), 12.0)  # 封顶 12 字，避免单条超长文本独吞
        factor = 1.0
        for kw, kw_f in _COL_KEYWORD_FACTOR:
            if kw in hdr:
                factor = kw_f
                break
        weights.append(max(base * factor, 0.3))
        min_cm = max(1.2, min(hdr_w, 2.0) * char_cm + pad_cm)  # 表头最多按 2 字折算
        mins.append(min_cm)
    total_min = sum(mins)
    if total_min >= total_cm:
        f = total_cm / total_min
        return [m * f for m in mins]
    remaining = total_cm - total_min
    wsum = sum(weights) or 1.0
    return [mins[i] + remaining * (weights[i] / wsum) for i in range(n)]


def apply_table_column_widths(table, widths_cm: list[float]) -> None:
    """把列宽（cm）写入 tblGrid / 各单元格 tcW；固定布局 + 表居中 + 行不跨页断裂。"""
    if not widths_cm:
        return
    from docx.enum.table import WD_TABLE_ALIGNMENT
    try:
        table.autofit = False
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
    except Exception:
        pass
    tblPr = table._tbl.tblPr
    if tblPr is None:
        tblPr = table._tbl._add_tblPr()
    layout = tblPr.find(qn("w:tblLayout"))
    if layout is None:
        layout = OxmlElement("w:tblLayout")
        tblPr.append(layout)
    layout.set(qn("w:type"), "fixed")
    grid = table._tbl.find(qn("w:tblGrid"))
    if grid is None:
        grid = OxmlElement("w:tblGrid")
        table._tbl.insert(1, grid)
    gridcols = grid.findall(qn("w:gridCol"))
    for i, wcm in enumerate(widths_cm):
        twips = str(int(round(wcm / 2.54 * 1440)))
        if i < len(gridcols):
            gridcols[i].set(qn("w:w"), twips)
        else:
            gc = OxmlElement("w:gridCol")
            gc.set(qn("w:w"), twips)
            grid.append(gc)
    for row in table.rows:
        for i, cell in enumerate(row.cells):
            if i >= len(widths_cm):
                continue
            tcPr = cell._tc.get_or_add_tcPr()
            tcW = tcPr.find(qn("w:tcW"))
            if tcW is None:
                tcW = OxmlElement("w:tcW")
                tcPr.append(tcW)
            tcW.set(qn("w:w"), str(int(round(widths_cm[i] / 2.54 * 1440))))
            tcW.set(qn("w:type"), "dxa")
    for row in table.rows:
        trPr = row._tr.get_or_add_trPr()
        if trPr.find(qn("w:cantSplit")) is None:
            trPr.append(OxmlElement("w:cantSplit"))


def autofit_table_columns(doc, table, header: list[str], rows: list[list[str]]) -> None:
    """按当前 section 版心宽度，自动为表格分配并应用列宽。"""
    try:
        sec = doc.sections[0]
        avail_cm = (sec.page_width / 360000.0
                    - sec.left_margin / 360000.0 - sec.right_margin / 360000.0)
        if avail_cm <= 0:
            return
        widths = compute_col_widths_cm(header, rows, avail_cm)
        apply_table_column_widths(table, widths)
    except Exception as e:
        logger.warning(f"autofit_table_columns 失败，保留默认列宽: {e}")


def _write_table_props(table, table_model: TableModel, *, include_borders: bool = True) -> None:
    """把 Table 模型上的表格级样式（表线/表宽/对齐/表头重复/垂直对齐）写回 docx。

    模型字段为 None 表示"源文档未解析到 / 未修改"，此时不写，保留原貌。
    """
    try:
        if include_borders:
            _write_table_borders(table, getattr(table_model, 'border', None))
        _write_table_width(table, getattr(table_model, 'width_pct', None),
                           getattr(table_model, 'alignment', None))
        _write_table_header_repeat(table, getattr(table_model, 'header_repeat', None))
        valign = getattr(table_model, 'valign', None)
        if valign:
            for row in table.rows:
                for cell in row.cells:
                    _write_cell_valign(cell, valign)
    except Exception as e:
        logger.warning(f"Failed to write table props: {e}")


def _write_table_cell_mar(table, cell_margin: dict | None) -> None:
    """写入表格单元格边距（w:tblCellMar，twips）。"""
    if not cell_margin:
        return
    tblPr = table._tbl.tblPr
    if tblPr is None:
        tblPr = table._tbl._add_tblPr()
    cell_mar = tblPr.find(qn('w:tblCellMar'))
    if cell_mar is None:
        cell_mar = tblPr.makeelement(qn('w:tblCellMar'), {})
        tblPr.append(cell_mar)
    for edge in ('top', 'left', 'bottom', 'right'):
        val = cell_margin.get(edge)
        if val is None:
            continue
        el = cell_mar.find(qn('w:' + edge))
        if el is None:
            el = cell_mar.makeelement(qn('w:' + edge), {})
            cell_mar.append(el)
        el.set(qn('w:w'), str(int(val)))
        el.set(qn('w:type'), 'dxa')


def _update_table_content(table, table_model: TableModel):
    """更新已有表格的单元格内容（带智能对齐）。"""
    # 预检必须在任何写入前完成：超链接、绘图、换行、域等复杂 run 不能静默删成纯文本。
    for cell_model in table_model.cells:
        if not cell_model.paragraphs:
            continue
        try:
            cell = table.cell(cell_model.row, cell_model.col)
        except Exception as e:
            raise ValueError(f"无法定位表格单元格 ({cell_model.row},{cell_model.col})，拒绝更新") from e
        for p_idx, para_model in enumerate(cell_model.paragraphs):
            if p_idx >= len(cell.paragraphs):
                continue
            p_el = cell.paragraphs[p_idx]._element
            for child in p_el:
                if child.tag == qn('w:pPr'):
                    continue
                if child.tag != qn('w:r') or any(
                        sub.tag not in (qn('w:rPr'), qn('w:t')) for sub in child):
                    raise ValueError(
                        f"表格单元格 ({cell_model.row},{cell_model.col}) 含复杂 run，"
                        "当前模型无法保真，已拒绝更新")
    total_cols = len(table.columns) if hasattr(table, 'columns') else 0
    # V2.3：写出单元格边距（供表格样式修复）
    _write_table_cell_mar(table, getattr(table_model, 'cell_margin', None))
    # v2.18：表格级样式（表线/表宽/对齐/表头重复/垂直对齐）
    _write_table_props(table, table_model, include_borders=getattr(table_model, 'border', None) is not None)
    for cell_model in table_model.cells:
        try:
            cell = table.cell(cell_model.row, cell_model.col)
            # V2.3：写出表头底色（供表格样式修复；fill 为 None 时清除已有底色）
            _write_cell_shd(cell, cell_model.fill)
            # v2.18：单元格垂直对齐
            _write_cell_valign(cell, getattr(cell_model, 'valign', None))
            # 更新单元格中的段落内容
            if cell_model.paragraphs:
                for p_idx, para_model in enumerate(cell_model.paragraphs):
                    if p_idx < len(cell.paragraphs):
                        # 替换已有段落
                        para = cell.paragraphs[p_idx]
                        # 清除旧 runs
                        for run in list(para.runs):
                            run._element.getparent().remove(run._element)
                        # 添加新 runs
                        _add_runs_to_paragraph(para, para_model)
                        # 更新段落格式（缩进、行距、对齐等）
                        _update_pPr(para._element, para_model)
                    else:
                        # 添加新段落
                        para = cell.add_paragraph()
                        _add_runs_to_paragraph(para, para_model)
                        _apply_paragraph_format(para, para_model)
            elif cell_model.text:
                # 没有详细段落信息，直接设置文本
                if cell.paragraphs:
                    para = cell.paragraphs[0]
                    for run in list(para.runs):
                        run._element.getparent().remove(run._element)
                    run = para.add_run(cell_model.text)
                    set_run_font(run, BODY_FONT)
                    # 智能对齐
                    is_header = cell_model.row == 0
                    align = _smart_align_cell(cell_model.text, is_header, cell_model.col, total_cols)
                    para.alignment = {'left': WD_ALIGN_PARAGRAPH.LEFT, 'center': WD_ALIGN_PARAGRAPH.CENTER,
                                      'right': WD_ALIGN_PARAGRAPH.RIGHT}.get(align, WD_ALIGN_PARAGRAPH.LEFT)
        except Exception as e:
            logger.warning(f"Failed to update table cell ({cell_model.row},{cell_model.col}): {e}")


def _add_table(doc: DocumentObject, table_model: TableModel):
    """在文档中添加一个新表格，按 insert_after_index 定位到正确位置。"""
    try:
        rows = max(1, table_model.rows)
        cols = max(1, table_model.cols)
        table = doc.add_table(rows=rows, cols=cols)

        # 按 insert_after_index 移动表格到正确位置
        insert_idx = getattr(table_model, 'insert_after_index', -1)
        if insert_idx >= 0:
            body = doc.element.body
            para_count = 0
            target_elem = None
            for child in body:
                tag = etree.QName(child.tag).localname if child.tag else ''
                if tag == 'p':
                    if para_count == insert_idx:
                        target_elem = child
                        break
                    para_count += 1
            if target_elem is not None:
                tbl_elem = table._tbl
                body.remove(tbl_elem)
                target_elem.addnext(tbl_elem)

        # v2.18：表线 —— 公文表格用 0.5 磅黑色实线（旧版误用虚线 dashed；带文号定稿表格
        # 全部为 single/4/000000，GB/T 9704 亦要求单色印制）。模型带 border 时以模型为准。
        _write_table_props(table, table_model)

        # V2.3：写出单元格边距（供表格样式修复）
        _write_table_cell_mar(table, getattr(table_model, 'cell_margin', None))

        # 智能对齐：表头行居中加粗，数据行按内容类型对齐
        total_cols = max(1, table_model.cols)
        for cell_model in table_model.cells:
            try:
                cell = table.cell(cell_model.row, cell_model.col)
                # V2.3：写出表头底色（fill 为 None 时清除）
                _write_cell_shd(cell, cell_model.fill)
                _write_cell_valign(cell, getattr(cell_model, 'valign', None)
                                   or getattr(table_model, 'valign', None))
                # 清除默认段落
                for para in cell.paragraphs:
                    for run in list(para.runs):
                        run._element.getparent().remove(run._element)

                if cell_model.paragraphs:
                    for p_idx, para_model in enumerate(cell_model.paragraphs):
                        if p_idx < len(cell.paragraphs):
                            para = cell.paragraphs[p_idx]
                            _add_runs_to_paragraph(para, para_model)
                            _update_pPr(para._element, para_model)
                        else:
                            para = cell.add_paragraph()
                            _add_runs_to_paragraph(para, para_model)
                            _apply_paragraph_format(para, para_model)
                    # 智能对齐（表头居中加粗，数据行按内容类型）
                    is_header = cell_model.row == 0
                    cell_text = cell_model.text or (cell_model.paragraphs[0].text if cell_model.paragraphs else '')
                    align = _smart_align_cell(cell_text, is_header, cell_model.col, total_cols)
                    align_map = {'left': WD_ALIGN_PARAGRAPH.LEFT,
                                 'center': WD_ALIGN_PARAGRAPH.CENTER, 'right': WD_ALIGN_PARAGRAPH.RIGHT}
                    for para in cell.paragraphs:
                        para.alignment = align_map.get(align, WD_ALIGN_PARAGRAPH.LEFT)
                    if is_header:
                        for para in cell.paragraphs:
                            for run in para.runs:
                                run.bold = True
                elif cell_model.text:
                    if cell.paragraphs:
                        run = cell.paragraphs[0].add_run(cell_model.text)
                        set_run_font(run, BODY_FONT)
                        # 智能对齐
                        is_header = cell_model.row == 0
                        align = _smart_align_cell(cell_model.text, is_header, cell_model.col, total_cols)
                        align_map = {'left': WD_ALIGN_PARAGRAPH.LEFT,
                                     'center': WD_ALIGN_PARAGRAPH.CENTER, 'right': WD_ALIGN_PARAGRAPH.RIGHT}
                        cell.paragraphs[0].alignment = align_map.get(align, WD_ALIGN_PARAGRAPH.LEFT)
                        if is_header:
                            run.bold = True
            except Exception as e:
                logger.warning(f"Failed to write table cell ({cell_model.row},{cell_model.col}): {e}")

        # v2.36.2：按内容自适应分配列宽（此前从不设列宽→python-docx 默认等分，
        # 长文本列被压到逐字竖排）。与 md2docx 路径共用同一算法。
        try:
            _hdr = [""] * cols
            _rows_data: list[list[str]] = []
            for _cm in table_model.cells:
                if _cm.row == 0:
                    if _cm.col < cols:
                        _hdr[_cm.col] = _cm.text or ""
            _by_row: dict[int, dict[int, str]] = {}
            for _cm in table_model.cells:
                if _cm.row >= 1:
                    _by_row.setdefault(_cm.row, {})[_cm.col] = _cm.text or ""
            for _r in sorted(_by_row):
                _rows_data.append([_by_row[_r].get(_c, "") for _c in range(cols)])
            autofit_table_columns(doc, table, _hdr, _rows_data)
        except Exception as e:
            logger.warning(f"表格列宽分配失败: {e}")

        logger.debug(f"Added table: {rows}x{cols}")
    except Exception:
        logger.exception("Failed to add table")


def _add_page_number_field(para, para_model: Paragraph) -> None:
    """
    在段落中写入 Word 页码域代码（{ PAGE } / { NUMPAGES }）。
    使用 Word XML 域代码实现动态页码，而非静态文本。

    支持格式：
    - "{PAGE}" → 当前页码
    - "{NUMPAGES}" → 总页数
    - 可包含前缀后缀，如 "- {PAGE} -" 或 "第 {PAGE} 页 共 {NUMPAGES} 页"
    """
    run_text = para_model.text if para_model.text else "{PAGE}"

    # 模型文本里没有占位符时补一个：否则本轮生成的页码域会被降级成静态文字
    # （如"第  页"），文档再被解析时 has_page_number 就变成 False，
    # 往返一次动态页码就丢了（v2.21.1 修复，CHK-HEUR-004 误报）。
    import re as _re
    if '{PAGE}' not in run_text and '{NUMPAGES}' not in run_text:
        m0 = _re.search(r'第\s*\d*\s*页', run_text)
        if m0:
            run_text = run_text[:m0.start()] + '第 {PAGE} 页' + run_text[m0.end():]
        elif run_text.strip():
            run_text = run_text.rstrip() + ' {PAGE}'
        else:
            run_text = '{PAGE}'

    # 页码字体/字号：优先沿用该页脚段落自己的 run 格式，取不到再退回 GB/T 9704 默认。
    # 不能一律硬编码 14pt——导则/技术方案等长文档的页码是五号(10.5pt)，
    # 写死 14pt 会让「工具生成的文档」自己过不了自己的字号检查（v2.21.1 修复）。
    _fmt_run = next((r for r in para_model.runs if (r.text or "").strip()), None)
    _pn_font = (getattr(_fmt_run.format, "font_name", None) if _fmt_run else None) or PAGE_NUMBER_FONT
    _pn_size = (getattr(_fmt_run.format, "font_size_pt", None) if _fmt_run else None) or PAGE_NUMBER_SIZE_PT
    _pn_half_pt = str(int(round(float(_pn_size) * 2)))

    # 构建标准 Word 页码域 XML
    # 格式: 文本 + PAGE域 + 文本 + NUMPAGES域 + 文本
    parts = []
    import re
    # 拆分文本中的 {PAGE} 和 {NUMPAGES} 占位符
    remaining = run_text
    while remaining:
        m = re.search(r'\{PAGE\}|\{NUMPAGES\}', remaining)
        if not m:
            if remaining.strip():
                parts.append(('text', remaining))
            break

        # 前置文本
        prefix = remaining[:m.start()]
        if prefix.strip():
            parts.append(('text', prefix))

        # 域代码
        parts.append(('field', m.group()))
        remaining = remaining[m.end():]

    # 写入 Word XML
    for part_type, content in parts:
        if part_type == 'text':
            run_el = OxmlElement('w:r')
            rPr = OxmlElement('w:rPr')
            rFonts = OxmlElement('w:rFonts')
            # P2-5 修复：页码字体按 GB/T 9704 规范（宋体 14pt），改用 font_utils 常量
            # 而非散落的字符串字面量，保证与其它页码注入路径一致
            rFonts.set(qn('w:eastAsia'), _pn_font)
            rFonts.set(qn('w:ascii'), PAGE_NUMBER_FONT)
            rFonts.set(qn('w:hAnsi'), PAGE_NUMBER_FONT)
            rPr.append(rFonts)
            sz = OxmlElement('w:sz')
            sz.set(qn('w:val'), _pn_half_pt)
            rPr.append(sz)
            run_el.append(rPr)
            t = OxmlElement('w:t')
            t.set(qn('xml:space'), 'preserve')
            t.text = content
            run_el.append(t)
            para._element.append(run_el)
        elif part_type == 'field':
            # 创建 fldChar begin
            fld_begin = OxmlElement('w:r')
            fldChar_begin = OxmlElement('w:fldChar')
            fldChar_begin.set(qn('w:fldCharType'), 'begin')
            fld_begin.append(fldChar_begin)
            para._element.append(fld_begin)

            # 创建 instrText (域代码指令)
            instr = OxmlElement('w:r')
            rPr_instr = OxmlElement('w:rPr')
            rFonts_instr = OxmlElement('w:rFonts')
            rFonts_instr.set(qn('w:eastAsia'), _pn_font)
            rFonts_instr.set(qn('w:ascii'), PAGE_NUMBER_FONT)
            rFonts_instr.set(qn('w:hAnsi'), PAGE_NUMBER_FONT)
            rPr_instr.append(rFonts_instr)
            sz_instr = OxmlElement('w:sz')
            sz_instr.set(qn('w:val'), _pn_half_pt)
            rPr_instr.append(sz_instr)
            instr.append(rPr_instr)
            instrText = OxmlElement('w:instrText')
            instrText.set(qn('xml:space'), 'preserve')
            field_name = content[1:-1]  # Remove { } → PAGE or NUMPAGES
            instrText.text = f' {field_name} '
            instr.append(instrText)
            para._element.append(instr)

            # 创建 fldChar separate
            fld_sep = OxmlElement('w:r')
            fldChar_sep = OxmlElement('w:fldChar')
            fldChar_sep.set(qn('w:fldCharType'), 'separate')
            fld_sep.append(fldChar_sep)
            para._element.append(fld_sep)

            # 创建默认显示值
            fld_default = OxmlElement('w:r')
            rPr_def = OxmlElement('w:rPr')
            rFonts_def = OxmlElement('w:rFonts')
            # P1-10 修复：页码默认显示值字体改用 PAGE_NUMBER_FONT 常量，不再硬编码 '宋体'
            rFonts_def.set(qn('w:eastAsia'), _pn_font)
            rFonts_def.set(qn('w:ascii'), PAGE_NUMBER_FONT)
            rFonts_def.set(qn('w:hAnsi'), PAGE_NUMBER_FONT)
            rPr_def.append(rFonts_def)
            sz_def = OxmlElement('w:sz')
            sz_def.set(qn('w:val'), _pn_half_pt)
            rPr_def.append(sz_def)
            fld_default.append(rPr_def)
            t_def = OxmlElement('w:t')
            t_def.set(qn('xml:space'), 'preserve')
            t_def.text = '1'  # 默认显示值
            fld_default.append(t_def)
            para._element.append(fld_default)

            # 创建 fldChar end
            fld_end = OxmlElement('w:r')
            fldChar_end = OxmlElement('w:fldChar')
            fldChar_end.set(qn('w:fldCharType'), 'end')
            fld_end.append(fldChar_end)
            para._element.append(fld_end)


def _update_pPr(p_element, para_model: Paragraph):
    """更新 <w:p> 元素的 <w:pPr> 段落属性。
    关键原则：model 有值才替换，None 保留原文档格式不删除。"""
    fmt = para_model.format

    # 获取或创建 pPr
    pPr = p_element.find(qn('w:pPr'))
    if pPr is None:
        pPr = OxmlElement('w:pPr')
        p_element.insert(0, pPr)

    # 段前分页（--- 附件分页）：model 有 page_break 时写入/移除 w:pageBreakBefore
    if getattr(para_model, 'page_break', False):
        if pPr.find(qn('w:pageBreakBefore')) is None:
            set_pPr_child(pPr, OxmlElement('w:pageBreakBefore'))
    else:
        pb = pPr.find(qn('w:pageBreakBefore'))
        if pb is not None:
            pPr.remove(pb)

    # 对齐方式：仅当 model 有值时替换
    if fmt.alignment:
        jc = pPr.find(qn('w:jc'))
        if jc is not None:
            pPr.remove(jc)
        jc = OxmlElement('w:jc')
        alignment_map = {
            "left": "left", "center": "center",
            "right": "right", "justify": "both",
        }
        jc.set(qn('w:val'), alignment_map.get(fmt.alignment, "left"))
        set_pPr_child(pPr, jc)

    # 缩进：仅当 model 有值时替换，否则保留原文档缩进
    has_indent = (fmt.first_line_indent_pt is not None or
                  fmt.left_indent_pt is not None or
                  fmt.right_indent_pt is not None)
    if has_indent:
        ind = pPr.find(qn('w:ind'))
        if ind is not None:
            pPr.remove(ind)
        ind = OxmlElement('w:ind')
        if fmt.first_line_indent_pt is not None:
            ind.set(qn('w:firstLine'), str(int(fmt.first_line_indent_pt * 20)))
            _font_size = 16.0
            if para_model.runs and para_model.runs[0].format.font_size_pt:
                _font_size = para_model.runs[0].format.font_size_pt
            chars = int(round(fmt.first_line_indent_pt / _font_size * 100))
            if chars > 0:
                ind.set(qn('w:firstLineChars'), str(chars))
        if fmt.left_indent_pt is not None:
            ind.set(qn('w:left'), str(int(fmt.left_indent_pt * 20)))
        if fmt.right_indent_pt is not None:
            ind.set(qn('w:right'), str(int(fmt.right_indent_pt * 20)))
        set_pPr_child(pPr, ind)

    # v2.36.3：落款区防拆页——署名段与下段同页（避免署名首行落在上页、其余落款翻页）。
    # 落款段一律写 keepNext；其余段仅在 model 显式指定时写。
    _rn = getattr(para_model, 'role', None)
    _kp = True if _rn == 'signature' else getattr(fmt, 'keep_with_next', None)
    if _kp is not None:
        _cur = pPr.find(qn('w:keepNext'))
        if _kp:
            if _cur is None:
                set_pPr_child(pPr, OxmlElement('w:keepNext'))
        elif _cur is not None:
            pPr.remove(_cur)

    # 行距：仅当 model 有值时替换，否则保留原文档行距
    has_spacing = (fmt.line_spacing_pt is not None or
                   fmt.space_before_pt is not None or
                   fmt.space_after_pt is not None)
    if has_spacing:
        spacing = pPr.find(qn('w:spacing'))
        if spacing is not None:
            pPr.remove(spacing)
        spacing = OxmlElement('w:spacing')
        if fmt.line_spacing_pt is not None:
            spacing_pt = max(6, min(200, fmt.line_spacing_pt))
            rule = fmt.line_spacing_rule or "exact"
            if rule == "multiple":
                line_val = int(round(spacing_pt / 16 * 240))
                spacing.set(qn('w:line'), str(line_val))
                spacing.set(qn('w:lineRule'), 'auto')
            elif rule == "atLeast":
                spacing.set(qn('w:line'), str(int(spacing_pt * 20)))
                spacing.set(qn('w:lineRule'), 'atLeast')
            else:
                spacing.set(qn('w:line'), str(int(spacing_pt * 20)))
                spacing.set(qn('w:lineRule'), 'exact')
        if fmt.space_before_pt is not None:
            spacing.set(qn('w:before'), str(int(fmt.space_before_pt * 20)))
        if fmt.space_after_pt is not None:
            spacing.set(qn('w:after'), str(int(fmt.space_after_pt * 20)))
        set_pPr_child(pPr, spacing)


def _add_runs_to_paragraph(para, para_model: Paragraph):
    """使用 python-docx API 向段落添加 runs。"""
    if para_model.runs:
        for run_model in para_model.runs:
            run = para.add_run(run_model.text)
            _apply_run_format(run, run_model)
    else:
        if para_model.text:
            run = para.add_run(para_model.text)
            # 优先使用段落 format 中的 font_name，fallback 到 BODY_FONT
            fmt_font = None
            if para_model.runs and para_model.runs[0].format:
                fmt_font = para_model.runs[0].format.font_name
            if not fmt_font and para_model.format:
                fmt_font = getattr(para_model.format, 'font_name', None)
            set_run_font(run, fmt_font or BODY_FONT)


def _apply_paragraph_format(para, para_model: Paragraph):
    """Apply formatting to a paragraph using python-docx API."""
    pf = para.paragraph_format
    fmt = para_model.format

    # 段前分页（--- 附件分页标记）
    if getattr(para_model, "page_break", False):
        pf.page_break_before = True

    # Alignment
    if fmt.alignment:
        alignment_map = {
            "left": WD_ALIGN_PARAGRAPH.LEFT,
            "center": WD_ALIGN_PARAGRAPH.CENTER,
            "right": WD_ALIGN_PARAGRAPH.RIGHT,
            "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
        }
        para.alignment = alignment_map.get(fmt.alignment, WD_ALIGN_PARAGRAPH.LEFT)

    # Indentation
    if fmt.first_line_indent_pt is not None:
        pf.first_line_indent = Pt(fmt.first_line_indent_pt)
    if fmt.left_indent_pt is not None:
        pf.left_indent = Pt(fmt.left_indent_pt)
    if fmt.right_indent_pt is not None:
        pf.right_indent = Pt(fmt.right_indent_pt)

    # v2.36.2：与下段同页（落款区防拆页）——署名段一律 keepNext
    if getattr(para_model, 'role', None) == 'signature':
        pf.keep_with_next = True
    elif getattr(fmt, "keep_with_next", None) is not None:
        pf.keep_with_next = bool(fmt.keep_with_next)

    # Spacing
    if fmt.space_before_pt is not None:
        pf.space_before = Pt(fmt.space_before_pt)
    if fmt.space_after_pt is not None:
        pf.space_after = Pt(fmt.space_after_pt)

    # Line spacing
    if fmt.line_spacing_pt is not None:
        spacing_pt = max(6, min(200, fmt.line_spacing_pt))
        rule = fmt.line_spacing_rule or "exact"
        if rule == "multiple":
            multiple = spacing_pt / 16.0
            pf.line_spacing = multiple
            pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        elif rule == "atLeast":
            pf.line_spacing = Pt(spacing_pt)
            pf.line_spacing_rule = WD_LINE_SPACING.AT_LEAST
        else:
            pf.line_spacing = Pt(spacing_pt)
            pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY


def _apply_run_format(run, run_model: Run):
    """
    Apply formatting to a run.
    使用 font_utils.set_run_font 统一处理中文字体。
    """
    fmt = run_model.format

    # === 字体设置（统一入口） ===
    if fmt.font_name:
        set_run_font(run, fmt.font_name)
    else:
        set_run_font(run, BODY_FONT)

    # === 字号 ===
    if fmt.font_size_pt is not None:
        run.font.size = Pt(fmt.font_size_pt)

    # === 样式 ===
    if fmt.bold is not None:
        run.font.bold = fmt.bold
    if fmt.italic is not None:
        run.font.italic = fmt.italic
    if fmt.underline is not None:
        run.font.underline = fmt.underline
    if fmt.strikethrough is not None:
        # True 设置删除线 / False 显式清除已有删除线（避免 strikethrough=False 时旧删除线残留）
        run.font.strike = fmt.strikethrough

    # === 颜色 ===
    if fmt.color:
        try:
            rgb_str = fmt.color.replace("#", "")
            if len(rgb_str) == 6:
                r = int(rgb_str[0:2], 16)
                g = int(rgb_str[2:4], 16)
                b = int(rgb_str[4:6], 16)
                run.font.color.rgb = RGBColor(r, g, b)
        except Exception as e:
            logger.warning(f"颜色值解析失败: {e}")

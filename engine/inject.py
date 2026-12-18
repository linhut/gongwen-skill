# -*- coding: utf-8 -*-
#
# 公文文档格式化 Skill —— 版头 / 版记 / 页码注入（独立发行版）
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
# 本模块从原项目 backend/api/routes/optimize.py 中抽取版头/版记/页码
# 三大注入逻辑，剥离 FastAPI / 数据库依赖，使其可独立运行。
"""
GB/T 9704《党政机关公文格式》版式要素注入：

  版头（header）  —— 发文机关标志 + 发文字号 + 签发人 + 红色反线
  版记（footer）  —— 抄送机关 + 印发机关 + 印发日期 + 分隔线
  页码（pagenum） —— Word PAGE 域动态页码，支持单双页奇偶排版

三个入口函数直接在 .docx 文件上原地注入，输入输出均为文件路径。
"""
from __future__ import annotations

import re

from engine.utils.logger import logger


# ---------------------------------------------------------------------------
#  内部工具
# ---------------------------------------------------------------------------

def _get_line_spacing_pt() -> float:
    """从规则体系获取正文行距（pt），失败时回退到 30pt。"""
    try:
        from engine.core.rules.manager import load_rules_merged
        rules = load_rules_merged("notice")
        ls = rules.get("body", {}).get("line_spacing", "30pt")
        from engine.utils.parse import parse_pt
        val = parse_pt(ls)
        return val if val and val > 0 else 30.0
    except Exception:
        return 30.0


def _insert_before(new_para, reference_p, body) -> None:
    """将段落插入到 reference_p 之前（若无参照则追加到末尾）。"""
    if reference_p is not None:
        body.insert(list(body).index(reference_p), new_para._element)
    else:
        from docx.oxml.ns import qn
        sect_pr = body.find(qn('w:sectPr'))
        if sect_pr is not None:
            body.insert(list(body).index(sect_pr), new_para._element)
        else:
            body.append(new_para._element)


def _mark_generated_para(para, marker: str) -> None:
    """用专属 pStyle 标识本工具注入的段落，供幂等清理精确识别。"""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from engine.core.document._ppr import set_pPr_child
    p_style = OxmlElement('w:pStyle')
    p_style.set(qn('w:val'), marker)
    set_pPr_child(para._element.get_or_add_pPr(), p_style)


def _remove_generated_paras(body, prefix: str, *, from_end: bool = False) -> None:
    """仅移除连续区域内的本工具段落，绝不按正文文本猜测。"""
    from docx.oxml.ns import qn
    children = list(body)
    indices = range(len(children) - 1, -1, -1) if from_end else range(len(children))
    for i in indices:
        el = children[i]
        if el.tag != qn('w:p'):
            if el.tag == qn('w:sectPr'):
                continue
            break
        style = el.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
        if style is None or not (style.get(qn('w:val')) or '').startswith(prefix):
            break
        body.remove(el)


def _atomic_save(doc, output_path: str) -> None:
    """NI8 修复：doc 原子保存（临时文件 + os.replace，崩溃不产生半写文件）。

    FIX-A001：os.replace 在 Windows 上可能因文件锁失败（与打开阶段同理），
    增加重试（3次，0.3s间隔）。
    """
    import os as _os
    import tempfile as _tempfile
    import time as _time
    output_path = str(output_path)
    # w:sectPr 是 body 的最后一个允许块级子元素，任何注入都不得把它顶到中间。
    body = getattr(getattr(doc, 'element', None), 'body', None)
    if body is not None:
        from docx.oxml.ns import qn
        sect_prs = [el for el in list(body) if el.tag == qn('w:sectPr')]
        for sect_pr in sect_prs:
            body.remove(sect_pr)
            body.append(sect_pr)
    out_dir = _os.path.dirname(_os.path.abspath(output_path))
    tmp_fd, tmp_path = _tempfile.mkstemp(dir=out_dir, suffix='.tmp', prefix='.gongwen_')
    _os.close(tmp_fd)
    try:
        doc.save(tmp_path)
        # FIX-A001：重试 os.replace（Windows 文件锁释放窗口）
        last_err = None
        for _attempt in range(4):  # 1次立即 + 3次重试
            try:
                _os.replace(tmp_path, output_path)
                return
            except PermissionError as e:
                last_err = e
                _time.sleep(0.3)
        raise PermissionError(
            f"无法替换文件（文件可能被占用）: {output_path}: {last_err}") from last_err
    except Exception:
        try:
            _os.unlink(tmp_path)
        except Exception as e:
            logger.warning(f"临时文件清理失败: {e}")
        raise


# ---------------------------------------------------------------------------
#  版头注入：发文机关标志 + 发文字号 + 签发人 + 红色反线
# ---------------------------------------------------------------------------

def _hex_color(value, default: str):
    """'FF0000' / '#FF0000' / 'E00000' → RGBColor；空值回退 default。"""
    from docx.shared import RGBColor
    s = str(value or "").strip().lstrip("#").upper()
    if len(s) != 6 or any(ch not in "0123456789ABCDEF" for ch in s):
        s = default
    return RGBColor(int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def _fit_char_scale(text: str, size_pt: float, avail_pt: float, spacing_pt: float,
                    requested: int | None) -> int:
    """发文机关标志字符缩放比例（w:w 百分数）。

    依据带文号定稿实测：长机关名用大字号 + 横向压缩保持一行。
    - 未指定 requested：按版心宽度自动计算，刚好放一行（下限 20%，与实样
      25 字全称压至 35% 的口径一致）
    - 指定 requested：直接采用
    """
    if requested:
        return int(requested)
    need = len(text) * size_pt + max(len(text) - 1, 0) * spacing_pt
    if need <= avail_pt or need <= 0:
        return 100
    return max(20, min(100, int(avail_pt / need * 100)))


def inject_header(output_path: str, header_config: dict) -> None:
    """注入版头：发文机关标志 + 空行 + 发文字号 + 红色分隔线。

    header_config 字段：
        org_name       发文机关标志（红色、方正小标宋简体、居中）
        doc_number     发文字号（三号仿宋；无签发人时居中）
        signer         签发人姓名（上行文时与发文字号同行右对齐）
        size           机关名字号（默认 30；带文号定稿实测 50）
        color          机关名颜色（默认 E00000；国标标准红为 FF0000）
        char_scale     字符横向缩放百分比（w:w，如 35）；不填则按版心自动压缩保持一行
        letter_spacing_pt  字间距磅值（定稿实测 0.7）
        line_spacing_pt    机关名行距（默认取规则 body.line_spacing；定稿实测 80）
        blank_lines       机关名与发文字号之间空行数（默认 2）
        doc_number_line_spacing_pt  发文字号行距（默认同机关名行距；定稿实测 20）
        font             机关名字体（默认方正小标宋简体）
        border_color     红线颜色（默认 E00000）

    公文版头顺序（从上到下）：机关名 → 空行 → 发文字号/签发人 → 红色反线
    """
    try:
        from docx import Document
        from docx.shared import Pt, RGBColor
        from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
        from docx.oxml.ns import qn
        from engine.core.document._ppr import set_pPr_child
        from docx.oxml import OxmlElement
        from engine.core.document.font_utils import set_run_font, TITLE_FONT, BODY_FONT

        doc = Document(output_path)
        org_name = header_config.get('org_name', '')
        doc_number = header_config.get('doc_number', '')
        signer = header_config.get('signer', '')

        if not org_name:
            logger.warning("inject_header: org_name 为空，跳过版头注入")
            return

        def _num(key: str, default: float) -> float:
            try:
                return float(str(header_config.get(key, default)).replace("pt", "").strip())
            except (TypeError, ValueError):
                return float(default)

        org_size = _num('size', 30)
        org_line = _num('line_spacing_pt', _get_line_spacing_pt())
        num_line = _num('doc_number_line_spacing_pt', org_line)
        letter_sp = _num('letter_spacing_pt', 0)
        blank_lines = int(_num('blank_lines', 2))
        org_font = header_config.get('font') or TITLE_FONT
        org_color = _hex_color(header_config.get('color'), 'E00000')

        body = doc.element.body
        _remove_generated_paras(body, 'GongWenHeader')
        first_p = body.find(qn('w:p'))

        # 版心宽度（twips）——同时用于制表位与机关名自适应
        page_w_mm, margin_l_mm, margin_r_mm = 210.0, 28.0, 26.0
        try:
            pw = doc.sections[0].page_width
            ml = doc.sections[0].left_margin
            mr = doc.sections[0].right_margin
            if pw and ml and mr:
                tab_pos = int((pw - ml - mr) / 635)  # EMU → twips
            else:
                tab_pos = int((page_w_mm - margin_l_mm - margin_r_mm) / 25.4 * 1440)
        except Exception:
            tab_pos = int((page_w_mm - margin_l_mm - margin_r_mm) / 25.4 * 1440)
        avail_pt = tab_pos / 20.0

        # 1. 发文机关标志：红色 方正小标宋简体 居中（最顶部）
        # v2.38.0：红头默认**动态压缩保持一行**（GB/T 9704 发文机关标志居中单行、
        # 不拆行；本机正式发文的 25 字全称亦为单行 + w:w 压缩）。
        # 需要拆两行时须显式传入 org_split>=2 或在 org_name 中自带换行。
        org_lines = [ln.strip() for ln in re.split(r'[\n\r]+', org_name) if ln.strip()]
        if int(_num('org_split', 1)) >= 2 and len(org_lines) == 1 and len(org_lines[0]) > 20:
            # 启发式拆分：事件/活动名（…运动会/赛事/活动/论坛/峰会）之后拆两行
            m_org = re.match(r'^(.*?(?:运动会|赛事|活动|论坛|峰会))(.{2,})$', org_lines[0])
            if m_org:
                org_lines = [m_org.group(1), m_org.group(2)]
        for _ln in org_lines:
            p_org = doc.add_paragraph()
            _mark_generated_para(p_org, 'GongWenHeaderOrg')
            p_org.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run_org = p_org.add_run(_ln)
            set_run_font(run_org, org_font)
            run_org.font.size = Pt(org_size)
            run_org.font.color.rgb = org_color
            scale = _fit_char_scale(_ln, org_size, avail_pt, letter_sp,
                                    int(_num('char_scale', 0)) or None)
            rPr = run_org._element.get_or_add_rPr()
            if scale != 100:
                w_el = rPr.find(qn('w:w'))
                if w_el is None:
                    w_el = OxmlElement('w:w')
                    rPr.append(w_el)
                w_el.set(qn('w:val'), str(scale))
            if letter_sp:
                sp_el = OxmlElement('w:spacing')
                sp_el.set(qn('w:val'), str(int(round(letter_sp * 20))))
                rPr.append(sp_el)
            p_org.paragraph_format.line_spacing = Pt(org_line)
            p_org.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
            _insert_before(p_org, first_p, body)

        # 2. 空行（版头与发文字号之间的间距）
        for _ in range(max(blank_lines, 0)):
            p_empty = doc.add_paragraph()
            _mark_generated_para(p_empty, 'GongWenHeaderBlank')
            p_empty.paragraph_format.line_spacing = Pt(org_line)
            p_empty.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
            _insert_before(p_empty, first_p, body)

        # 3. 发文字号 / 签发人（制表位位置 = 版心宽度 tab_pos）
        if doc_number and signer:
            # 同一段落：发文号左 + 制表位右 + 签发人右
            p_num = doc.add_paragraph()
            _mark_generated_para(p_num, 'GongWenHeaderMeta')
            p_num.alignment = WD_ALIGN_PARAGRAPH.LEFT
            pf = p_num.paragraph_format
            pf.line_spacing = Pt(num_line)
            pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY

            tabs_el = OxmlElement('w:tabs')
            tab_el = OxmlElement('w:tab')
            tab_el.set(qn('w:val'), 'right')
            tab_el.set(qn('w:pos'), str(tab_pos))
            tab_el.set(qn('w:leader'), 'none')
            tabs_el.append(tab_el)
            pPr = p_num._element.get_or_add_pPr()
            set_pPr_child(pPr, tabs_el)

            run_num = p_num.add_run(doc_number)
            set_run_font(run_num, BODY_FONT)
            run_num.font.size = Pt(16)
            p_num.add_run('\t')
            run_signer = p_num.add_run(f'签发人：{signer}')
            set_run_font(run_signer, BODY_FONT)
            run_signer.font.size = Pt(16)
            _insert_before(p_num, first_p, body)
        elif doc_number:
            # 仅有发文号：居中
            p_num = doc.add_paragraph()
            _mark_generated_para(p_num, 'GongWenHeaderMeta')
            p_num.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run_num = p_num.add_run(doc_number)
            set_run_font(run_num, BODY_FONT)
            run_num.font.size = Pt(16)
            p_num.paragraph_format.line_spacing = Pt(num_line)
            p_num.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
            _insert_before(p_num, first_p, body)
        elif signer:
            # 仅有签发人：右对齐
            p_signer = doc.add_paragraph()
            _mark_generated_para(p_signer, 'GongWenHeaderMeta')
            p_signer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            run_signer = p_signer.add_run(f'签发人：{signer}')
            set_run_font(run_signer, BODY_FONT)
            run_signer.font.size = Pt(16)
            p_signer.paragraph_format.line_spacing = Pt(num_line)
            p_signer.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
            _insert_before(p_signer, first_p, body)

        # 4. 红色反线（底部边框）— 紧贴发文字号下方
        p_border = doc.add_paragraph()
        _mark_generated_para(p_border, 'GongWenHeaderBorder')
        p_border.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pPr = p_border._element.get_or_add_pPr()
        pBdr = OxmlElement('w:pBdr')
        bottom = OxmlElement('w:bottom')
        bottom.set(qn('w:val'), 'single')
        bottom.set(qn('w:sz'), '15')
        bottom.set(qn('w:color'), str(header_config.get('border_color') or 'E00000').lstrip('#').upper())
        bottom.set(qn('w:space'), '1')
        pBdr.append(bottom)
        set_pPr_child(pPr, pBdr)
        spacing = OxmlElement('w:spacing')
        spacing.set(qn('w:line'), '60')
        spacing.set(qn('w:lineRule'), 'exact')
        # 红线下空二行属于已启用红头后的通用结构要求，并非实样专属。
        # 未选择红头时不会进入 inject_header，自然也不会新增红线或空白。
        gap_mm = float(header_config.get('border_to_body_mm', 20))
        if not 0 <= gap_mm <= 100:
            raise ValueError('红线到正文的距离须在 0～100mm 之间')
        spacing.set(qn('w:after'), str(round(gap_mm / 25.4 * 1440)))
        set_pPr_child(pPr, spacing)
        _insert_before(p_border, first_p, body)

        _atomic_save(doc, output_path)
        logger.info(f"版头已注入: {output_path}")
    except Exception as e:
        logger.error(f"版头注入失败: {e}", exc_info=True)
        raise


# ---------------------------------------------------------------------------
#  版记注入：抄送 + 印发机关 + 印发日期 + 分隔线
# ---------------------------------------------------------------------------

def inject_footer(output_path: str, footer_config: dict) -> None:
    """注入版记：分隔线 + 抄送 + 印发机关/日期 + 分隔线。

    footer_config 字段：
        cc         抄送机关
        printer    印发机关
        print_date 印发日期（亦兼容 printDate）

    GB/T 9704 §7.4：版记用三号仿宋（16pt），左空一字，0.35mm 黑色实线分隔。
    """
    try:
        from docx import Document
        from docx.shared import Pt
        from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
        from docx.oxml.ns import qn
        from engine.core.document._ppr import set_pPr_child
        from docx.oxml import OxmlElement
        from engine.core.document.font_utils import set_run_font, BODY_FONT

        doc = Document(output_path)
        _remove_generated_paras(doc.element.body, 'GongWenFooter', from_end=True)
        cc = footer_config.get('cc', '')
        printer = footer_config.get('printer', '')
        print_date = footer_config.get('printDate', footer_config.get('print_date', ''))

        if not (cc or printer or print_date):
            logger.warning("inject_footer: 抄送/印发信息均为空，跳过版记注入")
            return

        # === 版记换页逻辑：末页剩余空间不足则强制分页 ===
        try:
            section = doc.sections[0]
            ph, tm, bm = section.page_height, section.top_margin, section.bottom_margin
            if ph and tm and bm:
                content_height_emu = ph - tm - bm
                line_height_emu = 381000  # = 30pt（v2.18：与 body.line_spacing 30pt 同步；GB/T 9704 每面22行≈30磅）
                lines_per_page = int(content_height_emu / line_height_emu)
                para_count = len(doc.paragraphs)
                MIN_LINES_FOR_FOOTER = 3
                last_page_paras = para_count % lines_per_page or lines_per_page
                remaining_lines = lines_per_page - last_page_paras
                if remaining_lines < MIN_LINES_FOR_FOOTER:
                    page_break_para = doc.add_paragraph()
                    _mark_generated_para(page_break_para, 'GongWenFooterBreak')
                    run_pb = page_break_para.add_run('')
                    br = OxmlElement('w:br')
                    br.set(qn('w:type'), 'page')
                    run_pb._element.append(br)
                    logger.info(f"版记空间不足（剩余 {remaining_lines} 行），强制分页")
        except Exception as e:
            logger.warning(f"版记换页计算失败: {e}")

        def _add_border_para(border_size='8', border_color='000000'):
            p = doc.add_paragraph()
            _mark_generated_para(p, 'GongWenFooterBorder')
            pPr = p._element.get_or_add_pPr()
            ind = OxmlElement('w:ind')
            ind.set(qn('w:left'), '0')
            ind.set(qn('w:right'), '0')
            ind.set(qn('w:firstLine'), '0')
            set_pPr_child(pPr, ind)
            pBdr = OxmlElement('w:pBdr')
            top = OxmlElement('w:top')
            top.set(qn('w:val'), 'single')
            top.set(qn('w:sz'), border_size)
            top.set(qn('w:color'), border_color)
            top.set(qn('w:space'), '0')
            pBdr.append(top)
            set_pPr_child(pPr, pBdr)
            spacing = OxmlElement('w:spacing')
            spacing.set(qn('w:before'), '0')
            spacing.set(qn('w:after'), '0')
            spacing.set(qn('w:line'), '200')
            spacing.set(qn('w:lineRule'), 'atLeast')
            set_pPr_child(pPr, spacing)
            return p

        # 1. 上分隔线（0.35mm 黑色实线），前置 200pt 间距将版记推到末页底部
        p_top_line = doc.add_paragraph()
        _mark_generated_para(p_top_line, 'GongWenFooterTop')
        pPr_top = p_top_line._element.get_or_add_pPr()
        ind_top = OxmlElement('w:ind')
        ind_top.set(qn('w:left'), '0')
        ind_top.set(qn('w:right'), '0')
        set_pPr_child(pPr_top, ind_top)
        spacing_top = OxmlElement('w:spacing')
        spacing_top.set(qn('w:before'), str(200 * 20))
        spacing_top.set(qn('w:after'), '0')
        spacing_top.set(qn('w:line'), '200')
        spacing_top.set(qn('w:lineRule'), 'atLeast')
        set_pPr_child(pPr_top, spacing_top)
        pBdr_top = OxmlElement('w:pBdr')
        top_line = OxmlElement('w:top')
        top_line.set(qn('w:val'), 'single')
        top_line.set(qn('w:sz'), '8')
        top_line.set(qn('w:color'), '000000')
        top_line.set(qn('w:space'), '0')
        pBdr_top.append(top_line)
        set_pPr_child(pPr_top, pBdr_top)

        # 2. 抄送行（三号仿宋，左空一字，悬挂缩进）
        if cc:
            p_cc = doc.add_paragraph()
            _mark_generated_para(p_cc, 'GongWenFooterCc')
            p_cc.alignment = WD_ALIGN_PARAGRAPH.LEFT
            run_cc = p_cc.add_run(f'抄送：{cc}。')
            set_run_font(run_cc, BODY_FONT)
            run_cc.font.size = Pt(16)
            p_cc.paragraph_format.line_spacing = Pt(_get_line_spacing_pt())
            p_cc.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
            pPr_cc = p_cc._element.get_or_add_pPr()
            ind_cc = OxmlElement('w:ind')
            ind_cc.set(qn('w:left'), '320')
            ind_cc.set(qn('w:hanging'), '320')
            set_pPr_child(pPr_cc, ind_cc)
            if printer or print_date:
                _add_border_para('8')

        # 3. 印发机关 + 印发日期（同一行，左右空一字，日期制表位推到最右）
        if printer or print_date:
            p_info = doc.add_paragraph()
            _mark_generated_para(p_info, 'GongWenFooterInfo')
            p_info.alignment = WD_ALIGN_PARAGRAPH.LEFT
            pPr_info = p_info._element.get_or_add_pPr()
            ind_info = OxmlElement('w:ind')
            ind_info.set(qn('w:left'), '320')
            ind_info.set(qn('w:right'), '320')
            set_pPr_child(pPr_info, ind_info)
            tabs_el = OxmlElement('w:tabs')
            tab_el = OxmlElement('w:tab')
            tab_el.set(qn('w:val'), 'right')
            tab_el.set(qn('w:pos'), '8500')
            tab_el.set(qn('w:leader'), 'none')
            tabs_el.append(tab_el)
            set_pPr_child(pPr_info, tabs_el)
            spacing = OxmlElement('w:spacing')
            spacing.set(qn('w:line'), '660')
            spacing.set(qn('w:lineRule'), 'exact')
            set_pPr_child(pPr_info, spacing)
            if printer:
                run_printer = p_info.add_run(printer)
                set_run_font(run_printer, BODY_FONT)
                run_printer.font.size = Pt(16)
            if printer and print_date:
                p_info.add_run('\t')
            if print_date:
                # print_date 可能只给日期（"2026年1月15日"），也可能已带"印发"/"印"
                # （预设里直接写整行的情形），此时不再重复追加后缀。
                suffix = '' if print_date.rstrip().endswith(('印发', '印')) else '印发'
                run_date = p_info.add_run(f'{print_date}{suffix}')
                set_run_font(run_date, BODY_FONT)
                run_date.font.size = Pt(16)

        # 4. 下分隔线
        _add_border_para('8')

        _atomic_save(doc, output_path)
        logger.info(f"版记已注入: {output_path}")
    except Exception as e:
        logger.error(f"版记注入失败: {e}", exc_info=True)
        raise


# ---------------------------------------------------------------------------
#  页码注入：Word PAGE 域动态页码
# ---------------------------------------------------------------------------

def _add_page_run(para_elem, text: str, font_name: str, size_pt: float) -> None:
    """添加一个普通文本 run 到段落元素。"""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    r = OxmlElement('w:r')
    rPr = OxmlElement('w:rPr')
    rFonts = OxmlElement('w:rFonts')
    rFonts.set(qn('w:eastAsia'), font_name)
    # GB/T 9704: 页码用4号半角宋体阿拉伯数字——数字(ascii)也用宋体，不用 Times New Roman
    rFonts.set(qn('w:ascii'), font_name)
    rFonts.set(qn('w:hAnsi'), font_name)
    rPr.append(rFonts)
    sz = OxmlElement('w:sz')
    sz.set(qn('w:val'), str(int(size_pt * 2)))
    rPr.append(sz)
    r.append(rPr)
    t = OxmlElement('w:t')
    t.set(qn('xml:space'), 'preserve')
    t.text = text
    r.append(t)
    para_elem.append(r)


def _build_page_number_xml(fmt: str, font_name: str, size_pt: float) -> list:
    """解析页码格式字符串，返回 (类型, 内容, 字体, 字号) 元素列表。"""
    import re
    elements = []
    remaining = fmt
    while remaining:
        m = re.search(r'\{PAGE\}|\{NUMPAGES\}', remaining)
        if not m:
            if remaining.strip():
                elements.append(('text', remaining, font_name, size_pt))
            break
        prefix = remaining[:m.start()]
        if prefix:
            elements.append(('text', prefix, font_name, size_pt))
        field_name = m.group()[1:-1]
        elements.append(('field', field_name, font_name, size_pt))
        remaining = remaining[m.end():]
    return elements


def _apply_page_number_elements(para_elem, elements: list) -> None:
    """将 _build_page_number_xml 返回的元素列表写入段落 XML。"""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    for elem in elements:
        etype = elem[0]
        if etype == 'text':
            _add_page_run(para_elem, elem[1], elem[2], elem[3])
        elif etype == 'field':
            field_name, font_name, size_pt = elem[1], elem[2], elem[3]

            r1 = OxmlElement('w:r')
            fc1 = OxmlElement('w:fldChar')
            fc1.set(qn('w:fldCharType'), 'begin')
            r1.append(fc1)
            para_elem.append(r1)

            r2 = OxmlElement('w:r')
            rPr2 = OxmlElement('w:rPr')
            rf2 = OxmlElement('w:rFonts')
            rf2.set(qn('w:eastAsia'), font_name)
            rf2.set(qn('w:ascii'), font_name)
            rf2.set(qn('w:hAnsi'), font_name)
            rPr2.append(rf2)
            r2.append(rPr2)
            instr = OxmlElement('w:instrText')
            instr.set(qn('xml:space'), 'preserve')
            # P9: 添加 \* MERGEFORMAT 后缀，WPS 保存后会自动追加该开关，
            # 提前写入可避免 WPS 二次保存产生格式漂移
            instr.text = f' {field_name} \\* MERGEFORMAT '
            r2.append(instr)
            para_elem.append(r2)

            r3 = OxmlElement('w:r')
            fc3 = OxmlElement('w:fldChar')
            fc3.set(qn('w:fldCharType'), 'separate')
            r3.append(fc3)
            para_elem.append(r3)

            r4 = OxmlElement('w:r')
            rPr4 = OxmlElement('w:rPr')
            rf4 = OxmlElement('w:rFonts')
            rf4.set(qn('w:eastAsia'), font_name)
            rf4.set(qn('w:ascii'), font_name)
            rf4.set(qn('w:hAnsi'), font_name)
            rPr4.append(rf4)
            sz4 = OxmlElement('w:sz')
            sz4.set(qn('w:val'), str(int(size_pt * 2)))
            rPr4.append(sz4)
            r4.append(rPr4)
            t4 = OxmlElement('w:t')
            t4.set(qn('xml:space'), 'preserve')
            t4.text = '1'
            r4.append(t4)
            para_elem.append(r4)

            r5 = OxmlElement('w:r')
            fc5 = OxmlElement('w:fldChar')
            fc5.set(qn('w:fldCharType'), 'end')
            r5.append(fc5)
            para_elem.append(r5)


def _inject_even_page_footer_direct(output_path: str, fmt: str, font_name: str, size_pt: int) -> None:
    """直接操作 ZIP，添加偶数页页脚和 evenAndOddHeaders（单双页奇偶排版）。

    幂等性（I19 修复）：重复调用（如 md2docx 后再跑 pagenum/optimize --layout）
    不会累积 even footerReference / 关系条目 / footer2.xml 重复条目——
    此前重复调用会在 document.xml 留下多个 even footerReference、rels 关系缺失、
    ZIP 出现重复 word/footer2.xml，导致 Word 报"文档损坏"。
    """
    import zipfile
    import io
    import posixpath
    import re
    import lxml.etree as etree
    from engine.core.document.ooxml_parser import parse_xml

    even_ftr_xml = (
        '<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:p><w:pPr>'
        '<w:ind w:left="280"/>'
        '<w:jc w:val="left"/>'
        '</w:pPr></w:p></w:ftr>'
    )
    even_ftr = etree.fromstring(even_ftr_xml.encode())
    even_p = even_ftr.find('.//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p')
    elems = _build_page_number_xml(fmt, font_name, size_pt)
    _apply_page_number_elements(even_p, elems)

    buf = io.BytesIO()
    with zipfile.ZipFile(output_path, 'r') as zin:
        infos = zin.infolist()
        entries = {}
        for item in infos:
            if item.file_size > 50 * 1024 * 1024:
                raise ValueError(f"ZIP 条目过大，拒绝处理: {item.filename} ({item.file_size} bytes)")
            if item.compress_size > 0 and item.file_size / item.compress_size > 100:
                raise ValueError(f"ZIP 条目压缩比异常（疑似炸弹），拒绝处理: {item.filename}")
            entries[item.filename] = zin.read(item.filename)

        ns_w = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
        ns_r = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
        rel_ns = 'http://schemas.openxmlformats.org/package/2006/relationships'
        footer_type = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer'
        root = parse_xml(entries['word/document.xml'])
        rel_root = parse_xml(entries['word/_rels/document.xml.rels'])
        relationships = {rel.get('Id'): rel for rel in rel_root}
        sect_prs = list(root.iter(f'{{{ns_w}}}sectPr'))
        if not sect_prs:
            raise ValueError('文档缺少 sectPr，拒绝注入偶数页页码')

        # 只沿用 even footerReference 实际指向的关系；绝不按 rId 前缀删除。
        even_rid = None
        even_target = None
        for sp in sect_prs:
            for ref in sp.findall(f'{{{ns_w}}}footerReference'):
                if ref.get(f'{{{ns_w}}}type') != 'even':
                    continue
                rel = relationships.get(ref.get(f'{{{ns_r}}}id'))
                if rel is not None and rel.get('Type') == footer_type and not rel.get('TargetMode'):
                    target = posixpath.normpath(posixpath.join('word', rel.get('Target') or ''))
                    if re.fullmatch(r'word/[^/]+\.xml', target):
                        even_rid, even_target = rel.get('Id'), target
                        break
            if even_rid:
                break

        if even_rid is None:
            used = set(relationships)
            n = 1
            while f'rId{n}' in used:
                n += 1
            even_rid = f'rId{n}'
            rel = etree.SubElement(rel_root, f'{{{rel_ns}}}Relationship')
            rel.set('Id', even_rid)
            rel.set('Type', footer_type)
        else:
            rel = relationships[even_rid]

        if even_target is None:
            n = 1
            while f'word/footer{n}.xml' in entries:
                n += 1
            even_target = f'word/footer{n}.xml'
            rel.set('Target', f'footer{n}.xml')

        # 已存在的偶数页页脚只替换 PAGE 域所在段，其他文本/域/图片原样保留。
        if even_target in entries:
            even_ftr = parse_xml(entries[even_target])
            paragraphs = list(even_ftr.iter(f'{{{ns_w}}}p'))
            page_paras = []
            for p in paragraphs:
                instruction = ' '.join(
                    [(e.get(f'{{{ns_w}}}instr') or '') for e in p.iter(f'{{{ns_w}}}fldSimple')]
                    + [(e.text or '') for e in p.iter(f'{{{ns_w}}}instrText')])
                if re.search(r'(?<![A-Z])PAGE(?![A-Z])', instruction.upper()):
                    remainder = re.sub(r'\b(?:PAGE|NUMPAGES)\b|\\[*]\s*MERGEFORMAT',
                                       '', instruction, flags=re.I).strip(' ;')
                    if remainder:
                        raise ValueError(f'偶数页页脚 PAGE 域与其他域混排，拒绝覆盖: {remainder}')
                    page_paras.append(p)
            if page_paras:
                even_p = page_paras[0]
                for extra in page_paras[1:]:
                    extra.getparent().remove(extra)
            else:
                even_p = next((p for p in paragraphs
                               if not ''.join(p.itertext()).strip()), None)
                if even_p is None:
                    even_p = etree.SubElement(even_ftr, f'{{{ns_w}}}p')
            for child in list(even_p):
                if child.tag != f'{{{ns_w}}}pPr':
                    even_p.remove(child)
            p_pr = even_p.find(f'{{{ns_w}}}pPr')
            if p_pr is None:
                p_pr = etree.Element(f'{{{ns_w}}}pPr')
                even_p.insert(0, p_pr)
            for tag, attrs in (
                    ('ind', {f'{{{ns_w}}}left': '280'}),
                    ('jc', {f'{{{ns_w}}}val': 'left'})):
                old = p_pr.find(f'{{{ns_w}}}{tag}')
                if old is not None:
                    p_pr.remove(old)
                el = etree.SubElement(p_pr, f'{{{ns_w}}}{tag}')
                for key, value in attrs.items():
                    el.set(key, value)
            _apply_page_number_elements(even_p, elems)

        for sp in sect_prs:
            for ref in list(sp.findall(f'{{{ns_w}}}footerReference')):
                if ref.get(f'{{{ns_w}}}type') == 'even':
                    sp.remove(ref)
            even_fr = etree.Element(f'{{{ns_w}}}footerReference')
            even_fr.set(f'{{{ns_w}}}type', 'even')
            even_fr.set(f'{{{ns_r}}}id', even_rid)
            refs = [i for i, child in enumerate(sp)
                    if child.tag in (f'{{{ns_w}}}headerReference', f'{{{ns_w}}}footerReference')]
            sp.insert((max(refs) + 1) if refs else 0, even_fr)

        entries['word/document.xml'] = etree.tostring(
            root, xml_declaration=True, encoding='UTF-8', standalone=True)
        entries['word/_rels/document.xml.rels'] = etree.tostring(
            rel_root, xml_declaration=True, encoding='UTF-8', standalone=True)
        if 'word/settings.xml' in entries:
            settings = parse_xml(entries['word/settings.xml'])
            if settings.find(f'{{{ns_w}}}evenAndOddHeaders') is None:
                settings.insert(0, etree.Element(f'{{{ns_w}}}evenAndOddHeaders'))
            entries['word/settings.xml'] = etree.tostring(
                settings, xml_declaration=True, encoding='UTF-8', standalone=True)

        ct_root = parse_xml(entries['[Content_Types].xml'])
        ct_ns = 'http://schemas.openxmlformats.org/package/2006/content-types'
        part_name = '/' + even_target
        if not any(e.get('PartName') == part_name for e in ct_root):
            ov = etree.SubElement(ct_root, f'{{{ct_ns}}}Override')
            ov.set('PartName', part_name)
            ov.set('ContentType', 'application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml')
        entries['[Content_Types].xml'] = etree.tostring(
            ct_root, xml_declaration=True, encoding='UTF-8', standalone=True)
        entries[even_target] = etree.tostring(
            even_ftr, xml_declaration=True, encoding='UTF-8', standalone=True)

        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zout:
            written = set()
            for item in infos:
                if item.filename in written:
                    continue
                written.add(item.filename)
                zout.writestr(item.filename, entries[item.filename])
            for name, data in entries.items():
                if name not in written:
                    zout.writestr(name, data)

    # I10 修复：原子写入（先写临时文件再 os.replace，崩溃不产生半写文件）
    import tempfile
    import os as _os
    tmp_fd, tmp_path = tempfile.mkstemp(dir=_os.path.dirname(_os.path.abspath(output_path)),
                                        suffix='.tmp', prefix='.gongwen_')
    try:
        with _os.fdopen(tmp_fd, 'wb') as f:
            f.write(buf.getvalue())
        _os.replace(tmp_path, output_path)
    except Exception:
        try:
            _os.unlink(tmp_path)
        except Exception as e:
            logger.warning(f"临时文件清理失败: {e}")
        raise
    logger.info("偶数页页脚已注入（直接 ZIP 方式）")


def inject_page_number(output_path: str, page_number_config: dict) -> None:
    """注入页码：使用 Word PAGE 域实现动态页码。

    page_number_config 字段：
        enabled   是否启用（默认 True）
        font      字体（默认 宋体）
        size      字号（默认 14）
        alignment 对齐（center / left / right；right 表示单右双左奇偶排版）
        format    格式（默认 '- {PAGE} -'，可用 {PAGE} / {NUMPAGES}）

    GB/T 9704：页码用四号宋体（14pt），单页码居中，或单右双左奇偶排版。

    修复（md2docx 页码注入 PermissionError）：generate_docx 刚写完文件后立即调用本函数时，
    Windows 文件句柄可能未完全释放，Document() 打开会抛 PermissionError。
    打开文件前重试等待，避免注入失败。
    """
    import time as _time

    try:
        from docx import Document
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from engine.core.document._ppr import set_pPr_child
        from docx.shared import Pt
        from engine.core.document.font_utils import (
            PAGE_NUMBER_FONT,
            PAGE_NUMBER_SIZE_PT,
        )

        enabled = page_number_config.get('enabled')
        if enabled is None:
            enabled = page_number_config.get('show', True)
        if not enabled:
            return

        fmt = page_number_config.get('format', '- {PAGE} -')
        font_name = page_number_config.get('font', PAGE_NUMBER_FONT)
        size_pt = page_number_config.get('size', PAGE_NUMBER_SIZE_PT)
        align = page_number_config.get('alignment') or page_number_config.get('position', 'center')
        if align == 'right-left':
            align = 'right'

        # 文件锁重试：generate_docx 后文件可能尚未释放，最多等待 1s
        doc = None
        last_err: Exception | None = None
        for attempt in range(5):
            try:
                doc = Document(output_path)
                break
            except (PermissionError, OSError) as e:
                last_err = e
                _time.sleep(0.2)
        if doc is None:
            raise PermissionError(
                f"无法打开文件（文件可能被占用）: {output_path}: {last_err}") from last_err

        is_odd_even = align in ('left', 'right', 'right-left')
        if is_odd_even:
            doc.settings.odd_and_even_pages_header_footer = True

        def _field_instruction(p_el) -> str:
            parts = []
            for fld in p_el.iter(qn('w:fldSimple')):
                parts.append(fld.get(qn('w:instr')) or '')
            for instr in p_el.iter(qn('w:instrText')):
                parts.append(instr.text or '')
            return ' '.join(parts)

        import re as _re
        processed_footer_parts = set()
        for section in doc.sections:
            try:
                footer = section.footer
            except Exception:
                footer = None
            if footer is None:
                continue
            part_key = str(footer.part.partname)
            if part_key in processed_footer_parts:
                continue
            processed_footer_parts.add(part_key)

            para = None
            page_paras = []
            for candidate in footer.paragraphs:
                instruction = _field_instruction(candidate._element)
                if _re.search(r'(?<![A-Z])PAGE(?![A-Z])', instruction.upper()):
                    page_paras.append((candidate, instruction))
            if page_paras:
                # 一个段落中混有 DATE 等其他域时不能整段替换，显式拒绝以保住内容。
                for candidate, instruction in page_paras:
                    remainder = _re.sub(
                        r'\b(?:PAGE|NUMPAGES)\b|\\[*]\s*MERGEFORMAT',
                        '', instruction, flags=_re.I).strip(' ;')
                    if remainder:
                        raise ValueError(
                            f'页脚 {part_key} 的 PAGE 域与其他域混排，拒绝覆盖: {remainder}')
                para = page_paras[0][0]
                for extra, _ in page_paras[1:]:
                    # 这些段落均已明确识别为 PAGE 域，可去重而不触及其他页脚段。
                    extra._element.getparent().remove(extra._element)
            else:
                # 没有 PAGE 域时只复用真正空白段，保留其他 footer 段落、表格和图片。
                para = next((p for p in footer.paragraphs
                             if not p.text.strip() and not _field_instruction(p._element)
                             and not list(p._element.iter(qn('w:drawing')))
                             and not list(p._element.iter(qn('w:pict')))), None)
                if para is None:
                    para = footer.add_paragraph()

            for child in list(para._element):
                if child.tag != qn('w:pPr'):
                    para._element.remove(child)
            pPr = para._element.get_or_add_pPr()
            align_map = {'center': 'center', 'left': 'left', 'right': 'right'}
            jc = OxmlElement('w:jc')
            jc.set(qn('w:val'), align_map.get(align, 'center'))
            set_pPr_child(pPr, jc)
            if is_odd_even:
                ind = OxmlElement('w:ind')
                if align == 'right':
                    ind.set(qn('w:right'), str(int(PAGE_NUMBER_SIZE_PT * 20)))
                else:
                    ind.set(qn('w:left'), str(int(PAGE_NUMBER_SIZE_PT * 20)))
                set_pPr_child(pPr, ind)
            try:
                bm = section.bottom_margin
                if bm:
                    bm_mm = bm / 36000
                    fd_mm = max(2, bm_mm - 7)
                    section.footer_distance = int(fd_mm * 36000)
                else:
                    section.footer_distance = Pt(22)
            except Exception:
                section.footer_distance = Pt(22)
            elems = _build_page_number_xml(fmt, font_name, size_pt)
            _apply_page_number_elements(para._element, elems)

        _atomic_save(doc, output_path)

        if is_odd_even:
            _inject_even_page_footer_direct(output_path, fmt, font_name, size_pt)

        logger.info(f"页码已注入: {output_path}")
    except Exception as e:
        logger.error(f"页码注入失败: {e}", exc_info=True)
        raise

# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
"""
样式学习引擎 —— 从标准 .docx 文档提取完整排版样式，生成自定义命名模板。

依据用户需求设计：
- 上传一份标准文档（如本单位定稿的红头公文）
- 读取其排版样式，包括**细微属性**（字间距 w:spacing、字符缩放、段前段后、行距规则等）
- 生成一份命名的 YAML 规则模板，注册到 user_rules，供后续 `optimize -t <模板名>` 使用

提取维度：
1. Run 级：字体（eastAsia/ascii/hAnsi/cs）、字号、加粗、斜体、颜色、**字间距(w:spacing)**、字符缩放(w:w)
2. 段落级：对齐、首行缩进（含 firstLineChars）、段前段后间距、行距（值+规则）
3. 页面级：纸张大小、页边距

用法：
  from style_profile import learn_style_profile, build_user_rule_yaml
  profile = learn_style_profile("标准公文.docx")
  yaml_text = build_user_rule_yaml(profile, "单位红头规范")
"""
from __future__ import annotations
import logging
import re
import zipfile
import yaml
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

import lxml.etree as etree

_logger = logging.getLogger(__name__)

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
NSMAP = {'w': W}


# ---------------------------------------------------------------------------
#  样式画像数据结构
# ---------------------------------------------------------------------------

class StyleProfile:
    """从文档提取的样式画像。"""

    def __init__(self):
        self.page: Dict[str, Any] = {}            # 页面设置
        self.margins: Dict[str, Any] = {}         # 页边距
        self.doc_title: Dict[str, Any] = {}       # 大标题样式
        self.heading_1: Dict[str, Any] = {}       # 一级标题
        self.heading_2: Dict[str, Any] = {}       # 二级标题
        self.heading_3: Dict[str, Any] = {}       # 三级标题
        self.body: Dict[str, Any] = {}            # 正文样式
        self.signature: Dict[str, Any] = {}       # 落款样式
        self.date: Dict[str, Any] = {}            # 日期样式
        self.letterhead: Dict[str, Any] = {}      # 发文机关标志（红头）
        self.doc_number: Dict[str, Any] = {}      # 发文字号
        self.table: Dict[str, Any] = {}           # 表格样式（v2.18）
        self.page_number: Dict[str, Any] = {}     # 页码样式（页脚域）
        self.notes: Dict[str, Any] = {}           # 版记/附注（抄送、印发、联系人）
        self.source: str = ''                     # 学习来源文件（溯源）
        self.detected_roles: Dict[str, int] = {}  # 各角色段落数

    def summary(self) -> str:
        """生成可读摘要。"""
        lines = ["📐 样式画像摘要："]
        if self.page:
            lines.append(f"  纸张: {self.page.get('width_mm')}×{self.page.get('height_mm')}mm")
        if self.margins:
            lines.append(f"  页边距: 上{self.margins.get('top')} 下{self.margins.get('bottom')} "
                         f"左{self.margins.get('left')} 右{self.margins.get('right')}")
        if self.letterhead:
            lh = self.letterhead
            lines.append(f"  红头: {lh.get('font', '?')} {lh.get('size_pt', '?')}pt "
                         f"颜色={lh.get('color', '?')} 缩放={lh.get('char_scale', 100)}%")
        if self.doc_number:
            lines.append(f"  文号: {self.doc_number.get('font', '?')} {self.doc_number.get('size_pt', '?')}pt")
        if self.table:
            t = self.table
            lines.append(f"  表格: {t.get('header', {}).get('font', '?')} "
                         f"{t.get('header', {}).get('size_pt', '?')}pt / "
                         f"{t.get('body', {}).get('font', '?')} {t.get('body', {}).get('size_pt', '?')}pt "
                         f"线={t.get('border', {}).get('size_pt', '?')}pt")
        for role, name in [('doc_title', '标题'), ('heading_1', '一级标题'), ('body', '正文'),
                           ('signature', '落款'), ('date', '日期')]:
            s = getattr(self, role)
            if s:
                font = s.get('font', '?')
                size = s.get('size_pt', '?')
                spacing = s.get('char_spacing', '?')
                lines.append(f"  {name}: {font} {size}pt 字间距={spacing}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
#  OOXML 读取
# ---------------------------------------------------------------------------


def _w_attr(el, attr: str, default: int) -> int:
    """取 XML 属性里的整数 twips 值（非数字/缺失返回 default）。"""
    v = (el.get(attr) or '') if el is not None else ''
    return int(v) if v.isdigit() else default


def _load_document_xml(docx_path: str | Path) -> etree._Element:
    with zipfile.ZipFile(docx_path) as z:
        from engine.core.document.ooxml_parser import parse_xml
        return parse_xml(z.read('word/document.xml'))


def _mm(val: Optional[str]) -> Optional[float]:
    """缇(twips) → mm。（跨模块#3: 委托 utils.parse）"""
    from engine.utils.parse import parse_twips_to_mm
    return parse_twips_to_mm(val)


def _pt_from_twips(val: Optional[str]) -> Optional[float]:
    """缇(twips) → pt。（跨模块#3: 委托 utils.parse）"""
    from engine.utils.parse import parse_twips_to_pt
    return parse_twips_to_pt(val)


def _extract_run_style(rPr) -> Dict[str, Any]:
    """提取 run 级样式（含字间距等细微属性）。"""
    style: Dict[str, Any] = {}
    if rPr is None:
        return style

    rFonts = rPr.find(f'{{{W}}}rFonts')
    if rFonts is not None:
        for attr in ('eastAsia', 'ascii', 'hAnsi', 'cs'):
            v = rFonts.get(f'{{{W}}}{attr}')
            if v:
                style[f'font_{attr}'] = v
        # font 仅取 eastAsia（中文字体）；ascii 仅用于西文 run，
        # 避免中文 run 无 eastAsia 时误学成 Times New Roman 等默认拉丁字体
        style['font'] = (rFonts.get(f'{{{W}}}eastAsia') or '')

    sz = rPr.find(f'{{{W}}}sz')
    if sz is not None:
        try:
            style['size_pt'] = int(sz.get(f'{{{W}}}val', '0')) / 2.0
        except (ValueError, TypeError) as e:
            _logger.warning(f"字号解析失败: {e}")

    _b = rPr.find(f'{{{W}}}b')
    if _b is not None:
        # <w:b w:val="0"/> 表示显式不加粗（v2.18 修复：旧逻辑见元素即判加粗）
        _bv = (_b.get(f'{{{W}}}val') or '').strip().lower()
        style['bold'] = _bv not in ('0', 'false', 'off')
    if rPr.find(f'{{{W}}}i') is not None:
        style['italic'] = True
    color = rPr.find(f'{{{W}}}color')
    if color is not None and color.get(f'{{{W}}}val'):
        style['color'] = str(color.get(f'{{{W}}}val')).upper()

    # 字间距（字符间距，twentieths of a point）— 关键细微属性
    spacing = rPr.find(f'{{{W}}}spacing')
    if spacing is not None:
        v = spacing.get(f'{{{W}}}val')
        if v:
            try:
                style['char_spacing'] = int(v) / 20.0  # 转 pt
            except (ValueError, TypeError):
                style['char_spacing_raw'] = v

    # 字符缩放
    w_el = rPr.find(f'{{{W}}}w')
    if w_el is not None:
        style['char_scale'] = w_el.get(f'{{{W}}}val')

    return style


def _extract_para_style(pPr) -> Dict[str, Any]:
    """提取段落级样式。"""
    style: Dict[str, Any] = {}
    if pPr is None:
        return style

    jc = pPr.find(f'{{{W}}}jc')
    if jc is not None:
        style['alignment'] = jc.get(f'{{{W}}}val', 'left')

    ind = pPr.find(f'{{{W}}}ind')
    if ind is not None:
        flc = ind.get(f'{{{W}}}firstLineChars')
        fl = ind.get(f'{{{W}}}firstLine')
        if flc:
            style['first_line_chars'] = flc
        if fl:
            style['first_line_pt'] = _pt_from_twips(fl)
        left = ind.get(f'{{{W}}}left')
        if left:
            style['left_indent_pt'] = _pt_from_twips(left)

    spacing = pPr.find(f'{{{W}}}spacing')
    if spacing is not None:
        line = spacing.get(f'{{{W}}}line')
        line_rule = spacing.get(f'{{{W}}}lineRule')
        before = spacing.get(f'{{{W}}}before')
        after = spacing.get(f'{{{W}}}after')
        if line:
            if line_rule in (None, 'auto'):
                style['line_spacing'] = int(line) / 240.0
                style['line_rule'] = 'auto'
            else:
                style['line_spacing'] = _pt_from_twips(line)
                style['line_rule'] = line_rule
        if before:
            style['space_before_pt'] = _pt_from_twips(before)
        if after:
            style['space_after_pt'] = _pt_from_twips(after)

    return style


def _load_style_fonts(docx_path: str | Path) -> Dict[str, Dict[str, Any]]:
    """解析 styles.xml，构建 styleId → 解析后的中文字体/字号映射。

    沿 basedOn 样式链向上解析（含环保护），最终回退到 docDefaults，
    供 run 未显式指定 eastAsia 字体时继承段落样式的中文字体。
    """
    fonts: Dict[str, Dict[str, Any]] = {}
    with zipfile.ZipFile(docx_path) as z:
        if 'word/styles.xml' not in z.namelist():
            return fonts
        from engine.core.document.ooxml_parser import parse_xml
        styles = parse_xml(z.read('word/styles.xml'))

    raw: Dict[str, Dict[str, Any]] = {}
    for st in styles.findall(f'{{{W}}}style'):
        sid = st.get(f'{{{W}}}styleId')
        if not sid:
            continue
        rPr = st.find(f'{{{W}}}rPr')
        rf = rPr.find(f'{{{W}}}rFonts') if rPr is not None else None
        sz = rPr.find(f'{{{W}}}sz') if rPr is not None else None
        bo = st.find(f'{{{W}}}basedOn')
        sz_val = sz.get(f'{{{W}}}val') if sz is not None else None
        raw[sid] = {
            'eastAsia': rf.get(f'{{{W}}}eastAsia') if rf is not None else None,
            'size_pt': int(sz_val) / 2.0 if sz_val else None,
            'basedOn': bo.get(f'{{{W}}}val') if bo is not None else None,
        }

    # docDefaults（文档默认字体）
    defaults: Dict[str, Any] = {'eastAsia': None, 'size_pt': None}
    dd = styles.find(f'{{{W}}}docDefaults')
    if dd is not None:
        rf = dd.find(f'{{{W}}}rPrDefault/{{{W}}}rPr/{{{W}}}rFonts')
        if rf is not None:
            defaults['eastAsia'] = rf.get(f'{{{W}}}eastAsia')
        sz = dd.find(f'{{{W}}}rPrDefault/{{{W}}}rPr/{{{W}}}sz')
        sz_val = sz.get(f'{{{W}}}val') if sz is not None else None
        if sz_val:
            defaults['size_pt'] = int(sz_val) / 2.0

    def resolve(sid: str, seen: frozenset) -> Dict[str, Any]:
        if sid in fonts:
            return fonts[sid]
        if sid in seen or sid not in raw:
            return dict(defaults)
        cur = raw[sid]
        parent = resolve(cur.get('basedOn') or '', seen | {sid}) if cur.get('basedOn') else dict(defaults)
        return {
            'eastAsia': cur.get('eastAsia') or parent.get('eastAsia'),
            'size_pt': cur.get('size_pt') if cur.get('size_pt') is not None else parent.get('size_pt'),
        }

    for sid in raw:
        if sid not in fonts:
            fonts[sid] = resolve(sid, frozenset())
    return fonts


# ---------------------------------------------------------------------------
#  主学习流程
# ---------------------------------------------------------------------------

def learn_style_profile(docx_path: str | Path) -> StyleProfile:
    """
    从标准 .docx 文档学习排版样式画像。

    按段落角色归类统计（标题/一级/二级/三级/正文/落款/日期），
    对每个角色取出现次数最多的样式作为模板值。
    """
    root = _load_document_xml(docx_path)
    body = root.find(f'{{{W}}}body')
    if body is None:
        raise ValueError("文档缺少 body 节点")

    profile = StyleProfile()

    # 加载 styles.xml 样式链字体映射（供 run 未显式指定 eastAsia 时继承段落样式字体）
    style_fonts = _load_style_fonts(docx_path)

    # ---- 页面设置 ----
    def _find_main_sect_pr(body_el) -> Optional[etree._Element]:
        """定位主文档（第一节）的 sectPr。

        多 section 文档（如正文纵向 + 附件横向）第一节的 sectPr 内嵌于
        首个分节符段落 pPr；单 section 文档即 body 末尾 sectPr。
        避免用 body.find() 只能取到最后一节（如横向附件页）而学错纸张/边距。
        """
        for child in body_el:
            tag = etree.QName(child.tag).localname if child.tag else ''
            if tag == 'p':
                pPr = child.find(f'{{{W}}}pPr')
                if pPr is not None:
                    s = pPr.find(f'{{{W}}}sectPr')
                    if s is not None:
                        return s
            elif tag == 'sectPr':
                return child
        return body_el.find(f'{{{W}}}sectPr')

    sectPr = _find_main_sect_pr(body)
    if sectPr is not None:
        pgSz = sectPr.find(f'{{{W}}}pgSz')
        if pgSz is not None:
            profile.page['width_mm'] = _mm(pgSz.get(f'{{{W}}}w'))
            profile.page['height_mm'] = _mm(pgSz.get(f'{{{W}}}h'))
        pgMar = sectPr.find(f'{{{W}}}pgMar')
        if pgMar is not None:
            profile.margins = {
                'top': _mm(pgMar.get(f'{{{W}}}top')),
                'bottom': _mm(pgMar.get(f'{{{W}}}bottom')),
                'left': _mm(pgMar.get(f'{{{W}}}left')),
                'right': _mm(pgMar.get(f'{{{W}}}right')),
            }

    # ---- 段落样式归类统计 ----
    role_groups: Dict[str, List[Dict]] = {
        'doc_title': [], 'heading_1': [], 'heading_2': [],
        'heading_3': [], 'body': [], 'signature': [], 'date': [],
    }

    para_nodes = []
    for child in body:
        tag = etree.QName(child.tag).localname if child.tag else ''
        if tag == 'p':
            para_nodes.append(child)

    for idx, p in enumerate(para_nodes):
        texts = ''.join(t.text or '' for t in p.iter(f'{{{W}}}t')).strip()
        if not texts:
            continue
        pPr = p.find(f'{{{W}}}pPr')
        # 段落样式 id（用于 run 无显式 eastAsia 时的样式继承解析）
        p_style_id = None
        if pPr is not None:
            _ps = pPr.find(f'{{{W}}}pStyle')
            if _ps is not None:
                p_style_id = _ps.get(f'{{{W}}}val')
        para_style_font = style_fonts.get(p_style_id, {}) if p_style_id else {}

        runs = p.findall(f'{{{W}}}r')
        run_styles = []
        for r in runs:
            # 跳过无文本或纯空白 run（如落款/署名前导空格产生的空 run），
            # 避免把 Word 默认 Latin 字体（Times New Roman）误学成中文样式
            r_text = ''.join(t.text or '' for t in r.iter(f'{{{W}}}t')).strip()
            if not r_text:
                continue
            rPr = r.find(f'{{{W}}}rPr')
            if rPr is not None:
                rs = _extract_run_style(rPr)
                # 样式继承：run 未显式指定 eastAsia/字号时，从段落样式链回退
                # （font 可能被 _extract_run_style 置为空串 ''，需用直接赋值覆盖）
                if rs.get('font_eastAsia') is None and para_style_font.get('eastAsia'):
                    if not rs.get('font'):
                        rs['font'] = para_style_font['eastAsia']
                    rs['font_eastAsia'] = para_style_font['eastAsia']
                if rs.get('size_pt') is None and para_style_font.get('size_pt'):
                    rs['size_pt'] = para_style_font['size_pt']
                if rs:
                    run_styles.append(rs)

        first_run = run_styles[0] if run_styles else {}
        para_style = _extract_para_style(pPr)

        # 角色判定（NI12 修复：与 parser.py _assign_paragraph_roles 的判定规则对齐）
        # parser 判定顺序：首段标题 → 结尾 date/signature → 编号标题（一、/（一）/1.）→ recipient → body
        role = 'body'
        align = para_style.get('alignment', '')
        size = first_run.get('size_pt', 0)
        _font = first_run.get('font', '')  # noqa: F841

        # 红头版头：超大字号（>=36pt）居中或红色大字，单独学习为 letterhead（不计入 doc_title/body）
        _color = str(first_run.get('color') or '').upper()
        if (size >= 36 and align == 'center') or (size >= 24 and _color in ('FF0000', 'E00000', 'C00000')):
            role = 'letterhead'
        # 发文字号：居中、含〔〕或【】、字小、文本短（如 X政函〔2026〕1号）
        elif ('〔' in texts or '【' in texts) and len(texts) < 30:
            role = 'doc_number'
        elif idx == 0 and align == 'center':
            role = 'doc_title'
        elif size >= 20 and align == 'center':
            role = 'doc_title'
        elif re.match(r'^[一二三四五六七八九十]+、', texts):
            role = 'heading_1'
        elif re.match(r'^（[一二三四五六七八九十]+）', texts):
            role = 'heading_2'
        elif re.match(r'^\d+[\.、]', texts):
            role = 'heading_3'
        # 成文日期：整段为 YYYY年M月D日（与对齐无关，优先于落款判定）
        elif re.fullmatch(r'[\s\u3000]*\d{4}年\d{1,2}月\d{1,2}日[\s\u3000]*', texts):
            role = 'date'
        elif align == 'right':
            role = 'signature'
        # 落款机关名：右对齐或居中且以机关特征词结尾
        elif align in ('right', 'center') and re.search(
                r'(办公室|委员会|运动会|管理局|人民政府|厅|局)$', texts.strip()):
            role = 'signature'
        elif texts.endswith(('：', ':')):
            role = 'recipient'  # 与 parser 一致：冒号结尾为主送机关

        merged = dict(first_run)
        merged.update(para_style)
        role_groups.setdefault(role, []).append(merged)
        profile.detected_roles[role] = profile.detected_roles.get(role, 0) + 1

    # ---- 对每个角色取众数样式 ----
    def _dominant(styles: List[Dict]) -> Dict[str, Any]:
        """取出现次数最多的值作为模板值。"""
        if not styles:
            return {}
        result: Dict[str, Any] = {}
        all_keys = set()
        for s in styles:
            all_keys.update(s.keys())
        for key in all_keys:
            vals = [s[key] for s in styles if key in s]
            if vals:
                result[key] = Counter(vals).most_common(1)[0][0]
        return result

    for role, attr in [('doc_title', 'doc_title'), ('heading_1', 'heading_1'),
                       ('heading_2', 'heading_2'), ('heading_3', 'heading_3'),
                       ('body', 'body'), ('signature', 'signature'), ('date', 'date'),
                       ('letterhead', 'letterhead'), ('doc_number', 'doc_number')]:
        setattr(profile, attr, _dominant(role_groups.get(role, [])))

    # ---- 版记/附注：抄送、印发、联系人（末尾区域的说明性行）----
    note_styles: List[Dict[str, Any]] = []
    for p in para_nodes[-12:]:
        texts = ''.join(t.text or '' for t in p.iter(f'{{{W}}}t')).strip()
        if not (texts.startswith('抄送') or texts.startswith('（联系人') or texts.endswith('印')
                or texts.startswith('抄送：')):
            continue
        _rs = []
        for r in p.findall(f'{{{W}}}r'):
            if ''.join(t.text or '' for t in r.iter(f'{{{W}}}t')).strip():
                _rs.append(_extract_run_style(r.find(f'{{{W}}}rPr')))
        if _rs:
            _m = dict(_rs[0])
            _m.update(_extract_para_style(p.find(f'{{{W}}}pPr')))
            note_styles.append(_m)
    profile.notes = _dominant(note_styles)

    # ---- 表格样式（v2.18：带文号定稿实测维度）----
    profile.table = _learn_tables(body)
    # ---- 页码样式（页脚 PAGE 域）----
    profile.page_number = _learn_page_number(docx_path)
    profile.source = str(Path(docx_path).name)
    return profile


def _learn_tables(body) -> Dict[str, Any]:
    """从文档表格学习表格样式：表线/表头/表体/表头重复/垂直居中/表宽/单元格边距/底色。"""
    def _mode(vals: List[Any]) -> Any:
        import json
        clean = [v for v in vals if v not in (None, '')]
        if not clean:
            return None
        keyed = Counter(json.dumps(v, sort_keys=True, ensure_ascii=False, default=str) for v in clean)
        top = keyed.most_common(1)[0][0]
        return json.loads(top)

    borders, hdr_runs, body_runs, header_repeat, valigns, widths, margins, fills = \
        [], [], [], [], [], [], [], []
    for tbl in body.iter(f'{{{W}}}tbl'):
        tblPr = tbl.find(f'{{{W}}}tblPr')
        if tblPr is not None:
            tb = tblPr.find(f'{{{W}}}tblBorders')
            if tb is not None:
                top = tb.find(f'{{{W}}}top')
                if top is not None and top.get(f'{{{W}}}val') not in (None, 'nil', 'none'):
                    sz = (top.get(f'{{{W}}}sz') or '0')
                    _bcolor = (top.get(f'{{{W}}}color') or 'auto').upper()
                    borders.append({
                        'val': top.get(f'{{{W}}}val'),
                        'size_pt': (int(sz) / 8.0) if sz.isdigit() else None,
                        'color': '000000' if _bcolor == 'AUTO' else _bcolor,
                    })
            tw = tblPr.find(f'{{{W}}}tblW')
            if tw is not None and tw.get(f'{{{W}}}type') == 'pct':
                try:
                    widths.append(round(int(tw.get(f'{{{W}}}w')) / 50.0))
                except (TypeError, ValueError):
                    pass
            cm = tblPr.find(f'{{{W}}}tblCellMar')
            if cm is not None:
                left, right = cm.find(f'{{{W}}}left'), cm.find(f'{{{W}}}right')
                margins.append({
                    'left': _w_attr(left, f'{{{W}}}w', 108),
                    'right': _w_attr(right, f'{{{W}}}w', 108),
                })
        rows = tbl.findall(f'{{{W}}}tr')
        for ri, tr in enumerate(rows):
            trPr = tr.find(f'{{{W}}}trPr')
            if ri == 0 and trPr is not None and trPr.find(f'{{{W}}}tblHeader') is not None:
                header_repeat.append(True)
            for tc in tr.findall(f'{{{W}}}tc'):
                tcPr = tc.find(f'{{{W}}}tcPr')
                if tcPr is not None:
                    va = tcPr.find(f'{{{W}}}vAlign')
                    if va is not None:
                        valigns.append(va.get(f'{{{W}}}val'))
                    shd = tcPr.find(f'{{{W}}}shd')
                    if ri == 0 and shd is not None and shd.get(f'{{{W}}}fill') not in (None, 'auto', 'FFFFFF'):
                        fills.append(shd.get(f'{{{W}}}fill').upper())
                target = hdr_runs if ri == 0 else body_runs
                for r in tc.iter(f'{{{W}}}r'):
                    if ''.join(t.text or '' for t in r.iter(f'{{{W}}}t')).strip():
                        target.append(_extract_run_style(r.find(f'{{{W}}}rPr')))
    if not (hdr_runs or body_runs):
        return {}

    def _dom(rs: List[Dict[str, Any]]) -> Dict[str, Any]:
        font = _mode([r.get('font') for r in rs])
        size = _mode([r.get('size_pt') for r in rs])
        bold = _mode([r.get('bold') for r in rs])
        out: Dict[str, Any] = {}
        if font:
            out['font'] = font
        if size:
            out['size_pt'] = size
        if bold is not None:
            out['bold'] = bold
        return out

    result: Dict[str, Any] = {'header': _dom(hdr_runs), 'body': _dom(body_runs)}
    if borders:
        result['border'] = _mode(borders)
    if header_repeat:
        result['header_repeat'] = _mode(header_repeat)
    if valigns:
        result['valign'] = _mode(valigns)
    if widths:
        result['width_pct'] = _mode(widths)
    if margins:
        result['cell_margin'] = _mode(margins)
    result['header_fill'] = _mode(fills) or 'none'
    return result


def _learn_page_number(docx_path: str | Path) -> Dict[str, Any]:
    """从页脚 PAGE 域学习页码样式：字体、字号、前后缀（如 — n — / - n -）。"""
    try:
        import json
        with zipfile.ZipFile(docx_path) as z:
            footers = sorted(n for n in z.namelist() if re.match(r'word/footer\d*\.xml$', n))
            candidates: List[Dict[str, Any]] = []
            for name in footers:
                from engine.core.document.ooxml_parser import parse_xml
                root = parse_xml(z.read(name))
                for p in root.iter(f'{{{W}}}p'):
                    instr = ''.join(t.text or '' for t in p.iter(f'{{{W}}}instrText'))
                    if re.search(r'(?<![A-Z])PAGE(?![A-Z])', instr.upper()) is None:
                        continue
                    runs = p.findall(f'{{{W}}}r')
                    texts_before, texts_after, seen_field = [], [], False
                    sizes, fonts = [], []
                    for r in runs:
                        rs = _extract_run_style(r.find(f'{{{W}}}rPr'))
                        if rs.get('size_pt'):
                            sizes.append(rs['size_pt'])
                        if rs.get('font'):
                            fonts.append(rs['font'])
                        fld = r.find(f'{{{W}}}fldChar')
                        if fld is not None:
                            if fld.get(f'{{{W}}}fldCharType') == 'separate':
                                seen_field = True
                            continue
                        t = r.find(f'{{{W}}}t')
                        if t is None:
                            continue
                        (texts_after if seen_field else texts_before).append(t.text or '')
                    fmt = ''.join(texts_before) + '{PAGE}' + ''.join(texts_after)
                    # 域结果缓存中的页码数字（如 "— 2 —" 的 2）不属于格式，剥掉
                    fmt = re.sub(r'(\{PAGE\})\s*\d+', r'\1', fmt)
                    jc = p.find(f'{{{W}}}pPr/{{{W}}}jc')
                    candidates.append({
                        'font': Counter(fonts).most_common(1)[0][0] if fonts else '宋体',
                        'size_pt': Counter(sizes).most_common(1)[0][0] if sizes else 14,
                        'format': fmt,
                        'jc': jc.get(f'{{{W}}}val') if jc is not None else None,
                    })
            if candidates:
                # 优先带前后缀（— n —）的页码；否则取字号最大的页脚域
                candidates.sort(key=lambda c: (c['format'] != '{PAGE}', c['size_pt']), reverse=True)
                return json.loads(json.dumps(candidates[0]))
    except Exception as e:  # noqa: BLE001
        _logger.debug(f"页码样式学习失败: {e}")
    return {}


# ---------------------------------------------------------------------------
#  YAML 规则生成
# ---------------------------------------------------------------------------

def build_user_rule_yaml(profile: StyleProfile, template_name: str) -> str:
    """将样式画像生成为 user_rules 风格的 YAML 规则文本。"""

    def _section(src: Dict[str, Any]) -> Dict[str, Any]:
        """样式画像 → YAML 规则段。"""
        out: Dict[str, Any] = {}
        if src.get('font'):
            out['font'] = src['font']
        if src.get('size_pt'):
            out['size'] = f"{src['size_pt']}pt"
        if src.get('bold') is not None:
            out['bold'] = src['bold']
        if src.get('alignment'):
            out['align'] = src['alignment']
        if src.get('char_spacing') is not None:
            out['char_spacing'] = f"{src['char_spacing']}pt"  # 字间距（细微样式）
        if src.get('line_spacing') is not None:
            if src.get('line_rule') == 'auto':
                out['line_spacing'] = f"{src['line_spacing']:g}倍"
            elif src.get('line_rule') in ('exact', 'atLeast'):
                out['line_spacing'] = f"{src['line_spacing']}pt"
                out['line_spacing_rule'] = src['line_rule']
        if src.get('first_line_chars'):
            out['first_line_indent'] = f"{int(src['first_line_chars']) / 100}em"
        elif src.get('first_line_pt'):
            out['first_line_indent_pt'] = src['first_line_pt']
        if src.get('space_before_pt'):
            out['space_before'] = f"{src['space_before_pt']}pt"
        if src.get('space_after_pt'):
            out['space_after'] = f"{src['space_after_pt']}pt"
        return out

    doc: Dict[str, Any] = {
        'template_name': template_name,
        'document_type': 'custom',
        'comment': '由 gongwen-skill style-learn 从标准文档自动学习生成',
    }

    # 页面设置
    if profile.margins:
        doc['page_setup'] = {
            'paper_size': 'A4' if profile.page.get('width_mm', 0) >= 200 else '其他',
            'paper_width_mm': profile.page.get('width_mm'),
            'paper_height_mm': profile.page.get('height_mm'),
            'margins': {
                # margins 值存的是 mm，此处换算为 cm（与 _common.yaml 单位一致）
                'top': f"{profile.margins.get('top', 28.0) / 10.0:.1f}cm",
                'bottom': f"{profile.margins.get('bottom', 28.0) / 10.0:.1f}cm",
                'left': f"{profile.margins.get('left', 27.0) / 10.0:.1f}cm",
                'right': f"{profile.margins.get('right', 27.0) / 10.0:.1f}cm",
            },
        }

    # 各角色样式
    title_s = _section(profile.doc_title)
    if title_s:
        doc['title'] = title_s
    h1 = _section(profile.heading_1)
    if h1:
        doc['heading_1'] = h1
    h2 = _section(profile.heading_2)
    if h2:
        doc['heading_2'] = h2
    h3 = _section(profile.heading_3)
    if h3:
        doc['heading_3'] = h3
    body_s = _section(profile.body)
    if body_s:
        doc['body'] = body_s
    sig_s = _section(profile.signature)
    if sig_s:
        doc['signature'] = sig_s
    date_s = _section(profile.date)
    if date_s:
        doc['date'] = date_s

    # ---- 表格样式（v2.18）----
    t = profile.table or {}
    if t.get('header') or t.get('body'):
        table: Dict[str, Any] = {}
        if t.get('border'):
            b = dict(t['border'])
            if b.get('size_pt'):
                b['size'] = f"{b['size_pt']}pt"
                del b['size_pt']
            table['border'] = b
        for key in ('header', 'body'):
            if t.get(key):
                sec = dict(t[key])
                if sec.get('size_pt'):
                    sec['size'] = f"{sec.pop('size_pt')}pt"
                sec['bold'] = bool(sec.get('bold'))
                table[key] = sec
        if t.get('header_fill'):
            table.setdefault('header', {})['fill'] = t['header_fill']
        for key in ('valign', 'header_repeat', 'width_pct'):
            if t.get(key) is not None:
                table[key] = t[key]
        if t.get('cell_margin'):
            table['cell_margin'] = {'top': 0, 'bottom': 0, **t['cell_margin']}
        doc['table'] = table

    # ---- 版式预设（红头 / 文号 / 页码）----
    layout: Dict[str, Any] = {}
    lh = profile.letterhead or {}
    if lh.get('size_pt'):
        hdr: Dict[str, Any] = {'size': lh['size_pt']}
        if lh.get('font'):
            hdr['font'] = lh['font']
        if lh.get('color'):
            hdr['color'] = lh['color']
        if lh.get('char_scale'):
            hdr['char_scale'] = int(lh['char_scale'])
        if lh.get('char_spacing'):
            hdr['letter_spacing_pt'] = lh['char_spacing']
        if lh.get('line_spacing') and lh.get('line_rule') == 'exact':
            hdr['line_spacing_pt'] = lh['line_spacing']
        dn = profile.doc_number or {}
        if dn.get('line_spacing') and dn.get('line_rule') == 'exact':
            hdr['doc_number_line_spacing_pt'] = dn['line_spacing']
        layout['header'] = hdr
    pn = profile.page_number or {}
    if pn:
        layout['page_number'] = {
            'enabled': True, 'font': pn.get('font', '宋体'), 'size': pn.get('size_pt', 14),
            'format': pn.get('format', '- {PAGE} -'),
            'alignment': {'right': 'right', 'center': 'center', 'left': 'left'}.get(pn.get('jc') or '', 'right'),
        }
    if layout:
        doc['layout_preset'] = layout

    # ---- 溯源信息 ----
    from datetime import datetime
    from engine.core.document.identity import AUTHOR
    doc['source'] = profile.source or ''
    doc['learned_at'] = datetime.now().strftime('%Y-%m-%d')
    doc['author'] = AUTHOR

    return yaml.dump(doc, allow_unicode=True, default_flow_style=False, sort_keys=False)

# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
"""
Format and run-level parsing helpers for the Document Parser.

Extracted from parser.py to reduce file size.
Part of the core/document/parse pipeline.
"""
from __future__ import annotations

import logging

from docx.shared import Length
from docx.oxml.ns import qn

from engine.core.document.models import ParagraphFormat, RunFormat, Run
from engine.core.document.font_utils import get_effective_font

_logger = logging.getLogger(__name__)

# v2.21：run 内可产生文本的子元素（与 python-docx `CT_R.text` 的 xpath 选择集一致）
_W_R = qn("w:r")
_W_HYPERLINK = qn("w:hyperlink")
_RUN_TEXT_TAGS = frozenset((
    qn("w:br"), qn("w:cr"), qn("w:noBreakHyphen"), qn("w:ptab"), qn("w:t"), qn("w:tab"),
))

# v2.21：qn() 每次都要拼 "{ns}tag" 字符串（实测 63 万次调用 0.86s），
# 热路径上的标签全部预计算成模块常量。
_W_PPR = qn("w:pPr")
_W_JC = qn("w:jc")
_W_VAL = qn("w:val")
_W_SPACING = qn("w:spacing")
_W_LINE = qn("w:line")
_W_LINE_RULE = qn("w:lineRule")
_W_BEFORE = qn("w:before")
_W_AFTER = qn("w:after")
_W_IND = qn("w:ind")
_W_FIRST_LINE = qn("w:firstLine")
_W_FIRST_LINE_CHARS = qn("w:firstLineChars")
_W_LEFT = qn("w:left")
_W_START = qn("w:start")
_W_RIGHT = qn("w:right")
_W_END = qn("w:end")
_W_PAGE_BREAK_BEFORE = qn("w:pageBreakBefore")
_W_KEEP_NEXT = qn("w:keepNext")
_W_PBDR = qn("w:pBdr")
_W_BOTTOM = qn("w:bottom")
_W_RPR = qn("w:rPr")
_W_SZ = qn("w:sz")
_W_B = qn("w:b")
_W_I = qn("w:i")
_W_U = qn("w:u")
_W_COLOR = qn("w:color")
_W_STRIKE = qn("w:strike")


def run_text(r_el) -> str:
    """等价于 `run.text`，但不用 xpath（省掉每次重建命名空间字典的开销）。

    python-docx 的 `CT_R.text` 是
    `"".join(str(e) for e in self.xpath("w:br | w:cr | w:noBreakHyphen | w:ptab | w:t | w:tab"))`，
    这里改成直接遍历直接子元素 + 复用各元素自带的 `__str__`，语义完全一致
    （换行/制表符/分页符的文本等价由 python-docx 的 `__str__` 决定，不做二次实现）。
    """
    return "".join(str(e) for e in r_el if e.tag in _RUN_TEXT_TAGS)


def paragraph_text(p_el, run_cache: dict | None = None) -> str:
    """等价于 `paragraph.text`，并把每个 `w:r` 的文本写入 `run_cache` 供 parse_run 复用。

    语义与 python-docx 的 `CT_P.text` 一致：
    `"".join(e.text for e in self.xpath("w:r | w:hyperlink"))`，即只取直接子级的
    run 与超链接（超链接取其内部 run 的文本），document order。

    性能动因：300 页样例里每段调用 `para.text` 之后，`parse_run` 又会为每个 run
    再算一次 `run.text`，同一份文本被算两遍 —— 合计 3.5s（占解析 29%）。
    """
    parts = []
    cache = run_cache if run_cache is not None else {}
    for child in p_el:
        tag = child.tag
        if tag == _W_R:
            txt = run_text(child)
            cache[child] = txt
            parts.append(txt)
        elif tag == _W_HYPERLINK:
            parts.append("".join(run_text(r) for r in child if r.tag == _W_R))
    return "".join(parts)


_JC_MAP = {
    "left": "left", "start": "left",
    "center": "center",
    "right": "right", "end": "right",
    "both": "justify",
    "distribute": "left",
}

_TWIP_TO_PT = 20.0   # 1 磅 = 20 twips
# auto 行距下被 python-docx 特判成 SINGLE / ONE_POINT_FIVE / DOUBLE 的三档，
# 旧实现对其返回「未设置行距」，此处保持等价（见 parse_paragraph_format 注释）
_AUTO_SPACING_QUIRK = frozenset((240.0, 360.0, 480.0))


def read_page_break(ppr) -> bool:
    """读 w:pageBreakBefore（与 `para.paragraph_format.page_break_before` 等价）。"""
    if ppr is None:
        return False
    el = ppr.find(_W_PAGE_BREAK_BEFORE)
    if el is None:
        return False
    return (el.get(_W_VAL) or "true").strip().lower() not in ("false", "0", "off")


def _twips(el, attr):
    """取 twips 属性 → float；缺失/非法返回 None。attr 必须是已 qn() 过的键。"""
    if el is None:
        return None
    raw = el.get(attr)
    if raw is None or raw == "":
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def parse_paragraph_format(para, ppr=None) -> ParagraphFormat:
    """Parse paragraph-level formatting comprehensively.

    v2.21 性能：原实现全部走 python-docx 的 `para.alignment` / `pf.line_spacing` /
    `pf.left_indent` 等属性，每个属性访问都要经 `get_child_element`（内部 xpath，
    每次重建命名空间字典）。300 页样例实测本函数累计 3.8s，其中绝大部分是这类
    包装层开销 —— 而同一批数据直接从 `w:pPr` 读 XML 属性只需一次 find。

    语义保持一致：仍然只读「段落直接格式」，不做样式继承（继承由
    `_apply_style_fallback` 统一处理）；行距三态（multiple/exact/atLeast）
    的判定与数值换算规则与原先逐条对齐。
    """
    el = getattr(para, "_element", None)
    if el is None:
        el = getattr(para, "_p", None)
    if ppr is None and el is not None:
        ppr = el.find(_W_PPR)

    # ── 对齐 ──
    jc = ppr.find(_W_JC) if ppr is not None else None
    alignment = _JC_MAP.get(((jc.get(_W_VAL) or "") if jc is not None else "").lower(), "left")

    # ── 行距（w:line 单位 twips；lineRule 决定语义）──
    line_spacing_pt = None
    line_spacing_rule = None
    sp = ppr.find(_W_SPACING) if ppr is not None else None
    line = _twips(sp, _W_LINE)
    if line is not None:
        rule = ((sp.get(_W_LINE_RULE) or "auto").lower()) if sp is not None else "auto"
        if rule == "auto":
            if line in _AUTO_SPACING_QUIRK:
                # ⚠️ 与 v2.20 及更早版本逐字等价（勿轻改）：
                # python-docx 的 `_line_spacing_rule` 会把 auto + line=240/360/480
                # 特判成 SINGLE/ONE_POINT_FIVE/DOUBLE，而旧实现只比较
                # MULTIPLE/EXACTLY/AT_LEAST，于是这三档（单倍/1.5 倍/双倍）
                # 全部落空，行距被记为「未设置」。为避免改变既有检查结论，
                # 这里保持不变；若要修正（让 1.5 倍行距被真正识别），
                # 属独立缺陷修复，须重跑全部文种基线后再改。
                line_spacing_pt = None
                line_spacing_rule = None
            else:
                # 倍数行距：python-docx 语义为 line/240（倍数），本工具按 16pt 基准折磅
                line_spacing_pt = line / 240.0 * 16
                line_spacing_rule = "multiple"
        elif rule == "atleast":
            line_spacing_pt = round(line / _TWIP_TO_PT, 2)
            line_spacing_rule = "atLeast"
        else:  # exact / 未知 → 固定值
            line_spacing_pt = round(line / _TWIP_TO_PT, 2)
            line_spacing_rule = "exact"

    # ── 缩进 ──
    ind = ppr.find(_W_IND) if ppr is not None else None
    first_line_indent_pt = None
    left_indent_pt = None
    right_indent_pt = None
    if ind is not None:
        _fl = _twips(ind, _W_FIRST_LINE)
        if _fl is not None:
            first_line_indent_pt = round(_fl / _TWIP_TO_PT, 2)
        else:
            # python-docx 只读 w:firstLine，字符单位需回退（1 字符按 16pt 折算）
            _flc = _twips(ind, _W_FIRST_LINE_CHARS)
            if _flc is not None:
                first_line_indent_pt = round(_flc / 100.0 * 16, 2)
        _l = _twips(ind, _W_LEFT)
        if _l is None:
            _l = _twips(ind, _W_START)
        if _l is not None:
            left_indent_pt = round(_l / _TWIP_TO_PT, 2)
        _r = _twips(ind, _W_RIGHT)
        if _r is None:
            _r = _twips(ind, _W_END)
        if _r is not None:
            right_indent_pt = round(_r / _TWIP_TO_PT, 2)

    # ── 段前段后（缺失记 0，与原 `_safe_pt2(..., 0)` 一致）──
    keep_next_el = ppr.find(_W_KEEP_NEXT) if ppr is not None else None
    keep_with_next = None
    if keep_next_el is not None:
        _kv = (keep_next_el.get(qn("w:val")) or "true").lower()
        keep_with_next = _kv not in ("0", "false", "off")

    _before = _twips(sp, _W_BEFORE)
    _after = _twips(sp, _W_AFTER)
    space_before_pt = round(_before / _TWIP_TO_PT, 2) if _before is not None else 0
    space_after_pt = round(_after / _TWIP_TO_PT, 2) if _after is not None else 0

    # ── 段落下边框（v2.38.0：公文红色反线识别）──
    border_bottom = None
    _pbdr = ppr.find(_W_PBDR) if ppr is not None else None
    if _pbdr is not None:
        _bot = _pbdr.find(_W_BOTTOM)
        if _bot is not None:
            border_bottom = {
                "val": _bot.get(_W_VAL) or "",
                "sz": _bot.get(_W_SZ) or "",
                "color": (_bot.get(_W_COLOR) or "").upper(),
            }

    return ParagraphFormat(
        alignment=alignment,
        line_spacing_pt=line_spacing_pt,
        line_spacing_rule=line_spacing_rule,
        first_line_indent_pt=first_line_indent_pt,
        left_indent_pt=left_indent_pt,
        right_indent_pt=right_indent_pt,
        space_before_pt=space_before_pt,
        space_after_pt=space_after_pt,
        keep_with_next=keep_with_next,
        border_bottom=border_bottom,
    )


def parse_run(run, index: int, text: str | None = None) -> Run:
    """Parse a single text run with full font information.

    v2.20 性能：原实现通过 python-docx 的 `run.font.*` 逐个取属性，每次属性访问都走
    `xpath()`（每次重建命名空间字典，实测 ~58µs/次），24k 个 run × 8 次访问 ≈ 8s。
    改为一次定位 `w:rPr`，在其上用 lxml 的 `find()` 直接读 sz/color/b/i/u/strike，
    语义与原先一致（仍是 run 的直接格式，不含样式继承；继承由 _apply_style_fallback 处理）。

    v2.21：`text` 可由调用方传入（段落解析时已随 `paragraph_text` 一并算好），
    避免同一段文本被 `para.text` 与 `run.text` 各算一遍。
    """
    if text is None:
        text = run.text                   # 独立调用时的兼容路径
    el = run._element
    rpr = el.find(_W_RPR)

    font_size_pt = None
    bold = italic = underline = _strikethrough = False
    color_rgb = None
    if rpr is not None:
        sz = rpr.find(_W_SZ)
        if sz is not None:
            try:
                font_size_pt = round(int(sz.get(_W_VAL)) / 2, 1)   # 半磅 → 磅
            except (TypeError, ValueError) as e:
                _logger.warning(f"字号解析失败: {e}")

        b = rpr.find(_W_B)
        if b is not None:
            val = (b.get(_W_VAL) or "true").strip().lower()
            bold = val not in ("false", "0", "off")
        i = rpr.find(_W_I)
        if i is not None:
            val = (i.get(_W_VAL) or "true").strip().lower()
            italic = val not in ("false", "0", "off")
        u = rpr.find(_W_U)
        if u is not None:
            val = (u.get(_W_VAL) or "single").strip().lower()
            underline = val not in ("none", "0", "off")
        color = rpr.find(_W_COLOR)
        if color is not None:
            val = color.get(_W_VAL)
            if val and val.lower() != "auto":
                color_rgb = val.upper()

    # 通过 XML 检测删除线（python-docx 1.2.0 无 font.strikethrough）
    # V2.3 修复：w:val 布尔取值须处理 OOXML 全套写法（true/1/on 为真；
    # false/0/off 为假）。原实现只认 'false'，导致 <w:strike w:val="0"/>
    # （无删除线）被误判为真删除线，optimize 的 clean_path_b_markers 会
    # 借此删掉标题/正文 run，进而丢失字体（全部回退为仿宋_GB2312）。
    if rpr is not None:
        strike_elem = rpr.find(_W_STRIKE)
        if strike_elem is not None:
            val = strike_elem.get(_W_VAL, 'true')
            _strikethrough = val.strip().lower() not in ('false', '0', 'off')

    effective_font = get_effective_font(run, rpr=rpr, text=text)

    return Run(
        text=text or "",
        index=index,
        format=RunFormat(
            font_name=effective_font,
            font_size_pt=font_size_pt,
            bold=bold,
            italic=italic,
            underline=underline,
            strikethrough=_strikethrough,
            color=color_rgb,
        ),
    )


def _safe_pt2(value, default: float | None = None) -> float | None:
    """Safely convert a docx Length (EMU) to points float."""
    try:
        if value is None:
            return default
        # Twips/Emu/Length 对象直接用 .pt，int 用 Length 包装
        if hasattr(value, 'pt'):
            return round(value.pt, 2)
        return round(Length(int(value)).pt, 2)
    except Exception:
        return default

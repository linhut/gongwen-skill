# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
"""
统一值解析工具（跨模块#3 修复）。

消除 modifier.py / template_builder.py / style_profile.py 中的重复实现，
提供统一的值解析接口：pt / mm / indent / twips。
"""
from __future__ import annotations
from typing import Optional

import logging
import re

logger = logging.getLogger(__name__)


def parse_pt(value: str | float | None) -> Optional[float]:
    """解析 '16pt' / 16 → pt。"""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace("pt", "").strip())
    except (ValueError, TypeError):
        logger.warning(f"无法解析 pt 值: {value!r}")
        return None


def parse_mm(value: str | float | None) -> Optional[float]:
    """解析 '3.7cm' / '37mm' / 37 → mm。"""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    try:
        if "cm" in s:
            return float(s.replace("cm", "").strip()) * 10
        if "mm" in s:
            return float(s.replace("mm", "").strip())
        return float(s)
    except (ValueError, TypeError):
        logger.warning(f"无法解析 mm 值: {value!r}")
        return None


def parse_indent(value: str | float | None, em_base: float = 16.0) -> Optional[float]:
    """解析 '2em' / '32pt' / 32 → pt。

    em_base：1em 折算的磅值。公文正文三号(16pt)用默认 16；技术文档正文五号
    (10.5pt)须传 10.5，否则"首行缩进2字符"会被算成 32pt 而非 21pt。
    """
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    try:
        if "em" in s:
            return round(float(s.replace("em", "").strip()) * em_base, 2)
        return float(s.replace("pt", "").strip())
    except (ValueError, TypeError):
        logger.warning(f"无法解析缩进值: {value!r}")
        return None


def em_base_pt(rules: dict | None) -> float:
    """em 换算基准：优先取规则里的正文字号（body.size），否则按公文三号 16pt。"""
    try:
        size = ((rules or {}).get("body") or {}).get("size")
        val = parse_pt(size)
        if val and val > 0:
            return float(val)
    except Exception:
        pass
    return 16.0


def parse_twips_to_pt(val: str | int | None) -> Optional[float]:
    """缇(twips) → pt（1/20 磅）。NS14 修复：0 值返回 0.0 而非 None。"""
    if val is None:
        return None
    try:
        return round(int(val) / 20.0, 1)
    except (ValueError, TypeError):
        return None


def parse_twips_to_mm(val: str | int | None) -> Optional[float]:
    """缇(twips) → mm（1 英寸 = 1440 缇 = 25.4mm，1mm ≈ 56.6929 缇）。NS14 修复：0 值返回 0.0 而非 None。"""
    if val is None:
        return None
    try:
        return round(int(val) / 56.6929, 1)
    except (ValueError, TypeError):
        return None


# 倍数行距换算基准：模型内 line_spacing_pt 对 multiple 规则以 16pt/倍表示
# （与 parser_format 的 ×16、_generator_helpers 的 /16×240 对称）
LINE_SPACING_UNIT_PT = 16.0


def parse_line_spacing(value) -> tuple[Optional[float], str]:
    """解析行距配置 → (pt 值, 行距规则)。

    - "30pt" / 30        → (30.0, "exact")    固定值行距
    - "1.5倍" / "1.5 倍"  → (24.0, "multiple") 倍数行距（×16pt 折算，与解析器一致）
    - "1.5行" / "1.5行距" → 同上
    - "单倍" / "1倍"      → (16.0, "multiple")
    - "最小值30pt"        → (30.0, "atLeast")
    无法识别返回 (None, "exact")。
    """
    if value is None:
        return None, "exact"
    if isinstance(value, (int, float)):
        return float(value), "exact"
    s = str(value).strip().replace("　", "")
    if not s:
        return None, "exact"
    rule = "exact"
    if s.startswith("最小值") or "atLeast" in s.lower():
        rule = "atLeast"
        s = s.replace("最小值", "")
    if "单倍" in s:
        return LINE_SPACING_UNIT_PT, "multiple"
    m = re.search(r"(\d+(?:\.\d+)?)\s*(倍|行)", s)
    if m:
        return round(float(m.group(1)) * LINE_SPACING_UNIT_PT, 1), "multiple"
    if "倍" in s or "行距" in s:
        return None, rule
    try:
        return float(s.replace("pt", "").replace("磅", "").strip()), rule
    except (ValueError, TypeError):
        return None, rule

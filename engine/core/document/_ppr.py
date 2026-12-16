# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""engine.core.document._ppr -- 按 OOXML schema 顺序写 ``<w:pPr>`` 子元素。

为什么要这个模块：``<w:pPr>`` 的子元素在 ECMA-376 里是**有序序列**，
python-docx 生成的元素靠 ``insert_element_before`` 维护顺序，而我们多处用
``pPr.append(...)`` 直接追加，于是出现 ``w:jc`` 在 ``w:ind`` 之前、
``w:spacing`` 在 ``w:ind`` 之后这类错序。

后果不是"格式略偏"，而是 Word 直接判定文档损坏：
页脚里写成 ``<w:jc/><w:ind/>``，Word 打开报「文件可能已经损坏」而拒绝打开
（实测：删掉该页脚引用后同一文档可以正常打开）。正文里的错序 Word 有时容忍，
但换 Word 版本/WPS 就可能翻车，统一按 schema 顺序插入才能根治。
"""
from __future__ import annotations

import os

from docx.oxml.ns import qn

__all__ = ["PPR_ORDER", "set_pPr_child", "PPR_ORDER_INDEX", "ppr_legacy_mode"]

#: ECMA-376 CT_PPrBase/CT_PPr 规定的子元素先后顺序
PPR_ORDER = [
    "w:pStyle", "w:keepNext", "w:keepLines", "w:pageBreakBefore", "w:framePr",
    "w:widowControl", "w:numPr", "w:suppressLineNumbers", "w:pBdr", "w:shd",
    "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap",
    "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN",
    "w:bidi", "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind",
    "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
    "w:textDirection", "w:textAlignment", "w:textboxTightWrap",
    "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange",
]

PPR_ORDER_INDEX = {tag: i for i, tag in enumerate(PPR_ORDER)}


def _local_tag(element) -> str:
    """把 ``{ns}pBdr`` 变成 ``w:pBdr``；未知命名空间返回空串。"""
    tag = element.tag
    if not isinstance(tag, str):
        return ""
    m = tag.rsplit("}", 1)
    if len(m) != 2:
        return ""
    return "w:" + m[1]


def ppr_legacy_mode() -> bool:
    """应急开关：``GONGWEN_PPR_LEGACY=1`` 时退回到 v2.22 的"直接 append"行为。

    仅在**顺序修复本身出问题**（例如某个 Word/WPS 版本对顺序更敏感、
    或用户模板依赖旧顺序）时使用，属于临时回退手段，不作为长期选项。
    """
    return os.environ.get("GONGWEN_PPR_LEGACY", "").strip().lower() in (
        "1", "true", "yes", "on")


def set_pPr_child(pPr, element):
    """把 ``element`` 按 schema 顺序放进 ``pPr``，同标签旧元素先删掉。

    ``GONGWEN_PPR_LEGACY=1`` 时改为纯 append（v2.22 行为），供紧急回退。

    Args:
        pPr: ``<w:pPr>`` 元素（python-docx 的 CT_PPr 或 lxml 元素均可）
        element: 待插入的子元素
    Returns:
        插入后的 ``pPr``
    """
    if ppr_legacy_mode():
        pPr.append(element)
        return pPr
    tag = _local_tag(element)
    if not tag:
        pPr.append(element)
        return pPr
    # 同标签只保留一个
    for old in list(pPr.findall(qn(tag))):
        pPr.remove(old)
    idx = PPR_ORDER_INDEX.get(tag)
    if idx is None:          # 未知元素：按最后追加，保持兼容
        pPr.append(element)
        return pPr
    for child in list(pPr):
        ci = PPR_ORDER_INDEX.get(_local_tag(child))
        if ci is not None and ci > idx:
            child.addprevious(element)
            return pPr
        if ci is None:
            # 未知元素之后插入（保守：放在最末）
            continue
    pPr.append(element)
    return pPr

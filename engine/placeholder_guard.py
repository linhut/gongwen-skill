# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""占位符残留拦截 + 专名码点回显（只提示不阻断）。

实战教训（2026-12-28）：Agent 读取源表格时，终端文本通道把人名替换成了双花括号
大写标识形式的隐私掩码占位符（如 TERM_ 前缀加小写十六进制后缀）。Agent 既没有回问
用户，也没有绕开文本层按 Unicode 码点直读源单元格，而是按上下文猜了一个同音形近的
名字，一字之差导致整份发言稿（文件名 + 正文 + 工作日志三处一致）报废。

本模块提供两道确定性防线：

1. **残留扫描**：成品文档里只要出现掩码占位符（双花括号包裹的大写标识，如
   TERM_ / PASSWORD_ / NAME_ 前缀），一律判为不可交付。挂载在 ``audit``（只读诊断）
   与 ``draft``（成品扫描，只提示不阻断）。
2. **码点回显**：``codepoints()`` 把专名转成 ``U+6BDB U+7433`` 形式，供 Agent
   在写入文件名/正文前，把源数据与第二来源逐字比对——不回显明文也能核对。

注意：写测试或示例时不要在源码里放字面占位符 token——文本通道会把掩码 token
还原成真实值，落盘即明文。测试一律用拼接构造。

本模块永不抛出业务异常、不影响退出码；判定「写错字」仍需 Agent 回源核对。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

__all__ = [
    "PLACEHOLDER_RE",
    "find_placeholders",
    "scan_paragraph_texts",
    "scan_docx",
    "codepoints",
]

#: 隐私掩码占位符：双花括号包裹、以大写字母开头的标识（TERM_ / PASSWORD_ / NAME_ …）。
#: 首字符大写、其余字符大小写不限——掩码后缀是小写十六进制（如 TERM_ffncf23p），
#: 只允许大写会漏检；首字母大写的要求又排除了正文里双花括号小写变量的合法用法。
PLACEHOLDER_RE = re.compile(r"\{\{[A-Z][A-Za-z0-9_]*\}\}")


def find_placeholders(text: str) -> List[str]:
    """返回 ``text`` 中出现的全部占位符（保持出现顺序，不去重）。"""
    if not text:
        return []
    return PLACEHOLDER_RE.findall(text)


def codepoints(text: str) -> str:
    """把字符串逐字转为 ``U+6BDB U+7433`` 形式（不回显明文，供日志/比对使用）。

    空白字符原样跳过；非字符串输入先转 ``str``。
    """
    chars = [ch for ch in str(text) if not ch.isspace()]
    return " ".join(f"U+{ord(ch):04X}" for ch in chars)


def scan_paragraph_texts(texts: Sequence[str]) -> List[Tuple[int, str, str]]:
    """扫描段落文本，返回 ``(段落下标, 占位符, 上下文片段)`` 列表。"""
    hits: List[Tuple[int, str, str]] = []
    for idx, text in enumerate(texts):
        for ph in find_placeholders(text or ""):
            pos = text.find(ph)
            start, end = max(0, pos - 12), min(len(text), pos + len(ph) + 12)
            hits.append((idx, ph, text[start:end]))
    return hits


def scan_docx(path: str | Path) -> List[Tuple[int, str, str]]:
    """只读扫描 .docx 正文、表格、页眉页脚中的占位符残留。文件不可读时返回空列表。"""
    try:
        from docx import Document

        doc = Document(str(path))
        texts = [p.text for p in doc.paragraphs]
        # 表格单元格也纳入：名单、责任分工表是专名最常出现的位置
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    texts.extend(p.text for p in cell.paragraphs)
        for section in doc.sections:
            for part in (section.header, section.footer):
                texts.extend(p.text for p in part.paragraphs)
    except Exception:  # noqa: BLE001 - 诊断类函数：读不了就当没有，不向上抛
        return []
    return scan_paragraph_texts(texts)


def summarize_hits(hits: Sequence[Tuple[int, str, str]]) -> Dict[str, Any]:
    """把扫描结果整理成可嵌入 JSON 报告的字典。"""
    return {
        "count": len(hits),
        "placeholders": sorted({ph for _, ph, _ in hits}),
        "hits": [{"paragraph": i, "placeholder": ph, "context": ctx} for i, ph, ctx in hits],
    }

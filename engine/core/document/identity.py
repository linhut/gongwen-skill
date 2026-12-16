# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
"""
文档身份与尾部 AI 声明（唯一事实来源）。

- AUTHOR：所有由本 skill 新建/生成的文档，核心属性 author / last_modified_by 统一写该值。
- AI_DECLARATION_TEXT：文末 AI 声明，只写工具名，不带个人/平台信息。
- normalize_ai_declaration：把 Agent 平台（WorkBuddy/CodeBuddy/Claude 等）写入的
  通用 AI 声明统一改写为本 skill 声明，并保证声明唯一且位于文末，
  避免 skill 声明被 Agent 声明"替代"或重复出现两段。
"""
from __future__ import annotations

import re
import logging
from typing import Any, Dict

logger = logging.getLogger(__name__)

AUTHOR = "Jose AI"
TOOL_SIGNATURE = "GongWen-skill-AI"
AI_DECLARATION_TEXT = f"（内容由{TOOL_SIGNATURE}生成，仅供参考）"

# 视为"已是本 skill 声明"的标记（兼容历史大小写变体）
SKILL_DECL_MARKERS = ("GongWen-skill-AI", "GongWen-Skill-AI", "gongwen-skill-AI",
                      "Gongwen-skill-AI")

_W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'

_AI_TOKEN_RE = re.compile(
    r"(AIGC|AI|人工智能|大模型|智能体|WorkBuddy|CodeBuddy|Claude|ChatGPT|GPT|DeepSeek|"
    r"豆包|Kimi|通义|文心|Copilot|Gemini|Cursor|Trae)", re.IGNORECASE)
_ACTION_RE = re.compile(r"(生成|创作|制作|辅助|整理|撰写)")
_PREFIX_RE = re.compile(r"^[\s\(（\[【\-—–*•·]*(本文档|本文件|本内容|本材料|以上内容|内容|该文档|此文档|由|本)")
_MAX_LEN = 80


def is_skill_declaration(text: str | None) -> bool:
    """文本是否已是本 skill 的 AI 声明。"""
    if not text:
        return False
    return any(m in text for m in SKILL_DECL_MARKERS)


def is_agent_declaration(text: str | None) -> bool:
    """文本是否为 Agent 平台/通用 AI 声明（非本 skill 声明）。

    判定刻意保守，避免误伤正文：短段（≤80 字）+ 含 AI/平台词 + 含"生成/创作"类动作词
    + 形如声明（括号包裹 / 以"本文档、本内容、内容由…"开头 / 含"仅供参考"）。
    """
    if not text or is_skill_declaration(text):
        return False
    t = text.strip()
    if not t or len(t) > _MAX_LEN:
        return False
    if not _AI_TOKEN_RE.search(t) or not _ACTION_RE.search(t):
        return False
    wrapped = (t[0] in "（([【" and t[-1] in "）)]】")
    return wrapped or "仅供参考" in t or bool(_PREFIX_RE.match(t))


def is_ai_declaration(text: str | None) -> bool:
    """任意来源的 AI 声明（skill 或 Agent）。"""
    return is_skill_declaration(text) or is_agent_declaration(text)


def set_document_author(doc: Any, title: str | None = None) -> None:
    """写入核心属性：作者与最后修改者统一为 AUTHOR（失败不中断主流程）。"""
    try:
        props = doc.core_properties
        props.author = AUTHOR
        props.last_modified_by = AUTHOR
        if title:
            props.title = title
    except Exception as e:  # pragma: no cover - 元数据失败不影响正文
        logger.warning(f"Failed to set document author: {e}")


def _para_text(p: Any) -> str:
    return ''.join(t.text or '' for t in p.iter(f'{{{_W}}}t'))


def _set_para_text(p: Any, text: str) -> None:
    """把段落所有 w:t 合并为一个 run 的文本（保留首个 run 的格式）。"""
    ts = list(p.iter(f'{{{_W}}}t'))
    if not ts:
        return
    ts[0].text = text
    for extra in ts[1:]:
        extra.text = ''


def normalize_ai_declaration_xml(root: Any) -> bool:
    """XML 层归一化（供 lxml 直操作的模块使用，如修订注入器）。

    - Agent 通用声明 → 改写为本 skill 声明文本
    - 多段 skill 声明 → 仅保留最后一段
    返回：归一化后文档中是否存在 skill 声明。
    """
    body = root.find(f'{{{_W}}}body')
    if body is None:
        return False
    skill_paras: list = []
    for p in body.findall(f'{{{_W}}}p'):
        txt = _para_text(p)
        if is_skill_declaration(txt):
            skill_paras.append(p)
        elif is_agent_declaration(txt):
            _set_para_text(p, AI_DECLARATION_TEXT)
            skill_paras.append(p)
    for dup in skill_paras[:-1]:
        body.remove(dup)
    if skill_paras and _para_text(skill_paras[-1]) != AI_DECLARATION_TEXT:
        _set_para_text(skill_paras[-1], AI_DECLARATION_TEXT)   # 历史变体 → 规范文本
    return bool(skill_paras)


def _format_declaration(para: Any) -> None:
    """声明段落统一格式：居中、Annotation 样式标记、楷体_GB2312 9pt 黑色。"""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor
    from engine.core.document.font_utils import set_run_font

    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pPr = para._element.get_or_add_pPr()
    pStyle = pPr.find(qn('w:pStyle'))
    if pStyle is None:
        pStyle = OxmlElement('w:pStyle')
        pPr.insert(0, pStyle)          # pStyle 必须位于 pPr 首位
    pStyle.set(qn('w:val'), 'Annotation')
    for r in para.runs:
        set_run_font(r, '楷体_GB2312')
        r.font.size = Pt(9)
        r.font.color.rgb = RGBColor(0x00, 0x00, 0x00)


def normalize_ai_declaration(doc: Any, no_ai_declaration: bool = False) -> Dict[str, Any]:
    """python-docx 层归一化（供 generator 使用）。

    1. Agent 平台写入的通用 AI 声明 → 改写为本 skill 声明文本
    2. 多段声明 → 仅保留一段
    3. 声明段落移至正文最末（sectPr 之前）并统一格式
    4. 文档没有声明 → 在文末新增

    Returns:
        {"replaced": 改写的 Agent 声明数, "removed": 删除的重复声明数,
         "added": 是否新增, "skipped": 是否因 no_ai_declaration 跳过}
    """
    if no_ai_declaration:
        return {"replaced": 0, "removed": 0, "added": False, "skipped": True}
    body = doc.element.body
    skill_elems: list = []
    agent_elems: list = []
    for p in body.findall(f'{{{_W}}}p'):
        txt = _para_text(p)
        if is_skill_declaration(txt):
            skill_elems.append(p)
        elif is_agent_declaration(txt):
            agent_elems.append(p)

    for p in agent_elems:
        _set_para_text(p, AI_DECLARATION_TEXT)
        skill_elems.append(p)

    removed = max(0, len(skill_elems) - 1)
    for dup in skill_elems[:-1]:
        body.remove(dup)

    from docx.text.paragraph import Paragraph

    if skill_elems:
        p_elem = skill_elems[-1]
        body.remove(p_elem)
        sect = body.find(f'{{{_W}}}sectPr')
        if sect is not None:
            sect.addprevious(p_elem)
        else:
            body.append(p_elem)
        if _para_text(p_elem) != AI_DECLARATION_TEXT:
            _set_para_text(p_elem, AI_DECLARATION_TEXT)      # 历史变体 → 规范文本
        _format_declaration(Paragraph(p_elem, doc._body))
        return {"replaced": len(agent_elems), "removed": removed, "added": False, "skipped": False}

    para = doc.add_paragraph()
    run = para.add_run(AI_DECLARATION_TEXT)
    _format_declaration(para)
    return {"replaced": 0, "removed": 0, "added": True, "skipped": False}

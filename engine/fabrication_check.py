# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""防编造机检（O1 MVP，词表级退化模式）——默认关闭、显式开启、只提示不阻断。

设计依据《gongwen-skill 优化升级收益与风险决策分析》（2026-12-02）O1：
- **空素材退化模式**：无素材事实池（``--source`` 场景）时退化为
  "纯词表检测"，本模块即该退化形态——纯正则、可离线、零网络零 LLM。
- **置信度分级**：高置信（疑似发文字号）直标 P1；中置信（无出处
  精确数据、疑似人物讲话）标 P1 待核验；低置信（AI 腔表达）只标
  P2 表达风险。低置信不直接判编造，而是提示人工确认。
- **与 fact_check 互补而非重复**：fact_check 是事后核验（文档 vs
  背景资料/互联网，依赖 LLM/网络）；本模块是事前确定性拦截
  （词表级，挂载在生成类命令 draft/md2docx/generate 与
  optimize-content 的 ``--no-fabrication``）。
- **口径统一**：AI 腔词表唯一来源为 engine.style_fingerprint（O2）；
  事实类批注复用「事实核验员」角色。
- **只提示不阻断**：本模块永不抛出业务异常、不影响退出码。

用法：
  from engine.fabrication_check import check_paragraph_texts, check_docx
  report = check_paragraph_texts(["根据省府发〔2024〕12号文件……"])
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from engine.style_fingerprint import (
    AI_PATTERNS,
    AI_WORDS,
    META_DISCOURSE_WORDS,
    _protected,  # 引号区间 + 白名单区间保护（与 O2 同一实现）
    _count_hits,
    _count_pattern_hits,
)

__all__ = [
    "FabricationFinding", "FabricationReport",
    "check_paragraph_texts", "check_docx", "load_allowlist",
]

# ---------------------------------------------------------------------------
#  规则词表与模式（词表级 MVP；事实池比对属后续版本）
# ---------------------------------------------------------------------------

# FAB-DOC-001 疑似发文字号（高置信）：文号不得凭记忆填写（强制规则 9）
_DOC_NO_RE = re.compile(r"[\u4e00-\u9fa5]{1,6}[〔\[]\s*\d{4}\s*[〕\]]\s*\d{1,6}\s*号")

# FAB-DATA-001 无出处精确数据（中置信）：金额/百分比/规模数字缺出处标注
_DATA_RE = re.compile(r"\d+(?:\.\d+)?(?:%|％|亿元|万元|亿|万)(?!年)")
_DATA_ATTRIBUTION = (
    "据", "来源", "统计", "截至", "数据显示", "资料显示", "测算",
    "审计", "公报", "年报", "调研", "简介",
)

# FAB-PERSON-001 疑似人物+职务+讲话行为（中置信）：人事信息须来源明确
_TITLE_ALT = (
    "省委书记|省长|市长|区长|县委书记|区委书记|局长|厅长|部长|主任|书记|"
    "董事长|总经理|院长|校长|行长|司令员|政委"
)
_VERB_ALT = (
    "指出|强调|要求|表示|会见|主持|看望|调研|批示"
)
_LEADER_NAME_FIRST_RE = re.compile(
    r"([\u4e00-\u9fa5]{2,3})(?:" + _TITLE_ALT + r")(?:" + _VERB_ALT + r")")
_LEADER_TITLE_FIRST_RE = re.compile(
    r"(?:" + _TITLE_ALT + r")([\u4e00-\u9fa5]{2,3})(?:" + _VERB_ALT + r")")
# 职务前缀误吸保护：人名候选含行政区划/机构字时不是人名（"县水务局长指出"）
_NAME_STOP_CHARS = set("省市县区乡镇盟旗局厅部处科所院校司办组队会团营连班村街")

# FAB-STYLE-001 AI 腔表达（低置信，P2）：词表复用 O2（engine.style_fingerprint）

# FAB-OUT-001 过度承诺/夸张表述（P2）：公文克制，不用绝对化表述
_OVERCLAIM_WORDS: Tuple[str, ...] = (
    "万无一失", "百分之百", "彻底解决", "一劳永逸", "绝对安全",
    "史无前例", "前所未有", "空前", "无比", "极为", "极其",
    "独一无二", "全球领先", "世界领先", "完美",
)

_MIN_PARA_CHARS = 10  # 过短段（标题/落款/日期行）不参与检查


def load_allowlist(path: str | Path) -> List[str]:
    """加载放行清单（txt 每行一个短语，或 YAML/JSON 列表）。"""
    from engine.style_fingerprint import load_style_allowlist
    return load_style_allowlist(path)


# ---------------------------------------------------------------------------
#  数据结构
# ---------------------------------------------------------------------------

@dataclass
class FabricationFinding:
    """单条防编造检出项（只提示，不阻断）。"""
    rule_id: str          # FAB-DOC-001 / FAB-DATA-001 / FAB-PERSON-001 /
    # FAB-STYLE-001 / FAB-META-001 / FAB-OUT-001
    severity: str         # P1（事实风险，人工必须确认）/ P2（表达风险）
    confidence: str       # 高 / 中 / 低（低置信不判编造，只提示）
    category: str         # 编造风险 / 表达风险
    message: str
    paragraph_index: int = 0
    match_text: str = ""
    suggestion: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rule_id": self.rule_id, "severity": self.severity,
            "confidence": self.confidence, "category": self.category,
            "message": self.message, "paragraph_index": self.paragraph_index,
            "match_text": self.match_text, "suggestion": self.suggestion,
        }


@dataclass
class FabricationReport:
    """防编造机检报告。"""
    document: str = ""
    findings: List[FabricationFinding] = field(default_factory=list)

    @property
    def p1_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "P1")

    @property
    def p2_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "P2")

    def summary_text(self) -> str:
        lines = [
            "═══ 防编造机检摘要（O1 词表级 MVP，只提示不阻断）═══",
            f"文档：{self.document}",
            f"检出：P1 编造风险 {self.p1_count} 项 / P2 表达风险 {self.p2_count} 项",
            "─────────────────",
        ]
        for f in self.findings:
            lines.append(f"[{f.severity}][{f.rule_id}] 段{f.paragraph_index}："
                         f"{f.message}")
            if f.suggestion:
                lines.append(f"       → {f.suggestion}")
        lines.append("─────────────────")
        lines.append("本机检为词表级退化模式（无素材事实池），检出项均需人工确认；"
                     "确属无误的可忽略，或用放行清单压误报。")
        lines.append("═══════════════════")
        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "document": self.document,
            "mode": "wordlist_mvp",
            "p1_count": self.p1_count,
            "p2_count": self.p2_count,
            "findings": [f.to_dict() for f in self.findings],
        }


# ---------------------------------------------------------------------------
#  检查实现
# ---------------------------------------------------------------------------

def _check_paragraph(idx: int, text: str,
                     allowlist: Iterable[str]) -> List[FabricationFinding]:
    """对单段执行全部词表规则。"""
    findings: List[FabricationFinding] = []
    if len(text.strip()) < _MIN_PARA_CHARS:
        return findings
    protected = _protected(text, allowlist)

    # ---- FAB-DOC-001 疑似发文字号（高置信，引号内同样提示——伪造引用风险）----
    for m in _DOC_NO_RE.finditer(text):
        findings.append(FabricationFinding(
            rule_id="FAB-DOC-001", severity="P1", confidence="高",
            category="编造风险",
            message=f"疑似发文字号「{m.group(0)}」",
            paragraph_index=idx, match_text=m.group(0),
            suggestion="发文字号不得凭记忆填写：请与来源素材逐字核对，"
                       "无法确认时改为 [XXXX]XX号 占位"))

    # ---- FAB-DATA-001 无出处精确数据（中置信）----
    if not any(w in text for w in _DATA_ATTRIBUTION):
        for m in _DATA_RE.finditer(text):
            findings.append(FabricationFinding(
                rule_id="FAB-DATA-001", severity="P1", confidence="中",
                category="编造风险",
                message=f"精确数据「{m.group(0)}」缺少出处标注",
                paragraph_index=idx, match_text=m.group(0),
                suggestion="补充来源（据/统计/截至等）或人工核实；"
                           "未经确认的数据改为 [XXX] 占位"))

    # ---- FAB-PERSON-001 疑似人物+职务+讲话（中置信）----
    for m in _LEADER_NAME_FIRST_RE.finditer(text):
        name = m.group(1)
        if _NAME_STOP_CHARS & set(name):
            continue  # 职务前缀误吸（如"县水务局长指出"），放行
        # 前导汉字守卫：人名候选紧贴前一个汉字时，多为机构名/职务的
        # 组合词片段（"县水务局长""市场监管局长"），放行
        prev = text[m.start() - 1] if m.start() > 0 else ""
        if prev and "\u4e00" <= prev <= "\u9fff":
            continue
        snippet = m.group(0)
        findings.append(FabricationFinding(
            rule_id="FAB-PERSON-001", severity="P1", confidence="中",
            category="编造风险",
            message=f"疑似人物+职务+讲话行为「{snippet}」",
            paragraph_index=idx, match_text=snippet,
            suggestion="人事信息必须来源明确：请核对职务与姓名，"
                       "无法确认时用 [XXX领导姓名] 占位"))
    for m in _LEADER_TITLE_FIRST_RE.finditer(text):
        name = m.group(1)
        if _NAME_STOP_CHARS & set(name):
            continue
        snippet = m.group(0)
        findings.append(FabricationFinding(
            rule_id="FAB-PERSON-001", severity="P1", confidence="中",
            category="编造风险",
            message=f"疑似人物+职务+讲话行为「{snippet}」",
            paragraph_index=idx, match_text=snippet,
            suggestion="人事信息必须来源明确：请核对职务与姓名，"
                       "无法确认时用 [XXX领导姓名] 占位"))

    # ---- FAB-STYLE-001 / FAB-META-001 AI 腔与元话语（低置信，P2，引号内放行）----
    ai_hits = _count_hits(text, AI_WORDS, protected)
    for w, n in sorted(ai_hits.items(), key=lambda kv: -kv[1]):
        findings.append(FabricationFinding(
            rule_id="FAB-STYLE-001", severity="P2", confidence="低",
            category="表达风险",
            message=f"AI 腔表达「{w}」×{n}",
            paragraph_index=idx, match_text=w,
            suggestion="按对应文种风格提示词改写为平实直陈"))
    for ph in _count_pattern_hits(text, protected):
        findings.append(FabricationFinding(
            rule_id="FAB-STYLE-001", severity="P2", confidence="低",
            category="表达风险",
            message=f"AI 腔句式「{ph['text']}」（{ph['pattern']}）",
            paragraph_index=idx, match_text=ph["text"],
            suggestion="按对应文种风格提示词改写为平实直陈"))
    meta_hits = _count_hits(text, META_DISCOURSE_WORDS, protected)
    for w, n in sorted(meta_hits.items(), key=lambda kv: -kv[1]):
        findings.append(FabricationFinding(
            rule_id="FAB-META-001", severity="P2", confidence="低",
            category="表达风险",
            message=f"元话语「{w}」×{n}",
            paragraph_index=idx, match_text=w,
            suggestion="删除元话语后直陈事实（公文不使用旁白式说理）"))

    # ---- FAB-OUT-001 过度承诺/夸张（P2）----
    over_hits = _count_hits(text, _OVERCLAIM_WORDS, protected)
    for w, n in sorted(over_hits.items(), key=lambda kv: -kv[1]):
        findings.append(FabricationFinding(
            rule_id="FAB-OUT-001", severity="P2", confidence="中",
            category="表达风险",
            message=f"过度承诺/夸张表述「{w}」×{n}",
            paragraph_index=idx, match_text=w,
            suggestion="公文表述客观克制：改为可核验的具体表述"))

    return findings


def check_paragraph_texts(texts: Sequence[str],
                          allowlist: Optional[Iterable[str]] = None,
                          source: str = "") -> FabricationReport:
    """对段落文本序列执行防编造词表检查（纯函数，只提示不阻断）。

    allowlist：放行短语集合（追加内置白名单）；source：报告里的文档名。
    """
    allow = list(allowlist or [])
    report = FabricationReport(document=source or "（内存段落）")
    for idx, text in enumerate(texts):
        report.findings.extend(_check_paragraph(idx, text, allow))
    return report


def check_docx(path: str | Path,
               allowlist: Optional[Iterable[str]] = None) -> FabricationReport:
    """对 .docx 文档执行防编造词表检查（只读，复用引擎解析层含文本框）。"""
    from engine.core.document.parser import parse_docx
    model = parse_docx(str(path))
    texts = [p.text for p in model.paragraphs]
    report = check_paragraph_texts(texts, allowlist=allowlist,
                                   source=str(path))
    return report

# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""文风量化指纹（O2 MVP）——四维确定性指标 + 评分，只提示不阻断。

设计依据《gongwen-skill 优化升级收益与风险决策分析》（2026-12-02）O2：
- 定位分工：风格提示词（prompts/style-prompts.md）管"怎么写"，
  本模块管"写得对不对 AI"——两者口径冲突时以本模块的"提示"为准，
  不得据评分阻断交付（评分只作 P1 级建议）。
- 语料基线按文种区分（通知 vs 讲话稿句长差异大），支持
  ``--baseline`` 自定义覆盖 + 白名单保护行业规范词。
- 词表唯一来源：本模块的 AI 词表同时被 engine.fabrication_check（O1）
  复用，避免出现两套口径。

四维指标：
  1. ai_word_density   AI 腔词密度（每千字，去引号内容与白名单）
  2. filler_density    空洞修饰词密度（每千字，基线相对，只提示）
  3. meta_discourse    元话语/旁白式表达次数与清单
  4. sentence_shape    平均句长 + 超长句占比 + 排比堆叠（规则三连）

用法：
  from engine.style_fingerprint import fingerprint_texts
  result = fingerprint_texts(["第一段……", "第二段……"], doc_type="notice")
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

__all__ = [
    "AI_WORDS", "AI_PATTERNS", "META_DISCOURSE_WORDS", "FILLER_WORDS",
    "WHITELIST_PHRASES", "DOC_BASELINES", "DEFAULT_BASELINE",
    "fingerprint_texts", "load_baseline_override", "load_style_allowlist",
]

# ---------------------------------------------------------------------------
#  词表（唯一来源：O1 fabrication_check 复用本表）
# ---------------------------------------------------------------------------

# AI 腔高频词（高精度子集：干净公文中几乎不出现；宁缺勿滥压误报）
AI_WORDS: Tuple[str, ...] = (
    "赋能", "抓手", "闭环", "颗粒度", "打法", "组合拳", "赛道", "中台",
    "拉通", "沉淀", "引爆", "出圈", "破圈", "顶流", "种草", "私域",
    "心智", "势能", "擦亮", "点燃", "唱响", "擘画", "绘就", "谱写",
    "逐梦", "扬帆", "启航", "起航", "领跑", "加码", "答卷", "答题",
    "快进键", "加速度", "生态圈", "护城河", "天花板", "方法论",
    "底层逻辑", "认知升级", "弯道超车",
)

# AI 腔句式模式（正则，带人话描述）
AI_PATTERNS: Tuple[Tuple[str, str], ...] = (
    # 拟物化动词短语："按下快进键""跑出加速度""蹚出新路"
    (r"(?:按下|跑出|闯出|蹚出|干出)[^。；\n]{0,6}(?:快进键|加速度|新路子|新路)",
     "拟物化动词短语"),
    # 假深刻动词链："推动强化压实落实"类堆叠（两个强动词紧邻，间隔≤2字）
    (r"(?:推动|强化|深化|推进|压实|拧紧|筑牢|夯实|锚定|聚焦|聚力|抢抓|扛起|践行)"
     r"[^的、。；\n]{0,2}"
     r"(?:推动|强化|深化|推进|压实|拧紧|筑牢|夯实|锚定|聚焦|聚力|抢抓|扛起|践行)",
     "假深刻动词链"),
)

# 元话语/旁白式表达（LLM 说理腔；公文直陈事实，不用旁白）
META_DISCOURSE_WORDS: Tuple[str, ...] = (
    "值得注意的是", "不难发现", "不难看出", "可以说", "总而言之",
    "众所周知", "毋庸置疑", "换句话说", "简而言之", "从这个角度看",
    "从这个角度来看", "毫无疑问", "无可否认", "总的来说",
)

# 空洞修饰词（公文本就高频使用，只做基线相对密度提示，不逐词判杀）
FILLER_WORDS: Tuple[str, ...] = (
    "切实", "扎实", "有力", "有效", "持续", "不断", "进一步", "全面",
    "深入", "充分", "高度", "深刻", "大力", "着力", "坚决", "稳步", "有序",
)

# 白名单短语：命中即不计 AI 腔（行业规范词保护，可被用户清单追加）
WHITELIST_PHRASES: Tuple[str, ...] = (
    "闭环管理", "闭环整改", "闭环管控", "闭环处置", "闭环机制",
)

# ---------------------------------------------------------------------------
#  分文种语料基线（数值为"上限/区间"，超出才提示；基线可 --baseline 覆盖）
# ---------------------------------------------------------------------------

DEFAULT_BASELINE: Dict[str, Any] = {
    "ai_density": 2.0,          # AI 腔词/千字 上限
    "filler_density": 40.0,     # 空洞修饰词/千字 上限（基线相对，只提示）
    "avg_len": (18, 45),        # 平均句长区间（字）
    "long_ratio": 0.15,         # 超长句（>60 字）占比上限
}

DOC_BASELINES: Dict[str, Dict[str, Any]] = {
    "notice": {"ai_density": 2.0, "filler_density": 40.0,
               "avg_len": (18, 45), "long_ratio": 0.15},
    "letter": {"ai_density": 2.0, "filler_density": 35.0,
               "avg_len": (15, 45), "long_ratio": 0.15},
    "request": {"ai_density": 2.0, "filler_density": 35.0,
                "avg_len": (15, 45), "long_ratio": 0.15},
    "report": {"ai_density": 2.0, "filler_density": 45.0,
               "avg_len": (20, 50), "long_ratio": 0.20},
    "summary": {"ai_density": 2.0, "filler_density": 45.0,
                "avg_len": (20, 50), "long_ratio": 0.20},
    "speech": {"ai_density": 2.5, "filler_density": 50.0,
               "avg_len": (12, 60), "long_ratio": 0.25},
    "news": {"ai_density": 1.5, "filler_density": 25.0,
             "avg_len": (18, 50), "long_ratio": 0.18},
    "minutes": {"ai_density": 2.0, "filler_density": 40.0,
                "avg_len": (15, 50), "long_ratio": 0.18},
}

_LONG_SENTENCE = 60
_PARALLEL_SUFFIX = "化性感度力"
_SENT_SPLIT_RE = re.compile(r"[。！？；\n]+")
_CLAUSE_SPLIT_RE = re.compile(r"[、，,]+")
_QUOTE_SPAN_RE = re.compile(r"“[^”]*”|「[^」]*」|『[^』]*』")


def _load_list_file(path: Path) -> List[str]:
    """读取 YAML/JSON/TXT 清单文件（每行一个短语，或 YAML/JSON 列表）。"""
    text = path.read_text(encoding="utf-8-sig")
    try:
        import yaml  # 可选依赖；缺失时回退逐行解析
        data = yaml.safe_load(text)
        if isinstance(data, dict):
            for key in ("allowlist", "whitelist", "words", "phrases"):
                if isinstance(data.get(key), list):
                    return [str(x) for x in data[key] if str(x).strip()]
        if isinstance(data, list):
            return [str(x) for x in data if str(x).strip()]
    except ImportError:
        pass
    except Exception:
        pass  # YAML 解析失败回退逐行
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def load_style_allowlist(path: str | Path) -> List[str]:
    """加载用户白名单（txt 每行一个短语，或 YAML/JSON 列表）。"""
    return _load_list_file(Path(path))


def load_baseline_override(path: str | Path) -> Dict[str, Any]:
    """加载基线覆盖（YAML/JSON：ai_density/filler_density/avg_len/long_ratio）。"""
    text = Path(path).read_text(encoding="utf-8-sig")
    data: Any = None
    try:
        import yaml
        data = yaml.safe_load(text)
    except ImportError:
        pass
    except Exception:
        data = None
    if data is None:
        data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("基线覆盖必须是对象（ai_density/filler_density/avg_len/long_ratio）")
    out: Dict[str, Any] = {}
    for key in ("ai_density", "filler_density", "long_ratio"):
        if key in data:
            out[key] = float(data[key])
    if "avg_len" in data:
        v = data["avg_len"]
        if isinstance(v, (list, tuple)) and len(v) == 2:
            out["avg_len"] = (float(v[0]), float(v[1]))
        else:
            raise ValueError("avg_len 必须是二元区间 [min, max]")
    if not out:
        raise ValueError("基线覆盖未包含任何可识别字段")
    return out


# ---------------------------------------------------------------------------
#  指标计算
# ---------------------------------------------------------------------------

def _quote_spans(text: str) -> List[Tuple[int, int]]:
    """中文引号区间（引用原文可能含文学化措辞，不作 AI 腔判定）。"""
    return [(m.start(), m.end()) for m in _QUOTE_SPAN_RE.finditer(text)]


def _allowlist_spans(text: str, allowlist: Iterable[str]) -> List[Tuple[int, int]]:
    """白名单短语命中区间。"""
    spans: List[Tuple[int, int]] = []
    for phrase in allowlist:
        if not phrase:
            continue
        start = text.find(phrase)
        while start >= 0:
            spans.append((start, start + len(phrase)))
            start = text.find(phrase, start + 1)
    return spans


def _protected(text: str, allowlist: Iterable[str]) -> List[Tuple[int, int]]:
    return _quote_spans(text) + _allowlist_spans(text, allowlist)


def _in_spans(start: int, end: int,
              spans: Sequence[Tuple[int, int]]) -> bool:
    return any(s <= start and end <= e for s, e in spans)


def _count_hits(text: str, words: Sequence[str],
                spans: Sequence[Tuple[int, int]]) -> Dict[str, int]:
    """统计词命中（跳过保护区）；返回 {词: 次数}（仅非零项）。"""
    hits: Dict[str, int] = {}
    for w in words:
        n = 0
        start = text.find(w)
        while start >= 0:
            end = start + len(w)
            if not _in_spans(start, end, spans):
                n += 1
            start = text.find(w, start + 1)
        if n:
            hits[w] = n
    return hits


def _count_pattern_hits(text: str,
                        spans: Sequence[Tuple[int, int]]
                        ) -> List[Dict[str, str]]:
    """句式模式命中（返回命中片段+描述，跳过保护区）。"""
    out: List[Dict[str, str]] = []
    for pattern, desc in AI_PATTERNS:
        for m in re.finditer(pattern, text):
            if not _in_spans(m.start(), m.end(), spans):
                out.append({"pattern": desc, "text": m.group(0)})
    return out


def _sentences(texts: Sequence[str]) -> List[str]:
    sents: List[str] = []
    for t in texts:
        for s in _SENT_SPLIT_RE.split(t):
            s = s.strip()
            if s:
                sents.append(s)
    return sents


def _count_parallel_triplets(texts: Sequence[str]) -> int:
    """排比堆叠（规则三连）：≥3 个连续短子句以同字（化/性/感/度/力）收尾。"""
    n = 0
    for t in texts:
        for sent in _SENT_SPLIT_RE.split(t):
            clauses = [c for c in _CLAUSE_SPLIT_RE.split(sent)
                       if len(c.strip()) >= 3]
            for i in range(len(clauses) - 2):
                trio = [c.strip()[-1] for c in clauses[i:i + 3]]
                if all(ch in _PARALLEL_SUFFIX for ch in trio):
                    n += 1
    return n


def _grade(score: int) -> str:
    if score >= 90:
        return "优"
    if score >= 75:
        return "良"
    if score >= 60:
        return "中"
    return "偏 AI 味（建议润色）"


def fingerprint_texts(texts: Sequence[str],
                      doc_type: str = "notice",
                      baseline: Optional[Dict[str, Any]] = None,
                      allowlist: Optional[Iterable[str]] = None,
                      source: str = "") -> Dict[str, Any]:
    """计算四维文风指标 + 综合评分（纯函数，不读写文件，只提示不阻断）。

    baseline 传 dict 时按字段覆盖分文种默认基线；allowlist 传短语集合
    追加内置白名单。返回结构见 CLI ``--json`` 输出。
    """
    base = dict(DOC_BASELINES.get(doc_type, DEFAULT_BASELINE))
    if baseline:
        base.update(baseline)
    allow = list(WHITELIST_PHRASES) + list(allowlist or [])

    joined = "\n".join(texts)
    total_chars = sum(len(t.replace(" ", "")) for t in texts) or 1
    protected = _protected(joined, allow)

    ai_hits = _count_hits(joined, AI_WORDS, protected)
    ai_pattern_hits = _count_pattern_hits(joined, protected)
    ai_total = sum(ai_hits.values()) + len(ai_pattern_hits)
    ai_density = ai_total * 1000.0 / total_chars

    filler_hits = _count_hits(joined, FILLER_WORDS, protected)
    filler_total = sum(filler_hits.values())
    filler_density = filler_total * 1000.0 / total_chars

    meta_hits = _count_hits(joined, META_DISCOURSE_WORDS, protected)
    meta_list = sorted(meta_hits.items(), key=lambda kv: -kv[1])

    sents = _sentences(texts)
    sent_lens = [len(s) for s in sents]
    avg_len = (sum(sent_lens) / len(sent_lens)) if sent_lens else 0.0
    long_ratio = (sum(1 for L in sent_lens if L > _LONG_SENTENCE)
                  / len(sent_lens)) if sent_lens else 0.0
    triplets = _count_parallel_triplets(texts)

    # ---- 评分（超基线才扣分；只提示不阻断）----
    score = 100
    ai_over = max(0.0, ai_density - float(base["ai_density"]))
    score -= min(35, int(ai_over * 8))
    score -= min(10, 2 * sum(meta_hits.values()))
    filler_over = max(0.0, filler_density - float(base["filler_density"]))
    score -= min(15, int(filler_over * 1.5))
    long_over = max(0.0, long_ratio - float(base["long_ratio"]))
    score -= min(15, int(long_over * 100))
    lo, hi = base["avg_len"]
    if sent_lens and not (lo <= avg_len <= hi):
        score -= 8
    score -= min(15, 5 * triplets)
    score = max(0, min(100, score))

    # ---- 提示清单（全部 P1 级建议，人工确认）----
    findings: List[Dict[str, str]] = []
    if ai_total:
        top_pairs = sorted(ai_hits.items(), key=lambda kv: -kv[1])[:5]
        top = "、".join(f"「{w}」×{n}" for w, n in top_pairs)
        for ph in ai_pattern_hits[:5]:
            top = (top + "、" if top else "") + f"{ph['text']}（{ph['pattern']}）"
        findings.append({
            "severity": "P1", "rule_id": "SF-AI-001",
            "message": (f"AI 腔表达 {ai_total} 处（密度 {ai_density:.1f}/千字，"
                        f"基线 ≤{float(base['ai_density'])}）：{top}"),
        })
    if meta_list:
        names = "、".join(f"「{w}」×{n}" for w, n in meta_list[:5])
        findings.append({
            "severity": "P1", "rule_id": "SF-META-001",
            "message": f"元话语/旁白式表达 {sum(meta_hits.values())} 处：{names}",
        })
    if triplets:
        findings.append({
            "severity": "P1", "rule_id": "SF-PARA-001",
            "message": f"排比堆叠（规则三连）{triplets} 组，建议改写为直陈句",
        })
    if filler_density > float(base["filler_density"]):
        findings.append({
            "severity": "P1", "rule_id": "SF-FILL-001",
            "message": (f"空洞修饰词密度 {filler_density:.1f}/千字 "
                        f"高于基线 {float(base['filler_density'])}，"
                        "建议以具体事实替换修饰语"),
        })
    if sent_lens and not (lo <= avg_len <= hi):
        findings.append({
            "severity": "P1", "rule_id": "SF-SENT-001",
            "message": (f"平均句长 {avg_len:.1f} 字超出基线区间 "
                        f"{lo:.0f}~{hi:.0f}，检查长句拆分/短句合并"),
        })
    if long_ratio > float(base["long_ratio"]):
        findings.append({
            "severity": "P1", "rule_id": "SF-SENT-002",
            "message": (f"超长句（>{_LONG_SENTENCE} 字）占比 "
                        f"{long_ratio:.0%} 超出基线 {float(base['long_ratio']):.0%}"),
        })

    advice: List[str] = []
    if ai_total:
        advice.append("AI 腔词按 prompts/style-prompts.md 对应文种风格改写，"
                      "以具体动作/数据替换抽象动词")
    if meta_hits:
        advice.append("元话语删除后直陈事实（公文不使用旁白式说理）")
    if triplets:
        advice.append("排比三连改为分号并列或拆段直陈")
    if not advice:
        advice.append("各项指标均在基线内，保持当前文风即可")

    return {
        "command": "style-fingerprint",
        "source": source,
        "doc_type": doc_type,
        "total_chars": total_chars,
        "sentence_count": len(sents),
        "metrics": {
            "ai_word_density": round(ai_density, 2),
            "ai_word_hits": {w: n for w, n in
                             sorted(ai_hits.items(), key=lambda kv: -kv[1])},
            "ai_pattern_hits": ai_pattern_hits,
            "filler_density": round(filler_density, 2),
            "meta_discourse": {w: n for w, n in meta_list},
            "avg_sentence_len": round(avg_len, 1),
            "long_sentence_ratio": round(long_ratio, 4),
            "parallel_triplets": triplets,
        },
        "baseline": {
            "ai_density": float(base["ai_density"]),
            "filler_density": float(base["filler_density"]),
            "avg_len": [float(lo), float(hi)],
            "long_ratio": float(base["long_ratio"]),
        },
        "score": score,
        "grade": _grade(score),
        "findings": findings,
        "advice": advice,
    }

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""O1/O2 评测集跑分器——检出率/误报率回归（开发用，非 CLI 命令）。

设计依据《gongwen-skill 优化升级收益与风险决策分析》（2026-12-02）5.3：
- 验收口径：编造检出率 ≥95%、误报率 ≤5%；文风评分与人工判断趋势一致。
- 当前为词表级 MVP 种子用例；扩大用例后沿用同一口径统计。
- 题目自设计、评审是程序化断言（非人工评审）——局限如分析文档所述，
  结论用于回归监控，不冒充人工评测。

用法（仓库根目录）：
    python evals/run_evals.py                 # 全部套件
    python evals/run_evals.py --suite fabrication
    python evals/run_evals.py --suite style
    python evals/run_evals.py --json          # 结构化结果

用例 schema（evals/cases/*.json）：
    fabrication: {id, paragraphs[], expect: {min_p1, max_p1, max_p2, rule}}
    style:       {id, doc_type, paragraphs[], expect: {min_score, max_score,
                 min_ai_density, max_ai_density, min_meta_count,
                 min_parallel_triplets}}
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.fabrication_check import check_paragraph_texts  # noqa: E402
from engine.style_fingerprint import fingerprint_texts  # noqa: E402

CASES_DIR = Path(__file__).resolve().parent / "cases"
DETECT_TARGET = 0.95   # 编造检出率目标
FP_TARGET = 0.05       # 误报率上限


def _load_cases(name: str) -> List[Dict[str, Any]]:
    data = json.loads((CASES_DIR / name).read_text(encoding="utf-8"))
    return data["cases"]


def run_fabrication_suite() -> Dict[str, Any]:
    """跑防编造套件：统计检出率/误报率，逐用例断言期望。"""
    cases = _load_cases("fabrication_cases.json")
    results: List[Dict[str, Any]] = []
    detected = 0
    fab_total = 0
    false_positives = 0
    clean_total = 0
    for case in cases:
        paras = case["paragraphs"]
        report = check_paragraph_texts(paras, source=case["id"])
        expect = case.get("expect", {})
        rule = expect.get("rule")
        hit_rules = {f.rule_id for f in report.findings}
        ok = True
        notes: List[str] = []
        if "min_p1" in expect and report.p1_count < expect["min_p1"]:
            ok = False
            notes.append(f"P1={report.p1_count} < 期望 {expect['min_p1']}")
        if "max_p1" in expect and report.p1_count > expect["max_p1"]:
            ok = False
            notes.append(f"P1={report.p1_count} > 上限 {expect['max_p1']}")
        if "max_p2" in expect and report.p2_count > expect["max_p2"]:
            ok = False
            notes.append(f"P2={report.p2_count} > 上限 {expect['max_p2']}")
        if rule and rule not in hit_rules:
            ok = False
            notes.append(f"未命中规则 {rule}（实际 {sorted(hit_rules)}）")
        if expect.get("min_p1", 0) > 0:
            fab_total += 1
            if report.p1_count >= expect["min_p1"]:
                detected += 1
        if "max_p1" in expect:
            clean_total += 1
            if report.p1_count > expect["max_p1"]:
                false_positives += 1
        results.append({"id": case["id"], "ok": ok, "notes": notes,
                        "p1": report.p1_count, "p2": report.p2_count,
                        "rules": sorted(hit_rules)})
    detection = detected / fab_total if fab_total else 1.0
    fp_rate = false_positives / clean_total if clean_total else 0.0
    return {
        "suite": "fabrication",
        "cases": len(cases),
        "detection_rate": round(detection, 4),
        "false_positive_rate": round(fp_rate, 4),
        "targets": {"detection_rate": DETECT_TARGET, "false_positive_rate": FP_TARGET},
        "passed": (detection >= DETECT_TARGET and fp_rate <= FP_TARGET
                   and all(r["ok"] for r in results)),
        "detail": results,
    }


def run_style_suite() -> Dict[str, Any]:
    """跑文风指纹套件：指标/评分期望断言（趋势一致性代理）。"""
    cases = _load_cases("style_cases.json")
    results: List[Dict[str, Any]] = []
    for case in cases:
        expect = case.get("expect", {})
        fp = fingerprint_texts(case["paragraphs"],
                               doc_type=case.get("doc_type", "notice"),
                               source=case["id"])
        m = fp["metrics"]
        ok = True
        notes: List[str] = []
        for key, met in (("min_score", fp["score"]), ("max_score", fp["score"]),
                         ("min_ai_density", m["ai_word_density"]),
                         ("max_ai_density", m["ai_word_density"]),
                         ("min_meta_count", sum(m["meta_discourse"].values())),
                         ("min_parallel_triplets", m["parallel_triplets"])):
            if key in expect:
                if key.startswith("min_") and met < expect[key]:
                    ok = False
                    notes.append(f"{key}: {met} < 期望 {expect[key]}")
                if key.startswith("max_") and met > expect[key]:
                    ok = False
                    notes.append(f"{key}: {met} > 上限 {expect[key]}")
        results.append({"id": case["id"], "ok": ok, "notes": notes,
                        "score": fp["score"],
                        "ai_density": m["ai_word_density"]})
    return {
        "suite": "style",
        "cases": len(cases),
        "passed": all(r["ok"] for r in results),
        "detail": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="O1/O2 评测集跑分器")
    parser.add_argument("--suite", choices=["fabrication", "style", "all"],
                        default="all", help="选择套件（默认全部）")
    parser.add_argument("--json", action="store_true", help="JSON 输出")
    args = parser.parse_args()

    suites: List[Dict[str, Any]] = []
    if args.suite in ("fabrication", "all"):
        suites.append(run_fabrication_suite())
    if args.suite in ("style", "all"):
        suites.append(run_style_suite())

    all_ok = all(s["passed"] for s in suites)
    if args.json:
        print(json.dumps({"passed": all_ok, "suites": suites},
                         ensure_ascii=False, indent=2))
    else:
        for s in suites:
            print(f"═══ 套件 {s['suite']} ═══")
            if s["suite"] == "fabrication":
                print(f"  用例 {s['cases']}｜检出率 {s['detection_rate']:.0%}"
                      f"（目标 ≥{DETECT_TARGET:.0%}）｜"
                      f"误报率 {s['false_positive_rate']:.0%}"
                      f"（上限 ≤{FP_TARGET:.0%}）")
            else:
                print(f"  用例 {s['cases']}")
            for r in s["detail"]:
                mark = "✅" if r["ok"] else "❌"
                print(f"  {mark} {r['id']}"
                      + (f"  {'；'.join(r['notes'])}" if r["notes"] else ""))
            print(f"  {'✅ 通过' if s['passed'] else '❌ 未通过'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())

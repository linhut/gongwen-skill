#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""gongwen style-fingerprint —— 文风量化指纹（O2）命令实现。

四维指标（AI 腔词密度/空洞修饰/元话语/句型）+ 综合评分。
分工口径：风格提示词管"怎么写"，本命令管"写得对不对 AI"；
评分只作 P1 级提示，绝不阻断交付（恒返回 0，文件级错误除外）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _read_texts(input_src: str) -> list[str]:
    """读取输入为段落文本列表（.docx / .md / '-' stdin）。"""
    if input_src == "-":
        raw = sys.stdin.buffer.read()
        return _md_texts(raw.decode("utf-8-sig"))
    path = Path(input_src)
    if not path.is_file():
        raise FileNotFoundError(f"输入文件不存在：{path}")
    if path.suffix.lower() == ".docx":
        from engine.core.document.parser import parse_docx
        model = parse_docx(str(path))
        return [p.text for p in model.paragraphs if p.text.strip()]
    return _md_texts(path.read_text(encoding="utf-8-sig"))


def _md_texts(text: str) -> list[str]:
    """Markdown → 段落文本（剥离 Front Matter，跳过空行）。"""
    lines = text.split("\n")
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                lines = lines[i + 1:]
                break
    return [ln.strip() for ln in lines if ln.strip()]


def _print_human(r: dict) -> None:
    """人读报告（与 --json 字段一一对应）。"""
    b = r["baseline"]
    m = r["metrics"]
    print("🧭 文风指纹（style-fingerprint，只提示不阻断）")
    print(f"  文档: {r['source']}")
    print(f"  文种基线: {r['doc_type']}")
    print("  ── 四维指标 ──")
    ai_items = list(m["ai_word_hits"].items())[:6]
    ai_desc = "、".join(f"「{w}」×{n}" for w, n in ai_items)
    if m["ai_pattern_hits"]:
        ai_desc = (ai_desc + "、" if ai_desc else "") + \
            "、".join(f"{ph['text']}" for ph in m["ai_pattern_hits"][:3])
    print(f"  ① AI 腔词密度: {m['ai_word_density']}/千字"
          f"（基线 ≤{b['ai_density']}）" + (f"命中: {ai_desc}" if ai_desc else ""))
    print(f"  ② 空洞修饰密度: {m['filler_density']}/千字（基线 ≤{b['filler_density']}）")
    meta_items = list(m["meta_discourse"].items())[:5]
    meta_desc = "、".join(f"「{w}」×{n}" for w, n in meta_items)
    print(f"  ③ 元话语: {sum(m['meta_discourse'].values())} 处"
          + (f": {meta_desc}" if meta_desc else ""))
    lo, hi = b["avg_len"]
    print(f"  ④ 句型: 平均句长 {m['avg_sentence_len']} 字（基线 {lo:.0f}~{hi:.0f}）"
          f"｜超长句占比 {m['long_sentence_ratio']:.0%}（≤{b['long_ratio']:.0%}）"
          f"｜排比三连 {m['parallel_triplets']} 组")
    print("  ── 评分 ──")
    print(f"  综合: {r['score']}/100（{r['grade']}）")
    for f in r["findings"]:
        print(f"  [P1][{f['rule_id']}] {f['message']}")
    for tip in r["advice"]:
        print(f"  💡 {tip}")


def cmd_style_fingerprint(args: argparse.Namespace) -> int:
    """文风量化指纹：四维指标 + 评分，只提示不阻断（只读）。"""
    from engine.style_fingerprint import (
        fingerprint_texts,
        load_baseline_override,
        load_style_allowlist,
    )

    doc_type = getattr(args, "doc_type", "") or "notice"
    baseline = None
    if getattr(args, "baseline", ""):
        try:
            baseline = load_baseline_override(args.baseline)
        except (OSError, ValueError) as e:
            print(f"错误：基线文件读取失败：{e}", file=sys.stderr)
            return 2
    allowlist = None
    if getattr(args, "allowlist", ""):
        try:
            allowlist = load_style_allowlist(args.allowlist)
        except (OSError, ValueError) as e:
            print(f"错误：白名单文件读取失败：{e}", file=sys.stderr)
            return 2

    texts = _read_texts(args.input)
    result = fingerprint_texts(texts, doc_type=doc_type, baseline=baseline,
                               allowlist=allowlist, source=args.input)
    if getattr(args, "output", ""):
        Path(args.output).write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False))
    else:
        _print_human(result)
    return 0  # 只提示不阻断：恒 0（文件级错误除外）

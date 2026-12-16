# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""pyright 基线对比（审计 P2-A：冻结类型错误增量，不追究存量）。

用法：
    生成/更新基线（数字只许人工主动变小，禁止在 CI 中使用）：
        python scripts/pyright_baseline_check.py --update pyright.json
    CI 对比（任何文件比基线多出错误、或新文件带错误 → 退出码 1）：
        python scripts/pyright_baseline_check.py pyright.json

基线结构：{ "<相对路径小写正斜杠>": <错误数> }，警告不参与（noise 太大）。
整改存量后用 --update 重新生成——diff 里数字只减不增才算合规整改。
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path


def _rel(file_path: str) -> str:
    """pyright 输出的是绝对路径（大小写盘符不稳定），归一为仓库相对路径。"""
    p = file_path.replace("\\", "/")
    marker = "gongwen-skill/"
    idx = p.lower().rfind(marker)
    return p[idx + len(marker):].lower() if idx >= 0 else p.lower()


def main(argv: list[str]) -> int:
    # Windows 默认 GBK 控制台不能输出 ❌/✅，不能让报告编码掩盖真实类型错误。
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="backslashreplace")
    if not argv:
        print("用法: pyright_baseline_check.py [--update] <pyright-output.json>")
        return 2
    update = "--update" in argv
    argv = [a for a in argv if a != "--update"]
    report = Path(argv[0])
    data = json.loads(report.read_text(encoding="utf-8"))
    errors = Counter(
        _rel(d["file"]) for d in data.get("generalDiagnostics", [])
        if d.get("severity") == "error"
    )

    baseline_path = Path(__file__).resolve().parent.parent / "pyright-baseline.json"
    if update:
        baseline = dict(sorted(errors.items()))
        baseline_path.write_text(
            json.dumps(baseline, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"基线已更新：{sum(baseline.values())} 个错误，{len(baseline)} 个文件")
        return 0

    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    failures = []
    for f, n in sorted(errors.items()):
        old = baseline.get(f)
        if old is None:
            failures.append(f"新文件带错误：{f} ({n})")
        elif n > old:
            failures.append(f"错误增量：{f} {old} → {n}（+{n - old}）")
    if failures:
        print("❌ pyright 基线检查失败：")
        for f in failures[:20]:
            print(f"  - {f}")
        total = sum(errors.values())
        print(f"当前总数 {total}（基线 {sum(baseline.values())}）。"
              f"确属有意变更请本地运行 --update 重新生成基线并在 PR 说明。")
        return 1
    total = sum(errors.values())
    base = sum(baseline.values())
    print(f"✅ pyright 基线检查通过：当前 {total} ≤ 基线 {base}"
          + (f"（整改了 {base - total} 个，记得 --update 收紧基线）" if total < base else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

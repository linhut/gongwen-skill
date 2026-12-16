<!--
  (c) 2026 Jose AI (https://www.linhut.cn)
  https://github.com/linhut/gongwen-skill
  Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
-->

# evals —— O1/O2 优化评测集

> 设计依据《gongwen-skill 优化升级收益与风险决策分析》（2026-12-02）5.3 节。
> **局限声明**：题目自设计、评审是程序化断言（非人工评审）——结论用于
> 回归监控，不冒充人工评测；扩大用例后沿用同一口径统计。

## 目录

```
evals/
├── README.md                     # 本文件
├── run_evals.py                  # 跑分器（开发用，非 CLI 命令）
└── cases/
    ├── fabrication_cases.json    # O1 防编造机检：编造用例 + 干净用例（误报回归）
    └── style_cases.json          # O2 文风指纹：AI 味重用例 + 干净公文用例
```

## 运行（仓库根目录）

```bash
python evals/run_evals.py                 # 全部套件（未通过退出码非 0）
python evals/run_evals.py --suite fabrication
python evals/run_evals.py --suite style
python evals/run_evals.py --json          # 结构化结果（Agent 可解析）
```

## 验收口径

| 套件 | 指标 | 目标 |
|------|------|------|
| fabrication | 编造检出率（命中 min_p1 的编造用例占比） | ≥ 95% |
| fabrication | 误报率（干净用例 P1 > 0 的占比） | ≤ 5% |
| style | 评分/指标期望逐用例断言（人工判断趋势一致性代理） | 全部通过 |

## 扩用例规范

- **编造用例**（`expect.min_p1 ≥ 1`）：覆盖各文种、各写法的虚构模式；
  可选 `expect.rule` 锁定具体规则 ID（如 `FAB-DOC-001`）。
- **干净用例**（`expect.max_p1`，可选 `max_p2`）：来自真实定稿公文；
  这是压误报的关键——每修一条误报必须先补一条干净用例锁定回归。
- **文风用例**：AI 味重的文本期望 `max_score` 上限 + `min_ai_density`；
  干净公文期望 `min_score` 下限；白名单行为用 `style-clean-003-whitelist`
  这类针对性用例锁定。
- 新增用例后运行 `python evals/run_evals.py` 确认全绿，再提交。

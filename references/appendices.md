<!-- references/appendices.md · 从 SKILL.md 拆分 · 按需读取 -->

# 附录（跨平台 / 排错 / 红线 / 仓库）

> 本文件从 SKILL.md 拆分而来（渐进加载）：主文件只保留核心流程，按需读取本文件。

## 附录二：跨平台调用说明

本 Skill 支持两种调用方式，在 CLI 和 AI 对话（如豆包 / Marvis / Coze）中均可用。

### 性能基线（v2.21，用于判断"慢"是不是真的慢）

全部为纯 Python 算法级优化：**无 C 扩展、无多进程、无平台 API**，Windows / macOS / Linux 行为与耗时基本一致。

| 文档规模 | parse | check | `check` 端到端 |
|:--|--:|--:|--:|
| 10 段通知 | 28ms | 28ms | <0.6s |
| 290 段 / 8 表导则 | 0.5s | 0.03–0.1s | ~0.8s |
| 300 页 / 37MB / 10089 段 / 95 表 | 7.4s | ~0.2s | 9.4s |

判读要点：
- **时间几乎全在解析（≈90%）**，检查本身只要几百毫秒；"慢"基本等于"文档大"。
- 大文档首次运行会有一次 `import` 预热（约 0.15s，含 pyyaml / pydantic），不必当异常。
- 若比上表慢 3 倍以上，按顺序查：① 是否在 Y 盘/网络盘上（I/O）；② 解释器是否 3.10 以下；
  ③ 是否被杀软实时扫描；④ `python -m gongwen doctor` 看依赖是否齐全。

为什么不做多进程并行解析：`DocumentModel` 有百兆级常驻内存，跨进程需序列化，反而更慢；
且 Windows/macOS 的 spawn 语义要求入口守卫、DSH 插件本身又是 `spawn(python -m gongwen)` 子进程，
再套多进程会让进程树与超时/中断处理复杂化。命令行单进程顺序解析是跨平台最稳妥的选择。

### 方式一：CLI 直接调用

适用于本地命令行或脚本自动化：

```bash
python -m gongwen optimize 文件.docx -o 成品.docx -t report
python -m gongwen optimize-content 文件.docx --changes 修订内容
```

### 方式二：Agent 对话调用，无执行权限

适用于 AI 对话助手（豆包、Marvis 等），Agent 应：

1. 先走「用户交互指引」三步确认路径
2. 用 `shell_executor` 执行 CLI 命令（路径 A/C）或按路径 B 流程逐步处理
3. 路径 B 时：先用 python-docx 读格式 → LLM 分析 → 写 修订内容 → 调 `optimize-content` → 告知用户产物路径
4. 执行后验证产物并展示关键指标（修复数、变更数、格式问题）

### 路径 B 对话流程示例

```
用户: 帮我优化这个公文的表达
Agent: [先确认是格式优化还是内容优化]
用户: 内容优化
Agent: [读取原文档格式 → LLM 分析生成 修订内容 → 执行 optimize-content]
Agent: 已生成对比版，共 6 处变更，字体/行距均继承原文档。
      文件路径：C:\...\关于XX的通知_庄重严谨_2026-07-25_v1.docx
      文档末尾已标注 AI 生成声明。
Agent: 是否需要对此对比文档走格式优化，生成排版合规的无标记成品？
用户: 要 / 不用
      → "要" → 独立执行路径 A，生成 `关于XX的通知_2026-07-25_v1.docx`（与原文档同目录）
      → "不用" → 流程结束
```

---

## 附录三：常见问题与排错

| 问题 | 原因 | 解决 |
|------|------|------|
| 对比文档字体/行距与原文档不一致 | `get_effective_font` 回退到了 ASCII 字体 | 检查 `parser_format.py` 的 `_safe_pt2` 和行距解析 |
| 删除线不生效 | `RunFormat` 缺少 `strikethrough` 字段或 pipeline 未传递 | 确保 models.py → generator.py → optimizer.py 三处都处理了 strikethrough |
| 修订内容 JSON 解析失败 | 中文引号/特殊字符未正确转义 | 用 `json.dump` 写入，确保 `ensure_ascii=False` |
| 对比文档末尾无声明 | CLI 传了 `--disclaimer ""` 或 None 覆盖默认值 | 不传 `--disclaimer` 即使用默认声明 |

---

## 附录四：使用红线

- 不伪造、冒用真实机关正式发文；生成物仅为草稿，正式发文须走审核流程
- 不编造政策依据、数据、结论、人事信息（领导姓名/机构全称/职务/文号/人物姓名）；缺失信息用 `XXX` 占位
- 涉密材料先脱敏再处理
- 内容优化必须逐段标注修改说明和依据，不允许无痕覆盖

---

## 附录五：项目仓库

- **父项目**（桌面应用 + 完整引擎）：https://github.com/linhut/document-ai-assistant
- **本 Skill**（精简 CLI 版）：嵌入在 `document-skills/gongwen-skill/` 目录
- 引擎核心目录：`engine/core/document/`（parser / generator / modifier / models / font_utils）

**版权**：(c) 2026 Jose AI（<https://www.linhut.cn>），PolyForm Noncommercial 1.0.0 许可证。完整命令与架构见 `REFERENCE.md`。

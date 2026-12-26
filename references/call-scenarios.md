# 调用情景梳理（LLM 能力 × 使用场景）

> 版本：2026-12-26 ｜ 适用：gongwen-skill v2.38.0 及以后（含 2.39.0）
>
> 本文解决一个具体问题：**同一个 LLM 能力，在不同调用环境下的正确用法不一样**。
> 早期实现只认 `GONGWEN_LLM_API` 一条路，未配置就打印"未配置，跳过"，
> 在 Agent 托管场景下是错的——此时 LLM 就是调用方本身，不该要求它再配一套 API。

---

## 一、四种 LLM 能力状态（先认清自己在哪一档）

| 状态 | 判定条件 | 谁能做风格增强 | 典型环境 |
|:--|:--|:--|:--|
| **① CLI 自调** | 设置了 `GONGWEN_LLM_API` 或 `GONGWEN_OPTIMIZE_LLM_API` | CLI 自己调 API，直接产出建议 | 独立终端、脚本、CI |
| **② Agent 托管** | 未配 API，但有 `--output-tasks` | **调用方 Agent 的 LLM**，经待办回填 | WorkBuddy / CodeBuddy / Claude Code / DSH |
| **③ 纯规则** | 两者皆无 | 只做确定性修复，不做风格增强 | 无 LLM 的批处理 |
| **④ 纯对话** | 不能执行命令 | Agent 直接按提示词写，不跑 CLI | 网页对话、无执行权限的宿主 |

> **关键认知**：② 和 ④ 看起来都是"没有 API"，但处理方式完全不同。
> ② 有执行能力、有 LLM，只是 LLM 在调用方那边；④ 两头都没有，只能靠提示词。

---

## 二、按场景选择调用方式

### 场景 1：在 Agent 里改一篇现成公文（最常见）

**特征**：用户上传 .docx，说"帮我润色/改得更像技术方案"。

```bash
# 第 1 步：导出待办（Agent 托管模式，不需要配任何 API、也不需要 --apply）
python -m gongwen optimize-content 原文.docx --changes changes.json \
    --output-tasks tasks.json

# 输出：🎨 风格增强: 已导出待办 N 段 → tasks.json
#       ─── 待办已导出（阶段一完成）───
```

> **不要给这一步加 `--apply`**：`--apply` 会直接生成文档，而阶段一只是"把活派出去"。
> 2026-12-25 修复前，待办导出被写在 `--apply` 分支内，导致"想拿待办必须先改文件"，
> 两阶段流程根本走不通；现在阶段一单独可用，导完即返回。

**然后 Agent 自己做两件事**：
1. 读 `tasks.json`，按其中 `style_prompt`（已是完整提示词）逐段改写，填进 `results`；
2. 回填执行：

```bash
python -m gongwen optimize-content 原文.docx --changes changes.json \
    --input-tasks tasks.json --apply
```

**判据**：不要看到"未配置 LLM"就收手。只要带 `--output-tasks`，就一定有活干。

---

### 场景 2：从零生成一份文档

**特征**：用户说"写个XX通知/技术方案"，没有现成文件。

```bash
# 选对语体（不指定会按文种自动落位，但显式指定更稳）
python -m gongwen draft 草稿.md -o 成品.docx -t technical_proposal
```

**语体自动落位规则**（`gongwen/cli/style_helpers.py` 的 `_DOC_TYPE_STYLE`）：

| 文种 | 默认语体 | 说明 |
|:--|:--|:--|
| technical_proposal | 技术方案 | 走 `_longdoc` 基座，不套 GB/T 9704 |
| guideline | 导则手册 | 同上，条文型用五号正文 |
| news | 新闻稿 | 倒金字塔，不用公文开头 |
| summary | 总结汇报 | 数据 + 基准，问题与措施对应 |
| implementation_plan / work_plan | 实施方案 | 排版走公文，语言兼采方案语体 |
| **meeting / minutes** | **平实简洁** | 只记议定事项、以"会议"作主语，不做动员与评价 |
| request / letter | 请示商洽 | 上行/平行文 |
| report | 宏观概括 | 先总后分 |
| regulation | **法规条文**（唯一默认） | 不再与"庄重严谨"二义 |
| speech / host_speech | 会议主持词 | 朗读件 18pt |
| 其余法定公文 | 庄重严谨 | 对下行文 |

> **这张表就是代码里的 `_DOC_TYPE_STYLE`，不是另抄一份。**
> 表与 `rules/official/*.yaml` 的 `writing_notes.style` 若不一致，
> `tests/test_style_chain_integrity.py::test_declared_style_matches_code` 会直接失败。

**用户手写风格名的容错**（`_validate_style`，CLI 唯一入口）：

| 输入 | 落位 | 机制 |
|:--|:--|:--|
| `务实汇报` / `总结回顾` / `动员激励` 等 7 个历史别名 | 对应正式标签 | 别名表归一，**绝不返回别名本身** |
| `汇报` `汇报材料` `总结` | 总结汇报 | 口语关键词表 |
| `纪要` `会议纪要` | 平实简洁 | 口语关键词表 |
| `方案` | 实施方案 | 单一"方案"按族谱落执行层 |
| `技术方案编写规范` | 技术方案 | 先匹配完整正式标签，再退到关键词 |
| `八股文` / 空值 | 按文种落位 | 兜底 |

---

### 场景 3：只修格式，不动文字

**特征**：用户说"格式不对/排版乱了"，明确不要改内容。

```bash
python -m gongwen check 原文.docx -t notice --json   # 先看问题
python -m gongwen optimize 原文.docx -o 成品.docx -t notice --apply --verify
python -m gongwen check 成品.docx -t notice --json   # 复检，P0=0 才交付
```

**此场景不应触发风格增强**——用户明确只要格式。加 `--no-style-enhance` 或走 `optimize`（非 `optimize-content`）。

---

### 场景 4：批量处理（多份同类文档）

**特征**：几十份文档统一套格式。

- **只修格式**：循环 `optimize --apply`，不涉及 LLM，可直接跑。
- **要改内容**：**不要**逐份人工回填。正确做法是
  1. 每份 `--output-tasks` 导出；
  2. Agent 批量处理后写回各自 `tasks.json`；
  3. 批量 `--input-tasks --apply`。

> 大批量时注意 `_dedup_issues(max_per_rule=3)` 会把同类问题折叠，只报前 3 条 + 汇总。

---

### 场景 5：纯对话环境（无执行权限）

**特征**：网页版对话、宿主不允许执行命令。

此时**不要假装已经生成/修改了文档**。正确行为：
- 读取 `prompts/style-prompts.md` 作为知识库，直接按对应语体写文字；
- 明确告知这是文字建议，排版需用户自行处理；
- 引导用户安装：`pip install gongwen-skill`。

---

## 三、选风格的判定顺序（防止选错轨道）

```
这份文档是 15 种法定公文之一（含讲话稿/主持词）吗？
├── 是 → 走「公文风格」，按行文方向选：
│         上行（请示/报告）→ 请示商洽
│         平行（函）        → 请示商洽
│         下行（通知/决定）→ 庄重严谨
│         制度办法        → 法规条文
│         讲话/主持        → 会议主持词
└── 否 → 走「非公文语体」，按文档功能选：
          讲方案可不可行   → 技术方案
          讲怎么照着操作   → 导则手册
          讲发生了什么     → 新闻稿
          讲干得怎么样     → 总结汇报
          讲任务怎么落地   → 实施方案
```

**两条轨道不能互换**：用公文风格写技术方案会失去论证（只剩立场），
用非公文语体写通知会失去指令（读者不知道要办什么）。

---

## 四、常见的错误调用（自查清单）

| 错误做法 | 后果 | 正确做法 |
|:--|:--|:--|
| 看到"未配置 LLM"就停止 | 风格增强永久失效 | 带 `--output-tasks` 走 Agent 托管 |
| 用 `prompts/style-prompts.md` 里的词当 `--style`，但词不在注册表 | 静默回退默认语体 | 用 `resolve_style()` 先归一，或查 `_VALID_STYLES` |
| 给技术方案套「庄重严谨」 | 通篇"重要意义"、无可验收指标 | 用「技术方案」语体 |
| 给通知套「技术方案」语体 | 没有主送机关要求的办理事项 | 用「庄重严谨」 |
| 把标题/主送机关段也交 LLM 改写 | 公文骨架被破坏 | 已由 `_style_eligible` 过滤，勿绕过 |
| 用 `optimize` 期望改文字 | `optimize` 只做格式 | 改文字用 `optimize-content` |

---

## 五、落点速查

| 需求 | 命令 | 是否用到 LLM |
|:--|:--|:--|
| 看格式问题 | `check` | 否 |
| 修格式 | `optimize --apply` | 否 |
| 改文字（CLI 自调） | `optimize-content --changes x.json --apply` | 是（需配 API） |
| 改文字（Agent 托管） | `optimize-content --output-tasks t.json --apply` → `--input-tasks t.json --apply` | 是（调用方 LLM） |
| 从零生成 | `draft` / `md2docx` + `optimize` | 否 |
| 查文风像不像 AI | `style-fingerprint` | 否 |
| 查编造 | `--no-fabrication`（挂 tracked 模式） | 否（词表级） |
| 全套审校 | `full-review` | 视参数 |

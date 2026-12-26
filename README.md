<!--
(c) 2026 Jose AI (https://www.linhut.cn)
https://github.com/linhut/gongwen-skill
Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
-->

<div align="center">

# 公文全流程处理专家（gongwen-skill）

**简体中文** · [English](./README_EN.md)

<img src="./logo/2026-08-19_11-17-43.png" alt="公文全流程处理专家" width="760">

中文公文**生成与优化一体化**工具——基于 **GB/T 9704《党政机关公文格式》** 国家标准，33 项子命令覆盖
**生成**（模板 / Markdown 转公文 / 草稿一键成文）、**优化**（格式检查修复 / Word 原生修订+批注润色 / 样式学习 /
事实核验 / 防编造机检 / 文风指纹）与**版式注入**（版头 / 版记 / 页码）全链路。完全自包含，克隆即用，
原生支持 **DeepSeek Harness (DSH)** 与 Claude Code / Cursor / Codex 等 Agent 平台，并已上架 **WorkBuddy 技能市场**（搜「公文全流程处理专家」）。

作者：[linhut](https://github.com/linhut) · PolyForm 非商业许可 · 源自开源桌面项目 [AI 公文智能优化助手](https://github.com/linhut/document-ai-assistant)。

如果这个项目解决了你的实际问题，点一个 [Star](https://github.com/linhut/gongwen-skill)，方便以后回来，也让更多有同样需求的人更容易发现它。

<a href="https://qm.qq.com/cgi-bin/qm/qr?k=1105684117"><img src="https://img.shields.io/badge/QQ%E7%BE%A4-1105684117-12B7F5" alt="QQ群 1105684117"></a>
[![CI](https://img.shields.io/badge/CI-Passing-brightgreen)](https://github.com/linhut/gongwen-skill/actions)
[![PyPI](https://img.shields.io/pypi/v/gongwen-skill)](https://pypi.org/project/gongwen-skill/)
[![License: PolyForm NC](https://img.shields.io/badge/License-PolyForm%20NC-orange.svg)](./LICENSE)
![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)
![GB/T 9704](https://img.shields.io/badge/standard-GB%2FT%209704-red.svg)
![DSH](https://img.shields.io/badge/DSH-Compatible-brightgreen)
![WorkBuddy](https://img.shields.io/badge/WorkBuddy-%E6%8A%80%E8%83%BD%E5%B8%82%E5%9C%BA-12B7F5)
![Downloads](https://img.shields.io/pypi/dm/gongwen-skill)

[这是什么](#这是什么) · [30 秒上手](#30-秒上手) · [快速开始](#快速开始) · [能力地图](#能力地图) · [直接这样说](#直接这样说) · [质量保障](#质量保障) · [常见问题](#常见问题) · [关注与交流](#关注与交流)

</div>

> **保密提示**：涉密信息严禁输入任何联网 AI 工具。本工具的格式检查与修复由**纯 Python 程序在本地完成**，只处理本地文件、不上传正文；内容优化、事实核验需由 AI 读取正文，正文会经过你所用的 AI 模型服务；
> 涉密材料请先脱敏再处理，正式发文须走单位审核流程（生成物仅为草稿）。

---

## 这是什么

gongwen-skill 把"写公文"拆成 **5 条处理路径**：A 格式修复（不改文字只修排版）｜B 内容优化（润色并产出
Word 原生修订+批注对比版）｜C 生成公文（草稿 → 国标成品四步合一）｜D 一键修复（常见格式问题一步到位）｜
E 样式学习（从单位定稿学出命名模板）。被 Agent 调用时，它读取 `SKILL.md`，按你的自然语言自动分派到
对应路径；你也可以直接在 `wizard` 菜单里选，或用命令行调用。

和直接让 AI 写的区别：

| 环节 | 直接让 AI 写 | 用 gongwen-skill |
|---|---|---|
| 事实 | 缺了就编，文号/人名常凭印象填 | **人事铁律**：占位或核验两种状态；`--no-fabrication` 机检兜底（疑似文号/无出处数据/人物+职务+讲话），检出提示直达命令输出 |
| 格式 | 自己排，缺字体易乱版 | GB/T 9704 参数内置为规则 YAML（27 文种 + 长文档双基座），`check` 分级 P0/P1/P2，`optimize --verify` 单命令闭环、残留 P0 退出码非 0 |
| 文风 | AI 腔、空话堆叠 | `style-fingerprint` 四维指纹（AI 腔词密度/空洞修饰/元话语/句型）分文种基线评分 + 6 套风格提示词，只提示不阻断 |
| 润色 | 直接改原文，改动不可见 | Word 原生修订+批注（8 色审阅角色），审阅面板逐条接受/拒绝，交付即对比版 |
| 复用 | 每次从零交代单位格式 | `style-learn` 学单位定稿成命名模板；规则 YAML 三层定制；DSH 设置页版头/版记一次配置全项目生效 |
| 数据保真 | 静默改写、静默删内容 | 含修订的文档拒绝自动接受；写回前强制原索引+原文校验，失败即报错不落盘 |

可核实的证据：

- **测试**：全量 484 项测试通过（CI 矩阵 Python 3.10～3.14）+ pyright 类型基线 + pycodestyle 零违规 + doctor 自检。
- **评测**：`evals/` 防编造种子评测 26 例，检出率 100%、误报率 0%。局限声明：题目自设计、评审是程序化断言（非人工评测），用于回归监控，不冒充人工评测。
- **发布**：CI 走 OIDC Trusted Publishing + 产物硬校验（wheel/sdist/npm 内容、无字体无测试混入、隔离 venv 安装冒烟）。
- **性能**：300 页 / 37MB / 10089 段文档端到端 9.4s（见[性能](#性能)）。

---

## 30 秒上手

不用先记 33 个命令，按手头的事对号入座：

| 手头要办的事 | 最省事的用法 |
|---|---|
| 修一份已有公文的排版（红头/字体/页边距） | `python -m gongwen optimize 公文.docx -o 成品.docx -t notice --apply --verify` |
| 手里已有 AI 初稿，要改得能发 | `optimize-content 原文.docx --changes 修订.json --apply --mode tracked`（Word 修订+批注版） |
| 从零写一份通知/请示/报告 | `python -m gongwen draft 草稿.md -o 成品.docx -t notice`（四步合一） |
| 想让 Agent 全程代办 | 装成 Skill 后直接说话，见[直接这样说](#直接这样说) |
| 不想记命令 | `python -m gongwen wizard`（菜单引导，Agent 可 `--answers` 非交互） |
| 文档要发外单位/上会 | 生成类命令加 `--embed-fonts`（字符子集嵌入，对方不装字体不走样） |

---

## 快速开始

### 按环境选入口

| 你在用什么 | 最直接的用法 |
|---|---|
| 只想要 Python CLI（最轻量） | [方式一](#方式一pip-安装python-cli) |
| Claude Code / Codex / Cursor 等通用 Agent | [方式二](#方式二npx-skills-一行装成agent-skill) |
| 不想敲命令，让 AI 代劳 | [方式三](#方式三让-agent-替你装一句话) |
| DeepSeek Harness（DSH）Web UI | [方式四](#方式四deepseek-harness-dsh插件) |
| 纯网页对话（豆包/Kimi/ChatGPT，无代码执行） | [方式五](#方式五纯对话-llm提示词知识库) |
| WorkBuddy 技能市场（已上架） | [方式六](#方式六workbuddy-技能市场) |

### 方式一：pip 安装（Python CLI）

```bash
pip install gongwen-skill            # 最简：直接从 PyPI 装（Python 3.10+）
python -m gongwen --version          # 验证，应显示 v2.39.0
python -m gongwen font install       # 装标准字体（方正小标宋/仿宋/楷体，可选）

# 生成一份标准通知模板
python -m gongwen template notice -o 通知模板.docx

# Markdown 草稿 → 国标成品（路径 C 四步合一）
python -m gongwen draft 草稿.md -o 正式公文.docx -t report --signer "XX单位" --date "2026年8月1日"
```

源码安装：`git clone https://github.com/linhut/gongwen-skill.git && cd gongwen-skill && pip install -r requirements.txt`。

**长文档（技术方案 / 实施方案 / 导则）**继承非公文基座 `_longdoc`（A4、正文小四、1.5 倍行距），与公文规范
（`_common`：仿宋三号、30pt 行距）是**两套体系，互不继承**：

```bash
python -m gongwen template technical_proposal -o 技术方案.docx \
    --doc-title "XX项目技术方案" --project "XX项目" --unit 信息技术部 --version V1.0
python -m gongwen check 技术方案.docx -t technical_proposal   # 查结构/题注/封面要素/字号行距
python -m gongwen template implementation_plan -o 实施方案.docx --doc-title "XX实施方案"
python -m gongwen template guideline -o 导则.docx --doc-title "XX建设导则"
```

### 方式二：npx skills 一行装成 Agent Skill

```bash
# 任意支持 Agent Skills 的 harness（Claude Code / Codex / Cursor 等）均可：
npx skills add linhut/gongwen-skill
```

或直接把仓库克隆到对应 Agent 的 skills 目录（WorkBuddy `~/.workbuddy/skills/`、
Claude Code `~/.claude/skills/`、AtomCode `~/.atomcode/skills/` 等）。

### 方式三：让 Agent 替你装（一句话）

不用记命令。把你的 Agent 当成会干活的助手，**原话复制给它即可**：

> **帮我安装 gongwen-skill，仓库是 https://github.com/linhut/gongwen-skill ，装完用 `--version` 验证一下。**

想让 AI 在你这个环境里当"公文专家"长期可用，再补一句：**把它装成你的 Skill（skills 目录），以后我叫你写公文就直接用。**

想少做选择题，一句话说清三件事（装哪个包、装到哪、怎么验证）：

- WorkBuddy：`把 gongwen-skill 装到 ~/.workbuddy/skills/ 下，验证 python -m gongwen --version`
- Claude Code：`用 npx skills add linhut/gongwen-skill 安装，然后跑一次 list-types`
- DSH：`把 gongwen-skill 作为 Cordis 插件装到 web profile，并启用公文全流程处理专家模式`

### 方式四：DeepSeek Harness (DSH) 插件

<details>
<summary><strong>展开：DSH 两种集成方式、专家预设与配置面板（点击展开）</strong></summary>

DSH 采用 Cordis 模块化微内核架构：技能体系基于本地文件系统（无中心化技能市场），插件体系基于 npm 包。
**CLI（`python -m gongwen`）是唯一业务逻辑入口**，DSH 插件（`dsh/`）只做 UI 代理与结果展示。

**方式 1：文件系统 Skill（轻量、跟随项目）**

```bash
# A. 项目级：克隆到工程目录（跟随项目，推荐）
git clone https://github.com/linhut/gongwen-skill.git ./third_party/gongwen-skill
ln -s ./third_party/gongwen-skill  ./.dsh/skills/gongwen-skill

# B. 用户级：全局可用，所有 DSH 会话都能发现
git clone https://github.com/linhut/gongwen-skill.git ~/skills/gongwen-skill
mkdir -p ~/.dsh/skills/
ln -s ~/skills/gongwen-skill  ~/.dsh/skills/gongwen-skill
```

**方式 2：Cordis 插件 bundle（Web UI Toolkit 可调用）**

```bash
# 用 DSH 官方 CLI 一键挂载（自动改 package.json + 重建 bundle）
dsh plugin --profile web add -w gongwen-skill

# 或在 Web Profile 目录下手动安装
cd ~/.dsh/profiles/web
npm i gongwen-skill -w
```

安装后确认 `~/.dsh/profiles/web/package.json` 中 `dsh.profile.bundles` 数组包含 `gongwen-skill`：

```jsonc
{
  "dsh": {
    "profile": {
      "bundles": [
        "@deepseek-ai/dsh-base",
        "@deepseek-ai/dsh-web-app",
        "gongwen-skill"
      ]
    }
  }
}
```

> 注意：`dsh.profile.bundles` 数组中**仅包含根包 `gongwen-skill`**，避免同时列入 `engine`/`gongwen` 子目录导致重复声明。
> 二开调试可用 link 模式：`dsh plugin --profile web add -w "link:/path/to/gongwen-skill"`。

**「公文全流程处理专家」Agent 预设**：插件通过运行时 `agentPresets.register()` 注册专家预设，
DSH Web 新建会话 → 模式下拉即可选用。人设覆盖 27 文种与 A–E 路径判定；工具面刻意**不含**
subagent/workflow/goal/plan-mode——工具越少越专注。业务能力由插件注册的 `gongwen` 模型工具提供，
标准模式里同样可用。

**设置面板（文档样式配置）**：系统设置 → **文档样式配置**，分 7 组共 18 项——基础设置（默认公文类型）、
页面设置（四边页边距）、**版头**（发文机关标志/发文字号/签发人）、**版记**（抄送/印发机关/印发日期）、
**落款**（落款单位/成文日期）、注入行为、输出行为。同一单位的版头/版记填一次后，生成类命令只要指定了 `-o`
就按「注入行为」开关自动补上，Agent 不再逐篇追问。数据写入 DSH 官方 settings 命名空间并同步到
`~/.gongwen-skill/dsh-config.json`（双向同步，CLI 镜像可直读）。

<details>
<summary>完整配置项（52 项）与优先级</summary>

| 配置路径 | 说明 | 默认值 |
|:---------|:-----|:-------|
| `default_doc_type` | 默认公文类型 | `notice` |
| `page_setup.margins.top/bottom` | 上下页边距 | `2.8cm` |
| `page_setup.margins.left/right` | 左右页边距 | `2.7cm` |
| `page_setup.header_distance` / `footer_distance` | 页眉/页脚距边界 | `1.5cm` / `2.3cm` |
| `body.font` / `body.size` / `body.line_spacing` | 正文 | `仿宋_GB2312` / `16pt` / `33pt` |
| `body.first_line_indent` / `body.align` | 首行缩进 / 对齐 | `2em` / `justify` |
| `doc_title.font` / `size` / `align` / `bold` / `line_spacing` | 大标题 | `方正小标宋简体` / `22pt` / `center` / `false` / `33pt` |
| `heading_1.*` | 一级标题（黑体 16pt / 33pt / 缩进 2em） | 同左 |
| `heading_2.*` | 二级标题（楷体_GB2312 16pt） | 同左 |
| `heading_3.*` | 三级标题（仿宋加粗 16pt） | 同左 |
| `signature.font` / `size` / `align` | 署名 | `仿宋_GB2312` / `18pt` / `center` |
| `layout.auto_inject` | 生成后自动注入版头/版记（指定 `-o` 才生效） | `false` |
| `layout.header.enabled` / `org_name` / `doc_number` / `signer` | 版头 | `true` / 空 |
| `layout.footer.enabled` / `cc` / `printer` / `print_date` | 版记 | `true` / 空 |
| `layout.signature.unit` / `date` | 落款单位 / 成文日期默认值 | 空 |
| `output.overwrite` / `keep_backup` | 允许覆盖 / 覆盖前保留 .bak | `false` / `true` |

优先级：official YAML &lt; custom YAML &lt; user YAML &lt; DSH config overrides &lt; 命令行 `--config-overrides`。
纯 CLI 临时覆盖：`python -m gongwen optimize input.docx -o output.docx --apply --config-overrides '{"page_setup":{"margins":{"top":"3.0cm"}}}'`。

</details>

**启动 DSH Web 服务**：`pip install -r requirements.txt` 后运行 `dsh --profile web`，浏览器访问
http://127.0.0.1:3080/ 即可让 Agent 自动加载本技能。

**适用场景对照**

| 你的场景 | 推荐方式 |
|:---|:---|
| 只想在终端用命令 | 方式一（pip） |
| 想让 DSH Agent 调用本技能，无需 Web UI | 文件系统 Skill |
| 想让 DSH Web UI 工具面板直接调用 | Cordis 插件 bundle |
| 二开插件本身，本地反复编辑 | link 模式 |
| 通用 Agent 一行安装 | `npx skills add linhut/gongwen-skill` |

> **DSH 版本要求**：Cordis 插件与专家预设需 **DSH ≥ 0.2.3-alpha.2 < 0.4.0**。早期 0.1.x 可仅使用文件系统 Skill。

**各版本对应的 DSH 兼容范围**（下表按 npm 已发布包体核对，选版本或排查老版本问题时查这里）：

| gongwen-skill | `engines.dsh` | 设置页/客户端接入 | 专家预设的文档工具 | 说明 |
|:---|:---|:---|:---|:---|
| ≤ 2.15.x | 未声明 | `settingsScope`（0.2.x 已移除） | 无预设 | 0.2.x 上客户端条目不激活，仅建议纯 CLI |
| 2.16.0 – 2.26.x | `>=0.1.2-0 <0.4.0` | `configForms`→`settingsScope` 双探测；`dsh.client.inject` 仍指向已移除的 `dsh-client-ui-settings-plugins` | 2.16 用 `dsh-tool-office` | 客户端条目在 0.2.x 上 pending，设置页可能不出现 |
| 2.27.0 – 2.31.x | `>=0.1.2-0 <0.4.0` | 同上 | `dsh-tool-document`（写死） | 宿主缺该包时预设 `never started`，其余能力正常 |
| 2.32.0 – 2.34.0 | `>=0.2.3-alpha.2 <0.4.0` | 去掉错误的 `settings-plugins`（暂不声明 inject） | `dsh-tool-document`（写死） | 同 `never started` 风险 |
| 2.35.0 | `>=0.2.3-alpha.2 <0.4.0` | `dsh-client-ui-renderer` + `dsh-client-ui-settings`（正确） | `dsh-tool-document`（写死） | 客户端已正确，预设仍有 `never started` 风险 |
| **2.39.0 起** | `>=0.2.3-alpha.2 <0.4.0` | 同上 | **按宿主内置预设动态选择**（office / document / 省略） | **推荐**：兼容 0.2.3 与 0.3.0-rc 两条线 |

> 注意：`engines.dsh` 只决定「能否安装」，不保证运行时设置页与专家预设可用。遇到「设置里没有文档样式配置」或「预设显示加载失败」时，先对照上表确认版本；**升级到 2.39.0 及以上**可同时解决这两类问题。更早版本如仍在使用，建议升级。

</details>

### 方式五：纯对话 LLM（提示词知识库）

<details>
<summary><strong>展开：豆包/Kimi/ChatGPT 网页版怎么用（点击展开）</strong></summary>

本工具是本地 Python 命令行程序，纯网页对话**没有命令执行能力**，只能提供写作指导，不能替你执行。
项目内置以下纯文本资源，可直接作为**公文写作指导的知识库**喂给网页大模型：

| 资源 | 位置 | 内容 |
|:-----|:-----|:------|
| 公文语言风格提示词库 | `prompts/style-prompts.md` | 6 套风格（庄重严谨/平实简洁/宏观概括/请示商洽/法规条文/讲话稿） |
| 使用指引与决策速查 | `prompts/usage-prompts.md` | 最小可用指引、决策速查、每种公文类型的用法模板 |
| 公文类型规则库 | `rules/official/*.yaml`（27 种类型 + `_common`/`_longdoc` 两基座） | 每种类型的格式规范 + 内容层定义（如"请示应以'妥否，请批示'结尾"） |
| 通用格式标准 | `rules/official/_common.yaml` | GB/T 9704 国标全文参数 |
| 技能完整指令 | `SKILL.md` | 路径路由、执行标准、质量评审、禁令清单 |

**如果你是无法执行代码的纯对话 AI**，读到本文件请这样做：

1. 告知用户「这是本地运行的 Python 命令行工具，需要在本机安装后使用」，说明能做什么。
2. 引导用户本机安装：`git clone https://github.com/linhut/gongwen-skill.git && cd gongwen-skill && pip install -r requirements.txt`（或 `pip install gongwen-skill`）。
3. 按用户需求给出对应命令（检查/修复/生成/润色等），由用户本机执行后把输出带回给你解读。
4. 回答公文写作问题时可直接引用上述资源，例如"通知怎么写"引用 `notice.yaml` 结语规范 + `style-prompts.md` 庄重严谨风格。

</details>

### 方式六：WorkBuddy 技能市场

已上架 **WorkBuddy 技能市场**，不用克隆仓库：

1. 打开 WorkBuddy → 左侧「专家 · 技能 · 连接器」→「技能」→「技能市场」
2. 搜索「**公文全流程处理专家**」（市场标识 `gongwen-toolkit`）→ 点右上角「+」安装
3. 安装后在对话中直接调用

> 市场版按 WorkBuddy 的包规范打包（多层代码收进 `scripts/runtime.zip`，首次运行自动解包到 `~/.gongwen-skill/wb-runtime/`），功能与源码版一致；
> 仍需本机 Python ≥ 3.10 与 `python-docx` / `pydantic` / `pyyaml`。

<details>
<summary><strong>展开：各平台的「公文全流程处理专家」形态与进入方式</strong></summary>

同一个品牌名，不同平台用各自原生机制实现（**没有一份预设文件能通吃所有平台**）：

| 平台 | 机制 | 本仓库文件 | 怎么用 |
|------|------|-----------|--------|
| **DeepSeek Harness (DSH)** | Agent 预设 | `presets/` + `dsh/index.js` | 模式下拉选「公文全流程处理专家」 |
| **Claude Code** | subagent | `.claude/agents/gongwen-expert.md` | `@公文专家` 或 `claude --agent gongwen-expert` |
| **Cursor** | rule | `.cursor/rules/gongwen.mdc` | 公文场景按 description 自动命中 |
| **Codex / Gemini CLI** | AGENTS.md | `AGENTS.md` | 自动读取指令文件 |
| **WorkBuddy** | 技能市场 Skill | `SKILL.md` | 技能市场搜「公文全流程处理专家」安装（见方式六） |
| **通用 Agent** | SKILL.md | `SKILL.md` | 读取 frontmatter 加载技能 |

进入「公文专家」模式：

- **Claude Code**：`@公文专家 帮我写一份通知`，或启动时 `claude --agent gongwen-expert`
- **DSH**：新建会话 → 模式下拉 → 选「公文全流程处理专家」
- **Cursor**：公文场景自动命中，无需手动切换
- **WorkBuddy**：技能市场安装后，对话中直接说「帮我写一份通知」
- **其他 Agent**：直接说「帮我写公文」，Agent 读 SKILL.md 自动加载

向导式交互（wizard）的 Agent 非交互模式：`python -m gongwen wizard --answers 答案.json`（顶层带 `path`：
`{"path": "A", "input": "原文.docx", "doc_type": "notice", "output": "成品.docx", "apply": true}`）；
加 `--dry-run` 只打印将执行的命令。不写 `apply` 时 A/B/D 仅预览不执行（安全默认）。

</details>

---

## 能力地图

### 防编造机检与文风指纹

内容可信双闸，与既有命令协同、默认不改变现有行为：

| 能力 | 用法 | 一句话说明 |
|---|---|---|
| **防编造机检** | 生成类命令加 `--no-fabrication` | 词表级机检：疑似发文字号（高置信）/无出处精确数据/疑似人物+职务+讲话（P1 提示），AI 腔与元话语（P2 表达风险）。默认关闭、只提示不阻断；`--json` 输出 `fabrication_check` 字段，optimize-content 检出项转批注 |
| **文风量化指纹** | `style-fingerprint 公文.docx` | AI 腔词密度/空洞修饰/元话语/句型四维指标 + 评分（≥90 优 / 75~89 良 / 60~74 中 / <60 偏 AI 味），分文种基线、`--baseline` 覆盖、`--allowlist` 白名单，只读只提示 |

### 全部命令（33 项，按场景分组）

**🏗️ 生成**

| 能力 | 命令 | 说明 |
|------|------|------|
| 列类型 | `list-types` | 列出 27 种支持的文种（24 种公文+桌签 + 技术方案/实施方案/导则） |
| 模板生成 | `template` | 公文出示范文本；长文档类型出**骨架**（封面+修订记录+目录域+章节+页码域） |
| 解析 | `parse` | `.docx` → 结构化 DocumentModel（含文本框/修订摘要） |
| 模型生成 | `generate` | 从 JSON 模型生成 `.docx`（可加 `--no-fabrication`） |
| Markdown 转公文 | `md2docx` | Markdown 直接转格式化 `.docx`（支持 Front Matter；可加 `--no-fabrication`） |
| 四步合一生成 | `draft` | Markdown 草稿 → 国标成品 + 自动验证（可加 `--no-fabrication`） |
| 样式学习 | `style-learn` / `style-list` | 从标准文档学三级样式生成命名模板，`optimize -t 模板名` 套用 |

**🔍 格式检查与修复**

| 能力 | 命令 | 说明 |
|------|------|------|
| 文种识别 | `check`/`optimize` 免 `-t` | 三级降级：文件名关键词 → 标题区关键词 → 结构特征 |
| 格式检查 | `check` | 按国标检查，分级 P0/P1/P2（只读，`--json` 可机器解析） |
| 格式修复 | `optimize` | 自动修复字体/字号/行距/页边距；`--verify` 残留 P0 退出码非 0；`--apply` 执行 |
| 一键修复 | `fix-common` | 路径 D：段落类型修正 + 编号拆分 + 首句加粗 + 加粗范围修复，不含 AI 声明段 |
| 首句加粗 | `bold-first` | 正文段落首句自动加粗（公文规范） |

**✍️ 内容优化与审校**

| 能力 | 命令 | 说明 |
|------|------|------|
| 内容优化 | `optimize-content` | Word 原生修订+批注（默认 tracked）；`--preset quick/full/review`；可加 `--no-fabrication` |
| 完整审校 | `full-review` | 格式修复 → 内容优化 → 批注输出，一条命令 |
| 文风指纹 | `style-fingerprint` | 四维指标+评分（只读只提示） |
| 文档审计 | `audit` | 检查删除线/加粗/AI 声明等痕迹 |
| 审稿流转单 | `review` | 按五角色/三角色审稿机制生成审稿意见 |
| 向导式交互 | `wizard` | 菜单选 A/B/C/D/E → 逐项填参 → 预览确认 → 执行 |

**🎨 版式与工具**

| 能力 | 命令 | 说明 |
|------|------|------|
| 版式套用 | `layout` | 一次注入版头+版记（可选页码），默认套用设置页配置 |
| 版头 / 版记 / 页码 | `header` / `footer` / `pagenum` | 单独注入；页码为 Word PAGE 域动态页码（单右双左） |
| 桌签生成 | `table-signs` | 从名单批量生成 A5 横版会议桌签 |
| 渲染验收 | `render` | docx → 逐页图片，检查分页/表格劈裂/签章区（需 LibreOffice 或 docx2pdf） |
| 字体管理 | `font` | 标准字体自动下载并安装 / 检查 / 本地导入（个人学习使用，SHA256 校验） |

**⚙️ 运维**

| 能力 | 命令 | 说明 |
|------|------|------|
| 规则管理 | `rule-export` / `rule-import` / `rule-list` | YAML 三层规则（official < custom < user）导出/导入/列出 |
| 检查更新 | `check-update` | PyPI 权威判定 + GitHub 备用 + 国内镜像提示（`--json` 可解析） |
| 诊断修复 | `doctor` / `repair` | 全面自检（版本一致性/依赖/字体/DSH 文件/风格）与自动修复 |
| 会话交接 | `handoff` | 跨会话上下文传递（长任务收尾必写，`--list` / `--latest`） |

---

## 直接这样说

Agent 装成 Skill 后，不用记命令，直接说话：

| 用户说 | Agent 行为 | 路径 |
|--------|-----------|------|
| "帮我检查这份通知的格式" | 自动执行 `check` 并展示问题清单 | A |
| "帮我排版这份红头文件" | 自动执行 `optimize --apply` 修复格式 | A |
| "润色一下这份报告的措辞" | 生成 `changes.json`，执行 `optimize-content`（tracked 修订+批注） | B |
| "帮我写一份关于XX的通知" | 追问细节后走草稿 → `md2docx` → `optimize` → `check` | C |
| "核验一下这份新闻稿里的人名职务" | `optimize-content --output-tasks` → Agent 核验 → `--input-tasks` 回填 | B+协作 |
| "检查这篇稿子有没有 AI 腔" | 执行 `style-fingerprint`，按四维指标给润色建议 | 独立 |
| "给这份会议通知生成桌签" | 询问名单后执行 `table-signs` | 独立 |
| "看看这份文档有没有问题" | 执行 `audit` 检查删除线/加粗/AI 声明 | 独立 |

对话示例：

```
用户：帮我优化这份会议通知的第二章节措辞

Agent：已判定为内容优化（路径 B），正在执行——
python -m gongwen optimize-content 会议通知.docx --changes changes.json --apply --paragraphs "5-8"
交付物：会议通知_庄重严谨_2026-08-01_v1.docx（Word 原生修订+批注版）
```

---

## 内容优化（路径 B）核心能力

### 三种输出模式（`--mode`）

| 模式 | 说明 |
|------|------|
| `tracked`（默认） | **Word 原生修订标记 + 批注**，审阅面板逐条接受/拒绝 |
| `comment-mode` | 仅 Word 原生批注 |
| `inline` | 行内差异对比版（原文灰色删除线 + 优化后红色高亮 + 修改说明） |

### 8 色审阅角色方案

| 角色 | 颜色 | 语义类别 |
|------|------|---------|
| 格式审校 | 蓝 `2E86C1` | 格式优化 |
| 用语审校 | 绿 `27AE60` | 用语优化 |
| 逻辑审校 | 红 `E74C3C` | 逻辑优化 |
| 法规审校 | 紫 `9B59B6` | 法规合规 |
| 综合审校 | 橙 `F39C12` | 内容优化 |
| 事实核验 | 青 `00BCD4` | 事实核验 |
| GongWen-Skill修订 | 玫红 `E91E63` | 内容/事实核验修订 |
| 风格审校 | 深紫 `6C3483` | 风格优化（自动应用） |

### 事实核验与 Agent 协作

- **默认执行**：实体提取（人名/职务/机构全称）→ 交叉核验 → "存疑/已确认/未经核验"批注；能发现职务写反等严重事实错误
- **背景资料增强**：`--background` 传入 docx/pdf/md/txt/URL 构建基准
- **Agent 协作**：`--output-tasks` 输出待核验实体与风格请求 → Agent 用自身 LLM+搜索处理 → `--input-tasks` 回填合并（推荐模式，无需配置任何 LLM 环境变量）
- **结构/焦点自动检查**：结构完整性 + 逻辑闭环（听取→指出→强调→要求）/时间一致性等，自动生成按角色区分的批注
- **风格增强**：输出 5 套上下文信号，风格建议 auto-accept 合入已有变更，批注标注【已自动应用】

<details>
<summary><strong>optimize-content 常用参数速查</strong></summary>

```text
--mode tracked|inline        输出模式（默认 tracked）
--reviewers 3|5|6            审稿角色数（默认 6 完整版）
--changes <json>             变更列表（paragraph_index/original_text/optimized_text/reason/category）
--background <paths>         背景资料（事实核验基准）
--auto-generate              无 changes.json 时基于内置规则自动生成优化建议（需 LLM）
--output-tasks <json>        输出待 Agent 处理任务
--input-tasks <json>         读入 Agent 回填结果
--style <名称>               语言风格（--style 显式 > changes.style > doc_type 映射 > 默认庄重严谨）
--no-style-enhance           禁用风格增强（默认开启）
--no-fabrication             O1 防编造机检：检出项转批注（默认关闭）
-t/--doc-type <类型>         显式指定公文类型（默认自动检测）
--show-rules                 输出文档类型内容层规则摘要
--show-confirmed             已确认实体也生成批注
--precheck                   预检 changes 与原文一致性（不生成文档）
```

</details>

---

## 格式基准与文种

### GB/T 9704 标准格式

| 元素 | 字体 | 字号 | 对齐 |
|------|------|:----:|:----:|
| **公文标题** | 方正小标宋简体 | 二号（22pt） | 居中 |
| **一级标题**（一、二、三） | 黑体 | 三号（16pt） | 首行缩进2字符 |
| **二级标题**（（一）（二）） | 楷体_GB2312 | 三号（16pt） | 首行缩进2字符；起领句句号后正文回仿宋 |
| **三级标题**（1. 2.） | 仿宋_GB2312 **加粗** | 三号（16pt） | 首行缩进2字符 |
| **正文** | 仿宋_GB2312 | 三号（16pt） | 首行缩进2字符 |
| **西文/数字** | Times New Roman | 与中文字号一致 | — |
| **页码** | 宋体（4号半角） | 四号（14pt） | 单页右/双页左（双面打印） |
| **页边距** | — | — | 上2.8/下2.8/左2.7/右2.7 cm |

<details>
<summary>讲话稿与主持词（朗读件，独立排版）</summary>

- **讲话稿（speech）**：页边距上3.7/下3.5/左2.8/右2.6 cm；标题方正小标宋简体 24pt 居中、行距 35pt；一级标题黑体 18pt、二级标题楷体_GB2312 18pt；署名/日期楷体_GB2312 18pt 居中；正文仿宋_GB2312 18pt 不加粗、行距 30pt exact。
- **主持词（host_speech）**：页边距与普通公文一致；标题 24pt 居中、行距 35pt；主持人信息/日期楷体_GB2312 18pt；正文 18pt 不加粗、行距 30pt exact，议程引导句可局部加粗。
- 两者均跳过版头/版记/发文字号/密级检查。（样式以最终版定稿为准）

</details>

### 支持的 27 种文种

通知 · 请示 · 报告 · 函 · 会议纪要 · 纪要 · 决定 · 通告 · 公告 · 命令 · 通报 · 议案 · 批复 · 指示 · 制度 · 公报 · 意见 · 总结 · 方案/计划 · 桌签 · 决议 · **新闻稿/简报** · **讲话稿** · **主持词**

非公文类长文档（独立基座 `_longdoc`）：技术方案 · 实施方案 · 导则

> 每种类型对应 `rules/official/*.yaml`，含格式规则 + 内容层定义，驱动 check/optimize/optimize-content 全链路。

---

## 规则化与二次定制

规则以 YAML 定义，三层优先级 **official &lt; custom &lt; user**（用户覆盖 `~/.gongwen-skill/user_rules/*.yaml`）：

```bash
python -m gongwen rule-export notice -o notice_rules.yaml
python -m gongwen rule-import my_company -f 公司规范.yaml
python -m gongwen rule-list --source all
```

## 使用红线

1. **保密先于生成**：涉密材料先脱敏再处理；正式发文须走单位审核流程，生成物仅为草稿
2. **人事信息准确性铁律**：领导姓名/机构全称/职务等只有"确定"或"`[XXX]` 占位"两种状态，严禁推理填造
3. **不编造政策依据、数据、结论**：缺失信息用占位符，`--no-fabrication` 机检辅助把关
4. **三防线**（新增检查能力共同遵守）：默认关闭、显式开启；评测回归兜底（`evals/`）；只提示不阻断

## 字体管理

本工具面向**个人使用**：默认用你电脑上已有的字体排版，不需要装任何字体即可出标准公文。

| 场景 | 用什么 | 说明 |
|------|--------|------|
| 本机正常用 | **什么都不用做** | 直接生成/排版，用本机字体 |
| 缺字体的机器 | `font install` | **自动下载并安装**：从本项目 Release 字体包拉取（latest → 固定 tag → DoH 兜底三级），落盘前逐字节 SHA256 校验 |
| 内网/无外网环境 | `font import` + `font install` | 从本地字体目录导入缓存后安装，零网络 |
| 文档要发给别人 | `--embed-fonts` | 字符子集嵌入 docx，收文方不装字体也不走样 |

```bash
python -m gongwen font install                        # 缺失字体自动下载并安装（个人学习使用）
python -m gongwen font check                          # 检查安装状态
python -m gongwen font import --from D:\内网共享\字体  # 内网环境：从本地目录/文件导入
```

<details>
<summary><strong>字体下载供应链与嵌入（--embed-fonts）技术细节</strong></summary>

**下载链路（个人学习使用定位）**：

- 下载源仅限**本项目自己的 GitHub Release 附件**（`gongwen-fonts.zip`，当前锚点 v2.26.1），不触碰任何第三方分发渠道
- 三级回退：`releases/latest` → 固定 tag 直连 → GitHub 不可达时安全 DNS（DoH）直连兜底
- 落盘前双重校验：整包 ≤20MB 大小上限 + 包内每个字体逐字节 SHA256 比对内置哈希表（`BUILTIN_FONT_SHA256`），哈希不匹配一律拒绝，仿冒/损坏文件进不了系统
- 缓存位置 `~/.gongwen-skill/fonts/`（可 `GONGWEN_FONTS_DIR` 指向内网共享目录）；缓存命中零网络
- 字体版权与再分发授权由使用方自行确认，本项目许可证（PolyForm NC）不等同于字体授权

**嵌入细节**：

- 嵌入按 ECMA-376 ODTTF 标准做法，Word 原生识别；搜索顺序：环境变量目录 → 项目槽位 → 导入缓存 → 本机系统字体（设 `GONGWEN_EMBED_NO_SYSTEM_FONTS=1` 排除系统目录）
- 需要 fonttools：`pip install "gongwen-skill[embed]"`；未安装时提示并跳过，不影响出文档
- 只嵌"文档真的用到"的字符：一篇 42 字通知三套字体合计约 +50 KB（全量嵌入要 11 MB）
- 按 OpenType `OS/2.fsType` 检查嵌入许可：Restricted License、许可不明和仅位图嵌入跳过；宋体/黑体/Times New Roman 等系统常见字体不嵌（对方一定已有）
- 嵌入只减少字体替换，不保证 Word / WPS / LibreOffice 分页逐像素一致；只读外发与归档优先 PDF/OFD
- `render` 的 PDF 转图后端需要 PyMuPDF：`pip install "gongwen-skill[render]"`，缺失时自动降级

</details>

## 性能

解析层为纯 Python 算法级实现，Windows / macOS / Linux 一致（无 C 扩展、无多进程、无平台 API）。
表格解析、段落格式、文本聚合均为 OOXML 直读：

| 文档规模 | `parse` | `check` | 端到端 |
|:--|--:|--:|--:|
| 10 段通知 | 28ms | 28ms | &lt;0.6s |
| 290 段 / 8 表导则 | 0.5s | 0.03–0.1s | ~0.8s |
| 300 页 / 37MB / 10089 段 / 95 表 | 7.4s | ~0.2s | 9.4s |

> 大文档耗时约 90% 在解析，"慢"通常是文档本身大。判读与排错见 `SKILL.md` 附录二。

## 质量保障

| 门禁 | 内容 |
|------|------|
| 测试 | 全量 484 项测试，CI 矩阵 Python 3.10～3.14 + Node 20/22/24 |
| 类型 | pyright 基线门禁（新错误增量必须为 0） |
| 风格 | pycodestyle（120 列）零违规 |
| 评测 | `evals/` 防编造检出率 ≥95% / 误报率 ≤5% 验收口径（当前 100% / 0%，26 例种子集，程序化断言，局限见 README 顶部证据区） |
| 发布 | OIDC Trusted Publishing + `verify_release.py` 产物硬校验 + 隔离 venv 安装冒烟 |
| 自检 | `doctor` 全项诊断（版本一致性/依赖/字体/DSH 文件/代码风格） |

## 常见问题

**1. Windows cmd 中文乱码？**
工具内部已统一按 UTF-8 输出，乱码仅影响原生 cmd 的交互显示。任选其一：改用 Windows Terminal / VS Code；或先 `chcp 65001`；或设 `PYTHONIOENCODING=utf-8`。

**2. 本机同时有 pip 副本和源码仓库，行为对不上？**
`python -m gongwen --version` 查看版本与加载路径；统一用 `pip install -e .`（指向源码）或 `pip uninstall gongwen-skill`（只留源码）。

**3. GitHub 不可达怎么办？**
工具内置自动兜底：下载资源、检查更新遇网络问题时自动改用安全 DNS（DoH）直连重试。仍不可达时检查代理 DNS 覆盖，或用下方[镜像仓库](#许可证与出处)。

**4. 需要配置 LLM 吗？**
默认不需要——确定性工作全自包含。可选能力（LLM 实体提取、自动生成优化建议）需配 `GONGWEN_LLM_API` 系列环境变量；Agent 环境推荐走 `--output-tasks`/`--input-tasks` 协作，无需任何配置。`GONGWEN_WEB_VERIFY=1` 开启事实核验互联网交叉核验。

**5. 依赖重吗？**
仅 3 个纯 Python 包：`python-docx`、`pydantic`、`pyyaml`。无数据库、无 Web 框架、无桌面端；字体嵌入/渲染为可选 extras。

## 关注与交流

<div align="center">

<img src="docs/assets/qq-group.jpg" width="220" alt="GongWen-skill QQ 交流群二维码，群号 1105684117" />

**扫码加入 QQ 交流群（群号 1105684117）**

使用问题、排版交流、插件开发与版本动态

| 平台 | 说明 |
|:-----|:------|
| 💬 **QQ 群** | 扫上方二维码加入，与中文用户实时交流 |
| 🎮 **Discord** | [加入 Discord 服务器](https://discord.gg/4qT7TPdft) — 实时交流、问题讨论、版本更新通知 |
| ✉️ **邮箱** | [root@linhut.cn](mailto:root@linhut.cn) — 问题反馈、合作与商业授权咨询 |

</div>

规则写错了、遇到新场景、发现 bug，请到 [Issues](https://github.com/linhut/gongwen-skill/issues/new/choose) 提交；使用心得也欢迎提 Issue 或进群交流。

## 版本回退

新版本在你的环境里出问题时，可直接回退：

```bash
pip install "gongwen-skill==2.39.0"     # Python CLI
npm i -g gongwen-skill@2.39.0           # DSH 插件
git checkout v2.39.0 && pip install -e . # 源码
```

回退后运行 `python -m gongwen --version` 确认版本，再生成一份样例文档验证即可。完整清单见 [ROLLBACK.md](ROLLBACK.md)。

## 许可证与出处

**PolyForm Noncommercial License 1.0.0** · **(c) 2026 Jose AI** · https://www.linhut.cn

源码公开。个人、学习、教育、研究及其它**非商业用途**可按许可证免费使用；**商业使用需事先取得商业授权**，包括商业集成、付费服务、SaaS、企业内部业务流程或商业再分发。政府机关、教育机构、公益组织、公共科研机构等按许可证定义属于非商业主体，可免费使用。商业授权请联系 [Issues](https://github.com/linhut/gongwen-skill/issues) 或邮件 root@linhut.cn。

> 版本说明：本项目自本版起由 MIT 许可证调整为 PolyForm Noncommercial 1.0.0；此前已发布的版本（v2.39.0 及更早）仍依原 MIT 许可证授权，不受影响。

本 Skill 源自开源项目 [AI 公文智能优化助手](https://github.com/linhut/document-ai-assistant)。格式引擎与规则 YAML 版权归原作者所有，依原项目许可证发行。

### 镜像仓库

- GitHub：https://github.com/linhut/gongwen-skill
- GitCode：https://gitcode.com/linhut/gongwen-skill
- AtomGit：https://atomgit.com/linhut/gongwen-skill

---
name: gongwen-skill
description: 公文全流程处理专家。支持 .docx 公文按 GB/T 9704 国家标准做内容生成（template 模板生成、md2docx Markdown 转公文、draft 草稿成文、generate 模型生成）与内容优化（check 格式检查、optimize 自动修复、optimize-content 行内内容修订，红色标注+删除线+修改说明、style-learn 样式学习），以及版头/版记/页码注入（layout 一次套用设置页配置，不必逐次询问单位信息）。覆盖通知/请示/报告/函/会议纪要等 27 类文种。完全自包含，克隆即用，无需数据库或后端服务。
whenToUse: 当用户需要处理中文公文（.docx格式）时，包括内容生成（模板生成、Markdown转公文、草稿成文）、格式检查、自动修复、内容润色、样式学习（从标准文档学习排版样式生成自定义模板）、版头版记注入等场景。适用于通知/请示/报告/函/会议纪要/新闻稿/讲话稿等27种公文类型。
user-invocable: true
metadata:
  author: Jose AI
  repo: https://github.com/linhut/gongwen-skill
  license: PolyForm-Noncommercial-1.0.0
  python: ">=3.10"
  dsh_version: compatible
  doc_types: 27
  standard: GB/T 9704-2012
---

<!--
  (c) 2026 Jose AI (https://www.linhut.cn)
  https://github.com/linhut/gongwen-skill
  Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
-->

# 公文全流程处理专家（GB/T 9704）

---

## ⚠️ 硬门控（Agent 必须遵守，不可跳过）

### 一、执行前路径声明

**在任何操作之前，Agent 必须先声明以下内容，不得跳过：**

```
■ 当前调用环境：[CLI / workbuddy / cloudcode / dsh / dialogue-only / 其他（请注明）]
■ 用户需求判定：[路径 A 格式修复 / 路径 B 内容优化 / 路径 C 生成公文 / 其他（请注明）]
■ 判定依据：[用户原话或内容摘要]
```

**环境适配规则**：

| 环境 | 能力 | 行为要求 |
|------|------|---------|
| **CLI 直接调用** | 可执行命令、读写文件 | 必须执行完整命令（`python -m gongwen check/optimize/optimize-content`），展示命令和输出 |
| **workbuddy / cloudcode** | 加载 SKILL.md 注册为 skill，可执行命令 | 加载 skill 后直接调用 CLI 命令，按 SKILL.md 指引执行路径路由和禁令 |
| **dsh** | 加载 SKILL.md + cordis 插件，可执行命令、有 Web UI | 加载 skill 后调用 CLI 命令，或通过 DSH 插件 API 调用；配置面板可调整排版参数 |
| **dialogue-only** | 纯对话，**不能执行命令** | 不应直接执行命令，应引导用户手动操作；同时可读取项目内的文字性资源库（`prompts/style-prompts.md`、`prompts/usage-prompts.md`、`rules/official/*.yaml`、`SKILL.md` 等）作为公文写作指导的知识库，在对话中提供用词用语、写作规范、风格指引等专业建议；参考 README.md 中的「纯对话 LLM 使用指引」 |

> **格式兼容性**：工具链基于 OOXML（`.docx`），**不支持旧版 `.doc`（OLE2/WPS 二进制格式）**。用户提供 `.doc` 文件时，Agent 应先用 WPS/Word「另存为 .docx」；本机装有 WPS 时可用 COM 转换：`KWPS.Application` → `Documents.Open(src)` → `SaveAs(dst, 12)`（WPS 枚举 12 = OOXML），再走 `check/optimize/optimize-content` 全流程。

### 二、聚合禁令（违反任一条即为不合格执行）

```
❌ 路径 B（内容优化）严禁自写 Python 脚本操作 docx——必须使用 optimize-content 命令
❌ 路径 B 严禁只交付干净版不交付差异对比版——差异对比版是唯一交付物
❌ 严禁连续多次执行 optimize-content 而不穿插 optimize——多轮优化必须先走路径 A 生成中间稿
❌ 严禁凭空编造 reference（如"公文'主持词'写作规范"）——引用必须真实可查
❌ 严禁静默失败——命令出错必须向用户报告错误信息和排查过程
❌ 严禁未读取参考文件声称"已阅读"——扫描件 PDF 应尝试 OCR 或告知用户
❌ 严禁编造领导姓名、机构名称、职务、人物姓名——所有人事信息必须来源明确或用 XXX 占位
❌ 严禁把掩码占位符猜成真实内容——读到 `{{TERM_xxx}}`、`{{PASSWORD_xxx}}` 等占位符时，必须回源按 Unicode 码点直读，或直接问用户，不得按读音/字形推测
❌ 严禁以脚本自检代替目视验收——交付前必须渲染逐页看过，格式报告通过 ≠ 观感正常
```

### 三、模板保留策略（当用户提供 .docx 模板时）

- **必须严格保留模板的格式约定**：文档样式、字体、页面布局（边距/页面大小/方向）、页眉页脚、分节结构和表格样式
- **不得引入模板中不存在的结构或版式**，不得静默偏离模板
- 若用户需求与模板约束冲突，先说明具体冲突并获得用户明确同意，再做结构性变更

### 四、依赖降级策略（依赖缺失时的强制处理顺序）

当必需依赖缺失或不可用时，Agent **必须**按以下顺序处理：

1. **先尝试安装**：`pip install -r requirements.txt`（或按 requirements.txt 补充安装缺失包）
2. **再使用降级模式**：若安装失败或工具仍不可用，运行指定的降级命令：
   | 缺失依赖 | 主用命令 | 降级命令 |
   |---------|---------|---------|
   | python-docx | `pip install python-docx` | 不可降级（核心依赖），需修复安装环境 |
   | pydantic | `pip install pydantic` | 不可降级（模型定义依赖） |
   | pyyaml | `pip install pyyaml` | `python -m gongwen` 内置 YAML 解析兜底（rules 加载） |
   | lxml | `pip install lxml` | 不可降级（OOXML/批注/修订注入核心） |
   | LibreOffice（文档转图片） | `soffice --headless --convert-to pdf` | `python engine/docx_to_image.py <docx> --outdir <dir>`（docx2pdf/PyMuPDF 降级） |
   | kdocs-cli（可选云协作） | `kdocs-cli --help` | 回退纯本地流程，不影响 gongwen 功能 |
3. **不得自创降级方案**：严禁自行替换工具、使用替代流程或自创降级方案，除非上述两步均已尝试且确实无法满足任务需求

### 五、环境说明

本 Skill 通过多种方式被 AI 平台加载使用：

| 方式 | 说明 |
|------|------|
| **本地 CLI** | 克隆仓库 → `pip install -r requirements.txt` → `python -m gongwen <命令>` |
| **WorkBuddy / CloudCode 类** | 将仓库路径加入 skills 目录，加载 SKILL.md 后注册为 skill，Agent 可直接调用 CLI 命令 |
| **DeepSeek Harness (DSH)** | 通过 npm 包或 skill 目录加载，支持 cordis 插件体系（Web UI 配置面板 + API 路由） |
| **纯对话 LLM** | 无法执行代码的 AI 平台（如豆包、Kimi、ChatGPT 网页版），应引导用户手动操作，详见 README.md 使用指引 |

### 六、版本自检（Agent 必须在技能加载后执行）

1. 读取 `gongwen` 包顶部的 `__version__` 常量，获取本地版本号
2. 告知用户：`当前加载 gongwen-skill v{__version__}`
2.5. **本机副本漂移 + 字重自检**（v2.40 起，强制，不能只报版本号就宣称"已确认版本"）：
   ```bash
   python -m gongwen doctor
   ```
   - **「技能副本漂移」**：FAIL = 本机存在过期的技能副本（`~/.workbuddy/skills`、
     `~/.claude/skills`、`~/.gongwen-skill/wb-runtime` 等）。旧副本的规则会直接被 Agent
     套用，与仓库新规则不一致——2026-12-28 本机两份 v1.12.x 副本仍带讲话稿
     `body.bold: true`，而仓库 v2.39.0 早已是 `false`。**必须先按提示更新或删除旧副本**，
     再向用户声明实际使用的是哪一份路径，不得含糊带过
   - **「字体字重」**：仅常规字重的字体在 Word 里走合成加粗，大字号整段加粗会发糊。
     有该项告警时，加粗严格走白名单（仅领句/短标题），不要整段加粗
3. **版本自检**（不能只用本地 `git describe`——它只读本地可达 tag，未 fetch 时会误判本地即最新；也不能只查单一仓库——网络抖动会导致误判）：
   ```bash
   # 首选：CLI 内置自检命令（PyPI pip 包权威判定 + GitHub 备用渠道，自动比对本地版本）
   python -m gongwen check-update

   # 手动回退：PyPI 权威（pip 包发布源）
   python -c "import urllib.request,json;print(json.loads(urllib.request.urlopen('https://pypi.org/pypi/gongwen-skill/json',timeout=10).read())['info']['version']))"
   ```
   - **PyPI 为权威判定渠道**（pip 包核心分发，pip install -U 即从 PyPI 拉取）；PyPI 不可达时回退 GitHub tag（备用渠道，git 用户/CI 触发源）
   - GitCode/AtomGit 与 GitHub 同源 tag，仅在 GitHub 不可达时作国内拉取镜像提示（不参与版本判定）
   - GitHub 不可达且触发 DNS 诊断时（系统解析为保留/Fake-IP 段），`check-update --json` 会输出 `dns_diagnosis` 字段（含 `hosts_suggestions`），如实向用户转述排查建议即可
   - 若全部渠道均不可用（无 git/无网络），**必须明确告知用户"版本自检因无法访问远程而跳过"**，不得静默假设本地即最新
3.5. **本地 git tag 对比**（P6，Agent 执行版本确认时补充）：
   - 优先对 skill 安装目录执行 git tag 对比：
     ```bash
     git -C "<skill安装目录>" describe --tags --abbrev=0
     ```
   - 若 skill 目录不在 git 管理下，应告知用户"无法执行版本对比，建议手动检查 GitHub 更新"
   - 版本对比结果若发现本地版本落后于最新 tag，应在执行前**警告用户**
4. 若权威渠道最新版本 > 本地 `__version__`，提示用户：
   ```
   有更新可用：最新版 {最新版}，当前 {本地version}
   安装形态自动检测（pip 包 / git 目录），按形态给出精准更新命令：
     pip 包安装：pip install --upgrade gongwen-skill
     git 目录安装：cd <gongwen-skill目录> && git pull && git fetch --tags
   拉取地址：
     PyPI（权威）：https://pypi.org/project/gongwen-skill/
     GitHub（备用）：https://github.com/linhut/gongwen-skill
     GitCode / AtomGit（国内镜像）：https://gitcode.com/linhut/gongwen-skill / https://atomgit.com/linhut/gongwen-skill
   ```

### 七、会话交接（长任务收尾必须遵守）

**目的**：跨会话上下文传递。当会话结束（上下文溢出/超时/人为中断/用户说"下次继续"）时，新会话的 Agent 必须能**无需用户复述**即可继续任务。

**收尾时（满足任一条件 → 结束前必须写交接文档）**：
- 本轮会话处理了 3 个以上公文文件
- 执行了多轮 check / optimize / optimize-content 迭代
- 用户明确表示"下次继续""先到这里""收尾"
- 会话上下文即将耗尽或已发生压缩

交接文档写入：`~/.gongwen-skill/handoffs/{YYYY-MM-DD}_{简短描述}.json`
（位于 `APP_DATA_DIR`，`git pull` 更新 skill **不会覆盖**；与 `user_rules/` 同属用户持久化目录）

**写入方式（Agent 用 Python 调用，禁止手写 JSON 字符串到 PowerShell）**：

```bash
python -c "
import sys; sys.path.insert(0, '<skill目录>/engine')
from handoff import write_handoff
write_handoff(
    session_id='简短任务描述',                    # 如 '会议材料优化'
    handoff_type='long_task',                    # long_task / batch / interrupted
    context={'what_we_are_doing': '我们在做什么', 'doc_type': '公文类型',
             'input_file': '输入文件', 'working_directory': '工作目录'},
    completed=[{'item': '已完成事项', 'evidence': '验证依据/产出文件'}],
    blocked_on=[{'issue': '卡住的问题', 'severity': 'P2', 'detail': '详情'}],
    next_steps=[{'action': '下一步', 'status': 'pending'}],
    pitfalls=[{'lesson': '踩过的坑，不要再踩', 'reference': '来源/修复编号'}],
    related_files=[{'path': '文件绝对路径', 'role': '角色说明'}],
    agent_hint='写给新 Agent 的一句话引导',
)
"
```

**新会话开始时（强制检查）**：
1. 先执行 `python -m gongwen handoff --list` 查看是否有未完成任务
2. 若有，读取最新一条：`python -m gongwen handoff --latest --summary`（Markdown 摘要）
3. 向用户确认："检测到上次未完成的交接文档《{session_id}》，是否继续该任务？"
4. 用户确认后，按 `context` / `completed` / `blocked_on` / `next_steps` / `pitfalls` 恢复上下文继续

**命令速查**：
```bash
python -m gongwen handoff --list             # 列出所有交接文档
python -m gongwen handoff --latest           # 最新交接文档（JSON）
python -m gongwen handoff --latest --summary # 最新交接文档（Markdown 摘要）
```

**注意事项**：
- 交接文档是**任务级**上下文（做了什么/卡在哪/下一步），与 `user_rules/`（格式知识模板）、TeleAgent 长期记忆（用户偏好）互补，不冲突
- 完成后可在交接文档中标记对应 `next_steps` 为 done，或新建交接文档记录新任务；任务彻底完结后可删除旧交接文档
- **禁止**使用 PowerShell 写交接文档（编码/转义不可靠，同 OOXML 编辑规范）

---

---

## 顶层路由：三点式入口

### 这个 Skill 做四件事

- **路径 A - 格式修复**：用户有文档，只需排版标准化（GB/T 9704），不改文字内容
- **路径 B - 内容优化**：用户有文档，需要润色文字并生成修订对比版（原稿 vs 优化稿，红色标注修改处）
- **路径 C - 生成公文**：用户没有文档，根据背景和要求从零生成新的公文。四步流程：编写 Markdown 草稿 → md2docx 转换 → 引用路径 A optimize 套国标格式 → check 验证交付；也可用 `gongwen draft 草稿.md -o 成品.docx -t 类型` 一条命令完成（含自动格式修复 + 验证）。
- **路径 D - 一键格式修复**（`fix-common` 新增）：用户有文档，只需快速规范化常见格式问题（段落类型修正/编号拆分/首句加粗/加粗范围修复），一步到位，输出不含 AI 声明段的干净文档。与路径 A 的区别：不依赖规则引擎、不追加 AI 声明段，适合对"干净中间稿"做最终格式规范化。
- **路径 E - 样式学习**（`style-learn` 新增）：用户提供一份**标准文档**（如本单位定稿的红头公文/排版规范的样例），要求"学习排版样式""按这个格式生成模板""做成模板以后都用这个格式"。Agent 应调用 `style-learn` 解析文档的字体/字号/字间距/行距/缩进/页边距，生成命名自定义模板（注册到 user_rules），后续所有文档可用 `optimize -t 模板名` 套用该格式。

### 路径判断规则

| 用户行为 | 关键提示词 | → 路径 |
|----------|------------|--------|
| 上传/指定了文档 | "排版"/"格式"/"红头"/"标准化"/"套红头"/"版式" | **A** |
| 上传/指定了文档 | "润色"/"改写"/"对比"/"修改"/"改一下"/"措辞" | **B** |
| 上传/指定了文档 + 明确要改内容 | "优化"/"调一下"（需先追问消歧） | **B** |
| 没有文档 | "写一份"/"生成"/"起草"/"帮我写" + 公文类型 | **C** |
| 上传/指定了文档 + 只要格式规范化 | "规范一下"/"整理格式"/"格式不对"/"一键修复" | **D**（fix-common） |
| 上传标准文档 | "学习排版"/"做成模板"/"按这个格式"/"学这个样式"/"提取格式" | **E**（style-learn） |

**「优化」消歧强制规则**：
用户说"优化一下""帮我改改""调整内容"等模糊表述时，Agent **必须先追问**：
> 您是希望**改文字内容**（润色措辞/调整表述），还是**修排版格式**（字体/行距/页边距）？
- 改文字内容 + 有文档 → 路径 B
- 改文字内容 + 无文档 → 路径 C
- 修排版格式 → 路径 A

**严禁未经追问直接选择默认路径。**

### 路径选择决策树（Agent 加载 Skill 后必须执行）

**前置步骤（不可跳过）**：Agent 必须先向用户介绍四条路径的能力范围，使用以下简洁模板：

> 本工具支持五种处理方式：
> - **格式优化**（路径 A）：不改文字，只修排版——字体/字号/页边距/行距/缩进按国标标准化，输出干净成品
> - **内容优化**（路径 B）：润色文字表达，生成带红色标注+删除线的对比版，每段附修改说明
> - **生成公文**（路径 C）：从零生成新的公文，四步流程：草稿→转换→套格式→验证
> - **一键格式修复**（路径 D）：快速规范化常见格式问题（段落类型/编号拆分/首句加粗/加粗范围），一步到位，输出不含 AI 声明段的干净文档
> - **样式学习**（路径 E）：上传一份标准文档，自动学习其排版样式（字体/字号/字间距/行距/页边距），生成命名模板，后续所有文档可用 `optimize -t 模板名` 套用该格式

介绍完毕后再按以下决策树判断路径：

```
用户消息
  │
  ├─ 包含"优化/润色/改/调整" + 指定了已有文档
  │   └── 识别为路径 B（内容优化）
  │       ├── 必须使用 optimize-content 命令
  │       ├── 必须产出差异对比文档
  │       └── 严禁自写脚本操作 docx
  │
  ├─ 包含"排版/格式/红头/标准化" + 指定了已有文档
  │   └── 识别为路径 A（格式修复）
  │       └── 必须使用 check → optimize → check
  │
  ├─ 包含"规范一下/整理格式/格式不对/一键修复" + 指定了已有文档（只需快速规范化）
  │   └── 识别为路径 D（一键格式修复）
  │       └── 必须使用 fix-common 命令（不含 AI 声明段）
  │
  ├─ 包含"生成/写/起草" + 未指定已有文档
  │   └── 识别为路径 C（生成公文）
  │       └── 必须走 md2docx → [bold-first] → optimize → check（或 `draft 草稿.md -o 成品.docx -t 类型` 一步到位）
  │
  └─ 不确定
      └── 必须追问用户：是改格式还是改内容？不得猜测路径直接执行
```

**关键规则**：
- 一旦判定为路径 B，**严禁**使用 python-docx 自写脚本修改文档
- 如果 optimize-content 因文本匹配失败，必须：
  1. 检查 `original_text` 是否与 `para.text` 完全一致（包括空格、标点）
  2. 参考 warning 中的诊断信息（文本长度、相似度、差异字符）定位问题
  3. 如仍失败，向用户报告并寻求指导，不得切换到自写脚本

---

## 用户交互指引（Agent 必须遵守）

> **终端用户也可直接运行 `python -m gongwen wizard`**：交互式向导以菜单方式完成同样的 A/B/C/D/E 路径选择与逐步确认（详见下文「向导式交互」小节）。Agent 读到本条时，若用户表示「不熟悉命令/不想记参数」，应主动引导其使用向导，而非逐字念命令行参数。

### 第一步：确认路径（必须，严禁跳过）

用通俗语言问用户走哪条路，**不允许跳过**。向导模式与对话模式共用同一套路径：

> 这个工具支持四种处理方式：
> - **A. 格式优化**：不改文字，只修排版（字体/字号/页边距/行距/缩进），按国标标准化
> - **B. 内容优化**：润色文字表达，生成带标记的对比文档——保持原文档排版样式，修改处红色高亮或删除线、每段附修改说明
> - **C. 生成模板**：直接生成一份空白公文模板，按国标设好版式
> - **D. 一键格式修复**（fix-common）：快速规范化常见格式问题（段落类型/编号拆分/首句加粗），输出不含 AI 声明段的干净文档

若用户说「帮我优化一下」，必须追问是改格式还是改内容。

### 第二步：告知输出物

执行前明确说会生成什么文件、包含什么标记。向导模式会在执行前展示将运行的完整命令。

### 第三步：执行后验证

执行完告诉用户：改了几处、标记是否到位、格式是否合规。

**交付前强制两项验收（v2.40 起，缺一不可）：**

1. **渲染逐页目视**：`python -m gongwen render <成品.docx>` 后**逐页看图**。
   重点看：笔画是否发糊粘连（合成加粗）、标题回行是否失衡（末行只剩几个字）、
   分页是否把称呼/署名挤到次页、段落是否被整体吃掉（称呼段丢失）。
   脚本自检、`check` 无 P0、打开 XML 看到属性正确，**都不能代替看渲染图**。
2. **专名回源核对**：正文、文件名、工作日志里的人名/机构名必须同源一致且与源数据一致。
   用 `python -m gongwen audit <成品.docx>` 确认**占位符残留 = 0**；
   只要出现 `{{TERM_xxx}}` 之类占位符，说明专名没核实，禁止交付。

> 教训（2026-12-28）：只看脚本自检就交付，导致「整篇合成加粗发糊」与「同音错名」
> 两个可一眼发现的问题各废一稿；错名同时写进文件名、正文、日志三处，复核时看似自洽，
> 恰恰掩盖了没有回源核实的疏漏。

---

### 向导式交互（`wizard` 命令）

当用户**不熟悉命令行**、希望**逐步确认后再执行**，或 Agent 需要**把交互决策委托给工具**时，使用向导：

```
python -m gongwen wizard                        # 终端交互：菜单选 A/B/C/D/E → 逐项填参 → 预览确认 → 执行
python -m gongwen wizard --answers 答案.json     # Agent 非交互：跳过提问直接执行
python -m gongwen wizard --answers 答案.json --dry-run  # 只打印将执行的命令，不真正执行
```

- **路径菜单**：A 格式优化（`optimize`）｜B 内容优化（`optimize-content`）｜C 生成模板（`template`）｜D 一键格式修复（`fix-common`）｜E 样式学习（`style-learn`）
- **交互流程**：选择路径 → 收集参数（公文类型支持 序号 / id / 中文名，如 `1`、`notice`、`通知`）→ A/B/D 先预览再 y/n 确认 → 执行；C 无修改风险直接执行
- **`--answers` JSON 扁平结构**（Agent 场景，顶层带 `path`）：
  ```json
  {"path": "A", "input": "原文.docx", "doc_type": "notice", "output": "成品.docx", "apply": true}
  ```
  - 字段缺失：非交互模式直接报错并列出缺失项（不静默、不进交互菜单）
  - 不写 `apply` 时 A/B/D **仅预览不执行**（安全默认）；`apply: true` 跳过确认直接执行
  - 非交互执行机制：`subprocess` 调用 `sys.executable -m gongwen <子命令>`，输出流式透传，Agent 可直接解析子命令原始输出
- **`--dry-run`**：只打印将执行的命令；A/B 会同时打印「预览」与「执行」两条命令，便于 Agent 预演与调试
- **`--json` 契约（v2.24）**：md2docx / optimize / draft 的 `--json` 输出统一为**单一 JSON 文档**
  （stdout 不允许混入任何非 JSON 文本，警告一律走 stderr），并新增 `warnings` 字段
  （无降级时为 `null`）：每项含稳定 `code`、人话 `message`、可选 `detail`。
  Agent 调用方**必须检查该字段**——"降级但退出码为 0"的静默失败（如字体嵌入被应急开关关闭、
  未知文种回退通用规则）会在这里留痕，`code` 可用于程序化分支。已知 code：
  `doc_type_fallback` / `page_number_inject_failed` / `layout_config_read_failed` /
  `blank_lines_failed` / `font_embed_disabled` / `font_embed_no_dependency` /
  `font_embed_no_fonts` / `font_embed_failed` / `font_embed_skipped` /
  `draft_optimize_parse_failed`

---

## 执行标准总则（所有路径共享）

### Agent 行为准则

#### 1. 理解用户真实需求

用户通常给出简短或模糊的描述，Agent **必须先理解再行动**，不得机械匹配关键词：

| 用户说 | 实际需求 | Agent 应做 |
|--------|---------|-----------|
| "帮我改一下这份通知" | 不确定要改格式还是改内容 | 追问"是调整排版格式还是润色文字内容？" |
| "这个发文好像不太对" | 可能有格式问题或内容问题 | 先 check 展示问题清单，再问用户是否修复 |
| "按上级文件要求调整" | 用户有政策依据但未提供 | 追问具体文件名或文号，或用 web 搜索相关政策 |
| "弄漂亮一点" | 希望格式规范 | 解释 GB/T 9704 标准是唯一合规格式 |

**原则**：不确定时 **先确认路径**（A/B/C/D/E，向导模式同），再用 **具体示例引导用户选择**，不猜测。

#### 2. 充分利用 skill 知识库

本 skill 内置的知识资源，Agent 应主动利用：

| 知识资源 | 位置 | 用途 |
|----------|------|------|
| GB/T 9704 格式标准 | `rules/official/_common.yaml` | 字体/字号/页边距/行距权威依据 |
| 27 种文种规范 | `rules/official/*.yaml` + SKILL.md 附录 | 每种公文的检查规则和写作规范 |
| **写作要点资产库** | `references/writing-notes.md` | 从带文号定稿反推的写法（印发通知/三种函/质量清单），比教材更贴近实际操作 |
| 7 套公文语言风格 | `prompts/style-prompts.md` | 庄重严谨/平实简洁/宏观概括/请示商洽/法规条文/会议主持词/严谨又活泼 |
| **方案族谱（四层）** | `prompts/style-prompts.md` 语体零 | 论证层→设计层→执行层→约束层；**实施方案是技术方案的子集，不是并列项** |
| 5 套非公文语体 | `prompts/style-prompts.md` | 技术方案/导则手册/新闻稿/总结汇报/实施方案 |
| 常用文档族速查表 | `prompts/style-prompts.md` 附录一 | 20 类常见文档 → 层级 → 语体 → 排版文种，按名称直接查 |
| 文种写作规范（机读） | 各 `rules/official/*.yaml` 的 `writing_notes` | 结构骨架/关键经验/禁忌/结语，`--show-rules` 可直接打印 |
| 公文段落骨架模板 | SKILL.md 路径 C | 10 种公文类型的标准结构 |
| 五角色审稿机制 | SKILL.md | 分层把关、人机协同的审稿流程 |
| 九种段落类型优化清单 | SKILL.md 路径 B | 开头/依据/事项/要求等段落的专项检查 |
| 自定义样式模板 | `~/.gongwen-skill/user_rules/*.yaml` | `style-learn` 从标准文档学习的命名模板，**存储于仓库之外，git pull 更新 skill 不会丢失** |

**强制规则**：
- 生成公文时必须引用 `style-prompts.md` 中的风格定义，不得自创风格
- **先判轨道，再选风格**：15 种法定公文 + 讲话稿/主持词走「公文风格」（衡量用语强度，由行文方向决定）；
  技术方案/导则手册/新闻稿/总结汇报/实施方案走「非公文语体」（衡量文体类型，由文档功能决定）。
  用公文风格写技术方案会失去论证，用非公文语体写通知会失去指令——选错轨道比选错风格后果更重。
- **写"方案"类文档前必须先读「语体零：方案族谱」**：方案不是一种文体而是一族，
  按 论证层→设计层→执行层→约束层 定位，再用附录一速查表确认语体。
  三条硬约束：① 名字带"方案"≠执行层（建设/技术方案属设计层）；
  ② **实施方案是技术方案的子集**，须继承其架构与指标口径，且不得重复论证技术选型；
  ③ 用户只说"写个实施方案"但技术方案未定时，应先提示补父本，否则只能写出空转的排期。
- 未显式指定风格时按文种自动落位（见 `gongwen/cli/style_helpers.py` 的 `_DOC_TYPE_STYLE`），
  不再一律回退"庄重严谨"；`法规条文` 是 `regulation` 的唯一默认，避免二义
- 格式标准以 `_common.yaml` 中的 GB/T 9704 参数为准
- 中文公文**不使用直角引号「」『』**，一律用弯引号“ ”‘ ’；`check` 报 CHK-HEUR-002，`optimize --apply` 可自动转换
- **生成前先看写作规范**：`optimize-content ... --show-rules` 会打印该文种的结构骨架、关键经验、禁忌与结语；
  函尤其要先判子类型（复函/督办函/工作提示函），选错子类型即为文种失当
- 审稿意见使用五角色机制中的角色定义和规范表述

#### 3. 网络政策信息获取

公文写作常需要引用最新的政策法规、标准文件。Agent 应利用 web 工具获取权威信息：

| 场景 | 应执行的操作 |
|------|------------|
| 用户提到某政策文件但未提供文号 | 用 `web_search` 搜索"文件名称 + 文号/发布机关" |
| 引用 GB/T 国家标准 | 确认标准最新版本号（如 GB/T 9704-2012 是否还有更新） |
| 涉及特定行业术语/规范 | 搜索行业主管部门官网的最新规范 |
| 引用领导人讲话/会议精神 | 标注信息来源，使用 `web_fetch` 确认真实原文 |

**获取规则**：
- 网络获取的信息必须标注来源（URL + 发布时间）
- 优先使用 `.gov.cn` 或官方媒体来源
- 无法确认的信息用 `[待确认]` 标注，不凭空编造
- 引用政策文件时应注明文号和发布日期

#### 4. kdocs 云文档协同（可选增强，结合 kdocs-skill）

当环境中同时安装了 **kdocs-skill**（金山文档 CLI Skill，提供 `kdocs-cli`）时，gongwen-skill 可与云文档联动，弥补本地处理的短板：

| 场景 | kdocs 命令/服务 | 与 gongwen 的衔接 |
|------|----------------|------------------|
| **扫描件 PDF 读取** | `kdocs-cli pdf inspect` / `pdf convert` | 用户提供扫描件 PDF 时，先用 kdocs 提取文字 → 保存为 .docx/.md → gongwen 正常处理 |
| **云端文档读取** | `kdocs-cli drive search-files` / `read_file` | 用户给金山云文档链接时，先下载/导出为本地 .docx → gongwen parse/check/optimize |
| **产物云保存** | `kdocs-cli drive create_file_with_content` / `upload_file` | gongwen 生成的公文成品上传到金山云文档，获取分享链接给用户 |
| **公文转 PDF** | `kdocs-cli pdf convert` | 成品 .docx 转 PDF 用于分发归档 |
| **网页剪藏素材** | `kdocs-cli` workflows/web-scrape | 抓取网页内容作为公文引用的素材来源 |

**协同规则**：
- kdocs-skill 是**可选增强**，未安装时不影响 gongwen 任何本地功能
- 使用 kdocs 前先确认 `kdocs-cli` 可用（`kdocs-cli --help`），不可用则回退为纯本地流程
- kdocs 的 Token 认证遵循 kdocs-skill 自身规范（`kdocs-cli auth`），gongwen 不涉及
- 云端读取的文档必须先落盘为本地 .docx 再进入 gongwen 管线，**不直接跨进程传对象**
- 云端保存成功后必须向用户展示可访问链接

### 强制规则（MUST FOLLOW — 违反即为不合格执行）

以下规则具有最高优先级，Agent 在任何情况下**不得违反**：

#### 规则 1：路径 B 必须使用 optimize-content 命令
- 内容优化任务**必须**使用 `python -m gongwen optimize-content` 命令
- **严禁**自写 Python 脚本直接操作 docx 文件替换段落文本
- **严禁**使用 python-docx 库的 `add_run`/`clear` 方法手动修改段落
- 如果 `optimize-content` 报错或匹配失败，必须排查原因并重试，不得静默切换到自写脚本

#### 规则 2：路径 B 必须产出差异对比文档
- 每次 `optimize-content` 执行必须生成差异对比文档（红色标注+删除线+修改说明）
- 差异对比文档是路径 B 的**唯一交付物**，不得只交付干净版
- 干净版需用户确认差异对比版后，通过路径 A 生成

#### 规则 3：每次任务必须加载 Skill
- 即便是延续上一轮任务，也必须重新调用 Skill 工具加载最新版本
- 加载后必须执行版本自检，确认当前版本号并告知用户

#### 规则 4：处理流程必须可追溯
- 每次执行 skill 命令后，必须在回复中记录：调用了哪个命令、参数是什么、输出文件路径
- 不得省略 skill 命令调用记录，不得只报告最终结果

#### 规则 5：Agent 协作模式（V1/V4）
- **Agent 环境中优先用 `--output-tasks` / `--input-tasks` 协作，不依赖 `GONGWEN_LLM_API`**：
  1. `python -m gongwen optimize-content 文档.docx --changes changes.json --output-tasks tasks.json --apply --mode tracked -t news`
     → Skill 输出待核验实体 + 风格增强请求到 tasks.json，同时生成基础版文档（内容修订+结构/焦点检查批注）
  2. Agent 用自身 LLM+搜索能力处理 tasks.json（核验人事信息、生成风格建议），输出 tasks_result.json
  3. `python -m gongwen optimize-content 文档.docx --changes changes.json --input-tasks tasks_result.json --apply --mode tracked -t news`
     → Skill 读入回填结果（事实核验修正 status=error+auto_fix / 风格建议），合并到 changes 后执行
- `--output-tasks` 与 `--input-tasks` 互斥，不能同时指定
- `GONGWEN_LLM_API` 保留为**降级通道**：CLI 独立使用且配置了 API 时，Skill 内部自行调用（自动优化/风格增强/LLM 实体提取）；未配置则跳过这些环节，不影响确定性工作

#### 规则 5b：失败必须上报
- skill 命令执行失败时，必须向用户报告：
  1. 失败的命令和参数
  2. 错误信息
  3. 排查过程
  4. 是否有备选方案
- 不得静默失败并切换到替代方案

#### 规则 6：交付前必须执行质量评审
- 每次交付前**必须**执行六维度质量评分（文种适配20分/事实密度20分/逻辑结构15分/语气克制15分/语言规范15分/格式合规15分）
- 评分结果必须在回复中展示（如"六维度评分：85/100"）
- **必须**执行 Humanizer 二次审稿（降AI味检查），逐项自查意义膨胀、假深刻动词链、模糊主体、规则三连、同义词轮换、元话语、万能结论、二元包装句、旁白式表达、段落间多余空行等10项
- 评分 < 80 分的段落必须重写后再交付

#### 规则 7：多轮优化必须走 Path A 生成中间稿
- 若用户对路径 B 产出的差异对比文档不满意，需要再次优化：
  1. **必须先走路径 A** 对当前成品执行 `optimize --apply`，生成无标记的干净中间稿
  2. 再以干净中间稿为输入，进入下一轮路径 B 优化
- 这样每轮的 `optimize-content` 输入都是干净的，**不会叠加旧 annotation 段**
- **严禁**连续多次执行 `optimize-content` 而不穿插 `optimize`

#### 规则 8：批量更改（一次性收集，减少轮次）
- 在生成 changes.json 之前，Agent **必须**一次性收集用户全部修改意图
- 不要在用户每提一条修改意见后就执行一次 `optimize-content`
- 收集完所有修改后，在 `changes.json` 中一次性包含所有变更
- 批量更改 = 1 次 parse + 1 次 diff + 1 次 generate，**严禁 N 条修改跑 N 次**

#### 规则 9：人事信息准确性铁律（最高优先级，所有路径强制）

> **严禁编造、猜测、假设任何真实世界的人事信息。违反本条即为严重不合格输出。**

##### 9.1 绝对禁止编造的信息类别

| 类别 | 说明 | 典型示例 |
|------|------|----------|
| **领导人姓名** | 党和国家领导人、地方党政主要负责人姓名 | 不得编造"XX省委书记XXX指出" |
| **机构名称** | 党政机关、企事业单位全称及规范化简称 | 不得编造"XX省XX厅XX处"等不存在的机构 |
| **职务名称** | 领导职务、行政职级 | 不得编造"XX局党组书记、局长XXX" |
| **人物姓名** | 公文中出现的自然人姓名（发文机关负责人、联系人、参会人员等） | 不得编造"联系人：张三" |
| **文号** | 公文发文字号 | 不得编造"XX发〔2026〕XX号" |
| **具体数据** | 金额、百分比、人数等未经用户确认的数据 | 不得编造"共计500万元" |

##### 9.2 处理规则

| 场景 | 正确做法 | 错误做法 |
|------|----------|----------|
| 用户未提供领导姓名 | 用 `[XXX领导姓名]` 占位，提示用户填写 | 凭记忆填写"李某某" |
| 用户未提供机构全称 | 用 `[XXX单位全称]` 占位 | 猜测"XX省发展和改革委员会" |
| 用户未提供联系人信息 | 用 `[联系人姓名]` + `[联系电话]` 占位 | 填写"张三，13800138000" |
| 用户提供了部分信息 | 仅使用用户明确提供的部分，其余占位 | 根据部分信息"推理"出其余信息 |
| 需要引用政策文件 | 仅引用用户提供或搜索确认的文号 | 编造"根据国发〔2026〕XX号文件" |
| 用户说"按常规写" | 追问具体人事信息，不得按"常规"假设 | 假设"常规"的机构名称和领导姓名 |

##### 9.3 唯一例外（合法来源）

以下情况才可以使用真实人事信息：

| 来源 | 条件 | 要求 |
|------|------|------|
| **用户明确提供** | 用户原话中包含该信息 | 直接使用，无需额外标注 |
| **ai_search 搜索确认** | 官方公开信息（.gov.cn 或权威媒体） | 标注来源 URL 和发布时间 |
| **参考文件直接提取** | 用户提供的参考文件中明确记载 | 标注来源段落 |

> **判定标准**：凡是需要"推理""猜测""按常识""按惯例"得出的人事信息，一律禁止直接填写，必须用 `[XXX]` 占位。

##### 9.4 违规自检（所有路径交付前必须执行）

Agent 在交付任何路径产物前，必须扫描全文并自检：

| # | 检查项 | 不合格处理 |
|---|--------|------------|
| 1 | 文档中是否包含用户未提供的领导姓名？ | 替换为 `[XXX领导姓名]` |
| 2 | 文档中是否包含用户未提供的机构全称/简称？ | 替换为 `[XXX单位全称]` |
| 3 | 文档中是否包含用户未提供的人物姓名（联系人、参会人员等）？ | 替换为 `[姓名]` |
| 4 | 文档中是否包含用户未提供或未经搜索确认的文号？ | 替换为 `[XXXX]XX号` |
| 5 | 文档中是否包含用户未提供且未经搜索确认的数据（金额、百分比等）？ | 替换为 `[XXX]` |

> **发现违规时**：必须在交付前修正，并在回复中明确告知用户"发现 N 处编造/未确认的人事信息，已替换为占位符，请您确认补充"。

### 路径产物特征与隔离铁律（最高优先级）

三条路径的产出物有本质区别，**严禁混淆或叠加**。Agent 在任何情况下不得在一个路径的产物中混入另一个路径的特征。

| 路径 | 产物 | diff 标记 | 修改说明 | 颜色标记 | 产出文件命名 |
|------|------|-----------|----------|----------|--------------|
| **A**（格式修复） | 干净成品 | 无 | 无 | 无 | `{原文档名}_{YYYY-MM-DD}_v{版本号}.docx`（原文档目录） |
| **B**（内容优化） | 行内修订文档 | 有（红删+红增） | 每段附楷体说明 | 有（#FF0000 红色） | `{原文档名}+{风格}+日期+版本号.docx` |
| **C**（生成公文） | 新公文文档 | 无 | 无 | 无 | `{公文类型}-成品_{YYYY-MM-DD}_v{版本号}.docx` |

**路径 B 的绝对禁令**：
- ❌ 严禁在 `optimize-content` 之后调用 `optimize`——`optimize` 会覆盖 annotation 段的字体/字号/颜色，破坏修订标记
- ❌ 严禁在路径 B 产物中生成无标记「成品版」替代修订版作为交付物
- ✅ 路径 B 的唯一交付物是行内修订文档（红色标注 + 删除线 + 楷体修改说明）
- ✅ 用户确认修订版无误后，可走路径 A 对修订版做格式修复得到无标记成品（此为独立操作，非路径 B 的一部分）

**路径 A 的产物标准**：
- 输出干净文档，无任何 diff 标记、无修改说明、无颜色标记、无 AI 声明
- 仅含格式修复后的正文内容

### 所有路径通用格式基准（GB/T 9704 + 实务规范）

| 元素 | 字体 | 字号 | 对齐/缩进 | 说明 |
|------|------|:----:|-----------|------|
| **公文标题** | 方正小标宋简体 | 22pt（二号） | 居中 | ⚠️ 非宋体，非黑体 |
| **一级标题**（一、二、三） | 黑体 | 16pt（三号） | 首行缩进2字符，两端对齐 | 国标黑体；顶格仅用于主送机关 |
| **二级标题**（（一）（二）） | 楷体_GB2312 / 华文楷体 | 16pt（三号） | 首行缩进2字符 | 议题材料中常用华文楷体；**若写成"（一）小标题。正文……"的起领句，句号后正文必须回仿宋** |
| **三级标题**（1. 2.） | 仿宋_GB2312 **加粗** | 16pt（三号） | 首行缩进2字符 | |
| **四级标题**（（1）（2）） | 仿宋_GB2312 | 16pt（三号） | 首行缩进2字符 | |
| **正文** | 仿宋_GB2312 | 16pt（三号） | 首行缩进2字符，两端对齐 | 主送/称谓也用此字体 |
| **一是/二是/三是等内容** | 楷体_GB2312 **加粗** | 16pt（三号） | 首行缩进2字符 | 汇报材料/议题材料高频写法，预留给核心结论 |
| **汇报单位/落款** | 华文楷体 | 16pt（三号） | 居中 | 位于标题与正文之间 / 正文末尾 |
| **日期** | 仿宋_GB2312 | 16pt（三号） | 右对齐，右空四字 | |
| **会议材料题头** | 楷体_GB2312 **加粗** | 16pt（三号） | 左对齐 | `[单位]党组20XX年第X次会议材料议题之X` |
| **西文/数字** | Times New Roman | 与所在位置中文字号一致 | — | 仅用于阿拉伯数字和英文字母，不影响中文字体。字号与所在位置的中文字体一致（正文字号为16pt即三号） |
| **页边距** | — | — | 上2.8cm / 下2.8cm / 左2.7cm / 右2.7cm | A4纸，版心156×225mm |
| **页眉距 / 页脚距** | — | — | 页眉1.5cm / 页脚2.3cm | 对应检查 CHK-C064/C065 与修复 FIX-C064/C065；Word 默认页脚距 2.5cm，手工排版最易漏 |
| **页码** | — | — | 形如 `- 1 -`，居中或居右均可 | 不得写作"第1页"；页码属版式项，检查不强制对齐方式 |
| **行距** | — | — | 33磅固定值 | 每面22行，每行28字 |

### 段首短句加粗 vs 独立小标题（高频易混淆，必读）

汇报材料、调研报告、工作小结中，两种格式很容易混淆，但用途和格式完全不同：

| 对比项 | ① 独立小标题 | ② 段首短句加粗（领句） |
|--------|-------------|---------------------|
| **位置** | 独立成行，上下有空行 | 嵌在段落开头，不换行 |
| **末尾标点** | 不写句号 | 使用句号（不是逗号） |
| **格式** | 黑体 / 楷体，加粗或不加粗均可 | 仿宋_GB2312 **加粗**，后面接正文 |
| **作用** | 划分章节结构 | 把本段核心结论前置，方便快速抓取重点 |
| **适用范围** | 所有文种 | 汇报稿、调研报告、讲话稿、简报大量使用；极正式上行请示/通知正文较少使用 |

**示例对比**：

```
❌ 错误写法（小标题和领句混用）：
（一）加快平台迭代完善
加快平台迭代完善。紧扣运动会赛时运行需求，持续优化平台功能模块。

✅ 正确写法（二选一，全篇统一）：

写法A — 独立小标题（章节式）：
（一）加快平台迭代完善
　　紧扣运动会赛时运行需求，持续优化平台功能模块，完成系统压力测试、安全测评与实操演练。

写法B — 段首加粗领句（汇报式）：
加快平台迭代完善。紧扣运动会赛时运行需求，持续优化平台功能模块，完成系统压力测试、安全测评与实操演练。
```

**实操规范**：
- 领句尽量控制在 **15 字以内**，简洁动宾短语
- 末尾统一使用**句号**，不要逗号
- 全篇格式统一：**要么全部用小标题，要么全部用领句，不可一段加粗一段不加**
- **禁止大面积整段加粗**，只加粗开头主旨短句
- GB/T 9704 国标没有强制规定这种加粗格式，属于**机关通行排版惯例**
- **字重前提（v2.40）**：仿宋_GB2312 / 黑体 / SimSun 在部分机器上只有 Regular 字重，
  Word 只能合成加粗（笔画机械加宽），18pt 整段加粗会粘连发糊、黑体标题叠 bold 更糊。
  先 `python -m gongwen font check` 看「字重」列，仅常规字重时更要收紧加粗范围；
  讲话稿正文规则为 `body.bold: false`，不得改回整篇加粗

### 专名回源核验（全部路径强制，v2.40）

写入**文件名、正文、署名、工作日志**的人名/机构名/职务，一律执行：
1. 从源文件直读，**不走终端文本回显**：表格用 openpyxl 读单元格、文档用 python-docx 读 run，
   打印 Unicode 码点（`engine.placeholder_guard.codepoints()`）而非明文，绕开隐私掩码通道
2. 与**第二来源**（历史稿署名、原始名单）逐码点比对，相等才写入；没有第二来源就向用户确认
3. 文件名与正文必须同源生成，禁止分别手打——分别手打是错名三处一致却仍没人发现的原因
4. 成品跑 `audit` 确认无占位符残留（`draft` 已默认扫描并在 JSON 里给出 `placeholder_residue`）

### 文件命名规范（全部路径通用）

输出文件名必须包含风格/类型标识、日期和版本号，让用户一眼区分产物类型和版本：

| 路径 | 命名格式 | 示例 |
|------|----------|------|
| A（格式修复） | `{原文档名}_{YYYY-MM-DD}_v{版本号}.docx`（落在原文档目录） | `关于XX的通知_2026-07-25_v1.docx` |
| B（内容优化） | `{原文档名}_{内容风格}_{YYYY-MM-DD}_v{版本号}.docx`（落在原文档目录） | `关于XX的通知_庄重严谨_2026-07-25_v1.docx` |
| C（生成公文） | `{公文类型}-模板_{YYYY-MM-DD}_v{版本号}.docx` | `通知-模板_2026-07-25_v1.docx` |

规则说明：
- 原文档名不含扩展名
- 日期格式：YYYY-MM-DD（执行当天）
- 版本号从 v1 起始，同一文档同一天多次生成则递增（v2 / v3）
- 内容风格：优先取 `--style` 显式值；未指定则看 修订内容 的 `style` 字段（多段取众数）；
  两者都没有时**按文种自动落位**（`_DOC_TYPE_STYLE`），而不是一律"庄重严谨"——
  技术方案落"技术方案"、新闻稿落"新闻稿"、纪要落"平实简洁"。
  文件名里省略该段是有意的，不要补造一个假风格名。
- 不允许使用无信息量命名（如 `成品.docx`、`v5.docx`）

---

## 质量评审与持续优化框架（所有路径通用）

> 📖 完整框架（P0-P4 质量门禁、评审维度、自检清单）：执行产出验证前读取
> `references/quality-framework.md`。核心原则：每个路径的产出必须经 check 验证
> （P0 = 0 才可交付），验证失败必须修复后复验。

## 路径 A：格式修复

**不改内容，只修排版。** 输出无标记的成品文档。

> ⚠️ **执行前检查清单（必须逐项确认，缺一不可）：**
> - □ 用户有现成 .docx 文档
> - □ 用户仅需修排版格式，不改文字内容
> - □ 已确认文档类型（-t 参数）
> - □ 已告知用户：路径 A 产出无标记成品，**不保留修改痕迹**

### 完整流程

```bash
# 三步走
python -m gongwen check 文件.docx -t <类型>         # 第1步：检查问题（只读）
python -m gongwen optimize 文件.docx -o 成品.docx -t <类型> -y  # 第2步：修复（-y 跳过确认）
python -m gongwen check 成品.docx -t <类型> --json    # 第3步：验证
```

### 检查结果分级

| 级别 | 含义 | 处理 |
|------|------|------|
| P0 | 必须修复（字体/字号/页边距不符国标） | `optimize` 自动修 |
| P1 | 建议修复（缩进/对齐问题） | `optimize` 自动修 |
| P2 | 可选修复（多余空行等） | `optimize` 自动修 |

### 可选增强

```bash
# 注入版头版记页码
python -m gongwen optimize 文件.docx -o 成品.docx --layout 版式.json

# 一次套用设置页里的版头/版记（单位信息配过一次就不再询问）
python -m gongwen layout 文件.docx -o 成品.docx

# 单独补版式要素
python -m gongwen header 文件.docx --org-name 单位全称 --doc-number "发文编号"
python -m gongwen footer 文件.docx --cc 抄送单位 --printer 印发单位 --print-date 印发日期
python -m gongwen pagenum 文件.docx --alignment center
```

---

## 路径 D：一键格式修复（fix-common）

**快速规范化常见格式问题，一步到位。** 使用 `fix-common` 命令，输出**不含 AI 声明段**的干净文档。

> ⚠️ **执行前检查清单（必须逐项确认，缺一不可）：**
> - □ 用户有现成 .docx 文档
> - □ 用户只需快速规范常见格式问题（段落类型/编号拆分/首句加粗/加粗范围）
> - □ 已告知用户：路径 D 产出不含 AI 声明段的干净文档
> - □ 若文档含修订标记（tracked changes）或复杂不可保证结构，路径 D 会拒绝并提示先人工接受/拒绝修订；不会自动接受修订或删除旧批注

### 命令

```bash
python -m gongwen fix-common 文件.docx -o 成品.docx
```

7 步修复流程（内部自动执行）：
1. **解析文档**
2. **清理路径B标记**（修改说明段落/删除线标记）
3. **段落类型检测与格式修正**：称呼段左对齐无缩进、导语/过渡段不加粗、会议日期段居中 18pt、署名段居中 18pt（P4/P5/P8）
4. **编号段落自动拆分**：同一段内"一是…二是…三是…"拆分为独立段落（P6）
5. **首句加粗（段落类型感知）**：仅编号正文/普通正文加粗，称呼/导语/过渡/署名/会议日期不加粗（P2）
6. **加粗范围修复**（fix_bold_range）
7. **生成文档**（no_ai_declaration=True，不含 AI 声明段）

### 与路径 A 的区别

| 维度 | 路径 A（optimize） | 路径 D（fix-common） |
|------|-------------------|---------------------|
| 修复引擎 | 规则引擎（check_rules/fix_rules） | modifier 独立修复逻辑 |
| AI 声明段 | 默认追加 | 不追加 |
| 适用场景 | 完整格式合规（含页边距/字体检查） | 快速规范化常见问题 |

### OOXML 编辑规范（P7，所有路径强制）

- **严禁使用 PowerShell 操作 docx 的 XML**（`System.IO.Compression` / `[xml]` 解析等不可靠，P7 已证实）
- 所有 .docx 的解析/修改/生成**必须走 Python 代码路径**（`engine/core/document/*` 或 `python -m gongwen` 子命令）
- 需编辑 OOXML 层时使用 Python `python-docx` + `lxml`（项目内 `engine/core/document/generator.py` 的 `_accept_all_revisions` 即为参考实现）
- 违反此规范的操作视为不合格执行

### AI 声明段控制

默认所有生成文档末尾会追加 AI 声明段（"（内容由GongWen-skill-AI生成，仅供参考）"，楷体 9pt 居中，pStyle=Annotation 避免 check 误判）。以下参数可控制：

| 命令 | 参数 | 效果 |
|------|------|------|
| `md2docx` | `--no-ai-declaration` | 生成的文档不追加 AI 声明段 |
| `optimize` | `--remove-ai-declaration` | 修复输出的文档不追加 AI 声明段 |
| `fix-common` | （内置） | 固定不追加 AI 声明段 |

### 防编造机检与文风量化（v2.33.0，O1/O2）

> 依据《gongwen-skill 优化升级收益与风险决策分析》（2026-12-02）落地的两个优化点。
> **三防线铁律**：默认关闭、显式开启；评测回归兜底（`evals/`）；**只提示不阻断**——
> 检出项全部为人工确认建议，永不改变退出码、永不静默改写内容。

#### O1 防编造机检（`--no-fabrication`，词表级 MVP）

挂载在**生成类命令**（`draft` / `md2docx` / `generate`）与 `optimize-content`：

| 命令 | 行为 |
|------|------|
| `draft` / `md2docx` | 对成品段落做词表级检查；人读摘要打印 + `--json` 输出 `fabrication_check` 字段 |
| `optimize-content` | 检出项转为批注（P1 编造风险 → 事实核验员；P2 表达风险 → 用语审校员），随 tracked 一次注入 |

检出规则与置信度分级（低置信不判编造，只提示人工确认）：

| 规则 | 级别 | 置信度 | 说明 |
|------|------|--------|------|
| FAB-DOC-001 | P1 | 高 | 疑似发文字号（如"X政发〔2024〕12号"）——发文字号不得凭记忆填写 |
| FAB-DATA-001 | P1 | 中 | 无出处精确数据（亿元/万元/%/万人等，缺"据统计/截至"类出处） |
| FAB-PERSON-001 | P1 | 中 | 疑似人物+职务+讲话行为（如"XX局长指出"）——人事信息须来源明确 |
| FAB-STYLE-001 | P2 | 低 | AI 腔表达（赋能/抓手/闭环等，与 O2 共用词表） |
| FAB-META-001 | P2 | 低 | 元话语/旁白式表达（值得注意的是/可以说等） |
| FAB-OUT-001 | P2 | 中 | 过度承诺/夸张表述（万无一失/百分之百等） |

误报压制：引号内引用原文放行；`[XXX]` 占位符放行；"县水务局长指出"类
职务组合放行；行业规范词（闭环管理/闭环整改）白名单放行；用户可用
`engine.fabrication_check.load_allowlist` 加载自定义放行清单。

```bash
python -m gongwen draft 草稿.md -o 成品.docx --no-fabrication
python -m gongwen md2docx 草稿.md -o 公文.docx --no-fabrication --json   # fabrication_check 字段
```

> **局限**：词表级退化模式（无素材事实池），检出项均需人工确认；
> 事实池比对与评测集扩容属后续版本。

#### O2 文风量化（`style-fingerprint`，只读）

```bash
python -m gongwen style-fingerprint 公文.docx                # 人读报告
python -m gongwen style-fingerprint 草稿.md -t speech --json # 指定文种基线 + 结构化输出
python -m gongwen style-fingerprint 公文.docx --baseline 基线.yaml --allowlist 白名单.txt
```

四维指标 + 综合评分（分文种语料基线，未知文种回退通用基线）：

| 指标 | 说明 | 基线（notice 示例） |
|------|------|---------------------|
| AI 腔词密度 | 每千字命中数（词表与 O1 唯一同源） | ≤ 2.0 |
| 空洞修饰密度 | 切实/扎实/持续等（基线相对，只提示） | ≤ 40/千字 |
| 元话语 | 值得注意的是/可以说等旁白式表达 | 0 |
| 句型 | 平均句长区间 / 超长句占比 / 排比三连 | 18~45 字 / ≤15% / 0 组 |

评分 ≥90 优、75~89 良、60~74 中、<60 偏 AI 味。**分工口径**：风格提示词
（prompts/style-prompts.md）管"怎么写"，本命令管"写得对不对 AI"；
评分只作 P1 级建议，不得据评分阻断交付。

评测集与验收口径（检出率 ≥95%、误报率 ≤5%）见 `evals/README.md`；
运行 `python evals/run_evals.py` 回归。

### 字体嵌入控制（v2.23）

| 命令 | 参数 | 效果 |
|------|------|------|
| `md2docx` / `optimize` / `draft` / `template` | `--embed-fonts` | 把实际使用的字体子集嵌入 docx（减少缺字体替换，不保证跨应用分页一致） |
| 全局 | 不传该参数（默认） | 只写字体名，依赖对方系统已装（体积最小） |

**何时建议开启**：文档要发给外单位/跨机器/上会展示，且对方大概率没装 `仿宋_GB2312`/`楷体_GB2312`/`方正小标宋简体`。表现为"我这看正常、他那字体变了/版式散了"。

**前置**：`pip install "gongwen-skill[embed]"`（fonttools）。未装则打印提示并跳过嵌入，不阻断出文档。字体源按优先级：`GONGWEN_FONTS_DIR` 环境变量 → `font import` 导入的缓存目录 → **本机系统字体目录**（可用 `GONGWEN_EMBED_NO_SYSTEM_FONTS=1` 排除）。字体随本项目 Release 附件提供，`font install` 在本地缺失时自动下载（latest → 固定 tag → DoH 兜底三级，落盘前逐字节 SHA256 供应链校验）；定位为个人学习使用，字体版权与再分发授权由使用方自行确认。嵌入前按 `OS/2.fsType` 检查许可：Restricted License、许可不明和仅位图嵌入跳过；No subsetting 字体保留完整字体；Preview & Print 因当前不生成只读保护文档而跳过。嵌入不保证不同 Office 排版引擎分页一致，只读外发与归档优先 PDF/OFD。

---

## 附录：全部命令速查（33 个，按用途分组）

> Agent 遇到用户需求时，先在此表定位对应命令；命令用法不明确时运行 `python -m gongwen <命令> --help` 查看完整参数。

### 🧭 向导式交互

| 命令 | 用途 | 最小用法 |
|------|------|---------|
| `wizard` | 交互式路径引导（A/B/C/D/E）+ 一键执行；Agent 用 `--answers` 非交互 / `--dry-run` 只打印命令 | `python -m gongwen wizard` |

### 🏗️ 生成与模板

| 命令 | 用途 | 最小用法 |
|------|------|---------|
| `list-types` | 列出 27 种支持的文种（24 种公文+桌签 + 技术方案/实施方案/导则） | `python -m gongwen list-types` |
| `template` | 按类型生成 GB/T 9704 空白模板 | `python -m gongwen template notice -o 通知.docx` |
| `generate` | 从 DocumentModel JSON 生成 .docx | `python -m gongwen generate 模型.json -o 公文.docx` |
| `md2docx` | Markdown 草稿 → 格式化公文（初稿） | `python -m gongwen md2docx 草稿.md -o 公文.docx -t notice` |
| `draft` | Markdown 草稿 → 国标成品 + 验证（路径 C 四步合一） | `python -m gongwen draft 草稿.md -o 成品.docx -t notice` |
| `style-learn` | 从标准文档学习排版样式生成模板 | `python -m gongwen style-learn 标准.docx -n 模板名` |
| `style-list` | 列出已学习的自定义样式模板 | `python -m gongwen style-list` |

### 🔍 解析与检查

| 命令 | 用途 | 最小用法 |
|------|------|---------|
| `parse` | .docx → 结构化 DocumentModel JSON（含文本框/修订摘要） | `python -m gongwen parse 公文.docx` |
| `check` | 按国标检查格式（只读，分级 P0/P1/P2） | `python -m gongwen check 公文.docx -t notice` |
| `audit` | 审计文档：检查删除线/加粗/AI 声明等痕迹 | `python -m gongwen audit 公文.docx` |
| `style-fingerprint` | 文风量化指纹（O2）：AI腔词密度/空洞修饰/元话语/句型四维指标+评分，只提示不阻断（只读） | `python -m gongwen style-fingerprint 公文.docx -t notice` |

### 🔧 修复与优化

| 命令 | 用途 | 最小用法 |
|------|------|---------|
| `optimize` | 检查+修复+生成（默认预览，--apply 执行；`--verify` 单命令闭环自动复查输出、P0 存在时退出码非 0；`--json` 结构化输出） | `python -m gongwen optimize 公文.docx -o 成品.docx --apply --verify` |
| `fix-common` | 一键修复常见格式问题（路径 D） | `python -m gongwen fix-common 公文.docx -o 成品.docx` |
| `optimize-content` | 内容优化：修订+批注对比版（路径 B；`--precheck` 预检 changes 与原文一致性、`--preset quick/full/review` 参数收敛） | `python -m gongwen optimize-content 原文.docx --changes 修订.json --apply --preset full` |
| `full-review` | 完整审校：格式修复→内容优化→批注，一条命令 | `python -m gongwen full-review 公文.docx -o 成品.docx` |
| `bold-first` | 正文段落首句加粗（公文规范） | `python -m gongwen bold-first 公文.docx -o 成品.docx` |

### 📄 版式注入

| 命令 | 用途 | 最小用法 |
|------|------|---------|
| `layout` | **一次注入版头+版记（可选页码），默认套用设置页配置** | `python -m gongwen layout 公文.docx` |
| `header` | 单独注入版头：机关标志+发文字号+签发人+红色反线 | `python -m gongwen header 公文.docx --org-name "XX单位"` |
| `footer` | 单独注入版记：抄送+印发机关+印发日期+分隔线 | `python -m gongwen footer 公文.docx --cc "各单位"` |
| `pagenum` | 注入 Word PAGE 域动态页码 | `python -m gongwen pagenum 公文.docx --alignment right` |

**`layout` 是首选**：它从 `~/.gongwen-skill/dsh-config.json` 的 `layout` 段读版头/版记，
单位信息配过一次后不必再传参数、也不必询问用户。

```bash
# 套用设置页配置（推荐；配置为空时只警告，不报错）
python -m gongwen layout 公文.docx -o 成品.docx

# 一次性覆盖设置值；--no-header/--no-footer 临时跳过；--page-number 同时补页码
python -m gongwen layout 公文.docx -o 成品.docx --org-name "YY单位" --no-footer
python -m gongwen layout 公文.docx -o 成品.docx --page-number --page-align center --json

# 完全不用设置文件（纯命令行）
python -m gongwen layout 公文.docx --no-settings --org-name "XX单位" --cc "各处室"
```

注入结果会打印 `已注入：版头、版记 → 路径`；失败项进 stderr 且退出码仍为 0（版式不阻断出文）。

### 🧰 特殊工具

| 命令 | 用途 | 最小用法 |
|------|------|---------|
| `table-signs` | 从名单批量生成会议桌签 | `python -m gongwen table-signs 名单.txt -o 桌签.docx` |
| `render` | .docx 渲染为图片（jpeg/png，需 LibreOffice/Word；PDF 转图可用 `pip install "gongwen-skill[render]"` 的 PyMuPDF） | `python -m gongwen render 公文.docx --format png` |
| `policy-search` | 政策关键词搜索（返回结构化结果，供起草引用） | `python -m gongwen policy-search 乡村振兴 --max 5` |
| `review` | 生成公文审稿流转单（五/三角色） | `python -m gongwen review report -o 审稿单.docx` |
| `handoff` | 跨会话交接（长任务收尾必写） | `python -m gongwen handoff --write` |
| `check-update` | 版本自检（PyPI pip 包权威 + GitHub 备用，自动检测安装形态；GitHub 不可达时 DNS 诊断） | `python -m gongwen check-update` |
| `font` | 公文标准字体管理（下载/安装/检查/列出/导入；本地缺失时自动从 Release 下载，latest → 固定 tag → DoH 兜底三级；SHA256 供应链校验；已装的自动跳过并自检修复陈旧注册表；定位为个人学习使用） | `python -m gongwen font install` |
| `font import` | 从本地目录/字体文件导入字体（**内网无外网时的正路**，导入后 install 与 `--embed-fonts` 都能取到） | `python -m gongwen font import --from D:\字体` |

> **字体嵌入（`--embed-fonts`，v2.23）**：`md2docx` / `optimize` / `draft` / `template` 均支持，把文档实际用到的字符子集化后按 ECMA-376 ODTTF 嵌进 docx，减少收文方缺字体导致的替换。需 `pip install "gongwen-skill[embed]"`，未装则提示并跳过。默认关闭，发给外单位且仍需编辑 DOCX 时开启；只读外发与归档优先 PDF/OFD。嵌入前必须通过 `OS/2.fsType` 许可检查。

### 🩺 诊断与修复

| 命令 | 用途 | 最小用法 |
|------|------|---------|
| `doctor` | 全面诊断：检查 Python 版本/依赖/版本一致性/字体/DSH 文件/代码风格/网络 DNS 等 | `python -m gongwen doctor` |
| `doctor --json` | JSON 结构化输出（便于 Agent 解析） | `python -m gongwen doctor --json` |
| `doctor --offline` | 跳过网络/DNS 诊断（离线模式） | `python -m gongwen doctor --offline` |
| `repair` | 修复常见问题：安装缺失依赖/字体/同步 SKILL.md 副本 | `python -m gongwen repair` |

### ⚙️ 规则管理

| 命令 | 用途 | 最小用法 |
|------|------|---------|
| `rule-export` | 导出合并后的规则 YAML | `python -m gongwen rule-export -o 规则.yaml` |
| `rule-list` | 列出三层规则（官方/单位/用户） | `python -m gongwen rule-list` |
| `rule-import` | 导入/保存自定义规则 YAML | `python -m gongwen rule-import 规则.yaml` |

若文档中已存在 AI 声明段，`generate_docx` 会先**去重**（保留最后一段）再统一格式；未传上述参数时默认行为不变（保留 AI 声明段），向后兼容。

---

## 路径 B：内容优化

**润色文字，保留格式。** 使用 `optimize-content` 命令做行内修订，输出带红色标注+删除线的修改文档。

> ⚠️ **执行前检查清单（必须逐项确认，缺一不可）：**
> - □ 用户有现成文档需要优化文字内容
> - □ 已确认用户要改的是**文字措辞**（而非排版格式）
> - □ 已确认内容优化方向（background/context/perspective）
> - □ 已告知用户：路径 B 产出**红色标注+删除线+楷体说明**的对比版
> - □ 用户确认内容后自动转路径 A 修格式，**无需额外询问**

### 完整流程

```
第0步：确认背景/语境/角度（提供 background/context/perspective）
第0.5步：文本匹配预检（必须执行，严禁跳过）
      **必须**先用 python-docx 逐段读取文档实际文本，将每段的
      para.text 写入临时对照表，然后逐条验证 changes.json 中的
      original_text 与此对照表完全一致（包括空格、标点、全半角）。
      只有验证通过后的 JSON 才能传给 optimize-content。
      特别注意：经过 bold-first 处理的段落可能被拆分 run，
      但 para.text 仍是完整文本，应直接使用 para.text 的值。
      严禁凭记忆或脑记直接写 original_text。

      **JSON 生成规范**（P5，避免 PowerShell 编码问题）：
      - 必须使用 Python `json.dump()` 直接写出 JSON 文件，禁止在 PowerShell 中内嵌含特殊字符的字符串
      - 推荐方式：
        ```python
        import json, pathlib
        pathlib.Path("changes.json").write_text(json.dumps(changes, ensure_ascii=False, indent=2), encoding="utf-8")
        ```
      - 生成后必须删除 optimized_text == original_text 的零修改条目（skill 端也会预检过滤，但应源头避免）
      - 每条 change 必须含 paragraph_index(int)/original_text/optimized_text/reason 四个必填字段

      **背景与视角**（P1/P2）：确认背景后**必须**将背景信息以 `--background` 传入
      （背景描述写入 `.temp/background.txt` 后传文件路径），并**必须**传入
      `--perspective "..."`（优化视角/风格方向，如"务实客观，数据驱动，避免主观评价和万能结论"）

第1步：LLM 逐段分析 → 确认修订后的文本内容
第2步：python -m gongwen optimize-content 原文.docx -o 修订版.docx -f 修订后.md --background ".temp/background.txt" --perspective "..."
      → 行内修订文档（自动继承原文档格式 + 红色标注 + 删除线 + 楷体修改说明）

第3步：产出验证（P3，强制步骤，严禁跳过）
      **必须**对产出文件执行格式合规验证：
      ```bash
      python -m gongwen check "产出文件.docx" -t <doc_type> --json
      ```
      - check 含 ERROR 级别问题 → 交付时向用户报告
      - check 含 WARNING 级别问题 → 交付时附注提醒
```

**路径 B 到此结束。** 行内修订文档即为最终交付物。

用户确认优化内容后，即代表同意进入**路径 A** 做格式合规修复，Agent 直接执行 `check → optimize → check` 生成无标记成品文档，**无需额外询问**。

> 📖 **路径 B 详细操作手册**（第 0 步格式读取、文本匹配预检细则、changes.json 字段规范、
> 常见坑与验收清单）：执行路径 B 前**必须先读取** `references/path-b-content-optimization.md`。
>
> 🧭 **LLM 能力与调用情景**：风格增强有"CLI 自调 API"和"Agent 托管回填"两种模式。
> **看到"未配置 GONGWEN_LLM_API"不等于没法做**——在 Agent 中调用时，LLM 就是你自己。
> 各环境正确调用方式、风格选型判定顺序、常见错误调用清单见 `references/call-scenarios.md`。


## 路径 C：生成公文

**没有现有文档，根据背景和要求从零生成新公文。** 输出符合 GB/T 9704 格式标准的全新公文文档。

> ⚠️ **执行前检查清单（必须逐项确认，缺一不可）：**
> - □ 用户没有现成文档，需要从零生成
> - □ 已完成第0步搜索确认关键事实（时间/地点/人名/数据）
> - □ 已确认公文类型和核心信息
> - □ 已使用段落模板写 Markdown 草稿
> - □ 已告知用户：路径 C 产物仅为草稿，正式发文须走审核流程
> - □ 会议类文档须同步询问是否需要生成桌签

### 完整流程（五步）

**第〇步：收集背景信息（必须执行，严禁跳过）**

路径 C 是从零生成公文，Agent 在写草稿前必须按以下优先级确认关键事实信息：

| 优先级 | 来源 | 说明 |
|--------|------|------|
| **P0** | 用户明确提供的背景 | 用户说的时间、地点、数据、人名 → 最高优先级，直接使用 |
| **P1** | Agent 主动搜索确认 | 时效性信息（举办时间、政策文件、最新数据等）→ **必须搜索确认，不得凭记忆编造** |
| **P2** | 公文类型通用规范 | 文种格式、常用句式、标准结构 → 使用下方段落模板 |

**搜索执行规则**：
- 涉及具体时间、地点、人名、政策文号 → 必须走 P1 搜索确认
- 搜索不到的关键信息用 `XXX` 占位，不得编造
- 已完成搜索确认后，向用户报告关键信息来源
- **人事信息铁律（路径 C 专用）**：生成公文涉及领导人姓名、机构全称、职务、联系人、文号等信息时，严格遵循强制规则第 9 条（人事信息准确性铁律）。未经用户明确提供或 `ai_search` 搜索确认的信息，一律用 `[XXX]` 占位，不得凭经验或推理填写。路径 C 第〇步向用户收集信息时，必须主动询问发文机关全称、主送机关全称、关键人物姓名和职务。

同时向用户确认以下信息：

- **公文类型**（通知/请示/报告/函/纪要等，不确定时参考下方类型选择表）
- **发文单位**（本单位全称）
- **主送机关**
- **核心事项**（具体什么事情）
- **关键信息**（时间、地点、数据、人名等）
- **背景材料**（如有，请用户提供）
- **风格偏好**（可选，默认"务实汇报"）

交互原则：

- 如果用户已提供全部信息，直接跳过进入第一步
- 如果有信息缺失，以简洁的方式逐项询问用户补充
- **不要一次性列出所有问题轰炸用户，可分批询问**（先问类型和发文单位，再问核心事项和关键信息）
- 如果用户明确表示无法提供或不想提供某项关键信息（如具体日期、人名、数据等），不强行追问，直接用"XX"或"XXX"占位，生成模板后再提醒用户确认替换

> 📖 **路径 C 详细操作手册**（段落结构模板、文种惯用语库、表格与附件排版细则、
> 第一步~第五步完整流程）：执行路径 C 前**必须先读取** `references/path-c-document-generation.md`。

## 附录一：27 种文种（`-t` 参数）
| 类型 | 文种 | 类型 | 文种 |
|--------|--------|--------|--------|
| `notice` | 通知 | `request` | 请示 |
| `report` | 报告 | `letter` | 函 |
| `meeting` | 会议纪要 | `minutes` | 纪要 |
| `decision` | 决定 | `announcement` | 通告 |
| `notice_public` | 公告 | `command` | 命令 |
| `bulletin` | 通报 | `bill` | 议案 |
| `reply` | 批复 | `instruction` | 指示 |
| `regulation` | 制度 | `communique` | 公报 |
| `opinion` | 意见 | `summary` | 总结 |
| `work_plan` | 方案/计划 | `table_sign` | 桌签 |
| `technical_proposal` | 技术方案 | `resolution` | 决议 |
| `speech` | **讲话稿** | `news` | **新闻稿/简报** |
| `host_speech` | **主持词** | `implementation_plan` | **实施方案**（公文排版风） |
| `guideline` | **导则/指南/规范** | | |

> **news（新闻稿/简报）特殊规则**（提质方案 v2.1 问题一）：标题为**事件陈述式**（≤35 字，含时间/地点/事件三要素，不做精简），非法定公文"事由+文种式"（≤20 字）。标题支持两种模式：专题会议式（`{部门/工作}+{会议类型}+在{地点}+召开`）与常规会议式（`{机构}+{部门}+第{序次}次+{会议类型}+召开`）。不检查主送机关/落款/附件说明等法定要素；必检：人名/职务/机构名准确性、时间一致性、逻辑闭环（听取→指出→强调→要求）、稿源/编辑信息。

不确定类型先 `python -m gongwen list-types`。

---

## 附录六：非公文类长文档（技术方案 / 实施方案 / 导则）

> 📖 完整处理流程（文件名优先判型、骨架生成、题注/字号行距修复）：处理非公文类长文档前
> 读取 `references/long-doc-non-official.md`。此类文档**不适用公文格式规范**（独立处理规范）。

## 附录：跨平台 / 排错 / 红线 / 仓库

> 📖 详见 `references/appendices.md`（跨平台调用说明、常见问题与排错、使用红线、项目仓库）。

---

**版权**：(c) 2026 Jose AI（<https://www.linhut.cn>），PolyForm Noncommercial 1.0.0 许可证（个人与非商业免费，商业使用需授权）。完整命令速查见本文件「附录：全部命令速查」；各路径详细操作手册与附录见 `references/`。

<!--
  (c) 2026 Jose AI (https://www.linhut.cn)
  https://github.com/linhut/gongwen-skill
  Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
-->

## v2.40.1 (2026-12-29)

### Fixed — CI 发布门禁
- doctor 的 `ok: null` 表示警告，不表示失败；CI 汇总失败项改为仅匹配 `ok is False`，
  与 `summary.failed` 的既有定义一致。此前 v2.40.0 tag 因打印分支把警告列为失败，
  阻止 PyPI/npm/Release 发布；该 tag 未产生任何线上发布，故以 2.40.1 重新发布。

## v2.40.0 (2026-12-29)

### Fixed — WorkBuddy 技能包资源可见性
- 修复 v2.39.0 上架驳回：`prompts/style-prompts.md` 与 `rules/official/_common.yaml`
  虽位于 runtime.zip，平台不进入 zip 检查，因而判定内置文件缺失。
- 技能包外层新增完整 `rules/`、`prompts/` 镜像；CLI 仍使用 runtime.zip 内同源资源。
  **2026-12-29 实际上传复核**：完整镜像中的 `rules/official/*.yaml` 属于三级文件，
  会被判「目录层级超限」；最终改为仅将 SKILL.md 引用的 3 份 YAML 与 2 份提示词
  **平铺到 `references/`**，并把文档引用同步改为扁平路径。CLI 仍使用 runtime.zip
  内原始目录结构，不受影响。
- 构建脚本新增版本、目录深度与资源引用自检，上传前拦截同类问题。
- **sdist 禁止混入本机工作区**：setuptools 默认发现会把未跟踪的 `.dsh/skills`
  等本机文件纳入源码包；`MANIFEST.in` 改为显式排除研发、市场、构建与 Agent 工作目录，
  `verify_release.py` 同步拦截这些路径，杜绝本机数据随分发物外泄。

### Added — 环境诊断与交付检查
- **`doctor` 新增「技能副本漂移」检查**：扫描 `~/.workbuddy/skills`、`~/.claude/skills`、
  `~/.codex/skills`、`~/.agents/skills`、`~/.dsh/skills` 与 `~/.gongwen-skill/wb-runtime`
  下的本技能副本并比对版本，技能目录副本过期判 FAIL、市场旧运行时缓存只告警。
  可用 `GONGWEN_SKILL_COPY_ROOTS` 覆盖扫描根目录。
  **背景**：本机曾同时存在仓库 v2.39.0 与两份 v1.12.x 技能副本，旧副本讲话稿规则仍是
  `body.bold: true`、行距 33pt（仓库早已是 `false` / 30pt）；Agent 若加载旧副本，
  存在套用废弃规则、整篇加粗发糊的风险。当前 WorkBuddy 市场入口实测为 2.38.0，
  不能据此反推历史事故一定加载了旧副本。
  此前的「运行来源」检查只看 site-packages，发现不了技能目录漂移。
- **`font check` / `font list` 新增字重列，`doctor` 新增「字体字重」告警**：
  `_family_has_bold()` 通过注册表判断字族是否装有真粗体面（True/False/None 三态）。
  只有 Regular 字重时 Word 走合成加粗，大字号整段加粗会粘连发糊、黑体标题叠 bold 更糊。
- **新增 `engine/placeholder_guard`**：掩码占位符正则 + 正文/表格/页眉页脚扫描 +
  `codepoints()` 码点回显。`audit` 新增「占位符残留」项（发现即判不可直接使用），
  `draft` 默认扫描成品并在 `--json` 里新增 `placeholder_residue` 字段，只提示不阻断。
  **背景**：源表格人名被文本通道替换成掩码占位符后被猜成同音形近字，一字之差废掉整稿。

### Changed — 硬门控升级
- `SKILL.md`：聚合禁令新增「禁止把掩码占位符猜成真实内容」「禁止以脚本自检代替目视验收」；
  版本自检新增「本机副本漂移 + 字重自检」；「执行后验证」改为交付前强制两项验收
  （渲染逐页目视 + 专名回源核对）；新增「专名回源核验」与「加粗字重前提」两节。
- `AGENTS.md`：Agent 调用约定同步上述三条硬门控。

### Fixed — 占位符识别
- 掩码 token 后缀为小写十六进制（如 `TERM_ffncf23p`），正则首字符大写、其余大小写不限，
  避免只匹配大写导致漏检。

## v2.39.0 (2026-12-26)

### Changed — 版本统一到 2.39.0
- **三处版本对齐**：仓库代码、技能包（`gongwen-toolkit`）、专家包
  （`gongwen-official-doc-experts`）此前存在 `2.38.0 / 2.38.1` 并存的情况——
  技能线上为 2.38.0，专家包为绕开驳回占号已用到 2.38.1，而仓库代码同为 2.38.1。
  版本分散导致「同一个包到底对应哪份代码」说不清，也容易在平台上再次撞号。
  现统一为 **2.39.0**，代码与两个分发物一次对齐。
- **绕开平台占号**：open.workbuddy.cn 对同一资产要求版本严格递增，被驳回的版本同样占号。
  专家包上传 2.38.1 时报「包内版本号 2.38.1 必须大于当前最新版本 2.38.1」，
  说明该号已被上一轮占用。统一升至 2.39.0 同时满足技能与专家两个资产的递增要求。

### 说明
- 功能内容与 v2.38.1 完全一致（语体链路贯通 + 子类型定位 + 新闻稿识别），
  本版**不含新增功能改动**，仅做版本号统一，便于两个市场包用同一版本号提交审核。

## v2.38.1 (2026-12-26)

### Fixed — 语体（风格）链路贯通
- **风格别名不再外泄**：`_validate_style` 重排为「别名归一 → 正式标签精确 → 口语关键词 →
  长标签包含 → 反向包含 → 兜底」，新增 `_FUZZY_SHORTCUTS`（20 条口语关键词）与 `_FORMAL_STYLES`
  白名单，模糊匹配只在正式标签内进行，绝不返回历史别名。此前 `gw draft` 传「通知体」「严谨」
  这类说法会原样回落到别名，导致下游按别名查不到语体配置。
- **文种推断不再被短路**：`engine/optimizer.py` 的 `setdefault("style", "庄重严谨")` 改为
  `setdefault("style", "")`，让「按文种推断语体」真正生效；此前该默认值把推断结果整个盖掉，
  所有未显式指定语体的文档都变成「庄重严谨」。
- **删除生成侧硬编码**：`engine/auto_optimizer.py` 的 `_parse_llm_suggestions` 与
  `style_enhance_changes` 增加 `style_name` 参数，不再在代码里写死语体名。
- **补齐映射漂移**：`_DOC_TYPE_STYLE` 补 `meeting`/`minutes` → 平实简洁，并新增测试强制
  YAML 声明与代码映射一致，避免两处各自维护后再度漂移。
- **非公文写作规范补齐**：`technical_proposal.yaml`、`guideline.yaml` 补 `writing_notes`
  （此前非公文文种的 `writing_notes` 全为空，`--show-rules` 输出空洞）。
- **文种误判修正**：`implementation_plan.yaml` 补关键词（运维／培训／专项整治／保障方案），
  修正运维方案、培训方案被误判成 `work_plan`；`technical_proposal.yaml` 补「总体方案／集成方案」
  与 `layer_ambiguity` 判层说明，修正总体方案误判。

### Fixed — 文种子类型定位与新闻稿识别（全品类实跑驱动）
- **子类型定位改为「关键词优先」**：`_match_subtypes` 原按「子类型名括号前主名是否连续出现
  在文件名里」匹配，但公文标题与子类型名的语序天然相反——子类型「会议通知」vs 标题
  「关于召开……会议**的通知**」、子类型「征求意见函」vs 标题「关于征求《X》意见的**函**」，
  整名包含永远不成立。实测通知/函的子类型几乎全部定位失败，会同时倒出 3-4 套骨架让 Agent 挑错，
  正是该函数注释里说要避免的问题。现改为：子类型在规则里声明 `filename_keywords`，
  按 **关键词长度 + `priority`** 择优（长词压短词，同长度看显式优先级）；未声明关键词的子类型
  仍按主名包含兜底，向后兼容。
- **补 `filename_keywords`**：`letter` 4 类（复函/督办函/工作提示函/征求意见函）、
  `notice` 3 类（印发类/事项通知/会议通知）、`implementation_plan` 3 类（演练/培训/运维方案）
  全部声明关键词与 `priority`（会议 30 > 印发 20 > 事项 0），确保「印发」压住兜底的「工作」。
- **新闻稿识别补齐**：`news.yaml` 此前只有 `check_rules` 的分段关键词、**没有 `filename_keywords`**，
  于是「全市安全生产工作会议召开」这类标准新闻标题既不含"新闻/简报"字样，也判不成非公文长文档，
  最终落到默认 `notice`，语体跟着错成「庄重严谨」。现按 `news.yaml` 自身 `title.patterns`
  的标题范式补关键词（召开/举行/闭幕/开幕/揭牌/签约/本报讯 等）。因关键词匹配是长词优先，
  带「通知」的标题仍判 `notice`，不会被「召开」抢走。

### Added
- **写作要点资产库** `references/writing-notes.md`：从实际发出、带文号、已办成事的公文定稿中
  反推的写法（印发通知／三种函／质量清单），脱敏后入库，比通用教材更贴近真实操作。
- **调用情景梳理** `references/call-scenarios.md`：说明同一 LLM 能力在不同调用环境下的正确用法，
  纠正「未配置 `GONGWEN_LLM_API` 就打印跳过」在 Agent 托管场景下的错误假设。
- **总体方案判层**：`technical_proposal.yaml` 新增 `layer_ambiguity`，明确「总体方案」在
  论证→设计→执行→约束四层族谱中的归属判定，并在 `prompts/style-prompts.md` 补判据、
  速查表加歧义标记、高频误判自查扩为四条。

### Tests
- 新增 `TestSubtypeKeywordMatching`（12 项）与 `TestNewsDetection`（6 项），锁死两处退化：
  通知/函各子类型必须唯一定位、判不出时全列不瞎猜、长词优先、每个子类型必须声明关键词、
  事件陈述式标题判新闻稿且带「通知」的仍判通知。
- 新增 `test_style_chain_integrity.py`（64 项）、`test_draft_date_format.py`（17 项）、
  `test_revision_verify_forms.py`（6 项），并扩充 `test_writing_notes.py`（+34 项）。
- 全量 1006 passed / 23 skipped；27 类文种 `draft` 全链路复跑 27/27 通过。

## v2.38.0 (2026-12-17)

### Added
- 新增匿名、显式可选的 `layout --header-preset official-sample` 版头样式。仅在用户提供或本机设置启用发文机关标志时注入；仓库不保存真实单位名称、文号与正式发文原文。
- `draft` / `md2docx` 增加 `--split-long-signature`：只对具有明确语义边界的长落款分行，短落款及未启用选项的正文保持原样；两行署名与日期有防拆页约束。
- 讲话稿、主持词增加显式 `--speech-speaker`、`--speech-date` 题头输入；不推断人名、职务和日期。命令（令）增加 `--command-stage draft|signed` 与 `--command-number`，草稿保留缺令号 P1，正式状态必须提供令号和签署值。
- 新增红头下边框到公文标题的 CHK-C066/FIX-C066 格式检查修复；仅可可靠识别段落红线时执行，WPS 图形线仍需人工核验。

### Changed
- 发文机关标志（红头）默认**动态压缩保持单行**：按版心宽度自动计算 `w:w` 字符横向缩放（下限 20%），不再按字数自动拆两行；需要拆行须显式 `org_split>=2` 或机关名自带换行。短机关名不压缩、保持默认字号；匿名实样预设 25 字全称实测压至 35%、50 磅，与本机正式发文一致。

### Fixed
- 纠正 `optimize` 把红头红字刷黑、空行清理删除红线、朗读件两行标题第二行误标署名，以及普通公文居中联系人误标主持人题头。
- 页眉页脚距修复改为按当前文种 `page_setup` 取值；讲话稿、主持词不再被强制改成通用值。讲话稿结尾“同志们，让我们……”不再误认称呼段。
- 议案「提请审议」纳入本类结语词表；内容要素检查排除标题、版头和主持词题头，避免用非正文文字掩盖正文缺项。令号缺失改为 P1 待签发提醒，不自动编造。
- 文件系统子进程测试显式使用 UTF-8 读取，消除 Windows 本地编码导致的误失败。

### Tests
- 匿名 27 类文种均可生成；26 类正文文档复检 P0=0，桌签名单另生成 3 个文件。23 类匿名正例 P0=0，剩余需要真实签发或业务素材的 P1 在内部报告中逐项记录。
- 全量测试 519 passed / 19 skipped；本地 `pycodestyle` 与 `pyright` 基线通过，多页 WPS 渲染确认两行署名和日期同页。

## v2.37.0 (2026-12-17)

### Fixed — 落款对齐、识别与防拆页（国标 GB/T 9704 校准，本轮实测驱动）
- **落款对齐统一为国标（GB/T 9704-2012 §7.3.5）**：`signature.align` / `date.align` 由
  页面居中改为 **right + 右缩进**——发文机关署名右空二字（`right_indent: 2em`）、成文日期右空四字
  （`right_indent: 4em`）。同步 `check_rules` CHK-C016/C017 期望值改 right；`fix_rules`
  FIX-C013/FIX-C052 补 `right_indent`，`optimize`/`fix-common` 可将居中或右空不足的落款自动校正回右。
- **新增落款右空字数校验**：`checker._check_signature_area` 新增 `right_indent` 分支 +
  规则 CHK-C018R（日期右空四字）/CHK-C019R（署名右空二字）——此前只比对齐枚举、无法校验国标
  "右空字数"，居中或右空不足无法判错；现可判定并可自动修复，形成"生成→检查→校准"闭环。
- **落款识别支持尾随附注/附件说明**：`_md2docx_inline_signature` 原仅认"末段=成文日期"，当
  日期后跟联系人附注或附件说明（GB/T 9704 附注标注于成文日期左下方）时落款识别失败、整段按
  正文 justify 渲染。改为从末尾向上跳过附注（圆括号包裹）/附件说明（含"2.xxx"编号续行）定位日期，
  署名收集遇附注/附件说明跳过继续向上——兼容"联系人→署名→日期""附件说明→署名→日期"等多种排列。
- **落款防拆页（keepNext）贯通三条渲染路径**：md2docx 渲染署名段写 `keep_with_next`；
  `_update_pPr`/`_apply_paragraph_format` 对 `role=signature` 一律写 `keepNext`；parser
  `_assign_paragraph_roles` 给署名段置 `format.keep_with_next=True`——修复"署名首行掉到上一页、
  其余落款翻页"的跨页断裂。
- **中文数字成文日期识别**：`_MD_DATE_ONLY_RE` 兼容中文数字（二〇二六年十二月十五日），此前只认
  阿拉伯数字，中文日期落款不进入内联落款识别。

### Fixed — 附件表格排版（用户实测反馈）
- **md2docx 附件表格列宽等分、长文本竖排**：两条建表路径（md2docx / `generate_docx`）此前只设
  表宽百分比、从不设列宽，python-docx 默认等分——6 列表中"任务名称"与"序号"同宽，长任务名被迫
  逐字竖排、行高爆炸。新增共享列宽算法 `compute_col_widths_cm`/`apply_table_column_widths`/
  `autofit_table_columns`（`_generator_helpers`），按"表头关键词倍率 × 内容长度"分配列宽，写
  tblGrid/tcW + `tblLayout=fixed` + 行 `cantSplit`；md2docx 与 generate 两条路径共用。
- **附件标题与表格顺序错位**：`_md2docx_split_attachment_titles` 把"附件N：名称"拆为标识行+名称行后
  未同步平移表格 `insert_after_index`，表格插在标识行与名称行之间、附件名跑到表格下方。拆分时记录
  "原索引→重建后末位"映射，同步平移所有表格锚点。
- **表格内全空行漏成正文**：`_MD_TABLE_SEP_RE` 过宽，把 `| | | |` 全空行误判为分隔行剔除、
  残留成正文段落（一排竖线）。收紧为必须含 `-` 的分隔行：`^\|[\s:\-|]*-[\s:\-|]*\|$`。

### Fixed — 附件说明与落款排版（督办函实测反馈）
- **md2docx 有序列表吞公文编号**：`_MD_OL_RE` 改为要求编号后有空白才算 Markdown 列表
  （CommonMark 规范）——附件说明续行"2.已逾期二级、三级子项明细表"等无空格编号行此前
  被当列表吞掉编号"2."，导致该行短文本被落款扫描收进署名。
- **附件说明续行误判为落款（三处同步收口）**：`parser._roles_signature_blocks`（optimize
  解析）、`_legacy._md2docx_inline_signature`（初稿内联落款）对 `数字+点/顿号` 开头行停止
  收集；`parser._roles_attachments` 把附件说明段后紧邻的编号续行标为 attachment，使
  CHK-C027 缩进检查与"左空二字"渲染对续行同样生效。
- **占位发文字号被误判为公文大标题（P0 误报）**：`_DOC_NUMBER_RE` 允许号序占位符
  （XX/××/×/〇/○）——红头注入"筹办函〔2026〕XX号"此前不匹配，被 `_roles_first_title`
  当成 heading_level=0 标为 title，触发 CHK-C007/C008/C033 大标题字体/字号/行距误报。
- **函结束语关键词补全**：`_ENDING_KEYWORDS["letter"]` 补"特此函告/此函/盼复/为盼/此复"
  （SKILL.md 惯用语库收录但词表漏收）——督办函"特此函告，请遵照执行"此前误报 P1。
- **结束语检查排除附件区**：`_check_ending` 尾段窗口排除 letterhead/doc_number/
  attachment/attachment_label/attachment_title/notes 角色——附件页标题此前以非 heading
  角色混入窗口，把正文结语挤出窗口造成误报。
- **署名右空二字（GB/T 9704 §7.3.5）**：`signature.align` center → right、新增
  `right_indent: 2em`；FIX-C013 同步改为 right+右缩进，`fix_paragraph_type` 新增
  `right_indent` 字段（`modifier.modify_right_indent`），md2docx 渲染签名分支支持
  `right_indent_em`。此前页面居中与右空四字的成文日期错位（用户实测：落款对齐问题）。
  朗读件（speech/host_speech）自身的居中署名覆盖不受影响。
- **测试健壮性**：`test_md2docx_unknown_doctype_warns_via_json` 显式约定子进程 UTF-8
  输出并以 utf-8 读取——Windows 中文 locale 下 GBK 解码中文警告触发 UnicodeDecodeError。

### Fixed — 首句加粗与领句小标题（用户实测反馈）
- **结束语整段加粗**：`特此通知 / 特此函达，请遵照执行 / 妥否请批示` 等结语此前被"首句加粗"
  整段加粗。新增段落类型 `closing`（结束语），`PARAGRAPH_TYPE_RULES` 设为不加粗；正则覆盖
  "以上…/特此…/妥否请批示/请遵照执行/请批复"等常见结语，并优先于导语/过渡判断。
- **首句加粗过多**：统一首句边界为 `first_sentence_bold_prefix`——只用 `。！？` 作边界
  （**不再把冒号当边界**，修复"12月16日16:58"冒号把加粗区切成半句）、首句 ≤30 字、
  边界在段末（单句成段）或超长不加粗。`modifier.bold_first_sentence_of_body`、
  `modifier.fix_bold_range`、`editor._get_bold_prefix` 三处实现改为共用此函数，消除不一致。
- **"（一）小标题。正文…"领句式字体/加粗不一致**：此前受 50/80 字上限影响，长领句段会被
  parser 判为 body 而使小标题随正文套仿宋，三处（一）（二）（三）长短不一时出现"楷体/仿宋混排"
  且加粗不一致。新增 `parser._H2_LEADIN_PATTERN`：序次语+≤30字小标题+句号+正文的领句段
  即使整体 >50/>80 字也判二级标题，使小标题统一楷体加粗、正文仿宋；`bold_first_sentence_of_body`
  对被判为 heading 的领句段仍执行小标题加粗；序次语小标题加粗上限放宽到 40 字。
- 新增回归测试 `tests/public/test_bold_first_sentence_rules.py`（14 项），覆盖结束语、
  时间冒号、单句成段、领句小标题楷体加粗一致性。整套测试 486 passed / 20 skipped。
- pyright 基线回归修复：`fixer.fix_paragraph_type` 的选中段落列表统一为 list（非 notes
  分支不再赋 `None`）、`_legacy._md2docx_mark_contact_notes` 补 `ParagraphFormat` 局部导入，
  CI Type Check 回到 0 错误。

### 格式检查
- **新增 CHK-C064/C065：页眉距/页脚距检查**。`_common.yaml` 早已定义
  `page_setup.header_distance=1.5cm`、`footer_distance=2.3cm`，`PageSetup` 模型也有
  `header_distance_cm/footer_distance_cm` 字段，但解析器不填充、检查器无分支，这两项长期
  处于无人校验状态——Word 手工排版沿用默认 2.5cm 也不会报。现已补齐：解析器读取
  `section.header_distance/footer_distance`，检查器按 1mm 容差比对（`_parse_cm` 统一解析
  cm/mm/pt）。
- **新增 FIX-C064/FIX-C065 与 `set_header_distance`/`set_footer_distance` 动作**，纳入
  `fix-common` 一键修复。因 `fix_rules` 合并时按 `(target, action)` 去重，页眉/页脚若共用
  同一 action 会互相覆盖，故拆为两个单项 action（另保留可同时改两项的 `set_page_distance`）。
- **生成端同步下发页眉/页脚距**：`template_builder` 构造 `PageSetup` 时补
  `header_distance_cm/footer_distance_cm`（取自 `page_setup` 配置），避免生成端回落 2.5cm、
  检查端又要求 2.3cm 的"自己生成、自己报警"。

### License
- **许可证由 MIT 调整为 PolyForm Noncommercial License 1.0.0**：个人、学习、教育、研究及其它
  非商业用途免费使用；商业使用（含商业集成、付费服务、SaaS、企业内部业务流程、商业再分发）
  需事先取得商业授权。政府机关、教育机构、公益组织、公共科研机构等按许可证定义属非商业主体。
  同步更新 `LICENSE`、`pyproject.toml`、`package.json`、`.claude-plugin/plugin.json`、
  `SKILL.md` frontmatter 及约 157 个源/配置文件头部版权行的许可证表述。
- **历史版本不受影响**：v2.36.0 及更早版本仍依原 MIT 许可证授权。
- 新增 `README_EN.md`（英文说明，含英文许可条款）与 `使用须知.md`（使用边界/商业授权/免责），
  纳入 `MANIFEST.in` 与 `package.json` 打包清单。
- README 顶部新增 QQ 交流群（1105684117）徽章置于徽章区首位；License 徽章改为 PolyForm NC。

## v2.36.0 (2026-12-15)

### Fixed
- **DSH Agent 预设「公文全流程处理专家」加载失败（`tool-document: never started`，#7）**：
  预设子插件按包名解析，此前写死 `@deepseek-ai/dsh-tool-document`；该包在部分 DSH 版本里
  已不存在，这一行解析不到会让整个预设不可用。宿主侧文档工具的包名本身随版本变化
  （0.2.3 的标准预设挂 `dsh-tool-office`，0.3.0-rc 又换回 `dsh-tool-document`），因此改为
  注册前读取宿主内置预设声明的包名，按宿主能力选择其一；宿主两者都没有或读不到清单时
  不加文档工具行（公文处理的入口是 `python -m gongwen`，不依赖这一行）。

### Tests
- `tests/public/test_dsh_contract.mjs` 新增 2 项契约：预设只加入宿主具备的文档工具；
  按宿主内置预设选择，无清单 / 无候选 / 仅本预设自己声明时不加。
- DSH 0.2.3-alpha.2 真实宿主验收：预设声明的文档工具为 `dsh-tool-office`（与宿主标准预设
  一致），`broken` 为空。本地 pytest 486 passed / 20 skipped，`node --test` 48 项通过。

### Docs
- README 新增「各版本对应的 DSH 兼容范围」对照表，按 npm 已发布包体核对 2.15.x 起的
  `engines.dsh`、客户端设置接入和预设文档工具三项，说明 `engines.dsh` 只决定能否安装、
  不保证运行时设置页与预设可用，并标注 2.36.0 起为推荐版本。

## v2.35.0 (2026-12-14)

### Fixed
- **DSH 插件（npm / 商店安装）调用 CLI 时找不到 `gongwen` 模块**：桥接层启动
  `python -m gongwen` 时把插件包根放进子进程 `PYTHONPATH`（排在用户已有值之前）。
  此前只经 npm 安装、未单独 `pip install` 的用户，在包根之外的工作区调用工具会报
  `No module named gongwen`；或回落到宿主机全局 pip 的旧版本，出现「参数不存在」类假故障。
- **客户端依赖声明补全**：`package.json` 的 `dsh.client.inject` 声明
  `@deepseek-ai/dsh-client-ui-renderer`（提供 `slots`）与 `@deepseek-ai/dsh-client-ui-settings`
  （提供 `configForms`）。只列 DSH 0.2.3 ~ 0.3.x Web 组合里都存在的行：已移除的
  `settings-plugins` 与 0.2.x 里尚不是独立行的 `ui-slots` 均不列入，避免条目永久 pending。
- **插件停用 / 热重载后的状态残留**：模块级 settings 服务引用、配置镜像去抖定时器、
  旧配置迁移标记收敛为按实例持有的状态，停用时经 `ctx.effect` 按持有者身份释放。

### Tests
- `tests/public/test_dsh_contract.mjs` 新增 3 项契约：`runCli` 在用户工作区调用时
  `PYTHONPATH` 以包根打头并保留用户已有值；停用释放 settings 引用与待触发的去抖定时器；
  旧实例晚于新实例停用时不误清新实例状态。manifest 断言由「无 inject」改为精确列表。
- DSH 0.2.3-alpha.2 真实宿主验收：未安装 `gongwen` 的 venv 在包根外工作区调用
  `list-types` 成功；设置分区「文档样式配置」正常渲染（数据源 configForms），无 pending。
  本地 pytest 486 passed / 20 skipped，`node --test` 46 项通过。

## v2.34.0 (2026-12-10)

### Changed
- **`font install` 恢复自动下载安装（个人学习使用定位）**：字体获取从"仅本地导入"
  恢复为命令模块一站式下载安装。本地（项目槽位/导入缓存/环境变量目录/系统字体）
  缺失时，自动从本项目 Release 字体包（`gongwen-fonts.zip`）下载并安装；
  三级回退 `releases/latest` → 固定 tag（v2.26.1）直连 → DoH 安全 DNS 兜底；
  缓存命中零网络。
- **供应链校验不减配**：整包 20MB 大小上限 + 包内逐字体 SHA256 比对内置哈希表
  （`BUILTIN_FONT_SHA256`），仿冒/损坏文件拒绝落盘；下载落盘用户缓存
  `~/.gongwen-skill/fonts/`，不写仓库与 site-packages；`.gitignore` 补
  `assets/fonts/`（本机自备字体槽位不入库）。
- **用途声明**：`font install` 入口打印"个人学习使用"声明；字体版权与再分发
  授权由使用方自行确认，商用请自行取得授权。README / SKILL.md 字体节口径同步。

### Tests
- `tests/test_netcheck.py`（本地）`_download_font` 契约翻转并扩充：latest 直连 /
  固定 tag 降级 / 缓存复用 / SHA 拒绝 / DoH 兜底 / 全源失败 / 超限拒绝 7 例。
- `tests/public/test_network_font_safety.py` install 契约翻转：缺失字体必须触发
  自动下载且入口带个人学习用途声明。全量 486 passed。

### Added
- README 重构（v2.33.0 后续）：QQ 交流群二维码（`docs/assets/qq-group.jpg`）。

## v2.33.0 (2026-12-10)

### Added
- **O1 防编造机检（词表级 MVP，`--no-fabrication`）**：依据《优化升级收益与风险决策
  分析》（2026-12-02）落地的第一个优化点。挂载在生成类命令 `draft` / `md2docx` /
  `generate` 与 `optimize-content`，**默认关闭、显式开启、只提示不阻断**（不改写内容、
  不影响退出码）。规则与置信度分级：FAB-DOC-001 疑似发文字号（P1 高）、FAB-DATA-001
  无出处精确数据（P1 中，有"据统计/截至"类出处放行）、FAB-PERSON-001 疑似人物+职务+
  讲话（P1 中，"县水务局长"类职务组合放行）、FAB-STYLE-001 AI 腔表达（P2 低，词表与
  O2 唯一同源）、FAB-META-001 元话语（P2 低）、FAB-OUT-001 过度承诺/夸张（P2 中）。
  引号内引用原文与 `[XXX]` 占位符放行。`md2docx --json` 新增 `fabrication_check`
  字段；optimize-content 检出项转为批注（P1 → 事实核验员，P2 → 用语审校员）随
  tracked 一次注入，批注统计单独列示"防编造"计数。局限：词表级退化模式（无素材
  事实池），检出项均需人工确认；事实池比对属后续版本。
- **O2 文风量化指纹（`style-fingerprint` 命令）**：四维确定性指标——AI 腔词密度
  （/千字）、空洞修饰密度（基线相对）、元话语清单、句型（平均句长区间/超长句占比/
  排比三连）+ 综合评分（≥90 优 / 75~89 良 / 60~74 中 / <60 偏 AI 味）。分文种语料
  基线（notice/letter/request/report/summary/speech/news/minutes，未知文种回退通用
  基线）；`--baseline` YAML/JSON 覆盖基线、`--allowlist` 白名单保护行业规范词
  （内置"闭环管理/闭环整改"等）、`-o` 报告落盘。**分工口径**：风格提示词管"怎么写"，
  指纹管"写得对不对 AI"；评分只作 P1 级建议，不得据评分阻断交付。命令注册进
  审校分组与 DSH 插件位置参数表。
- **evals/ 评测基建**：`evals/run_evals.py` 跑分器 + 种子评测集 26 例
  （`cases/fabrication_cases.json` 18 例 / `cases/style_cases.json` 8 例）。验收
  口径：编造检出率 ≥95%、误报率 ≤5%、文风评分逐用例断言（人工判断趋势一致性
  代理）；**局限声明：题目自设计、评审是程序化断言（非人工评审）**。当前词表级
  MVP 实测：检出率 100%、误报率 0%。

### Fixed
- `tests/public/test_docs_links.py` 跳过清单补齐 `.market-pr/`（本地市场 PR 工作
  目录，上一提交已 gitignore 但链接完整性测试仍扫描其内第三方 README 导致误报）。
- **领句段标题判定震荡（QA 全要素检查发现）**：`_detect_heading_heuristic` 的
  `_H1` 两分支（加粗/短文本）未排除句末标点结尾段——optimize 首句加粗把
  "一、xxx。正文…"领句段升级判为 heading-1，CHK-C009 要求黑体而 FIX-C006
  在加粗前快照上选段修不到，`--verify` 残留 2 个 P0 且退出码 1。已与黑体分支
  P2-16 修复同构排除（公文规范：独立小标题不写句号）；修复后残留 0、退出码 0。
- **style-learn 模板页边距永久震荡（QA 全要素检查发现）**：模板覆盖
  `page_setup` 配置段后 CHK expected 已同步而 FIX-C003（set_page_margins，
  无 ref_check）/FIX-C054（set_paper_size）复合 value 不同步，fixer 按 GB/T
  默认修、verify 按模板配置查，永久残留 5 个 P0。`_sync_style_expected`
  新增 page_setup.margins / 纸张同步通道（默认配置幂等，GB/T 标准值不变）。

### Tests
- 新增回归 `tests/test_o1_fabrication_check.py`（11 项）/ `tests/test_o2_style_fingerprint.py`
  （10 项）/ `tests/test_o1o2_cli_wiring.py`（9 项，含 `--no-fabrication` 参数注册、
  md2docx/draft JSON 契约、默认关闭、style-fingerprint 输出契约）。
- 文档同步：SKILL.md 新增「防编造机检与文风量化（v2.33.0，O1/O2）」章节与命令速查
  （32→33 项）、AGENTS.md / README / personas / prompts/usage-prompts.md 同步。

## v2.32.1 (2026-12-07)

### Fixed
- **版权头仓库地址写坏**：`engine/diagnostics.py`、`scripts/pyright_baseline_check.py`、
  `tests/public/test_core_public.py` 三处写成 `https://github.com/linhut.cn`
  （缺 `/gongwen-skill`，`.cn` 粘到了用户名后），已统一为 `https://github.com/linhut/gongwen-skill`。
- **网址吞并后续正文**：`SKILL.md` 与 `references/appendices.md` 的版权行写作
  `（https://www.linhut.cn），MIT 许可证`，链接化后会被吞成 `https://www.linhut.cn），MIT`；
  改为尖括号自动链接 `<https://www.linhut.cn>`。`README.md` 安装提示示例、
  `CHANGELOG.md` 官方文档链接同类写法一并修正。

### Added
- **文档链接完整性回归测试** `tests/public/test_docs_links.py`（4 项）：
  链接目标含异常字符、网址吞并后文、正文网址后紧跟全角标点、仓库地址写坏变体；
  遍历时剪枝跳过 `node_modules`/`.workbuddy` 等目录（4 项合计 0.5 秒）。

### Tests
- 全量 **449 passed、20 skipped**；pycodestyle 0 违规。

## v2.32.0 (2026-12-07)

### Added
- **数据保真硬门禁**：含既有修订的文档默认拒绝自动接受/改写；源文档加载失败直接终止；
  内容写回前强制原索引+原文校验，复杂/未知 OOXML 结构 fail-closed。
- **文件与输入安全基础设施**：ZIP 条目/单项/累计解压/压缩比预算，安全 XML 解析，
  原子输出与唯一临时目录；网络响应限量、逐跳 SSRF 校验和 LLM HTTPS 边界。
- **可执行规则与真实结果**：规则字段/action 可执行性校验、真实 applied/skipped/errors 统计、
  缓存完整指纹、桌签与规则路径约束；单位模板明确 `unit_house_style`，不冒充国标认证。
- **发布验收脚本**：`scripts/verify_release.py` 统一版本、wheel/sdist/npm 内容、隔离安装和 CLI 冒烟。

### Changed
- **输出与配置语义**：DSH `output.overwrite` / `keep_backup` 真正生效；保存返回 false 不再报成功，
  恢复默认会同步 CLI 缓存；旧配置只在空用户层迁移一次，未管理字段保留。
- **CLI 失败契约**：验证异常、批注/修订不完整、非法配置、非法回填、未知规则和部分失败均返回非零；
  `--json` 参数错误与运行错误统一结构化输出；md2docx 仅在明确 diagnostics 下回退未知文种。
- **版式保真**：页码只替换真实 PAGE 域，保留其他页脚；版头版记幂等，`sectPr` 始终最后；
  表格锚点、源元数据、样式缓存隔离、底纹 None 语义和样式学习三态往返修复。
- **字体策略**：继续默认关闭嵌入，支持合法本机/导入字体；授权不明字体不再自动下载，
  不再进入当前源码、PyPI/npm 或新 Release。历史 Release 不删除，合法 `font import` 与本机安装保留。
- **DSH 兼容范围**：Cordis 插件与预设要求 DSH ≥ 0.2.3-alpha.2；清理 legacy 预设同步、废弃 peer/inject；
  32 命令参数映射、UTF-8 分块、输出硬上限和进程取消统一。

### Security
- 修复规则读取路径穿越、临时共享目录递归删除、原型污染、字体哈希大小写绕过和缓存信任缺口。
- URL 连接固定到已验证公网地址并保留 TLS SNI；重定向逐跳验证，LLM 跨源不带 Authorization。
- 禁止“先删原文件再替换”降级；LiveEdit 默认不记正文，handoff 并发写加锁，render/字体临时目录隔离。
- 所有外部 Action 固定完整 commit SHA，workflow 顶层最小权限，发布依赖漏洞审计。
  两个发布作业均保留 OIDC 能力（`id-token: write`、npm 无 token 时自动走 OIDC + provenance）；
  PyPI 侧尚未注册 Trusted Publisher，发布仍用受控 secret 注入的 API Token，凭据不落仓库。

### Tests
- 新增修订、批注、文件系统、网络字体、规则、版式、CLI、DSH 和发布契约公共回归；
  原审计 P0 均有反向测试，包含故障注入、重复注入、并发、只读源目录和旧输出不变。
- 全量测试 **445 passed、20 skipped**（跳过项为字体下线后的相关用例与网络盘 junction）；Node/DSH **43 passed**；
  真实依赖 pyright **0 errors / 0 warnings**，pycodestyle **0 违规**。

### Notes
- 含修订文档请先在 Word/WPS 中逐条接受/拒绝后再处理；复杂结构无法证明保真时会报错而不是出稿。
- Word/WPS 跨机器视觉一致性、历史字体授权和旧版 DSH 实机兼容仍需对应环境验收，本版不以结构测试替代这些结论。

## v2.31.0 (2026-12-04)

### Changed
- **字体方案按个人使用场景重构定位**：明确三层——① 本机正常使用**零动作**，直接用用户
  电脑已有字体；② `font install` 仅作为老旧/缺字体机器的下载渠道（保持现状）；
  ③ `--embed-fonts` 是外发跨机器保真的可选增强（默认关闭不变）。
  **嵌入搜索路径新增本机系统字体目录**（Windows/macOS/Linux）：个人电脑上已装的
  仿宋/楷体（fsType 允许嵌入）无需下载即可嵌入，实测扫描 <1s；
  `GONGWEN_EMBED_NO_SYSTEM_FONTS=1` 可排除系统目录。
  fsType 许可门不变：宋体（simsun.ttc，fsType 不可读）与方正小标宋（0x0002 Restricted）
  照旧自动跳过——字体版权判定仍由字体文件自身的许可位决定，工具不做分发授权假设。

### Fixed
- **字体嵌入许可判断纠正**：按 OpenType OS/2 `fsType` 正确识别 `0x0002`
  Restricted License，不再误嵌禁止嵌入的字体；许可不明、非法权限组合和仅位图嵌入
  均保守跳过。`0x0100` No subsetting 改为保留完整字体，不擅自子集化；Preview & Print
  字体因当前 DOCX 不施加只读保护而跳过。保留默认关闭、逐字体降级和原 DOCX 保底行为。

### Tests
- 新增不依赖商业字体文件的最小 TTF 公共回归测试，覆盖可安装/可编辑嵌入、限制嵌入、
  预览打印、未知许可、禁止子集化、仅位图和被拒绝时 DOCX 字节不变；本机另验证仓库
  “方正小标宋简”字体的 `0x0002` 拒绝路径。
- 新增系统字体目录纳入搜索范围与 `GONGWEN_EMBED_NO_SYSTEM_FONTS` 排除开关、
  同名冲突优先级（env > 项目 > 缓存 > 系统）两组回归测试；全量 **336 passed**。

## v2.30.0 (2026-12-04)

### Fixed
- **npm 包补齐预设文件**：v2.29.0 发布后发现 `package.json` 的 `files` 白名单未包含
  新增的 `personas/`、`.claude/`、`.cursor/`、`scripts/export-presets.mjs`，导致从 npm 安装
  的用户拿不到真源、subagent 与 Cursor rule（DSH 核心 persona 因在 `dsh/index.js` 内
  而不受影响）。现补齐白名单，`npm pack` 实测 137 个文件全部入包。

### Changed
- 无功能性改动，仅修复 npm 分发完整性；Python/PyPI 包内容不受影响。

## v2.29.0 (2026-12-04)

### Added
- **预设唯一真源 + 生成器**：新增 `personas/gongwen-expert.md`（语义真源：身份 / 27 文种 /
  A–E 路径判定 / 格式红线 / 命令速查 / 硬规则 / 降级）与 `personas/platform-matrix.yml`
  （各平台落点与能力级别），新增 `scripts/export-presets.mjs` 从真源一键生成
  `.claude/agents/gongwen-expert.md`、`.cursor/rules/gongwen.mdc`，并经 BEGIN/END 标记
  更新 `dsh/index.js` 的 persona 段。`--check` 模式用于 CI 校验产物与真源一致，
  从此改公文规则只改一处真源，不再逐平台手改。
- **Claude Code subagent「公文全流程处理专家」**：`.claude/agents/gongwen-expert.md`，
  用户在 Claude Code 里 `@公文专家` 或 `claude --agent gongwen-expert` 进入公文模式。
- **Cursor rule「公文全流程处理专家」**：`.cursor/rules/gongwen.mdc`，
  description + globs（`*.docx/*.md`）触发，公文场景自动命中。

### Fixed
- **DSH 预设双轨合并**：`presets/preset.yml`（公文全流程处理专家 / order 6 / 完整工具链 persona）
  与 `dsh/index.js` 运行时注册（公文写作模式 / order 5 / 精简 persona）此前是两套不一致的预设，
  用户在模式下拉里看到两个名字不同、能力不同的「公文专家」。现合并为单一真源：
  以运行时注册为准，名称统一为「公文全流程处理专家」（ID `gongwen-expert`），
  persona 整合「全流程路由（A–E）+ 专注写作」两面；`presets/` 目录仅保留元数据，
  不再单独维护 persona，杜绝双轨漂移。
- **口径漂移对齐**：`.claude-plugin/plugin.json` 与 `marketplace.json` 的版本
  2.12.0 → 2.28.0、文种 25 类 → 27 类；`presets/agent.cordis.yml` 的 25 → 27；
  README/AGENTS 中预设旧叫法「公文写作模式」统一为「公文全流程处理专家」。

### Changed
- **DSH persona 由英文改为中文**：公文场景中文提示词更贴切，且与真源保持一致，
  避免中英双语维护。预设 ID 由 `gongwen-writing` 改为 `gongwen-expert`，
  **已装旧版的用户升级后，模式下拉里会显示新名称「公文全流程处理专家」**。
- **README 精简并补「一句话安装」**：顶部新增「最省事：直接对 AI 说一句话就能装」，
  让用户把安装交给 Agent；「快速开始」收敛为最常用 5 条命令；「通过 Agent 调用」
  补 @公文专家 用法与各平台对应形态对照表（DSH=预设 / Claude Code=subagent /
  Cursor=rule / Codex=AGENTS.md / WorkBuddy=SKILL.md）。

### Verified
- 生成器幂等：`node scripts/export-presets.mjs --check` 全部 ok；产物 frontmatter 经 PyYAML 校验通过。
- 运行时 eval `_writing_preset_definition()`：id/name/order/plugins=11，persona 1796 字符，
  含 27 文种、A–E 路径、起领句规则，模板字符串反引号正确还原。
- 全量 `pytest tests/` **324 passed**；`node --check dsh/index.js` 通过。

## v2.28.0 (2026-12-04)

### Fixed
- **段内小标题与正文同字体（"（一）小标题。正文……"整段楷体）**：用户反馈生成的
  函出现"宋体/楷体"混排，二级小标题后面直接接正文，整段都是楷体，分不出哪里
  是小标题、哪里是内容。根因有三层：
  1. `md2docx_render._detect_heading_level` 把带句号后接正文的起领句
     （"（一）机构设置情况。我单位内设科室12个……"）整段判为二级标题，
     渲染时整段套楷体。现新增 `_split_leadin_sentence()`，起领句不再算整段标题，
     渲染时拆成两段 run：序次语+小标题用该层级标题字体（楷体），句号后的正文
     用正文字体（仿宋）。只拆 run 不拆段——GB/T 9704 与实务口径均要求起领句连续行文。
  2. `checker._check_heading_level` 的字体/字号检查把句号后的正文 run 也算作标题 run，
     对已正确分离的段落误报 CHK-C010。现经 `_heading_runs()` 只比对句号前的标题 run。
  3. `modifier.modify_font` / `modify_size` 按 target 整段刷字体/字号，
     FIX-C010 会把渲染层已正确分离的段落又刷回整段楷体（draft/optimize 反向覆盖）。
     现经 `_leadin_heading_runs()` 只改标题 run，正文 run 保留正文字体与字号。
- **主送机关被套成 22pt 大标题**：front matter 未提供 `# 标题` 且正文首段是主送机关
  时，`_md2docx_ensure_title` 把"市发展改革委："提成 22pt 方正小标宋居中，正文里
  出现反常的大字号行，用户感知为"字体混乱"。现在只把真正的标题段提为 title，
  跳过主送机关/称呼段候选与导语段、跳过带句末标点的正文句。
- **front matter `title:` 字段此前被读取后从未使用**：现新增
  `_md2docx_apply_frontmatter_title()`，正文无 `# 标题` 时用 front matter 的
  `title`/`doc_title` 落盘为居中二号小标宋标题。

### Changed
- **文档口径补齐起领句说明**：README/SKILL 的二级标题行注明「若写成"（一）小标题。
  正文……"的起领句，句号后正文必须回仿宋」，避免生成提示词继续产出整段楷体。

### Verified
- 正文中不再出现宋体：字体普查确认宋体仅用于页脚页码（GB/T 9704 页码四号宋体）。
- 非法定公文长文档（`_longdoc`，标题与正文同为宋体）拆分后视觉无差异，无副作用；
  法定公文（楷体小标题 + 仿宋正文）拆分后可清晰区分。
- md2docx / draft / optimize 三条路径实测：起领句均为 run0=楷体_GB2312 小标题 +
  run1=仿宋_GB2312 正文；已有整段楷体的旧文档经 `optimize --apply` 也能自动分离。
- 新增回归测试 `tests/test_leadin_heading_font_v2271.py` 11 例；全量 `pytest tests/` **324 passed**；
  pycodestyle 0 违规；pyright 错误数维持基线 29（未新增）。

## v2.27.0 (2026-12-04)

### Added
- **生成后要素完整性自检（md2docx/draft）**：函号占位（〔〕/含 X 占位）与
  答复函（含"收悉…函复"）缺完整来文字号时输出显式提示；
  `--json` 新增 `element_check` 字段，draft 链路自动继承。

### Changed
- **文档口径按文种分类统一**：README/SKILL 的 GB/T 9704 基准与 path-c C10
  「会议方案（以函发出）」改为「首行缩进2字符」；C6 党组会议汇报材料、
  非公文长文档（`_longdoc`，`heading_1.first_line_indent: 0`）保留顶格并
  加适用类别说明，不做全局替换。对应 GB/T 9704—2012 §7.3.3「每个自然段
  左空二字，回行顶格」——层次标题属正文自然段，顶格仅适用于主送机关。
- **DSH 0.2.3-alpha.2 工具更名跟进**：公文写作模式预设中的 `tool-office`
  （`@deepseek-ai/dsh-tool-office`）更名为 `tool-document`
  （`@deepseek-ai/dsh-tool-document`），README 同步；低版本宿主不受影响。
- **规则去重**：移除 `_common.yaml` 中与 FIX-C021/FIX-C034 重复的
  FIX-C022/FIX-C036（ID 与 heading_3 规则撞车），保留原有有效规则。

### Fixed
- **一级/二级标题顶格漏报修复**：`checker._check_heading_level` 的
  `first_line_indent` 检查此前只在"有缩进但值不对"时才报，`None`（完全顶格）
  静默跳过——CHK-C022/C036「一级/二级标题左空二字」对顶格标题失效。
  补 None 分支（与正文版 `_check_body` 对齐），顶格"一、二、"现在能检出。
- **顶格标题可自动修复**：检出的顶格标题由既有 FIX-C021/FIX-C034
  （`set_first_line_indent` → `heading_1`/`heading_2`，2em）自动修复。
  核对确认这两条 FIX 在 v2.26.1 已存在，真正缺口只是检查器漏报。
- **markdown 路径标题缩进按文种规则取值**：`convert_markdown._apply_heading_format`
  此前硬编码 `first_line_indent_pt=0`，optimize 的 `convert_markdown` 路径会把
  「## 一、」写成顶格；现按 `rules.heading_N.first_line_indent` 取值
  （法定公文 2em、非公文长文档 0，自动跟随基座）。
- **标题行/导语段角色误判修复**：`parser` 的 `_roles_speaker_signature`
  （短文本即署名）与 `_roles_recipient`（以冒号结尾即主送机关）会把
  「## 一、」「…现函复如下：」误判为 signature / recipient，随后 FIX-C013/C041
  把首行缩进按回 0。现排除 markdown 标题行、层次序号标题与「…如下：」结尾段。
  （此前同级「一、」「二、」一个顶格一个 2 字符的根因。）
- **letter 模板示例补一级标题**：函件示例原来只有"（具体内容）"，现补
  "一、XXX事项 / 二、XXX事项"分条示例（首行缩进 2 字符，与其他文种一致）。
- **导语段误判称呼段修复**：md2docx 导语排除词补"为做好/为进一步"等
  "为+动词"形式，并新增"…如下："结尾判定——此前"为做好安全防范工作，
  现函告如下："被误判为称呼段，左对齐且丢首行缩进。
- **md2docx 缩进补字符单位**：`w:firstLineChars=200`（首行缩进 2 字符）
  与 template/generator 管线对齐，Word 属性显示"2 字符"而非固定磅值。
- **front matter 支持 `type:` 别名**：`type: letter` 此前被静默忽略回退
  notice，现与 `doc_type` 等价。
- **验证**：新增 3 个行为锁（`test_letter_heading_indent_v2262.py`，9 passed）；
  全量 `pytest tests/ -q` **313 passed**；pycodestyle 0 违规；端到端实测
  `letter`→32pt、`technical_proposal`→0pt，函件三条生成路径与 check/optimize
  闭环均为 `firstLineChars=200`。

## v2.26.1 (2026-12-03)

### Fixed
- **字体下载源收敛到本项目 Release 附件（审计 H-2 中期项）**：`font install` 的
  下载源从外部仓库 document-ai-assistant 的 master 分支改为本项目 GitHub
  Release 附件 `gongwen-fonts.zip`——主源 `releases/latest/download`（随最新版
  更新）+ 备源固定 tag（v2.26.1，不可变锚点，随版本发布同步 bump），两级直连失败仍保留 DoH 兜底；
  包内字体落盘前照旧经 `BUILTIN_FONT_SHA256` 逐字节供应链校验（已实测
  v2.26.0 包内三字体与哈希表一致），少一处可变供应链。缓存包复用：已下载
  且含目标字体时不再重复下载，损坏自动删包重下。
- **文种数口径统一为 27**：SKILL.md frontmatter `whenToUse`（25种→27种）、
  `metadata.doc_types`（25→27），AGENTS.md 两处「25 种」——与附录一
  「27 种文种」表及 `list-types` 实际输出对齐；仓库收录描述中的
  "24 official document types" 亦源于该旧口径。

### Notes
- awesome-dsh-plugin 收录条目已更新并上线（PR #20546 已合并）：描述同步为
  27 类文种，补充 style-learn / fact checking / LLM polishing / font embedding。

## v2.26.0 (2026-12-02)

### Added（审计 P3：O9 外呼超时统一封装，M-6 闭环）
- **engine/net.py 统一网络层**：超时三级常量表——核心路径 `TIMEOUT_CORE=10s` /
  增强路径 `TIMEOUT_ENHANCED=15s` / LLM `TIMEOUT_LLM=30s`，全项目外呼唯一取值来源；
  统一 UA（`USER_AGENT` 运行时版本自报家门，替换 netcheck 里过期的 "gongwen-skill/2.8"；
  搜索引擎反爬场景保留 `BROWSER_USER_AGENT`）；
  DoH 真实 IP 解析与直连下载兜底自 `gongwen.cli.netcheck` 下沉（engine 层共用，
  CLI 层 re-export 保持向后兼容）。
- **M-6 核心修复**：auto_optimizer 的 LLM 调用超时 60s → 30s——内网无外网环境
  不再卡满一分钟才降级，与「可选增强不卡主流程」原则一致。
- fact_check（LLM 30s / web 核验 8s、10s）、ai_structure_analyzer（async 等待 30s）、
  policy 检索（12s）、字体下载（15s）全部对齐分级表。

### Refactored（审计 O7：巨型函数逐版本消化，本轮拆最大一个）
- `_run_tracked_mode` 412 行 → **58 行**编排器 + 6 个阶段子函数
  （内容批注构建 / output-tasks 输出 / 事实核验批注 / 结构焦点检查 / 统一注入 / 校验报告），
  纯代码移动，全量 301 例测试为行为锁；
  `_m` 解析模型跨阶段复用，避免二次 parse_docx。

### Fixed（审计 O6：pyright 存量 89 → 29，基线同步收紧 87 → 29）
- **真修潜藏缺陷**：content_cmds 拆分引入的 `CommentSuggestion` 漏导入
  （结构检查分支运行时潜在 NameError，基线机制当场抓出）；
  checker 的 font_name 空值入 CheckIssue（5 处）；期望值解析 None 过滤；
  doc_type None 归一；optimizer 空列表类型推断连带 8 处误报；raw None 兜底等。
- style_profile `doc` 显式注解（10 处误报归零）、doctor fm 断言收窄（9 处归零）、
  动态规则配置处定向 `pyright: ignore`（width_pct / cell_margin / 版本元组比较）。

## v2.25.0 (2026-12-02)

### Added（审计 P2 后半 + SKILL.md 渐进加载改造）
- **pyright 类型检查基线**：pyrightconfig.json（basic 模式）+ `pyright-baseline.json`
  （按文件错误数）+ `scripts/pyright_baseline_check.py`；CI 新增 Type Check job
  （pyright 固定 1.1.414）并纳入 publish 门禁——**只拦新增错误，不追究存量**；
  整改存量后本地 `--update` 收紧基线（数字只许变小）。
- **SKILL.md 渐进加载**：主文件 3180 行 → **954 行**（粗估 token 5.2 万 → 1.6 万），
  5 大块拆到 `references/` 按需读取：质量评审框架 / 路径 B 手册 / 路径 C 手册 /
  非公文类长文档 / 附录。主文件各拆分点带「执行前必须先读取」指针桩。
- `repair` 新增 references 同步（单文件/子目录两种 DSH 形态）；
  `doctor` 新增 references 同步检查项（自检 27 → 28 项）；
  `make_plugin_dist.mjs` 校验项 + npm 白名单补 `references/`。

### Refactored（P2-B：巨型函数拆分，纯代码移动，301 例测试为行为锁）
- `cmd_md2docx` 504 行 → **129 行**编排器 + 12 个阶段子函数
  （读入 / FrontMatter / 排版参数 / 主送机关 / 正文段 / 标题兜底 / 领句加粗 /
  落款插入点 / 内联落款 / 尾块组装 / 插入 / 页码）；
- `_assign_paragraph_roles` 308 行 → **34 行**编排器 + 9 个阶段子函数 + 2 个判定谓词；
- 副产品：pyright 错误 107 → **88**（拆出的函数参数显式化，类型可推断），基线同步收紧。

### Fixed
- 拆分中行为锁抓出 1 处回归（`margins` 赋值顺序），已在合并前修复；
  剩余 >150 行函数 6 个（content_cmds / app.main / optimizer 等）留待下一版本按同法消化。

## v2.24.0 (2026-12-02)

### Added（审计 P1 整改）
- **CI 依赖漏洞审计 job**：pip-audit 扫描 Python 依赖（含可选 fonttools）+ npm audit 哨兵，
  报告上传 artifact；策略上不阻塞 publish（已知暂无法升级的传递依赖漏洞不卡发布），
  但失败即 CI 全红，必须处置。
- **诊断收集器 `engine/diagnostics.py`**：静默降级统一留痕（code 稳定可分支 / message 人话 /
  detail 附加上下文），`main()` 入口按命令清场，线程安全。
- **`--json` 输出统一带 `warnings` 字段**（无事件为 `null`）：md2docx / optimize / draft 三条
  主路径覆盖，Agent/脚本调用方终于能感知"降级但成功"的静默分支——footer2 致命 bug
  长期潜伏的根因（静默失败不可观察）从此有解。
- 已埋点的静默分支：未知文种回退（`doc_type_fallback`）、页码注入失败（`page_number_inject_failed`）、
  版式配置读取失败（`layout_config_read_failed`）、补空行失败（`blank_lines_failed`）、
  字体嵌入关闭/依赖缺失/无字体/失败/部分跳过（`font_embed_*` 五种）、
  draft 子结果解析失败（`draft_optimize_parse_failed`）。

### Fixed
- `_warn_unknown_doc_type` 警告从 stdout 改走 stderr——此前会污染 `--json` 数据流，
  check/optimize 在未知文种下输出非 JSON 前缀直接破坏解析契约（存量 bug，本轮实测抓出）。
- `cmd_md2docx` 补调 `_warn_unknown_doc_type`（此前未知文种完全静默回退）。

### Changed（审计 P1-B：核心写路径异常收窄第一批）
- `cmd_optimize` 版式配置读取 `except Exception` → `(OSError, ValueError)`；
- `cmd_md2docx`/`cmd_optimize` 中确需兜底的分支标注 noqa 并说明已记入 diagnostics；
- `embed_for_output` 的 fontTools 缺失检测收窄为 `ImportError`；
- `draft` frontmatter 读取收窄为 `(OSError, UnicodeDecodeError)`、JSON 解析收窄为 `ValueError`。

### Docs / Tests
- 公共测试集 +4 例（诊断生命周期 / 开关留痕 / --json 契约 / 未知文种留痕），CI 同步执行；
- 全量 301 passed；pycodestyle 0 违规。

## v2.23.1 (2026-12-02)

> 主题：**全面审计（v2.23.0 基线）后的 P0 整改**——堵住字体供应链口子、恢复 CI 真实测试门禁、清理死代码与构建残留。附带公共最小测试集入库（`tests/public/`，13 例纯逻辑），npm / pip / 插件包体积零增量。

### Security
- **字体下载与导入增加 SHA256 供应链校验（审计 H-2）**：`font install` 下载字体后与内置已知哈希（`BUILTIN_FONT_SHA256`，来自 assets/fonts 实测，且与下载源仓库逐字节核对一致）比对，不匹配拒绝落盘；`font import` 导入**内置同名字体**时同样强校验，仿冒/损坏文件直接拒绝并给出指引（自定义字体不受影响）。下载先写 `.downloading` 临时文件、校验通过才原子改名，失败不留残留。CI Release 同步附带 `SHA256SUMS`，内网用户可离线校验字体包。实测：2.1MB 仿冒仿宋在下载与导入两条路径均被正确拒绝。

### Added
- **公共最小测试集 `tests/public/test_core_public.py`（13 例）随仓库分发**（审计 H-1）：覆盖版本一致性、ODTTF 混淆自反、`w:charset="00"` 防回归、pPr 顺序与去重、文件命名规范、规则库 YAML 完整性、示例预设脱敏守卫、**内置字体与哈希表逐字节比对**（CI 供应链自检）。全部纯逻辑（无 Word/pywin32/网络），约 3 秒跑完。完整 284 例套件仍按仓库约定仅本地运行。**体积影响：npm 包 +0 / wheel +0 / 插件 zip +0（三者白名单均不含 tests/），仅 git 仓库 +8KB**。

### Removed
- **删除死代码 `engine/core/document/ooxml_workflow.py`（审计 M-3）**：全仓无调用方，且 `extractall` 不防 Zip Slip 路径逃逸（类 CWE-22），属"休眠炸弹"——任何人将来按 docstring 示例接入外来 docx 即触发。删除后 `make_plugin_dist.mjs` 增加"死代码哨兵"（产物含此文件即构建失败）与"构建残留哨兵"（产物混入 `build/`、`*.egg-info`、`node_modules/` 即失败，审计 H-3）。
- **本地构建残留清理**：删除 `build/lib`（v2.9.0 陈旧副本，1.3MB / 524 个函数，曾污染静态分析）；两个历史 tgz 移入本地回收目录。

### Fixed
- **CI Test job 从"空转"恢复为真实执行（审计 H-1）**：此前 `tests/` 不入 git，5 个 Python 版本矩阵全部打印 skip 后"成功"——v2.23.0 的 10 个全绿 job 里 284 个测试一个都没跑。现 `tests/public/` 入库（`.gitignore` 改为 `tests/*` + 白名单放行），Test job 真实执行 13 例 × 5 个 Python 版本（3.10–3.14）；`--cov-fail-under=20` 一并移除（对最小集无意义，避免假门禁）。

### Docs
- **SKILL.md 评估（伴随整改）**：3169 行 / 171 KB / 粗估 5.2 万 token，其中路径 B+C 占 61%；核实**真实命令数为 32 个**（附录与 AGENTS.md 均写 29，缺 `layout` / `render` / `policy-search`），已修正附录标题并补全三命令行；AGENTS.md 计数同步。结构评估与瘦身建议（拆分 references / 渐进加载）记入本地审计报告《审计报告_gongwen-skill_2026-12-01.html》。

## v2.23.0 (2026-12-01)

> 主题：**把字体问题从"装上就行"做到"发出去也不散"**——新增按 ECMA-376 ODTTF 把字体子集嵌进 docx 的能力，补齐内网字体导入通道；过程中查出一个**致命的存量 bug**（带偶数页页脚的文档 Word 打不开）和两处老问题（注册表写相对路径导致 Word 看不到字体、`<w:pPr>` 子元素不合 schema 顺序）。

### Added
- **`--embed-fonts`：把字体子集嵌进 docx**（`md2docx` / `optimize` / `draft` / `template` 四个生成入口）。按 `word/fontTable.xml` 的 `<w:embedRegular>` + `fonts/fontN.odttf` + `settings.xml` 的 `embedTrueTypeFonts` 标准结构嵌入，只收录**文档实际用到的字符**——实测一篇 42 字通知，仿宋 + 楷体合计增加约 50 KB（全量嵌入需 11 MB）。收文方没装 `仿宋_GB2312`/`楷体_GB2312`/`方正小标宋简体` 也能原样显示，解决"我这正常、他那版式散了"。默认关闭，按需开启；`fonttools` 缺失时提示并跳过，不影响出文档。
- **`font import --from <目录|文件…>`**：从本地目录或字体文件导入字体到用户缓存（`<APP_DATA_DIR>/fonts`），校验 sfnt 文件头并读出中文家族名。**内网无外网时的正路**——不必再依赖从 GitHub 下载；导入后 `font install` 与 `--embed-fonts` 都能取到。字体搜索顺序：`GONGWEN_FONTS_DIR` 环境变量 → 项目 `assets/fonts/` → 用户缓存目录。
- **CI Release 附带 `gongwen-fonts.zip`**：字体不进 pip/npm 包（11 MB 体积），但内网用户没有外网也装不上，故在 Release 附一份字体压缩包，下载解压后 `font import --from <解压目录>` 即可。
- **`pip install "gongwen-skill[embed]"`** 可选依赖（`fonttools>=4.40`）；另补 `[dev]`（pytest + pycodestyle），与 CI 门禁对齐。
- **`scripts/make_plugin_dist.mjs`**（`npm run dist`）：把 DSH 插件副本的构建固化下来——读 `package.json` 的 `files` 白名单 → `git archive` → 单独补 `assets/`（`.gitattributes` 里 `assets/ export-ignore`，不补就只有 2 MB、缺字体）→ 逐项校验关键文件与字体/规则数量 → 可选打 zip。此前靠手工 `cp -r`，漏一次就是"发布出去才发现字体没了"。

### Fixed
- **`font install` 写注册表写成相对文件名，Word 看不见字体**：值写成 `仿宋_GB2312.ttf` 时，注册表有条目、文件也在用户字体目录，但 Word 的 `FontNames` 里根本没有该字体（实测改为绝对路径后立刻出现）→ 公文照旧回退宋体。现统一写绝对路径，并在 `install` 时**自检修复历史条目**（打印"旧版写成相对路径，已改为绝对路径"）。
- **【致命】偶数页页脚没在 `[Content_Types].xml` 注册，带页码的成品 Word 直接打不开**：`_inject_even_page_footer_direct` 会写入 `word/footer2.xml`，但没有登记对应的 `<Override PartName="/word/footer2.xml" ... footer+xml>`，OPC 包因此非法——Word 报「文件可能已经损坏」拒绝打开。**单右双左（奇偶页）正是 GB/T 9704 的默认页码排版**，所以 `md2docx`、`draft`、`optimize --layout` 的产物都会命中。实测（隔离实验）：同一文档只补这一条 Override 即可正常打开；把它删掉立刻复现损坏。已修，并加回归测试锁住"每个 footer 部件都必须在 Content_Types 中声明"。
- **`<w:pPr>` 子元素按 ECMA-376 顺序规范化**：页脚写成 `<w:jc/>` 在 `<w:ind/>` 之前、版记写成 `<w:ind/>` 在 `<w:pBdr/>` 之前、正文写成 `<w:jc/>` 在 `<w:spacing/>` 之后——`w:pPr` 在 schema 里是有序序列。新增 `engine/core/document/_ppr.py`，按序插入并去重，覆盖页脚、页码、版头红线、版记分隔线、正文段落属性共 16 处 `append`。说明：隔离实验显示当前 Word 版本对错序是容忍的（把顺序改回旧写法仍能打开），所以修的是**规范符合性**（WPS/其他 Word 版本可能不容忍），真正导致打不开的是上一条 Content_Types 缺失。
- **字体嵌入的两个隐蔽坑**（写进代码注释防复踩）：① 子集化必须保留 `name` 表的**中文语言记录**（fontTools 默认只留 `0x0409` 英文，中文家族名丢失后 `w:font w:name` 与字体内部名对不上，Word 宁可用回退字体）；② `w:charset` **必须写 `00`**，写 `86`（GB2312）反而让 Word 认为"本机没有这个 GB2312 字体"而放弃嵌入（表现为中文回退宋体、数字回退 MingLiU-ExtB）。

### Rollback
- **三个应急开关（环境变量，秒级生效、不换版本）**：`GONGWEN_EMBED_FONTS=off` 全局关闭字体嵌入；`GONGWEN_PPR_LEGACY=1` 段落属性退回 v2.22 的追加顺序；`GONGWEN_FONT_REG_LEGACY=1` 恢复旧的相对路径注册表写法。开关只影响当前进程（DSH 插件需在启动宿主前设置）。
- **完整回退手册见 [ROLLBACK.md](ROLLBACK.md)**：改动爆炸半径表、P0/P1/P2 触发条件、L0 开关 / L1 版本回退（pip·npm·源码·插件副本）/ L2 撤回发布（Release·npm deprecate·PyPI 不可撤回的处置）、回退后验证清单、定位问题的三条命令、对症下药矩阵。
- **验证脚本**：`python tests/manual_word_e2e_v223.py` 一条命令跑 11 个场景（md2docx / optimize+layout / template 公文 / 长文档骨架 / draft / 重复嵌入，各含嵌入与不嵌入两组），逐项检查「Word 能打开 + odttf 数量 + PDF 字体名无 MingLiU 回退 + 页数一致」，回退前后都用它做对比基线（`tests/` 按仓库约定不入分发包，pip / npm 用户改用 `ROLLBACK.md` 第 4 节的「人工打开验证」三步，判据等价）。

### Changed
- **`font install` 已装字体直接跳过**：不再无谓复制文件、不碰注册表，也不再把 3 次网络请求（每次 60 s）浪费在已装字体上。
- **字体下载超时 60 s → 15 s**（DoH 兜底同样 15 s）：字体是可选增强项，内网无外网时不该让一条命令卡几分钟。
- `font list` / `font check` 会显示字体文件的**实际来源路径**（项目内置 / 导入缓存），失败提示补上 `font import` 的用法。

## v2.22.2 (2026-12-01)

> 主题：**修掉一个只在安装后才暴露的死链**——版式预设示例原先放在 `docs/`，而 `docs/` 既不在 npm 的 `files` 白名单、也不在 wheel 里，按文档给出的路径去拿文件的用户一定扑空。

### Fixed
- **版式预设示例迁到 `etc/redheader_sample.json`**：`etc/` 同时被 `package.json` 的 `files` 与 pyproject 的 `etc = ["*.json"]` 覆盖，**pip 装、npm 装、git clone 三种形态都能拿到同一份文件**。`SKILL.md` 的「单位版式」说明与 `rules/official/letter.yaml` 的注释同步改指 `etc/`；`CHANGELOG` 里 v2.18.0 的对应条目也改为当前路径，避免历史描述继续指向死链。
- **回归测试跟随迁移**：示例预设的脱敏断言改为校验 `etc/` 下的文件，顺带把「真实机关代字/届次活动名不得出现」固化为防回归项——防止以后有人再往示例里填真实信息。

### Changed
- 无 API、无 CLI 参数、无规则数值变更；升级后行为与 v2.22.1 完全一致。

## v2.22.1 (2026-12-01)

> 主题：**公开仓库脱敏**——把研究阶段带进仓库的真实机关名、文号、本地路径与内部编号统统换成占位示例；顺带修掉版记日期重复追加"印发"的缺陷。

### Security
- **版式预设改为脱敏示例**：原单位专用预设更名为 `etc/redheader_sample.json`（放在 `etc/` 而非 `docs/`，这样 pip 包与 npm 包用户都能拿到——`docs/` 不在分发包内，原先的引用对已安装用户是死链），机关名、发文字号、抄送范围、印发机关、印发日期全部换成 `XX省人民政府办公厅` / `X政办发〔2026〕1号` 一类占位；版式参数（字号、字间距、行距、字符缩放）作为可复用的实测统计值保留。文件内附用法说明：复制后只改机关名与文号即可。
- **规则库来源注释泛化**：`rules/official/` 下 `_common.yaml` / `_longdoc.yaml` / `guideline.yaml` / `implementation_plan.yaml` / `technical_proposal.yaml` / `letter.yaml` / `news.yaml` 中的真实文号、真实机关全称、`F:\…` 本地绝对路径、真实会议名称与人物姓名，统一改为「带文号定稿实测」「某单位…系列数十份」这类不含可识别信息的表述；规则数值与检查逻辑一律不变。
- **代码注释同步泛化**：`engine/` 与 `gongwen/` 下十余处注释里的真实文号、单位代字、内部文档编号一并替换为通用占位。
- **骨架模板元数据**：`assets/templates/` 三个 .docx 内的文档编号同步改为 `DEMO-ITS-S-001`（其余样式与正文骨架不变，zip 结构校验通过）。
- **`CHK-GL` 引用文件检查不再硬编码省份代字**：原正则写死 `湘…〔年〕` 形态，现放宽为「中文代字 + 年份括号」（`[\u4e00-\u9fff]{1,6}[〔【(]\d{4}[〕】)]`），各省地方文件号都能识别。

### Fixed
- **版记印发日期重复后缀**：`print_date` 传入已带"印发"/"印"的整行文本时（如"2026年1月15日印发"），旧版无条件再拼一次，输出"2026年1月15日印发印发"。现按结尾判断，已有后缀就不再追加；文档内说明 `print_date` 只写日期亦可。

## v2.22.0 (2026-12-01)

> 主题：**版头/版记进设置页，配一次不再逐篇询问**——新增 `layout` 命令与「文档样式配置」的版头/版记/落款分组，生成后按开关自动注入。

### Added
- **`layout` 命令（一次注入版头+版记，可选页码）**：`python -m gongwen layout 文件.docx` 默认从 `~/.gongwen-skill/dsh-config.json` 的 `layout` 段读取发文机关标志 / 发文字号 / 签发人 / 抄送 / 印发机关 / 印发日期，配过一次后不必再传参数。支持 `-o`、`--no-header` / `--no-footer` 单项跳过、`--page-number`（含 `--page-format/--page-font/--page-size/--page-align`）、`--no-settings` 纯命令行模式、`--json` 结构化摘要。**单项注入失败只进 stderr 警告、退出码仍为 0**——版式问题不该阻断出文；命令行显式参数始终优先于设置值。
- **DSH 设置面板补全字段（5 → 18 项）**：新增「版头 / 版记 / 落款 / 注入行为」四个分组共 11 项——发文机关标志、发文字号、签发人、抄送机关、印发机关、印发日期、落款单位、成文日期，外加「生成后自动注入版头/版记」总开关；同时把 `output.overwrite` / `output.keep_backup` 补上渲染（此前只在 Host schema 里声明、界面上看不到）。字段表改为分组声明（`GROUPS`），新增字段只需在配置与分组里各加一行。
- **生成后自动注入**：`layout.auto_inject` 打开时，生成类命令（`template` / `md2docx` / `draft` / `generate`）**只要显式给了 `-o`**，桥接层就调用 `layout` 自动补齐版头/版记，并在结果里返回 `layout` 或 `layout_warning`（失败仅告警）。未给 `-o` 时不做路径猜测，只回一行 `layout_hint` 说明原因——默认文件名由 CLI 内部按日期拼出，猜测失败会把版头注入到别的文件。
- **落款单位/成文日期默认值**：`md2docx` / `draft` 未显式传 `--signer` / `--date` 时，自动套用设置页的 `layout.signature`。
- **AI 工作指引同步**：系统提示里明确「版头/版记/落款已配置时不要再向用户逐项询问」，从源头止住重复提问。

### Fixed
- **工具自己注入的版头/版记过不了自己的检查**（既有缺陷，`header`/`footer` 命令同样受影响）：一条 0 问题的公文经 `header` + `footer` 注入后凭空长出 **5 条 P1**，注入后必须再跑一次 `optimize` 才能清零。三处根因均已修复，注入前后问题数持平：
  - **发文字号识别**：`_DOC_NUMBER_RE` 要求整段以"号"结尾、且机关代字只接受汉字，实际排布是 `XX〔2026〕1号⇥签发人：张三`（上行文）与 `XX` 这类字母代字——整段被当正文，套上首行缩进/对齐检查。现接受字母代字与同行签发人。
  - **印发行识别**：`_IMPRINT_LINE_RE` 只认"…日印"，而工具注入的是"…日印发"，同样被当正文报缩进/行距。现两种写法都认。
  - **制表符 run 误判字体缺失**：`CHK-C028`（抄送机关格式）遍历所有 run，版记"印发机关⇥印发日期"之间的空制表符 run 没有字体 → 判 `font_name is None`。现跳过空白 run。
- **README 关于设置面板的描述失真**：「完整排版参数（39 字段），与设置面板一一对应」与实际不符——面板只渲染了 5 项，正文/标题字体行距等 39 项一直只能编辑配置文件。改为「配置文件 52 项 / 设置面板 18 项」并分别说明。

## v2.21.2 (2026-11-30)

> 主题：**文种识别补上「标题区」这一级**——文件名是"扫描件001"这类中性名时，不再只能靠结构特征猜，改从封面大标题取文种。

### Fixed
- **文件名不含文种关键词时长文档子类型无法区分**：`detect_doc_type` 原先只有「文件名关键词 → 结构特征」两级，文件名一旦中性（`扫描件001.docx`、`20261130.docx`、`材料.docx`），文种只写在封面大标题里就取不到，只能落到结构特征判成 `technical_proposal`——同内容的实施方案骨架因此拿错规则，实测 **43 条假问题**。现新增**标题区关键词**一级（取前 5 个非空段落，即封面/大标题所在区，匹配同一张 `filename_keywords` 表），优先级变为：
  `显式 -t` > `文件名关键词` > `标题区关键词` > `结构特征` > `默认 notice`。
  - 只看标题区、**不扫正文**：方案正文写「按上级通知要求报送请示材料」不会把文种带成 `notice`（已加用例锁定）。
  - 文件名与标题冲突时以文件名为准（文件名是用户主动命名，信号更强）。
  - 关键词命中仍是长文档专属文种（`technical_proposal`/`guideline`/`implementation_plan`）时，结构特征只确认、不改写类型，行为与 v2.21.1 一致。
  - 识别来源随之细化：`文件名含「X」推断` / `文档标题含「X」推断`，可据此判断是否需要显式 `-t` 覆盖。

### Changed
- `README.md`、`SKILL.md` 的文种识别说明同步为三级降级链路（含"为什么不扫正文"的理由）。

## v2.21.1 (2026-11-30)

> 主题：**发布条件修复**——长文档 optimize 往返不再损坏文档（样式错位 / 页码丢失），文种识别闭环，对外文档与默认值除污。

### Fixed（发布级：优化往返 / 文种识别 / 默认值）
- **`optimize` 把样式贴到隔壁段落**：`generator._replace_paragraphs` 按「模型序号 i → 源 body 第 i 个 `<w:p>`」配对，而空行清理 `remove_extra_blank_lines` 会改变段落数量，于是 `model[i]` 与 `src_p[i]` 错位、源元素的 `w:pPr`（pStyle/编号/缩进）被配给别的段落——生成器本身不重写 pStyle，样式完全靠源元素承载。实测：一条 **0 问题**的实施方案骨架经 `optimize` 后长出 **11 条 P1**（一级标题全变正文、目录失标题、正文变标题）。修法：解析时记录 `Paragraph.src_index`（源文档原始序号，`exclude=True` 不进 JSON），生成器新增 `_pick_source_paragraph` 按 `src_index` 配对并防重复占用；空行/落款等新插入段落新建元素并继承邻近段落的 `pPr`（剔除 `pageBreakBefore`）。修复后三条长文档骨架往返均为 **0 → 0**（技术方案原本那条 P2 见下方 Removed，已按用户要求去掉）。
- **`set_page_number` 给所有节写页码**：`fixer._apply_fix_set_page_number` 遍历全部 footer 无条件写入，把「封面 / 修订记录 / 目录」三节**故意留空的页脚**也印上 `- 1 -`。改为只写已有内容的页脚，全部为空时才全写（普通公文单节行为不变）。
- **页码域残留导致新旧页码叠加**：`generator._update_hf_list` 原先只删 `para.runs`，而 PAGE 域常为 `<w:fldSimple>` 或 `fldChar`/`instrText` 组合，内层 `w:r` 不是段落直接子元素 → 旧域残留，页脚出现 `1- 1 -`。新增 `_clear_hf_paragraph`：清文本 run、`fldSimple`、`hyperlink`，保留 `pPr` 与含 `drawing`/`pict` 的 run（不动页眉 logo）。
- **页码字号被写死 14pt**：`_add_page_number_field` 恒用 GB/T 9704 的 14pt，而导则 / 技术方案页码是五号（10.5pt）→ 工具自己生成的文档过不了自己声明的 `CHK-LD056`。改为沿用页脚段落自身 run 的字体/字号，取不到才退回常量。
- **页码域在往返中退化为静态文字**：模型页脚文本若不含 `{PAGE}`（如「第  页」），生成时就写成静态文本，再次解析 `has_page_number` 变 False → 动态页码丢失、`CHK-HEUR-004` 误报「未检测到页码」。`_add_page_number_field` 现会在缺占位符时补齐（`第 N 页` → `第 {PAGE} 页`），保证多轮往返幂等。
- **页码字号检查量到域控制符**：`_check_page_number` 遍历 `para.runs` 时未跳过不可见的 `fldChar` / `instrText` run，解析层样式兜底把正文字号（16pt）填进去 → 页码字号被误判。改为只校验**有文字的 run**。
- **`implementation_plan` 自动识别被降级**：`detect_doc_type` 的「结构复核」分支把已命中的长文档专属文种一律改写成 `guideline` / `technical_proposal`。实施方案自带 `skeleton.sections`（封面+修订记录+目录+8 章），生成的正是长文档结构，降级后拿技术方案规则查自己的骨架，实测 **44 条假问题**（P1:14 / P2:30），而 `-t implementation_plan` 是 0。改为：命中 `_LONGDOC_TYPES` 时只确认结构、不改写类型。新增 `test_skeleton_roundtrip_detects_own_type` 锁死「模板生成 → 自动识别 → 回到同一文种」闭环。
- **默认值泄漏私有项目信息**：`skeleton_builder._PLACEHOLDER` 把作者本单位的项目名与文档编号写死为默认值，任何未传 `--project` / `--doc-no` 的用户都会在封面上印出该名称。改为中性占位（`XX项目` / `XX-XXX-001` / `XX单位`），CLI help 同步。**文档编号校验正则**同时放宽：原 `[A-Z]{2,8}(?:-[A-Z]{2,8}){2,4}-\d{3}` 不接受数字段，`GW-2026-001`、`XX-XXX-001` 这类常见编号全部漏判，现允许段内数字并要求字母开头；`suggested_fix` 去掉写死的前缀示例。

### Fixed（文档与配置一致性）
- **README / SKILL.md 表格未闭合导致错误标题渲染**：`README.md`「按需给出具体命令」表格第 3 行（`生成标准模板`）缺结尾 `|`，且把多行长文档命令塞进同一单元格，Markdown 解析器在此截断表格，其后 `# 长文档：技术方案...` 注释被当成顶层标题渲染成一个突兀的大标题（用户反馈的「不合时宜的显示」）。改为表格只保留 9 行标准命令，长文档说明移至表外正文 + 独立 bash 代码块，并显式注明 `_longdoc` 与 `_common` 是**两套互不继承的体系**。`SKILL.md` 第 45 行 `dialogue-only` 行同类未闭合，一并补齐。
- **设置面板「默认公文类型」下拉缺 2 个文种**：`dsh/client.js` 的 `DOC_TYPES` 只有 25 项，缺 `guideline`（导则）与 `implementation_plan`（实施方案），与该处注释「与 `rules/official/*.yaml` 及 `list-types` 输出一致」不符。补齐后 **27 ↔ 27 一一对应**（已脚本校验：无缺、无多）。
- **文种数量提法不一致**：README 支持列表「25 种」、`SKILL.md` `list-types` 说明「25 种」、README 资源库「`rules/official/*.yaml`（25 个文件）」均为旧值。统一为 **27 种文种**（规则库 29 个 YAML = 27 种类型 + `_common` / `_longdoc` 两个基座），长文档三类（技术方案 / 实施方案 / 导则）单独成行标注。

### Added
- `tests/test_optimize_roundtrip_v2211.py`（7 项）：空行清理后样式归属不变、往返问题数不增加、页码字号保持五号体系；`tests/test_non_gongwen_base_v220.py` 新增骨架往返识别用例。
- **运行来源可自查**：`--version` 现在同时打印实际加载的包路径；`doctor` 新增诊断项「运行来源」，列出源码/已安装副本及各自版本，发现旧副本抢占时给 WARN 并要求 `pip install -e .` 或卸载。CLI 在「仓库源码就在旁边、却运行了别处副本」时向 stderr 打一次性提示（`GONGWEN_NO_ENV_WARN=1` 可关闭）。README 新增「确认你跑的是哪一份」小节。
  - 背景：`python -m gongwen` 只把**当前目录**加入模块搜索路径，在项目根目录跑用源码、换到子目录跑就静默回落到 site-packages，典型症状是「文档里的参数不存在（`unrecognized arguments`）」，而报错完全不提版本问题。
- `tests/test_runtime_source_v2211.py`（3 项）：`--version` 带包路径、doctor 运行来源项、仓库根下不产生提示。

### Removed
- **`CHK-TP202`「方案对比检查」**：`technical_proposal` 不再要求「对关键技术路线作多方案对比与选型说明」（用户按实际编写习惯确认不需要）。该规则此前会在无对比章节的正文上报 P2，属提示性误报；移除后技术方案骨架 `check` 由 1 条 P2 降为 **0**。`content.alternatives` 的关键词映射保留在检查器里，自定义规则仍可引用该字段。

## v2.21.0 (2026-11-30)

> 主题：**解析层性能优化**（纯 Python 算法级，零新依赖、零平台分支、不改检查结论）。

### Changed（性能）
- **表格解析改 XML 直读**（`parser._parse_table` + 新增 `_read_tc_props`）：
  弃用 `row.cells`（每行重建整张网格、需回溯 vMerge）与 `cell.text`（二次遍历 run），
  改为遍历 `w:tr`/`w:tc` 直读 `gridSpan`/`vMerge`/`shd`/`vAlign`，文本由已解析段落拼接。
  语义等价：横合并只出一次（col 取起始网格列）、纵合并续接格跳过（等价于原 `seen_cells` 去重）。
  300 页样例实测这两项原合计 3.2s（占表格解析 44%），直读同批表格仅 0.01s。
- **段落格式改直读 `w:pPr`**（`parse_paragraph_format`）：原实现逐属性走
  `para.alignment` / `pf.line_spacing` / `pf.left_indent`，每次访问都经 `get_child_element`（内部 xpath，
  每次重建命名空间字典）。改为一次定位 `w:pPr` 后直读 `w:jc`/`w:spacing`/`w:ind`，
  行距三态与字符单位缩进规则逐条对齐旧实现。新增 `read_page_break()` 供段前分页复用同一 `pPr`。
- **段落文本与 run 文本只算一遍**（新增 `paragraph_text()` / `run_text()`）：
  原先 `para.text` 内部遍历一遍全部 run，`parse_run` 又各自再算一次 `run.text`，
  同一份文本算两遍（样例 3.5s，占解析 29%）。现按 document order 一次聚合，
  并把每个 `w:r` 的文本缓存给 `parse_run` 复用；超链接（`w:hyperlink`）语义保持不变。
- **热路径 OOXML 标签常量化**：`qn()` 每次都要拼命名空间字符串（实测 63 万次调用 0.86s），
  改为模块级 `_W_*` 常量；`_parse_paragraph` 中 `w:pPr` 只定位一次，供样式查表/段格式/分页三处复用。
- **文种识别不再二次解析文档**（`detect_doc_type(..., model=)`）：`_doc_evidence` 可直接复用调用方
  已解析的模型，`check`/`optimize`/`review` 已接线；关键词表改为「文本预筛再 YAML 解析」
  （29 个规则文件仅 3 个声明 `filename_keywords`，全量 `safe_load` 约 230ms → 只解析命中文件）。
- **检查层单次派生结果缓存**（`check_document` 内 `_check_cache`）：目录位置（`_front_matter_end`）
  与正文段列表/小标题判定在 5 条正文规则间复用，原先每条规则都重扫 1 万段、重跑 3.5 万次小标题判定。
  作用域限于单次调用，不跨文档累积。

### Added（测试）
- `tests/test_parser_fastpath_equiv.py`（9 项）：把**旧实现原样保留为参考实现**，逐 run / 逐段 /
  逐单元格做等价性断言，覆盖制表符/软回车/换行/分页符/不间断连字符、超链接、行距三态、
  字符单位缩进、段前分页、横向与纵向合并单元格、底纹与垂直对齐。
- 锁定一处**既有检查盲区**的测试 `test_auto_line_spacing_quirk_is_preserved`：
  python-docx 把 `auto + line=240/360/480` 特判成 SINGLE/1.5/DOUBLE，旧实现只比对
  MULTIPLE/EXACTLY/AT_LEAST，导致单倍/1.5 倍/双倍行距被判为「未设置行距」。
  本次为「不改检查结论」保持逐字等价，修正留作独立缺陷修复（须重跑全部文种基线）。

### 实测（本机 Windows / CPython 3.14，37MB / 300 页 / 10089 段 / 95 表）

| 指标 | v2.20 | v2.21 | 变化 |
|:--|--:|--:|:--|
| `parse_docx` | 16.3s | **7.4s** | 2.2× |
| `check_document` | ~300ms | **~220ms** | 1.4× |
| 文种识别 | ~250ms | **~50ms** | 5× |
| `gongwen check` 端到端 | 19.0s | **9.4s** | 2.0× |
| 290 段 / 8 表导则 | — | 0.5s | — |
| 10 段通知 | — | 28ms | — |
| 峰值内存 / 模型常驻 | 171MB / 125.7MB | 169MB / 123.7MB | 持平 |

> 检查结论不变：同一样例仍为 76 个问题（P0:1 / P1:9 / P2:66）。
> 优化手段全部为纯 Python 算法级（无 C 扩展、无多进程、无平台 API），
> Windows / macOS / Linux 行为一致；依赖仍为 python-docx / pydantic / pyyaml 三个纯 Python 包。

## v2.20.0 (2026-11-30)

### Added
- **非公文类独立基座 `rules/official/_longdoc.yaml`**：技术方案/导则不再继承公文 `_common.yaml`，
  从机制上脱离 GB/T 9704 适用范围（不再"继承公文再逐项停用"打补丁）。基座含页面/标题/正文/表格/题注/页码
  配置段与 `CHK-LD001~063`、`FIX-LD001~055` 全套规则；默认值取自本机定稿实测
  （数百份候选去重后 8 门类抽样 28 份 + 某单位"指南/运行手册"系列数十份）：
  A4、边距 2.54/3.18、正文宋体 12pt、1.5 倍行距、章节式题注、`heading_scheme: tech`。
- **规则继承机制 `extends:`**（`manager._resolve_extends` + `_load_merged_uncached`）：
  文种文件顶层声明 `extends: _longdoc` 或 `_common`，加载时按 user > custom > official 解析基座；
  实现层未提供同基座时回退 `_common`，旧文种（未声明）行为完全不变。
- **检查器通用化（去掉文种分支）**：
  - 启发式检查（多余空格/多余空行/必须有页码）改为 `heuristics:` 规则开关，公文基座默认全开、长文档基座按需关闭；
  - 删除 `speech/host_speech` 的硬编码跳过（改为规则 `disabled_checks: [CHK-C030]`）；
  - `content.*` 检查支持规则自带 `keywords:` 词表，文种要素词不再写死在代码里。
- **`expected` 支持"允许值集合"**：字号/行距/字体/对齐可写列表（如 `[12pt, 10.5pt, 14pt]`），
  命中任一即通过（`_parse_expected_values` / `_match_any` / `_fmt_expected`），修复建议显示为"12pt 或 10.5pt 或 14pt"；
  覆盖正文、各级标题、表格表头/表体字号、表线粗细。
- **前置要素"存在才管"（`optional: true`）**：长文档缺封面/目录/修订记录不再报错；
  一旦文档已采用前置区（有目录或修订记录等标记），仍按完整集检查，避免"半套前置区"。
- **文种自动识别双通道**（`helpers.detect_doc_type`）：规则文件 `filename_keywords` 声明关键词（长词优先）
  + 结构特征判定（目录/修订记录、`1.1` 多级编号、无主送机关与落款、篇幅）；"方案"家族命中关键词但结构为长文档时
  自动纠正为 `technical_proposal`；显式 `-t` 始终最优先。
- **新增回归测试 `tests/test_non_gongwen_base_v220.py`（22 项）**：基座隔离、extends 解析、允许值集合、
  前置要素 optional、启发式开关、文种识别（含公文/长文档两种"实施方案"）。

### Changed
- `technical_proposal.yaml` / `guideline.yaml` 重写为"基座 + 差异"：只保留章节骨架、内容要素、题注与可选项；
  正文默认小四 12pt（原 10.5pt），标题 16/14/12pt（原 14/12/12pt），与 1225 定稿实测一致。
- `implementation_plan.yaml` 显式声明 `extends: _common`（公文体方案，仍走 GB/T 9704）。
- 正文字体检查只看含中文的 run（数字/英文用 Times New Roman 属常规，不再算"字体不统一"）。
- 正文检查排除 Word 标题样式段落（`Heading N` / `标题 N`）与图表题注——长文档里表格行/未套样式小标题此前被误报。
- 长文档可选 `body.exclude_subheadings: true`：短句、无句末标点、加粗或大于正文的"小标题"不按正文检查。
- 检查器顺带修复 `_check_paragraph_type_field` 未接收 `em_base` 导致的 `NameError`（attachment/recipient 等含 em 期望值时必现）。
- 三个骨架模板按新基座重新生成：技术方案（11 章）/实施方案（8 章）/导则（8 章），自检 0 P0、技术方案仅 1 条 P2 内容建议。
- 版本号同步至 2.20.0（pyproject / `gongwen/__init__.py` / `_legacy.py` / package.json / dsh / usage-prompts）。

### 实测效果（同一批定稿复测）
- 1225 信息技术服务方案：125 项（P0 23）→ **76 项（P0 1、P1 9、P2 66）**；剩余 P0 为 Letter 纸（真实问题），
  P1 为真实混排（仿宋/微软雅黑、沿用 20pt 行距）。
- 场馆信息技术指南（76 份系列抽样 3 份）：**0 P0 / 0 P1**，仅 46~53 条 P2 建议。

## v2.19.0 (2026-11-30)

### Added
- **非公文类长文档文种（技术方案 / 实施方案 / 导则）**：依据本机定稿与单位规范反推排版与写作规则，
  新增 `rules/official/technical_proposal.yaml`（重写）、`implementation_plan.yaml`、`guideline.yaml`。
  依据文档（均为内部定稿，不便公开，此处只记特征）：单位《项目技术文档格式规范》、
  `…信息技术服务方案.docx`（12 章三级大纲）、`…项目综合演练实施方案.docx`、
  `…场馆信息化建设导则`及其印发通知、`…信息技术指南（V1.0）.docx`。
- **骨架模板生成器（`engine/skeleton_builder.py`）**：按规则 `skeleton.sections` 生成可复用长文档骨架——
  封面（文档编号/项目名称/文档名称/编制单位/日期，空行 3/4/6 控制间距）→ 版本及发布时间 + 修订记录表 →
  TOC 域目录（不超三级）→ 第1章…第N章 + 编写提示 → 附录A；正文节页脚"第 X 页"（PAGE 域），
  封面/目录/修订页不显示页码。`gongwen template <type>` 自动走骨架路径，新增
  `--doc-title/--project/--doc-no/--unit/--version/--no-hints`。三个文种骨架自检均为 0 个 P0。
- **技术文档编号体系识别（`parser.py`）**：新增 `第1章/第一章`、`1.1`、`1.1.1`、`1.1.1.1`、`1 概述`
  → 1/2/3/4 级标题；`1.`（公文三级）仍为三级；`1.5倍`、`3.5%`、`5 年规划` 等数值表达不误判。
- **新增检查字段**：`structure.sections`（章节骨架完整性，支持"实施内容|实施范围"同义写法）、
  `caption.table|figure`（题注编号体系统一/顺序连续性/字号/对齐）、
  `front_matter.cover|toc|revision|doc_number|references`（封面要素/目录/修订记录/文档编号/引用文件）。
- **规则级 `heading_scheme` 与 `disabled_checks`**：`heading_scheme: tech` 时公文式序号（一、/（一）/1./（1））
  视为章下小节，不参与一二级标题字号比对；`disabled_checks` 按文种停用公文专有检查（主送机关、抄送、落款、首句加粗、多余空行等）。

### Fixed
- **样式继承解析（`parser._style_props`）**：改为沿 `basedOn` 链从 `styles.xml` 读取，取 `w:eastAsia` 中文字体而非 `w:ascii`，
  修复 `Length(x, 0)` 构造抛异常导致的首行缩进读取失败、`Heading 1`/正文继承字体恒为 `None` 被误报"字体不符"的问题。
- **em 缩进基准随正文字号**：`2em` 原来固定按 16pt 折算（35pt 缩进对五号正文），改为按 `body.size` 折算
  （技术文档 2 字符 = 21pt）；检查器与修复器（`parse_indent(value, em_base)`）同步。
- **封面区不再误报正文格式**：目录之前的段落（封面/修订记录）不参与 `body.*` 检查；
  封面"文档编号/版本号/编制单位/编制日期"识别为 `doc_number` / `notes` 角色，不再被当成公文大标题；
  居中的小四 `Heading 1`（目录、附录A）不再被"居中短文本"规则压成 0 级大标题。
- 图表题注（"表3.1.1-1 …"）不再被"黑体=一级标题"启发式误判为一级标题。
- 修复 `checker._check_header_field` 定义行与 docstring 合并导致的 `SyntaxError`；修复修订记录表检测把
  `Table.rows`（int）当二维数组遍历的 `TypeError`。
- 非公文长文档不做公文式首句加粗、不插入公文式空行（`blank_line_rules` 全 0）。

## v2.18.0 (2026-11-30)

### Added
- **样式学习引擎扩展（`engine/style_profile.py`）**：依据多份带文号定稿实测，新增学习维度——
  表格（六边表线/表头表体字体字号/表头重复/垂直居中/表宽百分比/单元格边距/底色）、红头（字号/颜色/字符缩放/字间距/行距）、
  发文字号（字体/字号/行距）、页码（页脚 PAGE 域字体字号与"— n —"格式）、版记行；生成的 YAML 附带 `source` / `learned_at` / `author`
  溯源信息与 `layout_preset`（可直接作 `--layout` 版式参数）。修复 `<w:b w:val="0"/>` 被误学为加粗。
- **版头注入参数化（`inject_header`）**：`size` / `color` / `char_scale` / `letter_spacing_pt` / `line_spacing_pt` /
  `doc_number_line_spacing_pt` / `blank_lines` / `font` / `border_color`；超长机关名未指定 `char_scale` 时按版心自动横向压缩保持一行。
  新增版式预设文件（现位于 `etc/redheader_sample.json`）；`rules/official/letter.yaml` 增加 `layout_preset` 说明段。
- **朗读件大字号贯通（用户要求：领导发言稿字体大一点，其他文种按常规）**：
  - 文件名类型识别新增「发言稿 / 发言 / 讲话 / 致辞 / 演讲稿 → speech」「主持稿 → host_speech」（此前"XX在XX会议上的发言"会落到默认 notice 的 16pt）；
  - `host_speech.yaml` 补一级/二级议程标题 18pt（避免继承 16pt 与正文不一）；speech / host_speech 称呼段 18pt；
  - `md2docx`（Markdown 初稿）路径：修复 Front Matter `doc_type` 在规则加载后才解析、被静默忽略的缺陷；字号/行距/落款字体/署名日期对齐全部改取规则；
    Markdown 转换器（`convert_markdown(model, rules)`）标题/各级标题/表格字号改取规则（旧值写死 16/22pt、表头 12pt 加粗）；
    表格渲染按规则写表线/表头重复/垂直居中/表宽；行距回退值 33 → 30 磅，标题行距随层级取规则（讲话稿标题 35pt）。
- **模板生成器（`template_builder`）**：标题配置改读合并后的 `doc_title`（旧代码读 `title` 永远取不到 → 所有文种标题固定 22pt）；
  正文行距、首行缩进（em 随字号换算）、署名/日期/称呼均跟随规则；"一、/（一）/1."占位行按各级标题样式；新增讲话稿/主持词模板内容；
  修复"现将有关事项通知如下："这类导语段被当称呼行丢失首行缩进。
- **注册单位专用版式模板**：`~/.gongwen-skill/user_rules/` 下的单位通知/函模板（由定稿学习生成，`optimize 文件.docx -t <模板名>`）；
  实测可按该模板把一份带文号定稿的检查项从 20 项降到 17 项。

### Changed
- 表格规范（`_common.yaml` CHK-C051~C063 / FIX-C055 同步）：0.5 磅黑色**实线**（旧"虚线"为误用）、表头**不加粗不填色**、表头黑体四号 / 表体仿宋四号、
  单元格左右边距 108twips、垂直居中、首行跨页重复、表宽占版心 100%；检查器/修复器/生成器/解析器同步支持 border / valign / header_repeat / width_pct。
- 正文及各级标题行距统一 30pt、公文标题 35pt（原 33pt）；`inject` 版记行高同步 30pt。
- 输出文件命名：分隔符由 `+` 改为 `_`，日期 `YYYY-MM-DD`，即 `标题_2026-11-27_v4.docx`；旧格式文件名中的日期段自动剥除、版本号自动 +1；
  修改/优化已有文档时产物默认生成在**原文档所在目录**。
- 段落角色新增 letterhead / doc_number / attachment_label / attachment_title / notes；检查器按角色选取目标，不再把红头、文号、附件标题、附注误判为正文或标题。

### Fixed
- **作者与尾部 AI 声明加固（`engine/core/document/identity.py`）**：作者统一为 Jose AI；文末声明统一为"（内容由GongWen-skill-AI生成，仅供参考）"，
  Agent 通用声明（如"内容由AI生成，仅供参考"）与历史变体一律**改写为**该声明并去重、移至文末，不被 Agent 声明替代。
- `user_rules` 中陈旧的完整导出副本会遮蔽官方规则（期望值停留在旧版）：已归档为 `notice_旧版完整导出_20260828.yaml`。
- 验证：全量 `pytest tests` 143 例通过（新增 test_identity 10 例、test_naming 5 例、test_speech_typography 15 例、test_style_profile_v218 1 例等）。

## v2.17.0 (2026-11-27)

### Fixed
- **中文弯引号 `“ ”` 被写成英文双引号 `"`（内容保真）**：用户反馈生成/优化的内容文档中，中文引号显示错误。根因在 `engine/core/document/tracked_annotator.py` 的 B22「修复」把「匹配兼容」与「输出内容」混为一谈——入口原地改写 `changes` 的 `original_text`/`optimized_text`，`inject_tracked_change_granular()` 即使 `old_text == full_text` 完全匹配也无条件把 `new_text` 的 U+201C/U+201D 降级为 U+0022，导致所有写入 `w:ins` 的优化文本都被写成英文双引号；同段多变更合并路径还会因引号编码不一致整条变更丢失。
  - 改为「比较时折叠、输出时保真、只升级不降级」（GB/T 15834-2011）：删除 `_normalize_quotes()`；新增 `_fold_quotes()`（仅用于比较）、`_align_quotes_to_document()`（按引号出现序号把英文直引号升级为文档的中文弯引号；文档本身用直引号时保持中文弯引号不降级）、`_replace_once_quote_tolerant()`（折叠后按索引定位替换，折叠不改变字符长度）。
  - diff 基准恒为文档实际 `full_text`，未变部分（keep/delete）天然保留中文弯引号；`changes` 原样透传，不再污染调用方持有的对象。
  - 同时保留 B22 的原始诉求：Word `w:t` 与 changes.json 引号编码不一致时变更仍生效，不再整条跳过。
- **验证**：新增本地回归测试 8 例（真实 docx + 修订注入，覆盖引号编码不一致、文档直引号升级、同段多变更、引号跨 run 分割等场景）；全量 `pytest tests/ -q` **97 passed**；pycodestyle 0 违规。新旧版本同输入对照实测：旧版输出 `"一岗双责"` 且 `w:ins` 含 `""`、changes 被污染；新版输出 `“一岗双责”`、`w:ins` 仅含真实变更文本、changes 保持原样。

## v2.16.0 (2026-11-23)

### Added
- **「公文写作模式」Agent 预设**：DSH 侧栏/输入框的「模式」下拉里新增一个由本插件提供的模式（`gongwen-writing`，名称「公文写作模式」，order 5）。预设 = 一份子插件清单，本模式只保留写作必需能力：人设为「中文公文写作者（GB/T 9704，产出成稿而非描述）」，工具面为 文件读写 / 文件搜索 / 一个平台匹配的 shell（win32→pwsh，其余→bash）/ Office 文档 / 联网查规范 / 提问 / 产出卡片 / 上下文压缩；刻意不含 subagent、workflow、goal、plan-mode，工具面越小越专注。
  - 采用**运行时注册**（`ctx.inject(["agentPresets"])` → `agentPresets.register(def)`）而非在 bundle patch 里写 YAML：patch 里的子插件名按本包所在目录解析，而 `dsh-tool-fs` 等包在宿主安装目录下，写死会 `failed to import`；运行时注册由注册表用宿主 baseUrl 解析，跨版本更稳且不需要为本包新增依赖。
  - 0.1.x 无 `agentPresets` 服务 → inject 不满足，静默跳过，不影响其他能力；`gongwen` 工具本身仍在 profile 作用域全局注册，所以标准模式里同样可用。

### Fixed
- **真实运行时报 `cannot get property "systemPrompt" without inject`**：Cordis 4.1 收紧注入规则后，`_install_prompt` 里 `ctx.get("systemPrompt")` 探测成功、随后在父 ctx 上读 `ctx.systemPrompt` 属性会直接抛错，插件 apply 中断（设置页能出现但工具注册失败）。改为只用 `ctx.inject(["systemPrompt"], c => ...)` 并在回调内 `c.systemPrompt`，不再探测父 ctx 属性；`dsh/client.js` 同类问题（`ctx.configForms` / `ctx.settingsScope` 属性兜底）一并移除。
- **面板保存后 CLI 缓存不更新**：0.2.x 分支监听的 `loader/volatile-update` 在 0.2.3 上并不因设置文档变更而触发，导致「面板改成 3.5cm、CLI 仍读 2.8cm」。改为订阅官方信号 `settings/document-updated`（按 `ns` 过滤），并把镜像数据源从「启动快照 config」改为 `settings.describe()` 返回的**有效值**（`value`）——`configure({auto:false})` 不会把文档变更写回本插件的 config 对象，用快照会写回旧值。
- **工具调用前存在竞态**：镜像走 300ms 去抖，而 Python 子进程紧接着就要读 `dsh-config.json`。工具 `execute` 入口改为先 `immediate` 同步落盘再启子进程。
- **设置页在 0.2.x 整体不激活**：`dsh/client.js` 原 `inject: ["slots","settingsScope"]` 中的 `settingsScope` 在 0.2.x 已不存在，fiber 永久等待导致「文档样式配置」菜单消失且无报错。改为只声明 `inject: ["slots"]`，数据源按 `configForms` → `settingsScope` 顺序能力探测；槽位访问改为 `ctx.slots` 优先、`ctx.get("slots")` 兜底。
- **设置命名空间在 0.2.x 写入失效**：`ctx.settings.register` 在 0.2.x 已移除（官方改为 `Config.volatile` + `configure/describe/update/mutate`）。Host 侧改为能力探测双路径：有 `configure` 走 Config 路径并导出 `Config`（`volatile()` 在不支持时自动降级为普通字段）；有 `register` 走 0.1.x 命名空间路径。
- **CLI 缓存镜像丢字段**：settings → `~/.gongwen-skill/dsh-config.json` 原为浅合并，会冲掉 `page_setup.header_distance` / `body` / `heading_*` 等未管理字段。改为深合并，且仅在设置文档存在用户覆盖时才回写，避免默认值覆盖用户手改配置。
- **`call()` 参数名错误**：camelCase 直拼成 `--docType`（CLI 无此参数），现统一 camelCase/snake_case → kebab-case。
- **可选 peer 缺失时整插件加载失败**：`@deepseek-ai/dsh-tools` / `schemastery` 由顶层静态 import 改为 `createRequire` 惰性解析，缺失时降级（原生工具定义 / 无表单 schema），不再阻断插件加载。
- **`engines` 缺失与 peer 范围不可达**：新增 `engines.node` / `engines.dsh`；`@deepseek-ai/cordis` 的 `>=4` 改为 `>=4.0.0-rc.1 || >=4.1.0-0`（原范围排除 `4.0.0-rc.12`）；`dsh-tools` peer 补齐 0.2.1/0.2.2/0.2.3 预发布线。`dsh.client.inject` 由 `-settings-plugins` 改为 `-settings`（`settings.section` 的声明方）。

### Changed
- **子进程健壮性**：Python 解释器探测（`GONGWEN_PYTHON` → `py -3` → `python3` → `python`）、默认 300s 超时（`GONGWEN_TIMEOUT_MS` 可调）、8MB 输出上限、Windows 进程树终止（`taskkill /T`）。
- **预设同步幂等**：目录不存在不创建；版本戳相同跳过；覆盖前备份；`GONGWEN_KEEP_PRESET=1` 可跳过，避免每次启动覆盖用户修改。
- **前端保存防覆盖**：保存时携带 revision，冲突时保留草稿并提示；「恢复默认」只对用户层真实覆盖的字段发 `unset`；新增未保存标记与数据源提示。
- **测试隔离**：支持 `GONGWEN_CONFIG_DIR` 重定向配置目录。

### Notes
- 纯 CLI 用户、Claude Code / Codex / WorkBuddy 的 SKILL.md 路径均不受影响；本次只改 DSH 侧文件：`dsh/index.js`、`dsh/client.js`、`cordis.patch.yml`（仅加注释）、`package.json`（DSH 字段），以及 README / CHANGELOG 文档。
- 已在真实 DSH **0.2.3-alpha.2** 上端到端验证：插件安装 → 工具注册（`gongwen`，11 参数）→ 设置分区渲染 → 面板保存回写 → 运行时调用工具；「公文写作模式」预设注册后 `broken: null`（子插件全部挂载）。验证环境隔离在项目内（`DSH_HOME=.workbuddy/dsh-home`），不触碰用户的 `~/.dsh`。
- 本版起 Python 端（PyPI 包）无功能变更，版本号按项目发布规则同步递增。

---

## v2.15.0 (2026-10-01)

### Fixed
- **npm peer 依赖在 DSH 0.2.0-rc.2 宿主上安装失败（P1，GitHub issue #2「0.2.0 rc-2装上就报错」）**：DSH 宿主升级到 0.2.0-rc.2 线后，其捆绑的 `@deepseek-ai/dsh-tools@0.2.0-rc.2` 与 `@deepseek-ai/dsh-client-ui-settings-plugins@0.2.0-rc.2` 均不满足 v2.14.0 声明的 peer 范围（`>=0.1.5-rc.3` / `>=0.1.2-rc.1`）。根因是 node-semver 的预发布逐线放行规则：范围里带预发布版本（如 `0.1.5-rc.3`）的比较器，只允许**相同 [major,minor,patch] 元组**的预发布版本参与匹配，0.2.0 线因此整体不可达 → pnpm 解析 peer 报 `ERR_PNPM_NO_MATCHING_VERSION`（与 issue #1 同根，属宿主升线后的复发性问题）
  - `@deepseek-ai/dsh-tools` peer 改为多线锚定：`>=0.1.2-alpha.1 || >=0.1.5-alpha.1 || >=0.1.7-alpha.1 || >=0.2.0-0`（实测覆盖 0.1.2/0.1.5/0.1.7/0.2.0 全部已发布预发布线，与 npm 全部 30 个已发布版本匹配 16 个关键线）
  - `@deepseek-ai/dsh-client-ui-settings-plugins` peer 改为：`>=0.1.2-rc.1 || >=0.1.5-rc.1 || >=0.2.0-0`
  - **新增 `peerDependenciesMeta` 将 4 个 `@deepseek-ai/*` peer 全部标为 `optional: true`**：DSH 桌面端市场安装后这些宿主单例原就会被移除、运行时统一走宿主共享副本（issue #1 已核实的安装模型），optional 化后安装期不再因 peer 版本线漂移失败，未来宿主再升线也不受影响；运行时 import 仍解析到宿主提供的副本（版本由宿主保证）
  - `doctor`（O2 peer 检查）版本解析升级：`_parse_version_tuple` 支持 `-alpha.N` / `-0` 预发布标记，新增 `_peer_branch_minima` 按 `||` OR 分支保守判定（安装版本 ≥ 任一分支下限即满足），避免对多线范围误报
- **doctor O1 宿主版本检查兼容 0.2.0 线**：`_parse_version_tuple` 预发布段由仅识别 `-rc.N` 扩展为通用 `-<tag>N`（rc/alpha/裸数字），0.2.0-rc.2 正确判定 ≥ 0.1.2-rc.1，不再误报

### Notes
- 本版为 DSH 插件安装兼容性修复，CLI 功能无变化；纯 CLI 用户不受影响

---

## v2.14.0 (2026-09-26)

### Added
- **解析读取可见性（V2.14）**：文本框内容（`w:txbxContent`，公文红头/发文字号常承载于此）与修订追踪摘要（`w:ins`/`w:del`）正式纳入 DocumentModel（`textboxes` / `revisions` 字段），`parse --json` 结构化输出——此前两者在解析层静默丢失（文本框仅挂非 Pydantic 属性、修订因 python-docx 高层 API 不读 `w:ins` 包裹 run 而整体丢失）
- **文本框内容检查规则 CHK-TBX001**：检测到文本框但内容为空时提示（红头/发文字号可能缺失）；无文本框的文档不触发，避免误报
- **check/optimize 读取可见性提示**：文档含修订（含作者与增删数）或存在空文本框时，非 JSON 路径显式打印提示，不再静默忽略；`optimize --json` 新增 `textboxes` / `revisions` 字段供 Agent 感知解析降级
- **未知公文类型显式警告**：check/optimize 对 `-t` 拼错类型不再静默回退 common 规则，打印警告并提示 list-types（发布前全功能测试发现）
- **新增测试**：`tests/test_read_visibility.py`（文本框入模型、修订摘要、JSON 序列化、普通文档默认值、提示输出、CHK-TBX001、reviewers_count 回归等 7 用例，本地）

### Fixed
- **npm peer 依赖解析失败（P1，GitHub issue #1）**：`@deepseek-ai/dsh-tools` peer 下限由 `>=0.1.0` 修正为 `>=0.1.5-rc.3`。根因：该包在 npm 上仅发布 rc/alpha 预发布版本（latest tag = `0.0.1-rc.1`），而 npm semver 的预发布 tuple 规则使 `>=0.1.0`（无预发布比较器）无法匹配任何版本，导致 pnpm 安装报 `ERR_PNPM_NO_MATCHING_VERSION`；现对齐官方宿主配套版本（`@deepseek-ai/dsh-base ^0.1.5-rc.3` 传递提供的 dsh-tools）
- **optimize-content tracked 模式 NameError（P1，发布前全功能测试发现）**：`_run_tracked_mode` 打印「审稿角色」时引用从未赋值的 `reviewers_count`（O10 重构遗留），文档已生成但崩溃 rc=1；现从 `args.reviewers` 取值（full 默认 6 / quick 3），rc 恢复 0
- **SKILL.md 标题与对外展示名统一**：H1 由「公文文档格式化 Skill（GB/T 9704）」改为「公文全流程处理专家（GB/T 9704）」，三副本（根 / `.dsh/skills/gongwen-skill/SKILL.md` / `.dsh/skills/gongwen-skill.md`）已同步
- **AGENTS.md 尾部重复行清理**：删除重复的「内容由AI生成，仅供参考」一行

### Changed
- **README 下载量徽章动态化**：`Downloads-0` 硬编码徽章改为 PyPI 动态下载量徽章（`img.shields.io/pypi/dm/gongwen-skill`）

## v2.13.0 (2026-09-11)

### Added
- **政策联网检索 `policy-search`**：按主题检索国务院政策文件库（gov.cn，t=zhengcelibrary）→ web 引擎兜底；`--json` 结构化输出供 agent 消费（含 `gov_empty` 诊断字段）；抓取复用 `fact_check._safe_fetch_url`（SSRF 防护）+ `netcheck` DoH 兜底；wizard 新增 F 路径「政策检索」（只读直接执行，dry-run 支持）
- **渲染验收 `render`**：docx 转逐页图片供版面可视化检查（分页/表格劈裂/签章区），复用 `engine/docx_to_image` 完整链路（LibreOffice/docx2pdf → pdftoppm/PyMuPDF）；`--pages/--dpi/--format/--json`，只读命令
- **对外展示名承载层**：`.claude-plugin/plugin.json` + `marketplace.json`（`displayName: 公文全流程处理专家`）+ `AGENTS.md`（Codex 等指令型 Agent 说明），并纳入 `package.json` files 与 `MANIFEST.in` 打包声明
- **`npx skills add linhut/gongwen-skill` 安装渠道**：README 新增方式零一行安装（Claude Code/Codex/Cursor 等通用 harness）

### Changed
- **对外展示名统一为「公文全流程处理专家」**：原称谓「公文全流程处理工具」在全部面向人与模型可见的文案层被替换，覆盖 `SKILL.md`（三副本 frontmatter `description`）、`dsh/index.js`（`GONGWEN_GUIDANCE` 入口描述 / 工具描述 / `export const description` / 文件头注释）、CLI `--version` 与命令帮助描述（`gongwen/cli/app.py`）、`README.md`、`package.json` 与 `pyproject.toml` 的 `description`、`doctor` 诊断标题（`gongwen/cli/doctor_cmds.py`）、`gongwen/_legacy.py` / `gongwen/__init__.py` / `cordis.patch.yml` / `dsh/client.js` / `etc/dsh-config-defaults.json` 中的称谓注释
- **机器标识与用户文档内容一律不变**：包名 `gongwen-skill`、命令名 `gongwen`、`SKILL.md` frontmatter `name`、DSH 插件 id/name/ns（`cordis.patch.yml`、`dsh/index.js`）、以及所有写入用户 `.docx` 的署名字符串保持原样；`CHANGELOG` 历史条目与 `docs/design/` 历史记录不改
- **展示名单一事实来源**：`gongwen/__init__.py` 新增 `DISPLAY_NAME` 常量，CLI `description` / `--version` / `doctor` / `repair` 标题统一引用，消除多处硬编码中文名
- **doctor 新增「展示名一致性」检查**：校验 SKILL.md frontmatter description、`.claude-plugin/` 两个 JSON 的 `displayName`、`package.json` / `pyproject.toml` description、`dsh/index.js` 插件描述共 6 处承载点与 `DISPLAY_NAME` 一致（文件缺失跳过，不误报）
- **doctor 新增「DSH 宿主版本」「DSH peer 依赖」检查**：探测本机 `@deepseek-ai/dsh` ≥ 0.1.2-rc.1，peer 下限以 `package.json` peerDependencies 为单一来源；无 DSH 宿主时一致跳过避免误报（asar 布局兼容）
- **CLI 启动提速约 -72%**：`app.py` 顶层重导入惰性化（`review_cmds` 4 命令经 `_lazy_command` 首次调用时导入、`pagenum` 默认值内联），`--version` 926ms→244ms、`--help` 830ms→234ms
- **架构导入统一**：28 处旧式顶层导入（`from optimizer/config/fact_check` 等）统一为 `from engine.xxx`，消除对 `_bootstrap` sys.path hack 的运行时依赖
- **DSH 设置面板精简 39→5 字段（P2-31）**：`dsh/client.js` FIELDS 只保留默认类型+页边距，`dsh/index.js` schema 同步；低频排版参数回归 CLI（`config --set` / `--config-overrides`）
- **DSH 插件移除运行时技能注册（P2-31）**：`dsh/index.js` 取消 `ctx.skills.register`（与文件系统技能 `~/.dsh/skills/gongwen-skill/` 完全重复），技能发现统一走方式一
- `AGENTS.md` 命令速查表标注「完整操作指南以 SKILL.md 为准」，避免双表维护漂移
- **`.gitattributes` 统一文本换行**：`*.js/*.py/*.md/*.json/*.yml/*.yaml` 等强制 LF，消除 Windows 检出时的 CRLF 噪音 diff

### Fixed
- `tests/test_wizard.py`：PATH_DEFS 断言更新为 A–F 并校验 F 路径映射（policy-search）

## v2.12.0 (2026-09-08)

### Added
- **DSH Agent 预设「公文全流程处理专家」**：新增 `presets/`（`preset.yml` + `agent.cordis.yml`），`dsh/index.js` 在 apply() 时自动安装到 `~/.dsh/.agent-presets/gongwen-skill/`，DSH Web 新建会话可直接切换到该预设开箱即用；内置公文专家 Persona（25 类能力、A/B/C/D/E 路径判定、硬性规则）、完整工具链（fs/shell/jobs/skills/goals/planning/compaction/delegation）；已验证 roster 识别 + standingKeyFor 挂载通过
- **DSH 设置平级菜单「文档样式配置」**（取代原「插件配置 → gongwen-skill」卡片）：
  - `dsh/client.js`：新增 `settings.section` 注册（id=`gongwen-styles`，order=20，label=`文档样式配置`），在「系统设置」侧边栏与通用设置/模型/插件平级；页面含默认公文类型下拉（25 种）与完整排版参数（39 字段）；移除原 `settings.plugin.item` 卡片注册
  - `dsh/index.js`：`GONGWEN_GUIDANCE` 入口描述同步为「系统设置 → 文档样式配置」
  - README DSH 章节同步（配置入口、兼容性自查表、架构边界说明）

### Changed
- **DSH 插件瘦身（架构边界回归「CLI 唯一业务入口」）**：移除设置面板中的「模板样式管理」与「通过文档新增样式模板」两个 GUI 区块及其配套的 host webServer 路由（`/plugins/gongwen/api/*`，约 580 行）——模板学习/管理回归 CLI（`style-learn`/`style-list`/`template`），设置面板只保留 39 字段排版参数配置；`dsh/index.js` 891→617 行、`dsh/client.js` 781→475 行，不再依赖 webServer 基础设施

### Compatibility
- **DSH 宿主版本要求：支持 DSH ≥ 0.1.2-rc.1**。本版 DSH 插件改用官方 `settings.section` 平级菜单 + `ctx.tools.register(defineTool(...))` API，需要宿主提供对应服务；**旧版宿主（installSettingsSection 时代）不兼容**——升级 DSH 到 ≥ 0.1.2-rc.1，或改用纯 Skill 文件系统方式（方式一，无需 DSH 插件）。
- **peer 适配（以 DSH 0.1.2-rc.1 开发环境为准）**：`@deepseek-ai/dsh-client-ui-settings-plugins` 下限由 `>=0.1.3-alpha.1` 下调至 `>=0.1.2-rc.1`——`settings.section` 在 0.1.2-rc.1 已提供，原下限是 `settings.plugin.item` 时代（v2.11.0）遗留；实测与开发环境安装的 0.1.2-rc.1 匹配，其余 peer（cordis ≥4 / dsh-tools ≥0.1.0 / schemastery ≥3.18.0）均满足
- 设置命名空间内嵌排版参数与 `~/.gongwen-skill/dsh-config.json` 双向同步：首次加载自动迁移旧配置（仅当设置面板尚无用户覆盖时）。

---

## v2.11.0 (2026-09-06)

### Added
- **区分主持词/讲话稿两种朗读件类型**：新增 `host_speech`（主持词）规则文件 `rules/official/host_speech.yaml`；`list-types` 现支持 25 种类型；`-t` 类型识别：`主持词` → `host_speech`、`讲话稿` → `speech`
- **GitHub Packages scoped 发布**：publish-npm 发布 `@linhut/gongwen-skill` 到 `npm.pkg.github.com`（GitHub Packages 仅支持 scoped 包；原非 scoped 名 E404）

### Changed
- **针对 DSH 新版本（官方最新版 DeepSeek Harness / Bluebook · Developer Guide）进行 DSH 插件优化整改**（仅 DSH 部分，skill 功能不变）：
  - `dsh/index.js`：修复 ESM 环境下 `require("schemastery")` 导致的设置面板注册静默失败（改为官方 `import Schema from "@deepseek-ai/schemastery"`）；新增官方模型工具注册 `ctx.tools.register(defineTool({...}))`（工具名 `gongwen`，schema 自动流入系统提示词）；settings 改用官方 `ctx.settings.register("gongwen-skill", schema)` + `scope.watch` 回写 `~/.gongwen-skill/dsh-config.json`（保留 CLI 兼容，首次加载自动迁移旧配置）；移除自建 REST API 路由（WebRoute 官方定义无 `method` 字段，配置读写改由官方 settings 桥承担）；`inject: ["tools"]` 硬依赖 + systemPrompt/settings/skills 可选服务容错
  - `dsh/client.js`：配置面板迁移至官方 `settings.plugin.item` keyed slot（命名空间 `gongwen-skill`），经 `ctx.settingsScope` 读写官方 settings 文档（revision 设栅）；样式改用 `--dsw-alias-*` 语义 token，去除硬编码颜色
  - `package.json`：`dsh.client.inject` 收敛为官方 `@deepseek-ai/dsh-client-ui-settings-plugins`（提供 `settings.plugin.item` slot 声明）；新增 peerDependencies（`@deepseek-ai/cordis`/`@deepseek-ai/dsh-tools`/`@deepseek-ai/schemastery`/`@deepseek-ai/dsh-client-ui-settings-plugins`）
  - README DSH 章节同步（兼容性自查表新增官方 API 对照行、架构边界补充模型工具与设置卡片说明、配置化章节说明双向同步）
- **讲话稿（speech）规则按用户单位最终版定稿更新**：页边距改国标默认（上3.7/下3.5/左2.8/右2.6cm）；正文改为仿宋_GB2312 18pt 不加粗、行距 30pt；一级标题黑体 18pt、二级标题楷体_GB2312 18pt；署名/日期改楷体_GB2312 18pt 居中、行距 35pt
- **主持词（host_speech）新增独立样式**：页边距沿用普通公文（2.8/2.8/2.7/2.7cm）；标题 24pt/35pt；主持人信息/日期楷体_GB2312 18pt 居中、行距 30pt；正文 18pt 不加粗、行距 30pt，议程引导句可局部加粗
- **README/SKILL 同步**：类型数 24→25、讲话稿/主持词分别列出样式说明与差异

### Fixed
- **GitHub Packages E404**：非 scoped 包名无法发布到 GitHub Packages（v2.1.0~v2.10.0 均受影响）；现发布前 `npm pkg set name="@linhut/gongwen-skill"` 再 publish，并关联回本仓库

---

## v2.10.0 (2026-09-04)

### Added
- **测试补强（整改 A / P1-1）**：新增 `tests/test_checker.py`/`test_optimize.py`/`test_content_cmds.py`/`test_json_output.py` 26 用例，覆盖 check/optimize/content 核心路径与 `--json` 输出（tests/ 本地-only，不同步仓库）
- **`parse`/`md2docx`/`rule-export` 统一 `--json`（整改 B / P1-2）**：Agent 高频命令补齐结构化输出，向后兼容（不带 `--json` 保持原行为）
- **CHK-L003 语义类规则静默跳过**：`language.*` 字段不再刷「未支持检查字段」告警（语言规范类由人工/LLM 审校覆盖，规则定义保留）
- **`optimize --json` 新增 `verify_executed`/`verify_passed` 明确字段（P2-3）**：`verify_passed = (verify_p0 == 0)` 与退出码语义一致，消除旧 `verified` 字段命名歧义（旧字段保留向后兼容）
- **README 新增 Windows 控制台编码说明（P2-5）**：原生 cmd GBK 乱码排查（chcp 65001 / Windows Terminal / PYTHONIOENCODING=utf-8）

### Changed
- **`main()`/命令注册迁出 `_legacy.py`（整改 C / P0-1）**：29 个 add_parser 注册 + 命令分组/格式化器迁至 `gongwen/cli/app.py`；`_legacy.py` 1320→936 行，仅保留 10 个核心命令实现与兼容转发；入口 `from gongwen.cli.app import main`；迁移前后 29 命令 help/version 快照零差异

### Fixed
- `tests/test_netcheck.py` 既有 F841（未使用变量）清理
- **8 处静默降级 pass 补日志（P2-4）**：md2docx_render 3 处 / draft_cmds 1 处 / wizard_cmds 1 处 / font_cmds 3 处，异常不再无声吞掉（新增 3 个模块 logger）
- **清理本地 dist/ 与 build/ 残留（P2-2）**：删除 2.7.0/2.8.0 旧构建产物（gitignore 忽略，不影响发布流程）

### Notes
- 审计整改 D 决策（2026-09-04）：remote token 保持现状（已查证未进入 git 历史，风险记录在本地审计报告）；CI 接受现状（本地跑测试作发布门禁），详见 `docs/design/2026-09-04-project-audit-report.md` §6（本地存档）

---

## v2.9.0 (2026-09-04)

### Added
- **`optimize --verify` 单命令闭环**：修复后自动复检输出文件，存在 P0 时退出码非 0（Agent 可感知），`--json` 结构化输出（`verified`/`verify_p0` 等字段）
- **`draft` 一站式生成**：Markdown 草稿 → 国标成品（md2docx + optimize + 校验四步合一），`--json` 输出完整执行轨迹
- **`wizard` 交互引导补 E 路径**：A/B/C/D/E 五路径菜单 + `--answers` 非交互 + `--dry-run` 只打印命令
- **`optimize-content --preset` 参数收敛**：`quick|full|review` 三档预设映射参数组合，显式参数优先
- **`optimize-content --precheck` 预检**：逐段比对 changes.json 与原文一致性的三级递进匹配（精确/归一化/去空格），`--json` 输出、不匹配项退出码 1
- **规则加载共享缓存**：`load_rules_merged` 模块级缓存（mtime 失效 + deepcopy 隔离），重复调用零解析开销
- **`--help` 按场景分组**：6 组（生成/格式/内容/审校/版式/运维）29 命令全覆盖，单命令 `--help` 不变
- **统一 Pipeline 编排层（O9）**：新增 `engine/core/pipeline.py`（PipelineContext + Pipeline 阶段注册/顺序执行），`full-review` 重构为 3 阶段试点（一次解析、多次操作、一次生成，source_path 全程携带）
- **DSH 插件位置参数修复（O12）**：`POSITIONAL_ARGS` 补 `draft`/`rule-import`/`font` 声明，修复插件转发构造 `--input`/`--key`/`--action` 导致的调用失败

### Changed
- **内容优化引擎阶段化（O10）**：`cmd_optimize_content`（原 ~800 行）内联块机械抽取为 `_run_comment_mode`/`_run_tracked_change_mode`/`_run_tracked_mode` 三个阶段函数，主函数变编排者；输出/退出码/批注与重构前一致
- **SKILL.md 命令计数修正（O11）**：命令速查表计数 26→29（实测 29 命令全覆盖），三处副本字节级同步（修复 CRLF/LF 行尾差异）
- **README 能力概述 25 项→29 项命令能力**；新增「架构边界（O12 · DSH 插件）」小节（CLI 唯一业务入口）

### Fixed
- 清理 `doctor_cmds.py` 既有 15 处 F541（无占位符 f-string），CI lint 门槛保持绿色
- 修复 `.dsh/skills` 副本行尾符不一致导致的 doctor「SKILL.md 同步」误报

### Notes
- 工具链仅支持 OOXML .docx；旧版 .doc（OLE2/WPS）需经 WPS COM `SaveAs(dst, 12)` 转换后使用（README/SKILL 已注明）

## v2.8.0 (2026-09-03)

### Added
- **DNS 污染诊断（安全 DNS / DoH）**：`check-update` 在 GitHub 渠道不可达时自动触发 DNS 污染诊断，对比系统解析与安全 DNS（DoH）真实 IP，输出污染判定、对比表与可直接粘贴的 hosts 条目建议
- **`doctor` 新增「网络/DNS 诊断」检查项**：默认联网检测 GitHub/PyPI 关键域名是否疑似 DNS 污染（系统解析落在 198.18.0.0/15 等保留/Fake-IP 段时判定疑似污染），`--offline` 参数可完全跳过网络查询
- **新增 `gongwen/cli/netcheck.py` 模块**：DoH 解析（内置阿里 `dns.alidns.com` / 腾讯 `doh.pub` / `1.12.12.12` / Google 备用，多端点自动降级）+ 系统解析对比 + 污染判定 + hosts 建议生成；环境变量 `GONGWEN_DOH` 可覆盖为自定义 DoH 端点
- **`check-update --json` 输出新增 `dns_diagnosis` 字段**：含 `polluted` / `detail` / `hosts_suggestions` 等，便于 Agent 解析
- **自动直连兜底（DNS 污染时零操作下载）**：`font install` 下载字体、`check-update`/`helpers` 查询 PyPI 常规请求失败时，自动用 DoH 真实 IP + TLS SNI 直连重试（`netcheck.download_with_doh_fallback` / `_DoHHTTPSConnection`），证书校验仍针对真实域名，安全不降级

### Notes
- 诊断只做建议，不修改 hosts、不改变版本判定逻辑；自动直连仅作为下载/查询失败的兜底路径（YAGNI）
- DoH 查询经第三方公共 DNS 服务（阿里/腾讯），仅诊断/兜底失败时发起少量查询；可设置 `GONGWEN_DOH` 指向私有端点

## v2.7.0 (2026-09-03)

### Added
- **新增 `wizard` 向导式交互命令**：`python -m gongwen wizard` 以 A/B/C/D 路径菜单引导用户（A 格式优化 `optimize` / B 内容优化 `optimize-content` / C 生成模板 `template` / D 一键格式修复 `fix-common`），交互收集参数后一键执行
- **双模式交互**：终端 input() 交互（公文类型支持序号 / id / 中文名智能匹配）+ `--answers` 扁平 JSON 非交互（Agent 场景，顶层带 `path`，如 `{"path":"A","input":"a.docx","apply":true}`）
- **安全默认**：A/B/D 修改类路径先预览再 y/n 确认；非交互模式不写 `apply` 时仅预览不执行；`--dry-run` 只打印将执行的命令（A/B 同时打印预览+执行两条）
- **执行机制**：`subprocess` 调用 `sys.executable -m gongwen <子命令>`，输出流式透传，Agent 可直接解析子命令原始输出
- **文档同步**：SKILL.md「用户交互指引」升级为向导式三步流程并新增「向导式交互」小节（命令速查 24→25 个）；README 能力表与命令行速查补充 wizard 用法

## v2.6.1 (2026-09-02)

### Changed
- **check-update 改为 PyPI 权威判定 + 安装形态自动检测**：以 PyPI（pip 包发布源）为唯一权威判定渠道（pip install -U 即从 PyPI 拉取），GitHub 降为 PyPI 不可达时的备用渠道（git 用户/CI 触发源）；GitCode/AtomGit 保持国内拉取镜像提示（不参与版本判定）
- **更新命令按安装形态精准给出**：运行时自动检测安装形态（pip 包 / git·skill 目录），pip 安装提示 `pip install --upgrade gongwen-skill`，git/skill 目录提示 `cd <gongwen-skill目录> && git pull && git fetch --tags`；--json 输出新增 authoritative_channel、install_type 字段
- **文档同步**：SKILL.md/README/RELEASE/_legacy 的渠道描述统一为"PyPI 权威 + GitHub 备用"，SKILL.md 版本自检节新增手动回退命令

## v2.6.0 (2026-09-02)

### Added
- **check-update 判定渠道精简为 PyPI + GitHub 双权威源**：对齐 EasyTier 单权威源 + 加速代理设计，GitCode/AtomGit 不再参与版本判定（零增量镜像），降为 GitHub 不可达时的国内拉取镜像提示；--json 输出新增 mirrors 字段
- **GitHub 国内访问优化**：并发查询 + 分级超时（PyPI 10s / GitHub 8s 快速降级），GitHub 不可达时提示 GitHub520 hosts 方案与国内镜像地址
- **发布流程修复（三平台 Release 统一编号）**：ci.yml 新增 release job，tag 推送自动创建 GitHub Release（编号 = tag）；RELEASE.md 发布流程新增 GitHub Release 自动创建 + GitCode/AtomGit Release 同步（编号与 tag 统一）
- **非必要文件不同步原则写入发布流程**：RELEASE.md 明确临时/调试文件（tmp_*、_gw_* 等）不提交、不入库、不同步三仓库

### Changed
- check-update 头部与末尾文案同步为 PyPI + GitHub 判定；--json 的 channels 字段只含 PyPI/GitHub
- README / RELEASE.md 文档同步更新（判定渠道、镜像提示、Release 统一编号说明）

### Fixed
- 历史遗留：v2.0.0~v2.5.0 在 GitHub/GitCode 从未创建 Release 对象（仅 tag），已补建且编号与 tag 统一
## v2.5.0 (2026-09-01)

### Added
- **样式学习引擎修复**：style-learn 多 section 文档只学主文档（不再把横向附件页当正文页）；页边距 mm→cm 换算修复（26.9mm 不再写成 26.9cm）；角色判定增强（识别红头版头/发文字号/整段日期/落款机关名）；解析 styles.xml 样式链（basedOn + docDefaults），run 未指定 eastAsia 时继承段落样式字体，修复落款误学 Times New Roman
- **模板规则断链打通**：manager 新增 _sync_style_expected，将配置段权威样式值（doc_title/body/signature/date/table/page_setup 等）同步到 CHK expected 与 FIX value（标量覆盖 + 复合 dict 保守合并），使 style-learn 模板 / user_rules / config-overrides 覆盖配置段后 check/optimize 期望值自动跟随

### Fixed
- **style-learn 学错横向附件页**：多 section 文档（正文纵向 + 附件横向）此前学到 297×210mm 横向纸张与附件页边距
- **样式继承未解析**：run 无显式 eastAsia 时直接回退 ascii=Times New Roman，现按段落样式链（basedOn → docDefaults）解析正确中文字体
- **模板样式不生效**：style-learn 生成的模板仅覆盖配置段，但 CHK expected/FIX value 硬编码在规则 YAML，导致 -t 模板时检查/修复仍用默认值——现已打通

## v2.4.0 (2026-09-01)

### Added
- **表格样式检测与修复全链路**：新增 8 条表格样式检查规则（CHK-C051~C058：表头字体/字号/加粗/对齐/底色、表体字体/字号、单元格左右边距）与 set_table_style 修复动作（FIX-C055），对齐 rules/official/_common.yaml table 配置块——此前该配置为死配置，无 CHK 规则也从不被检查
- **模型新增表格样式字段**：TableCell.fill（表头底色 w:shd）、Table.cell_margin（单元格边距 w:tblCellMar），parser 解析、generator 原位更新/新建两路径写出
- **md2docx 表格样式应用**：渲染时读取 table 配置块，表头写入 D9E2F3 底色 + 单元格边距 80twips + 数字列右对齐（与 optimize 智能对齐一致）

### Fixed
- **表格单元格解析丢失修复**：_parse_table 原用 id(cell._element) 去重，lxml 代理对象 id 被 GC 复用导致非合并表格也误丢约 58% 单元格（实测 88 个误丢 51 个），改用 lxml 元素对象做 key——修复后表格内容/样式修复可完整覆盖全部单元格
- **署名与开头样式修复**：主送机关延迟插入（标题后、防误判标题）、recipients 顺序/重复去重、导语段误判排除、正文内联落款识别（避免与 --signer/--date 重复落款、补齐署名前 2 空行）
- **生成文档作者元数据统一为 Jose AI**

## v2.3.0 (2026-08-31)

### Added
- **doctor 自检新增「DSH 技能 frontmatter」检查项**（21 项 → 22 项）：按 DSH 最新技能规范校验 SKILL.md frontmatter——`name` 必填且为 kebab-case、与 `.dsh/skills/<name>` 目录/文件名一致；`description` 必填非空且足够自描述（模型在会话目录只能看到它）；`whenToUse` 建议存在；`user-invocable`/`disable-model-invocation` 若存在必须为布尔值；frontmatter 必须 `---` 包裹且 YAML 可解析

### Changed
- **技能名动态化**：新增 `_get_skill_name()` 从 SKILL.md frontmatter 读取技能名，`_check_skill_sync`/`cmd_repair` 不再硬编码 `gongwen-skill`，技能改名后检查与修复仍准确
- **纯 pip 环境不再误报**：frontmatter 目录一致性校验仅在 `.dsh/skills` 存在时执行（非 DSH 环境跳过）

### Fixed
- **SKILL.md 编码读取修复**：读取编码 `utf-8` → `utf-8-sig`（自动剥离 BOM，兼容带/无 BOM）；修复 Windows 下默认 locale 编码（cp936/GBK）读 UTF-8 无 BOM 的 SKILL.md 抛 `UnicodeDecodeError` 的隐患

## v2.2.0 (2026-08-28)

### Added
- **内容要素检查规则真正生效**：修复 37 条 `content.*` 规则（通知事项/会议要素/请示理由等）此前"定义但从不执行"的问题，新增 `_check_content_field` 按字段名映射要素关键词做宽松检查，消除每次 check 的"未支持检查字段"告警
- **版头检查规则生效**：修复 `header.*` 规则（CHK-CM002 令号检查、CHK-R003 主送机关检查）此前无分发分支的问题，新增 `_check_header_field`
- **成文日期"右空四字"**：md2docx 渲染日期段新增右缩进 4em（GB/T 9704 规范），消除 CHK-C017 长期存在的日期右空四字检查项

### Changed
- **signature 段落选择器修正**：`_select_paragraphs` 的 `signature` target 不再包含 `date` 段落——修复 FIX-C013（署名居中）与 FIX-C013b（18pt）误把成文日期强制居中/放大字号的问题，日期段独立按"右对齐 + 右空四字 + 16pt"处理
- **页码重复注入幂等化**：`_inject_even_page_footer_direct` 重写为幂等版，多次注入仅保留一个 even footerReference 与完整关系，杜绝 Word 打开报"文档损坏"（BUG-1）
- **加粗+链接/代码组合不再整段加粗**：markdown_converter 单片段按自身 bold 标志处理，重建片段继承原 run 字体字号（BUG-2）
- **标题启发式误判修复**：黑体/楷体/仿宋加粗正文句不再误判为标题（新增 `_SENTENCE_END` 句末标点保护，Level 1/2/3 三级判定）
- **CHK-C030 整段加粗误报修复**：忽略纯标点 run、单句段落不报，多句整段加粗仍正确检出

### Fixed
- `is_title` vs `is_heading` 属性引用错误：`_check_ending`/`_check_content_field` 此前用不存在的 `is_title` 属性，导致标题段被误纳入正文统计
- 一是/二是 领句段改用仿宋_GB2312（原误用楷体触发标题误判/正文字体误报）
- 令号正则 `\d` 被 JS 转义破坏（`d`），导致含令号命令误报 CHK-CM002

## v2.1.0 (2026-08-20)

### Added
- **格式规则完善**：为 24 种公文类型新增 30+ 条 check/fix 规则，提升规则覆盖率
  - `news.yaml`：从 0 条规则扩展至 5 条（导语段/稿源信息/标题风格/标题字数/听取通报段检查）
  - `notice.yaml`：新增标题格式和通知事项检查
  - `communique.yaml`：新增公报签署和标题格式检查
  - 12 个原只有 2 条规则的类型各新增 1 条检查规则（bill/bulletin/instruction/meeting/minutes/opinion/regulation/reply/report/resolution/summary/work_plan）
- **版本发布清单**：RELEASE.md 扩展版本号检查点从 4 处代码→9 处（含文档/提示词/DSH 桥接）
- **pre-commit hook**：`.githooks/pre-commit` 自动检查 4 处代码版本号一致性，阻止版本漂移的提交
- **动态 PyPI 徽章**：README.md 的 PyPI 徽章改为动态版本号（`https://img.shields.io/pypi/v/gongwen-skill`），自动显示最新版本

### Changed
- RELEASE.md 全面更新：修复 12 处残留 1.12.x 引用，更新 npm 发布状态，新增 pre-commit hook 说明
- 规则文件统一添加 `template_name` 和 `document_type` 字段（news.yaml 补齐）

## v2.0.0 (2026-08-20)

### Major
- **大版本重置**：从 1.12.x 序列重置为 **2.0.0**，清理历史版本号膨胀

### Architecture
- Migrate all legacy `from core.xxx` imports to `from engine.core.xxx` for proper Python packaging (files: `_legacy.py`, `content_cmds.py`, `review_cmds.py`, `helpers.py`, `misc_cmds.py`, `live_edit.py`)
- Remove unused `_ENGINE_DIR` import side-effect pattern in `_legacy.py`; use explicit `import gongwen._bootstrap` instead

### Performance
- Reduce verbose logging: change `_dedup_extend` rollup messages from `logger.info` to `logger.debug`, eliminating 50+ lines of noisy "同键覆盖" logs per command

## v1.12.74 (2026-08-20)

### Changed
- DSH 插件规范严格遵守官方文档（<https://dsh.hicyou.com/zh/docs/user-guide/plugins>）
  - `dsh` 字段仅保留 `dsh.bundle.patch`，移除不合规的 `dsh.client` 声明
  - `exports` 新增 `"./cordis.patch.yml"` 导出，使 bundle patch 文件可通过模块解析访问（与官方 `dsh-base` 一致）
  - `dsh.bundle` 声明保持 `./cordis.patch.yml`，`cordis.patch.yml` 已列入 npm 包 files 白名单
- DSH skill 自动激活：`dsh/index.js` 的 `apply(ctx)` 中调用 `ctx.skills.register()`，插件安装并加载后自动注册 `gongwen-skill` 到 DSH 技能目录，AI 无需手动导入即可自动发现并触发使用；`resourceBase` 指向项目根目录，支持按路径加载规则/模板等资源
- SKILL.md 标准 Anthropic Agent Skills 格式（YAML frontmatter：name/description/whenToUse/user-invocable），跨平台兼容 WorkBuddy、Thelagnet、Claude Code、AtomCode 等

### Fixed
- 修复 DSH 插件被识别为"没有 dsh.bundle 声明/不是合法 bundle"的问题：补齐 `exports["./cordis.patch.yml"]` 并移除合同外字段 `dsh.client`

## v1.12.73 (2026-08-19)

### Added
- `doctor` 命令：全面诊断 21 项（Python 版本/核心依赖/版本号一致性/必需目录/字体文件/DSH 插件文件/SKILL.md 同步/Git 工作区/代码风格/npm 包），支持 `--json` 结构化输出
- `repair` 命令：自动修复常见问题（安装缺失 Python 依赖/安装缺失字体/同步 SKILL.md 到 .dsh/skills/ 副本）
- 汲取教训：npm install 中断后 `--offline` 仍显示 "up to date" 但实际文件残缺，doctor 逐一检查不依赖"看起来正常"的状态

### Fixed
- 字体下载 URL 中文字符编码问题：`urllib.parse.quote()` 百分号编码，修复 Windows 下 ASCII 编码失败
- 源代码风格违规：`gongwen/cli/doctor_cmds.py` 中 E501 行超长和 E741 歧义变量名

### Changed
- DSH 系统提示词（GONGWEN_GUIDANCE）新增 `doctor`/`repair` 关键词
- SKILL.md 命令速查附录新增「诊断与修复」分组（doctor、doctor --json、repair）
- README 能力表新增「自我诊断」行
- npm 包检查增强：`shutil.which()` 三级回退探测 npm/pnpm/yarn，未检测到时明确跳过说明

## v1.12.72 (2026-08-19)

### Changed
- RELEASE.md 完全重写：基于 gongwen-skill 实际发布流程重新组织，新增版本号更新点（4 处代码+文档）、发布前检查清单、三仓库镜像同步策略、tests/ 本地策略说明、常见问题与回滚指南
- 修复版本漂移：`gongwen/__init__.py` 和 `gongwen/_legacy.py` 的 `__version__` 从 1.12.69 同步至 1.12.72，与 `pyproject.toml` 和 `package.json` 一致

### Fixed
- CI 中配置 NPM_TOKEN secret，npm 自动发布功能恢复正常

### Removed
- 移除旧版 RELEASE.md 中与 gongwen-skill 实际流程不符的 dsh-manager 发布内容

## v1.12.71 (2026-08-19)

### Changed
- 功能入口全面优化：DSH 系统提示词（GONGWEN_GUIDANCE）覆盖全部 24 个命令，新增「样式学习」关键词，AI 首次加载即可发现 style-learn
- SKILL.md 新增「路径 E - 样式学习」路由、路径判断规则表、五种处理方式决策树，以及「附录：全部命令速查」分组表（24 命令按 6 类归类，附最小用法）
- README 快速开始新增 style-learn 示例；纯对话 LLM 指引表、能力表同步加详样式学习说明
- 新增 post-commit 钩子：每次提交自动同步根 SKILL.md 到 `.dsh/skills/` 副本，解决 DSH 技能注册加载旧版描述的问题
- `.npmignore` 显式排除 `assets/`（12MB 字体）与 `logo/`（宣传图），npm 包保持 471.8 kB 轻量；npm pack 验证通过

### Fixed
- `.dsh/skills/` 中 SKILL.md 副本过时（停留在 8-18 旧版，缺失路径 E 与命令附录），已同步至最新版

## v1.12.70 (2026-08-19)

### Fixed
- DSH 插件 bundle 加载失败：移除 cordis.patch.yml 中非标准 `client: true` 字段，与官方插件注册模式一致
- 替换 README 封面图为横屏新宣传图（2250×1145）

### Changed
- logo/ 目录更新：移除旧方形封面图，新增横屏/竖屏宣传图各一张

# Changelog

## v1.12.69 (2026-08-06)

### Added
- 项目级审计与架构代码优化（ruff 0 错误/542 测试通过/56% 覆盖率）
- 修复 37 个 F821 未定义名称（真实运行时 bug）
- 修复 256 个 ruff 错误至 0（F401/F821/F841/F541/F811/E402/F823/F403）
- 修复 _generator_helpers.py/generator.py 循环依赖（正确提取 4 个辅助函数）
- 修复 style_helpers.py/_legacy.py 循环导入
- 添加 backward-compatible 函数 re-export（verify_output_fresh 等）
- 修复 tracked_annotator.py logger 引用前赋值（F823）

### Changed
- 优化 _generator_helpers.py 导入结构（新增 lxml/font_utils/models 依赖）
- 更新 CI 配置使测试步骤在 tests/ 缺失时优雅跳过

## v1.12.68 (2026-08-17)

### Changed — 阶梯2/3/4 全部完成

**2a: modifier.py convert_markdown 提取**
- `engine/core/document/markdown_converter.py`（447行）：Markdown 转换功能独立模块
- modifier.py: 1599→1188 行（-411行）

**2b: generator.py _add_table/_add_page_number_field 提取**
- `engine/core/document/_generator_helpers.py`（296行）：表格和页码域辅助函数
- generator.py: 1104→835 行（-269行）

**3: cmd_optimize_content 提取**
- `gongwen/cli/content_cmds.py`（831行）：内容优化命令独立模块
- _legacy.py: 1702→924 行（-778行，累计-70%）

**4: ARCH-03 彻底修复**
- engine/ 下 33 个文件的 `from core./utils./config import` 改为 `from engine.core./engine.utils./engine.config import`
- engine/ 已成为正规 Python 包，不再依赖 sys.path.insert
- _bootstrap.py 保留 sys.path.insert 仅作为向后兼容回退

### Summary
- _legacy.py: 3096→924行（-70%）
- 新增 3 个独立模块（markdown_converter + _generator_helpers + content_cmds）
- 6 个 cli 子模块 + 3 个 engine 子模块
- 542/542 测试通过

## v1.12.67 (2026-08-17)

### Changed — 覆盖率 55% → 56%，modifier.py 44% → 50%
- **test_modifier.py**（44用例）：modifier.py 全函数测试——modify_font/size/alignment/bold/margins/line_spacing + detect_paragraph_type + should_bold_first_sentence + clean_path_b_markers + parse 辅助函数
- **三仓同步**：v1.12.64-v1.12.66 全部推送到 GitHub/GitCode/AtomGit，含测试文件
- 总用例 498 → 542

## v1.12.66 (2026-08-17)

### Changed — 覆盖率从 41% → 55%
- **test_main_function.py**（21用例）：main() 直接调用测试，覆盖所有子命令入口
- **test_optimize_content_main.py**（6用例）：cmd_optimize_content 的 tracked/inline/comment-mode/默认/错误模式测试
- **test_zero_coverage_modules.py**（14用例）：tracked_changes/structure_analyzer/ai_structure_analyzer/ooxml_workflow/chat_review 模块导入和纯函数测试
- **_legacy.py 覆盖率 4% → 34%**
- 总用例 457 → 498

## v1.12.65 (2026-08-17)

### Changed — 阶梯2：_legacy.py 大规模拆分
- **`_legacy.py` 从 3096 行 → 1702 行（-45%）**，拆分到 6 个子模块：
  - `gongwen/cli/helpers.py`（198行）：辅助函数（detect_doc_type/build_output_name/parse_config_overrides 等）
  - `gongwen/cli/font_cmds.py`（254行）：font 子命令 + 字体安装/检查/下载
  - `gongwen/cli/update_cmds.py`（150行）：check-update 子命令
  - `gongwen/cli/style_helpers.py`（406行）：样式辅助函数（_validate_changes_schema/_infer_paragraph_roles 等）
  - `gongwen/cli/review_cmds.py`（269行）：full-review/bold-first/fix-common/handoff 命令
  - `gongwen/cli/misc_cmds.py`（262行）：rule-export/rule-list/rule-import/table-signs/audit/style-learn/style-list/review 命令
- `gongwen/cli/__init__.py` 修复循环导入（lazy import）
- `_legacy.py` 通过 re-import 保持 100% 向后兼容

## v1.12.64 (2026-08-17)

### Added
- **ARCH-03 修复**：`gongwen/_bootstrap.py` 统一管理 sys.path hack，消除 3 处重复
- **md2docx bug 修复**：`doc_type` 变量在规则加载前被引用导致 UnboundLocalError
- **第二轮测试补强**（+150 用例，307→457）：
  - test_optimizer.py(11): 优化器纯函数测试
  - test_fact_check.py(18): 实体提取/核验测试
  - test_tracked_annotator.py(14): 修订标注测试
  - test_editor.py(15): 内容修订引擎测试
  - test_auto_optimizer.py(18): 自动优化器测试
  - test_docx_to_image.py(4): 模块导入测试
  - test_cli_integration.py(19): CLI 子进程集成测试
  - test_cli_integration2.py(12): CLI 第二轮集成测试
  - test_legacy_api.py(28): _legacy.py 直接 API 调用测试

### Changed
- 覆盖率 24% → 41%（_legacy.py: 5% → 12%）
- `live_edit.py` 消除 sys.path.insert（已通过 _bootstrap 统一管理）
- `conftest.py` 消除 sys.path.insert
- 测试用例仅本地保留，不推送 pip/GitHub

## v1.12.63 (2026-08-17)

### Added
- **字体管理 `font` 命令**：`python -m gongwen font install/check/list`，安装公文标准字体
- **字体文件内置**：`assets/fonts/` 包含 3 个 TTF 字体文件，git clone 用户直接可用
- **GitHub 下载 fallback**：pip install 用户自动从远程仓库下载字体
- **跨平台字体安装**：Windows/macOS/Linux 三平台支持
- **9 个新测试文件**：+143 用例（164→307），覆盖率 24%→33%

## v1.12.62 (2026-08-17)

### Fixed
- P1-2: inject.py 6处硬编码 Pt(33) 改为从规则读取
- P1-3: pyproject.toml package-data 加 etc/*.json
- P2-1: 16个文件 52处 except:pass 改为 logger.warning
- P2-2: 统一解析函数到 utils/parse.py
- P2-3~6: 删除 skills/ + setup.py + dist/ + engine/sessions/
- P2-7: Changelog URL main→master
- P2-8: MANIFEST.in 加 etc/*.json
- P2-10: RuleEngine mtime 扩展到三层目录
- P2-12: engine/__init__.py 修复包发现
- 清理 12 个非必要文件（审计报告/发布计划/社区规范/截图/Makefile）

## v1.12.61 (2026-08-17)

### Added
- **DSH 插件配置化排版参数**：支持通过 `~/.gongwen-skill/dsh-config.json` 管理页边距、行距、字体、字号、默认模板版本等排版参数，Agent 调用时自动注入
- **`--config-overrides` CLI 参数**：`template`/`check`/`optimize`/`md2docx` 四命令支持通用规则覆盖 JSON
- **`RuleEngine.set_config_overrides()`**：规则引擎支持运行时配置覆盖，优先级最高（official < custom < user < DSH config < CLI）
- **`apply_config_overrides()`**：`engine/core/rules/manager.py` 新增深度合并函数
- **DSH 插件 AI 工作指引**：`dsh/index.js` 的 `setup()` 注入 systemPrompt section
- **DSH 插件 `config` 命令**：支持 `init/show/get/set/reset` 五种操作管理配置
- **`etc/dsh-config-defaults.json`**：默认配置模板
- **`tests/test_config.py`**：17 用例测试配置覆盖功能
- **`engine/__init__.py`**：使 `engine/` 成为合法 Python 包，修复 setuptools 打包发现

### Fixed
- **`inject.py` 硬编码 `Pt(33)` 行距**：6 处改为从规则体系动态读取 `_get_line_spacing_pt()`，与配置化设计一致
- **`pyproject.toml` Changelog URL**：`main` → `master`（实际主分支）
- **`pyproject.toml` package-data**：添加 `etc = ["*.json"]`，修复 pip 安装后 `dsh-config-defaults.json` 缺失
- **`pyproject.toml` packages.find**：添加 `etc*` 到 include 列表
- **`MANIFEST.in`**：添加 `recursive-include etc/ *.json`
- **`RuleEngine._rules_mtime`**：mtime 扫描扩展到 official + custom + user 三层目录
- **`_legacy.py` md2docx 重复解析函数**：`_parse_margin`/`_parse_cm` 改为委托 `engine/utils/parse.py` 统一实现
- **40 处 `except: pass` 吞异常**：全部改为 `logger.warning` + 降级路径

### Removed
- **`setup.py`**：冗余文件，`pyproject.toml` 已完全覆盖
- **`skills/` 空目录**：与 `.dsh/skills/` 并行的空残留
- **`dist/` 旧构建产物**：v1.12.60 的 .whl 和 .tar.gz
- **`engine/sessions/` 残留文件**：27 个开发时会话 JSON

## v1.12.60 (2026-08-16)

### Fixed
- **发布链路修复（全量审计）**：`pyproject.toml` 恢复合法的 `[tool.setuptools.packages.find]` include/exclude 键（非法 `packages` 键导致 `python -m build --wheel` 直接失败，PyPI 发布被阻断）
- **wheel 内容缺失修复**：`rules/official/*.yaml`（25 个）+ `prompts/*.md` 经 package-data 打入 wheel（此前 pip 安装零规则文件，list-types/check 静默失效）
- **`_load_style_prompt` 路径回归修复**：v1.12.57 拆包后 `__file__.parent` 指向 `gongwen/`，改为 `parent.parent` 回到仓库根 `prompts/`，风格提示词恢复加载
- **`docx_to_image.py` tmp 路径同步**：临时 PDF 从 `engine/tmp`（安装目录可能只读）迁移到 `config.TMP_DIR`（B8 一致性）
- **CI lint 门槛达标**：修复 101 处 pycodestyle 违规（26 个文件），CI lint job 不再误挂
- **文种数量口径统一**：SKILL×3 frontmatter + README 从 22/25 统一为实际 24 类（list-types 实证）
- **CHANGELOG 缺口补记**：补记 v1.12.54/v1.12.55 条目（此前 53→56 跳号）

## v1.12.59 (2026-08-16)

### Fixed (P0)
- **DSH 插件桥接真实 bug**：`dsh/index.js` 调用入口从 `python gongwen.py`（已不存在的旧入口）改为 `python -m gongwen`（v1.12.57 重构后的正确入口）
- **DSH 插件桥接安全/健壮性**：用 `node:child_process.spawn` 数组参数替代 `execSync` 字符串拼接，避免 shell 引号注入；加 `PYTHONIOENCODING=utf-8`/`PYTHONUTF8=1` 防 Windows GBK 乱码；尊重 `ctx.cwd` 让 DSH Agent 调用走当前工作目录

### Changed
- **package.json 配置修复**：版本号同步 1.12.57→1.12.59；`files` 数组从失效的 `skills/` 改为 `.dsh/` + `engine/` + `gongwen/` + `rules/` + `prompts/` + `pyproject.toml` + `requirements.txt`；`keywords` 新增 `skill` 和 `cordis`
- **README/SKILL.md/usage-prompts.md/kdocs-integration.md 全量 CLI 入口同步**：18+47+47+47+22+22 = 203 处 `python gongwen.py` → `python -m gongwen`，消除 v1.12.57 重构遗留的文档失效

### Added
- **README DSH 集成章节重大补全**：参考 dsh-archive-manager 项目风格，加入四种 DSH 安装方式（方式零：纯 CLI；方式一：Skill 文件系统；方式二：npm Cordis 插件 bundle；方式三：本地 link 开发模式）
- 明确告知 DSH Cordis 模块化架构与 `~/.dsh/profiles/web/package.json` 中 `dsh.profile.bundles` 配置点
- 给出"DSH Web Profile 一键安装命令" `dsh plugin --profile web add -w gongwen-skill`
- 新增"适用场景对照表"帮助用户按需求选择安装方式
- README `DSH 兼容性自查表`：补 `Cordis 插件包` 和 `PyPI 上架` 一行，并把过时的 `CLI: python gongwen.py` 修正为 `python -m gongwen`

## v1.12.58 (2026-08-16)

### Fixed (P0)
- **CI 监测失效修复**：`.github/workflows/ci.yml` 主分支触发器从 `main` 改为 `master`（项目实际主分支是 `master`，原配置导致 171 次提交从未触发自动测试/发布）
- PyPI 发布从 `PYPI_API_TOKEN` 改为 **OIDC trusted publishing**（PEP 740），与 README 宣称一致；无需手动管理 token

### Added (P1)
- **测试覆盖扩展 +48 用例**：99 → 147（+48 个）全绿
  - `tests/test_commands_smoke.py`：24 个 `argparse --help` 入口 + 7 个关键参数断言（锁住所有子命令注册，防止重构 silently 丢命令）
  - `tests/test_optimize_e2e.py`：`check --json` / `optimize --apply` / `fix-common` / `bold-first` / `audit` 端到端
  - `tests/test_inject_e2e.py`：`header` / `footer` / `pagenum` 端到端 + 必填参数缺失校验
  - `tests/test_optimize_content_e2e.py`：tracked / inline 模式 + 缺 --changes 报错 + 无效 --mode reject
- **PEP 561 类型标记**：新增空 `engine/py.typed` 和 `gongwen/py.typed`，pyproject + MANIFEST 同步包含，下游 IDE/mypy 可识别为 typed package
- CI Python 矩阵补 3.14（与 pyproject classifier 一致）
- CI 加 `pytest --cov=gongwen --cov=engine --cov-fail-under=50` 覆盖率门槛

### Changed (P1)
- **logger 输出从 stdout 改到 stderr**：修复 `logger.py` 把 INFO 日志喷到 stdout 污染 `--json` / 管道输出的问题；`check --json` 等结构化输出现在是纯净 JSON

### Docs (P2)
- README 能力一览表补齐 `fix-common`（路径 D 一键修复）和 `handoff`（会话交接）两行
- AUDIT_REPORT.md：新增完整 P8 标准审计报告（340 行，22 KB），含 P0/P1/P2 优先级清单
- requirements.txt 加注释化交叉引用说明（依赖以 pyproject.toml 为权威，避免版本下限漂移）

### Notes
- P1-1 (`_legacy.py` 2400 行按 5 子包拆分) + P2-2 (≥500 行单文件拆分) 推迟到 v1.12.59 单独 PR 处理，避免此次改动量过大难 review；测试覆盖已就位，回归网完整
- P1-4 (42 处 `except+pass`) 核查后确认均为合理容错（字段读取兜底/临时文件清理/`raise` 配对），不引入噪声日志
- P2-7 (`live_edit.py` 当前无 CLI 入口) 添加 docstring 注释保留为 Agent 交互编辑预留 API

## v1.12.57 (2026-08-15)

### Added
- PyPI 打包支持 (`pyproject.toml` + `MANIFEST.in`)，发布到 PyPI，支持 `pip install gongwen-skill`
- GitHub Actions CI/CD (`.github/workflows/ci.yml`)，自动测试 + 自动发布到 PyPI
- 社区贡献基础 (`CONTRIBUTING.md` + `CODE_OF_CONDUCT.md` + Issue/PR 模板)
- DSH npm 插件包 (`package.json` + `dsh/index.js` + `cordis.patch.yml`)
- README 徽章更新（CI/PyPI/DSH/Downloads）
- `.gitignore` 更新（排除 `.codegraph/` 和临时报告）

## v1.12.56 (2026-08-08)

### Added
- DSH (DeepSeek Harness) 技能集成支持
  - 创建 `.dsh/skills/gongwen-skill/` 目录结构，DSH 文件系统可自动发现
  - 同时提供 **目录技能** (`.dsh/skills/gongwen-skill/SKILL.md`) 和 **单文件技能** (`.dsh/skills/gongwen-skill.md`) 双格式兼容
  - SKILL.md frontmatter 增强：增加 `whenToUse`、`user-invocable`、`metadata` 字段
  - README.md 增加 "DeepSeek Harness (DSH) 集成" 章节
  - 提供 DSH 技能发现方式说明、快速安装指南、兼容性检查表
  - 明确说明 DSH 技能市场基于本地文件系统，无中心化商店

## v1.12.55 (2026-08-07)

### Changed
- 表格虚线边框优化（dashed 表线，便于裁剪打印）
  - `generator._add_table` 显式写入 `tblBorders`（`w:val=dashed`，六边），直接格式覆盖 Table Grid 实线样式
  - 移除残留 `tblBorders`，避免实线叠加

## v1.12.54 (2026-08-05)

### Fixed
- 0 处批注时验证逻辑短路（FIX-V153-01），optimize-content tracked + full-review 两路径不再误报
- 结语检查按文种差异化（FIX-V153-02）：`_ENDING_TAIL_SIZE`（批复/函收窄为 3 段）、排除落款/日期/批注段、`original_text` 可为空

### Added
- 新增 `ending.check` 结语检查（`_check_ending` + `_infer_doc_type_from_rule`，5 文种映射，修复 CHK-RPT/CHK-RP 前缀误判）
- 新增 CHANGELOG.md（v1.12.50~v1.12.53 变更记录，FIX-V153-03）

## v1.12.53 (2026-08-05)

### Fixed
- `_atomic_save` os.replace 增加重试（FIX-A001），解决 Windows 文件锁导致 md2docx 页码注入失败
- 批注锚定增加内容段落映射（FIX-A002），跳过无文本 run 的空段，解决锚定偏移
- 批注完整性验证逻辑拆分（FIX-A003），修订/批注独立判断，避免误报
- prompts/usage-prompts.md 和 README.md 行距 28.95→33 同步（FIX-B001）

### Added
- 结语检查 `ending.check` 实现（FIX-V153-02）：5 种文种（通知/请示/报告/批复/函）结尾格式检查从"跳过"变为实际触发
- 0 处批注时验证逻辑短路（FIX-V153-01），optimize-content / full-review 不再误报

## v1.12.52 (2026-08-04)

### Fixed
- `inject.py`: `inject_page_number` 打开文件前增加重试机制（5×0.2s），解决 `generate_docx` 后文件句柄未释放导致的 `PermissionError`
- `template_builder.py`: `body_config` fallback 行距 28.95→33（与 YAML 配置一致）
- `generator.py`: 注释中 28.95pt→33pt 同步

## v1.12.51 (2026-08-04)

### Fixed
- 页边距/行距死循环修复（FIX-C003, FIX-C015）
- 批注注入失败修复（_anchor_comment 修复）
- 验证代码误报修复（W变量 f-string 修复）
- 座签 BOM 污染字号修复
- md2docx 页码注入修复
- 批注不搜 delText 修复
- md2docx BOM/#号清理
- subprocess encoding 统一

## v1.12.50 (2026-08-03)

### Added
- 单位排版规范适配（页边距 2.8/2.8/2.7/2.7cm，行距 33pt）
- 8色批注/修订方案
- 事实核验独立批注作者

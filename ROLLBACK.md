# 回退手册（Rollback Runbook）

> 本文件是**稳定入口**，每个版本的回退方案按版本号分节写入，最新在前。
> 当前覆盖：**v2.23.0**（基线 v2.22.2）。
> 维护者：Jose AI ｜ 本文随版本发布，出问题时按"先降级、再定位、后修复"的顺序处理。
>
> **阅读提示**：文中出现 `tests/...` 的命令**只对 `git clone` 的源码副本可用**（`tests/` 按仓库约定不入分发包，pip / npm 安装的副本里没有这个目录）。用 pip / npm 安装的用户请跳过这类命令，改用同一章节里的「人工打开验证」三步——判据完全等价。

---

## 0. v2.32.0 特别回退说明

本版改变数据安全默认值：含既有修订的文档不再自动接受，复杂或无法证明保真的结构会 fail-closed；
内容写回强制原索引和原文一致，批注/修订验证失败返回非零。遇到拒绝时**不是回退到旧版继续丢内容**，
应先在 Word/WPS 中逐条接受或拒绝修订，并保留备份后重试。

字体不再自动下载，也不再进入当前源码/新 Release。请从单位合法字体包或厂商授权渠道取得后执行
`python -m gongwen font import --from <目录>`；本机缓存、系统字体和嵌入许可位检查继续可用。
历史 Release 不删除，但历史附件不等于再分发授权。确需回退代码时可使用 v2.31.0，但其 OOXML 与字体风险
已在审计中确认，不能作为长期生产版本。

---

## 1. 本次改动的爆炸半径

| 改动 | 影响面 | 默认状态 | 出错后果 |
|---|---|---|---|
| **`word/footer2.xml` 的 Content_Types 登记**（修 bug） | 所有走 `md2docx` / `draft` / `optimize --layout` 且页码为 `right`/`left`/`right-left` 的文档 | 常开 | 修好后**打不开→能打开**；若这条本身写错，会让成品重新打不开 |
| **`<w:pPr>` 子元素按 schema 排序**（`engine/core/document/_ppr.py`） | 所有生成/注入路径（页脚、页码、版头、版记、正文段落） | 常开 | 顺序写错可能被某些 Word/WPS 版本判为损坏 |
| **`font install` 注册表改写为绝对路径 + 自检修复** | 执行过 `font install` 的 Windows 机器 | 常开 | 注册表项异常 → Word 看不到字体（不影响文档本身） |
| **`font import`**（新命令） | 主动调用者 | 手动 | 往用户字体缓存写入字体文件 |
| **`--embed-fonts`**（新参数） | 主动传参的生成命令 | **关闭** | docx 体积增大；嵌入结构错误会导致打不开 |
| **`scripts/make_plugin_dist.mjs`**（新脚本） | 发布/插件副本构建 | 手动 | 只影响构建产物，不影响运行时 |

**结论**：默认行为下唯一"必须正确"的是 Content_Types 与 pPr 两处；`--embed-fonts` 与 `font import` 都需要显式触发，天然可隔离。

---

## 2. 回退触发条件

| 级别 | 判定标准 | 观察方式 |
|---|---|---|
| **P0** | 生成的 `.docx` 在 Word 中打开报「文件可能已经损坏」/「无法打开，内容有问题」 | 双击打开即可复现；或跑 `python tests/manual_word_e2e_v223.py` 出现 ❌ |
| **P0** | Word 打开后中文变宋体、页码错位、版式明显散架 | 目视 + Word 导出 PDF 查字体名 |
| **P1** | 开启 `--embed-fonts` 后体积异常（单篇 > 1 MB）或打开变慢明显 | `ls -l`、导出 PDF 时间 |
| **P1** | `font install` 后 Word 的字体列表中仍无 `仿宋_GB2312` | Word → 字体下拉框；或 `python -c "import win32com.client as w;print([n for n in w.Dispatch('Word.Application').FontNames if '仿宋' in n])"` |
| **P1** | CI 红（test / lint / doctor job 任一失败） | GitHub Actions |
| **P1** | PyPI / npm 安装失败或版本错乱 | `pip install gongwen-skill==2.23.0` / `npm view gongwen-skill version` |
| **P2** | `python -m gongwen doctor` 新增 FAIL 项 | 对比 v2.22.2 的 26 OK / 1 FAIL（DNS 属本机环境固有） |

**处置原则**：P0 立即执行「第 3 节 L0 开关」（秒级、不动代码）；开关无效再走 L1 版本回退；对外发布已扩散时走 L2 撤回。

---

## 3. 回退步骤

### L0 —— 应急开关（秒级，不换版本，优先用这个）

三个开关都是**环境变量**，设完重新执行命令即生效，无需重装：

| 变量 | 作用 | 何时用 |
|---|---|---|
| `GONGWEN_EMBED_FONTS=off` | 全局关闭字体嵌入（即使传了 `--embed-fonts` 也跳过，并打印一行说明） | 嵌入导致打不开/体积暴涨/字体版权争议 |
| `GONGWEN_PPR_LEGACY=1` | `set_pPr_child` 退回 v2.22 的"直接 append"行为（不排序、不去重） | 确认是 pPr 顺序引起的问题（例如某套模板依赖旧顺序） |
| `GONGWEN_FONT_REG_LEGACY=1` | `font install` 退回旧的"相对文件名"注册表写法 | 极少数系统必须相对路径才能识别字体 |

```bash
# Windows PowerShell
$env:GONGWEN_EMBED_FONTS = "off"
$env:GONGWEN_PPR_LEGACY  = "1"
$env:GONGWEN_FONT_REG_LEGACY = "1"

# Windows cmd
set GONGWEN_EMBED_FONTS=off
set GONGWEN_PPR_LEGACY=1

# bash / Git Bash
export GONGWEN_EMBED_FONTS=off
export GONGWEN_PPR_LEGACY=1
```

> **注意**：`GONGWEN_PPR_LEGACY=1` 只恢复"顺序写法"，**不会**恢复 Content_Types 的那个 bug——后者是必须保留的修复。若怀疑 Content_Types 修复本身有问题，直接走 L1 版本回退。
>
> **注意**：开关只影响当前进程/终端。DSH 插件（`dsh/index.js`）以宿主进程环境为准，需要在启动 WorkBuddy 前设置，或改用 L1 回退插件目录。

### L1 —— 版本回退（分钟级）

**pip（Python CLI）**

```bash
pip uninstall -y gongwen-skill
pip install "gongwen-skill==2.22.2"
python -m gongwen --version        # 期望输出 2.22.2
```

**npm（DSH 插件）**

```bash
npm i -g gongwen-skill@2.22.2
# 或只回退 WorkBuddy 里加载的那份插件目录：
#   1) 关闭 WorkBuddy
#   2) 把插件目录改名 gongwen-skill.bak-v2.23.0
#   3) 把预留的 gongwen-skill.bak-v2.22.2 还原为 gongwen-skill
#   4) 重启 WorkBuddy，插件设置页确认版本号
```

**源码 / git clone 用户**

```bash
git fetch --tags
git checkout v2.22.2
pip install -e .
```

**DSH 插件副本（从源码重建旧版）**

```bash
git checkout v2.22.2
node scripts/make_plugin_dist.mjs --zip     # 产物在 .dist/，含 assets/fonts
```

### L2 —— 撤回已发布的版本（小时级）

| 渠道 | 操作 | 说明 |
|---|---|---|
| GitHub Release | 编辑 Release → 勾选 *Set as a pre-release*，或删除 | 附带的 `gongwen-fonts.zip` 一并处理 |
| npm | `npm deprecate gongwen-skill@2.23.0 "v2.23.0 存在问题，请回退到 2.22.2"` | npm 不支持删除，用 deprecate 提示 |
| PyPI | **无法删除或撤回**；只能发 `2.23.1` 修复版，或在 README/Issue 明确"请 pin 2.22.2" | 提前评估：发布前务必跑完门禁 |
| Git 仓库 | `git revert <v2.23.0 的提交>` → 打 tag `v2.23.1` → 推送 | 保留历史，不 force push |

---

## 4. 回退后的验证清单（必须逐项过）

```bash
# ① 版本确实回退了
python -m gongwen --version

# ② 环境变量没残留（否则会掩盖问题）
env | grep -i gongwen        # Git Bash / Linux / macOS
# PowerShell: Get-ChildItem Env: | Where-Object Name -like "GONGWEN*"

# ③ 自诊断无新增 FAIL（DNS 一项属本机代理环境固有）
python -m gongwen doctor

# ④ 三份代表性产物都生成得出来
python -m gongwen md2docx 样例.md -o 样例_md.docx
python -m gongwen optimize 样例.docx -o 样例_opt.docx --apply --layout 版式.json
python -m gongwen template notice -o 样例_tpl.docx
```

**人工打开验证（三项都要看）**

1. **能打开**：Word 双击无「文件已损坏」提示（源码副本另可跑 `python tests/manual_word_e2e_v223.py` 求全绿）。
2. **版式对**：导出 PDF 后查字体名——正文应为 `FangSong_GB2312`、二级标题 `KaiTi_GB2312`、大标题 `FZXBSJW--GB1-0`，**不出现 `MingLiU-ExtB`**（出现了说明字体回退）。
3. **包结构干净**：`unzip -l 样例_md.docx | grep -E "footer|odttf"` 里每个 `word/footerN.xml` 都在 `[Content_Types].xml` 有 `Override`（回退到 2.22.2 后这条又会缺失，属已知问题，见下）。

> **回退到 v2.22.2 的已知代价**：Content_Types 那个 bug 会一起回来——凡是带偶数页页脚（页码 `right`/`left`/`right-left`）的文档，在严格版 Word 上仍会报损坏。若因此无法生产，请**只**用 L0 的 `GONGWEN_EMBED_FONTS=off` + 保持 v2.23.0，或临时把页码对齐改为 `center`（不生成 `footer2.xml`）。

---

## 5. 定位问题的三条命令（先定位再决定回退哪一层）

```bash
# 1) 看包里到底有没有多余/缺失的部件
python - <<'PY'
import zipfile
for p in ("问题文件.docx",):
    z = zipfile.ZipFile(p)
    print([n for n in z.namelist() if n.startswith("word/footer") or n.endswith(".odttf")])
    ct = z.read("[Content_Types].xml").decode()
    print("footer Override:", [l for l in ct.split("<") if "footer" in l])
PY

# 2) 看所有 pPr 的顺序是否符合 schema（仅源码副本；有输出即可疑）
python -m pytest tests/test_ppr_order_v223.py -q

# 3) 端到端跑一遍（仅源码副本；需要本机有 Word + pywin32）
python tests/manual_word_e2e_v223.py
```

> 没有源码副本时，用第 4 节的「人工打开验证」代替 2)、3)：**能打开 + 导出 PDF 查字体名 + `unzip` 查 footer 声明**这三条覆盖了同样的判据。

---

## 6. 回退决策矩阵（对症下药）

| 现象 | 最可能原因 | 首选动作 |
|---|---|---|
| Word 报「文件可能已经损坏」 | Content_Types 缺 footer 声明 / 重复 Override | 不回退；源码副本跑 `pytest tests/test_ppr_order_v223.py` 确认修复在位，否则按第 4 节第 3 条 `unzip` 查 Override；若在 v2.22.2 上则属已知 bug |
| 只是某台机器上打不开 | 该机器 Word 对 pPr 顺序敏感 | `GONGWEN_PPR_LEGACY=1` |
| 文档比原来大很多 / 打开变慢 | 开了 `--embed-fonts` 且字数多 | 去掉参数，或 `GONGWEN_EMBED_FONTS=off` |
| 收文方看到的字体仍不对 | 字体没嵌进去（fsType 禁止/字体缺文件） | 看命令输出的「未嵌入」原因；`font import` 补齐字体后重试 |
| Word 字体列表里没有仿宋_GB2312 | 注册表写成相对路径 | 重跑 `python -m gongwen font install`（会自动修复） |
| CLI 装完仍跑旧版本 | 存在 `pip install` 副本抢占 | `pip uninstall gongwen-skill` 或 `pip install -e .` |

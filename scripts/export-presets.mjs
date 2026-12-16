#!/usr/bin/env node
// (c) 2026 Jose AI (https://www.linhut.cn)
// https://github.com/linhut/gongwen-skill
// Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
//
// 预设生成器：以 personas/gongwen-expert.md 为唯一真源，产出各平台预设文件。
//
//   node scripts/export-presets.mjs            # 生成/更新所有平台产物
//   node scripts/export-presets.mjs --check    # 只校验产物是否与真源一致（CI 用）
//
// 产物：
//   .claude/agents/gongwen-expert.md   Claude Code subagent
//   .cursor/rules/gongwen.mdc          Cursor rule
//   dsh/index.js                       DSH 运行时 persona（仅替换 BEGIN/END 标记段）
//
// 设计原则：生成物一律不手工编辑；真源改动后重跑本脚本即可。

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const CHECK_ONLY = process.argv.includes("--check");

const SOURCE = path.join(ROOT, "personas", "gongwen-expert.md");
const CLAUDE_OUT = path.join(ROOT, ".claude", "agents", "gongwen-expert.md");
const CURSOR_OUT = path.join(ROOT, ".cursor", "rules", "gongwen.mdc");
const DSH_FILE = path.join(ROOT, "dsh", "index.js");

const BEGIN_MARK = "// BEGIN GENERATED PERSONA";
const END_MARK = "// END GENERATED PERSONA";

const BANNER = "<!-- 本文件由 scripts/export-presets.mjs 从 personas/gongwen-expert.md 生成，请勿手工编辑。 -->\n";

function readSource() {
  if (!fs.existsSync(SOURCE)) {
    throw new Error(`真源不存在: ${SOURCE}`);
  }
  return fs.readFileSync(SOURCE, "utf8");
}

/** 按 `## ` 二级标题切分真源，返回 { 标题: 正文 }（标题不含 ## 前缀）。 */
function splitSections(md) {
  const sections = {};
  const lines = md.split("\n");
  let current = null;
  let buf = [];
  const flush = () => {
    if (current) sections[current] = buf.join("\n").trimEnd();
  };
  for (const line of lines) {
    const m = line.match(/^##\s+(.+?)\s*$/);
    if (m) {
      flush();
      current = m[1];
      buf = [];
    } else if (current) {
      buf.push(line);
    }
  }
  flush();
  return sections;
}

/** 真源正文：去掉文件头说明（第一个 ## 之前的内容）。 */
function bodyAfterIntro(md) {
  const idx = md.indexOf("\n## ");
  return idx >= 0 ? md.slice(idx + 1).trim() : md.trim();
}

const TRIGGER_DESC =
  "公文全流程处理专家（gongwen-skill）。处理中文党政机关公文（.docx）时使用，" +
  "遵循 GB/T 9704《党政机关公文格式》。适用场景：写通知/请示/报告/函/会议纪要等" +
  "27 类公文；检查或修复公文格式；润色公文措辞并输出 Word 原生修订+批注；" +
  "把 Markdown 草稿转成规范公文；从标准文档学习排版样式；注入版头/版记/页码。" +
  "主动使用：用户提到\"写公文/发通知/拟函/排版公文/修复格式/润色公文/修订模式\"" +
  "或要求输出 .docx 成品公文时，应委派给本 subagent。";

const CURSOR_DESC =
  "公文全流程处理专家（gongwen-skill）。处理中文党政机关公文 .docx 时启用：" +
  "写通知/请示/报告/函/会议纪要，检查或修复公文格式，润色公文措辞，Markdown 转规范公文，" +
  "学习排版样式，注入版头/版记/页码。遵循 GB/T 9704《党政机关公文格式》。";

/** YAML 多行折叠块（>-），每行缩进两格。 */
function yamlFold(text, indent = "  ") {
  return text
    .split("\n")
    .map((l) => (l ? indent + l : indent))
    .join("\n");
}

function buildClaude(md) {
  return `---
name: gongwen-expert
description: >-
${yamlFold(TRIGGER_DESC)}
tools: Read, Write, Edit, Bash, Glob, Grep, WebFetch, WebSearch
model: inherit
---

${BANNER}
${bodyAfterIntro(md)}
`;
}

function buildCursor(md, sections) {
  // Cursor rule 宜短：只保留路径判定、格式红线、硬规则与精简命令。
  const picked = [
    "## 路径判定（A/B/C/D/E）\n\n" + (sections["路径判定（A/B/C/D/E）"] || ""),
    "## 核心命令速查\n\n" + (sections["核心命令速查"] || ""),
    "## 格式红线（GB/T 9704）\n\n" + (sections["格式红线（GB/T 9704）"] || ""),
    "## 硬规则\n\n" + (sections["硬规则"] || ""),
  ].join("\n\n");

  const intro =
    "本规则在处理中文党政机关公文时生效。业务能力由 `gongwen-skill` 提供，" +
    "**入口唯一**：统一通过 CLI `python -m gongwen <命令>` 调用，不要自行拼装底层脚本。\n\n" +
    "接到公文任务先声明：路径判定（A/B/C/D/E）+ 判定依据，再执行。";

  return `---
description: ${CURSOR_DESC}
globs: ["**/*.docx", "**/*.md", "**/*.doc"]
alwaysApply: false
---

${BANNER}
# 公文全流程处理专家（gongwen-skill）

${intro}

${picked}
`;
}

/** 把真源内容转成安全的 JS 模板字符串字面量内容（转义反引号与 ${）。 */
function toJsTemplate(text) {
  return text.replace(/\\/g, "\\\\").replace(/`/g, "\\`").replace(/\$\{/g, "\\${");
}

function buildDshPersona(md, sections) {
  // DSH persona 走中文（公文场景更贴切），由身份/文种/路径/红线/硬规则组成。
  const parts = [
    sections["身份"] || "",
    "## 执行前声明（硬门控，不可跳过）\n\n" + (sections["执行前声明（硬门控，不可跳过）"] || ""),
    "## 覆盖文种（27 类）\n\n" + (sections["覆盖文种（27 类）"] || ""),
    "## 路径判定（A/B/C/D/E）\n\n" + (sections["路径判定（A/B/C/D/E）"] || ""),
    "## 格式红线（GB/T 9704）\n\n" + (sections["格式红线（GB/T 9704）"] || ""),
    "## 硬规则\n\n" + (sections["硬规则"] || ""),
  ];
  return parts.filter(Boolean).join("\n\n").trim();
}

function renderDshFile(current, personaText) {
  if (!current.includes(BEGIN_MARK) || !current.includes(END_MARK)) {
    throw new Error(
      "dsh/index.js 缺少 persona 生成标记，请先加入：\n" +
        `  ${BEGIN_MARK}\n  ${END_MARK}`
    );
  }
  const block =
    `${BEGIN_MARK}\n` +
    `const WRITING_PERSONA = \`\n${toJsTemplate(personaText)}\n\`;\n` +
    `${END_MARK}`;
  return current.replace(
    new RegExp(`${BEGIN_MARK}[\\s\\S]*?${END_MARK}`),
    block
  );
}

function writeOrCheck(file, content, results) {
  const rel = path.relative(ROOT, file);
  const exists = fs.existsSync(file);
  const before = exists ? fs.readFileSync(file, "utf8") : "";
  if (before === content) {
    results.push({ file: rel, status: "unchanged" });
    return;
  }
  if (CHECK_ONLY) {
    results.push({ file: rel, status: "stale" });
    return;
  }
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, content, "utf8");
  results.push({ file: rel, status: exists ? "updated" : "created" });
}

function main() {
  const md = readSource();
  const sections = splitSections(md);
  const results = [];

  writeOrCheck(CLAUDE_OUT, buildClaude(md), results);
  writeOrCheck(CURSOR_OUT, buildCursor(md, sections), results);

  // DSH：只替换标记段，保留文件其余部分。
  const dshCurrent = fs.readFileSync(DSH_FILE, "utf8");
  const persona = buildDshPersona(md, sections);
  const dshNext = renderDshFile(dshCurrent, persona);
  writeOrCheck(DSH_FILE, dshNext, results);

  for (const r of results) {
    const tag =
      r.status === "stale"
        ? "STALE"
        : r.status === "unchanged"
          ? "ok"
          : r.status;
    console.log(`  [${tag}] ${r.file}`);
  }

  if (CHECK_ONLY) {
    const stale = results.filter((r) => r.status === "stale");
    if (stale.length) {
      console.error(`\n❌ ${stale.length} 个产物与真源不一致，请运行 node scripts/export-presets.mjs`);
      process.exit(1);
    }
    console.log("\n✅ 所有产物与真源一致");
  } else {
    console.log("\n生成完成。请检查 git diff 后提交。");
  }
}

main();

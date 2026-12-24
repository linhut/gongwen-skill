#!/usr/bin/env node
// gongwen-skill 版本号一键 bump 脚本
// (c) 2026 Jose AI (https://www.linhut.cn)
// https://github.com/linhut/gongwen-skill
// Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
//
// 用法:
//   node scripts/bump-version.js <X.Y.Z> [--dry-run]   指定目标版本
//   node scripts/bump-version.js --patch [--dry-run]   递增 PATCH
//   node scripts/bump-version.js --minor [--dry-run]   递增 MINOR
//   node scripts/bump-version.js --major [--dry-run]   递增 MAJOR
//
// 所有版本字段先校验并生成完整替换计划，再以同目录临时文件原子替换；
// 任一步失败都会回滚已替换文件，不自动 commit/tag/push。

import { existsSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(__dirname, "..");
const SEMVER = /^\d+\.\d+\.\d+$/;

function pathOf(file) { return join(ROOT, file); }
function read(file) { return readFileSync(pathOf(file), "utf8"); }
function readVersion(file, re) {
  const m = read(file).match(re);
  if (!m) throw new Error("无法在 " + file + " 中读取版本号");
  return m[1];
}
function cmp(a, b) {
  const A = a.split(".").map(Number), B = b.split(".").map(Number);
  return (A[0] - B[0]) || (A[1] - B[1]) || (A[2] - B[2]);
}
function atomicWrite(file, content) {
  const target = pathOf(file);
  const temporary = `${target}.${process.pid}.tmp`;
  try {
    writeFileSync(temporary, content, "utf8");
    renameSync(temporary, target);
  } finally {
    rmSync(temporary, { force: true });
  }
}

const plans = [
  { file: "pyproject.toml", re: /(version\s*=\s*")[\d.]+(")/, label: "代码版本", code: true },
  { file: "gongwen/__init__.py", re: /(__version__\s*=\s*")[\d.]+(")/, label: "代码版本", code: true },
  { file: "gongwen/_legacy.py", re: /(__version__\s*=\s*")[\d.]+(")/, label: "代码版本", code: true },
  { file: "package.json", re: /("version"\s*:\s*")[\d.]+(")/, label: "代码版本", code: true },
  { file: ".claude-plugin/plugin.json", re: /("version"\s*:\s*")[\d.]+(")/, label: "插件清单", code: true },
  { file: ".claude-plugin/marketplace.json", re: /("version"\s*:\s*")[\d.]+(")/, label: "插件市场清单", code: true },
  { file: "prompts/usage-prompts.md", re: /(Skill 版本:\s*v)[\d.]+/, label: "文档版本" },
  { file: "dsh/index.js", re: /(gongwen-skill,\s*v)[\d.]+(\+)/, label: "文档版本" },
  { file: "README.md", re: null, label: "安装与回退文档" },
];

function fail(message) {
  console.error(message);
  process.exit(1);
}

const argv = process.argv.slice(2);
const dryRun = argv.includes("--dry-run");
if (argv.includes("--help") || argv.includes("-h")) {
  console.log("用法: node scripts/bump-version.js <X.Y.Z> | --patch|--minor|--major [--dry-run]");
  process.exit(0);
}
const modes = ["--patch", "--minor", "--major"].filter((mode) => argv.includes(mode));
const positional = argv.filter((arg) => !arg.startsWith("--"));
if (positional.length > 1 || (positional.length && modes.length) || modes.length > 1) {
  fail("只能指定一个目标版本或一种递增模式");
}

let current;
try {
  current = readVersion("pyproject.toml", /version\s*=\s*"(\d+\.\d+\.\d+)"/);
} catch (error) {
  fail(error.message);
}

const originals = new Map();
const replacements = new Map();
const missing = [];
for (const plan of plans) {
  if (!existsSync(pathOf(plan.file))) {
    missing.push(plan.file);
    continue;
  }
  const content = read(plan.file);
  originals.set(plan.file, content);
  if (plan.file === "README.md") plan.re = new RegExp(current.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "g");
  if (!plan.re.test(content)) missing.push(plan.file + "（未匹配到版本号模式）");
}
if (missing.length) {
  fail("以下文件缺失或版本号模式未匹配，未写入任何文件：\n  - " + missing.join("\n  - "));
}

// 四个代码版本字段必须从事务开始时就一致，避免“同版本早退”掩盖漂移。
for (const plan of plans.filter((item) => item.code)) {
  const match = originals.get(plan.file).match(plan.re);
  const value = match?.[0].match(/\d+\.\d+\.\d+/)?.[0];
  if (value !== current) fail(`版本字段已漂移：${plan.file}=${value || "?"}，pyproject.toml=${current}；未写入任何文件`);
}

let nextVer = positional[0] || null;
if (!nextVer && modes.length) {
  const [major, minor, patch] = current.split(".").map(Number);
  nextVer = modes[0] === "--major" ? `${major + 1}.0.0`
    : modes[0] === "--minor" ? `${major}.${minor + 1}.0`
    : `${major}.${minor}.${patch + 1}`;
}
if (!nextVer) fail("用法: node scripts/bump-version.js <X.Y.Z> | --patch|--minor|--major [--dry-run]");
if (!SEMVER.test(nextVer)) fail("版本号格式错误: " + nextVer + "（应为 X.Y.Z）");
if (cmp(nextVer, current) < 0) fail("拒绝降级: 当前 " + current + " -> 目标 " + nextVer);
if (nextVer === current) {
  console.log("当前版本已是 " + current + "，全部版本字段一致，无变更");
  process.exit(0);
}

for (const plan of plans) {
  const before = originals.get(plan.file);
  const after = plan.file === "README.md"
    ? before.split(current).join(nextVer)
    : before.replace(plan.re, "$1" + nextVer + "$2");
  if (after === before) fail("替换失败: " + plan.file + "（内容未变化），未写入任何文件");
  replacements.set(plan.file, after);
}

const today = new Date().toISOString().slice(0, 10);
const entry = `## v${nextVer} (${today})\n\n### Added\n- （待补充发布条目）\n\n`;
if (existsSync(pathOf("CHANGELOG.md"))) {
  const changelog = read("CHANGELOG.md");
  originals.set("CHANGELOG.md", changelog);
  const lines = changelog.split("\n");
  let index = lines.findIndex((line) => /^##\s+v/.test(line));
  if (index === -1) index = 0;
  lines.splice(index, 0, entry.replace(/\n$/, ""));
  replacements.set("CHANGELOG.md", lines.join("\n"));
}

if (dryRun) {
  console.log(`[dry-run] 目标版本: ${current} -> ${nextVer}`);
  for (const plan of plans) console.log(`  将更新 ${plan.file} [${plan.label}]`);
  if (replacements.has("CHANGELOG.md")) console.log(`  将插入 CHANGELOG.md 顶部: ## v${nextVer} (${today})`);
  console.log("[dry-run] 未写盘。");
  process.exit(0);
}

const committed = [];
try {
  for (const [file, content] of replacements) {
    atomicWrite(file, content);
    committed.push(file);
  }
  // 提交后重新读取全部计划字段；校验失败同样触发完整回滚。
  for (const plan of plans) {
    const value = plan.file === "README.md"
      ? (read(plan.file).includes(nextVer) && !read(plan.file).includes(current) ? nextVer : null)
      : read(plan.file).match(plan.re)?.[0].match(/\d+\.\d+\.\d+/)?.[0];
    if (value !== nextVer) throw new Error(`写后校验失败：${plan.file}=${value || "?"}`);
  }
} catch (error) {
  for (const file of committed.reverse()) atomicWrite(file, originals.get(file));
  fail(`版本更新失败，已回滚 ${committed.length} 个文件：${error.message}`);
}

console.log(`✅ 版本已原子更新: ${current} -> ${nextVer}`);
for (const file of replacements.keys()) console.log("  更新 " + file);
console.log("✅ 全部代码与文档版本字段一致");
console.log(`\n提示: 请补充 CHANGELOG.md，确认后提交并打 tag v${nextVer}。`);

// ── WorkBuddy 市场包同步提醒（技能 + 专家，两个独立分发物）──
console.log("");
console.log("┌──────────────────────────────────────────────────────────────┐");
console.log("│ ⚠️  WorkBuddy 需要重建并上传：① 技能包  ② 专家包（均独立审核）│");
console.log("└──────────────────────────────────────────────────────────────┘");
console.log(`  ① 技能包：python scripts/build_workbuddy_package.py`);
console.log(`     → release-workbuddy-market/gongwen-toolkit-${nextVer}.zip`);
console.log(`  ② 专家包：python scripts/build_workbuddy_expert.py`);
console.log(`     → release-workbuddy-market/gongwen-official-doc-experts-${nextVer}.zip`);
console.log(`  上传：open.workbuddy.cn → 技能 / 专家 → 更新版本（版本须 >${current}）→ 提交审核`);

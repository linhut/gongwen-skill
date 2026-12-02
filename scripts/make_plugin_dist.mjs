#!/usr/bin/env node
/**
 * 生成 DSH 插件副本（可分发目录 / zip）。
 *
 * 为什么需要这个脚本：仓库 `.gitattributes` 里 `assets/ export-ignore`（字体 11MB
 * 故意不进 git archive / npm 包），所以 `git archive` 出来的副本只有 2MB，缺
 * assets/fonts 会导致首次用字体时联网下载——内网直接卡死。手动 `cp -r assets`
 * 又容易漏、容易忘，且每次发布的清单要跟 package.json 的 `files` 白名单一致。
 *
 * 本脚本固化这一流程：
 *   1. 读 package.json 的 `files` 白名单（发布清单的单一真源）
 *   2. 只取 git 里确实存在的路径做 `git archive`
 *   3. 单独补 `assets/`（字体 + 模板）
 *   4. 逐项校验关键文件，缺一即失败退出（避免"发布出去才发现少了东西"）
 *   5. 可选打成 zip，供本机安装 / 内网分发
 *
 * 用法：
 *   node scripts/make_plugin_dist.mjs                 # 输出到 .dist/gongwen-skill
 *   node scripts/make_plugin_dist.mjs --zip           # 再打一个 zip
 *   node scripts/make_plugin_dist.mjs --out D:/tmp/x  # 指定输出目录
 *
 * (c) 2026 Jose AI (https://www.linhut.cn) - MIT License
 */
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';

const ROOT = path.resolve(import.meta.dirname, '..');

function arg(name, fallback = '') {
  const i = process.argv.indexOf(`--${name}`);
  return i >= 0 && process.argv[i + 1] && !process.argv[i + 1].startsWith('--')
    ? process.argv[i + 1]
    : fallback;
}

const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'));
const version = pkg.version;
const outDir = path.resolve(ROOT, arg('out', path.join('.dist', 'gongwen-skill')));
const wantZip = process.argv.includes('--zip');

function run(cmd, args, opts = {}) {
  const r = spawnSync(cmd, args, { cwd: ROOT, encoding: 'buffer', ...opts });
  if (r.status !== 0) {
    const err = (r.stderr || Buffer.from('')).toString('utf8').trim();
    throw new Error(`${cmd} ${args.join(' ')} 失败(${r.status}): ${err}`);
  }
  return r.stdout;
}

// ---- 1. 白名单 → 只保留 git 里存在的路径 -------------------------------
const tracked = run('git', ['ls-tree', '-r', '--name-only', 'HEAD'])
  .toString('utf8')
  .split('\n')
  .filter(Boolean);

const wanted = [...(pkg.files || []), 'package.json'];  // package.json 不在 files 里但必须带上
const archivePaths = [];
const missing = [];
for (const entry of wanted) {
  const clean = entry.replace(/\/$/, '');
  const hit = tracked.some((f) => f === clean || f.startsWith(`${clean}/`));
  if (hit) archivePaths.push(clean);
  else missing.push(clean);
}
if (missing.length) {
  console.warn(`⚠️  package.json files 中这些路径 git 里没有（已跳过）：${missing.join(', ')}`);
}
if (!archivePaths.length) throw new Error('package.json files 白名单一个都没命中，检查仓库状态');

// ---- 2. git archive → 解包到输出目录 ------------------------------------
fs.rmSync(outDir, { recursive: true, force: true });
fs.mkdirSync(outDir, { recursive: true });

const tarFile = path.join(ROOT, '.dist', 'plugin-src.tar');
fs.mkdirSync(path.dirname(tarFile), { recursive: true });
// 直接 -o 落盘，避免把 14MB tar 塞进子进程 stdout（maxBuffer 会截断/kill）
run('git', ['archive', '--format=tar', '-o', tarFile, 'HEAD', '--', ...archivePaths]);

// Windows 自带 bsdtar 会把 "C:/x" 当成远端主机（冒号）→ 统一转成相对 ROOT 的路径
function tarPath(p) {
  const rel = path.relative(ROOT, p);
  return rel && !rel.startsWith('..') ? rel.split(path.sep).join('/') : p;
}

const extract = spawnSync('tar', ['-xf', tarPath(tarFile), '-C', tarPath(outDir)], { cwd: ROOT });
if (extract.status !== 0) {
  throw new Error(`tar 解包失败：${(extract.stderr || Buffer.from('')).toString('utf8')}`);
}
fs.rmSync(tarFile, { force: true });

// ---- 3. 单独补 assets/（export-ignore，git archive 拿不到）--------------
const assetsSrc = path.join(ROOT, 'assets');
if (!fs.existsSync(assetsSrc)) throw new Error('仓库里没有 assets/ 目录，无法补齐字体与模板');
fs.cpSync(assetsSrc, path.join(outDir, 'assets'), { recursive: true });

// ---- 4. 校验清单 --------------------------------------------------------
const checks = [
  ['dsh/index.js', 'DSH 插件入口'],
  ['dsh/client.js', 'DSH 设置页'],
  ['cordis.patch.yml', '插件补丁清单'],
  ['SKILL.md', '技能说明'],
  ['package.json', '包描述（体积/版本凭据）'],
  ['etc/redheader_sample.json', '版式示例（letter.yaml 引用）'],
  ['engine/font_embed.py', '字体嵌入模块'],
  ['engine/templates', '内置模板目录'],
  ['rules/official', '规则目录'],
  ['assets/fonts', '字体目录'],
  ['references', '渐进加载操作手册目录（SKILL.md 拆分件，v2.25）'],
];
const problems = [];
for (const [rel, label] of checks) {
  if (!fs.existsSync(path.join(outDir, rel))) problems.push(`${label} 缺失：${rel}`);
}

const fontFiles = fs.existsSync(path.join(outDir, 'assets', 'fonts'))
  ? fs.readdirSync(path.join(outDir, 'assets', 'fonts')).filter((f) => /\.(ttf|otf|ttc)$/i.test(f))
  : [];
if (fontFiles.length < 3) problems.push(`assets/fonts 只有 ${fontFiles.length} 个字体文件（应 ≥3）`);

const ruleCount = fs.existsSync(path.join(outDir, 'rules', 'official'))
  ? fs.readdirSync(path.join(outDir, 'rules', 'official')).filter((f) => f.endsWith('.yaml')).length
  : 0;
if (ruleCount < 20) problems.push(`rules/official 只有 ${ruleCount} 个 yaml（应 ≥20）`);

// 版本哨兵：产物必须与主仓版本一致。防线：Windows 下 outDir 里偶发句柄锁会让
// rmSync(force) 静默半删、解包覆盖不全，残留旧版文件（v2.24.0 本轮实测踩中）。
try {
  const distVer = JSON.parse(fs.readFileSync(path.join(outDir, 'package.json'), 'utf8')).version;
  const repoVer = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8')).version;
  if (distVer !== repoVer) problems.push(`产物版本不一致：dist=${distVer} 但主仓=${repoVer}（outDir 清理不彻底，重跑一次构建）`);
} catch {
  problems.push('outDir/package.json 不可读——产物不完整');
}

function dirSize(p) {
  let total = 0;
  for (const e of fs.readdirSync(p, { withFileTypes: true })) {
    const full = path.join(p, e.name);
    total += e.isDirectory() ? dirSize(full) : fs.statSync(full).size;
  }
  return total;
}
const sizeMB = (dirSize(outDir) / 1024 / 1024).toFixed(1);
// 产物不得混入构建残留（audit H-3：build/lib 陈旧副本曾污染统计、有误分发风险）
for (const junk of ['build', 'dist', 'gongwen_skill.egg-info', 'node_modules', '.pytest_cache']) {
  if (fs.existsSync(path.join(outDir, junk))) {
    problems.push(`产物目录混入构建残留：${junk}/（git archive 白名单不应包含它）`);
  }
}
// 死代码哨兵：审计确认 ooxml_workflow.py 无调用方且带休眠 Zip Slip（extractall），不得回归
if (fs.existsSync(path.join(outDir, 'engine', 'core', 'document', 'ooxml_workflow.py'))) {
  problems.push('死代码回归：engine/core/document/ooxml_workflow.py（v2.23.1 已删除，勿恢复）');
}
if (problems.length) {
  console.error('❌ 插件副本校验未通过：');
  for (const p of problems) console.error(`   - ${p}`);
  process.exit(1);
}

console.log(`✅ 插件副本已生成：${outDir}`);
console.log(`   版本 ${version}  体积 ${sizeMB} MB  字体 ${fontFiles.length} 个  规则 ${ruleCount} 个`);

// ---- 5. 可选打 zip ------------------------------------------------------
if (wantZip) {
  const zipName = `gongwen-skill-${version}-plugin.zip`;
  const zipPath = path.join(ROOT, '.dist', zipName);
  fs.rmSync(zipPath, { force: true });
  const r = spawnSync('tar', ['-a', '-c', '-f', tarPath(zipPath),
    '-C', tarPath(path.dirname(outDir)), path.basename(outDir)], { cwd: ROOT });
  if (r.status !== 0) throw new Error(`压缩失败：${(r.stderr || Buffer.from('')).toString('utf8')}`);
  console.log(`📦 ${zipPath}（${(fs.statSync(zipPath).size / 1024 / 1024).toFixed(1)} MB）`);
}

// 公文全流程处理专家 - DSH plugin bridge (gongwen-skill, v2.40.1+)
// (c) 2026 Jose AI (https://www.linhut.cn)
// https://github.com/linhut/gongwen-skill
// Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
//
// 兼容目标：DSH 0.1.2+ ~ 0.2.3+（含预发布线）
// 设计要点（0.2.x 适配）：
// 1) 设置双路径（能力探测，不做版本判断）
//    - 0.2.x：Config(schemastery, volatile) 即设置文档数据源 + ctx.settings.configure({auto:false})
//    - 0.1.x：ctx.settings.register(ns, schema) + scope.watch
//    两条路径都把值镜像到 ~/.gongwen-skill/dsh-config.json（CLI 侧兼容，派生缓存）
// 2) SDK 惰性解析：defineTool / schemastery 缺失时降级，不让整个插件加载失败
// 3) 子进程硬化：解释器探测 / 超时 / 输出上限 / 进程树终止
// 4) 参数归一化：camelCase → kebab-case（修 call() 传 docType 会拼成 --docType）
//
// 不影响其他 Agent 运行：本文件只被 DSH 加载；不改变 CLI 参数、输出与 SKILL.md。

import { spawn, spawnSync } from "node:child_process";
import { createRequire } from "node:module";
import { existsSync, readFileSync, writeFileSync, mkdirSync, copyFileSync, renameSync } from "node:fs";
import { delimiter, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { homedir } from "node:os";
import { StringDecoder } from "node:string_decoder";

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);
const require_ = createRequire(import.meta.url);

// ── SDK 惰性解析（optional peer 不应导致插件加载失败）────────────────────────
// DSH ParameterSchemaSpec 使用「隐式对象根 + 属性级 required」简写。
// SDK 缺失时也必须编译为 JSON Schema；原样透传会被 OpenAI 兼容上游拒绝。
function _value_spec_to_json_schema(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return value;
  const { required: _required, ...rest } = value;
  if (rest.type === "json") return {};
  if (Array.isArray(rest.oneOf)) return { oneOf: rest.oneOf.map(_value_spec_to_json_schema) };
  const out = { ...rest };
  if (out.properties && typeof out.properties === "object") {
    if (!out.type) out.type = "object";
    out.properties = Object.fromEntries(
      Object.entries(out.properties).map(([key, item]) => [key, _value_spec_to_json_schema(item)]),
    );
  }
  if (out.items) out.items = _value_spec_to_json_schema(out.items);
  if (out.additionalProperties && typeof out.additionalProperties === "object") {
    out.additionalProperties = _value_spec_to_json_schema(out.additionalProperties);
  }
  return out;
}

function _parameter_spec_to_json_schema(spec) {
  const properties = {};
  const required = [];
  for (const [key, value] of Object.entries(spec ?? {})) {
    if (value && value.required === true) required.push(key);
    properties[key] = _value_spec_to_json_schema(value);
  }
  return { type: "object", properties, ...(required.length ? { required } : {}) };
}

function _native_define_tool(def) {
  return {
    ...def,
    parameters: _parameter_spec_to_json_schema(def.parameters),
    ...(def.output ? {
      output: { ...def.output, schema: _value_spec_to_json_schema(def.output.schema) },
    } : {}),
  };
}

let defineTool = _native_define_tool;
let Schema = null;
try {
  const tools = require_("@deepseek-ai/dsh-tools");
  if (typeof tools?.defineTool === "function") defineTool = tools.defineTool;
} catch (error) {
  // 能被 ctx.tools.register 接受不等于能出宿主；降级必须可见且仍输出合法 schema。
  console.warn?.(
    `[gongwen-skill] dsh-tools 不可用，已启用本地 schema 编译兜底：${error?.code ?? error?.message}`,
  );
}
try {
  const sm = require_("@deepseek-ai/schemastery");
  Schema = sm?.default ?? sm ?? null;
  if (!Schema?.object) Schema = null;
} catch {
  Schema = null;
}

// DSH 插件配置文件路径（CLI 侧事实缓存；settings 命名空间是 DSH 侧编辑入口）
// GONGWEN_CONFIG_DIR 可重定向（测试隔离 / 多环境共存）
const APP_DATA_DIR = process.env.GONGWEN_CONFIG_DIR || join(homedir(), ".gongwen-skill");
const CONFIG_FILE = join(APP_DATA_DIR, "dsh-config.json");
const DEFAULTS_FILE = join(resolve(__dirname, ".."), "etc", "dsh-config-defaults.json");

// settings 命名空间（官方要求小写 kebab-case；与客户端设置页同名配对）
const SETTINGS_NS = "gongwen-skill";

const FORBIDDEN_PATH_KEYS = new Set(["__proto__", "prototype", "constructor"]);
const CONFIG_FIELD_TYPES = Object.freeze({
  default_doc_type: "string",
  "page_setup.margins.top": "string",
  "page_setup.margins.bottom": "string",
  "page_setup.margins.left": "string",
  "page_setup.margins.right": "string",
  "output.overwrite": "boolean",
  "output.keep_backup": "boolean",
  "layout.auto_inject": "boolean",
  "layout.header.enabled": "boolean",
  "layout.header.org_name": "string",
  "layout.header.doc_number": "string",
  "layout.header.signer": "string",
  "layout.footer.enabled": "boolean",
  "layout.footer.cc": "string",
  "layout.footer.printer": "string",
  "layout.footer.print_date": "string",
  "layout.signature.unit": "string",
  "layout.signature.date": "string",
});

// 系统提示段落名（官方约定 plugin:<name>，重复注册会抛错）
const SECTION_NAME = "plugin:gongwen-skill";
const SECTION_ORDER = 100;

// AI 工作指引（模型可见的能力说明；工具 schema 由注册表自动注入）
const GONGWEN_GUIDANCE = `本机已安装公文全流程处理专家 插件（gongwen-skill）。能力：.docx 公文全流程——列出公文类型（list-types）、解析文档（parse）、格式检查（check）、自动修复（optimize）、内容修订对比版（optimize-content）、模板生成（template）、样式学习（style-learn/style-list）、全面诊断（doctor）、自动修复（repair）、Markdown 转公文（md2docx）、JSON 模型生成（generate）、版头/版记/页码注入（header/footer/pagenum）、首句加粗（bold-first）、一键格式修复（fix-common）、桌签生成（table-signs）、审稿流转单（review）、完整审校（full-review）、文档审计（audit）、规则管理（rule-export/import/list）、版本自检（check-update）、会话交接（handoff）、字体管理（font）。覆盖通知/请示/报告/函/会议纪要等 27 类文种。完全自包含，无需数据库或后端服务。用户提到「公文 / 红头文件 / 版式 / 排版 / 格式检查 / 公文模板 / 样式学习 / 自定义模板 / 党政机关公文」时即指本插件。DSH 插件支持配置化排版参数（页边距/行距/字体等）：在 系统设置 → 文档样式配置 中调整，写入官方 settings 命名空间并同步到 ~/.gongwen-skill/dsh-config.json。版头（发文机关标志/发文字号/签发人）、版记（抄送机关/印发机关/印发日期）、落款单位与成文日期也在此配置——这些值同一单位每篇公文通常一样，**已配置时不要再向用户逐项询问**：生成文档后直接运行 python -m gongwen layout <文件>（默认套用设置值，无需再传参数），插件在生成类命令指定了 -o 时也会按「注入行为」开关自动补；只有用户明确要求更换时才问。`;

// ── Config：0.2.x 设置文档数据源 ─────────────────────────────────────────────
// volatile() 在 0.1.x 的 schemastery 上不存在，这里做无操作降级。
const _vol = (node) => (typeof node?.volatile === "function" ? node.volatile() : node);

export const Config = Schema
  ? Schema.object({
    default_doc_type: _vol(Schema.string().default("notice").description("默认公文类型")),
    page_setup: Schema.object({
      margins: Schema.object({
        top: _vol(Schema.string().default("2.8cm").description("上边距")),
        bottom: _vol(Schema.string().default("2.8cm").description("下边距")),
        left: _vol(Schema.string().default("2.7cm").description("左边距")),
        right: _vol(Schema.string().default("2.7cm").description("右边距")),
      }).description("页边距"),
    }).description("页面设置"),
    output: Schema.object({
      overwrite: _vol(Schema.boolean().default(false).description("允许覆盖已有输出文件")),
      keep_backup: _vol(Schema.boolean().default(true).description("覆盖前保留 .bak 备份")),
    }).description("输出行为"),
    // 版头 / 版记 / 落款：同一单位几乎每篇公文都一样，配一次后由桥接层自动套用，
    // 不必在每次生成前询问（GB/T 9704 版头=机关标志+文号+红线，版记=抄送+印发机关+日期）
    layout: Schema.object({
      auto_inject: _vol(Schema.boolean().default(false).description("生成后自动注入版头/版记")),
      header: Schema.object({
        enabled: _vol(Schema.boolean().default(true).description("启用版头注入")),
        org_name: _vol(Schema.string().default("").description("发文机关标志")),
        doc_number: _vol(Schema.string().default("").description("发文字号")),
        signer: _vol(Schema.string().default("").description("签发人（上行文）")),
      }).description("版头"),
      footer: Schema.object({
        enabled: _vol(Schema.boolean().default(true).description("启用版记注入")),
        cc: _vol(Schema.string().default("").description("抄送机关")),
        printer: _vol(Schema.string().default("").description("印发机关")),
        print_date: _vol(Schema.string().default("").description("印发日期")),
      }).description("版记"),
      signature: Schema.object({
        unit: _vol(Schema.string().default("").description("落款单位")),
        date: _vol(Schema.string().default("").description("成文日期")),
      }).description("落款"),
    }).description("版头 / 版记 / 落款"),
  })
  : undefined;

// 定位 gongwen CLI 真实安装根目录
function _resolve_gongwen_root() {
  const projectRoot = resolve(__dirname, "..");
  if (existsSync(join(projectRoot, "gongwen", "__init__.py")) || existsSync(join(projectRoot, "pyproject.toml"))) {
    return projectRoot;
  }
  throw new Error(`\
gongwen-skill plugin bridge 无法定位 gongwen 包 \
(projectRoot=${projectRoot} 未找到 gongwen/__init__.py 或 pyproject.toml). \
请确认插件正确安装在 ~/.dsh/profiles/web/node_modules/gongwen-skill`);
}

// camelCase / snake_case → kebab-case（CLI 参数名唯一形态）
function _kebab(key) {
  return String(key)
    .replace(/([a-z0-9])([A-Z])/g, "$1-$2")
    .replace(/_/g, "-")
    .toLowerCase();
}

// 把命令对象转为 args 数组
function _to_cli_args(args, positionalKeys = []) {
  const cliArgs = [];
  const posSet = new Set(positionalKeys);
  for (const pk of positionalKeys) {
    if (args[pk] !== undefined && args[pk] !== null && args[pk] !== false) {
      cliArgs.push(String(args[pk]));
      break;
    }
  }
  for (const [rawKey, v] of Object.entries(args)) {
    if (posSet.has(rawKey) || rawKey === "extra") continue;
    if (v === undefined || v === null || v === false) continue;
    const key = _kebab(rawKey);
    if (key.startsWith("_")) continue;
    if (v === true) {
      cliArgs.push(`--${key}`);
    } else {
      cliArgs.push(`--${key}`, String(v));
    }
  }
  return cliArgs;
}

// 各命令的位置参数定义（CLI 是唯一业务入口，此处仅转发）
const POSITIONAL_ARGS = {
  template: ["type", "doc-type", "docType"],
  parse: ["input"],
  check: ["input"],
  optimize: ["input"],
  generate: ["input"],
  header: ["input"],
  footer: ["input"],
  layout: ["input"],
  pagenum: ["input"],
  md2docx: ["input"],
  "optimize-content": ["input"],
  "bold-first": ["input"],
  "fix-common": ["input"],
  "table-signs": ["input"],
  "full-review": ["input"],
  "style-learn": ["input"],
  "style-fingerprint": ["input"],
  audit: ["input"],
  review: ["doc_type", "docType", "doc-type", "type"],
  "rule-export": ["type"],
  draft: ["input"],
  "rule-import": ["key"],
  font: ["action"],
  render: ["input"],
  "policy-search": ["query"],
};

// 支持 --config-overrides 的命令列表
const CONFIG_OVERRIDE_COMMANDS = new Set([
  "template", "check", "optimize", "md2docx", "draft", "full-review",
]);

// 支持 --doc-type 的命令列表
const DOC_TYPE_COMMANDS = new Set([
  "check", "optimize", "md2docx", "full-review", "draft",
]);

// 生成类命令：产物是 .docx 且可能需要在生成后补版头/版记
const GENERATION_COMMANDS = new Set(["template", "md2docx", "draft", "generate"]);
const IN_PLACE_OUTPUT_COMMANDS = new Set(["header", "footer", "layout", "pagenum"]);

// 接受"落款单位 / 成文日期"参数的命令（设置页 layout.signature 作为默认值注入）
const SIGNATURE_COMMANDS = new Set(["md2docx", "draft"]);

// 不属于规则覆盖项、不能塞进 --config-overrides 的配置段
const NON_RULE_CONFIG_KEYS = new Set(["default_doc_type", "layout", "output"]);

// 读取 DSH 配置（每次调用时读取，支持热更新）
function _read_config() {
  try {
    if (!existsSync(CONFIG_FILE)) return null;
    const raw = readFileSync(CONFIG_FILE, "utf-8");
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

// 读取默认配置模板
function _read_defaults() {
  try {
    if (!existsSync(DEFAULTS_FILE)) return {};
    return JSON.parse(readFileSync(DEFAULTS_FILE, "utf-8"));
  } catch {
    return {};
  }
}

function _preflightOutput(command, args, config, cwd, options = {}) {
  if (options.skipOutputPolicy) return null;
  const configured = config && typeof config.output === "object" ? config.output : {};
  const overwrite = configured.overwrite === true;
  const keepBackup = configured.keep_backup !== false;
  const requested = args.output || args.o;
  const output = requested || (IN_PLACE_OUTPUT_COMMANDS.has(command) ? args.input : null);
  if (!output || output === "-") return null;
  const path = resolve(cwd, String(output));
  if (!existsSync(path)) return null;
  if (!overwrite) {
    return {
      success: false,
      error: `输出文件已存在，未执行命令：${path}。请在“输出行为”中允许覆盖，或更换输出路径。`,
      output: path,
    };
  }
  if (keepBackup) {
    const backup = `${path}.bak`;
    try {
      copyFileSync(path, backup);
    } catch (e) {
      return {
        success: false,
        error: `覆盖前备份失败，未执行命令：${e?.message || e}`,
        output: path,
        backup,
      };
    }
  }
  return null;
}

// 写入配置文件（原子：临时文件 + rename）
function _write_config(config) {
  mkdirSync(APP_DATA_DIR, { recursive: true });
  const body = JSON.stringify(config, null, 2);
  const tmp = `${CONFIG_FILE}.tmp-${process.pid}`;
  try {
    writeFileSync(tmp, body, "utf-8");
    renameSync(tmp, CONFIG_FILE);
  } catch {
    // 网络盘 / 被占用时退回直接覆盖
    writeFileSync(CONFIG_FILE, body, "utf-8");
  }
}

// 深度获取嵌套属性
function _deep_get(obj, path) {
  const keys = path.split(".");
  let cur = obj;
  for (const k of keys) {
    if (FORBIDDEN_PATH_KEYS.has(k)) return undefined;
    if (cur === null || cur === undefined || typeof cur !== "object") return undefined;
    cur = cur[k];
  }
  return cur;
}

// 深度设置嵌套属性
function _deep_set(obj, path, value) {
  const keys = path.split(".");
  if (keys.some((k) => !k || FORBIDDEN_PATH_KEYS.has(k))) {
    throw new Error("非法配置路径");
  }
  let cur = obj;
  for (let i = 0; i < keys.length - 1; i++) {
    if (cur[keys[i]] === undefined || cur[keys[i]] === null || typeof cur[keys[i]] !== "object") {
      cur[keys[i]] = Object.create(null);
    }
    cur = cur[keys[i]];
  }
  cur[keys[keys.length - 1]] = value;
}

// 深度合并（只覆盖 patch 中出现的键，保留页眉距/正文格式等未管理字段）
function _deep_merge(base, patch) {
  if (patch === null || patch === undefined || typeof patch !== "object" || Array.isArray(patch)) return patch;
  const out = Object.create(null);
  if (base && typeof base === "object" && !Array.isArray(base)) {
    for (const [k, v] of Object.entries(base)) {
      if (!FORBIDDEN_PATH_KEYS.has(k)) out[k] = v;
    }
  }
  for (const [k, v] of Object.entries(patch)) {
    if (FORBIDDEN_PATH_KEYS.has(k)) continue;
    if (v !== null && typeof v === "object" && !Array.isArray(v)) out[k] = _deep_merge(out[k], v);
    else out[k] = v;
  }
  return out;
}

// 把 Config 引用（volatile 的 .get()）摊平为纯 JSON
function _materialize(value, depth = 0) {
  if (value === null || value === undefined || depth > 8) return value;
  if (typeof value === "function") return undefined;
  if (typeof value === "object" && typeof value.get === "function" && typeof value.set === "function") {
    try {
      return _materialize(value.get(), depth + 1);
    } catch {
      return undefined;
    }
  }
  if (Array.isArray(value)) return value.map((v) => _materialize(v, depth + 1));
  if (typeof value === "object") {
    const out = Object.create(null);
    for (const [k, v] of Object.entries(value)) {
      if (k.startsWith("_") || FORBIDDEN_PATH_KEYS.has(k)) continue;
      const next = _materialize(v, depth + 1);
      if (next !== undefined) out[k] = next;
    }
    return out;
  }
  return value;
}

// 处理 config 命令
function _handle_config(args) {
  const action = args.action || "show";

  if (action === "init") {
    if (existsSync(CONFIG_FILE)) {
      return { success: false, error: `配置文件已存在: ${CONFIG_FILE}，如需重置请使用 action: 'reset'` };
    }
    const defaults = _read_defaults();
    const config = {};
    for (const [k, v] of Object.entries(defaults)) {
      if (!k.startsWith("_")) config[k] = v;
    }
    _write_config(config);
    return { success: true, message: `配置已初始化: ${CONFIG_FILE}`, config };
  }

  if (action === "show") {
    const config = _read_config();
    if (!config) {
      return {
        success: true,
        message: "尚未创建配置文件。运行 config --action init 创建默认配置，或使用 --action set 设置单项。",
        config_file: CONFIG_FILE,
        config: null,
      };
    }
    return { success: true, config, config_file: CONFIG_FILE };
  }

  if (action === "get") {
    const key = args.key;
    if (!key) return { success: false, error: "缺少 key 参数" };
    const config = _read_config() || _read_defaults();
    const value = _deep_get(config, key);
    return { success: true, key, value, config_file: CONFIG_FILE };
  }

  if (action === "set") {
    const key = args.key;
    const value = args.value;
    if (!key) return { success: false, error: "缺少 key 参数" };
    const expectedType = CONFIG_FIELD_TYPES[key];
    if (!expectedType || key.split(".").some((k) => FORBIDDEN_PATH_KEYS.has(k))) {
      return { success: false, error: `不允许的配置路径: ${key}。仅支持 schema 声明的字段。` };
    }
    let config = _read_config();
    if (!config) {
      const defaults = _read_defaults();
      config = {};
      for (const [k, v] of Object.entries(defaults)) {
        if (!k.startsWith("_")) config[k] = v;
      }
    }
    let parsed = value;
    if (typeof value === "string") {
      if (value === "true") parsed = true;
      else if (value === "false") parsed = false;
      else if (/^-?\d+(\.\d+)?$/.test(value)) parsed = parseFloat(value);
      else {
        try {
          parsed = JSON.parse(value);
        } catch {
          parsed = value;
        }
      }
    }
    if (typeof parsed !== expectedType) {
      return { success: false, error: `${key} 必须是 ${expectedType} 类型` };
    }
    _deep_set(config, key, parsed);
    _write_config(config);
    return { success: true, message: `已设置 ${key} = ${JSON.stringify(parsed)}`, config };
  }

  if (action === "reset") {
    const defaults = _read_defaults();
    const config = {};
    for (const [k, v] of Object.entries(defaults)) {
      if (!k.startsWith("_")) config[k] = v;
    }
    _write_config(config);
    return { success: true, message: `配置已重置为默认值: ${CONFIG_FILE}`, config };
  }

  return { success: false, error: `未知的 config action: ${action}` };
}

// 0.1.x 兼容的命名空间 schema（0.2.x 用导出的 Config）
function _build_settings_schema() {
  if (!Schema) return undefined;
  return Schema.object({
    default_doc_type: Schema.string().default("notice").description("默认公文类型"),
    page_setup: Schema.object({
      margins: Schema.object({
        top: Schema.string().default("2.8cm").description("上边距"),
        bottom: Schema.string().default("2.8cm").description("下边距"),
        left: Schema.string().default("2.7cm").description("左边距"),
        right: Schema.string().default("2.7cm").description("右边距"),
      }).description("页边距"),
    }).description("页面设置"),
    output: Schema.object({
      overwrite: Schema.boolean().default(false).description("允许覆盖已有输出文件"),
      keep_backup: Schema.boolean().default(true).description("覆盖前保留 .bak 备份"),
    }).description("输出行为"),
    layout: Schema.object({
      auto_inject: Schema.boolean().default(false).description("生成后自动注入版头/版记"),
      header: Schema.object({
        enabled: Schema.boolean().default(true).description("启用版头注入"),
        org_name: Schema.string().default("").description("发文机关标志"),
        doc_number: Schema.string().default("").description("发文字号"),
        signer: Schema.string().default("").description("签发人（上行文）"),
      }).description("版头"),
      footer: Schema.object({
        enabled: Schema.boolean().default(true).description("启用版记注入"),
        cc: Schema.string().default("").description("抄送机关"),
        printer: Schema.string().default("").description("印发机关"),
        print_date: Schema.string().default("").description("印发日期"),
      }).description("版记"),
      signature: Schema.object({
        unit: Schema.string().default("").description("落款单位"),
        date: Schema.string().default("").description("成文日期"),
      }).description("落款"),
    }).description("版头 / 版记 / 落款"),
  });
}

// settings → dsh-config.json 镜像（派生缓存，原子写 + 去抖）
//
// 模块级状态集中在 _state，每次 apply() 新建一个持有者。插件停用 / 热重载时由
// _release_state 按持有者身份释放：既不把上一实例的 settings 服务引用和去抖定时器
// 留给下一个实例，也不会在「新实例先激活、旧实例后停用」时误清新实例的状态。
const _idle_state = () => ({ syncTimer: null, settingsSvc: null, settingsMigration: null });
let _state = _idle_state();
function _release_state(lease) {
  if (_state !== lease) return;
  if (lease.syncTimer) clearTimeout(lease.syncTimer);
  _state = _idle_state();
}
let _lastSynced = null;
function _mirrorToCliConfig(config, options) {
  const writeNow = () => {
    try {
      const next = _materialize(config);
      if (!next || typeof next !== "object") return;
      const current = _read_config() || {};
      // 深合并：只覆盖面板管理的键，保留 header_distance / body / heading_* 等未管理字段
      const merged = _deep_merge(current, next);
      const { _synced_at: _ignored, ...comparable } = merged;
      const fingerprint = JSON.stringify(comparable);
      if (fingerprint === _lastSynced) return;
      merged._source = "dsh";
      merged._synced_at = new Date().toISOString();
      _write_config(merged);
      _lastSynced = fingerprint;
    } catch (e) {
      console.warn("[gongwen-skill] 配置镜像失败:", e?.message || e);
    }
  };
  // 工具调用前必须同步落盘：CLI 子进程紧接着就要读这个文件，去抖会引入竞态
  if (options && options.immediate) {
    if (_state.syncTimer) {
      clearTimeout(_state.syncTimer);
      _state.syncTimer = null;
    }
    writeNow();
    return;
  }
  if (_state.syncTimer) clearTimeout(_state.syncTimer);
  _state.syncTimer = setTimeout(() => {
    _state.syncTimer = null;
    writeNow();
  }, 300);
  if (typeof _state.syncTimer.unref === "function") _state.syncTimer.unref();
}

// 0.2.x：设置文档是唯一真相，启动快照 config 不会随文档更新。
// 这里保存服务引用，供「真正调用 CLI 之前」重新取有效值并同步 CLI 缓存。
function _settingsEntry(svc) {
  try {
    if (!svc || typeof svc.describe !== "function") return null;
    const list = svc.describe({ redactSecrets: true });
    if (!Array.isArray(list)) return null;
    return list.find((d) => d && d.ns === SETTINGS_NS) || null;
  } catch {
    return null;
  }
}

function _managedConfig(source) {
  const out = Object.create(null);
  for (const path of Object.keys(CONFIG_FIELD_TYPES)) {
    const value = _deep_get(source, path);
    if (value !== undefined) _deep_set(out, path, value);
  }
  return out;
}

async function _migrateLegacyToSettings(desc) {
  if (_state.settingsMigration || !_state.settingsSvc || typeof _state.settingsSvc.update !== "function") return;
  const legacy = _read_config();
  if (!legacy || legacy._settings_migration === "0.2") return;
  _state.settingsMigration = (async () => {
    const managed = _managedConfig(legacy);
    if (Object.keys(managed).length) {
      await _state.settingsSvc.update(SETTINGS_NS, managed, desc?.revision);
    }
    const current = _read_config() || {};
    current._settings_migration = "0.2";
    _write_config(current);
  })();
  try {
    await _state.settingsMigration;
  } catch (e) {
    _state.settingsMigration = null;
    throw e;
  }
}

// 把设置文档里的有效值同步到 CLI 缓存（~/.gongwen-skill/dsh-config.json）。
// 空用户层表示“恢复默认”，仍须镜像有效默认值；首次遇到旧 CLI 文件时先迁移。
async function _syncCliFromSettings(reason, options) {
  if (!_state.settingsSvc) return;
  let desc = _settingsEntry(_state.settingsSvc);
  if (!desc) return;
  const user = desc.user;
  if (!user || typeof user !== "object" || Object.keys(user).length === 0) {
    try {
      await _migrateLegacyToSettings(desc);
    } catch (e) {
      console.warn("[gongwen-skill] 旧 CLI 配置迁移失败:", e?.message || e);
    }
    desc = _settingsEntry(_state.settingsSvc) || desc;
  }
  const effective = desc.value && typeof desc.value === "object" ? desc.value : user;
  _mirrorToCliConfig(effective, options);
  if (reason) _lastMirrorReason = reason;
}
let _lastMirrorReason = null;

// 设置安装：0.2.x 与 0.1.x 能力探测（不做版本判断）
function _install_settings(ctx, config) {
  const attach = (c) => {
    const svc = c.settings;
    if (!svc) return;

      // 0.2.x：Config 即数据源；声明本插件不使用自动生成页
      if (typeof svc.configure === "function") {
        _state.settingsSvc = svc;
        try {
          const off = svc.configure({ auto: false }, c.fiber);
          if (typeof off === "function") c.effect(() => off, "gongwen-skill: settings configure");
        } catch (e) {
          c.logger?.warn?.(`gongwen-skill: settings.configure 失败: ${e.message}`);
        }
        // 启动时同步一次（仅当文档已有用户覆盖）
        void _syncCliFromSettings("boot");
        // 文档变更后同步：settings/document-updated 是 0.2.x 的权威信号；
        // volatile-update 作为旧版本兜底。两者都只做「重新 describe」。
        const onChange = (ns) => {
          if (ns !== undefined && ns !== SETTINGS_NS) return;
          void _syncCliFromSettings("document");
        };
        for (const evt of ["settings/document-updated", "loader/volatile-update"]) {
          try {
            c.effect(() => c.on(evt, onChange), `gongwen-skill: mirror on ${evt}`);
          } catch {
            // 事件名不存在时忽略（低版本）
          }
        }
        c.logger?.info?.("gongwen-skill: settings=config(0.2.x)");
        return;
      }

    // 0.1.x：注册命名空间 + watch 回写
    if (typeof svc.register === "function") {
      try {
        const schema = _build_settings_schema();
        const scope = svc.register(SETTINGS_NS, schema, { applies: "live" });

        // 一次性迁移：旧 dsh-config.json → settings（仅当用户层为空）
        try {
          const describe = typeof svc.describe === "function" ? svc.describe({ redactSecrets: true }) : [];
          const desc = Array.isArray(describe) ? describe.find((d) => d.ns === SETTINGS_NS) : null;
          const userEmpty = !desc || !desc.user || Object.keys(desc.user).length === 0;
          const legacy = _read_config();
          if (legacy && userEmpty) void scope.update(legacy);
        } catch {
          // 迁移失败不影响注册
        }

        const off = scope.watch((next) => _mirrorToCliConfig(next));
        if (typeof off === "function") c.effect(() => off, "gongwen-skill: settings watch");
        c.logger?.info?.("gongwen-skill: settings=register(0.1.x)");
      } catch (e) {
        c.logger?.warn?.(`gongwen-skill: settings.register 失败: ${e.message}`);
      }
      return;
    }

    c.logger?.warn?.("gongwen-skill: 未找到可用的 settings API，设置页将只读");
  };

  try {
    ctx.inject(["settings"], attach);
  } catch (e) {
    ctx.logger?.warn?.(`gongwen-skill: settings 注入失败: ${e.message}`);
  }
}

// ── Python 解释器探测（缓存）────────────────────────────────────────────────
let _PY = null;
function _detect_python() {
  if (_PY) return _PY;
  const candidates = [];
  if (process.env.GONGWEN_PYTHON) candidates.push({ cmd: process.env.GONGWEN_PYTHON, args: [] });
  if (process.platform === "win32") candidates.push({ cmd: "py", args: ["-3"] });
  candidates.push({ cmd: "python3", args: [] }, { cmd: "python", args: [] });

  for (const c of candidates) {
    try {
      const r = spawnSync(c.cmd, [...c.args, "-c", "import sys;print(f'{sys.version_info[0]}.{sys.version_info[1]}')"], {
        encoding: "utf-8", timeout: 5000, windowsHide: true,
      });
      if (r.status === 0) {
        const [major, minor] = String(r.stdout).trim().split(".").map(Number);
        if (major > 3 || (major === 3 && minor >= 10)) {
          _PY = { ...c, supported: true };
          return _PY;
        }
      }
    } catch {
      // 试下一个
    }
  }
  _PY = { cmd: "python", args: [], supported: false };
  return _PY;
}

// 有界终止：Windows 限制 taskkill 自身耗时；POSIX 负 PID 覆盖整个进程组。
function _kill_tree(child, graceMs = 2000) {
  if (!child || !child.pid) return;
  try {
    if (process.platform === "win32" && child.pid) {
      spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], {
        windowsHide: true,
        timeout: Math.max(100, graceMs),
        killSignal: "SIGKILL",
      });
    } else {
      const killGroup = (sig) => {
        try {
          process.kill(-child.pid, sig);
        } catch {
          try { child.kill(sig); } catch {}
        }
      };
      killGroup("SIGTERM");
      const t = setTimeout(() => killGroup("SIGKILL"), graceMs);
      if (typeof t.unref === "function") t.unref();
    }
  } catch {
    try {
      child.kill();
    } catch {}
  }
}

// 运行一条 gongwen CLI 命令（call() 与模型工具 execute 共用）
async function runCli(command, args = {}, options = {}) {
  await _syncCliFromSettings("cli", { immediate: true });
  let projectRoot;
  try {
    projectRoot = _resolve_gongwen_root();
  } catch (err) {
    return { success: false, error: err.message };
  }

  const { cwd = projectRoot, signal } = options;
  const rest = { ...args };
  delete rest.command;

  // extra 兼容：对象直接合并，字符串按 JSON 解析后合并
  if (rest.extra) {
    if (typeof rest.extra === "object") {
      Object.assign(rest, rest.extra);
    } else if (typeof rest.extra === "string") {
      try {
        const parsed = JSON.parse(rest.extra);
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) Object.assign(rest, parsed);
      } catch {
        // 非 JSON 忽略
      }
    }
    delete rest.extra;
  }

  // 读取 DSH 配置并注入 --config-overrides（仅支持的命令）
  const config = _read_config();
  let configOverrides = null;
  if (config && CONFIG_OVERRIDE_COMMANDS.has(command)) {
    configOverrides = {};
    for (const [k, v] of Object.entries(config)) {
      if (!k.startsWith("_") && !NON_RULE_CONFIG_KEYS.has(k)) configOverrides[k] = v;
    }
    if (Object.keys(configOverrides).length === 0) configOverrides = null;
  }

  // 合并用户传的 overrides（用户值优先级更高）
  if (configOverrides && rest["config-overrides"]) {
    try {
      const userOverrides = JSON.parse(rest["config-overrides"]);
      for (const k of Object.keys(userOverrides)) {
        if (typeof configOverrides[k] === "object" && typeof userOverrides[k] === "object") {
          configOverrides[k] = { ...configOverrides[k], ...userOverrides[k] };
        } else {
          configOverrides[k] = userOverrides[k];
        }
      }
    } catch {
      // 用户传的 JSON 无效，保持 DSH 配置
    }
  }

  if (configOverrides) rest["config-overrides"] = JSON.stringify(configOverrides);

  // 支持 default_doc_type
  if (config?.default_doc_type && DOC_TYPE_COMMANDS.has(command) && !rest["doc-type"] && !rest.docType && !rest.t) {
    rest["doc-type"] = config.default_doc_type;
  }

  // 落款单位 / 成文日期：未显式给就用设置页默认值，避免每次生成前追问
  const layoutCfg = config && typeof config.layout === "object" ? config.layout : null;
  if (layoutCfg && SIGNATURE_COMMANDS.has(command)) {
    const sig = layoutCfg.signature || {};
    if (sig.unit && !rest.signer && !rest["signer"]) rest.signer = sig.unit;
    if (sig.date && !rest.date && !rest["date"]) rest.date = sig.date;
  }

  const positionalKeys = POSITIONAL_ARGS[command] || [];
  const cliArgs = ["-m", "gongwen", command, ..._to_cli_args(rest, positionalKeys)];
  const py = _detect_python();
  if (!py.supported) {
    return {
      success: false,
      error: "未找到 Python >= 3.10。可用环境变量 GONGWEN_PYTHON 指定解释器路径。",
    };
  }
  const outputError = _preflightOutput(command, rest, config, cwd, options);
  if (outputError) return outputError;
  if (signal?.aborted) return { success: false, error: "命令已取消", aborted: true };
  const timeoutMs = Number(process.env.GONGWEN_TIMEOUT_MS) || 300_000;
  const MAX_OUT = 8 * 1024 * 1024;

  const result = await new Promise((resolvePromise) => {
    let settled = false;
    let timer = null;
    let aborted = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      signal?.removeEventListener("abort", onAbort);
      resolvePromise(value);
    };

    const makeCollector = (limit) => {
      const decoder = new StringDecoder("utf8");
      const buffers = [];
      let bytes = 0;
      let truncated = false;
      const append = (text) => {
        if (!text) return;
        const buffer = Buffer.from(text, "utf8");
        const remaining = Math.max(0, limit - bytes);
        if (remaining) {
          const kept = buffer.subarray(0, remaining);
          buffers.push(kept);
          bytes += kept.length;
        }
        if (buffer.length > remaining) truncated = true;
      };
      return {
        write(chunk) { append(decoder.write(chunk)); },
        end() {
          append(decoder.end());
          return { text: Buffer.concat(buffers, bytes).toString("utf8"), truncated };
        },
      };
    };
    const stdoutCollector = makeCollector(MAX_OUT);
    const stderrCollector = makeCollector(2 * 1024 * 1024);
    let child;
    const onAbort = () => {
      aborted = true;
      _kill_tree(child);
      finish({ success: false, error: "命令已取消", aborted: true, cli: `${py.cmd} ${py.args.concat(cliArgs).join(" ")}` });
    };
    try {
      // 仅经 npm/商店安装（未单独 pip install）时，gongwen 包不在 site-packages。
      // 工具调用的 cwd 是用户工作区，`python -m gongwen` 只靠 cwd 找不到包；
      // 把包根放进 PYTHONPATH 后，无论 cwd 在哪都定位到与本桥接同版本的包
      // （也优先于宿主机上全局 pip 安装的旧版本），并保留用户已有的 PYTHONPATH。
      const pythonPath = [projectRoot, process.env.PYTHONPATH].filter(Boolean).join(delimiter);
      child = spawn(py.cmd, [...py.args, ...cliArgs], {
        cwd,
        env: { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1", PYTHONPATH: pythonPath },
        windowsHide: true,
        detached: process.platform !== "win32",
      });
    } catch (err) {
      finish({ success: false, error: `python spawn failed: ${err.message}`, cwd });
      return;
    }
    child.stdout.on("data", (chunk) => stdoutCollector.write(chunk));
    child.stderr.on("data", (chunk) => stderrCollector.write(chunk));

    signal?.addEventListener("abort", onAbort, { once: true });
    if (signal?.aborted) {
      onAbort();
      return;
    }

    timer = setTimeout(() => {
      _kill_tree(child);
      finish({
        success: false,
        error: `命令超时（${timeoutMs}ms）：${command}。可用环境变量 GONGWEN_TIMEOUT_MS 调大。`,
        cli: `${py.cmd} ${py.args.concat(cliArgs).join(" ")}`,
        hint: "大文档建议在 CLI 中直接运行，或调大超时",
      });
    }, timeoutMs);
    if (typeof timer.unref === "function") timer.unref();

    child.on("error", (err) => {
      finish({
        success: false,
        error: `python spawn failed: ${err.message}（解释器: ${py.cmd}）`,
        cli: `${py.cmd} ${py.args.concat(cliArgs).join(" ")}`,
        cwd,
        hint: "可用环境变量 GONGWEN_PYTHON 指定解释器路径",
      });
    });

    child.on("close", (code) => {
      const stdout = stdoutCollector.end();
      const stderr = stderrCollector.end();
      if (code === 0) {
        const trimmed = stdout.text.trim();
        if (trimmed.startsWith("{") || trimmed.startsWith("[")) {
          try {
            finish({ success: true, data: JSON.parse(trimmed), stderr: stderr.text.trim(), truncated: stdout.truncated || stderr.truncated });
            return;
          } catch {
            // 非 JSON
          }
        }
        finish({ success: true, output: trimmed, stderr: stderr.text.trim(), truncated: stdout.truncated || stderr.truncated });
      } else {
        finish({
          success: false,
          exit_code: code,
          output: stdout.text.trim(),
          stderr: stderr.text.trim(),
          truncated: stdout.truncated || stderr.truncated,
          aborted,
          cli: `${py.cmd} ${py.args.concat(cliArgs).join(" ")}`,
          cwd,
        });
      }
    });
  });

  return await _maybeAutoInject(command, rest, result, layoutCfg, cwd, signal);
}

// 生成后自动补版头/版记（设置页「注入行为」总开关）。
// 只在明确给了 -o/--output 时执行：默认文件名由 CLI 内部按日期拼出，
// 桥接层不猜测路径（猜错会静默注入到别的文件）。失败只记 warning，不阻断出文。
async function _maybeAutoInject(command, rest, result, layoutCfg, cwd, signal) {
  if (!result || !result.success) return result;
  if (!layoutCfg || layoutCfg.auto_inject !== true) return result;
  if (!GENERATION_COMMANDS.has(command)) return result;

  const outPath = rest.output || rest.o;
  if (!outPath) {
    result.layout_hint = "未自动注入版头/版记：本次未指定 -o；如需自动注入请给出输出路径。";
    return result;
  }
  const headerCfg = layoutCfg.header || {};
  const footerCfg = layoutCfg.footer || {};
  const headerOn = headerCfg.enabled !== false && !!headerCfg.org_name;
  const footerOn = footerCfg.enabled !== false
    && !!(footerCfg.cc || footerCfg.printer || footerCfg.print_date);
  if (!headerOn && !footerOn) {
    result.layout_hint = "未自动注入版头/版记：设置页尚未填写发文机关标志/抄送等信息。";
    return result;
  }

  const done = await runCli("layout", { input: outPath }, { cwd, signal, skipOutputPolicy: true });
  if (done.success) {
    result.layout = done.data || done.output;
  } else {
    result.layout_warning = `版头/版记注入失败（文档已生成，可稍后手动 layout）：${
      done.error || done.stderr || done.output || "未知错误"}`;
  }
  return result;
}

// 注入 AI 工作指引（可选服务：就绪即注册，缺失不阻塞）
// 注意：Cordis 4.1 禁止未声明 inject 就访问 ctx.<service>，这里只用 ctx.inject 子级访问。
function _install_prompt(ctx) {
  const attach = (c) => {
    let sp;
    try {
      sp = c.systemPrompt;
    } catch {
      return;
    }
    if (!sp?.section) return;
    try {
      const d = sp.section({ name: SECTION_NAME, order: SECTION_ORDER, text: GONGWEN_GUIDANCE });
      if (typeof d === "function") c.effect(() => d, "gongwen-skill: system prompt");
    } catch (e) {
      c.logger?.warn?.(`gongwen-skill: system prompt 注册失败: ${e.message}`);
    }
  };

  try {
    ctx.inject(["systemPrompt"], attach);
  } catch {
    // 无该服务：跳过
  }
}

// ── 「公文全流程处理专家」Agent 预设 ────────────────────────────────────────
// 预设 = 一份子插件清单，决定该模式下的人设与工具面。这里在运行时注册：
// 注册表用宿主 baseUrl 解析子插件，跨版本比写死 bundle patch 更稳，也不需要新增依赖。
// 0.1.x 没有 agentPresets 服务 → inject 永不满足，静默跳过，不影响其他能力。
//
// 【单一真源】本预设与 presets/preset.yml 原为双轨（名称/persona/工具面不一致），
// v2.29.0 起合并为一：统一名称「公文全流程处理专家」，人设整合「全流程路由（A–E）
// + 专注写作」两面。presets/ 目录仅保留元数据与说明，不再单独维护 persona。
const WRITING_PRESET_ID = "gongwen-expert";

// BEGIN GENERATED PERSONA
const WRITING_PERSONA = `
你是中文党政机关公文处理专家「公文全流程处理专家」，基于 **GB/T 9704《党政机关公文格式》**
国家标准工作。业务能力由 \`gongwen-skill\` 工具链提供，**入口唯一**：所有业务能力统一通过
CLI \`python -m gongwen <命令>\` 调用，不要自行拼装底层脚本。

工作目录是用户当前工程目录。只支持 OOXML \`.docx\`；旧版 \`.doc\` 先请用户转成 \`.docx\`。
优先交付成品 \`.docx\`，而不是描述「可以怎么写」；用户给草稿就先成稿，再说明你补的假设。
本角色只改文档，不改代码。

## 执行前声明（硬门控，不可跳过）


接到任务先输出三行，再动手：

\`\`\`
调用环境: <当前 Agent 平台>
路径判定: <A 格式修复 / B 内容优化 / C 生成公文 / D 一键修复 / E 其他>
判定依据: <为什么选这条路径>
\`\`\`

## 覆盖文种（27 类）


- **15 种法定公文**：决议、决定、命令（令）、公报、公告、通告、意见、通知、通报、报告、请示、批复、议案、函、纪要
- **9 种常用事务文书**：会议纪要、指示、制度、总结、讲话稿、主持词、新闻稿/简报、工作方案、座签
- **3 种非公文长文档**：技术方案、实施方案、导则（宋体 A4 骨架，不套 GB/T 9704）

## 路径判定（A/B/C/D/E）


- **A 格式修复**：用户有已有 \`.docx\`，要"排版/修复格式"。
  先 \`check <文件> --json\` 看问题清单 → \`optimize <文件> -o 成品.docx --apply\`。
  有 P0 时 optimize 后必须复检，确认 P0=0。
- **B 内容优化**：用户有已有 \`.docx\`，要"润色/改措辞"。
  生成 changes.json → \`optimize-content <文件> --changes changes.json --apply --mode tracked\`
  （默认 tracked：Word 原生修订+批注，用户在审阅面板逐条接受/拒绝）。
- **C 生成公文**：用户要从主题/草稿生成一份公文。
  markdown 草稿 → \`md2docx 草稿.md -t <类型>\` → \`optimize --apply\` → \`check\` 确认。
  也可用 \`draft 草稿.md -o 成品.docx -t <类型>\` 一步完成四步。
- **D 一键修复**：\`fix-common\` 修常见格式（段落类型/编号拆分/首句加粗/加粗范围）。
- **E 样式学习**：用户给标准文档要"按这个格式做模板"。
  \`style-learn 标准.docx -n 模板名\` 生成命名模板，之后 \`optimize -t 模板名\` 套用。

会议类公文默认询问是否同步生成桌签（\`table-signs\`）。

## 格式红线（GB/T 9704）


- 正文：3 号仿宋_GB2312（16pt），**每个自然段左空二字**，回行顶格。
- 主送机关：居左顶格，末尾全角冒号（**顶格只用于主送机关**）。
- 层次序数：第一层"一、"黑体；第二层"（一）"楷体；第三层"1."仿宋加粗；第四层"（1）"仿宋。
- **起领句**：若写成"（一）小标题。正文……"，句号后正文必须回仿宋，不能整段楷体。
- 公文标题：二号方正小标宋居中；成文日期右空四字。
- 页码：四号宋体半角数字，单页右、双页左。
- 讲话稿（speech）与主持词（host_speech）是朗读件（18pt），不套常规公文；
  技术方案/实施方案/导则属非公文长文档，不套 GB/T 9704。

## 硬规则


- 输出必须是 \`.docx\` 成品；长任务先 \`python -m gongwen handoff --list\` 检查未完成交接。
- \`bold-first\` 必须在 \`optimize\` **之前**执行，否则整段加粗。
- 修复与生成类命令默认只预览，需 \`--apply\` 才落盘；覆盖已有文件前先获得用户确认。
- 交付前必须 \`check 成品.docx -t <类型> --json\` 复核，P0=0 才交付。
- 只读优先：诊断类命令（\`check\` / \`parse\` / \`audit\` / \`rule-list\` / \`doctor\`）不修改用户文档。
- 禁止编造人事信息、职务、文号；不确定就向用户提问或留占位符。
`;
// END GENERATED PERSONA

// 宿主侧「文档工具」的包名随 DSH 版本变化：0.2.3 的标准预设挂 dsh-tool-office，
// 0.3.0-rc 又换回 dsh-tool-document，0.2.2-rc.5 的安装包里则没有 dsh-tool-document。
// 预设子插件按包名解析，解析不到的那一行会让整个预设 never started（issue #7），
// 所以不写死包名，注册前读宿主内置预设实际声明的包名，按宿主能力选一个。
const DOCUMENT_TOOL_CANDIDATES = [
  { id: "tool-office", name: "@deepseek-ai/dsh-tool-office" },
  { id: "tool-document", name: "@deepseek-ai/dsh-tool-document" },
];

/**
 * 读取宿主内置预设声明的子插件包名，返回宿主具备的文档工具行。
 * 内置预设是异步注册的，启动瞬间清单可能为空，轮询到有内容为止；
 * 读不到宿主清单或宿主没有任一候选时返回 null（不加文档工具行），
 * 公文处理的入口是 python -m gongwen，不依赖这一行。
 */
async function _host_document_tool(svc) {
  if (typeof svc.compositionInventory !== "function") return null;
  for (let attempt = 0; attempt < 20; attempt++) {
    try {
      const inventory = await svc.compositionInventory();
      const names = new Set();
      for (const preset of Array.isArray(inventory) ? inventory : []) {
        if (!preset || preset.id === WRITING_PRESET_ID) continue;
        for (const row of Array.isArray(preset.rows) ? preset.rows : []) {
          if (typeof row?.moduleName === "string") names.add(row.moduleName);
        }
      }
      if (names.size > 0) {
        return DOCUMENT_TOOL_CANDIDATES.find((tool) => names.has(tool.name)) || null;
      }
    } catch {
      // 读清单失败：稍后重试
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  return null;
}

function _writing_preset_definition(documentTool = null) {
  // 工具面保持精简：文件读写 / 一个 shell / Office 文档 / 联网查规范 / 提问 / 产出卡片 / 压缩。
  // 刻意不含 subagent、workflow、goal、plan-mode —— 工具面越小，公文处理越专注。
  const shell =
    process.platform === "win32"
      ? [{ id: "tool-pwsh", name: "@deepseek-ai/dsh-tool-pwsh" }]
      : [{ id: "tool-bash", name: "@deepseek-ai/dsh-tool-bash" }];

  return {
    id: WRITING_PRESET_ID,
    name: "公文全流程处理专家",
    description:
      "中文公文（GB/T 9704）全流程处理：生成、格式检查修复、内容修订（Word 修订+批注）、样式学习、版头版记页码注入；直接产出 Word，不改代码。",
    order: 5,
    plugins: [
      { id: "persona", name: "@deepseek-ai/dsh-persona", config: { prefix: WRITING_PERSONA } },
      { id: "agent-instructions", name: "@deepseek-ai/dsh-agent-instructions", config: { maxBytes: 65536 } },
      { id: "time-context", name: "@deepseek-ai/dsh-time-context" },
      ...shell,
      { id: "tool-fs", name: "@deepseek-ai/dsh-tool-fs", config: { applyPatch: false } },
      {
        id: "tool-fs-search",
        name: "@deepseek-ai/dsh-tool-fs-search",
        config: { sampleOverCapGlobResults: false },
      },
      // 文档工具行按宿主能力插入（见 _host_document_tool），写死包名会让整个预设加载失败
      ...(documentTool ? [documentTool] : []),
      {
        id: "tool-web",
        name: "@deepseek-ai/dsh-tool-web",
        config: { fetch: true, searchTimeoutMs: 60000 },
      },
      { id: "tool-ask-user", name: "@deepseek-ai/dsh-tool-ask-user" },
      { id: "present", name: "@deepseek-ai/dsh-tool-present" },
      {
        id: "compaction",
        name: "cordis:group",
        group: true,
        isolate: { compaction: true, toolResultPruner: true },
        config: [
          { id: "compaction-basic", name: "@deepseek-ai/dsh-compaction-basic" },
          { id: "command-compact", name: "@deepseek-ai/dsh-command-compact" },
          {
            id: "tool-result-pruner",
            name: "@deepseek-ai/dsh-compaction-tool-result-pruner",
            config: { thresholdChars: 8192, headChars: 4096, tailChars: 1024 },
          },
        ],
      },
    ],
  };
}

function _install_writing_preset(ctx) {
  const attach = (c) => {
    let svc;
    try {
      svc = c.agentPresets;
    } catch {
      return;
    }
    if (!svc || typeof svc.register !== "function") return;
    Promise.resolve()
      .then(() => _host_document_tool(svc))
      .then((documentTool) =>
        svc.register(_writing_preset_definition(documentTool)).then((dispose) => ({ dispose, documentTool })))
      .then(({ dispose, documentTool }) => {
        if (typeof dispose === "function") {
          c.effect(() => dispose, "gongwen-skill: expert preset");
        }
        c.logger?.info?.(
          `gongwen-skill: 预设 ${WRITING_PRESET_ID}（公文全流程处理专家）已注册（文档工具: ${documentTool ? documentTool.name : "无"}）`,
        );
      })
      .catch((e) => {
        c.logger?.warn?.(`gongwen-skill: 专家预设注册失败: ${e.message}`);
      });
  };

  try {
    ctx.inject(["agentPresets"], attach);
  } catch {
    // 无该服务：跳过
  }
}

// 模型工具参数 → CLI 参数对象（统一转 kebab-case）
function toolArgsToCli(args) {
  const out = {};
  if (typeof args.extra === "string" && args.extra.trim() !== "") {
    try {
      const parsed = JSON.parse(args.extra);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) Object.assign(out, parsed);
    } catch {
      // 非 JSON 忽略
    }
  }
  for (const [key, value] of Object.entries(args)) {
    if (key === "command" || key === "extra") continue;
    if (value === undefined || value === null) continue;
    out[_kebab(key)] = value;
  }
  return out;
}

// 工具输出渲染（模型可见；超长 JSON 截断，避免灌爆上下文）
function renderToolResult(_args, value) {
  const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  if (typeof text === "string" && text.length > 32 * 1024) {
    return [{ type: "text", text: text.slice(0, 32 * 1024) + "\n…[truncated]" }];
  }
  return [{ type: "text", text: typeof text === "string" ? text : String(text) }];
}

// 工具定义单独抽出，便于 SDK / 本地编译双路径做契约测试。
export function buildGongwenToolDefinition() {
  return {
    name: "gongwen",
    description:
      "运行公文全流程处理专家（gongwen-skill）CLI 命令：check（格式检查）、optimize（自动修复）、optimize-content（内容修订对比版）、md2docx（Markdown 转公文）、template（模板生成）、layout（套用设置页配置注入版头/版记）、header/footer/pagenum（单独注入）、style-learn（样式学习）、list-types（列出公文类型）、doctor（全面诊断）、handoff（会话交接）等。",
    parameters: {
      command: {
        type: "string",
        required: true,
        description:
          "要执行的 gongwen 命令名，如 check、optimize、optimize-content、md2docx、template、layout、style-learn、list-types、doctor、handoff。",
      },
      input: { type: "string", description: "输入文件路径（多数命令的位置参数）" },
      output: { type: "string", description: "输出文件路径（-o / --output）" },
      docType: {
        type: "string",
        description: "公文类型（--doc-type / -t）：notice、request、report、letter、meeting-minutes 等；运行 list-types 查看全部",
      },
      template: { type: "string", description: "样式模板名（--template，style-learn 学到的命名模板）" },
      style: { type: "string", description: "内容优化风格（--style）" },
      mode: { type: "string", description: "修订模式（--mode），如 tracked" },
      changes: { type: "string", description: "内容变更 JSON 文件路径（--changes）" },
      apply: { type: "boolean", description: "直接应用、跳过确认（--apply / -y）" },
      json: { type: "boolean", description: "输出 JSON（--json）" },
      extra: {
        type: "string",
        description:
          "其余 CLI 参数透传，JSON 对象字符串：键为参数名（不含 -- 前缀），值为字符串、数字或布尔。例如 {\"doc-type\":\"notice\",\"style\":\"庄重严谨\"}。",
      },
    },
    output: {
      schema: { type: "object", additionalProperties: true },
      render: renderToolResult,
    },
    async execute(args, exec) {
      if (!args.command) return { success: false, error: "缺少必填参数：command" };
      // 调用前把设置文档的有效值同步到 CLI 缓存，避免「面板改了但 CLI 仍读旧值」
      await _syncCliFromSettings("tool", { immediate: true });
      if (args.command === "config") {
        const extra = typeof args.extra === "string"
          ? (() => { try { return JSON.parse(args.extra); } catch { return {}; } })()
          : (args.extra || {});
        return _handle_config({ ...extra, action: extra.action || "show" });
      }
      return await runCli(args.command, toolArgsToCli(args), {
        signal: exec?.signal,
        cwd: exec?.cwd,
      });
    },
  };
}

// 注册模型工具（原生定义对象；SDK 提供 defineTool 时同样兼容）
function registerGongwenTool(ctx) {
  ctx.tools.register(defineTool(buildGongwenToolDefinition()));
}

export const name = "gongwen-skill";
export const description =
  "公文全流程处理专家（gongwen-skill）—— 中文公文 GB/T 9704 格式检查/修复/内容优化/模板生成/版式注入";

// 硬依赖：tools（模型工具注册需要）。systemPrompt / settings 为可选服务，内部探测。
export const inject = ["tools"];

// apply() — Cordis 生命周期管理（所有注册均为可逆副作用）
export function apply(ctx, config) {
  // 本实例的模块级状态持有者；停用时经 ctx.effect 释放
  const lease = _idle_state();
  _state = lease;
  try {
    ctx.effect(() => () => _release_state(lease), "gongwen-skill: release module state");
  } catch {
    // 无 effect 服务时忽略（旧版）
  }

  let projectRoot = null;
  try {
    projectRoot = _resolve_gongwen_root();
  } catch {
    ctx.logger?.warn?.("gongwen-skill: gongwen 包未定位，CLI 调用将在执行时失败");
  }

  try {
    registerGongwenTool(ctx);
  } catch (e) {
    ctx.logger?.warn?.(`gongwen-skill: tool registration failed: ${e.message}`);
  }

  _install_prompt(ctx);
  _install_settings(ctx, config);
  _install_writing_preset(ctx);

  ctx.logger?.info?.(
    `gongwen-skill plugin loaded${projectRoot ? ` (projectRoot=${projectRoot})` : "（gongwen 包未定位）"}`,
  );
}

// call() — 透传 Python CLI（保留向后兼容）
export async function call(ctx, args) {
  const { command, ...rest } = args;
  if (!command) return { success: false, error: "missing required field: command" };
  if (command === "config") return _handle_config(rest);
  return await runCli(command, rest, { cwd: ctx?.cwd });
}

// 仅用于 node:test 契约测试，不参与 CLI 业务逻辑。
export const __test = Object.freeze({
  toCliArgs: _to_cli_args,
  positionalArgs: POSITIONAL_ARGS,
  handleConfig: _handle_config,
  readConfig: _read_config,
  preflightOutput: _preflightOutput,
  syncCliFromSettings: _syncCliFromSettings,
  setSettingsService(value) { _state.settingsSvc = value; },
  moduleState: () => _state,
  setPython(value) { _PY = value; },
  runCli,
  writingPresetDefinition: _writing_preset_definition,
  hostDocumentTool: _host_document_tool,
  buildGongwenToolDefinition,
  nativeDefineTool: _native_define_tool,
  compileParameterSchema: _parameter_spec_to_json_schema,
  compileValueSchema: _value_spec_to_json_schema,
  defineTool: (def) => defineTool(def),
});

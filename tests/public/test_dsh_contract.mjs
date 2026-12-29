import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync, existsSync, mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const scratch = mkdtempSync(join(tmpdir(), "gongwen-dsh-contract-"));
const projectRoot = resolve(fileURLToPath(new URL("../..", import.meta.url)));
process.env.GONGWEN_CONFIG_DIR = join(scratch, "config");
const bridge = await import("../../dsh/index.js");
const { __test: api } = bridge;

const commands = [
  ["list-types", {}, []],
  ["template", { docType: "notice" }, ["notice"]],
  ["parse", { input: "a.docx" }, ["a.docx"]],
  ["check", { input: "a.docx", docType: "notice" }, ["a.docx", "--doc-type", "notice"]],
  ["optimize", { input: "a.docx", apply: true }, ["a.docx", "--apply"]],
  ["generate", { input: "model.json" }, ["model.json"]],
  ["header", { input: "a.docx", orgName: "XX单位" }, ["a.docx", "--org-name", "XX单位"]],
  ["footer", { input: "a.docx", cc: "各单位" }, ["a.docx", "--cc", "各单位"]],
  ["pagenum", { input: "a.docx" }, ["a.docx"]],
  ["layout", { input: "a.docx" }, ["a.docx"]],
  ["md2docx", { input: "a.md", docType: "notice" }, ["a.md", "--doc-type", "notice"]],
  ["draft", { input: "a.md", docType: "notice" }, ["a.md", "--doc-type", "notice"]],
  ["optimize-content", { input: "a.docx", changes: "changes.json" }, ["a.docx", "--changes", "changes.json"]],
  ["bold-first", { input: "a.docx" }, ["a.docx"]],
  ["fix-common", { input: "a.docx" }, ["a.docx"]],
  ["handoff", { list: true }, ["--list"]],
  ["rule-export", { type: "notice" }, ["notice"]],
  ["rule-list", { source: "all" }, ["--source", "all"]],
  ["rule-import", { key: "unit", file: "rule.yaml" }, ["unit", "--file", "rule.yaml"]],
  ["table-signs", { input: "names.txt" }, ["names.txt"]],
  ["full-review", { input: "a.docx" }, ["a.docx"]],
  ["style-learn", { input: "a.docx", name: "unit" }, ["a.docx", "--name", "unit"]],
  ["style-list", {}, []],
  ["check-update", { json: true }, ["--json"]],
  ["audit", { input: "a.docx" }, ["a.docx"]],
  ["policy-search", { query: "乡村振兴", max: 5 }, ["乡村振兴", "--max", "5"]],
  ["render", { input: "a.docx", format: "png" }, ["a.docx", "--format", "png"]],
  ["review", { docType: "report", output: "review.docx" }, ["report", "--output", "review.docx"]],
  ["wizard", { dryRun: true }, ["--dry-run"]],
  ["font", { action: "install" }, ["install"]],
  ["doctor", { offline: true }, ["--offline"]],
  ["repair", {}, []],
];

test("32 commands use their CLI positional contract", async (t) => {
  assert.equal(commands.length, 32);
  for (const [command, args, expected] of commands) {
    await t.test(command, () => {
      const actual = api.toCliArgs(args, api.positionalArgs[command] || []);
      assert.deepEqual(actual, expected);
      for (const key of ["--input", "--query", "--action", "--key"]) {
        assert.equal(actual.includes(key), false, `${command} emitted ${key}`);
      }
    });
  }
});

test("template/review aliases produce one positional and no --doc-type", () => {
  assert.deepEqual(api.toCliArgs({ type: "notice", docType: "report" }, api.positionalArgs.template), ["notice"]);
  assert.deepEqual(api.toCliArgs({ type: "notice", docType: "report" }, api.positionalArgs.review), ["report"]);
});

test("config set accepts only typed schema paths and blocks prototype pollution", () => {
  writeFileSync(join(scratch, "config.json"), "{}", "utf8");
  const before = api.handleConfig({ action: "set", key: "body.line_spacing", value: "33pt" });
  assert.equal(before.success, false);
  for (const key of ["__proto__.polluted", "constructor.prototype.polluted", "foo.prototype.bar"]) {
    const result = api.handleConfig({ action: "set", key, value: "yes" });
    assert.equal(result.success, false, key);
  }
  assert.equal({}.polluted, undefined);
  const wrongType = api.handleConfig({ action: "set", key: "output.overwrite", value: "yes" });
  assert.equal(wrongType.success, false);
  const valid = api.handleConfig({ action: "set", key: "page_setup.margins.top", value: "3.7cm" });
  assert.equal(valid.success, true);
  assert.equal(valid.config.page_setup.margins.top, "3.7cm");
});

test("output preflight denies overwrite or creates a real backup", () => {
  const output = join(scratch, "existing.docx");
  writeFileSync(output, "original", "utf8");
  const denied = api.preflightOutput("generate", { output }, { output: { overwrite: false } }, scratch);
  assert.equal(denied.success, false);
  assert.equal(readFileSync(output, "utf8"), "original");
  assert.equal(existsSync(`${output}.bak`), false);

  const allowed = api.preflightOutput("generate", { output }, {
    output: { overwrite: true, keep_backup: true },
  }, scratch);
  assert.equal(allowed, null);
  assert.equal(readFileSync(`${output}.bak`, "utf8"), "original");

  const inPlace = api.preflightOutput("layout", { input: output }, {
    output: { overwrite: false },
  }, scratch);
  assert.equal(inPlace.success, false);
});

test("0.2 empty user layer migrates once, reset mirrors defaults and preserves unmanaged fields", async () => {
  api.handleConfig({ action: "reset" });
  const configFile = api.handleConfig({ action: "show" }).config_file;
  writeFileSync(configFile, JSON.stringify({
    page_setup: { margins: { top: "9.9cm" } },
    body: { line_spacing: "31pt" },
  }), "utf8");
  const defaults = {
    default_doc_type: "notice",
    page_setup: { margins: { top: "2.8cm", bottom: "2.8cm", left: "2.7cm", right: "2.7cm" } },
  };
  let desc = { ns: "gongwen-skill", revision: 1, user: {}, value: defaults };
  const updates = [];
  const service = {
    describe() { return [desc]; },
    async update(ns, patch) {
      updates.push({ ns, patch });
      desc = { ...desc, user: patch, value: { ...defaults, ...patch } };
    },
  };
  api.setSettingsService(service);
  await api.syncCliFromSettings("test", { immediate: true });
  assert.equal(updates.length, 1);
  assert.equal(updates[0].patch.page_setup.margins.top, "9.9cm");
  let mirrored = api.readConfig();
  assert.equal(mirrored.page_setup.margins.top, "9.9cm");
  assert.equal(mirrored.body.line_spacing, "31pt");

  desc = { ...desc, revision: 2, user: {}, value: defaults };
  await api.syncCliFromSettings("reset", { immediate: true });
  assert.equal(updates.length, 1, "migration must not rerun after reset");
  mirrored = api.readConfig();
  assert.equal(mirrored.page_setup.margins.top, "2.8cm");
  assert.equal(mirrored.body.line_spacing, "31pt");
  api.setSettingsService(null);
});

const fakePython = join(scratch, "fake-python.mjs");
writeFileSync(fakePython, `
import { writeFileSync } from "node:fs";
const args = process.argv.slice(2);
if (process.env.FAKE_MARKER) writeFileSync(process.env.FAKE_MARKER, args.join(" "));
const mode = process.env.FAKE_MODE || "json";
if (mode === "split") {
  const data = Buffer.from(JSON.stringify({ text: "公文 UTF8" }));
  const at = data.indexOf(Buffer.from("公")) + 1;
  process.stdout.write(data.subarray(0, at));
  setImmediate(() => process.stdout.write(data.subarray(at)));
} else if (mode === "huge") {
  process.stdout.write(Buffer.alloc(9 * 1024 * 1024, 97));
} else if (mode === "env") {
  process.stdout.write(JSON.stringify({ cwd: process.cwd(), pythonpath: process.env.PYTHONPATH || "" }));
} else {
  process.stdout.write(JSON.stringify({ args }));
}
`, "utf8");
api.setPython({ cmd: process.execPath, args: [fakePython], supported: true });

test("runCli forwards template docType as a positional argument", async () => {
  const result = await api.runCli("template", { docType: "notice", json: true });
  assert.equal(result.success, true);
  assert.deepEqual(result.data.args.slice(0, 5), ["-m", "gongwen", "template", "notice", "--json"]);
  assert.equal(result.data.args.includes("--doc-type"), false);
});

test("runCli uses StringDecoder across UTF-8 chunk boundaries", async () => {
  process.env.FAKE_MODE = "split";
  try {
    const result = await api.runCli("list-types");
    assert.equal(result.success, true);
    assert.deepEqual(result.data, { text: "公文 UTF8" });
  } finally {
    delete process.env.FAKE_MODE;
  }
});

test("runCli enforces a hard output byte limit", async () => {
  process.env.FAKE_MODE = "huge";
  try {
    const result = await api.runCli("list-types");
    assert.equal(result.success, true);
    assert.equal(result.truncated, true);
    assert.ok(Buffer.byteLength(result.output, "utf8") <= 8 * 1024 * 1024);
  } finally {
    delete process.env.FAKE_MODE;
  }
});

test("runCli does not spawn for an already-aborted signal", async () => {
  const marker = join(scratch, "aborted-marker");
  process.env.FAKE_MARKER = marker;
  const controller = new AbortController();
  controller.abort();
  try {
    const result = await api.runCli("list-types", {}, { signal: controller.signal });
    assert.equal(result.success, false);
    assert.equal(result.aborted, true);
    assert.equal(existsSync(marker), false);
  } finally {
    delete process.env.FAKE_MARKER;
  }
});

// npm/商店安装（未 pip install）时 gongwen 包不在 site-packages；工具调用的 cwd 是用户工作区，
// 只靠 cwd 找不到包。包根必须进 PYTHONPATH，且排在用户已有的 PYTHONPATH 之前。
test("runCli puts the package root first on PYTHONPATH when cwd is the user workspace", async () => {
  const workspace = join(scratch, "user-workspace");
  mkdirSync(workspace, { recursive: true });
  const previous = process.env.PYTHONPATH;
  process.env.FAKE_MODE = "env";
  try {
    delete process.env.PYTHONPATH;
    const bare = await api.runCli("list-types", {}, { cwd: workspace });
    assert.equal(bare.success, true);
    assert.equal(bare.data.cwd, workspace);
    assert.deepEqual(bare.data.pythonpath.split(delimiter), [projectRoot]);

    const userPath = join(scratch, "user-path");
    process.env.PYTHONPATH = userPath;
    const inherited = await api.runCli("list-types", {}, { cwd: workspace });
    assert.deepEqual(inherited.data.pythonpath.split(delimiter), [projectRoot, userPath]);
  } finally {
    if (previous === undefined) delete process.env.PYTHONPATH;
    else process.env.PYTHONPATH = previous;
    delete process.env.FAKE_MODE;
  }
});

// 最小宿主上下文：只记录 ctx.effect 登记的清理函数，可选服务（inject）一律不满足。
function fakeHostContext() {
  const disposers = [];
  return {
    ctx: {
      logger: { info() {}, warn() {} },
      effect(fn) {
        const dispose = fn();
        if (typeof dispose === "function") disposers.push(dispose);
        return dispose;
      },
      inject() {},
    },
    dispose() { for (const dispose of disposers.splice(0)) dispose(); },
  };
}

test("plugin dispose releases the settings service reference and the pending debounce timer", async () => {
  const host = fakeHostContext();
  bridge.apply(host.ctx, {});
  const service = {
    describe() {
      return [{ ns: "gongwen-skill", revision: 1, user: { default_doc_type: "notice" }, value: { default_doc_type: "notice" } }];
    },
  };
  api.setSettingsService(service);
  await api.syncCliFromSettings("test");
  const live = api.moduleState();
  assert.equal(live.settingsSvc, service);
  assert.notEqual(live.syncTimer, null);

  host.dispose();
  const released = api.moduleState();
  assert.notEqual(released, live);
  assert.equal(released.settingsSvc, null);
  assert.equal(released.settingsMigration, null);
  assert.equal(released.syncTimer, null);
});

test("disposing a stale instance leaves the newer instance state intact", () => {
  const older = fakeHostContext();
  bridge.apply(older.ctx, {});
  const newer = fakeHostContext();
  bridge.apply(newer.ctx, {});
  const service = { describe() { return []; } };
  api.setSettingsService(service);

  older.dispose();
  assert.equal(api.moduleState().settingsSvc, service);
  newer.dispose();
  assert.equal(api.moduleState().settingsSvc, null);
});

test("client configForms mutate(false) remains dirty and reports failure", async () => {
  const source = readFileSync(new URL("../../dsh/client.js", import.meta.url), "utf8");
  let definition;
  const context = {
    window: { __ModuleLoader__: { load(value) { definition = value; } } },
    Symbol,
    Object,
    Promise,
    String,
    setTimeout,
    clearTimeout,
    console,
  };
  vm.runInNewContext(source, context);
  const exports = definition.factory(() => ({
    createElement() { return null; },
    useState(value) { return [value, () => {}]; },
    useEffect() {},
  }));
  let registration;
  let cleanup;
  const snapshot = {
    status: "ready", writable: true, revision: 1,
    value: { default_doc_type: "notice" }, user: { default_doc_type: "notice" },
  };
  const form = {
    getSnapshot() { return snapshot; },
    subscribe() { return () => {}; },
    async mutate() { return false; },
  };
  const ctx = {
    slots: {
      inject(_name, register) { registration = register(); },
      register(value) { return value; },
    },
    get(name) { return name === "configForms" ? { get() { return form; } } : null; },
    effect(fn) { cleanup = fn; },
  };
  exports.apply(ctx);
  const face = registration.inject().face;
  face.setField(["default_doc_type"], "report");
  face.save();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(face.getSnapshot().failed, true);
  assert.equal(face.getSnapshot().dirty, true);
  assert.match(face.getSnapshot().message, /宿主拒绝/);
  cleanup();
});

test("manifest and generated persona match current DSH requirements", () => {
  const manifest = JSON.parse(readFileSync(new URL("../../package.json", import.meta.url), "utf8"));
  assert.equal(manifest.engines.dsh, ">=0.2.3-alpha.2 <0.4.0");
  assert.equal("@deepseek-ai/dsh-client-ui-settings-plugins" in manifest.peerDependencies, false);
  // 客户端依赖 slots（ui-renderer 提供）与 configForms（ui-settings 提供）两个服务，
  // 必须声明为包名依赖边；只列 0.2.3 ~ 0.3.x 都在 Web 组合里的行，已移除的
  // settings-plugins 与 0.2.x 尚不是独立行的 ui-slots 都不能出现，否则条目永久 pending。
  assert.deepEqual(manifest.dsh.client.inject, [
    "@deepseek-ai/dsh-client-ui-renderer",
    "@deepseek-ai/dsh-client-ui-settings",
  ]);
  assert.equal(existsSync(new URL("../../presets/agent.cordis.yml", import.meta.url)), false);
  assert.match(bridge.__test.writingPresetDefinition().plugins[0].config.prefix, /执行前声明（硬门控，不可跳过）/);
  const persona = readFileSync(new URL("../../personas/gongwen-expert.md", import.meta.url), "utf8");
  assert.match(persona, /python -m gongwen review report -o 审稿流转单\.docx/);
});

// issue #7：预设子插件按包名解析，写死一个宿主没有的文档工具包会让整个预设 never started。
const documentToolNames = (definition) =>
  definition.plugins.filter((p) => /dsh-tool-(office|document)$/.test(p.name)).map((p) => p.name);

test("writing preset adds only the document tool the host mounts", () => {
  assert.deepEqual(documentToolNames(bridge.__test.writingPresetDefinition()), []);
  assert.deepEqual(documentToolNames(bridge.__test.writingPresetDefinition(null)), []);
  const office = bridge.__test.writingPresetDefinition({ id: "tool-office", name: "@deepseek-ai/dsh-tool-office" });
  assert.deepEqual(documentToolNames(office), ["@deepseek-ai/dsh-tool-office"]);
  const position = office.plugins.findIndex((p) => p.name === "@deepseek-ai/dsh-tool-office");
  assert.equal(office.plugins[position - 1].name, "@deepseek-ai/dsh-tool-fs-search");
  assert.equal(office.plugins[position + 1].name, "@deepseek-ai/dsh-tool-web");
});

test("host document tool follows the host's built-in presets", async () => {
  const row = (name) => ({ entryId: name, moduleName: name, enabled: true });
  const inventory = (...presets) => async () => presets;
  const standard = (rows) => ({ id: "standard", rows });

  assert.deepEqual(
    await bridge.__test.hostDocumentTool({ compositionInventory: inventory(standard([row("@deepseek-ai/dsh-tool-office")])) }),
    { id: "tool-office", name: "@deepseek-ai/dsh-tool-office" });
  assert.deepEqual(
    await bridge.__test.hostDocumentTool({ compositionInventory: inventory(standard([row("@deepseek-ai/dsh-tool-document")])) }),
    { id: "tool-document", name: "@deepseek-ai/dsh-tool-document" });
  assert.equal(
    await bridge.__test.hostDocumentTool({ compositionInventory: inventory(standard([row("@deepseek-ai/dsh-tool-fs")])) }),
    null);
  // 读不到宿主清单：不加文档工具行
  assert.equal(await bridge.__test.hostDocumentTool({}), null);
  assert.equal(await bridge.__test.hostDocumentTool({ compositionInventory() { throw new Error("unsupported"); } }), null);
  // 本预设自己声明的包不算宿主能力
  assert.equal(
    await bridge.__test.hostDocumentTool({
      compositionInventory: inventory({ id: "gongwen-expert", rows: [row("@deepseek-ai/dsh-tool-document")] }),
    }),
    null);
});

test("fallback compiles tool parameters and output into standard JSON Schema", () => {
  const def = bridge.buildGongwenToolDefinition();
  const compiled = bridge.__test.nativeDefineTool(def);
  const schema = compiled.parameters;
  assert.equal(schema.type, "object");
  assert.ok(schema.properties.command);
  assert.deepEqual(schema.required, ["command"]);
  assert.notEqual(schema.properties.command.required, true);
  for (const [key, value] of Object.entries(schema.properties)) {
    assert.ok(value.type, `${key} must have a standard schema type`);
    assert.equal(value.required, undefined, `${key} leaked DSH property-level required`);
  }
  assert.deepEqual(compiled.output.schema, def.output.schema);
  assert.equal(schema.type === def.parameters.type, false, "fallback must not pass shorthand through");
});

test("fallback handles nested value specs without DSH-only annotations", () => {
  const compiled = bridge.__test.compileParameterSchema({
    filter: {
      type: "object",
      required: true,
      properties: {
        name: { type: "string", required: true },
        payload: { type: "json" },
        options: { type: "array", items: { type: "string", required: true } },
      },
    },
    mode: { oneOf: [{ type: "string" }, { type: "json" }] },
  });
  assert.deepEqual(compiled.required, ["filter"]);
  assert.equal(compiled.properties.filter.properties.name.required, undefined);
  assert.deepEqual(compiled.properties.filter.properties.payload, {});
  assert.equal(compiled.properties.filter.properties.options.items.required, undefined);
  assert.deepEqual(compiled.properties.mode, { oneOf: [{ type: "string" }, {}] });
});

test("SDK and local fallback compile the same tool schema when SDK is available", async (t) => {
  const { createRequire } = await import("node:module");
  const require = createRequire(import.meta.url);
  let sdk;
  try {
    sdk = require("@deepseek-ai/dsh-tools");
  } catch {
    t.skip("@deepseek-ai/dsh-tools is not installed in this environment");
    return;
  }
  const def = bridge.buildGongwenToolDefinition();
  const fromSdk = sdk.defineTool(def);
  const fromFallback = bridge.__test.nativeDefineTool(def);
  assert.deepEqual(fromFallback.parameters, fromSdk.parameters);
  assert.deepEqual(fromFallback.output.schema, fromSdk.output.schema);
});

test("forced SDK resolution failure keeps registered schema valid and warns", async () => {
  const source = readFileSync(new URL("../../dsh/index.js", import.meta.url), "utf8")
    .replace('require_("@deepseek-ai/dsh-tools")', '(() => { throw new Error("forced-unavailable"); })()');
  const probe = join(scratch, "dsh-forced-fallback.mjs");
  writeFileSync(probe, source, "utf8");
  const warnings = [];
  const originalWarn = console.warn;
  console.warn = (...args) => warnings.push(args.join(" "));
  try {
    const { pathToFileURL } = await import("node:url");
    const fallback = await import(pathToFileURL(probe).href);
    const registered = fallback.__test.defineTool(fallback.buildGongwenToolDefinition());
    assert.equal(registered.parameters.type, "object");
    assert.deepEqual(registered.parameters.required, ["command"]);
    assert.equal(registered.parameters.properties.command.required, undefined);
    assert.ok(warnings.some((line) => line.includes("本地 schema 编译兜底")), warnings.join("\n"));
  } finally {
    console.warn = originalWarn;
  }
});

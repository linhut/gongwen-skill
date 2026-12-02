# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut.cn
# Licensed under the MIT License. See the LICENSE file for details.
"""公共最小测试集（随仓库分发，CI 门禁恢复用）。

设计约束（audit O1）：
- 只覆盖**纯逻辑**回归点：不需要 Word/pywin32、不需要网络、不依赖本机路径；
- 只用运行时依赖（python-docx/pyyaml/pydantic），不要求可选依赖（fonttools 缺失时相关用例跳过）；
- 文件内不得出现任何真实机关信息（sanitize-by-construction，入库前过禁词扫描）。

本地完整测试套件（284 例，含 Word 端到端）仍按仓库约定仅本地运行。
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


# ---------------------------------------------------------------- 版本一致性
def test_version_single_source():
    """gongwen.__version__ / package.json / pyproject.toml 三处版本必须一致。"""
    from gongwen import __version__

    pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.M)
    assert m, "pyproject.toml 缺 version 字段"
    assert __version__ == pkg["version"] == m.group(1)


def test_version_tag_format():
    """版本号必须是 x.y.z 三段数字（check-update 的 tag 解析依赖此格式）。"""
    from gongwen import __version__

    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__)


# ---------------------------------------------------------------- 字体供应链
def test_builtin_font_sha256_table_complete():
    """内置哈希表必须覆盖全部内置字体，且为合法 64 位十六进制。"""
    from engine.font_embed import BUILTIN_FONT_FILES, BUILTIN_FONT_SHA256

    files = set(BUILTIN_FONT_FILES.values())
    assert files == set(BUILTIN_FONT_SHA256), "BUILTIN_FONT_SHA256 与 BUILTIN_FONT_FILES 不一致"
    for name, digest in BUILTIN_FONT_SHA256.items():
        assert re.fullmatch(r"[0-9a-f]{64}", digest), f"{name} 的哈希不是合法 SHA256"


@pytest.mark.skipif(not (ROOT / "assets" / "fonts").exists(), reason="assets/fonts 不在 checkout 中")
def test_builtin_font_files_match_sha256():
    """仓库内置字体文件必须与已知哈希逐字节一致（CI 供应链自检）。"""
    from engine.font_embed import BUILTIN_FONT_SHA256, verify_font_sha256

    for name in BUILTIN_FONT_SHA256:
        path = ROOT / "assets" / "fonts" / name
        assert path.exists(), f"内置字体缺失：{name}"
        ok, msg = verify_font_sha256(str(path))
        assert ok, f"{name}: {msg}"


def test_verify_font_sha256_rejects_tampered(tmp_path):
    """同名字仿冒字体必须被拒绝，非内置字体必须放行。"""
    from engine.font_embed import verify_font_sha256

    fake = tmp_path / "仿宋_GB2312.ttf"
    fake.write_bytes(b"\x00\x01\x00\x00" + b"\x00" * 1_100_000)
    ok, msg = verify_font_sha256(str(fake))
    assert not ok, "仿冒字节必须拒绝"

    unknown = tmp_path / "自定义字体.ttf"
    unknown.write_bytes(b"\x00\x01\x00\x00" + b"\x00" * 1_100_000)
    ok2, _ = verify_font_sha256(str(unknown))
    assert ok2, "非内置字体不应被哈希表误拒"


def test_odttf_obfuscate_is_self_inverse():
    """ODTTF 混淆必须是自反变换（加解密同一函数，ECMA-376 §17.8.1）。"""
    from engine.font_embed import _obfuscate

    guid = "{12345678-1234-1234-1234-123456789ABC}"
    payload = bytes(range(256)) * 4
    once = _obfuscate(payload, guid)
    assert once != payload
    assert _obfuscate(once, guid) == payload

    # 混淆只作用于前 32 字节
    assert once[32:] == payload[32:]


def test_font_meta_charset_must_be_00():
    """w:charset 写 86 会让 Word 放弃嵌入字体（v2.23 实测教训），必须保持 "00"。"""
    import inspect

    from engine import font_embed

    src = inspect.getsource(font_embed)
    assert '"charset": "00"' in src, 'fontTable 的 charset 必须是 "00"'


def test_download_base_is_https_github():
    """字体下载源必须为 HTTPS（TLS 校验是供应链防线的前提）。"""
    from gongwen.cli.font_cmds import FONTS_DOWNLOAD_BASE

    assert FONTS_DOWNLOAD_BASE.startswith("https://")


# ---------------------------------------------------------------- pPr 顺序
def test_ppr_order_index_monotonic():
    """PPR_ORDER_INDEX 必须严格单调递增（ECMA-376 有序序列）。"""
    from engine.core.document._ppr import PPR_ORDER, PPR_ORDER_INDEX

    values = [PPR_ORDER_INDEX[tag] for tag in PPR_ORDER]
    assert values == sorted(values) and len(values) == len(set(values))


def test_set_ppr_child_orders_and_dedups():
    """set_pPr_child 按 schema 顺序插入并去重（jc 必须在 spacing 之后）。"""
    from lxml import etree

    from engine.core.document._ppr import set_pPr_child

    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

    def qn(t):
        return f"{{{W}}}{t}"

    pPr = etree.Element(qn("pPr"))
    set_pPr_child(pPr, etree.SubElement(etree.Element(qn("dummy")), qn("spacing")))
    set_pPr_child(pPr, etree.SubElement(etree.Element(qn("dummy")), qn("jc")))
    set_pPr_child(pPr, etree.SubElement(etree.Element(qn("dummy")), qn("ind")))
    tags = [etree.QName(c).localname for c in pPr]
    assert tags == ["spacing", "ind", "jc"], f"顺序错误：{tags}"

    # 去重：再次插入 jc 不产生第二份
    set_pPr_child(pPr, etree.SubElement(etree.Element(qn("dummy")), qn("jc")))
    tags2 = [etree.QName(c).localname for c in pPr]
    assert tags2.count("jc") == 1, f"jc 重复：{tags2}"


# ---------------------------------------------------------------- 命名规则
def test_naming_separator_and_date():
    """输出文件名：分隔符 "_" + 日期 YYYY-MM-DD（v2.18 规范）。"""
    from gongwen.cli.helpers import build_output_name

    today = date.today().strftime("%Y-%m-%d")
    got = build_output_name("D:/示例/关于开展专项检查的通知.docx", "A")
    assert got == f"关于开展专项检查的通知_{today}_v1.docx"

    got2 = build_output_name("X/通知+2026-11-27+v4.docx", "A")
    assert got2 == f"通知_{today}_v5.docx", "旧分隔符 + 号必须被规范化"


# ---------------------------------------------------------------- 规则库完整性
def test_rules_yaml_all_parse():
    """rules/official 全部 YAML 必须可解析（防手滑删字段/坏缩进）。"""
    import yaml

    rule_dir = ROOT / "rules" / "official"
    files = sorted(rule_dir.glob("*.yaml"))
    assert len(files) >= 20, f"规则文件数量异常：{len(files)}"
    for f in files:
        data = yaml.safe_load(f.read_text(encoding="utf-8"))
        assert isinstance(data, dict), f"{f.name} 顶层不是映射"


def test_sample_preset_sanitized():
    """随包分发的版式预设必须是脱敏占位（v2.22.2 防泄密回归）。

    约定：机关名/印发机关以拉丁 "XX" 开头、文号代字以拉丁 "X" 开头（如
    "X政办发〔2026〕1号"）。本守卫不携带任何真实机关信息，用模式断言拦截：
    CJK 代字文号、真实届次、本机绝对路径都不得出现。
    """
    import json

    sample = (ROOT / "etc" / "redheader_sample.json").read_text(encoding="utf-8")
    data = json.loads(sample)

    for field in ("org_name", "printer"):
        value = data.get("header", {}).get(field) or data.get("footer", {}).get(field) or ""
        assert value.startswith("XX"), f"{field} 必须以占位 XX 开头：{value!r}"

    # 文号代字必须是拉丁占位（如 "X政办发〔2026〕1号"）；真实机关的 CJK 代字（如省简称开头）会被拦截
    tokens = re.findall(r'[^"\s，,。]{1,12}[〔(]20\d{2}[〕)]\s*\d*\s*号?', sample)
    for tok in tokens:
        assert tok[0].isascii(), f"文号代字必须是占位（拉丁字母开头）：{tok!r}"
    assert not re.search(r"第[一二三四五六七八九十百]+届", sample), "不得出现真实届次活动名"
    assert not re.search(r"[A-Z]:\\\\", sample), "示例预设不得包含本机绝对路径"


# ---------------------------------------------------------------- 诊断收集器（审计 P1-C）
def test_diagnostics_collector_lifecycle():
    """add/snapshot/reset/json_or_none 生命周期与快照隔离。"""
    from engine.diagnostics import add, snapshot, reset, json_or_none

    reset()
    assert json_or_none() is None, "空收集器必须返回 None（payload 兼容）"

    add("code_a", "消息甲", key1="v1")
    add("code_b", "消息乙")
    snap = snapshot()
    assert [i["code"] for i in snap] == ["code_a", "code_b"]
    assert snap[0]["detail"] == "key1=v1"
    assert "detail" not in snap[1], "无 detail 时不得出现空字段"

    # 快照隔离：reset 不影响已取走的拷贝
    reset()
    assert json_or_none() is None
    assert len(snap) == 2


def test_embed_disabled_records_warning(monkeypatch):
    """应急开关关闭时，静默跳过必须留痕（--json 消费方才能感知）。"""
    from engine import diagnostics
    from engine.font_embed import embed_for_output

    monkeypatch.setenv("GONGWEN_EMBED_FONTS", "off")
    diagnostics.reset()
    res = embed_for_output("不存在.docx", enabled=True, quiet=True)
    assert res is None
    snap = diagnostics.snapshot()
    assert any(i["code"] == "font_embed_disabled" for i in snap)
    diagnostics.reset()


def test_md2docx_json_has_warnings_field():
    """md2docx --json 必须输出单 JSON 文档且含 warnings 键（null 或列表）。"""
    import subprocess
    import tempfile
    import os

    py = sys.executable or "python"
    with tempfile.TemporaryDirectory() as td:
        md = Path(td) / "in.md"
        md.write_text("# 关于测试的通知\n\n各处室：\n\n特此通知。\n", encoding="utf-8")
        out = Path(td) / "out.docx"
        proc = subprocess.run(
            [py, "-m", "gongwen", "md2docx", str(md), "-o", str(out), "--json"],
            capture_output=True, text=True, cwd=str(ROOT), timeout=120,
        )
        assert proc.returncode == 0, f"md2docx 失败: {proc.stderr[-300:]}"
        payload = json.loads(proc.stdout)  # stdout 必须是单一 JSON 文档（无文本污染）
        assert "warnings" in payload, "--json payload 必须含 warnings 键"
        assert payload["warnings"] is None or isinstance(payload["warnings"], list)


def test_md2docx_unknown_doctype_warns_via_json():
    """未知文种回退必须同时出现在 --json warnings（且不污染 stdout）。"""
    import subprocess
    import tempfile

    py = sys.executable or "python"
    with tempfile.TemporaryDirectory() as td:
        md = Path(td) / "in.md"
        md.write_text("# 关于测试的通知\n\n各处室：\n\n特此通知。\n", encoding="utf-8")
        out = Path(td) / "out.docx"
        proc = subprocess.run(
            [py, "-m", "gongwen", "md2docx", str(md), "-o", str(out),
             "-t", "不存在的文种XX", "--json"],
            capture_output=True, text=True, cwd=str(ROOT), timeout=120,
        )
        payload = json.loads(proc.stdout)  # stdout 仍必须是纯 JSON（警告走 stderr）
        warns = payload.get("warnings") or []
        assert any(i["code"] == "doc_type_fallback" for i in warns), \
            f"未知文种回退未留痕：{warns}"


# ---------------------------------------------------------------- 诊断收集器（审计 P1-C）
def test_diagnostics_collector_lifecycle():
    """add/snapshot/reset/json_or_none 生命周期与快照隔离。"""
    from engine.diagnostics import add, snapshot, reset, json_or_none

    reset()
    assert json_or_none() is None, "空收集器必须返回 None（payload 兼容）"

    add("code_a", "消息甲", key1="v1")
    add("code_b", "消息乙")
    snap = snapshot()
    assert [i["code"] for i in snap] == ["code_a", "code_b"]
    assert snap[0]["detail"] == "key1=v1"
    assert "detail" not in snap[1], "无 detail 时不得出现空字段"

    # 快照隔离：reset 不影响已取走的拷贝
    reset()
    assert json_or_none() is None
    assert len(snap) == 2


def test_embed_disabled_records_warning(monkeypatch):
    """应急开关关闭时，静默跳过必须留痕（--json 消费方才能感知）。"""
    from engine import diagnostics
    from engine.font_embed import embed_for_output

    monkeypatch.setenv("GONGWEN_EMBED_FONTS", "off")
    diagnostics.reset()
    res = embed_for_output("不存在.docx", enabled=True, quiet=True)
    assert res is None
    snap = diagnostics.snapshot()
    assert any(i["code"] == "font_embed_disabled" for i in snap)
    diagnostics.reset()


def test_md2docx_json_has_warnings_field():
    """md2docx --json 必须输出单 JSON 文档且含 warnings 键（null 或列表）。"""
    import subprocess
    import tempfile
    import os

    py = sys.executable or "python"
    with tempfile.TemporaryDirectory() as td:
        md = Path(td) / "in.md"
        md.write_text("# 关于测试的通知\n\n各处室：\n\n特此通知。\n", encoding="utf-8")
        out = Path(td) / "out.docx"
        proc = subprocess.run(
            [py, "-m", "gongwen", "md2docx", str(md), "-o", str(out), "--json"],
            capture_output=True, text=True, cwd=str(ROOT), timeout=120,
        )
        assert proc.returncode == 0, f"md2docx 失败: {proc.stderr[-300:]}"
        payload = json.loads(proc.stdout)  # stdout 必须是单一 JSON 文档（无文本污染）
        assert "warnings" in payload, "--json payload 必须含 warnings 键"
        assert payload["warnings"] is None or isinstance(payload["warnings"], list)


def test_md2docx_unknown_doctype_warns_via_json():
    """未知文种回退必须同时出现在 --json warnings（且不污染 stdout）。"""
    import subprocess
    import tempfile

    py = sys.executable or "python"
    with tempfile.TemporaryDirectory() as td:
        md = Path(td) / "in.md"
        md.write_text("# 关于测试的通知\n\n各处室：\n\n特此通知。\n", encoding="utf-8")
        out = Path(td) / "out.docx"
        proc = subprocess.run(
            [py, "-m", "gongwen", "md2docx", str(md), "-o", str(out),
             "-t", "不存在的文种XX", "--json"],
            capture_output=True, text=True, cwd=str(ROOT), timeout=120,
        )
        payload = json.loads(proc.stdout)  # stdout 仍必须是纯 JSON（警告走 stderr）
        warns = payload.get("warnings") or []
        assert any(i["code"] == "doc_type_fallback" for i in warns), \
            f"未知文种回退未留痕：{warns}"

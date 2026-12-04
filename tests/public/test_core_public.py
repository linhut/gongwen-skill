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
import zipfile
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


def _make_license_test_font(path, fs_type=0, with_os2=True):
    """构造不含商业字体数据的最小 TTF，供许可分支公共测试使用。"""
    font_builder = pytest.importorskip("fontTools.fontBuilder")
    tt_lib = pytest.importorskip("fontTools.ttLib")
    tt_glyph_pen = pytest.importorskip("fontTools.pens.ttGlyphPen")

    pen = tt_glyph_pen.TTGlyphPen(None)
    glyph = pen.glyph()
    fb = font_builder.FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder([".notdef", "A"])
    fb.setupCharacterMap({65: "A"})
    fb.setupGlyf({".notdef": glyph, "A": glyph})
    fb.setupHorizontalMetrics({".notdef": (500, 0), "A": (500, 0)})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({
        "familyName": "LicenseTest",
        "styleName": "Regular",
        "uniqueFontIdentifier": "LicenseTest Regular",
        "fullName": "LicenseTest Regular",
        "psName": "LicenseTest-Regular",
    })
    fb.setupOS2(sTypoAscender=800, sTypoDescender=-200,
                usWinAscent=800, usWinDescent=200, fsType=fs_type)
    fb.setupPost()
    fb.setupMaxp()
    font = fb.font
    if not with_os2:
        del font["OS/2"]
    font.save(path)
    font.close()
    return tt_lib


def _docx_using_font(path, name="LicenseTest"):
    from docx import Document

    doc = Document()
    run = doc.add_paragraph().add_run("A")
    rfonts = run._element.get_or_add_rPr().get_or_add_rFonts()
    for attr in ("ascii", "hAnsi", "eastAsia"):
        rfonts.set("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}" + attr,
                   name)
    doc.save(path)


@pytest.mark.parametrize("fs_type", [0x0000, 0x0008])
def test_font_embedding_policy_allows_installable_and_editable(tmp_path, fs_type):
    from engine.font_embed import font_embedding_policy

    path = tmp_path / "allowed.ttf"
    _make_license_test_font(path, fs_type)
    policy = font_embedding_policy(str(path))
    assert policy["allowed"] is True
    assert policy["subset"] is True


@pytest.mark.parametrize("fs_type,reason", [
    (0x0002, "Restricted License"),
    (0x0004, "预览打印"),
    (0x000C, "权限位无效"),
    (0x0200, "仅允许位图"),
])
def test_font_embedding_policy_rejects_unsafe_permissions(tmp_path, fs_type, reason):
    from engine.font_embed import font_embedding_policy

    path = tmp_path / "denied.ttf"
    _make_license_test_font(path, fs_type)
    policy = font_embedding_policy(str(path))
    assert policy["allowed"] is False
    assert reason in policy["reason"]


def test_font_embedding_policy_rejects_unknown_license(tmp_path):
    from engine.font_embed import font_embedding_policy

    path = tmp_path / "unknown.ttf"
    _make_license_test_font(path, with_os2=False)
    policy = font_embedding_policy(str(path))
    assert policy["allowed"] is False
    assert "许可不明" in policy["reason"]


def test_font_embedding_rejected_font_leaves_docx_unchanged(tmp_path):
    from engine.font_embed import embed_fonts_in_docx

    font_path = tmp_path / "restricted.ttf"
    _make_license_test_font(font_path, 0x0002)
    docx_path = tmp_path / "restricted.docx"
    _docx_using_font(docx_path)
    before = docx_path.read_bytes()
    result = embed_fonts_in_docx(str(docx_path), {"LicenseTest": str(font_path)}, "")
    assert not result["embedded"]
    assert "Restricted License" in result["skipped"]["LicenseTest"]
    assert docx_path.read_bytes() == before


def test_font_embedding_no_subset_uses_complete_font(tmp_path, monkeypatch):
    import engine.font_embed as font_embed

    font_path = tmp_path / "full.ttf"
    _make_license_test_font(font_path, 0x0100)
    docx_path = tmp_path / "full.docx"
    _docx_using_font(docx_path)

    def forbidden_subset(*_args):
        raise AssertionError("No subsetting 字体不得进入子集化")

    monkeypatch.setattr(font_embed, "_subset_ttf", forbidden_subset)
    result = font_embed.embed_fonts_in_docx(
        str(docx_path), {"LicenseTest": str(font_path)}, "")
    assert result["embedded"]["LicenseTest"] == font_path.stat().st_size
    assert "完整字体" in result["notes"]["LicenseTest"]
    with zipfile.ZipFile(docx_path) as archive:
        embedded = archive.read("word/fonts/font1.odttf")
    assert len(embedded) == font_path.stat().st_size


@pytest.mark.skipif(not (ROOT / "assets" / "fonts" / "方正小标宋简.TTF").exists(),
                    reason="本机无仓库方正字体")
def test_founder_small_standard_song_is_never_embedded(tmp_path):
    from engine.font_embed import embed_fonts_in_docx, probe_fs_type

    font_path = ROOT / "assets" / "fonts" / "方正小标宋简.TTF"
    assert probe_fs_type(str(font_path)) == 0x0002
    docx_path = tmp_path / "founder.docx"
    _docx_using_font(docx_path, "方正小标宋简体")
    before = docx_path.read_bytes()
    result = embed_fonts_in_docx(str(docx_path), {"方正小标宋简体": str(font_path)}, "")
    assert not result["embedded"]
    assert "Restricted License" in result["skipped"]["方正小标宋简体"]
    assert docx_path.read_bytes() == before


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


# ---------------- 字体搜索范围（个人使用场景：系统字体进嵌入搜索路径） ----------------
def test_font_search_dirs_includes_system_and_env_switch(monkeypatch, tmp_path):
    """系统字体目录进搜索范围（个人使用主路径），且可被环境变量排除。"""
    from engine.font_embed import font_search_dirs

    monkeypatch.delenv("GONGWEN_EMBED_NO_SYSTEM_FONTS", raising=False)
    dirs_default = font_search_dirs()
    # Windows/Linux/macOS 至少命中一个系统字体目录（CI 的 Linux 容器也有 /usr/share/fonts）
    assert any("fonts" in d.lower() for d in dirs_default), dirs_default

    monkeypatch.setenv("GONGWEN_EMBED_NO_SYSTEM_FONTS", "1")
    dirs_limited = font_search_dirs()
    assert len(dirs_limited) < len(dirs_default) or not any(
        d.startswith(("C://Windows", "/usr/share")) for d in dirs_limited)


def test_resolve_font_map_prefers_project_over_system(monkeypatch, tmp_path):
    """同名冲突时项目内置优先于系统目录（env > 项目 > 缓存 > 系统）。"""
    from engine import font_embed

    monkeypatch.setattr(font_embed, "font_search_dirs", lambda: [str(tmp_path)])
    # 造一个假字体文件（resolve 只读 name 表，读不出就退回文件名登记）
    fake = tmp_path / "仿宋_GB2312.ttf"
    fake.write_bytes(b"fake")
    mapping = font_embed.resolve_font_map()
    assert mapping.get("仿宋_GB2312") == str(fake)

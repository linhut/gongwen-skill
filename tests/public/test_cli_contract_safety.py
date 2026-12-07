# -*- coding: utf-8 -*-
"""CLI 写回、验证和 JSON 失败契约的公共回归。"""
from __future__ import annotations

import argparse
import io
import json
from pathlib import Path

import pytest
from docx import Document

from gongwen.cli.draft_cmds import cmd_draft
from gongwen.cli.helpers import parse_config_overrides


def test_invalid_config_override_is_fatal():
    with pytest.raises(ValueError, match="JSON"):
        parse_config_overrides("{bad")
    with pytest.raises(ValueError, match="对象"):
        parse_config_overrides("[]")


def test_json_file_not_found_is_machine_readable(tmp_path, capsys):
    from gongwen.cli.app import main

    missing = tmp_path / "missing.docx"
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("sys.argv", ["gongwen", "parse", str(missing), "--json"])
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["success"] is False
    assert payload["error"]["code"] == "file_not_found"


def test_draft_stdin_front_matter_drives_both_stages(tmp_path, monkeypatch, capsys):
    out = tmp_path / "speech.docx"
    markdown = "---\ndoc_type: speech\n---\n# 测试讲话稿\n\n各位同事：\n\n今天测试。\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(markdown))
    args = argparse.Namespace(
        input="-", output=str(out), doc_type=None, recipients=[], signer="",
        date="", attachments=[], no_ai_declaration=True, config_overrides="",
        verify=False, json=True, embed_fonts=False,
    )
    rc = cmd_draft(args)
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["doc_type"] == "speech"
    assert payload["input"] == "-"
    assert out.exists()


def test_optimize_verify_exception_returns_nonzero(tmp_path, monkeypatch):
    from engine.core.document import parser as parser_module
    from gongwen._legacy import cmd_optimize

    src = tmp_path / "source.docx"
    doc = Document()
    doc.add_paragraph("正文")
    doc.save(src)
    out = tmp_path / "out.docx"
    original = parser_module.parse_docx
    calls = 0

    def fail_on_verify(path):
        nonlocal calls
        calls += 1
        if calls > 1:
            raise ValueError("审计模拟：验证读取失败")
        return original(path)

    monkeypatch.setattr(parser_module, "parse_docx", fail_on_verify)
    args = argparse.Namespace(
        input=str(src), output=str(out), doc_type="notice", selected_rules=None,
        layout=None, apply=True, remove_ai_declaration=True,
        config_overrides="", verify=True, json=False, embed_fonts=False,
    )
    assert cmd_optimize(args) == 1


def test_precheck_rejects_filtered_llm_index_before_output(tmp_path):
    from gongwen.cli.content_cmds import _precheck_changes

    doc = Document()
    doc.add_paragraph("第一段")
    doc.add_paragraph("")
    doc.add_paragraph("第三段")
    src = tmp_path / "blank.docx"
    doc.save(src)
    report = _precheck_changes(str(src), [{
        "paragraph_index": 1,
        "original_text": "第三段",
        "optimized_text": "第三段已改",
    }])
    assert report["mismatched"] == 1
    assert report["items"][0]["para_text"] == ""


def test_doctor_font_check_uses_import_cache_and_system_paths(tmp_path, monkeypatch):
    from gongwen.cli import doctor_cmds, font_cmds

    cached = tmp_path / "cached.ttf"
    cached.write_bytes(b"x" * 10001)
    monkeypatch.setattr(font_cmds, "GONGWEN_FONTS", {"DummyFont": "dummy.ttf"})
    monkeypatch.setattr(font_cmds, "_ensure_font_file", lambda *_args: cached)
    result = doctor_cmds._check_fonts()
    assert result["ok"] is True
    assert "1/1 可用" in result["detail"]


def test_doctor_font_missing_is_warning_not_failure(monkeypatch):
    """字体是可选增强：缺失应记 warning，不阻断 doctor/CI。"""
    from gongwen.cli import doctor_cmds, font_cmds

    monkeypatch.setattr(font_cmds, "GONGWEN_FONTS", {"DummyFont": "dummy.ttf"})
    monkeypatch.setattr(font_cmds, "_ensure_font_file", lambda *_args: None)
    result = doctor_cmds._check_fonts()
    assert result["ok"] is None
    assert "font import" in result["hint"]


def test_doctor_npm_dry_run_excludes_cache_without_scripts(monkeypatch):
    import shutil
    import subprocess
    from gongwen.cli import doctor_cmds

    payload = json.dumps([{"files": [
        {"path": "engine/a.py"},
        {"path": "engine/__pycache__/a.pyc"},
        {"path": "gongwen/cli/__pycache__/b.pyc"},
    ]}])

    def fake_run(*_args, **_kwargs):
        return subprocess.CompletedProcess("npm", 0, stdout=payload, stderr="")

    monkeypatch.setattr(shutil, "which", lambda _name: "npm")
    monkeypatch.setattr(doctor_cmds.subprocess, "run", fake_run)
    result = doctor_cmds._check_npm_package()
    assert result["ok"] is True
    assert "1 文件（已排除缓存）" in result["detail"]

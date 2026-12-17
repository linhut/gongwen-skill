# -*- coding: utf-8 -*-
"""文件系统、日志与并发安全公共回归测试。"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def _run_with_data_dir(data_dir: Path, code: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["GONGWEN_DATA_DIR"] = str(data_dir)
    return subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, env=env,
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )


def test_tmp_dir_is_process_private_and_preserves_shared_files(tmp_path):
    data_dir = tmp_path / "data"
    shared = data_dir / "tmp" / "shared.txt"
    shared.parent.mkdir(parents=True)
    shared.write_text("keep", encoding="utf-8")
    code = (
        "from engine.config import TMP_DIR; "
        "(TMP_DIR / 'owned.txt').write_text('owned', encoding='utf-8'); "
        "print(TMP_DIR)"
    )

    first = _run_with_data_dir(data_dir, code)
    second = _run_with_data_dir(data_dir, code)
    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    first_dir = Path(first.stdout.strip().splitlines()[-1])
    second_dir = Path(second.stdout.strip().splitlines()[-1])
    assert first_dir != second_dir
    assert first_dir.parent == second_dir.parent == shared.parent
    assert not first_dir.exists(), "退出时只应删除本进程目录"
    assert not second_dir.exists(), "退出时只应删除本进程目录"
    assert shared.read_text(encoding="utf-8") == "keep"


def test_tmp_symlink_is_rejected_without_touching_target(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    target = tmp_path / "target"
    target.mkdir()
    sentinel = target / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    try:
        (data_dir / "tmp").symlink_to(target, target_is_directory=True)
    except OSError as exc:
        if os.name != "nt":
            pytest.skip(f"当前平台不能创建目录链接: {exc}")
        # Windows 无需符号链接权限即可创建 junction，必须覆盖同一防线。
        junction = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(data_dir / "tmp"), str(target)],
            capture_output=True, text=True, timeout=10,
        )
        if junction.returncode != 0:
            pytest.skip(f"当前环境不能创建目录链接或 junction: {junction.stderr}")

    proc = _run_with_data_dir(data_dir, "import engine.config")
    assert proc.returncode != 0
    assert "拒绝使用符号链接或 junction" in proc.stderr
    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_logger_falls_back_to_stderr_when_file_is_unavailable(tmp_path, monkeypatch, capsys):
    from logging.handlers import RotatingFileHandler
    import engine.utils.logger as logger_module

    not_a_directory = tmp_path / "blocked"
    not_a_directory.write_text("file", encoding="utf-8")
    monkeypatch.setattr(logger_module, "APP_DATA_DIR", not_a_directory)
    test_logger = logger_module.setup_logger("filesystem_safety_logging")
    test_logger.info("stderr-only-message")

    assert not any(isinstance(handler, RotatingFileHandler) for handler in test_logger.handlers)
    stderr = capsys.readouterr().err
    assert "已降级为仅 stderr 输出" in stderr
    assert "stderr-only-message" in stderr


def test_live_edit_does_not_log_or_persist_body_by_default(tmp_path, monkeypatch, caplog):
    import engine.live_edit as live_edit

    original = "confidential-original-body"
    optimized = "confidential-optimized-body"
    monkeypatch.setattr(
        live_edit, "replace_paragraph_text",
        lambda model, index, text: setattr(model.paragraphs[index], "text", text),
    )
    monkeypatch.setattr(live_edit, "generate_docx", lambda model, path: Path(path))
    caplog.set_level(logging.INFO)

    session = live_edit.LiveEditSession(tmp_path / "input.docx")
    session.model = SimpleNamespace(paragraphs=[SimpleNamespace(text=original)])
    session._start_time = datetime.now()
    session.edit_text(0, optimized)
    output = tmp_path / "default.docx"
    session.finalize(output)

    assert original not in caplog.text and optimized not in caplog.text
    assert not output.with_suffix(".changes.json").exists()

    opted_in = live_edit.LiveEditSession(tmp_path / "input.docx", save_change_log=True)
    opted_in.model = SimpleNamespace(paragraphs=[SimpleNamespace(text=original)])
    opted_in._start_time = datetime.now()
    opted_in.edit_text(0, optimized)
    opted_output = tmp_path / "opted-in.docx"
    opted_in.finalize(opted_output)
    saved = json.loads(opted_output.with_suffix(".changes.json").read_text(encoding="utf-8"))
    assert saved["changes"][0]["original_text"] == original


def test_handoff_concurrent_same_name_writes_do_not_lose_updates(tmp_path, monkeypatch):
    import engine.handoff as handoff

    monkeypatch.setattr(handoff, "HANDOFF_DIR", tmp_path)

    def write(index: int):
        return handoff.write_handoff(
            "shared-session", context={}, next_steps=[],
            completed=[{"item": f"task-{index}", "evidence": "test"}],
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        paths = list(pool.map(write, range(24)))

    assert len(set(paths)) == 1
    saved = json.loads(paths[0].read_text(encoding="utf-8"))
    assert {item["item"] for item in saved["completed"]} == {f"task-{i}" for i in range(24)}
    assert not list(tmp_path.glob("*.tmp"))
    assert not list(tmp_path.glob("*.lock"))


@pytest.mark.parametrize("prefix", ["../escape", r"..\escape", "/tmp/escape", r"C:\escape"])
def test_table_sign_prefix_cannot_escape_output_dir(tmp_path, prefix):
    from engine.table_sign_generator import generate_table_signs

    template = tmp_path / "template.dotx"
    template.write_bytes(b"test")
    with pytest.raises(ValueError, match="前缀|路径|字符"):
        generate_table_signs(["张三"], tmp_path / "out", prefix=prefix, template_path=template)


@pytest.mark.parametrize("name", ["../escape", r"..\escape", "/tmp/escape", r"C:\escape"])
def test_table_sign_name_cannot_escape_output_dir(tmp_path, name):
    from engine.table_sign_generator import generate_table_signs

    template = tmp_path / "template.dotx"
    template.write_bytes(b"test")
    with pytest.raises(ValueError, match="姓名|路径|字符"):
        generate_table_signs([name], tmp_path / "out", template_path=template)


def test_rule_cache_cleanup_uses_both_existing_interfaces(monkeypatch):
    from engine.core.rules import engine as engine_module
    from engine.core.rules import manager
    from gongwen.cli.misc_cmds import _clear_rule_caches

    calls = []
    monkeypatch.setattr(manager, "clear_rules_cache", lambda: calls.append("manager"))
    monkeypatch.setattr(
        engine_module.RuleEngine, "clear_cache",
        lambda self: calls.append("engine"),
    )
    _clear_rule_caches()
    assert calls == ["manager", "engine"]

# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""技能副本漂移检查（2026-12-28 事故：本机 v1.12.x 旧技能副本规则覆盖仓库新规则）。

旧副本带 body.bold: true 的废弃规则，Agent 加载到哪份就套用哪份——只查 PyPI
最新版本号发现不了本机漂移，必须扫描各 Agent 技能目录。
"""
import json
from pathlib import Path

from gongwen import __version__ as CURRENT
from gongwen.cli.doctor_cmds import (
    _check_skill_copies,
    _is_gongwen_skill_copy,
    _read_skill_copy_version,
)


def _make_copy(root: Path, name: str, version: str | None, with_package: bool = True) -> Path:
    d = root / name
    d.mkdir(parents=True)
    if with_package:
        pkg = d / "gongwen"
        pkg.mkdir()
        (pkg / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    return d


def test_stale_skill_copy_is_fail(tmp_path: Path):
    _make_copy(tmp_path, "gongwen-skill", "0.0.1")
    entry = _check_skill_copies(roots=[tmp_path])
    assert entry["name"] == "技能副本漂移"
    assert entry["ok"] is False
    assert "0.0.1" in entry["detail"]
    assert "git" in entry["hint"]


def test_current_copy_passes(tmp_path: Path):
    _make_copy(tmp_path, "gongwen-skill", CURRENT)
    entry = _check_skill_copies(roots=[tmp_path])
    assert entry["ok"] is True, entry
    assert f"v{CURRENT}" in entry["detail"]


def test_unrelated_directories_are_ignored(tmp_path: Path):
    (tmp_path / "other-skill").mkdir()
    (tmp_path / "other-skill" / "SKILL.md").write_text(
        "---\nname: other-skill\ndescription: x\n---\n", encoding="utf-8")
    # 只有引导脚本的市场包装层（无 gongwen 包、SKILL.md 名字不同）也不算副本
    wrapper = tmp_path / "gongwen-toolkit"
    wrapper.mkdir()
    (wrapper / "_skillhub_meta.json").write_text(
        json.dumps({"name": "公文全流程处理专家", "version": "0.0.1"}), encoding="utf-8")
    entry = _check_skill_copies(roots=[tmp_path])
    assert entry["ok"] is True
    assert "0 份副本" in entry["detail"]


def test_old_runtime_cache_warns_but_does_not_fail(tmp_path: Path):
    root = tmp_path / "wb-runtime"
    _make_copy(root, "deadbeef", "0.0.1")
    entry = _check_skill_copies(roots=[root])
    assert entry["ok"] is None
    assert entry["ok"] is not False


def test_missing_version_is_reported_as_unknown(tmp_path: Path):
    d = _make_copy(tmp_path, "gongwen-skill", None, with_package=False)
    (d / "SKILL.md").write_text("---\nname: gongwen-skill\n---\n", encoding="utf-8")
    entry = _check_skill_copies(roots=[tmp_path])
    assert entry["ok"] is None
    assert "?" in entry["detail"]


def test_version_fallback_to_skillhub_meta(tmp_path: Path):
    d = tmp_path / "gongwen-skill"
    d.mkdir()
    (d / "_skillhub_meta.json").write_text(json.dumps({"version": "1.2.3"}), encoding="utf-8")
    assert _read_skill_copy_version(d) == "1.2.3"


def test_version_fallback_to_pyproject(tmp_path: Path):
    d = tmp_path / "gongwen-skill"
    d.mkdir()
    (d / "pyproject.toml").write_text('[project]\nversion = "4.5.6"\n', encoding="utf-8")
    assert _read_skill_copy_version(d) == "4.5.6"


def test_copy_detection_by_skill_md_name(tmp_path: Path):
    d = _make_copy(tmp_path, "gongwen-skill", None, with_package=False)
    (d / "SKILL.md").write_text("---\nname: gongwen-skill\n---\n", encoding="utf-8")
    assert _is_gongwen_skill_copy(d) is True


def test_env_var_overrides_roots(tmp_path: Path, monkeypatch):
    import os
    _make_copy(tmp_path, "gongwen-skill", "0.0.1")
    monkeypatch.setenv("GONGWEN_SKILL_COPY_ROOTS", os.pathsep.join([str(tmp_path)]))
    from gongwen.cli.doctor_cmds import _skill_copy_roots
    assert _skill_copy_roots() == [tmp_path]
    assert _check_skill_copies()["ok"] is False

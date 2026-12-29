# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""WorkBuddy 技能包资源可见性 + 两级目录回归。

两轮真实平台反馈：
- v2.39.0：runtime.zip 内资源不可见，判内置文件缺失。
- v2.40.0 首次重打包：外层 rules/official/*.yaml 为三级文件，判目录层级超限。

构建脚本仅本地保留，不入库；存在该脚本的环境运行本测试，其余环境跳过。
"""
import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
BUILD_SCRIPT = REPO / "scripts" / "build_workbuddy_package.py"
pytestmark = pytest.mark.skipif(not BUILD_SCRIPT.is_file(), reason="本地构建脚本不存在")


def _builder():
    spec = importlib.util.spec_from_file_location("wb_package_builder", BUILD_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _minimal_package(root: Path) -> Path:
    pkg = root / "gongwen-toolkit"
    refs = pkg / "references"
    refs.mkdir(parents=True)
    (pkg / "SKILL.md").write_text(
        "---\nname: gongwen-toolkit\nversion: 9.9.9\n---\n"
        "规则引擎 check_rules/fix_rules；读取 references/_common.yaml。\n", encoding="utf-8")
    for rel in ("references/_common.yaml", "references/_longdoc.yaml", "references/speech.yaml",
                "references/style-prompts.md", "references/usage-prompts.md"):
        (pkg / rel).write_text("x", encoding="utf-8")
    return pkg


def test_visible_resource_contract_is_flat():
    module = _builder()
    assert "rules" not in module.VISIBLE_RESOURCE_DIRS if hasattr(module, "VISIBLE_RESOURCE_DIRS") else True
    for source, target in module.VISIBLE_RESOURCES.items():
        assert (REPO / source).is_file(), source
        assert target.startswith("references/")
        assert len(target.split("/")) == 2
        assert target in module.REQUIRED_SKILL_RESOURCES
    for source, target in module.SKILL_REF_REWRITES.items():
        assert len(target.split("/")) == 2


def test_flat_resources_pass(tmp_path):
    pkg = _minimal_package(tmp_path)
    assert _builder().validate_package(str(pkg), "9.9.9") == []


def test_third_level_file_is_rejected(tmp_path):
    pkg = _minimal_package(tmp_path)
    nested = pkg / "rules" / "official"
    nested.mkdir(parents=True)
    (nested / "_common.yaml").write_text("x", encoding="utf-8")
    problems = _builder().validate_package(str(pkg), "9.9.9")
    assert any("目录" in p and "_common.yaml" in p for p in problems)


def test_deep_reference_is_rejected(tmp_path):
    pkg = _minimal_package(tmp_path)
    (pkg / "SKILL.md").write_text(
        "---\nname: gongwen-toolkit\nversion: 9.9.9\n---\n"
        "读取 prompts/style-prompts.md\n", encoding="utf-8")
    problems = _builder().validate_package(str(pkg), "9.9.9")
    assert any("prompts" in p for p in problems)


def test_missing_visible_resource_is_rejected(tmp_path):
    pkg = _minimal_package(tmp_path)
    (pkg / "references" / "style-prompts.md").unlink()
    problems = _builder().validate_package(str(pkg), "9.9.9")
    assert any("references/style-prompts.md" in p for p in problems)

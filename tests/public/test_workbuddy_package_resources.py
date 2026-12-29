# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""WorkBuddy 技能包资源可见性回归（v2.39.0 上架驳回：runtime.zip 内资源不可见）。

构建脚本仅本地保留，不入库；存在该脚本的环境运行本测试，其余环境跳过。
"""
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
BUILD_SCRIPT = REPO / "scripts" / "build_workbuddy_package.py"
pytestmark = pytest.mark.skipif(not BUILD_SCRIPT.is_file(), reason="本地构建脚本不存在")


def test_visible_resource_contract():
    import importlib.util
    spec = importlib.util.spec_from_file_location("wb_package_builder", BUILD_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    for rel in ("rules/official/_common.yaml", "prompts/style-prompts.md",
                "prompts/usage-prompts.md"):
        assert rel in module.REQUIRED_SKILL_RESOURCES
        assert (REPO / rel).is_file(), rel
    assert module.VISIBLE_RESOURCE_DIRS == ["rules", "prompts"]


def test_reference_scan_ignores_rule_names(tmp_path):
    # check_rules/fix_rules 是规则名，不得误判为缺失文件。
    pkg = tmp_path / "gongwen-toolkit"
    pkg.mkdir()
    (pkg / "SKILL.md").write_text(
        "---\nname: gongwen-toolkit\nversion: 9.9.9\n---\n"
        "规则引擎 check_rules/fix_rules；参考 prompts/style-prompts.md。\n", encoding="utf-8")
    (pkg / "prompts").mkdir()
    (pkg / "prompts" / "style-prompts.md").write_text("x", encoding="utf-8")
    (pkg / "prompts" / "usage-prompts.md").write_text("x", encoding="utf-8")
    rules = pkg / "rules" / "official"
    rules.mkdir(parents=True)
    (rules / "_common.yaml").write_text("x", encoding="utf-8")

    import importlib.util
    spec = importlib.util.spec_from_file_location("wb_package_builder", BUILD_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.validate_package(str(pkg), "9.9.9") == []


def test_missing_visible_resource_is_rejected(tmp_path):
    pkg = tmp_path / "gongwen-toolkit"
    pkg.mkdir()
    (pkg / "SKILL.md").write_text(
        "---\nname: gongwen-toolkit\nversion: 9.9.9\n---\n"
        "读取 prompts/style-prompts.md\n", encoding="utf-8")

    import importlib.util
    spec = importlib.util.spec_from_file_location("wb_package_builder", BUILD_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    problems = module.validate_package(str(pkg), "9.9.9")
    assert any("prompts/style-prompts.md" in p for p in problems)

# -*- coding: utf-8 -*-
"""规则引擎安全与可执行性公共回归测试。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engine.core.document.models import DocumentModel, Paragraph, Run, RunFormat  # noqa: E402
from engine.core.rules import manager  # noqa: E402
from engine.core.rules.checker import check_document  # noqa: E402
from engine.core.rules.fixer import _ACTION_MAP, apply_fixes, get_last_fix_stats  # noqa: E402


def _para(text="正文", *, role="body", font="仿宋_GB2312", size=16.0, bold=False):
    return Paragraph(
        index=0, text=text, role=role,
        is_heading=role == "title", heading_level=0 if role == "title" else None,
        runs=[Run(index=0, text=text,
                  format=RunFormat(font_name=font, font_size_pt=size, bold=bold))],
    )


@pytest.fixture
def rule_dirs(tmp_path, monkeypatch):
    official = tmp_path / "official"
    custom = tmp_path / "custom"
    user = tmp_path / "user"
    for directory in (official, custom, user):
        directory.mkdir()
    (official / "_common.yaml").write_text("body: {font: 仿宋_GB2312}\n", encoding="utf-8")
    (official / "notice.yaml").write_text(
        "document_type: notice\nmarker: official\ncheck_rules: []\nfix_rules: []\n",
        encoding="utf-8")
    monkeypatch.setattr(manager, "OFFICIAL_RULES_DIR", official)
    monkeypatch.setattr(manager, "CUSTOM_RULES_DIR", custom)
    monkeypatch.setattr(manager, "USER_RULES_DIR", user)
    manager.clear_rules_cache()
    yield official, custom, user
    manager.clear_rules_cache()


def test_rule_paths_and_unknown_types_fail_closed(rule_dirs):
    with pytest.raises(ValueError, match="非法规则名称"):
        manager.load_rules_merged("../notice")
    with pytest.raises(ValueError, match="未知公文"):
        manager.load_rules_merged("not_a_rule")
    with pytest.raises(ValueError, match="非法规则名称"):
        manager.get_rule_content("../_common", "official")
    with pytest.raises(ValueError, match="未知规则来源"):
        manager.get_rule_content("notice", "invalid")


def test_extends_only_accepts_declared_bases(rule_dirs):
    official, _, _ = rule_dirs
    path = official / "notice.yaml"
    path.write_text("extends: ../outside\ncheck_rules: []\n", encoding="utf-8")
    with pytest.raises(ValueError, match="非法 extends"):
        manager.load_rules_merged("notice")
    path.write_text("extends: arbitrary_base\ncheck_rules: []\n", encoding="utf-8")
    with pytest.raises(ValueError, match="非法 extends"):
        manager.load_rules_merged("notice")


def test_cache_invalidates_on_delete(rule_dirs):
    _, custom, _ = rule_dirs
    assert manager.load_rules_merged("notice")["marker"] == "official"
    assert manager.save_rule("notice", {"document_type": "notice", "marker": "custom"}, "custom")
    assert manager.load_rules_merged("notice")["marker"] == "custom"
    assert manager.delete_rule("notice", "custom")
    assert manager.load_rules_merged("notice")["marker"] == "official"
    assert not (custom / "notice.yaml").exists()


def test_cache_detects_same_size_mtime_rollback(rule_dirs):
    _, custom, _ = rule_dirs
    manager.save_rule("notice", {"document_type": "notice", "marker": "value_a"}, "custom")
    assert manager.load_rules_merged("notice")["marker"] == "value_a"
    path = custom / "notice.yaml"
    old = path.stat()
    # 同长度替换并主动把 mtime 回拨，完整指纹仍必须变化。
    path.write_text("document_type: notice\nmarker: value_b\n", encoding="utf-8")
    os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns - 1_000_000))
    assert manager.load_rules_merged("notice")["marker"] == "value_b"


def test_import_invalid_action_does_not_replace_existing(rule_dirs):
    _, _, user = rule_dirs
    assert manager.save_rule("notice", {"document_type": "notice", "marker": "safe"})
    before = (user / "notice.yaml").read_bytes()
    result = manager.import_rule(
        "notice",
        "check_rules: []\nfix_rules:\n  - {id: BAD, action: no_such_action, target: all}\n",
    )
    assert result["success"] is False
    assert "Unknown executable fix action" in result["error"]
    assert (user / "notice.yaml").read_bytes() == before


def test_unknown_and_semantic_rules_are_not_silent_zero():
    model = DocumentModel(paragraphs=[_para()])
    unknown = check_document(model, {"check_rules": [{
        "id": "X", "field": "unknown.field", "severity": "P1", "message": "x",
    }]})
    assert unknown[0].check_type == "unsupported"
    assert "无法判定" in unknown[0].reason
    semantic = check_document(model, {"check_rules": [{
        "id": "L", "field": "language.formal", "severity": "P2", "message": "x",
    }]})
    assert semantic[0].check_type == "unsupported"
    assert "不构成国标合规认证" in semantic[0].reason


def test_single_topic_requires_multiple_explicit_requests():
    ordinary = DocumentModel(paragraphs=[_para("现将一、二级事项一并说明。")])
    rules = {"check_rules": [{
        "id": "R2", "field": "content.single_topic", "severity": "P1",
        "expected": "一文一事", "message": "一文一事",
    }]}
    assert not any(i.rule_id == "R2" for i in check_document(ordinary, rules))
    multi = DocumentModel(paragraphs=[
        _para("一、申请增加编制"), _para("二、申请调整预算", role="body"),
    ])
    multi.paragraphs[1].index = 1
    issue = next(i for i in check_document(multi, rules) if i.rule_id == "R2")
    assert "启发式" in issue.reason


def test_single_recipient_separator_is_detected():
    model = DocumentModel(paragraphs=[_para("甲单位、乙单位：", role="recipient")])
    issues = check_document(model, {"check_rules": [{
        "id": "R3", "field": "header.recipient", "severity": "P1",
        "expected": "一个主送机关", "message": "一个主送机关",
    }]})
    assert any(i.rule_id == "R3" for i in issues)


def test_declared_title_signature_salutation_and_paper_checks_execute():
    model = DocumentModel(paragraphs=[
        _para("关于测试的通知", role="title", bold=True),
        _para("正文", role="body"),
    ])
    rules = {"check_rules": [
        {"id": "T1", "field": "title.bold", "severity": "P1", "expected": False, "message": "x"},
        {"id": "T2", "field": "title.pattern", "severity": "P1",
         "expected": '包含"报告"字样', "message": "x"},
        {"id": "T3", "field": "title.max_length", "severity": "P1", "expected": 3, "message": "x"},
        {"id": "S1", "field": "signature.signer", "severity": "P1",
         "expected": "签署", "message": "x"},
        {"id": "L1", "field": "salutation.check", "severity": "P1",
         "expected": "称谓", "message": "x"},
        {"id": "P1", "field": "page_setup.paper_size", "severity": "P1",
         "expected": "A4", "message": "x"},
    ]}
    model.page_setup.paper_width_mm = 216
    model.page_setup.paper_height_mm = 279
    ids = {i.rule_id for i in check_document(model, rules)}
    assert {"T1", "T2", "T3", "S1", "L1", "P1"} <= ids


def test_dynamic_font_and_size_checks_execute():
    model = DocumentModel(paragraphs=[_para("甲乙丙", role="title", font="宋体", size=20)])
    rules = {"font_size_table": {1: 156, 2: 156, 3: 120}, "check_rules": [
        {"id": "F", "field": "font.name", "severity": "P1", "expected": "华文新魏", "message": "x"},
        {"id": "D", "field": "title.size", "severity": "P1", "expected": "dynamic", "message": "x"},
    ]}
    assert {i.rule_id for i in check_document(model, rules)} >= {"F", "D"}


def test_content_decisions_security_budget_have_keyword_fallbacks():
    model = DocumentModel(paragraphs=[_para("仅包含背景。")])
    rules = {"check_rules": [
        {"id": f"C{i}", "field": f"content.{field}", "severity": "P1",
         "expected": field, "message": field}
        for i, field in enumerate(("decisions", "security", "budget"))
    ]}
    issues = check_document(model, rules)
    assert {i.rule_id for i in issues} == {"C0", "C1", "C2"}
    assert all("启发式" in i.reason for i in issues)


def test_fix_stats_count_changes_skips_and_errors_with_rollback(monkeypatch):
    original = DocumentModel(paragraphs=[_para(font="宋体")])

    def change(model, target, value, rules):
        model.paragraphs[0].runs[0].format.font_name = value

    def fail_after_change(model, target, value, rules):
        model.paragraphs[0].runs[0].format.font_name = "污染"
        raise RuntimeError("expected failure")

    monkeypatch.setitem(_ACTION_MAP, "test_change", change)
    monkeypatch.setitem(_ACTION_MAP, "test_fail", fail_after_change)
    rules = {"fix_rules": [
        {"id": "OK", "action": "test_change", "target": "body", "value": "黑体"},
        {"id": "NOOP", "action": "test_change", "target": "body", "value": "黑体"},
        {"id": "BAD", "action": "test_fail", "target": "body", "value": 1},
        {"id": "UNKNOWN", "action": "not_registered", "target": "body", "value": 1},
    ]}
    fixed = apply_fixes(original, rules)
    stats = get_last_fix_stats()
    assert fixed.paragraphs[0].runs[0].format.font_name == "黑体"
    assert original.paragraphs[0].runs[0].format.font_name == "宋体"
    assert stats["applied"] == 1
    assert stats["skipped"] == 2  # 无变化 + 未知 action
    assert stats["errors"] == 1
    assert stats["error_ids"] == ["BAD"]


def test_unknown_selected_rule_id_raises():
    with pytest.raises(ValueError, match="未知修复规则 ID"):
        apply_fixes(DocumentModel(), {"fix_rules": []}, ["NOT-THERE"])


def test_dynamic_size_fix_uses_length_table():
    model = DocumentModel(paragraphs=[_para("甲乙丙", role="title", size=20)])
    fixed = apply_fixes(model, {
        "font_size_table": {1: 156, 2: 156, 3: 120},
        "fix_rules": [{"id": "D", "action": "set_size_dynamic",
                       "target": "doc_title", "value": "dynamic"}],
    })
    assert fixed.paragraphs[0].runs[0].format.font_size_pt == 120
    assert get_last_fix_stats()["applied"] == 1


def test_official_actions_are_registered_and_house_style_is_explicit():
    official = ROOT / "rules" / "official"
    actions = set()
    for path in official.glob("*.yaml"):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        actions.update(rule.get("action") for rule in data.get("fix_rules", []))
    assert actions <= set(_ACTION_MAP)
    common = yaml.safe_load((official / "_common.yaml").read_text(encoding="utf-8"))
    assert common["standards_profile"] == "unit_house_style"
    # v2.36.2：页边距改为 GB/T 9704-2012 国标值（正式发文定稿实测：上3.7/下3.5/左2.8/右2.6），
    # 守卫国标值防止后续改动漂移。
    assert common["page_setup"]["margins"] == {
        "top": "3.7cm", "bottom": "3.5cm", "left": "2.8cm", "right": "2.6cm",
    }

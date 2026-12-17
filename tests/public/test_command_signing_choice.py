"""命令（令）签发选择：草稿不造号、正式须提供真实号与签署。"""

import pytest

from gongwen.cli.signing_choice import command_signing_status


def test_command_draft_has_two_explicit_choices_without_number():
    result = command_signing_status("command")
    assert result["status"] == "draft"
    assert result["doc_number"] is None
    assert len(result["choices"]) == 2


def test_signed_command_requires_both_real_inputs():
    with pytest.raises(ValueError, match="真实令号"):
        command_signing_status("command", "signed", "", "测试机关")
    with pytest.raises(ValueError, match="签署"):
        command_signing_status("command", "signed", "测试令〔2026〕1号", "")
    result = command_signing_status("command", "signed", "测试令〔2026〕1号", "测试机关")
    assert result["doc_number"] == "测试令〔2026〕1号"
    with pytest.raises(ValueError, match="请选择 signed"):
        command_signing_status("command", "draft", "测试令〔2026〕1号")


def test_other_document_types_reject_command_signing_options():
    assert command_signing_status("notice") is None
    with pytest.raises(ValueError, match="仅适用于命令"):
        command_signing_status("notice", "signed", "测试令〔2026〕1号")

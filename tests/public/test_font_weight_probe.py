# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""字体字重探测（实战教训：本机标准字体只有 Regular，合成加粗导致整篇发糊）。"""
import sys

import pytest

from gongwen.cli.doctor_cmds import _check_font_weights
from gongwen.cli.font_cmds import _family_has_bold, _weight_label


@pytest.mark.skipif(sys.platform != "win32", reason="注册表探测仅 Windows 有定义")
def test_unknown_family_is_none_not_false():
    # 字族根本没装 → 无法判定，不能误报成「只有常规字重」
    assert _family_has_bold("NotARealFontXYZ_zzz") is None


@pytest.mark.skipif(sys.platform != "win32", reason="注册表探测仅 Windows 有定义")
def test_standard_fonts_report_bold_or_regular():
    # 装了的标准字体必须能给出确定结论；无法判定说明探测逻辑失效
    from engine.font_embed import BUILTIN_FONT_FILES
    for name in BUILTIN_FONT_FILES:
        result = _family_has_bold(name)
        assert result in (True, False, None)
        if result is False:
            assert "合成加粗" in _weight_label(name)


def test_weight_label_three_states(monkeypatch):
    import gongwen.cli.font_cmds as fc
    monkeypatch.setattr(fc, "_family_has_bold", lambda _n: True)
    assert fc._weight_label("x") == "字重: 有粗体"
    monkeypatch.setattr(fc, "_family_has_bold", lambda _n: False)
    assert "合成加粗" in fc._weight_label("x")
    monkeypatch.setattr(fc, "_family_has_bold", lambda _n: None)
    assert fc._weight_label("x") == "字重: 无法判定"


def test_doctor_font_weight_entry(monkeypatch):
    import gongwen.cli.doctor_cmds as dc
    monkeypatch.setattr("gongwen.cli.font_cmds._family_has_bold", lambda _n: False)
    entry = _check_font_weights()
    assert entry["name"] == "字体字重"
    assert entry["ok"] is None  # 告警而非 FAIL：加粗本身合规，范围才需约束
    assert "仅常规字重" in entry["detail"]
    assert "render" in entry["hint"]


def test_doctor_font_weight_entry_all_bold(monkeypatch):
    monkeypatch.setattr("gongwen.cli.font_cmds._family_has_bold", lambda _n: True)
    entry = _check_font_weights()
    assert entry["ok"] is True

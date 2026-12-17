"""匿名实样与可选长落款的第一批回归测试。"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from docx import Document

from engine.core.document.parser import parse_docx
from gongwen.cli.layout_cmds import cmd_layout
from gongwen.cli.layout_presets import header_preset
from gongwen.cli.signature_layout import split_long_signature


def _args(src: Path, dst: Path, *, name: str = "") -> argparse.Namespace:
    return argparse.Namespace(
        input=str(src), output=str(dst), no_settings=True,
        org_name=name, doc_number="测试〔2026〕XX号" if name else "", signer="",
        cc="", printer="", print_date="", no_header=False, no_footer=True,
        page_number=False, header_preset="official-sample", json=True,
    )


def test_sample_requires_org_and_keeps_plain_document_plain(tmp_path, capsys):
    source = tmp_path / "plain.docx"
    Document().save(source)
    output = tmp_path / "result.docx"
    assert cmd_layout(_args(source, output)) == 0
    assert output.is_file()
    assert "未配置发文机关标志" in capsys.readouterr().out
    model = parse_docx(str(output))
    assert not any(p.role in ("letterhead", "letterhead_border") for p in model.paragraphs)


def test_sample_is_anonymous_and_preserves_title_role(tmp_path, capsys):
    source = tmp_path / "plain.docx"
    doc = Document()
    title = doc.add_paragraph("关于测试事项的函")
    title.alignment = 1
    title.runs[0].font.size = __import__("docx").shared.Pt(22)
    doc.save(source)
    output = tmp_path / "result.docx"
    assert cmd_layout(_args(source, output, name="测试机关办公室")) == 0
    assert "版头" in capsys.readouterr().out
    model = parse_docx(str(output))
    roles = [(p.role, p.text) for p in model.paragraphs]
    assert ("letterhead", "测试机关办公室") in roles
    assert any(role == "letterhead_border" for role, _ in roles)
    assert ("title", "关于测试事项的函") in roles
    assert "org_name" not in header_preset("official-sample")
    # 同一文档重复套用仍只有一份版头和一条反线
    shutil.copy2(output, source)
    assert cmd_layout(_args(source, output, name="测试机关办公室")) == 0
    capsys.readouterr()
    again = parse_docx(str(output))
    assert sum(p.role == "letterhead" for p in again.paragraphs) == 1
    assert sum(p.role == "letterhead_border" for p in again.paragraphs) == 1


def test_signature_split_is_opt_in_and_lossless():
    long_name = "某地区综合性民族传统体育运动会筹委会办公室"
    parts = split_long_signature(long_name)
    assert parts == ["某地区综合性民族传统体育运动会", "筹委会办公室"]
    assert "".join(parts) == long_name
    assert split_long_signature("测试机关办公室") == ["测试机关办公室"]
    assert split_long_signature("测试机关\n办公室") == ["测试机关", "办公室"]
    assert split_long_signature("某项复杂活动临时工作协调委员会秘书处") == [
        "某项复杂活动临时工作协调委员会秘书处"]

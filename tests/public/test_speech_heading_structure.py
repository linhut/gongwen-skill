"""朗读件多行标题与可选题头的匿名回归。"""

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt
import pytest

from engine.core.document.parser import parse_docx
from gongwen.cli.speech_heading import speech_heading_lines


def test_second_centered_large_title_is_not_signature(tmp_path):
    doc = Document()
    for line in ("信息技术工作专题部署会议", "会议主持词"):
        p = doc.add_paragraph(line)
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.runs[0].font.size = Pt(24)
    p = doc.add_paragraph("主持人：[职务与姓名待填]")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.runs[0].font.size = Pt(18)
    p = doc.add_paragraph("（2026年12月17日）")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.runs[0].font.size = Pt(18)
    doc.add_paragraph("同志们：")
    path = tmp_path / "speaker.docx"
    doc.save(path)
    roles = [(p.role, p.text) for p in parse_docx(str(path)).paragraphs if p.text.strip()]
    assert roles[:2] == [("title", "信息技术工作专题部署会议"), ("title", "会议主持词")]
    assert roles[2:4] == [("speaker_info", "主持人：[职务与姓名待填]"),
                          ("speech_date", "（2026年12月17日）")]
    assert roles[4] == ("recipient", "同志们：")


def test_speaker_metadata_never_guesses_names_or_dates():
    assert speech_heading_lines() == []
    assert speech_heading_lines("", "（2026年12月17日）") == ["（2026年12月17日）"]
    with pytest.raises(ValueError):
        speech_heading_lines("甲\n乙", "")


def test_ordinary_notice_does_not_relabel_centered_contact_as_speaker(tmp_path):
    doc = Document()
    p = doc.add_paragraph("关于有关事项的通知")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.runs[0].font.size = Pt(22)
    p = doc.add_paragraph("联络人：[姓名待填]")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.runs[0].font.size = Pt(16)
    doc.add_paragraph("各有关单位：")
    path = tmp_path / "notice.docx"
    doc.save(path)
    roles = [(p.role, p.text) for p in parse_docx(str(path)).paragraphs if p.text.strip()]
    assert not any(role in ("speaker_info", "speech_date") for role, _ in roles)

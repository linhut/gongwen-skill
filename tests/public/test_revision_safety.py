# -*- coding: utf-8 -*-
"""生成与修订注入的数据完整性和失败安全性公共回归。"""
from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

import pytest
from docx import Document
from docx.oxml import OxmlElement
from lxml import etree

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engine.core.document.generator import generate_docx  # noqa: E402
from engine.core.document.models import DocumentModel  # noqa: E402
from engine.core.document.tracked_changes import inject_tracked_changes  # noqa: E402

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}


def _save_docx(path: Path, text: str = "原文") -> Path:
    doc = Document()
    doc.add_paragraph(text)
    doc.save(path)
    return path


def _change(text: str = "原文", index: int = 0) -> dict:
    return {"para_index": index, "original_text": text, "optimized_text": "新文"}


def test_generate_missing_source_fails_before_creating_output(tmp_path):
    source = _save_docx(tmp_path / "source.docx")
    model = DocumentModel(source_path=str(source))
    source.unlink()  # 审计 P0-04：解析后源文件在二次加载前消失
    output = tmp_path / "not-created" / "output.docx"

    with pytest.raises(RuntimeError, match="源文档重新加载失败"):
        generate_docx(model, output)

    assert not output.exists()
    assert not output.parent.exists()


def test_generate_corrupt_source_preserves_existing_output(tmp_path):
    source = tmp_path / "corrupt.docx"
    source.write_bytes(b"not a docx package")
    output = tmp_path / "output.docx"
    output.write_bytes(b"existing output")

    with pytest.raises(RuntimeError, match="源文档重新加载失败"):
        generate_docx(DocumentModel(source_path=str(source)), output)

    assert output.read_bytes() == b"existing output"


@pytest.mark.parametrize("revision_tag", ["ins", "del", "moveFrom", "moveTo"])
def test_generate_rejects_existing_revisions_without_output(tmp_path, revision_tag):
    source = tmp_path / "revised.docx"
    doc = Document()
    paragraph = doc.add_paragraph("保留我")
    revision = OxmlElement(f"w:{revision_tag}")
    run = OxmlElement("w:r")
    text = OxmlElement("w:delText" if revision_tag in ("del", "moveFrom") else "w:t")
    text.text = "修订我"
    run.append(text)
    revision.append(run)
    paragraph._p.append(revision)
    doc.save(source)
    output = tmp_path / "output.docx"
    output.write_bytes(b"existing output")

    with pytest.raises(ValueError, match=rf"既有修订.*w:{revision_tag}"):
        generate_docx(DocumentModel(source_path=str(source)), output)

    assert output.read_bytes() == b"existing output"


def test_generate_rejects_header_revision(tmp_path):
    source = tmp_path / "header-revision.docx"
    doc = Document()
    revision = OxmlElement("w:ins")
    revision.append(OxmlElement("w:r"))
    doc.sections[0].header.paragraphs[0]._p.append(revision)
    doc.save(source)

    with pytest.raises(ValueError, match=r"header1\.xml.*w:ins"):
        generate_docx(DocumentModel(source_path=str(source)), tmp_path / "output.docx")

    assert not (tmp_path / "output.docx").exists()


def test_generate_rejects_property_revision(tmp_path):
    source = tmp_path / "property-revision.docx"
    doc = Document()
    paragraph = doc.add_paragraph("原文")
    paragraph._p.get_or_add_pPr().append(OxmlElement("w:pPrChange"))
    doc.save(source)

    with pytest.raises(ValueError, match="w:pPrChange"):
        generate_docx(DocumentModel(source_path=str(source)), tmp_path / "output.docx")

    assert not (tmp_path / "output.docx").exists()


@pytest.mark.parametrize("bad_change", [
    {"para_index": 99, "original_text": "第二段", "optimized_text": "新文"},
    {"para_index": 1, "original_text": "过期文本", "optimized_text": "新文"},
])
def test_tracked_batch_precheck_is_all_or_nothing(tmp_path, bad_change):
    source = tmp_path / "source.docx"
    doc = Document()
    doc.add_paragraph("第一段")
    doc.add_paragraph("第二段")
    doc.save(source)
    output = tmp_path / "output.docx"
    output.write_bytes(b"existing output")
    changes = [
        {"para_index": 0, "original_text": "第一段", "optimized_text": "修改一"},
        bad_change,
    ]

    with pytest.raises(ValueError, match="paragraph_index|不精确匹配"):
        inject_tracked_changes(source, output, changes)

    assert output.read_bytes() == b"existing output"


def test_tracked_simple_paragraph_keeps_ppr_first_and_bookmarks(tmp_path):
    source = tmp_path / "simple.docx"
    doc = Document()
    paragraph = doc.add_paragraph()
    paragraph.style = "Normal"
    paragraph.add_run("原文")
    start = OxmlElement("w:bookmarkStart")
    start.set(f"{{{W}}}id", "7")
    start.set(f"{{{W}}}name", "test_bookmark")
    end = OxmlElement("w:bookmarkEnd")
    end.set(f"{{{W}}}id", "7")
    paragraph._p.insert(1, start)
    paragraph._p.append(end)
    doc.save(source)
    output = tmp_path / "output.docx"

    assert inject_tracked_changes(source, output, [_change()]) == output

    with zipfile.ZipFile(output) as archive:
        root = etree.fromstring(archive.read("word/document.xml"))
    paragraph = root.find(".//w:body/w:p", NS)
    assert etree.QName(paragraph[0]).localname == "pPr"
    assert len(paragraph.findall("w:bookmarkStart", NS)) == 1
    assert len(paragraph.findall("w:bookmarkEnd", NS)) == 1
    accepted, rejected = [], []
    for child in paragraph:
        if child.tag == f"{{{W}}}r":
            text = "".join(child.xpath("w:t/text()", namespaces=NS))
            accepted.append(text)
            rejected.append(text)
        elif child.tag == f"{{{W}}}ins":
            accepted.extend(child.xpath("w:r/w:t/text()", namespaces=NS))
        elif child.tag == f"{{{W}}}del":
            rejected.extend(child.xpath("w:r/w:delText/text()", namespaces=NS))
    assert "".join(accepted) == "新文"
    assert "".join(rejected) == "原文"


@pytest.mark.parametrize("location,tag", [
    *(("paragraph", tag) for tag in
      ("hyperlink", "ins", "del", "moveFrom", "moveTo", "fldSimple", "smartTag", "sdt")),
    *(("run", tag) for tag in ("drawing", "pict", "fldChar", "instrText")),
])
def test_tracked_rejects_complex_structures_without_output(tmp_path, location, tag):
    source = tmp_path / "complex.docx"
    doc = Document()
    paragraph = doc.add_paragraph("原文")
    complex_element = OxmlElement(f"w:{tag}")
    if location == "paragraph":
        paragraph._p.append(complex_element)
    else:
        paragraph.runs[0]._r.append(complex_element)
    doc.save(source)
    output = tmp_path / "output.docx"

    with pytest.raises(ValueError, match="复杂结构"):
        inject_tracked_changes(source, output, [_change()])

    assert not output.exists()


def test_tracked_atomic_write_failure_preserves_existing_output(tmp_path, monkeypatch):
    source = _save_docx(tmp_path / "source.docx")
    output = tmp_path / "output.docx"
    output.write_bytes(b"existing output")

    def fail_write(*_args, **_kwargs):
        raise OSError("simulated ZIP write failure")

    monkeypatch.setattr(zipfile.ZipFile, "writestr", fail_write)
    with pytest.raises(OSError, match="simulated ZIP write failure"):
        inject_tracked_changes(source, output, [_change()])

    assert output.read_bytes() == b"existing output"
    assert not list(tmp_path.glob(".gongwen_*.tmp"))


def test_tracked_bytesio_is_explicitly_rejected_without_mutation(tmp_path):
    source = _save_docx(tmp_path / "source.docx")
    source_bytes = source.read_bytes()
    input_stream = io.BytesIO(source_bytes)
    output_stream = io.BytesIO(b"existing output")

    with pytest.raises(TypeError, match="暂不支持 BytesIO"):
        inject_tracked_changes(input_stream, None, [_change()])
    with pytest.raises(TypeError, match="暂不支持 BytesIO"):
        inject_tracked_changes(source, output_stream, [_change()])

    assert input_stream.getvalue() == source_bytes
    assert output_stream.getvalue() == b"existing output"

# -*- coding: utf-8 -*-
"""OOXML 版式保真公共回归测试（无外部文档、网络或 Office 依赖）。"""
from __future__ import annotations

import copy
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"


def _zip_replace(path: Path, replacements: dict[str, bytes], additions: dict[str, bytes] | None = None):
    with zipfile.ZipFile(path) as zin:
        entries = {i.filename: zin.read(i.filename) for i in zin.infolist()}
    entries.update(replacements)
    entries.update(additions or {})
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(name, data)


def _page_instruction(p) -> str:
    return " ".join((e.text or "") for e in p.iter(qn("w:instrText")))


def test_page_number_preserves_other_footer_and_is_idempotent(tmp_path):
    from engine.inject import inject_page_number

    path = tmp_path / "page.docx"
    doc = Document()
    doc.add_paragraph("正文")
    footer = doc.sections[0].footer
    footer.paragraphs[0].text = "内部资料"
    other = footer.add_paragraph("其他说明")
    doc.save(path)

    for _ in range(2):
        inject_page_number(str(path), {"alignment": "center", "font": "宋体"})

    result = Document(str(path))
    texts = [p.text for p in result.sections[0].footer.paragraphs]
    assert "内部资料" in texts and "其他说明" in texts
    page_paras = [p._element for p in result.sections[0].footer.paragraphs
                  if "PAGE" in _page_instruction(p._element)]
    assert len(page_paras) == 1
    for fonts in page_paras[0].iter(qn("w:rFonts")):
        assert fonts.get(qn("w:ascii")) == "宋体"
        assert fonts.get(qn("w:hAnsi")) == "宋体"
        assert fonts.get(qn("w:eastAsia")) == "宋体"
    assert result.element.body[-1].tag == qn("w:sectPr")


def test_page_number_rejects_mixed_fields_without_saving(tmp_path):
    from engine.inject import inject_page_number

    path = tmp_path / "mixed.docx"
    doc = Document()
    p = doc.sections[0].footer.paragraphs[0]
    for kind, instruction in (("begin", None), (None, " PAGE "), ("separate", None),
                              (None, None), ("end", None), ("begin", None),
                              (None, " DATE "), ("separate", None), ("end", None)):
        run = OxmlElement("w:r")
        if kind:
            fld = OxmlElement("w:fldChar")
            fld.set(qn("w:fldCharType"), kind)
            run.append(fld)
        elif instruction:
            instr = OxmlElement("w:instrText")
            instr.text = instruction
            run.append(instr)
        else:
            text = OxmlElement("w:t")
            text.text = "1"
            run.append(text)
        p._element.append(run)
    doc.save(path)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="其他域混排"):
        inject_page_number(str(path), {})
    assert path.read_bytes() == before


def test_even_footer_uses_real_relationship_and_never_prefix_deletes(tmp_path):
    from engine.inject import _inject_even_page_footer_direct

    path = tmp_path / "even.docx"
    doc = Document()
    doc.add_paragraph("正文")
    doc.save(path)
    with zipfile.ZipFile(path) as z:
        document = etree.fromstring(z.read("word/document.xml"))
        rels = etree.fromstring(z.read("word/_rels/document.xml.rels"))
        footer2 = z.read("word/footer2.xml") if "word/footer2.xml" in z.namelist() else None

    unrelated = etree.SubElement(rels, f"{{{PR}}}Relationship")
    unrelated.set("Id", "rIdFtrEvenUnrelated")
    unrelated.set("Type", R + "/footer")
    unrelated.set("Target", "footerUnrelated.xml")
    actual = etree.SubElement(rels, f"{{{PR}}}Relationship")
    actual.set("Id", "rId77")
    actual.set("Type", R + "/footer")
    actual.set("Target", "customFooter.xml")
    sect = document.find(f".//{{{W}}}sectPr")
    ref = etree.SubElement(sect, f"{{{W}}}footerReference")
    ref.set(f"{{{W}}}type", "even")
    ref.set(f"{{{R}}}id", "rId77")
    custom = (f'<w:ftr xmlns:w="{W}"><w:p><w:r><w:t>保留说明</w:t></w:r></w:p>'
              '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
              '<w:r><w:instrText> PAGE </w:instrText></w:r>'
              '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p></w:ftr>').encode()
    additions = {"word/footerUnrelated.xml": custom, "word/customFooter.xml": custom}
    _zip_replace(path, {
        "word/document.xml": etree.tostring(document, xml_declaration=True, encoding="UTF-8"),
        "word/_rels/document.xml.rels": etree.tostring(rels, xml_declaration=True, encoding="UTF-8"),
    }, additions)

    for _ in range(2):
        _inject_even_page_footer_direct(str(path), "- {PAGE} -", "宋体", 14)
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        assert len(names) == len(set(names))
        assert "word/footerUnrelated.xml" in names
        assert "word/customFooter.xml" in names
        document = etree.fromstring(z.read("word/document.xml"))
        rels = etree.fromstring(z.read("word/_rels/document.xml.rels"))
        even_xml = etree.fromstring(z.read("word/customFooter.xml"))
    assert "保留说明" in "".join(even_xml.itertext())
    refs = document.findall(f".//{{{W}}}footerReference[@{{{W}}}type='even']")
    assert len(refs) == 1 and refs[0].get(f"{{{R}}}id") == "rId77"
    by_id = {r.get("Id"): r for r in rels}
    assert by_id["rIdFtrEvenUnrelated"].get("Target") == "footerUnrelated.xml"
    assert by_id["rId77"].get("Target") == "customFooter.xml"
    assert footer2 is None


def test_header_footer_injection_idempotent_and_sectpr_last(tmp_path):
    from engine.inject import inject_footer, inject_header

    path = tmp_path / "layout.docx"
    Document().save(path)
    for _ in range(2):
        inject_header(str(path), {"org_name": "示例单位", "doc_number": "示例〔2026〕1号"})
        inject_footer(str(path), {"cc": "示例处室", "printer": "示例单位", "print_date": "2026年1月1日"})
    doc = Document(str(path))
    styles = [e.get(qn("w:val")) for e in doc.element.body.iter(qn("w:pStyle"))]
    assert sum(bool(s and s.startswith("GongWenHeader")) for s in styles) == 5
    assert sum(bool(s and s.startswith("GongWenFooter")) for s in styles) == 5
    assert doc.element.body[-1].tag == qn("w:sectPr")


def _model_with_table():
    from engine.core.document.models import DocumentModel, Paragraph, ParagraphFormat, Run, RunFormat, Table

    paras = [Paragraph(index=i, text=t, style_name="Source", page_break=(i == 0),
                       src_index=i, format=ParagraphFormat(left_indent_pt=7),
                       runs=[Run(text=t, format=RunFormat(italic=True, underline=True))])
             for i, t in enumerate(("一是甲。二是乙。", "", "结尾"))]
    return DocumentModel(paragraphs=paras,
                         tables=[Table(index=0, rows=1, cols=1, insert_after_index=0)])


def test_delete_and_split_keep_table_anchors_and_paragraph_metadata():
    from engine.core.document.modifier import remove_extra_blank_lines, split_numbered_paragraphs

    model = _model_with_table()
    split_numbered_paragraphs(model)
    assert model.tables[0].insert_after_index == 1
    assert model.paragraphs[1].style_name == "Source"
    assert model.paragraphs[1].format.left_indent_pt == 7
    assert model.paragraphs[1].src_index == 0
    assert model.paragraphs[1].page_break is False
    remove_extra_blank_lines(model)
    assert model.tables[0].insert_after_index == 1
    # 删除锚点所在段时，应移到最近保留段。
    model = _model_with_table()
    model.tables[0].insert_after_index = 1
    model.paragraphs[1].role = "annotation"
    from engine.core.document.modifier import clean_path_b_markers
    clean_path_b_markers(model)
    assert model.tables[0].insert_after_index == 0
    model = _model_with_table()
    model.paragraphs.insert(2, copy.deepcopy(model.paragraphs[1]))
    for i, p in enumerate(model.paragraphs):
        p.index = i
    model.tables[0].insert_after_index = 2
    remove_extra_blank_lines(model, mode="keep_single")
    assert model.tables[0].insert_after_index == 1


def test_run_split_copies_complete_format():
    from engine.core.document.models import DocumentModel, Paragraph, Run, RunFormat
    from engine.core.document.modifier import fix_bold_range

    run = Run(text="首句。后续", format=RunFormat(font_name="宋体", font_size_pt=12,
              bold=True, italic=True, underline=True, strikethrough=True, color="123456"))
    model = DocumentModel(paragraphs=[Paragraph(index=0, text=run.text, runs=[run])])
    fix_bold_range(model)
    right = model.paragraphs[0].runs[1]
    assert right.text == "后续" and right.format.bold is False
    assert right.format.italic is True and right.format.underline is True
    assert right.format.strikethrough is True and right.format.color == "123456"


def test_cell_shading_none_is_noop_but_explicit_none_clears():
    from docx.table import _Cell
    from engine.core.document._generator_helpers import _write_cell_shd

    tc = OxmlElement("w:tc")
    tc_pr = OxmlElement("w:tcPr")
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), "DDDDDD")
    tc_pr.append(shd)
    tc.append(tc_pr)
    cell = _Cell(tc, None)
    _write_cell_shd(cell, None)
    assert tc_pr.find(qn("w:shd")).get(qn("w:fill")) == "DDDDDD"
    _write_cell_shd(cell, "none")
    assert tc_pr.find(qn("w:shd")) is None


def test_parser_style_cache_is_document_local_and_thread_safe(tmp_path):
    from engine.core.document.parser import parse_docx

    paths = []
    for i, font in enumerate(("宋体", "黑体")):
        path = tmp_path / f"style{i}.docx"
        doc = Document()
        rpr = doc.styles["Normal"].element.get_or_add_rPr()
        fonts = rpr.get_or_add_rFonts()
        fonts.set(qn("w:eastAsia"), font)
        doc.add_paragraph("内容")
        doc.save(path)
        paths.append(path)
    with ThreadPoolExecutor(max_workers=2) as pool:
        models = list(pool.map(lambda p: parse_docx(p), paths * 3))
    for i, model in enumerate(models):
        assert model.paragraphs[0].runs[0].format.font_name == ("宋体", "黑体")[i % 2]


def test_style_learning_roundtrips_auto_exact_and_explicit_false(tmp_path):
    import yaml
    from engine.style_profile import build_user_rule_yaml, learn_style_profile

    path = tmp_path / "styles.docx"
    doc = Document()
    doc.add_paragraph("标题")
    for _ in range(2):
        p = doc.add_paragraph("正文内容")
        p.paragraph_format.line_spacing = 1.5
        p.runs[0].bold = False
    doc.save(path)
    learned = yaml.safe_load(build_user_rule_yaml(learn_style_profile(path), "示例"))
    assert learned["body"]["line_spacing"] == "1.5倍"
    assert learned["body"]["bold"] is False

    exact_path = tmp_path / "exact.docx"
    doc = Document()
    doc.add_paragraph("标题")
    from docx.shared import Pt
    p = doc.add_paragraph("正文内容")
    p.paragraph_format.line_spacing = Pt(30)
    doc.save(exact_path)
    exact = yaml.safe_load(build_user_rule_yaml(learn_style_profile(exact_path), "示例"))
    assert exact["body"]["line_spacing"] == "30.0pt"
    assert exact["body"]["line_spacing_rule"] == "exact"


def test_ooxml_structure_uses_descendant_text(tmp_path):
    from engine.core.document.ooxml_parser import OOXMLParser

    path = tmp_path / "nested.docx"
    xml = (f'<?xml version="1.0"?><w:document xmlns:w="{W}"><w:body>'
           '<w:p><w:ins><w:r><w:t>嵌套文本</w:t></w:r></w:ins></w:p>'
           '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>表内文本</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
           '</w:body></w:document>').encode()
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)
    blocks = OOXMLParser().parse_document_structure(path)
    assert blocks[0].text == "嵌套文本"
    assert blocks[1].text == "表内文本"


def test_complex_table_run_fails_closed_before_any_write():
    from engine.core.document._generator_helpers import _update_table_content
    from engine.core.document.models import Paragraph, Run, Table, TableCell

    doc = Document()
    table = doc.add_table(rows=1, cols=1)
    p = table.cell(0, 0).paragraphs[0]
    hyperlink = OxmlElement("w:hyperlink")
    run = OxmlElement("w:r")
    text = OxmlElement("w:t")
    text.text = "不能丢"
    run.append(text)
    hyperlink.append(run)
    p._element.append(hyperlink)
    before = etree.tostring(table._tbl)
    model = Table(index=0, rows=1, cols=1, cells=[TableCell(
        row=0, col=0, text="新文本", paragraphs=[Paragraph(index=0, text="新文本", runs=[Run(text="新文本")])])])
    with pytest.raises(ValueError, match="复杂 run"):
        _update_table_content(table, model)
    assert etree.tostring(table._tbl) == before


def test_inline_revision_preserves_source_paragraph_metadata(monkeypatch):
    import engine.core.document.generator as generator
    import engine.core.document.parser as parser
    from engine.core.document.models import DocumentModel, Paragraph, ParagraphFormat, Run, RunFormat
    from engine.optimizer import create_diff_document

    source = Paragraph(index=0, text="原文", role="body", style_name="Source", src_index=0,
                       page_break=True, format=ParagraphFormat(left_indent_pt=9, right_indent_pt=3),
                       runs=[Run(text="原文", format=RunFormat(font_name="宋体"))])
    model = DocumentModel(paragraphs=[source])
    captured = {}
    monkeypatch.setattr(parser, "parse_docx", lambda _: copy.deepcopy(model))
    monkeypatch.setattr(generator, "generate_docx", lambda m, p: captured.setdefault("model", m))
    create_diff_document("in.docx", "out.docx", [{
        "paragraph_index": 0, "original_text": "原文", "optimized_text": "修订", "reason": ""
    }])
    actual = captured["model"].paragraphs[0]
    assert actual.style_name == "Source" and actual.src_index == 0
    assert actual.page_break is True
    assert actual.format.left_indent_pt == 9 and actual.format.right_indent_pt == 3

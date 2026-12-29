# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""占位符残留拦截 + 码点回显（2026-12-28 实战教训：掩码占位符被猜成同音错名）。

测试源码约定：
- 占位符一律用 ``tok()`` 拼接构造，**不写任何字面双花括号 token**——文本通道会把
  掩码 token 还原成真实姓名/口令，写进文件就成了明文泄密（本测试初版就踩到了）。
- 人名一律按码点构造，不写明文。
"""
from pathlib import Path

from docx import Document

from engine.placeholder_guard import (
    codepoints,
    find_placeholders,
    scan_docx,
    scan_paragraph_texts,
    summarize_hits,
)


def tok(name: str) -> str:
    """按片段拼出占位符，避免源码里出现字面 token 被通道还原。"""
    return "{" * 2 + name + "}" * 2


# 源表里的正确姓名与误写的同音形近名（按码点构造）
REAL_NAME = chr(0x6BDB) + chr(0x7433)
WRONG_NAME = chr(0x9A6C) + chr(0x7433)
MASK_TOKEN = tok("TERM_ffncf23p")
PASS_TOKEN = tok("PASSWORD_3374tibr")


def test_tok_builds_double_brace_token():
    assert MASK_TOKEN.startswith("{") and MASK_TOKEN.endswith("}")
    assert MASK_TOKEN.count("{") == 2 and MASK_TOKEN.count("}") == 2
    assert "TERM_ffncf23p" in MASK_TOKEN


def test_find_placeholders_matches_mask_tokens():
    text = f"责任人：{MASK_TOKEN}，口令 {PASS_TOKEN}，重复 {MASK_TOKEN}"
    assert find_placeholders(text) == [MASK_TOKEN, PASS_TOKEN, MASK_TOKEN]


def test_find_placeholders_ignores_non_mask_braces():
    # 正文里合法的花括号内容不应误报：小写、中文、单花括号、Jinja 风格表达式
    for safe in ["变量 " + tok("name"), "模板 " + tok(" 姓名 "), "{重点}",
                 tok(" a + b "), "{}{}"]:
        assert find_placeholders(safe) == [], repr(safe)


def test_find_placeholders_handles_empty():
    assert find_placeholders("") == []
    assert find_placeholders(None) == []  # type: ignore[arg-type]


def test_codepoints_reports_each_char_without_plaintext():
    assert codepoints(REAL_NAME) == "U+6BDB U+7433"
    assert codepoints(" " + chr(0x6BDB) + " " + chr(0x7433) + " ") == "U+6BDB U+7433"
    # 同音形近字码点不同——这正是用它核对的原因
    assert codepoints(WRONG_NAME) != codepoints(REAL_NAME)
    assert REAL_NAME not in codepoints(REAL_NAME)


def test_scan_paragraph_texts_reports_index_and_context():
    ph = tok("TERM_a1b2")
    hits = scan_paragraph_texts(["各位领导：", f"我是{ph}，来自省信息技术部。"])
    assert len(hits) == 1
    idx, found, ctx = hits[0]
    assert (idx, found) == (1, ph)
    assert ph in ctx


def test_summarize_hits_dedups_placeholders():
    s = summarize_hits([(0, tok("TERM_x"), "a"), (1, tok("TERM_x"), "b"), (1, tok("NAME_y"), "c")])
    assert s["count"] == 3
    assert s["placeholders"] == [tok("NAME_y"), tok("TERM_x")]


def test_scan_docx_covers_body_table_header(tmp_path: Path):
    doc = Document()
    doc.add_paragraph("第一段正常。")
    doc.add_paragraph("署名：" + tok("TERM_sig"))
    table = doc.add_table(rows=1, cols=1)
    table.cell(0, 0).text = "责任人 " + tok("TERM_owner")
    doc.sections[0].header.paragraphs[0].text = tok("PASSWORD_head")
    path = tmp_path / "residue.docx"
    doc.save(str(path))

    placeholders = {ph for _, ph, _ in scan_docx(path)}
    assert placeholders == {tok("TERM_sig"), tok("TERM_owner"), tok("PASSWORD_head")}


def test_scan_docx_missing_file_returns_empty():
    assert scan_docx(Path("_no_such_") / "x.docx") == []


def test_clean_document_has_no_residue(tmp_path: Path):
    doc = Document()
    doc.add_paragraph("各位领导、各位同志：")
    doc.add_paragraph("一是加快主场馆建设。")
    path = tmp_path / "clean.docx"
    doc.save(str(path))
    assert scan_docx(path) == []

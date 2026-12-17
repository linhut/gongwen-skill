# -*- coding: utf-8 -*-
"""首句加粗规范回归测试（2026-12-17 用户反馈驱动）。

锁定三类缺陷的修复（用表格/草稿生成函件时暴露）：
1. 结束语（特此通知/请遵照执行/妥否请批示…）整段加粗 → 新增 closing 段落类型，不加粗。
2. 首句加粗过多：导语段、单句成段、长句成段、含"16:58"冒号的段落被整段/错位加粗
   → 首句边界只用 。！？、≤30 字、段末不加粗（first_sentence_bold_prefix 统一）。
3. "（一）小标题。正文…"领句式：小标题应楷体加粗、正文仿宋；三处（一）（二）（三）
   字体/加粗必须一致（此前受 50/80 字上限影响，长短不一时楷体/仿宋混排）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from docx import Document
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

KAI = "楷体_GB2312"
FS = "仿宋_GB2312"


# ---------------------------------------------------------------------------
#  纯函数层：结束语类型 + 首句边界
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "特此通知。",
    "特此函达，请遵照执行。",
    "以上请示妥否，请批示。",
    "妥否，请批示。",
    "请遵照执行。",
    "特此报告。",
])
def test_closing_sentence_not_bolded(text):
    from engine.core.document.modifier import should_bold_first_sentence, detect_paragraph_type
    assert detect_paragraph_type(text) == "closing"
    assert should_bold_first_sentence(text) is False


@pytest.mark.parametrize("text,expected", [
    # 短点题句：加粗到第一个句号
    ("一是坚持政治引领。要抓实抓细。", "一是坚持政治引领。"),
    # 含时间冒号：不被冒号切句（16:58 不切）
    ("专项核查。截至12月16日16:58，仍未反馈。", "专项核查。"),
    # 单句成段（边界在段末）→ 不加粗（整段加粗）
    ("以下20项子项均已逾期6天，请对照整改。", ""),
    # 长句成段（首句 > 30 字且在段末）→ 不加粗
    ("这是一段非常长的没有任何句号直到段末才结束的句子一共超过三十个字符而且边界就在段末" , ""),
    # 序次语小标题：即使小标题略长（≤40）也加粗到句号
    ("（一）限期反馈进展。请各主责部门于2026年12月18日前反馈。", "（一）限期反馈进展。"),
])
def test_first_sentence_bold_prefix(text, expected):
    from engine.core.document.modifier import first_sentence_bold_prefix
    assert first_sentence_bold_prefix(text) == expected


# ---------------------------------------------------------------------------
#  端到端：md2docx 生成 → 校验加粗与字体分离
# ---------------------------------------------------------------------------

_LETTER_MD = """关于督办有关工作任务的函

各部门：

筹委会办公室依托任务管理平台进行了专项调度核查。截至2026年12月16日，任务整体推进中发现若干逾期问题。

一、总体情况

其中，项下子项仅完成5项，方案编制均逾期；子项"场馆平面规划"已两次催办（最近一次为12月16日16:58），截至本函发出仍未反馈。

二、督办要求

（一）限期反馈进展。请各主责部门于2026年12月18日（周五）17:00前，在任务管理平台更新进展并按期反馈落实情况。

（二）按期整改销号。请于2026年12月22日前完成整改并在平台提交完成申请。

（三）严肃督办纪律。对无正当理由不按期反馈的，筹委会办公室将予以通报。

特此函达，请遵照执行。

某某单位

2026年12月16日
"""


def _run_east_asia(run):
    rPr = run._element.find(qn("w:rPr"))
    rF = rPr.find(qn("w:rFonts")) if rPr is not None else None
    return rF.get(qn("w:eastAsia")) if rF is not None else None


def _find_para(doc, prefix):
    for p in doc.paragraphs:
        if p.text.strip().startswith(prefix):
            return p
    return None


def _gen(tmp_path):
    from gongwen.md2docx_render import render_model_to_docx  # noqa: F401
    import subprocess
    md = tmp_path / "in.md"
    md.write_text(_LETTER_MD, encoding="utf-8")
    out = tmp_path / "out.docx"
    py = sys.executable or "python"
    r = subprocess.run([py, "-m", "gongwen", "draft", str(md), "-o", str(out), "-t", "letter"],
                       capture_output=True, text=True, cwd=str(ROOT), timeout=180)
    assert r.returncode == 0, r.stderr[-400:]
    assert out.exists()
    return Document(str(out))


def test_closing_para_not_bold_end_to_end(tmp_path):
    doc = _gen(tmp_path)
    p = _find_para(doc, "特此函达")
    assert p is not None
    assert all(not r.font.bold for r in p.runs if r.text), "结束语不应加粗"


def test_intro_and_colon_para_not_whole_bold(tmp_path):
    doc = _gen(tmp_path)
    # 导语段（含句号后接正文）不应整段加粗
    p = _find_para(doc, "筹委会办公室依托任务管理平台")
    assert p is not None
    assert not all(r.font.bold for r in p.runs if r.text), "导语段不应整段加粗"
    # 含 16:58 的段落不应整段加粗，也不应因冒号切出半句加粗
    p2 = _find_para(doc, "其中，项下子项")
    assert p2 is not None
    assert all(not r.font.bold for r in p2.runs if r.text), "16:58 段不应被冒号误加粗"


def test_leadin_subtitles_kai_bold_consistent(tmp_path):
    doc = _gen(tmp_path)
    for prefix in ("（一）限期反馈进展", "（二）按期整改销号", "（三）严肃督办纪律"):
        p = _find_para(doc, prefix)
        assert p is not None, prefix
        bold_runs = [r for r in p.runs if r.text and r.font.bold]
        assert bold_runs, f"{prefix} 小标题应加粗"
        # 加粗部分为楷体，加粗内容为小标题（以句号收尾）
        head = bold_runs[0]
        assert head.text.strip().endswith("。"), f"{prefix} 加粗应止于小标题句号: {head.text!r}"
        assert _run_east_asia(head) == KAI, f"{prefix} 小标题应为楷体，实际 {_run_east_asia(head)}"
        # 句号后的正文不加粗、且为仿宋
        body_runs = [r for r in p.runs if r.text and not r.font.bold]
        assert body_runs, f"{prefix} 应有不加粗正文"
        assert _run_east_asia(body_runs[0]) == FS, f"{prefix} 正文应为仿宋"

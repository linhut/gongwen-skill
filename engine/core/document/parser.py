# This file is part of the Official Document AI Assistant.
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""
Document parser: converts a .docx file into DocumentModel.
Uses python-docx to read the file structure.

设计原则：
- 完整保留所有段落、Run、样式、字体、间距等格式信息
- 解析过程中禁止丢失任何格式数据
- 使用 font_utils.detect_font_from_run 正确获取中文字体（eastAsia）
"""
from __future__ import annotations
from pathlib import Path
import re

from docx import Document
from docx.document import Document as DocumentObject
from docx.oxml.ns import qn

from engine.core.document.models import (
    DocumentModel, DocumentMetadata, Paragraph, Run, RunFormat,
    ParagraphFormat, PageSetup, Table, TableCell, HeaderFooter
)
from engine.core.document.parser_format import (
    parse_paragraph_format, parse_run, read_page_break, paragraph_text,
)
from engine.utils.logger import logger

# v2.21：热路径上的 OOXML 标签一律预计算（qn() 每次都要拼命名空间字符串，
# 63 万次调用实测 0.86s）。新增标签请加在这里，不要在循环里调 qn()。
_W_PPR = qn("w:pPr")
_W_PSTYLE = qn("w:pStyle")
_W_TR = qn("w:tr")
_W_TC = qn("w:tc")
_W_TCPR = qn("w:tcPr")
_W_GRIDSPAN = qn("w:gridSpan")
_W_VMERGE = qn("w:vMerge")
_W_SHD = qn("w:shd")
_W_FILL = qn("w:fill")
_W_VALIGN = qn("w:vAlign")
_W_TRPR = qn("w:trPr")
_W_TBLHEADER = qn("w:tblHeader")
_W_TBLCELLMAR = qn("w:tblCellMar")
_W_TBLBORDERS = qn("w:tblBorders")
_W_TBLW = qn("w:tblW")
_W_JC = qn("w:jc")
_W_VAL = qn("w:val")
_W_SZ = qn("w:sz")
_W_COLOR = qn("w:color")
_W_TYPE = qn("w:type")
_W_W = qn("w:w")

# 中文公文标题特征字体映射 → heading_level
_HEADING_FONT_MAP = {
    "方正小标宋简体": 0,  # 公文大标题
    "小标宋": 0,
    "黑体": 1,            # 一级标题
    "SimHei": 1,
    "楷体": 2,            # 二级标题
    "楷体_gb2312": 2,
    "KaiTi": 2,
}

# 导语段结尾（"…如下：""…函复如下："）——以冒号结尾但属于正文，不是主送机关。
# 与 gongwen/md2docx_render.py 的 _SALUTATION_LEADIN_END_RE 同口径。
_LEADIN_END_RE = re.compile(r'(如下|如下事项|下列事项)[：:]\s*$')

# 一级标题序号模式（"一、""二、"等）
_H1_PATTERN = re.compile(r'^[一二三四五六七八九十]+、')
# 二级标题序号模式（"（一）""（二）"等）
_H2_PATTERN = re.compile(r'^（[一二三四五六七八九十]+）')
# 起领句式二级小标题（"（一）小标题。正文…"）：序次语+≤30字小标题+句号+正文。
# 这类段落是正文与标题合一的领句段（GB/T 9704 §7.3.3：小标题楷体、正文仿宋），
# 即便整体超过 50 字也应判为二级标题，否则小标题会随正文套仿宋，出现"宋体/楷体混排"。
_H2_LEADIN_PATTERN = re.compile(
    r'^（[一二三四五六七八九十]+）[^。！？；]{1,30}。\S')
# 三级标题序号模式（"1.""2."等阿拉伯数字+句点）
# v2.19：(?!\d) 排除 "1.1""1.5倍" 这类多级编号/数值表达被误判为三级标题，
# 多级编号交由 _match_tech_heading 按层级判定。
_H3_PATTERN = re.compile(r'^\d+[.](?!\d)')
# 四级标题序号模式（"（1）""（2）"等半角/全角括号+阿拉伯数字）
_H4_PATTERN = re.compile(r'^[（(]\d+[）)]')

# 改动7：罗马数字/英文序号体系（附件/法规/技术方案，单位排版规范）
# I. II. III. → 一级；A. B. C. → 二级；1. 2. 3. → 三级（与中文共用）；a. b. c. → 四级
# 注意：要求序号后紧跟空白，避免误匹配 "I agree" / "A report" 等英文句子
_H1_WESTERN_PATTERN = re.compile(r'^[IVXLCDM]+\.\s+')
_H2_WESTERN_PATTERN = re.compile(r'^[A-Z]\.\s+')
_H4_WESTERN_PATTERN = re.compile(r'^[a-z]\.\s+')

# 句末标点（P2-16 修复：标题不以这些标点结尾，正文强调句/引用句通常会以它们结尾，
# 用于排除"黑体/楷体/仿宋加粗的正文短句"被误判为标题）
_SENTENCE_END = ('。', '！', '？', '：', '；', '，', '.', '!', '?', ':', ';', ',')

# v2.19：图表题注（"表3.1.1-1 运动会项目清单"）常为黑体小字，会被"黑体=一级标题"
# 的公文启发式误判为一级标题。题注由 caption.* 检查单独处理，此处直接排除。
_CAPTION_TEXT_RE = re.compile(r'^[表图]\s*\d')

# ---------------------------------------------------------------------------
# v2.19：技术方案 / 实施方案 / 导则等长文档的编号体系
#   第1章（第N章）→ 一级；1.1 → 二级；1.1.1 → 三级；1.1.1.1 → 四级；"1 概述" → 一级
# 与公文编号（一、/（一）/1.）并存：先判公文模式，再判技术文档模式，互不干扰。
# ---------------------------------------------------------------------------
_H_CHAPTER_PATTERN = re.compile(r'^第\s*[一二三四五六七八九十百零〇\d]{1,4}\s*[章节篇]')
_H_MULTI_NUM_PATTERN = re.compile(r'^(\d{1,2}(?:[.．]\d{1,2})+)[\s\u3000]*')
_H_PLAIN_NUM_PATTERN = re.compile(r'^(\d{1,2})[\s\u3000]+\S')

# 数字后紧跟这些字符时，多为正文里的数值表达（1.5倍、3.5%、10.5pt），不作标题
_NUM_UNIT_CHARS = set('倍%％个次项条页张份台套人天年月日时分秒米克吨元万亿千百十号ptPT')


def _match_tech_heading(text_stripped: str) -> int | None:
    """识别技术文档编号体系，返回 heading_level（1-4），不匹配返回 None。"""
    if not text_stripped or len(text_stripped) > 40:
        return None
    if text_stripped.endswith(_SENTENCE_END):
        return None
    if _H_CHAPTER_PATTERN.match(text_stripped):
        return 1
    m = _H_MULTI_NUM_PATTERN.match(text_stripped)
    if m:
        num, rest = m.group(1), text_stripped[m.end():]
        if not rest or rest[0] in _NUM_UNIT_CHARS:
            return None
        level = 1 + num.count('.') + num.count('．')
        return level if level <= 4 else None
    m = _H_PLAIN_NUM_PATTERN.match(text_stripped)
    if m:
        # m.end()-1 回退到序号后的首个非空白字符，用于排除 "5 年规划" 这类数值表达
        rest = text_stripped[m.end() - 1:]
        if rest and rest[0] not in _NUM_UNIT_CHARS:
            return 1
    return None


def _detect_heading_heuristic(
    text: str, runs: list[Run], para_format: ParagraphFormat
) -> tuple[bool, int | None]:
    """
    中文公文标题启发式检测（v2: 支持未排版文档）。

    检测策略：
    1. 格式信号：字体名称、字号、加粗、对齐（准确率高）
    2. 内容信号：编号模式、文本长度、位置（无需格式信息）

    两种信号独立工作，任一命中即可识别标题。
    未排版文档主要依赖内容信号。

    返回: (is_heading, heading_level)
    """
    text_stripped = text.strip() if text else ""
    # 起领句式二级小标题（"（一）小标题。正文…"）可能因正文长而整体超 80 字，
    # 但小标题本身独立成句，仍应判为二级标题（否则小标题随正文套仿宋，宋体/楷体混排）。
    _is_h2_leadin = bool(_H2_LEADIN_PATTERN.match(text_stripped))
    if not text_stripped or (len(text_stripped) > 80 and not _is_h2_leadin):
        return False, None  # 空文本或超长文本不作为标题（领句式二级小标题除外）

    # 跳过 AI 声明段落（如"（内容由GongWen-skill-AI生成，仅供参考）"）
    if text_stripped.startswith("（内容由") or text_stripped.startswith("(内容由"):
        return False, None

    # v2.19：图表题注不作标题（由 caption.* 检查单独处理）
    if _CAPTION_TEXT_RE.match(text_stripped) and len(text_stripped) <= 60:
        return False, None

    # 获取主run的字体信息（取第一个非空run）
    main_font = None
    main_size = None
    is_bold = False
    for run in runs:
        if run.text.strip():
            main_font = (run.format.font_name or "").strip()
            main_size = run.format.font_size_pt
            is_bold = run.format.bold or False
            break

    font_lower = (main_font or "").lower()
    alignment = para_format.alignment or "left"
    has_font_signal = bool(main_font)  # 是否有有效字体信息

    # =====================================================================
    #  路径A：格式信号驱动（高置信度，已排版文档走这条路径）
    # =====================================================================

    # --- Level 0: 公文大标题 ---
    if has_font_signal:
        if "小标宋" in font_lower or main_font in ("方正小标宋简体",):
            return True, 0
        if main_size and main_size >= 20 and alignment == "center":
            return True, 0

    # --- Level 1: 一级标题（黑体）---
    if has_font_signal and ("黑体" in font_lower or font_lower in ("simhei",)):
        # P2-16 修复：排除以句末标点结尾的正文强调句（如"重要提示：…"）。
        # 一级标题通常较短且不以句号/冒号等结尾。
        if alignment == "center":
            return True, 1
        if len(text_stripped) < 30 and not text_stripped.endswith(_SENTENCE_END):
            return True, 1
        if is_bold and not text_stripped.endswith(_SENTENCE_END):
            return True, 1

    # 格式信号："一、" + 加粗或黑体
    # QA bug 修复（2026-12-10）：与上方黑体分支的 P2-16 修复同构——排除以句末
    # 标点结尾的段落。公文规范里独立小标题不写句号；"一、小标题。正文…"
    # 的领句正文段（尤其被首句加粗后）整段以句号结尾，不是一级标题。
    # 若不排除，optimize 的首句加粗会把领句段升级判为 heading-1，checker
    # 随即要求黑体（CHK-C009），而 FIX-C006 在加粗前的解析快照上选段修不到，
    # 造成 --verify 残留 P0 的口径震荡。
    if (_H1_PATTERN.match(text_stripped) and len(text_stripped) < 50
            and not text_stripped.endswith(_SENTENCE_END)):
        if is_bold or "黑体" in font_lower:
            return True, 1
    # 改动7：罗马数字序号 "I. II." → 一级标题（无条件，优先于英文字母 H2 判断——
    # 否则 "I." 会被 [A-Z]. 模式误判为二级标题）
    if _H1_WESTERN_PATTERN.match(text_stripped) and len(text_stripped) < 50:
        return True, 1

    # --- v2.19：技术文档编号体系（第1章 / 1.1 / 1.1.1 / "1 概述"）---
    # 置于字体级判断（楷体→二级）之前，避免 "1.1.1" 被楷体规则压成二级；
    # 同时因 _H3_PATTERN 已排除 "1.1"，三级判断不会抢先命中。
    tech_level = _match_tech_heading(text_stripped)
    if tech_level is not None:
        return True, tech_level

    # --- Level 2: 二级标题（楷体，无需加粗）---
    # GB/T 9704 二级标题为楷体，不加粗。若段落字体为楷体（含 楷体_GB2312），
    # 即使内容为 "2.1" 等数字编号，也优先识别为二级标题而非三级标题，
    # 避免 converter 的 "###"→二级标题与 check 的 "2.1"→三级标题启发式冲突。
    # P2-16 修复：增加"不以句末标点结尾"约束，排除正文楷体引用句
    # （如"会议指出，…。"）被误判为二级标题。
    if has_font_signal and ("楷体" in font_lower or font_lower in ("kaiti", "楷体_gb2312")):
        if len(text_stripped) < 40 and not text_stripped.endswith(_SENTENCE_END):
            return True, 2

    # "（一）" 格式（无论字体如何，此模式足够唯一）
    # 注：不在此排除"以句末标点结尾"的领句段——否则"（一）小标题。正文…"会退化为 body，
    # 导致 optimize 管线丢失二级标题楷体（test_leadin_heading_font_v2271 依赖此判为 heading_2）。
    if _H2_PATTERN.match(text_stripped) and len(text_stripped) < 50:
        return True, 2
    # 起领句式二级小标题：序次语+≤30字小标题+句号+正文，即使整体 >50 字也判二级标题，
    # 使小标题统一上楷体（否则长领句段随"<50字"阈值退化，小标题被套仿宋 → 宋体/楷体混排）。
    if _H2_LEADIN_PATTERN.match(text_stripped):
        return True, 2
    # 改动7：英文大写序号 "A. B." 短文本 → 二级标题
    if _H2_WESTERN_PATTERN.match(text_stripped) and len(text_stripped) < 50:
        return True, 2

    # --- Level 3: 三级标题（仿宋加粗 或 "1." + 加粗）---
    if has_font_signal and ("仿宋" in font_lower or font_lower in ("fangsong", "仿宋_gb2312")) and is_bold:
        # P2-16 修复：排除以句末标点结尾的仿宋加粗正文短句被误判为三级标题
        if len(text_stripped) < 50 and not text_stripped.endswith(_SENTENCE_END):
            return True, 3

    if _H3_PATTERN.match(text_stripped) and is_bold and len(text_stripped) < 60:
        return True, 3

    # =====================================================================
    #  路径B：内容信号驱动（未排版文档走这条路径）
    #  当格式信号不足时，仅靠编号模式+文本长度判断
    # =====================================================================

    # B-0: 居中短文本 → 很可能是公文标题（即使无特殊字体）
    if alignment == "center" and len(text_stripped) < 30 and not _H1_PATTERN.match(text_stripped):
        return True, 0

    # B-1: "一、" 开头 + 短文本 → 一级标题（无需加粗/黑体）
    # QA bug 修复（2026-12-10）：同上——以句末标点结尾的领句正文段不是标题，
    # 排除后与"独立小标题不写句号"的公文规范一致，消除 CHK-C009 误报。
    if (_H1_PATTERN.match(text_stripped) and len(text_stripped) < 40
            and not text_stripped.endswith(_SENTENCE_END)):
        return True, 1
    # 改动7：罗马数字 "I." 开头 + 短文本 → 一级标题
    if _H1_WESTERN_PATTERN.match(text_stripped) and len(text_stripped) < 40:
        return True, 1

    # B-3: "1." 开头 + 短文本 → 三级标题（无需加粗）
    if _H3_PATTERN.match(text_stripped) and len(text_stripped) < 40:
        return True, 3

    # B-4: "（1）" 开头 + 短文本 → 四级标题
    if _H4_PATTERN.match(text_stripped) and len(text_stripped) < 40:
        return True, 4
    # 改动7：英文小写序号 "a." 开头 + 短文本 → 四级标题
    if _H4_WESTERN_PATTERN.match(text_stripped) and len(text_stripped) < 40:
        return True, 4

    return False, None


def _post_detect_headings(paragraphs: list[Paragraph]) -> None:
    """
    后处理：位置/统计启发式标题检测。

    解决未排版文档中标题检测不足的问题：
    1. 若无 level=0 标题，将第一个短段落标记为标题
    2. 统计段落平均长度，短于平均40%的编号段落标记为标题候选
    """
    non_empty = [p for p in paragraphs if p.text.strip()]
    if len(non_empty) < 3:
        return

    # --- 补检公文标题 (level 0) ---
    has_title = any(p.is_heading and p.heading_level == 0 for p in paragraphs)
    if not has_title:
        # 第一个非空段落：若短于30字符且无句末标点，视为标题
        first = non_empty[0]
        t = first.text.strip()
        if len(t) < 30 and not t.endswith(('。', '；', '，', '！', '？', '.', ';', ',')):
            first.is_heading = True
            first.heading_level = 0
            logger.info(f"[后处理] 将首段识别为公文标题: {t[:30]!r}")

    # --- 统计辅助：基于段落长度的标题候选 ---
    lengths = [len(p.text.strip()) for p in non_empty if len(p.text.strip()) > 0]
    if not lengths:
        return
    avg_len = sum(lengths) / len(lengths)

    # 已检测到的标题数
    detected_count = sum(1 for p in paragraphs if p.is_heading)

    # 若标题数过少（< 2个），尝试用长度+编号模式补充检测
    if detected_count < 2 and avg_len > 20:
        for p in paragraphs:
            if p.is_heading or not p.text.strip():
                continue
            t = p.text.strip()
            # 短于平均长度40% + 匹配编号模式 → 标题候选
            if len(t) < avg_len * 0.4:
                tech = _match_tech_heading(t)
                if tech is not None:
                    p.is_heading = True
                    p.heading_level = tech
                    logger.info(f"[后处理] 统计+模式补充检测技术文档标题(L{tech}): {t[:30]!r}")
                elif _H1_PATTERN.match(t) and len(t) < 40:
                    p.is_heading = True
                    p.heading_level = 1
                    logger.info(f"[后处理] 统计+模式补充检测一级标题: {t[:30]!r}")
                elif _H2_PATTERN.match(t) and len(t) < 40:
                    p.is_heading = True
                    p.heading_level = 2
                    logger.info(f"[后处理] 统计+模式补充检测二级标题: {t[:30]!r}")
                elif _H3_PATTERN.match(t) and len(t) < 40:
                    p.is_heading = True
                    p.heading_level = 3
                    logger.info(f"[后处理] 统计+模式补充检测三级标题: {t[:30]!r}")

    # --- 清除误标：标题后连续格式信号段落 ---
    # 修复场景：署名（"林彰良"）和日期（"（2026年7月30日）"）与标题同字体字号，
    # 被 _detect_heading_heuristic 误标为 heading_level=0。
    # 规则：若某段落 is_heading=True 且 heading_level=0，但无编号内容信号
    # （即非"一、""（一）""1."等模式），且前一段也是同级别标题，则降级为正文。
    # P2-15 修复：降级增加保护——仅当该段是短文本（≤30字，疑似署名/日期）才降级，
    # 避免误伤两个相邻的合法标题（如"一、…""二、…"或标题+副标题）
    for i in range(1, len(paragraphs)):
        p = paragraphs[i]
        if not (p.is_heading and p.heading_level == 0):
            continue
        t = p.text.strip()
        if not t or len(t) > 30:
            continue
        # 有内容信号的标题（"关于...的通知"等模式）跳过
        if '关于' in t or '通知' in t or '请示' in t or '报告' in t or '函' in t:
            continue
        if _H1_PATTERN.match(t) or _H2_PATTERN.match(t) or _H3_PATTERN.match(t):
            continue
        if _match_tech_heading(t) is not None:
            continue
        prev = paragraphs[i - 1]
        if prev.is_heading and prev.heading_level == 0:
            # 前一段是同级标题，当前段为短文本且无标题内容信号 → 署名/日期，降级
            p.is_heading = False
            p.heading_level = None
            logger.info(f"[后处理] 连续标题降级（署名/日期）: {t[:30]!r}")


# ===== 段落角色识别阶段化子函数（审计 P2-B 拆分）=====
# 纯代码移动：行为由全量测试套件锁定，本段不含新逻辑。
# 动机：_assign_paragraph_roles 曾 308 行 / 圈复杂度 173，按识别阶段切出，
# 主函数只留编排。各阶段按序作用（前面的阶段会影响后面的判定），顺序不可调换。


def _para_is_letterhead(p: Paragraph) -> bool:
    """v2.18：发文机关标志段——居中且 run 为红色或字号 ≥ 36pt（28pt+机关后缀也算）。"""
    if (p.format.alignment or '').lower() not in ('center', 'centre'):
        return False
    for r in p.runs:
        if not (r.text or '').strip():
            continue
        col = (r.format.color or '').upper().lstrip('#')
        if col in _RED_COLORS:
            return True
        sz = r.format.font_size_pt or 0
        if sz >= 36:
            return True
        if sz >= 28 and _ORG_SUFFIX_RE.search(p.text.strip()):
            return True
    return False


def _para_is_red_border(p: Paragraph) -> bool:
    """v2.38.0：公文红色反线段——段落下边框为红色（FF/E0 开头）。

    只认下边框颜色，不看文字：该段通常是空段落，标题段有文字且不会被误判。
    """
    fmt = p.format
    if fmt is None or not fmt.border_bottom:
        return False
    bot = fmt.border_bottom
    if bot.get("val") in ("", "nil", "none"):
        return False
    color = (bot.get("color") or "").upper()
    return color.startswith("FF") or color.startswith("E0")


def _para_is_title_cont(p: Paragraph) -> bool:
    """v2.18：多行标题续行——紧随标题、同样居中大字、非冒号结尾。"""
    text = p.text.strip()
    if p.role or not text or text.endswith(('：', ':')):
        return False
    sizes = [r.format.font_size_pt for r in p.runs
             if (r.text or '').strip() and r.format.font_size_pt]
    big = bool(sizes) and max(sizes) >= 20
    centered = (p.format.alignment or '').lower() in ('center', 'centre')
    if centered and big:
        return True
    # 对齐方式由样式继承（段落未写 jc）时：同为 Word"标题"样式且字号 ≥ 20pt 视为续行
    return bool(p.is_heading and p.heading_level == 0 and big)


def _roles_cover_and_letterhead(non_empty: list) -> None:
    """v2.19 封面标注 + v2.18 版头识别（机关标志/发文字号）+ 版头后标题定位。"""
    # v2.19：技术文档封面标注（"文档编号：DEMO-ITS-S-001""版本号：V1.0"）先标 role，
    # 避免文首短段落被当成公文大标题去比对二号字与居中
    for pos, (idx, p) in enumerate(non_empty[:10]):
        text = p.text.strip()
        if _COVER_NO_RE.match(text) and len(text) <= 40:
            p.role = 'doc_number'
            p.is_heading = False
            p.heading_level = None
        elif _COVER_META_RE.match(text) and len(text) <= 40:
            # v2.19：封面编制信息标为 notes（既不是标题也不是正文，也不参与落款/日期检查）
            p.role = 'notes'
            p.is_heading = False
            p.heading_level = None
    _lh_end_pos = -1  # 版头区（机关标志/文号）在 non_empty 中的最后位置
    for pos, (idx, p) in enumerate(non_empty[:8]):
        text = p.text.strip()
        if _DOC_NUMBER_RE.match(text):
            p.role = 'doc_number'
            p.is_heading = False
            p.heading_level = None
            _lh_end_pos = max(_lh_end_pos, pos)
            continue
        if _para_is_letterhead(p):
            p.role = 'letterhead'
            p.is_heading = False
            p.heading_level = None
            _lh_end_pos = max(_lh_end_pos, pos)

    if _lh_end_pos >= 0:
        # 版头区之后的第一段居中、非冒号结尾、字号 ≥ 20pt 或 Word 标题样式 → 公文标题
        for pos in range(_lh_end_pos + 1, min(len(non_empty), _lh_end_pos + 6)):
            idx, p = non_empty[pos]
            text = p.text.strip()
            if p.role:
                continue
            centered = (p.format.alignment or '').lower() in ('center', 'centre')
            big = any((r.format.font_size_pt or 0) >= 20
                      for r in p.runs if (r.text or '').strip())
            if centered and not text.endswith(('：', ':')) and (big or (p.is_heading and p.heading_level == 0)):
                p.role = 'title'
                break
            if not text.endswith(('：', ':')) and (p.is_heading and p.heading_level == 0) and len(text) <= 60:
                p.role = 'title'
                break
            break  # 版头后第一段即标题；不是标题则不再向下找

    # 不根据"在文号前"推断红头：封面标题/普通正文可能也处在此位置；
    # 仅显式红色大字的 _para_is_letterhead 判定为机关标志。


def _roles_title_continuation(non_empty: list) -> None:
    """v2.18：多行标题续行（紧随标题、同样居中大字、非冒号结尾）同样标为 title，
    否则第二行起会被当正文套用首行缩进/仿宋三号。"""
    _title_pos_now = next((i for i, (idx, p) in enumerate(non_empty) if p.role == 'title'), -1)
    if _title_pos_now < 0:
        return
    _title_style = non_empty[_title_pos_now][1].style_name
    for pos in range(_title_pos_now + 1, min(_title_pos_now + 5, len(non_empty))):
        idx, p = non_empty[pos]
        if _para_is_title_cont(p) or (
                not p.role and p.style_name and p.style_name == _title_style
                and (p.format.alignment or '').lower() in ('center', 'centre')
                and not p.text.strip().endswith(('：', ':'))):
            p.role = 'title'
            p.is_heading = False
            p.heading_level = None
        else:
            break


def _roles_first_title(non_empty: list) -> None:
    """第一段非空段落 = 标题（v2.19：封面标注时不改判，改在封面段中定位标题）。"""
    first_idx, first_para = non_empty[0]
    if first_para.role:
        # v2.19：文首已是版头/封面标注（机关标志、发文字号、"文档编号：…"），
        # 不能再把它改判为大标题；但封面标题（22pt 居中）仍需在前几段中定位
        cover_title = next((p for _i, p in non_empty[:8]
                            if p.is_heading and p.heading_level == 0 and not p.role), None)
        if cover_title is not None:
            cover_title.role = 'title'
    elif first_para.is_heading and first_para.heading_level == 0:
        first_para.role = 'title'
    elif not first_para.is_heading and len(first_para.text.strip()) < 30:
        # 技术文档封面：文档编号 → 空行 → 项目名称/文档名称（22pt 居中），
        # 标题应落在 0 级标题上而非首行编号
        cover_title = next((p for _i, p in non_empty[:6]
                            if p.is_heading and p.heading_level == 0 and not p.role), None)
        (cover_title or first_para).role = 'title'


def _roles_speaker_signature(non_empty: list) -> None:
    """标题后的署名/日期（会议主持词模式：标题→署名→日期）。"""
    first_para = non_empty[0][1]
    signature_idx = -1
    if first_para.role == 'title' and len(non_empty) >= 2:
        second_idx, second_para = non_empty[1]
        st = second_para.text.strip()
        # 朗读件多行标题：短的第二行仍可使用与首行相同的小标宋大字、居中版式；
        # 不得因文本 < 20 字就当作发言人署名（真实主持词有此结构）。
        if _para_is_title_cont(second_para):
            second_para.role = 'title'
            second_para.is_heading = False
            second_para.heading_level = None
            return
        # 第二段是署名的条件：非recipient（不以冒号结尾）、短文本、不含标题信号
        # v2.26.2：markdown 标题行（"## 一、"）与公文层次标题（"一、"）不是署名，
        # 否则会被 FIX-C013 按 signature 规则设为顶格，覆盖标题缩进修复。
        _looks_like_heading = (st.startswith('#')
                               or bool(_H1_PATTERN.match(st))
                               or bool(_H2_PATTERN.match(st)))
        if (not second_para.role and len(st) < 20 and not st.endswith(('：', ':'))
                and not _looks_like_heading):
            if not (second_para.is_heading and second_para.heading_level is not None):
                second_para.role = 'signature'
                signature_idx = second_idx
        if len(non_empty) >= 3 and signature_idx >= 0:
            third_idx, third_para = non_empty[2]
            thd = third_para.text.strip()
            # 第三段是日期的条件：匹配日期格式，且前一段已被标为署名
            if not third_para.role and (_DATE_RE.match(thd) or _DATE_ALT_RE.match(thd)):
                third_para.role = 'date'


def _roles_speech_heading(non_empty: list) -> None:
    """仅识别标题之后、称谓之前的朗读件题头；不把正文中的人名当署名。"""
    from gongwen.cli.speech_heading import is_speech_date
    last_title = max((i for i, (_, p) in enumerate(non_empty) if p.role == 'title'), default=-1)
    if last_title < 0:
        return
    title_text = ''.join(p.text.strip() for _, p in non_empty[:last_title + 1] if p.role == 'title')
    # 不在普通通知/函/报告中凭居中及括号日期推断朗读件题头。
    if not any(word in title_text for word in ('主持词', '主持稿', '讲话稿', '发言稿', '致辞')):
        return
    for pos in range(last_title + 1, min(last_title + 3, len(non_empty))):
        _, para = non_empty[pos]
        text = para.text.strip()
        if text.endswith(('：', ':')) or para.role in ('recipient', 'attachment'):
            break
        if (para.format.alignment or '').lower() not in ('center', 'centre'):
            break
        if is_speech_date(text):
            para.role = 'speech_date'
        elif (pos == last_title + 1 and not para.role and len(text) <= 80
              and (text.startswith(('主持人：', '主持人:'))
                   or (pos + 1 < len(non_empty)
                       and is_speech_date(non_empty[pos + 1][1].text)))):
            para.role = 'speaker_info'
        else:
            break


def _roles_trailing_date_cc(non_empty: list) -> None:
    """日期、抄送、印发：v2.18 起全文扫描（此前只看最后 6 段，红头文件后面带
    版记/附件时成文日期落在窗口之外，落款整段被当作正文）。"""
    for i in range(len(non_empty) - 1, -1, -1):
        idx, para = non_empty[i]
        text = para.text.strip()
        if para.role:
            continue
        # 跳过修改说明汇总条目（含【修改】关键词）
        if '【修改' in text:
            continue
        # 日期（整段仅日期）
        if _DATE_RE.match(text) or _DATE_ALT_RE.match(text):
            para.role = 'date'
            # v2.36.2：成文日期"YYYY年M月D日"短文本会命中 B-0 标题启发式（heading 0），
            # 随后被 doc_title 选择器套 22pt/35pt（用户实测：日期被放大成二号）——清除标题标记
            para.is_heading = False
            para.heading_level = None
            continue
        # 抄送
        if _CC_RE.match(text):
            para.role = 'cc'
            continue
        # 印发
        if _PRINT_RE.match(text) or (_IMPRINT_LINE_RE.match(text) and i > len(non_empty) * 0.5):
            para.role = 'cc'
            continue


def _roles_signature_blocks(paragraphs: list[Paragraph], non_empty: list) -> None:
    """落款：日期前的短文本（< 20 字，或含机关关键词）——支持多行落款单位。

    V2.3 修复：原实现只识别日期前一段；长单位名跨两行时只标最后一行，第一行被当
    body 应用正文缩进。现从日期前一段向上连续扫描落款单位行。附件说明内容
    （"附件：xxx"）用于把"附件标题"与"落款单位"区分开：附件标题（heading 且带分页，
    或文本与附件说明一致）不是落款，扫描到此为止；被 B-0 启发式误判为标题的居中
    落款单位行则照常标为 signature。
    """
    _att_note_items: list[str] = []
    for _p in paragraphs:
        _pt = (_p.text or '').strip()
        if _pt.startswith(('附件：', '附：')):
            _rest = re.sub(r'^附[:：]', '', _pt)
            for _seg in re.split(r'[、，]', _rest):
                _seg = re.sub(r'^d+[.、]', '', _seg).strip()
                if _seg:
                    _att_note_items.append(_seg)

    date_indices = [i for i, p in non_empty if p.role == 'date']
    if not date_indices:
        return
    date_idx = date_indices[-1]
    date_pos = next((i for i, (idx, p) in enumerate(non_empty) if idx == date_idx), -1)
    if date_pos <= 0:
        return
    for i in range(date_pos - 1, -1, -1):
        idx, para = non_empty[i]
        text = para.text.strip()
        # 已识别其他角色（如抄送/印发/attachment）→ 落款区到此为止
        if para.role:
            break
        # v2.36.1：附件说明续行（"2.已逾期二级、三级子项明细表"等编号行）不是落款——
        # 此前"2.xxx"短文本(<20字)被收进 signature 居中，附件说明编号错位（用户实测）。
        if re.match(r'^\d+[.、]', text):
            break
        # 句末标点结尾 = 正文收尾，不是落款单位
        if not text or text[-1] in '。？！；，、':
            break
        # 附件说明/附件标题（"附件："开头）不是落款
        if text.startswith(('附件', '附：')):
            break
        # v2.26.2：markdown 标题行（"## 一、"）与公文层次标题（"一、"）不是落款单位。
        # 旧逻辑仅凭"短文本"把它们收进 signature，随后 FIX-C013 会把 first_line_indent
        # 设为 0（顶格），覆盖标题缩进修复，造成同级标题缩进不一致。
        if text.startswith('#') or _H1_PATTERN.match(text) or _H2_PATTERN.match(text):
            break
        is_sig = False
        if len(text) < 20:
            is_sig = True
        elif any(kw in text for kw in ['人民政府', '委员会', '办公厅', '办公室', '管理局', '局', '部']):
            if len(text) < 40:
                is_sig = True
        if not is_sig:
            break
        # 续行是标题段：仅当是"附件标题"（带分页 或 文本与附件说明一致）才停止，
        # 否则（如 B-0 误判的居中落款单位）继续标为 signature 并清除标题标记
        if i < date_pos - 1 and para.is_heading:
            _pb = bool(getattr(para, "page_break", False))
            _matches_att = any(
                _seg and (_seg == text or _seg.endswith(text))
                for _seg in _att_note_items
            )
            if _pb or _matches_att:
                break
        para.role = 'signature'
        # P4 修复：居中署名段（如"陈龙"）可能被 B-0 启发式误判为标题，
        # 落款区识别后清除标题标记，避免 optimize 套用标题格式破坏署名段
        if para.is_heading:
            para.is_heading = False
            para.heading_level = None


def _roles_recipient(non_empty: list) -> None:
    """主送机关：标题后第一段以冒号结尾（v2.18：不再限定"第二段"，红头文件标题前有版头区）。

    v2.26.2 修复：导语段（"现函复如下：""现将有关事项通知如下："）也以冒号结尾，
    旧逻辑会把它误判成 recipient，进而被设为左对齐、无首行缩进（顶格）。
    与 gongwen/md2docx_render.py 的 _SALUTATION_LEADIN_END_RE 保持同一口径：
    "…如下："结尾的短段绝不可能是主送机关。
    """
    _title_pos = next((i for i, (idx, p) in enumerate(non_empty) if p.role == 'title'), -1)
    if _title_pos >= 0:
        # 主持词题头的发言人和括号日期位于标题与称谓之间；只越过已明确识别的题头。
        for pos in range(_title_pos + 1, min(_title_pos + 5, len(non_empty))):
            idx, para = non_empty[pos]
            if para.role in ('title', 'speaker_info', 'speech_date'):
                continue
            if para.role:
                break
            text = para.text.strip()
            if (text.endswith(('：', ':')) and len(text) < 80
                    and not _LEADIN_END_RE.search(text)):
                para.role = 'recipient'
            break
    elif len(non_empty) >= 2:
        second_idx, second_para = non_empty[1]
        if not second_para.role:
            text = second_para.text.strip()
            if (text.endswith(('：', ':')) and len(text) < 50
                    and not _LEADIN_END_RE.search(text)):
                second_para.role = 'recipient'
            elif (any(kw in text for kw in _RECIPIENT_KEYWORDS)
                  and text.endswith(('：', ':'))
                  and not _LEADIN_END_RE.search(text)):
                second_para.role = 'recipient'


def _roles_attachments(non_empty: list) -> None:
    """附件三连：附件说明/附件标题区分、附件页"附 件"标识、紧随的附件标题续行。"""
    # 附件标题（# 附件：，heading level 0，如"附件：报名表"）应标为 title，
    # 而非 attachment——否则 CHK-C027 会误把标题当附件说明查"左空二字"缩进。
    for pos, (idx, para) in enumerate(non_empty):
        if not para.role and _ATTACHMENT_RE.match(para.text.strip()):
            if para.is_heading and para.heading_level == 0:
                para.role = 'title'
            else:
                para.role = 'attachment'
                # v2.36.1：附件说明续行（紧邻下一非空段"2.xxx"编号行）同标 attachment，
                # 使 CHK-C027 缩进检查与渲染左空二字对续行同样生效。
                for nxt in range(pos + 1, min(pos + 2, len(non_empty))):
                    n_idx, n_para = non_empty[nxt]
                    if n_para.role:
                        break
                    if re.match(r'^\d+[.、]', n_para.text.strip()):
                        n_para.role = 'attachment'
                        # 清除"1./2."序号触发的三级标题误判，避免按标题规则套缩进/字体
                        n_para.is_heading = False
                        n_para.heading_level = None
                    break

    # v2.18：附件页"附 件"标识（顶格黑体三号）及其后的附件标题（居中小标宋二号）
    for pos, (idx, para) in enumerate(non_empty):
        text = para.text.strip()
        if para.role is None and _ATTACHMENT_LABEL_RE.match(text) and pos > 0:
            para.role = 'attachment_label'
            # v2.36.2：黑体三号左对齐会命中一级标题启发式（heading_level=1），
            # 随后被按标题规则套 firstLine=2em——清除标题标记，保持顶格
            para.is_heading = False
            para.heading_level = None
            for nxt in range(pos + 1, min(pos + 3, len(non_empty))):
                n_idx, n_para = non_empty[nxt]
                if n_para.role:
                    continue
                centered = (n_para.format.alignment or '').lower() in ('center', 'centre')
                big = any((r.format.font_size_pt or 0) >= 20
                          for r in n_para.runs if (r.text or '').strip())
                if centered and (big or n_para.is_heading):
                    n_para.role = 'attachment_title'
                    n_para.is_heading = False
                    n_para.heading_level = None
                break

    # v2.18：成文日期 / 版记 / 附件说明之后紧随的居中大字段 = 附件标题（可连续多行）
    _prev_role = None
    for idx, para in non_empty:
        if para.role is None and _prev_role in ('date', 'cc', 'attachment',
                                                'attachment_label', 'attachment_title'):
            text = para.text.strip()
            centered = (para.format.alignment or '').lower() in ('center', 'centre')
            big = any((r.format.font_size_pt or 0) >= 20
                      for r in para.runs if (r.text or '').strip())
            if centered and big and not text.endswith(('：', ':')):
                para.role = 'attachment_title'
                para.is_heading = False
                para.heading_level = None
        if para.role:
            _prev_role = para.role


def _roles_notes_and_annotation(non_empty: list) -> None:
    """附注/表注（v2.18）与 AI 声明段（v2.18）不是正文，标为 notes/annotation。"""
    # 附注（函的"（联系人：…联系电话…）"）与表注（"注：…"）不是正文，
    # 标为 notes 避免按正文首行缩进/字体去报错
    for idx, para in non_empty:
        if para.role is None and (_CONTACT_NOTE_RE.match(para.text.strip())
                                  or (_NOTE_RE.match(para.text.strip()) and len(para.text) < 200)):
            para.role = 'notes'
    # AI 声明段（末尾批注）标为 annotation：v2.18 改用 identity.is_ai_declaration
    # （同时识别 Agent 平台的通用声明，且不再把正文里 merely 含"仅供参考"的段落误标）
    from engine.core.document.identity import is_ai_declaration
    for idx, para in non_empty:
        if not para.role and is_ai_declaration(para.text):
            para.role = 'annotation'


def _assign_paragraph_roles(paragraphs: list[Paragraph]) -> None:
    """
    后处理：为每个段落标注 role（角色）。
    role 值: title / recipient / body / signature / date / attachment / cc / notes
             letterhead（发文机关标志）/ doc_number（发文字号）/
             attachment_label（附件页"附件"标识）/ attachment_title（附件标题）
             letterhead_border（公文红色反线，v2.38.0）
    """
    non_empty = [(i, p) for i, p in enumerate(paragraphs) if p.text.strip()]
    if not non_empty:
        return

    # 阶段顺序即优先级：版头/封面 → 标题续行 → 首段标题 → 主持词署名 →
    # 全文日期/抄送 → 落款区 → 主送机关 → 附件 → 附注/AI 声明 → 兜底 body
    _roles_cover_and_letterhead(non_empty)
    _roles_title_continuation(non_empty)
    _roles_first_title(non_empty)
    _roles_speaker_signature(non_empty)
    _roles_speech_heading(non_empty)
    _roles_trailing_date_cc(non_empty)
    _roles_signature_blocks(paragraphs, non_empty)
    _roles_recipient(non_empty)
    _roles_attachments(non_empty)
    _roles_notes_and_annotation(non_empty)

    # v2.38.0：公文红色反线（空段落 + 段落下边框）标为 letterhead_border。
    # 该段以空段落承载下边框，天然被 non_empty 排除，必须单独识别——否则
    # role 为 None，既无法校验"红线下空二行"，也会被多余空行规则当成待清理空行。
    # ⚠️ 严格限定，避免与"标题"混淆：
    #   ① 必须是空文本段落（标题段有文字，绝不参与本判定）
    #   ② 必须位于版头区（标题/主送机关之前的首个标题段之前）
    #   ③ 必须是红色下边框（黑色下框线的表格题注等不算红头）
    # 未设置红头的文档没有该段，本识别与后续检查自然不触发。
    _first_title_idx = next(
        (i for i, p in enumerate(paragraphs) if p.role in ('title', 'recipient')), None)
    for i, para in enumerate(paragraphs):
        if para.role or para.text.strip():
            continue
        if _first_title_idx is not None and i > _first_title_idx:
            continue
        fmt = para.format
        if fmt is None or not fmt.border_bottom:
            continue
        if fmt.border_bottom.get("val") in ("", "nil", "none"):
            continue
        color = (fmt.border_bottom.get("color") or "").upper()
        if color.startswith("FF") or color.startswith("E0"):
            para.role = 'letterhead_border'
            para.is_heading = False
            para.heading_level = None

    # 其余非空段落默认为 body
    for idx, para in non_empty:
        if not para.role:
            para.role = 'body'

    # v2.36.3：落款防拆页——署名段与下段（下一署名/成文日期）同页，避免落款跨页断裂。
    # 生成端（generate_docx/_update_pPr）对 role=signature 一律写 keepNext；此处标注模型，
    # 保证 parse→optimize→generate 往返链路不丢失防拆页语义。
    for _idx, _para in non_empty:
        if _para.role == 'signature' and _para.format is not None:
            _para.format.keep_with_next = True


# ---------------------------------------------------------------------------
#  样式继承解析（v2.19）
# ---------------------------------------------------------------------------
# 原实现只能读到样式自身的直接属性：不跟随 basedOn 继承链、中文字体取的是
# w:ascii 而非 w:eastAsia、首行缩进用 Length(x, 0) 构造直接抛异常。
# 结果 Heading 1/正文的继承字体全为 None，check 时被当成"字体不符"批量误报。
# 这里改为直接从 styles.xml 的 rPr/pPr 读，并沿 basedOn 链逐级取最近的非空值。
# v2.20 性能修复：python-docx 的 `paragraph.style` 在"样式 ID 无直接匹配"时会回调
# `Styles.default(PARAGRAPH)`，后者每次遍历整个 styles.xml 并在 XML 上做枚举解析；
# 大文档（粘贴内容多、样式表 400+ 条）下该路径被调用数万次，parse 单文件可达 40s+。
# 这里在 parse_docx 开始时一次性建立 style_id → Style 索引与默认段落样式，
# 逐段解析时直接按 `w:pStyle/@w:val` 查表，O(1) 拿到样式对象。
def _build_style_ctx(doc) -> dict:
    """解析前建立文档私有的样式索引与属性缓存。"""
    index: dict = {}
    try:
        for st in doc.styles:                 # 只遍历一次 styles.xml
            sid = getattr(st, "style_id", None)
            if sid:
                index[sid] = st
    except Exception as e:                     # 异常样式不影响主流程
        logger.warning(f"样式索引建立不完整: {e}")
    default = None
    try:
        from docx.enum.style import WD_STYLE_TYPE
        default = doc.styles.default(WD_STYLE_TYPE.PARAGRAPH)
    except Exception:
        default = None
    return {"index": index, "default": default, "props": {}}


def _fast_para_style(para, ppr=None, style_ctx=None):
    """等价于 `para.style`，但走样式索引（O(1)），避免逐段触发 O(样式数) 回退。

    未建立索引（直接在别处调用 _parse_paragraph）时回退到 python-docx 原路径，行为一致。
    v2.21：ppr 可由调用方传入，省一次 w:pPr 定位。
    """
    index = style_ctx.get("index") if style_ctx is not None else None
    if index is None:
        try:
            return para.style
        except Exception:
            return None
    if ppr is None:
        p = getattr(para, "_p", None)
        if p is not None:
            ppr = p.find(_W_PPR)
    sid = None
    if ppr is not None:
        ps = ppr.find(_W_PSTYLE)
        if ps is not None:
            sid = ps.get(_W_VAL)
    st = index.get(sid) if sid else None
    return st if st is not None else (style_ctx or {}).get("default")


def _style_props(style, cache: dict | None = None) -> dict:
    """沿 basedOn 链解析样式属性：font_name / font_size / line_pt / align / indent_pt。"""
    try:
        key = getattr(style, "style_id", None) or getattr(style, "name", "") or ""
    except Exception:
        key = ""
    cache = cache if cache is not None else {}
    if key and key in cache:
        return cache[key]

    props: dict = {}
    seen: set = set()
    cur = style
    while cur is not None and len(seen) < 12:
        sid = getattr(cur, "style_id", None) or getattr(cur, "name", "") or id(cur)
        if sid in seen:
            break
        seen.add(sid)
        el = getattr(cur, "element", None)
        if el is not None:
            rpr = el.find(qn("w:rPr"))
            if rpr is not None:
                if "font_name" not in props:
                    rf = rpr.find(qn("w:rFonts"))
                    if rf is not None:
                        ea = rf.get(qn("w:eastAsia"))
                        asc = rf.get(qn("w:ascii"))
                        if ea:
                            props["font_name"] = ea
                        elif asc:
                            props["font_name"] = asc
                if "font_size" not in props:
                    sz = rpr.find(qn("w:sz"))
                    val = sz.get(qn("w:val")) if sz is not None else None
                    if val:
                        try:
                            props["font_size"] = round(float(val) / 2, 1)
                        except (TypeError, ValueError):
                            pass
            ppr = el.find(qn("w:pPr"))
            if ppr is not None:
                if "line_pt" not in props:
                    sp = ppr.find(qn("w:spacing"))
                    if sp is not None and sp.get(qn("w:line")):
                        try:
                            line = float(sp.get(qn("w:line")))
                            rule = (sp.get(qn("w:lineRule")) or "auto").lower()
                            if rule == "auto":
                                # 240 = 单倍；按 16pt/倍 折算（与 parse_line_spacing 一致）
                                props["line_pt"] = round(line / 240 * 16, 2)
                            else:
                                props["line_pt"] = round(line / 20, 2)
                        except (TypeError, ValueError):
                            pass
                if "align" not in props:
                    jc = ppr.find(qn("w:jc"))
                    val = jc.get(qn("w:val")) if jc is not None else None
                    if val:
                        props["align"] = {"both": "justify", "start": "left",
                                          "end": "right"}.get(val, val)
                if "indent_pt" not in props:
                    ind = ppr.find(qn("w:ind"))
                    if ind is not None:
                        flc = ind.get(qn("w:firstLineChars"))
                        fl = ind.get(qn("w:firstLine"))
                        if flc:
                            try:
                                props["indent_pt"] = round(float(flc) / 100 * 10.5, 2)
                            except (TypeError, ValueError):
                                pass
                        elif fl:
                            try:
                                props["indent_pt"] = round(float(fl) / 20, 2)
                            except (TypeError, ValueError):
                                pass
        try:
            cur = cur.base_style
        except Exception:
            cur = None

    if key:
        cache[key] = props
    return props


def _apply_style_fallback(para, runs: list[Run], para_format: ParagraphFormat,
                          style=None, style_ctx=None) -> None:
    """
    当 run 没有直接格式时，从段落样式（含 basedOn 继承链）读取默认值。
    确保预览时 font_size_pt / font_name 等字段不会是 None。
    """
    try:
        # v2.21：style 可由调用方传入（_parse_paragraph 已查过一次样式索引）
        if style is None:
            style = _fast_para_style(para, style_ctx=style_ctx)
        if style is None:
            return
        props = _style_props(style, (style_ctx or {}).get("props"))
        if not props:
            return

        for run in runs:
            if run.format.font_size_pt is None and props.get("font_size"):
                run.format.font_size_pt = props["font_size"]
            if not run.format.font_name and props.get("font_name"):
                run.format.font_name = props["font_name"]

        if para_format.line_spacing_pt is None and props.get("line_pt"):
            para_format.line_spacing_pt = props["line_pt"]
        if para_format.alignment is None and props.get("align"):
            para_format.alignment = props["align"]
        if para_format.first_line_indent_pt is None and props.get("indent_pt"):
            para_format.first_line_indent_pt = props["indent_pt"]

    except Exception as e:
        logger.warning(f"样式回退应用失败: {e}")


def parse_docx(file_path: Path | str) -> DocumentModel:
    """
    Parse a .docx file into a DocumentModel.

    Args:
        file_path: Path to the .docx file

    Returns:
        DocumentModel instance with full format preservation
    """
    file_path = Path(file_path)
    if not file_path.exists():
        raise FileNotFoundError(f"文档不存在: {file_path}")
    if not file_path.is_file():
        raise ValueError(f"路径不是文件: {file_path}")
    doc = Document(str(file_path))

    logger.info(f"Parsing document: {file_path}")
    # v2.20：一次性建立样式索引，逐段解析不再触发 python-docx 的 O(样式数) 回退遍历
    style_ctx = _build_style_ctx(doc)

    # 1. 解析元数据
    metadata = _parse_metadata(doc)

    # 2. 解析页面设置
    page_setup = _parse_page_setup(doc)

    # 3. 解析页眉页脚
    headers = _parse_headers_footers(doc, "header", style_ctx)
    footers = _parse_headers_footers(doc, "footer", style_ctx)

    # 4. 解析段落
    paragraphs = []
    for idx, para in enumerate(doc.paragraphs):
        parsed_para = _parse_paragraph(para, idx, style_ctx)
        # 原始序号：doc.paragraphs 与 body 里的 <w:p> 一一同序，
        # 生成器据此复用源段落元素（该段样式/编号挂在元素上，不随 index 变动）。
        parsed_para.src_index = idx
        paragraphs.append(parsed_para)

    # 4.1 后处理：位置/统计启发式（补偿未排版文档的标题检测不足）
    _post_detect_headings(paragraphs)

    # 4.2 段落角色标注
    _assign_paragraph_roles(paragraphs)

    # 5. 解析表格（含 insert_after_index 定位）
    # 先遍历 doc body 元素，建立每个表格在段落流中的位置
    import lxml.etree as etree
    from engine.core.document.ooxml_parser import OOXMLParser  # I7: 集成 OOXMLParser
    para_count = 0
    # {table_element: last_para_index_before_it}
    # 注意：必须用 lxml 元素对象本身作 key，不能用 id(child)——body 迭代产生的
    # 临时代理对象 id 会被复用（多表格时键冲突/错位，锚点全部落回 -1）。
    table_position_map = {}
    ooxml = OOXMLParser()
    para_index_map = ooxml.get_paragraph_index_map(str(file_path))  # I7: 段落索引映射
    for child in doc.element.body:
        tag = etree.QName(child.tag).localname if child.tag else ''
        if tag == 'p':
            para_count += 1
        elif tag == 'tbl':
            table_position_map[child] = para_count - 1  # 紧跟在哪个段落之后

    tables = []
    for idx, table in enumerate(doc.tables):
        parsed_table = _parse_table(table, idx, style_ctx)
        # 计算 insert_after_index（用元素对象查表，与上面 body 遍历的 key 一致）
        tbl_elem = table._tbl
        parsed_table.insert_after_index = table_position_map.get(tbl_elem, -1)
        tables.append(parsed_table)

    model = DocumentModel(
        metadata=metadata,
        page_setup=page_setup,
        paragraphs=paragraphs,
        tables=tables,
        headers=headers,
        footers=footers,
        source_path=str(file_path),
        filename=file_path.name,
    )

    logger.info(f"Parsed: {len(paragraphs)} paragraphs, {len(tables)} tables, "
                f"{len(headers)} headers, {len(footers)} footers")

    # I7/V2.14: 文本框（红头区域）内容正式入模型——此前仅挂非 Pydantic 属性，
    # JSON 输出与 check/optimize 均不可见（静默丢失）；现纳入 DocumentModel.textboxes
    from engine.core.document.models import TextBox
    try:
        textboxes = ooxml.parse_textboxes(str(file_path))
        model.textboxes = [
            TextBox(index=tb.index, text=tb.text, paragraphs=tb.paragraphs)
            for tb in textboxes
        ]
        # 向后兼容 alias：仍挂到非标准属性（防外部模块引用）
        object.__setattr__(model, '_textboxes', [tb.text for tb in textboxes])
        object.__setattr__(model, '_textbox_paragraphs', [tb.paragraphs for tb in textboxes])
        if textboxes:
            logger.info(f"Textboxes extracted: {len(textboxes)} (红头/文本框区域)")
    except Exception as e:
        logger.debug(f"Textbox extraction skipped: {e}")
        object.__setattr__(model, '_textboxes', [])

    # V2.14: 修订追踪摘要（w:ins/w:del）——此前 python-docx 层静默丢弃
    try:
        rev = ooxml.parse_revisions(str(file_path))
        model.revisions = type(model.revisions)(
            insert_count=rev['insert_count'], delete_count=rev['delete_count'],
            authors=rev['authors'],
            inserted_snippets=rev['inserted_snippets'],
            deleted_snippets=rev['deleted_snippets'],
        )
        if model.revisions.has_revisions:
            logger.info(f"Revisions detected: {rev['insert_count']} ins / {rev['delete_count']} del")
    except Exception as e:
        logger.debug(f"Revision parse skipped: {e}")

    # I7: 段落索引映射挂载（供批注锚定等下游使用）
    object.__setattr__(model, '_para_index_map', para_index_map)

    # 6. AI辅助结构分析（独立发行版默认不可用，静默降级为纯启发式检测）
    try:
        # 先探测 AI 依赖是否存在（父项目特有模块），避免深层 ImportError
        import importlib.util
        if importlib.util.find_spec("ai") is None:
            logger.debug("AI module not available — skipping AI structure analysis (standalone mode)")
        else:
            from engine.core.document.ai_structure_analyzer import should_use_ai_analysis, classify_with_ai

            if should_use_ai_analysis(model):
                logger.info("Heading detection insufficient, attempting AI structure analysis...")
                if classify_with_ai(model):
                    headings = [p for p in model.paragraphs if p.is_heading]
                    logger.info(f"AI analysis complete, total headings now: {len(headings)}")
    except Exception as e:
        logger.debug(f"AI structure analysis skipped: {e}")

    return model


# ---------------------------------------------------------------------------
#  Metadata
# ---------------------------------------------------------------------------

def _parse_metadata(doc: DocumentObject) -> DocumentMetadata:
    """Parse document metadata (core properties)."""
    props = doc.core_properties
    return DocumentMetadata(
        title=props.title,
        author=props.author,
        subject=props.subject,
        created=str(props.created) if props.created else None,
        modified=str(props.modified) if props.modified else None,
        category=props.category,
    )


# ---------------------------------------------------------------------------
#  Page Setup
# ---------------------------------------------------------------------------

def _parse_page_setup(doc: DocumentObject) -> PageSetup:
    """Parse full page setup from document section."""
    if not doc.sections:
        return PageSetup()

    section = doc.sections[0]

    return PageSetup(
        paper_width_mm=_safe_mm(section.page_width, 210),
        paper_height_mm=_safe_mm(section.page_height, 297),
        # 改动11：fallback 值与 _common.yaml 页边距同步（单位排版规范 2.8/2.8/2.7/2.7cm）
        margin_top_mm=_safe_mm(section.top_margin, 28),
        margin_bottom_mm=_safe_mm(section.bottom_margin, 28),
        margin_left_mm=_safe_mm(section.left_margin, 27),
        margin_right_mm=_safe_mm(section.right_margin, 27),
        orientation="landscape" if section.orientation == 1 else "portrait",
        header_distance_cm=_safe_cm(section.header_distance),
        footer_distance_cm=_safe_cm(section.footer_distance),
    )


def _safe_cm(value):
    """页眉/页脚距页边界（cm）。取值缺失或异常返回 None，供检查器跳过判定。"""
    try:
        if value is None:
            return None
        cm = value.cm
        if 0 <= cm <= 10:
            return round(cm, 2)
    except Exception as e:
        logger.warning(f"页眉页脚距解析失败: {e}")
    return None


def _safe_mm(value, default: float) -> float:
    """Safely convert a docx length to millimeters."""
    try:
        if value is not None:
            mm = value.mm
            if 10 <= mm <= 1000:
                return round(mm, 2)
    except Exception as e:
        logger.warning(f"长度转毫米失败: {e}")
    return default


# ---------------------------------------------------------------------------
#  Headers / Footers
# ---------------------------------------------------------------------------

def _parse_headers_footers(doc: DocumentObject, hf_type: str, style_ctx=None) -> list[HeaderFooter]:
    """Parse headers or footers from all sections, including page number detection."""
    result = []
    for sec_idx, section in enumerate(doc.sections):
        target = section.header if hf_type == "header" else section.footer
        if target is None:
            continue

        # Build text from all paragraphs
        texts = []
        paras = []
        has_page_num = False
        for p_idx, para in enumerate(target.paragraphs):
            if para.text.strip():
                texts.append(para.text)
            # P2-10 修复：页眉/页脚段落索引用高位偏移（100000+p_idx），
            # 避免与正文段落索引（0..N）冲突导致下游锚定/批注错位
            paras.append(_parse_paragraph(para, 100000 + p_idx, style_ctx))
            # 检测页码域代码（通过XML层）
            if _paragraph_has_page_field(para):
                has_page_num = True

        result.append(HeaderFooter(
            section_index=sec_idx,
            type=hf_type,
            text="\n".join(texts),
            paragraphs=paras,
            has_page_number=has_page_num,
        ))

    return result


def _paragraph_has_page_field(para) -> bool:
    """
    检测段落是否包含 Word 页码域代码（PAGE field）。
    通过解析 XML 层的 w:fldSimple 或 w:fldChar/w:instrText 元素判断。
    """
    try:
        nsmap = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
        xml = para._element

        # 方式1: 简单域 <w:fldSimple w:instr=" PAGE ">
        for fld_simple in xml.findall('.//w:fldSimple', nsmap):
            instr = fld_simple.get('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}instr', '')
            if re.search(r'(?<![A-Z])PAGE(?![A-Z])', instr.upper()):
                return True

        # 方式2: 复杂域 <w:instrText> PAGE </w:instrText>
        for instr_text in xml.findall('.//w:instrText', nsmap):
            if instr_text.text and re.search(r'(?<![A-Z])PAGE(?![A-Z])', instr_text.text.upper()):
                return True

    except Exception as e:
        logger.warning(f"页码域检测失败: {e}")
    return False


# ---------------------------------------------------------------------------
#  Paragraph
# ---------------------------------------------------------------------------

def _parse_paragraph(para, index: int, style_ctx=None) -> Paragraph:
    """Parse a single paragraph with full format preservation."""
    # v2.21：pPr 只定位一次，供样式查表 / 段格式 / 分页三处复用
    _p = getattr(para, "_p", None)
    ppr = _p.find(_W_PPR) if _p is not None else None

    # 样式信息（v2.20：走样式索引，避免两次 O(样式数) 的 para.style 查找）
    _style = _fast_para_style(para, ppr, style_ctx)
    style_name = _style.name if _style is not None else None
    is_heading = False
    heading_level = None

    if style_name:
        style_lower = style_name.lower()
        if style_lower.startswith('heading') or style_name.startswith('标题') or style_name.startswith('Heading'):
            is_heading = True
            # 提取层级：只在确认是 heading 样式时才提取数字
            for i in range(9, 0, -1):
                if f'heading {i}' in style_lower or f'heading{i}' in style_lower:
                    heading_level = i
                    break
            if heading_level is None:
                heading_level = 1

    # 段落文本只取一次（python-docx 的 para.text 每次都遍历全部 run 重建字符串，
    # 原实现每段要取 3~4 次，大文档下占总解析时间约 20%）
    # v2.21：改为自己按 document order 聚合，并把每个 run 的文本留在 run_texts 里，
    # 供 parse_run 复用 —— 否则同一段文本会被 para.text 与 run.text 各算一遍。
    run_texts: dict = {}
    para_text = paragraph_text(_p, run_texts) if _p is not None else para.text

    # 段落格式
    para_format = parse_paragraph_format(para, ppr)

    # Run 格式
    runs = []
    for run_idx, run in enumerate(para.runs):
        parsed_run = parse_run(run, run_idx, text=run_texts.get(getattr(run, "_r", None)))
        runs.append(parsed_run)

    # 如果没有 run 但有文本，创建一个文本 run
    if not runs and para_text:
        runs.append(Run(
            text=para_text,
            index=0,
            format=RunFormat(),
        ))

    # ---- 段落样式 fallback：当 run 没有直接格式时，从段落样式读取 ----
    _apply_style_fallback(para, runs, para_format, style=_style, style_ctx=style_ctx)

    # ---- 内容验证：Word 样式可能是错的 ----
    # 很多文档模板将正文误标为 Heading 3，需要验证内容是否真的像标题
    if is_heading and heading_level and heading_level >= 2:
        text_stripped = para_text.strip()
        # 检查是否有标题内容信号
        has_content_signal = False
        if text_stripped:
            has_content_signal = bool(
                _H1_PATTERN.match(text_stripped) or
                _H2_PATTERN.match(text_stripped) or
                _H3_PATTERN.match(text_stripped) or
                _match_tech_heading(text_stripped) is not None
            )
        # 检查是否有标题格式信号（加粗或标题字体）
        has_format_signal = False
        for run in runs:
            if run.text.strip():
                font = (run.format.font_name or "").lower()
                if run.format.bold or "黑体" in font or "楷体" in font:
                    has_format_signal = True
                break
        # 既无内容信号也无格式信号 → 降级为正文
        if not has_content_signal and not has_format_signal:
            is_heading = False
            heading_level = None

    # ---- 中文公文启发式标题检测 ----
    # 无论 Word 样式是否识别为标题，都运行启发式检测。
    # 因为 Word 可能将"方正小标宋简体"标题误判为 Heading 1，
    # 而启发式可以将其正确识别为 heading_level=0（公文大标题）。
    if runs:
        heuristic_heading, heuristic_level = _detect_heading_heuristic(para_text, runs, para_format)
        if heuristic_heading:
            if not is_heading:
                # Word 样式未识别为标题，使用启发式结果
                is_heading = True
                heading_level = heuristic_level
            elif heuristic_level == 0 and heading_level != 0:
                # Word 样式识别为 heading_N，但启发式识别为公文大标题（level 0）
                # 公文大标题（方正小标宋简体 / ≥20pt 居中）优先级更高；
                # v2.19：仅"居中短文本"这一内容信号不足以压过 Word 标题级别，
                # 否则居中的小四 Heading 1（目录、附录A）会被当成大标题。
                _max_sz = max((r.format.font_size_pt or 0) for r in runs if r.text.strip()) if runs else 0
                _has_xbs = any("小标宋" in (r.format.font_name or "") for r in runs if r.text.strip())
                if _max_sz >= 20 or _has_xbs:
                    heading_level = 0

    # 段前分页（--- 附件分页标记）：读取 w:pageBreakBefore
    page_break = read_page_break(ppr)

    return Paragraph(
        text=para_text,
        index=index,
        style_name=style_name,
        is_heading=is_heading,
        heading_level=heading_level,
        format=para_format,
        runs=runs,
        page_break=page_break,
    )


# ---------------------------------------------------------------------------
#  Paragraph Role Assignment (段落角色标注)
# ---------------------------------------------------------------------------

# 日期模式
_DATE_RE = re.compile(r'^\d{4}年\d{1,2}月\d{1,2}日$')
_DATE_ALT_RE = re.compile(r'^\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2}$')

# 主送机关特征词
_RECIPIENT_KEYWORDS = [
    '各部门', '各科室', '各单位', '全体', '各有关', '各相关',
    '局', '办', '委', '厅', '处', '室', '院', '中心',
]

# 附件模式
_ATTACHMENT_RE = re.compile(r'^附件[：:]')

# 抄送模式
_CC_RE = re.compile(r'^抄送[：:]')

# 印发模式
_PRINT_RE = re.compile(r'^印发机关|^印发日期')

# v2.18：版头/版记/附件页识别
# 发文字号：X政发〔2026〕1号 / X办函【2026】12号 / X办函[2026]3号
# v2.19：技术文档封面的"文档编号：DEMO-ITS-S-001""版本号：V1.0"标注，
# 不属公文发文字号形态，此前被首个短段落规则当成"大标题"（14pt 左对齐被判字号/居中不符）
_COVER_NO_RE = re.compile(r'^(文档编号|文件编号|文档编码|版本号|密级)\s*[：:]', re.U)
# 封面底部编制信息（"编制单位：数据处理中心""编制日期：2026年6月1日"）
# 与公文成文日期同属"非标题、非正文"角色，统一标为 date 以免被按大标题/正文比对
_COVER_META_RE = re.compile(r'^(编制单位|编制日期|编制人|审核人|批准人|批准日期|版本)\s*[：:]', re.U)
_DOC_NUMBER_RE = re.compile(
    # 发文字号可含字母前缀（XX〔2026〕1号、GW〔2026〕5号）；上行文时与签发人**同行**排布
    # （"XX〔2026〕1号\t签发人：张三"），此前这两点都不匹配，整段被当正文套用缩进/对齐
    # v2.36.1：号序允许占位符（XX/××/×/〇/○）——红头注入占位文号"筹办函〔2026〕XX号"
    # 此前不匹配，被误判为公文大标题（CHK-C007/C008 P0 误报）。
    r'^[A-Za-z\u4e00-\u9fff]{1,14}\s*〔\d{4}〕\s*[\dXX×x〇○]{1,6}\s*号'
    r'(?:[\s\u3000]*签发人[\s\u3000]*[：:][\s\u3000]*\S{1,10})?$'
    r'|^[A-Za-z\u4e00-\u9fff]{1,14}\s*[\[【（(]\d{4}[\]】）)]\s*[\dXX×x〇○]{1,6}\s*号'
    r'(?:[\s\u3000]*签发人[\s\u3000]*[：:][\s\u3000]*\S{1,10})?$')
# 红头常用红色（发文机关标志）
_RED_COLORS = {'FF0000', 'E00000', 'C00000', 'CC0000', 'FF3333', 'D9001B', 'E60012', 'FF0033', 'F00'}
# 机关名后缀（配合大字号判定发文机关标志）
_ORG_SUFFIX_RE = re.compile(r'(办公室|委员会|人民政府|办公厅|指挥部|管理局|厅|局)$')
# 版记印发行："XX办公室  2025年12月1日印" / "XX办公室\t2026年12月1日印发"
# 实务中"印"与"印发"两种写法都常见（工具自身注入的就是"印发"），此前只认"印"
_IMPRINT_LINE_RE = re.compile(r'^.{2,40}[\s\u3000]+\d{4}年\d{1,2}月\d{1,2}日印(?:发)?$')
# 附件页标识："附 件"/"附件1"/"附件："（v2.36.2 支持编号与冒号变体——
# md2docx 生成端把附件页标题拆为黑体标识行"附件N"+名称行，此前该行
# 不被识别为 attachment_label，被段落类型修复套成正文 justify）
_ATTACHMENT_LABEL_RE = re.compile(r'^附\s*件\d*[：:]?$')
# 附注："（联系人：张三，联系电话：138…）"
_CONTACT_NOTE_RE = re.compile(r'^[\(（]\s*(联系人|联系电话|联\s*系\s*人)[:：][\s\S]{2,120}[\)）]$')
# 表注："注：……"
_NOTE_RE = re.compile(r'^(注|说明|备注|填表说明)\s*[:：]')


# ---------------------------------------------------------------------------
#  Paragraph Format
# ---------------------------------------------------------------------------

# 已迁移至 parser_format.py


# ---------------------------------------------------------------------------
#  Table
# ---------------------------------------------------------------------------

def _read_tc_props(tc):
    """读单元格属性（一次定位 tcPr，直读 gridSpan / vMerge / shd / vAlign）。

    返回 (grid_span, vmerge, fill, valign)：
      - grid_span: 横向合并跨度（w:gridSpan），缺省 1
      - vmerge: 'restart' / 'continue' / None
      - fill: 底纹色值（w:shd/@w:fill）
      - valign: 垂直对齐（w:vAlign/@w:val）
    """
    span, vmerge, fill, valign = 1, None, None, None
    tcpr = tc.find(_W_TCPR)
    if tcpr is None:
        return span, vmerge, fill, valign
    gs = tcpr.find(_W_GRIDSPAN)
    if gs is not None:
        try:
            span = max(1, int(gs.get(_W_VAL) or 1))
        except (TypeError, ValueError):
            span = 1
    vm = tcpr.find(_W_VMERGE)
    if vm is not None:
        # 无 w:val 或 val="continue" 均为「续接上一行」，仅 restart 为新起
        vmerge = "restart" if (vm.get(_W_VAL) or "continue").lower() == "restart" else "continue"
    shd = tcpr.find(_W_SHD)
    if shd is not None:
        fill = shd.get(_W_FILL) or None
    va = tcpr.find(_W_VALIGN)
    if va is not None:
        valign = va.get(_W_VAL) or None
    return span, vmerge, fill, valign


def _parse_table(table, index: int, style_ctx=None) -> Table:
    """Parse a table with cell-level paragraph preservation.

    v2.21 性能：原实现用 `row.cells` + `cell.text` 遍历，两者都极其昂贵——
      - `row.cells` 每个行都重建整张网格（要回溯上方的 vMerge 单元格），
      - `cell.text` 又遍历一遍单元格内全部 run 重建字符串。
    300 页样例实测这两项合计 3.2s（占表格解析 44%），而对同一批表格直接读
    `w:tr`/`w:tc` 只需 0.01s。改为 XML 直读后：
      - 横向合并（gridSpan）：单元格只输出一次，col 取其起始网格列（与 row.cells 去重结果一致）
      - 纵向合并（vMerge）：续接单元格不再输出（等价于原实现的「同一 XML 元素只取一次」）
      - text 由已解析的段落文本拼接，不再二次遍历 run（与原 cell.text 的 "\\n" 语义一致）
    """
    from docx.table import _Cell
    _qn = qn

    cells = []
    trs = table._tbl.findall(_W_TR)
    for row_idx, tr in enumerate(trs):
        col_idx = 0
        for tc in tr.findall(_W_TC):
            span, vmerge, cell_fill, cell_valign = _read_tc_props(tc)
            if vmerge == "continue":
                # 纵向合并的续接格：内容在前一行的起止格中，跳过（原实现被 seen_cells 去重）
                col_idx += span
                continue
            cell = _Cell(tc, table)
            cell_paras = [_parse_paragraph(p, p_idx, style_ctx) for p_idx, p in enumerate(cell.paragraphs)]
            cells.append(TableCell(
                text="\n".join(p.text for p in cell_paras),
                row=row_idx,
                col=col_idx,
                paragraphs=cell_paras,
                fill=cell_fill,
                valign=cell_valign,
            ))
            col_idx += span

    # V2.3：单元格边距（w:tblCellMar，twips）——供表格样式检测/修复
    cell_margin = None
    border = None
    width_pct = None
    alignment = None
    _tblPr = table._tbl.tblPr
    if _tblPr is not None:
        _cm = _tblPr.find(_W_TBLCELLMAR)
        if _cm is not None:
            cell_margin = {}
            for _edge in ('top', 'left', 'bottom', 'right'):
                _el = _cm.find(_qn('w:' + _edge))
                if _el is not None:
                    cell_margin[_edge] = int(_el.get(_W_W, 0) or 0)
        # v2.18：表线（取上边线为代表值，并记录六边是否一致）
        _tb = _tblPr.find(_W_TBLBORDERS)
        if _tb is not None:
            _edges = {}
            for _edge in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
                _el = _tb.find(_qn('w:' + _edge))
                if _el is not None:
                    _edges[_edge] = (_el.get(_W_VAL) or 'nil',
                                     int(_el.get(_W_SZ) or 0),
                                     (_el.get(_W_COLOR) or 'auto').upper())
            if 'top' in _edges:
                border = {'val': _edges['top'][0], 'sz': _edges['top'][1], 'color': _edges['top'][2]}
                border['uniform'] = len(set(_edges.values())) == 1 and len(_edges) == 6
        # v2.18：表宽百分比 / 表格对齐
        _tw = _tblPr.find(_W_TBLW)
        if _tw is not None and (_tw.get(_W_TYPE) or '').lower() == 'pct':
            try:
                width_pct = round(int(_tw.get(_W_W) or 0) / 50.0, 1)
            except ValueError:
                width_pct = None
        _jc = _tblPr.find(_W_JC)
        if _jc is not None:
            alignment = _jc.get(_W_VAL) or None

    # v2.18：首行是否重复表头（w:tblHeader）
    header_repeat = None
    if trs:
        _trPr = trs[0].find(_W_TRPR)
        if _trPr is not None and _trPr.find(_W_TBLHEADER) is not None:
            header_repeat = True
    # v2.18：单元格主流垂直对齐
    _vc = [c.valign for c in cells if c.valign]
    valign = max(set(_vc), key=_vc.count) if _vc else None

    # 网格列数：等价于 len(table.columns)，但不构造 _Column 对象
    cols = 0
    if trs:
        try:
            cols = len(table._tbl.tblGrid.gridCol_lst)
        except Exception:
            cols = 0

    return Table(
        index=index,
        rows=len(trs),
        cols=cols,
        cells=cells,
        cell_margin=cell_margin,
        border=border,
        header_repeat=header_repeat,
        valign=valign,
        width_pct=width_pct,
        alignment=alignment,
    )

# 已迁移至 parser_format.py

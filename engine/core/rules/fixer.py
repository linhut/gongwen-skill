# This file is part of the Official Document AI Assistant.
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""
Rule-based fixer: interprets YAML fix_rules and delegates to DocumentModifier.

职责：只负责解析 YAML 规则，翻译为 modifier 的函数调用。
不直接修改 DocumentModel 的任何属性。

流程：
  YAML fix_rules → apply_fixes() → modifier.*() → DocumentModel
"""
from __future__ import annotations
import copy
import re
from typing import Any, cast

from engine.core.document.models import DocumentModel
from engine.core.document.modifier import (
    modify_font, modify_size, modify_alignment, modify_line_spacing,
    modify_first_line_indent, modify_right_indent, modify_margins, modify_bold,
    modify_paper_size,  # V2.3：纸张尺寸修复（FIX-C054）
    modify_page_distance,  # v2.36.1：页眉/页脚距修复（FIX-C064/C065）
    modify_letterhead_border_gap,  # v2.38.0：红头分隔线间距修复（FIX-C066）
    remove_extra_spaces, remove_extra_blank_lines,
    normalize_punctuation, normalize_heading_content,
    convert_markdown, fix_bold_range,
    unify_text_color,  # 颜色统一：正文区文字统一为黑色
    _parse_pt_value, _parse_indent_value,
)
from engine.utils.logger import logger


# Map YAML action names to modifier functions
# P3-13：统一参数命名为 (model, target, value, _rules)，消除 _target/_value 混用
def _indent_args(value, rules=None):
    """首行缩进参数：'2em' 按规则里的正文字号折算（技术文档 10.5pt / 公文 16pt）。"""
    from engine.utils.parse import em_base_pt
    return value, em_base_pt(rules)


def _apply_first_line_indent(model, target, value, rules=None):
    """v2.36.2：首行缩进修复——附件说明段（target=attachment）特判悬挂对齐。

    首行"附件：1.xxx"左空二字（firstLine 2em）；续行"2.xxx"编号行改为
    左缩进 5em（左空二字 + "附件："宽度），使"2."与"1."纵向对齐（GB/T 9704
    回行规则）。其他 target 维持原 firstLine 修复行为。
    """
    if target != 'attachment':
        modify_first_line_indent(
            model, target, _parse_indent_value(*_indent_args(value, rules)))
        return
    from engine.utils.parse import em_base_pt
    em = em_base_pt(rules) or 16.0
    for para in model.paragraphs:
        if (getattr(para, 'role', '') or '') != 'attachment':
            continue
        t = (para.text or '').strip()
        if para.format is None:
            from engine.core.document.models import ParagraphFormat
            para.format = ParagraphFormat()
        if re.match(r'^\d+[.、]', t):
            # 续行：左缩进 5em、无首行缩进（悬挂对齐）
            para.format.left_indent_pt = 5.0 * em
            para.format.first_line_indent_pt = 0
        else:
            # 首行：左空二字
            para.format.first_line_indent_pt = 2.0 * em
            para.format.left_indent_pt = 0


def _page_distance_from_rules(rules, which: str, value):
    """v2.38.0：页眉/页脚距修复取值——优先当前文种合并后 page_setup，其次规则 value。

    此前 FIX-C064/FIX-C065 的 value 硬编码 1.5 / 2.3cm，对讲话稿（页脚距 1.75cm）、
    主持词（页眉距 1.27cm、页脚距 2.5cm）等文种会"修复成错值"。改为读文种自己的配置：
    speech/host_speech 等文种 yaml 里声明的 page_setup 与通用值不同，必须尊重。
    """
    from engine.utils.parse import parse_mm
    key = "header_distance" if which == "header" else "footer_distance"
    ps = (rules or {}).get("page_setup") or {}
    raw = ps.get(key)
    if raw:
        mm = parse_mm(raw)
        if mm:
            return mm / 10.0
    # 兜底：规则 value 显式给出（兼容自定义规则）；再兜底通用国标值
    if isinstance(value, dict):
        v = value.get("%s_cm" % which)
        if v is not None:
            return v
    elif value is not None:
        return value
    return 1.5 if which == "header" else 2.3


def _spacing_args(value):
    """行距修复参数：'1.5倍' → (24.0, 'multiple')；'30pt' → (30.0, 'exact')。

    v2.19：技术文档规范用"1.5 倍行距"，规则里可直接写 "1.5倍"，此处自动换算为
    倍数规则（模型内以 16pt/倍表示，与解析器一致）。
    """
    from engine.utils.parse import parse_line_spacing
    pt, rule = parse_line_spacing(value)
    return pt, rule


_ACTION_MAP = {
    "set_font": lambda model, target, value, _rules: modify_font(model, target, value),
    "set_size": lambda model, target, value, _rules: modify_size(model, target, _parse_pt_value(value)),
    "set_size_dynamic": lambda model, target, value, _rules: _apply_dynamic_size(
        model, target, _rules),
    "set_bold": lambda model, target, value, _rules: modify_bold(model, target, bool(value)),
    "set_alignment": lambda model, target, value, _rules: modify_alignment(model, target, str(value)),
    "set_align": lambda model, target, value, _rules: modify_alignment(model, target, str(value)),
    "set_line_spacing": lambda model, target, value, _rules: modify_line_spacing(
        model, target, *_spacing_args(value)
    ),
    "set_line_spacing_multiple": lambda model, target, value, _rules: modify_line_spacing(
        model, target, _parse_pt_value(value), spacing_rule="multiple"
    ),
    "set_first_line_indent": lambda model, target, value, _rules: _apply_first_line_indent(
        model, target, value, _rules
    ),
    "set_indent": lambda model, target, value, _rules: modify_first_line_indent(
        model, target, _parse_indent_value(*_indent_args(value, _rules))
    ),
    "set_margins": lambda model, target, value, _rules: modify_margins(model, value),
    "set_page_margins": lambda model, target, value, _rules: modify_margins(model, value),
    "set_paper_size": lambda model, target, value, _rules: modify_paper_size(
        model,
        width_mm=value.get("width_mm") if isinstance(value, dict) else None,
        height_mm=value.get("height_mm") if isinstance(value, dict) else None,
    ),
    "set_table_style": lambda model, target, value, _rules: _apply_table_style(model, value),
    "set_page_distance": lambda model, target, value, _rules: modify_page_distance(
        model,
        header_cm=value.get("header_cm") if isinstance(value, dict) else None,
        footer_cm=value.get("footer_cm") if isinstance(value, dict) else None,
    ),
    # v2.36.1：单项动作。fix_rules 按 (target, action) 去重，页眉/页脚若共用同一 action
    # 会在合并时互相覆盖，故拆成两个 action。
    # v2.38.0：改为按"当前文种合并后的 page_setup"取值——此前硬编码 1.5/2.3cm，
    # 会把讲话稿(1.75cm)、主持词(1.27/2.5cm)等文种专属页脚距强行改回通用值。
    "set_header_distance": lambda model, target, value, _rules: modify_page_distance(
        model, header_cm=_page_distance_from_rules(_rules, "header", value)),
    "set_footer_distance": lambda model, target, value, _rules: modify_page_distance(
        model, footer_cm=_page_distance_from_rules(_rules, "footer", value)),
    # v2.38.0：红头分隔线到正文标题间距（CHK-C066）。未用红头的文档无该段，动作直接返回。
    "set_letterhead_border_gap": lambda model, target, value, _rules: modify_letterhead_border_gap(
        model, gap_mm=value.get("gap_mm") if isinstance(value, dict) else value),
    "remove_extra_spaces": lambda model, target, value, _rules: remove_extra_spaces(model),
    "remove_extra_blank_lines": lambda model, target, value, _rules: remove_extra_blank_lines(
        model,
        mode=value.get("mode", "delete_single") if isinstance(value, dict) else "delete_single",
        protected_roles=set(value.get("protected_roles", [])) if isinstance(
            value, dict) and value.get("protected_roles") else None,
    ),
    "strip_markdown": lambda model, target, value, _rules: convert_markdown(model, _rules),
    "convert_markdown": lambda model, target, value, _rules: convert_markdown(model, _rules),
    "fix_bold_range": lambda model, target, value, _rules: fix_bold_range(
        model, doc_type=(_rules.get('_doc_type') if isinstance(_rules, dict) else None)
    ),
    "normalize_punctuation": lambda model, target, value, _rules: normalize_punctuation(model),
    "normalize_headings": lambda model, target, value, _rules: normalize_heading_content(model),
    "set_page_number": lambda model, target, value, _rules: _apply_page_number(model, target, value),
    "fix_paragraph_type": lambda model, target, value, _rules: _apply_fix_paragraph_type(
        model, target, value, _rules),
    # 颜色统一：正文区文字统一为黑色（跳过 annotation 标注段）
    "set_color": lambda model, target, value, _rules: unify_text_color(model, str(value)),
    "unify_color": lambda model, target, value, _rules: unify_text_color(model, str(value)),
}

_LAST_FIX_STATS: dict[str, Any] = {}


def get_last_fix_stats() -> dict[str, Any]:
    """返回最近一次规则修复的真实结果（按模型是否实际变化计数）。"""
    return copy.deepcopy(_LAST_FIX_STATS)


# B-04（方案七）：规则执行顺序依赖——FIX-C031（fix_bold_range）必须在
# FIX-C041~C044（段落类型格式修正）之后执行，否则会对导语/过渡段做无意义的
# 中间态修复（先加粗再取消），产生冗余操作与隐性依赖。
_RULE_DEPENDENCIES: dict[str, list[str]] = {
    "FIX-C031": ["FIX-C041", "FIX-C042", "FIX-C043", "FIX-C044"],
}


def _reorder_by_dependencies(fix_rules: list[dict]) -> list[dict]:
    """按依赖声明重排规则顺序：依赖者（如 FIX-C031）排在被依赖者（FIX-C041~C044）之后。

    采用稳定排序思路：对每条规则，若它声明的依赖项也出现在列表中，
    则确保它排在最后一个依赖项之后。
    """
    rule_ids = [r.get("id") for r in fix_rules]
    ordered: list[dict] = []
    placed: set[str] = set()

    def _place(rule: dict) -> None:
        # YAML 规则 id 按契约是字符串；cast 仅收窄静态类型，不改变运行时行为。
        rid = cast(str, rule.get("id"))
        if rid in placed:
            return
        deps = _RULE_DEPENDENCIES.get(rid, [])
        # 先放置尚未放置的依赖项
        for dep in deps:
            if dep in rule_ids and dep not in placed:
                for r in fix_rules:
                    if r.get("id") == dep:
                        _place(r)
                        break
        ordered.append(rule)
        placed.add(rid)

    for rule in fix_rules:
        _place(rule)
    return ordered


def apply_fixes(model: DocumentModel, rules: dict[str, Any], selected_rule_ids: list[str] | None = None,
                doc_type: str | None = None) -> DocumentModel:
    """
    Apply fix_rules from the rule set to the document model.

    This is the entry point called by RuleEngine.check_and_fix().
    It interprets each YAML fix rule and delegates to DocumentModifier.

    Args:
        model: The document model to fix (will be deep-copied)
        rules: Merged rule dictionary (common + type-specific)
        selected_rule_ids: If provided, only apply rules with these IDs.
                          If None, apply all rules.
        doc_type: 公文类型（B-01 方案二：供 fix_bold_range 等文种感知规则使用）

    Returns:
        A new DocumentModel with fixes applied
    """
    # B-01（方案二）：将 doc_type 注入 rules 上下文（浅拷贝，不污染规则缓存），
    # 供 fix_bold_range 等文种感知规则读取
    if doc_type is not None:
        rules = dict(rules)
        rules['_doc_type'] = doc_type
    fixed = copy.deepcopy(model)
    fix_rules = rules.get("fix_rules", [])

    # 如果指定了规则ID列表，只应用匹配的规则
    if selected_rule_ids is not None:
        selected_set = set(selected_rule_ids)
        available_ids = {r.get("id") for r in fix_rules if r.get("id")}
        unknown_ids = sorted(selected_set - available_ids)
        if unknown_ids:
            raise ValueError(f"未知修复规则 ID: {', '.join(unknown_ids)}")
        fix_rules = [r for r in fix_rules if r.get("id") in selected_set]
        logger.info(
            f"Applying {len(fix_rules)} of {len(rules.get('fix_rules', []))} fix rules "
            f"(selected: {len(selected_set)} IDs)")
    else:
        logger.info(f"Applying {len(fix_rules)} fix rules")

    # B-04（方案七）：按依赖声明重排——确保 FIX-C031 在 FIX-C041~C044 之后执行
    fix_rules = _reorder_by_dependencies(fix_rules)

    applied = 0
    skipped = 0
    errors = 0
    applied_ids: list[str] = []
    skipped_ids: list[str] = []
    error_ids: list[str] = []
    for rule in fix_rules:
        rule_id = rule.get("id", "?")
        action = rule.get("action", "")
        target = rule.get("target", "")
        value = rule.get("value")

        handler = _ACTION_MAP.get(action)
        if not handler:
            logger.warning(f"Unknown fix action: {action} (rule {rule_id})")
            skipped += 1
            skipped_ids.append(rule_id)
            continue

        # 需要 value 的动作（排除 remove_* 和 normalize_* 类动作）
        if value is None and action not in (
            "remove_extra_spaces", "remove_extra_blank_lines",
            "normalize_punctuation", "normalize_headings",
            "strip_markdown", "convert_markdown",
            "fix_bold_range",  # fix_bold_range 不需要 value 参数
        ):
            logger.warning(f"Fix rule {rule_id} missing required 'value' field, skipping")
            skipped += 1
            skipped_ids.append(rule_id)
            continue

        try:
            # 单条规则在隔离副本上执行：异常不留下半修复状态，且只有模型实际变化
            # 才算 applied。此前 handler 返回即 +1，导致 CLI fixed 虚高。
            candidate = copy.deepcopy(fixed)
            handler(candidate, target, value, rules)
            if candidate == fixed:
                skipped += 1
                skipped_ids.append(rule_id)
                logger.debug(f"Fix rule {rule_id} ({action}) made no changes")
            else:
                fixed = candidate
                applied += 1
                applied_ids.append(rule_id)
        except Exception as e:
            logger.error(f"Fix rule {rule_id} ({action}) failed: {e}")
            errors += 1
            error_ids.append(rule_id)

    global _LAST_FIX_STATS
    _LAST_FIX_STATS = {
        "applied": applied, "skipped": skipped, "errors": errors,
        "applied_ids": applied_ids, "skipped_ids": skipped_ids, "error_ids": error_ids,
    }
    logger.info(f"Fixes applied: {applied} changed, {skipped} skipped, {errors} errors")
    return fixed


def _apply_dynamic_size(model: DocumentModel, target: str, rules: dict[str, Any]) -> None:
    """座签按文字长度应用 font_size_table；长度超出表时取最大长度档。"""
    size_table = rules.get("font_size_table")
    if not isinstance(size_table, dict) or not size_table:
        raise ValueError("set_size_dynamic 缺少 font_size_table")
    normalized = {int(length): float(str(size).replace("pt", ""))
                  for length, size in size_table.items()}
    if target not in ("doc_title", "title"):
        raise ValueError(f"set_size_dynamic 不支持 target={target!r}")
    for para in model.paragraphs:
        if para.role != "title" and not (para.is_heading and para.heading_level == 0):
            continue
        length = max(1, len("".join((para.text or "").split())))
        size = normalized.get(length, normalized[max(normalized)])
        for run in para.runs:
            if run.text:
                run.format.font_size_pt = size


def _apply_page_number(model: DocumentModel, target: str, value: dict) -> None:
    """
    Apply page number formatting to the document footer.

    value format:
        {
            "font": "宋体",
            "size": "14pt",
            "alignment": "center",
            "format": "- {PAGE} -"
        }
    """
    if not isinstance(value, dict):
        logger.warning(f"set_page_number: value must be a dict, got {type(value)}")
        return

    font = value.get("font", "宋体")
    size_pt = _parse_pt_value(value.get("size", "14pt"))
    alignment = value.get("alignment", "center")
    fmt = value.get("format", "{PAGE}")

    # 更新页脚段落：设置字体、对齐，并将文本替换为页码格式
    #
    # ⚠️ 只写「该有页码的节」：多节长文档（封面 / 修订记录 / 目录 / 正文 各一节）里
    #    封面与目录的页脚是**故意留空**的，若无差别地给所有节写页码，
    #    等于给封面也印上"- 1 -"（v2.21.1 修复）。
    #    判据：已有内容（含已有页码域）的页脚照写；全都为空时才全写（普通公文单节的情形）。
    def _has_content(f) -> bool:
        return bool((f.text or "").strip()) or any((p.text or "").strip() for p in f.paragraphs)

    targets = [f for f in model.footers if _has_content(f)] or list(model.footers)
    for footer in targets:
        for para in footer.paragraphs:
            # Set alignment
            para.format.alignment = alignment
            # Set font on each run
            for run in para.runs:
                run.format.font_name = font
                run.format.font_size_pt = size_pt
            # 【关键】将段落文本替换为页码格式（含 {PAGE} 占位符）
            # 这样 _add_page_number_field 才能在生成时识别并写入域代码
            para.text = fmt
            if para.runs:
                para.runs[0].text = fmt
        # Mark as having page number
        footer.has_page_number = True

    # 如果没有 footer 段落，创建一个新的
    if not model.footers:
        from engine.core.document.models import HeaderFooter, Paragraph, ParagraphFormat, Run, RunFormat
        hf = HeaderFooter(
            section_index=0,
            type="footer",
            text=fmt,
            has_page_number=True,
            paragraphs=[
                Paragraph(
                    index=0,
                    text=fmt,
                    runs=[Run(index=0, text=fmt, format=RunFormat(
                        font_name=font, font_size_pt=size_pt,
                    ))],
                    # P2-24 修复：用正常 import 替代 __import__ hack
                    format=ParagraphFormat(alignment=alignment),
                )
            ],
        )
        model.footers.append(hf)


def _notes_in_signature_area(model: DocumentModel, date_idx: int):
    """成文日期之后的 notes 段（落款区附注）——仅这些段套居中无缩进。"""
    for p in model.paragraphs:
        if (getattr(p, 'role', None) == 'notes'
                and getattr(p, 'index', -1) > date_idx):
            yield p


def _apply_fix_paragraph_type(model: DocumentModel, target: str, value: Any,
                              rules: dict | None = None) -> None:
    """
    Apply paragraph-type-specific format fixes (N1: FIX-C041~C044 等规则).

    value format (dict):
        {
            "alignment": "left|center|right|justify",
            "bold": true|false,
            "font": "仿宋_GB2312",
            "size": "18pt",
            "first_line_indent": "0" | "2em" | "28pt",
        }
    依次调用已有 modifier 函数，仅设置 value 中出现的字段。
    """
    if not isinstance(value, dict):
        logger.warning(f"fix_paragraph_type: value must be a dict, got {type(value)}")
        return

    # v2.36.2：附注（联系人段）位置由草稿决定——仅落在成文日期之后（落款区）
    # 才套居中无缩进；正文尾部的联系人段保持正文格式（正式发文实测两种排法）
    if target == 'notes':
        date_idx = next((i for i, p in enumerate(model.paragraphs)
                         if getattr(p, 'role', None) == 'date'), None)
        if date_idx is None:
            return
        _sel = [p for p in _notes_in_signature_area(model, date_idx)]
    else:
        _sel = []

    if value.get("alignment"):
        if target == 'notes':
            for p in _sel:
                if p.format is None:
                    from engine.core.document.models import ParagraphFormat
                    p.format = ParagraphFormat()
                p.format.alignment = str(value["alignment"])
                p.format.first_line_indent_pt = 0
                p.format.left_indent_pt = 0
        else:
            modify_alignment(model, target, str(value["alignment"]))
    if value.get("bold") is not None and target != 'notes':
        modify_bold(model, target, bool(value["bold"]))
    if value.get("font") and target != 'notes':
        modify_font(model, target, str(value["font"]))
    if value.get("size") and target != 'notes':
        modify_size(model, target, _parse_pt_value(value["size"]))
    if value.get("first_line_indent") is not None and target != 'notes':
        modify_first_line_indent(
            model, target, _parse_indent_value(*_indent_args(value["first_line_indent"], rules)))
    # v2.36.1：右缩进（署名"右空二字"，值支持 "2em" / "32pt" / 数字em）
    if value.get("right_indent") is not None:
        from engine.utils.parse import em_base_pt
        modify_right_indent(model, target,
                            _parse_indent_value(value["right_indent"], em_base_pt(rules)))


def _apply_table_style(model: DocumentModel, value: Any) -> None:
    """应用表格具体样式（V2.3，供 FIX-C055 set_table_style）。

    value 格式（dict）：
        {
            "header": {"font": "黑体", "size": "12pt", "bold": true,
                       "align": "center", "fill": none},
            "body":   {"font": "仿宋_GB2312", "size": "12pt", "align": "left"},
            "cell_margin": {"top": 0, "left": 80, "bottom": 0, "right": 80},
        }
    对 model 中所有表格的表头行（row==0）/数据行应用样式，并设置 cell.fill 与
    table.cell_margin；随后由 generator（_generator_helpers）写出到 docx。
    数字单元格按智能对齐右对齐（与 _smart_align_cell 一致）。
    """
    import re as _re
    if not isinstance(value, dict) or not model.tables:
        return
    header = value.get("header") or {}
    body = value.get("body") or {}
    margin = value.get("cell_margin")
    border_cfg = value.get("border") or {}
    valign = value.get("valign")
    header_repeat = value.get("header_repeat")
    width_pct = value.get("width_pct")
    _num_re = _re.compile(r'^[\d.,%‰]+$')

    # v2.18：表线配置 "0.5pt" → 八分之一磅整数（w:sz）
    border = None
    if border_cfg.get("val"):
        sz_pt = str(border_cfg.get("size", "0.5pt")).lower().replace("pt", "").strip()
        try:
            sz_eighth = int(round(float(sz_pt) * 8))
        except ValueError:
            sz_eighth = 4
        border = {"val": str(border_cfg["val"]), "sz": sz_eighth,
                  "color": str(border_cfg.get("color", "000000")).lstrip("#").upper()}
    header_fill = header.get("fill")
    header_fill = None if str(header_fill).strip().lower() in ("", "none", "auto") else header_fill

    for table in model.tables:
        if isinstance(margin, dict) and margin:
            base = dict(table.cell_margin or {})
            base.update(margin)
            table.cell_margin = base
        if border is not None:
            table.border = dict(border)
        if valign:
            table.valign = str(valign)
        if header_repeat is not None:
            table.header_repeat = bool(header_repeat)
        if width_pct:
            table.width_pct = float(width_pct)
            table.alignment = table.alignment or "center"

        # v2.36.2：序号列集合——表头含"序号"的列整列居中；第一列同为序号列
        _seq_cols = set()
        for _c in table.cells:
            if _c.row == 0 and '序号' in (_c.text or ''):
                _seq_cols.add(_c.col)

        for cell in table.cells:
            is_header = cell.row == 0
            style = header if is_header else body
            if valign:
                cell.valign = str(valign)
            # 单元格段落 run 样式
            for p in cell.paragraphs:
                for run in p.runs:
                    if style.get("font"):
                        run.format.font_name = str(style["font"])
                    if style.get("size") is not None:
                        run.format.font_size_pt = float(str(style["size"]).replace("pt", ""))
                    if style.get("bold") is not None and is_header:
                        run.format.bold = bool(style["bold"])
                # 对齐：表头居中；序号列居中（v2.36.2，优先级最高）；数据行数字右对齐、其余按 body.align
                if is_header:
                    if header.get("align") and p.format is not None:
                        p.format.alignment = str(header["align"])
                elif cell.col == 0 or cell.col in _seq_cols:
                    if p.format is not None:
                        p.format.alignment = "center"
                elif body.get("align") and p.format is not None:
                    txt = (cell.text or "").strip()
                    if _num_re.match(txt):
                        p.format.alignment = "right"
                    else:
                        p.format.alignment = str(body["align"])
            # 表头底色：规则显式给出 fill（含 none）时以规则为准；none 表示清除已有底色
            if is_header and "fill" in header:
                cell.fill = header_fill

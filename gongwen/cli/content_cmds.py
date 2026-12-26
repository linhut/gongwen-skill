#!/usr/bin/env python3

# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
"""
gongwen.cli.content_cmds -- content optimization command.
Extracted from _legacy.py (tier-2 split).
"""
from __future__ import annotations
from gongwen.cli.style_helpers import (
    _validate_changes_schema,
    _extract_content_rules,
    _infer_paragraph_roles,
    _compute_style_scores,
    _merge_style_mapped,
    _validate_style,
    _load_style_prompt,
    default_style_for,
)
from gongwen.cli.helpers import (
    detect_doc_type as _detect_doc_type,
    build_output_name as _build_output_name,
    extract_dominant_style as _extract_dominant_style,
    safe_write_output,
)
import sys
import json
import logging
from pathlib import Path

_logger = logging.getLogger(__name__)

# 从 helpers 导入共享辅助函数

# 从 style_helpers 导入样式辅助函数


def _echo_progress(args, step: int, total: int, label: str, detail: str = "") -> None:
    """分步进度回显（--quiet / --json 时抑制中间步骤，保证 --json stdout 纯净）。"""
    if getattr(args, 'quiet', False) or getattr(args, 'json', False):
        return
    mark = "✅" if detail else "…"
    line = f"  [{step}/{total}] {label} ………………… {mark}"
    if detail:
        line += f" {detail}"
    print(line)


class _SimplePara:
    """路径B v2：轻量段落包装（供 structure_checker/focus_checker 使用，含 .text 属性）。"""
    __slots__ = ("text",)

    def __init__(self, text: str):
        self.text = text


def _precheck_norm(text: str) -> str:
    """预检文本归一化（与 engine/optimizer._normalize_text 语义一致）。"""
    text = (text or "").strip()
    text = text.replace('\u3000', ' ')
    text = text.replace('\xa0', ' ')
    import re as _re
    text = _re.sub(r'\s+', ' ', text)
    return text


def _precheck_changes(input_path: str, changes: list[dict], changes_src: str = "") -> dict:
    """O7：内置 changes 预检——逐段比对 changes.json 的 original_text 与原文段落。

    匹配判定与 engine/optimizer.create_diff_document 一致：
    精确子串 → 归一化子串 → 去空格子串，三级递进。

    返回结构化结果：{total, matched, mismatched, out_of_range, items:[...]}。
    """
    import difflib as _dfl
    from engine.core.document.parser import parse_docx

    model = parse_docx(input_path)
    paras = [p.text for p in model.paragraphs]
    n = len(paras)
    items: list[dict] = []
    matched = mismatched = out_of_range = 0

    for i, c in enumerate(changes):
        pi = c.get("paragraph_index", -1)
        orig = c.get("original_text", "") or ""
        if pi is None or not isinstance(pi, int) or pi < 0 or pi >= n:
            out_of_range += 1
            items.append({
                "change_index": i, "paragraph_index": pi, "status": "out_of_range",
                "original_text": orig, "para_text": "", "similarity": None,
                "detail": f"段落索引 {pi} 越界（原文共 {n} 段）",
            })
            continue
        para_text = paras[pi] or ""
        norm_orig = _precheck_norm(orig)
        norm_para = _precheck_norm(para_text)
        no_space_orig = orig.replace(' ', '')
        no_space_para = para_text.replace(' ', '')
        if (orig and orig in para_text) \
                or (norm_orig and norm_orig in norm_para) \
                or (no_space_orig and no_space_orig in no_space_para):
            matched += 1
            items.append({
                "change_index": i, "paragraph_index": pi, "status": "ok",
                "original_text": orig, "para_text": para_text, "similarity": 1.0,
            })
        else:
            mismatched += 1
            ratio = _dfl.SequenceMatcher(None, orig, para_text).ratio()
            items.append({
                "change_index": i, "paragraph_index": pi, "status": "mismatch",
                "original_text": orig, "para_text": para_text,
                "similarity": round(ratio, 4),
                "detail": f"相似度 {ratio:.1%}：changes 的 original_text 与第 {pi} 段文本不匹配",
            })

    return {
        "command": "optimize-content-precheck",
        "input": input_path,
        "changes": changes_src,
        "total": len(changes),
        "matched": matched,
        "mismatched": mismatched,
        "out_of_range": out_of_range,
        "items": items,
    }


def _run_comment_mode(args, changes, out_name):
    """O10 阶段：--comment-mode 批注模式（内联块机械抽取，行为不变）。"""
    if getattr(args, 'comment_mode', False):
        from engine.core.document.annotator import GongwenAnnotator, CommentSuggestion
        from engine.core.document.reviewer_comments import resolve_role

        # P1 修复：comment_mode 路径共用 resolve_role（category 优先，角色真正区分）
        suggestions = []
        for c in changes:
            category, author = resolve_role(c)
            reason = c.get("reason", "") or ""
            suggestions.append(CommentSuggestion(
                para_index=c.get("paragraph_index", 0),
                start_offset=0,
                end_offset=len(c.get("original_text", "")),
                comment_text=f"建议修改：{c.get('optimized_text', '')}｜{reason}",
                category=category,
                author=author,
            ))
        ann = GongwenAnnotator()
        result = ann.inject_comments(args.input, suggestions, out_name)
        ok = ann.verify_comments(result)
        print(f"✅ 批注版文档已生成: {result}")
        print(f"  共 {len(suggestions)} 处批注（Word 打开后可通过「审阅→接受/拒绝」逐条处理）")
        if any(s.author != "综合审校" for s in suggestions):
            authors = sorted({s.author for s in suggestions})
            print(f"  审阅者: {', '.join(authors)}（可按审阅者筛选）")
        print(f"  批注完整性验证: {'通过' if ok else '失败'}")
        return 0 if ok else 1


def _run_tracked_change_mode(args, changes, out_name):
    """O10 阶段：--tracked-change 修订标记模式（内联块机械抽取，行为不变）。"""
    if getattr(args, 'tracked_change', False):
        from engine.core.document.tracked_changes import inject_tracked_changes
        tc_changes = [{
            "para_index": c.get("paragraph_index", 0),
            "original_text": c.get("original_text", ""),
            "optimized_text": c.get("optimized_text", ""),
            # P1-2 修复：修订作者缺省时用默认作者，避免 Word 中显示空白作者
            "revision_author": c.get("revision_author") or "GongWen-Skill修订",  # B11 修复：传递修订作者
        } for c in changes]
        result = inject_tracked_changes(args.input, out_name, tc_changes)
        if not isinstance(result, (str, Path)):
            print("❌ 修订输出类型无效", file=sys.stderr)
            return 1
        if not Path(result).is_file():
            print("❌ 修订输出未生成", file=sys.stderr)
            return 1
        if tc_changes:
            import zipfile
            with zipfile.ZipFile(result) as archive:
                _doc = archive.read('word/document.xml')
                # 2026-12-26 修复：纯删除修订（只有 w:del、无 w:ins）不应判失败
                if not any(t in _doc for t in (b'w:ins ', b'w:ins>', b'w:del ', b'w:del>')):
                    print("❌ 修订完整性验证失败：缺少 w:ins/w:del", file=sys.stderr)
                    return 1
        print(f"✅ 修订版文档已生成: {result}")
        print(f"  共 {len(tc_changes)} 处修订标记（Word 打开后可通过「审阅→修订」逐条接受/拒绝）")
        return 0


def _tracked_content_suggestions(args, changes):
    """批注建议（L2：category 优先，语义类别决定角色）。

    v2.26 自 _run_tracked_mode 内联块拆出（纯代码移动，行为不变）。
    B7/B14：超长原文提取最小差异片段作锚定；B9：事实核验前缀防重复；
    B31：tracked 模式批注嵌入 perspective。
    """
    from engine.core.document.annotator import CommentSuggestion
    from engine.core.document.reviewer_comments import resolve_role

    suggestions = []
    for c in changes:
        category, author = resolve_role(c)
        reason = c.get("reason", "") or ""
        orig_text = c.get("original_text", "") or ""
        opt_text = c.get("optimized_text", "") or ""
        # B7/B14 修复：超长 original_text（>100字）提取最小差异片段作为批注锚定范围与文本
        anchor_start = 0
        anchor_end = len(orig_text)
        if len(orig_text) > 100 and orig_text != opt_text:
            import difflib as _dfl
            changed_spans = [op for op in _dfl.SequenceMatcher(
                None, orig_text, opt_text).get_opcodes() if op[0] != 'equal']
            if changed_spans:
                first_change = changed_spans[0]
                anchor_start = max(0, first_change[1] - 10)
                anchor_end = min(len(orig_text), first_change[2] + 10)
        # B14 修复：批注文本引用超长原文时截取变更片段，避免整段原文入批注
        text_orig = orig_text
        if len(orig_text) > 100:
            text_orig = orig_text[anchor_start:anchor_end] + "…"
        # B9 修复：reason 已含【事实核验⚠️】前缀时不重复添加
        if category == "事实核验":
            if reason.startswith("【事实核验⚠️】"):
                comment_text = f"{text_orig} → {opt_text}：{reason}"
            else:
                comment_text = f"【事实核验⚠️】{text_orig} → {opt_text}：{reason}"
        elif category == "风格优化":
            # R1 修复：风格增强已自动应用，批注标注"已自动应用"
            comment_text = f"【已自动应用】{text_orig} → {opt_text}｜{reason}"
        else:
            comment_text = f"建议修改：{opt_text}｜{reason}"
        ref = c.get("reference", "")
        if ref:
            comment_text += f"｜依据：{ref}"
        # B31 修复：tracked 模式批注嵌入 perspective（优化视角/风格方向）
        _persp = getattr(args, 'perspective', '')
        if _persp:
            comment_text += f"｜视角：{_persp}"
        suggestions.append(CommentSuggestion(
            para_index=c.get("paragraph_index", 0),
            start_offset=anchor_start,
            end_offset=anchor_end,
            comment_text=comment_text,
            category=category,
            author=author,
        ))
    return suggestions


def _write_style_task(tasks_path, style_name, style_prompt, paras, perspective, changes):
    """把"按该风格再审一遍"导出为 Agent 可执行的结构化待办。

    2026-12-25 新增。背景：风格增强原只支持 CLI 自调 LLM（GONGWEN_LLM_API），
    在 Agent 托管场景下 LLM 就是调用方，不该再要求配一套 API。
    本函数把风格要求 + 段落原文导出，Agent 处理完经 --input-tasks 回填即可。

    输出 schema 与 `_tracked_output_tasks` 的 style_enhance 任务保持一致，
    使 `--input-tasks` 的合并逻辑无需改动即可复用。
    """
    # 已由用户显式指定的段落，不重复要求风格改写（避免与人工意图冲突）
    covered = {c.get("paragraph_index") for c in changes if c.get("paragraph_index") is not None}
    todo = [p for p in paras if p["paragraph_index"] not in covered]

    data = {
        "version": 2,
        "source": "optimize-content --changes 风格增强待办",
        "style_name": style_name,
        "perspective": perspective or "",
        "instruction": (
            f"请按 style_prompt 的「{style_name}」语体要求，逐段判断是否需要改写。"
            "只输出确需改动的段落；optimized_text 必须是改写后的完整段落文本；"
            "reason 写清改了什么、依据语体中的哪条要求；"
            "不要改动事实、数据、单位名称，不要为了凑数而改写。"
        ),
        "tasks": [
            {
                "task_id": "style_enhance",
                "style_name": style_name,
                "style_prompt": style_prompt,
                "paragraphs": todo,
                "results": [],
            }
        ],
    }
    Path(tasks_path).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _match_subtypes(subtypes: list, doc_hint: str = "") -> list:
    """按文档名挑选匹配的子类型，避免把多套骨架一起倒给 Agent。

    2026-12-26 新增。实施方案下有演练/培训/运维三类子类型，骨架差异很大；
    用户写「XX 运维方案」时若同时看到演练骨架，很容易挑错。

    匹配策略（v2.38.1 重写，按「关键词优先、名字兜底」两级）：
      1. 子类型若声明 `filename_keywords`，就用关键词判。为什么不能只靠名字：
         子类型名是「会议通知」，而公文标题天然写作「……会议**的通知**」——
         语序相反，「会议通知」在标题里根本不连续，整名包含永远匹配不上；
         函同理（子类型「征求意见函」vs 标题「关于征求《X》意见的函」）。
      2. 未声明关键词的子类型（如实施/演练/运维方案，标题就是「XX运维方案」）
         沿用「取括号前主名做包含匹配」的老办法，保持向后兼容。
      3. 多个候选时按 (关键词长度, priority) 取最强的一组：长词压短词，
         同长度看 `priority` 显式声明（如「会议」要压住泛词「开展」）。

    Returns:
        命中的子类型列表；无一命中返回空列表（调用方据此全列供人选）。
    """
    if not subtypes or not doc_hint:
        return []
    text = str(doc_hint)
    scored: list[tuple[tuple[int, int], int, dict]] = []
    for idx, sub in enumerate(subtypes):
        name = str(sub.get("name") or "")
        kws = [str(k).strip() for k in (sub.get("filename_keywords") or [])]
        kws = [k for k in kws if k]
        prio = sub.get("priority")
        try:
            prio = int(prio) if prio is not None else 0
        except (TypeError, ValueError):
            prio = 0
        best = (0, 0)
        if kws:
            for kw in kws:
                if kw in text:
                    best = max(best, (len(kw), prio))
        else:
            # 子类型名形如「演练方案（应急／专项演练）」——取「（」前的主名做匹配
            core = name.split("（")[0].split("(")[0].strip()
            if core and core in text:
                best = max(best, (len(core), prio))
        if best[0]:
            scored.append((best, -idx, sub))
    if not scored:
        return []
    # 取最强分数；同分全留（宁可多列一套，也不能静默丢掉正确选项）
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    top = scored[0][0]
    return [sub for sc, _neg, sub in scored if sc == top]


def _dump_writing_notes(notes: dict, style_hint: str = "", doc_hint: str = "") -> None:
    """打印文种写作规范（--show-rules），供 Agent 生成前直接读取。

    2026-12-25 新增。rules/official/*.yaml 的 writing_notes 是从带文号定稿
    反推的写法（结构骨架 / 关键经验 / 禁忌 / 结语），Agent 生成前应先看这里，
    避免只按通用腔调套模板。

    Args:
        notes: 规则文件的 writing_notes 段落
        style_hint: 文种标识（用于取默认语体）
        doc_hint: 文档名或路径，用于在多个子类型中定位当前该用哪一个
    """
    if not notes:
        return
    print(f"\n📝 写作规范「{notes.get('display') or style_hint}」"
          f"（语体：{notes.get('style') or default_style_for(style_hint)}）")

    # 方案族谱定位（实施方案是技术方案的子集，这条必须先说）
    if notes.get("family_position"):
        print(f"  ⇢ 族谱位置：{notes['family_position']}")

    # 层级歧义（「总体方案」「建设方案」可能是设计层也可能是执行层，须先判一次）
    amb = notes.get("layer_ambiguity")
    if isinstance(amb, dict):
        if amb.get("note"):
            print(f"  ⇢ 先判层级：{amb['note']}")
        if amb.get("design_when"):
            print(f"      设计层 · {amb['design_when']}")
        if amb.get("execute_when"):
            print(f"      执行层 · {amb['execute_when']}")

    # 版式说明（纪要等有特殊版头的文种）
    for item in notes.get("layout_note") or []:
        print(f"  ▤ {item}")

    # 子类型：只打印"与本文件名匹配"的那一个；文件名判不出来时全列，供人选。
    # 理由：运维方案的写作规范里出现演练/培训骨架，Agent 会挑错骨架套用。
    _subs = notes.get("subtypes") or []
    _matched = _match_subtypes(_subs, doc_hint) if _subs else []
    _picked = bool(_matched)
    _own_check: list = []
    if _subs and not _picked and notes.get("choose_subtype_first"):
        print(f"  ⚠️ {notes['choose_subtype_first']}")
    if _picked:
        print(f"  ▸ 已按文件名定位子类型（通用骨架与其余 {len(_subs) - len(_matched)} 类不适用，未列出）")
    for sub in (_matched or _subs):
        print(f"  ▸ 子类型：{sub.get('name')}（适用：{sub.get('use_when', '')}）")
        for step in sub.get("skeleton") or []:
            print(f"      · {step}")
        for kp in sub.get("key_points") or []:
            print(f"      ✦ {kp}")
        for pit in sub.get("pitfalls") or []:
            print(f"      ✗ 忌 {pit}")
        # 子类型可自带自检清单，覆盖通用清单（运维查 SLA 分档，不查任务表）
        if sub.get("checklist"):
            _own_check.extend(sub["checklist"])

    # 命中子类型时，通用骨架/要点/禁忌会与子类型打架（如"总体要求"vs"演练目的"），
    # 故跳过这三段；但结语与自检清单是通用的，仍照常输出。
    if not _picked:
        for step in notes.get("skeleton") or []:
            print(f"  · {step}")
        for kp in notes.get("key_points") or []:
            print(f"  ✦ {kp}")
        for pit in notes.get("pitfalls") or []:
            print(f"  ✗ 忌 {pit}")

    # 固定要素清单（批复六要素等）
    outline = notes.get("fixed_outline")
    if isinstance(outline, dict):
        if outline.get("note"):
            print(f"  ▸ 固定要素：{outline['note']}")
        for it in outline.get("items") or []:
            print(f"      · {it}")

    # 同一文种的多形态（报告分总结类/事项类）
    two = notes.get("two_types")
    if isinstance(two, dict):
        if two.get("note"):
            print(f"  ▸ {two['note']}")
        for key in ("summary_type", "matter_type"):
            t = two.get(key)
            if isinstance(t, dict):
                print(f"      形态·{t.get('name')}：{t.get('structure')}")
                if t.get("use_when"):
                    print(f"        适用：{t['use_when']}")

    # 衍生场景（复盘会等）
    extra = notes.get("review_meeting")
    if isinstance(extra, dict):
        if extra.get("note"):
            print(f"  ▸ {extra['note']}")
        for k in ("notice_five_elements", "agenda_must_name",
                  "self_criticism_structure", "self_criticism_tip"):
            if extra.get(k):
                print(f"      · {extra[k]}")

    # 验收自检清单：子类型自带时以其为准，否则用文种通用清单
    for item in (_own_check or notes.get("checklist") or []):
        print(f"  ✓ 自检：{item}")

    closing = notes.get("closing") or ""
    if closing and not closing.startswith("（"):
        print(f"  结语：{closing}")


def _tracked_output_tasks(args, changes, style_name, style_prompt, content_rules, doc_type):
    """V1：--output-tasks 模式——收集待 Agent 处理任务输出 JSON，跳过核验/风格批注注入。

    v2.26 自 _run_tracked_mode 内联块拆出（纯代码移动，行为不变）。
    路径B v2 增强版：复用结构/焦点检查能力，输出段落角色/规则摘要/风格评分。
    用户显式请求的任务文件写失败时必须终止，不能继续生成看似完整的产物。
    """
    try:
        # P2-7 修复：顶层已导入 json，删除冗余 import json as _json
        # 实体提取（不做互联网核验，交 Agent）
        from engine.fact_check import extract_entities_hybrid
        from engine.core.document.parser import parse_docx as _fc_parse
        _fc_model = _fc_parse(str(args.input))
        _fc_paras = [p.text for p in _fc_model.paragraphs]
        _entities = extract_entities_hybrid(_fc_paras)
        entity_tasks = []
        for e in _entities:
            if e.entity_type not in ('person', 'org'):
                continue
            entity_tasks.append({
                "entity_name": e.entity_name,
                "entity_type": e.entity_type,
                "paragraph_index": e.paragraph_index,
                "doc_attribute": e.doc_attribute,
                "doc_context": e.doc_context or (e.context or ""),
                "hint": "请核验此" + ("人员职务" if e.entity_type == "person" else "机构全称") + "是否正确，如不正确请提供正确值及权威来源",
            })
        # ====== 路径B v2：增强版 --output-tasks（复用已有检查能力，数据驱动） ======
        from engine.structure_checker import check_structure
        from engine.focus_checker import run_focus_checks

        # 段落角色推断（复用 _locate_section + _SECTION_KEYWORDS，不硬编码）
        _fc_simple_paras = [_SimplePara(t) for t in _fc_paras]
        paragraph_roles = _infer_paragraph_roles(doc_type, content_rules, _fc_paras)

        # 结构/焦点检查（复用已有检查能力）
        struct_issues = check_structure(_fc_simple_paras, content_rules.get("structure", []))
        focus_issues = run_focus_checks(_fc_simple_paras, content_rules.get("focus_checks", []), doc_type)

        # 风格评分（数据驱动）
        style_scores = _compute_style_scores(
            _fc_paras, content_rules, paragraph_roles,
            # P1-4 修复：paragraph_index 为 None 时不再转 -1（-1 会被误关联到段落），
            # 保留 None 由 _compute_style_scores 内部统一处理
            [{"severity": i.severity, "section_name": i.section_name,
              "issue_type": i.issue_type, "message": i.message,
              "elements": i.elements, "paragraph_index": i.paragraph_index}
             for i in struct_issues],
            [{"severity": i.severity, "check_name": i.check_name,
              "message": i.message, "paragraph_index": i.paragraph_index}
             for i in focus_issues],
            changes,
            style_prompt=style_prompt,  # E2：传入风格提示词供偏差方向提示
        )

        tasks_data = {
            "version": 2,  # v2: 增强版
            "document": Path(args.input).name,
            "doc_type": doc_type,
            "style_name": style_name,
            "perspective": getattr(args, 'perspective', ''),  # P2 修复：优化视角/风格方向（供 Agent 回填参考）
            "tasks": [
                {"task_id": "fact_check", "entities": entity_tasks},
                {
                    "task_id": "style_enhance",
                    "style_name": style_name,
                    "style_prompt": style_prompt,
                    # ====== 新增：上下文信号（与路径C对齐） ======
                    "doc_type_display": content_rules.get("doc_type_display", doc_type),
                    "paragraph_roles": paragraph_roles,
                    "content_rules_summary": {
                        "doc_type_display": content_rules.get("doc_type_display", doc_type),
                        "structure": [
                            {
                                "name": s.get("name"),
                                "required": s.get("required", False),
                                "elements": s.get("elements", []),
                                "modes": [
                                    {"name": m.get("name"), "elements": m.get("elements", []),
                                     "logic": m.get("logic", "")}
                                    for m in s.get("modes", [])
                                ] if s.get("modes") else None,
                            }
                            for s in content_rules.get("structure", [])
                        ],
                        "focus_checks": content_rules.get("focus_checks", []),
                        "skip_checks": content_rules.get("skip_checks", []),
                        "title_patterns": [
                            {"name": tp.get("name"), "template": tp.get("template"),
                             "example": tp.get("example"), "applicable": tp.get("applicable")}
                            for tp in content_rules.get("title_patterns", [])
                        ],
                    },
                    "structure_issues": [
                        {"issue_id": f"{i.section_name}:{i.issue_type}",  # E3：唯一标识，供 Agent 引用
                         "severity": i.severity, "section_name": i.section_name,
                         "issue_type": i.issue_type, "message": i.message,
                         "missing_elements": i.elements,
                         "paragraph_index": i.paragraph_index if i.paragraph_index is not None else -1}  # B25
                        for i in struct_issues
                    ],
                    "focus_check_issues": [
                        {"severity": i.severity, "check_name": i.check_name,
                         "message": i.message,
                         "paragraph_index": i.paragraph_index if i.paragraph_index is not None else -1}  # B25
                        for i in focus_issues
                    ],
                    "style_scores": style_scores,
                    # ====== 已有变更完整摘要（不再截断30字符） ======
                    "existing_changes": [
                        {"paragraph_index": c.get("paragraph_index", 0),
                         "original_text": c.get("original_text", ""),
                         "optimized_text": c.get("optimized_text", ""),
                         "category": c.get("category", ""),
                         "reason": c.get("reason", "")}
                        for c in changes
                    ],
                    # ====== 原有字段保留 ======
                    "paragraphs": [{"index": i, "text": t} for i, t in enumerate(_fc_paras) if t.strip()],
                    "hint": (
                        "请根据风格要求对文档提出风格级优化建议，不要与已有变更重复。\n"
                        "建议策略：\n"
                        "1. 优先关注 paragraph_roles 中有 missing_elements 的段落，补充缺失要素\n"
                        "2. 优先关注 style_scores 中 completeness/compliance 较低的段落\n"
                        "3. 参考 content_rules_summary 中的文档类型规范做针对性调整\n"
                        "4. 参考 focus_check_issues 中的已有违规项做风格修复\n"
                        "5. 基于 style_prompt 的语义要求判断段落与目标风格的偏差方向\n"
                        "6. 若你的风格建议修复了某条 structure_issues，请在回填结果中标注 fixes_issue_id"
                        "（如\"导语段:要素缺失\"），Skill 将自动跳过该问题的重复批注"  # E3
                    ),
                },
            ],
        }
        Path(args.output_tasks).write_text(
            json.dumps(tasks_data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            f"📤 --output-tasks: 已输出 {len(entity_tasks)} 个待核验实体 + 风格增强请求"
            f"（含段落角色/规则摘要/结构焦点问题/风格评分）→ {args.output_tasks}")
        print("   （基础版文档仍生成：含内容修订+结构/焦点检查批注，不含事实核验与风格建议）")
    except Exception as e:
        raise RuntimeError(f"--output-tasks 输出失败：{e}") from e


def _tracked_fact_check_suggestions(args, fc_report, suggestions):
    """事实核验批注合并到统一 suggestions；返回解析后的文档模型 _m（供结构检查复用）。

    v2.26 自 _run_tracked_mode 内联块拆出（纯代码移动，行为不变）。
    B21：confirmed 实体不再进入 doubtful/unverified；
    N3/R2：按实体名在段落文本中的偏移精确锚定。
    """
    from engine.core.document.annotator import CommentSuggestion
    from engine.core.document.reviewer_comments import get_author

    _m = None
    fc_author = get_author("事实核验员")  # D5: 独立角色 author（"事实核验"）
    # B21 修复：confirmed_entities 直接过滤 fc_report 列表（--input-tasks 回填的 confirmed 实体
    # 不再进入 doubtful/unverified，避免"未经核验"批注与 Agent 已确认状态冲突）
    _confirmed = getattr(args, '_confirmed_entities', set())
    if _confirmed:
        fc_report.doubtful = [e for e in fc_report.doubtful if e.entity_name not in _confirmed]
        fc_report.unverified = [e for e in fc_report.unverified if e.entity_name not in _confirmed]
    # V1：--output-tasks 模式下事实核验结果已交 Agent 处理，不再生成"未经核验"批注
    if not args.output_tasks:
        # N3 修复：事实核验批注合并到统一 suggestions，随 tracked 流程一次注入（不再二次 inject_comments）
        # R2 修复：按实体名在段落文本中的偏移精确锚定（而非 offset=0 锚定段落起始）
        fc_para_texts: dict[int, str] = {}
        try:
            from engine.core.document.parser import parse_docx
            _m = parse_docx(str(args.input))
            fc_para_texts = {i: p.text for i, p in enumerate(_m.paragraphs)}
        except Exception as e:
            _logger.warning(f"事实核验段落解析失败: {e}")
        for e in fc_report.doubtful + fc_report.unverified:
            # B5 修复：Agent 已确认/已修正的实体不再生成"未经核验"批注
            if e.entity_name in getattr(args, '_confirmed_entities', set()):
                continue
            s_off = 0
            e_off = 0
            para_text = fc_para_texts.get(e.paragraph_index, "")
            if para_text and e.entity_name:
                idx = para_text.find(e.entity_name)
                if idx >= 0:
                    s_off, e_off = idx, idx + len(e.entity_name)
            suggestions.append(CommentSuggestion(
                para_index=e.paragraph_index,
                start_offset=s_off,
                end_offset=e_off,
                comment_text=f"【事实核验⚠️】{e.entity_name}：{e.note}",
                category="事实核验",
                author=fc_author,
            ))
    # P7 修复：已确认实体默认不生成批注（避免噪音），仅 --show-confirmed 时可选生成
    if getattr(args, 'show_confirmed', False):
        for e in fc_report.confirmed:
            suggestions.append(CommentSuggestion(
                para_index=e.paragraph_index,
                start_offset=0,
                end_offset=0,
                comment_text=f"【事实核验✅】{e.entity_name}：{e.note}",
                category="事实核验",
                author=fc_author,
            ))
    return _m


def _tracked_fabrication_suggestions(args, suggestions, _m):
    """O1：--no-fabrication 防编造机检批注合并（词表级 MVP，只提示不阻断）。

    口径：P1 编造风险 → 事实核验员；P2 表达风险 → 用语审校员（resolve_role）。
    与 fact_check 互补：本函数为词表级确定性拦截（无网络/LLM 依赖），
    检出项均需人工确认，不影响退出码。
    """
    from engine.core.document.annotator import CommentSuggestion
    from engine.core.document.reviewer_comments import get_author, resolve_role

    if _m is None:
        try:
            from engine.core.document.parser import parse_docx
            _m = parse_docx(str(args.input))
        except Exception as e:
            _logger.warning(f"防编造检查解析失败: {e}")
            return
    from engine.fabrication_check import check_paragraph_texts
    report = check_paragraph_texts([p.text for p in _m.paragraphs],
                                   source=str(args.input))
    if report.p1_count or report.p2_count:
        print(report.summary_text())
    fc_author = get_author("事实核验员")
    n_paras = len(_m.paragraphs)
    for f in report.findings:
        para_text = (_m.paragraphs[f.paragraph_index].text
                     if 0 <= f.paragraph_index < n_paras else "")
        s_off = e_off = 0
        if para_text and f.match_text:
            pos = para_text.find(f.match_text)
            if pos >= 0:
                s_off, e_off = pos, pos + len(f.match_text)
        if f.severity == "P1":
            cat, author = "事实核验", fc_author
        else:
            cat, author = resolve_role({"category": "用语优化"})
        suggestions.append(CommentSuggestion(
            para_index=f.paragraph_index,
            start_offset=s_off,
            end_offset=e_off,
            comment_text=f"【防编造{f.severity}】{f.message}。{f.suggestion}",
            category=cat,
            author=author,
        ))


def _tracked_structure_focus_suggestions(args, suggestions, content_rules, doc_type, _m):
    """结构完整性检查 + focus_checks 自动检查 → 批注注入。

    v2.26 自 _run_tracked_mode 内联块拆出（纯代码移动，行为不变）。
    B6/B34：_m 由调用方传入（事实核验阶段已解析则复用，避免二次 parse_docx）；
    E3：跳过已被 Agent 风格建议修复的结构问题；F2：事实核验类焦点检查跳过防重复。
    """
    from engine.core.document.annotator import CommentSuggestion
    from engine.core.document.reviewer_comments import resolve_role

    if _m is None:
        # P3-21 修复：移除无效的 '_m = None' 赋值（_m 已确定为 None，赋值无意义）
        try:
            from engine.core.document.parser import parse_docx
            _m = parse_docx(str(args.input))
        except Exception as e:
            _logger.warning(f"文档结构解析失败: {e}")
    try:
        from engine.structure_checker import check_structure
        from engine.focus_checker import run_focus_checks
        # F1：结构完整性检查批注
        # E3 修复：跳过已被 Agent 风格建议修复的结构问题（fixes_issue_id 标记）
        _fixed_ids = getattr(args, '_fixed_issue_ids', set())
        for issue in check_structure(_m.paragraphs if _m is not None else [], content_rules.get("structure", [])):
            if _fixed_ids and f"{issue.section_name}:{issue.issue_type}" in _fixed_ids:
                continue  # E3：已被 Agent 风格建议修复，跳过重复批注
            if issue.issue_type == "缺失":
                cat, _ = "格式优化", "格式审校员"
            elif issue.issue_type == "要素缺失":
                cat, _ = "逻辑优化", "逻辑审校员"
            else:
                cat, _ = "内容优化", "综合审校员"
            # T2 修复：resolve_role 传入语义类别名（cat），而非角色名（role）
            _rcat, _rauthor = resolve_role({"category": cat})
            suggestions.append(CommentSuggestion(
                para_index=issue.paragraph_index if issue.paragraph_index is not None else 0,
                start_offset=0,
                end_offset=0,
                comment_text=f"【结构检查{issue.severity}】{issue.message}（依据：{doc_type}规范）",
                category=cat,
                author=_rauthor,
            ))
        # F2：focus_checks 检查批注（事实核验类已在 fact_check 处理，跳过避免重复）
        # B13 修复：_m is not None 前置保护（parse_docx 异常时不再 AttributeError）
        if _m is not None:
            for issue in run_focus_checks(_m.paragraphs, content_rules.get("focus_checks", []), doc_type):
                if "准确性" in issue.check_name:
                    continue
                if issue.check_name in ("逻辑闭环", "时间一致性"):
                    cat, _ = "逻辑优化", "逻辑审校员"
                elif issue.check_name == "稿源/编辑信息完整性":
                    cat, _ = "格式优化", "格式审校员"
                elif issue.check_name == "事实表述客观克制":
                    cat, _ = "内容优化", "综合审校员"
                else:
                    cat, _ = "用语优化", "用语审校员"
                # T2 修复：resolve_role 传入语义类别名（cat），而非角色名（role）
                _rcat2, _rauthor2 = resolve_role({"category": cat})
                suggestions.append(CommentSuggestion(
                    para_index=issue.paragraph_index if issue.paragraph_index is not None else 0,
                    start_offset=0,
                    end_offset=0,
                    comment_text=f"【{issue.check_name}{issue.severity}】{issue.message}",
                    category=cat,
                    author=_rauthor2,
                ))
    except Exception as e:
        print(f"  ⚠️ 结构/焦点检查跳过（{e}）")


def _tracked_inject(args, tc_changes, suggestions, fc_report, out_name, revision_author, w_ns):
    """所有批注（内容优化 + 事实核验）统一经 tracked 路径一次注入 + 注入后验证。

    v2.26 自 _run_tracked_mode 内联块拆出（纯代码移动，行为不变）。
    S1-A：注入前打印批注构成，注入后验证实际批注数（防静默丢失）。
    """
    from engine.core.document.tracked_annotator import inject_tracked_with_comments

    # N3 修复：所有批注（内容优化 + 事实核验）统一经 tracked 路径一次注入
    # S1-A 修复：注入前打印批注构成，注入后验证实际批注数（防止批注静默丢失）
    n_fc = len(fc_report.doubtful) + len(fc_report.unverified)
    # O1：--no-fabrication 批注单独列示（批注文本以【防编造开头）
    n_fab = sum(1 for s in suggestions
                if getattr(s, 'comment_text', '').startswith('【防编造'))
    rest = len(suggestions) - len(tc_changes) - n_fc - n_fab
    print(f"  批注列表: {len(suggestions)} 条（内容优化{len(tc_changes)} + 事实核验{n_fc}"
          f" + 防编造{n_fab} + 结构/焦点{rest}）")
    result = safe_write_output(Path(out_name), lambda p: inject_tracked_with_comments(
        args.input, tc_changes, suggestions, p,
        author=revision_author,
        id_offset=1000,
    ))
    # S1-A：注入后验证 comments.xml 实际批注数
    try:
        import zipfile as _zip_chk
        import lxml.etree as _etree_chk
        with _zip_chk.ZipFile(result) as z:
            _cx = _etree_chk.fromstring(z.read('word/comments.xml'))
            _actual = len(_cx.findall(f'{{{w_ns}}}comment')) if hasattr(_cx, 'findall') else 0
        if _actual != len(suggestions):
            print(f"  ⚠️ 批注注入异常：预期{len(suggestions)}条，实际{_actual}条")
        else:
            print(f"  ✅ 批注注入完整: {_actual} 条")
    except Exception as e:
        _logger.warning(f"批注完整性验证失败: {e}")
    # U2 修复：people/comments 扩展已内联进 inject_tracked_with_comments（S1-C+S4-A），
    # 移除残留的外部 _register_persons_xml/_register_comments_infrastructure import 与调用，仅保留验证
    try:
        import zipfile as _zip_verify
        with _zip_verify.ZipFile(result) as z:
            _names = z.namelist()
        if 'word/people.xml' in _names:
            print("  ✅ 批注颜色已注册（word/people.xml）")
        else:
            print("  ⚠️ word/people.xml 未生成，7 色方案可能未生效")
    except Exception as e:
        import traceback as _tb
        _tb.print_exc()
        print(f"  ⚠️ 批注颜色/扩展注册验证失败: {e}（详见上方 traceback）")
    return result


def _tracked_verify_and_report(args, result, tc_changes, suggestions, revision_author, t_start):
    """修订/批注存在性校验 + 汇总报告。返回 ok（批注完整性验证结果）。

    v2.26 自 _run_tracked_mode 内联块拆出（纯代码移动，行为不变）。
    FIX-A003：拆分修订/批注验证；FIX-V153-01：0 处批注直接通过。
    """
    import time

    # 校验：comments.xml 与修订标记存在（FIX-A003：拆分修订/批注验证，
    # 批注完整性由 S1-A 独立验证（实际批注数 == 预期数），修订标记为 0 时不误报）
    # FIX-V153-01：0 处批注时直接通过（无变更 → 无 comments.xml 属正常，不应误报失败）
    ok = False
    if len(suggestions) == 0:
        ok = True
    else:
        try:
            import zipfile as _zipfile
            with _zipfile.ZipFile(result) as z:
                names = z.namelist()
                has_comments = 'word/comments.xml' in names
                # 2026-12-26 修复：原先只认 w:ins，纯删除修订（如删掉「需」字）
                # 只有 w:del 而无 w:ins，会被误判为「批注完整性验证失败」。
                # 修订标记 = 插入 或 删除，任一存在即算有修订。
                _doc = z.read('word/document.xml')
                has_revision = (b'w:ins ' in _doc or b'w:ins>' in _doc
                                or b'w:del ' in _doc or b'w:del>' in _doc)
                # 有批注预期时批注必须存在；有修订预期时修订必须存在
                ok = has_comments
                if len(tc_changes) > 0:
                    ok = ok and has_revision
        except Exception as e:
            _logger.warning(f"修订标记存在性校验失败: {e}")
    _t_elapsed = time.time() - t_start
    _echo_progress(args, 6, 6, "生成文档", f"已保存 ({_t_elapsed:.1f}s)")
    print(f"✅ 修订+批注版文档已生成: {result}")
    print(f"  共 {len(tc_changes)} 处修订标记 + {len(suggestions)} 条批注（Word「审阅」面板可逐条接受/拒绝、按审阅者筛选）")
    print(f"  修订作者: {revision_author}")
    if any(s.author != "综合审校" for s in suggestions):
        authors = sorted({s.author for s in suggestions})
        print(f"  审阅者: {', '.join(authors)}（可按审阅者筛选）")
    # S2 修复：审稿角色显示映射（默认 6 角色不再误判为 3 角色）
    # V2.14 修复：reviewers_count 此前从未赋值（O10 重构遗留 NameError，
    # 导致 tracked 模式生成文档后 rc=1）——从 args.reviewers 取（full 默认 6、quick 3）
    reviewers_count = int(getattr(args, 'reviewers', 6) or 6)
    _role_display = {
        3: "精简版(3角色)",
        5: "完整版(5角色)",
        6: "完整版(6角色，含事实核验员)",
    }
    print(f"  审稿角色: {_role_display.get(reviewers_count, f'{reviewers_count}角色版')}")
    print(f"  批注完整性验证: {'通过' if ok else '失败'}")
    if not getattr(args, 'quiet', False):
        print(f"  ── 统计：{len(tc_changes)} 处变更 / {len(suggestions)} 条批注 / 耗时 {_t_elapsed:.1f}s")
    return ok


def _run_tracked_mode(args, changes, style_name, style_prompt, content_rules, doc_type, out_name):
    """O10 阶段：--mode tracked 统一修订+批注模式。

    v2.26 拆分为阶段子函数（纯代码移动，行为不变）：
      _tracked_content_suggestions          内容优化批注构建
      _tracked_output_tasks                 --output-tasks 待办 JSON 输出
      _tracked_fact_check_suggestions       事实核验批注合并（返回解析模型）
      _tracked_structure_focus_suggestions  结构/焦点检查批注
      _tracked_inject                       统一注入 + 注入后验证
      _tracked_verify_and_report            存在性校验 + 汇总报告
    """
    import time
    _t_start = time.time()
    # W 命名空间常量（批注注入完整性验证用）
    W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
    mode = getattr(args, 'mode', 'tracked')
    if mode == 'tracked':
        # F1 + D3 修复：修订作者 = skill 英文名 + "-修订"（与 skill 英文标识统一，
        # 保留中文后缀便于中文 Word 用户理解）
        REVISION_AUTHOR = "GongWen-Skill修订"

        tc_changes = [{
            "para_index": c.get("paragraph_index", 0),
            "original_text": c.get("original_text", ""),
            "optimized_text": c.get("optimized_text", ""),
            # P1-2 修复：修订作者缺省时用默认作者，避免 Word 中显示空白作者
            "revision_author": c.get("revision_author") or "GongWen-Skill修订",  # B11 修复：传递修订作者（风格审校）
        } for c in changes]
        _echo_progress(args, 2, 6, "文本匹配预检", f"{len(tc_changes)}/{len(tc_changes)} 完全匹配")

        # 批注建议（L2：category 优先，语义类别决定角色）
        suggestions = _tracked_content_suggestions(args, changes)
        _echo_progress(args, 3, 6, "修订+批注注入", f"{len(tc_changes)} 处修订 / {len(suggestions)} 条批注")

        # D5 修复：事实核验默认执行（不依赖 --background；背景资料仅用于增强基准）
        from engine.fact_check import run_fact_check
        bg_paths = getattr(args, 'background', None)
        _echo_progress(args, 5, 6, "事实核验",
                       f"{len(bg_paths)} 份背景资料" if bg_paths else "无背景资料，仅互联网核验")

        # V1：--output-tasks 模式——收集待 Agent 处理任务输出 JSON，跳过核验/风格批注注入
        if args.output_tasks:
            _tracked_output_tasks(args, changes, style_name, style_prompt, content_rules, doc_type)

        fc_report = run_fact_check(str(args.input), list(bg_paths) if bg_paths else None)
        print(fc_report.summary_text())
        _m = _tracked_fact_check_suggestions(args, fc_report, suggestions)

        # O1 防编造机检（词表级 MVP）：--no-fabrication 显式开启；批注随 tracked 一次注入
        if getattr(args, 'no_fabrication', False):
            _tracked_fabrication_suggestions(args, suggestions, _m)

        # 改进 B+C+F：结构完整性检查 + focus_checks 自动检查 → 批注注入
        # B6 修复：_m 预解析复用（事实核验阶段已解析则不重复 parse_docx）
        _tracked_structure_focus_suggestions(args, suggestions, content_rules, doc_type, _m)

        # N3 修复：所有批注（内容优化 + 事实核验）统一经 tracked 路径一次注入
        result = _tracked_inject(args, tc_changes, suggestions, fc_report, out_name,
                                 REVISION_AUTHOR, W)
        ok = _tracked_verify_and_report(args, result, tc_changes, suggestions,
                                        REVISION_AUTHOR, _t_start)
        return 0 if ok else 1


def cmd_optimize_content(args):
    """内容优化差异对比：原文灰色+删除线，修改后红色高亮，附修改说明。

    默认预览模式：列出变更摘要 → 提示下一步。
    加 --apply 才真正生成差异对比文档。
    加 --mode tracked 生成 Word 原生修订+批注（审阅面板逐条接受/拒绝）。
    """
    from engine.optimizer import load_changes_from_json, create_diff_document

    # O6：--preset 预设组合映射（显式参数优先；full=完整默认无需映射）
    _preset = getattr(args, 'preset', '')
    if _preset == 'quick':
        if not hasattr(args, 'reviewers'):
            args.reviewers = 3
        args.no_style_enhance = True
    elif _preset == 'review':
        if not hasattr(args, 'reviewers'):
            args.reviewers = 6
        args.show_confirmed = True
    if _preset and not getattr(args, 'quiet', False) and not getattr(args, 'json', False):
        _desc = {"quick": "精简快速（3角色+跳过风格增强）",
                 "full": "完整默认（6角色+风格增强+事实核验）",
                 "review": "完整审稿（6角色+已确认实体批注）"}[_preset]
        print(f"🎛️ preset {_preset}: {_desc}")

    # 改进 A：加载文档类型规则（structure/focus_checks/skip_checks/title 内容层定义）
    # P1-1 修复：统一传 None（空字符串与 None 虽同为 falsy，但混用有维护隐患）
    doc_type, type_source = _detect_doc_type(
        Path(args.input), getattr(args, 'doc_type', None))
    content_rules: dict = {}
    try:
        from engine.core.rules.manager import load_rules_merged
        rules = load_rules_merged(doc_type)
        content_rules = _extract_content_rules(rules)
        if getattr(args, 'show_rules', False):
            print(f"📋 文档类型: {content_rules.get('doc_type_display') or doc_type}（{type_source}）")
            if content_rules.get("structure"):
                print(f"  段落结构: {len(content_rules['structure'])} 段")
            if content_rules.get("focus_checks"):
                print(f"  重点检查: {len(content_rules['focus_checks'])} 项")
            _dump_writing_notes(rules.get("writing_notes") or {}, style_hint=doc_type,
                                doc_hint=Path(args.input).stem)
            # --show-rules 是只读查询：打印完就返回，不再要求 --changes。
            # 2026-12-26 修复：此前会继续走主流程，因缺 changes 而 return 2，
            # 让"只想看该文种怎么写"的用户收到一条无关的报错。
            if not getattr(args, 'changes', None) \
                    and not getattr(args, 'auto_generate', False):
                return 0
    except Exception as e:
        print(f"  ❌ 规则加载失败（{e}），为避免错误文种规则，已终止", file=sys.stderr)
        return 2

    # 改进 E：无 changes.json 时，基于内置规则 + 风格提示词自动生成优化建议
    if not getattr(args, 'changes', None) and getattr(args, 'auto_generate', False):
        from engine.auto_optimizer import auto_generate_changes, llm_configured
        # P2-30 修复：auto_generate 分支内 changes 尚未赋值，先声明空列表，
        # 避免 _extract_dominant_style(changes) 引用未绑定变量（UnboundLocalError）
        changes: list = []
        style_name_e = _validate_style("", doc_type)
        style_prompt_e = _load_style_prompt(style_name_e)
        if not llm_configured():
            print("⚠️ LLM 未配置（设置 GONGWEN_LLM_API 或 GONGWEN_OPTIMIZE_LLM_API 可启用），仅生成规则级结构建议")
        changes = auto_generate_changes(
            input_path=str(args.input),
            doc_type=doc_type,
            content_rules=content_rules,
            style_prompt=style_prompt_e,
            style_name=style_name_e,
        )
        print(f"🤖 基于内置规则自动生成 {len(changes)} 处优化建议")
    else:
        # B27 修复：既未指定 --changes 也未启用 --auto-generate 时友好提示，而非 FileNotFoundError
        if not args.changes:
            print("❌ 未指定 --changes 且未启用 --auto-generate，无法加载变更", file=sys.stderr)
            print("   用法：python -m gongwen optimize-content 原文.docx --changes changes.json [--apply]")
            return 2
        changes = load_changes_from_json(args.changes)
    _echo_progress(args, 1, 6, "加载变更", f"{len(changes)} 处变更已加载")

    # P5 修复：schema 校验（必填字段/类型/空文本），仅保留有效条目
    changes = _validate_changes_schema(changes, source=args.changes)

    # P4 修复：预检过滤零修改条目（optimized_text == original_text，无意义）
    _valid_before = len(changes)
    changes = [c for c in changes
               if c.get("optimized_text", "").strip() != c.get("original_text", "").strip()]
    _n_filtered = _valid_before - len(changes)
    if _n_filtered > 0:
        print(f"  ℹ️ 预检过滤：移除 {_n_filtered} 条零修改条目（optimized_text == original_text）")

    # V1 修复：--output-tasks 与 --input-tasks 互斥
    if args.output_tasks and args.input_tasks:
        print("❌ --output-tasks 与 --input-tasks 不能同时指定", file=sys.stderr)
        return 2

    # B29 修复：style_name 提前计算（仅依赖 args.style/changes/doc_type，均已就绪）
    # ——必须位于 --input-tasks 分支之前，否则该分支内引用 style_name 触发 NameError
    # 文种→语体映射统一由 style_helpers._DOC_TYPE_STYLE 提供（含非公文语体），
    # 此处不再维护第二份表，避免两处口径漂移。
    style_name = _validate_style(
        getattr(args, 'style', None)          # 1. --style 显式指定
        or _extract_dominant_style(changes)    # 2. changes.json style 字段
        or default_style_for(doc_type))        # 3. doc_type 自动推断（未知文种→庄重严谨）

    # V1：--input-tasks 读入 Agent 回填结果，合并到 changes（事实核验修正 + 风格建议）
    # B3 修复：合并前按 (paragraph_index, original_text) 去重 + 整段/局部包含检查
    # B4 修复：style_enhance 合并补 revision_author="风格审校"
    # B5 修复：收集 confirmed_entities 供后续事实核验过滤
    # B12 修复：error+auto_fix 实体无条件加入 confirmed_entities（含去重跳过时）
    # B15 修复：seen_keys 精确 (pi, orig) 去重
    # R1 修复：风格增强直接合入已有变更 optimized_text（auto-accept），不生成独立修订
    if args.input_tasks:
        try:
            # P2-7 修复：顶层已导入 json，删除冗余 import json as _json
            task_data = json.loads(Path(args.input_tasks).read_text(encoding="utf-8"))
            n_merge = 0
            confirmed_entities = set()  # B5：已确认实体集合
            seen_keys = set()  # B15：精确去重键集合
            for c in changes:
                seen_keys.add((c.get("paragraph_index", 0), c.get("original_text", "")))
            n_style_auto_accept = 0  # R1：已自动应用的风格建议数

            def _is_covered_by_existing(change: dict) -> bool:
                """B3：新变更是否已被已有变更覆盖（整段替换包含局部替换）。"""
                pi = change.get("paragraph_index", 0)
                orig = change.get("original_text", "")
                opt = change.get("optimized_text", "")
                for ec in changes:
                    if ec.get("paragraph_index", 0) != pi:
                        continue
                    ex_orig = ec.get("original_text", "")
                    ex_opt = ec.get("optimized_text", "")
                    if orig and orig in ex_orig and opt and opt in ex_opt:
                        return True
                return False

            for task in task_data.get("tasks", []):
                tid = task.get("task_id", "")
                if tid == "fact_check":
                    for r in task.get("results", []):
                        # B12：confirmed 与 error 实体均视为已处理
                        if r.get("status") in ("confirmed", "error"):
                            confirmed_entities.add(r.get("entity_name", ""))
                        if r.get("status") == "error" and r.get("auto_fix"):
                            fix = r["auto_fix"]
                            key = (fix.get("paragraph_index", 0), fix.get("original_text", ""))
                            if key in seen_keys or _is_covered_by_existing(fix):
                                print(
                                    f"  ℹ️ --input-tasks: 跳过重复修正 {fix.get('original_text', '')[:20]}…", file=sys.stderr)
                                continue
                            changes.append({
                                "paragraph_index": fix.get("paragraph_index", 0),
                                "original_text": fix.get("original_text", ""),
                                "optimized_text": fix.get("optimized_text", ""),
                                "reason": fix.get("reason", ""),
                                "category": "事实核验",
                                "style": style_name,  # B29：style_name 已提前计算，不再用 dir() 判断
                                "reference": f"Agent事实核验（来源：{r.get('source', '未知')}）",
                            })
                            seen_keys.add(key)
                            n_merge += 1
                elif tid == "style_enhance":
                    for sc in task.get("results", []):
                        sc_pi = sc.get("paragraph_index", 0)
                        sc_orig = sc.get("original_text", "") or ""
                        sc_opt = sc.get("optimized_text", "") or ""
                        key = (sc_pi, sc_orig)
                        # R1+B24：风格增强直接合入同段已有变更的 optimized_text（auto-accept）
                        # B24 增强：sc_orig 在 c.original_text 中但不在 optimized_text 中时，
                        # 用 difflib 映射 sc_orig 到 optimized_text 对应区间，风格审校覆盖用语优化
                        merged = False
                        if sc_orig:
                            for c in changes:
                                if c.get("paragraph_index", 0) != sc_pi:
                                    continue
                                ex_opt = c.get("optimized_text", "")
                                # Case 1：精确匹配（原逻辑）
                                if sc_orig in ex_opt:
                                    c["optimized_text"] = ex_opt.replace(sc_orig, sc_opt, 1)
                                    merged = True
                                    n_style_auto_accept += 1
                                    print(f"  ℹ️ R1: 风格增强直接合入 pi={sc_pi}: {sc_orig[:20]}→{sc_opt[:20]}")
                                    break
                                # Case 2（B24）：sc_orig 在 original_text 中但不在 optimized_text 中
                                # → change 的修改改变了 sc_orig 部分内容，difflib 映射后合入
                                if sc_orig in c.get("original_text", ""):
                                    _ok, _new_opt = _merge_style_mapped(c, sc_orig, sc_opt)
                                    if _ok:
                                        c["optimized_text"] = _new_opt
                                        merged = True
                                        n_style_auto_accept += 1
                                        print(f"  ℹ️ R1+B24: 风格增强映射合入 pi={sc_pi}: {sc_orig[:20]}→{sc_opt[:20]}")
                                        break
                        if merged:
                            continue
                        if key in seen_keys or _is_covered_by_existing(sc):
                            print(f"  ℹ️ --input-tasks: 跳过重复风格建议 {sc.get('original_text', '')[:20]}…", file=sys.stderr)
                            continue
                        changes.append({
                            "paragraph_index": sc_pi,
                            "original_text": sc_orig,
                            "optimized_text": sc_opt,
                            "reason": sc.get("reason", ""),
                            "category": sc.get("category", "风格优化"),  # B8：默认风格优化
                            "style": style_name,  # B29：style_name 已提前计算，不再用 dir() 判断
                            "reference": "风格增强（Agent）",
                            "revision_author": "风格审校",  # B4：独立修订作者
                        })
                        seen_keys.add(key)
                        n_merge += 1
            if n_merge:
                print(f"🤝 --input-tasks: 合并 {n_merge} 条 Agent 回填建议到变更列表")
            if n_style_auto_accept:
                print(f"🎨 R1: {n_style_auto_accept} 条风格建议已自动应用（合入已有变更，不生成独立修订）")
            # E3 修复：收集 Agent 风格建议中 fixes_issue_id 标记（表明该 structure_issue 已被风格建议修复）
            fixed_issue_ids = set()
            for task in task_data.get("tasks", []):
                if task.get("task_id") == "style_enhance":
                    for sc in task.get("results", []):
                        fix_id = sc.get("fixes_issue_id")
                        if fix_id:
                            fixed_issue_ids.add(fix_id)
            if fixed_issue_ids:
                print(f"🔗 E3: 检测到 {len(fixed_issue_ids)} 条已被风格建议修复的结构问题（将跳过重复批注）")
            # B5：将已确认实体集合传递到后续事实核验（供批注生成过滤）
            args._confirmed_entities = confirmed_entities
            # E3：将已修复结构问题集合传递到结构检查批注生成（供过滤）
            args._fixed_issue_ids = fixed_issue_ids
        except Exception as e:
            print(f"  ❌ --input-tasks 读取失败（{e}），已终止以避免遗漏用户修正", file=sys.stderr)
            return 1

    # --paragraphs 范围过滤
    if hasattr(args, 'paragraphs') and args.paragraphs:
        indices = set()
        for part in args.paragraphs.split(','):
            part = part.strip()
            if '-' in part:
                try:
                    a, b = part.split('-', 1)
                    indices.update(range(int(a.strip()), int(b.strip()) + 1))
                except ValueError:
                    print(f"⚠️ 无效段落范围: {part}", file=sys.stderr)
            else:
                try:
                    indices.add(int(part))
                except ValueError:
                    print(f"⚠️ 无效段落号: {part}", file=sys.stderr)
        before = len(changes)
        changes = [c for c in changes if c.get('paragraph_index', -1) in indices]
        print(f"📌 --paragraphs {args.paragraphs}: 过滤 {before}→{len(changes)} 处变更")

    # O7：--precheck 预检——逐段比对 changes 与原文，输出不匹配清单与相似度诊断
    if getattr(args, 'precheck', False):
        _pc = _precheck_changes(args.input, changes, getattr(args, 'changes', ''))
        if getattr(args, 'json', False):
            print(json.dumps(_pc, ensure_ascii=False, indent=2))
        else:
            print(f"🔍 changes 预检（--precheck）: 共 {_pc['total']} 处变更")
            print(f"  ✅ 完全匹配: {_pc['matched']} 处")
            print(f"  ❌ 不匹配: {_pc['mismatched']} 处")
            print(f"  ⚠️ 索引越界: {_pc['out_of_range']} 处")
            for it in _pc['items']:
                if it['status'] == 'ok':
                    continue
                print(f"  [{it['status']}] #{it['change_index']} pi={it['paragraph_index']} "
                      f"相似度 {it['similarity']}")
                print(f"      JSON: {it['original_text'][:60]}...")
                if it['para_text']:
                    print(f"      DOCX: {it['para_text'][:60]}...")
                print(f"      {it['detail']}")
            if _pc['mismatched'] or _pc['out_of_range']:
                print("  建议：修正 changes.json 的 original_text（需与原文段落文本完全一致），"
                      "或调整 paragraph_index 后重试")
        # 有未匹配/越界项时返回 1（供 Agent 感知）；全部匹配返回 0
        return 1 if (_pc['mismatched'] + _pc['out_of_range']) > 0 else 0

    # 预览：列出变更摘要
    print(f"📄 文件: {Path(args.input).name}")
    print(f"📝 变更: 共 {len(changes)} 处")
    for c in changes[:5]:
        pi = c.get("paragraph_index", "?")
        orig = c.get("original_text", "")[:40]
        opt = c.get("optimized_text", "")[:40]
        reason = c.get("reason", "")[:30]
        style = c.get("style", "")
        print(f"  #{pi} 原文: {orig}...")
        print(f"     → {opt}...")
        if reason:
            print(f"     说明: {reason}")
        if style:
            print(f"     风格: {style}")
    if len(changes) > 5:
        print(f"  ... 还有 {len(changes) - 5} 处变更未列出")

    # 预览模式：仅当不导出待办时才提前返回。
    # 2026-12-25 修复：原实现无条件 return，导致 `--output-tasks`（Agent 两阶段
    # 工作流的第一步：把"按语体审一遍"导出给调用方 LLM）在预览阶段就被截断，
    # 待办文件根本不生成——只有加上 --apply 才能导出，而 --apply 又会直接写文档。
    # 现在：纯预览仍快速返回；带 --output-tasks 则继续走到导出逻辑，导完再返回。
    if not args.apply and not getattr(args, 'output_tasks', ''):
        print()
        print("─── 预览模式 ───")
        print("以上是变更内容预览。")
        print("加 --apply 生成差异对比文档。")
        print("示例:")
        print(f"  python -m gongwen optimize-content {args.input} --changes {args.changes} --apply")
        return 0

    # 执行模式
    # v2.18：未指定 --output 时，产物落在原文档所在目录（此前为当前工作目录）
    # 2026-12-25：改用已解析的 style_name（含文种推断），不再只取 changes 的众数。
    # 原写法 `_extract_dominant_style(changes)` 在 changes 不带 style 时返回 None，
    # 文件名会变成"原名__2026-12-25_v1.docx"（双下划线 + 无风格标识）；
    # 且它与打印出来的"🎨 风格"可能不是同一个值，用户看到的和文件名对不上。
    out_name = args.output or (Path(args.input).parent /
                               _build_output_name(args.input, "B", style_name))

    # 改进 D：加载风格提示词（供 Agent/LLM 生成建议时参考，输出风格信息）
    # B29 修复：style_name 已在上方（--input-tasks 之前）提前计算，此处不再重复
    style_prompt = _load_style_prompt(style_name)
    if style_prompt:
        print(f"🎨 风格: {style_name}（已加载 style-prompts.md 对应提示词 {len(style_prompt)} 字）")
    else:
        print(f"🎨 风格: {style_name}（style-prompts.md 未找到对应段落）")
    # B1（路线 B）+ V3：--changes 路径风格增强。
    # 2026-12-25 修正：原实现只认 GONGWEN_LLM_API 一条路，未配置就打印
    # "未配置，跳过"，在 Agent 托管场景下是错的——此时 LLM 就是调用方本身，
    # 不该要求它再配一套 API。现按能力分三档：
    #   ① CLI 自调（配了 GONGWEN_LLM_API）：原行为，直接生成风格建议并追加；
    #   ② Agent 托管（未配 API，但有 --output-tasks）：导出风格增强待办，
    #      由调用方 LLM 处理后经 --input-tasks 回填；
    #   ③ 两者皆无：明确提示可选路径，不谎称"已跳过不影响"。
    _tasks_exported = False  # 阶段一是否已导出待办（决定是否提前返回）
    if style_prompt and not getattr(args, 'no_style_enhance', False):
        try:
            from engine.auto_optimizer import style_enhance_changes, llm_configured
            _tasks_path = getattr(args, 'output_tasks', '')
            if llm_configured():
                from engine.core.document.parser import parse_docx
                _se_model = parse_docx(str(args.input))
                _se_paras = [p.text for p in _se_model.paragraphs if p.text and p.text.strip()]
                style_changes = style_enhance_changes(_se_paras, style_prompt, changes,
                                                      style_name=style_name)
                if style_changes:
                    # V3：风格增强变更以独立修订作者"风格审校"注入
                    for _sc in style_changes:
                        _sc["revision_author"] = "风格审校"
                    changes.extend(style_changes)
                    print(f"🎨 风格增强: 追加 {len(style_changes)} 条风格级建议（修订作者：风格审校）")
            elif _tasks_path:
                # Agent 托管模式：把"按该风格审一遍"变成结构化待办交出去
                from engine.core.document.parser import parse_docx
                _se_model = parse_docx(str(args.input))
                # 只交正文类段落：标题/主送机关/落款/日期/版记等属结构要素，
                # 按风格改写只会破坏公文骨架（如把"各单位："改成一句"各部门："）
                _style_eligible = {
                    "body", "body_section", "heading1", "heading2", "heading3",
                    "heading4", "leadin", "attachment_body",
                }
                _se_paras = [
                    {"paragraph_index": p.index, "text": p.text}
                    for p in _se_model.paragraphs
                    if p.text and p.text.strip() and (p.role or "body") in _style_eligible
                ]
                _write_style_task(_tasks_path, style_name, style_prompt, _se_paras,
                                  getattr(args, 'perspective', ''), changes)
                print(f"🎨 风格增强: 已导出待办 {len(_se_paras)} 段 → {_tasks_path}"
                      f"（由调用方 LLM 按「{style_name}」处理，再经 --input-tasks 回填）")
                _tasks_exported = True
            else:
                print("🎨 风格增强: 无可用 LLM 通道，本条跳过")
                print("   → 在 Agent 中调用请加 --output-tasks <文件>：导出风格增强待办交 Agent 处理")
                print("   → 独立 CLI 使用请设置 GONGWEN_LLM_API（详见 doctor 输出）")
        except Exception as e:
            print(f"  ⚠️ 风格增强跳过（{e}）")

    # Agent 两阶段工作流的第一阶段到此结束：待办已导出，不再生成文档。
    # 若此时仍往下走，会在没有 --apply 的情况下构造输出名并尝试写盘。
    if _tasks_exported and not args.apply:
        print()
        print("─── 待办已导出（阶段一完成）───")
        print(f"  待办文件: {getattr(args, 'output_tasks', '')}")
        print("  下一步：按 style_prompt 处理 paragraphs → 回填 results →")
        print(f"  python -m gongwen optimize-content {args.input} "
              f"--changes {args.changes} --input-tasks {getattr(args, 'output_tasks', '')} --apply")
        return 0

    # 执行前硬门禁：所有来源（changes、LLM、input-tasks、风格增强）统一校验。
    # 不能在生成后再报告错段；任一不匹配都不写输出。
    if args.apply and changes:
        _guard = _precheck_changes(args.input, changes, getattr(args, 'changes', ''))
        if _guard['mismatched'] or _guard['out_of_range']:
            print("❌ 写回前校验失败：存在索引越界或原文不匹配，未生成输出", file=sys.stderr)
            for _item in _guard['items']:
                if _item['status'] != 'ok':
                    print(f"   变更 #{_item['change_index']} / 段落 {_item['paragraph_index']}："
                          f"{_item['detail']}", file=sys.stderr)
            return 1

    # --comment-mode：Word 原生批注模式（可审阅→接受/拒绝）
    if getattr(args, 'comment_mode', False):
        return _run_comment_mode(args, changes, out_name)

    # --tracked-change：Word 原生修订标记模式（审阅面板逐条接受/拒绝）
    if getattr(args, 'tracked_change', False):
        return _run_tracked_change_mode(args, changes, out_name)

    # --mode tracked：Word 原生修订（del/ins）+ 批注（修改说明）统一模式
    mode = getattr(args, 'mode', 'tracked')
    if mode == 'tracked':
        return _run_tracked_mode(args, changes, style_name, style_prompt, content_rules, doc_type, out_name)

    kwargs = {}
    if hasattr(args, 'disclaimer') and args.disclaimer is not None:
        kwargs['disclaimer'] = args.disclaimer
    if hasattr(args, 'force') and args.force:
        kwargs['force'] = True
    # P2 修复：传递优化视角/风格方向（写入修改说明【视角】标注）
    if hasattr(args, 'perspective') and args.perspective:
        kwargs['perspective'] = args.perspective
    create_diff_document(
        args.input,
        str(out_name),
        changes,
        keep_format=not args.optimize_format,
        **kwargs,
    )
    if not Path(out_name).is_file():
        print("❌ 差异对比文档未生成", file=sys.stderr)
        return 1
    return 0
    print(f"差异对比文档已生成: {out_name}")
    print(f"  共 {len(changes)} 处变更")

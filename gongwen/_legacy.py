#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# 公文文档格式化 Skill —— 中文公文全流程处理专家
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
# 本文件为独立发行版的入口，任何人克隆仓库后即可运行，
# 无需原桌面端项目、无需数据库、无需后端服务。

from gongwen.cli.helpers import (
    detect_doc_type as _detect_doc_type,
    build_output_name as _build_output_name,
    parse_config_overrides as _parse_config_overrides,
    load_rules_with_overrides as _load_rules_with_overrides,
)
__version__ = "2.38.1"
# 版本号应与 gongwen/__init__.py 保持一致，每次发版同步更新
"""
中文公文全流程处理专家 —— 基于 GB/T 9704《党政机关公文格式》国家标准。

支持格式检查与修复、内容润色（红色标注对比版）、模板生成、Markdown 转公文、
版头版记页码注入等完整能力。打包为可被 AI Agent 直接调用的 Skill，
完全自包含，克隆即用。

子命令：
  list-types                   列出所有支持的公文类型
  template  <type> -o out.docx 生成指定类型的标准公文模板
  parse     <in.docx>          解析文档为结构化 JSON（DocumentModel）
  check     <in.docx>          按规则检查格式问题（只读，不改文件）
  optimize  <in.docx> -o out   检查 + 自动修复 + 生成合规文档（支持 --layout 版式注入）
  generate  <model.json> -o    从 DocumentModel JSON 生成 .docx
  md2docx   <input.md> -o      将 Markdown 文本转为格式化的公文 .docx
  header    <in.docx>          注入版头：发文机关标志 + 发文字号 + 签发人 + 红色反线
  footer    <in.docx>          注入版记：抄送 + 印发机关 + 印发日期 + 分隔线
  pagenum   <in.docx>          注入页码：Word PAGE 域动态页码（居中 / 单右双左）
  rule-export <type>           导出某类型的合并规则为 YAML 用于二次定制
  rule-list                    列出三层规则（official / custom / user）
  rule-import <key> -f <file>  导入/保存自定义规则 YAML
  wizard    [--answers json]     向导式交互：A/B/C/D/E 路径引导 + 一键执行（--dry-run 只打印命令）
  font      [list|check|install] 公文标准字体管理（方正小标宋简体/仿宋_GB2312/楷体_GB2312）

示例：
  python -m gongwen list-types
  python -m gongwen template notice -o 通知模板.docx
  python -m gongwen check input.docx -t notice --json
  python -m gongwen optimize input.docx -o output.docx -t report
  cat input.md | python -m gongwen md2docx - -o 公文.docx    # 管道输入
  python -m gongwen header in.docx --org-name ×××办公厅 --doc-number "×××办发〔2026〕1号"
  python -m gongwen footer in.docx --cc 各省×× --printer ×××办公厅 --print-date 2026年7月23日
  python -m gongwen pagenum in.docx --alignment right
"""
import json  # noqa: E402
import logging  # noqa: E402
import re  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

# Re-export migrated functions for backward compatibility (tests access via gongwen._legacy)
from gongwen.cli.helpers import (  # noqa: E402, F401
    verify_output_fresh, safe_backup_input, safe_write_output,
    parse_version as _parse_version,
)
from gongwen.cli.style_helpers import _validate_changes_schema, _extract_content_rules  # noqa: E402, F401
from gongwen.cli.font_cmds import _is_font_installed, _get_fonts_dir  # noqa: E402, F401

_logger = logging.getLogger(__name__)

# ARCH-03 修复：通过 _bootstrap 统一管理 engine/ 路径和编码设置
# 消除各入口点重复的 sys.path.insert hack
import gongwen._bootstrap  # noqa: F401, E402  # 触发编码设置和路径引导

# 阶梯2：从 cli.helpers 导入提取的辅助函数（逐步消除单文件膨胀）

# 阶梯2：font 子命令迁移到 gongwen/cli/font_cmds.py

# 阶梯2：check-update 子命令迁移到 gongwen/cli/update_cmds.py

# 阶梯2：样式/内容辅助函数迁移到 gongwen/cli/style_helpers.py

# 阶梯2：review/fix/handoff 命令迁移到 gongwen/cli/review_cmds.py

# 阶梯2：misc 命令迁移到 gongwen/cli/misc_cmds.py

# 阶梯2：optimize-content 命令迁移到 gongwen/cli/content_cmds.py

# ---------------------------------------------------------------------------
#  以下辅助函数已迁移到 gongwen/cli/helpers.py（阶梯2 拆分）
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
#  子命令实现
# ---------------------------------------------------------------------------


def cmd_list_types(args):
    """列出所有支持的公文类型。"""
    from engine.core.rules.loader import list_available_types
    types = list_available_types()
    if args.json:
        print(json.dumps(types, ensure_ascii=False, indent=2))
    else:
        for t in types:
            print(t)


def cmd_template(args):
    """生成标准模板。

    - 公文类：走 template_builder，产出该文种的示范文本；
    - 非公文长文档（规则里带 skeleton.sections）：走 skeleton_builder，
      产出「封面 + 修订记录 + 目录 + 章节骨架 + 页脚页码」的可复用骨架。
    """
    from datetime import date as _dt
    from engine.core.document.generator import generate_docx

    doc_type = args.type
    rules = _load_rules_with_overrides(doc_type, getattr(args, "config_overrides", ""))

    if args.output:
        out = Path(args.output)
    else:
        today = _dt.today().strftime("%Y-%m-%d")
        out = Path(f"{doc_type}-模板_{today}_v1.docx")

    skeleton = (rules.get("skeleton") or {}).get("sections")
    if skeleton:
        from engine.skeleton_builder import build_skeleton_document
        build_skeleton_document(
            rules, output=out,
            title=getattr(args, "doc_title", None),
            project=getattr(args, "project", None),
            doc_no=getattr(args, "doc_no", None),
            unit=getattr(args, "unit", None),
            version=getattr(args, "version", None),
            with_hints=not getattr(args, "no_hints", False),
        )
        print(f"骨架模板已生成: {out} (类型: {doc_type}，{len(skeleton)} 章)")
        if getattr(args, "embed_fonts", False):
            from engine.font_embed import embed_for_output
            embed_for_output(str(out), enabled=True)
        return

    from engine.template_builder import create_template_document
    model = create_template_document(doc_type, rules)
    generate_docx(model, out)
    print(f"模板已生成: {out} (类型: {doc_type})")
    if getattr(args, "embed_fonts", False):
        from engine.font_embed import embed_for_output
        embed_for_output(str(out), enabled=True)


def cmd_parse(args):
    """解析文档为结构化 JSON。"""
    from engine.core.document.parser import parse_docx

    model = parse_docx(args.input)
    data = model.model_dump()
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    if getattr(args, "json", False):
        # --json：强制完整 JSON 到 stdout（即使指定了 -o），Agent 可统一解析
        print(text)
    elif args.output:
        parts = [f"{len(model.paragraphs)} 段落", f"{len(model.tables)} 表格"]
        if model.textboxes:
            parts.append(f"{len(model.textboxes)} 文本框")
        if model.revisions.has_revisions:
            parts.append(f"修订 {model.revisions.insert_count}+/{model.revisions.delete_count}-")
        print(f"已解析: {args.output} ({', '.join(parts)})")
    else:
        print(text)


def cmd_check(args):
    """检查文档格式（只读）。"""
    from engine.core.document.parser import parse_docx
    from engine.core.rules.engine import RuleEngine

    engine = RuleEngine()
    overrides = _parse_config_overrides(getattr(args, "config_overrides", ""))
    if overrides:
        engine.set_config_overrides(overrides)
    model = parse_docx(args.input)
    # v2.20：未指定 -t 时按"文件名关键词 + 结构特征"自动识别（与 optimize 一致）
    # v2.21：把已解析的 model 传入，结构判定不再二次解析文档
    doc_type, type_source = _detect_doc_type(args.input, args.doc_type or None, model)
    issues = engine.check(model, doc_type)

    if args.severity:
        issues = [i for i in issues if i.severity == args.severity]

    # V2.14：未知公文类型显式警告（拼错类型不再静默回退 common）
    _warn_unknown_doc_type(doc_type)

    if args.json:
        results = [{
            "severity": i.severity, "rule_id": i.rule_id, "name": i.name,
            "check_type": i.check_type, "location": i.location,
            "original": i.original_text, "suggested": i.suggested_fix,
            "reason": i.reason,
        } for i in issues]
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        print(f"文种：{doc_type}（{type_source}）")
        p0 = sum(1 for i in issues if i.severity == "P0")
        p1 = sum(1 for i in issues if i.severity == "P1")
        p2 = sum(1 for i in issues if i.severity == "P2")
        print(f"检查完成: {len(issues)} 个问题 (P0:{p0}, P1:{p1}, P2:{p2})")
        for i in issues:
            print(f"  [{i.severity}] {i.rule_id}: {i.name} @ {i.location}")
            print(f"       实际: {i.original_text}  → 期望: {i.suggested_fix}")
        # V2.14：读取可见性提示——文本框/修订不静默忽略
        _print_read_visibility_hints(model)


def _print_read_visibility_hints(model):
    """V2.14：解析层读取可见性提示。

    文本框（红头/发文字号）与修订（w:ins/w:del）是公文流转的高频信息载体，
    此前在解析层静默丢失；现在解析可见，这里向用户显式告知降级/注意事项。
    """
    if model.textboxes:
        empty = [tb for tb in model.textboxes if not (tb.text or '').strip()]
        if empty:
            print(f"  [提示] 检测到 {len(empty)} 个空文本框（红头/发文字号可能缺失）")
    if model.revisions.has_revisions:
        authors = '、'.join(model.revisions.authors) or '未知'
        print(f"  [提示] 文档含修订 {model.revisions.insert_count} 处新增 / "
              f"{model.revisions.delete_count} 处删除（作者: {authors}）；"
              f"检查基于当前可见内容，建议先接受/拒绝修订后再处理")


def _warn_unknown_doc_type(doc_type):
    """V2.14：未知公文类型显式警告（此前静默回退 common 规则，拼错类型难发现）。"""
    if not doc_type:
        return None
    from engine.core.rules.loader import list_available_types
    known = list_available_types()
    if doc_type not in known:
        # 警告必须走 stderr：stdout 是 --json 数据通道，混入文本会破坏解析契约
        print(f"  ⚠️ 警告: 未知公文类型「{doc_type}」，已回退使用通用规则"
              f"（python -m gongwen list-types 查看 {len(known)} 类）", file=sys.stderr)
        from engine.diagnostics import add as _diag_add
        _diag_add("doc_type_fallback", "未知公文类型，已回退通用规则",
                  doc_type=doc_type[:40])
        return doc_type
    return None


def cmd_optimize(args):
    """检查 + 修复 + 生成（格式优化，不改内容）。

    默认预览模式：检测类型 → 检查问题 → 列出摘要 → 提示下一步。
    加 --apply 才真正执行修复并生成文件。
    --verify：执行后自动 check 输出文件，存在 P0 时退出码非 0（单命令闭环）。
    --json：输出结构化结果（Agent 可机器解析）。
    """
    from engine.core.document.parser import parse_docx
    from engine.core.document.generator import generate_docx
    from engine.core.rules.engine import RuleEngine

    is_json = bool(getattr(args, "json", False))
    engine = RuleEngine()
    # 应用 DSH 配置覆盖到规则引擎
    overrides = _parse_config_overrides(getattr(args, "config_overrides", ""))
    if overrides:
        engine.set_config_overrides(overrides)
    input_path = Path(args.input)
    out = Path(args.output) if args.output else input_path.parent / _build_output_name(input_path, "A")

    # 确定文档类型（共享辅助函数，优先 -t 参数，其次文件名/结构推断）
    # v2.21：先解析再识别，把 model 传给结构判定，避免同文档被解析两次
    model = parse_docx(str(input_path))
    doc_type, type_source = _detect_doc_type(input_path, args.doc_type, model)

    # V2.14：未知公文类型显式警告（拼错类型不再静默回退 common）
    _warn_unknown_doc_type(doc_type)

    # 解析文档并检查
    issues = engine.check(model, doc_type)

    p0 = [i for i in issues if i.severity == "P0"]
    p1 = [i for i in issues if i.severity == "P1"]
    p2 = [i for i in issues if i.severity == "P2"]

    # 版式配置只解析一次；显式指定但不可读时，在任何输出前失败。
    layout_parts: list = []
    layout_config: dict = {}
    if getattr(args, "layout", None):
        try:
            layout_config = json.loads(Path(args.layout).read_text(encoding="utf-8"))
            if not isinstance(layout_config, dict):
                raise ValueError("版式配置必须是 JSON 对象")
            layout_parts = [k for k in ("header", "footer", "page_number") if k in layout_config]
        except (OSError, ValueError) as e:  # 读文件失败 / JSON 非法（审计 P1-B 收窄）
            print(f"  ❌ 版式配置读取失败（{e}），未生成输出", file=sys.stderr)
            from engine.diagnostics import add as _diag_add
            _diag_add("layout_config_read_failed", "版式配置读取失败，未生成输出",
                      file=str(args.layout), error=str(e)[:100])
            return 2

    result = {
        "command": "optimize",
        "input": str(input_path),
        "output": str(out),
        "doc_type": doc_type,
        "type_source": type_source,
        "issues": len(issues),
        "p0": len(p0), "p1": len(p1), "p2": len(p2),
        "applied": bool(getattr(args, "apply", False)),
        "layout": layout_parts or None,
        "fixed": 0, "cleaned": 0, "bolded": 0, "blank_lines": 0,
        "ai_declaration_removed": bool(getattr(args, "remove_ai_declaration", False)),
        "fonts_embedded": None,
        "verified": None, "verify_issues": None,
        "verify_executed": False, "verify_passed": False,
        "verify_p0": None, "verify_p1": None, "verify_p2": None,
        "verify_error": None,
        # V2.14：读取可见性（文本框/修订）——供 Agent 感知解析降级
        "textboxes": len(model.textboxes),
        "revisions": ({
            "has": True,
            "insert": model.revisions.insert_count,
            "delete": model.revisions.delete_count,
            "authors": model.revisions.authors,
        } if model.revisions.has_revisions else None),
    }

    # === 预览信息（--json 时不打印人类文本）===
    if not is_json:
        print(f"📄 文件: {input_path.name}")
        print(f"🔍 类型: {doc_type}（{type_source}）")
        print(f"📊 问题: 共 {len(issues)} 项（P0:{len(p0)}, P1:{len(p1)}, P2:{len(p2)}）")
        if issues:
            print("  P0 示例（必须修复）:")
            for i in p0[:3]:
                print(f"    - {i.name} @ {i.location}")
            if p1:
                print("  P1 示例（建议修复）:")
                for i in p1[:3]:
                    print(f"    - {i.name} @ {i.location}")
        if layout_parts:
            print(f"🎨 版式注入: {', '.join(layout_parts)}")
        # V2.14：读取可见性提示（文本框/修订不静默忽略）
        _print_read_visibility_hints(model)

    if not args.apply:
        if not is_json:
            print()
            print("─── 预览模式 ───")
            print("以上是本次将要修复的内容预览。")
            print("加 --apply 执行修复，或指定 -t 切换公文类型。")
            print("示例:")
            print(f"  python -m gongwen optimize {args.input} -t notice --apply")
            print(f"  python -m gongwen optimize {args.input} -o 成品.docx --apply --layout 版式.json")
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    # === 执行模式 ===
    selected = args.selected_rules.split(",") if args.selected_rules else None
    try:
        _, fixed = engine.check_and_fix(model, doc_type, selected)
    except ValueError as exc:
        print(f"❌ 规则选择/执行参数错误：{exc}", file=sys.stderr)
        return 2
    fix_stats = engine.get_last_fix_stats()
    if fix_stats["errors"]:
        print(f"❌ 有 {fix_stats['errors']} 条规则修复失败，已停止生成以避免不完整输出",
              file=sys.stderr)
        return 1
    # 清理路径 B 遗留的修改说明段落和删除线标记（确保干净成品）
    from engine.core.document.modifier import clean_path_b_markers, bold_first_sentence_of_body
    cleaned = clean_path_b_markers(fixed)
    # B-03（方案八）：optimize 增加首句加粗能力——修复后补齐缺失的首句加粗，
    # 与 fix-common 行为对齐（speech 文种跳过：整段加粗为朗读件规范）
    n_bold = 0
    # v2.19：非公文类长文档不做首句加粗（首句加粗是公文正文的行文规范，
    # 技术方案/实施方案/导则的加粗由作者按内容决定）
    _NO_BOLD_TYPES = ('speech', 'host_speech', 'technical_proposal',
                      'implementation_plan', 'guideline')
    if doc_type not in _NO_BOLD_TYPES:
        n_bold = bold_first_sentence_of_body(fixed)
    # 改动9：按 blank_line_rules 配置主动插入必要空行（单位排版规范：标题前后/落款前/附件后）
    try:
        from engine.core.document.modifier import _insert_blank_lines
        from engine.core.rules.manager import load_rules_merged as _lrm
        n_blank = _insert_blank_lines(fixed, _lrm(doc_type))
    except Exception as e:  # noqa: BLE001 - 装饰性增强失败不阻断出文（已记入 diagnostics）
        n_blank = 0
        from engine.diagnostics import add as _diag_add
        _diag_add("blank_lines_failed", "补空行步骤失败，已跳过", error=str(e)[:100])
    generate_docx(fixed, str(out), no_ai_declaration=getattr(args, "remove_ai_declaration", False))

    result["fixed"] = fix_stats["applied"]
    result["fix_skipped"] = fix_stats["skipped"]
    result["fix_errors"] = fix_stats["errors"]
    result["cleaned"] = cleaned
    result["bolded"] = n_bold
    result["blank_lines"] = n_blank

    if not is_json:
        print(f"✅ 优化完成: {out}")
        print(f"  实际修复 {fix_stats['applied']} 项；跳过 {fix_stats['skipped']} 项；"
              f"失败 {fix_stats['errors']} 项（原检查 P0:{len(p0)}, P1:{len(p1)}, P2:{len(p2)}）")
        if cleaned:
            print(f"  清理 {cleaned} 处路径B标记")
        if n_bold:
            print(f"  首句加粗 {n_bold} 处")
        if n_blank:
            print(f"  补齐空行 {n_blank} 处")
        if getattr(args, "remove_ai_declaration", False):
            print("  AI声明段: 已移除（--remove-ai-declaration）")

    if getattr(args, "layout", None):
        layout = layout_config
        from engine.inject import inject_header, inject_footer, inject_page_number
        if layout.get("header"):
            inject_header(str(out), layout["header"])
            if not is_json:
                print("  版头已注入")
        if layout.get("footer"):
            inject_footer(str(out), layout["footer"])
            if not is_json:
                print("  版记已注入")
        if layout.get("page_number"):
            inject_page_number(str(out), layout["page_number"])
            if not is_json:
                print("  页码已注入")

    # 可选：字体子集嵌入（放在版式注入之后——页眉页脚会引入新字符）
    if getattr(args, "embed_fonts", False) and out.exists():
        from engine.font_embed import embed_for_output
        _fe = embed_for_output(str(out), enabled=True, quiet=is_json)
        result["fonts_embedded"] = sorted(_emb) if isinstance((_emb := (_fe or {}).get("embedded", {})), dict) else None

    # === 验证闭环（--verify，路径 A 单命令）===
    if getattr(args, "verify", False) and out.exists():
        result["verify_executed"] = True
        try:
            v_model = parse_docx(str(out))
            v_issues = engine.check(v_model, doc_type)
            v_p0 = sum(1 for i in v_issues if i.severity == "P0")
            v_p1 = sum(1 for i in v_issues if i.severity == "P1")
            v_p2 = sum(1 for i in v_issues if i.severity == "P2")
            result["verified"] = True
            result["verify_passed"] = (v_p0 == 0)
            result["verify_issues"] = len(v_issues)
            result["verify_p0"] = v_p0
            result["verify_p1"] = v_p1
            result["verify_p2"] = v_p2
            if not is_json:
                print(f"✅ 验证: {len(v_issues)} 项（P0:{v_p0}, P1:{v_p1}, P2:{v_p2}）")
                if v_p0:
                    print("  ⚠️ 仍存在 P0 必须修复项，请检查输出文档")
        except Exception as e:
            result["verified"] = False
            result["verify_error"] = str(e)
            if not is_json:
                print(f"  ⚠️ 验证失败（{e}）", file=sys.stderr)

    # 审计 P1-C：静默降级事件随 JSON 输出，Agent 调用方才能感知
    from engine.diagnostics import json_or_none as _diag_json
    result["warnings"] = _diag_json()
    if is_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))

    # 验证异常或存在 P0 都非零，供 Agent 判断交付质量
    if result.get("verify_executed") and not result.get("verified"):
        return 1
    if result.get("verified") and (result.get("verify_p0") or 0) > 0:
        return 1
    return 0


def cmd_generate(args):
    """从 DocumentModel JSON 生成 .docx。"""
    from engine.core.document.models import DocumentModel
    from engine.core.document.generator import generate_docx

    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    model = DocumentModel(**data)
    if args.output:
        out = Path(args.output)
    else:
        stem = Path(args.input).stem.replace(".model", "").replace("_model", "")
        out = Path(args.input).parent / f"{stem}_生成.docx"
    generate_docx(model, out)
    # O1 防编造机检（词表级 MVP）：--no-fabrication 显式开启；只提示不阻断
    if getattr(args, "no_fabrication", False):
        from engine.fabrication_check import check_paragraph_texts
        fab = check_paragraph_texts([p.text for p in model.paragraphs],
                                    source=str(out))
        print(fab.summary_text())
    print(f"文档已生成: {out}")


# ===== md2docx 阶段化子函数（审计 P2-B 拆分）=====
# 纯代码移动：行为由全量测试套件 + manual_word_e2e 锁定，本段不含新逻辑。
# 动机：cmd_md2docx 曾 504 行 / 圈复杂度 154，按生成管线阶段切出，主函数只留编排。

_MD_SALUTATION_EXCLUDE_WORDS = (
    '按照', '根据', '遵照', '依据', '为了', '为贯彻', '为落实', '为认真',
    '为深入', '为切实', '为全面', '经', '据', '奉', '针对', '基于', '鉴于',
    '综上', '为此', '对此', '结合', '围绕', '因此', '故', '由此可见', '从上述',
    # 与 md2docx_render._SALUTATION_EXCLUDE_RE 同步：补"为+动词"导语词，
    # 避免"为做好…现函告如下："被误判为称呼段（丢首行缩进）
    '为做好', '为进一步', '为持续', '为扎实', '为全力', '为加快', '为加强',
    '为规范', '为提升',
)
# 以"…如下："结尾的短段必是导语（"现将有关事项通知如下："），绝不可能是主送机关
# （与 md2docx_render._SALUTATION_LEADIN_END_RE 同步）
_MD_SALUTATION_LEADIN_END_RE = re.compile(r'(如下|如下事项|下列事项)[：:]\s*$')
_MD_BOLD_LEADIN = {
    # P2-18：领句段字体保持仿宋_GB2312（正文字体）仅加粗——用楷体会触发
    # parser 楷体标题判定 / CHK-C004 正文字体误报
    '一是': '仿宋_GB2312', '二是': '仿宋_GB2312', '三是': '仿宋_GB2312',
    '四是': '仿宋_GB2312', '五是': '仿宋_GB2312',
    '第一，': '仿宋_GB2312', '第二，': '仿宋_GB2312', '第三，': '仿宋_GB2312',
    '一要': '仿宋_GB2312', '二要': '仿宋_GB2312', '三要': '仿宋_GB2312',
}
_CN_DIGIT = '〇一二三四五六七八九十廿卅'
# 成文日期识别：阿拉伯数字（2026年12月16日）与中文数字（二〇二六年十二月十五日）双兼容。
# 此前仅认阿拉伯数字，中文数字日期的落款不进入内联落款识别 → 落款按正文左对齐 16pt 渲染，
# 未套用居中/小标宋样式（用户实测通知样张落款不当）。
_MD_DATE_ONLY_RE = re.compile(
    r'^\s*(?:\d{4}|[' + _CN_DIGIT + r']{4})年'
    r'(?:\d{1,2}|[' + _CN_DIGIT + r']{1,3})月'
    r'(?:\d{1,2}|[' + _CN_DIGIT + r']{1,3})日\s*$')


def _md2docx_read_input(args):
    """读取输入（FIX-C001：utf-8-sig 剥 BOM——BOM 使 # 标题正则失配）。"""
    input_src = args.input
    if input_src == "-":
        raw = sys.stdin.buffer.read()
        return raw.decode("utf-8-sig"), "stdin"
    return Path(input_src).read_text(encoding="utf-8-sig"), input_src


def _md2docx_frontmatter(text, args, doc_type):
    """解析 Front Matter；返回 (lines, doc_type, recipients, signer, doc_date, attachments)。

    doc_type 变化时由调用方重载规则（v2.18 修复：FM 的 doc_type 此前被静默忽略）。
    """
    recipients = args.recipients or []
    signer = args.signer or ""
    doc_date = args.date or ""
    attachments = args.attachments or []
    fm_title = ""
    lines = text.split("\n")
    if lines and lines[0].strip() == "---":
        end_idx = None
        front_matter = {}
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                end_idx = i
                break
            if ":" in lines[i]:
                key, _, val = lines[i].partition(":")
                k = key.strip()
                v = val.strip().strip('"').strip("'")
                if v:
                    front_matter[k] = v
        if end_idx:
            lines = lines[end_idx + 1:]
            doc_type = front_matter.get("doc_type") or front_matter.get("type") or doc_type
            recipients = front_matter.get("recipients", recipients)
            signer = front_matter.get("signer", signer)
            doc_date = front_matter.get("date", doc_date)
            attachments = front_matter.get("attachments", attachments)
            fm_title = front_matter.get("title") or front_matter.get("doc_title") or ""
    # 成文日期统一规范成「YYYY年M月D日」：命令行 --date 与 Front Matter date 同此一处收口。
    # 此前 ISO 写法（2026-03-01）会原样排进正文，与 GB/T 9704 不符且检查不报。
    from gongwen.cli.draft_cmds import normalize_cn_date
    doc_date = normalize_cn_date(doc_date)
    return lines, doc_type, recipients, signer, doc_date, attachments, fm_title


def _md2docx_typography(rules):
    """v2.18：字号/行距/落款字体取自规则配置段——讲话稿/主持词为台前朗读件
    （正文与各级标题 18pt、标题 24pt）；常规文种 16pt/22pt、行距 30pt（GB/T 9704）。"""
    from types import SimpleNamespace
    from engine.utils.parse import parse_pt as _ppt
    _b = rules.get("body", {}) or {}
    _t = rules.get("doc_title", {}) or {}
    _s = rules.get("signature", {}) or {}
    _d = rules.get("date", {}) or {}
    return SimpleNamespace(
        line=_ppt(_b.get("line_spacing", 30)) or 30.0,
        body_pt=_ppt(_b.get("size", 16)) or 16.0,
        title_pt=_ppt(_t.get("size", 22)) or 22.0,
        sig_pt=_ppt(_s.get("size", 18)) or 18.0,
        sig_font=_s.get("font", "仿宋_GB2312"),
        date_pt=_ppt(_d.get("size", 16)) or 16.0,
        date_font=_d.get("font", "仿宋_GB2312"),
        date_align=_d.get("align", "right"),
        sig_align=_s.get("align", "center"),
    )


def _md2docx_recipient_text(recipients):
    """主送机关归一："各单位,各部门" → ["各单位","各部门"] → "各单位、各部门："。"""
    rcp = recipients
    if isinstance(rcp, str) and rcp:
        rcp = [p.strip() for p in rcp.replace("，", ",").split(",") if p.strip()]
    if isinstance(rcp, list) and rcp:
        return "、".join(rcp) + "："
    return ""


def _md2docx_body_paragraphs(model, lines, typo):
    """正文行 → 段落（每行一段，空行跳过）。"""
    from engine.core.document.models import Paragraph, ParagraphFormat, Run, RunFormat
    para_offset = len(model.paragraphs)
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        model.paragraphs.append(Paragraph(
            index=para_offset + i, text=stripped, role="body",
            runs=[Run(index=0, text=stripped, format=RunFormat())],
            format=ParagraphFormat(alignment="justify", line_spacing_pt=typo.line),
        ))


def _md2docx_speech_heading(model, doc_type, speaker, date, typo):
    """在朗读件标题之后加入用户明确提供的题头信息，不生成任何身份数据。"""
    if not (speaker or date):
        return
    if doc_type not in ("speech", "host_speech"):
        raise ValueError("--speech-speaker/--speech-date 仅用于讲话稿或主持词")
    from gongwen.cli.speech_heading import speech_heading_lines
    from engine.core.document.models import Paragraph, ParagraphFormat, Run, RunFormat
    rows = speech_heading_lines(speaker, date)
    # 标题可能多行；题头应插在连续标题之后、正文称谓之前。
    titles = [i for i, p in enumerate(model.paragraphs)
              if p.role == "title" or (p.is_heading and p.heading_level == 0)]
    pos = max(titles) + 1 if titles else 0
    for j, text in enumerate(rows):
        model.paragraphs.insert(pos + j, Paragraph(
            index=0, text=text, role="speaker_info" if j == 0 and speaker else "speech_date",
            runs=[Run(index=0, text=text,
                      format=RunFormat(font_name="楷体_GB2312", font_size_pt=18))],
            format=ParagraphFormat(alignment="center", first_line_indent_pt=0,
                                   line_spacing_pt=30),
        ))
    for table in model.tables:
        if getattr(table, "insert_after_index", -1) >= pos:
            table.insert_after_index += len(rows)
    for i, para in enumerate(model.paragraphs):
        para.index = i


def _md2docx_apply_frontmatter_title(model, title_text, typo):
    """front matter 的 `title:` 作为公文标题落盘（此前该字段被读取后从未使用）。

    Markdown 正文里常不写 `# 标题`（或正文首段就是主送机关），此时标题只能来自
    front matter。此处把 title 写入文档：若正文已有 level=0 标题则不改（以正文为准），
    否则在首个正文段之前插入居中大标题段。
    """
    from engine.core.document.models import Paragraph, ParagraphFormat, Run, RunFormat
    _title = (title_text or "").strip()
    if not _title:
        return
    if any(getattr(p, 'is_heading', False) and p.heading_level == 0
           for p in model.paragraphs):
        return
    _pos = next((i for i, p in enumerate(model.paragraphs) if (p.text or "").strip()),
                len(model.paragraphs))
    for _t in model.tables:
        if getattr(_t, 'insert_after_index', -1) >= _pos:
            _t.insert_after_index += 1
    model.paragraphs.insert(_pos, Paragraph(
        index=_pos, text=_title, role="title", is_heading=True, heading_level=0,
        runs=[Run(index=0, text=_title,
                  format=RunFormat(font_name="方正小标宋简体",
                                   font_size_pt=typo.title_pt))],
        format=ParagraphFormat(alignment="center", first_line_indent_pt=0,
                               line_spacing_pt=typo.line),
    ))
    for _i, _p in enumerate(model.paragraphs):
        _p.index = _i


def _md2docx_ensure_title(model, typo):
    """Markdown 未用 # 标记标题时，自动将首个正文段落设为标题。

    V2.3 修复：首个正文段可能是主送机关（"市发展改革委："）或导语，不能一律当标题。
    此前把主送机关提成 22pt 方正小标宋居中，导致正文里出现反常的大字号标题行，
    用户感知为"字体混乱"。现按以下顺序处理：
      1) 跳过主送机关/称呼段候选（冒号结尾短段、非导语）；
      2) 跳过导语段（"按照/根据/为贯彻…"开头）；
      3) 仍无标题时，才取第一个满足标题特征的段落（有实质长度、不带句末标点）。
    """
    has_title = any(getattr(p, 'is_heading', False) and p.heading_level == 0
                    for p in model.paragraphs)
    if has_title:
        return
    for para in model.paragraphs:
        if not para.text.strip() or getattr(para, 'role', None) != 'body':
            continue
        _t = para.text.strip()
        # 主送机关/称呼段：短、以全角或半角冒号结尾、且不是导语
        if (len(_t) <= 50 and _t.endswith(('：', ':'))
                and not _t.startswith(_MD_SALUTATION_EXCLUDE_WORDS)
                and not _MD_SALUTATION_LEADIN_END_RE.search(_t)):
            continue
        # 导语段：以"根据/按照/为…"开头，结尾常为"…如下："
        if _t.startswith(_MD_SALUTATION_EXCLUDE_WORDS):
            continue
        # 明显是正文句子（较长或带句末标点）也不当标题
        if len(_t) > 50 or _t.endswith(('。', '；', '！', '？', '.', ';')):
            continue
        para.role = 'title'
        para.is_heading = True
        para.heading_level = 0
        # 设置物理格式，确保 round-trip 后能被解析器正确识别
        para.format.alignment = 'center'
        for r in para.runs:
            r.format.font_name = '方正小标宋简体'
            r.format.font_size_pt = typo.title_pt
        break


def _md2docx_insert_recipient(model, rcp_text, typo):
    """主送机关插到标题之后（V2.3：原先 append 在头部会排在标题前且与内联称呼重复）。"""
    from engine.core.document.models import Paragraph, ParagraphFormat, Run, RunFormat
    if not rcp_text:
        return
    _title_idx = next((i for i, _p in enumerate(model.paragraphs)
                       if getattr(_p, 'is_heading', False) and _p.heading_level == 0), None)
    if _title_idx is None:
        return
    # 标题后已有内联主送机关（role=recipient 或冒号结尾短文本且非导语）→ 原位覆盖去重
    _existing_idx = None
    for _j in range(_title_idx + 1, min(_title_idx + 5, len(model.paragraphs))):
        _q = model.paragraphs[_j]
        _qt = (_q.text or "").strip()
        if not _qt:
            continue
        _looks_sal = (_q.role == "recipient") or (
            _q.role in (None, "body")
            and len(_qt) <= 50
            and _qt.endswith(("：", ":"))
            and not _qt.startswith(_MD_SALUTATION_EXCLUDE_WORDS)
        )
        if _looks_sal:
            _existing_idx = _j
        break  # 标题后第一个非空段若不像称呼段，不再继续找
    if _existing_idx is not None:
        _ep = model.paragraphs[_existing_idx]
        _ep.text = rcp_text
        _ep.role = "recipient"
        if _ep.runs:
            _ep.runs[0].text = rcp_text
            _ep.runs[0].format.font_name = "仿宋_GB2312"
            _ep.runs[0].format.font_size_pt = typo.body_pt
        if _ep.format is None:
            _ep.format = ParagraphFormat()
        _ep.format.first_line_indent_pt = 0
    else:
        # 标题后没有称呼段 → 在标题后插入（平移后续表格锚点）
        _pos = _title_idx + 1
        for _t in model.tables:
            if getattr(_t, 'insert_after_index', -1) >= _pos:
                _t.insert_after_index += 1
        model.paragraphs.insert(_pos, Paragraph(
            index=_pos, text=rcp_text, role="recipient",
            runs=[Run(index=0, text=rcp_text,
                      format=RunFormat(font_name="仿宋_GB2312", font_size_pt=typo.body_pt))],
            format=ParagraphFormat(alignment="justify", first_line_indent_pt=0,
                                   line_spacing_pt=typo.line),
        ))


def _md2docx_bold_leadins(model, typo):
    """领句加粗（"一是/二是/第一，"等；P2-18：字体保持正文仿宋仅加粗）。"""
    from engine.core.document.models import Run, RunFormat
    for para in model.paragraphs:
        txt = para.text.strip()
        matched = next((p for p in _MD_BOLD_LEADIN if txt.startswith(p)), None)
        if not matched or not para.runs:
            continue
        pi = txt.find('。')
        if pi == -1:
            continue
        lead_in, remaining = txt[:pi + 1], txt[pi + 1:]
        if not remaining:
            continue
        para.runs[0].text = lead_in
        para.runs[0].format.bold = True
        para.runs[0].format.font_name = _MD_BOLD_LEADIN[matched]
        para.runs[0].format.font_size_pt = typo.body_pt
        # 余下部分沿用领句字体（一律仿宋正文），整段统一且符合 CHK-C004
        para.runs.append(Run(
            index=len(para.runs), text=remaining,
            format=RunFormat(font_name=_MD_BOLD_LEADIN[matched], font_size_pt=typo.body_pt),
        ))


def _md2docx_signature_insert_pos(model):
    """落款插入点：附件分页段（---）或附件标题（# 附件：）之前，默认文档末尾。"""
    for _i, _p in enumerate(model.paragraphs):
        _t = (_p.text or "").strip()
        if (getattr(_p, "page_break", False)
                or (getattr(_p, "is_heading", False) and _t.startswith("附件"))):
            return _i
    return len(model.paragraphs)


def _md2docx_mark_contact_notes(model, typo):
    """v2.36.2：附注段（"（联系人：…）"/"联系人：…"）标为 notes。

    位置不硬编码——由草稿位置决定（正式发文实测三种排法：正文尾部按正文格式、
    落款之后居中、或落款之后继承默认）。此处只标角色：
    - 位于成文日期之后（落款区）→ 居中无缩进（湘西州/测试赛督办函定稿实测）
    - 位于日期之前（正文尾部）→ 保持正文格式（首行缩进 2 字）
    """
    from engine.core.document.models import ParagraphFormat

    date_idx = None
    for i, p in enumerate(model.paragraphs):
        t = (p.text or '').strip()
        if getattr(p, 'role', None) == 'date' or _MD_DATE_ONLY_RE.match(t):
            date_idx = i
            break
    for i, p in enumerate(model.paragraphs):
        t = (p.text or '').strip()
        if not (t.startswith(("（联系人", "(联系人", "联系人："))
                and getattr(p, 'role', None) in (None, 'body')):
            continue
        p.role = 'notes'
        if p.format is None:
            p.format = ParagraphFormat()
        if date_idx is not None and i > date_idx:
            # 落款区：居中、无缩进
            p.format.alignment = 'center'
            p.format.first_line_indent_pt = 0
            p.format.left_indent_pt = 0
        # 正文区：沿用 body 格式（首行缩进 2 字、两端对齐），不改


def _md2docx_split_attachment_titles(model, typo):
    """v2.36.2：把"# 附件N：名称"标题拆为附件标识行 + 附件名称行（真实发文定稿排法）。

    省运会督办函定稿实测（03_发文管理/发文）：附件页首行为黑体三号顶格"附件："标识行
    （附录标题样式），次行为方正小标宋简体二号居中的附件名称（Title 样式），再接附件
    表格。此前"附件1：xxx"整行小标宋居中，缺黑体标识行，与单位实际发文不符。
    - 标识行：有编号写"附件N"、无编号写"附件："，role=attachment_label
    - 名称行：role=attachment_title（渲染为小标宋二号居中）
    """
    from engine.core.document.models import Paragraph, ParagraphFormat, Run, RunFormat
    orig_paras = list(model.paragraphs)
    rebuilt: list = []
    _pending_pb = False  # 前方"---"分页空段的分页标记，转移到附件标识行
    # v2.36.2 修复：拆分/丢弃段落后段落总数变化，须记录"原段索引 → 重建后末段索引"
    # 的映射，才能把表格 insert_after_index 从旧编号平移到新编号——否则附件表格会
    # 插在"附件N"标识行与名称行之间（用户实测：附件名称跑到表格下方）。
    old_to_lastnew: dict[int, int] = {}
    for orig_i, p in enumerate(orig_paras):
        # "---"分隔线已转为 page_break=True 的空段：不直接输出，标记待转移
        if (getattr(p, 'page_break', False)
                and not (p.text or '').strip()):
            _pending_pb = True
            continue
        m = None
        if (getattr(p, 'is_heading', False)
                and getattr(p, 'heading_level', None) == 0):
            m = re.match(r'^附件(\d*)[：:]\s*(.+)$', (p.text or '').strip())
        if not m:
            old_to_lastnew[orig_i] = len(rebuilt)
            rebuilt.append(p)
            continue
        num, name = m.group(1), m.group(2).strip()
        label_text = f'附件{num}' if num else '附件：'
        label = Paragraph(
            index=0, text=label_text, role='attachment_label',
            is_heading=False, heading_level=None,
            page_break=_pending_pb or bool(getattr(p, 'page_break', False)),
            runs=[Run(index=0, text=label_text,
                      format=RunFormat(font_name='黑体', font_size_pt=16))],
            format=ParagraphFormat(alignment='left', line_spacing_pt=typo.line,
                                   first_line_indent_pt=0, left_indent_pt=0),
        )
        _pending_pb = False
        title = Paragraph(
            index=0, text=name, role='attachment_title',
            runs=[Run(index=0, text=name,
                      format=RunFormat(font_name='方正小标宋简体', font_size_pt=22))],
            format=ParagraphFormat(alignment='center', line_spacing_pt=30),
        )
        rebuilt.append(label)
        rebuilt.append(title)
        old_to_lastnew[orig_i] = len(rebuilt) - 1  # 表格应跟在该附件名称行之后
    _n_orig = len(orig_paras)
    model.paragraphs = rebuilt
    _n_new = len(rebuilt)
    for _i, _p in enumerate(model.paragraphs):
        _p.index = _i
    # 同步平移表格锚点：旧 insert_after_index → 重建后的新索引
    for _t in getattr(model, 'tables', []) or []:
        _a = getattr(_t, 'insert_after_index', -1)
        if _a is None or _a < 0:
            continue
        if _a >= _n_orig:
            _t.insert_after_index = _n_new  # 原"文末"锚点仍指向新文末
        elif _a in old_to_lastnew:
            _t.insert_after_index = old_to_lastnew[_a]
        else:
            # 锚点恰为被丢弃的分页空段：取 <= _a 的最近有效原段的末位
            _prev = max((k for k in old_to_lastnew if k <= _a), default=None)
            _t.insert_after_index = old_to_lastnew[_prev] if _prev is not None else 0
        if _t.insert_after_index > _n_new:
            _t.insert_after_index = _n_new


def _md2docx_hanging_attachment_notes(model, typo):
    """v2.36.2：附件说明续行悬挂对齐——与首行"1."编号对齐（GB/T 9704 回行规则）。

    首行"附件：1.xxx"左空二字；续行"2.xxx"左缩进 = 左空二字 + "附件："宽度
    （3字）= 5em，使"2."与"1."纵向对齐。此前续行同样左空二字，编号不对齐。
    注意：md2docx 流程不经过 parser 角色判定，此处按文本上下文识别（不依赖 role）：
    "附件："开头段之后的连续编号段即为续行。
    """
    from engine.core.document.models import ParagraphFormat
    body_pt = typo.body_pt
    in_note_block = False
    for p in model.paragraphs:
        t = (p.text or '').strip()
        if not t:
            continue
        if re.match(r'^附件[：:]', t):
            in_note_block = True
            if p.format is None:
                p.format = ParagraphFormat()
            p.format.first_line_indent_pt = 2.0 * body_pt
            p.format.left_indent_pt = 0
            continue
        if in_note_block and re.match(r'^\d+[.、]', t):
            if p.format is None:
                p.format = ParagraphFormat()
            p.format.left_indent_pt = 5.0 * body_pt
            p.format.first_line_indent_pt = 0
            continue
        if in_note_block:
            # 非编号段：附件说明块结束（落款等）
            in_note_block = False


def _md2docx_inline_signature(model, insert_pos, typo, signer, doc_date):
    """正文内联落款识别与样式（V2.3）。

    正文区末尾若直接写了署名行+日期行（"XX单位" + "YYYY年M月D日"），自动按
    GB/T 9704 落款样式渲染；--signer/--date 提供时原位覆盖。
    返回 (insert_pos, found)：识别到落款并补空行时 insert_pos 相应后移。
    """
    from engine.core.document.models import Paragraph, ParagraphFormat, Run, RunFormat
    _inline_sig_idxs: list = []
    _inline_date_idx: int | None = None  # P3-D：显式注解供静态 narrowing
    _body_end = insert_pos if insert_pos is not None else len(model.paragraphs)
    _nonempty_idxs = [i for i in range(_body_end)
                      if (model.paragraphs[i].text or "").strip()]
    if _nonempty_idxs:
        # v2.36.3：成文日期通常位于末段；但真实公文「附件说明」与「联系人附注」均编排在
        # 成文日期之后（GB/T 9704：附注标注于成文日期左下方）。此前只认末段为日期，
        # 日期后跟联系人附注时整段落款识别失败、按正文 justify 渲染（用户实测商洽函）。
        # 现改为从末尾向上跳过附注/附件说明段，取真正日期段。
        _date_pos = None
        for _k in range(len(_nonempty_idxs) - 1, max(len(_nonempty_idxs) - 8, -1), -1):
            _t = (model.paragraphs[_nonempty_idxs[_k]].text or "").strip()
            if _MD_DATE_ONLY_RE.match(_t):
                _date_pos = _k
                break
            # 附注（整段被圆括号包裹，如联系人/电话）/ 附件说明（含编号续行）：可跳过，
            # 继续向上找日期。编号续行仅在短、不以句号结尾时视为附件说明（正文段必带句号）。
            if ((_t.startswith(("（", "(")) and _t.endswith(("）", ")")))
                    or _t.startswith(("附件：", "附："))
                    or (re.match(r'^\d+[.、]', _t) and len(_t) < 60
                        and not _t.endswith(("。", "；")))):
                continue
            break  # 其他非附注正文 → 说明末尾无落款
        if _date_pos is not None:
            _li = _nonempty_idxs[_date_pos]
            _inline_date_idx = _li
            # 从日期往前收集署名行：非标题、非称呼、非附件说明、非日期、
            # 不以句末标点结尾、≤60 字（支持多行署名，最多 3 行）
            for _k in range(_date_pos - 1, max(_date_pos - 5, -1), -1):
                _i2 = _nonempty_idxs[_k]
                _p2 = model.paragraphs[_i2]
                _t2 = (_p2.text or "").strip()
                # 附注（圆括号包裹）/附件说明段：既非署名也非正文，跳过继续向上找署名
                if ((_t2.startswith(("（", "(")) and _t2.endswith(("）", ")")))
                        or _t2.startswith(("附件：", "附："))
                        or re.match(r'^\d+[.、]', _t2)):
                    continue
                if (getattr(_p2, "is_heading", False)
                        or _p2.role in ("recipient", "salutation")
                        or _MD_DATE_ONLY_RE.match(_t2)
                        or len(_t2) > 60
                        or _t2.endswith(("。", "！", "？", "；"))):
                    break
                _inline_sig_idxs.append(_i2)
            _inline_sig_idxs.reverse()
    # 首行署名必须是非空文本（防止把正文倒数第二段误当署名）
    _inline_sig_found = False
    if _inline_sig_idxs and _inline_date_idx is not None:
        _t0 = (model.paragraphs[_inline_sig_idxs[0]].text or "").strip()
        if _t0:
            _inline_sig_found = True
    if not _inline_sig_found:
        return insert_pos, False

    # 署名段前补足 2 个空行（GB/T 9704 落款区 P10）
    insert_pos = _body_end
    _first_sig = _inline_sig_idxs[0]
    _blanks = 0
    _j = _first_sig - 1
    while _j >= 0 and not (model.paragraphs[_j].text or "").strip():
        _blanks += 1
        _j -= 1
    _need = max(0, 2 - _blanks)
    if _need:
        for _t_ in model.tables:
            if getattr(_t_, 'insert_after_index', -1) >= _first_sig:
                _t_.insert_after_index += _need
        for _n in range(_need):
            model.paragraphs.insert(_first_sig, Paragraph(
                index=0, text="", role="body", runs=[],
                format=ParagraphFormat(line_spacing_pt=typo.line)))
        _inline_sig_idxs = [i + _need for i in _inline_sig_idxs]
        if _inline_date_idx is not None:
            _inline_date_idx += _need
        insert_pos += _need  # 附件标题整体后移
    # --signer/--date 覆盖（去重：不重复插入）
    if signer:
        _sp = model.paragraphs[_inline_sig_idxs[0]]
        _sp.text = signer
        _sp.runs = [Run(index=0, text=signer,
                        format=RunFormat(font_name=typo.sig_font, font_size_pt=typo.sig_pt))]
        if _sp.format is None:
            _sp.format = ParagraphFormat()
        _sp.format.alignment = "center"
        _sp.format.first_line_indent_pt = 0
        for _i2 in _inline_sig_idxs[1:]:
            model.paragraphs[_i2].text = ""
            model.paragraphs[_i2].runs = []
    if doc_date and _inline_date_idx is not None:
        _dp = model.paragraphs[_inline_date_idx]
        _dp.text = doc_date
        _dp.runs = [Run(index=0, text=doc_date,
                        format=RunFormat(font_name=typo.date_font, font_size_pt=typo.date_pt))]
        if _dp.format is None:
            _dp.format = ParagraphFormat()
        _dp.format.alignment = typo.date_align
        _dp.format.first_line_indent_pt = 0
    # 其余署名/日期段应用样式（渲染按 role 取样式；未覆盖文本的保留原文）
    for _i2 in _inline_sig_idxs:
        _p2 = model.paragraphs[_i2]
        if not (_p2.text or "").strip():
            continue
        _p2.role = "signature"
        if _p2.format is None:
            _p2.format = ParagraphFormat()
        _p2.format.alignment = typo.sig_align
        _p2.format.first_line_indent_pt = 0
        # v2.36.3：落款防拆页——署名段与下一段（下一署名/成文日期）同页
        _p2.format.keep_with_next = True
        if not _p2.runs:
            _p2.runs = [Run(index=0, text=_p2.text,
                            format=RunFormat(font_name=typo.sig_font, font_size_pt=typo.sig_pt))]
        for _r in _p2.runs:
            _r.format.font_name = typo.sig_font
            _r.format.font_size_pt = typo.sig_pt
    if _inline_date_idx is not None:
        _dp2 = model.paragraphs[_inline_date_idx]
        _dp2.role = "date"
        if _dp2.format is None:
            _dp2.format = ParagraphFormat()
        _dp2.format.alignment = typo.date_align
        _dp2.format.first_line_indent_pt = 0
        if not _dp2.runs:
            _dp2.runs = [Run(index=0, text=_dp2.text,
                             format=RunFormat(font_name=typo.date_font, font_size_pt=typo.date_pt))]
        for _r in _dp2.runs:
            _r.format.font_name = typo.date_font
            _r.format.font_size_pt = typo.date_pt
    return insert_pos, True


def _md2docx_trailing_blocks(model, attachments, signer, doc_date, typo, inline_found,
                             split_signature=False):
    """组装文档末尾附加段：附件说明（--attachments）+ 落款（署名前 2 空行）。

    正文内联落款已识别（inline_found）时不再重复插入落款/日期。
    """
    from engine.core.document.models import Paragraph, ParagraphFormat, Run, RunFormat
    new_paras: list = []

    # 附件说明（编号已带"1."则不再重复加）
    atts = attachments
    if isinstance(atts, str) and atts:
        atts = [atts]
    if isinstance(atts, list) and atts:
        _parts = []
        for _i, _a in enumerate(atts):
            _s = str(_a).strip()
            if _s and _s[0].isdigit() and _s[1:2] in (".", "、"):
                _parts.append(_s)
            else:
                _parts.append(f"{_i + 1}.{_s}")
        att_text = "附件：" + "、".join(_parts)
        # 去重（FIX）：正文已含附件说明则原位替换，避免重复生成两条
        _existing_att = None
        for _ep in model.paragraphs:
            _et = (_ep.text or "").strip()
            if (not getattr(_ep, "is_heading", False)
                    and (_et.startswith("附件：") or _et.startswith("附："))):
                _existing_att = _ep
                break
        if _existing_att is not None:
            _existing_att.text = att_text
            _existing_att.role = "attachment"
            _existing_att.runs = [Run(index=0, text=att_text,
                                      format=RunFormat(font_name="仿宋_GB2312",
                                                       font_size_pt=typo.body_pt))]
            if _existing_att.format is None:
                _existing_att.format = ParagraphFormat()
            _existing_att.format.alignment = "justify"
            _existing_att.format.line_spacing_pt = 33
        else:
            new_paras.append(Paragraph(
                index=0, text=att_text, role="attachment",
                runs=[Run(index=0, text=att_text,
                          format=RunFormat(font_name="仿宋_GB2312", font_size_pt=typo.body_pt))],
                format=ParagraphFormat(alignment="justify", line_spacing_pt=typo.line),
            ))

    # 落款与日期（P10: 署名前 2 空行；P4: 署名段居中）；V2.3：内联落款已识别时不重复插入
    if not inline_found:
        if signer or doc_date:
            for _ in range(2):
                new_paras.append(Paragraph(
                    index=0, text="", role="body",
                    runs=[],
                    format=ParagraphFormat(line_spacing_pt=typo.line),
                ))
        if signer:
            from gongwen.cli.signature_layout import split_long_signature
            signature_lines = split_long_signature(signer) if split_signature else [signer]
            for line in signature_lines:
                new_paras.append(Paragraph(
                    index=0, text=line, role="signature",
                    runs=[Run(index=0, text=line,
                              format=RunFormat(font_name=typo.sig_font, font_size_pt=typo.sig_pt))],
                    format=ParagraphFormat(alignment=typo.sig_align, line_spacing_pt=typo.line,
                                           keep_with_next=True),
                ))
        if doc_date:
            new_paras.append(Paragraph(
                index=0, text=doc_date, role="date",
                runs=[Run(index=0, text=doc_date,
                          format=RunFormat(font_name=typo.date_font, font_size_pt=typo.date_pt))],
                format=ParagraphFormat(alignment=typo.date_align, line_spacing_pt=typo.line),
            ))
    return new_paras


def _md2docx_insert_blocks(model, new_paras, insert_pos):
    """插入附加段并重排索引；插入点之后的表格锚点整体后移。"""
    if not new_paras:
        return
    _shift = len(new_paras)
    for _t in model.tables:
        if _t.insert_after_index >= insert_pos:
            _t.insert_after_index += _shift
    model.paragraphs[insert_pos:insert_pos] = new_paras
    for _i, _p in enumerate(model.paragraphs):
        _p.index = _i


def _md2docx_page_number(out, rules):
    """FIX-B002：页码注入（默认样式取自 rules，回退单右双左 GB/T 9704）。"""
    try:
        _pn = {
            "font": "宋体",
            "size": 14,
            "alignment": "right",  # 翻页模式（单右双左），GB/T 9704
            "format": "- {PAGE} -",
        }
        for fr in (rules or {}).get("fix_rules", []):
            if fr.get("action") == "set_page_number" and isinstance(fr.get("value"), dict):
                _pv = fr["value"]
                _pn["font"] = _pv.get("font", _pn["font"])
                _pn["size"] = int(str(_pv.get("size", _pn["size"])).replace("pt", ""))
                _pn["alignment"] = _pv.get("alignment", _pn["alignment"])
                _pn["format"] = _pv.get("format", _pn["format"])
                break
        from engine.inject import inject_page_number
        inject_page_number(str(out), {"enabled": True, **_pn})
    except Exception as e:  # noqa: BLE001 - 页码是增强项，失败不阻断出文（已记入 diagnostics）
        print(f"  ⚠️ 页码注入失败（{e}），跳过", file=sys.stderr)
        from engine.diagnostics import add as _diag_add
        _diag_add("page_number_inject_failed", "页码注入失败，已跳过",
                  error=str(e)[:120])


_DOC_NUMBER_RE = None


def _md2docx_element_check(model, doc_type):
    """生成后要素完整性自检（答复函号/发文字号类要素是否真实落盘）。

    背景：函件答复稿的"来文字号"（如"你单位《关于XXX的函》（X应急函〔2026〕12号）
    收悉"）是答复函的必备要素；正文若出现发文字号占位（〔〕/【】/〔XXXX〕）说明
    函号要素没填全。生成后自检并显式提示，防止"问了要素但没写进文档"的静默遗漏。
    """
    import re
    global _DOC_NUMBER_RE
    if _DOC_NUMBER_RE is None:
        _DOC_NUMBER_RE = re.compile(r'〔[^〕]*〕|【[^】]*】')
    hints = []
    for p in model.paragraphs:
        t = (p.text or "").strip()
        if not t:
            continue
        for m in _DOC_NUMBER_RE.finditer(t):
            inner = m.group(0)[1:-1]
            if not inner.strip() or 'X' in inner.upper() or '×' in inner:
                hints.append(
                    f'段落 {p.index}：发文字号占位未填全（{m.group(0)}）'
                    f'——函号/来文字号请补全为"〔年份〕序号"实值')
                break
    # 答复函特征：正文含"收悉"+"函复/答复"且未出现任何完整文号（年份+序号）时提醒
    full = "\n".join((p.text or "") for p in model.paragraphs)
    is_reply_letter = ('收悉' in full and ('函复' in full or '答复' in full))
    if is_reply_letter:
        has_real_no = re.search(r'〔\d{4}〕\s*\d+\s*号', full)
        if not has_real_no:
            hints.append(
                '本稿为答复函（含"收悉…函复"），但全文未见完整来文字号'
                '（如"X应急函〔2026〕12号"）——请核对是否遗漏答复函号要素')
    return hints


def cmd_md2docx(args):
    """
    将 Markdown 文本转为格式化的公文 .docx 文件。

    输入可以是文件路径，也可以是 '-'（标准输入，支持管道）。
    支持 Front Matter 元数据（--- 包裹的 YAML 块）：
    - recipients: 主送机关（字符串或数组）
    - signer: 落款单位
    - date: 成文日期
    - attachments: 附件列表（字符串数组）
    - doc_type: 公文类型（默认 notice；别名 type 亦可）
    """
    from datetime import date as _dt
    # 既定方案：md2docx 改用 python-docx 直接按 GB/T 9704 生成初稿，
    # 不再走 DocumentModel → generate_docx 管线（规避技能版本不一致导入错误，
    # 并保证初稿正文即三号仿宋 16pt，而非回退 11pt）
    from gongwen.md2docx_render import render_model_to_docx as _render_docx
    from engine.core.document.models import (
        DocumentModel, DocumentMetadata, PageSetup,
    )
    from engine.core.document.modifier import convert_markdown

    def _load_generation_rules(kind: str):
        """仅 md2docx 保留显式警告的通用规则回退；路径穿越在 manager 已拒绝。"""
        from engine.core.rules.loader import list_available_types
        if kind not in list_available_types():
            _warn_unknown_doc_type(kind)
            kind = ""
        return _load_rules_with_overrides(kind, getattr(args, "config_overrides", ""))

    # 解析参数
    doc_type = args.doc_type or "notice"

    # 加载规则（含 DSH 配置覆盖）
    rules = _load_generation_rules(doc_type)
    _rules_loaded_for = doc_type

    # 读取输入 + 解析 Front Matter（FIX-C001 剥 BOM；拆分见上方 _md2docx_* 子函数）
    text, source_desc = _md2docx_read_input(args)
    lines, doc_type, recipients, signer, doc_date, attachments, fm_title = \
        _md2docx_frontmatter(text, args, doc_type)
    from gongwen.cli.signing_choice import command_signing_status
    signing_status = command_signing_status(
        doc_type, getattr(args, "command_stage", "draft"),
        getattr(args, "command_number", ""), signer)
    # v2.18 修复：Front Matter 的 doc_type 在规则加载之后才解析，此前被静默忽略
    # （`doc_type: speech` 仍按 notice 排版，朗读件大字号失效）→ 类型变化即重载规则
    if doc_type != _rules_loaded_for:
        rules = _load_generation_rules(doc_type)
        _rules_loaded_for = doc_type

    # 加载规则获取页边距等
    margins = rules.get("page_setup", {}).get("margins", {})

    # v2.18：字号/行距/落款字体取自规则配置段（见 _md2docx_typography）
    typo = _md2docx_typography(rules)

    # 使用统一的解析工具（跨模块#3 修复：消除重复 _parse_margin/_parse_cm 实现）
    from engine.utils.parse import parse_mm

    # 构建 DocumentModel（改动1/10：页边距与页眉页脚距离取自 _common.yaml page_setup 配置）
    page_setup_cfg = rules.get("page_setup", {})
    hdr_dist = page_setup_cfg.get("header_distance", "1.5cm")
    ftr_dist = page_setup_cfg.get("footer_distance", "2.3cm")

    model = DocumentModel(
        metadata=DocumentMetadata(),
        page_setup=PageSetup(
            paper_width_mm=210, paper_height_mm=297,
            margin_top_mm=parse_mm(margins.get("top", "2.8cm")) or 28.0,
            margin_bottom_mm=parse_mm(margins.get("bottom", "2.8cm")) or 28.0,
            margin_left_mm=parse_mm(margins.get("left", "2.7cm")) or 27.0,
            margin_right_mm=parse_mm(margins.get("right", "2.7cm")) or 27.0,
            header_distance_cm=(parse_mm(hdr_dist) or 15.0) / 10,
            footer_distance_cm=(parse_mm(ftr_dist) or 23.0) / 10,
        ),
    )

    # 主送机关文本归一 + 正文段落 + Markdown 转换 + 标题兜底（V2.3/P2-18 修复见各子函数）
    rcp_text = _md2docx_recipient_text(recipients)
    _md2docx_body_paragraphs(model, lines, typo)
    changes = convert_markdown(model, rules)
    _md2docx_apply_frontmatter_title(model, fm_title, typo)
    _md2docx_ensure_title(model, typo)
    if signing_status and signing_status["status"] == "signed":
        from engine.core.document.models import Paragraph, ParagraphFormat, Run, RunFormat
        number = signing_status["doc_number"]
        model.paragraphs.insert(0, Paragraph(
            index=0, text=number, role="doc_number",
            runs=[Run(index=0, text=number,
                      format=RunFormat(font_name="仿宋_GB2312", font_size_pt=16))],
            format=ParagraphFormat(alignment="center", line_spacing_pt=20),
        ))
        for table in model.tables:
            if getattr(table, "insert_after_index", -1) >= 0:
                table.insert_after_index += 1
        for index, para in enumerate(model.paragraphs):
            para.index = index
    _md2docx_speech_heading(model, doc_type, getattr(args, "speech_speaker", ""),
                            getattr(args, "speech_date", ""), typo)
    _md2docx_insert_recipient(model, rcp_text, typo)
    _md2docx_bold_leadins(model, typo)
    # v2.36.2：附件页标题拆分（标识行黑体顶格 + 名称行小标宋居中），须在
    # 落款/附件块定位（_md2docx_signature_insert_pos 依赖"附件"开头标题段）之前执行
    _md2docx_split_attachment_titles(model, typo)
    _md2docx_hanging_attachment_notes(model, typo)
    _md2docx_mark_contact_notes(model, typo)

    # 落款/附件：插入到附件分页或附件标题之前（定位缺陷修复），各阶段见子函数
    insert_pos = _md2docx_signature_insert_pos(model)
    insert_pos, inline_sig_found = _md2docx_inline_signature(
        model, insert_pos, typo, signer, doc_date)
    new_paras = _md2docx_trailing_blocks(
        model, attachments, signer, doc_date, typo, inline_sig_found,
        split_signature=bool(getattr(args, "split_long_signature", False)))
    _md2docx_insert_blocks(model, new_paras, insert_pos)

    # 生成 docx（P1: --no-ai-declaration 跳过 AI 声明段）
    # AI 生成内容通病修复：去除句前空格 + 统一文字颜色为黑色（md2docx 不走规则引擎，手动调用）
    from engine.core.document.modifier import remove_extra_spaces, unify_text_color
    remove_extra_spaces(model)
    unify_text_color(model)
    if args.output:
        out = Path(args.output)
    else:
        today = _dt.today().strftime("%Y-%m-%d")
        out = Path(f"{doc_type}-草稿_{today}_v1.docx")
    # 既定方案：直接按 GB/T 9704 渲染初稿（python-docx 直写，不走通用管线）
    _render_docx(model, str(out), rules=rules,
                 no_ai_declaration=getattr(args, "no_ai_declaration", False))
    _md2docx_page_number(out, rules)  # FIX-B002：页码注入（含 diagnostics 留痕）

    # 生成后要素完整性自检（函号占位 / 答复函来文字号缺失），输出到 warnings
    element_hints = _md2docx_element_check(model, doc_type)

    # O1 防编造机检（词表级 MVP）：--no-fabrication 显式开启；只提示不阻断
    fab_report = None
    if getattr(args, "no_fabrication", False):
        from engine.fabrication_check import check_paragraph_texts
        fab_report = check_paragraph_texts(
            [p.text for p in model.paragraphs], source=str(out))
        if not getattr(args, "json", False):
            print(fab_report.summary_text())

    # 可选：字体子集嵌入（收文方没装仿宋/楷体也能原样显示）
    _font_embed = None
    if getattr(args, "embed_fonts", False):
        from engine.font_embed import embed_for_output
        _font_embed = embed_for_output(str(out), enabled=True,
                                       quiet=bool(getattr(args, "json", False)))

    if getattr(args, "json", False):
        # --json：结构化摘要（Agent 可直接解析）
        # 审计 P1-C：静默降级事件随主 payload 输出（无事件时为 null）。
        # 必须合并进同一 JSON 文档——draft 会 json.loads 整个 stdout，
        # 输出两段 JSON 会直接破坏该契约。
        from engine.diagnostics import json_or_none as _diag_json
        # P3-D：res 字典值 object → isinstance 收窄后再 sorted
        _emb2 = (_font_embed or {}).get("embedded", {})
        print(json.dumps({
            "command": "md2docx",
            "output": str(out),
            "doc_type": doc_type,
            "paragraphs": len(model.paragraphs),
            "markdown_changes": changes,
            "source": source_desc if source_desc != "stdin" else "stdin",
            "fonts_embedded": sorted(_emb2) if isinstance(_emb2, dict) else None,
            "element_check": element_hints,
            "fabrication_check": fab_report.to_dict() if fab_report else None,
            "signing": signing_status,
            "warnings": _diag_json(),
        }, ensure_ascii=False))
    else:
        print(f"公文已生成: {out}")
        print(f"  类型: {doc_type}, 段落: {len(model.paragraphs)}, Markdown 转换: {changes} 处")
        if source_desc != "stdin" and args.input != "-":
            print(f"  来源: {source_desc}")
        for hint in element_hints:
            print(f"  ⚠️ 要素自检: {hint}")
        if signing_status and signing_status["status"] == "draft":
            print("  ⚠️ 待签发草稿：请选择补充真实令号及签署信息后正式办理，或保留草稿；不自动编造")


def cmd_header(args):
    """注入版头：发文机关标志 + 发文字号 + 签发人 + 红色反线。"""
    import shutil
    from engine.inject import inject_header

    out = Path(args.output) if args.output else Path(args.input)
    if out != Path(args.input):
        shutil.copy2(args.input, out)

    config = {
        "org_name": args.org_name or "",
        "doc_number": args.doc_number or "",
        "signer": args.signer or "",
    }
    if not config["org_name"]:
        print("错误：--org-name（发文机关标志）为必填项", file=sys.stderr)
        sys.exit(1)
    inject_header(str(out), config)
    print(f"版头已注入: {out}")


def cmd_footer(args):
    """注入版记：抄送 + 印发机关 + 印发日期 + 分隔线。"""
    import shutil
    from engine.inject import inject_footer

    out = Path(args.output) if args.output else Path(args.input)
    if out != Path(args.input):
        shutil.copy2(args.input, out)

    config = {
        "cc": args.cc or "",
        "printer": args.printer or "",
        "print_date": args.print_date or "",
    }
    if not any(config.values()):
        print("错误：--cc / --printer / --print-date 至少提供一项", file=sys.stderr)
        sys.exit(1)
    inject_footer(str(out), config)
    print(f"版记已注入: {out}")


def cmd_pagenum(args):
    """注入页码：Word PAGE 域动态页码。"""
    import shutil
    from engine.inject import inject_page_number

    out = Path(args.output) if args.output else Path(args.input)
    if out != Path(args.input):
        shutil.copy2(args.input, out)

    config = {
        "enabled": True,
        "font": args.font,
        "size": args.size,
        "alignment": args.alignment,
        "format": args.format,
    }
    inject_page_number(str(out), config)
    print(f"页码已注入: {out} (格式: {args.format}, 对齐: {args.alignment})")


def _echo_progress(args, step: int, total: int, label: str, detail: str = "") -> None:
    """问题四：分步进度回显（--quiet 时抑制中间步骤，仅保留最终输出）。"""
    if getattr(args, 'quiet', False):
        return
    mark = "✅" if detail else "…"
    line = f"  [{step}/{total}] {label} ………………… {mark}"
    if detail:
        line += f" {detail}"
    print(line)


# E2 修复：风格提示词 → 偏差方向映射（轻量模式匹配，不调 LLM）
_STYLE_DEVIATION_HINTS = {
    "庄重": "关注口语化/网络用语/夸张修饰，建议替换为正式表述",
    "严谨": "关注模糊量词/主观判断/缺乏依据的断言，建议补充数据或限定条件",
    "简洁": "关注冗余修饰/重复表达/长句嵌套，建议精简删减",
    "有力": "关注被动句/模糊动词/弱化语气，建议改用主动语态和明确动词",
    "朴实": "关注套话/空话/口号式表述，建议用具体事实替代",
    "自然": "关注生硬书面语/过度格式化表述，建议改为流畅叙述",
}


# 改进 D：合法风格集合（style-prompts.md 6 套 + SKILL.md 风格词典兼容别名）
# _VALID_STYLES 已迁移到 gongwen/cli/style_helpers.py


# 官方镜像仓库（GitHub 为 check-update 判定渠道，GitCode/AtomGit 作国内镜像）
# PyPI JSON API（无需 git，pip 用户首选渠道）
# ---------------------------------------------------------------------------
#  字体管理（install/list/check）
# ---------------------------------------------------------------------------

# 公文标准字体清单：字体名 → TTF 文件名
# 字体下载源（v2.27 起收敛到本项目 GitHub Release 附件 gongwen-fonts.zip，
# 真源在 gongwen.cli.font_cmds：FONT_RELEASE_LATEST_URL / FONT_RELEASE_PINNED_URL。
# 此处保留旧常量名仅为兼容外部引用）
FONTS_DOWNLOAD_BASE = "https://github.com/linhut/gongwen-skill/releases/latest/download/gongwen-fonts.zip"


def main():
    """CLI 主入口（已迁移至 gongwen.cli.app.main，保留兼容转发）。"""
    from gongwen.cli.app import main as _main
    return _main()


if __name__ == "__main__":
    main()

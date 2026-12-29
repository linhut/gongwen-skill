#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
# gongwen draft —— 路径 C 一站式命令
# Markdown 草稿 → 国标初稿 → 格式修复（路径 A）→ 验证，一条命令完成。
"""
gongwen.cli.draft_cmds —— 一站式生成命令（路径 C 四步合一）。

流程（进程内复用现有命令逻辑，行为与逐条执行一致）：
  1. cmd_md2docx：Markdown（含 Front Matter）→ 国标初稿 .docx（临时）
  2. cmd_optimize：初稿 → 格式修复（--apply）→ 生成成品
  3. --verify（默认开启）：自动 check 成品，P0 存在时退出码非 0

用法：
    python -m gongwen draft 草稿.md -o 成品.docx -t notice
    python -m gongwen draft - < 草稿.md --signer XX单位 --date 2026年8月1日
    python -m gongwen draft 草稿.md --json          # 结构化输出
"""
from __future__ import annotations

import argparse
import contextlib
import json
import logging
import shutil
import sys
import tempfile
from datetime import date as _dt
from pathlib import Path

_logger = logging.getLogger(__name__)


def normalize_cn_date(raw: str) -> str:
    """把成文日期规范成公文的「YYYY年M月D日」写法。

    2026-12-26 新增。此前 --date 原样写入正文：传 `2026-03-01` 就排成
    `2026-03-01`，与 GB/T 9704 的成文日期写法不符，而用户很难自己发现
    （check 只查对齐不查写法）。这里把常见机器格式统一转成中文格式：
        2026-03-01 / 2026/3/1 / 2026.03.01 → 2026年3月1日
    已是中文格式或无法识别的原样返回，不臆造。
    """
    if not raw:
        return raw
    s = str(raw).strip()
    if not s:
        return s
    # 已是中文格式：日、月、年齐全即视为合规，但去掉月/日的前导零
    # （GB/T 9704 作「2026年3月1日」，不作「2026年03月01日」）
    import re
    m_cn = re.fullmatch(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", s)
    if m_cn:
        y, mo, d = m_cn.groups()
        return f"{y}年{int(mo)}月{int(d)}日"
    m = re.fullmatch(r"(\d{4})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{1,2})", s)
    if m:
        y, mo, d = m.groups()
        return f"{y}年{int(mo)}月{int(d)}日"
    return s


def _resolve_fm_doc_type(input_src: str, explicit: str | None) -> str:
    """从 Markdown Front Matter 提取 doc_type（仅文件路径时；'-' 或显式 -t 直接返回）。

    md2docx 内部会读取 Front Matter 的 doc_type 覆盖默认类型，
    draft 需在 optimize 阶段使用同一类型，因此提前解析一次。
    """
    if explicit:
        return explicit
    if input_src == "-":
        return ""
    p = Path(input_src)
    if not p.is_file():
        return ""
    try:
        lines = p.read_text(encoding="utf-8-sig").split("\n")
    except (OSError, UnicodeDecodeError):  # 审计 P1-B 收窄：读文件/解码失败即无 front matter
        return ""
    if lines and lines[0].strip() == "---":
        for line in lines[1:]:
            s = line.strip()
            if s == "---":
                break
            if s.startswith("doc_type:"):
                v = s.split(":", 1)[1].strip().strip('"').strip("'")
                return v
    return ""


def cmd_draft(args: argparse.Namespace) -> int:
    """Markdown 草稿 → 国标成品 + 验证，一条命令。"""
    from gongwen._legacy import cmd_md2docx, cmd_optimize

    verify = bool(getattr(args, "verify", True))
    is_json = bool(getattr(args, "json", False))

    # stdin 只读一次：先落临时 Markdown，再让 Front Matter 同时驱动两个阶段。
    tmp_dir = Path(tempfile.mkdtemp(prefix="gongwen_draft_"))
    original_input = getattr(args, "input", "")
    if original_input == "-":
        stdin_md = tmp_dir / "stdin.md"
        stdin_md.write_text(sys.stdin.read(), encoding="utf-8")
        args.input = str(stdin_md)

    # 类型解析：显式 -t > Front Matter doc_type > 默认 notice
    # （两阶段共用同一类型，避免 md2docx 内部 Front Matter 覆盖导致 optimize 类型不一致）
    doc_type = _resolve_fm_doc_type(getattr(args, "input", ""), args.doc_type) or "notice"
    # 成文日期规范成中文写法（2026-03-01 → 2026年3月1日）
    args.date = normalize_cn_date(getattr(args, "date", ""))
    from gongwen.cli.signing_choice import command_signing_status
    signing_status = command_signing_status(
        doc_type, getattr(args, "command_stage", "draft"),
        getattr(args, "command_number", ""), getattr(args, "signer", ""))
    if args.output:
        out = Path(args.output)
    else:
        today = _dt.today().strftime("%Y-%m-%d")
        out = Path(f"{doc_type}-成品_{today}_v1.docx")

    interim = tmp_dir / "初稿.docx"
    md2docx_ok = True
    try:
        # ---- 第 1 步：Markdown → 国标初稿（合并到临时输出）----
        md_args = argparse.Namespace(
            input=args.input,
            output=str(interim),
            doc_type=doc_type,
            recipients=getattr(args, "recipients", None) or [],
            signer=getattr(args, "signer", ""),
            date=getattr(args, "date", ""),
            split_long_signature=bool(getattr(args, "split_long_signature", False)),
            speech_speaker=getattr(args, "speech_speaker", ""),
            speech_date=getattr(args, "speech_date", ""),
            command_stage=getattr(args, "command_stage", "draft"),
            command_number=getattr(args, "command_number", ""),
            attachments=getattr(args, "attachments", None) or [],
            no_ai_declaration=bool(getattr(args, "no_ai_declaration", False)),
            config_overrides=getattr(args, "config_overrides", ""),
            # 字体嵌入放到第 2 步（成品）做——初稿会被 optimize 重新生成
            embed_fonts=False,
        )
        if not is_json:
            print("🔧 draft 步骤 1/2: Markdown → 国标初稿")
        if is_json:
            _buf1 = __import__("io").StringIO()
            with contextlib.redirect_stdout(_buf1):
                rc = cmd_md2docx(md_args)
        else:
            rc = cmd_md2docx(md_args)
        if rc not in (None, 0):
            md2docx_ok = False
            return rc if isinstance(rc, int) else 1
        if not interim.exists():
            print("❌ draft: 初稿生成失败（md2docx 未产出文件）", file=sys.stderr)
            return 1

        # ---- 第 2 步：初稿 → 格式修复 → 成品（复用 optimize，含 --verify）----
        opt_args = argparse.Namespace(
            input=str(interim),
            output=str(out),
            doc_type=doc_type,
            selected_rules=None,
            layout=None,
            apply=True,
            remove_ai_declaration=bool(getattr(args, "no_ai_declaration", False)),
            config_overrides=getattr(args, "config_overrides", ""),
            verify=verify,
            json=is_json,  # json 模式下让 optimize 输出 JSON（draft 捕获后嵌入聚合结果）
            embed_fonts=bool(getattr(args, "embed_fonts", False)),
        )
        if not is_json:
            print("🔧 draft 步骤 2/2: 格式修复 + 生成成品" + (" + 验证" if verify else ""))
        if is_json:
            _buf2 = __import__("io").StringIO()
            with contextlib.redirect_stdout(_buf2):
                rc2 = cmd_optimize(opt_args)
            _opt_out = _buf2.getvalue()
            # 尝试解析 optimize 的 JSON 作为子结果嵌入
            _opt_json = None
            try:
                import json as _json
                _opt_json = _json.loads(_opt_out)
            except ValueError as e:
                # 审计 P1-B 收窄：json.loads 只抛 ValueError 家族（JSONDecodeError）
                _logger.warning("draft: 解析 optimize --json 输出失败（子结果降级为空）: %s", e)
                from engine.diagnostics import add as _diag_add
                _diag_add("draft_optimize_parse_failed",
                          "optimize 子结果 JSON 解析失败，已降级为空", error=str(e)[:100])
        else:
            _opt_out = ""
            _opt_json = None
            rc2 = cmd_optimize(opt_args)
        # cmd_optimize 透传 --json 时打印 JSON；此处 json=False，返回 0/1

        # O1 防编造机检（词表级 MVP）：对最终成品检查（--no-fabrication 显式开启，
        # 初稿阶段不重复检查）；只提示不阻断
        fab_report = None
        if getattr(args, "no_fabrication", False):
            from engine.fabrication_check import check_docx
            fab_report = check_docx(str(out))
            if not is_json:
                print("🔍 防编造机检（O1 词表级 MVP）：")
                print(fab_report.summary_text())

        # 占位符残留扫描（默认开启，只提示不阻断）：隐私掩码占位符漏进成品
        # 意味着专名未经回源核对，宁可多一行提示也不能静默交付
        from engine.placeholder_guard import scan_docx, summarize_hits
        residue = summarize_hits(scan_docx(str(out)))
        if residue["count"] and not is_json:
            print(f"🛑 占位符残留 {residue['count']} 处：{', '.join(residue['placeholders'])}"
                  " — 成品含隐私掩码占位符，专名须回源按码点核对后重写")

        if is_json:
            result = {
                "command": "draft",
                "input": original_input,
                "output": str(out),
                "doc_type": doc_type,
                "interim": str(interim),
                "md2docx_ok": md2docx_ok,
                "optimize_rc": rc2,
                "verified": bool(verify and rc2 == 0),
                "optimize": _opt_json,
                "fabrication_check": fab_report.to_dict() if fab_report else None,
                "placeholder_residue": residue,
                "signing": signing_status,
            }
            # 审计 P1-C：聚合子命令（optimize）的 diagnostics——draft 入口已在 app.main 清场，
            # 此处快照包含 optimize 阶段产生的事件（含嵌入 optimize payload 里的重复信息，
            # 上层按 code 去重即可）
            from engine.diagnostics import json_or_none as _diag_json
            result["warnings"] = _diag_json()
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"✅ draft 完成: {out}")
            if verify:
                if rc2 == 0:
                    print("  ✅ 验证通过（成品满足国标检查，无 P0）")
                else:
                    print("  ⚠️ 验证未通过（成品仍存在 P0 必须修复项），详见上方 optimize 输出")
        return rc2 if isinstance(rc2, int) else 0
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

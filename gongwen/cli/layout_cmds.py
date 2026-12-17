"""版头 / 版记（+ 可选页码）一次注入 —— 设置页配置驱动的「不再反复询问」入口。

背景：发文机关标志、发文字号、签发人、抄送机关、印发机关、印发日期，
同一单位几乎每篇公文都一样。这些值在 DSH「文档样式配置」里存一次后，
本命令即可直接套用，Agent 不必在每次生成前逐项询问。

优先级：命令行显式参数 > 设置值（`--from-settings`，默认开启）。

容错：单项注入失败只记警告、不中断，也不改变退出码——版式问题不该阻断出文
（与设置页「自动注入」的容错口径保持一致）。

(c) 2026 Jose AI (https://www.linhut.cn)
https://github.com/linhut/gongwen-skill
Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path


def settings_file() -> Path:
    """设置页写入的配置文件路径（与 DSH 桥接层同一约定）。"""
    base = os.environ.get("GONGWEN_CONFIG_DIR")
    root = Path(base) if base else Path.home() / ".gongwen-skill"
    return root / "dsh-config.json"


def load_layout_settings() -> dict:
    """读取 `layout` 段；文件缺失或损坏时返回空 dict（不抛错、不阻断）。"""
    try:
        data = json.loads(settings_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    layout = data.get("layout") if isinstance(data, dict) else None
    return layout if isinstance(layout, dict) else {}


def _group(settings: dict, key: str) -> dict:
    value = settings.get(key)
    return value if isinstance(value, dict) else {}


def _pick(cli_value, setting_value, default: str = "") -> str:
    """命令行优先，其次设置值，最后默认值。"""
    for candidate in (cli_value, setting_value, default):
        if candidate not in (None, ""):
            return str(candidate)
    return ""


def _enabled(settings: dict, explicit: bool) -> bool:
    """显式传参视为「要注入」；只靠设置值时尊重设置页的启用开关。"""
    if explicit:
        return True
    return settings.get("enabled", True) is not False


def cmd_layout(args):
    """一次注入版头 + 版记（+ 可选页码）。"""
    from engine.inject import inject_footer, inject_header

    src = Path(args.input)
    if not src.exists():
        print(f"错误：文件不存在 {src}", file=sys.stderr)
        sys.exit(1)

    out = Path(args.output) if getattr(args, "output", None) else src
    if out != src:
        out.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=out.parent, prefix=".gongwen_layout_", suffix=".docx")
        os.close(fd)
        try:
            shutil.copy2(src, tmp_name)
            os.replace(tmp_name, out)
        finally:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)

    settings = {} if getattr(args, "no_settings", False) else load_layout_settings()
    header_set = _group(settings, "header")
    footer_set = _group(settings, "footer")

    header = {
        "org_name": _pick(getattr(args, "org_name", ""), header_set.get("org_name")),
        "doc_number": _pick(getattr(args, "doc_number", ""), header_set.get("doc_number")),
        "signer": _pick(getattr(args, "signer", ""), header_set.get("signer")),
    }
    from gongwen.cli.layout_presets import header_preset
    # 匿名预设只承载版式参数，不能推断或覆盖用户身份信息。
    header.update(header_preset(getattr(args, "header_preset", "standard")))
    footer = {
        "cc": _pick(getattr(args, "cc", ""), footer_set.get("cc")),
        "printer": _pick(getattr(args, "printer", ""), footer_set.get("printer")),
        "print_date": _pick(getattr(args, "print_date", ""), footer_set.get("print_date")),
    }

    explicit_header = any(getattr(args, k, "") for k in ("org_name", "doc_number", "signer"))
    explicit_footer = any(getattr(args, k, "") for k in ("cc", "printer", "print_date"))

    injected: list[str] = []
    warnings: list[str] = []

    if not getattr(args, "no_header", False) and header["org_name"] \
            and _enabled(header_set, explicit_header):
        try:
            inject_header(str(out), header)
            injected.append("版头")
        except Exception as exc:                                   # noqa: BLE001
            warnings.append(f"版头注入失败：{exc}")
    elif not getattr(args, "no_header", False) and not header["org_name"]:
        warnings.append("跳过版头：未配置发文机关标志"
                        "（设置页「版头 → 发文机关标志」，或 --org-name）")

    if not getattr(args, "no_footer", False) and any(footer.values()) \
            and _enabled(footer_set, explicit_footer):
        try:
            inject_footer(str(out), footer)
            injected.append("版记")
        except Exception as exc:                                   # noqa: BLE001
            warnings.append(f"版记注入失败：{exc}")
    elif not getattr(args, "no_footer", False) and not any(footer.values()):
        warnings.append("跳过版记：抄送 / 印发机关 / 印发日期均未配置")

    if getattr(args, "page_number", False):
        from engine.inject import inject_page_number
        page_cfg = {
            "enabled": True,
            "format": getattr(args, "page_format", "") or "- {PAGE} -",
            "font": getattr(args, "page_font", "") or "宋体",
            "size": int(getattr(args, "page_size", 0) or 14),
        }
        align = getattr(args, "page_align", "")
        if align:
            page_cfg["alignment"] = align
        try:
            inject_page_number(str(out), page_cfg)
            injected.append("页码")
        except Exception as exc:                                   # noqa: BLE001
            warnings.append(f"页码注入失败：{exc}")

    failed = any("失败" in warning for warning in warnings)
    if getattr(args, "json", False):
        print(json.dumps({"success": not failed, "file": str(out),
                          "injected": injected, "warnings": warnings},
                         ensure_ascii=False, indent=2))
    else:
        if injected:
            print(f"已注入：{'、'.join(injected)} → {out}")
        else:
            print("未注入任何内容（版头与版记均无可注入信息）")
        for warn in warnings:
            print(f"[警告] {warn}", file=sys.stderr)
    return 1 if failed else 0

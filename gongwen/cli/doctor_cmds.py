#!/usr/bin/env python3

# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
"""
gongwen.cli.doctor_cmds -- 自我诊断与修复命令。

吸取实际教训：npm install 中断导致依赖残缺但 --offline 仍显示 "up to date"，
因此不能依赖"看起来正常"的状态，必须有主动的完整性校验和修复机制。

本模块提供：
  - doctor：全面诊断，逐一检查所有组件，输出结构化报告（支持 --json）
  - repair：修复常见问题，逐个修正
"""
from __future__ import annotations
import sys
import json
import logging
import subprocess
import time
from pathlib import Path

from gongwen import DISPLAY_NAME

_logger = logging.getLogger(__name__)

# 项目根目录（相对于本文件：gongwen/cli/doctor_cmds.py → 项目根）
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# 4 处版本号文件
_VERSION_FILES = [
    ("pyproject.toml", r'version = "(\d+\.\d+\.\d+)"'),
    ("gongwen/__init__.py", r'__version__ = "(\d+\.\d+\.\d+)"'),
    ("gongwen/_legacy.py", r'__version__ = "(\d+\.\d+\.\d+)"'),
    ("package.json", r'"version": "(\d+\.\d+\.\d+)"'),
]

# 核心依赖
_CORE_DEPS = ["python-docx", "pydantic", "pyyaml", "lxml"]

# 需要检查的目录
_REQUIRED_DIRS = ["rules", "rules/official", "prompts", "engine", "gongwen", "dsh"]

# 需要检查的 DSH 插件文件
_DSH_FILES = ["dsh/index.js", "dsh/client.js", "cordis.patch.yml", "package.json"]


def _check_python_version() -> dict:
    """检查 Python 版本 >= 3.10。"""
    v = sys.version_info
    ok = v.major >= 3 and v.minor >= 10
    return {
        "name": "Python 版本",
        "ok": ok,
        "detail": f"{v.major}.{v.minor}.{v.micro}",
        "hint": None if ok else "需要 Python >= 3.10，请升级 Python",
    }


def _check_core_deps() -> list[dict]:
    """检查核心依赖是否已安装。"""
    results = []
    for dep in _CORE_DEPS:
        try:
            r = subprocess.run(
                [sys.executable, "-m", "pip", "show", dep],
                capture_output=True, text=True, timeout=10,
            )
            if r.returncode == 0:
                ver = ""
                for line in r.stdout.splitlines():
                    if line.startswith("Version:"):
                        ver = line.split(":", 1)[1].strip()
                        break
                results.append({
                    "name": f"依赖: {dep}",
                    "ok": True,
                    "detail": f"已安装 {ver}",
                    "hint": None,
                })
            else:
                results.append({
                    "name": f"依赖: {dep}",
                    "ok": False,
                    "detail": "未安装",
                    "hint": f"运行: pip install {dep}",
                })
        except Exception as e:
            results.append({
                "name": f"依赖: {dep}",
                "ok": False,
                "detail": str(e)[:100],
                "hint": f"运行: pip install {dep}",
            })
    return results


def _check_runtime_source() -> dict:
    """运行来源：当前进程导入的 gongwen 是本仓库源码，还是别处安装的副本。

    教训：`python -m gongwen` 只把**当前目录**加入模块搜索路径。在项目根目录执行
    用的是仓库源码；换到任意子目录执行会静默回落到 site-packages 里的旧版本，
    症状是「文档里写的参数不存在」「行为对不上」，排查成本极高（v2.21.1 实测）。
    """
    import re
    import sysconfig
    from importlib import import_module

    mod = import_module("gongwen")
    pkg_dir = Path(mod.__file__ or ".").resolve().parent
    version = getattr(mod, "__version__", "?")
    local = (_PROJECT_ROOT / "gongwen").resolve()

    copies = []
    seen = set()
    for key in ("purelib", "platlib"):
        try:
            sp = Path(sysconfig.get_paths()[key]) / "gongwen" / "__init__.py"
        except KeyError:
            continue
        if not sp.exists() or str(sp) in seen:
            continue
        seen.add(str(sp))
        try:
            m = re.search(r'__version__ = "([^"]+)"', sp.read_text(encoding="utf-8"))
            v = m.group(1) if m else "?"
        except OSError:
            v = "?"
        copies.append((sp.parent, v))

    if local.exists() and pkg_dir != local:
        return {
            "name": "运行来源",
            "ok": False,
            "detail": (f"当前导入 {pkg_dir}（v{version}），"
                       f"但本机存在仓库源码 {local} 却未被使用"),
            "hint": (f"在子目录执行 `python -m gongwen` 会回落到已安装版本。"
                     f"请先 cd {_PROJECT_ROOT} 再执行；或 pip uninstall gongwen-skill 彻底消除歧义"),
        }

    where = "仓库源码" if pkg_dir == local else "已安装副本"
    detail = f"{pkg_dir}（v{version}，{where}）"

    if pkg_dir == local and copies:
        detail += "；另存在副本：" + "、".join(f"{p}（v{v}）" for p, v in copies)
        stale = [(p, v) for p, v in copies if v != version]
        if stale:
            return {
                "name": "运行来源",
                "ok": None,
                "detail": detail,
                "hint": ("另装的旧副本会在「不在项目根目录」时抢占：同一命令可能跑到不同版本。"
                         "建议 `pip install -e .` 让安装副本指向本仓库，或 `pip uninstall gongwen-skill`"),
            }
    return {"name": "运行来源", "ok": True, "detail": detail}


def _read_skill_copy_version(copy_dir: Path) -> str | None:
    """读取一份技能副本的版本号（包 → 市场元数据 → pyproject 三级兜底）。"""
    import re
    init = copy_dir / "gongwen" / "__init__.py"
    if init.is_file():
        try:
            m = re.search(r'__version__\s*=\s*["\'](\d+\.\d+\.\d+)["\']',
                          init.read_text(encoding="utf-8", errors="replace"))
            if m:
                return m.group(1)
        except OSError:
            pass
    meta = copy_dir / "_skillhub_meta.json"
    if meta.is_file():
        try:
            ver = str(json.loads(meta.read_text(encoding="utf-8")).get("version", "")).strip()
            if ver:
                return ver
        except (OSError, ValueError):
            pass
    pyproject = copy_dir / "pyproject.toml"
    if pyproject.is_file():
        try:
            m = re.search(r'^version\s*=\s*["\'](\d+\.\d+\.\d+)["\']',
                          pyproject.read_text(encoding="utf-8", errors="replace"), re.M)
            if m:
                return m.group(1)
        except OSError:
            pass
    return None


def _is_gongwen_skill_copy(copy_dir: Path) -> bool:
    """判断目录是不是本技能的副本（同名 SKILL.md 或含 gongwen 包根）。

    ``gongwen-toolkit`` 这类只有引导脚本的市场包装层不算副本——它没有自己的
    rules/gongwen 包，实际运行体在 ``~/.gongwen-skill/wb-runtime`` 下。
    """
    import re
    if not copy_dir.is_dir():
        return False
    skill_md = copy_dir / "SKILL.md"
    if skill_md.is_file():
        try:
            head = skill_md.read_text(encoding="utf-8", errors="replace")[:2000]
            m = re.search(r"^name:\s*(\S+)\s*$", head, re.M)
            if m and m.group(1).strip("'\"") == "gongwen-skill":
                return True
        except OSError:
            pass
    return (copy_dir / "gongwen" / "__init__.py").is_file()


def _skill_copy_roots() -> list[Path]:
    """可能被 Agent 加载的技能副本根目录（含各 Agent 平台与技能市场运行时缓存）。

    可用 ``GONGWEN_SKILL_COPY_ROOTS``（os.pathsep 分隔）覆盖，便于内网/测试环境指定。
    """
    import os
    env = os.environ.get("GONGWEN_SKILL_COPY_ROOTS", "").strip()
    if env:
        return [Path(p).expanduser() for p in env.split(os.pathsep) if p.strip()]
    home = Path.home()
    return [
        home / ".workbuddy" / "skills",
        home / ".claude" / "skills",
        home / ".codex" / "skills",
        home / ".agents" / "skills",
        home / ".dsh" / "skills",
        home / ".gongwen-skill" / "wb-runtime",
    ]


def _check_skill_copies(roots: list[Path] | None = None) -> dict:
    """检查散落在各 Agent 技能目录里的旧副本（实战教训：旧副本规则覆盖新规则）。

    2026-12-28 排查发现：本机同时存在仓库 v2.39.0 与两份 v1.12.x 技能副本。
    仓库里讲话稿规则已是 ``body.bold: false``，但旧副本仍是 ``body.bold: true``、
    行距 33pt；若 Agent 加载旧副本，就会套用已废弃规则，存在整篇加粗发糊的风险。
    当前 WorkBuddy 市场入口实测为 2.38.0，不能据此反推历史事故一定加载了旧副本。
    版本漂移检查必须覆盖「技能目录副本」，只查 PyPI 最新版本号发现不了它。
    """
    from gongwen import __version__ as current
    try:
        me = _PROJECT_ROOT.resolve()
    except OSError:
        me = _PROJECT_ROOT
    copies: list[tuple[Path, str, bool]] = []  # (路径, 版本, 是否运行时缓存)
    for root in roots if roots is not None else _skill_copy_roots():
        try:
            if not root.is_dir():
                continue
            children = sorted(p for p in root.iterdir() if p.is_dir())
        except OSError:
            continue
        for d in children:
            try:
                if d.resolve() == me or not _is_gongwen_skill_copy(d):
                    continue
            except OSError:
                continue
            copies.append((d, _read_skill_copy_version(d) or "?",
                           "wb-runtime" in str(root)))
    stale = [c for c in copies if c[1] not in (current, "?") and not c[2]]
    old_runtime = [c for c in copies if c[1] not in (current, "?") and c[2]]
    unknown = [c for c in copies if c[1] == "?"]
    detail_parts = [f"当前 v{current}，发现 {len(copies)} 份副本"]
    if copies:
        detail_parts.append("；".join(f"{d}（v{v}）" for d, v, _ in copies))
    hint = ""
    if stale:
        hint = ("过期副本会被 Agent 直接加载并套用已废弃的旧规则（如 v1.12 讲话稿 "
                "body.bold: true、行距 33pt），存在整篇加粗发糊的风险。"
                "按安装形态处理：git 目录副本 `git -C <目录> pull && git fetch --tags`；"
                "技能市场安装的副本在技能市场更新；不再使用的副本直接删除目录。"
                "更新后用 `python -m gongwen doctor` 复核本项。")
    elif unknown:
        hint = "有副本读不到版本号，无法判断新旧，请人工确认。"
    elif old_runtime:
        hint = ("技能市场运行时缓存存在旧版（同一市场的历史缓存目录），"
                "若仍被旧版包装层引用则套用旧规则；在技能市场更新本技能即可。")
    ok: bool | None = False if stale else (None if (unknown or old_runtime) else True)
    return {"name": "技能副本漂移", "ok": ok, "detail": "。".join(detail_parts), "hint": hint}


def _check_font_weights() -> dict:
    """标准字体的字重是否齐备（只有 Regular 时 Word 走合成加粗，大字号整段会发糊）。

    只告警不判 FAIL：GB/T 9704 及单位规则要求领句/三级标题加粗属正常排版，
    风险在于「对只有常规字重的字体整段加粗」。实际字重由 Word 渲染决定，
    此处给出可自查的事实，供 Agent 决定加粗范围。
    """
    from gongwen.cli.font_cmds import _family_has_bold
    from engine.font_embed import BUILTIN_FONT_FILES
    regular_only: list[str] = []
    unknown: list[str] = []
    for name in BUILTIN_FONT_FILES:
        has_bold = _family_has_bold(name)
        if has_bold is False:
            regular_only.append(name)
        elif has_bold is None:
            unknown.append(name)
    if not regular_only and not unknown:
        return {"name": "字体字重", "ok": True, "detail": "标准字体的字族均含粗体面",
                "hint": ""}
    detail = "、".join(f"{n}（仅常规字重）" for n in regular_only)
    if unknown:
        detail += ("；" if detail else "") + "、".join(f"{n}（未安装/无法判定）" for n in unknown)
    hint = ("仅常规字重时 Word 合成加粗会把笔画机械加宽：大字号整段加粗会粘连发糊，"
            "黑体标题叠 bold 更糊。请保持白名单式加粗（仅领句/短标题），"
            "讲话稿正文 body.bold 必须为 false；交付前用 render 逐页目视确认。")
    return {"name": "字体字重", "ok": None,
            "detail": detail, "hint": hint}


def _check_version_consistency() -> dict:
    """检查 4 处版本号是否一致。"""
    import re

    versions = {}
    for fname, pattern in _VERSION_FILES:
        fpath = _PROJECT_ROOT / fname
        if not fpath.exists():
            versions[fname] = None
            continue
        try:
            content = fpath.read_text(encoding="utf-8")
            m = re.search(pattern, content)
            versions[fname] = m.group(1) if m else None
        except Exception:
            versions[fname] = None

    valid = [v for v in versions.values() if v]
    if not valid:
        return {
            "name": "版本号一致性",
            "ok": False,
            "detail": "所有文件均无法读取版本号",
            "hint": "检查项目文件完整性",
        }

    unique = set(valid)
    ok = len(unique) == 1 and len(valid) == len(_VERSION_FILES)
    detail = "; ".join(f"{k}={v or '?'}" for k, v in versions.items())
    return {
        "name": "版本号一致性",
        "ok": ok,
        "detail": detail,
        "hint": None if ok else "版本号不一致，请统一修改为同一版本号（4 处）",
    }


def _check_fonts() -> dict:
    """检查字体文件是否可用（只读，不触发下载）。

    注意：doctor 是诊断命令，保持只读；字体缺失时提示运行 font install，
    而不是在这里静默下载（下载属于 repair/font install 的职责）。
    """
    from gongwen.cli.font_cmds import GONGWEN_FONTS, _get_fonts_dir, _ensure_font_file

    fonts_dir = _get_fonts_dir()
    available = 0
    missing = []

    for font_name, ttf_file in GONGWEN_FONTS.items():
        # 与 font import / 嵌入搜索保持一致：项目缓存、环境目录和系统字体均可，
        # 不再把“只存在于 assets/fonts”误当成唯一可用来源。
        local = _ensure_font_file(ttf_file, fonts_dir)
        if local is not None and local.exists() and local.stat().st_size > 10000:
            available += 1
        else:
            missing.append(font_name)

    # 字体是可选增强：新版本不再随包分发第三方字体，缺字体时仍能正常出文
    # （仅本机渲染回退），因此按 warning（ok=None）提示，不阻断 doctor/CI。
    ok = True if not missing else None
    return {
        "name": "字体文件",
        "ok": ok,
        "detail": (f"{available}/{len(GONGWEN_FONTS)} 可用（缺失: {', '.join(missing)}）"
                   if missing else f"{available}/{len(GONGWEN_FONTS)} 可用（缺失: 无）"),
        "hint": (None if not missing else
                 "可选：缺字体不影响出文。需要本机标准字体时从合法来源导入: "
                 "python -m gongwen font import --from <目录>"),
    }


def _get_skill_name() -> str:
    """从 SKILL.md frontmatter 读取技能名（DSH 规范：name 即目录名）。

    供 _check_skill_sync / _check_skill_frontmatter / cmd_repair 共用，
    避免硬编码技能名导致改名后检查失准。无法解析时返回空串。
    """
    skill_path = _PROJECT_ROOT / "SKILL.md"
    try:
        # P2-29：utf-8-sig 自动剥离 BOM，兼容带 BOM/无 BOM 的 UTF-8；
        # 若用默认编码（Windows 下 cp936/GBK）读 UTF-8 无 BOM 文件会抛 UnicodeDecodeError
        text = skill_path.read_text(encoding="utf-8-sig")
        if not text.startswith("---"):
            return ""
        end = text.index("\n---", 4)
        fm_text = text[4:end]
    except Exception:
        return ""
    try:
        import yaml
        fm = yaml.safe_load(fm_text) or {}
        name = fm.get("name")
        return str(name).strip() if name else ""
    except Exception:
        # 回退：简单键值解析
        for line in fm_text.splitlines():
            line = line.strip()
            if line.startswith("name:"):
                return line.split(":", 1)[1].strip()
        return ""


def _check_skill_sync() -> dict:
    """检查 .dsh/skills/ 中的 SKILL.md 副本是否与根目录一致。"""
    root_skill = _PROJECT_ROOT / "SKILL.md"
    # P2-26：技能名从 frontmatter 动态读取（DSH 规范 name 即目录名），
    # 避免硬编码 gongwen-skill 导致改名后同步检查失准；SKILL.md 缺失时回退默认名
    skill_name = _get_skill_name() or "gongwen-skill"
    dsh_skill = _PROJECT_ROOT / ".dsh" / "skills" / f"{skill_name}.md"
    dsh_skill2 = _PROJECT_ROOT / ".dsh" / "skills" / skill_name / "SKILL.md"

    if not root_skill.exists():
        return {
            "name": "SKILL.md 同步",
            "ok": False,
            "detail": "根目录 SKILL.md 不存在",
            "hint": "项目文件不完整",
        }

    if not dsh_skill.exists() and not dsh_skill2.exists():
        return {
            "name": "SKILL.md 同步",
            "ok": True,
            "detail": "无 .dsh/skills/ 目录（非 DSH 环境，跳过）",
            "hint": None,
        }

    import hashlib

    root_hash = hashlib.md5(root_skill.read_bytes()).hexdigest()
    ok = True
    details = []
    for p, label in [(dsh_skill, "单文件"), (dsh_skill2, "子目录")]:
        if p.exists():
            ph = hashlib.md5(p.read_bytes()).hexdigest()
            match = ph == root_hash
            if not match:
                ok = False
            details.append(f"{label}: {'一致' if match else '不一致'}")

    return {
        "name": "SKILL.md 同步",
        "ok": ok,
        "detail": "; ".join(details),
        "hint": None if ok else "运行: python -m gongwen repair",
    }


def _check_references_sync() -> dict:
    """（v2.25 渐进加载）检查 .dsh 侧 references/ 副本与根目录一致。

    SKILL.md 已拆分为"主文件 + references/*.md 按需读取"，references 不一致
    会导致 Agent 读到旧版操作手册——与 SKILL.md 不同步同级别的问题。
    """
    import hashlib

    refs_src = _PROJECT_ROOT / "references"
    if not refs_src.is_dir():
        return {
            "name": "references 同步",
            "ok": True,
            "detail": "根目录无 references/（旧版结构，跳过）",
            "hint": None,
        }
    skill_name = _get_skill_name() or "gongwen-skill"
    targets = [
        _PROJECT_ROOT / ".dsh" / "skills" / "references",
        _PROJECT_ROOT / ".dsh" / "skills" / skill_name / "references",
    ]
    existing = [t for t in targets if t.is_dir()]
    if not existing:
        return {
            "name": "references 同步",
            "ok": True,
            "detail": "无 .dsh 侧副本（非 DSH 环境，跳过）",
            "hint": None,
        }
    src_files = {p.relative_to(refs_src).as_posix(): hashlib.md5(p.read_bytes()).hexdigest()
                 for p in refs_src.rglob("*") if p.is_file()}
    stale = []
    for t in existing:
        for rel, h in src_files.items():
            f = t / rel
            if not f.exists() or hashlib.md5(f.read_bytes()).hexdigest() != h:
                stale.append(f"{t.relative_to(_PROJECT_ROOT)}/{rel}")
    return {
        "name": "references 同步",
        "ok": not stale,
        "detail": f"{len(existing)} 处副本，" + ("一致" if not stale else f"{len(stale)} 个文件过期"),
        "hint": None if not stale else "运行: python -m gongwen repair",
    }


def _check_skill_frontmatter() -> dict:
    """（P2-25）检查 SKILL.md frontmatter 是否符合 DSH 技能规范。

    依据 DSH 最新技能编写规范（writing-skills）：
      - name 必须存在、为 kebab-case、且与技能目录名一致
      - description 必须存在、非空，是模型在会话目录中看到的唯一自描述
      - whenToUse 建议存在（触发条件，便于模型匹配）
      - user-invocable / disable-model-invocation 若存在必须为布尔值
    frontmatter 必须以 --- 包裹且可被 YAML 解析。
    """
    import re as _re

    skill_path = _PROJECT_ROOT / "SKILL.md"
    if not skill_path.exists():
        return {
            "name": "DSH 技能 frontmatter",
            "ok": False,
            "detail": "根目录 SKILL.md 不存在",
            "hint": "项目文件不完整",
        }

    # P2-29：utf-8-sig 自动剥离 BOM，兼容带 BOM/无 BOM 的 UTF-8；
    # 若用默认编码（Windows 下 cp936/GBK）读 UTF-8 无 BOM 文件会抛 UnicodeDecodeError
    text = skill_path.read_text(encoding="utf-8-sig")
    if not text.startswith("---"):
        return {
            "name": "DSH 技能 frontmatter",
            "ok": False,
            "detail": "缺少 frontmatter（内容未以 --- 开头）",
            "hint": "为 SKILL.md 添加 --- 包裹的 frontmatter",
        }

    # 解析 frontmatter（用 pyyaml 若可用，否则回退简单键值解析）
    fm = None
    try:
        end = text.index("\n---", 4)
        fm_text = text[4:end]
    except ValueError:
        fm_text = None

    parse_ok = False
    error_detail = ""
    if fm_text is not None:
        try:
            import yaml
            fm = yaml.safe_load(fm_text) or {}
            parse_ok = isinstance(fm, dict)
        except Exception as e:
            error_detail = f"{str(e)[:80]}"
            # 回退：简单键值解析
            kv = {}
            for line in fm_text.splitlines():
                line = line.strip()
                if line and ":" in line and not line.startswith("#"):
                    k, v = line.split(":", 1)
                    kv[k.strip()] = v.strip()
            if kv:
                fm = kv
                parse_ok = True

    if not parse_ok:
        return {
            "name": "DSH 技能 frontmatter",
            "ok": False,
            "detail": f"frontmatter 未找到或解析失败（{error_detail or '缺少 --- 闭合'}）",
            "hint": "修正 SKILL.md 的 frontmatter YAML",
        }

    problems = []
    # parse_ok 为真时 fm 必为 dict（yaml.safe_load 校验或 kv 回退），断言供静态 narrowing
    assert isinstance(fm, dict)

    # 1. name：存在、kebab-case
    name = fm.get("name")
    if not name:
        problems.append("缺少 name 字段")
    else:
        if not _re.match(r"^[a-z0-9]+(-[a-z0-9]+)*$", str(name)):
            problems.append(f"name '{name}' 不是 kebab-case")
        # 与技能目录名一致（.dsh/skills/<name>/ 或 .dsh/skills/<name>.md）
        # P2-27：仅当 .dsh/skills 目录存在时才校验，纯 pip 安装（非 DSH 环境）
        # 不携带 .dsh/skills，不应误报目录缺失
        dsh_skills = _PROJECT_ROOT / ".dsh" / "skills"
        if dsh_skills.is_dir():
            dir_candidates = [
                str(dsh_skills / str(name)),
                str(dsh_skills / f"{name}.md"),
            ]
            if not any(Path(c).exists() for c in dir_candidates):
                problems.append(f"name '{name}' 与 .dsh/skills 下无对应目录/文件")

    # 2. description：存在、非空、自描述
    desc = fm.get("description")
    if not desc or not str(desc).strip():
        problems.append("description 为空（模型只能看到 description，必须自描述）")
    elif len(str(desc)) < 30:
        problems.append(f"description 过短（{len(str(desc))} 字），应完整自描述触发条件与能力")

    # 3. whenToUse：建议存在
    when = fm.get("whenToUse")
    if not when or not str(when).strip():
        problems.append("缺少 whenToUse（建议写明触发场景便于模型匹配）")

    # 4. 可选布尔字段类型
    for key in ("user-invocable", "disable-model-invocation"):
        if key in fm and not isinstance(fm[key], bool):
            problems.append(f"{key} 应为布尔值（true/false）")

    ok = not problems
    detail = f"name={fm.get('name', '?')}, description={len(str(fm.get('description', '')))} 字"
    return {
        "name": "DSH 技能 frontmatter",
        "ok": ok,
        "detail": detail if ok else "; ".join(problems),
        "hint": None if ok else "对照 DSH 技能规范修正 SKILL.md frontmatter",
    }


def _check_required_dirs() -> list[dict]:
    """检查必需目录是否存在。"""
    results = []
    for d in _REQUIRED_DIRS:
        p = _PROJECT_ROOT / d
        ok = p.is_dir()
        results.append({
            "name": f"目录: {d}",
            "ok": ok,
            "detail": "存在" if ok else "缺失",
            "hint": None if ok else "项目文件不完整，请重新克隆仓库",
        })
    return results


def _check_style_prompt_library() -> list[dict]:
    """检查风格提示词库可达性与完整性。

    2026-12-25 教训：_load_style_prompt 的路径曾多算一层，14 个风格标签
    全部静默加载为空，"风格增强"无声失效且无任何报错。此处做前置自检：
    文件可达 + 每个正式标签都能取到正文。

    标签清单从 style_helpers 注册表读取，不再本文件硬编码——否则新增语体时
    这里会漏检，正好放过刚加的标签（同一份清单维护两处必漂移）。
    """
    results: list[dict] = []
    try:
        from gongwen.cli.style_helpers import (
            _load_style_prompt,
            _style_prompts_path,
            known_styles,
            style_aliases,
            style_prompts_available,
        )
    except Exception as e:  # noqa: BLE001
        return [{
            "name": "风格提示词库",
            "ok": False,
            "detail": f"模块导入失败: {e}",
            "hint": "检查 gongwen/cli/style_helpers.py",
        }]

    available = style_prompts_available()
    path = _style_prompts_path()
    results.append({
        "name": "风格提示词库: 文件可达",
        "ok": available,
        "detail": str(path) if available else "未找到 prompts/style-prompts.md",
        "hint": None if available else "项目文件不完整，请重新克隆仓库",
    })
    if not available:
        return results

    tracks = known_styles()
    formal = tuple(s for v in tracks.values() for s in v)
    empty = [s for s in formal if not _load_style_prompt(s).strip()]
    results.append({
        "name": "风格提示词库: 标签可加载",
        "ok": not empty,
        "detail": f"{len(formal) - len(empty)}/{len(formal)} 个风格有提示词"
                  f"（公文 {len(tracks['公文风格'])} + 非公文 {len(tracks['非公文语体'])}）"
                  + (f"，缺失：{'、'.join(empty)}" if empty else ""),
        "hint": None if not empty else "提示词段落标题需含风格名，检查 style-prompts.md",
    })

    # 别名是兼容层，不要求独立提示词，但必须能归一到已加载的正式标签
    aliases = style_aliases()
    broken = [a for a, t in aliases.items() if t not in formal]
    results.append({
        "name": "风格提示词库: 别名可归一",
        "ok": not broken,
        "detail": f"{len(aliases)} 个兼容别名均指向正式标签" if not broken
                  else f"指向未注册标签：{'、'.join(broken)}",
        "hint": None if not broken else "检查 style_helpers._STYLE_ALIASES 的目标值",
    })
    return results


def _check_dsh_plugin_files() -> list[dict]:
    """检查 DSH 插件文件是否存在且语法正确。"""
    results = []
    for f in _DSH_FILES:
        p = _PROJECT_ROOT / f
        if not p.exists():
            results.append({
                "name": f"文件: {f}",
                "ok": False,
                "detail": "文件缺失",
                "hint": "项目文件不完整，请重新克隆仓库",
            })
            continue
        size = p.stat().st_size
        if f.endswith(".js"):
            try:
                r = subprocess.run(
                    ["node", "--check", str(p)],
                    capture_output=True, text=True, timeout=10,
                )
                ok = r.returncode == 0
                results.append({
                    "name": f"文件: {f}",
                    "ok": ok,
                    "detail": f"{size} bytes{'（语法错误: ' + r.stderr.strip()[:80] + '）' if not ok else ''}",
                    "hint": None if ok else f"JS 语法错误，请检查 {f}",
                })
            except FileNotFoundError:
                results.append({
                    "name": f"文件: {f}",
                    "ok": True,
                    "detail": f"{size} bytes（node 不可用，跳过语法检查）",
                    "hint": None,
                })
        else:
            results.append({
                "name": f"文件: {f}",
                "ok": True,
                "detail": f"{size} bytes",
                "hint": None,
            })
    return results


def _check_git_status() -> dict:
    """检查工作区是否干净。"""
    try:
        r = subprocess.run(
            ["git", "status", "--short"],
            capture_output=True, text=True, timeout=10,
            cwd=str(_PROJECT_ROOT),
        )
        clean = r.returncode == 0 and not r.stdout.strip()
        return {
            "name": "Git 工作区",
            "ok": clean,
            "detail": "干净" if clean else f"有 {len(r.stdout.strip().splitlines())} 个未提交文件",
            "hint": None if clean else "请提交或暂存未提交的改动",
        }
    except Exception as e:
        return {
            "name": "Git 工作区",
            "ok": True,
            "detail": f"跳过（{str(e)[:60]}）",
            "hint": None,
        }


def _check_pycodestyle() -> dict:
    """检查代码风格（pycodestyle）。"""
    try:
        r = subprocess.run(
            [sys.executable, "-m", "pycodestyle",
             "--max-line-length=120",
             "--exclude=__pycache__,.git,dist,build,tmp_*,*.pyc,.workbuddy,.research,.dsh,.market-pr",
             str(_PROJECT_ROOT)],
            capture_output=True, text=True, timeout=30,
        )
        ok = r.returncode == 0
        # pycodestyle 未安装时 returncode=1 且提示 No module named
        if not ok and "No module named" in (r.stderr or ""):
            return {
                "name": "代码风格 (pycodestyle)",
                "ok": True,
                "detail": "跳过（pycodestyle 未安装）",
                "hint": None,
            }
        lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
        detail = "0 违规" if ok else (
            f"{len(lines)} 个违规（前 5: "
            + "; ".join(lines[:5]) + "）"
        )
        hint = None if ok else (
            "运行: python -m pycodestyle"
            + " --max-line-length=120"
            + " --exclude=__pycache__,.git,dist,build,tmp_*,*.pyc,.workbuddy,.research,.dsh,.market-pr ."
        )
        return {
            "name": "代码风格 (pycodestyle)",
            "ok": ok,
            "detail": detail,
            "hint": hint,
        }
    except Exception as e:
        return {
            "name": "代码风格 (pycodestyle)",
            "ok": True,
            "detail": f"跳过（{str(e)[:60]}）",
            "hint": None,
        }


def _check_npm_package() -> dict:
    """检查 npm 包构建（dry-run）。

    吸取教训：npm install 中断后 --offline 仍显示 "up to date" 但实际文件残缺。
    npm pack 能真实反映包是否可构建，比依赖 install 状态更可靠。
    """
    import shutil
    import re

    pkg_json = _PROJECT_ROOT / "package.json"
    if not pkg_json.exists():
        return {
            "name": "npm 包 (dry-run)",
            "ok": True,
            "detail": "跳过（无 package.json）",
            "hint": None,
        }

    # 探测可用的包管理器：npm > pnpm > yarn
    npm_cmd = shutil.which("npm")
    pnpm_cmd = shutil.which("pnpm")
    yarn_cmd = shutil.which("yarn")
    cmd = npm_cmd or pnpm_cmd or yarn_cmd
    if not cmd:
        return {
            "name": "npm 包 (dry-run)",
            "ok": True,
            "detail": "跳过（未检测到 node/npm/pnpm/yarn）",
            "hint": None,
        }

    try:
        r = subprocess.run(
            [cmd, "pack", "--dry-run", "--ignore-scripts", "--json"],
            capture_output=True, text=True, timeout=30,
            cwd=str(_PROJECT_ROOT),
        )
        ok = r.returncode == 0
        # ignore-scripts 不会执行 prepack 清理，JSON 清单中排除缓存后才等于真实包内容。
        files_count = None
        try:
            import json
            payload = json.loads(r.stdout)
            entries = payload[0].get("files", []) if isinstance(payload, list) else []
            files_count = sum(1 for item in entries
                              if "__pycache__" not in item.get("path", "")
                              and not item.get("path", "").lower().endswith(".pyc"))
        except (ValueError, TypeError, KeyError, AttributeError):
            files_count = None
        detail = (f"{files_count} 文件（已排除缓存）" if files_count is not None
                  else "构建清单已生成（详见 npm pack 输出）") if ok else f"构建失败: {r.stderr.strip()[:80]}"
        return {
            "name": "npm 包 (dry-run)",
            "ok": ok,
            "detail": detail,
            "hint": None if ok else "检查 package.json 和 .npmignore",
        }
    except Exception as e:
        return {
            "name": "npm 包 (dry-run)",
            "ok": True,
            "detail": f"跳过（{str(e)[:60]}）",
            "hint": None,
        }


def _check_network_dns(offline: bool = False) -> dict:
    """网络与 DNS 诊断：检测 GitHub/PyPI 域名是否疑似 DNS 污染。

    原理：系统 DNS 常被污染（返回 198.18.0.0/15 等保留段 Fake-IP），
    通过安全 DNS（DoH）查询真实 IP 对比，判定是否疑似污染，
    并给出 hosts 建议（v2.8.0 规格）。
    --offline 时跳过网络查询（WARN）。
    """
    if offline:
        return {
            "name": "网络/DNS 诊断",
            "ok": None,
            "detail": "已跳过（--offline 离线模式）",
            "hint": None,
        }
    try:
        from gongwen.cli import netcheck
        entries = netcheck.check_hosts()
        s = netcheck.summarize(entries)
        if s.get("polluted"):
            return {
                "name": "网络/DNS 诊断",
                "ok": False,
                "detail": s.get("detail", ""),
                "hint": ("疑似 DNS 污染（系统解析为保留/Fake-IP 段）。"
                         "可参考安全 DNS（DoH）方案，或使用国内镜像；"
                         "hosts 建议： " + s.get("hosts_suggestions", "")),
            }
        if s.get("checked") and s.get("ok_count") == s.get("checked"):
            return {
                "name": "网络/DNS 诊断",
                "ok": True,
                "detail": "GitHub/PyPI 域名解析正常（与安全 DNS 一致）",
                "hint": None,
            }
        return {
            "name": "网络/DNS 诊断",
            "ok": None,
            "detail": s.get("detail", "") or "部分域名解析存在差异",
            "hint": "部分域名解析与安全 DNS 不一致，建议进一步排查",
        }
    except Exception as e:
        return {
            "name": "网络/DNS 诊断",
            "ok": None,
            "detail": "诊断失败: " + str(e)[:100],
            "hint": None,
        }


def _check_display_name_consistency() -> dict:
    """（P2-30）检查各对外承载点的展示名与 DISPLAY_NAME 单一来源一致。

    单一事实来源：gongwen/__init__.py 的 DISPLAY_NAME 常量；此处校验
    SKILL.md description / .claude-plugin 插件清单 / package.json /
    pyproject.toml / dsh/index.js 插件描述 是否与其一致，防止文案漂移。
    只读诊断：承载点文件缺失时按「跳过」处理，不误报 FAIL。
    """
    import json as _json
    import re as _re

    name = DISPLAY_NAME
    problems = []
    skipped = 0

    # 1. SKILL.md frontmatter description 首句
    skill_path = _PROJECT_ROOT / "SKILL.md"
    if skill_path.exists():
        desc = ""
        text = skill_path.read_text(encoding="utf-8-sig")
        if text.startswith("---"):
            try:
                end = text.index("\n---", 4)
                import yaml
                fm = yaml.safe_load(text[4:end]) or {}
                desc = str(fm.get("description", ""))
            except Exception:
                desc = ""
        if not desc.startswith(name):
            problems.append("SKILL.md description 首句不含展示名")
    else:
        skipped += 1

    # 2. .claude-plugin/plugin.json displayName
    plugin_path = _PROJECT_ROOT / ".claude-plugin" / "plugin.json"
    if plugin_path.exists():
        try:
            data = _json.loads(plugin_path.read_text(encoding="utf-8"))
            if data.get("displayName") != name:
                problems.append(f".claude-plugin/plugin.json displayName ≠ {name}")
        except Exception as e:
            problems.append(f".claude-plugin/plugin.json 解析失败: {str(e)[:80]}")
    else:
        skipped += 1

    # 3. .claude-plugin/marketplace.json plugins[0].displayName
    market_path = _PROJECT_ROOT / ".claude-plugin" / "marketplace.json"
    if market_path.exists():
        try:
            data = _json.loads(market_path.read_text(encoding="utf-8"))
            plugins = data.get("plugins") or []
            if not plugins or plugins[0].get("displayName") != name:
                problems.append(".claude-plugin/marketplace.json plugins[0].displayName 不一致")
        except Exception as e:
            problems.append(f".claude-plugin/marketplace.json 解析失败: {str(e)[:80]}")
    else:
        skipped += 1

    # 4. package.json description
    pkg_path = _PROJECT_ROOT / "package.json"
    if pkg_path.exists():
        try:
            data = _json.loads(pkg_path.read_text(encoding="utf-8"))
            if not str(data.get("description", "")).startswith(name):
                problems.append("package.json description 不以展示名开头")
        except Exception as e:
            problems.append(f"package.json 解析失败: {str(e)[:80]}")
    else:
        skipped += 1

    # 5. pyproject.toml description
    pyr_path = _PROJECT_ROOT / "pyproject.toml"
    if pyr_path.exists():
        m = _re.search(r'^description\s*=\s*"([^"]*)"',
                       pyr_path.read_text(encoding="utf-8"), _re.M)
        if not (m and m.group(1).startswith(name)):
            problems.append("pyproject.toml description 不以展示名开头")
    else:
        skipped += 1

    # 6. dsh/index.js 插件描述（description 值可能跨行，取声明块首尾再判断）
    js_path = _PROJECT_ROOT / "dsh" / "index.js"
    if js_path.exists():
        js_text = js_path.read_text(encoding="utf-8")
        desc_block = ""
        lines = js_text.splitlines()
        for i, line in enumerate(lines):
            if line.strip().startswith("export const description"):
                block = lines[i:]
                desc_block = block[0]
                for bl in block[1:]:
                    desc_block += bl
                    if ";" in bl:
                        break
                break
        if name not in desc_block:
            problems.append("dsh/index.js export description 不含展示名")
    else:
        skipped += 1

    skip_note = f"（{skipped} 项文件缺失已跳过）" if skipped else ""
    if problems:
        return {
            "name": "展示名一致性",
            "ok": False,
            "detail": "; ".join(problems) + skip_note,
            "hint": f"以 gongwen/__init__.py 的 DISPLAY_NAME（{name}）为唯一来源统一各承载点",
        }
    return {
        "name": "展示名一致性",
        "ok": True,
        "detail": "6 处承载点均与 DISPLAY_NAME（" + name + "）一致" + skip_note,
        "hint": None,
    }


def _parse_version_tuple(v: str):
    """解析 1.2.3 / 4 / 3.18.0 / 0.1.2-rc.1 / 0.1.2-alpha.1 / 0.1.2-0 → 可比较元组。

    rc.N / alpha.N / 预发布 0 < 同版本正式版（预发布取末尾数字段，正式版取 inf）。
    无法解析返回 None（调用方按不满足处理，保守）。
    """
    import re as _re
    m = _re.match(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.]+))?$", v.strip())
    if not m:
        return None
    major, minor, patch = int(m.group(1)), int(m.group(2) or 0), int(m.group(3) or 0)
    pre = m.group(4)
    if pre is None:
        return (major, minor, patch, float("inf"))
    # 预发布取末尾数字段近似（rc.1→1、alpha.1→1、0→0、裸 rc→0），
    # 仅用于 doctor 下限比较，不追求与 node-semver 逐线规则完全一致
    seg = pre.split(".")[-1]
    n = int(seg) if seg.isdigit() else 0
    return (major, minor, patch, n)


def _peer_branch_minima(range_str: str) -> list:
    """把 peer 范围（可能含 `||` OR 多线）拆成各分支版本下限元组列表。

    背景：DSH 宿主按 0.1.2 / 0.1.5 / 0.1.7 / 0.2.0 等预发布线迭代，
    peer 范围需多线锚定（npm semver 预发布逐线放行），doctor 据此做保守检查：
    安装版本 ≥ 任一分支下限即视为满足（比 node-semver 略宽松，宁可少报）。
    """
    out = []
    for branch in (range_str or "").split("||"):
        b = branch.strip().lstrip(">=").strip()
        if not b:
            continue
        t = _parse_version_tuple(b)
        if t is not None:
            out.append(t)
    return out


def _dsh_profiles() -> list:
    """返回本机 DSH profile 的 node_modules 目录（支持 DSH_HOME 环境变量）。"""
    import os
    dsh_home = os.environ.get("DSH_HOME") or str(Path.home() / ".dsh")
    return sorted(
        p for p in Path(dsh_home).glob("profiles/*/node_modules") if p.is_dir()
    )


def _check_dsh_host_version() -> dict:
    """（O1）DSH 宿主版本检查：本机 @deepseek-ai/dsh 版本须 ≥ 0.1.2-rc.1。

    DSH 迭代频繁（0.1.0-rc → 0.1.2-rc 一周数版），插件按 Bluebook API 实现，
    宿主过低时插件可能无法加载；纯 CLI 环境（无 DSH 安装）跳过不误报。
    """
    min_key = _parse_version_tuple("0.1.2-rc.1")  # 与 CHANGELOG/README 声明一致
    found = []
    for nm in _dsh_profiles():
        pkg = nm / "@deepseek-ai" / "dsh" / "package.json"
        if not pkg.exists():
            continue
        try:
            ver = str(json.loads(pkg.read_text(encoding="utf-8")).get("version", ""))
        except Exception:
            continue
        found.append((nm.parent.name, ver))
    if not found:
        return {
            "name": "DSH 宿主版本",
            "ok": True,
            "detail": "未检测到 DSH 安装（纯 CLI / 非 DSH 环境，跳过）",
            "hint": None,
        }
    detail = "；".join(f"{name}={ver}" for name, ver in found)
    low = [f"{name}={ver}" for name, ver in found
           # 版本元组动态长度（int/float 尾段），逐元素比较语义正确
           if (k := _parse_version_tuple(ver)) is None or k < min_key]  # pyright: ignore[reportOperatorIssue]
    if low:
        return {
            "name": "DSH 宿主版本",
            "ok": False,
            "detail": f"{detail}（低于要求 0.1.2-rc.1）",
            "hint": "升级 DSH 到 ≥ 0.1.2-rc.1，或改用方式一（Skill 文件系统）",
        }
    return {
        "name": "DSH 宿主版本",
        "ok": True,
        "detail": f"{detail}（满足 ≥ 0.1.2-rc.1）",
        "hint": None,
    }


def _load_peer_requirements() -> dict:
    """从项目 package.json 读取 peerDependencies 作为下限（单一事实来源）。"""
    try:
        data = json.loads((_PROJECT_ROOT / "package.json").read_text(encoding="utf-8"))
        return dict(data.get("peerDependencies") or {})
    except Exception:
        return {}


def _check_dsh_peer_deps() -> dict:
    """（O2）peer 依赖满足性检查：本机 DSH 安装须提供插件声明的 peer 包且版本达标。

    下限以 package.json 的 peerDependencies 为权威来源（不硬编码），
    从本机各 DSH profile 的 node_modules 探测实际安装；
    未检测到 DSH 宿主（@deepseek-ai/dsh）时跳过，与 O1 口径一致，避免误报。
    """
    nm_dirs = _dsh_profiles()
    if not nm_dirs:
        return {
            "name": "DSH peer 依赖",
            "ok": True,
            "detail": "未检测到 DSH 安装（跳过）",
            "hint": None,
        }
    # 先确认存在 DSH 宿主：嵌套依赖扁平化（pnpm）时 peer 可能在深层目录，
    # 逐层探测 @deepseek-ai/dsh 存在性，缺失说明宿主不在此布局，跳过不误报
    host_found = any(
        (nm / "@deepseek-ai" / "dsh" / "package.json").exists() for nm in nm_dirs
    )
    if not host_found:
        return {
            "name": "DSH peer 依赖",
            "ok": True,
            "detail": "未检测到 DSH 宿主安装（@deepseek-ai/dsh 不在 profile 目录，跳过）",
            "hint": None,
        }
    peers = _load_peer_requirements()
    if not peers:
        return {
            "name": "DSH peer 依赖",
            "ok": True,
            "detail": "package.json 无 peerDependencies（跳过）",
            "hint": None,
        }
    problems = []
    checked = 0
    for peer, minimum in peers.items():
        branch_mins = _peer_branch_minima(minimum)
        installed = []
        for nm in nm_dirs:
            pkg = nm / peer / "package.json"
            if pkg.exists():
                try:
                    ver = str(json.loads(pkg.read_text(encoding="utf-8")).get("version", ""))
                except Exception:
                    ver = ""
                installed.append((nm.parent.name, ver))
        if not installed:
            problems.append(f"{peer}: 所有 profile 均未安装（要求 {minimum}）")
            continue
        checked += 1
        for profile, ver in installed:
            key = _parse_version_tuple(ver)
            # 满足 = 不低于任一分支下限（多线 OR 保守判定）
            ok = key is not None and any(key >= mn for mn in branch_mins)
            if not ok:
                problems.append(f"{peer}: {profile}={ver or '未知'}（要求 {minimum}）")
    if problems:
        return {
            "name": "DSH peer 依赖",
            "ok": False,
            "detail": "；".join(problems),
            "hint": "在 DSH profile 下重新安装依赖（npm install），或升级 DSH",
        }
    return {
        "name": "DSH peer 依赖",
        "ok": True,
        "detail": f"已探测 {checked} 项 peer 依赖，均满足",
        "hint": None,
    }


def _run_all_checks(offline: bool = False) -> dict:
    """运行所有检查，返回结构化报告。"""
    t0 = time.time()

    report = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "project_root": str(_PROJECT_ROOT),
        "elapsed_seconds": 0,
        "summary": {"total": 0, "ok": 0, "warning": 0, "failed": 0},
        "checks": [],
    }

    def add(entry):
        report["checks"].append(entry)
        report["summary"]["total"] += 1
        if entry.get("ok") is True:
            report["summary"]["ok"] += 1
        elif entry.get("ok") is False:
            report["summary"]["failed"] += 1
        else:
            report["summary"]["warning"] += 1

    add(_check_python_version())
    add(_check_runtime_source())
    # 技能副本漂移：技能目录里的旧副本比 site-packages 更隐蔽（Agent 直接读其规则）
    add(_check_skill_copies())
    # 字体字重：只有 Regular 字重时合成加粗会发糊，影响加粗范围决策
    add(_check_font_weights())
    for dep_result in _check_core_deps():
        add(dep_result)
    add(_check_version_consistency())
    for dir_result in _check_required_dirs():
        add(dir_result)
    for style_result in _check_style_prompt_library():
        add(style_result)
    add(_check_fonts())
    for file_result in _check_dsh_plugin_files():
        add(file_result)
    add(_check_skill_sync())
    add(_check_references_sync())
    add(_check_skill_frontmatter())
    add(_check_display_name_consistency())
    add(_check_dsh_host_version())
    add(_check_dsh_peer_deps())
    add(_check_git_status())
    add(_check_pycodestyle())
    add(_check_npm_package())
    add(_check_network_dns(offline))

    report["elapsed_seconds"] = round(time.time() - t0, 1)
    return report


def cmd_doctor(args):
    """全面诊断：检查所有组件状态，输出结构化报告。

    吸取实际教训：npm install 中断后 --offline 仍显示 "up to date"，
    但实际文件残缺。本命令逐一检查每个组件，不依赖"看起来正常"的状态。
    """
    use_json = getattr(args, "json", False)
    offline = getattr(args, "offline", False)
    report = _run_all_checks(offline=offline)

    if use_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["summary"]["failed"] == 0 else 1

    s = report["summary"]
    print(f"🔍 {DISPLAY_NAME} 健康诊断")
    print(f"   项目根目录: {report['project_root']}")
    print(f"   诊断时间: {report['timestamp']}")
    print(f"   耗时: {report['elapsed_seconds']}s")
    print(f"{'-' * 60}")

    for check in report["checks"]:
        icon = "OK" if check["ok"] else "XX"
        name = check["name"]
        detail = check.get("detail", "")
        print(f"  [{icon}] {name}")
        if detail:
            print(f"       {detail}")
        if check.get("hint"):
            print(f"       hint: {check['hint']}")

    print(f"{'-' * 60}")
    print(f"  总计: {s['total']} | OK {s['ok']} | FAIL {s['failed']} | WARN {s['warning']}")

    if s["failed"] > 0:
        print("")
        print(f"发现 {s['failed']} 个问题，运行以下命令修复：")
        print("   python -m gongwen repair")
        print("   或按上述提示逐个修复")

    return 0 if s["failed"] == 0 else 1


def cmd_repair(args):
    """修复常见问题：自动修复 + 提示修复。"""
    import subprocess as _sp

    print(f"{DISPLAY_NAME} 修复工具")
    print(f"{'-' * 60}")

    fixes = 0
    total = 0
    failures = 0

    # 1. 修复 Python 依赖
    total += 1
    print(f"[{total}] 检查 Python 依赖...")
    missing_deps = []
    for dep in _CORE_DEPS:
        try:
            r = _sp.run(
                [sys.executable, "-m", "pip", "show", dep],
                capture_output=True, text=True, timeout=10,
            )
            if r.returncode != 0:
                missing_deps.append(dep)
        except Exception:
            missing_deps.append(dep)

    if missing_deps:
        print(f"   缺失: {', '.join(missing_deps)}")
        print("   运行: pip install -r requirements.txt")
        try:
            r = _sp.run(
                [sys.executable, "-m", "pip", "install", "-r",
                 str(_PROJECT_ROOT / "requirements.txt")],
                capture_output=True, text=True, timeout=120,
            )
            if r.returncode == 0:
                print("   依赖安装成功")
                fixes += 1
            else:
                print(f"   安装失败: {r.stderr.strip()[:200]}")
                failures += 1
        except Exception as e:
            print(f"   安装失败: {e}")
            failures += 1
    else:
        print("   所有依赖已安装")

    # 2. 修复字体
    total += 1
    print(f"[{total}] 检查字体...")
    from gongwen.cli.font_cmds import GONGWEN_FONTS, _get_fonts_dir, _ensure_font_file

    fonts_dir = _get_fonts_dir()
    missing_fonts = []
    for font_name, ttf_file in GONGWEN_FONTS.items():
        local = fonts_dir / ttf_file
        if not (local.exists() and local.stat().st_size > 10000):
            ttf_path = _ensure_font_file(ttf_file, fonts_dir)
            if not (ttf_path and ttf_path.exists()):
                missing_fonts.append(font_name)

    if missing_fonts:
        print(f"   缺失字体: {', '.join(missing_fonts)}")
        print("   运行: python -m gongwen font install")
        try:
            from gongwen.cli.font_cmds import cmd_font as _install_fonts

            class _Args:
                action = "install"

            ret = _install_fonts(_Args())
            if ret == 0:
                print("   字体安装成功")
                fixes += 1
            else:
                print("   字体安装可能未完全成功")
                failures += 1
        except Exception as e:
            print(f"   安装失败: {e}")
            failures += 1
    else:
        print("   所有字体可用")

    # 3. 修复 SKILL.md 同步
    total += 1
    print(f"[{total}] 同步 SKILL.md 到 .dsh/skills/...")
    root_skill = _PROJECT_ROOT / "SKILL.md"
    # P2-28：技能名从 frontmatter 动态读取，与 doctor 检查保持一致
    repair_skill_name = _get_skill_name() or "gongwen-skill"
    dsh_targets = [
        _PROJECT_ROOT / ".dsh" / "skills" / f"{repair_skill_name}.md",
        _PROJECT_ROOT / ".dsh" / "skills" / repair_skill_name / "SKILL.md",
    ]

    if not root_skill.exists():
        print("   根目录 SKILL.md 不存在，无法同步")
        failures += 1
    else:
        synced = 0
        for target in dsh_targets:
            if target.parent.exists():
                target.write_bytes(root_skill.read_bytes())
                synced += 1
                print(f"   已同步到 {target.relative_to(_PROJECT_ROOT)}")
        if synced > 0:
            fixes += 1
        else:
            print("   无 .dsh/skills/ 目录（非 DSH 环境，跳过）")

    # 4. 渐进加载：references/ 与 SKILL.md 一同同步（v2.25）
    refs_src = _PROJECT_ROOT / "references"
    if root_skill.exists() and refs_src.is_dir():
        print(f"[+] 同步 references/ 到 .dsh/skills/...")
        import shutil as _shutil
        ref_synced = 0
        for target in dsh_targets:
            # 单文件形态（skills/<name>.md）→ skills/references/；
            # 子目录形态（skills/<name>/SKILL.md）→ skills/<name>/references/
            dest = target.parent / "references"
            if target.parent.exists():
                _shutil.copytree(refs_src, dest, dirs_exist_ok=True)
                ref_synced += 1
                print(f"   references → {dest.relative_to(_PROJECT_ROOT)}")
        if ref_synced:
            fixes += 1
        else:
            print("   无 .dsh/skills/ 目录（非 DSH 环境，跳过）")

    # 完成
    print(f"{'-' * 60}")
    print(f"修复完成: {fixes}/{total} 项已修复")
    if fixes > 0:
        print("建议重新运行 python -m gongwen doctor 确认修复结果")
    return 1 if failures else 0

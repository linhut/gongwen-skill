#!/usr/bin/env python3

# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the MIT License. See the LICENSE file for details.
#
# -*- coding: utf-8 -*-
"""
gongwen.cli.helpers —— CLI 共享辅助函数。

从 _legacy.py 提取的纯辅助函数，无 engine 依赖。
逐步迁移：_legacy.py 从此模块导入，消除单文件膨胀。
"""
from __future__ import annotations

import json
import logging
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

_logger = logging.getLogger(__name__)

# 文件名关键词 → 公文类型（长关键词优先）
TYPE_KEYWORDS = {
    "会议纪要": "meeting", "技术方案": "technical_proposal",
    "通知": "notice", "请示": "request", "报告": "report",
    "函": "letter", "纪要": "minutes", "决定": "decision",
    "通告": "announcement", "公告": "notice_public", "命令": "command",
    "通报": "bulletin", "议案": "bill", "批复": "reply",
    "指示": "instruction", "制度": "regulation", "公报": "communique",
    "意见": "opinion", "总结": "summary", "方案": "work_plan",
    "计划": "work_plan", "桌签": "table_sign", "决议": "resolution",
    # v2.18：台前朗读件（领导发言/讲话/致辞）字号比常规公文大，必须落到 speech 规则，
    # 否则"XX在XX会议上的发言.docx"会落到默认 notice（16pt）
    "讲话稿": "speech", "发言稿": "speech", "演讲稿": "speech",
    "致辞稿": "speech", "主持词": "host_speech", "主持稿": "host_speech",
    "新闻稿": "news", "简报": "news",
    "讲话": "speech", "发言": "speech", "致辞": "speech",
}
# 发言/讲话类文件名 → 朗读件文种（供 optimize 等路径判断是否跳过首句加粗等）
READ_ALOUD_TYPES = frozenset({"speech", "host_speech"})

# 官方镜像仓库（GitHub 为 check-update 备用判定渠道，GitCode/AtomGit 作国内镜像）
REPO_MIRRORS = {
    "GitHub": "https://github.com/linhut/gongwen-skill.git",
    "GitCode": "https://gitcode.com/linhut/gongwen-skill.git",
    "AtomGit": "https://atomgit.com/linhut/gongwen-skill.git",
}

# PyPI JSON API
PYPI_API = "https://pypi.org/pypi/gongwen-skill/json"


def _match_keyword(text: str, kw_map: dict) -> tuple[str | None, str | None]:
    """在文本里按「长关键词优先」匹配文种关键词，返回 (命中词, 文种)。

    长优先是为了让"实施方案"压过"方案"、"技术方案"压过"方案"，
    否则短词先命中会把具体文种吃掉。
    """
    if not text:
        return None, None
    for kw in sorted(kw_map, key=len, reverse=True):
        if kw and kw in text:
            return kw, kw_map[kw]
    return None, None


def _title_text(input_path: "str | Path", model=None) -> str:
    """取「标题区」文本：前 5 个非空段落（封面 / 大标题所在区）。

    只看标题区而不是全文：正文里偶然出现的「请示」「通知」不该决定文种
    （如方案正文提到"按通知要求"）。
    """
    if model is None:
        try:
            from engine.core.document.parser import parse_docx
            model = parse_docx(input_path)
        except Exception as exc:
            _logger.debug("标题区关键词判定跳过（解析失败）: %s", exc)
            return ""
    out: list[str] = []
    for p in model.paragraphs:
        t = (p.text or "").strip()
        if t:
            out.append(t)
        if len(out) >= 5:
            break
    return "\n".join(out)


def detect_doc_type(input_path: "str | Path", explicit: str | None,
                    model=None) -> tuple[str, str]:
    """确定文种类型，返回 (类型, 来源说明)。

    优先级（v2.21.2，逐级降级，越靠前越可信）：
      1. 用户显式 -t（最高）
      2. **文件名关键词**（`rules/official/*.yaml` 的 `filename_keywords` + 内置表，长词优先）
      3. **标题区关键词**（文件名没命中时；前 5 个非空段落的封面/大标题）
      4. 结构特征（目录/多级编号/无主送/无落款 → 非公文长文档）
      5. 默认 notice

    第 2、3 级命中"方案/通知"家族时，再用结构特征复核是否其实是长文档；
    若命中的已是长文档专属文种（technical_proposal / guideline / implementation_plan），
    则结构只用于**确认**、不改写类型。

    说明：判定逻辑与文种无关（只看关键词表与结构特征），新增文种只需在规则文件里
    写 `filename_keywords:`，无需改代码。

    v2.21 性能：`model` 可传入调用方已解析的文档模型，避免结构判定二次解析
    （长文档二次解析代价与首次等同，是最容易被忽略的一处重复开销）。
    """
    if explicit:
        return explicit, "用户指定"

    kw_map = _merged_type_keywords()

    # 2) 文件名关键词（最强信号）
    matched_kw, matched_type = _match_keyword(Path(input_path).stem, kw_map)
    origin = f"文件名含「{matched_kw}」"

    # 3) 文件名没命中 → 看标题区。扫描件/导出文件常被命名成
    #    "扫描件001.docx""20261130.pdf"，但封面大标题写着真实文种。
    if matched_type is None:
        matched_kw, matched_type = _match_keyword(_title_text(input_path, model), kw_map)
        origin = f"文档标题含「{matched_kw}」"

    if matched_type is None:
        # 4) 无关键词命中：按结构特征判定是否属非公文长文档
        ev = _doc_evidence(input_path, model=model)
        if ev and ev["longdoc_score"] >= 2:
            kind = "guideline" if ev["standard_like"] else "technical_proposal"
            return kind, "结构特征推断（" + "、".join(ev["signals"]) + "；无公文要素）"
        return "notice", "默认（未识别到类型关键词）"

    # 关键词命中"方案/通知"家族，但结构明显是长文档 → 纠正
    if matched_type in _AMBIGUOUS_TYPES:
        ev = _doc_evidence(input_path, model=model)
        if ev and ev["strong_longdoc"]:
            # 关键词本身已给出「长文档专属文种」时不再降级：
            # implementation_plan 自带 skeleton.sections（封面+修订记录+目录+8 章），
            # 它生成的就是长文档结构，若改成 technical_proposal 会拿错规则，
            # 一条骨架能查出 40+ 条假问题（v2.21.1 实测 44 条）。
            if matched_type in _LONGDOC_TYPES:
                return matched_type, (f"{origin}，结构确认为非公文长文档"
                                      f"（{'、'.join(ev['signals'])}）")
            kind = "guideline" if ev["standard_like"] else "technical_proposal"
            return kind, (f"{origin}，但结构为非公文长文档"
                          f"（{'、'.join(ev['signals'])}）")
    return matched_type, f"{origin}推断"


# 关键词命中后需用结构特征复核的文种（"方案"家族在同一单位里两种范式都存在）
_AMBIGUOUS_TYPES = frozenset({"work_plan", "implementation_plan", "notice", "report"})

# 本身就是长文档的文种：结构特征只用于确认，不用来改写类型
_LONGDOC_TYPES = frozenset({"technical_proposal", "guideline", "implementation_plan"})

# 非公文长文档的结构特征词（前置区 / 编号体系 / 公文要素缺失）
_LONGDOC_FRONT_MARKERS = ("目录", "目 录", "目　录", "修订记录", "文档编号", "文件编号",
                          "编制单位", "版本号", "密级")
_MULTI_NUM_RE = re.compile(r"^\d{1,2}(?:[.．]\d{1,2})+[\s\u3000、．.]")
_CHAPTER_RE = re.compile(r"^第[一二三四五六七八九十百\d]+[章节篇]")
_TYPE_KEYWORDS_CACHE: dict[str, object] = {"mtime": -1.0, "map": {}}


def _merged_type_keywords() -> dict[str, str]:
    """合并"规则文件声明的 filename_keywords"与内置 TYPE_KEYWORDS。

    规则声明优先（同关键词以规则为准），并带 mtime 缓存避免每次重复读盘。
    """
    try:
        from engine.config import RULES_DIR, CUSTOM_RULES_DIR, USER_RULES_DIR
        import yaml
        newest = 0.0
        files = []
        for d in (RULES_DIR, CUSTOM_RULES_DIR, USER_RULES_DIR):
            try:
                for p in d.glob("*.yaml"):
                    files.append(p)
                    newest = max(newest, p.stat().st_mtime)
            except OSError:
                continue
        if _TYPE_KEYWORDS_CACHE["mtime"] == newest and _TYPE_KEYWORDS_CACHE["map"]:
            return dict(_TYPE_KEYWORDS_CACHE["map"])  # type: ignore[arg-type]
        mapping: dict[str, str] = dict(TYPE_KEYWORDS)
        for f in files:
            if f.stem.startswith("_"):
                continue
            try:
                # v2.21 性能：先按文本预筛再解析 YAML。29 个规则文件共 180KB，
                # 只有 3 个声明了 filename_keywords，全量 safe_load 约 230ms（纯 Python
                # 实现的 PyYAML，跨平台同速），而文本查找只要微秒级。
                text = f.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if "filename_keywords" not in text:
                continue
            try:
                data = yaml.safe_load(text) or {}
            except Exception:
                continue
            kws = data.get("filename_keywords") if isinstance(data, dict) else None
            if isinstance(kws, list):
                for kw in kws:
                    if isinstance(kw, str) and kw.strip():
                        mapping[kw.strip()] = f.stem
        _TYPE_KEYWORDS_CACHE["mtime"] = newest
        _TYPE_KEYWORDS_CACHE["map"] = mapping
        return dict(mapping)
    except Exception as exc:      # 规则目录不可读时退回内置表，不影响主流程
        _logger.debug("读取规则文件 filename_keywords 失败，退回内置表: %s", exc)
        return dict(TYPE_KEYWORDS)


def _doc_evidence(input_path: "str | Path", model=None) -> dict | None:
    """解析文档，提取"是否非公文长文档"的结构证据（解析失败返回 None）。

    判定与文种无关：只看版面事实——
      * 前置区标记（目录/修订记录/文档编号/编制单位/版本号）
      * 多级编号标题（1.1 / 1.1.1 / 第N章）
      * 公文要素缺失（无主送机关 salutation、无落款 signature/date）

    model 传入时直接复用，不再二次解析（v2.21）。
    """
    if model is None:
        try:
            from engine.core.document.parser import parse_docx
            model = parse_docx(input_path)
        except Exception as exc:
            _logger.debug("文种结构判定跳过（解析失败）: %s", exc)
            return None

    paras = [p for p in model.paragraphs if (p.text or "").strip()]
    if not paras:
        return None
    head = "\n".join((p.text or "").strip() for p in model.paragraphs[:80])
    roles = {(p.role or "") for p in model.paragraphs}
    multi = sum(1 for p in paras if _MULTI_NUM_RE.match((p.text or "").strip()))
    chapter = sum(1 for p in paras if _CHAPTER_RE.match((p.text or "").strip()))

    signals = []
    score = 0
    if any(m in head for m in _LONGDOC_FRONT_MARKERS):
        signals.append("有目录/修订记录等前置区")
        score += 1
    if multi >= 3 or chapter >= 2:
        signals.append(f"多级编号标题 {max(multi, chapter)} 处")
        score += 1
    if "salutation" not in roles and "signature" not in roles:
        signals.append("无主送机关与落款")
        score += 1
    if len(paras) >= 25:
        score += 1

    # "标准文本风"：总则/术语和定义/附则/引用文件同时出现
    standard_like = sum(1 for k in ("总则", "术语", "附则", "引用文件") if k in head) >= 3
    return {
        "score": score,
        "longdoc_score": score,
        "strong_longdoc": score >= 2 and (multi >= 3 or chapter >= 2 or "有目录/修订记录等前置区" in signals),
        "standard_like": standard_like,
        "signals": signals,
    }


def extract_dominant_style(changes: list[dict]) -> str | None:
    """从 changes 列表中提取出现次数最多的 style 标签。"""
    styles = [c.get("style", "") for c in changes if c.get("style", "").strip()]
    if not styles:
        return None
    return Counter(styles).most_common(1)[0][0]


def build_output_name(input_path: "str | Path", convention: str, style: str | None = None) -> str:
    """根据命名规范构造输出文件名（不含路径，仅文件名）。

    规范（v2.18，用户要求：分隔符由 "+" 改为 "_"，日期用 YYYY-MM-DD）：
    - 路径 A / C（格式优化 / 模板生成）：{原文档名}_{日期}_v{版本号}.docx
    - 路径 B（内容优化对比文档）：{原文档名}_{内容风格}_{日期}_v{版本号}.docx

    版本叠加：输入文件名末尾含版本号（+v2 / _v2 / -v2 / v2）时自动 +1；
    旧格式文件名中的日期段（+20261127 / +2026-11-27）会一并剥掉，避免日期叠加。
    """
    stem = Path(input_path).stem
    today = date.today().strftime("%Y-%m-%d")

    version = 1
    v_match = re.search(r'(?:^|[+_\- ])v(\d+)$', stem)
    if v_match:
        version = int(v_match.group(1)) + 1
        stem = stem[:v_match.start()]
    # 剥掉旧命名遗留的日期段（+20261127 / _2026-11-27 等）
    stem = re.sub(r'(?:^|[+_\- ])\d{4}(?:-\d{2}-\d{2}|\d{4})$', '', stem)

    stem = stem.rstrip('+ _-')

    if convention == "B":
        style_part = f"_{style}" if style else ""
        return f"{stem}{style_part}_{today}_v{version}.docx"
    else:
        return f"{stem}_{today}_v{version}.docx"


def parse_config_overrides(raw: str) -> dict | None:
    """解析 --config-overrides 参数值为 dict，空或无效时返回 None。"""
    if not raw or not raw.strip():
        return None
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
        print("警告: --config-overrides 不是有效 JSON 对象，已忽略", file=sys.stderr)
        return None
    except json.JSONDecodeError as e:
        print(f"警告: --config-overrides JSON 解析失败 ({e})，已忽略", file=sys.stderr)
        return None


def load_rules_with_overrides(doc_type: str, overrides_raw: str) -> dict:
    """加载合并规则并应用 DSH 配置覆盖（优先级最高）。"""
    from engine.core.rules.manager import load_rules_merged, apply_config_overrides
    rules = load_rules_merged(doc_type)
    overrides = parse_config_overrides(overrides_raw)
    if overrides:
        rules = apply_config_overrides(rules, overrides)
    return rules


def echo_progress(msg: str) -> None:
    """输出进度信息到 stderr（不干扰 --json stdout）。"""
    print(msg, file=sys.stderr)


def parse_version(v: str) -> list[int]:
    """解析版本号字符串为可比较的整数列表。"""
    s = v[1:] if v.startswith("v") else v
    return [int(x) for x in s.split(".")[:3]]


def safe_backup_input(input_path: Path) -> Path:
    """安全备份输入文件到临时目录。"""
    import tempfile
    import datetime as _dt
    import shutil
    backup_dir = Path(tempfile.gettempdir()) / "gongwen_backup"
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = backup_dir / f"{ts}_{input_path.name}"
    shutil.copy2(str(input_path), str(backup_path))
    return backup_path


def safe_write_output(output_path: Path, write_fn) -> Path:
    """F5 修复：尝试写入输出文件，被占用时自动重命名 _v2/_v3…。"""
    try:
        write_fn(output_path)
        return output_path
    except PermissionError:
        print(f"⚠️ 输出文件被占用（{output_path.name} 可能被其他程序打开），正在尝试备用文件名…")
        for i in range(2, 100):
            alt = output_path.with_stem(f"{output_path.stem}_v{i}")
            if alt.exists():
                continue
            try:
                write_fn(alt)
                print(f"⚠️ 已自动保存为: {alt.name}（原文件 {output_path.name} 未改动）")
                return alt
            except PermissionError:
                continue
        raise


def verify_output_fresh(output_path: Path, start_time: float, label: str = "输出文件") -> bool:
    """验证输出文件修改时间晚于运行开始时间。"""
    try:
        mtime = output_path.stat().st_mtime
        fresh = mtime >= start_time - 1
        if not fresh:
            print(f"⚠️ {label} {output_path.name} 修改时间早于本次运行开始，可能未成功更新（文件被锁定）")
        return fresh
    except FileNotFoundError:
        print(f"⚠️ {label} 不存在: {output_path}")
        return False
    except Exception as e:
        print(f"⚠️ 无法验证 {label}: {e}")
        return False


def _parse_pypi_version(data: dict) -> str:
    """从 PyPI JSON 响应提取版本号（自动补 v 前缀）。"""
    version = data.get("info", {}).get("version", "")
    if version and not version.startswith("v"):
        version = "v" + version
    return version


def latest_version_from_pypi(timeout: int = 10) -> tuple[bool, str]:
    """从 PyPI JSON API 查询最新发布版本。

    DNS 污染兜底：常规请求失败时自动用安全 DNS（DoH）真实 IP + TLS SNI
    直连重试（PyPI 域名也可能被污染），用户零操作。
    """
    import urllib.request
    try:
        req = urllib.request.Request(PYPI_API, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return True, _parse_pypi_version(data)
    except Exception as e:
        try:
            from gongwen.cli import netcheck as gwnet
            raw = gwnet.download_with_doh_fallback(PYPI_API, timeout=timeout)
            data = json.loads(raw.decode("utf-8"))
            return True, _parse_pypi_version(data)
        except Exception as e2:
            return False, str(e2 or e)[:120]

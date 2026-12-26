# This file is part of the Official Document AI Assistant.
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""
Format checker: validates a DocumentModel against loaded rules.
Returns a list of CheckIssue objects.
"""
from __future__ import annotations
import re
from dataclasses import dataclass
from typing import Any

from engine.core.document.models import DocumentModel
from engine.utils.logger import logger
from engine.utils.parse import parse_line_spacing, parse_indent, em_base_pt

# P2-26: 1em = 16pt（公文字号基准，正文 16pt），与 modifier 保持一致
EM_TO_PT = 16.0


@dataclass
class CheckIssue:
    """A single issue found during format checking."""
    rule_id: str
    check_type: str        # format / typo / expression / logic
    severity: str          # P0 / P1 / P2
    name: str
    location: str          # e.g. "paragraph:3"
    original_text: str = ""
    suggested_fix: str = ""
    reason: str = ""


def check_document(model: DocumentModel, rules: dict[str, Any]) -> list[CheckIssue]:
    """
    Run all check_rules from the rule set against the document model.

    Args:
        model: Parsed document model.
        rules: Merged rule dictionary (common + type-specific).

    Returns:
        List of CheckIssue instances.
    """
    issues: list[CheckIssue] = []
    check_rules = rules.get("check_rules", [])
    # v2.19：文种级"停用检查"清单——非公文类长文档（技术方案/实施方案/导则）不适用
    # 公文专有项（主送机关、抄送、落款、编号正文首句加粗等），在规则文件里声明停用。
    disabled = set(rules.get("disabled_checks") or [])
    # v2.20：编号体系（gongwen 公文 / tech 技术文档），影响标题层级的选取
    em_base = em_base_pt(rules)      # "2em" 折算基准（公文16pt / 技术文档10.5pt）
    _body_cfg = rules.get("body") if isinstance(rules.get("body"), dict) else {}
    _structure = rules.get("structure")
    heading_scheme = (rules.get("heading_scheme")
                      or (_structure.get("heading_scheme")
                          if isinstance(_structure, dict) else None)
                      or "gongwen")

    # v2.21：单次检查内的派生结果缓存（目录位置、正文段列表、小标题判定），
    # 避免同一份文档被 65 条规则各扫一遍。作用域限于本次调用，不跨文档累积。
    _check_cache: dict = {}

    for rule in check_rules:
        rule_id = rule.get("id", "UNKNOWN")
        if rule_id in disabled:
            logger.debug(f"check_document: 规则 {rule_id} 在本文种下已停用")
            continue
        field_path = rule.get("field", "")
        expected = rule.get("expected")
        severity = rule.get("severity", "P2")
        name = rule.get("name", "")
        message = rule.get("message", "")
        # P3-12：check_rules 缺 severity 时静默降级为 P2——补一条 warning 便于排查
        if "severity" not in rule:
            logger.warning(f"check_rule '{rule_id}' 缺少 severity，静默按 P2 处理")

        # Dispatch based on field path prefix
        # P2-17 修复：title.* 与 heading_0./doc_title.* 统一走 level=0 检查（同一大标题），
        # 避免两套路径逻辑不一致导致同一规则重复/漏报
        # 规则字段 → 检查函数的公共实参（v2.21：收敛成一行为下方分发复用）
        _args = (model, rule_id, severity, name, field_path, expected, message)
        if field_path == "title.size" and str(expected).lower() == "dynamic":
            issues.extend(_check_dynamic_title_size(model, rules, rule_id, severity, name, message))
        elif field_path in ("title.pattern", "title.style", "title.max_length"):
            issues.extend(_check_title_declared(model, rule_id, severity, name, field_path,
                                                expected, message))
        elif field_path.startswith(("heading_0.", "doc_title.", "title.")):
            issues.extend(_check_heading_level(*_args, level=0, em_base=em_base))
        elif field_path.startswith("heading_1."):
            issues.extend(_check_heading_level(*_args, level=1,
                                               heading_scheme=heading_scheme, em_base=em_base))
        elif field_path.startswith("heading_2."):
            issues.extend(_check_heading_level(*_args, level=2,
                                               heading_scheme=heading_scheme, em_base=em_base))
        elif field_path.startswith("heading_3."):
            issues.extend(_check_heading_level(*_args, level=3,
                                               heading_scheme=heading_scheme, em_base=em_base))
        elif field_path.startswith("heading_4."):
            # 改动3：四级标题（（1）（2）…）检查
            issues.extend(_check_heading_level(*_args, level=4,
                                               heading_scheme=heading_scheme, em_base=em_base))
        elif field_path.startswith("body."):
            issues.extend(_check_body(model, rule_id, severity, name, field_path, expected, message,
                                      em_base=em_base,
                                      skip_subheadings=bool((_body_cfg or {}).get("exclude_subheadings")),
                                      cache=_check_cache))
        elif field_path.startswith("page_setup."):
            issues.extend(_check_page_setup(model, rule_id, severity, name, field_path, expected, message))
        elif field_path.startswith("signature.") or field_path.startswith("date."):
            issues.extend(_check_signature_area(model, rule_id, severity, name, field_path, expected, message, rules))
        elif field_path == "salutation.check":
            issues.extend(_check_salutation_declared(model, rule_id, severity, name,
                                                     expected, message))
        elif field_path == "font.name":
            issues.extend(_check_declared_font(model, rule_id, severity, name, expected, message))
        elif _is_paragraph_type_field(field_path):
            # P2-20/P2-21 修复：recipient/attachment/cc 及 salutation/introduction/transition/
            # meeting_date/numbered_body 等段落类型字段此前无处理分支（规则永不触发），
            # 新增按段落类型选段并检查对应字段
            issues.extend(_check_paragraph_type_field(*_args, em_base=em_base))
        elif field_path.startswith("page_number."):
            # P3-10 修复：page_number.* 检查规则（CHK-C023/024/029）此前无处理分支，
            # 从页脚段落中检查页码域字体/对齐/字号
            issues.extend(_check_page_number(model, rule_id, severity, name, field_path, expected, message))
        elif field_path.startswith("letterhead."):
            # v2.38.0：版头要素检查（CHK-C066 红色反线到正文标题的间距）
            issues.extend(_check_letterhead_field(model, rule_id, severity, name,
                                                  field_path, expected, message))
        elif field_path.startswith("ending."):
            # FIX-V153-02：ending.check 结语检查（CHK-N001/R001/RPT001/RP002/L002 等）
            issues.extend(_check_ending(model, rule_id, severity, name, expected, message))
        elif field_path.startswith("content."):
            # P2-22 修复：content.* 内容要素检查（CHK-N003 等 37 条规则此前无分发分支，
            # 全部"定义但从不执行"且每次 check 刷"未支持字段"告警）
            issues.extend(_check_content_field(model, rule_id, severity, name, field_path,
                                               expected, message,
                                               keywords=rule.get("keywords")))
        elif field_path.startswith("header."):
            # P2-23 修复：header.* 版头检查（CHK-CM002 令号、CHK-R003 主送机关）
            # 此前无分发分支，规则定义但从不执行
            issues.extend(_check_header_field(model, rule_id, severity, name, field_path,
                                              expected, message))
        elif field_path.startswith("table."):
            # V2.3：table.* 表格样式检查（表头字体/字号/加粗/对齐/底色、表体字体/字号、
            # 单元格边距）——此前 _common.yaml 的 table 配置块为死配置，无任何 CHK 规则
            issues.extend(_check_table_style(model, rule_id, severity, name, field_path,
                                             expected, message))
        elif field_path.startswith("structure."):
            # v2.19：structure.sections 章节骨架完整性（技术方案/实施方案/导则）
            issues.extend(_check_structure_field(model, rule_id, severity, name, field_path,
                                                 expected, message))
        elif field_path.startswith("caption."):
            # v2.19：caption.table / caption.figure 图表题注（编号体系/连续性/字号/对齐）
            issues.extend(_check_caption_field(model, rule_id, severity, name, field_path,
                                               expected, message))
        elif field_path.startswith("front_matter."):
            # v2.19：front_matter.* 封面/目录/修订记录/文档编号（长文档前置要素）
            # v2.20：optional=true 的要素按"存在才管"处理——多数方案类定稿无封面/目录，
            # 缺失不报；一旦文档采用了前置区（有目录或修订记录），仍按完整集要求。
            issues.extend(_check_front_matter_field(model, rule_id, severity, name, field_path,
                                                    expected, message,
                                                    optional=bool(rule.get("optional"))))
        elif field_path.startswith("language."):
            issues.append(_unexecutable_issue(
                rule_id, severity, name, field_path,
                "无法判定：语言规范需人工或 LLM 审校，本结果不构成国标合规认证"))
        else:
            # P1-6 修复：删除 generic else 中的硬编码索引逻辑（model.paragraphs[0]/[1]
            # 不一定是标题/正文，检查结果会指向错误段落），未识别的 field 直接 skip + warning
            logger.warning(f"check_document: 未支持的检查字段 '{field_path}'（rule {rule_id}）")
            issues.append(_unexecutable_issue(rule_id, severity, name, field_path))

    # Additional heuristic checks (not from YAML)
    # v2.20：启发式检查改为规则驱动——rules.heuristics 打开/关闭各项，
    # 检查器本身不含任何文种判断（公文基座全开，非公文基座按需关闭）。
    heur_cfg = rules.get("heuristics")
    issues.extend(i for i in _check_common_issues(model, heur_cfg) if i.rule_id not in disabled)

    # P1-10 修复：同 rule_id 去重/汇总——长文档逐段检查会产生海量同类 issue
    # （如 100 段正文 → 100+ 条 CHK-C004），折叠为前 N 条 + 汇总条目
    issues = _dedup_issues(issues, max_per_rule=3)

    logger.info(f"Check complete: {len(issues)} issues found")
    return issues


def _dedup_issues(issues: list[CheckIssue], max_per_rule: int = 3) -> list[CheckIssue]:
    """同 rule_id 的 issue 最多保留 max_per_rule 条，其余折叠为一条汇总条目。

    保持每个规则的 severity 不变（折叠汇总条目沿用首条 severity），
    避免 P0/P1 问题被淹没在海量重复报告中。
    """
    if len(issues) <= max_per_rule:
        return issues
    from collections import Counter
    totals = Counter(i.rule_id for i in issues)
    seen: dict[str, int] = {}
    result: list[CheckIssue] = []
    for i in issues:
        cnt = seen.get(i.rule_id, 0)
        if cnt < max_per_rule:
            seen[i.rule_id] = cnt + 1
            result.append(i)
    for rule_id, total in totals.items():
        reported = seen.get(rule_id, 0)
        if total > reported:
            first = next((i for i in issues if i.rule_id == rule_id), None)
            result.append(CheckIssue(
                rule_id=rule_id,
                check_type=first.check_type if first else "format",
                severity=first.severity if first else "P2",
                name=f"{first.name if first else rule_id}（汇总）",
                location="document",
                original_text=f"共 {total} 处",
                suggested_fix="",
                reason=f"同规则共 {total} 处违例，仅显示前 {reported} 处，其余已折叠",
            ))
    return result


def _unexecutable_issue(rule_id: str, severity: str, name: str, field_path: str,
                        detail: str = "") -> CheckIssue:
    """不可执行声明必须显式出现在结果里，不能静默形成“零问题”假象。"""
    return CheckIssue(
        rule_id=rule_id, check_type="unsupported", severity=severity,
        name=f"{name or field_path}（无法判定）", location=f"rule:{field_path}",
        original_text=field_path, suggested_fix="改用可执行字段或转人工/LLM 审校",
        reason=detail or f"无法判定：规则字段 {field_path!r} 没有可执行检查器；不构成国标合规认证",
    )


def _title_paragraphs(model: DocumentModel) -> list:
    titled = [p for p in model.paragraphs if p.role == "title" and p.text.strip()]
    if titled:
        return titled
    return [p for p in model.paragraphs
            if p.is_heading and p.heading_level == 0 and p.text.strip()]


def _check_title_declared(model, rule_id, severity, name, field_path,
                          expected, message) -> list[CheckIssue]:
    """标题 pattern/style/max_length 的实际检查；风格判断明确标为启发式。"""
    issues: list[CheckIssue] = []
    for para in _title_paragraphs(model):
        text = para.text.strip()
        failed = False
        suffix = ""
        if field_path == "title.max_length":
            try:
                failed = len(text) > int(expected)
            except (TypeError, ValueError):
                return [_unexecutable_issue(rule_id, severity, name, field_path,
                                            f"无法判定：max_length 期望值非法: {expected!r}")]
        elif field_path == "title.pattern":
            required = re.findall(r'["“]([^"”]+)["”]', str(expected))
            failed = any(token not in text for token in required)
        elif field_path == "title.style":
            if str(expected) == "event_statement":
                failed = bool(re.match(r"^关于.+的(?:通知|报告|请示|通报|意见|决定)$", text))
                suffix = "（启发式，仅识别事由+文种式标题，不作语义认证）"
            else:
                return [_unexecutable_issue(rule_id, severity, name, field_path)]
        if failed:
            issues.append(CheckIssue(
                rule_id=rule_id, check_type="content", severity=severity, name=name,
                location=f"paragraph:{para.index}", original_text=text[:100],
                suggested_fix=str(expected), reason=(message or "标题不符合声明规则") + suffix,
            ))
    return issues


def _check_salutation_declared(model, rule_id, severity, name,
                               expected, message) -> list[CheckIssue]:
    """函件称谓只能可靠检查“是否存在”；全称/简称规范化不作自动认证。"""
    recipients = [p for p in model.paragraphs
                  if p.role in ("recipient", "salutation") and p.text.strip()]
    if recipients:
        return []
    return [CheckIssue(
        rule_id=rule_id, check_type="content", severity=severity, name=name,
        location="文档开头", original_text="", suggested_fix=str(expected),
        reason=(message or "未检测到称谓") + "（启发式：仅检查称谓是否存在，全称/简称需人工复核）",
    )]


def _check_declared_font(model, rule_id, severity, name, expected, message) -> list[CheckIssue]:
    """font.name：检查标题承载文字的实际字体（座签规则使用）。"""
    for para in _title_paragraphs(model):
        for run in para.runs:
            if run.text.strip() and run.format.font_name != expected:
                return [CheckIssue(
                    rule_id=rule_id, check_type="format", severity=severity, name=name,
                    location=f"paragraph:{para.index}", original_text=run.format.font_name or "",
                    suggested_fix=str(expected), reason=message,
                )]
    return []


def _check_dynamic_title_size(model, rules, rule_id, severity, name, message) -> list[CheckIssue]:
    table = rules.get("font_size_table")
    if not isinstance(table, dict) or not table:
        return [_unexecutable_issue(rule_id, severity, name, "title.size",
                                    "无法判定：动态字号缺少 font_size_table")]
    sizes = {int(k): float(str(v).replace("pt", "")) for k, v in table.items()}
    issues = []
    for para in _title_paragraphs(model):
        expected_size = sizes.get(len("".join(para.text.split())), sizes[max(sizes)])
        for run in para.runs:
            if run.text.strip() and (run.format.font_size_pt is None
                                     or abs(run.format.font_size_pt - expected_size) > 0.5):
                issues.append(CheckIssue(
                    rule_id=rule_id, check_type="format", severity=severity, name=name,
                    location=f"paragraph:{para.index}",
                    original_text=str(run.format.font_size_pt), suggested_fix=f"{expected_size}pt",
                    reason=message,
                ))
                break
    return issues


# ---------------------------------------------------------------------------
#  Sub-checkers
# ---------------------------------------------------------------------------

def _get_nested(d: dict, path: str) -> Any:
    """Traverse a nested dict by dot-separated path."""
    parts = path.split(".")
    current = d
    for p in parts:
        if isinstance(current, dict):
            current = current.get(p)
        else:
            return None
    return current


def _check_title(model, rule_id, severity, name, field_path, expected, message) -> list[CheckIssue]:
    """Check document main title paragraph formatting (heading_level=0).

    P2-19 修复：仅检查 heading_level=0 的公文大标题，不再回退到 heading_level=1
    （一级标题与公文大标题格式要求不同，回退会导致误报）。
    """
    issues = []
    # Find main title: only heading_level=0（公文大标题）
    # v2.18：解析器已标出 role=='title' 时以角色为准（红头文件的机关标志/文号曾被
    # 误判为 heading_level=0），并排除版头/版记/落款等非标题角色
    _NON_TITLE_ROLES = {'letterhead', 'doc_number', 'attachment_title', 'attachment_label',
                        'signature', 'date', 'cc', 'notes'}
    _titled = [p for p in model.paragraphs if p.role == 'title']
    if _titled:
        headings = _titled
    else:
        headings = [p for p in model.paragraphs
                    if p.is_heading and p.heading_level == 0 and p.role not in _NON_TITLE_ROLES]
    if not headings:
        # Check if first non-empty paragraph could be the title
        non_empty = [p for p in model.paragraphs if p.text.strip()]
        if non_empty:
            issues.append(CheckIssue(
                rule_id=rule_id, check_type="format", severity=severity,
                name=name, location="paragraph:0",
                original_text=non_empty[0].text[:80],
                suggested_fix="使用标题样式或设置方正小标宋简体字体",
                reason="未检测到公文标题（方正小标宋简体/居中22pt），请检查标题格式",
            ))
        return issues

    title_para = headings[0]
    sub_field = field_path.split(".", 1)[1] if "." in field_path else ""

    if sub_field == "font":
        for run in title_para.runs:
            if run.format.font_name is None or run.format.font_name != expected:
                issues.append(CheckIssue(
                    rule_id=rule_id, check_type="format", severity=severity,
                    name=name, location=f"paragraph:{title_para.index}",
                    original_text=run.format.font_name or "", suggested_fix=str(expected),
                    reason=message,
                ))
                break
    elif sub_field == "size":
        for run in title_para.runs:
            if run.format.font_size_pt and abs(run.format.font_size_pt - float(str(expected).replace("pt", ""))) > 0.5:
                issues.append(CheckIssue(
                    rule_id=rule_id, check_type="format", severity=severity,
                    name=name, location=f"paragraph:{title_para.index}",
                    original_text=f"{run.format.font_size_pt}pt",
                    suggested_fix=str(expected),
                    reason=message,
                ))
                break
    elif sub_field == "align":
        actual = title_para.format.alignment
        if actual and actual != str(expected).lower():
            issues.append(CheckIssue(
                rule_id=rule_id, check_type="format", severity=severity,
                name=name, location=f"paragraph:{title_para.index}",
                original_text=actual, suggested_fix=str(expected),
                reason=message,
            ))

    return issues


_GONGWEN_NUM_RE = re.compile(
    r'^(?:[一二三四五六七八九十]+、|（[一二三四五六七八九十]+）|\d+[.](?!\d)|[（(]\d+[）)])')


def _drop_gongwen_numbered(headings: list) -> list:
    """技术文档编号体系下剔除公文式序号标题（一、/（一）/1./（1））。

    技术方案的层级是"第1章 → 1.1 → 1.1.1 → （一）→ 1）"，公文式序号在此属更低层级。
    解析器无法预知文种，仍按公文规则把它们标成一级/二级标题；检查器按 rules 里的
    heading_scheme 过滤掉，避免"字号与一级标题不符"的海量误报。
    """
    kept = []
    for p in headings:
        t = (p.text or "").strip()
        if t and _GONGWEN_NUM_RE.match(t):
            continue
        kept.append(p)
    return kept


def _parse_expected_values(expected, sub_field: str, em_base: float = EM_TO_PT) -> list[float]:
    """把 expected 解析为"允许值"列表（标量或列表均可）。

    v2.20：非公文类长文档在不同单位规范下常有多档并存（正文小四 12pt / 五号 10.5pt
    / 四号 14pt），规则用列表声明"允许集合"：命中任一即通过，另由一致性检查兜住"全文统一"。
    公文规则仍写标量，行为不变。
    """
    items = expected if isinstance(expected, (list, tuple)) else [expected]
    out: list[float] = []
    for it in items:
        if it is None:
            continue
        exp_str = str(it).strip()
        if not exp_str:
            continue
        try:
            if "em" in exp_str:
                _v = parse_indent(exp_str, em_base)
                if _v is not None:
                    out.append(_v)
            elif sub_field == "line_spacing" and (
                    "倍" in exp_str or "行" in exp_str
                    or "单倍" in exp_str or "最小值" in exp_str):
                _v = parse_line_spacing(exp_str)[0]
                if _v is not None:
                    out.append(_v)
            else:
                out.append(float(exp_str.replace("pt", "").strip()))
        except (ValueError, TypeError) as e:
            logger.warning(f"期望值解析失败（{sub_field}='{exp_str}'）: {e}")
    return out


def _fmt_expected(expected) -> str:
    """期望值的人类可读写法（列表 → "12pt 或 10.5pt"）。"""
    if isinstance(expected, (list, tuple)):
        return " 或 ".join(str(x) for x in expected)
    return str(expected)


def _match_any(actual: float, allowed: list[float], tol: float) -> bool:
    """actual 是否落在允许值集合内（任一命中）。"""
    return any(abs(actual - v) <= tol for v in allowed)


# 起领句式小标题：「（一）小标题。正文……」——句号前是标题，句号后是本段正文。
# 此类段落在样例里被识别为 heading（is_heading=True），但正文部分必须用正文字体，
# 检查标题字体/字号时不能把句号后的正文 run 也算进去，否则会误报 CHK-C010
# （实际是正确排版），并由 FIX 把整段刷成标题字体，反而破坏分段。
_LEADIN_HEAD_RE = re.compile(
    r'^\s*(?:（[一二三四五六七八九十]+）|[一二三四五六七八九十]+、|\d+[.、]|（\d+）)'
    r'[^。！？；]{1,30}。'
)


def _heading_runs(para) -> list:
    """取标题段中应参与标题字体/字号检查的 run。

    普通标题段：全部 run；起领句式小标题（"（一）xxx。正文…"）：只取句号之前的标题 run。
    """
    runs = [r for r in (para.runs or []) if r.text]
    if not runs:
        return runs
    m = _LEADIN_HEAD_RE.match((para.text or "").strip())
    if m is None:
        return runs
    head_len = m.end()
    picked, acc = [], 0
    for r in runs:
        if acc >= head_len:
            break
        picked.append(r)
        acc += len(r.text or "")
    return picked or runs


def _check_heading_level(model, rule_id, severity, name, field_path, expected, message, level: int,
                         heading_scheme: str = "gongwen", em_base: float = EM_TO_PT) -> list[CheckIssue]:
    """
    检查指定级别的标题段落格式。

    Args:
        level: 标题级别 (0=公文大标题, 1=一级标题, 2=二级标题, 3=三级标题)
        heading_scheme: 编号体系。"tech" 时公文式序号（一、/（一）/1./(1)）视为更低层级，
            不参与一级/二级标题的字号比对（技术方案里"一、"是章下的小节）。
    """
    issues = []
    _NON_TITLE_ROLES = {'letterhead', 'doc_number', 'attachment_title', 'attachment_label',
                        'signature', 'date', 'cc', 'notes'}
    if level == 0 and any(p.role == 'title' for p in model.paragraphs):
        headings = [p for p in model.paragraphs if p.role == 'title']
    else:
        headings = [p for p in model.paragraphs
                    if p.is_heading and p.heading_level == level and p.role not in _NON_TITLE_ROLES]
        if heading_scheme == "tech" and level >= 1:
            headings = _drop_gongwen_numbered(headings)

    if not headings:
        # 对于 level 0 的大标题，尝试回退到第一个非空段落
        if level == 0:
            non_empty = [p for p in model.paragraphs if p.text.strip()]
            if non_empty:
                issues.append(CheckIssue(
                    rule_id=rule_id, check_type="format", severity=severity,
                    name=name, location=f"paragraph:{non_empty[0].index}",
                    original_text=non_empty[0].text[:80],
                    suggested_fix="使用标题样式或设置标题字体",
                    reason=f"未检测到{level}级标题",
                ))
        return issues

    sub_field = field_path.split(".", 1)[1] if "." in field_path else ""

    _NUMERIC_FIELDS = {"size", "line_spacing", "first_line_indent"}
    allowed = (_parse_expected_values(expected, sub_field, em_base)
               if sub_field in _NUMERIC_FIELDS else [])
    _exp_list = expected if isinstance(expected, (list, tuple)) else [expected]
    fonts = [str(x) for x in _exp_list] if sub_field == "font" else []
    aligns = [str(x).lower() for x in _exp_list] if sub_field == "align" else []

    # 检查该级别的所有标题段落
    for title_para in headings:

        if sub_field == "font":
            for run in _heading_runs(title_para):
                if not _has_cjk(run.text):
                    continue
                if run.format.font_name is None or run.format.font_name not in fonts:
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{title_para.index}",
                        original_text=run.format.font_name or "", suggested_fix=_fmt_expected(expected),
                        reason=message,
                    ))
                    break
        elif sub_field == "size":
            for run in _heading_runs(title_para):
                if run.format.font_size_pt and allowed and not _match_any(run.format.font_size_pt, allowed, 0.5):
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{title_para.index}",
                        original_text=f"{run.format.font_size_pt}pt",
                        suggested_fix=_fmt_expected(expected),
                        reason=message,
                    ))
                    break
        elif sub_field == "align":
            actual = title_para.format.alignment
            if actual and actual not in aligns:
                issues.append(CheckIssue(
                    rule_id=rule_id, check_type="format", severity=severity,
                    name=name, location=f"paragraph:{title_para.index}",
                    original_text=actual, suggested_fix=_fmt_expected(expected),
                    reason=message,
                ))
        elif sub_field == "bold":
            for run in _heading_runs(title_para):
                if run.format.bold is not None and bool(run.format.bold) != bool(expected):
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{title_para.index}",
                        original_text=str(bool(run.format.bold)), suggested_fix=str(expected),
                        reason=message,
                    ))
                    break
        elif sub_field == "first_line_indent":
            if allowed:
                if title_para.format.first_line_indent_pt is None:
                    # 顶格（无缩进）也是问题——此前只在"有缩进但值不对"时才报，
                    # 导致"一、二、"一级标题完全无缩进时 CHK-C022 静默漏报
                    # （正文版 _check_body 早就有 None 分支，此处对齐）
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{title_para.index}",
                        original_text="无缩进",
                        suggested_fix=_fmt_expected(expected),
                        reason=f"{level}级标题首行缺少缩进（期望{_fmt_expected(expected)}）",
                    ))
                elif not _match_any(title_para.format.first_line_indent_pt, allowed, 4):
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{title_para.index}",
                        original_text=f"{title_para.format.first_line_indent_pt}pt",
                        suggested_fix=_fmt_expected(expected),
                        reason=message,
                    ))
        elif sub_field == "line_spacing":
            if title_para.format.line_spacing_pt and allowed:
                if not _match_any(title_para.format.line_spacing_pt, allowed, 1):
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{title_para.index}",
                        original_text=f"{title_para.format.line_spacing_pt}pt",
                        suggested_fix=_fmt_expected(expected),
                        reason=message,
                    ))

    return issues


# P2-17：CHK-C030 辅助——纯标点 run 判定（不含任何正文内容的 run）
# 用字符集判断替代正则，避免 r'...\[...]' 无效转义 SyntaxWarning，且匹配更可靠
_PUNCT_ONLY_CHARS = set('。！？：；，、.…!?:;,()（）""''《》〈〉【】[]')


def _is_punct_only(text: str) -> bool:
    """判断 run 是否只含标点/空白（用于整段加粗判定时忽略标点 run）。"""
    t = (text or "").strip()
    if not t:
        return True
    return all(ch in _PUNCT_ONLY_CHARS or ch.isspace() for ch in t)


def _count_sentence_end(text: str) -> int:
    """统计句末标点（。！？ 以及英文 . ! ?）的数量，用于判断单句/多句段落。"""
    if not text:
        return 0
    return sum(1 for ch in text if ch in '。！？.!?')


def _front_matter_end(model: DocumentModel, cache: dict | None = None) -> int:
    """"目录"所在段落索引；其之前的段落属封面/修订记录区，不参与正文格式检查。

    封面按规范用空行控制间距、编制单位居中，若被当成正文检查会稳定误报缩进与对齐。
    文档没有目录（多数公文）时返回 -1，行为与原先一致。

    v2.21：结果可缓存到本次检查的 cache（正文类规则有 5 条，每次都重扫全文档）。
    """
    if cache is not None and "fm_end" in cache:
        return cache["fm_end"]
    result = -1
    for p in model.paragraphs:
        t = (p.text or "").strip()
        if t and (t in ("目录", "目 录", "目　录") or t.startswith("目录")) and p.index >= 3:
            result = p.index
            break
    if cache is not None:
        cache["fm_end"] = result
    return result


_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
# 套了 Word 标题样式（Heading N / 标题 N）的段落一律不按正文检查
# （v2.20：长文档表格行/小标题常带 Heading 7/8 等样式，此前被当正文误报字体字号）
_STYLE_HEADING_RE = re.compile(r"^(?:Heading|标题)\s*[1-9]", re.I)


def _has_cjk(text: str) -> bool:
    """run 是否含中文字符。

    v2.20：中文字体检查只看含中文的 run——数字/英文/代号用 Times New Roman 属常规排法，
    不能算"字体不统一"（长文档里 991 处误报的主因）。
    """
    return bool(_CJK_RE.search(text or ""))


def _is_subheading_like(para, body_size_pt: float | None) -> bool:
    """段落是否像"小标题"（无编号、短、无句末标点、加粗或字号大于正文）。

    长文档里大量"项目名称 / 服务内容 / 建设方式"这类小标题未套标题样式，
    按正文检查会稳定误报字体/字号；识别出来后不纳入正文格式检查。
    """
    text = (para.text or "").strip()
    if not text or len(text) > 30:
        return False
    if any(ch in text for ch in "。！？；"):
        return False
    runs = [r for r in para.runs if r.text.strip()]
    if not runs:
        return False
    bold = any(bool(r.format.bold) for r in runs)
    size = next((r.format.font_size_pt for r in runs if r.format.font_size_pt), None)
    bigger = bool(size and body_size_pt and size >= body_size_pt + 1.0)
    return bold or bigger


def _check_body(model, rule_id, severity, name, field_path, expected, message,
                em_base: float = EM_TO_PT, skip_subheadings: bool = False,
                cache: dict | None = None) -> list[CheckIssue]:
    """Check body paragraph formatting (excluding signature/date/annotation/recipient)."""
    issues = []
    # 顶格左对齐的段落（主送机关/称呼段、署名、日期、AI 声明批注）不属于正文，
    # 不应套用正文的缩进/对齐/字体检查
    # V2.3 修复：附件说明（attachment）有自己的格式规范（CHK-C027 左空二字），
    # 不属于正文——若纳入正文行距检查，会报出 FIX-C015（target=body，仅 role=='body'）
    # 修不到的问题，形成"检查报错但优化不动"的不一致。
    # v2.18：正文检查只针对 role=='body'（或未标角色）的段落。红头文件的发文机关标志 /
    # 发文字号 / 版记 / 附件页标识与附件标题等新角色不属于正文，不再被套用正文缩进与字体检查。
    fm_end = _front_matter_end(model, cache)
    # v2.21：正文段列表与"小标题"判定结果在同一次检查内复用 —— 正文类规则有 5 条
    # （字体/字号/行距/缩进/对齐），每条都重扫 1 万段、重跑 3.5 万次小标题判定。
    _key = ("body_paras", id(model), skip_subheadings, em_base)
    cached = None if cache is None else cache.get(_key)
    if cached is not None:
        body_paras = cached
    else:
        body_paras = [p for p in model.paragraphs
                      if not p.is_heading and p.text.strip()
                      and (p.role is None or p.role == 'body')
                      and (fm_end < 0 or p.index > fm_end)
                      and not _STYLE_HEADING_RE.match((p.style_name or "").strip())
                      and not _CAPTION_RE.match((p.text or "").strip())]
        if skip_subheadings:
            # 长文档：未套标题样式的小标题（短句、无句末标点、加粗或大字号）不按正文检查
            body_paras = [p for p in body_paras if not _is_subheading_like(p, em_base)]
        if cache is not None:
            cache[_key] = body_paras
    if not body_paras:
        return issues

    sub_field = field_path.split(".", 1)[1] if "." in field_path else ""

    # Only attempt numeric conversion for fields that expect numeric values.
    # Font fields pass a string like "仿宋_GB2312" which would crash float().
    _NUMERIC_FIELDS = {"size", "line_spacing", "first_line_indent"}
    allowed = (_parse_expected_values(expected, sub_field, em_base)
               if sub_field in _NUMERIC_FIELDS else [])
    _exp_list = expected if isinstance(expected, (list, tuple)) else [expected]
    fonts = [str(x) for x in _exp_list] if sub_field == "font" else []
    aligns = [str(x).lower() for x in _exp_list] if sub_field == "align" else []

    for para in body_paras:  # Check ALL body paragraphs
        if sub_field == "font":
            for run in para.runs:
                if not _has_cjk(run.text):
                    continue
                if run.format.font_name is None or run.format.font_name not in fonts:
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{para.index}",
                        original_text=run.format.font_name or "", suggested_fix=_fmt_expected(expected),
                        reason=message,
                    ))
                    break
        elif sub_field == "size":
            for run in para.runs:
                if run.format.font_size_pt and allowed and not _match_any(run.format.font_size_pt, allowed, 0.5):
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{para.index}",
                        original_text=f"{run.format.font_size_pt}pt",
                        suggested_fix=_fmt_expected(expected),
                        reason=message,
                    ))
                    break
        elif sub_field == "line_spacing":
            if para.format.line_spacing_pt and allowed:
                if not _match_any(para.format.line_spacing_pt, allowed, 1):
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{para.index}",
                        original_text=f"{para.format.line_spacing_pt}pt",
                        suggested_fix=_fmt_expected(expected),
                        reason=message,
                    ))
        elif sub_field == "first_line_indent":
            if allowed:
                if para.format.first_line_indent_pt is None:
                    # 未检测到首行缩进 — 视为格式缺失
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{para.index}",
                        original_text="无缩进",
                        suggested_fix=_fmt_expected(expected),
                        reason=f"正文首行缺少缩进（期望{_fmt_expected(expected)}）",
                    ))
                elif not _match_any(para.format.first_line_indent_pt, allowed, 4):
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{para.index}",
                        original_text=f"{para.format.first_line_indent_pt}pt",
                        suggested_fix=_fmt_expected(expected),
                        reason=message,
                    ))
        elif sub_field == "align":
            actual = para.format.alignment
            if actual and actual not in aligns:
                issues.append(CheckIssue(
                    rule_id=rule_id, check_type="format", severity=severity,
                    name=name, location=f"paragraph:{para.index}",
                    original_text=actual, suggested_fix=_fmt_expected(expected),
                    reason=message,
                ))
        elif sub_field == "bold_range":
            # 检查正文段落是否整段加粗（通常只有首句/点题词应加粗）
            if para.runs and para.text.strip():
                # P2-17 修复：忽略纯标点 run（句号/逗号等不含正文的 run），
                # 避免"首句加粗含句号"时标点 run 加粗触发整段加粗误报
                _CONTENT_RUNS = [r for r in para.runs
                                 if r.text.strip() and not _is_punct_only(r.text)]
                if not _CONTENT_RUNS:
                    continue
                all_bold = all(r.format.bold for r in _CONTENT_RUNS)
                if all_bold:
                    # B-09（方案三）：排除不应加粗的段落类型（称呼/导语/过渡/署名/会议日期等），
                    # 避免这些段落被误标为 body 后报告"整段加粗"问题造成噪音
                    from engine.core.document.modifier import should_bold_first_sentence
                    if not should_bold_first_sentence(para.text, para.role):
                        continue
                    # P2-17 修复：单句段落（仅 1 个句末标点）的首句加粗=整段加粗，
                    # 属于合理排版（首句即整段），不报；多句段落整段加粗才报
                    if _count_sentence_end(para.text) <= 1:
                        continue
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="content", severity=severity,
                        name=name, location=f"paragraph:{para.index}",
                        original_text=para.text[:60],
                        suggested_fix="仅首句/点题词加粗",
                        reason=message or "整段加粗不符合公文规范，通常仅首句或点题词需要加粗",
                    ))

    return issues


def _parse_cm(value) -> float | None:
    """把 '2.3cm' / '23mm' / 2.3 统一解析为厘米数值，无法解析返回 None。"""
    try:
        s = str(value).strip().lower()
        if s.endswith("cm"):
            return float(s[:-2])
        if s.endswith("mm"):
            return float(s[:-2]) / 10
        if s.endswith("pt"):
            return float(s[:-2]) * 2.54 / 72
        return float(s)
    except (ValueError, TypeError, AttributeError):
        return None


def _check_page_setup(model, rule_id, severity, name, field_path, expected, message) -> list[CheckIssue]:
    """Check page setup values."""
    issues = []
    sub_field = field_path.split(".", 1)[1] if "." in field_path else ""
    ps = model.page_setup

    field_map = {
        "margins.top": ("margin_top_mm", expected),
        "margins.bottom": ("margin_bottom_mm", expected),
        "margins.left": ("margin_left_mm", expected),
        "margins.right": ("margin_right_mm", expected),
        "paper_width_mm": ("paper_width_mm", expected),
        "paper_height_mm": ("paper_height_mm", expected),
    }

    if sub_field in field_map:
        attr_name, exp = field_map[sub_field]
        actual = getattr(ps, attr_name, None)
        if actual is not None and exp is not None:
            # 解析期望值为mm
            exp_str = str(exp).strip()
            try:
                if "cm" in exp_str:
                    exp_mm = float(exp_str.replace("cm", "").strip()) * 10
                elif "mm" in exp_str:
                    exp_mm = float(exp_str.replace("mm", "").strip())
                else:
                    exp_mm = float(exp_str)
            except (ValueError, TypeError):
                exp_mm = None
            if exp_mm is not None and abs(actual - exp_mm) > 2:
                issues.append(CheckIssue(
                    rule_id=rule_id, check_type="format", severity=severity,
                    name=name, location="page_setup",
                    original_text=f"{actual}mm", suggested_fix=str(expected),
                    reason=message,
                ))
    elif sub_field == "paper_size":
        wanted = str(expected).strip().upper()
        dimensions = {"A4": (210.0, 297.0)}
        if wanted not in dimensions:
            return [_unexecutable_issue(rule_id, severity, name, field_path,
                                        f"无法判定：未知纸张规格 {expected!r}")]
        width, height = dimensions[wanted]
        actual = (ps.paper_width_mm, ps.paper_height_mm)
        if actual[0] is not None and actual[1] is not None and (
                abs(actual[0] - width) > 2 or abs(actual[1] - height) > 2):
            issues.append(CheckIssue(
                rule_id=rule_id, check_type="format", severity=severity,
                name=name, location="page_setup",
                original_text=f"{actual[0]}mm × {actual[1]}mm", suggested_fix=wanted,
                reason=message,
            ))
    elif sub_field in ("header_distance", "footer_distance"):
        # v2.36.1：页眉/页脚距页边界检查（CHK-C064/C065）。此前 models 有字段但解析器不填、
        # 检查器无分支，单位规范里的 header_distance/footer_distance 实际处于无人校验状态。
        attr_name = "header_distance_cm" if sub_field == "header_distance" else "footer_distance_cm"
        actual = getattr(ps, attr_name, None)
        exp_cm = _parse_cm(expected)
        if actual is not None and exp_cm is not None and abs(actual - exp_cm) > 0.1:
            issues.append(CheckIssue(
                rule_id=rule_id, check_type="format", severity=severity,
                name=name, location="page_setup",
                original_text=f"{actual}cm", suggested_fix=str(expected),
                reason=message,
            ))

    return issues


def _check_signature_area(model, rule_id, severity, name, field_path, expected, message, rules) -> list[CheckIssue]:
    """Check signature/date area formatting.

    仅检查落款/日期段落（默认取最后 2 个非空段落）：
    - signature.* 字段只检查署名段（角色 signature，通常是倒数第 2 段）
    - date.* 字段只检查日期段（角色 date，通常是最后 1 段）
    避免把署名/日期规则同时套在两个段落上造成误报。
    """
    issues = []
    paras = [p for p in model.paragraphs if not p.is_heading and p.text.strip()
             and p.role not in ('annotation', 'notes')]
    if not paras:
        return issues

    sub_field = field_path.split(".", 1)[1] if "." in field_path else ""
    is_date = field_path.startswith("date.")

    # 按角色取签名段/日期段。仅当文档确实存在落款/日期时才检查，
    # 避免把无落款的正文末段误判为签名/日期造成误报（位置回退不再使用）。
    if is_date:
        target = [p for p in paras if p.role == 'date']
    else:
        target = [p for p in paras if p.role == 'signature']
    if not target:
        if sub_field == "signer":
            return [CheckIssue(
                rule_id=rule_id, check_type="content", severity=severity, name=name,
                location="落款区", original_text="", suggested_fix=str(expected),
                reason=((message or "未检测到签署信息")
                        + "（启发式：仅检查签署段是否存在，签署人职权需人工复核）"),
            )]
        return issues

    for para in target:
        if sub_field == "align":
            if para.format.alignment and para.format.alignment != str(expected).lower():
                issues.append(CheckIssue(
                    rule_id=rule_id, check_type="format", severity=severity,
                    name=name, location=f"paragraph:{para.index}",
                    original_text=para.format.alignment, suggested_fix=str(expected),
                    reason=message,
                ))
        elif sub_field == "font":
            for run in para.runs:
                if run.text.strip() and run.format.font_name != expected:
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{para.index}",
                        original_text=run.format.font_name or "", suggested_fix=str(expected),
                        reason=message,
                    ))
                    break
        elif sub_field == "size":
            allowed = _parse_expected_values(expected, "size")
            for run in para.runs:
                if run.text.strip() and run.format.font_size_pt is not None and allowed \
                        and not _match_any(run.format.font_size_pt, allowed, 0.5):
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{para.index}",
                        original_text=f"{run.format.font_size_pt}pt", suggested_fix=str(expected),
                        reason=message,
                    ))
                    break
        elif sub_field == "right_indent":
            # v2.36.3：右空字数校验——成文日期右空四字/署名右空二字（GB/T 9704 §7.3.5）。
            # 这是「落款对齐是否标准」的核心可验证项：居中(无右缩进)或右缩进字数不符都判错。
            from engine.utils.parse import em_base_pt
            try:
                expect_chars = float(str(expected).replace("em", "").strip())
            except (ValueError, TypeError):
                expect_chars = 0.0
            for para in target:
                ri = para.format.right_indent_pt
                em = em_base_pt(rules) or 16.0
                # 容差 ±0.6 字（不同字体宽度微差）
                if ri is None or abs(ri - expect_chars * em) > 0.6 * em:
                    actual = "无右缩进(居中/左对齐)" if not ri else f"右空{ri / em:.1f}字"
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{para.index}",
                        original_text=actual, suggested_fix=f"右空{expect_chars:.0f}字",
                        reason=message,
                    ))

    return issues


# P2-20/P2-21: 段落类型字段前缀（此前无检查分支，规则永不触发）
_PARAGRAPH_TYPE_FIELDS = (
    "recipient.", "attachment.", "cc.", "notes.",  # v2.36.2：notes（附注/联系人段）
    "salutation.", "introduction.", "transition.",
    "meeting_date.", "numbered_body.",
)


def _is_paragraph_type_field(field_path: str) -> bool:
    """判断 field_path 是否为段落类型字段（P2-20/P2-21）。"""
    return any(field_path.startswith(p) for p in _PARAGRAPH_TYPE_FIELDS)


def _check_paragraph_type_field(
        model, rule_id, severity, name, field_path, expected, message,
        em_base: float = EM_TO_PT) -> list[CheckIssue]:
    """按段落类型选中段落并检查格式字段（P2-20/P2-21）。

    - recipient/attachment/cc：按 role 匹配
    - salutation/introduction/transition/meeting_date/numbered_body：按 detect_paragraph_type 匹配
    支持子字段：align / font / size / bold / first_line_indent。
    """
    from engine.core.document.modifier import detect_paragraph_type
    issues = []
    target = field_path.split(".", 1)[0]
    sub_field = field_path.split(".", 1)[1] if "." in field_path else ""

    if target in ("recipient", "attachment", "cc", "attachment_label", "attachment_title"):
        paras = [p for p in model.paragraphs if p.role == target]
    elif target == "notes":
        # v2.36.2：附注位置由草稿决定——仅成文日期之后（落款区）的联系人段要求居中；
        # 正文尾部的联系人段按正文格式，不纳入本检查
        date_idx = next((i for i, p in enumerate(model.paragraphs)
                         if getattr(p, 'role', None) == 'date'), None)
        paras = [p for p in model.paragraphs
                 if p.role == 'notes' and date_idx is not None and p.index > date_idx]
    else:
        paras = [p for p in model.paragraphs
                 if detect_paragraph_type(p.text, p.role) == target]
    if not paras:
        return issues

    expected_val: float | None = None
    if expected and sub_field in ("size", "first_line_indent"):
        try:
            exp_str = str(expected).strip()
            if "em" in exp_str:
                expected_val = parse_indent(exp_str, em_base)
            else:
                expected_val = float(exp_str.replace("pt", "").strip())
        except (ValueError, TypeError) as e:
            logger.warning(f"期望值解析失败: {e}")

    for para in paras:
        if sub_field == "align":
            actual = para.format.alignment
            if actual and actual != str(expected).lower():
                issues.append(CheckIssue(
                    rule_id=rule_id, check_type="format", severity=severity,
                    name=name, location=f"paragraph:{para.index}",
                    original_text=actual, suggested_fix=str(expected),
                    reason=message,
                ))
        elif sub_field == "font":
            for run in para.runs:
                # 空白 run（版记"印发机关⇥印发日期"之间的制表符等）不承载字体，
                # 此前被判 font_name is None → 工具自己注入的版记过不了自己的 C028
                if not (run.text or "").strip():
                    continue
                if run.format.font_name is None or run.format.font_name != expected:
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{para.index}",
                        original_text=run.format.font_name or "", suggested_fix=str(expected),
                        reason=message,
                    ))
                    break
        elif sub_field == "size":
            for run in para.runs:
                if run.format.font_size_pt and expected_val and abs(run.format.font_size_pt - expected_val) > 0.5:
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{para.index}",
                        original_text=f"{run.format.font_size_pt}pt", suggested_fix=str(expected),
                        reason=message,
                    ))
                    break
        elif sub_field == "bold":
            # 编号正文（一是/二是…）：仅要求首句（首 run）加粗，其余正文不应加粗。
            # 其余段落类型：按首 run 判断即可（段落级加粗风格由 bold_range 规则另行检查）。
            _runs_to_check = para.runs[:1] if target == 'numbered_body' else para.runs[:1]
            for run in _runs_to_check:
                if run.format.bold is not None and bool(run.format.bold) != bool(expected):
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{para.index}",
                        original_text=str(bool(run.format.bold)), suggested_fix=str(expected),
                        reason=message,
                    ))
                    break
        elif sub_field == "first_line_indent":
            if expected_val is not None:
                # v2.36.2：附件说明续行（"2.xxx"编号行）按悬挂对齐——左缩进 = 期望缩进
                # + "附件："宽度（3em），首行无缩进；此排法同样合规，不按首行缩进判错
                if (target == "attachment"
                        and re.match(r'^\d+[.、]', (para.text or '').strip())
                        and para.format.left_indent_pt is not None
                        and abs(para.format.left_indent_pt - (expected_val + 3 * em_base)) <= 4
                        and (para.format.first_line_indent_pt or 0) == 0):
                    continue
                if para.format.first_line_indent_pt is None:
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{para.index}",
                        original_text="无缩进", suggested_fix=str(expected),
                        reason=f"{target}段首行缺少缩进（期望{expected}）",
                    ))
                elif abs(para.format.first_line_indent_pt - expected_val) > 4:
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"paragraph:{para.index}",
                        original_text=f"{para.format.first_line_indent_pt}pt", suggested_fix=str(expected),
                        reason=message,
                    ))

    return issues


# FIX-V153-02：各文种规范结语词映射（ending.check 检查用）
_ENDING_KEYWORDS = {
    "notice":  ["特此通知"],
    "request": ["妥否，请批示", "以上请示，请予批复", "请批示", "请批复"],
    "report":  ["特此报告"],
    "reply":   ["此复", "特此批复"],
    "letter":  ["特此函复", "请予函复", "专此函达", "特此函达",
                # v2.36.1：补函（去函/督办函）规范结语——SKILL.md 惯用语库收录但词表漏收，
                # "特此函告，请遵照执行"此前误报 P1（用户实测）
                "特此函告", "此函", "盼复", "为盼", "此复"],
    "bill": ["请予审议", "提请审议"],
}

# FIX-V153-02：各文种结语检查的尾段数（不同文种布局不同——
# 通知/报告常带落款+日期取 5 段；批复/函较短收窄范围避免误判）
_ENDING_TAIL_SIZE = {
    "notice":  5,
    "request": 5,
    "report":  5,
    "reply":   3,
    "letter":  3,
}


def _infer_doc_type_from_rule(rule_id: str) -> str | None:
    """从规则ID前缀推断文种。CHK-N001→notice, CHK-R001→request 等。

    FIX-V153-02：前缀按长度降序匹配——CHK-R 是 CHK-RPT/CHK-RP 的前缀，
    必须先匹配更长前缀（report/reply），否则会被 CHK-R 误判为 request。
    """
    prefix_map = {
        "CHK-RPT": "report",    # 报告（先匹配，避免被 CHK-R 捕获）
        "CHK-RP":  "reply",     # 批复（先匹配，避免被 CHK-R 捕获）
        "CHK-BL":  "bill",      # 议案的结语须按本类词表核对
        "CHK-N":   "notice",    # 通知
        "CHK-R":   "request",   # 请示
        "CHK-L":   "letter",    # 函
    }
    for prefix, dtype in prefix_map.items():
        if rule_id.startswith(prefix):
            return dtype
    return None


def _check_ending(model, rule_id: str, severity: str, name: str,
                  expected: str, message: str) -> list[CheckIssue]:
    """FIX-V153-02：检查文档是否包含对应文种的规范结语。

    策略：取文档末尾若干正文段落（排除落款/日期/批注段），检查是否包含文种对应的结语关键词。
    - 尾段数按文种配置（不同文种布局不同，如通知/报告常带落款+日期，函/批复较短）
    - 排除 role 为 signature/date/annotation 的段落，避免落款占用检查名额、结语被挤出
    - 部分字段可为空（original_text 无法截取时留空，location 简单标注）
    """
    issues = []
    try:
        body_paras = []
        for p in model.paragraphs:
            text = getattr(p, 'text', '') or ''
            text = text.strip()
            role = getattr(p, 'role', '') or ''
            # 排除标题、落款（signature/date）、批注（annotation）、版头/附件相关段——
            # v2.36.1：附件页标题/表格此前混入尾段窗口，把"特此函告"挤出窗口造成误报
            # （用户实测：督办函带附件时"结束语检查"误报 P1）。
            # P2-22 修复：模型属性是 is_heading 而非 is_title，标题段不应纳入结语统计
            if text and not getattr(p, 'is_heading', False) and role not in (
                    'signature', 'date', 'annotation', 'letterhead', 'doc_number',
                    'attachment', 'attachment_label', 'attachment_title', 'notes',
                    'speaker_info', 'speech_date'):
                body_paras.append(text)

        if not body_paras:
            return issues

        # P3-D 修复：doc_type 可能为 None（无法推断文种），归一为 "" 使 dict.get 走默认值
        doc_type = _infer_doc_type_from_rule(rule_id) or ""
        # 按文种配置尾段数（默认 5；批复/函较短，收窄范围避免误判）
        tail_size = _ENDING_TAIL_SIZE.get(doc_type, 5)
        tail_texts = body_paras[-tail_size:]
        tail_joined = ''.join(tail_texts)

        keywords = _ENDING_KEYWORDS.get(doc_type, None)

        # 无法推断文种时，使用全量关键词做宽松匹配（宁可多报不漏报）
        if keywords is None:
            keywords = [kw for kws in _ENDING_KEYWORDS.values() for kw in kws]

        found = any(kw in tail_joined for kw in keywords)
        if not found:
            issues.append(CheckIssue(
                rule_id=rule_id,
                check_type="format",
                severity=severity,
                name=name,
                location="文档末尾",
                # 部分字段可为空：tail 无内容时 original_text 留空
                original_text=tail_joined[-60:] if tail_joined else "",
                suggested_fix=expected,
                reason=message or f"文档缺少规范结语（期望: {expected}）",
            ))
    except Exception as e:
        logger.warning(f"_check_ending 检查失败: {e}")

    return issues


# P2-22：content.* 内容要素检查——字段名 → 要素关键词组（宽松匹配，高召回低误报）
_CONTENT_FIELD_KEYWORDS = {
    "notice_items":     ["时间", "地点", "要求", "请", "须", "要", "参加", "召开", "举办",
                         "组织", "开展", "落实", "遵守", "上报", "报送", "日期", "人员", "对象"],
    "scope":            ["范围", "适用于", "各", "单位", "部门", "地区", "辖区"],
    "effective_date":   ["自", "起施行", "施行", "生效", "即日", "之日起", "起执行"],
    "validity":         ["有效", "期限", "至", "自", "起"],
    "meeting_elements": ["会议", "时间", "地点", "参加", "人员", "议题", "议程"],
    "meeting_info":     ["会议", "时间", "地点", "参加", "纪要", "议题"],
    "reason":           ["因", "由于", "为了", "鉴于", "依据", "根据"],
    "basis":            ["依据", "根据", "按照", "遵照"],
    "purpose":          ["为了", "为", "目的", "促进", "推动"],
    "measures":         ["措施", "办法", "方案", "要求", "应当", "应", "须"],
    "proposer":         ["提出", "建议", "提议", "呈报", "申报"],
    "facts":            ["事实", "情况", "经查", "查明", "核实"],
    "items":            ["事项", "内容", "如下", "包括", "如下"],
    "legal_basis":      ["依据", "根据", "依照", "按照", "法规", "条例"],
    "decision_items":   ["决定", "如下", "事项", "内容"],
    "decisions":        ["议定", "会议明确", "会议要求", "决定", "责任人", "完成时限"],
    "clauses":          ["条", "款", "项", "规定", "如下"],
    "structure":        ["结构", "如下", "部分", "章节"],
    "data":             ["数据", "统计", "指标", "数字", "情况"],
    "suggestions":      ["建议", "意见", "应", "应当", "建议如下"],
    "report_items":     ["情况", "报告", "如下", "内容"],
    "reply_to":         ["关于", "收悉", "来函", "贵", "你"],
    "attitude":         ["同意", "不同意", "原则同意", "批准"],
    "resolution_items": ["决定", "如下", "事项"],
    "procedure":        ["程序", "步骤", "按照", "流程"],
    "background":       ["背景", "概述", "现状", "问题"],
    "alternatives":     ["方案", "备选", "比较", "选项"],
    "implementation_plan": ["实施", "计划", "进度", "安排", "时间表"],
    "objectives":       ["目标", "目的", "要求"],
    "timeline":         ["时间", "阶段", "进度", "月", "年", "日"],
    "responsibilities": ["责任", "负责", "分工", "单位"],
    "lead":             ["导语", "开头", "首先"],
    "source":           ["来源", "据", "报道"],
    "report_section":   ["部分", "章节", "如下"],
    # v2.19：实施方案/技术方案的附件与进度要素
    "attachment_table": ["附件", "进度", "分工", "计划表", "时刻表", "时间表"],
    "references":       ["引用文件", "规范性引用", "参考文件", "标准", "依据文件"],
    "security":         ["安全", "等保", "等级保护", "密码", "加密", "防护", "备份"],
    "budget":           ["投资", "估算", "预算", "造价", "万元", "费用", "资金"],
}

_MULTI_REQUEST_RE = re.compile(
    r"^(?:[一二三四五六七八九十]+、|（[一二三四五六七八九十]+）|\d+[.、])"
    r"\s*(?:申请|请示|请求|恳请|拟请)"
)


def _check_content_field(model, rule_id: str, severity: str, name: str,
                         field_path: str, expected: str, message: str,
                         keywords=None) -> list[CheckIssue]:
    """P2-22 修复：content.* 内容要素检查（此前所有该前缀规则被跳过并告警）。

    策略：按字段名尾部映射要素关键词组，检查正文（body 段落）是否包含任一组关键词。
    - 宽松匹配：命中任一关键词即通过（避免误报）
    - 无法映射的字段名保持跳过（返回空列表，不产生告警噪音）
    - v2.20：规则可用 `keywords:` 自带要素词表（文种差异写在规则里，检查器不含文种判断）
    """
    issues = []
    field_name = field_path.split(".", 1)[1] if "." in field_path else ""
    if field_name == "single_topic":
        # 不能用“一/单一/专项”任一命中即通过：几乎每篇请示都含“一”。
        # 仅在出现两个以上显式编号且带请示动词的独立事项时提示，其余情况无法机械判定。
        requests = [p for p in model.paragraphs
                    if _MULTI_REQUEST_RE.match((p.text or "").strip())]
        if len(requests) >= 2:
            return [CheckIssue(
                rule_id=rule_id, check_type="content", severity=severity, name=name,
                location=f"paragraph:{requests[1].index}",
                original_text="；".join(p.text.strip()[:40] for p in requests[:3]),
                suggested_fix=str(expected),
                reason=(message or "疑似一文多事") + "（启发式：命中多个显式编号请示事项，请人工复核）",
            )]
        return issues
    keywords = keywords or _CONTENT_FIELD_KEYWORDS.get(field_name)
    if not keywords:
        return [_unexecutable_issue(rule_id, severity, name, field_path)]

    try:
        # 收集正文文本（排除标题/落款/日期/批注/称呼段）
        body_texts = []
        for p in model.paragraphs:
            text = (getattr(p, 'text', '') or '').strip()
            role = getattr(p, 'role', '') or ''
            # P2-22 修复：模型属性是 is_heading 而非 is_title——原 is_title 永远为
            # False，导致标题段被误纳入正文统计（标题中的"召开/组织"等词会使
            # 空壳通知误判为"有要素"而漏报 CHK-N003）
            if text and not getattr(p, 'is_heading', False) and role not in (
                    'title', 'letterhead', 'letterhead_border', 'doc_number',
                    'signature', 'date', 'annotation', 'recipient', 'salutation',
                    'speaker_info', 'speech_date', 'attachment_label', 'attachment_title'):
                body_texts.append(text)
        joined = ''.join(body_texts)
        if not joined:
            return issues

        found = any(kw in joined for kw in keywords)
        if not found:
            issues.append(CheckIssue(
                rule_id=rule_id,
                check_type="content",
                severity=severity,
                name=name,
                location="正文",
                original_text=joined[-80:] if joined else "",
                suggested_fix=expected,
                reason="启发式：" + (message or f"文档正文缺少相关要素（期望: {expected}）"),
            ))
    except Exception as e:
        logger.warning(f"_check_content_field 检查失败: {e}")

    return issues


# ---------------------------------------------------------------------------
#  v2.19：技术文档（技术方案/实施方案/导则）结构类检查
# ---------------------------------------------------------------------------

# 题注：图1 / 图 1-1 / 表1-1（章节式）或 表1（全文顺序式）
_CAPTION_RE = re.compile(r"^\s*(图|表)\s*(\d+(?:\s*[-－.．]\s*\d+)?)")
# 文档编号：<代号>-<类型>-<序号> 形式，如 PRJ-DOC-001 / DEMO-ITS-S-001 / GW-2026-001
# 段内允许数字（2026 这类年份段很常见），但必须以字母开头，避免把纯数字串误判为编号。
_DOC_NO_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z][A-Z0-9]{1,9}(?:-[A-Z0-9]{1,9}){1,4}-\d{2,4}(?!\d)")


def _split_expected_list(expected) -> list[str]:
    """把规则里的期望值统一成字符串列表（支持 list / "A|B|C" / "A、B、C"）。"""
    if isinstance(expected, (list, tuple)):
        items = [str(x) for x in expected]
    else:
        raw = str(expected or "")
        items = [x for x in re.split(r"[|｜;；、,，\n]+", raw)]
    return [i.strip() for i in items if i.strip()]


def _heading_texts(model: DocumentModel) -> list[str]:
    """候选标题文本（标题段 + 形似标题的短行），用于章节完整性比对。"""
    out = []
    for p in model.paragraphs:
        t = (p.text or "").strip()
        if not t:
            continue
        looks_like_heading = bool(re.match(
            r"^(第[一二三四五六七八九十百]+[章节篇部分]|附录[A-Z]|"
            r"\d+(?:\.\d+){0,4}[\s、．.]|[一二三四五六七八九十]+[、.]|（[一二三四五六七八九十]+）)",
            t)) and len(t) <= 60
        if getattr(p, "is_heading", False) or looks_like_heading:
            out.append(t)
    return out


def _check_structure_field(model: DocumentModel, rule_id: str, severity: str, name: str,
                           field_path: str, expected, message: str) -> list[CheckIssue]:
    """章节骨架完整性检查（structure.sections）。

    规则 expected 写必需章节名列表（可含"第X章"编号前缀）；文档标题中任一标题
    包含该章节名即视为具备。缺失章节合并为一条问题，便于一次性补齐骨架。
    """
    required = _split_expected_list(expected)
    if not required:
        return []
    heads = _heading_texts(model)
    if not heads:
        return []
    joined = "\n".join(heads)
    missing = []
    for req in required:
        # 去掉编号前缀后按名称比对（"1 项目概述" / "第一章 概述" 均可命中"概述"）
        core = re.sub(r"^(第[一二三四五六七八九十百]+[章节篇]|\d+(?:\.\d+)*[、.．]?)\s*", "", req).strip()
        # v2.19：单个条目内可用 "|" 给同义写法（如"实施内容|实施范围"），命中任一即算具备
        alts = [a.strip() for a in re.split(r"[|｜]", req) if a.strip()]
        keys = [k for k in (req, core, *alts) if k]
        if not any(k in joined for k in keys):
            missing.append(req)
    if missing:
        return [CheckIssue(
            rule_id=rule_id, check_type="content", severity=severity, name=name,
            location="全文标题",
            original_text=f"现有标题 {len(heads)} 个",
            suggested_fix="补充章节：" + "、".join(missing),
            reason=(message or "文档章节结构不完整") + f"（缺少：{'、'.join(missing)}）",
        )]
    return []


def _check_caption_field(model: DocumentModel, rule_id: str, severity: str, name: str,
                         field_path: str, expected, message: str) -> list[CheckIssue]:
    """图表题注检查（caption.table / caption.figure）。

    expected 支持 dict：{numbering: chapter|sequential, size: "10.5pt", align: center}
    检查项：编号格式是否统一、编号是否连续、题注字号与对齐。
    """
    kind = "表" if field_path.endswith("table") else "图"
    cfg = expected if isinstance(expected, dict) else {}
    want_numbering = str(cfg.get("numbering", "chapter"))
    want_size, _ = parse_line_spacing(cfg.get("size")) if cfg.get("size") else (None, "exact")
    want_align = cfg.get("align")

    issues: list[CheckIssue] = []
    caps = []   # [(para, style: chapter|sequential, number_str)]
    for p in model.paragraphs:
        t = (p.text or "").strip()
        m = _CAPTION_RE.match(t)
        if not m or m.group(1) != kind:
            continue
        if len(t) > 80:      # 长段是正文里提到"图1"，不是题注
            continue
        style = "chapter" if m.group(2) and re.search(r"[-－.．]", m.group(2)) else "sequential"
        caps.append((p, style, m.group(2)))
    if not caps:
        return issues

    # 1) 编号体系统一
    styles = {c[1] for c in caps}
    if len(styles) > 1:
        issues.append(CheckIssue(
            rule_id=rule_id, check_type="format", severity=severity, name=name,
            location=f"{kind}题注",
            original_text="混用：" + "、".join(f"{kind}{c[2]}" for c in caps[:6]),
            suggested_fix=f"统一为{'章节式（如 %s1-1）' % kind if want_numbering == 'chapter' else '顺序式（如 %s1）' % kind}",
            reason=(message or "图表题注编号体系应全文统一"),
        ))

    # 2) 顺序式编号连续性
    if want_numbering == "sequential" and styles == {"sequential"}:
        nums = []
        for _p, _s, n in caps:
            try:
                nums.append(int(re.sub(r"\D", "", n)))
            except ValueError:
                continue
        for prev, cur in zip(nums, nums[1:]):
            if cur != prev + 1:
                issues.append(CheckIssue(
                    rule_id=rule_id, check_type="format", severity=severity, name=name,
                    location=f"{kind}题注",
                    original_text=f"{kind}{prev} → {kind}{cur}",
                    suggested_fix=f"{kind}{prev + 1}",
                    reason=f"{kind}题注编号不连续（应顺序递增）",
                ))
                break

    # 3) 字号 / 对齐
    for p, _s, _n in caps:
        if want_size:
            for r in p.runs:
                if r.format.font_size_pt and abs(r.format.font_size_pt - want_size) > 0.5:
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity, name=name,
                        location=f"paragraph:{p.index}",
                        original_text=f"{r.format.font_size_pt}pt",
                        suggested_fix=str(cfg.get("size")),
                        reason=f"{kind}题注字号应为{cfg.get('size')}",
                    ))
                    break
        if want_align and p.format.alignment and p.format.alignment != str(want_align).lower():
            issues.append(CheckIssue(
                rule_id=rule_id, check_type="format", severity=severity, name=name,
                location=f"paragraph:{p.index}",
                original_text=p.format.alignment, suggested_fix=str(want_align),
                reason=f"{kind}题注应{('居中' if str(want_align) == 'center' else want_align)}对齐",
            ))
    return issues


_FM_MARKERS = ("目录", "目 录", "目　录", "修订记录", "版本及发布时间", "文档编号",
               "文件编号", "文档编码", "编制单位", "编制人", "版本号", "密级")


def _has_front_matter(model: DocumentModel) -> bool:
    """文档是否采用了"前置区"（封面/修订记录/目录/文档编号）。

    v2.20：非公文类长文档的前置要素是可选项——定稿里常见"无封面无目录"的简化版。
    只要文档采用了其中任一项，就按完整集要求（避免半套前置区）；一项都没有则整体跳过。
    """
    head = [(p.text or "").strip() for p in model.paragraphs[:80] if (p.text or "").strip()]
    joined = "\n".join(head)
    return any(m in joined for m in _FM_MARKERS)


def _check_front_matter_field(model: DocumentModel, rule_id: str, severity: str, name: str,
                              field_path: str, expected, message: str,
                              optional: bool = False) -> list[CheckIssue]:
    """前置要素检查（front_matter.cover / toc / revision / doc_number）。

    技术文档（长篇幅方案类）宜有封面信息区、目录、发布/修订记录；
    封面"文档编号"须符合 <代号>-<项目>-<类型>-<序号> 规则。
    optional=True：要素缺失不报（多数方案类定稿无封面/目录），仅在文档已采用前置区时检查。
    """
    sub = field_path.split(".", 1)[1] if "." in field_path else ""
    head_texts = [(p.text or "").strip() for p in model.paragraphs[:80] if (p.text or "").strip()]
    all_texts = [(p.text or "").strip() for p in model.paragraphs if (p.text or "").strip()]
    issues: list[CheckIssue] = []
    if optional and not _has_front_matter(model):
        return issues

    if sub == "cover":
        required = _split_expected_list(expected) or ["文档名称", "文档编号", "编制单位", "编制日期"]
        joined = "".join(head_texts)
        missing = [r for r in required if r not in joined]
        if missing:
            issues.append(CheckIssue(
                rule_id=rule_id, check_type="content", severity=severity, name=name,
                location="封面",
                original_text="、".join(head_texts[:6]),
                suggested_fix="补充：" + "、".join(missing),
                reason=(message or "封面要素不完整") + f"（缺少：{'、'.join(missing)}）",
            ))
    elif sub == "toc":
        if not any(t in ("目录", "目 录", "目　录") or t.startswith("目录") for t in head_texts[:30]):
            issues.append(CheckIssue(
                rule_id=rule_id, check_type="content", severity=severity, name=name,
                location="目录",
                original_text="未检测到目录",
                suggested_fix="在修订记录后插入自动生成的目录（不超过三级）",
                reason=message or "长篇幅技术文档应有目录",
            ))
    elif sub == "revision":
        has = any(("修订记录" in t) or ("版本及发布时间" in t) for t in head_texts[:40])
        if not has:
            for tb in model.tables[:3]:
                # Table.rows 是行数（int），单元格在 Table.cells（带 row/col）
                head_cells = [c.text or "" for c in tb.cells if c.row == 0]
                cells = " ".join(head_cells) or " ".join(c.text or "" for c in tb.cells[:8])
                if "版本" in cells and ("修订" in cells or "审核" in cells):
                    has = True
                    break
        if not has:
            issues.append(CheckIssue(
                rule_id=rule_id, check_type="content", severity=severity, name=name,
                location="修订记录",
                original_text="未检测到发布/修订记录表",
                suggested_fix="在目录前增加发布/修订记录表（版本号/修订时间/修订内容/修订人/审核人）",
                reason=message or "技术文档应有发布/修订记录",
            ))
    elif sub == "references":
        # 规范/导则类文本：须有"引用文件（规范性引用文件）"章节且含标准编号
        joined = "\n".join(all_texts)
        has_sec = any(("引用文件" in t) or ("规范性引用" in t) or ("编制依据" in t)
                      for t in all_texts[:300])
        # 标准编号：国标/行标（GB、DB、ISO…）或"中文代字+年份括号"式地方/行业文件号
        has_std = bool(re.search(r"(GB/?T?\s*\d{3,}|GB\s*\d+|DB\s*\d+|ISO/?IEC\s*\d+|"
                                 r"[\u4e00-\u9fff]{1,6}\s*[〔【(]\s*\d{4}\s*[〕】)])", joined))
        if not (has_sec and has_std):
            issues.append(CheckIssue(
                rule_id=rule_id, check_type="content", severity=severity, name=name,
                location="引用文件",
                original_text="未检测到完整的引用文件章节" if not has_sec else "引用文件缺标准编号",
                suggested_fix="增加“引用文件”章，逐条列出标准编号与年份（如 GB/T 22239-2019）",
                reason=message or "规范类文本应列明引用文件及标准编号",
            ))
    elif sub == "doc_number":
        pattern = str(expected) if expected and str(expected) not in ("", "None") else None
        joined = "".join(all_texts[:60])
        hit = re.search(pattern, joined) if pattern else _DOC_NO_RE.search(joined)
        if not hit:
            issues.append(CheckIssue(
                rule_id=rule_id, check_type="content", severity=severity, name=name,
                location="封面",
                original_text="未检测到文档编号",
                suggested_fix="按 项目代号-文档类型-序号 编号（示例 PRJ-DOC-001）",
                reason=message or "技术文档应有唯一文档编号",
            ))
    return issues


def _check_header_field(model, rule_id: str, severity: str, name: str,
                        field_path: str, expected: str, message: str) -> list[CheckIssue]:
    """P2-23 修复：header.* 版头检查（此前规则定义但从不执行）。

    支持字段：
    - header.doc_number（CHK-CM002 命令）：检查文档是否标注令号（如"〔2026〕1号"、"第1号"）
    - header.recipient（CHK-R003 请示）：检查是否含主送机关段，且只写一个主送机关
    """
    import re
    issues = []
    field_name = field_path.split(".", 1)[1] if "." in field_path else ""

    try:
        if field_name == "textbox":
            # V2.14：文本框内容可见性（CHK-TBX001）——红头/发文字号常承载于文本框；
            # 文本框存在但为空 → 提示缺失；无文本框 → 不报（避免误报）
            tb_list = getattr(model, 'textboxes', None) or []
            empty = [tb for tb in tb_list if not (tb.text or '').strip()]
            if tb_list and empty:
                issues.append(CheckIssue(
                    rule_id=rule_id, check_type="content", severity=severity,
                    name=name, location=f"textbox:{empty[0].index}",
                    original_text="",
                    suggested_fix=expected,
                    reason=message or f"检测到 {len(empty)} 个空文本框（红头/发文字号可能缺失）",
                ))
        elif field_name == "doc_number":
            # 令号模式：〔2026〕1号 / 第1号 / （2026）1号 / 2026年1号 等
            all_text = ''.join((getattr(p, 'text', '') or '') for p in model.paragraphs)
            has_doc_number = re.search(
                r'[〔（(]?\d{4}[〕）)]?\s*\d+号|[第]\d+号|令\d+号|\d+号令',
                all_text,
            ) is not None
            if not has_doc_number:
                issues.append(CheckIssue(
                    rule_id=rule_id, check_type="content", severity=severity,
                    name=name, location="文档开头",
                    original_text=all_text[:60] if all_text else "",
                    suggested_fix=expected,
                    reason=message or "命令（令）应标注令号",
                ))
        elif field_name == "recipient":
            # 主送机关：存在 recipient 角色的段，且应只有一个主送机关
            recips = [p for p in model.paragraphs
                      if getattr(p, 'role', '') == 'recipient' and (p.text or '').strip()]
            if not recips:
                issues.append(CheckIssue(
                    rule_id=rule_id, check_type="content", severity=severity,
                    name=name, location="文档开头",
                    original_text="",
                    suggested_fix=expected,
                    reason=message or "请示应写明主送机关",
                ))
                return issues
            # 只写一个主送机关：一个 recipient 段 + 段内无多个机关分隔符
            first = recips[0].text
            if len(recips) > 1:
                issues.append(CheckIssue(
                    rule_id=rule_id, check_type="content", severity=severity,
                    name=name, location=f"paragraph:{recips[0].index}",
                    original_text=first[:60],
                    suggested_fix="仅保留一个主送机关",
                    reason="请示一般只写一个主送机关（发现多个主送机关段）",
                ))
            elif re.search(r'[、，,;；]\s*[^、，,;；：:]+', first.strip().rstrip('：:')):
                issues.append(CheckIssue(
                    rule_id=rule_id, check_type="content", severity=severity,
                    name=name, location=f"paragraph:{recips[0].index}",
                    original_text=first[:60],
                    suggested_fix="仅保留一个主送机关",
                    reason="请示一般只写一个主送机关（段内含多个机关）",
                ))
    except Exception as e:
        logger.warning(f"_check_header_field 检查失败: {e}")

    return issues


def _check_page_number(model, rule_id, severity, name, field_path, expected, message) -> list[CheckIssue]:
    """检查页脚页码域格式（P3-10：CHK-C023/024/029）。

    从 model.footers 中查找含页码域的页脚段落，检查其字体/对齐/字号。
    无页脚或页脚无页码域时，不报错（页码缺失属于内容层问题，由其他规则/人工判定）。
    """
    issues = []
    sub_field = field_path.split(".", 1)[1] if "." in field_path else ""

    footers = [hf for hf in model.footers if hf.has_page_number]
    if not footers:
        return issues

    for hf in footers:
        for para in hf.paragraphs:
            # 页码域由多个 run 组成：fldChar begin/separate/end 与 instrText 都不可见，
            # 字号/字体应由「实际显示出来的文字」（前后缀与域结果数字）承担。
            # 若不跳过这些控制 run，解析层的样式兜底会把正文字号（如 16pt）
            # 填进控制 run，检查器就会把页码误判成字号不符（v2.21.1 修复）。
            visible = [r for r in para.runs if (r.text or "").strip()]
            if sub_field == "font":
                for run in visible:
                    if run.format.font_name and run.format.font_name != expected:
                        issues.append(CheckIssue(
                            rule_id=rule_id, check_type="format", severity=severity,
                            name=name, location=f"footer:{hf.section_index}:paragraph:{para.index}",
                            original_text=run.format.font_name or "", suggested_fix=str(expected),
                            reason=message,
                        ))
                        break
            elif sub_field == "alignment" or sub_field == "align":
                actual = para.format.alignment
                # GB/T 9704 允许"居中"或"翻页模式（单右双左，默认 footer 为 right/left）"。
                # 翻页模式下默认 footer 对齐为 right（单页右空一字），不再强制 center。
                if actual and actual not in ('center', 'left', 'right'):
                    issues.append(CheckIssue(
                        rule_id=rule_id, check_type="format", severity=severity,
                        name=name, location=f"footer:{hf.section_index}:paragraph:{para.index}",
                        original_text=actual, suggested_fix=str(expected),
                        reason=message,
                    ))
            elif sub_field == "size":
                exp_str = str(expected).strip().replace("pt", "")
                try:
                    exp_val = float(exp_str)
                except (ValueError, TypeError):
                    continue
                for run in visible:
                    if run.format.font_size_pt and abs(run.format.font_size_pt - exp_val) > 0.5:
                        issues.append(CheckIssue(
                            rule_id=rule_id, check_type="format", severity=severity,
                            name=name, location=f"footer:{hf.section_index}:paragraph:{para.index}",
                            original_text=f"{run.format.font_size_pt}pt", suggested_fix=str(expected),
                            reason=message,
                        ))
                        break
    return issues


# v2.20：启发式检查项的默认开关（规则文件未声明 heuristics 时全开，保持公文行为不变）
_HEUR_DEFAULTS = {
    "extra_spaces": True,          # CHK-HEUR-001 段落内连续空格
    "extra_blank_lines": True,     # CHK-HEUR-002 连续 3+ 空行
    "page_number_required": True,  # CHK-HEUR-004 页脚应含页码
}


def _heur_enabled(cfg, key: str) -> bool:
    """读取启发式检查开关；cfg 为 None 时按公文默认（全开）。"""
    if not isinstance(cfg, dict):
        return _HEUR_DEFAULTS.get(key, True)
    return bool(cfg.get(key, _HEUR_DEFAULTS.get(key, True)))


def _check_common_issues(model: DocumentModel, heuristics=None) -> list[CheckIssue]:
    """Heuristic checks not driven by YAML rules.

    v2.20：逐项受 rules.heuristics 开关控制——检查器不再内置文种判断，
    「公文要查什么、方案类不必查什么」全部由规则文件声明。
    """
    issues = []
    want_spaces = _heur_enabled(heuristics, "extra_spaces")
    want_blank = _heur_enabled(heuristics, "extra_blank_lines")
    want_pageno = _heur_enabled(heuristics, "page_number_required")

    for para in model.paragraphs:
        text = para.text

        # Extra spaces (2+ consecutive spaces)
        # v2.18：只看正文内部——落款/日期/版记/附件标识等用首尾空格定位属常规做法，
        # 版记"印发机关␣␣印发日期"两空格亦为规范排法，不再误报
        _space_exempt = {'signature', 'date', 'cc', 'attachment_label', 'letterhead', 'doc_number'}
        _core = text.strip(' \u3000\t')
        _toc_title = _core.replace(" ", "").replace("\u3000", "") == "目录"
        if want_spaces and "  " in _core and para.role not in _space_exempt and not _toc_title:
            issues.append(CheckIssue(
                rule_id="CHK-HEUR-001", check_type="format", severity="P1",
                name="多余空格",
                location=f"paragraph:{para.index}",
                original_text=text[:80],
                suggested_fix="移除多余空格",
                reason="段落中存在连续空格",
            ))

        # 直角引号「」『』：中文公文规范不用直角引号，一律用“ ”‘ ’。
        # 2026-12-25 用户反馈：模板/网络文本带入的「」混进正式公文显得突兀。
        # P1（不改会使公文文体失真，但不影响国标格式判定，故不列 P0）。
        if want_spaces and para.role not in _space_exempt:
            _corner_hits = [q for q in ("「", "」", "『", "』") if q in text]
            if _corner_hits:
                issues.append(CheckIssue(
                    rule_id="CHK-HEUR-002", check_type="format", severity="P1",
                    name="直角引号",
                    location=f"paragraph:{para.index}",
                    original_text=text[:80],
                    suggested_fix="「」改为“”，『』改为‘’（optimize --apply 可自动转换）",
                    reason="中文公文规范使用弯引号，不使用直角引号",
                ))

        # Extra blank lines (empty paragraphs)
        # V2.3 修复：连续 2 个空行是规范允许的（blank_line_rules.body_to_signature=2，
        # 附件说明/正文与落款之间空 2 行）；仅当连续空行 >= 3 时，第 3 个起才算多余。
        # 原实现把任意连续 2 空行都报"多余空行"，与规范冲突（误报）。
        if want_blank and not text.strip() and para.index > 1 and para.role != 'letterhead_border':
            # 连续空行数：从本段向前数（含本段）
            run_len = 0
            j = para.index
            while j >= 0 and j < len(model.paragraphs) and not model.paragraphs[j].text.strip():
                run_len += 1
                j -= 1
            if run_len >= 3:
                issues.append(CheckIssue(
                    rule_id="CHK-HEUR-002", check_type="format", severity="P2",
                    name="多余空行",
                    location=f"paragraph:{para.index}",
                    original_text="(空行)",
                    suggested_fix="移除多余空行",
                    reason="连续出现多个空行（规范允许落款前 2 空行）",
                ))

    # --- 页码检查（GB/T 9704: 公文应标注页码）---
    has_page_num = False
    for footer in model.footers:
        if footer.has_page_number:
            has_page_num = True
            break
    if want_pageno and not has_page_num and model.footers:
        # 有页脚但没有检测到页码域
        issues.append(CheckIssue(
            rule_id="CHK-HEUR-004", check_type="format", severity="P1",
            name="页码检查",
            location="page_footer",
            original_text="未检测到页码",
            suggested_fix="在页脚中插入页码（半角阿拉伯数字）",
            reason="GB/T 9704要求公文标注页码，版心下边缘居中",
        ))

    return issues


# ---------------------------------------------------------------------------
#  Table style checks (V2.3)
# ---------------------------------------------------------------------------


def _check_letterhead_field(model, rule_id, severity, name, field_path,
                            expected, message) -> list:
    """v2.38.0：版头要素检查。

    目前仅 letterhead.border_to_body（CHK-C066）：校验「红色分隔线 → 公文标题」的
    垂直间距是否达到 GB/T 9704-2012 §7.2.1 的「下空二行」。

    ⚠️ 只在文档确有红色反线段（role='letterhead_border'）时检查：
    用户未选择使用红头（文档无该段）时，本检查直接返回空结果，不产生任何告警。
    红头（letterhead）/ 发文字号（doc_number）/ 标题（title）是彼此独立的 role，
    本函数只认 letterhead_border 段及其后第一个 title 段，不会把标题误当红头。
    """
    issues: list = []
    if field_path != "letterhead.border_to_body":
        return issues

    paragraphs = model.paragraphs
    border_idx = next(
        (i for i, p in enumerate(paragraphs) if p.role == 'letterhead_border'), None)
    if border_idx is None:
        # 未使用红头：不检查、不告警
        return issues
    title_para = next(
        (p for p in paragraphs[border_idx + 1:] if p.role == 'title'), None)
    if title_para is None:
        return issues

    try:
        want_mm = float(str(expected).lower().replace("mm", "").strip())
    except (TypeError, ValueError):
        want_mm = 20.0

    # "红线下空二行"由两处间距共同构成，两端取其一或相加都合法：
    #   ① 红线段自身的段后距（生成端 inject_header 写在这里）
    #   ② 公文标题段的段前距（修复端 FIX-C066 写在这里）
    # 红线段的 3pt 固定行高只是线本身，不计入空行；标题行高属正文排布，也不计入。
    border_para = paragraphs[border_idx]
    _after = 0.0
    _before = 0.0
    if border_para.format is not None and border_para.format.space_after_pt:
        _after = float(border_para.format.space_after_pt)
    if title_para.format is not None and title_para.format.space_before_pt:
        _before = float(title_para.format.space_before_pt)
    got_mm = (_after + _before) / 72.0 * 25.4
    # 容差 3mm：恰好"空二行"约 23mm，允许单位按 20mm 排版
    if got_mm < want_mm - 3.0:
        issues.append(CheckIssue(
            rule_id=rule_id, check_type="format", severity=severity,
            name=name,
            location=f"paragraph:{title_para.index}",
            original_text=(title_para.text or "")[:40],
            suggested_fix="将标题段前距调至约20mm（红线下空二行）",
            reason=message,
        ))
    return issues


def _check_table_style(model, rule_id, severity, name, field_path, expected, message) -> list:
    """检查表格具体样式（field: table.header.* / table.body.* / table.cell_margin.*）。

    - header.font / header.size / header.bold / header.align：取自表头行（row==0）首段首 run
    - header.fill：取自 TableCell.fill（parser 解析 w:shd）
    - body.font / body.size：取自数据行（row>0）非空单元格首段首 run
    - cell_margin.left/right/top/bottom：取自 Table.cell_margin（parser 解析 w:tblCellMar）
    """
    issues: list = []
    if not model.tables:
        return issues
    sub = field_path.split(".", 1)[1] if "." in field_path else ""
    # v2.20：expected 支持"允许值集合"（长文档表头/表体字号多档并存）
    _exp_list = expected if isinstance(expected, (list, tuple)) else [expected]
    _exp_fonts = [str(x) for x in _exp_list]
    _exp_nums: list[float] = []
    for _x in _exp_list:
        try:
            _exp_nums.append(float(str(_x).lower().replace("pt", "").strip()))
        except (ValueError, TypeError):
            pass

    def _style_run(cell):
        """取单元格用于样式检查的 run：优先第一个非空文本 run，其次第一个有样式 run。"""
        if not cell.paragraphs:
            return None, None
        for para in cell.paragraphs:
            for run in para.runs:
                if run.text.strip():
                    return para, run
        for para in cell.paragraphs:
            if para.runs:
                return para, para.runs[0]
        return None, None

    for ti, table in enumerate(model.tables):
        loc = f"table:{ti}"

        if sub in ("header.font", "header.size", "header.bold", "header.align"):
            hdr_cells = [c for c in table.cells if c.row == 0]
            if not hdr_cells:
                continue
            for c in hdr_cells:
                para, run = _style_run(c)
                if para is None or run is None:
                    continue
                if sub == "header.font":
                    got = run.format.font_name
                    if got not in _exp_fonts:
                        issues.append(CheckIssue(rule_id, "format", severity, name, loc,
                                                 str(got), str(expected), message))
                        break
                elif sub == "header.size":
                    got = run.format.font_size_pt
                    if got is None or not _match_any(got, _exp_nums, 0.5):
                        issues.append(CheckIssue(rule_id, "format", severity, name, loc,
                                                 str(got), str(expected), message))
                        break
                elif sub == "header.bold":
                    got = run.format.bold
                    if bool(got) != bool(expected):
                        issues.append(CheckIssue(rule_id, "format", severity, name, loc,
                                                 str(got), str(expected), message))
                        break
                elif sub == "header.align":
                    got = para.format.alignment if para.format else None
                    if got != expected:
                        issues.append(CheckIssue(rule_id, "format", severity, name, loc,
                                                 str(got), str(expected), message))
                        break

        elif sub == "header.fill":
            hdr_cells = [c for c in table.cells if c.row == 0]
            if not hdr_cells:
                continue
            exp = str(expected).strip().lower()
            want_none = exp in ("none", "auto", "ffffff", "")
            for c in hdr_cells:
                got = getattr(c, "fill", None)
                got_s = (got or "").strip().lower()
                if want_none:
                    ok = got_s in ("", "auto", "ffffff")
                else:
                    ok = got_s == exp
                if not ok:
                    issues.append(CheckIssue(rule_id, "format", severity, name, loc,
                                             str(got), str(expected), message))
                    break

        elif sub.startswith("border."):
            # v2.18：表线 val / size（磅）/ color
            border = getattr(table, "border", None)
            if border is None:
                # 表格级未定义表线时可能来自样式，无法判定，不报
                continue
            if sub == "border.val":
                got = border.get("val")
                if got != str(expected):
                    issues.append(CheckIssue(rule_id, "format", severity, name, loc,
                                             str(got), str(expected), message))
            elif sub == "border.size":
                got_pt = (border.get("sz") or 0) / 8.0
                if not _match_any(got_pt, _exp_nums, 0.05):
                    issues.append(CheckIssue(rule_id, "format", severity, name, loc,
                                             f"{got_pt:g}pt", str(expected), message))
            elif sub == "border.color":
                got = str(border.get("color") or "").upper().lstrip("#")
                if got in ("", "AUTO"):          # auto 在白底上即黑色
                    got = "000000"
                exp = str(expected).upper().lstrip("#")
                if exp in ("", "AUTO"):
                    exp = "000000"
                if got != exp:
                    issues.append(CheckIssue(rule_id, "format", severity, name, loc,
                                             str(got), str(expected), message))

        elif sub == "valign":
            got = getattr(table, "valign", None)
            if got != str(expected):
                issues.append(CheckIssue(rule_id, "format", severity, name, loc,
                                         str(got), str(expected), message))

        elif sub == "header_repeat":
            got = bool(getattr(table, "header_repeat", False))
            if got != bool(expected):
                issues.append(CheckIssue(rule_id, "format", severity, name, loc,
                                         str(got), str(expected), message))

        elif sub == "width_pct":
            got = getattr(table, "width_pct", None)
            exp = float(expected)  # pyright: ignore[reportArgumentType] - 规则配置约定 width_pct 为标量
            if got is None or abs(got - exp) > 1.0:
                issues.append(CheckIssue(rule_id, "format", severity, name, loc,
                                         str(got), str(expected), message))

        elif sub in ("body.font", "body.size"):
            body_cells = [c for c in table.cells if c.row > 0 and (c.text or "").strip()]
            if not body_cells:
                continue
            for c in body_cells:
                _para, run = _style_run(c)
                if run is None:
                    continue
                if sub == "body.font":
                    got = run.format.font_name
                    if got not in _exp_fonts:
                        issues.append(CheckIssue(rule_id, "format", severity, name, loc,
                                                 str(got), str(expected), message))
                        break
                else:  # body.size
                    got = run.format.font_size_pt
                    if got is None or not _match_any(got, _exp_nums, 0.5):
                        issues.append(CheckIssue(rule_id, "format", severity, name, loc,
                                                 str(got), str(expected), message))
                        break

        elif sub.startswith("cell_margin"):
            margin = getattr(table, "cell_margin", None) or {}
            edge = sub.split(".")[-1]
            got = margin.get(edge)
            exp = int(expected)  # pyright: ignore[reportArgumentType] - 规则配置约定 cell_margin.* 为标量
            if got is None or got != exp:
                issues.append(CheckIssue(rule_id, "format", severity, name, loc,
                                         str(got), str(expected), message))

    return issues

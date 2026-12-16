# This file is part of the Official Document AI Assistant.
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""
Rule Manager: unified rule loading with priority layering.

Priority: user > custom > official
"""
from __future__ import annotations
import copy
import re
import yaml
from pathlib import Path
from typing import Any

from engine.config import RULES_DIR, CUSTOM_RULES_DIR, USER_RULES_DIR
from engine.utils.logger import logger

# Rule source directories
OFFICIAL_RULES_DIR = RULES_DIR  # rules/official（只读，捆绑在安装目录）

# ---- O5：进程级规则缓存（跨命令/跨 RuleEngine 实例共享，文件指纹自动失效） ----
# 缓存键：doc_type；缓存值：(三层目录完整文件指纹, 合并后规则字典)
# 注意：返回时必须 deepcopy——调用方（apply_config_overrides / _extract_content_rules /
# apply_fixes 等）会就地修改返回的规则字典，直接返回缓存对象会污染缓存。
_RULES_CACHE: dict[str, tuple[tuple, dict]] = {}

_RULE_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_BASE_RULE_NAMES = {"_common", "_longdoc"}
_RULE_SOURCES = ("official", "custom", "user")
_EXECUTABLE_FIX_ACTIONS = {
    "set_font", "set_size", "set_size_dynamic", "set_bold", "set_alignment", "set_align",
    "set_line_spacing", "set_line_spacing_multiple", "set_first_line_indent", "set_indent",
    "set_margins", "set_page_margins", "set_paper_size", "set_table_style",
    "remove_extra_spaces", "remove_extra_blank_lines", "strip_markdown", "convert_markdown",
    "fix_bold_range", "normalize_punctuation", "normalize_headings", "set_page_number",
    "fix_paragraph_type", "set_color", "unify_color",
}


def _validate_rule_key(key: str) -> str:
    """规则名只能是单个安全路径分量；非法名称明确报错，不拼接路径。"""
    if not isinstance(key, str) or not _RULE_KEY_RE.fullmatch(key):
        raise ValueError(f"非法规则名称: {key!r}")
    return key


def _rule_file(directory: Path, key: str) -> Path:
    """构造并验证规则路径，符号链接也不得越出对应规则目录。"""
    _validate_rule_key(key)
    root = directory.resolve()
    path = (root / f"{key}.yaml").resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"规则路径越界: {key!r}") from exc
    return path


def _available_rule_names() -> set[str]:
    names: set[str] = set()
    for directory in (OFFICIAL_RULES_DIR, CUSTOM_RULES_DIR, USER_RULES_DIR):
        for path in directory.glob("*.yaml"):
            if not path.stem.startswith("_") and _RULE_KEY_RE.fullmatch(path.stem):
                names.add(path.stem)
    return names


def _validate_doc_type(doc_type: str) -> str:
    """空串表示仅加载基座；非空文种必须真实存在于三层规则库。"""
    if doc_type == "":
        return doc_type
    _validate_rule_key(doc_type)
    if doc_type not in _available_rule_names():
        raise ValueError(f"未知公文/规则类型: {doc_type!r}")
    return doc_type


def rules_fingerprint() -> tuple[tuple[str, int, int], ...]:
    """三层 YAML 的完整指纹：路径 + size + mtime_ns。

    完整路径集合使删除文件也改变指纹；纳秒时间戳与大小共同识别内容回滚。
    """
    entries: list[tuple[str, int, int]] = []
    for d in (OFFICIAL_RULES_DIR, CUSTOM_RULES_DIR, USER_RULES_DIR):
        try:
            for p in d.glob("*.yaml"):
                try:
                    stat = p.stat()
                    entries.append((str(p.resolve()), stat.st_size, stat.st_mtime_ns))
                except OSError:
                    continue
        except OSError:
            continue
    return tuple(sorted(entries))


def clear_rules_cache() -> None:
    """清空进程级规则缓存（用户/模板规则变更后立即生效时调用）。"""
    _RULES_CACHE.clear()


def _ensure_dirs() -> None:
    CUSTOM_RULES_DIR.mkdir(parents=True, exist_ok=True)
    USER_RULES_DIR.mkdir(parents=True, exist_ok=True)


def list_rule_files(source: str = "all") -> list[dict]:
    """List rule files from given source: official, custom, user, all."""
    _ensure_dirs()
    result = []
    dirs = {
        "official": OFFICIAL_RULES_DIR,
        "custom": CUSTOM_RULES_DIR,
        "user": USER_RULES_DIR,
    }
    for source_type, d in dirs.items():
        if source != "all" and source != source_type:
            continue
        for f in sorted(d.glob("*.yaml")):
            if f.stem.startswith("_"):
                continue
            result.append({
                "key": f.stem,
                "name": f.stem,
                "source_type": source_type,
                "path": str(f),
                "size": f.stat().st_size,
                "enabled": True,
            })
    return result


def _resolve_extends(doc_type: str) -> str:
    """确定该文种继承的"基座"规则文件名（不含 .yaml），默认 _common（公文基座）。

    v2.20：非公文类文档（技术方案/导则等）不属于 GB/T 9704 适用范围，改用独立基座
    `_longdoc.yaml`，从机制上不再继承公文规格（不再靠"覆盖 + 停用清单"打补丁）。
    优先级：user > custom > official，取第一个存在的文种文件里声明的 extends。
    """
    _validate_doc_type(doc_type)
    if not doc_type:
        return "_common"
    for d in (USER_RULES_DIR, CUSTOM_RULES_DIR, OFFICIAL_RULES_DIR):
        f = _rule_file(d, doc_type)
        if not f.exists():
            continue
        data = _load_yaml(f)
        ext = data.get("extends")
        if isinstance(ext, str) and ext.strip():
            base = ext.strip()
            if base not in _BASE_RULE_NAMES:
                raise ValueError(f"规则 {doc_type!r} 声明了非法 extends: {base!r}")
            return base
        return "_common"
    return "_common"


def _load_merged_uncached(doc_type: str = "") -> dict[str, Any]:
    """
    Load and merge rules for a document type with priority:
    official < custom < user（无缓存版本，供 load_rules_merged 填充缓存）。

    每层先加载该文种的基座（_common 公文 / _longdoc 非公文长文档），再叠加文种差异。
    """
    _ensure_dirs()
    _validate_doc_type(doc_type)
    merged: dict[str, Any] = {}
    base_name = _resolve_extends(doc_type)

    layers = [
        ("official", OFFICIAL_RULES_DIR),
        ("custom", CUSTOM_RULES_DIR),
        ("user", USER_RULES_DIR),
    ]
    for _source, dir_path in layers:
        # Load base（默认公文基座 _common；文种可用 extends: _longdoc 切换）
        base_file = _rule_file(dir_path, base_name)
        if not base_file.exists() and base_name != "_common":
            base_file = _rule_file(dir_path, "_common")
        if base_file.exists():
            _deep_merge(merged, _load_yaml(base_file))

        # Load type-specific
        if doc_type:
            type_file = _rule_file(dir_path, doc_type)
            if type_file.exists():
                data = _load_yaml(type_file)
                data.pop("extends", None)      # 继承声明本身不进规则字典
                data.pop("base", None)
                _deep_merge(merged, data)

    # Merge fix_rules and check_rules as distinct lists, not overwritten
    merged.setdefault("fix_rules", [])
    merged.setdefault("check_rules", [])
    # 配置段 → 规则期望值同步：使模板/用户规则覆盖配置段后 check/optimize 自动跟随
    _sync_style_expected(merged)
    return merged


def load_rules_merged(doc_type: str = "") -> dict[str, Any]:
    """
    Load and merge rules for a document type with priority:
    official < custom < user.

    O5：进程级缓存——同一 doc_type 的重复加载直接命中（YAML 解析 + 深合并
    只执行一次）；完整文件指纹变化时自动失效重载。返回深拷贝，
    调用方就地修改（apply_config_overrides / 规则提取等）不会污染缓存。
    """
    _ensure_dirs()
    _validate_doc_type(doc_type)
    fingerprint = rules_fingerprint()
    cached = _RULES_CACHE.get(doc_type)
    if cached is None or cached[0] != fingerprint:
        merged = _load_merged_uncached(doc_type)
        _RULES_CACHE[doc_type] = (fingerprint, merged)
    return copy.deepcopy(_RULES_CACHE[doc_type][1])


def _load_yaml(path: Path) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
            if not isinstance(data, dict):
                raise ValueError("规则 YAML 顶层必须是映射")
            return data
    except Exception as exc:
        logger.error(f"Failed to load rule {path}: {exc}")
        raise ValueError(f"无法读取规则 {path}: {exc}") from exc


def _deep_merge(base: dict, overlay: dict) -> None:
    """Merge overlay into base in-place, with deduplication for fix_rules/check_rules."""
    # P3-14：类型 YAML 用 title: 覆盖 _common.yaml 的 doc_title: 时，统一合并进 doc_title
    # （template_builder/checker 均以 doc_title 为权威键名；仅当 base 已有 doc_title 才映射，
    # 避免破坏通用 title 键的普通合并行为）
    if "title" in overlay and isinstance(overlay.get("title"), dict) and "doc_title" in base:
        overlay = dict(overlay)
        title_cfg = overlay.pop("title")
        if isinstance(base.get("doc_title"), dict):
            _deep_merge(base["doc_title"], title_cfg)
        else:
            base["doc_title"] = copy.deepcopy(title_cfg)
    for key, val in overlay.items():
        if key in ("fix_rules", "check_rules") and isinstance(val, list):
            existing = base.setdefault(key, [])
            if key == "check_rules":
                _dedup_extend(existing, val, dedup_key=lambda r: r.get("field"))
            elif key == "fix_rules":
                _dedup_extend(existing, val, dedup_key=lambda r: (r.get("target"), r.get("action")))
        elif key in base and isinstance(base[key], dict) and isinstance(val, dict):
            _deep_merge(base[key], val)
        else:
            base[key] = copy.deepcopy(val)


# 字段前缀 → 配置段键（配置段是样式的权威定义）
_FIELD_CFG_SECTION = {
    'title': 'doc_title', 'doc_title': 'doc_title', 'heading_0': 'doc_title',
    'heading_1': 'heading_1', 'heading_2': 'heading_2',
    'heading_3': 'heading_3', 'heading_4': 'heading_4',
    'body': 'body', 'signature': 'signature', 'date': 'date',
    'meeting_date': 'meeting_date', 'salutation': 'salutation',
    'page_number': 'page_number',   # v2.19：页码（技术文档"第X页"五号，可由规则覆盖）
    'introduction': 'introduction', 'transition': 'transition',
}
# 可直接同名映射的样式子键
_STYLE_KEYS = {'font', 'size', 'line_spacing', 'align', 'bold',
               'first_line_indent', 'fill', 'alignment'}

# 字段子键 → 配置段子键（field 里叫 alignment，规则段里习惯写 align）
_SUB_ALIAS = {'alignment': 'align'}


def _resolve_style_config(rules: dict[str, Any], field: str):
    """按 field 路径取配置段的权威样式值；无法解析返回 None。

    样式配置段（doc_title/body/signature/date/heading_*/table/page_setup）
    是样式的权威定义；check_rules.expected 与 fix_rules.value 默认是它的快照副本。
    模板/用户规则覆盖配置段后，此函数负责把覆盖值回填到检查/修复规则。
    """
    if not field or '.' not in field:
        return None
    prefix, sub = field.split('.', 1)

    # table.* / page_setup.* 直接按路径取（table.header.font → table.header.font）
    if prefix in ('table', 'page_setup'):
        node = rules
        for part in field.split('.'):
            if not isinstance(node, dict) or part not in node:
                return None
            node = node[part]
        if isinstance(node, (dict, list)):
            return None
        return node

    section = _FIELD_CFG_SECTION.get(prefix)
    if section is None or sub not in _STYLE_KEYS:
        return None
    cfg = rules.get(section)
    if not isinstance(cfg, dict):
        return None
    key = _SUB_ALIAS.get(sub, sub)
    if key not in cfg:
        return None
    val = cfg[key]
    if isinstance(val, (dict, list)):
        return None
    return val


def _sync_style_expected(rules: dict[str, Any]) -> None:
    """把配置段的权威样式值同步到 CHK expected 与 FIX value（就地修改）。

    使 style-learn 模板 / user_rules / config-overrides 覆盖配置段后，
    check 与 optimize 的期望值自动跟随，而默认配置下幂等（配置段值==快照值）。
    """
    # 1) 同步 check_rules.expected
    for rule in rules.get('check_rules', []):
        # v2.20：expected 为列表 = "允许值集合"（长文档字号/行距多档并存），
        # 由规则自身声明，不被配置段单值覆盖
        if isinstance(rule.get('expected'), (list, tuple)):
            continue
        resolved = _resolve_style_config(rules, rule.get('field', ''))
        if resolved is not None:
            rule['expected'] = resolved

    # 2) 同步 fix_rules.value（经 ref_check 定位 CHK → field → 配置值）
    # 保守策略：标量 value 可直接覆盖；复合 dict value（一次修复多属性）仅合并
    # 格式一致的键（alignment/bold/fill），避免破坏 FIX-C013/C041 等复合修复。
    chk_by_id = {r.get('id'): r for r in rules.get('check_rules', []) if r.get('id')}
    for rule in rules.get('fix_rules', []):
        ref = rule.get('ref_check')
        if not ref or ref not in chk_by_id:
            continue
        resolved = _resolve_style_config(rules, chk_by_id[ref].get('field', ''))
        if resolved is None or rule.get('value') is None:
            continue
        value = rule['value']
        # 样式配置子键（如 body.align → align）→ FIX value dict 中的键名映射
        _FIX_DICT_KEY = {
            'align': 'alignment',
            'bold': 'bold',
            'fill': 'fill',
        }
        if isinstance(value, dict):
            sub_field = chk_by_id[ref].get('field', '').split('.', 1)[-1]
            dk = _FIX_DICT_KEY.get(sub_field)
            if dk and dk in value and not isinstance(resolved, (dict, list)):
                value[dk] = resolved
        else:
            rule['value'] = resolved

    # 3) QA bug 修复（2026-12-10，BUG-2）：page_setup 修复规则的复合 value
    #    从配置段 page_setup 同步。FIX-C003（set_page_margins，无 ref_check）与
    #    FIX-C054（set_paper_size）此前不在同步范围——style-learn 模板覆盖配置段
    #    页边距/纸张后，fixer 仍按 GB/T 默认值修复，而 verify 按模板配置检查，
    #    造成"修完必残留 P0"的永久震荡（实测 5 个 P0：C001/C002/C003/C011/C018）。
    #    复合修复动作的 value 键与配置段键一一对应，仅覆盖配置段显式声明的键。
    #    注意：页边距在配置段嵌套于 page_setup.margins，纸张在顶层。
    ps_cfg = rules.get('page_setup')
    if isinstance(ps_cfg, dict):
        margins_cfg = ps_cfg.get('margins')
        if isinstance(margins_cfg, dict):
            for rule in rules.get('fix_rules', []):
                if rule.get('action') not in ('set_page_margins', 'set_margins'):
                    continue
                value = rule.get('value')
                if not isinstance(value, dict):
                    continue
                for vk in ('top', 'bottom', 'left', 'right'):
                    if (vk in value and vk in margins_cfg
                            and not isinstance(margins_cfg[vk], (dict, list))):
                        value[vk] = margins_cfg[vk]
        for rule in rules.get('fix_rules', []):
            if rule.get('action') != 'set_paper_size':
                continue
            value = rule.get('value')
            if not isinstance(value, dict):
                continue
            for vk, ck in (('width_mm', 'paper_width_mm'),
                           ('height_mm', 'paper_height_mm')):
                if (vk in value and ck in ps_cfg
                        and not isinstance(ps_cfg[ck], (dict, list))):
                    value[vk] = ps_cfg[ck]


def _dedup_extend(base_list: list, new_items: list, dedup_key) -> None:
    """Extend base_list with new_items, replacing duplicates by dedup_key."""
    # P2-25 修复：dedup_key 返回 None 时给出 warning，避免静默追加重复项
    for item in new_items:
        if dedup_key(item) is None:
            logger.warning(
                f"_dedup_extend: 规则缺少去重键（dedup_key 返回 None），将作为新项追加: {item!r}")
    existing_keys = {dedup_key(item) for item in base_list if dedup_key(item) is not None}
    # First add items whose key is already in base (override)
    for item in new_items:
        k = dedup_key(item)
        if k is not None and k in existing_keys:
            # P2-23 修复：同 field/键去重覆盖属于隐式依赖（如 speech.yaml 覆盖 _common.yaml），
            # 覆盖发生时记录日志，避免静默覆盖导致规则丢失难以排查
            logger.debug(f"_dedup_extend: 同键覆盖 {k}（新规则覆盖基础规则）")
            # Replace existing item with same key
            for i, existing in enumerate(base_list):
                if dedup_key(existing) == k:
                    base_list[i] = copy.deepcopy(item)
                    break
    # Then add truly new items
    for item in new_items:
        k = dedup_key(item)
        if k is None or k not in existing_keys:
            base_list.append(copy.deepcopy(item))
            if k is not None:
                existing_keys.add(k)


def save_rule(key: str, content: dict, source_type: str = "user") -> bool:
    """Save a user/custom rule YAML file.

    安全措施：验证key只包含安全字符，防止路径遍历。
    """
    _ensure_dirs()

    # 验证key只包含安全字符
    if not isinstance(key, str) or not _RULE_KEY_RE.fullmatch(key):
        logger.error(f"Invalid rule key: {key}")
        return False
    if source_type not in ("custom", "user"):
        logger.error(f"Invalid rule source: {source_type}")
        return False

    if source_type == "custom":
        dir_path = CUSTOM_RULES_DIR
    else:
        dir_path = USER_RULES_DIR
    file_path = dir_path / f"{key}.yaml"

    # 验证路径在允许的目录内
    try:
        file_path.resolve().relative_to(dir_path.resolve())
    except ValueError:
        logger.error(f"Path traversal detected in rule key: {key}")
        return False

    try:
        with open(file_path, "w", encoding="utf-8") as fh:
            yaml.dump(content, fh, allow_unicode=True, default_flow_style=False)
        clear_rules_cache()
        logger.info(f"Rule saved: {file_path}")
        return True
    except Exception as exc:
        logger.error(f"Failed to save rule {file_path}: {exc}")
        return False


def delete_rule(key: str, source_type: str = "user") -> bool:
    """Delete a user/custom rule YAML file.

    安全措施：验证key只包含安全字符，防止路径遍历。
    """
    _ensure_dirs()

    # 验证key只包含安全字符
    if not isinstance(key, str) or not _RULE_KEY_RE.fullmatch(key):
        logger.error(f"Invalid rule key: {key}")
        return False
    if source_type not in ("custom", "user"):
        logger.error(f"Invalid rule source: {source_type}")
        return False

    if source_type == "custom":
        dir_path = CUSTOM_RULES_DIR
    else:
        dir_path = USER_RULES_DIR
    file_path = dir_path / f"{key}.yaml"

    # 验证路径在允许的目录内
    try:
        file_path.resolve().relative_to(dir_path.resolve())
    except ValueError:
        logger.error(f"Path traversal detected in rule key: {key}")
        return False

    try:
        if file_path.exists():
            file_path.unlink()
            clear_rules_cache()
            logger.info(f"Rule deleted: {file_path}")
            return True
        return False
    except Exception as exc:
        logger.error(f"Failed to delete rule {file_path}: {exc}")
        return False


def get_rule_content(key: str, source_type: str = "all") -> dict | None:
    """Get full content of a rule by key."""
    _ensure_dirs()
    _validate_rule_key(key)
    if source_type not in (*_RULE_SOURCES, "all"):
        raise ValueError(f"未知规则来源: {source_type!r}")
    dirs = {
        "official": OFFICIAL_RULES_DIR,
        "custom": CUSTOM_RULES_DIR,
        "user": USER_RULES_DIR,
    }
    for st, d in dirs.items():
        if source_type != "all" and source_type != st:
            continue
        f = _rule_file(d, key)
        if f.exists():
            return {
                "key": key,
                "source_type": st,
                "content": _load_yaml(f),
                "path": str(f),
            }
    return None


def export_rule(key: str, source_type: str = "all") -> str | None:
    """Export a rule as YAML string."""
    rule = get_rule_content(key, source_type)
    if not rule:
        return None
    return yaml.dump(rule["content"], allow_unicode=True, default_flow_style=False)


def import_rule(key: str, yaml_text: str, source_type: str = "user") -> dict:
    """Import a rule from YAML text."""
    try:
        content = yaml.safe_load(yaml_text)
        if not isinstance(content, dict):
            raise ValueError("Invalid YAML: not a dict")
        # Validate basic structure
        validate_rule(content)
        ok = save_rule(key, content, source_type)
        return {"success": ok, "key": key, "source_type": source_type}
    except Exception as exc:
        logger.error(f"Failed to import rule {key}: {exc}")
        return {"success": False, "error": str(exc)}


def validate_rule(rule: dict) -> None:
    """
    Validate rule structure.
    Raises ValueError on failure.
    """
    if not isinstance(rule, dict):
        raise ValueError("Rule must be a dictionary")

    # Must have at least some meaningful content
    has_format = any(k in rule for k in ("title", "body", "page_setup"))
    has_rules = any(k in rule for k in ("check_rules", "fix_rules"))
    if not has_format and not has_rules:
        raise ValueError(
            "Rule must have at least one of: title, body, page_setup, check_rules, fix_rules"
        )

    # Validate check_rules structure
    for cr in rule.get("check_rules", []):
        if not isinstance(cr, dict):
            raise ValueError("Each check_rule must be a dict")
        if "id" not in cr:
            raise ValueError("Each check_rule must have an 'id'")
        if "severity" not in cr:
            raise ValueError(f"check_rule '{cr.get('id', '?')}' must have 'severity'")
        # P3-8 修复：校验 check_rule 必须有 field/message（缺失会导致检查静默失效）
        if "field" not in cr:
            raise ValueError(f"check_rule '{cr.get('id', '?')}' must have 'field'")
        if "message" not in cr:
            raise ValueError(f"check_rule '{cr.get('id', '?')}' must have 'message'")

    # Validate fix_rules structure
    for fr in rule.get("fix_rules", []):
        if not isinstance(fr, dict):
            raise ValueError("Each fix_rule must be a dict")
        if "action" not in fr:
            raise ValueError(f"Each fix_rule must have an 'action', got: {fr}")
        if fr["action"] not in _EXECUTABLE_FIX_ACTIONS:
            raise ValueError(f"Unknown executable fix action: {fr['action']!r}")
        # P3-8 修复：校验 fix_rule 必须有 target（缺失会导致修复找不到目标段落）
        if "target" not in fr:
            raise ValueError(f"fix_rule '{fr.get('id', '?')}' must have 'target'")

    # Validate check_rules and fix_rules are lists if present
    for field in ("fix_rules", "check_rules"):
        if field in rule and not isinstance(rule[field], list):
            raise ValueError(f"'{field}' must be a list")


def apply_config_overrides(rules: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    """将 DSH 配置覆盖深度合并到已加载的规则字典上。

    优先级：official < custom < user < DSH config overrides（最高）。
    overrides 中只覆盖出现的键，不删除已有的 check_rules/fix_rules 列表。
    对 check_rules 和 fix_rules 列表中的条目，按 field/target+action 去重覆盖。

    Args:
        rules: 已通过 load_rules_merged 加载的规则字典（会被修改）。
        overrides: 配置覆盖字典，如
            {"page_setup": {"margins": {"top": "3.0cm"}},
             "body": {"line_spacing": "28pt"}}

    Returns:
        合并后的 rules（与传入的是同一对象）。
    """
    if not overrides or not isinstance(overrides, dict):
        return rules
    _deep_merge(rules, copy.deepcopy(overrides))
    # 配置段 → 规则期望值同步：config-overrides 覆盖后 check/optimize 自动跟随
    _sync_style_expected(rules)
    return rules


def override_priority(source_type: str) -> int:
    """Return override priority: higher value = higher priority."""
    return {"official": 0, "custom": 1, "user": 2}.get(source_type, -1)

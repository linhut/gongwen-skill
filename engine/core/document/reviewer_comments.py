# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
"""
五角色审稿批注嵌入 —— 将审稿意见以不同作者的 Word 批注嵌入文档。

依据「公文技能提质方案」4.4 设计：
REVIEWER_MAP 定义五种审校角色 → Word 批注作者名 + 颜色。
用户在 Word 中可通过「审阅 → 显示批注 → 按审阅者筛选」分别查看各角色意见。

用法：
  from engine.core.document.reviewer_comments import inject_reviewer_comments
  inject_reviewer_comments("原文.docx", [
      {"para_index": 3, "role": "用语审校员", "text": ""抓紧"→"尽快""},
      {"para_index": 5, "role": "综合审校员", "text": "建议补充时限"},
  ], "审稿版.docx")
"""
from __future__ import annotations
from pathlib import Path
from typing import List

from engine.core.document.annotator import (
    CommentSuggestion,
    GongwenAnnotator,
    W,
    _append_modern_comment_parts,
    _merge_people_xml,
    _register_comment_parts,
)

# 六角色 → Word 批注作者名 + 颜色（A4 修复：统一 7 色方案，法规色提亮，新增事实核验员）
REVIEWER_MAP = {
    "格式审校员": {"author": "格式审校", "color": "2E86C1"},
    "用语审校员": {"author": "用语审校", "color": "27AE60"},
    "逻辑审校员": {"author": "逻辑审校", "color": "E74C3C"},
    "法规审校员": {"author": "法规审校", "color": "9B59B6"},   # A4: 8E44AD→9B59B6 提亮
    "综合审校员": {"author": "综合审校", "color": "F39C12"},
    "事实核验员": {"author": "事实核验", "color": "00BCD4"},   # D5: 独立第 6 角色（青色）
    "风格审校员": {"author": "风格审校", "color": "6C3483"},   # V3: 独立修订作者（深紫，风格增强修订用）
}
# A4 修复：修订作者注册颜色（玫红），稳定显示修订标记
REVISION_AUTHOR_COLOR = "E91E63"


def get_author(role: str) -> str:
    """角色 → 批注作者名。"""
    return REVIEWER_MAP.get(role, {}).get("author", role)


def get_color(role: str) -> str:
    """角色 → 批注颜色（用于 Word 按审阅者着色）。"""
    return REVIEWER_MAP.get(role, {}).get("color", "000000")


# ---------------------------------------------------------------------------
#  角色解析公共函数（P1 修复：三条路径共用，避免 comment_mode/tracked-change 角色区分失效）
# ---------------------------------------------------------------------------

# 语义类别 → 角色映射（仅保留语义类别；风格描述不进入映射表）
CATEGORY_ROLE_MAP = {
    "格式优化": "格式审校员",
    "用语优化": "用语审校员",
    "逻辑优化": "逻辑审校员",
    "法规合规": "法规审校员",
    "事实核验": "事实核验员",
    "内容优化": "综合审校员",
    "风格优化": "风格审校员",   # B8 修复：风格增强建议归属独立角色
}

# P2 修复：语义类别白名单（批注正文仅追加这些类别的标签，风格类不显示）
SEMANTIC_CATEGORIES = ("事实核验", "格式优化", "用语优化", "逻辑优化", "法规合规")

# reason 文本 → 语义类别提示（category 字段缺失时兜底）
REASON_CATEGORY_HINTS = [
    ("【文字校对】", "用语优化"),
    ("【用语审校】", "用语优化"),
    ("【事实核验】", "事实核验"),
    ("【业务审核】", "逻辑优化"),
    ("【逻辑审校】", "逻辑优化"),
    ("【法规审校】", "法规合规"),
    ("【格式审校】", "格式优化"),
]


def resolve_role(c: dict) -> tuple[str, str]:
    """解析变更项的 (category, author)。优先 category 字段 → reason 提示 → 综合审校。

    M2 修复：author 检查使用 REVIEWER_MAP（全部 6 角色），不受 _ACTIVE_ROLES 截断影响。
    """
    category = c.get("category") or c.get("style", "内容优化")
    role_name = CATEGORY_ROLE_MAP.get(category)
    if not role_name:
        reason = c.get("reason", "") or ""
        for hint, cat in REASON_CATEGORY_HINTS:
            if hint in reason:
                category, role_name = cat, CATEGORY_ROLE_MAP[cat]
                break
    if not role_name:
        category, role_name = "内容优化", "综合审校员"
    author = get_author(role_name) if role_name in REVIEWER_MAP else "综合审校"
    return category, author


def inject_reviewer_comments(input_path: str | Path,
                             review_opinions: List[dict],
                             output_path: str | Path | None = None) -> Path:
    """
    将五角色审稿意见以不同作者批注嵌入文档。

    Args:
        input_path: 原文 .docx
        review_opinions: [{"para_index": 3, "role": "用语审校员", "text": "意见内容"}]
        output_path: 输出 .docx（默认 *_审稿版.docx）

    Returns:
        输出路径
    """
    suggestions = []
    for op in review_opinions:
        role = op.get("role", "综合审校员")
        suggestions.append(CommentSuggestion(
            para_index=op.get("para_index", 0),
            start_offset=0,
            end_offset=0,
            comment_text=op.get("text", ""),
            author=get_author(role),
            category=role,
        ))

    ann = GongwenAnnotator()
    result = ann.inject_comments(input_path, suggestions, output_path)
    # I11 修复：集成 persons.xml（w15:people），使 Word 中五角色批注按颜色区分
    _register_persons_xml(result)
    # 模块3.1（I3 修复）：补全批注基础设施三文件，Word 2019+ 批注可标记已完成/回复
    _register_comments_infrastructure(result, len(suggestions))
    return result


def _register_comments_infrastructure(doc_path: str | Path, comment_count: int) -> None:
    """模块3.1（I3 修复）：生成 commentsExtended.xml + commentsIds.xml + commentsExtensible.xml。

    这三个文件是 Word 2019+ 批注"标记为已完成 / 回复 / 批注线程"功能的配套部分。
    """
    p = Path(doc_path)
    if not p.exists():
        raise FileNotFoundError(p)
    from engine.utils.zip_utils import atomic_write_zip, read_zip_entries
    entries = read_zip_entries(p)
    _append_modern_comment_parts(entries)
    _register_comment_parts(entries, modern=True)
    atomic_write_zip(p, entries)


def _register_persons_xml(doc_path: str | Path) -> None:
    """将 persons.xml 写入文档并注册 Content-Type / 关系（I11 修复）。

    persons.xml 为各审校作者设定固定颜色，Word「审阅→显示批注→按审阅者」可区分五角色。
    """
    import lxml.etree as etree

    p = Path(doc_path)
    if not p.exists():
        raise FileNotFoundError(p)
    from engine.utils.zip_utils import atomic_write_zip, read_zip_entries
    entries = read_zip_entries(p)

    # A4 修复：色值唯一性检查（避免未来新增角色时色值重复）
    _colors = [cfg["color"] for cfg in REVIEWER_MAP.values()]
    assert len(set(_colors)) == len(_colors), f"REVIEWER_MAP 存在重复色值: {_colors}"

    authors = {cfg['author'] for cfg in REVIEWER_MAP.values()}
    authors.add("GongWen-Skill修订")
    comments = etree.fromstring(entries['word/comments.xml'])
    authors.update(
        comment.get(f'{{{W}}}author', '') for comment in comments.findall(f'{{{W}}}comment'))
    entries['word/people.xml'] = _merge_people_xml(entries.get('word/people.xml'), authors)
    _register_comment_parts(entries, people=True)
    atomic_write_zip(p, entries)

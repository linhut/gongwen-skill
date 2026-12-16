# -*- coding: utf-8 -*-
# (c) 2026 Jose AI (https://www.linhut.cn)
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""文档链接与仓库地址完整性：防止「正文被当成链接」「地址被写坏」回归。

只做静态扫描，不联网。规则只作用于会参与渲染的正文：
围栏代码块与行内代码里的示例不参与判定。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIP_PARTS = {"node_modules", ".git", ".research", ".workbuddy", "dist", "build",
              ".dist", ".pytest_cache", "__pycache__", "site-packages", "docs",
              ".market-pr"}

MD_LINK = re.compile(r"\[[^\]]*\]\((?P<dest>[^)]*)\)")
BAD_IN_DEST = re.compile(r"[)）,，;；、\s。！!？?]")
SWALLOWED = re.compile(r"https?://[^\s<>\"]*\),\s*[A-Za-z0-9/_.-]+")
INLINE_CODE = re.compile(r"`[^`]*`")
URL_BEFORE_FULLWIDTH = re.compile(r"https?://[^\s<>()\[\]`]*[）」，；、]")
# 写坏的仓库地址：缺 /gongwen-skill 而把 .cn 粘到用户名后，或仓库名后又粘域名后缀
BAD_REPO_URL = re.compile(
    r"(?:github\.com/linhut\.cn\b"
    r"|github\.com/linhut/gongwen-skill\.(?:cn|com|net|org)\b)"
)
HEADER_SUFFIXES = {".py", ".js", ".mjs", ".md", ".json", ".yml", ".yaml", ".toml", ".in", ".mdc"}


def _walk(suffixes: set[str]) -> list[Path]:
    """遍历仓库文件，进入目录前剪掉跳过项（rglob 会先走进去再过滤，慢几十倍）。"""
    found: list[Path] = []
    for current, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [name for name in dirnames if name not in SKIP_PARTS]
        for name in filenames:
            path = Path(current) / name
            if path.suffix.lower() in suffixes:
                found.append(path)
    return found


_MD_FILES: list[Path] | None = None


def _markdown_files() -> list[Path]:
    global _MD_FILES
    if _MD_FILES is None:
        _MD_FILES = _walk({".md"})
    return _MD_FILES


def _renderable_lines(path: Path):
    """产出 (行号, 去掉行内代码后的正文行)，跳过围栏代码块。"""
    in_fence = False
    text = path.read_text(encoding="utf-8", errors="replace")
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        yield lineno, INLINE_CODE.sub("", line)


def test_no_markdown_link_swallows_trailing_text():
    problems: list[str] = []
    for path in _markdown_files():
        for lineno, line in _renderable_lines(path):
            for match in MD_LINK.finditer(line):
                dest = match.group("dest").strip()
                if BAD_IN_DEST.search(dest):
                    problems.append(f"{path.relative_to(ROOT)}:{lineno} 链接目标含异常字符: {dest[:80]}")
            for match in SWALLOWED.finditer(line):
                problems.append(f"{path.relative_to(ROOT)}:{lineno} 网址吞并后文: {match.group(0)[:80]}")
    assert problems == [], "发现坏链接：\n" + "\n".join(problems)


def test_license_header_urls_are_not_glued_to_punctuation():
    """版权行里的官网地址必须干净（裸链或 <> 自动链接），不得粘连后续正文。"""
    bad: list[str] = []
    for path in _markdown_files():
        for lineno, line in _renderable_lines(path):
            for match in re.finditer(r"https?://www\.linhut\.cn[^\s<>()\[\]，。；、]*", line):
                if match.group(0) != "https://www.linhut.cn":
                    bad.append(f"{path.relative_to(ROOT)}:{lineno} {match.group(0)}")
    assert bad == [], "官网地址被污染：\n" + "\n".join(bad)


def test_urls_not_glued_to_fullwidth_punctuation():
    """正文网址后不得紧跟全角括号/逗号——链接化时会把后文吞进 URL。"""
    bad: list[str] = []
    for path in _markdown_files():
        for lineno, line in _renderable_lines(path):
            for match in URL_BEFORE_FULLWIDTH.finditer(line):
                bad.append(f"{path.relative_to(ROOT)}:{lineno} {match.group(0)[:100]}")
    assert bad == [], "网址后粘连全角标点：\n" + "\n".join(bad)


def test_repository_url_is_never_mangled():
    """全仓禁止出现写坏的仓库地址（版权头、清单、脚本注释都要干净）。"""
    bad: list[str] = []
    self_path = Path(__file__).resolve()
    for path in _walk(HEADER_SUFFIXES):
        if path.resolve() == self_path:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for lineno, line in enumerate(text.splitlines(), 1):
            for match in BAD_REPO_URL.finditer(INLINE_CODE.sub("", line)):
                bad.append(f"{path.relative_to(ROOT)}:{lineno} {match.group(0)}")
    assert bad == [], "仓库地址写法有误：\n" + "\n".join(bad)

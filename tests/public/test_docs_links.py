# -*- coding: utf-8 -*-
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the MIT License. See the LICENSE file for details.
"""文档链接完整性：防止「正文被当成链接目标」这类坏链回归。

典型坏形态（审计要求排查）：
    [Jose AI](https://www.linhut.cn),mit/   →  目标被吞入 ",mit/"
    https://www.linhut.cn), MIT             →  网址后粘连正文
只做静态扫描，不联网。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIP_PARTS = {"node_modules", ".git", ".research", ".workbuddy", "dist", "build",
              ".dist", ".pytest_cache", "__pycache__", "site-packages", "docs"}

MD_LINK = re.compile(r"\[[^\]]*\]\((?P<dest>[^)]*)\)")
# 链接目标里不该出现的字符：右括号、逗号、分号、空白、中文标点
BAD_IN_DEST = re.compile(r"[)）,，;；、\s。！!？?]")
# 括号后紧接逗号 + 路径片段，说明网址把后文吞了
SWALLOWED = re.compile(r"https?://[^\s<>\"]*\),\s*[A-Za-z0-9/_.-]+")


def _markdown_files() -> list[Path]:
    files = []
    for path in ROOT.rglob("*.md"):
        if any(part in SKIP_PARTS for part in path.relative_to(ROOT).parts):
            continue
        files.append(path)
    return files


def _iter_lines(path: Path):
    """跳过围栏代码块，避免把示例代码当正文。"""
    in_fence = False
    text = path.read_text(encoding="utf-8", errors="replace")
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if not in_fence:
            yield lineno, line


def test_no_markdown_link_swallows_trailing_text():
    problems: list[str] = []
    for path in _markdown_files():
        for lineno, line in _iter_lines(path):
            for match in MD_LINK.finditer(line):
                dest = match.group("dest").strip()
                if BAD_IN_DEST.search(dest):
                    problems.append(f"{path.relative_to(ROOT)}:{lineno} 链接目标含异常字符: {dest[:80]}")
            for match in SWALLOWED.finditer(line):
                problems.append(f"{path.relative_to(ROOT)}:{lineno} 网址吞并后文: {match.group(0)[:80]}")
    assert problems == [], "发现坏链接：\n" + "\n".join(problems)


def test_license_header_urls_are_not_glued_to_punctuation():
    """许可证头里的官网地址必须是干净的，不得粘连「），MIT」等后续正文。

    允许两种写法：裸链接 https://www.linhut.cn，或尖括号自动链接 <https://www.linhut.cn>。
    """
    bad: list[str] = []
    for path in _markdown_files():
        for lineno, line in _iter_lines(path):
            for match in re.finditer(r"https?://www\.linhut\.cn[^\s<>()\[\]，。；、]*", line):
                url = match.group(0)
                if url != "https://www.linhut.cn":
                    bad.append(f"{path.relative_to(ROOT)}:{lineno} {url}")
    assert bad == [], "官网地址被污染：\n" + "\n".join(bad)


# 行内代码里的 URL 不参与链接渲染，先剥离再判断
INLINE_CODE = re.compile(r"`[^`]*`")
URL_BEFORE_FULLWIDTH = re.compile(r"https?://[^\s<>()\[\]`]*[）」，；、]")


def test_urls_not_glued_to_fullwidth_punctuation():
    """正文里的网址后不得直接紧跟全角括号/逗号——链接化时会把后文吞进 URL。"""
    bad: list[str] = []
    for path in _markdown_files():
        for lineno, line in _iter_lines(path):
            stripped = INLINE_CODE.sub("", line)
            for match in URL_BEFORE_FULLWIDTH.finditer(stripped):
                bad.append(f"{path.relative_to(ROOT)}:{lineno} {match.group(0)[:100]}")
    assert bad == [], "网址后粘连全角标点：\n" + "\n".join(bad)

# -*- coding: utf-8 -*-
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""轻量诊断收集器（审计 P1-C：静默失败必须机器可读）。

背景：审计发现核心写路径有大量"降级不中断"的静默分支（打印 stderr 甚至
什么都不打）。人类用户能看到提示，但 Agent/脚本用 ``--json`` 调用时
**完全感知不到失败**——footer2 致命 bug 长期潜伏与此直接相关。

约定：
- 每个静默降级点调用 :func:`add`，带稳定 ``code`` 与人话 ``message``；
- CLI 各命令在 ``--json`` 输出末尾统一带 ``"warnings"`` 字段
  （无事件时为 ``null``，保持旧 payload 兼容——消费方按"存在才读"处理）；
- 非 ``--json`` 模式维持原有 stderr 提示，行为不变。

线程安全：CLI 为单线程场景，但用锁兜底，测试里并行调用也不会串。
"""
from __future__ import annotations

import threading
from typing import Any, Dict, List, Optional

_lock = threading.Lock()
_items: List[Dict[str, str]] = []

__all__ = ["add", "snapshot", "reset", "json_or_none"]


def add(code: str, message: str, **detail: str) -> None:
    """记录一条诊断事件。

    ``code`` 必须稳定（供调用方做程序化分支），``message`` 面向人。
    额外关键字参数拼进 ``detail`` 字符串（避免嵌套结构膨胀 payload）。
    """
    item: Dict[str, str] = {"code": code, "message": message}
    if detail:
        item["detail"] = "; ".join("%s=%s" % (k, v) for k, v in detail.items())
    with _lock:
        _items.append(item)


def snapshot() -> List[Dict[str, str]]:
    """返回已收集事件的浅拷贝（后续 add 不影响返回值）。"""
    with _lock:
        return list(_items)


def reset() -> None:
    """清空收集器。CLI 每个命令入口应调用一次，防止长驻进程串场。"""
    with _lock:
        _items.clear()


def json_or_none() -> Optional[List[Dict[str, str]]]:
    """供 ``--json`` payload 使用：无事件时返回 None（省字节、兼容旧消费方）。"""
    snap = snapshot()
    return snap or None

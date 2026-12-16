# This file is part of the Official Document AI Assistant.
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""
会话交接文档管理（Handoff）。

将长任务的上下文信息序列化为 JSON 存入 ~/.gongwen-skill/handoffs/，
供新会话 Agent 读取后无缝继续，避免跨会话上下文丢失。

设计要点（gongwen-skill-handoff-design.md）：
- 零依赖：不引入数据库、不依赖 LLM API
- 仓库安全：文档存于 APP_DATA_DIR（~/.gongwen-skill），git pull 更新 skill 不会覆盖
- Agent 友好：SKILL.md 中引导 Agent 在长会话结束前主动写入、新会话开始时读取

Schema 字段：
  schema_version / session_id / created_at / handoff_type /
  context / completed / blocked_on / next_steps / pitfalls /
  related_files / agent_hint
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

# P2-29 修复：复用 config.HANDOFF_DIR，消除路径定义重复
from engine.config import HANDOFF_DIR

_logger = logging.getLogger(__name__)

SCHEMA_VERSION = "1.0"

# 合法 handoff_type 取值
HANDOFF_TYPES = ("long_task", "batch", "interrupted")


@contextmanager
def _handoff_lock(path: Path):
    """用原子创建的锁文件串行化同名文档的读-合并-写。

    仅依赖本地文件系统的 O_EXCL 语义，Windows/POSIX 均可使用；进程异常
    退出遗留的锁超过 60 秒后可回收，正常等待超过 10 秒则明确失败。
    """
    lock_path = path.with_name(f".{path.name}.lock")
    deadline = time.monotonic() + 10
    while True:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            try:
                if time.time() - lock_path.stat().st_mtime > 60:
                    lock_path.unlink()
                    continue
            except (FileNotFoundError, OSError):
                pass
            if time.monotonic() >= deadline:
                raise TimeoutError(f"等待交接文档锁超时: {path.name}")
            time.sleep(0.01)
    try:
        try:
            os.write(fd, str(os.getpid()).encode("ascii"))
        finally:
            os.close(fd)
        yield
    finally:
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass


def _merge_keyed_list(old: list[dict], new: list[dict], key: str) -> list[dict]:
    """合并两个 dict 列表：按 key 字段去重（新值覆盖旧值），保持顺序（旧在前、新追加）。"""
    merged: list[dict] = []
    seen: set[str] = set()
    for item in old + new:
        k = item.get(key)
        if k is not None and k in seen:
            # 新值覆盖旧值：替换已存在条目
            for i, m in enumerate(merged):
                if m.get(key) == k:
                    merged[i] = item
                    break
            continue
        if k is not None:
            seen.add(k)
        merged.append(item)
    return merged


def write_handoff(
    session_id: str,
    context: dict,
    completed: list[dict],
    next_steps: list[dict],
    handoff_type: str = "long_task",
    blocked_on: list[dict] | None = None,
    pitfalls: list[dict] | None = None,
    related_files: list[dict] | None = None,
    agent_hint: str = "",
) -> Path:
    """写入交接文档，返回文件路径。

    Args:
        session_id: 唯一标识，如 '会议材料优化'
        context: 任务上下文（what_we_are_doing / doc_type / input_file / working_directory）
        completed: 已完成事项列表，每项 {"item", "evidence"}
        next_steps: 下一步计划列表，每项 {"action", "status", "depends_on"}
        handoff_type: long_task / batch / interrupted
        blocked_on: 卡住的问题列表，每项 {"issue", "severity", "detail"}
        pitfalls: 踩过的坑列表，每项 {"lesson", "reference"}
        related_files: 相关文件列表，每项 {"path", "role"}
        agent_hint: 写给新 Agent 的一句话引导
    """
    if handoff_type not in HANDOFF_TYPES:
        handoff_type = "long_task"
    # P3-23 修复：session_id 为空时拒绝写入（否则生成 "YYYY-MM-DD_.json" 无意义文件）
    if not session_id or not session_id.strip():
        raise ValueError("session_id 不能为空——交接文档需要可识别的任务标识")
    # 文件名：YYYY-MM-DD_简短描述.json
    date_prefix = datetime.now().strftime("%Y-%m-%d")
    safe_id = session_id.replace(" ", "_").replace("/", "-").replace("\\", "-")
    filename = f"{date_prefix}_{safe_id}.json"
    path = HANDOFF_DIR / filename

    # 锁内重新读取并合并，避免并发写者基于同一旧快照互相覆盖。
    with _handoff_lock(path):
        old_doc: dict | None = None
        if path.exists():
            try:
                old_doc = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                old_doc = None

        doc = {
            "schema_version": SCHEMA_VERSION,
            "session_id": session_id,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "handoff_type": handoff_type,
            "context": context,
            "completed": _merge_keyed_list(old_doc.get("completed", []) if old_doc else [], completed, "item"),
            "blocked_on": _merge_keyed_list(
                old_doc.get("blocked_on", []) if old_doc else [], blocked_on or [], "issue"),
            "next_steps": _merge_keyed_list(old_doc.get("next_steps", []) if old_doc else [], next_steps, "action"),
            "pitfalls": _merge_keyed_list(old_doc.get("pitfalls", []) if old_doc else [], pitfalls or [], "lesson"),
            "related_files": _merge_keyed_list(
                old_doc.get("related_files", []) if old_doc else [], related_files or [], "path"),
            "agent_hint": agent_hint or (old_doc.get("agent_hint", "") if old_doc else ""),
        }

        # 每次写入使用唯一临时文件，flush + fsync 后原子替换。
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=path.parent,
                    prefix=f".{path.name}.", suffix=".tmp", delete=False) as tmp:
                tmp_path = Path(tmp.name)
                json.dump(doc, tmp, ensure_ascii=False, indent=2)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp_path, path)
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink()
                except FileNotFoundError:
                    pass
    return path


def _sort_key(path: Path):
    """排序键：优先取文档内 created_at（P2-28 修复），解析失败回退文件 mtime。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("created_at", "")
    except Exception:
        return ""


def read_latest_handoff() -> dict | None:
    """读取最新的交接文档，若无则返回 None。"""
    # P2-28 修复：按文档内 created_at 排序（而非文件 mtime——文件时间不可靠）
    handoffs = sorted(HANDOFF_DIR.glob("*.json"), key=_sort_key)
    if not handoffs:
        return None
    try:
        return json.loads(handoffs[-1].read_text(encoding="utf-8"))
    except Exception:
        return None


def list_handoffs(limit: int = 50) -> list[dict]:
    """列出所有交接文档的摘要信息（按 created_at 倒序）。

    P3-17 修复：默认最多返回 50 条，避免交接文档过多时输出爆炸。
    """
    results = []
    for f in sorted(HANDOFF_DIR.glob("*.json"), key=_sort_key, reverse=True):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            results.append({
                "session_id": data.get("session_id", "?"),
                "created_at": data.get("created_at", "?"),
                "handoff_type": data.get("handoff_type", "?"),
                "file": str(f),
            })
        except Exception as e:
            _logger.warning(f"交接文档解析失败: {e}")
        if len(results) >= limit:
            break
    return results


def summarize_handoff(doc: dict | None) -> str:
    """将交接文档渲染为 Agent/用户可读的 Markdown 摘要。"""
    if not doc:
        return "无交接文档"
    lines = [
        f"# 交接文档：{doc.get('session_id', '?')}",
        f"- 创建时间：{doc.get('created_at', '?')}",
        f"- 类型：{doc.get('handoff_type', '?')}",
        "",
        "## 我们在做什么",
        doc.get('context', {}).get('what_we_are_doing', '（未填写）'),
    ]
    if doc.get('context', {}).get('doc_type'):
        lines.append(f"- 文档类型：{doc['context']['doc_type']}")
    if doc.get('context', {}).get('input_file'):
        lines.append(f"- 输入文件：{doc['context']['input_file']}")
    if doc.get('context', {}).get('working_directory'):
        lines.append(f"- 工作目录：{doc['context']['working_directory']}")

    lines.append("")
    lines.append("## 已完成")
    for item in doc.get('completed', []):
        lines.append(f"- {item.get('item', '?')}（{item.get('evidence', '')}）")

    if doc.get('blocked_on'):
        lines.append("")
        lines.append("## 卡在哪")
        for b in doc['blocked_on']:
            lines.append(f"- [{b.get('severity', '?')}] {b.get('issue', '?')}：{b.get('detail', '')}")

    lines.append("")
    lines.append("## 下一步计划")
    for s in doc.get('next_steps', []):
        lines.append(f"- [{s.get('status', '?')}] {s.get('action', '?')}")

    if doc.get('pitfalls'):
        lines.append("")
        lines.append("## 踩过的坑（不要再踩）")
        for p in doc['pitfalls']:
            lines.append(f"- {p.get('lesson', '?')}（{p.get('reference', '')}）")

    # P3-16 修复：渲染 related_files（相关文件路径与角色）
    if doc.get('related_files'):
        lines.append("")
        lines.append("## 相关文件")
        for f in doc['related_files']:
            lines.append(f"- {f.get('path', '?')}（{f.get('role', '')}）")

    if doc.get('agent_hint'):
        lines.append("")
        lines.append(f"## Agent 提示\n{doc['agent_hint']}")

    return "\n".join(lines)

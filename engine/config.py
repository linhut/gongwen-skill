# -*- coding: utf-8 -*-
#
# 公文文档格式化 Skill —— 独立引擎配置
#
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
#
# 本文件为独立发行版专用配置，替代原项目中依赖 PyInstaller / Electron /
# SQLite 的 backend/config.py。它只解析路径，不引入任何数据库或桌面端耦合，
# 使规则引擎可在任意环境下独立运行。
"""
路径解析（可移植）：

  BASE_DIR      —— 仓库根目录（rules/official 所在处），只读资源
  APP_DATA_DIR  —— 可写运行时数据（日志、用户/自定义规则）

可写目录默认位于用户主目录下的 ``~/.gongwen-skill``，可用环境变量
``GONGWEN_DATA_DIR`` 覆盖。这样无论从何处克隆、以何身份运行，
自定义规则与日志都能落到一个稳定、可写的位置。
"""
import shutil
import atexit
import logging
import os
import stat
import tempfile
from pathlib import Path

# ---------------------------------------------------------------------------
#  BASE_DIR：仓库根目录（engine/ 的上一级），只读资源
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
#  APP_DATA_DIR：可写运行时数据目录
# ---------------------------------------------------------------------------
_env_data = os.environ.get("GONGWEN_DATA_DIR")
if _env_data:
    # S15 修复：环境变量路径校验——必须为绝对路径，拒绝空串/相对路径/含非法字符
    if not _env_data.strip():
        _log = __import__('logging').getLogger(__name__)
        _log.warning("GONGWEN_DATA_DIR 为空，回退默认目录")
        APP_DATA_DIR = Path.home() / ".gongwen-skill"
    elif not Path(_env_data).is_absolute():
        import logging as _logging
        _logging.getLogger(__name__).warning(
            f"GONGWEN_DATA_DIR 必须为绝对路径: {_env_data!r}，回退默认目录")
        APP_DATA_DIR = Path.home() / ".gongwen-skill"
    else:
        _data_path = Path(_env_data).expanduser()
        # SEC-1 修复：拒绝符号链接目录（防路径替换攻击——恶意符号链接指向敏感目录时
        # 写入规则/交接文档可能被重定向）
        if _data_path.is_symlink():
            import logging as _logging
            _logging.getLogger(__name__).warning(
                f"GONGWEN_DATA_DIR 是符号链接，出于安全考虑拒绝: {_env_data!r}，回退默认目录")
            APP_DATA_DIR = Path.home() / ".gongwen-skill"
        else:
            APP_DATA_DIR = _data_path.resolve()
else:
    APP_DATA_DIR = Path.home() / ".gongwen-skill"

# ---------------------------------------------------------------------------
#  只读规则目录（随仓库分发）
# ---------------------------------------------------------------------------
RULES_DIR = BASE_DIR / "rules" / "official"

# ---------------------------------------------------------------------------
#  可写规则目录（三层优先级：official < custom < user）
# ---------------------------------------------------------------------------
CUSTOM_RULES_DIR = APP_DATA_DIR / "custom_rules"
USER_RULES_DIR = APP_DATA_DIR / "user_rules"

LOG_DIR = APP_DATA_DIR / "logs"
HANDOFF_DIR = APP_DATA_DIR / "handoffs"   # 会话交接文档目录（跨会话上下文传递）

# ---------------------------------------------------------------------------
#  自动创建可写目录
# ---------------------------------------------------------------------------

_log = logging.getLogger(__name__)

for _d in (APP_DATA_DIR, CUSTOM_RULES_DIR, USER_RULES_DIR, LOG_DIR, HANDOFF_DIR):
    try:
        _d.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        _log.warning("无法创建目录 %s: %s，功能将自动降级", _d, exc)


def _is_link_or_junction(path: Path) -> bool:
    """识别符号链接及 Windows 联接点/其他重解析点。"""
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(path, "is_junction", None)
        if is_junction is not None and is_junction():
            return True
        attrs = getattr(path.lstat(), "st_file_attributes", 0)
        reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        return bool(reparse and attrs & reparse)
    except FileNotFoundError:
        return False


def _create_process_tmp_dir() -> Path:
    """在共享根目录下创建仅供当前进程使用的临时目录。"""
    tmp_root = APP_DATA_DIR / "tmp"
    if _is_link_or_junction(tmp_root):
        raise RuntimeError(f"拒绝使用符号链接或 junction 临时目录: {tmp_root}")
    tmp_root.mkdir(parents=True, exist_ok=True)
    # mkdir 后再次检查，避免已存在路径或目录替换被静默跟随。
    if _is_link_or_junction(tmp_root):
        raise RuntimeError(f"拒绝使用符号链接或 junction 临时目录: {tmp_root}")
    return Path(tempfile.mkdtemp(prefix=f"process-{os.getpid()}-", dir=tmp_root))


TMP_DIR = _create_process_tmp_dir()


# ---------------------------------------------------------------------------
#  进程退出时自动清理临时目录（替代旧 engine/tmp.py 的 register_cleanup）
# ---------------------------------------------------------------------------


def _cleanup_tmp_dir() -> None:
    """仅删除本进程独占目录，绝不遍历共享 tmp 根目录。"""
    if _is_link_or_junction(TMP_DIR):
        _log.warning("临时目录已被替换为链接，拒绝递归清理: %s", TMP_DIR)
        return
    try:
        shutil.rmtree(TMP_DIR)
    except FileNotFoundError:
        pass
    except OSError as exc:
        _log.warning("清理本进程临时目录失败 %s: %s", TMP_DIR, exc)


atexit.register(_cleanup_tmp_dir)

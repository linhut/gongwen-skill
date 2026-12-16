# This file is part of the Official Document AI Assistant.
# (c) 2026 Jose AI (https://www.linhut.cn)
# https://github.com/linhut/gongwen-skill
# Licensed under the PolyForm Noncommercial License 1.0.0. See the LICENSE file for details.
"""
Logging configuration for the application.

日志文件写入 APP_DATA_DIR/logs/，由 config.py 统一管理路径。
使用 RotatingFileHandler 防止日志文件无限增长。
"""
import logging
import sys
from logging.handlers import RotatingFileHandler

from engine.config import APP_DATA_DIR


def setup_logger(name: str = "official_doc_ai", level: int = logging.INFO) -> logging.Logger:
    """Create and configure a logger instance."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(level)

    fmt = logging.Formatter(
        "[%(asctime)s] %(levelname)s %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler —— 输出到 stderr 避免污染 stdout（影响 --json / 管道输出）
    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(fmt)
    logger.addHandler(console)

    # File handler — 使用 RotatingFileHandler 防止日志文件无限增长
    try:
        log_dir = APP_DATA_DIR / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_dir / "app.log",
            maxBytes=10 * 1024 * 1024,  # 10MB
            backupCount=5,  # 保留5个备份
            encoding="utf-8"
        )
        file_handler.setFormatter(fmt)
        logger.addHandler(file_handler)
    except (OSError, ValueError) as exc:
        # HOME/数据目录只读不应阻断业务；已安装的 stderr handler 继续工作。
        logger.warning("日志文件不可用，已降级为仅 stderr 输出: %s", exc)

    return logger


logger = setup_logger()

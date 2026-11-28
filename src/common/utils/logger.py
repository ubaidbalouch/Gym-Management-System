"""Application-wide logging to a rotating file in ``logs/app.log``."""

import logging
from logging.handlers import RotatingFileHandler
import os
from typing import Optional

from src.common.database.db_connection import app_data_dir

_LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
_configured = False


def setup_logging(log_dir: Optional[str] = None, level: int = logging.INFO) -> str:
    """Configure root logging once and return the log file path.

    Falls back to console-only logging if the log folder cannot be created.
    """
    global _configured
    log_dir = log_dir or os.path.join(app_data_dir(), "logs")
    log_path = os.path.join(log_dir, "app.log")
    if _configured:
        return log_path

    root = logging.getLogger()
    root.setLevel(level)
    try:
        os.makedirs(log_dir, exist_ok=True)
        handler: logging.Handler = RotatingFileHandler(
            log_path, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
    except OSError:
        handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(_LOG_FORMAT))
    root.addHandler(handler)
    _configured = True
    return log_path

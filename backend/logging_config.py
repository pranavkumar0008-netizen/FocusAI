"""Structured, privacy-safe application logging for FocusAI."""

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path

from database_path import app_data_directory


LOG_FILENAME = "focusai.log"
MAX_LOG_BYTES = 5 * 1024 * 1024
BACKUP_COUNT = 3
LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def _resolve_log_level(environ=None):
    settings = os.environ if environ is None else environ
    level_name = str(settings.get("FOCUSAI_LOG_LEVEL", "INFO")).strip().upper()
    return getattr(logging, level_name, logging.INFO)


def configure_logging(logger_name="focusai", log_dir=None, environ=None):
    """Configure a rotating file + console logger without duplicate handlers."""
    logger = logging.getLogger(logger_name)
    logger.setLevel(_resolve_log_level(environ))
    logger.propagate = False

    if logger.handlers:
        return logger

    formatter = logging.Formatter(LOG_FORMAT)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    target_dir = Path(log_dir) if log_dir is not None else (app_data_directory() / "logs")
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            target_dir / LOG_FILENAME,
            maxBytes=MAX_LOG_BYTES,
            backupCount=BACKUP_COUNT,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        # Keep console logging active if the log directory is not writable.
        logger.warning("Could not initialize file logging at %s.", target_dir)

    return logger

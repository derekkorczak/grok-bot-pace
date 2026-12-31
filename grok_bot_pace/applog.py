"""Rotating file log for the tray app.

The app runs under pythonw, which has no console, so without this any traceback
or stderr output is lost. The log lives at %LOCALAPPDATA%\\GrokBotPace\\app.log
(1 MB x 3 backups). Tokens are never written here.
"""

from __future__ import annotations

import logging
import logging.handlers
import sys
import threading
from pathlib import Path

LOG_NAME = "grok_bot_pace"
MAX_BYTES = 1_000_000
BACKUP_COUNT = 3

_configured = False


def log_path() -> Path:
    from grok_bot_pace.auth import app_data_dir

    return app_data_dir() / "app.log"


def get_logger() -> logging.Logger:
    return logging.getLogger(LOG_NAME)


def setup_logging(path: Path | None = None) -> logging.Logger:
    """Attach a rotating file handler and hooks that record uncaught exceptions."""
    global _configured
    logger = get_logger()
    if _configured:
        return logger
    try:
        target = path or log_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = logging.handlers.RotatingFileHandler(
            target, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8"
        )
    except Exception:
        handler = logging.NullHandler()
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s [%(threadName)s] %(message)s")
    )
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    previous_hook = sys.excepthook

    def excepthook(exc_type, exc, tb) -> None:
        if not issubclass(exc_type, (KeyboardInterrupt, SystemExit)):
            logger.critical("Uncaught exception", exc_info=(exc_type, exc, tb))
        previous_hook(exc_type, exc, tb)

    sys.excepthook = excepthook

    previous_thread_hook = threading.excepthook

    def thread_excepthook(args) -> None:
        if args.exc_type is not SystemExit:
            logger.error(
                "Uncaught exception in thread %s",
                getattr(args.thread, "name", "?"),
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
            )
        previous_thread_hook(args)

    threading.excepthook = thread_excepthook
    _configured = True
    return logger


def install_tk_exception_logging(root) -> None:
    """Log exceptions raised inside Tk callbacks (after(), button commands, events)."""
    logger = get_logger()

    def report(exc_type, exc, tb) -> None:
        logger.error("Exception in Tk callback", exc_info=(exc_type, exc, tb))

    root.report_callback_exception = report

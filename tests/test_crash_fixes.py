"""Regression tests for the crash-after-a-while fix and the crash log."""

from __future__ import annotations

import ast
import logging
import sys
import threading
from pathlib import Path

import pytest

from grok_bot_pace import applog, icons

PACKAGE = Path(icons.__file__).resolve().parent


def _function(path: Path, name: str) -> ast.FunctionDef:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name} not found in {path.name}")


def _assigned_attributes(func: ast.FunctionDef) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(func):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Attribute):
                    found.add(ast.unparse(target))
    return found


def test_image_to_hicon_declares_pointer_sized_gdi_handles() -> None:
    """DeleteObject without argtypes treats HBITMAPs as 32-bit ints and raises
    OverflowError for handles above 0x7FFFFFFF, leaking GDI objects."""
    func = _function(PACKAGE / "icons.py", "image_to_hicon")
    assigned = _assigned_attributes(func)
    assert "gdi32.DeleteObject.argtypes" in assigned
    assert "gdi32.CreateBitmap.restype" in assigned


def test_image_to_hicon_frees_bitmaps_even_on_error() -> None:
    func = _function(PACKAGE / "icons.py", "image_to_hicon")
    tries = [n for n in ast.walk(func) if isinstance(n, ast.Try) and n.finalbody]
    freed_in_finally = any(
        isinstance(call, ast.Call) and ast.unparse(call.func) == "gdi32.DeleteObject"
        for t in tries
        for stmt in t.finalbody
        for call in ast.walk(stmt)
    )
    assert freed_in_finally


def test_destroy_icon_declares_handle_type() -> None:
    source = (PACKAGE / "app.py").read_text(encoding="utf-8")
    assert "destroy_icon.argtypes" in source
    assert "ctypes.windll.user32.DestroyIcon(old)" not in source


def test_background_threads_do_not_call_tk_directly() -> None:
    """Tray callbacks and worker threads must hand UI work to the main thread via the queue."""
    tree = ast.parse((PACKAGE / "app.py").read_text(encoding="utf-8"))
    offenders = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "self.root.after":
            if node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == 0:
                offenders.append(node.lineno)
    assert offenders == []


@pytest.fixture
def fresh_logging():
    logger = applog.get_logger()
    old_handlers = list(logger.handlers)
    old_sys = sys.excepthook
    old_thread = threading.excepthook
    logger.handlers.clear()
    applog._configured = False
    yield logger
    for h in logger.handlers:
        h.close()
    logger.handlers[:] = old_handlers
    sys.excepthook = old_sys
    threading.excepthook = old_thread
    applog._configured = False


def test_log_file_rotates(tmp_path: Path, fresh_logging) -> None:
    path = tmp_path / "app.log"
    logger = applog.setup_logging(path)
    for i in range(12000):
        logger.info("line %d %s", i, "x" * 400)
    for h in logger.handlers:
        h.flush()
    assert path.exists()
    rotated = sorted(p.name for p in tmp_path.glob("app.log*"))
    assert rotated == ["app.log", "app.log.1", "app.log.2", "app.log.3"]
    assert path.stat().st_size <= applog.MAX_BYTES + 1000


def test_thread_exception_is_logged(tmp_path: Path, fresh_logging) -> None:
    path = tmp_path / "app.log"
    applog.setup_logging(path)

    def boom() -> None:
        raise RuntimeError("worker exploded")

    t = threading.Thread(target=boom, name="worker")
    t.start()
    t.join()
    for h in fresh_logging.handlers:
        h.flush()
    text = path.read_text(encoding="utf-8")
    assert "worker exploded" in text
    assert "Uncaught exception in thread worker" in text


def test_tk_callback_exception_is_logged(tmp_path: Path, fresh_logging) -> None:
    path = tmp_path / "app.log"
    applog.setup_logging(path)

    class FakeRoot:
        pass

    root = FakeRoot()
    applog.install_tk_exception_logging(root)
    try:
        raise ValueError("bad callback")
    except ValueError:
        root.report_callback_exception(*sys.exc_info())
    for h in fresh_logging.handlers:
        h.flush()
    assert "bad callback" in path.read_text(encoding="utf-8")

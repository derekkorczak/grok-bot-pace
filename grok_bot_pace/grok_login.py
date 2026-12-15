"""Start the Grok CLI sign-in from the app, so nobody has to type `grok login`."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from grok_bot_pace.supergrok import grok_home

LOGIN_TIMEOUT_SECONDS = 300
_NEEDS_LOGIN_MARKERS = ("run grok login", "grok session expired", "no grok login")
_CREATE_NO_WINDOW = 0x08000000

CLI_NOT_FOUND = "Grok CLI not found. Install it, or run grok login in a terminal."


def needs_login(message: str | None) -> bool:
    """True when a usage error means the saved Grok login is missing or expired."""
    if not message:
        return False
    text = message.lower()
    return any(marker in text for marker in _NEEDS_LOGIN_MARKERS)


def find_grok_cli() -> Path | None:
    """Locate grok.exe even when it is not on PATH (the installer puts it in ~/.grok/bin)."""
    override = os.environ.get("GROK_CLI")
    if override and Path(override).is_file():
        return Path(override)
    found = shutil.which("grok")
    if found:
        return Path(found)
    name = "grok.exe" if sys.platform == "win32" else "grok"
    candidate = grok_home() / "bin" / name
    return candidate if candidate.is_file() else None


def login_command(cli: Path) -> list[str]:
    return [str(cli), "login", "--oauth"]


def run_login(
    cli: Path,
    timeout: float = LOGIN_TIMEOUT_SECONDS,
    popen: Callable[..., subprocess.Popen] = subprocess.Popen,
) -> tuple[bool, str]:
    """Run `grok login --oauth` with no console window and wait for it to finish.

    The CLI opens the browser itself. Its output is never captured or shown, because it
    can contain sign-in codes or tokens. Returns (ok, message).
    """
    flags = _CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        proc = popen(
            login_command(cli),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
    except OSError:
        return False, "Could not start the Grok CLI. Run grok login in a terminal."
    try:
        code = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        return False, "Grok sign-in timed out. Try Sign in to Grok again."
    if code == 0:
        return True, "Signed in to Grok."
    return False, "Grok sign-in did not finish. Try Sign in to Grok again."


def start_login_async(on_done: Callable[[bool, str], None]) -> None:
    """Run the sign-in on a worker thread and report the result to on_done (worker thread)."""

    def work() -> None:
        cli = find_grok_cli()
        if cli is None:
            on_done(False, CLI_NOT_FOUND)
            return
        on_done(*run_login(cli))

    threading.Thread(target=work, daemon=True).start()

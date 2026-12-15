import subprocess
from pathlib import Path

from grok_bot_pace import grok_login


class FakeProc:
    def __init__(self, code: int = 0, hang: bool = False) -> None:
        self.code = code
        self.hang = hang
        self.killed = False

    def wait(self, timeout=None) -> int:
        if self.hang:
            raise subprocess.TimeoutExpired("grok", timeout)
        return self.code

    def kill(self) -> None:
        self.killed = True


def test_needs_login_matches_expired_messages() -> None:
    assert grok_login.needs_login("Grok session expired. Run grok login, then refresh.")
    assert grok_login.needs_login("No Grok login found. Run grok login, then refresh.")
    assert grok_login.needs_login("Grok auth.json has no session token. Run grok login.")
    assert not grok_login.needs_login("HTTP 500 from billing")
    assert not grok_login.needs_login(None)


def test_find_cli_prefers_override_then_path_then_grok_home(tmp_path: Path, monkeypatch) -> None:
    home = tmp_path / ".grok"
    (home / "bin").mkdir(parents=True)
    exe = home / "bin" / ("grok.exe" if grok_login.sys.platform == "win32" else "grok")
    exe.write_text("x")
    monkeypatch.setenv("GROK_HOME", str(home))
    monkeypatch.delenv("GROK_CLI", raising=False)
    monkeypatch.setattr(grok_login.shutil, "which", lambda _name: None)
    assert grok_login.find_grok_cli() == exe

    on_path = tmp_path / "elsewhere" / "grok"
    monkeypatch.setattr(grok_login.shutil, "which", lambda _name: str(on_path))
    assert grok_login.find_grok_cli() == on_path

    custom = tmp_path / "custom-grok"
    custom.write_text("x")
    monkeypatch.setenv("GROK_CLI", str(custom))
    assert grok_login.find_grok_cli() == custom


def test_find_cli_missing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("GROK_HOME", str(tmp_path / "none"))
    monkeypatch.delenv("GROK_CLI", raising=False)
    monkeypatch.setattr(grok_login.shutil, "which", lambda _name: None)
    assert grok_login.find_grok_cli() is None


def test_run_login_success_hides_output_and_uses_oauth() -> None:
    seen = {}

    def fake_popen(cmd, **kwargs):
        seen["cmd"] = cmd
        seen["kwargs"] = kwargs
        return FakeProc(0)

    ok, message = grok_login.run_login(Path("grok.exe"), popen=fake_popen)
    assert ok and "Signed in" in message
    assert seen["cmd"] == ["grok.exe", "login", "--oauth"]
    assert seen["kwargs"]["stdout"] == subprocess.DEVNULL
    assert seen["kwargs"]["stderr"] == subprocess.DEVNULL
    assert seen["kwargs"]["stdin"] == subprocess.DEVNULL


def test_run_login_failure_exit_code() -> None:
    ok, message = grok_login.run_login(Path("grok"), popen=lambda *a, **k: FakeProc(1))
    assert not ok and "did not finish" in message


def test_run_login_timeout_kills_process() -> None:
    proc = FakeProc(hang=True)
    ok, message = grok_login.run_login(Path("grok"), timeout=1, popen=lambda *a, **k: proc)
    assert not ok and "timed out" in message
    assert proc.killed


def test_run_login_cannot_start() -> None:
    def boom(*_a, **_k):
        raise OSError("nope")

    ok, message = grok_login.run_login(Path("grok"), popen=boom)
    assert not ok and "Could not start" in message


def test_start_login_async_reports_missing_cli(monkeypatch) -> None:
    import threading

    monkeypatch.setattr(grok_login, "find_grok_cli", lambda: None)
    done = threading.Event()
    result = []

    def on_done(ok, message):
        result.append((ok, message))
        done.set()

    grok_login.start_login_async(on_done)
    assert done.wait(5)
    assert result == [(False, grok_login.CLI_NOT_FOUND)]

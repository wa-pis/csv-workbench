"""Installation isolation, terminal transport, and failure-report contracts."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_terminal_install.py"


@pytest.fixture
def smoke():
    spec = importlib.util.spec_from_file_location("terminal_install_smoke", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "name", ["PySide6-Essentials", "pyside6_addons", "shiboken6", "PyQt6", "QtPy"]
)
def test_installation_rejects_qt_distributions(smoke, name):
    with pytest.raises(smoke.SmokeFailure, match="Qt distributions installed"):
        smoke.check_distributions([{"name": name, "version": "1", "editable": False}])


def test_installation_rejects_editable_package_and_source_path(smoke, tmp_path):
    with pytest.raises(smoke.SmokeFailure, match="Editable installation"):
        smoke.check_distributions([{"name": "csv-workbench", "editable": True}])
    library = tmp_path / "venv/lib/site-packages"
    smoke.require_installed_path(library / "csv_workbench/__init__.py", library)
    with pytest.raises(smoke.SmokeFailure, match="outside target site-packages"):
        smoke.require_installed_path(tmp_path / "checkout/src/csv_workbench/__init__.py", library)


def test_target_installation_cannot_hide_pty_helper_dependency(smoke):
    with pytest.raises(smoke.SmokeFailure, match="must not be installed in the target"):
        smoke.check_distributions([{"name": "pywinpty", "version": "3.1.2"}])


def test_import_guard_blocks_submodules_but_allows_terminal_backend(smoke):
    guard = smoke.BlockQt()
    for name in ("PySide6.QtCore", "shiboken6", "PyQt6.QtWidgets"):
        with pytest.raises(smoke.SmokeFailure, match="attempted to import Qt"):
            guard.find_spec(name)
    assert guard.find_spec("csv_workbench.terminal_ui") is None


def test_children_cannot_inherit_source_or_terminal_backend_overrides(smoke, monkeypatch):
    for key in (
        "PYTHONPATH",
        "PYTHONHOME",
        "VIRTUAL_ENV",
        "PYTHONSTARTUP",
        "PYWINPTY_BACKEND",
        "PYWINPTY_BLOCK",
    ):
        monkeypatch.setenv(key, "untrusted-override")
    env = smoke.clean_environment()
    assert not any(
        key in env
        for key in (
            "PYTHONPATH",
            "PYTHONHOME",
            "VIRTUAL_ENV",
            "PYTHONSTARTUP",
            "PYWINPTY_BACKEND",
            "PYWINPTY_BLOCK",
        )
    )
    assert env["PYTHONNOUSERSITE"] == "1"
    assert env["TERM"] == "xterm-256color"


@pytest.mark.parametrize("wheel_count", [0, 2])
def test_installation_rejects_ambiguous_wheel_directory_before_creating_env(
    smoke, tmp_path, wheel_count
):
    wheels = tmp_path / "dist"
    wheels.mkdir()
    for index in range(wheel_count):
        (wheels / f"csv_workbench-0.2.{index}-py3-none-any.whl").touch()
    environment = tmp_path / "target"
    with pytest.raises(smoke.SmokeFailure, match="exactly one"):
        smoke.create_installation(wheels, environment)
    assert not environment.exists()


def test_installation_never_replaces_existing_environment(smoke, tmp_path, monkeypatch):
    (tmp_path / "csv_workbench-0.2.1-py3-none-any.whl").touch()
    target = tmp_path / "existing"
    target.mkdir()
    sentinel = target / "user-file"
    sentinel.write_text("preserve", encoding="utf-8")
    monkeypatch.setattr(smoke.subprocess, "run", lambda *a, **k: pytest.fail("must not run uv"))
    with pytest.raises(smoke.SmokeFailure, match="Refusing to overwrite"):
        smoke.create_installation(tmp_path, target)
    assert sentinel.read_text(encoding="utf-8") == "preserve"


def test_target_json_process_is_isolated_and_unicode_safe(smoke, tmp_path, monkeypatch):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, '{"value":"ёж"}', "")

    monkeypatch.setattr(smoke.subprocess, "run", run)
    assert smoke.run_target("python", SCRIPT, "inspect", tmp_path, {}) == {"value": "ёж"}
    command, kwargs = calls[0]
    assert command[1:4] == ["-X", "utf8", "-I"]
    assert command[-2:] == ["--worker", "inspect"]
    assert kwargs["cwd"] == tmp_path
    assert kwargs["encoding"] == "utf-8" and kwargs["timeout"] > 0


@pytest.mark.parametrize("exit_code,stdout,stderr", [(1, "", "worker failed"), (0, "not JSON", "")])
def test_worker_failure_is_not_reported_as_success(
    smoke, tmp_path, monkeypatch, exit_code, stdout, stderr
):
    monkeypatch.setattr(
        smoke.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, exit_code, stdout, stderr),
    )
    with pytest.raises(smoke.SmokeFailure):
        smoke.run_target("python", SCRIPT, "inspect", tmp_path, {})


@pytest.mark.parametrize("traceback", [False, True])
def test_installed_desktop_entry_has_friendly_missing_extra_in_terminal_install(
    smoke, tmp_path, monkeypatch, traceback
):
    desktop = tmp_path / ("csv-workbench.exe" if os.name == "nt" else "csv-workbench")
    desktop.touch()
    output = "Install same project or wheel with the 'desktop' extra; use csv-workbench-tui."
    if traceback:
        output += "\nTraceback (most recent call last)"
    monkeypatch.setattr(
        smoke.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 1, "", output),
    )
    if traceback:
        with pytest.raises(smoke.SmokeFailure, match="Desktop without Qt"):
            smoke.check_desktop_without_qt(tmp_path / "console", tmp_path, {})
    else:
        result = smoke.check_desktop_without_qt(tmp_path / "console", tmp_path, {})
        assert result["exit_code"] == 1 and result["traceback"] is False


def test_native_evidence_requires_observed_marker_and_real_both_handles(smoke, tmp_path):
    evidence_file = tmp_path / "evidence.json"
    evidence_file.write_text(
        json.dumps(
            {"stdin_isatty": True, "stdout_isatty": True, "terminal_module": "ёж/terminal.py"}
        ),
        encoding="utf-8",
    )
    evidence = smoke.parse_native_evidence(smoke.NATIVE_PREFIX + "ready", evidence_file)
    assert evidence["terminal_module"] == "ёж/terminal.py"
    with pytest.raises(smoke.SmokeFailure, match="Missing real terminal"):
        smoke.parse_native_evidence("TUI title only", evidence_file)
    evidence_file.write_text('{"stdin_isatty":true,"stdout_isatty":false}', encoding="utf-8")
    with pytest.raises(smoke.SmokeFailure, match="real input/output terminal"):
        smoke.parse_native_evidence(smoke.NATIVE_PREFIX + "ready", evidence_file)


def test_terminal_output_wait_handles_fragmented_ansi_and_bounds_capture(smoke, monkeypatch):
    chunks = iter(("\x1b[31mPre", "view\x1b[0m ready"))
    terminal = SimpleNamespace(read=lambda: next(chunks), poll=lambda: None)
    assert smoke.wait_terminal(terminal, "Preview ready") == "Preview ready"
    monkeypatch.setattr(smoke, "OUTPUT_LIMIT", 8)
    with pytest.raises(smoke.SmokeFailure, match="bounded capture"):
        smoke.wait_terminal(SimpleNamespace(read=lambda: "0123456789", poll=lambda: None), "ready")


def test_terminal_exit_before_expected_marker_is_failure(smoke):
    terminal = SimpleNamespace(read=lambda: "crashed", poll=lambda: 1)
    with pytest.raises(smoke.SmokeFailure, match="exited before"):
        smoke.wait_terminal(terminal, "Preview ready")


def test_terminal_check_always_releases_transport_on_failure(smoke, tmp_path, monkeypatch):
    closed = []
    terminal = SimpleNamespace(
        read=lambda: "crashed", poll=lambda: 1, close=lambda: closed.append(True)
    )
    monkeypatch.setattr(smoke, "PosixTerminal", lambda *a: terminal)
    monkeypatch.setattr(smoke, "WindowsTerminal", lambda *a: terminal)
    with pytest.raises(smoke.SmokeFailure, match="exited before"):
        smoke.check_terminal("python", SCRIPT, "console", tmp_path, {})
    assert closed == [True]


def test_failed_smoke_writes_parseable_report_without_claiming_success(smoke, tmp_path):
    report_file = tmp_path / "reports/failure.json"
    assert (
        smoke.main(["--python", str(tmp_path / "missing-python"), "--report", str(report_file)])
        == 1
    )
    report = json.loads(report_file.read_text(encoding="utf-8"))
    assert report["status"] == "failed" and "not found" in report["error"]
    assert "terminal" not in report
    assert not report_file.with_suffix(".json.tmp").exists()


def test_conpty_transport_preserves_argv_and_split_unicode(smoke, monkeypatch, tmp_path):
    data = iter((b"\xd1", b"\x91\xd0\xb6"))
    closed = []
    process = SimpleNamespace(
        fileobj=SimpleNamespace(
            settimeout=lambda seconds: None,
            recv=lambda size: next(data),
            close=lambda: closed.append("socket"),
        ),
        _server=SimpleNamespace(close=lambda: closed.append("server")),
        isalive=lambda: False,
        exitstatus=0,
    )
    calls = []
    winpty = SimpleNamespace(
        Backend=SimpleNamespace(ConPTY=0),
        PtyProcess=SimpleNamespace(spawn=lambda *a, **k: calls.append((a, k)) or process),
    )
    monkeypatch.setitem(sys.modules, "winpty", winpty)
    command = [r"C:\Program Files\Python\python.exe", "-I", "script with spaces.py"]
    terminal = smoke.WindowsTerminal(command, tmp_path, {"PYWINPTY_BACKEND": "1"})
    assert calls[0][0][0] == command
    assert calls[0][1]["backend"] == 0
    assert calls[0][1]["env"]["PYWINPTY_BACKEND"] == "0"
    assert terminal.read() == ""
    assert terminal.read() == "ёж"
    assert terminal.poll() == 0
    terminal.close()
    assert closed == ["socket", "server"]


@pytest.mark.parametrize("kill_fails", [False, True])
def test_conpty_failure_cleanup_kills_entire_child_tree_and_closes_sockets(
    smoke, monkeypatch, kill_fails
):
    actions = []
    process = SimpleNamespace(
        pid=12345,
        isalive=lambda: True,
        terminate=lambda **kwargs: actions.append("fallback"),
        fileobj=SimpleNamespace(close=lambda: actions.append("socket")),
        _server=SimpleNamespace(close=lambda: actions.append("server")),
    )

    def run(command, **kwargs):
        assert command == ["taskkill", "/PID", "12345", "/T", "/F"]
        assert kwargs["timeout"] == 10 and kwargs["check"] is False
        actions.append("tree")
        if kill_fails:
            raise subprocess.TimeoutExpired(command, 10)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(smoke.subprocess, "run", run)
    terminal = smoke.WindowsTerminal.__new__(smoke.WindowsTerminal)
    terminal.process = process
    terminal.close()
    assert actions == ["tree", *(["fallback"] if kill_fails else []), "socket", "server"]
    assert process.closed


def test_conpty_initialization_failure_also_releases_spawned_child(smoke, monkeypatch, tmp_path):
    process = SimpleNamespace(
        fileobj=SimpleNamespace(settimeout=lambda seconds: (_ for _ in ()).throw(OSError("socket")))
    )
    winpty = SimpleNamespace(
        Backend=SimpleNamespace(ConPTY=0), PtyProcess=SimpleNamespace(spawn=lambda *a, **k: process)
    )
    monkeypatch.setitem(sys.modules, "winpty", winpty)
    closed = []
    monkeypatch.setattr(smoke.WindowsTerminal, "close", lambda self: closed.append(self.process))
    with pytest.raises(OSError, match="socket"):
        smoke.WindowsTerminal(["python"], tmp_path, {})
    assert closed == [process]


@pytest.mark.skipif(os.name == "nt", reason="POSIX PTY transport; Windows uses native ConPTY in CI")
def test_posix_transport_has_real_tty_and_graceful_exit(smoke, tmp_path):
    code = (
        "import os,sys; print('HANDLES',sys.stdin.isatty(),sys.stdout.isatty(),flush=True); "
        "sys.stdin.readline(); print('DONE',flush=True)"
    )
    terminal = smoke.PosixTerminal(
        [sys.executable, "-I", "-c", code], tmp_path, smoke.clean_environment()
    )
    try:
        assert "HANDLES True True" in smoke.wait_terminal(terminal, "HANDLES True True")
        terminal.write("quit\n")
        assert "DONE" in smoke.wait_terminal(terminal, "DONE")
        terminal.process.wait(timeout=5)
        assert terminal.poll() == 0
    finally:
        terminal.close()


@pytest.mark.skipif(os.name == "nt", reason="POSIX cleanup; Windows transport is exercised in CI")
def test_posix_transport_reaps_child_when_cancelled(smoke, tmp_path):
    terminal = smoke.PosixTerminal(
        [sys.executable, "-I", "-c", "import time; time.sleep(60)"],
        tmp_path,
        smoke.clean_environment(),
    )
    process = terminal.process
    terminal.close()
    assert process.poll() is not None

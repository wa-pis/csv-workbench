"""Exercise an installed ``csv-workbench[tui]`` wheel without a desktop stack.

Run this helper with the development Python, passing a *different*, fresh venv
containing only the wheel and its tui dependencies. Windows needs pywinpty in
the helper environment, never in the installation being checked.
"""

from __future__ import annotations

import argparse
import asyncio
import codecs
import csv
import errno
import importlib.abc
import importlib.metadata
import importlib.util
import json
import os
import re
import subprocess
import sys
import sysconfig
import tempfile
import time
from pathlib import Path

QT_ROOTS = ("PySide6", "shiboken6", "PyQt5", "PyQt6", "qtpy")
REPORT_SCHEMA = 1
TIMEOUT = 90
OUTPUT_LIMIT = 2 * 1024 * 1024
NATIVE_PREFIX = "CSV_TUI_NATIVE_READY="
ANSI = re.compile(r"\x1b(?:\][^\x07]*(?:\x07|\x1b\\)|\[[0-?]*[ -/]*[@-~]|[()][A-Z0-9]|.)")


class SmokeFailure(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise SmokeFailure(message)


def clean_environment():
    env = dict(os.environ)
    for key in (
        "PYTHONPATH",
        "PYTHONHOME",
        "VIRTUAL_ENV",
        "PYTHONSTARTUP",
        "PYWINPTY_BACKEND",
        "PYWINPTY_BLOCK",
    ):
        env.pop(key, None)
    env.update(PYTHONNOUSERSITE="1", TERM="xterm-256color", COLUMNS="120", LINES="40")
    return env


def normalized_name(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def check_distributions(distributions):
    """Reject Qt and an editable/source installation, including normalized names."""
    forbidden = []
    for item in distributions:
        name = normalized_name(item["name"])
        if name.startswith(("pyside", "pyqt", "shiboken")) or name == "qtpy":
            forbidden.append(item["name"])
        require(name != "pywinpty", "PTY helper pywinpty must not be installed in the target venv")
        require(not item.get("editable"), f"Editable installation: {item['name']}")
    require(not forbidden, f"Qt distributions installed: {', '.join(sorted(forbidden))}")


def require_installed_path(module_path, library_path):
    path, library = Path(module_path).resolve(), Path(library_path).resolve()
    require(
        path.is_relative_to(library), f"Package was imported outside target site-packages: {path}"
    )


class BlockQt(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".", 1)[0] in QT_ROOTS:
            raise SmokeFailure(f"Terminal attempted to import Qt: {fullname}")


def inspect_installation():
    require(
        sys.prefix != sys.base_prefix, "Target Python must belong to a fresh virtual environment"
    )
    distributions = []
    for distribution in importlib.metadata.distributions():
        direct = distribution.read_text("direct_url.json")
        editable = bool(direct and json.loads(direct).get("dir_info", {}).get("editable"))
        distributions.append(
            {
                "name": distribution.metadata["Name"],
                "version": distribution.version,
                "editable": editable,
            }
        )
    check_distributions(distributions)
    for root in QT_ROOTS:
        require(importlib.util.find_spec(root) is None, f"Qt module available: {root}")
    sys.meta_path.insert(0, BlockQt())
    import csv_workbench

    require_installed_path(csv_workbench.__file__, sysconfig.get_path("purelib"))
    return {
        "python": sys.executable,
        "prefix": sys.prefix,
        "package_path": csv_workbench.__file__,
        "version": csv_workbench.__version__,
        "distributions": sorted(distributions, key=lambda item: item["name"].lower()),
        "qt_import_guard": True,
    }


def write_fixture(path, delimiter=",", rows=405):
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=delimiter, quoting=csv.QUOTE_NOTNULL)
        writer.writerow(("id", "value", "bucket"))
        for index in range(rows):
            value = (None, "", "NULL")[index] if index < 3 else f"ёж-{index:06d}"
            writer.writerow((f"{index:06d}", value, "keep" if index % 2 == 0 else "drop"))


async def exercise_headless(directory):
    """Use the installed Textual app and backend; no isatty or app mocks."""
    sys.meta_path.insert(0, BlockQt())
    from csv_workbench.core import Cancellation, CsvFormat, Selection, iter_csv_rows, utf8_source
    from csv_workbench.terminal_ui import CsvTerminalApp, FormatDialog

    def read_rows(path, fmt):
        cancel = Cancellation()
        with utf8_source(path, cancel, fmt) as source:
            return tuple(iter_csv_rows(source, ("id", "value", "bucket"), cancel, fmt))

    results = []
    for extension, delimiter in (("csv", ","), ("tsv", "\t")):
        source = directory / f"installed [table].{extension}"
        write_fixture(source, delimiter)
        original = source.read_bytes()
        app = CsvTerminalApp(initial_path=source)
        async with app.run_test(size=(120, 40)) as pilot:
            await app.wait_idle()
            await pilot.pause()
            require(isinstance(app.screen, FormatDialog), "Format preview did not open")
            require(app.preview.fmt.delimiter == delimiter, "Delimiter detection failed")
            await pilot.click("#confirm-format")
            await app.wait_idle()
            await pilot.pause()
            require(app.total == 405, "Full CSV count is incorrect")
            require(
                tuple(row[1] for row in app.page.rows[:3]) == (None, "", "NULL"),
                "NULL / empty / literal NULL were changed",
            )
            await app.navigate_to(199, 1)
            await app.wait_idle()
            await pilot.press("down")
            await app.wait_idle()
            require(app.cursor_row == 200 and app.page.offset == 200, "Buffer navigation failed")
            await pilot.press("ctrl+end")
            await app.wait_idle()
            require(app.cursor_row == 404, "End-of-file navigation failed")
            await app.apply_selection(
                Selection(filters=(("bucket", "keep"),), sort_column="id", descending=True)
            )
            await app.wait_idle()
            require(
                app.total == 203 and app.page.rows[0][0] == "000404",
                "Whole-file filter/sort failed",
            )
            await app.edit_cells((0, 1), (("installed edit ёж",),))
            await app.wait_idle()
            require(app.dirty and app.page.rows[0][1] == "installed edit ёж", "Cell edit failed")
            await app.action_undo()
            await app.wait_idle()
            require(not app.dirty and app.page.rows[0][1] == "ёж-000404", "Undo failed")
            await app.action_redo()
            await app.wait_idle()
            require(app.dirty and app.page.rows[0][1] == "installed edit ёж", "Redo failed")
            await app.fill_cells((0, 1), (1, 1), "range value")
            await app.wait_idle()
            require(app.page.rows[1][1] == "range value", "Range edit failed")
            await app.action_undo()
            await app.wait_idle()
            require(
                app.page.rows[0][1] == "installed edit ёж" and app.page.rows[1][1] == "ёж-000402",
                "Range Undo was not atomic",
            )
            await app.find_text("000000", new_search=True)
            await app.wait_idle()
            require(app.cursor_row == 202, "Search missed an unloaded row")
            exported = directory / f"selection-{extension}.csv"
            await app.export_current(exported, CsvFormat())
            await app.wait_idle()
            export_rows = read_rows(exported, CsvFormat())
            require(
                len(export_rows) == 203 and export_rows[0][1] == "installed edit ёж",
                "Export omitted unloaded selection rows or edits",
            )
            saved = directory / f"saved.{extension}"
            await app.save_current(saved)
            await app.wait_idle()
            saved_rows = read_rows(saved, CsvFormat(delimiter))
            require(
                len(saved_rows) == 405
                and saved_rows[404][1] == "installed edit ёж"
                and saved_rows[1][1] == "",
                "Save As did not preserve the entire CSV",
            )
            require(
                not app.dirty and source.read_bytes() == original,
                "Save As modified the source or remained dirty",
            )
            document = app.document
            await app.open_file(source)
            require(app.job is not None, "Loading did not schedule a cancellable job")
            await app.cancel_operation()
            await app.wait_idle()
            require(
                app.document is document and app.message == "Operation cancelled",
                "Cancelled loading replaced the current document",
            )
            await app.navigate_to(0, 0)
            await app.wait_idle()
            require(
                app.cursor_row == 0 and app.page.rows[0][0] == "000404",
                "Navigation failed after cancellation",
            )
            await pilot.press("ctrl+q")
        require(
            app.document is None and app._history is None and not app._jobs,
            "Shutdown retained document, history, or jobs",
        )
        results.append(
            {
                "format": extension,
                "records": 405,
                "selection_records": 203,
                "preview": True,
                "navigation": True,
                "filter_sort": True,
                "cell_range_edit": True,
                "undo_redo": True,
                "full_save": True,
                "full_selection_export": True,
                "unloaded_search": True,
                "cancel_queued_load": True,
                "shutdown_cleanup": True,
            }
        )
    require(
        not any(name.split(".", 1)[0] in QT_ROOTS for name in sys.modules),
        "Qt was imported during terminal operations",
    )
    return results


def target_command(python, script, mode):
    return [str(python), "-X", "utf8", "-I", str(script), "--worker", mode]


def run_target(python, script, mode, cwd, env):
    result = subprocess.run(
        target_command(python, script, mode),
        check=False,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=TIMEOUT,
    )
    require(
        result.returncode == 0,
        f"Target {mode} failed ({result.returncode}): {result.stderr[-8000:]}",
    )
    try:
        return json.loads(result.stdout)
    except ValueError as error:
        raise SmokeFailure(
            f"Target {mode} returned invalid JSON: {result.stdout[-2000:]}"
        ) from error


def console_path(python):
    return Path(python).parent / (
        "csv-workbench-tui.exe" if os.name == "nt" else "csv-workbench-tui"
    )


def create_installation(wheel_directory, environment):
    wheel_directory, environment = Path(wheel_directory).resolve(), Path(environment).absolute()
    wheels = tuple(wheel_directory.glob("csv_workbench-*.whl"))
    require(len(wheels) == 1, f"Expected exactly one csv_workbench wheel, found {len(wheels)}")
    require(
        not environment.exists(), f"Refusing to overwrite an existing environment: {environment}"
    )
    subprocess.run(
        ["uv", "venv", "--python", sys.executable, "--no-project", str(environment)],
        check=True,
        timeout=60,
    )
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run(
        ["uv", "pip", "install", "--python", str(python), f"{wheels[0]}[tui]"],
        check=True,
        timeout=300,
    )
    return python, wheels[0].name


def native_worker():
    """Record real inherited handles, then run the installed console entry point."""
    from csv_workbench import terminal

    require_installed_path(terminal.__file__, sysconfig.get_path("purelib"))
    evidence = {
        "stdin_isatty": sys.stdin.isatty(),
        "stdout_isatty": sys.stdout.isatty(),
        "terminal_module": terminal.__file__,
    }
    require(evidence["stdin_isatty"] and evidence["stdout_isatty"], "Native worker has no terminal")
    if os.name == "nt":
        import ctypes
        import msvcrt
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        get_mode = kernel.GetConsoleMode
        get_mode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        get_mode.restype = wintypes.BOOL
        evidence["console_modes"] = []
        for stream in (sys.stdin, sys.stdout):
            mode = wintypes.DWORD()
            require(
                get_mode(msvcrt.get_osfhandle(stream.fileno()), ctypes.byref(mode)),
                "ConPTY worker does not have native Windows console handles",
            )
            evidence["console_modes"].append(mode.value)
    write_report(Path.cwd() / "native-handles.json", evidence)
    print(NATIVE_PREFIX + "ready", flush=True)
    command = [str(console_path(sys.executable)), str(Path.cwd() / "native-terminal.csv")]
    if os.name != "nt":
        os.execv(command[0], command)
    return subprocess.call(command)


def check_console(console, version, cwd, env):
    results = []
    for args, expected_exit, marker in (
        (["--help"], 0, "usage: csv-workbench-tui"),
        (["--version"], 0, f"csv-workbench-tui {version}"),
        ([], 2, "interactive terminal (TTY)"),
    ):
        result = subprocess.run(
            [str(console), *args],
            check=False,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=15,
        )
        output = result.stdout + result.stderr
        require(
            result.returncode == expected_exit and marker in output,
            f"Console {args!r}: exit {result.returncode}, output {output[-2000:]!r}",
        )
        results.append({"arguments": args, "exit_code": result.returncode, "expected_text": marker})
    return results


def check_desktop_without_qt(console, cwd, env):
    desktop = console.with_name("csv-workbench.exe" if os.name == "nt" else "csv-workbench")
    require(desktop.is_file(), f"Installed desktop entry point not found: {desktop}")
    result = subprocess.run(
        [str(desktop)],
        check=False,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
    )
    output = result.stdout + result.stderr
    require(
        result.returncode == 1
        and "same project or wheel" in output
        and "'desktop' extra" in output
        and "csv-workbench-tui" in output
        and "Traceback" not in output,
        f"Desktop without Qt: exit {result.returncode}, output {output[-2000:]!r}",
    )
    return {
        "entry_point": str(desktop),
        "exit_code": 1,
        "optional_desktop_instruction": True,
        "traceback": False,
    }


class PosixTerminal:
    def __init__(self, command, cwd, env):
        import fcntl
        import pty
        import struct
        import termios

        master, slave = pty.openpty()
        self.master = master
        self.process = None
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        try:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
            self.process = subprocess.Popen(
                command,
                cwd=cwd,
                env=env,
                stdin=slave,
                stdout=slave,
                stderr=slave,
                start_new_session=True,
            )
        except BaseException:
            os.close(master)
            raise
        finally:
            os.close(slave)

    def read(self):
        import select

        if not select.select([self.master], [], [], 0.1)[0]:
            return ""
        try:
            return self.decoder.decode(os.read(self.master, 65536))
        except OSError as error:
            if error.errno == errno.EIO:
                return ""
            raise

    def write(self, data):
        os.write(self.master, data.encode("utf-8"))

    def poll(self):
        return self.process.poll()

    def close(self):
        try:
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait(timeout=10)
        finally:
            os.close(self.master)


class WindowsTerminal:
    def __init__(self, command, cwd, env):
        from winpty import Backend, PtyProcess

        env = dict(env, PYWINPTY_BACKEND="0")
        self.process = PtyProcess.spawn(
            command, cwd=str(cwd), env=env, dimensions=(40, 120), backend=Backend.ConPTY
        )
        try:
            self.process.fileobj.settimeout(0.1)
            self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        except BaseException:
            self.close()
            raise

    def read(self):
        try:
            return self.decoder.decode(self.process.fileobj.recv(65536))
        except (EOFError, TimeoutError):
            return ""

    def write(self, data):
        self.process.write(data)

    def poll(self):
        return None if self.process.isalive() else self.process.exitstatus

    def close(self):
        # PtyProcess.isalive sets closed=True itself. Close socket resources
        # explicitly even if the child has already exited.
        try:
            if self.process.isalive():
                # The native worker owns a console-script child on Windows.
                # Terminate the entire tree if the TUI failed to quit normally.
                try:
                    result = subprocess.run(
                        ["taskkill", "/PID", str(self.process.pid), "/T", "/F"],
                        check=False,
                        capture_output=True,
                        timeout=10,
                    )
                    if result.returncode and self.process.isalive():
                        self.process.terminate(force=True)
                except (OSError, subprocess.TimeoutExpired):
                    self.process.terminate(force=True)
        finally:
            try:
                self.process.fileobj.close()
            finally:
                self.process._server.close()
                self.process.closed = True


def wait_terminal(terminal, marker, *, timeout=30):
    deadline, chunks, size = time.monotonic() + timeout, [], 0
    while time.monotonic() < deadline:
        chunk = terminal.read()
        chunks.append(chunk)
        size += len(chunk)
        require(size <= OUTPUT_LIMIT, "Terminal output exceeded its bounded capture")
        output = ANSI.sub("", "".join(chunks))
        if marker in output:
            return output
        require(terminal.poll() is None, f"Terminal exited before {marker!r}: {output[-3000:]!r}")
        if not chunk:
            time.sleep(0.01)
    raise SmokeFailure(f"Terminal timed out waiting for {marker!r}: {output[-3000:]!r}")


def parse_native_evidence(output, evidence_file):
    require(NATIVE_PREFIX + "ready" in output, "Missing real terminal handle evidence")
    evidence = json.loads(Path(evidence_file).read_text(encoding="utf-8"))
    require(
        evidence.get("stdin_isatty") is True and evidence.get("stdout_isatty") is True,
        "Native child did not inherit a real input/output terminal",
    )
    return evidence


def check_terminal(python, script, console, cwd, env):
    source = cwd / "native-terminal.csv"
    write_fixture(source)
    original = source.read_bytes()
    backend = "windows-conpty" if os.name == "nt" else "posix-pty"
    terminal = (WindowsTerminal if os.name == "nt" else PosixTerminal)(
        target_command(python, script, "native"), cwd, env
    )
    try:
        initial = wait_terminal(terminal, "Preview ready")
        evidence = parse_native_evidence(initial, cwd / "native-handles.json")
        # Reverse focus: File path -> field scroll container -> Cancel -> Open.
        terminal.write("\x1b[Z\x1b[Z\x1b[Z\r")
        wait_terminal(terminal, "405 records")
        terminal.write("\x1b[1;5F")  # The xterm Ctrl+End sequence, parsed by Textual.
        wait_terminal(terminal, "000404")
        terminal.write("\x1b[1;5H")
        wait_terminal(terminal, "000000")
        terminal.write("\x11")  # Ctrl+Q, normal application shutdown.
        deadline = time.monotonic() + 15
        while terminal.poll() is None and time.monotonic() < deadline:
            terminal.read()
            time.sleep(0.01)
        require(terminal.poll() == 0, f"Terminal Quit failed: {terminal.poll()}")
        require(source.read_bytes() == original, "Terminal navigation modified the CSV")
        return {
            "backend": backend,
            "installed_console_script": str(console),
            "native_handles": evidence,
            "format_preview": True,
            "confirmed_open_by_keyboard": True,
            "ctrl_end": True,
            "ctrl_home": True,
            "ctrl_q_exit_code": 0,
        }
    finally:
        terminal.close()


def write_report(path, report):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    install = parser.add_mutually_exclusive_group()
    install.add_argument("--python", type=Path, help="Fresh wheel[tui] environment's Python")
    install.add_argument(
        "--wheel-dir", type=Path, help="Directory with exactly one wheel to install"
    )
    parser.add_argument("--environment", type=Path, help="New virtual environment for --wheel-dir")
    parser.add_argument("--report", type=Path)
    parser.add_argument(
        "--worker", choices=("inspect", "headless", "native"), help=argparse.SUPPRESS
    )
    args = parser.parse_args(argv)
    if args.worker:
        if args.worker == "native":
            return native_worker()
        result = (
            inspect_installation()
            if args.worker == "inspect"
            else asyncio.run(exercise_headless(Path.cwd()))
        )
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if not (args.python or args.wheel_dir) or not args.report:
        parser.error("--python or --wheel-dir, plus --report, are required")
    if bool(args.wheel_dir) != bool(args.environment):
        parser.error("--wheel-dir requires --environment (and vice versa)")
    report = {
        "schema_version": REPORT_SCHEMA,
        "status": "failed",
        "platform": sys.platform,
        "architecture": __import__("platform").machine(),
        "helper_python": sys.executable,
    }
    try:
        if os.name == "nt":
            report["helper_pywinpty_version"] = importlib.metadata.version("pywinpty")
        if args.wheel_dir:
            python, report["wheel"] = create_installation(args.wheel_dir, args.environment)
        else:
            python = args.python.absolute()
        script = Path(__file__).resolve()
        require(python.is_file(), f"Target Python not found: {python}")
        with tempfile.TemporaryDirectory(prefix="csv-installed-tui-") as temporary:
            cwd, env = Path(temporary), clean_environment()
            report["isolated_cwd"] = str(cwd)
            report["isolated_python"] = True
            report["installation"] = run_target(python, script, "inspect", cwd, env)
            console = console_path(python)
            require(console.is_file(), f"Installed console entry point not found: {console}")
            report["console"] = check_console(console, report["installation"]["version"], cwd, env)
            report["desktop_without_qt"] = check_desktop_without_qt(console, cwd, env)
            report["headless"] = run_target(python, script, "headless", cwd, env)
            report["terminal"] = check_terminal(python, script, console, cwd, env)
        report["status"] = "passed"
    except Exception as error:  # noqa: BLE001 - always preserve a failed CI report
        report["error"] = f"{type(error).__name__}: {error}"
    write_report(args.report, report)
    print(
        json.dumps(
            {
                "status": report["status"],
                "report": str(args.report),
                **({"error": report["error"]} if "error" in report else {}),
            }
        )
    )
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())

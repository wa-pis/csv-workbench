import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from csv_workbench import __version__, terminal


def test_noninteractive_launch_does_not_import_either_ui(monkeypatch, capsys):
    monkeypatch.setattr(terminal.sys, "stdin", SimpleNamespace(isatty=lambda: False))
    monkeypatch.setattr(terminal.sys, "stdout", SimpleNamespace(isatty=lambda: True))
    assert terminal.main(["a.csv"]) == 2
    assert "interactive terminal" in capsys.readouterr().err


@pytest.mark.parametrize("tty_input,tty_output", [(False, True), (True, False), (False, False)])
def test_requires_both_terminal_streams(monkeypatch, capsys, tty_input, tty_output):
    monkeypatch.setattr(terminal.sys, "stdin", SimpleNamespace(isatty=lambda: tty_input))
    monkeypatch.setattr(terminal.sys, "stdout", SimpleNamespace(isatty=lambda: tty_output))
    assert terminal.main([]) == 2
    assert "TTY" in capsys.readouterr().err


@pytest.mark.parametrize("path", [None, "space and ёж.csv"])
def test_interactive_entry_forwards_optional_path_without_resolving_it(monkeypatch, path):
    calls = []

    class App:
        def __init__(self, *, initial_path):
            calls.append(initial_path)

        def run(self):
            calls.append("run")

    fake_ui = ModuleType("csv_workbench.terminal_ui")
    fake_ui.CsvTerminalApp = App
    monkeypatch.setitem(sys.modules, fake_ui.__name__, fake_ui)
    monkeypatch.setattr(terminal, "find_spec", lambda name: object())
    monkeypatch.setattr(terminal.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(terminal.sys, "stdout", SimpleNamespace(isatty=lambda: True))
    assert terminal.main([] if path is None else [path]) == 0
    assert calls == [None if path is None else Path(path), "run"]


BLOCK_QT = """
import importlib.abc
import sys
class BlockQt(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        forbidden = ('PySide6', 'shiboken6', 'csv_workbench.main', 'csv_workbench.ui',
                     'csv_workbench.presets', 'csv_workbench.sql_history', 'csv_workbench.recovery')
        if any(fullname == item or fullname.startswith(item + '.') for item in forbidden):
            raise AssertionError('Terminal path imported ' + fullname)
sys.meta_path.insert(0, BlockQt())
"""


@pytest.mark.parametrize("option", ["--help", "--version"])
def test_help_and_version_without_tty_or_ui_dependencies(option):
    script = (
        BLOCK_QT
        + """
class BlockTextual(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'textual' or fullname.startswith('textual.'):
            raise AssertionError('Help imported Textual')
sys.meta_path.insert(0, BlockTextual())
from csv_workbench.terminal import main
raise SystemExit(main(sys.argv[1:]))
"""
    )
    result = subprocess.run(
        [sys.executable, "-c", script, option], check=False, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert ("CSV/TSV" if option == "--help" else __version__) in result.stdout


def test_missing_textual_has_installation_instruction_without_traceback():
    script = (
        BLOCK_QT
        + """
class TTY:
    def __init__(self, stream):
        self.stream = stream
    def isatty(self):
        return True
    def __getattr__(self, name):
        return getattr(self.stream, name)
class MissingTextual(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in {'textual', 'rich'} or fullname.startswith(('textual.', 'rich.')):
            raise ModuleNotFoundError('No module named ' + fullname, name=fullname)
sys.meta_path.insert(0, MissingTextual())
sys.stdin = TTY(sys.stdin)
sys.stdout = TTY(sys.stdout)
from csv_workbench.terminal import main
raise SystemExit(main([]))
"""
    )
    result = subprocess.run(
        [sys.executable, "-c", script], check=False, capture_output=True, text=True
    )
    assert result.returncode == 1, result.stderr
    assert "uv run --extra tui" in result.stderr
    assert "same project or wheel" in result.stderr
    assert "python -m pip install '.[tui]'" in result.stderr
    assert "Traceback" not in result.stderr


def test_real_terminal_module_imports_without_qt():
    pytest.importorskip("textual", reason="Real terminal UI requires the tui extra")
    script = (
        BLOCK_QT
        + """
import json
from csv_workbench.terminal_ui import CsvTerminalApp
from csv_workbench import terminal
class TTY:
    def __init__(self, stream):
        self.stream = stream
    def isatty(self):
        return True
    def __getattr__(self, name):
        return getattr(self.stream, name)
ran = []
CsvTerminalApp.run = lambda self: ran.append(str(self.initial_path))
terminal.sys.stdin = TTY(sys.stdin)
terminal.sys.stdout = TTY(sys.stdout)
result = terminal.main(['sample.csv'])
sys.__stdout__.write(json.dumps([result, ran]))
"""
    )
    result = subprocess.run(
        [sys.executable, "-c", script], check=False, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [0, ["sample.csv"]]


def test_real_headless_open_and_buffer_navigation_without_qt(tmp_path):
    pytest.importorskip("textual", reason="Real terminal UI requires the tui extra")
    source = tmp_path / "ёж[table].tsv"
    source.write_text(
        'id\tvalue\n000000\t\n000001\t""\n000002\tNULL\n'
        + "".join(f"{index:06}\tёж{index}\n" for index in range(3, 405)),
        encoding="utf-8",
    )
    original = source.read_bytes()
    script = (
        BLOCK_QT
        + """
import asyncio
import json
from pathlib import Path
from csv_workbench.terminal_ui import CsvTerminalApp, FormatDialog

async def scenario():
    app = CsvTerminalApp(initial_path=Path(sys.argv[1]))
    async with app.run_test(size=(110, 45)) as pilot:
        await app.wait_idle()
        await pilot.pause()
        assert isinstance(app.screen, FormatDialog)
        assert app.preview.fmt.delimiter == '\\t'
        await pilot.click('#confirm-format')
        await app.wait_idle()
        await pilot.pause()
        assert app.total == 405
        assert app.page.rows[:3] == (('000000', None), ('000001', ''), ('000002', 'NULL'))
        await app.navigate_to(199)
        await pilot.press('down')
        await app.wait_idle()
        await pilot.pause()
        assert app.cursor_row == 200 and app.page.offset == 200
        assert app.page.rows[0][0] == '000200'
        await pilot.press('ctrl+end')
        await app.wait_idle()
        await pilot.pause()
        assert app.cursor_row == 404
        assert app.page.rows[-1][0] == '000404'
        total, last = app.total, app.page.rows[-1][0]
        await pilot.press('ctrl+q')
    assert not app._tasks and not app.busy
    assert not any(name == 'PySide6' or name.startswith('PySide6.') for name in sys.modules)
    print(json.dumps({'total': total, 'last': last, 'qt_imported': False}))

asyncio.run(scenario())
"""
    )
    result = subprocess.run(
        [sys.executable, "-c", script, str(source)],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"total": 405, "last": "000404", "qt_imported": False}
    assert source.read_bytes() == original

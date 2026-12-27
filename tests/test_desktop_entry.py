"""Dependency and launcher checks that also run in a Qt-free installation."""

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement

from csv_workbench import main

ROOT = Path(__file__).resolve().parents[1]
QT_PACKAGES = {"pyside6", "pyside6-essentials", "pyside6-addons", "shiboken6"}


@pytest.mark.parametrize("platform", ["win32", "linux", "darwin"])
def test_optional_runtime_dependencies_keep_terminal_install_free_from_qt(platform):
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    environment = {"sys_platform": platform}

    def active_names(requirements):
        return {
            requirement.name.lower()
            for value in requirements
            if (requirement := Requirement(value)).marker is None
            or requirement.marker.evaluate(environment)
        }

    base = active_names(project["dependencies"])
    tui = active_names(project["optional-dependencies"]["tui"])
    desktop = active_names(project["optional-dependencies"]["desktop"])
    assert base == {"charset-normalizer", "duckdb", "polars"}
    assert tui == {"textual"}
    assert not (base | tui) & QT_PACKAGES
    assert desktop & QT_PACKAGES
    assert "pyside6-essentials" in desktop
    if platform == "darwin":
        requirements = [Requirement(value) for value in project["optional-dependencies"]["desktop"]]
        assert {
            (requirement.name.lower(), str(requirement.specifier))
            for requirement in requirements
            if requirement.marker.evaluate(environment)
        } == {("pyside6-essentials", "==6.12.1"), ("shiboken6", "==6.12.1")}


@pytest.mark.parametrize("platform", ["win32", "linux", "darwin"])
def test_locked_terminal_dependency_closure_excludes_qt_and_test_only_pty(platform):
    packages = tomllib.loads((ROOT / "uv.lock").read_text())["package"]
    project = next(package for package in packages if package["name"] == "csv-workbench")
    seeds = project["dependencies"] + project["optional-dependencies"]["tui"]
    dependencies = {}
    for package in packages:
        dependencies.setdefault(package["name"], []).extend(package.get("dependencies", []))
    pending = list(seeds)
    installed = set()
    while pending:
        dependency = pending.pop()
        marker = dependency.get("marker")
        if marker and not Requirement(f"placeholder; {marker}").marker.evaluate(
            {"sys_platform": platform}
        ):
            continue
        name = dependency["name"]
        if name not in installed:
            installed.add(name)
            pending.extend(dependencies[name])
    assert {"textual", "duckdb", "polars"} <= installed
    assert not installed & (QT_PACKAGES | {"pywinpty"})
    assert project["optional-dependencies"]["desktop"]


@pytest.mark.parametrize("missing", ["none", "exception"])
def test_missing_desktop_extra_returns_instruction_before_diagnostics(monkeypatch, capsys, missing):
    def find_spec(name):
        assert name == "PySide6"
        if missing == "exception":
            raise ModuleNotFoundError("No module named 'PySide6'", name="PySide6")

    def unexpected_call(*args):
        pytest.fail("Missing desktop extra must not initialize diagnostics or Qt")

    monkeypatch.setattr(main, "find_spec", find_spec)
    monkeypatch.setattr(main, "start_diagnostics", unexpected_call)
    monkeypatch.setattr(main, "_run", unexpected_call)
    assert main.main() == 1
    output = capsys.readouterr()
    assert not output.out
    assert "same project or wheel" in output.err
    assert "python -m pip install '.[desktop]'" in output.err
    assert "uv run --extra desktop csv-workbench" in output.err
    assert "csv-workbench-tui" in output.err
    assert "Traceback" not in output.err


def test_missing_desktop_extra_is_friendly_for_python_module_launch():
    script = """
import importlib.abc
import importlib.util
import runpy
import sys

class BlockDesktop(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith(('PySide6', 'shiboken6', 'csv_workbench.ui', 'csv_workbench.core')):
            raise AssertionError('Missing-extra launcher imported ' + fullname)

sys.meta_path.insert(0, BlockDesktop())
original_find_spec = importlib.util.find_spec
importlib.util.find_spec = lambda name: None if name == 'PySide6' else original_find_spec(name)
runpy.run_module('csv_workbench.main', run_name='__main__')
"""
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=20, check=False
    )
    assert result.returncode == 1
    assert "python -m pip install '.[desktop]'" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize(
    "arguments,mode",
    [
        ([], "normal"),
        (["--smoke-test"], "smoke"),
        (["--accessibility-smoke-test"], "accessibility-smoke"),
    ],
)
def test_available_desktop_extra_preserves_diagnostics_and_launch_mode(
    monkeypatch, arguments, mode
):
    calls = []

    class Diagnostics:
        def main_returned(self, code):
            calls.append(("main_returned", code))

    diagnostics = Diagnostics()

    def start(actual_mode):
        calls.append(("start", actual_mode))
        return diagnostics

    def run(active):
        assert active is diagnostics
        calls.append(("run",))
        return 7

    monkeypatch.setattr(sys, "argv", ["csv-workbench", *arguments])
    monkeypatch.setattr(main, "find_spec", lambda name: object())
    monkeypatch.setattr(main, "start_diagnostics", start)
    monkeypatch.setattr(main, "_run", run)
    assert main.main() == 7
    assert calls == [("start", mode), ("run",), ("main_returned", 7)]


def test_desktop_presence_check_does_not_hide_unrelated_import_errors(monkeypatch):
    def broken_lookup(name):
        raise ModuleNotFoundError("Broken import hook", name="unrelated_backend")

    monkeypatch.setattr(main, "find_spec", broken_lookup)
    with pytest.raises(ModuleNotFoundError, match="Broken import hook"):
        main.main()


def test_installed_desktop_retains_failure_diagnostics(monkeypatch):
    calls = []

    class Diagnostics:
        def record(self, event, **fields):
            calls.append((event, fields))

    def broken_run(diagnostics):
        raise ModuleNotFoundError("Broken desktop backend", name="unrelated_backend")

    monkeypatch.setattr(main, "find_spec", lambda name: object())
    monkeypatch.setattr(main, "start_diagnostics", lambda mode: Diagnostics())
    monkeypatch.setattr(main, "_run", broken_run)
    with pytest.raises(ModuleNotFoundError, match="Broken desktop backend"):
        main.main()
    assert calls == [("main_raised", {"exception_type": "ModuleNotFoundError"})]

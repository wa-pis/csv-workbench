"""Lightweight terminal entry point; help and errors do not initialize either UI."""

import argparse
import sys
from importlib.util import find_spec
from pathlib import Path

from csv_workbench import __version__


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="csv-workbench-tui",
        description="View and edit CSV/TSV inside an interactive terminal.",
    )
    parser.add_argument("path", nargs="?", type=Path, help="CSV/TSV file to preview and open")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print(
            "CSV Workbench needs an interactive terminal (TTY) on input and output. "
            "Run csv-workbench-tui in a terminal without redirection.",
            file=sys.stderr,
        )
        return 2
    try:
        # Check the extra before importing its UI, which also imports Rich.
        if find_spec("textual") is None:
            raise ModuleNotFoundError("No module named 'textual'", name="textual")
        from csv_workbench.terminal_ui import CsvTerminalApp
    except ModuleNotFoundError as exc:
        if exc.name != "textual" and not (exc.name or "").startswith("textual."):
            raise
        print(
            "The terminal client requires the optional 'tui' dependencies. "
            "Install the same project or wheel with the 'tui' extra. "
            "In a checkout run: uv run --extra tui csv-workbench-tui; "
            "or python -m pip install '.[tui]'.",
            file=sys.stderr,
        )
        return 1
    try:
        CsvTerminalApp(initial_path=args.path).run()
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

import asyncio
import csv
import sys
from threading import Event

import pytest

pytest.importorskip("textual", reason="Terminal UI tests require the tui extra")

from textual.widgets import Checkbox, Input, TextArea

from csv_workbench.core import (
    Cancellation,
    CsvFormat,
    Selection,
    file_revision,
    iter_csv_rows,
    utf8_source,
)
from csv_workbench.terminal_ui import (
    CellEditDialog,
    CsvTerminalApp,
    FormatDialog,
    RangeEditDialog,
    SaveDialog,
    UnsavedDialog,
    decode_edit_value,
    encode_edit_value,
)


@pytest.fixture(scope="module", autouse=True)
def qt_free_process():
    assert not any(name == "PySide6" or name.startswith("PySide6.") for name in sys.modules)


async def until(predicate):
    async with asyncio.timeout(10):
        while not predicate():
            await asyncio.sleep(0.005)


async def opened(app, source, pilot, fmt=None):
    await app.open_file(source, fmt=fmt)
    await app.wait_idle()
    await pilot.pause()
    assert isinstance(app.screen, FormatDialog)
    await app.confirm_format(fmt or app.preview.fmt)
    await app.wait_idle()
    await pilot.pause()
    assert app.document.path == source.resolve()


def write_rows(source, columns, rows, fmt=None):
    fmt = fmt or CsvFormat()
    with source.open("w", encoding=fmt.encoding or "utf-8", newline="") as handle:
        writer = csv.writer(
            handle, delimiter=fmt.delimiter, quotechar=fmt.quote, quoting=csv.QUOTE_NOTNULL
        )
        if fmt.header:
            writer.writerow(columns)
        writer.writerows(rows)


def read_rows(path, columns, fmt=None):
    fmt = fmt or CsvFormat()
    cancel = Cancellation()
    with utf8_source(path, cancel, fmt) as source:
        return tuple(iter_csv_rows(source, columns, cancel, fmt))


@pytest.mark.parametrize(
    "value",
    ["", "  ёж  ", "x" * 1000, 'quote"\\n', "first\nsecond\r\n\tvalue\x00", "[red]\x1b[31m"],
)
def test_cell_editor_escapes_preserve_exact_values(value):
    assert decode_edit_value(encode_edit_value(value)) == value


def test_cell_keys_preserve_full_value_null_and_undo_redo(tmp_path):
    source = tmp_path / "cells.csv"
    original = "  " + "ёж" * 400 + "\nnext\tline\\n  "
    write_rows(source, ("id", "value"), (("0001", original), ("0002", None)))
    before = source.read_bytes()

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot)
            await app.navigate_to(0, 1)
            await pilot.press("f2")
            await pilot.pause()
            assert isinstance(app.screen, CellEditDialog)
            value = app.screen.query_one("#cell-edit-value", Input)
            assert value.value == encode_edit_value(original)
            value.value = r"  changed\nline\t\\n  "
            await pilot.press("enter")
            await app.wait_idle()
            await pilot.pause()
            assert app.page.rows[0][1] == "  changed\nline\t\\n  "
            assert app.dirty and "Unsaved" in app.sub_title
            assert source.read_bytes() == before
            await pilot.press("ctrl+z")
            await app.wait_idle()
            assert app.page.rows[0][1] == original and not app.dirty
            await pilot.press("ctrl+y")
            await app.wait_idle()
            assert app.page.rows[0][1].startswith("  changed\n") and app.dirty
            await pilot.press("enter")
            await pilot.pause()
            assert isinstance(app.screen, CellEditDialog)
            app.screen.query_one("#cell-edit-null", Checkbox).value = True
            await pilot.click("#confirm-cell-edit")
            await app.wait_idle()
            assert app.page.rows[0][1] is None
            await app.action_undo()
            await app.wait_idle()
            assert app.page.rows[0][1] == "  changed\nline\t\\n  "
            for name in (
                "edit-cell",
                "edit-range",
                "save-document",
                "save-as-document",
                "cancel-operation",
            ):
                assert app.query_one(f"#{name}").region.right <= 80
                assert app.query_one(f"#{name}").region.bottom <= 24
        assert app.document is None and app._history is None

    asyncio.run(scenario())


def test_range_form_fill_clear_and_tsv_are_single_undo_steps(tmp_path):
    source = tmp_path / "range.csv"
    write_rows(source, ("a", "b"), ((f"a{i}", f"b{i}") for i in range(405)))
    before = source.read_bytes()

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot)
            await app.navigate_to(199, 0)
            await pilot.press("ctrl+r")
            await pilot.pause()
            assert isinstance(app.screen, RangeEditDialog)
            app.screen.query_one("#range-last-row", Input).value = "203"
            app.screen.query_one("#range-last-col", Input).value = "2"
            app.screen.query_one("#range-fill-value", Input).value = "  filled  "
            assert app.screen.query_one("#fill-range").region.bottom <= 24
            await pilot.click("#fill-range")
            await app.wait_idle()
            assert app._history.position == 1
            for row in (199, 200, 201, 202):
                await app.navigate_to(row, 0)
                await app.wait_idle()
                assert app.page.rows[row - app.page.offset] == ("  filled  ", "  filled  ")
            await app.action_undo()
            await app.wait_idle()
            assert not app.dirty and app._history.position == 0
            await app.navigate_to(0, 0)
            await app.wait_idle()
            await app.action_edit_range()
            await pilot.pause()
            app.screen.query_one("#range-last-row", Input).value = "2"
            app.screen.query_one("#range-last-col", Input).value = "2"
            app.screen.query_one("#range-tsv", TextArea).load_text('"a\nline"\t\nNULL\t""\n')
            await pilot.click("#paste-range")
            await app.wait_idle()
            assert app.page.rows[:2] == (("a\nline", ""), ("NULL", ""))
            assert app._history.position == 1
            await app.action_undo()
            await app.wait_idle()
            assert app.page.rows[:2] == (("a0", "b0"), ("a1", "b1"))
            await app.action_edit_range()
            await pilot.pause()
            await pilot.click("#clear-range")
            await app.wait_idle()
            assert app.page.rows[0] == (None, "b0")
            await app.action_undo()
            await app.wait_idle()
            assert app.page.rows[0] == ("a0", "b0") and not app.dirty
            assert source.read_bytes() == before

    asyncio.run(scenario())


def test_range_rejects_bad_bounds_dimensions_and_escape_without_editing(tmp_path):
    source = tmp_path / "invalid.csv"
    source.write_text("a,b\n1,2\n3,4\n")

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot)
            await app.action_edit_range()
            await pilot.pause()
            dialog = app.screen
            dialog.query_one("#range-last-row", Input).value = "9"
            await pilot.click("#fill-range")
            assert "inside" in str(dialog.query_one("#range-edit-error").render())
            dialog.query_one("#range-last-row", Input).value = "2"
            dialog.query_one("#range-tsv", TextArea).load_text("only one cell")
            await pilot.click("#paste-range")
            assert "dimensions" in str(dialog.query_one("#range-edit-error").render())
            dialog.query_one("#range-fill-value", Input).value = "bad\\q"
            await until(lambda: not dialog.query_one("#fill-range").has_class("-active"))
            await pilot.click("#fill-range")
            assert "escapes" in str(dialog.query_one("#range-edit-error").render())
            assert not app.dirty and app._history.position == 0
            await pilot.press("escape")
            assert not isinstance(app.screen, RangeEditDialog)

    asyncio.run(scenario())


def test_save_as_keeps_original_format_all_rows_columns_and_history(tmp_path):
    source, destination = tmp_path / "source.csv", tmp_path / "saved.csv"
    fmt = CsvFormat(";", True, "utf-16", "'")
    rows = tuple((f"{i:04}", "keep" if i % 2 else "skip", f"v{i}") for i in range(450))
    write_rows(source, ("id", "tag", "value"), rows, fmt)
    before = source.read_bytes()

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot, fmt)
            selection = Selection(
                filters=(("tag", "keep"),),
                sort_column="id",
                descending=True,
                visible_columns=("value",),
            )
            await app.apply_selection(selection)
            await app.wait_idle()
            assert app.total == 225
            await app.fill_cells((0, 0), (2, 0), "")
            await app.wait_idle()
            await pilot.press("ctrl+shift+s")
            await pilot.pause()
            assert isinstance(app.screen, SaveDialog)
            app.screen.query_one("#save-path", Input).value = str(destination)
            await pilot.click("#confirm-save")
            await app.wait_idle()
            await pilot.pause()
            assert app.document.path == destination.resolve()
            assert app.document.fmt == fmt and app.selection == selection
            assert not app.dirty and app.total == 225
            saved = read_rows(destination, ("id", "tag", "value"), fmt)
            assert len(saved) == 450 and all(len(row) == 3 for row in saved)
            assert saved[0] == rows[0] and saved[449] == ("0449", "keep", "")
            assert saved[447][2] == "" and saved[445][2] == ""
            assert source.read_bytes() == before
            await pilot.press("ctrl+z")
            await app.wait_idle()
            assert app.dirty and app.page.rows[0] == ("v449",)
            await pilot.press("ctrl+shift+z")
            await app.wait_idle()
            assert not app.dirty and app.page.rows[0] == ("",)
            await app.edit_cells((0, 0), ((None,),))
            await app.wait_idle()
            await pilot.press("ctrl+s")
            await app.wait_idle()
            assert not app.dirty and app.document.revision == file_revision(destination)
            saved = read_rows(destination, ("id", "tag", "value"), fmt)
            assert len(saved) == 450 and saved[449][2] is None
            assert source.read_bytes() == before

    asyncio.run(scenario())


def test_save_as_confirmation_resets_when_path_changes(tmp_path):
    source, destination = tmp_path / "source.csv", tmp_path / "old.csv"
    source.write_text("a\none\n")
    destination.write_text("old target\n")

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot)
            await app.edit_cells((0, 0), (("two",),))
            await app.wait_idle()
            await app.action_save_as()
            await pilot.pause()
            dialog = app.screen
            dialog.query_one("#save-path", Input).value = str(destination)
            await pilot.click("#confirm-save")
            assert "Confirm overwrite" in str(dialog.query_one("#save-error").render())
            assert destination.read_text() == "old target\n" and app.dirty
            dialog.query_one("#save-overwrite", Checkbox).value = True
            dialog.query_one("#save-path", Input).value = str(tmp_path / "other.csv")
            await pilot.pause()
            assert not dialog.query_one("#save-overwrite", Checkbox).value
            await pilot.press("escape")
            assert app.document.path == source.resolve() and app.dirty

    asyncio.run(scenario())


def test_unsaved_open_cancel_failed_open_and_discard(tmp_path):
    source, other = tmp_path / "source.csv", tmp_path / "other.csv"
    source.write_text("a\none\n")
    other.write_text("b\nother\n")

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot)
            await app.edit_cells((0, 0), (("edited",),))
            await app.wait_idle()
            history = app._history
            await pilot.press("ctrl+o")
            await pilot.pause()
            assert isinstance(app.screen, UnsavedDialog)
            await pilot.click("#unsaved-cancel")
            assert app._history is history and app.dirty
            missing = tmp_path / "missing.csv"
            await app.open_file(missing)
            await pilot.pause()
            await pilot.click("#unsaved-discard")
            await app.wait_idle()
            assert app._history is history and app.page.rows == (("edited",),)
            assert app.document.path == source.resolve()
            assert app.dirty and missing.name in app.message
            assert not missing.exists()
            await app.open_file(other)
            await pilot.pause()
            assert isinstance(app.screen, UnsavedDialog)
            await pilot.click("#unsaved-discard")
            await app.wait_idle()
            await pilot.pause()
            assert isinstance(app.screen, FormatDialog)
            await app.confirm_format(CsvFormat())
            await app.wait_idle()
            assert app.document.path == other.resolve() and not app.dirty
            assert source.read_text() == "a\none\n"

    asyncio.run(scenario())


def test_quit_save_writes_entire_filtered_csv(tmp_path):
    source = tmp_path / "source.csv"
    source.write_text("id,v\n1,a\n2,b\n3,c\n")

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot)
            await app.apply_selection(Selection(filters=(("id", "2"),), visible_columns=("v",)))
            await app.wait_idle()
            await app.edit_cells((0, 0), (("changed",),))
            await app.wait_idle()
            await pilot.press("ctrl+q")
            await pilot.pause()
            assert isinstance(app.screen, UnsavedDialog)
            await pilot.click("#unsaved-save")
            await until(lambda: not app.is_running)
        assert app.document is None and app._history is None
        assert read_rows(source, ("id", "v")) == (
            ("1", "a"),
            ("2", "changed"),
            ("3", "c"),
        )

    asyncio.run(scenario())


def test_cancelled_late_edit_does_not_publish_candidate(tmp_path, monkeypatch):
    import csv_workbench.terminal_ui as ui

    source = tmp_path / "source.csv"
    source.write_text("a\none\ntwo\n")
    actual, prepared, release = ui.prepare_edit, Event(), Event()
    candidates = []

    def blocked(*args, **kwargs):
        candidate = actual(*args, **kwargs)
        candidates.append(candidate)
        prepared.set()
        assert release.wait(10)
        return candidate

    monkeypatch.setattr(ui, "prepare_edit", blocked)

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot)
            history, page = app._history, app.page
            await app.edit_cells((0, 0), (("late",),))
            await until(prepared.is_set)
            await app.cancel_operation()
            release.set()
            await app.wait_idle()
            assert app._history is history and app.page is page and not app.dirty
            assert candidates[0].view._closed
            assert source.read_text() == "a\none\ntwo\n"

    try:
        asyncio.run(scenario())
    finally:
        release.set()


@pytest.mark.parametrize("finish", ["cancel", "quit"])
def test_save_commit_is_accepted_after_late_cancel_or_quit(tmp_path, monkeypatch, finish):
    import csv_workbench.terminal_ui as ui

    source = tmp_path / "source.csv"
    source.write_text("a\none\ntwo\n")
    actual, committed, release = ui.save_document, Event(), Event()

    def blocked(*args, **kwargs):
        result = actual(*args, **kwargs)
        assert result.committed
        committed.set()
        assert release.wait(10)
        return result

    monkeypatch.setattr(ui, "save_document", blocked)

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot)
            await app.edit_cells((0, 0), (("saved",),))
            await app.wait_idle()
            await app.save_current()
            await until(committed.is_set)
            if finish == "quit":
                quitting = asyncio.create_task(app.action_quit())
                await asyncio.sleep(0)
                release.set()
                await quitting
            else:
                await app.cancel_operation()
                await app.apply_selection(Selection(filters=(("a", "two"),)))
                release.set()
                await app.wait_idle()
                assert not app.dirty
                assert app.document.revision == file_revision(source)
                assert app.page.rows == (("saved",), ("two",))
                assert app.selection == Selection()
                await app.action_undo()
                await app.wait_idle()
                assert app.dirty and app.page.rows == (("one",), ("two",))
        assert read_rows(source, ("a",)) == (
            ("saved",),
            ("two",),
        )

    try:
        asyncio.run(scenario())
    finally:
        release.set()


def test_external_change_during_save_keeps_unsaved_state(tmp_path):
    source = tmp_path / "source.csv"
    source.write_text("a\none\n")

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot)
            await app.edit_cells((0, 0), (("unsaved",),))
            await app.wait_idle()
            history, page = app._history, app.page
            source.write_text("a\nexternal\n")
            await app.save_current()
            await app.wait_idle()
            assert app._history is history and app.page is page and app.dirty
            assert app.source_changed
            assert source.read_text() == "a\nexternal\n"

    asyncio.run(scenario())


def test_save_hotkey_on_clean_document_does_not_scan_or_rewrite(tmp_path, monkeypatch):
    import csv_workbench.terminal_ui as ui

    source = tmp_path / "clean.csv"
    source.write_text("a\none\n")
    revision = file_revision(source)

    def unexpected_save(*args, **kwargs):
        raise AssertionError("Clean Ctrl+S must not start a full CSV rewrite")

    monkeypatch.setattr(ui, "save_document", unexpected_save)

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot)
            await pilot.press("ctrl+s")
            await app.wait_idle()
            assert app.message == "No unsaved changes" and not app.dirty
            assert file_revision(source) == revision

    asyncio.run(scenario())

import asyncio
import sys
from threading import Event

import pytest

pytest.importorskip("textual", reason="Terminal UI tests require the tui extra")

from rich.text import Text
from textual.widgets import DataTable, Input

from csv_workbench.core import CsvFormat
from csv_workbench.terminal_ui import CsvTerminalApp, FormatDialog


@pytest.fixture(scope="module", autouse=True)
def qt_free_terminal_process():
    assert not any(name == "PySide6" or name.startswith("PySide6.") for name in sys.modules), (
        "Run terminal tests in a fresh pytest process, separately from desktop tests. "
        "See the two test commands in README.md; the actual terminal entry never loads Qt."
    )


async def until(predicate, timeout=5):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.005)


async def opened(app, path, pilot, fmt=None):
    await app.open_file(path)
    await app.wait_idle()
    await pilot.pause()
    assert isinstance(app.screen, FormatDialog)
    await app.confirm_format(fmt or app.preview.fmt)
    await app.wait_idle()
    await pilot.pause()
    assert app.document.path == path.resolve()


def test_keyboard_crosses_buffers_reaches_end_and_resizes(tmp_path):
    source = tmp_path / "numbers.csv"
    source.write_text(
        "id,label\n" + "".join(f"{i:06},ёж{i}\n" for i in range(1203)), encoding="utf-8"
    )

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(110, 35)) as pilot:
            await opened(app, source, pilot)
            assert app.total == 1203
            await app.navigate_to(199, 0)
            await pilot.press("down")
            await app.wait_idle()
            await pilot.pause()
            assert app.cursor_row == 200 and app.page.offset == 200
            assert app.page.rows[0][0] == "000200"
            await pilot.press("up")
            await app.wait_idle()
            await pilot.pause()
            assert app.cursor_row == 199 and app.page.offset == 0
            await pilot.press("pagedown")
            await app.wait_idle()
            await pilot.pause()
            assert app.cursor_row > 199
            await pilot.press("ctrl+end")
            await app.wait_idle()
            await pilot.pause()
            assert app.cursor_row == 1202
            assert app.page.rows[-1][0] == "001202"
            await pilot.resize_terminal(70, 24)
            await pilot.press("ctrl+home")
            await app.wait_idle()
            await pilot.pause()
            assert app.cursor_row == 0
            assert app.query_one("#csv-grid", DataTable).row_count <= 200
            assert "Total: 1,203" in str(app._status.render())
            assert "Buffered: 200 rows" in str(app._status.render())

    asyncio.run(scenario())


def test_column_windows_and_go_to_record_keys(tmp_path):
    source = tmp_path / "wide.csv"
    source.write_text(
        ",".join(f"c{i}" for i in range(130))
        + "\n"
        + "\n".join(",".join(f"{row}-{col}" for col in range(130)) for row in range(405))
        + "\n"
    )

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(110, 40)) as pilot:
            await opened(app, source, pilot)
            await app.navigate_to(199, 63)
            await pilot.press("right")
            await app.wait_idle()
            await pilot.pause()
            assert app.cursor_column == 64
            assert app.page.column_offset == 64
            assert app.page.rows[199][0] == "199-64"
            await pilot.press("end")
            await app.wait_idle()
            await pilot.pause()
            assert app.cursor_column == 129 and len(app.page.columns) == 2
            await pilot.press("home")
            await app.wait_idle()
            await pilot.press("ctrl+g")
            await pilot.pause()
            app.screen.query_one("#record-number", Input).value = "405"
            await pilot.press("enter")
            await app.wait_idle()
            await pilot.pause()
            assert app.cursor_row == 404 and app.cursor_column == 0
            assert app.page.rows[-1][0] == "404-0"
            assert len(app.query_one("#csv-grid", DataTable).columns) <= 64
            await app.navigate_to(99999, 0)
            await app.wait_idle()
            assert app.cursor_row == 404

    asyncio.run(scenario())


def test_no_argument_form_detects_tsv_without_enter_and_preserves_source(tmp_path):
    source = tmp_path / "ёж.tsv"
    source.write_text('id\tvalue\n0001\t""\n0002\t\n0003\tNULL\n', encoding="utf-8")
    original = source.read_bytes()

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(110, 45)) as pilot:
            await pilot.press("ctrl+o")
            await pilot.pause()
            app.screen.query_one("#file-path", Input).value = str(source)
            await pilot.pause(0.4)
            await app.wait_idle()
            await pilot.pause()
            assert app.preview.fmt.delimiter == "\t"
            await pilot.click("#confirm-format")
            await app.wait_idle()
            await pilot.pause()
            assert app.document.fmt.delimiter == "\t"
            assert app.page.rows == (("0001", ""), ("0002", None), ("0003", "NULL"))
            table = app.query_one("#csv-grid", DataTable)
            assert [str(table.get_cell_at((i, 1))) for i in range(3)] == ['""', "<NULL>", "NULL"]
            assert source.read_bytes() == original

    asyncio.run(scenario())


def test_manual_format_preview_updates_and_literal_rendering(tmp_path):
    source = tmp_path / "manual.csv"
    source.write_bytes("id;value\n01;'чай;кофе'\n02;[bold]\\x1b\n".encode("cp1251"))

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(110, 45)) as pilot:
            await app.open_file(source, fmt=CsvFormat(";", True, "cp1251", "'"))
            await app.wait_idle()
            await pilot.pause()
            assert app.preview.rows[0] == ("01", "чай;кофе")
            app.screen.query_one("#delimiter", Input).value = "|"
            await pilot.pause(0.4)
            await app.wait_idle()
            assert app.preview.columns == ("id;value",)
            app.screen.query_one("#delimiter", Input).value = ";"
            await pilot.pause(0.4)
            await app.wait_idle()
            await pilot.click("#confirm-format")
            await app.wait_idle()
            await pilot.pause()
            assert app.document.fmt == CsvFormat(";", True, "cp1251", "'")
            cell = app.query_one("#csv-grid", DataTable).get_cell_at((1, 1))
            assert isinstance(cell, Text) and not cell.spans
            assert str(cell) == "[bold]\\x1b"

    asyncio.run(scenario())


def test_cancel_actual_worker_and_resume_navigation(tmp_path, monkeypatch):
    from csv_workbench import terminal_ui

    source = tmp_path / "rows.csv"
    source.write_text("id\n" + "".join(f"{i}\n" for i in range(501)))
    entered, release = Event(), Event()
    actual = terminal_ui.load_page

    def blocked(document, offset, column_offset, cancel):
        entered.set()
        while not release.wait(0.005):
            cancel.check()
        return actual(document, offset, column_offset, cancel)

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(110, 35)) as pilot:
            await opened(app, source, pilot)
            page = app.page
            monkeypatch.setattr(terminal_ui, "load_page", blocked)
            await app.navigate_to(400, 0)
            await until(entered.is_set)
            assert app.busy
            token = app.job.token
            await pilot.resize_terminal(80, 26)
            await pilot.press("escape")
            await app.wait_idle()
            assert token.cancelled and not app.busy
            assert app.page is page and "cancelled" in app.message
            monkeypatch.setattr(terminal_ui, "load_page", actual)
            await pilot.press("down")
            await pilot.pause()
            assert app.cursor_row == 1
            await app.navigate_to(500)
            await app.wait_idle()
            assert app.page.rows[-1] == ("500",)

    try:
        asyncio.run(scenario())
    finally:
        release.set()


def test_cancelling_already_completed_future_clears_busy_state():
    async def scenario():
        app = CsvTerminalApp()
        completed, delivered = Event(), []

        def work(token):
            completed.set()
            return "late"

        async with app.run_test() as pilot:
            app._start_operation("test", work, delivered.append)
            # Yield once to submit the future, then block only until its work completed.
            await asyncio.sleep(0)
            assert completed.wait(2)
            await app.cancel_operation()
            await app.wait_idle()
            assert not app.busy and not delivered
            await pilot.pause()

    asyncio.run(scenario())


def test_cancel_open_and_failed_open_keep_document(tmp_path, monkeypatch):
    from csv_workbench import terminal_ui

    source = tmp_path / "original.csv"
    source.write_text("id\n01\n02\n")
    other = tmp_path / "other.csv"
    other.write_text("different\nnew\n")
    entered, release = Event(), Event()
    actual = terminal_ui.inspect_format

    def delayed(path, cancel, fmt=None):
        entered.set()
        assert release.wait(5)
        # Simulate a backend delivering late despite cancellation.
        return actual(path, fmt=fmt)

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(110, 40)) as pilot:
            await opened(app, source, pilot)
            old_document, old_page = app.document, app.page
            monkeypatch.setattr(terminal_ui, "inspect_format", delayed)
            await app.open_file(other)
            await until(entered.is_set)
            await app.cancel_operation()
            release.set()
            await app.wait_idle()
            assert app.document is old_document and app.page is old_page
            assert not isinstance(app.screen, FormatDialog)
            monkeypatch.setattr(terminal_ui, "inspect_format", actual)
            await app.open_file(tmp_path / "missing.csv")
            await app.wait_idle()
            assert app.document is old_document and app.page is old_page
            await pilot.press("down")
            await pilot.pause()
            assert app.cursor_row == 1

    try:
        asyncio.run(scenario())
    finally:
        release.set()


def test_source_change_freezes_new_reads_but_keeps_cached_window(tmp_path):
    source = tmp_path / "source.csv"
    source.write_text("id\n" + "".join(f"{i}\n" for i in range(450)))

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(110, 35)) as pilot:
            await opened(app, source, pilot)
            page = app.page
            source.write_text("id\nreplacement\n")
            await app.navigate_to(400)
            await app.wait_idle()
            assert app.source_changed and app.page is page
            assert "reopen" in app.message
            await app.navigate_to(0)
            assert app.page is page
            await opened(app, source, pilot)
            assert not app.source_changed and app.page.rows == (("replacement",),)

    asyncio.run(scenario())


def test_exit_cancels_worker_and_waits_for_cleanup(tmp_path, monkeypatch):
    from csv_workbench import terminal_ui

    source = tmp_path / "rows.csv"
    source.write_text("id\n1\n2\n")
    entered, cleaned = Event(), Event()

    def active_count(document, cancel):
        entered.set()
        try:
            while not cancel.cancelled:
                cleaned.wait(0.005)
            cancel.check()
        finally:
            cleaned.set()

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(110, 35)) as pilot:
            await opened(app, source, pilot)
            monkeypatch.setattr(terminal_ui, "document_count", active_count)
            await app.count_all(force=True)
            await until(entered.is_set)
            token = app.job.token
            await pilot.press("ctrl+q")
            assert token.cancelled and cleaned.is_set()
            assert not app._tasks and not app.busy

    asyncio.run(scenario())


def test_cached_navigation_supersedes_pending_page_and_count_end(tmp_path, monkeypatch):
    from csv_workbench import terminal_ui

    source = tmp_path / "rows.csv"
    source.write_text("id\n" + "".join(f"{i}\n" for i in range(501)))
    entered, release = Event(), Event()
    actual = terminal_ui.load_page

    def delayed(document, offset, column_offset, cancel):
        entered.set()
        assert release.wait(5)
        return actual(document, offset, column_offset, cancel)

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(110, 35)) as pilot:
            await opened(app, source, pilot)
            original = app.page
            monkeypatch.setattr(terminal_ui, "load_page", delayed)
            await app.navigate_to(400)
            await until(entered.is_set)
            token = app.job.token
            await app.navigate_to(0)
            assert token.cancelled
            release.set()
            await app.wait_idle()
            assert app.cursor_row == 0 and app.page is original
            entered.clear()
            release.clear()
            original_count = terminal_ui.document_count

            def delayed_count(document, cancel):
                entered.set()
                assert release.wait(5)
                return original_count(document, cancel)

            monkeypatch.setattr(terminal_ui, "document_count", delayed_count)
            app.total = None
            await app.goto_end()
            await until(entered.is_set)
            token = app.job.token
            await app.navigate_to(1)
            release.set()
            await app.wait_idle()
            assert token.cancelled and app.cursor_row == 1 and app.page is original
            assert not app.busy

    try:
        asyncio.run(scenario())
    finally:
        release.set()


def test_small_terminal_keeps_format_actions_visible(tmp_path):
    source = tmp_path / "small.tsv"
    source.write_text("id\tname\n1\tчай\n", encoding="utf-8")

    async def scenario():
        app = CsvTerminalApp(source)
        async with app.run_test(size=(80, 24)) as pilot:
            await app.wait_idle()
            await pilot.pause()
            button = app.screen.query_one("#confirm-format")
            assert app.screen.query_one("#format-preview", DataTable).row_count == 1
            assert button.region.bottom <= 24
            assert await pilot.click("#confirm-format")
            await app.wait_idle()
            await pilot.pause()
            assert app.document.fmt.delimiter == "\t"
            assert app.page.rows == (("1", "чай"),)

    asyncio.run(scenario())


def test_repeated_arrows_coalesce_pending_page_without_restarting_scan(tmp_path, monkeypatch):
    from csv_workbench import terminal_ui

    source = tmp_path / "rows.csv"
    source.write_text("id\n" + "".join(f"{i}\n" for i in range(501)))
    entered, release = Event(), Event()
    calls = []
    actual = terminal_ui.load_page

    def delayed(document, offset, column_offset, cancel):
        calls.append(offset)
        entered.set()
        assert release.wait(5)
        return actual(document, offset, column_offset, cancel)

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(110, 35)) as pilot:
            await opened(app, source, pilot)
            await app.navigate_to(199)
            monkeypatch.setattr(terminal_ui, "load_page", delayed)
            await pilot.press("down")
            await until(entered.is_set)
            token = app.job.token
            await pilot.press("down", "down", "down")
            assert app.navigation_row == 203 and not token.cancelled
            release.set()
            await app.wait_idle()
            await pilot.pause()
            assert app.cursor_row == 203 and calls == [200]
            assert app.page.rows[3] == ("203",)

    try:
        asyncio.run(scenario())
    finally:
        release.set()


def test_path_and_format_inputs_render_controls_without_changing_values():
    from csv_workbench.terminal_ui import LiteralInput

    value = "/tmp/[bold]\x1b]0;title\x07\n\t\x9b\u202e.csv"

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test():
            await app.push_screen(FormatDialog(value))
            field = app.screen.query_one("#file-path", LiteralInput)
            rendered = field._value
            assert field.value == value
            assert len(rendered.plain) == len(value)
            assert "\x1b" not in rendered.plain and "\x07" not in rendered.plain
            assert "\n" not in rendered.plain and "\t" not in rendered.plain
            assert "␛" in rendered.plain and "␇" in rendered.plain
            assert "[bold]" in rendered.plain and not rendered.spans
            field.value = "a\t\x1b\u202eb"
            for index in range(len(field.value) + 1):
                assert field._position_to_cell(index) == index
                assert field._cell_offset_to_index(index) == index

    asyncio.run(scenario())


def test_ragged_format_preview_does_not_crash_or_replace_existing_document(tmp_path):
    good = tmp_path / "good.csv"
    good.write_text("id\n01\n02\n", encoding="utf-8")
    ragged = tmp_path / "ragged.csv"
    ragged.write_text("id\n1,extra\n2,other\n", encoding="utf-8")

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, good, pilot)
            document, page = app.document, app.page
            await app.open_file(ragged, fmt=CsvFormat())
            await app.wait_idle()
            await pilot.pause()
            table = app.screen.query_one("#format-preview", DataTable)
            assert table.row_count == 2 and len(table.columns) == 2
            assert "inconsistent field counts" in str(
                app.screen.query_one("#format-error").render()
            )
            assert str(table.get_cell_at((0, 1))) == "extra"
            await pilot.click("#cancel-format")
            await pilot.pause()
            assert app.document is document and app.page is page
            await pilot.press("down")
            await pilot.pause()
            assert app.cursor_row == 1

    asyncio.run(scenario())


def test_query_dialog_filters_and_multisort_use_entire_csv_and_reset(tmp_path):
    from textual.widgets import Select

    from csv_workbench.core import Selection
    from csv_workbench.terminal_ui import FilterRow, QueryDialog, SortRow

    source = tmp_path / "query.csv"
    source.write_text(
        "id,bucket,label\n"
        + "".join(
            f"{i:06},{'skip' if i < 201 else 'keep'},{'other' if i < 201 else 'ЁЖ'}\n"
            for i in range(1003)
        ),
        encoding="utf-8",
    )
    original = source.read_bytes()

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot)
            await pilot.press("f3")
            await pilot.pause()
            dialog = app.screen
            assert isinstance(dialog, QueryDialog)
            assert dialog.query_one("#apply-query").region.bottom <= 24
            await dialog.add_filter()
            row = list(dialog.query(FilterRow))[-1]
            row.query_one(".filter-column", Select).value = "bucket"
            row.query_one(".filter-operator", Select).value = "equals"
            row.query_one(".filter-value", Input).value = "keep"
            await dialog.add_filter()
            row = list(dialog.query(FilterRow))[-1]
            row.query_one(".filter-column", Select).value = "label"
            row.query_one(".filter-value", Input).value = "ёж"
            await dialog.add_sort()
            row = list(dialog.query(SortRow))[-1]
            row.query_one(".sort-column", Select).value = "bucket"
            await dialog.add_sort()
            row = list(dialog.query(SortRow))[-1]
            row.query_one(".sort-column", Select).value = "id"
            row.query_one(".sort-direction", Select).value = True
            await pilot.pause()
            assert await pilot.click("#apply-query")
            await app.wait_idle()
            await pilot.pause()
            assert app.total == 802
            assert app.page.rows[0] == ("001002", "keep", "ЁЖ")
            assert app.cursor_row == 0
            assert app.selection.sort_keys == (("bucket", False), ("id", True))
            assert "View: 2 filters (AND)" in str(app._status.render())
            await app.navigate_to(199)
            await pilot.press("down")
            await app.wait_idle()
            await pilot.pause()
            assert app.cursor_row == 200 and app.page.offset == 200
            assert app.page.rows[0][0] == "000802"
            await pilot.press("ctrl+end")
            await app.wait_idle()
            await pilot.pause()
            assert app.cursor_row == 801 and app.page.rows[-1][0] == "000201"
            await pilot.press("f6")
            await app.wait_idle()
            assert app.total == 802
            await pilot.press("f3")
            await pilot.pause()
            assert len(app.screen.query(FilterRow)) == 2
            assert len(app.screen.query(SortRow)) == 2
            assert app.screen.selection_value() == app.selection
            assert await pilot.click("#reset-query")
            await app.wait_idle()
            await pilot.pause()
            assert app.selection == Selection() and app.total == 1003
            assert app.page.rows[0] == ("000000", "skip", "other")
            assert app.cursor_row == 0
            assert len(app.page.rows) == 200
        assert source.read_bytes() == original

    asyncio.run(scenario())


def test_query_draft_exact_null_empty_or_and_validation(tmp_path):
    from textual.widgets import Select

    from csv_workbench.core import Selection
    from csv_workbench.terminal_ui import FilterRow, SortRow

    source = tmp_path / "nullable.csv"
    source.write_text('id,value\n0,\n1,""\n2,NULL\n3,other\n', encoding="utf-8")

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot)
            await pilot.press("f3")
            await pilot.pause()
            dialog = app.screen
            await dialog.add_filter()
            row = dialog.query_one(FilterRow)
            row.query_one(".filter-column", Select).value = "value"
            assert await pilot.click("#apply-query")
            await pilot.pause()
            assert app.screen is dialog and "Enter text" in str(
                dialog.query_one("#query-error").render()
            )
            assert app.selection == Selection()
            for operator, expected in [
                ("is_null", ("equals", None)),
                ("not_null", ("not_equals", None)),
                ("is_empty", ("equals", "")),
                ("not_empty", ("not_equals", "")),
            ]:
                row.query_one(".filter-operator", Select).value = operator
                await pilot.pause()
                assert row.query_one(".filter-value", Input).disabled
                assert dialog.selection_value().exact_filters == (("value", *expected),)
            row.query_one(".filter-operator", Select).value = "is_null"
            await dialog.add_filter()
            second = list(dialog.query(FilterRow))[1]
            second.query_one(".filter-column", Select).value = "value"
            second.query_one(".filter-operator", Select).value = "equals"
            second.query_one(".filter-value", Input).value = "NULL"
            dialog.query_one("#filter-mode", Select).value = True
            await dialog.add_sort()
            await dialog.add_sort()
            keys = list(dialog.query(SortRow))
            keys[1].query_one(".sort-column", Select).value = "id"
            assert await pilot.click("#apply-query")
            await pilot.pause()
            assert app.screen is dialog and "only once" in str(
                dialog.query_one("#query-error").render()
            )
            await keys[1].remove()
            await pilot.pause(0.25)
            assert await pilot.click("#apply-query")
            await app.wait_idle()
            await pilot.pause()
            assert app.selection.match_any and app.total == 2, app.message
            assert app.page.rows == (("0", None), ("2", "NULL"))
            assert "filters (OR)" in str(app._status.render())

    asyncio.run(scenario())


def test_cancelled_prepared_query_keeps_previous_view_and_releases_late_result(
    tmp_path,
    monkeypatch,
):
    from csv_workbench import terminal_ui
    from csv_workbench.core import Cancellation, Selection

    source = tmp_path / "late.csv"
    source.write_text("id,tag\n" + "".join(f"{i:04},keep\n" for i in range(501)))
    actual = terminal_ui.prepare_view
    entered, release = Event(), Event()
    discarded = []

    def uncooperative(document, selection, cancel):
        entered.set()
        assert release.wait(5)
        # A completed backend result can still race a cancellation in the caller.
        result = actual(document, selection, Cancellation())
        discarded.append(result[0].result.path.parent)
        return result

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await opened(app, source, pilot)
            previous_selection = Selection(filters=(("tag", "keep"),))
            await app.apply_selection(previous_selection)
            await app.wait_idle()
            previous, page = app._view, app.page
            previous_directory = previous.result.path.parent
            monkeypatch.setattr(terminal_ui, "prepare_view", uncooperative)
            await app.apply_selection(Selection(sort_column="id", descending=True))
            await until(entered.is_set)
            token = app.job.token
            await pilot.resize_terminal(80, 24)
            await pilot.press("escape")
            release.set()
            await app.wait_idle()
            assert token.cancelled and not app.busy
            assert app._view is previous and app.page is page
            assert app.selection == previous_selection and app.total == 501
            assert previous_directory.exists()
            assert discarded and all(not path.exists() for path in discarded)
            await app.navigate_to(500)
            await app.wait_idle()
            assert app.cursor_row == 500 and app.page.rows[-1][0] == "0500"
        assert not previous_directory.exists()

    try:
        asyncio.run(scenario())
    finally:
        release.set()


def test_completed_stale_query_result_is_disposed_without_publication(tmp_path):
    from csv_workbench.core import CsvFormat, Selection
    from csv_workbench.terminal_model import open_document, prepare_view

    source = tmp_path / "finished.csv"
    source.write_text("id\n01\n02\n")
    document, _ = open_document(source, CsvFormat())
    prepared = prepare_view(document, Selection(sort_column="id", descending=True))
    directory = prepared[0].result.path.parent

    async def scenario():
        app = CsvTerminalApp()
        completed, delivered = Event(), []

        def work(token):
            completed.set()
            return prepared

        async with app.run_test():
            app._start_operation(
                "preparing",
                work,
                delivered.append,
                dispose=lambda result: result[0].close(),
            )
            await asyncio.sleep(0)
            assert completed.wait(2)
            await app.cancel_operation()
            await app.wait_idle()
            assert not app.busy and not delivered and not directory.exists()

    asyncio.run(scenario())


def test_query_error_empty_result_and_reopen_retire_results(tmp_path):
    from csv_workbench.core import Selection

    source = tmp_path / "source.csv"
    source.write_text("id,value\n1,keep\n2,other\n")
    other = tmp_path / "other.csv"
    other.write_text("id\nnew\n")

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot)
            await app.apply_selection(Selection(exact_filters=(("value", "equals", "keep"),)))
            await app.wait_idle()
            previous, previous_page = app._view, app.page
            old_directory = previous.result.path.parent
            await app.apply_selection(Selection(sort_column="missing"))
            await app.wait_idle()
            assert app._view is previous and app.page is previous_page
            assert "Unknown CSV column" in app.message
            assert old_directory.exists()
            await app.open_file(tmp_path / "missing.csv")
            await app.wait_idle()
            assert app._view is previous and old_directory.exists()
            await app.apply_selection(Selection(filters=(("value", "no match"),)))
            await app.wait_idle()
            assert app.total == 0 and app.page.rows == ()
            assert app.page.columns == ("id", "value") and app.cursor_row == 0
            assert not old_directory.exists()
            empty_directory = app._view.result.path.parent
            await pilot.press("f3")
            await pilot.pause()
            assert await pilot.click("#cancel-query")
            assert app.total == 0 and empty_directory.exists()
            await opened(app, other, pilot)
            assert app.selection == Selection() and app._view is None
            assert not empty_directory.exists()

    asyncio.run(scenario())


def test_query_draft_esc_keeps_selection_and_header_labels_are_literal():
    from textual.widgets import Select

    from csv_workbench.core import Selection
    from csv_workbench.terminal_ui import FilterRow, QueryDialog, column_options

    column = "[bold]name\x1b]title\x07\u202e"
    label, value = column_options((column,))[0]
    assert value == column and isinstance(label, Text) and not label.spans
    assert "\\x1b" in label.plain and "\\u202e" in label.plain

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await app.push_screen(QueryDialog((column,), Selection()))
            await app.screen.add_filter()
            row = app.screen.query_one(FilterRow)
            assert row.query_one(".filter-column", Select).value == column
            row.query_one(".filter-value", Input).value = "[bold]\x1b\u202e"
            await pilot.press("escape")
            await pilot.pause()
            assert not isinstance(app.screen, QueryDialog)
            assert app.document is None and app.selection == Selection()

    asyncio.run(scenario())


def test_query_replacement_keeps_old_disk_view_alive_until_page_reader_finishes(
    tmp_path,
    monkeypatch,
):
    from csv_workbench import terminal_ui
    from csv_workbench.core import Cancellation, Selection

    source = tmp_path / "readers.csv"
    source.write_text("id\n" + "".join(f"{i:04}\n" for i in range(501)))
    actual = terminal_ui.load_view_page
    entered, release, read_finished = Event(), Event(), Event()
    seen = []

    def active_reader(view, offset, column_offset, cancel):
        path = view.result.path.parent
        entered.set()
        assert release.wait(5)
        assert path.exists()
        view.check_open()
        result = actual(view, offset, column_offset, Cancellation())
        seen.append((path, result.rows[0][0]))
        read_finished.set()
        return result

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(100, 30)) as pilot:
            await opened(app, source, pilot)
            await app.apply_selection(Selection(sort_column="id"))
            await app.wait_idle()
            previous = app._view
            old_path = previous.result.path.parent
            monkeypatch.setattr(terminal_ui, "load_view_page", active_reader)
            await app.navigate_to(400)
            await until(entered.is_set)
            reader_token = app.job.token
            await app.apply_selection(Selection(sort_column="id", descending=True))
            assert reader_token.cancelled and old_path.exists()
            previous.check_open()
            assert not read_finished.is_set()
            release.set()
            await app.wait_idle()
            assert read_finished.is_set() and seen == [(old_path, "0400")]
            assert not old_path.exists()
            with pytest.raises(ValueError, match="closed"):
                previous.check_open()
            assert app.selection.descending and app.page.rows[0][0] == "0500"
            assert app._view.result.path.exists()

    try:
        asyncio.run(scenario())
    finally:
        release.set()


def test_quit_waits_for_late_prepared_query_and_cleans_both_results(tmp_path, monkeypatch):
    from time import monotonic, sleep

    from csv_workbench import terminal_ui
    from csv_workbench.core import Cancellation, Selection

    source = tmp_path / "quit.csv"
    source.write_text("id\n01\n02\n")
    actual = terminal_ui.prepare_view
    entered = Event()
    paths = []

    def finishing_after_cancel(document, selection, cancel):
        entered.set()
        deadline = monotonic() + 5
        while not cancel.cancelled and monotonic() < deadline:
            sleep(0.005)
        assert cancel.cancelled
        result = actual(document, selection, Cancellation())
        paths.append(result[0].result.path.parent)
        return result

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot)
            await app.apply_selection(Selection(sort_column="id"))
            await app.wait_idle()
            paths.append(app._view.result.path.parent)
            monkeypatch.setattr(terminal_ui, "prepare_view", finishing_after_cancel)
            await app.apply_selection(Selection(sort_column="id", descending=True))
            await until(entered.is_set)
            await pilot.press("ctrl+q")
            assert not app._tasks and not app._retired_views and app._view is None
        assert len(paths) == 2 and all(not path.exists() for path in paths)

    asyncio.run(scenario())


def test_changed_source_freezes_prepared_view_and_reopen_restores_source_order(tmp_path):
    from csv_workbench.core import Selection

    source = tmp_path / "changed.csv"
    source.write_text("id\n01\n02\n")

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot)
            await app.apply_selection(Selection(sort_column="id", descending=True))
            await app.wait_idle()
            view, page = app._view, app.page
            old_path = view.result.path.parent
            source.write_text("id\nnew\n")
            await app.count_all(force=True)
            await app.wait_idle()
            assert app.source_changed and app._view is view and app.page is page
            assert app.total == 2 and "reopen" in app.message
            await app.apply_selection(Selection())
            assert app._view is view and old_path.exists()
            await opened(app, source, pilot)
            assert not app.source_changed and app._view is None
            assert app.page.rows == (("new",),) and not old_path.exists()

    asyncio.run(scenario())


def test_query_status_keeps_progress_visible_with_long_path_and_sort_names(tmp_path):
    from rich.cells import cell_len

    from csv_workbench.core import Selection

    folder = tmp_path / ("folder" * 25)
    folder.mkdir()
    source = folder / ("source" * 25 + ".csv")
    columns = ["very_long_sort_column" * 8 + str(i) for i in range(4)]
    source.write_text(",".join(columns) + "\n1,2,3,4\n")

    async def scenario():
        app = CsvTerminalApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await opened(app, source, pilot)
            await app.apply_selection(
                Selection(
                    sort_column=columns[0],
                    extra_sort=tuple((name, False) for name in columns[1:]),
                )
            )
            await app.wait_idle()
            app.message = "Operation cancelled — " + "details " * 100
            app._render_status()
            await pilot.pause()
            text = app._status.render().plain
            lines = text.splitlines()
            assert len(lines) == 4 and lines[0].startswith("Operation cancelled")
            assert "Total: 1" in lines[1] and "Buffered: 1 rows" in lines[1]
            assert all(cell_len(line) <= 78 for line in lines)
            assert app._status.size.height == 4

    asyncio.run(scenario())

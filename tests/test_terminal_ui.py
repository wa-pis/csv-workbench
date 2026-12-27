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

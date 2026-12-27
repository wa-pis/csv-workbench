"""Read-only terminal CSV client; importing this module never loads Qt."""

import asyncio
import inspect
import unicodedata
from concurrent.futures import CancelledError, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from rich.cells import cell_len, get_character_cell_size
from rich.text import Text
from textual import events, on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, DataTable, Footer, Header, Input, Select, Static

from csv_workbench.core import CSV_ENCODINGS, Cancellation, CsvFormat
from csv_workbench.terminal_model import (
    SourceChangedError,
    TableState,
    document_count,
    inspect_format,
    load_page,
    open_document,
    safe_text,
)


class LiteralInput(Input):
    """Keep exact input values while rendering controls as single visible symbols.

    One symbol per input code point keeps Input's selection/cursor indexing valid.
    Paths may contain controls on POSIX; they must never reach the terminal as ANSI.
    """

    @property
    def _value(self):
        def visible(char):
            code = ord(char)
            if code < 32:
                return chr(0x2400 + code)
            if code == 127:
                return "␡"
            if 128 <= code < 160 or unicodedata.category(char) == "Cf":
                return "�"
            return char

        return Text("".join(map(visible, self.value)), no_wrap=True, overflow="ignore", end="")

    def _position_to_cell(self, position):
        return cell_len(self._value.plain[:position])

    def _cell_offset_to_index(self, offset):
        offset += self.scroll_offset.x
        if offset < 0:
            return 0
        cell = 0
        for index, char in enumerate(self._value.plain):
            width = get_character_cell_size(char)
            if cell <= offset < cell + width:
                return index
            cell += width
        return len(self.value)


class CsvGrid(DataTable):
    """Use absolute document navigation instead of stopping at the widget buffer."""

    async def on_key(self, event: events.Key) -> None:
        actions = {
            "up": (-1, 0),
            "down": (1, 0),
            "left": (0, -1),
            "right": (0, 1),
            "pageup": (-max(1, self.size.height - 2), 0),
            "pagedown": (max(1, self.size.height - 2), 0),
        }
        if event.key in actions:
            event.stop()
            event.prevent_default()
            dy, dx = actions[event.key]
            await self.app.navigate_to(
                self.app.navigation_row + dy, self.app.navigation_column + dx
            )
        elif event.key in {"home", "end", "ctrl+home", "ctrl+end"}:
            event.stop()
            event.prevent_default()
            if event.key == "ctrl+end":
                await self.app.goto_end()
            elif event.key == "ctrl+home":
                await self.app.navigate_to(0, self.app.cursor_column)
            elif self.app.document:
                column = 0 if event.key == "home" else len(self.app.document.columns) - 1
                await self.app.navigate_to(self.app.cursor_row, column)


class FormatDialog(ModalScreen):
    BINDINGS: ClassVar = [Binding("escape", "dismiss_format", "Close", priority=True)]
    DEFAULT_CSS = """
    FormatDialog { align: center middle; }
    #format-box { width: 94%; max-width: 120; height: 94%; border: thick $accent;
                  background: $surface; padding: 1 2; }
    #format-fields { height: 1fr; min-height: 6; max-height: 22; }
    #format-fields Input, #format-fields Select { margin-bottom: 1; }
    #format-preview { height: 1fr; min-height: 3; }
    #format-error { height: auto; min-height: 1; color: $warning; }
    #format-buttons { height: 3; }
    #format-buttons Button { margin-right: 1; }
    """

    def __init__(self, path="", preview=None):
        super().__init__()
        self.initial_path = str(path)
        self.preview = preview
        self._loading = True
        self._timer = None
        self._serial = 0
        self._format_touched = preview is not None

    def compose(self) -> ComposeResult:
        fmt = self.preview.fmt if self.preview else CsvFormat()
        with Vertical(id="format-box"):
            yield Static("Open CSV / TSV — format preview")
            with VerticalScroll(id="format-fields"):
                yield Static("File path")
                yield LiteralInput(
                    self.initial_path, placeholder="/path/to/file.csv", id="file-path"
                )
                yield Static("Delimiter (use \\t for TSV)")
                yield LiteralInput(
                    "\\t" if fmt.delimiter == "\t" else fmt.delimiter, id="delimiter"
                )
                yield Static("Encoding")
                yield Select(
                    [(label, label) for label in CSV_ENCODINGS],
                    value=next(k for k, v in CSV_ENCODINGS.items() if v == fmt.encoding),
                    allow_blank=False,
                    id="encoding",
                )
                yield Static("Quote character")
                yield LiteralInput(fmt.quote, id="quote")
                yield Checkbox("First record contains headers", value=fmt.header, id="header")
            yield DataTable(id="format-preview", cursor_type="cell", zebra_stripes=True)
            yield Static("", id="format-error", markup=False)
            with Horizontal(id="format-buttons"):
                yield Button("Preview", id="preview-format")
                yield Button("Open", id="confirm-format", variant="primary")
                yield Button("Cancel", id="cancel-format")

    def on_mount(self):
        self._loading = False
        self.show_preview(self.preview)
        self.query_one("#file-path", Input).focus()

    def format_value(self):
        delimiter = self.query_one("#delimiter", Input).value
        return CsvFormat(
            "\t" if delimiter == "\\t" else delimiter,
            self.query_one("#header", Checkbox).value,
            CSV_ENCODINGS[self.query_one("#encoding", Select).value],
            self.query_one("#quote", Input).value,
        )

    def show_preview(self, preview):
        if preview is None:
            return
        self.preview = preview
        table = self.query_one("#format-preview", DataTable)
        table.clear(columns=True)
        width = min(64, max(len(preview.columns), max(map(len, preview.rows), default=0)))
        for index in range(width):
            column = (
                preview.columns[index]
                if index < len(preview.columns)
                else f"(extra field {index + 1})"
            )
            table.add_column(Text(safe_text(column)), width=20)
        for row in preview.rows[:10]:
            table.add_row(*(Text(safe_text(cell)) for cell in row[:width]))
        inconsistent = any(len(row) != min(64, len(preview.columns)) for row in preview.rows)
        message = (
            "Preview records have inconsistent field counts — check the format"
            if inconsistent
            else "Preview ready — source stays unchanged"
        )
        self.query_one("#format-error", Static).update(message)

    def _changed(self):
        if self._loading:
            return
        self._serial += 1
        if self._timer:
            self._timer.stop()
        self._timer = self.set_timer(0.25, self.refresh_preview)

    @on(Input.Changed)
    @on(Select.Changed)
    @on(Checkbox.Changed)
    def field_changed(self, event):
        if not self._loading:
            self._format_touched = event.control.id != "file-path"
        self._changed()

    async def refresh_preview(self):
        path = self.query_one("#file-path", Input).value
        if not path:
            return
        try:
            fmt = self.format_value() if self._format_touched else None
        except (ValueError, KeyError) as error:
            self.query_one("#format-error", Static).update(safe_text(str(error), 1000))
            return
        await self.app.open_file(Path(path), fmt=fmt, dialog=self, serial=self._serial)

    @on(Input.Submitted, "#file-path")
    async def path_submitted(self):
        # A newly typed path starts with delimiter detection; other edits are explicit.
        if self._timer:
            self._timer.stop()
        await self.app.open_file(
            Path(self.query_one("#file-path", Input).value), dialog=self, serial=self._serial
        )

    @on(Button.Pressed, "#preview-format")
    async def preview_pressed(self):
        await self.refresh_preview()

    @on(Button.Pressed, "#confirm-format")
    async def confirm_pressed(self):
        if self._timer:
            self._timer.stop()
        try:
            fmt = self.format_value() if self._format_touched else None
        except ValueError as error:
            self.query_one("#format-error", Static).update(safe_text(str(error), 1000))
            return
        await self.app.confirm_format(fmt, path=Path(self.query_one("#file-path", Input).value))

    @on(Button.Pressed, "#cancel-format")
    async def cancel_pressed(self):
        await self.action_dismiss_format()

    async def action_dismiss_format(self):
        if self._timer:
            self._timer.stop()
        await self.app.cancel_operation()
        self.dismiss()


class GoToDialog(ModalScreen):
    BINDINGS: ClassVar = [("escape", "close", "Close")]
    DEFAULT_CSS = """
    GoToDialog { align: center middle; }
    #goto-box { width: 50; height: auto; border: thick $accent;
                padding: 1 2; background: $surface; }
    #goto-error { height: auto; color: $warning; }
    """

    def compose(self):
        with Vertical(id="goto-box"):
            yield Static("Go to CSV record (1-based)")
            yield LiteralInput(placeholder="Record number", type="integer", id="record-number")
            yield Static("", id="goto-error", markup=False)
            yield Button("Go", id="go-record", variant="primary")

    def on_mount(self):
        self.query_one(Input).focus()

    @on(Input.Submitted)
    @on(Button.Pressed)
    async def go(self):
        try:
            row = int(self.query_one(Input).value)
            if row < 1:
                raise ValueError()
        except ValueError:
            self.query_one("#goto-error", Static).update("Enter a positive record number")
            return
        self.dismiss()
        await self.app.navigate_to(row - 1, self.app.cursor_column)

    def action_close(self):
        self.dismiss()


@dataclass
class Job:
    generation: int
    label: str
    token: Cancellation
    task: asyncio.Task | None = None
    navigation: bool = False
    target: tuple[int, int] | None = None


class CsvTerminalApp(App):
    TITLE = "CSV Workbench — Terminal"
    CSS = """
    #toolbar { height: 3; }
    #toolbar Button { min-width: 8; width: auto; margin-right: 1; }
    #csv-grid { height: 1fr; }
    #status { height: auto; min-height: 2; max-height: 4; padding: 0 1; }
    """
    BINDINGS: ClassVar = [
        Binding("ctrl+o", "open", "Open"),
        Binding("ctrl+g", "goto", "Go to record"),
        Binding("f6", "count", "Count"),
        Binding("escape", "cancel", "Cancel operation"),
        Binding("ctrl+q", "quit", "Quit", priority=True),
    ]

    def __init__(self, initial_path=None):
        super().__init__()
        self.initial_path = initial_path
        self._state = None
        self.preview = None
        self.source_changed = False
        self.message = "Open a CSV/TSV file with Ctrl+O"
        self.job = None
        self._generation = 0
        self._tasks = set()
        self._jobs = []
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="csv-terminal")
        self._terminal_closing = False
        self._rendering = False
        self._grid = None
        self._status = None

    @property
    def document(self):
        return self._state.document if self._state else None

    @property
    def page(self):
        return self._state.page if self._state else None

    @page.setter
    def page(self, value):
        self._state.set_page(value)

    @property
    def total(self):
        return self._state.total if self._state else None

    @total.setter
    def total(self, value):
        self._state.total = value

    @property
    def cursor_row(self):
        return self._state.row if self._state else 0

    @cursor_row.setter
    def cursor_row(self, value):
        self._state.row = value

    @property
    def cursor_column(self):
        return self._state.column if self._state else 0

    @cursor_column.setter
    def cursor_column(self, value):
        self._state.column = value

    @property
    def navigation_row(self):
        if self.job and self.job.generation == self._generation and self.job.target:
            return self.job.target[0]
        return self.cursor_row

    @property
    def navigation_column(self):
        if self.job and self.job.generation == self._generation and self.job.target:
            return self.job.target[1]
        return self.cursor_column

    @property
    def busy(self):
        return self.job is not None

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="toolbar"):
            yield Button("Open", id="open-file")
            yield Button("First", id="first-record")
            yield Button("Last", id="last-record")
            yield Button("Go to", id="goto-record")
            yield Button("Count", id="count-records")
            yield Button("Cancel", id="cancel-operation")
        yield CsvGrid(id="csv-grid", cursor_type="cell", zebra_stripes=True)
        yield Static("", id="status", markup=False)
        yield Footer()

    async def on_mount(self):
        self._grid = self.query_one("#csv-grid", CsvGrid)
        self._status = self.query_one("#status", Static)
        self._grid.focus()
        self._render_status()
        if self.initial_path is not None:
            await self.open_file(Path(self.initial_path))

    def _start_operation(self, label, work, success, *, current_source=False, navigation=False):
        if self._terminal_closing:
            return
        if self.job:
            self.job.token.cancel()
        self._generation += 1
        job = Job(self._generation, label, Cancellation(), navigation=navigation)
        self.job = job
        self._jobs.append(job)
        self.message = label
        job.task = asyncio.create_task(self._perform(job, work, success, current_source))
        self._tasks.add(job.task)
        job.task.add_done_callback(self._tasks.discard)
        self._render_status()
        return job

    async def _perform(self, job, work, success, current_source):
        def run():
            job.token.check()
            result = work(job.token)
            job.token.check()
            return result

        try:
            result = await asyncio.get_running_loop().run_in_executor(self._executor, run)
        except (CancelledError, asyncio.CancelledError):
            if self.job is job:
                self.job = None
                self.message = "Operation cancelled"
        except Exception as error:  # noqa: BLE001 - report worker errors without killing the TUI
            if self.job is job and job.generation == self._generation:
                self.job = None
                self.message = safe_text(str(error), 1000)
                if current_source and isinstance(error, SourceChangedError):
                    self.source_changed = True
                    self.message += " — reopen the file to continue reading"
                if isinstance(self.screen, FormatDialog):
                    self.screen.query_one("#format-error", Static).update(self.message)
        else:
            if (
                self.job is job
                and job.generation == self._generation
                and not self._terminal_closing
            ):
                self.job = None
                outcome = success(result)
                if inspect.isawaitable(outcome):
                    await outcome
        finally:
            if self.job is job:
                self.job = None
                if job.token.cancelled:
                    self.message = "Operation cancelled"
            self._jobs.remove(job)
            self._render_status()

    async def wait_idle(self):
        """Wait for all readers, including cancelled generations, to release resources."""
        while self._tasks:
            await asyncio.gather(*tuple(self._tasks))
        await asyncio.sleep(0)

    async def cancel_operation(self):
        if self.job:
            self._generation += 1
            self.job.token.cancel()
            self.message = "Cancelling operation…"
            self._render_status()

    async def open_file(self, path, fmt=None, *, dialog=None, serial=None):
        async def ready(preview):
            if dialog is not None and (not dialog.is_mounted or dialog._serial != serial):
                return
            self.preview = preview
            self.message = "Choose format and confirm Open"
            if dialog is None:
                await self.push_screen(FormatDialog(preview.path, preview))
            else:
                # Detection may select a new delimiter; suppress its initial change events.
                dialog._loading = True
                dialog.query_one("#delimiter", Input).value = (
                    "\\t" if preview.fmt.delimiter == "\t" else preview.fmt.delimiter
                )
                dialog.call_after_refresh(setattr, dialog, "_loading", False)
                dialog.show_preview(preview)

        self._start_operation(
            "Reading format preview…",
            lambda token: inspect_format(Path(path), token, fmt=fmt),
            ready,
        )

    async def confirm_format(self, fmt, *, path=None):
        path = path or (self.preview.path if self.preview else None)
        if path is None:
            self.message = "Choose a file first"
            self._render_status()
            return
        if isinstance(self.screen, FormatDialog):
            if self.screen._timer:
                self.screen._timer.stop()
            self.screen.dismiss()

        def opened(result):
            self._state = TableState(*result)
            self.total = None
            self.cursor_row = self.cursor_column = 0
            self.source_changed = False
            self.message = "File opened"
            self._render_page()
            self._grid.focus()
            self._schedule_count()

        def prepare(token):
            actual_format = fmt if fmt is not None else inspect_format(path, token).fmt
            return open_document(path, actual_format, token)

        self._start_operation("Opening CSV…", prepare, opened)

    def _schedule_count(self, *, end=False):
        document = self.document
        if document is None or self.source_changed:
            return

        def counted(total):
            self.total = total
            self.message = f"Counted {total:,} records"
            if end:
                self._schedule_page(max(0, total - 1), self.cursor_column)

        self._start_operation(
            "Counting records…",
            lambda token: document_count(document, token),
            counted,
            current_source=True,
            navigation=end,
        )

    async def count_all(self, force=False):
        if self.document and not self.source_changed:
            if self.total is None or force:
                self._schedule_count()
            else:
                self.message = f"Total records: {self.total:,}"
                self._render_status()

    async def goto_end(self):
        if self.document is None or self.source_changed:
            return
        if self.total is None:
            self._schedule_count(end=True)
        else:
            await self.navigate_to(max(0, self.total - 1), self.cursor_column)

    async def navigate_to(self, row, column=0):
        if self.document is None:
            return
        row = max(0, row)
        column = min(max(0, column), max(0, len(self.document.columns) - 1))
        if self.total is not None:
            row = min(row, max(0, self.total - 1))
        if self._state.contains(row, column):
            if self.job and self.job.navigation:
                await self.cancel_operation()
            self.cursor_row, self.cursor_column = row, column
            self._move_cursor()
            self._render_status()
            return
        if self.source_changed:
            self.message = "Source changed — reopen the file to continue reading"
            self._render_status()
            return
        if (
            self.job
            and self.job.navigation
            and self.job.target
            and self.job.generation == self._generation
            and self._state.page_offset(row) == self._state.page_offset(self.job.target[0])
            and self._state.column_offset(column) == self._state.column_offset(self.job.target[1])
        ):
            self.job.target = (row, column)
            return
        self._schedule_page(row, column)

    def _schedule_page(self, row, column):
        document = self.document
        offset = self._state.page_offset(row)
        column_offset = self._state.column_offset(column)

        def loaded(page):
            target_row, target_column = job.target
            if not page.rows and target_row:
                # A jump beyond EOF requires an exact count, not a fictional cursor.
                self._schedule_count(end=True)
                return
            self.page = page
            self.cursor_row = min(target_row, page.offset + max(0, len(page.rows) - 1))
            self.cursor_column = target_column
            if not page.has_more:
                self.total = page.offset + len(page.rows)
            self.message = "Page loaded"
            self._render_page()

        job = self._start_operation(
            "Reading records…",
            lambda token: load_page(document, offset, column_offset, token),
            loaded,
            current_source=True,
            navigation=True,
        )
        if job:
            job.target = (row, column)

    def _render_page(self):
        if not self._grid or not self.page:
            return
        self._rendering = True
        self._grid.clear(columns=True)
        for column in self.page.columns:
            self._grid.add_column(Text(safe_text(column)), width=24)
        for index, row in enumerate(self.page.rows):
            self._grid.add_row(
                *(Text(safe_text(value)) for value in row), label=str(self.page.offset + index + 1)
            )
        self._move_cursor()
        self._rendering = False
        self._render_status()

    def _move_cursor(self):
        if self.page and self.page.rows:
            self._grid.move_cursor(
                row=self.cursor_row - self.page.offset,
                column=self.cursor_column - self.page.column_offset,
            )

    @on(DataTable.CellHighlighted, "#csv-grid")
    def highlighted(self, event):
        if self.page and not self._rendering:
            row, column = event.coordinate
            if row < len(self.page.rows) and column < len(self.page.columns):
                self.cursor_row = self.page.offset + row
                self.cursor_column = self.page.column_offset + column
                self._render_status()

    def _render_status(self):
        if self._status is None or self._terminal_closing:
            return
        message = safe_text(self.message, 1000)
        if self.document:
            total = f"{self.total:,}" if self.total is not None else "unknown (Count / F6)"
            rows = len(self.page.rows) if self.page else 0
            columns = len(self.page.columns) if self.page else 0
            position = self.cursor_row + 1 if rows else 0
            details = (
                f"{safe_text(str(self.document.path), 200)} | "
                f"File: {self.document.size_bytes:,} bytes | Total: {total} | "
                f"Record: {position:,} | Column: {self.cursor_column + 1:,}/"
                f"{len(self.document.columns):,} | Buffered: {rows} rows × {columns} columns"
            )
            self._status.update(Text(details + "\n" + message))
        else:
            self._status.update(Text(message))

    async def action_open(self):
        await self.cancel_operation()
        self.push_screen(FormatDialog())

    def action_goto(self):
        if self.document:
            self.push_screen(GoToDialog())

    async def action_count(self):
        await self.count_all(force=True)

    async def action_cancel(self):
        await self.cancel_operation()

    @on(Button.Pressed)
    async def toolbar_pressed(self, event):
        if event.button.id == "open-file":
            await self.action_open()
        elif event.button.id == "first-record":
            await self.navigate_to(0, self.cursor_column)
        elif event.button.id == "last-record":
            await self.goto_end()
        elif event.button.id == "goto-record":
            self.action_goto()
        elif event.button.id == "count-records":
            await self.count_all(force=True)
        elif event.button.id == "cancel-operation":
            await self.cancel_operation()

    async def _shutdown_terminal_jobs(self):
        if not self._terminal_closing:
            self._terminal_closing = True
            self._generation += 1
            for job in self._jobs:
                job.token.cancel()
            await self.wait_idle()
            self._executor.shutdown(wait=False, cancel_futures=True)

    async def action_quit(self):
        await self._shutdown_terminal_jobs()
        self.exit()

    async def on_unmount(self):
        await self._shutdown_terminal_jobs()

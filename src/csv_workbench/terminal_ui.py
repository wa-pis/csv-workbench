"""Terminal CSV client; importing this module never loads Qt."""

import asyncio
import csv
import inspect
import io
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
from textual.widgets import (
    Button,
    Checkbox,
    DataTable,
    Footer,
    Header,
    Input,
    Select,
    SelectionList,
    Static,
    TextArea,
)

from csv_workbench.core import CSV_ENCODINGS, Cancellation, CsvFormat, Selection
from csv_workbench.terminal_edits import (
    EditHistory,
    prepare_clear,
    prepare_edit,
    prepare_fill,
    prepare_history,
    save_document,
)
from csv_workbench.terminal_model import (
    SourceChangedError,
    TableState,
    document_count,
    export_selection,
    find_in_document,
    inspect_format,
    load_distinct_page,
    load_page,
    load_view_page,
    open_document,
    prepare_distinct,
    prepare_view,
    safe_text,
    view_count,
)


def encode_edit_value(value):
    """Use explicit escapes so a single-line editor preserves multiline cells."""
    escaped = {"\\": "\\\\", "\n": "\\n", "\r": "\\r", "\t": "\\t"}
    return "".join(
        escaped.get(char, f"\\u{ord(char):04x}" if ord(char) < 32 else char) for char in value
    )


def decode_edit_value(value):
    output = []
    index = 0
    escaped = {"\\": "\\", "n": "\n", "r": "\r", "t": "\t"}
    while index < len(value):
        char = value[index]
        if char != "\\":
            output.append(char)
            index += 1
            continue
        index += 1
        if index < len(value) and value[index] in escaped:
            output.append(escaped[value[index]])
            index += 1
        elif index < len(value) and value[index] == "u" and index + 4 < len(value):
            try:
                output.append(chr(int(value[index + 1 : index + 5], 16)))
            except ValueError as error:
                raise ValueError("Invalid \\uXXXX escape") from error
            index += 5
        else:
            raise ValueError("Use \\\\, \\n, \\r, \\t or \\uXXXX for escapes")
    return "".join(output)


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


class LiteralTextArea(TextArea):
    """Display pasted control characters without emitting terminal sequences."""

    def get_line(self, line_index):
        value = self.document.get_line(line_index)
        return Text(
            "".join(
                chr(0x2400 + ord(char))
                if ord(char) < 32 and char != "\t"
                else "␡"
                if ord(char) == 127
                else "�"
                if 128 <= ord(char) < 160 or unicodedata.category(char) == "Cf"
                else char
                for char in value
            ),
            end="",
            no_wrap=True,
        )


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
                column = 0 if event.key == "home" else len(self.app.columns) - 1
                await self.app.navigate_to(self.app.cursor_row, column)
        elif event.key in {"enter", "f2"}:
            event.stop()
            event.prevent_default()
            await self.app.action_edit()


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
        self._timer = None
        self._serial = 0
        self._format_touched = preview is not None
        self._observed_fields = None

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
        self._observed_fields = self.field_values()
        self.show_preview(self.preview)
        self.query_one("#file-path", Input).focus()

    def field_values(self):
        return (
            self.query_one("#file-path", Input).value,
            self.query_one("#delimiter", Input).value,
            self.query_one("#encoding", Select).value,
            self.query_one("#quote", Input).value,
            self.query_one("#header", Checkbox).value,
        )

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
        self._observed_fields = self.field_values()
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
        self._serial += 1
        if self._timer:
            self._timer.stop()
            self._timer = None
        # A partial path is not a request to read the filesystem. Only format
        # changes to an accepted preview retain automatic refresh.
        if self.preview is not None:
            serial, fields = self._serial, self.field_values()

            async def refresh_current():
                if (
                    self.is_mounted
                    and self.app.screen is self
                    and self._serial == serial
                    and self.field_values() == fields
                    and self.preview is not None
                ):
                    self._timer = None
                    await self.refresh_preview()

            self._timer = self.set_timer(0.25, refresh_current)

    @on(Input.Changed)
    @on(Select.Changed)
    @on(Checkbox.Changed)
    def field_changed(self, event):
        if self._observed_fields is None:
            return
        values = self.field_values()
        previous, self._observed_fields = self._observed_fields, values
        if previous == values:
            return
        if values[0] != previous[0]:
            self._format_touched = values[1:] != previous[1:]
            self.preview = None
            self.query_one("#format-preview", DataTable).clear(columns=True)
            self.query_one("#format-error", Static).update("")
            self.app.message = "Choose a file and press Preview or Open"
            self.app._render_status()
        else:
            self._format_touched = True
        self._changed()

    def path_value(self):
        value = self.query_one("#file-path", Input).value
        if not value:
            self.query_one("#format-error", Static).update("Enter a file path first")
            return None
        return Path(value)

    async def refresh_preview(self):
        if self._timer:
            self._timer.stop()
            self._timer = None
        path = self.path_value()
        if path is None:
            return
        try:
            fmt = self.format_value() if self._format_touched else None
        except (ValueError, KeyError) as error:
            self.query_one("#format-error", Static).update(safe_text(str(error), 1000))
            return
        await self.app.open_file(path, fmt=fmt, dialog=self, serial=self._serial)

    @on(Input.Submitted, "#file-path")
    async def path_submitted(self):
        await self.refresh_preview()

    @on(Button.Pressed, "#preview-format")
    async def preview_pressed(self):
        await self.refresh_preview()

    @on(Button.Pressed, "#confirm-format")
    async def confirm_pressed(self):
        if self._timer:
            self._timer.stop()
        path = self.path_value()
        if path is None:
            return
        try:
            fmt = self.format_value() if self._format_touched else None
        except ValueError as error:
            self.query_one("#format-error", Static).update(safe_text(str(error), 1000))
            return
        await self.app.confirm_format(fmt, path=path)

    @on(Button.Pressed, "#cancel-format")
    async def cancel_pressed(self):
        await self.action_dismiss_format()

    async def action_dismiss_format(self):
        if self._timer:
            self._timer.stop()
        await self.app.cancel_operation()
        self.app._replace_approved_history = None
        self.dismiss()


FILTER_OPERATORS = (
    ("Contains (ignore case)", "contains"),
    ("Equals (exact text)", "equals"),
    ("Does not equal", "not_equals"),
    ("Is NULL", "is_null"),
    ("Is not NULL", "not_null"),
    ("Is empty string", "is_empty"),
    ("Is not empty string", "not_empty"),
)


def column_options(columns):
    # Select labels are Rich renderables; names are data, never markup or ANSI.
    return [(Text(safe_text(column)), column) for column in columns]


class FilterRow(Vertical):
    DEFAULT_CSS = """
    FilterRow { height: 6; }
    FilterRow Horizontal { height: 3; }
    FilterRow Select { width: 1fr; }
    FilterRow Button { min-width: 5; width: 5; }
    """

    def __init__(self, columns, column=None, operator="contains", value=""):
        super().__init__()
        self.columns = columns
        self.column = column or columns[0]
        self.operator = operator
        self.value = value

    def compose(self):
        with Horizontal():
            yield Select(
                column_options(self.columns),
                value=self.column,
                allow_blank=False,
                classes="filter-column",
            )
            yield Select(
                FILTER_OPERATORS,
                value=self.operator,
                allow_blank=False,
                classes="filter-operator",
            )
            yield Button("−", classes="remove-filter", tooltip="Remove condition")
        yield LiteralInput(
            self.value,
            placeholder="Literal value (empty allowed for Equals)",
            classes="filter-value",
            disabled=self.operator not in {"contains", "equals", "not_equals"},
        )

    @on(Select.Changed, ".filter-operator")
    def operator_changed(self, event):
        self.query_one(".filter-value", Input).disabled = event.value not in {
            "contains",
            "equals",
            "not_equals",
        }


class SortRow(Horizontal):
    DEFAULT_CSS = """
    SortRow { height: 3; }
    SortRow Select { width: 1fr; }
    SortRow Button { min-width: 5; width: 5; }
    """

    def __init__(self, columns, column=None, descending=False):
        super().__init__()
        self.columns = columns
        self.column = column or columns[0]
        self.descending = descending

    def compose(self):
        yield Select(
            column_options(self.columns),
            value=self.column,
            allow_blank=False,
            classes="sort-column",
        )
        yield Select(
            [("Ascending", False), ("Descending", True)],
            value=self.descending,
            allow_blank=False,
            classes="sort-direction",
        )
        yield Button("−", classes="remove-sort", tooltip="Remove sort key")


class QueryDialog(ModalScreen):
    """Edit a draft; only a successfully prepared complete view is published."""

    BINDINGS: ClassVar = [Binding("escape", "close", "Close", priority=True)]
    DEFAULT_CSS = """
    QueryDialog { align: center middle; }
    #query-box { width: 94%; max-width: 110; height: 94%; border: thick $accent;
                 background: $surface; padding: 1 2; }
    #query-fields { height: 1fr; min-height: 3; }
    #filter-rows, #sort-rows { height: auto; }
    #visible-columns { height: 8; }
    #column-actions { height: 3; }
    #query-error { height: auto; min-height: 1; color: $warning; }
    #query-buttons { height: 3; }
    #query-buttons Button { min-width: 10; margin-right: 1; }
    #query-fields > Button { margin-bottom: 1; }
    """

    def __init__(self, columns, selection=None):
        super().__init__()
        self.columns = tuple(columns)
        self.selection = selection or Selection()

    def compose(self):
        with Vertical(id="query-box"):
            yield Static("Columns, filters and sorting — entire CSV")
            with VerticalScroll(id="query-fields"):
                yield Static("Visible columns (source order)")
                chosen = self.selection.visible_columns
                yield SelectionList(
                    *(
                        (Text(safe_text(column)), column, chosen is None or column in chosen)
                        for column in self.columns
                    ),
                    id="visible-columns",
                )
                with Horizontal(id="column-actions"):
                    yield Button("All columns", id="all-columns")
                    yield Button("None", id="no-columns")
                yield Static("Combine conditions")
                yield Select(
                    [("All conditions (AND)", False), ("Any condition (OR)", True)],
                    value=self.selection.match_any,
                    allow_blank=False,
                    id="filter-mode",
                )
                yield Static(
                    "Contains ignores case; Equals matches exact text. NULL and empty differ."
                )
                with Vertical(id="filter-rows"):
                    for column, value in self.selection.filters:
                        yield FilterRow(self.columns, column, "contains", value)
                    for column, operator, value in self.selection.exact_filters:
                        if value is None:
                            operator = "is_null" if operator == "equals" else "not_null"
                        elif value == "":
                            operator = "is_empty" if operator == "equals" else "not_empty"
                        yield FilterRow(self.columns, column, operator, value or "")
                yield Button("Add condition", id="add-filter")
                yield Static(
                    "Sort keys, highest priority first. Text order; NULL last; ties keep source order."
                )
                with Vertical(id="sort-rows"):
                    for column, descending in self.selection.sort_keys:
                        yield SortRow(self.columns, column, descending)
                yield Button("Add sort key", id="add-sort")
            yield Static("", id="query-error", markup=False)
            with Horizontal(id="query-buttons"):
                yield Button("Apply", id="apply-query", variant="primary")
                yield Button("Reset", id="reset-query")
                yield Button("Cancel", id="cancel-query")

    def selection_value(self):
        selected = set(self.query_one("#visible-columns", SelectionList).selected)
        visible = tuple(column for column in self.columns if column in selected)
        if not visible:
            raise ValueError("Select at least one visible column.")
        filters, exact, keys = [], [], []
        for row in self.query(FilterRow):
            column = row.query_one(".filter-column", Select).value
            operator = row.query_one(".filter-operator", Select).value
            value = row.query_one(".filter-value", Input).value
            if column not in self.columns:
                raise ValueError("Choose a column for every filter.")
            if operator == "contains":
                if not value:
                    raise ValueError("Enter text for Contains, or remove the condition.")
                filters.append((column, value))
            elif operator in {"equals", "not_equals"}:
                exact.append((column, operator, value))
            elif operator in {"is_null", "not_null", "is_empty", "not_empty"}:
                exact.append(
                    (
                        column,
                        "not_equals" if operator.startswith("not_") else "equals",
                        None if operator.endswith("null") else "",
                    )
                )
            else:
                raise ValueError("Choose a filter operation.")
        for row in self.query(SortRow):
            column = row.query_one(".sort-column", Select).value
            descending = row.query_one(".sort-direction", Select).value
            if column not in self.columns or not isinstance(descending, bool):
                raise ValueError("Choose a column and direction for every sort key.")
            if column in {name for name, _ in keys}:
                raise ValueError("A sort column can appear only once.")
            keys.append((column, descending))
        first, *extra = keys or [(None, False)]
        return Selection(
            filters=tuple(filters),
            exact_filters=tuple(exact),
            match_any=self.query_one("#filter-mode", Select).value,
            sort_column=first[0],
            descending=first[1],
            extra_sort=tuple(extra),
            visible_columns=None if visible == self.columns else visible,
            column_order=self.selection.column_order,
        )

    @on(Button.Pressed, "#all-columns")
    def all_columns(self):
        self.query_one("#visible-columns", SelectionList).select_all()

    @on(Button.Pressed, "#no-columns")
    def no_columns(self):
        self.query_one("#visible-columns", SelectionList).deselect_all()

    @on(Button.Pressed, "#add-filter")
    async def add_filter(self):
        row = FilterRow(self.columns)
        await self.query_one("#filter-rows").mount(row)
        row.scroll_visible()
        row.query_one(".filter-value", Input).focus()

    @on(Button.Pressed, "#add-sort")
    async def add_sort(self):
        used = {row.query_one(".sort-column", Select).value for row in self.query(SortRow)}
        column = next((name for name in self.columns if name not in used), self.columns[0])
        row = SortRow(self.columns, column)
        await self.query_one("#sort-rows").mount(row)
        row.scroll_visible()
        row.query_one(".sort-column", Select).focus()

    @on(Button.Pressed, ".remove-filter")
    async def remove_filter(self, event):
        await event.button.parent.parent.remove()

    @on(Button.Pressed, ".remove-sort")
    async def remove_sort(self, event):
        await event.button.parent.remove()

    @on(Button.Pressed, "#apply-query")
    async def apply(self):
        try:
            selection = self.selection_value()
        except ValueError as error:
            self.query_one("#query-error", Static).update(safe_text(str(error), 1000))
            return
        self.dismiss()
        await self.app.apply_selection(selection)

    @on(Button.Pressed, "#reset-query")
    async def reset(self):
        self.dismiss()
        await self.app.apply_selection(Selection())

    @on(Button.Pressed, "#cancel-query")
    def action_close(self):
        self.dismiss()


class FindDialog(ModalScreen):
    BINDINGS: ClassVar = [Binding("escape", "close", "Close", priority=True)]
    DEFAULT_CSS = """
    FindDialog { align: center middle; }
    #find-box { width: 70; max-width: 94%; height: auto; border: thick $accent;
                background: $surface; padding: 1 2; }
    #find-buttons { height: 3; }
    #find-buttons Button { min-width: 10; margin-right: 1; }
    #find-error { height: auto; max-height: 3; color: $warning; }
    """

    def __init__(self, value=""):
        super().__init__()
        self.value = value

    def compose(self):
        with Vertical(id="find-box"):
            yield Static("Find in all visible columns of the entire selection")
            yield LiteralInput(self.value, placeholder="Literal text, ignores case", id="find-text")
            yield Static("", id="find-error", markup=False)
            with Horizontal(id="find-buttons"):
                yield Button("Previous", id="find-previous")
                yield Button("Next", id="find-next", variant="primary")
                yield Button("Cancel", id="cancel-find")

    def on_mount(self):
        self.query_one(Input).focus()

    @on(Input.Submitted, "#find-text")
    @on(Button.Pressed, "#find-next")
    async def next(self):
        await self.start(True)

    @on(Button.Pressed, "#find-previous")
    async def previous(self):
        await self.start(False)

    async def start(self, forward):
        value = self.query_one("#find-text", Input).value
        if not value:
            self.query_one("#find-error", Static).update("Enter text to find")
            return
        self.dismiss()
        await self.app.find_text(value, forward=forward, new_search=True)

    @on(Button.Pressed, "#cancel-find")
    def action_close(self):
        self.dismiss()


class UniqueDialog(ModalScreen):
    BINDINGS: ClassVar = [Binding("escape", "close", "Close", priority=True)]
    DEFAULT_CSS = """
    UniqueDialog { align: center middle; }
    #unique-box { width: 94%; max-width: 110; height: 94%; border: thick $accent;
                  background: $surface; padding: 1 2; }
    #unique-fields { height: 3; }
    #unique-fields Select { width: 1fr; }
    #unique-fields Button { min-width: 10; }
    #unique-table { height: 1fr; min-height: 3; }
    #unique-status { height: auto; min-height: 2; max-height: 3; }
    #unique-buttons { height: 3; }
    #unique-buttons Button { min-width: 10; margin-right: 1; }
    """

    def __init__(self, columns, column):
        super().__init__()
        self.columns = columns
        self.column = column
        self.result = None
        self.page = None
        self.closed = False

    def compose(self):
        with Vertical(id="unique-box"):
            yield Static("Unique values and frequencies — entire current selection")
            with Horizontal(id="unique-fields"):
                yield Select(
                    column_options(self.columns),
                    value=self.column,
                    allow_blank=False,
                    id="unique-column",
                )
                yield Button("Count values", id="count-unique", variant="primary")
            yield DataTable(id="unique-table", cursor_type="cell", zebra_stripes=True)
            yield Static("Choose a column and Count values", id="unique-status", markup=False)
            with Horizontal(id="unique-buttons"):
                yield Button("Previous", id="unique-previous", disabled=True)
                yield Button("Next", id="unique-next", disabled=True)
                yield Button("Cancel work", id="cancel-unique")
                yield Button("Close", id="close-unique")

    def show_page(self, page):
        self.page = page
        table = self.query_one("#unique-table", DataTable)
        table.clear(columns=True)
        for column in page.columns:
            table.add_column(Text(safe_text(column)), width=28)
        for index, row in enumerate(page.rows):
            table.add_row(
                *(Text(safe_text(value)) for value in row), label=str(page.offset + index + 1)
            )
        self.query_one("#unique-previous", Button).disabled = page.offset == 0
        self.query_one("#unique-next", Button).disabled = not page.has_more
        first = page.offset + 1 if page.rows else 0
        last = page.offset + len(page.rows)
        self.query_one("#unique-status", Static).update(
            f"{safe_text(self.result.source_column, 80)} | "
            f"Values {first:,}–{last:,} / {self.result.total:,} | "
            "NULL and empty are separate; Value order, NULL last"
        )

    @on(Button.Pressed, "#count-unique")
    async def count(self):
        await self.app.count_unique(self)

    @on(Button.Pressed, "#unique-previous")
    async def previous(self):
        if self.page:
            await self.app.unique_page(self, max(0, self.page.offset - 200))

    @on(Button.Pressed, "#unique-next")
    async def next(self):
        if self.page and self.page.has_more:
            await self.app.unique_page(self, self.page.offset + 200)

    @on(Button.Pressed, "#cancel-unique")
    async def cancel_work(self):
        await self.app.cancel_operation()

    @on(Button.Pressed, "#close-unique")
    async def action_close(self):
        self.closed = True
        await self.app.cancel_operation()
        self.app.release_distinct(self.result)
        self.result = None
        self.dismiss()
        await self.app._cleanup_retired_views()


class ExportDialog(ModalScreen):
    BINDINGS: ClassVar = [Binding("escape", "close", "Close", priority=True)]
    DEFAULT_CSS = """
    ExportDialog { align: center middle; }
    #export-box { width: 94%; max-width: 100; height: 94%; border: thick $accent;
                  background: $surface; padding: 1 2; }
    #export-fields { height: 1fr; min-height: 3; }
    #export-fields Input, #export-fields Select { margin-bottom: 1; }
    #export-error { height: auto; min-height: 1; max-height: 3; color: $warning; }
    #export-buttons { height: 3; }
    #export-buttons Button { min-width: 12; margin-right: 1; }
    """

    def __init__(self, path):
        super().__init__()
        self.path = path

    def compose(self):
        with Vertical(id="export-box"):
            yield Static("Export all rows and chosen columns of the current selection")
            with VerticalScroll(id="export-fields"):
                yield Static("Destination path")
                yield LiteralInput(str(self.path), id="export-path")
                yield Static("Format")
                yield Select(
                    [("CSV", ","), ("TSV", "\t")], value=",", allow_blank=False, id="export-kind"
                )
                yield Static("Delimiter (use \\t for TSV)")
                yield LiteralInput(",", id="export-delimiter")
                yield Static("Encoding")
                options = [("UTF-8 (no BOM)", "default"), ("UTF-8 with BOM", "utf-8-sig")]
                options.extend(
                    (label, encoding)
                    for label, encoding in CSV_ENCODINGS.items()
                    if encoding not in {None, "utf-8-sig"}
                )
                yield Select(options, value="default", allow_blank=False, id="export-encoding")
                yield Static("Quote character")
                yield LiteralInput('"', id="export-quote")
                yield Checkbox("Include header", value=True, id="export-header")
                yield Checkbox("Confirm overwrite of this destination", id="export-overwrite")
            yield Static("", id="export-error", markup=False)
            with Horizontal(id="export-buttons"):
                yield Button("Export", id="confirm-export", variant="primary")
                yield Button("Cancel", id="cancel-export")

    @on(Select.Changed, "#export-kind")
    def kind_changed(self, event):
        self.query_one("#export-delimiter", Input).value = "\\t" if event.value == "\t" else ","

    @on(Input.Changed, "#export-path")
    def path_changed(self):
        self.query_one("#export-overwrite", Checkbox).value = False

    @on(Button.Pressed, "#confirm-export")
    async def export(self):
        try:
            path = self.query_one("#export-path", Input).value
            if not path:
                raise ValueError("Enter a destination path")
            destination = Path(path).expanduser().absolute()
            delimiter = self.query_one("#export-delimiter", Input).value
            encoding = self.query_one("#export-encoding", Select).value
            fmt = CsvFormat(
                "\t" if delimiter == "\\t" else delimiter,
                self.query_one("#export-header", Checkbox).value,
                None if encoding == "default" else encoding,
                self.query_one("#export-quote", Input).value,
            )
            overwrite = self.query_one("#export-overwrite", Checkbox).value
            if destination.exists() and not overwrite:
                raise ValueError("Destination exists. Select Confirm overwrite to replace it.")
        except (ValueError, OSError) as error:
            self.query_one("#export-error", Static).update(safe_text(str(error), 1000))
            return
        self.dismiss()
        await self.app.export_current(destination, fmt, overwrite=overwrite)

    @on(Button.Pressed, "#cancel-export")
    def action_close(self):
        self.dismiss()


class CellEditDialog(ModalScreen):
    BINDINGS: ClassVar = [Binding("escape", "close", "Close", priority=True)]
    DEFAULT_CSS = """
    CellEditDialog { align: center middle; }
    #cell-edit-box { width: 76; max-width: 94%; height: auto; max-height: 94%;
                     border: thick $accent; background: $surface; padding: 1 2; }
    #cell-edit-error { height: auto; max-height: 3; color: $warning; }
    #cell-edit-buttons { height: 3; }
    #cell-edit-buttons Button { min-width: 12; margin-right: 1; }
    """

    def __init__(self, row, column, name, value):
        super().__init__()
        self.row, self.column, self.column_name, self.value = row, column, name, value

    def compose(self):
        with Vertical(id="cell-edit-box"):
            yield Static(Text(f"Edit record {self.row + 1:,} — {safe_text(self.column_name)}"))
            yield Static("Escapes: \\\\ literal backslash, \\n newline, \\r, \\t, \\uXXXX")
            yield LiteralInput(encode_edit_value(self.value or ""), id="cell-edit-value")
            yield Checkbox(
                "NULL (unchecked + blank value means empty string)",
                value=self.value is None,
                id="cell-edit-null",
            )
            yield Static("", id="cell-edit-error", markup=False)
            with Horizontal(id="cell-edit-buttons"):
                yield Button("Apply", id="confirm-cell-edit", variant="primary")
                yield Button("Cancel", id="cancel-cell-edit")

    def on_mount(self):
        self.query_one("#cell-edit-value", Input).focus()

    @on(Input.Submitted, "#cell-edit-value")
    @on(Button.Pressed, "#confirm-cell-edit")
    async def apply(self):
        try:
            value = (
                None
                if self.query_one("#cell-edit-null", Checkbox).value
                else decode_edit_value(self.query_one("#cell-edit-value", Input).value)
            )
        except ValueError as error:
            self.query_one("#cell-edit-error", Static).update(safe_text(str(error)))
            return
        self.dismiss()
        await self.app.edit_cells((self.row, self.column), ((value,),))

    @on(Button.Pressed, "#cancel-cell-edit")
    def action_close(self):
        self.dismiss()


class RangeEditDialog(ModalScreen):
    BINDINGS: ClassVar = [Binding("escape", "close", "Close", priority=True)]
    DEFAULT_CSS = """
    RangeEditDialog { align: center middle; }
    #range-edit-box { width: 94%; max-width: 110; height: 94%;
                      border: thick $accent; background: $surface; padding: 1 2; }
    #range-edit-fields { height: 1fr; min-height: 3; }
    #range-edit-fields Horizontal { height: 3; }
    #range-edit-fields Input { width: 1fr; }
    #range-tsv { height: 7; }
    #range-edit-error { height: auto; max-height: 3; color: $warning; }
    #range-edit-buttons { height: 3; }
    #range-edit-buttons Button { min-width: 10; margin-right: 1; }
    """

    def __init__(self, row, column):
        super().__init__()
        self.row, self.column = row, column

    def compose(self):
        with Vertical(id="range-edit-box"):
            yield Static("Edit a range in the entire current view — one Undo step")
            with VerticalScroll(id="range-edit-fields"):
                yield Static("First / last record and visible column (1-based, inclusive)")
                with Horizontal():
                    yield LiteralInput(str(self.row + 1), type="integer", id="range-first-row")
                    yield LiteralInput(str(self.row + 1), type="integer", id="range-last-row")
                    yield LiteralInput(str(self.column + 1), type="integer", id="range-first-col")
                    yield LiteralInput(str(self.column + 1), type="integer", id="range-last-col")
                yield Static(
                    "Fill value: \\\\, \\n, \\r, \\t, \\uXXXX escapes; blank = empty string"
                )
                yield LiteralInput(id="range-fill-value")
                yield Checkbox("Fill with NULL", id="range-fill-null")
                yield Static(
                    'TSV: literal text, empty fields = empty strings; use "quotes" for multiline fields'
                )
                yield LiteralTextArea(id="range-tsv", soft_wrap=False, show_line_numbers=False)
                yield Static(
                    "Paste TSV fills from the first record/column; dimensions must match the range."
                )
            yield Static("", id="range-edit-error", markup=False)
            with Horizontal(id="range-edit-buttons"):
                yield Button("Fill", id="fill-range", variant="primary")
                yield Button("Clear NULL", id="clear-range")
                yield Button("Paste TSV", id="paste-range")
                yield Button("Cancel", id="cancel-range-edit")

    def bounds(self):
        try:
            first = (
                int(self.query_one("#range-first-row", Input).value) - 1,
                int(self.query_one("#range-first-col", Input).value) - 1,
            )
            last = (
                int(self.query_one("#range-last-row", Input).value) - 1,
                int(self.query_one("#range-last-col", Input).value) - 1,
            )
        except ValueError as error:
            raise ValueError("Enter positive record and column numbers") from error
        if min(*first, *last) < 0 or first[0] > last[0] or first[1] > last[1]:
            raise ValueError("Enter an increasing range of positive record/column numbers")
        if last[1] >= len(self.app.columns) or (
            self.app.total is not None and last[0] >= self.app.total
        ):
            raise ValueError("The range must stay inside the current selection")
        return first, last

    @on(Button.Pressed, "#fill-range")
    @on(Button.Pressed, "#clear-range")
    @on(Button.Pressed, "#paste-range")
    async def apply(self, event):
        try:
            start, end = self.bounds()
            if event.button.id == "paste-range":
                text = self.query_one("#range-tsv", TextArea).text
                if len(text) > 1_048_576:
                    raise ValueError(
                        "TSV input is limited to 1,048,576 characters; use Fill for large ranges"
                    )
                rows = tuple(
                    tuple(row)
                    for row in csv.reader(
                        io.StringIO(text, newline=""),
                        delimiter="\t",
                        strict=True,
                    )
                )
                if (
                    not rows
                    or len(rows) != end[0] - start[0] + 1
                    or any(len(row) != end[1] - start[1] + 1 for row in rows)
                ):
                    raise ValueError("TSV dimensions must exactly match the rectangular range")
                operation = lambda: self.app.edit_cells(start, rows)
            elif event.button.id == "clear-range":
                operation = lambda: self.app.fill_cells(start, end, None, clear=True)
            else:
                value = (
                    None
                    if self.query_one("#range-fill-null", Checkbox).value
                    else decode_edit_value(self.query_one("#range-fill-value", Input).value)
                )
                operation = lambda: self.app.fill_cells(start, end, value)
        except (ValueError, csv.Error) as error:
            self.query_one("#range-edit-error", Static).update(safe_text(str(error), 1000))
            return
        self.dismiss()
        await operation()

    @on(Button.Pressed, "#cancel-range-edit")
    def action_close(self):
        self.dismiss()


class SaveDialog(ModalScreen):
    BINDINGS: ClassVar = [Binding("escape", "close", "Close", priority=True)]
    DEFAULT_CSS = """
    SaveDialog { align: center middle; }
    #save-box { width: 76; max-width: 94%; height: auto; border: thick $accent;
                background: $surface; padding: 1 2; }
    #save-error { height: auto; max-height: 3; color: $warning; }
    #save-buttons { height: 3; }
    #save-buttons Button { min-width: 12; margin-right: 1; }
    """

    def __init__(self, source):
        super().__init__()
        self.source = source

    def compose(self):
        with Vertical(id="save-box"):
            yield Static("Save As — entire CSV in source order, original format")
            yield LiteralInput(
                str(self.source.with_name(self.source.stem + ".edited" + self.source.suffix)),
                id="save-path",
            )
            yield Checkbox("Confirm overwrite of this destination", id="save-overwrite")
            yield Static("", id="save-error", markup=False)
            with Horizontal(id="save-buttons"):
                yield Button("Save As", id="confirm-save", variant="primary")
                yield Button("Cancel", id="cancel-save")

    def on_mount(self):
        self.query_one("#save-path", Input).focus()

    @on(Input.Changed, "#save-path")
    def path_changed(self):
        self.query_one("#save-overwrite", Checkbox).value = False

    @on(Input.Submitted, "#save-path")
    @on(Button.Pressed, "#confirm-save")
    async def save(self):
        try:
            value = self.query_one("#save-path", Input).value
            if not value:
                raise ValueError("Enter a destination path")
            destination = Path(value).expanduser().absolute()
            overwrite = self.query_one("#save-overwrite", Checkbox).value
            if destination.exists() and not overwrite:
                raise ValueError("Destination exists. Select Confirm overwrite to replace it.")
        except (ValueError, OSError) as error:
            self.query_one("#save-error", Static).update(safe_text(str(error), 1000))
            return
        self.dismiss()
        await self.app.save_current(destination, overwrite=overwrite)

    @on(Button.Pressed, "#cancel-save")
    def action_close(self):
        self.dismiss()


class UnsavedDialog(ModalScreen):
    BINDINGS: ClassVar = [Binding("escape", "close", "Cancel", priority=True)]
    DEFAULT_CSS = """
    UnsavedDialog { align: center middle; }
    #unsaved-box { width: 65; max-width: 94%; height: auto; border: thick $warning;
                   background: $surface; padding: 1 2; }
    #unsaved-buttons { height: 3; }
    #unsaved-buttons Button { min-width: 10; margin-right: 1; }
    """

    def __init__(self, continuation):
        super().__init__()
        self.continuation = continuation

    def compose(self):
        with Vertical(id="unsaved-box"):
            yield Static("Unsaved changes — save the entire CSV before continuing?")
            with Horizontal(id="unsaved-buttons"):
                yield Button("Save", id="unsaved-save", variant="primary")
                yield Button("Discard", id="unsaved-discard")
                yield Button("Cancel", id="unsaved-cancel")

    @on(Button.Pressed, "#unsaved-save")
    async def save(self):
        self.dismiss()
        await self.app.save_current(after=self.continuation)

    @on(Button.Pressed, "#unsaved-discard")
    async def discard(self):
        self.dismiss()
        self.app._replace_approved_history = self.app._history
        await self.continuation()

    @on(Button.Pressed, "#unsaved-cancel")
    def action_close(self):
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
class EditOutcome:
    change: object
    page: object
    row: int
    column: int

    @property
    def committed(self):
        return self.change.committed

    def close(self):
        self.change.discard()


@dataclass
class Job:
    generation: int
    label: str
    token: Cancellation
    task: asyncio.Task | None = None
    navigation: bool = False
    target: tuple[int, int] | None = None
    mutation: bool = False


class CsvTerminalApp(App):
    TITLE = "CSV Workbench — Terminal"
    CSS = """
    #toolbar { height: 9; }
    #toolbar Horizontal { height: 3; }
    #toolbar Button { min-width: 8; width: auto; margin-right: 1; }
    #csv-grid { height: 1fr; }
    #status { height: auto; min-height: 2; max-height: 4; padding: 0 1; }
    """
    BINDINGS: ClassVar = [
        Binding("ctrl+o", "open", "Open"),
        Binding("ctrl+g", "goto", "Go to record"),
        Binding("f3", "query", "Filters / sort"),
        Binding("f6", "count", "Count"),
        Binding("ctrl+f", "find", "Find"),
        Binding("f7", "find_next", "Next match"),
        Binding("shift+f7", "find_previous", "Previous match"),
        Binding("f4", "unique", "Unique"),
        Binding("ctrl+e", "export", "Export"),
        Binding("f2", "edit", "Edit cell"),
        Binding("ctrl+r", "edit_range", "Edit range"),
        Binding("ctrl+z", "undo", "Undo"),
        Binding("ctrl+y", "redo", "Redo"),
        Binding("ctrl+shift+z", "redo", "Redo", show=False),
        Binding("ctrl+s", "save", "Save"),
        Binding("ctrl+shift+s", "save_as", "Save As"),
        Binding("escape", "cancel", "Cancel operation"),
        Binding("ctrl+q", "quit", "Quit", priority=True),
    ]

    def __init__(self, initial_path=None):
        super().__init__()
        self.initial_path = initial_path
        self._state = None
        self._history = None
        self._replace_approved_history = None
        self._view = None
        self._retired_views = []
        self._distinct_results = []
        self._find_text = ""
        self._find_match = None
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
    def dirty(self):
        return bool(self._history and self._history.dirty)

    @property
    def _mutating(self):
        return any(job.mutation for job in self._jobs)

    @property
    def selection(self):
        return self._view.selection if self._view else Selection()

    @property
    def columns(self):
        return self._state.columns if self._state else ()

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
        with Vertical(id="toolbar"):
            with Horizontal():
                yield Button("Open", id="open-file")
                yield Button("Query", id="query-view")
                yield Button("Find", id="find-view")
                yield Button("Unique", id="unique-view")
                yield Button("Export", id="export-view")
                yield Button("Cancel", id="cancel-operation")
            with Horizontal():
                yield Button("First", id="first-record")
                yield Button("Last", id="last-record")
                yield Button("Go to", id="goto-record")
                yield Button("Count", id="count-records")
                yield Button("Edit", id="edit-cell")
                yield Button("Range", id="edit-range")
            with Horizontal():
                yield Button("Undo", id="undo-edit")
                yield Button("Redo", id="redo-edit")
                yield Button("Save", id="save-document")
                yield Button("Save As", id="save-as-document")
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

    def _start_operation(
        self,
        label,
        work,
        success,
        *,
        current_source=False,
        navigation=False,
        dispose=None,
        mutation=False,
        accept=None,
    ):
        if self._terminal_closing:
            return
        if self._mutating:
            self.message = "Finish or cancel the current edit/save operation first"
            self._render_status()
            return
        if self.job:
            self.job.token.cancel()
        self._generation += 1
        job = Job(self._generation, label, Cancellation(), navigation=navigation, mutation=mutation)
        self.job = job
        self._jobs.append(job)
        self.message = label
        self._dialog_message(label)
        job.task = asyncio.create_task(
            self._perform(job, work, success, current_source, dispose, accept)
        )
        self._tasks.add(job.task)
        job.task.add_done_callback(self._tasks.discard)
        self._render_status()
        return job

    async def _perform(self, job, work, success, current_source, dispose=None, accept=None):
        def accepted():
            return accept is None or accept()

        def run():
            job.token.check()
            result = work(job.token)
            try:
                # Save's atomic publication is final: a late Cancel cannot hide
                # its accepted path/revision or leave the document falsely dirty.
                if not getattr(result, "committed", False):
                    job.token.check()
            except BaseException:
                if dispose:
                    dispose(result)
                raise
            return result

        try:
            result = await asyncio.get_running_loop().run_in_executor(self._executor, run)
        except (CancelledError, asyncio.CancelledError):
            if self.job is job:
                self.job = None
                if accepted():
                    self.message = "Operation cancelled"
                    self._dialog_message(self.message)
        except Exception as error:  # noqa: BLE001 - report worker errors without killing the TUI
            if self.job is job and job.generation == self._generation and accepted():
                self.job = None
                self.message = safe_text(str(error), 1000)
                if current_source and isinstance(error, SourceChangedError):
                    self.source_changed = True
                    self.message += " — reopen the file to continue reading"
                self._dialog_message(self.message)
                if isinstance(self.screen, FormatDialog):
                    self.screen.query_one("#format-error", Static).update(self.message)
        else:
            if getattr(result, "committed", False) or (
                self.job is job
                and job.generation == self._generation
                and not self._terminal_closing
                and accepted()
            ):
                self.job = None
                outcome = success(result)
                if inspect.isawaitable(outcome):
                    await outcome
            elif dispose:
                # The worker may finish before Cancel/new intent is handled in the
                # event loop. Such unpublished results still belong to this job.
                await asyncio.get_running_loop().run_in_executor(self._executor, dispose, result)
        finally:
            if self.job is job:
                self.job = None
                if job.token.cancelled and accepted():
                    self.message = "Operation cancelled"
                    self._dialog_message(self.message)
            self._jobs.remove(job)
            await self._cleanup_retired_views()
            self._render_status()

    def _dialog_message(self, message):
        if isinstance(self.screen, UniqueDialog) and self.screen.is_mounted:
            self.screen.query_one("#unique-status", Static).update(safe_text(message, 1000))

    def release_distinct(self, result):
        if result is not None and result in self._distinct_results:
            self._distinct_results.remove(result)
            self._retire_view(result)

    def _retire_view(self, view):
        if view is not None:
            self._retired_views.append(view)

    async def _cleanup_retired_views(self):
        if self._jobs or not self._retired_views:
            return
        retired, self._retired_views = self._retired_views, []

        def cleanup():
            for view in retired:
                view.close()

        # All generations/readers have finished. Cleanup uses the same executor,
        # so deleting disk results never races a reader or blocks the UI loop.
        await asyncio.get_running_loop().run_in_executor(self._executor, cleanup)

    async def wait_idle(self):
        """Wait for all readers, including cancelled generations, to release resources."""
        while self._tasks:
            await asyncio.gather(*tuple(self._tasks))
            # gather(done_tasks) may already be done and therefore not yield.
            # Give their queued discard callbacks a turn before checking again.
            await asyncio.sleep(0)
        await asyncio.sleep(0)

    async def cancel_operation(self):
        if self.job:
            self._generation += 1
            self.job.token.cancel()
            self.message = "Cancelling operation…"
            self._dialog_message(self.message)
            self._render_status()

    async def open_file(self, path, fmt=None, *, dialog=None, serial=None, _approved=False):
        if self._mutating:
            self.message = "Finish or cancel the current edit/save operation first"
            self._render_status()
            return
        if self.dirty and dialog is None and not _approved:
            await self._guard_unsaved(lambda: self.open_file(path, fmt, _approved=True))
            return
        requested_fields = dialog.field_values() if dialog is not None else None

        async def ready(preview):
            if dialog is not None and (not dialog.is_mounted or dialog._serial != serial):
                return
            self.preview = preview
            self.message = "Choose format and confirm Open"
            if dialog is None:
                await self.push_screen(FormatDialog(preview.path, preview))
            else:
                # show_preview records the programmatic values before their
                # queued Changed events arrive, without ignoring real new input.
                dialog.query_one("#delimiter", Input).value = (
                    "\\t" if preview.fmt.delimiter == "\t" else preview.fmt.delimiter
                )
                dialog.show_preview(preview)

        self._start_operation(
            "Reading format preview…",
            lambda token: inspect_format(Path(path), token, fmt=fmt),
            ready,
            accept=(
                None
                if dialog is None
                else lambda: dialog.is_mounted
                and self.screen is dialog
                and dialog._serial == serial
                and dialog.field_values() == requested_fields
            ),
        )

    async def confirm_format(self, fmt, *, path=None):
        path = path or (self.preview.path if self.preview else None)
        if path is None:
            self.message = "Choose a file first"
            self._render_status()
            return
        if self._mutating:
            return
        if self.dirty and self._replace_approved_history is not self._history:
            await self._guard_unsaved(lambda: self.confirm_format(fmt, path=path))
            return
        if isinstance(self.screen, FormatDialog):
            if self.screen._timer:
                self.screen._timer.stop()
            self.screen.dismiss()

        def opened(result):
            self._retire_view(self._view)
            self._view = None
            self._find_match = None
            self._find_text = ""
            self._state = TableState(*result)
            self._history = EditHistory(self.document)
            self._replace_approved_history = None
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

    async def apply_selection(self, selection):
        """Publish selection, exact count and first projected page together."""
        document = self.document
        if document is None:
            return
        if self.source_changed:
            self.message = "Source changed — reopen the file to continue reading"
            self._render_status()
            return

        def prepared(result):
            view, page = result
            previous = self._view
            self._view = view
            self._state = TableState(document, page, total=view.total, view_columns=view.columns)
            self._find_match = None
            self._retire_view(previous)
            self.message = f"Selection ready — {view.total:,} records in the entire CSV"
            self._render_page()
            self._grid.focus()

        self._start_operation(
            "Applying filters and sorting to the entire CSV…",
            lambda token: prepare_view(document, selection, token),
            prepared,
            current_source=True,
            dispose=lambda result: result[0].close(),
        )

    def _schedule_count(self, *, end=False):
        document = self.document
        view = self._view
        if document is None or self.source_changed:
            return

        def counted(total):
            self.total = total
            self.message = f"Counted {total:,} records"
            if end:
                self._schedule_page(max(0, total - 1), self.cursor_column)

        self._start_operation(
            "Counting records…",
            lambda token: view_count(view, token) if view else document_count(document, token),
            counted,
            current_source=True,
            navigation=end,
        )

    async def count_all(self, force=False):
        if self.document and not self.source_changed and not self._mutating:
            if self.total is None or force:
                self._schedule_count()
            else:
                self.message = f"Total records: {self.total:,}"
                self._render_status()

    async def goto_end(self):
        if self.document is None or self.source_changed or self._mutating:
            return
        if self.total is None:
            self._schedule_count(end=True)
        else:
            await self.navigate_to(max(0, self.total - 1), self.cursor_column)

    async def navigate_to(self, row, column=0):
        if self.document is None:
            return
        if self._mutating:
            return
        row = max(0, row)
        column = min(max(0, column), max(0, len(self.columns) - 1))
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
        view = self._view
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
            lambda token: (
                load_view_page(view, offset, column_offset, token)
                if view
                else load_page(document, offset, column_offset, token)
            ),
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
                *(
                    Text(
                        safe_text(value),
                        style="bold yellow"
                        if self._find_match
                        == (self.page.offset + index, self.page.column_offset + column)
                        else "",
                    )
                    for column, value in enumerate(row)
                ),
                label=str(self.page.offset + index + 1),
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
        self.sub_title = "Unsaved changes *" if self.dirty else ""
        message = safe_text(self.message, 1000)
        lines = [message]
        if self.document:
            total = f"{self.total:,}" if self.total is not None else "unknown (Count / F6)"
            rows = len(self.page.rows) if self.page else 0
            columns = len(self.page.columns) if self.page else 0
            position = self.cursor_row + 1 if rows else 0
            details = (
                f"Total: {total} | Record: {position:,} | Buffered: {rows} rows × {columns} columns"
            )
            source = (
                f"File: {self.document.size_bytes:,} bytes | "
                f"Column: {self.cursor_column + 1:,}/{len(self.columns):,} "
                f"(visible of {len(self.document.columns):,}) | "
                f"{'* UNSAVED | ' if self.dirty else ''}{safe_text(str(self.document.path), 200)}"
            )
            lines.extend((details, source))
            if self._view is not None:
                selection = self.selection
                joiner = "OR" if selection.match_any else "AND"
                conditions = len(selection.conditions) + len(selection.exact_filters)
                order = (
                    ", ".join(
                        f"{safe_text(column, 60)} {'DESC' if descending else 'ASC'}"
                        for column, descending in selection.sort_keys[:3]
                    )
                    or "source order"
                )
                if len(selection.sort_keys) > 3:
                    order += f" (+{len(selection.sort_keys) - 3} keys)"
                lines.append(f"View: {conditions} filters ({joiner}); sort: {order}")
        # Reserve one visible line for the operation/error even at 80×24. Paths
        # and long sort names must not wrap away progress or cancellation status.
        width = max(1, self.size.width - 2)
        rendered = []
        for line in lines:
            text = Text(line)
            text.truncate(width, overflow="ellipsis")
            rendered.append(text.plain)
        self._status.update(Text("\n".join(rendered), no_wrap=True))

    async def _guard_unsaved(self, continuation):
        if self._mutating:
            await self.cancel_operation()
            await self.wait_idle()
        if self.dirty:
            if not isinstance(self.screen, UnsavedDialog):
                self.push_screen(UnsavedDialog(continuation))
            return
        await continuation()

    async def _show_open(self):
        await self.cancel_operation()
        self.push_screen(FormatDialog())

    async def action_open(self):
        await self._guard_unsaved(self._show_open)

    def action_goto(self):
        if self.document and not self._mutating:
            self.push_screen(GoToDialog())

    async def action_query(self):
        if self.document and not self.source_changed and not self._mutating:
            await self.cancel_operation()
            self.push_screen(QueryDialog(self.document.columns, self.selection))

    async def action_find(self):
        if self.document and not self.source_changed and not self._mutating:
            await self.cancel_operation()
            self.push_screen(FindDialog(self._find_text))

    async def action_find_next(self):
        if self._find_text:
            await self.find_text(self._find_text)
        else:
            await self.action_find()

    async def action_find_previous(self):
        if self._find_text:
            await self.find_text(self._find_text, forward=False)
        else:
            await self.action_find()

    async def find_text(self, needle, *, forward=True, new_search=False):
        document, view, selection = self.document, self._view, self.selection
        if document is None or self.source_changed:
            return
        if not needle:
            self.message = "Enter text to find"
            self._render_status()
            return
        columns = self.columns
        row, column = self.cursor_row, self.cursor_column
        self._find_text = needle
        if new_search:
            column += -1 if forward else 1
        anchor = row, column
        total = self.total

        def find(token):
            match = find_in_document(document, selection, needle, anchor, forward, token, view=view)
            wrapped = match is None
            if wrapped:
                count = total
                if not forward and count is None:
                    count = view_count(view, token) if view else document_count(document, token)
                start = (-1, -1) if forward else (count, len(columns))
                match = find_in_document(
                    document, selection, needle, start, forward, token, view=view
                )
            if match is None:
                return None, wrapped, None
            offset = TableState.page_offset(match[0])
            column_offset = TableState.column_offset(match[1])
            page = (
                load_view_page(view, offset, column_offset, token)
                if view
                else load_page(document, offset, column_offset, token)
            )
            return match, wrapped, page

        def found(result):
            match, wrapped, page = result
            self._find_match = match
            if match is None:
                self.message = "No matches in the entire current selection"
                self._render_page()
                return
            # Search and its bounded target page form one cancellable operation.
            self._state.set_page(page, row=match[0], column=match[1])
            self.message = "Match found" + (" — wrapped" if wrapped else "")
            self._render_page()
            self._grid.focus()

        self._start_operation(
            "Searching the entire selection…",
            find,
            found,
            current_source=True,
            navigation=True,
        )

    async def action_unique(self):
        if self.document and not self.source_changed and not self._mutating:
            await self.cancel_operation()
            column = self.columns[self.cursor_column]
            self.push_screen(UniqueDialog(self.columns, column))

    async def count_unique(self, dialog):
        document, view, selection = self.document, self._view, self.selection
        if document is None or self.source_changed or dialog.closed:
            return
        column = dialog.query_one("#unique-column", Select).value

        def counted(result):
            distinct, page = result
            if dialog.closed or not dialog.is_mounted:
                self._retire_view(distinct)
                return
            self.release_distinct(dialog.result)
            self._distinct_results.append(distinct)
            dialog.result = distinct
            dialog.show_page(page)
            self.message = f"Counted {distinct.total:,} unique values in the entire selection"

        self._start_operation(
            "Counting unique values in the entire selection…",
            lambda token: prepare_distinct(document, selection, column, token, view=view),
            counted,
            current_source=True,
            dispose=lambda result: result[0].close(),
        )

    async def unique_page(self, dialog, offset):
        result = dialog.result
        if result is None or dialog.closed or self.source_changed:
            return

        def loaded(page):
            if not dialog.closed and dialog.is_mounted and dialog.result is result:
                dialog.show_page(page)
                self.message = "Unique values page loaded"

        self._start_operation(
            "Reading unique values…",
            lambda token: load_distinct_page(result, offset, token),
            loaded,
            current_source=True,
        )

    async def action_export(self):
        if self.document and not self.source_changed and not self._mutating:
            await self.cancel_operation()
            source = self.document.path
            self.push_screen(ExportDialog(source.with_name(source.stem + ".view.csv")))

    async def export_current(self, destination, fmt=None, *, overwrite=False):
        document, view, selection = self.document, self._view, self.selection
        if document is None or self.source_changed:
            return

        def exported(count):
            self.message = (
                f"Exported all {count:,} selected records to {safe_text(destination, 200)}"
            )
            self._grid.focus()

        self._start_operation(
            "Exporting the entire current selection…",
            lambda token: export_selection(
                document,
                selection,
                destination,
                fmt or CsvFormat(),
                token,
                view=view,
                overwrite=overwrite,
            ),
            exported,
            current_source=True,
        )

    def _can_change(self):
        if self.document is None or self._mutating:
            return False
        if self.source_changed:
            self.message = "Source changed — unsaved edits are retained; reopen before continuing"
            self._render_status()
            return False
        return True

    def _start_change(self, label, work, *, after=None):
        if not self._can_change():
            return
        row, column = self.cursor_row, self.cursor_column

        def prepare(token):
            change = work(token)
            target_row = min(row, max(0, change.view.total - 1))
            target_column = min(column, len(change.view.columns) - 1)
            try:
                page = load_view_page(
                    change.view,
                    TableState.page_offset(target_row),
                    TableState.column_offset(target_column),
                    Cancellation() if change.committed else token,
                )
            except Exception:
                if not change.committed:
                    change.discard()
                    raise
                # File publication already happened. Its accepted revision and
                # history must survive even if restoring the old cursor fails.
                page = change.page
                target_row = min(target_row, page.offset + max(0, len(page.rows) - 1))
                target_column = min(target_column, page.column_offset + len(page.columns) - 1)
            return EditOutcome(change, page, target_row, target_column)

        def accepted(outcome):
            change = outcome.change
            change.accept()
            history_changed = change.history is not self._history
            previous = self._view
            self._history = change.history
            self._view = change.view
            self._state = TableState(
                self._history.document,
                outcome.page,
                total=change.view.total,
                view_columns=change.view.columns,
            )
            self.cursor_row, self.cursor_column = outcome.row, outcome.column
            self._find_match = None
            self._replace_approved_history = None
            self.source_changed = False
            self._retire_view(previous)
            self.message = (
                label if change.changed or change.committed or history_changed else "No changes"
            )
            if change.warning:
                self.message += " — " + safe_text(change.warning, 500)
            self._render_page()
            self._grid.focus()
            if after is not None and not self._terminal_closing:
                self.call_later(after)

        return self._start_operation(
            label,
            prepare,
            accepted,
            current_source=True,
            mutation=True,
            dispose=lambda outcome: outcome.close(),
        )

    async def edit_cells(self, start, values):
        history, selection, view = self._history, self.selection, self._view
        self._start_change(
            "Cells edited — one Undo step",
            lambda token: prepare_edit(history, selection, start, values, token, view=view),
        )

    async def fill_cells(self, start, end, value, *, clear=False):
        history, selection, view = self._history, self.selection, self._view
        work = (
            (lambda token: prepare_clear(history, selection, start, end, token, view=view))
            if clear
            else (
                lambda token: prepare_fill(history, selection, start, end, value, token, view=view)
            )
        )
        self._start_change("Range edited — one Undo step", work)

    async def action_edit(self):
        if not self._can_change() or isinstance(self.screen, ModalScreen) or not self.page.rows:
            return
        await self.cancel_operation()
        value = self.page.rows[self.cursor_row - self.page.offset][
            self.cursor_column - self.page.column_offset
        ]
        self.push_screen(
            CellEditDialog(
                self.cursor_row,
                self.cursor_column,
                self.columns[self.cursor_column],
                value,
            )
        )

    async def action_edit_range(self):
        if self._can_change() and not isinstance(self.screen, ModalScreen) and self.page.rows:
            await self.cancel_operation()
            self.push_screen(RangeEditDialog(self.cursor_row, self.cursor_column))

    async def action_undo(self):
        if not self._can_change() or isinstance(self.screen, ModalScreen):
            return
        if not self._history.can_undo:
            self.message = "Nothing to Undo"
            self._render_status()
            return
        history, selection = self._history, self.selection
        self._start_change(
            "Undo complete", lambda token: prepare_history(history, selection, -1, token)
        )

    async def action_redo(self):
        if not self._can_change() or isinstance(self.screen, ModalScreen):
            return
        if not self._history.can_redo:
            self.message = "Nothing to Redo"
            self._render_status()
            return
        history, selection = self._history, self.selection
        self._start_change(
            "Redo complete", lambda token: prepare_history(history, selection, 1, token)
        )

    async def action_save(self):
        if not isinstance(self.screen, ModalScreen):
            if self.document and not self.dirty:
                self.message = "No unsaved changes"
                self._render_status()
                return
            await self.save_current()

    async def action_save_as(self):
        if self._can_change() and not isinstance(self.screen, ModalScreen):
            await self.cancel_operation()
            self.push_screen(SaveDialog(self.document.path))

    async def save_current(self, destination=None, *, overwrite=False, after=None):
        history, selection = self._history, self.selection
        self._start_change(
            "Saved entire CSV in source order",
            lambda token: save_document(
                history, selection, destination, token, overwrite=overwrite
            ),
            after=after,
        )

    async def action_count(self):
        await self.count_all(force=True)

    async def action_cancel(self):
        await self.cancel_operation()

    @on(Button.Pressed)
    async def toolbar_pressed(self, event):
        if event.button.id == "open-file":
            await self.action_open()
        elif event.button.id == "query-view":
            await self.action_query()
        elif event.button.id == "find-view":
            await self.action_find()
        elif event.button.id == "unique-view":
            await self.action_unique()
        elif event.button.id == "export-view":
            await self.action_export()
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
        elif event.button.id == "edit-cell":
            await self.action_edit()
        elif event.button.id == "edit-range":
            await self.action_edit_range()
        elif event.button.id == "undo-edit":
            await self.action_undo()
        elif event.button.id == "redo-edit":
            await self.action_redo()
        elif event.button.id == "save-document":
            await self.action_save()
        elif event.button.id == "save-as-document":
            await self.action_save_as()

    async def _shutdown_terminal_jobs(self):
        if not self._terminal_closing:
            self._terminal_closing = True
            self._generation += 1
            for job in self._jobs:
                job.token.cancel()
            await self.wait_idle()
            self._retire_view(self._view)
            self._view = None
            for result in tuple(self._distinct_results):
                self.release_distinct(result)
            await self._cleanup_retired_views()
            self._history = None
            self._replace_approved_history = None
            self._state = None
            self._executor.shutdown(wait=False, cancel_futures=True)

    async def _quit_now(self):
        await self._shutdown_terminal_jobs()
        self.exit()

    async def action_quit(self):
        await self._guard_unsaved(self._quit_now)

    async def on_unmount(self):
        await self._shutdown_terminal_jobs()

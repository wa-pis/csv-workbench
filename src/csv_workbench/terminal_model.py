"""Qt-free immutable document operations for the terminal CSV client.

Each operation is synchronous so callers can put it on their own worker and pass
the same backend Cancellation through the entire read. Only a single projected
page is retained by TableState; rendering and background job ownership live in
the terminal application.
"""

import unicodedata
from contextlib import closing
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory

from csv_workbench.core import (
    PAGE_SIZE,
    WIDE_CSV_COLUMNS,
    Cancellation,
    CsvFormat,
    DiskResult,
    Selection,
    count_rows,
    detect_delimiter,
    file_revision,
    find_csv_cell,
    iter_csv_rows,
    prepare_editable_result,
    prepare_result,
    preview_format,
    query_page,
    quote_identifier,
    read_columns,
    read_editable_page,
    read_format_sample,
    read_page,
    utf8_source,
    write_distinct_result,
)
from csv_workbench.csv_lines import retry_csv_read
from csv_workbench.edits import DiskEdits

MAX_COLUMNS = 64
MAX_CELL_CHARS = 256
DEFAULT_EXPORT_FORMAT = CsvFormat()
Revision = tuple[int, int, int, int, int]


class SourceChangedError(ValueError):
    """The document's source no longer matches the accepted file revision."""


@dataclass(frozen=True)
class Document:
    path: Path
    fmt: CsvFormat
    revision: Revision
    columns: tuple[str, ...]
    size_bytes: int
    edits: DiskEdits | None = field(default=None, repr=False)
    base: object | None = field(default=None, repr=False)
    generation: object | None = field(default=None, repr=False)

    @property
    def column_count(self) -> int:
        return len(self.columns)

    @property
    def source(self) -> Path:
        """Immutable original bytes retained across Save for source-stable Undo."""
        return Path(self.base.name) / "source.csv" if self.base is not None else self.path


@dataclass(frozen=True)
class Page:
    offset: int
    column_offset: int
    columns: tuple[str, ...]
    rows: tuple[tuple[str | int | None, ...], ...]
    has_more: bool


@dataclass(frozen=True)
class FormatPreview:
    path: Path
    fmt: CsvFormat
    columns: tuple[str, ...]
    rows: tuple[tuple[str | None, ...], ...]
    revision: Revision


def _check_revision(path: Path, expected: Revision, cancel: Cancellation) -> None:
    cancel.check()
    try:
        current = file_revision(path)
    except OSError as error:
        raise SourceChangedError(
            "The source CSV is unavailable. Reopen it before reading."
        ) from error
    if current != expected:
        raise SourceChangedError("The source CSV changed. Reopen it before reading.")


def inspect_format(path, cancel: Cancellation | None = None, fmt: CsvFormat | None = None):
    """Read the shared bounded sample and preview, detecting a delimiter once."""
    cancel = cancel or Cancellation()
    cancel.check()
    path = Path(path).expanduser().resolve(strict=True)
    revision = file_revision(path)
    sample = read_format_sample(path, fmt.encoding if fmt is not None else None)
    cancel.check()
    if fmt is None:
        fallback = "\t" if path.suffix.casefold() == ".tsv" else ","
        fmt = CsvFormat(delimiter=detect_delimiter(sample, fallback))
    columns, rows = preview_format(sample, fmt)
    _check_revision(path, revision, cancel)
    # Keep full header metadata for the format summary but never retain a
    # full-width preview grid. The sample itself is already bounded by core.
    projected = tuple(tuple(row[:MAX_COLUMNS]) for row in rows)
    return FormatPreview(path, fmt, tuple(columns), projected, revision)


def open_document(path, fmt: CsvFormat, cancel: Cancellation | None = None):
    """Accept a source only after its schema and first projected page succeed."""
    cancel = cancel or Cancellation()
    cancel.check()
    path = Path(path).expanduser().resolve(strict=True)
    revision = file_revision(path)
    columns = tuple(read_columns(path, cancel=cancel, fmt=fmt))
    if not columns:
        raise ValueError("The CSV contains no columns.")
    document = Document(path, fmt, revision, columns, revision[2])
    _check_revision(path, revision, cancel)
    page = load_page(document, 0, cancel=cancel)
    return document, page


@retry_csv_read
def _projected_wide_page(document, offset, first_column, cancel):
    """Use the canonical shared row reader without retaining full-width pages."""
    last_column = first_column + MAX_COLUMNS
    with (
        utf8_source(document.source, cancel, document.fmt) as source,
        closing(iter_csv_rows(source, document.columns, cancel, document.fmt)) as records,
    ):
        rows = tuple(
            row[first_column:last_column] for row in islice(records, offset, offset + PAGE_SIZE + 1)
        )
    cancel.check()
    return rows[:PAGE_SIZE], len(rows) > PAGE_SIZE


def load_page(
    document: Document,
    offset: int,
    column_offset: int = 0,
    cancel: Cancellation | None = None,
) -> Page:
    """Read at most 200 rows and 64 columns, with numeric absolute offsets."""
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise ValueError("Invalid CSV row offset.")
    if (
        not isinstance(column_offset, int)
        or isinstance(column_offset, bool)
        or not 0 <= column_offset < len(document.columns)
    ):
        raise ValueError("Invalid CSV column offset.")
    cancel = cancel or Cancellation()
    _check_revision(document.path, document.revision, cancel)
    columns = document.columns[column_offset : column_offset + MAX_COLUMNS]
    if document.edits is not None:
        found, records, has_more = read_editable_page(
            document.source,
            offset,
            Selection(visible_columns=columns),
            document.edits,
            cancel=cancel,
            fmt=document.fmt,
            limit=PAGE_SIZE,
        )
        if tuple(found[1:]) != columns:
            raise SourceChangedError("The CSV columns changed. Reopen it before reading.")
        rows = tuple(tuple(row[1:]) for row in records)
    elif len(document.columns) > WIDE_CSV_COLUMNS:
        rows, has_more = _projected_wide_page(document, offset, column_offset, cancel)
    else:
        found, rows, has_more = read_page(
            document.source,
            offset,
            Selection(visible_columns=columns),
            cancel=cancel,
            fmt=document.fmt,
            limit=PAGE_SIZE,
        )
        if tuple(found) != columns:
            raise SourceChangedError("The CSV columns changed. Reopen it before reading.")
        rows = tuple(map(tuple, rows))
    _check_revision(document.path, document.revision, cancel)
    return Page(offset, column_offset, columns, rows, has_more)


def document_count(document: Document, cancel: Cancellation | None = None) -> int:
    cancel = cancel or Cancellation()
    _check_revision(document.path, document.revision, cancel)
    total = count_rows(document.source, fmt=document.fmt, cancel=cancel)
    _check_revision(document.path, document.revision, cancel)
    return total


@dataclass
class PreparedView:
    """An owned immutable disk selection; the caller retires it after readers finish."""

    document: Document
    selection: Selection
    result: object
    total: int
    identified: bool = False
    _closed: bool = field(default=False, init=False, repr=False)

    @property
    def columns(self):
        return selection_columns(self.document, self.selection)

    def close(self):
        if not self._closed:
            self.result.scratch.cleanup()
            self._closed = True

    def check_open(self):
        if self._closed:
            raise ValueError("The terminal CSV selection is closed.")


def validate_selection(document: Document, selection: Selection) -> None:
    """Reject malformed/unsupported view state before scanning a potentially huge CSV."""
    if not isinstance(selection, Selection):
        raise ValueError("Invalid terminal CSV selection.")  # noqa: TRY004
    if selection.pinned_columns or selection.column_types or selection.value_filters:
        raise ValueError("Unsupported terminal CSV selection metadata.")
    if not isinstance(selection.match_any, bool) or not isinstance(selection.descending, bool):
        raise ValueError("Invalid terminal CSV filter or sort mode.")  # noqa: TRY004

    def column(name):
        if not isinstance(name, str) or name not in document.columns:
            raise ValueError(f"Unknown CSV column: {name}")

    if selection.visible_columns is not None:
        if not isinstance(selection.visible_columns, tuple) or not selection.visible_columns:
            raise ValueError("Select at least one visible column.")
        for name in selection.visible_columns:
            column(name)
        if len(set(selection.visible_columns)) != len(selection.visible_columns):
            raise ValueError("Duplicate visible CSV column.")
    if not isinstance(selection.column_order, tuple):
        raise ValueError("Invalid terminal CSV column order.")  # noqa: TRY004
    for name in selection.column_order:
        column(name)
    if len(set(selection.column_order)) != len(selection.column_order):
        raise ValueError("Duplicate column in layout.")

    if not isinstance(selection.filters, tuple):
        raise ValueError("Invalid terminal CSV filters.")  # noqa: TRY004
    for condition in selection.filters:
        if (
            not isinstance(condition, tuple)
            or len(condition) != 2
            or not isinstance(condition[1], str)
        ):
            raise ValueError("Invalid terminal CSV filter.")
        column(condition[0])
    if not isinstance(selection.exact_filters, tuple):
        raise ValueError("Invalid terminal CSV exact filters.")  # noqa: TRY004
    for condition in selection.exact_filters:
        if (
            not isinstance(condition, tuple)
            or len(condition) != 3
            or not isinstance(condition[1], str)
            or condition[1] not in {"equals", "not_equals"}
            or (condition[2] is not None and not isinstance(condition[2], str))
        ):
            raise ValueError("Invalid terminal CSV exact filter.")
        column(condition[0])
    if not isinstance(selection.extra_sort, tuple):
        raise ValueError("Invalid terminal CSV sort keys.")  # noqa: TRY004
    if selection.sort_column is None and selection.extra_sort:
        raise ValueError("A secondary sort key requires a primary key.")
    if selection.sort_column is not None:
        column(selection.sort_column)
    keys = []
    for key in selection.sort_keys:
        if not isinstance(key, tuple) or len(key) != 2 or not isinstance(key[1], bool):
            raise ValueError("Invalid terminal CSV sort key.")
        column(key[0])
        keys.append(key[0])
    if len(set(keys)) != len(keys):
        raise ValueError("Duplicate terminal CSV sort key.")


def selection_columns(document: Document, selection: Selection) -> tuple[str, ...]:
    """Use the shared ordering contract, independently of the 64-column window."""
    ordered = selection.ordered_columns(document.columns)
    visible = selection.visible_columns
    return tuple(name for name in ordered if visible is None or name in visible)


def _check_view(view: PreparedView, cancel: Cancellation):
    view.check_open()
    _check_revision(view.document.path, view.document.revision, cancel)


def view_count(view: PreparedView, cancel: Cancellation | None = None) -> int:
    """Count the full prepared selection, never merely its currently displayed page."""
    from csv_workbench.wide import WideResult, _connection

    cancel = cancel or Cancellation()
    _check_view(view, cancel)
    if isinstance(view.result, WideResult):
        with _connection(view.result.path, cancel, readonly=True) as db:
            total = db.execute("SELECT count(*) FROM positions").fetchone()[0]
    else:
        with cancel.connection() as connection:
            total = connection.execute(
                "SELECT count(*) FROM read_parquet(?)", [str(view.result.path)]
            ).fetchone()[0]
    _check_view(view, cancel)
    return total


def load_view_page(
    view: PreparedView,
    offset: int,
    column_offset: int = 0,
    cancel: Cancellation | None = None,
) -> Page:
    """Project a prepared full-file selection without retaining full-width pages."""
    from csv_workbench.wide import WideResult

    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise ValueError("Invalid CSV row offset.")
    if (
        not isinstance(column_offset, int)
        or isinstance(column_offset, bool)
        or not 0 <= column_offset < len(view.columns)
    ):
        raise ValueError("Invalid CSV column offset.")
    cancel = cancel or Cancellation()
    _check_view(view, cancel)
    columns = view.columns[column_offset : column_offset + MAX_COLUMNS]
    if isinstance(view.result, WideResult):
        # iter_rows seeks through positions; only one complete wide payload is
        # decoded at a time, and only the projected cells survive this expression.
        with closing(view.result.iter_rows(cancel=cancel, start=offset)) as records:
            found = tuple(
                values[column_offset : column_offset + MAX_COLUMNS]
                for _, _, values in islice(records, PAGE_SIZE + 1)
            )
        rows, has_more = found[:PAGE_SIZE], len(found) > PAGE_SIZE
    else:
        projection = ", ".join(map(quote_identifier, columns))
        with cancel.connection() as connection:
            headers, rows, has_more = query_page(
                connection,
                f"SELECT {projection} FROM read_parquet(?)",
                [str(view.result.path)],
                offset,
                PAGE_SIZE,
            )
        if tuple(headers) != columns:
            raise ValueError("The terminal CSV result has inconsistent columns.")
        rows = tuple(map(tuple, rows))
    _check_view(view, cancel)
    return Page(offset, column_offset, columns, rows, has_more)


def prepare_view(
    document: Document,
    selection: Selection,
    cancel: Cancellation | None = None,
) -> tuple[PreparedView, Page]:
    """Atomically prepare a full-file selection and its bounded initial page.

    Successful return transfers the temporary result to the caller. Every error,
    revision mismatch and cancellation before that point cleans up this result.
    Predicate and ordering semantics belong entirely to the shared backend.
    """
    cancel = cancel or Cancellation()
    _check_revision(document.path, document.revision, cancel)
    validate_selection(document, selection)
    if document.edits is None:
        result = prepare_result(document.source, selection, cancel=cancel, fmt=document.fmt)
    else:
        result = prepare_editable_result(
            document.source,
            selection,
            document.edits,
            cancel=cancel,
            fmt=document.fmt,
        )
    view = PreparedView(document, selection, result, 0, document.edits is not None)
    try:
        _check_view(view, cancel)
        view.total = view_count(view, cancel)
        page = load_view_page(view, 0, cancel=cancel)
        _check_view(view, cancel)
        return view, page
    except BaseException:
        view.close()
        raise


def _check_matching_view(document, selection, view, cancel):
    if view is not None:
        _check_view(view, cancel)
        if view.document != document or view.selection != selection:
            raise ValueError("The prepared view does not match the current CSV selection.")


def find_in_document(
    document: Document,
    selection: Selection,
    needle: str,
    anchor: tuple[int, int],
    forward: bool = True,
    cancel: Cancellation | None = None,
    *,
    view: PreparedView | None = None,
) -> tuple[int, int] | None:
    """Find one visible cell beyond anchor across the complete accepted selection.

    Coordinates are positions within visible columns, not original CSV indices.
    The caller may wrap once using (-1, -1) or (total, column_count).
    """
    cancel = cancel or Cancellation()
    _check_revision(document.path, document.revision, cancel)
    validate_selection(document, selection)
    _check_matching_view(document, selection, view, cancel)
    columns = view.columns if view else selection_columns(document, selection)
    if not isinstance(needle, str) or not needle:
        raise ValueError("Enter text to find.")
    if not isinstance(forward, bool):
        raise ValueError("Invalid CSV search direction.")  # noqa: TRY004
    if (
        not isinstance(anchor, tuple)
        or len(anchor) != 2
        or any(not isinstance(value, int) or isinstance(value, bool) for value in anchor)
        or anchor[0] < -1
        or not -1 <= anchor[1] <= len(columns)
    ):
        raise ValueError("Invalid CSV search anchor.")
    found = find_csv_cell(
        document.source,
        selection,
        document.edits if document.edits is not None else {},
        list(columns),
        needle,
        anchor,
        forward,
        cancel=cancel,
        fmt=document.fmt,
        result=view.result if view else None,
    )
    _check_revision(document.path, document.revision, cancel)
    _check_matching_view(document, selection, view, cancel)
    return found


@dataclass
class PreparedDistinct:
    """An independently owned, paged frequency table for one visible column."""

    document: Document
    source_column: str
    result: object
    total: int
    _closed: bool = field(default=False, init=False, repr=False)

    @property
    def columns(self):
        return ("Value", "Frequency")

    def close(self):
        if not self._closed:
            self.result.scratch.cleanup()
            self._closed = True

    def check_open(self):
        if self._closed:
            raise ValueError("The terminal CSV frequency result is closed.")


def load_distinct_page(
    distinct: PreparedDistinct,
    offset: int,
    cancel: Cancellation | None = None,
) -> Page:
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise ValueError("Invalid CSV row offset.")
    cancel = cancel or Cancellation()
    _check_view(distinct, cancel)
    with cancel.connection() as connection:
        headers, rows, has_more = query_page(
            connection,
            'SELECT "Value", "Frequency" FROM read_parquet(?)',
            [str(distinct.result.path)],
            offset,
            PAGE_SIZE,
        )
    if tuple(headers) != distinct.columns:
        raise ValueError("The terminal CSV frequency result has inconsistent columns.")
    _check_view(distinct, cancel)
    return Page(offset, 0, distinct.columns, tuple(map(tuple, rows)), has_more)


def _snapshot_distinct(view, column, cancel):
    """Feed the shared bounded grouping pipeline from the accepted disk snapshot."""
    from csv_workbench.wide import BATCH_BYTES, BATCH_ROWS, WideResult

    scratch = TemporaryDirectory(prefix="csv-terminal-distinct-")
    root = Path(scratch.name)
    output = root / "result.parquet"
    try:
        if isinstance(view.result, WideResult):
            import polars as pl

            with TemporaryDirectory(prefix="values-", dir=root) as staging:
                files, batch, byte_count = [], [], 0

                def flush():
                    nonlocal byte_count
                    cancel.check()
                    path = Path(staging) / f"batch-{len(files):08}.parquet"
                    pl.DataFrame({column: batch}, schema={column: pl.String}).write_parquet(path)
                    files.append(str(path))
                    batch.clear()
                    byte_count = 0

                with closing(view.result.values(column, cancel=cancel)) as values:
                    for value in values:
                        size = len(value.encode("utf-8")) if value is not None else 8
                        if batch and (len(batch) >= BATCH_ROWS or byte_count + size > BATCH_BYTES):
                            flush()
                        batch.append(value)
                        byte_count += size
                if batch or not files:
                    flush()
                write_distinct_result(files, column, output, cancel=cancel)
        else:
            write_distinct_result([str(view.result.path)], column, output, cancel=cancel)
        cancel.check()
    except BaseException:
        scratch.cleanup()
        raise
    return DiskResult(scratch, output)


def prepare_distinct(
    document: Document,
    selection: Selection,
    column: str,
    cancel: Cancellation | None = None,
    *,
    view: PreparedView | None = None,
) -> tuple[PreparedDistinct, Page]:
    """Count every row in the selection, retaining only an owned disk result."""
    cancel = cancel or Cancellation()
    _check_revision(document.path, document.revision, cancel)
    validate_selection(document, selection)
    _check_matching_view(document, selection, view, cancel)
    columns = view.columns if view else selection_columns(document, selection)
    if column not in columns:
        raise ValueError(f"Choose a visible CSV column: {column}")
    result = (
        _snapshot_distinct(view, column, cancel)
        if view
        else (
            prepare_editable_result(
                document.source,
                selection,
                document.edits,
                distinct=column,
                cancel=cancel,
                fmt=document.fmt,
            )
            if document.edits is not None
            else prepare_result(
                document.source,
                selection,
                distinct=column,
                cancel=cancel,
                fmt=document.fmt,
            )
        )
    )
    distinct = PreparedDistinct(document, column, result, 0)
    try:
        _check_view(distinct, cancel)
        distinct.total = view_count(distinct, cancel)
        page = load_distinct_page(distinct, 0, cancel)
        _check_matching_view(document, selection, view, cancel)
        _check_view(distinct, cancel)
        return distinct, page
    except BaseException:
        distinct.close()
        raise


def export_selection(
    document,
    selection,
    destination,
    output_format=DEFAULT_EXPORT_FORMAT,
    cancel=None,
    *,
    view=None,
    overwrite=False,
):
    """Lazy import keeps the export implementation independent of UI and Qt."""
    from csv_workbench.terminal_export import export_selection as export

    return export(
        document,
        selection,
        destination,
        output_format,
        cancel,
        view=view,
        overwrite=overwrite,
    )


def safe_text(value, limit: int = MAX_CELL_CHARS) -> str:
    """Return literal, bounded render text; the UI must not parse it as markup.

    C0/C1, DEL and Unicode format controls are escaped, including OSC/CSI
    introducers and bidirectional overrides. Shortening never modifies a value
    in Page. NULL and quoted empty fields have separate visible markers.
    """
    if limit < 1:
        raise ValueError("The render limit must be positive.")
    if value is None:
        text = "<NULL>"
    elif value == "":
        text = '""'
    else:
        parts = []
        used = 0
        for char in str(value):
            code = ord(char)
            if char in {"\n", "\r", "\t"}:
                part = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}[char]
            elif code < 32 or 127 <= code < 160:
                part = f"\\x{code:02x}"
            elif unicodedata.category(char) == "Cf":
                part = f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}"
            else:
                part = char
            parts.append(part)
            used += len(part)
            if used > limit:
                break
        text = "".join(parts)
    return text if len(text) <= limit else text[: limit - 1] + "…"


@dataclass
class TableState:
    """A single bounded page and absolute cursor coordinates."""

    document: Document
    page: Page
    total: int | None = None
    row: int = 0
    column: int = 0
    view_columns: tuple[str, ...] | None = None

    def __post_init__(self):
        if self.view_columns is not None and (
            not isinstance(self.view_columns, tuple)
            or not self.view_columns
            or any(name not in self.document.columns for name in self.view_columns)
            or len(set(self.view_columns)) != len(self.view_columns)
        ):
            raise ValueError("Invalid terminal CSV visible columns.")
        self.set_page(self.page, row=self.row, column=self.column)

    @property
    def columns(self):
        return self.document.columns if self.view_columns is None else self.view_columns

    @staticmethod
    def page_offset(row: int) -> int:
        return max(0, row) // PAGE_SIZE * PAGE_SIZE

    @staticmethod
    def column_offset(column: int) -> int:
        return max(0, column) // MAX_COLUMNS * MAX_COLUMNS

    def clamp(self, row: int, column: int) -> tuple[int, int]:
        row = max(0, row)
        if self.total is not None:
            row = min(row, max(0, self.total - 1))
        return row, min(max(0, column), len(self.columns) - 1)

    def contains(self, row: int, column: int) -> bool:
        return self.page.offset <= row < self.page.offset + len(
            self.page.rows
        ) and self.page.column_offset <= column < self.page.column_offset + len(self.page.columns)

    def set_page(self, page: Page, *, row: int | None = None, column: int | None = None):
        if len(page.rows) > PAGE_SIZE or len(page.columns) > MAX_COLUMNS:
            raise ValueError("Terminal page exceeds the bounded window.")
        if any(len(values) != len(page.columns) for values in page.rows):
            raise ValueError("Terminal page has inconsistent columns.")
        self.page = page
        if not page.has_more and (page.rows or page.offset == 0):
            self.total = page.offset + len(page.rows)
        self.row, self.column = self.clamp(
            self.row if row is None else row,
            self.column if column is None else column,
        )

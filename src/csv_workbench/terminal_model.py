"""Qt-free, read-only document operations for the terminal CSV client.

Each operation is synchronous so callers can put it on their own worker and pass
the same backend Cancellation through the entire read. Only a single projected
page is retained by TableState; rendering and background job ownership live in
the terminal application.
"""

import unicodedata
from contextlib import closing
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

from csv_workbench.core import (
    PAGE_SIZE,
    WIDE_CSV_COLUMNS,
    Cancellation,
    CsvFormat,
    Selection,
    count_rows,
    detect_delimiter,
    file_revision,
    iter_csv_rows,
    preview_format,
    read_columns,
    read_format_sample,
    read_page,
    utf8_source,
)
from csv_workbench.csv_lines import retry_csv_read

MAX_COLUMNS = 64
MAX_CELL_CHARS = 256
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

    @property
    def column_count(self) -> int:
        return len(self.columns)


@dataclass(frozen=True)
class Page:
    offset: int
    column_offset: int
    columns: tuple[str, ...]
    rows: tuple[tuple[str | None, ...], ...]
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
        utf8_source(document.path, cancel, document.fmt) as source,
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
    if len(document.columns) > WIDE_CSV_COLUMNS:
        rows, has_more = _projected_wide_page(document, offset, column_offset, cancel)
    else:
        found, rows, has_more = read_page(
            document.path,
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
    total = count_rows(document.path, fmt=document.fmt, cancel=cancel)
    _check_revision(document.path, document.revision, cancel)
    return total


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

    def __post_init__(self):
        self.set_page(self.page, row=self.row, column=self.column)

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
        return row, min(max(0, column), len(self.document.columns) - 1)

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

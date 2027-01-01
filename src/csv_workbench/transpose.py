"""Bounded read-only windows over one complete effective CSV snapshot."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from csv_workbench.core import (
    Cancellation,
    CsvFormat,
    file_revision,
    prepare_editable_result,
    quote_identifier,
)
from csv_workbench.edits import DiskEdits
from csv_workbench.wide import WideResult, _connection

MAX_RECORDS = 32
MAX_FIELDS = 64
MAX_CELL_CHARS = 4096
DEFAULT_FORMAT = CsvFormat()


@dataclass(frozen=True)
class TransposeWindow:
    """Records-major raw display prefixes; the presentation swaps the two axes."""

    record_offset: int
    field_offset: int
    fields: tuple[str, ...]
    rows: tuple[tuple[str | None, ...], ...]
    row_ids: tuple[int, ...]
    total_rows: int
    total_fields: int
    truncated: frozenset[tuple[int, int]] = frozenset()


class TransposeResult:
    """Owns prepared values; closing waits for active readers without blocking."""

    def __init__(self, prepared, headers, total_rows, *, stored_headers=None, identity=None):
        self._prepared = prepared
        self._headers = tuple(headers)
        self._total_rows = total_rows
        self._stored_headers = tuple(stored_headers or headers)
        self._identity = identity
        self._lock = Lock()
        self._readers = 0
        self._closing = False
        self._cleaned = False

    @property
    def headers(self):
        return self._headers

    @property
    def total_rows(self):
        return self._total_rows

    @property
    def total_fields(self):
        return len(self._headers)

    @property
    def closed(self):
        with self._lock:
            return self._closing

    def _ready_to_clean(self):
        if self._closing and not self._readers and not self._cleaned:
            self._cleaned = True
            return True
        return False

    def close(self):
        with self._lock:
            self._closing = True
            clean = self._ready_to_clean()
        if clean:
            self._prepared.scratch.cleanup()

    @contextmanager
    def _lease(self):
        with self._lock:
            if self._closing:
                raise ValueError("The transposed view is closed.")
            self._readers += 1
        try:
            yield
        finally:
            with self._lock:
                self._readers -= 1
                clean = self._ready_to_clean()
            if clean:
                self._prepared.scratch.cleanup()

    def window(
        self, record_offset, field_offset, *, record_limit=MAX_RECORDS,
        field_limit=MAX_FIELDS, cancel=None,
    ):
        """Read only the requested axes from disk, never from the source CSV."""
        for value, maximum, name in (
            (record_limit, MAX_RECORDS, "record limit"),
            (field_limit, MAX_FIELDS, "field limit"),
        ):
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError(f"The {name} must be between 1 and {maximum}.")
        for value, total, name in (
            (record_offset, self.total_rows, "record offset"),
            (field_offset, self.total_fields, "field offset"),
        ):
            if type(value) is not int or not 0 <= value < max(1, total):
                raise ValueError(f"The {name} is outside the transposed view.")
        cancel = cancel or Cancellation()
        with self._lease():
            cancel.check()
            fields = self.headers[field_offset:field_offset + field_limit]
            if isinstance(self._prepared, WideResult):
                rows = self._wide_window(record_offset, field_offset, record_limit, fields, cancel)
            else:
                rows = self._narrow_window(record_offset, record_limit, fields, cancel)
            identities, values, truncated = [], [], set()
            for record_index, (identity, *cells) in enumerate(rows):
                cancel.check()
                identities.append(identity)
                display = []
                for field_index, cell in enumerate(cells):
                    # SQLite TEXT substr stops at NUL. The wide reader instead
                    # slices UTF-8 bytes; ignore only an incomplete final scalar.
                    if isinstance(cell, bytes):
                        cell = cell.decode("utf-8", errors="ignore")
                    if cell is not None and len(cell) > MAX_CELL_CHARS:
                        truncated.add((record_index, field_index))
                        cell = cell[:MAX_CELL_CHARS]
                    display.append(cell)
                values.append(tuple(display))
            cancel.check()
            return TransposeWindow(
                record_offset, field_offset, fields, tuple(values), tuple(identities),
                self.total_rows, self.total_fields, frozenset(truncated),
            )

    def _narrow_window(self, offset, limit, fields, cancel):
        with cancel.connection() as connection:
            stored = self._stored_headers[self.headers.index(fields[0]):][:len(fields)]
            identity = quote_identifier(self._identity)
            projected = [identity, *(
                f"substr({quote_identifier(field)}, 1, {MAX_CELL_CHARS + 1})" for field in stored
            )]
            return connection.execute(
                f"SELECT {', '.join(projected)} FROM read_parquet(?, "
                "hive_partitioning=false, file_row_number=true) "
                "WHERE file_row_number>=? AND file_row_number<? ORDER BY file_row_number",
                [str(self._prepared.path), offset, offset + limit],
            ).fetchall()

    def _wide_window(self, offset, field_offset, limit, fields, cancel):
        expressions = [
            f"CASE WHEN json_extract(r.cells, '$[{field_offset + index}]') IS NULL THEN NULL "
            f"ELSE coalesce(substr(CAST(json_extract(r.cells, '$[{field_offset + index}]') "
            "AS BLOB), 1, ?), X'') END"
            for index in range(len(fields))
        ]
        sql = (
            f"SELECT p.rid, {', '.join(expressions)} FROM positions p JOIN rows r USING(rid) "
            "WHERE p.pos>=? ORDER BY p.pos LIMIT ?"
        )
        with (
            _connection(self._prepared.path, cancel, readonly=True) as db,
            closing(db.execute(
                sql, [*[4 * (MAX_CELL_CHARS + 1)] * len(fields), offset, limit],
            )) as cursor,
        ):
            return cursor.fetchall()


def prepare_transpose(path, selection, edits, *, fmt=DEFAULT_FORMAT, cancel=None):
    """Prepare every effective row once; unpublished failures release their storage."""
    cancel = cancel or Cancellation()
    cancel.check()
    requested = Path(path).absolute()
    revision = file_revision(requested)
    path = requested.resolve(strict=True)
    if file_revision(path) != revision:
        raise ValueError("The source CSV changed. Reopen it before transposing.")
    snapshot = edits.copy() if isinstance(edits, DiskEdits) else dict(edits)
    prepared = None
    try:
        prepared = prepare_editable_result(path, selection, snapshot, fmt=fmt, cancel=cancel)
        stored_headers = None
        identity = None
        if isinstance(prepared, WideResult):
            headers = prepared.headers
            with (
                _connection(prepared.path, cancel, readonly=True) as db,
                closing(db.execute("SELECT coalesce(max(pos) + 1, 0) FROM positions")) as cursor,
            ):
                count = cursor.fetchone()[0]
        else:
            with cancel.connection() as connection:
                relation = connection.read_parquet(str(prepared.path), hive_partitioning=False)
                headers = relation.columns[1:]
                identity = relation.columns[0]
                count = relation.aggregate("count(*)").fetchone()[0]
            # DuckDB rejects its virtual ordinal if a physical field has that name.
            # Rename only this private snapshot field once, never the document.
            if any(name.casefold() == "file_row_number" for name in headers):
                names = [identity, *headers]
                used = {name.casefold() for name in names}
                stored_headers = []
                for name in headers:
                    stored = name
                    if name.casefold() == "file_row_number":
                        stored = "__transpose_field"
                        while stored.casefold() in used:
                            stored += "_"
                        used.add(stored.casefold())
                    stored_headers.append(stored)
                output = prepared.path.with_name("transpose.parquet")
                projections = [quote_identifier(identity), *(
                    f"{quote_identifier(name)} AS {quote_identifier(stored)}"
                    for name, stored in zip(headers, stored_headers, strict=True)
                )]
                with cancel.connection() as connection:
                    # DuckDB binds COPY's destination before its SELECT inputs.
                    connection.execute(
                        f"COPY (SELECT {', '.join(projections)} FROM read_parquet(?)) "
                        "TO ? (FORMAT PARQUET)", [str(output), str(prepared.path)],
                    )
                cancel.check()
                output.replace(prepared.path)
        cancel.check()
        if file_revision(path) != revision or file_revision(requested) != revision:
            raise ValueError("The source CSV changed. Reopen it before transposing.")
        if not headers:
            raise ValueError("Select at least one visible column.")
        return TransposeResult(prepared, headers, count, stored_headers=stored_headers, identity=identity)
    except BaseException:
        if prepared is not None:
            prepared.scratch.cleanup()
        raise

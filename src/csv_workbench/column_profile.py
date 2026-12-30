"""Bounded, read-only column statistics over the whole effective CSV selection."""

from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from glob import escape
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import polars as pl

from csv_workbench import core
from csv_workbench.core import Cancellation, CsvFormat, file_revision, quote_identifier
from csv_workbench.csv_lines import retry_csv_read
from csv_workbench.edits import DiskEdits
from csv_workbench.profile_numbers import NumericMetric
from csv_workbench.validation import TYPES, cell_error

PREVIEW_CHARS = 1024
BATCH_ROWS = 8192
BATCH_BYTES = 8 * 2**20
SCAN_ROWS = 512
SQL_KEY_CHARS = 1024


@dataclass(frozen=True)
class ValuePreview:
    text: str | None
    length: int
    truncated: bool


@dataclass(frozen=True)
class ValueFrequency:
    value: ValuePreview
    frequency: int


@dataclass(frozen=True)
class HistogramBin:
    lower: ValuePreview
    upper: ValuePreview
    count: int


@dataclass(frozen=True)
class ColumnProfile:
    column: str
    kind: str
    nullable: bool
    rows: int
    nulls: int
    empty: int
    raw_distinct: int
    invalid: int
    nonempty_invalid: int
    valid: int
    top: tuple[ValueFrequency, ...]
    minimum: ValuePreview | None
    maximum: ValuePreview | None
    total: NumericMetric | None
    average: NumericMetric | None
    histogram: tuple[HistogramBin, ...]
    histogram_status: str


def _preview(value):
    return ValuePreview(value[:PREVIEW_CHARS], len(value), len(value) > PREVIEW_CHARS)


@contextmanager
def _snapshot(edits, cancel):
    if isinstance(edits, DiskEdits):
        yield edits.copy()
        return
    owned = DiskEdits()
    try:
        yield owned.updated(edits.items(), cancel=cancel)
    finally:
        owned.store._finalizer()


@contextmanager
def _database(path, cancel):
    try:
        # Polars runs ordered sink callbacks on its worker thread; the owned
        # connection is used serially and is never shared with another job.
        with closing(sqlite3.connect(path, check_same_thread=False)) as db:
            db.execute("PRAGMA cache_size=-8192")
            db.execute("PRAGMA mmap_size=0")
            db.execute("PRAGMA temp_store=FILE")
            db.set_progress_handler(lambda: int(cancel.cancelled), 10000)
            db.create_function("profile_preview", 1, lambda value: value[:PREVIEW_CHARS])
            db.create_function("profile_length", 1, len)
            db.execute(
                "CREATE TABLE frequencies(is_null INTEGER NOT NULL,value TEXT NOT NULL COLLATE BINARY,"
                "n INTEGER NOT NULL CHECK(typeof(n)='integer' AND n>0),"
                "PRIMARY KEY(is_null,value)) WITHOUT ROWID"
            )
            yield db
            cancel.check()
    except sqlite3.Error as exc:
        cancel.check()
        raise OSError(f"Column profile database: {exc}") from exc


class _FrequencyWriter:
    def __init__(self, db, cancel):
        self.db, self.cancel = db, cancel
        self.pending, self.cells, self.size, self.rows = {}, 0, 0, 0

    def add(self, value):
        self.cancel.check()
        size = len(value.encode("utf-8")) if value is not None else 8
        if self.pending and (self.cells >= BATCH_ROWS or self.size + size > BATCH_BYTES):
            self.flush()
        key = (int(value is None), "" if value is None else value)
        self.pending[key] = self.pending.get(key, 0) + 1
        self.cells += 1
        self.rows += 1
        self.size += size

    def flush(self):
        self.cancel.check()
        if self.pending:
            self.db.executemany(
                "INSERT INTO frequencies VALUES (?,?,?) ON CONFLICT(is_null,value) "
                "DO UPDATE SET n=n+excluded.n",
                ((flag, value, count) for (flag, value), count in self.pending.items()),
            )
            self.pending.clear()
            self.cells = self.size = 0
        self.cancel.check()


def _scan_parquet(path, callback, cancel):
    cancel.check()
    def consume(batch):
        for row in batch.iter_rows():
            if cancel.cancelled:
                return True
            callback(*row)
        return cancel.cancelled

    try:
        pl.scan_parquet(path, glob=False).sink_batches(
            consume, chunk_size=SCAN_ROWS, maintain_order=True, engine="streaming",
        )
    except pl.exceptions.PolarsError as exc:
        cancel.check()
        raise ValueError(f"Cannot read column profile values: {exc}") from exc
    cancel.check()


def _copy_values(source, columns, selection, edits, column, output, fmt, cancel):
    with cancel.connection() as connection:
        sql, params = core.editable_query(
            connection, source, selection, edits, fmt, cancel=cancel,
            ordered=False, columns=columns,
        )
        connection.execute(
            f"COPY (SELECT {quote_identifier(column)} FROM ({sql})) "
            "TO ? (FORMAT PARQUET,ROW_GROUP_SIZE 2048)", [str(output), *params],
        )


def _extract(source, columns, selection, edits, column, root, writer, fmt, cancel):
    logical_columns = core.effective_columns(columns, edits)
    if max(len(columns), len(logical_columns)) <= core.WIDE_CSV_COLUMNS:
        output = root / "values.parquet"
        try:
            _copy_values(source, columns, selection, edits, column, output, fmt, cancel)
        except duckdb.OutOfMemoryException:
            cancel.check()
            output.unlink(missing_ok=True)
        else:
            _scan_parquet(output, writer.add, cancel)
            output.unlink()
            return
    from csv_workbench.wide import effective_rows, selection_matcher

    matches = selection_matcher(logical_columns, selection)
    index = logical_columns.index(column)
    with closing(effective_rows(source, columns, edits, cancel=cancel, fmt=fmt)) as rows:
        for _, row in rows:
            cancel.check()
            if matches(row):
                writer.add(row[index])


class _TypedStage:
    def __init__(self, root, cancel):
        self.root, self.cancel = root, cancel
        self.pending, self.size, self.count = [], 0, 0
        self.requires_exact = False

    @property
    def pattern(self):
        return escape(self.root.as_posix()) + "/typed-values-*.parquet"

    def add(self, raw, count):
        # Strict validation accepts integers/exponents beyond native cast bounds.
        # Keep those keys in the arbitrary-precision Python collation path.
        self.requires_exact |= len(raw) > SQL_KEY_CHARS
        size = len(raw.encode("utf-8")) + 8
        if self.pending and (len(self.pending) >= BATCH_ROWS or self.size + size > BATCH_BYTES):
            self.flush()
        self.pending.append((raw, count))
        self.size += size

    def flush(self):
        self.cancel.check()
        if not self.pending:
            return
        output = self.root / f"typed-values-{self.count:08}.parquet"
        pl.DataFrame(self.pending, orient="row", schema={"value": pl.String, "n": pl.Int64}).write_parquet(output)
        self.count += 1
        self.pending.clear()
        self.size = 0
        self.cancel.check()


class _Histogram:
    def __init__(self, total, kind, cancel):
        self.total, self.kind, self.cancel = total, kind, cancel
        self.key = self.raw = None
        self.weight = self.cumulative = self.pending = 0
        self.cut = 1
        self.lower = self.upper = None
        self.bins = []

    def add(self, raw, count):
        from csv_workbench.profile_numbers import canonical_key

        self.cancel.check()
        key = raw if self.kind == "date" else canonical_key(raw, self.kind, check=self.cancel.check)
        if self.key is not None and key != self.key:
            self._group()
        if self.key != key:
            self.key, self.raw, self.weight = key, raw, count
        else:
            self.raw = min(raw, self.raw)
            self.weight += count

    def _group(self):
        value = _preview(self.raw)
        self.lower = self.lower or value
        self.upper = value
        self.pending += self.weight
        self.cumulative += self.weight
        if self.cut < 64 and self.cumulative >= (self.cut * self.total + 63) // 64:
            self._close()
            while self.cut < 64 and self.cumulative >= (self.cut * self.total + 63) // 64:
                self.cut += 1

    def _close(self):
        self.bins.append(HistogramBin(self.lower, self.upper, self.pending))
        self.lower = self.upper = None
        self.pending = 0

    def finish(self):
        self.cancel.check()
        if self.key is not None:
            self._group()
        if self.pending:
            self._close()
        return tuple(self.bins)


def _sort_typed(stage, kind, cancel):
    from csv_workbench.sort_types import sort_terms

    output = stage.root / "typed-ordered.parquet"
    order = ",".join([*sort_terms('"value"', kind), '"value"'])
    with cancel.connection() as connection:
        connection.execute(
            f"COPY (SELECT * FROM read_parquet(?) ORDER BY {order}) TO ? (FORMAT PARQUET)",
            [str(output), stage.pattern],
        )
    return output


def _sqlite_histogram(db, stage, histogram, kind, cancel):
    from csv_workbench.profile_numbers import canonical_key, compare_keys

    def compare(left, right):
        cancel.check()
        if kind == "date":
            return (left > right) - (left < right)
        return compare_keys(canonical_key(left, kind, check=cancel.check),
                            canonical_key(right, kind, check=cancel.check))

    db.create_collation("profile_typed", compare)
    db.execute(
        "CREATE TABLE typed(value TEXT COLLATE profile_typed PRIMARY KEY,raw TEXT NOT NULL,"
        "n INTEGER NOT NULL CHECK(typeof(n)='integer' AND n>0)) WITHOUT ROWID"
    )

    def insert(raw, count):
        cancel.check()
        db.execute(
            "INSERT INTO typed VALUES (?,?,?) ON CONFLICT(value) "
            "DO UPDATE SET n=n+excluded.n,raw=min(raw,excluded.raw)", (raw, raw, count),
        )

    for file in stage.root.iterdir():
        cancel.check()
        if file.name.startswith("typed-values-") and file.suffix == ".parquet":
            _scan_parquet(file, insert, cancel)
    with closing(db.execute("SELECT raw,n FROM typed ORDER BY value COLLATE profile_typed")) as rows:
        for raw, count in rows:
            histogram.add(raw, count)


def _histogram(db, stage, total, kind, cancel):
    if kind not in {"integer", "number", "date"}:
        return (), "not_applicable"
    if not total:
        return (), "empty"
    stage.flush()
    histogram = _Histogram(total, kind, cancel)
    if stage.requires_exact:
        _sqlite_histogram(db, stage, histogram, kind, cancel)
        return histogram.finish(), "complete"
    try:
        ordered = _sort_typed(stage, kind, cancel)
    except duckdb.OutOfMemoryException:
        cancel.check()
        (stage.root / "typed-ordered.parquet").unlink(missing_ok=True)
        _sqlite_histogram(db, stage, histogram, kind, cancel)
    else:
        _scan_parquet(ordered, histogram.add, cancel)
    return histogram.finish(), "complete"


def _summarize(db, stage, column, kind, nullable, rows, cancel):
    from csv_workbench.profile_numbers import NumericAccumulator

    nulls = empty = distinct = invalid = nonempty_invalid = valid = 0
    date_min = date_max = None
    numeric = kind in {"integer", "number"}
    with NumericAccumulator(kind if numeric else "number", check=cancel.check) as numbers:
        with closing(db.execute("SELECT is_null,value,n FROM frequencies ORDER BY is_null,value")) as values:
            for flag, raw, count in values:
                cancel.check()
                if flag:
                    nulls = count
                    invalid += count if not nullable else 0
                    continue
                distinct += 1
                if raw == "":
                    empty = count
                    invalid += count if cell_error(raw, kind, nullable) else 0
                    continue
                if cell_error(raw, kind, nullable) is not None:
                    invalid += count
                    nonempty_invalid += count
                    continue
                valid += count
                if numeric:
                    numbers.add(raw, count)
                elif kind == "date":
                    date_min = min(date_min, raw) if date_min is not None else raw
                    date_max = max(date_max, raw) if date_max is not None else raw
                if kind in {"integer", "number", "date"}:
                    stage.add(raw, count)
        cancel.check()
        minimum, maximum = numbers.minimum(), numbers.maximum()
        if numeric:
            minimum = ValuePreview(minimum.text, minimum.length, minimum.truncated) if minimum else None
            maximum = ValuePreview(maximum.text, maximum.length, maximum.truncated) if maximum else None
        elif kind == "date":
            minimum = _preview(date_min) if date_min is not None else None
            maximum = _preview(date_max) if date_max is not None else None
        else:
            minimum = maximum = None
        total, average = (numbers.total(), numbers.average()) if numeric else (None, None)
    top = []
    with closing(db.execute(
        "SELECT is_null,profile_preview(value),profile_length(value),n FROM frequencies "
        "ORDER BY n DESC,is_null ASC,value COLLATE BINARY ASC LIMIT 20"
    )) as values:
        for flag, text, length, count in values:
            cancel.check()
            top.append(ValueFrequency(ValuePreview(None if flag else text, length, length > PREVIEW_CHARS), count))
    bins, status = _histogram(db, stage, valid, kind, cancel)
    return ColumnProfile(column, kind, nullable, rows, nulls, empty, distinct, invalid,
                         nonempty_invalid, valid, tuple(top), minimum, maximum,
                         total, average, bins, status)


def profile_csv_column(
    path, selection, edits, column, *, kind="text", nullable=True,
    fmt=None, cancel=None, document=None,
):
    """Profile all effective filtered rows; sorting and visible layout are irrelevant.

    ``valid`` excludes NULL and empty strings. ``invalid`` matches validation and
    can overlap those two counts; ``nonempty_invalid`` is a disjoint category.
    Returned display values are bounded and contain no temporary-resource owners.
    """
    cancel = cancel or Cancellation()
    cancel.check()
    if kind not in TYPES or type(nullable) is not bool:
        raise ValueError("Choose a valid column type and NULL setting.")
    if not isinstance(column, str) or not column:
        raise ValueError("Choose one source column to profile.")
    fmt = fmt or CsvFormat()
    path = Path(path).resolve(strict=True)
    document = Path(document or path).resolve(strict=True)
    revisions = tuple((source, file_revision(source)) for source in dict.fromkeys((path, document)))

    def check_sources():
        cancel.check()
        if any(file_revision(source) != revision for source, revision in revisions):
            raise ValueError("The source CSV changed during column profiling. Reopen it before profiling.")

    unordered = replace(selection, visible_columns=(column,), column_order=(),
                        sort_column=None, descending=False, extra_sort=(), pinned_columns=())
    with _snapshot(edits, cancel) as snapshot:
        return _profile_csv_column(path, unordered, snapshot, column, kind, nullable, fmt,
                                   cancel, check_sources)


@retry_csv_read
def _profile_csv_column(path, selection, snapshot, column, kind, nullable, fmt, cancel, check_sources):
    # Source/document revisions and edits stay frozen across parser retries.
    check_sources()
    with TemporaryDirectory(prefix="csv-profile-") as scratch:
        root = Path(scratch)
        with core.utf8_source(path, cancel, fmt) as source:
            columns = core.source_columns(source, cancel, fmt)
            if column not in core.effective_columns(columns, snapshot):
                raise ValueError(f"Unknown CSV column: {column}")
            check_sources()
            with _database(root / "frequencies.sqlite", cancel) as db, db:
                writer = _FrequencyWriter(db, cancel)
                _extract(source, columns, selection, snapshot, column, root, writer, fmt, cancel)
                writer.flush()
                check_sources()
                profile = _summarize(db, _TypedStage(root, cancel), column, kind, nullable,
                                     writer.rows, cancel)
                check_sources()
        check_sources()
    return profile

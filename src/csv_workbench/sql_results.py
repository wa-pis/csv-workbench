"""Private immutable SQL snapshots, with typed rows and bounded readers."""

import math
import pickle
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

import duckdb

from csv_workbench import core, sql_source
from csv_workbench.core import PAGE_SIZE, Cancellation, CsvFormat

SPOOL_BYTES = 8 * 2**20
DEFAULT_FORMAT = CsvFormat()


@contextmanager
def _connection(path, cancel, *, readonly=False):
    cancel.check()
    try:
        address = f"{path.as_uri()}?mode=ro" if readonly else str(path)
        with closing(sqlite3.connect(address, uri=readonly)) as db:
            db.execute("PRAGMA cache_size=-8192")
            db.execute("PRAGMA mmap_size=0")
            db.execute("PRAGMA temp_store=FILE")
            db.set_progress_handler(lambda: int(cancel.cancelled), 10000)
            yield db
            cancel.check()
    except sqlite3.Error as error:
        cancel.check()
        raise OSError(f"SQL result database: {error}") from error


def _spool(cursor, database, cancel, *, identities):
    """The only pickle input is a row returned by our own native SQL query."""
    with _connection(database, cancel) as db:
        db.execute("CREATE TABLE rows(pos INTEGER PRIMARY KEY, payload BLOB, rid INTEGER)")
        count, batch, size = 0, [], 0
        # A wide 100-character result needs about 13 MiB for 32 native rows.
        fetch_size = 32 if len(cursor.description) > core.WIDE_CSV_COLUMNS else 128
        while rows := cursor.fetchmany(fetch_size):
            for row in rows:
                cancel.check()
                payload = None if identities else pickle.dumps(tuple(row), protocol=5)
                batch.append((count, payload, row[0] if identities else None))
                count += 1
                size += len(payload) if payload is not None else 24
                if size >= SPOOL_BYTES or len(batch) >= 1024:
                    db.executemany("INSERT INTO rows VALUES(?,?,?)", batch)
                    db.commit()
                    batch.clear()
                    size = 0
        if batch:
            db.executemany("INSERT INTO rows VALUES(?,?,?)", batch)
        db.commit()
        cancel.check()
    return count


def _json_value(value):
    # JSON has neither exact decimals nor temporal types: retain their exact text.
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        if any(not isinstance(key, (str, int, float, bool, type(None))) for key in value):
            raise ValueError("JSON object keys must be text or numbers. CAST this SQL value to VARCHAR.")
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("JSON cannot represent NaN or infinity. CAST this SQL value to VARCHAR.")
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise ValueError("JSON cannot represent this SQL value. CAST it to VARCHAR.")


class SQLResult:
    """Owns a private scratch directory; close defers removal until readers finish."""

    def __init__(self, scratch, description, count, source, slices=()):
        self.scratch = scratch
        self.path = Path(scratch.name) / "result.sqlite"
        self.headers = [column[0] for column in description]
        self.types = [str(column[1]) for column in description]
        self.count, self.source, self.slices = count, source, tuple(slices)
        self._lock, self._readers, self._closing = Lock(), 0, False

    @contextmanager
    def _lease(self):
        with self._lock:
            if self._closing:
                raise ValueError("The SQL result is closed.")
            self._readers += 1
        try:
            yield
        finally:
            with self._lock:
                self._readers -= 1
                cleanup = self._closing and not self._readers
            if cleanup:
                self.scratch.cleanup()

    def close(self):
        with self._lock:
            self._closing = True
            cleanup = not self._readers
        if cleanup:
            self.scratch.cleanup()

    def iter_rows(self, *, cancel=None, start=0, reverse=False, batch_size=PAGE_SIZE):
        """Yield inclusive (position, typed tuple), without rerunning the query."""
        cancel = cancel or Cancellation()
        operator, direction = ("<=", "DESC") if reverse else (">=", "ASC")
        with (
            self._lease(),
            _connection(self.path, cancel, readonly=True) as db,
            closing(db.execute(
                f"SELECT pos,payload,rid FROM rows WHERE pos{operator}? ORDER BY pos {direction}",
                (start,),
            )) as cursor,
        ):
            while batch := cursor.fetchmany(batch_size if self.slices else 1):
                cancel.check()
                values = sql_source.read_selected_rows(
                    self.slices, [row[2] for row in batch], cancel,
                ) if self.slices else None
                for index, (position, payload, _) in enumerate(batch):
                    cancel.check()
                    # This database is generated internally, never opened from user input.
                    row = values[index] if values is not None else pickle.loads(payload)
                    yield position, row
        cancel.check()

    def page(self, offset, *, cancel=None, limit=PAGE_SIZE):
        if offset < 0 or limit < 0:
            raise ValueError("Page offset and limit must be nonnegative.")
        rows = []
        if not limit:
            with self._lease():
                (cancel or Cancellation()).check()
            return list(self.headers), [], offset < self.count
        with closing(self.iter_rows(cancel=cancel, start=offset,
                                    batch_size=min(limit, PAGE_SIZE))) as records:
            for _, row in records:
                rows.append(row)
                if len(rows) == limit:
                    break
        return list(self.headers), rows, offset + len(rows) < self.count

    def find(self, needle, anchor=(-1, -1), forward=True, *, cancel=None, search=None):
        """Find after/before the anchor; matching uses the table's literal Unicode case rules."""
        cancel = cancel or Cancellation()
        cancel.check()
        if not needle and search is None:
            return None
        if search is not None:
            from csv_workbench.search import display_text, find_cells, scope_indices

            indices = scope_indices(self.headers, search)
            order = indices if forward else indices[::-1]
            anchor_row, anchor_column = anchor
            with closing(self.iter_rows(cancel=cancel,
                                        start=max(0, anchor_row) if forward else anchor_row,
                                        reverse=not forward)) as records:
                def cells():
                    for position, values in records:
                        for column in order:
                            cancel.check()
                            if position == anchor_row and (
                                column <= anchor_column if forward else column >= anchor_column
                            ):
                                continue
                            yield position, column, display_text(values[column])

                return find_cells(cells(), search, cancel=cancel)
        needle = core.search_lower(needle)
        anchor_row, anchor_column = anchor
        columns = range(len(self.headers)) if forward else range(len(self.headers) - 1, -1, -1)
        with closing(self.iter_rows(cancel=cancel, start=max(0, anchor_row) if forward else anchor_row,
                                    reverse=not forward)) as records:
            for position, row in records:
                for column in columns:
                    cancel.check()
                    if position == anchor_row and (
                        column <= anchor_column if forward else column >= anchor_column
                    ):
                        continue
                    value = row[column]
                    if value is not None and needle in core.search_lower(str(value)):
                        return position, column
        return None

    def export(self, destination, format="CSV", *, output_format=DEFAULT_FORMAT, cancel=None):
        cancel = cancel or Cancellation()
        cancel.check()
        if format not in ("CSV", "JSON", "Markdown"):
            raise ValueError("Choose CSV, JSON or Markdown.")
        if format == "JSON" and len(set(self.headers)) != len(self.headers):
            raise ValueError("JSON export requires unique column names. Add aliases to the SQL query.")
        destination = Path(destination).absolute()
        if destination.resolve() == self.source or (
            destination.exists() and self.source.exists() and destination.samefile(self.source)
        ):
            raise ValueError("Choose a destination other than the source CSV.")
        with TemporaryDirectory(dir=destination.parent) as scratch:
            output = Path(scratch) / "export"
            with closing(self.iter_rows(cancel=cancel)) as records:
                rows = (row for _, row in records)
                if format == "CSV":
                    count = core.write_csv_records(self.headers, rows, output, output_format, cancel)
                else:
                    if format == "JSON":
                        rows = (tuple(_json_value(value) for value in row) for row in rows)
                    count = core.write_text_records(self.headers, rows, output, format, cancel)
            cancel.publish(output, destination)
        return count


@core.retry_csv_read
def prepare_sql_result(path, sql, *, fmt=DEFAULT_FORMAT, cancel=None):
    """Execute one saved-CSV SELECT once; publish a complete immutable disk snapshot."""
    cancel = cancel or Cancellation()
    cancel.check()
    source = Path(path).resolve(strict=True)
    revision = core.file_revision(source)
    scratch = TemporaryDirectory(prefix="csv-sql-result-")
    database = Path(scratch.name) / "result.sqlite"
    slices = ()
    try:
        with core.utf8_source(source, cancel, fmt) as decoded:
            columns = core.source_columns(decoded, cancel, fmt)
            if len(columns) > core.WIDE_CSV_COLUMNS:
                with sql_source.staged_query(
                    decoded, columns, sql, cancel, fmt, Path(scratch.name),
                ) as prepared:
                    description, cursor, manifest, identities = prepared
                    count = _spool(cursor, database, cancel, identities=identities)
                    if identities:
                        slices = manifest
                if not slices:
                    for part, _, _ in manifest:
                        part.unlink()
            else:
                with cancel.connection() as connection:
                    statements = connection.extract_statements(sql)
                    if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
                        raise ValueError("Enter one SELECT statement.")
                    connection.execute(
                        f"CREATE TABLE csv_data AS SELECT * FROM {fmt.source}",
                        [core.csv_pattern(decoded)],
                    )
                    cancel.check()
                    connection.execute("SET enable_external_access = false")
                    connection.execute("SET lock_configuration = true")
                    cursor = connection.sql(statements[0].query)
                    description = cursor.description
                    try:
                        count = _spool(cursor, database, cancel, identities=False)
                    except BaseException:
                        # Closing an untouched relation can execute it after a spool error.
                        del cursor
                        raise
                    else:
                        cursor.close()
        cancel.check()
        if core.file_revision(source) != revision:
            raise ValueError("The source CSV changed while preparing the SQL result. Run it again.")
        return SQLResult(scratch, description, count, source, slices)
    except BaseException:
        scratch.cleanup()
        raise

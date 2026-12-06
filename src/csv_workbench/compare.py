"""Disk-backed, exact comparison of two saved CSVs."""

import json
import sqlite3
from contextlib import ExitStack, closing
from pathlib import Path
from tempfile import TemporaryDirectory

from csv_workbench.core import (
    WIDE_CSV_COLUMNS,
    Cancellation,
    CsvFormat,
    DiskResult,
    csv_columns,
    csv_pattern,
    file_revision,
    iter_csv_rows,
    quote_identifier,
    retry_csv_read,
    utf8_source,
)
from csv_workbench.wide import WideResult, _connection


def stage_wide_csv(db, table, source, columns, key, values, *, cancel, fmt, name):
    indices = {column: index for index, column in enumerate(columns)}
    key_index = indices[key]
    projected = [indices[column] for column in values]
    db.execute(f"CREATE TABLE {table}(key TEXT PRIMARY KEY,cells TEXT NOT NULL) WITHOUT ROWID")
    with closing(iter_csv_rows(source, columns, cancel, fmt)) as rows:
        for row in rows:
            cancel.check()
            value = row[key_index]
            if value is None or value == "":
                raise ValueError(f"Duplicate or empty key {value!r} in {name}.")
            cells = json.dumps([row[index] for index in projected],
                               ensure_ascii=False, separators=(",", ":"))
            try:
                db.execute(f"INSERT INTO {table} VALUES (?,?)", (value, cells))
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"Duplicate or empty key {value!r} in {name}.") from exc
    cancel.check()


def merge_wide_rows(db, *, cancel):
    """Yield actual differences while retaining one payload from each keyed scan."""
    with closing(db.execute("SELECT key,cells FROM before ORDER BY key")) as before, closing(
        db.execute("SELECT key,cells FROM after ORDER BY key")
    ) as after:
        left, right = before.fetchone(), after.fetchone()
        while left is not None or right is not None:
            cancel.check()
            if right is None or (left is not None and left[0] < right[0]):
                yield "Removed", left[0], left[1], None
                left = before.fetchone()
            elif left is None or right[0] < left[0]:
                yield "Added", right[0], None, right[1]
                right = after.fetchone()
            else:
                if left[1] != right[1]:
                    yield "Changed", left[0], left[1], right[1]
                left, right = before.fetchone(), after.fetchone()
    cancel.check()


def compare_wide_csv(scratch, sources, schemas, paths, formats, key, *, cancel):
    root = Path(scratch.name)
    stage, output = root / "stage.sqlite", root / "result.sqlite"
    values = [column for column in schemas[0] if column != key]
    headers = ["Status", "Key", *(f"{label}: {column}"
               for column in values for label in ("Before", "After"))]
    counts = {}
    with _connection(stage, cancel) as db, db, _connection(output, cancel) as result, result:
        for table, source, columns, path, fmt in zip(
            ("before", "after"), sources, schemas, paths, formats, strict=True,
        ):
            stage_wide_csv(db, table, source, columns, key, values,
                           cancel=cancel, fmt=fmt, name=path.name)
        result.executescript(
            "CREATE TABLE rows(rid INTEGER PRIMARY KEY,cells TEXT NOT NULL);"
            "CREATE TABLE positions(pos INTEGER PRIMARY KEY,rid INTEGER NOT NULL);"
        )
        with closing(merge_wide_rows(db, cancel=cancel)) as differences:
            for rid, (status, key_value, before, after) in enumerate(differences):
                cancel.check()
                left = json.loads(before) if before is not None else [None] * len(values)
                right = json.loads(after) if after is not None else [None] * len(values)
                cells = [status, key_value, *(value for pair in zip(left, right, strict=True)
                                             for value in pair)]
                result.execute("INSERT INTO rows VALUES (?,?)", (
                    rid, json.dumps(cells, ensure_ascii=False, separators=(",", ":")),
                ))
                result.execute("INSERT INTO positions VALUES (?,?)", (rid, rid))
                counts[status] = counts.get(status, 0) + 1
    cancel.check()
    stage.unlink()
    return WideResult(scratch, output, headers, False, ""), counts


def compare_narrow_csv(scratch, sources, columns, formats, key, *, cancel, paths):
    root = Path(scratch.name)
    with cancel.connection() as connection:
        for index, (source, fmt, path) in enumerate(zip(sources, formats, paths, strict=True)):
            stage = root / f"{index}.parquet"
            connection.execute(
                f"COPY (SELECT * FROM {fmt.source}) TO ? (FORMAT PARQUET)",
                [str(stage), csv_pattern(source)],
            )
            identifier = quote_identifier(key)
            invalid = connection.execute(
                f"SELECT {identifier} FROM read_parquet(?) GROUP BY {identifier} "
                f"HAVING {identifier} IS NULL OR {identifier} = '' OR count(*) > 1 LIMIT 1",
                [str(stage)],
            ).fetchone()
            if invalid is not None:
                raise ValueError(f"Duplicate or empty key {invalid[0]!r} in {path.name}.")
        identifier = quote_identifier(key)
        values = [column for column in columns if column != key]
        differences = [
            f"l.{quote_identifier(column)} IS DISTINCT FROM r.{quote_identifier(column)}"
            for column in values
        ]
        projection = [
            (f"CASE WHEN l.{identifier} IS NULL THEN 'Added' "
             f"WHEN r.{identifier} IS NULL THEN 'Removed' ELSE 'Changed' END AS Status"),
            f"coalesce(l.{identifier}, r.{identifier}) AS Key",
        ]
        for column in values:
            for alias, label in (("l", "Before"), ("r", "After")):
                projection.append(
                    f"{alias}.{quote_identifier(column)} AS {quote_identifier(label + ': ' + column)}"
                )
        sql = (
            f"SELECT {', '.join(projection)} FROM read_parquet(?) l "
            f"FULL OUTER JOIN read_parquet(?) r ON l.{identifier} = r.{identifier} "
            f"WHERE l.{identifier} IS NULL OR r.{identifier} IS NULL"
            + (" OR " + " OR ".join(differences) if differences else "")
            + " ORDER BY 2"
        )
        output = root / "result.parquet"
        connection.execute(
            f"COPY ({sql}) TO ? (FORMAT PARQUET)",
            [str(output), str(root / "0.parquet"), str(root / "1.parquet")],
        )
        counts = dict(connection.execute(
            "SELECT Status, count(*) FROM read_parquet(?) GROUP BY Status", [str(output)]
        ).fetchall())
    (root / "0.parquet").unlink()
    (root / "1.parquet").unlink()
    return DiskResult(scratch, output), counts


@retry_csv_read
def compare_csv(left, right, key, *, left_format=None, right_format=None, cancel=None):
    cancel = cancel or Cancellation()
    cancel.check()
    left_format, right_format = left_format or CsvFormat(), right_format or CsvFormat()
    revisions = file_revision(left), file_revision(right)
    scratch = TemporaryDirectory(prefix="csv-compare-")
    try:
        with ExitStack() as stack:
            paths, formats = (left, right), (left_format, right_format)
            sources = [stack.enter_context(utf8_source(path, cancel, fmt))
                       for path, fmt in zip(paths, formats, strict=True)]
            schemas = []
            with cancel.connection() as connection:
                for path, source, fmt in zip(paths, sources, formats, strict=True):
                    columns = csv_columns(connection, source, fmt, cancel=cancel)
                    schemas.append(columns)
                    if key not in columns:
                        raise ValueError(f"Key column {key!r} is missing in {path.name}.")
            columns = schemas[0]
            if set(columns) != set(schemas[1]):
                raise ValueError("CSV column names must match; column order may differ.")
            if 2 * len(columns) > WIDE_CSV_COLUMNS:
                result, counts = compare_wide_csv(
                    scratch, sources, schemas, paths, formats, key, cancel=cancel,
                )
            else:
                result, counts = compare_narrow_csv(
                    scratch, sources, columns, formats, key, cancel=cancel, paths=paths,
                )
        cancel.check()
        if revisions != (file_revision(left), file_revision(right)):
            raise ValueError("A source CSV changed during comparison. Try again.")
        return result, counts, result.page(0, cancel=cancel)
    except BaseException:
        scratch.cleanup()
        raise

"""Stage wide CSVs on disk before executing read-only DuckDB SQL."""

from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import polars as pl

from csv_workbench.core import PAGE_SIZE, iter_csv_rows
from csv_workbench.sql_sort import thin_sorted_query


def query_wide_csv(source, columns, sql, cancel, fmt):
    with TemporaryDirectory(prefix="csv-workbench-sql-") as scratch:
        scratch = Path(scratch)
        with staged_query(source, columns, sql, cancel, fmt, scratch, preview=True) as prepared:
            description, cursor, slices, narrow = prepared
            rows = cursor.fetchmany(PAGE_SIZE + 1)
            cancel.check()
        headers = [column[0] for column in description]
        if not narrow:
            return headers, rows[:PAGE_SIZE], len(rows) > PAGE_SIZE
        # Release DuckDB's scan buffers before decoding the selected immutable slices.
        wanted = [row[0] for row in rows]
        values = read_selected_rows(slices, wanted[:PAGE_SIZE], cancel)
        return headers, values, len(wanted) > PAGE_SIZE


@contextmanager
def staged_query(source, columns, sql, cancel, fmt, scratch, *, preview=False):
    """Share the validated sandbox and identity-only wide sort with full results."""
    with cancel.connection() as connection:
        statements = connection.extract_statements(sql)
        if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
            raise ValueError("Enter one SELECT statement.")
        connection.execute("SET threads = 1")
        # The late-materialization rewrite of LIMIT adds a full-width rowid sort.
        connection.execute("SET disabled_optimizers = 'late_materialization'")
        slices = load_csv_view(connection, source, columns, cancel, fmt, scratch)
        cancel.check()
        connection.execute("SET enable_external_access = false")
        connection.execute("SET lock_configuration = true")
        cursor = connection.sql(statements[0].query)
        description = cursor.description
        rowid_name = "__csv_workbench_row"
        while any(rowid_name.lower() in name.lower() for name in [*columns, sql]):
            rowid_name += "_"
        source_query = f'SELECT row_number() OVER () - 1 AS "{rowid_name}", * FROM csv_data'
        narrow = thin_sorted_query(
            connection, statements[0].query, columns,
            source_query=source_query, rowid_name=rowid_name,
        )
        if narrow is not None:
            # An unexecuted relation's close() executes it; discard metadata instead.
            del cursor
            cursor = connection.sql(narrow)
            if preview:
                cursor = cursor.limit(PAGE_SIZE + 1)
        # Fetching a bounded streaming page also avoids a full-width result collector.
        try:
            yield description, cursor, slices, narrow is not None
        except BaseException:
            # close() can execute an untouched relation. The connection owns cleanup.
            del cursor
            raise
        else:
            cursor.close()


def load_csv_view(connection, source, columns, cancel, fmt, scratch):
    """Bound ingestion by both row count and UTF-8 payload size, including NULLs."""
    batch = []
    size = 0
    parts = []
    slices = []
    row_count = 0
    schema = dict.fromkeys(columns, pl.String)

    def flush():
        nonlocal size, row_count
        if batch or not parts:
            cancel.check()
            stage = scratch / f"{len(parts):08}.parquet"
            pl.DataFrame(batch, schema=schema, orient="row").write_parquet(stage)
            cancel.check()
            parts.append(str(stage.resolve()))
            slices.append((stage, row_count, len(batch)))
            row_count += len(batch)
            batch.clear()
            size = 0

    with closing(iter_csv_rows(source, columns, cancel, fmt)) as rows:
        for row in rows:
            payload_size = sum(len(value.encode("utf-8")) if value is not None else 8 for value in row)
            if batch and (len(batch) >= 1024 or size + payload_size > 8 * 2**20):
                flush()
            batch.append(row)
            size += payload_size
        flush()
    cancel.check()
    connection.read_parquet(parts, hive_partitioning=False).create_view("csv_data")
    # Allow only the generated slices of this CSV after external access is disabled.
    connection.execute("SET allowed_paths = ?", [parts])
    return slices


def read_selected_rows(slices, wanted, cancel):
    """Hydrate only a bounded page, without wide DuckDB sort/window vectors."""
    selected = {}
    for path, start, count in slices:
        indices = [rid for rid in wanted if start <= rid < start + count]
        if not indices:
            continue
        cancel.check()
        frame = pl.read_parquet(path)
        for rid in indices:
            cancel.check()
            selected[rid] = frame.row(rid - start)
        del frame
    cancel.check()
    return [selected[rid] for rid in wanted]

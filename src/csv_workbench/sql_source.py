"""Stage wide CSVs on disk before executing read-only DuckDB SQL."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import polars as pl

from csv_workbench.core import PAGE_SIZE, iter_csv_rows


def query_wide_csv(source, columns, sql, cancel, fmt):
    with TemporaryDirectory(prefix="csv-workbench-sql-") as scratch:
        scratch = Path(scratch)
        with cancel.connection() as connection:
            statements = connection.extract_statements(sql)
            if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
                raise ValueError("Enter one SELECT statement.")
            connection.execute("SET threads = 1")
            # The late-materialization rewrite of LIMIT adds a full-width rowid sort.
            connection.execute("SET disabled_optimizers = 'late_materialization'")
            load_csv_view(connection, source, columns, cancel, fmt, scratch)
            cancel.check()
            connection.execute("SET enable_external_access = false")
            connection.execute("SET lock_configuration = true")
            cursor = connection.sql(statements[0].query)
            headers = [column[0] for column in cursor.description]
            # Fetching a bounded streaming page also avoids a full-width result collector.
            try:
                rows = cursor.fetchmany(PAGE_SIZE + 1)
                cancel.check()
            finally:
                cursor.close()
            return headers, rows[:PAGE_SIZE], len(rows) > PAGE_SIZE


def load_csv_view(connection, source, columns, cancel, fmt, scratch):
    """Bound ingestion by both row count and UTF-8 payload size, including NULLs."""
    batch = []
    size = 0
    parts = []
    schema = dict.fromkeys(columns, pl.String)

    def flush():
        nonlocal size
        if batch or not parts:
            cancel.check()
            stage = scratch / f"{len(parts):08}.parquet"
            pl.DataFrame(batch, schema=schema, orient="row").write_parquet(stage)
            cancel.check()
            parts.append(str(stage.resolve()))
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

"""Failed Futures must not retain SQLite readers after their connections close."""

from concurrent.futures import CancelledError, ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import duckdb
import polars as pl
import pytest

from csv_workbench.core import Cancellation
from csv_workbench.edits import DiskEdits


def populated():
    edits = DiskEdits().updated((((i, 0), 'value-' + str(i)) for i in range(100_000)),
                                cancel=Cancellation())
    edits.store.db.execute('PRAGMA busy_timeout=0')
    assert edits.store.db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone() == (0, 0, 0)
    return edits


def prove_no_reader_lock(edits):
    # A new write makes a leaked old read transaction visible to checkpoint.
    later = edits.updated([((100_000, 0), 'later')], cancel=Cancellation())
    assert later[(100_000, 0)] == 'later'
    assert edits.store.db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone() == (0, 0, 0)


def test_cancelled_rows_retained_future_closes_cursor_before_connection():
    edits = populated()
    root = Path(edits.store.scratch.name)
    baseline = edits.descriptor()
    token = Cancellation()

    def consume():
        with closing(edits.store.rows(edits.versions, cancel=token, ordered=True)) as rows:
            for index, _row in enumerate(rows):
                if index == 10_000:
                    token.cancel()

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            failed = pool.submit(consume)
            with pytest.raises(CancelledError):
                failed.result(timeout=10)
            assert edits.descriptor() == baseline
            assert edits.store.db.execute('SELECT count(*) FROM patches').fetchone()[0] == 100_000
            prove_no_reader_lock(edits)
            # Keep the original exception and every traceback frame alive.
            assert isinstance(failed.exception(), CancelledError)
            with closing(edits.store.rows(edits.versions, cancel=Cancellation(), ordered=True)) as rows:
                count, last = 0, None
                for row in rows:
                    count += 1
                    last = row
            assert count == 100_000 and last == (99_999, 0, 'value-99999', 0)
            assert edits.descriptor() == baseline
            assert isinstance(failed.exception(), CancelledError)
    finally:
        edits.store._finalizer()
    assert not root.exists()


def test_cancelled_parquet_load_retained_future_closes_cursor_and_retries(monkeypatch):
    edits = populated()
    root = Path(edits.store.scratch.name)
    baseline = edits.descriptor()
    token = Cancellation()
    write = pl.DataFrame.write_parquet
    written = []

    def interrupted(frame, *args, **kwargs):
        value = write(frame, *args, **kwargs)
        written.append(frame.height)
        token.cancel()
        token.check()
        return value

    def load():
        with duckdb.connect(config={'threads': 1, 'memory_limit': '64MiB'}) as connection:
            edits.load(connection, token)

    try:
        monkeypatch.setattr(pl.DataFrame, 'write_parquet', interrupted)
        with ThreadPoolExecutor(max_workers=1) as pool:
            failed = pool.submit(load)
            with pytest.raises(CancelledError):
                failed.result(timeout=15)
            assert written and sum(written) < 100_000
            assert edits.descriptor() == baseline
            assert not list(root.glob('*.parquet'))
            assert {path.name for path in root.iterdir()} <= {'edits.sqlite', 'edits.sqlite-wal', 'edits.sqlite-shm'}
            prove_no_reader_lock(edits)
            monkeypatch.setattr(pl.DataFrame, 'write_parquet', write)
            with duckdb.connect(config={'threads': 1, 'memory_limit': '64MiB'}) as connection:
                edits.load(connection, Cancellation())
                assert connection.execute('SELECT count(*) FROM cell_edits').fetchone()[0] == 100_000
                assert connection.execute('SELECT val FROM cell_edits WHERE rid=99999').fetchone()[0] == 'value-99999'
            assert edits.descriptor() == baseline
            assert isinstance(failed.exception(), CancelledError)
    finally:
        edits.store._finalizer()
    assert not root.exists()

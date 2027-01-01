"""Large derived cells survive bounded SQLite/Parquet bridges without truncation."""

import csv
import tracemalloc
from concurrent.futures import CancelledError
from contextlib import closing
from pathlib import Path

import duckdb
import polars as pl
import pytest

from csv_workbench.core import Cancellation, CsvFormat
from csv_workbench.derive import DeriveRecipe, prepare_derivation
from csv_workbench.edits import DiskEdits

BRIDGE_BYTES = 4 * 2**20


@pytest.fixture
def large_derivation(tmp_path):
    source = tmp_path / 'large-cells.csv'
    cells = []
    for row in range(8):
        unit = ('a', 'é', '漢', '🙂')[row % 4]
        body = unit * ((3 * 2**18 - 64) // len(unit.encode('utf-8')))
        cells.append(f'{row}:{body}:end-{row}')
    with source.open('w', encoding='utf-8', newline='') as output:
        writer = csv.writer(output)
        writer.writerow(('tag', 'payload'))
        writer.writerows((f'row-{row}', value) for row, value in enumerate(cells))
        writer.writerow(('row-null', 'original'))
        writer.writerow(('row-empty', 'original'))
    # Keep real NULL and empty-string patches alongside the generated values;
    # they must survive both an older generation and the new derived schema.
    original = DiskEdits().updated([((8, 1), None), ((9, 1), '')], cancel=Cancellation())
    plan = batch = None
    try:
        plan = prepare_derivation(
            source, original, DeriveRecipe('combine', ('tag', 'payload'), ('joined',), '::'),
            fmt=CsvFormat(encoding='utf-8-sig'), cancel=Cancellation())
        assert plan.errors == 0 and plan.scanned_rows == 10 and plan.nulls == 1
        batch = plan.prepare(original, cancel=Cancellation())
        plan.close()
        expected = {(row, 2): f'row-{row}::{value}' for row, value in enumerate(cells)}
        assert all(700 * 1024 < len(value.encode('utf-8')) < 1024**2
                   for value in expected.values())
        expected.update({(8, 1): None, (9, 1): '', (9, 2): 'row-empty::'})
        yield batch.after, expected
    finally:
        if plan is not None:
            plan.close()
        if batch is not None:
            batch.close()
        original.store._finalizer()


def oracle(edits, expected):
    with duckdb.connect() as connection:
        edits.load(connection, Cancellation())
        rows = connection.execute('SELECT rid,col,val FROM cell_edits ORDER BY rid,col').fetchall()
    assert rows == [(rid, column, value) for (rid, column), value in sorted(expected.items())]


def test_large_sqlite_patch_stream_yields_one_cell_before_buffering_the_document(large_derivation):
    edits, expected = large_derivation
    # SQLite's old fetchmany(2048) materialized all eight large cells before
    # returning the first one. Track Python allocations only around that read.
    traced = tracemalloc.is_tracing()
    if not traced:
        tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        baseline = tracemalloc.get_traced_memory()[0]
        with closing(edits.store.rows(edits.versions, cancel=Cancellation(), ordered=True)) as rows:
            first = next(rows)
            peak = tracemalloc.get_traced_memory()[1] - baseline
            assert first == (0, 2, expected[(0, 2)], 0)
            assert peak < BRIDGE_BYTES, f'First SQLite row buffered {peak:,} bytes'
            remaining = list(rows)
        assert [first, *remaining] == [(rid, column, value, 0)
                                       for (rid, column), value in sorted(expected.items())]
        assert dict(edits.items()) == expected
    finally:
        if not traced:
            tracemalloc.stop()


def inspect_write(frame, path):
    values = frame.get_column('val').to_list()
    # The bridge's documented conservative budget accounts for simultaneous
    # Python/SQLite/UTF-8 values, rather than only compressed Parquet bytes.
    estimate = sum(128 + 6 * len(value) if value is not None else 128 for value in values)
    assert 0 < frame.height <= 32768
    assert estimate <= BRIDGE_BYTES or frame.height == 1
    assert frame.estimated_size() <= BRIDGE_BYTES or frame.height == 1
    return frame.get_column('generation')[0], frame.height, estimate, Path(path)


def test_real_parquet_parts_are_byte_bounded_and_duckdb_reads_every_full_value(
        large_derivation, monkeypatch):
    edits, expected = large_derivation
    write = pl.DataFrame.write_parquet
    parts = []

    def observed(frame, path, *args, **kwargs):
        parts.append(inspect_write(frame, path))
        return write(frame, path, *args, **kwargs)

    monkeypatch.setattr(pl.DataFrame, 'write_parquet', observed)
    oracle(edits, expected)
    generated_version = edits.versions[-1]
    generated_parts = [part for part in parts if part[0] == generated_version]
    assert len(generated_parts) > 1  # Row-count-only batching would write all 8 large cells at once.
    assert sum(part[1] for part in generated_parts) == 9
    directories = [Path(edits.store.scratch.name) / f'{version}.parquet'
                   for version in edits.versions]
    assert all(directory.is_dir() for directory in directories)
    paths = [str(path) for directory in directories for path in directory.glob('*.parquet')]
    with duckdb.connect() as connection:
        actual = connection.execute('''
            SELECT rid,col,val,missing FROM read_parquet(?) ORDER BY rid,col
        ''', [paths]).fetchall()
    assert actual == [(rid, column, value, 0) for (rid, column), value in sorted(expected.items())]
    writes = len(parts)
    oracle(edits, expected)
    assert len(parts) == writes  # Reusing a complete cache preserves all full values.


def test_cancel_after_real_large_part_removes_partial_cache_and_retry_is_complete(
        large_derivation, monkeypatch):
    edits, expected = large_derivation
    write = pl.DataFrame.write_parquet
    token = Cancellation()
    generated_version = edits.versions[-1]
    generated_cache = Path(edits.store.scratch.name) / f'{generated_version}.parquet'
    first_large = []

    def cancel_after_write(frame, path, *args, **kwargs):
        part = inspect_write(frame, path)
        result = write(frame, path, *args, **kwargs)
        if part[0] == generated_version and not first_large:
            assert Path(path).is_file()  # Cancel after real I/O, not before a stubbed writer.
            first_large.append(part)
            token.cancel()
        return result

    monkeypatch.setattr(pl.DataFrame, 'write_parquet', cancel_after_write)
    with duckdb.connect() as connection, pytest.raises(CancelledError):
        edits.load(connection, token)
    assert first_large and not first_large[0][3].parent.exists()
    assert not generated_cache.exists()
    expected_completed = {f'{version}.parquet' for version in edits.versions[:-1]}
    assert {path.name for path in Path(edits.store.scratch.name).iterdir()
            if path.is_dir()} == expected_completed
    assert dict(edits.items()) == expected
    monkeypatch.setattr(pl.DataFrame, 'write_parquet', write)
    oracle(edits, expected)
    assert generated_cache.is_dir()
    assert {path.name for path in Path(edits.store.scratch.name).iterdir()
            if path.is_dir()} == {f'{version}.parquet' for version in edits.versions}

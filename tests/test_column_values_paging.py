"""Facet pages stream the ordered Parquet file without sorting its values again."""

from concurrent.futures import CancelledError
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest

from csv_workbench.column_values import column_values_page
from csv_workbench.core import PAGE_SIZE, Cancellation, DiskResult, search_lower


@pytest.fixture(scope='module')
def ordered_result(tmp_path_factory):
    scratch = TemporaryDirectory(dir=tmp_path_factory.mktemp('facet-pages'))
    result = DiskResult(scratch, Path(scratch.name) / 'values.parquet')
    count = 32_771
    special = ['', None, 'NULL', 'İt', 'it', 'ΟΣ iT', 'Ος it', 'οσ IT', 'É', 'e\u0301',
               '😀', '👩\u200d💻', 'line\nbreak', "x%_[]'--"]
    expected = sorted(
        [(f'value-{i:05}', i % 7 + 1) for i in range(count)]
        + [(value, 100) for value in special],
        key=lambda row: (row[0] is None, row[0] or ''),
    )
    with Cancellation().connection() as connection:
        connection.execute('''
            COPY (SELECT * FROM (
                SELECT 'value-' || lpad(i::VARCHAR, 5, '0') AS "Value", i % 7 + 1 AS "Frequency"
                FROM range(?) t(i)
                UNION ALL SELECT unnest(?) AS "Value", 100 AS "Frequency"
            ) ORDER BY "Value" NULLS LAST)
            TO ? (FORMAT PARQUET, ROW_GROUP_SIZE 2048)
        ''', [str(result.path), count, special])
        groups = connection.execute(
            'SELECT count(DISTINCT row_group_id) FROM parquet_metadata(?)', [str(result.path)],
        ).fetchone()[0]
        assert groups >= 16
    try:
        yield result, expected
    finally:
        scratch.cleanup()


def test_all_pages_match_physical_disk_result_order_across_many_row_groups(ordered_result):
    result, expected = ordered_result
    actual = []
    for offset in range(0, len(expected), PAGE_SIZE):
        rows, more = column_values_page(result, '', offset, cancel=Cancellation())
        headers, physical_rows, physical_more = result.page(offset)
        assert headers == ['Value', 'Frequency']
        assert rows == physical_rows == expected[offset:offset + PAGE_SIZE]
        assert more == physical_more == (offset + PAGE_SIZE < len(expected))
        actual.extend(rows)
    assert actual == expected and actual[0][0] == '' and actual[-1][0] is None
    for offset in [2040, 2048, 8190, 16_384, len(expected) - 200]:
        assert column_values_page(result, '', offset, cancel=Cancellation())[0] == (
            expected[offset:offset + PAGE_SIZE]
        )


@pytest.mark.parametrize('search', ['VALUE-', 'οσ it', 'iT', "%_[]'--", 'missing'])
def test_search_preserves_full_physical_order_and_literal_unicode_matching(ordered_result, search):
    result, expected = ordered_result
    matches = [row for row in expected
               if row[0] is not None and search_lower(search) in search_lower(row[0])]
    actual = []
    for offset in range(0, max(1, len(matches)), PAGE_SIZE):
        rows, more = column_values_page(result, search, offset, cancel=Cancellation())
        assert rows == matches[offset:offset + PAGE_SIZE]
        assert more == (offset + PAGE_SIZE < len(matches))
        actual.extend(rows)
    assert actual == matches


@pytest.mark.parametrize(('search', 'offset'), [('', 10_000), ('VALUE-', 10_000),
                                             ('', 2**40), ('VALUE-', 2**40)])
@pytest.mark.parametrize('limit', [1, 37, PAGE_SIZE])
def test_large_offsets_stream_without_a_sort_and_fetch_only_one_page(
        ordered_result, monkeypatch, search, offset, limit):
    result, expected = ordered_result
    cancel, plans, fetched = Cancellation(), [], []
    connection_context = cancel.connection

    @contextmanager
    def observe():
        with connection_context() as connection:
            assert connection.execute(
                "SELECT current_setting('preserve_insertion_order'), current_setting('threads')",
            ).fetchone() == (True, 2)

            def execute(sql, params):
                plans.append(connection.execute('EXPLAIN ' + sql, params).fetchone()[1])
                rows = connection.execute(sql, params).fetchall()
                fetched.append(len(rows))
                return SimpleNamespace(fetchall=lambda: rows)

            yield SimpleNamespace(execute=execute)

    monkeypatch.setattr(cancel, 'connection', observe)
    rows, more = column_values_page(result, search, offset, cancel=cancel, limit=limit)
    matches = expected if not search else [row for row in expected
                                          if row[0] is not None and 'value-' in row[0]]
    assert rows == matches[offset:offset + limit]
    assert more == (offset + limit < len(matches))
    assert max(fetched) <= limit + 1
    # DuckDB may sort the limited page by physical file position after late
    # materialization; sorting the entire Value column is the memory regression.
    assert all('TOP_N' not in plan and 'Value ASC' not in plan and '"Value" ASC' not in plan
               for plan in plans)


@pytest.mark.parametrize('when', ['before', 'after-fetch'])
def test_cancelled_page_never_publishes_or_removes_the_reusable_disk_result(
        ordered_result, monkeypatch, when):
    result, expected = ordered_result
    cancel = Cancellation()
    if when == 'before':
        cancel.cancel()
    else:
        connection_context = cancel.connection

        @contextmanager
        def interrupt():
            with connection_context() as connection:
                def execute(sql, params):
                    rows = connection.execute(sql, params).fetchall()
                    assert len(rows) <= PAGE_SIZE + 1
                    cancel.cancel()
                    return SimpleNamespace(fetchall=lambda: rows)
                yield SimpleNamespace(execute=execute)

        monkeypatch.setattr(cancel, 'connection', interrupt)
    with pytest.raises(CancelledError):
        column_values_page(result, '', 10_000, cancel=cancel)
    assert cancel.active is None and result.path.exists()
    assert column_values_page(result, '', 0, cancel=Cancellation())[0] == expected[:PAGE_SIZE]

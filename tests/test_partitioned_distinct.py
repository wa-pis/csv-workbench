"""Distinct counts share bounded disk phases without rescanning CSV edits."""

import csv
from collections import Counter
from concurrent.futures import CancelledError
from contextlib import contextmanager

import polars as pl
import pytest

from csv_workbench import core
from csv_workbench.core import (
    DELETED_COLUMN,
    NEW_ROW,
    Cancellation,
    CsvFormat,
    Selection,
    prepare_editable_result,
    prepare_result,
    write_distinct_result,
)
from csv_workbench.edits import DiskEdits


def parquet(path, column, values):
    pl.DataFrame({column: values}, schema={column: pl.String}).write_parquet(path)
    return str(path)


def ordered(counts, singletons):
    return sorted(((value, count) for value, count in counts.items()
                   if not singletons or count == 1), key=lambda row: (row[0] is None, row[0] or ''))


@pytest.mark.parametrize('singletons', [False, True])
def test_counts_across_input_files_preserve_exact_values_and_deterministic_order(tmp_path, singletons):
    column = 'value";--'
    values = [None, '', 'NULL', 'ΟΣ', 'Ος', 'οσ', 'ёж', "x') OR TRUE --"]
    first = parquet(tmp_path / 'first.parquet', column, values)
    second = parquet(tmp_path / 'second.parquet', column, [None, '', 'ΟΣ', 'ёж'])
    originals = [path.read_bytes() for path in (tmp_path / 'first.parquet', tmp_path / 'second.parquet')]
    output = tmp_path / 'result.parquet'
    write_distinct_result([first, second], column, output, cancel=Cancellation(), singletons=singletons)
    counts = Counter([*values, None, '', 'ΟΣ', 'ёж'])
    with Cancellation().connection() as connection:
        relation = connection.read_parquet(str(output))
        assert relation.columns == ['Value', 'Frequency']
        assert relation.fetchall() == ordered(counts, singletons)
    assert [path.read_bytes() for path in (tmp_path / 'first.parquet', tmp_path / 'second.parquet')] == originals
    assert {path.name for path in tmp_path.iterdir()} == {'first.parquet', 'second.parquet', 'result.parquet'}


@pytest.mark.parametrize('singletons', [False, True])
def test_empty_input_keeps_frequency_schema(tmp_path, singletons):
    file = parquet(tmp_path / 'empty.parquet', 'value', [])
    output = tmp_path / 'result.parquet'
    write_distinct_result([file], 'value', output, cancel=Cancellation(), singletons=singletons)
    frame = pl.read_parquet(output)
    assert frame.schema == {'Value': pl.String, 'Frequency': pl.Int64}
    assert frame.height == 0


@pytest.mark.parametrize('wide', [False, True])
@pytest.mark.parametrize('edited', [False, True])
@pytest.mark.parametrize('singletons', [False, True])
def test_plain_edited_and_wide_paths_count_the_effective_filtered_rows(
    tmp_path, monkeypatch, wide, edited, singletons,
):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 3 if wide else 2048)
    source = tmp_path / 'source.csv'
    rows = [('0', 'ΟΣ', 'keep'), ('1', 'Ος', 'keep'), ('2', 'οσ', 'keep'),
            ('3', None, 'keep'), ('4', '', 'keep'), ('5', 'NULL', 'keep'),
            ('6', 'ΟΣ', 'drop'), ('7', 'before', 'keep'), ('8', 'before', 'keep'),
            ('9', 'before', 'keep'), ('10', 'before', 'keep'), ('11', "x') OR TRUE --", 'keep')]
    with source.open('w', encoding='utf-8', newline='') as output:
        writer = csv.writer(output, quoting=csv.QUOTE_NOTNULL)
        writer.writerow(['id', 'value', 'scope', 'note'])
        writer.writerows((*row, 'allow') for row in rows)
    original = source.read_bytes()
    selection = Selection(
        filters=(('id', '0'), ('note', 'allow')), match_any=True,
        value_filters=(('scope', ('keep',)),), visible_columns=('id',),
        sort_column='id', descending=True,
    )
    changes = [((7, 1), None), ((8, 1), ''), ((9, 1), 'ΟΣ'), ((10, DELETED_COLUMN), None),
               ((NEW_ROW, 0), 'new'), ((NEW_ROW, 1), 'é'), ((NEW_ROW, 2), 'keep'),
               ((NEW_ROW, 3), 'allow')]
    edits = DiskEdits().updated(changes, cancel=Cancellation()) if edited else None
    try:
        counts = Counter([None, '', 'ΟΣ', 'Ος', 'οσ', 'NULL', 'é', None, '', 'ΟΣ', "x') OR TRUE --"]
                         if edited else [row[1] for row in rows if row[2] == 'keep'])
        if edited:
            result = prepare_editable_result(source, selection, edits, distinct='value',
                                             singletons=singletons, cancel=Cancellation())
        else:
            result = prepare_result(source, selection, distinct='value', singletons=singletons)
        with result.scratch:
            assert result.page(0) == (['Value', 'Frequency'], ordered(counts, singletons), False)
        assert source.read_bytes() == original
    finally:
        if edits is not None:
            edits.store._finalizer()


class CopyToken(Cancellation):
    def __init__(self, fail_copy=None, *, cancel=False):
        super().__init__()
        self.fail_copy = fail_copy
        self.cancel_copy = cancel
        self.copies = []
        self.settings = []

    @contextmanager
    def connection(self):
        token = self
        with super().connection() as database:
            class Connection:
                def __getattr__(self, name):
                    return getattr(database, name)

                def execute(self, sql, parameters=None):
                    if not sql.startswith('COPY'):
                        return database.execute(sql, parameters)
                    token.copies.append(sql)
                    token.settings.append(database.execute(
                        "SELECT current_setting('memory_limit'),current_setting('threads')"
                    ).fetchone())
                    answer = database.execute(sql, parameters)
                    if len(token.copies) == token.fail_copy:
                        if token.cancel_copy:
                            token.cancel()
                        else:
                            raise OSError('injected disk write error')
                    return answer

            yield Connection()


@pytest.fixture
def isolated_scratch(tmp_path, monkeypatch):
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    temporary_directory = core.TemporaryDirectory

    def directory(*args, **kwargs):
        kwargs['dir'] = scratch
        return temporary_directory(*args, **kwargs)

    monkeypatch.setattr(core, 'TemporaryDirectory', directory)
    return scratch


@pytest.mark.parametrize('phase', [1, 8, 9], ids=['first-group', 'last-group', 'sort'])
@pytest.mark.parametrize('cancel', [False, True], ids=['error', 'cancel'])
def test_failure_or_cancellation_in_each_phase_closes_files_and_keeps_old_output(
    tmp_path, isolated_scratch, phase, cancel,
):
    file = parquet(tmp_path / 'values.parquet', 'value', [None, '', 'ёж', 'other'])
    output = tmp_path / 'existing.parquet'
    output.write_bytes(b'old result')
    token = CopyToken(phase, cancel=cancel)
    with pytest.raises(CancelledError if cancel else OSError) as caught:
        write_distinct_result([file], 'value', output, cancel=token)
    # Keep the traceback alive: closed native handles must still permit scratch deletion on Windows.
    assert caught.value is not None
    assert output.read_bytes() == b'old result'
    assert list(isolated_scratch.iterdir()) == []


def test_edited_values_are_materialized_once_before_bounded_grouping_and_sort(tmp_path):
    source = tmp_path / 'source.csv'
    source.write_text('id,value,scope\n0,old,keep\n1,out,drop\n2,old,keep\n')
    token = CopyToken()
    result = prepare_editable_result(
        source, Selection(value_filters=(('scope', ('keep',)),)), {(2, 1): 'new'},
        distinct='value', cancel=token,
    )
    with result.scratch:
        assert result.page(0)[1] == [('new', 1), ('old', 1)]
    assert len([sql for sql in token.copies if 'read_csv(' in sql]) == 1
    assert token.settings[0] == ('512.0 MiB', 2)
    assert token.settings[1:] == [('128.0 MiB', 2)] * 9
    with token.connection() as connection:
        assert connection.execute("SELECT current_setting('memory_limit')").fetchone() == ('512.0 MiB',)


def test_cancellation_after_edited_materialization_cleans_private_stage(tmp_path, isolated_scratch):
    source = tmp_path / 'source.csv'
    source.write_text('id,value\n0,old\n')
    original = source.read_bytes()
    token = CopyToken(1, cancel=True)
    with pytest.raises(CancelledError):
        prepare_editable_result(source, Selection(), {(0, 1): 'new'}, distinct='value', cancel=token)
    assert list(isolated_scratch.iterdir()) == []
    assert source.read_bytes() == original


def test_plain_distinct_uses_one_native_materialization_without_polars_batches(tmp_path, monkeypatch):
    source = tmp_path / 'source.csv'
    source.write_text('id,value,scope\n0,old,keep\n1,out,drop\n2,old,keep\n')

    def unexpected(*args):
        pytest.fail('unique should not retain Polars batch allocations')

    monkeypatch.setattr(core, 'stage_selection', unexpected)
    token = CopyToken()
    result = prepare_result(source, Selection(value_filters=(('scope', ('keep',)),)),
                            distinct='value', cancel=token)
    with result.scratch:
        assert result.page(0)[1] == [('old', 2)]
    assert len([sql for sql in token.copies if 'read_csv(' in sql]) == 1
    assert token.settings[1:] == [('128.0 MiB', 2)] * 9


@pytest.mark.parametrize('fmt', [
    CsvFormat(), CsvFormat(';', True, 'cp1251', "'"),
    CsvFormat('\t', True, 'utf-16'), CsvFormat('|', False, 'utf-8-sig', "'"),
])
def test_native_plain_distinct_matches_table_values_for_each_format(tmp_path, fmt):
    source = tmp_path / 'source.csv'
    core.write_csv_records(['value";--', 'scope'],
                           [(None, 'keep'), ('', 'keep'), ('ёж', 'keep'), ('ЁЖ', 'drop')],
                           source, fmt, Cancellation())
    columns = core.read_columns(source, fmt=fmt)
    selection = Selection(value_filters=((columns[1], ('keep',)),))
    assert core.read_page(source, 0, selection, fmt=fmt)[1] == [
        (None, 'keep'), ('', 'keep'), ('ёж', 'keep'),
    ]
    result = prepare_result(source, selection, distinct=columns[0], fmt=fmt)
    with result.scratch:
        assert result.page(0)[1] == [('', 1), ('ёж', 1), (None, 1)]

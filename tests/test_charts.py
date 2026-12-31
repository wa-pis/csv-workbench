"""Whole-view chart data are bounded, cancellable and separate from raw values."""

from collections import Counter
from concurrent.futures import CancelledError, Future
from contextlib import contextmanager
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import duckdb
import pytest

from csv_workbench import charts, core
from csv_workbench.chart_settings import ChartSettings
from csv_workbench.charts import ChartCardinalityError, chart_csv_view
from csv_workbench.core import Cancellation, CsvFormat, Selection
from csv_workbench.edits import NEW_ROW, DiskEdits


def source(tmp_path, rows, *, headers=('x', 'y', 'keep'), fmt=None):
    path = tmp_path / 'source.csv'
    core.write_csv_records(list(headers), rows, path, fmt or CsvFormat(), Cancellation())
    return path


@pytest.fixture(params=[False, True])
def forced_wide(request, monkeypatch):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 1 if request.param else 2048)
    return request.param


@pytest.mark.parametrize('kind', ['bar', 'line'])
def test_entire_effective_view_hidden_unloaded_edits_and_unicode(tmp_path, forced_wide, kind):
    rows = [(f'g{i % 9}', str(i), 'ΟΣ' if i % 2 else 'drop') for i in range(1205)]
    fmt = CsvFormat(';', encoding='utf-16', quote='^')
    path = source(tmp_path, rows, fmt=fmt)
    before = path.read_bytes()
    changes = [((1204, 0), 'changed'), ((1204, 2), 'ΟΣ'), ((1, -1), None),
               ((NEW_ROW, 0), 'new'), ((NEW_ROW, 1), '5'), ((NEW_ROW, 2), 'ΟΣ')]
    edits = DiskEdits().updated(changes, cancel=Cancellation())
    selection = Selection(filters=(('keep', 'οσ'),), visible_columns=('keep',),
                          sort_column='y', descending=True, pinned_columns=('keep',),
                          display_formats=(('y', 'number', 0, True, 'YYYY-MM-DD', True),))
    expected = Counter(row[0] for i, row in enumerate(rows) if i % 2 and i != 1)
    expected.update(['changed', 'new'])
    result = chart_csv_view(path, selection, edits, ChartSettings(kind=kind, x='x'), fmt=fmt)
    assert {point.label: int(point.value_text) for point in result.points} == expected
    assert result.rows == result.included == sum(expected.values())
    assert result.exact and not result.omitted_groups and not result.omitted_rows
    assert len(result.points) <= 1000 and sum(point.rows for point in result.points) == result.rows
    assert result == chart_csv_view(path, replace(selection, sort_column='x', descending=False,
                                                  visible_columns=('x',)), edits,
                                    ChartSettings(kind=kind, x='x'), fmt=fmt)
    assert path.read_bytes() == before and dict(edits) == dict(changes)
    with pytest.raises(FrozenInstanceError):
        result.rows = 0


@pytest.mark.parametrize('aggregate,expected', [
    ('sum', {'a': 0.6, 'b': -2}), ('average', {'a': 0.2, 'b': -2}),
    ('min', {'a': 0.1, 'b': -2}), ('max', {'a': 0.3, 'b': -2}),
])
def test_numeric_aggregates_and_disjoint_exclusions(tmp_path, forced_wide, aggregate, expected):
    rows = [('a', '.1', '1'), ('a', '0.2', '1'), ('a', '+.3', '1'), ('b', '-2', '1'),
            (None, '9', '1'), ('', '9', '1'), ('2024-02-31', '9', '1'),
            ('a', None, '1'), ('a', '', '1'), ('a', 'NaN', '1'), ('a', '1e309', '1')]
    path = source(tmp_path, rows)
    result = chart_csv_view(path, Selection(), {}, ChartSettings(x='x', y='y', aggregate=aggregate))
    actual = {point.label: point.value for point in result.points}
    # Text X accepts the invalid-looking date; it is a distinct valid category.
    expected['2024-02-31'] = 9
    assert actual == pytest.approx(expected)
    assert (result.nulls, result.empty, result.invalid) == (1, 1, 0)
    assert (result.y_nulls, result.y_empty, result.y_invalid) == (1, 1, 2)
    assert result.rows == result.included + result.nulls + result.empty + result.invalid + result.y_nulls + result.y_empty + result.y_invalid
    assert not result.exact and 'approximate DOUBLE' in result.note


@pytest.mark.parametrize('kind,values,labels,invalid', [
    ('integer', ['10', '2', '01', '-3', '1.0', 'NaN', '', None], ['-3', '01', '2', '10'], 2),
    ('number', ['10', '2', '01', '-3', '1.0', '1e309', '', None], ['-3', '01', '1.0', '2', '10'], 1),
    ('date', ['2024-01-01', '0001-01-01', '2023-02-29', '2024-1-01', '', None],
     ['0001-01-01', '2024-01-01'], 2),
])
def test_typed_x_validity_order_and_raw_group_identity(tmp_path, forced_wide, kind, values, labels, invalid):
    path = source(tmp_path, [(value, '0', '') for value in values])
    result = chart_csv_view(path, Selection(), {}, ChartSettings(kind='line', x='x', x_type=kind))
    assert [point.label for point in result.points] == labels
    assert (result.nulls, result.empty, result.invalid) == (1, 1, invalid)
    assert result.included == len(labels) and result.groups == len(labels)
    assert all(point.value_text == '1' for point in result.points)


@pytest.mark.parametrize('kind', ['integer', 'number', 'date'])
def test_histograms_reuse_full_exact_bins_and_exclusions(tmp_path, forced_wide, kind):
    values = (['2024-01-01', '2024-02-29', '2023-02-29'] if kind == 'date' else ['01', '+1', '2', 'NaN'])
    values = values * 401 + ['', None]
    path = source(tmp_path, [(value, '', '') for value in values])
    result = chart_csv_view(path, Selection(visible_columns=('keep',)), {},
                            ChartSettings(kind='histogram', x='x', x_type=kind))
    valid = (2 if kind == 'date' else 3) * 401
    assert result.exact and result.rows == len(values) and result.included == valid
    assert (result.nulls, result.empty, result.invalid) == (1, 1, 401)
    assert len(result.points) <= 64
    assert sum(point.rows for point in result.points) == valid
    assert sum(int(point.value_text) for point in result.points) == valid
    assert 'equal-frequency' in result.note


@pytest.mark.parametrize('reduction', ['error', 'top'])
def test_high_cardinality_requires_explicit_labeled_reduction(tmp_path, forced_wide, reduction):
    values = [str(i) for i in range(1201)] + ['1200'] * 11 + ['1199'] * 7
    path = source(tmp_path, [(value, '', '') for value in values])
    settings = ChartSettings(x='x', x_type='integer', reduction=reduction)
    if reduction == 'error':
        with pytest.raises(ChartCardinalityError, match='1,201 groups'):
            chart_csv_view(path, Selection(), {}, settings)
        return
    result = chart_csv_view(path, Selection(), {}, settings)
    expected = sorted(Counter(values).items(), key=lambda item: (-item[1], item[0]))[:1000]
    assert {point.label: point.rows for point in result.points} == dict(expected)
    assert [int(point.label) for point in result.points] == sorted(int(value) for value, _ in expected)
    assert (result.groups, result.omitted_groups) == (1201, 201)
    assert result.omitted_rows == sum(Counter(values)[key] for key in set(values) - dict(expected).keys())
    assert 'Explicit reduction' in result.note and '201 groups' in result.note


def test_text_labels_bound_preview_without_merging_raw_groups(tmp_path, forced_wide):
    long = '𐐀é\u0301' * 1100
    rows = [(long + 'A', '', ''), (long + 'B', '', ''), ('a\0b', '', ''), ('NULL', '', ''),
            (None, '', ''), ('', '', '')]
    fmt = CsvFormat(encoding='utf-8-sig')
    path = source(tmp_path, rows, fmt=fmt)
    before = path.read_bytes()
    result = chart_csv_view(path, Selection(), {}, ChartSettings(x='x'), fmt=fmt)
    assert result.groups == 4 and len(result.points) == 4
    assert sorted(point.rows for point in result.points) == [1, 1, 1, 1]
    assert max(map(len, (point.label for point in result.points))) < 300
    assert sum('chars]' in point.label for point in result.points) == 2
    assert result.nulls == result.empty == 1
    assert path.read_bytes() == before


@pytest.mark.parametrize('aggregate', ['count', 'sum'])
def test_no_included_values_is_an_empty_exact_scope(tmp_path, forced_wide, aggregate):
    path = source(tmp_path, [(None, '1', ''), ('', '2', ''), ('bad', '3', '')])
    settings = ChartSettings(x='x', x_type='number', aggregate=aggregate,
                             y='y' if aggregate == 'sum' else None)
    result = chart_csv_view(path, Selection(), {}, settings)
    assert not result.points and result.included == result.groups == 0
    assert (result.rows, result.nulls, result.empty, result.invalid) == (3, 1, 1, 1)


@pytest.mark.parametrize('aggregate', ['sum', 'average'])
def test_numeric_overflow_is_not_published_as_zero_or_null(tmp_path, forced_wide, aggregate):
    path = source(tmp_path, [('a', '1e308', '')] * 4)
    with pytest.raises(ValueError, match='finite DOUBLE range'):
        chart_csv_view(path, Selection(), {}, ChartSettings(x='x', y='y', aggregate=aggregate))


def test_column_quoting_and_missing_validation(tmp_path, forced_wide):
    path = source(tmp_path, [('a', '2', 'y')], headers=('x";DROP TABLE q;--', 'numeric value', 'keep'))
    result = chart_csv_view(path, Selection(), {}, ChartSettings(x='x";DROP TABLE q;--', y='numeric value', aggregate='max'))
    assert result.points[0].value == 2
    with pytest.raises(ValueError, match='Unknown chart column'):
        chart_csv_view(path, Selection(), {}, ChartSettings(x='missing'))
    with pytest.raises(ValueError, match='Choose a chart X column'):
        chart_csv_view(path, Selection(), {}, ())


def test_snapshot_of_dict_edits_does_not_change_mid_request(tmp_path, monkeypatch):
    path = source(tmp_path, [('a', '2', '')])
    edits = {(0, 0): 'frozen'}
    original = charts._query
    def mutate(*args, **kwargs):
        edits[(0, 0)] = 'late'
        return original(*args, **kwargs)
    monkeypatch.setattr(charts, '_query', mutate)
    result = chart_csv_view(path, Selection(), edits, ChartSettings(x='x'))
    assert result.points[0].label == 'frozen'


def test_narrow_allocation_failure_falls_back_to_bounded_projection(tmp_path, monkeypatch):
    path = source(tmp_path, [('a', '1', ''), ('b', '2', '')])
    def fail(*args, **kwargs):
        raise duckdb.OutOfMemoryException('forced narrow allocation failure')
    monkeypatch.setattr(charts, '_query', fail)
    result = chart_csv_view(path, Selection(), {}, ChartSettings(x='x'))
    assert {point.label: point.rows for point in result.points} == {'a': 1, 'b': 1}


def tracked_scratch(monkeypatch, tmp_path):
    owned = []
    original = charts.TemporaryDirectory
    def create(*args, **kwargs):
        kwargs['dir'] = tmp_path
        scratch = original(*args, **kwargs)
        owned.append(Path(scratch.name))
        return scratch
    monkeypatch.setattr(charts, 'TemporaryDirectory', create)
    return owned


@pytest.mark.parametrize('phase', ['projection', 'groups', 'result'])
def test_cancel_after_actual_sql_work_cleans_retained_future_resources(tmp_path, monkeypatch, phase):
    path = source(tmp_path, [(str(i % 3), str(i), '') for i in range(100)])
    before = path.read_bytes()
    scratch = tracked_scratch(monkeypatch, tmp_path)
    token = Cancellation()
    original = token.connection
    worked = []
    class Proxy:
        def __init__(self, real): self.real = real
        def execute(self, query, *args, **kwargs):
            result = self.real.execute(query, *args, **kwargs)
            if ((phase == 'projection' and 'CREATE TEMP TABLE chart_values' in query)
                    or (phase == 'groups' and 'CREATE TEMP TABLE chart_groups' in query)
                    or (phase == 'result' and 'substring(chart_x' in query)):
                worked.append(True)
                token.cancel()
            return result
        def __getattr__(self, name): return getattr(self.real, name)
    @contextmanager
    def connection():
        with original() as real:
            yield Proxy(real)
    monkeypatch.setattr(token, 'connection', connection)
    future = Future()
    try:
        chart_csv_view(path, Selection(), {}, ChartSettings(x='x'), cancel=token)
    except CancelledError as exc:
        future.set_exception(exc)
    assert worked and isinstance(future.exception(timeout=0), CancelledError)
    assert scratch and all(not item.exists() for item in scratch)
    assert path.read_bytes() == before
    assert chart_csv_view(path, Selection(), {}, ChartSettings(x='x')).rows == 100


def test_cancel_after_wide_batch_write_cleans_scratch(tmp_path, monkeypatch):
    path = source(tmp_path, [(str(i % 3), str(i), '') for i in range(100)])
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 1)
    monkeypatch.setattr(charts, 'BATCH_ROWS', 7)
    scratch = tracked_scratch(monkeypatch, tmp_path)
    token = Cancellation()
    original = charts.pl.DataFrame.write_parquet
    worked = []
    def write(frame, output, *args, **kwargs):
        result = original(frame, output, *args, **kwargs)
        worked.append(Path(output).exists())
        token.cancel()
        return result
    monkeypatch.setattr(charts.pl.DataFrame, 'write_parquet', write)
    with pytest.raises(CancelledError):
        chart_csv_view(path, Selection(), {}, ChartSettings(x='x'), cancel=token)
    assert worked and all(worked) and all(not item.exists() for item in scratch)


def test_source_revision_change_rejects_complete_result(tmp_path, monkeypatch):
    path = source(tmp_path, [('a', '1', '')])
    scratch = tracked_scratch(monkeypatch, tmp_path)
    original = charts._aggregate
    def mutate(*args, **kwargs):
        result = original(*args, **kwargs)
        path.write_text('x,y,keep\nb,2,\n', encoding='utf-8')
        return result
    monkeypatch.setattr(charts, '_aggregate', mutate)
    with pytest.raises(ValueError, match='source CSV changed'):
        chart_csv_view(path, Selection(), {}, ChartSettings(x='x'))
    assert scratch and all(not item.exists() for item in scratch)


def test_chart_follows_stable_logical_schema_and_effective_edits(tmp_path, forced_wide):
    path = source(tmp_path, [('a', '1', ''), ('a', '2', ''), ('b', '4', '')])
    edits = DiskEdits().updated([((2, 1), '7')], cancel=Cancellation())
    edits = edits.schema_change('rename', headers=['x', 'y', 'keep'], column=1, name='amount', cancel=Cancellation()).after
    edits = edits.schema_change('duplicate', column=1, name='copied', cancel=Cancellation()).after
    result = chart_csv_view(path, Selection(), edits, ChartSettings(x='x', y='copied', aggregate='sum'))
    assert {point.label: point.value for point in result.points} == {'a': 3, 'b': 7}


@pytest.mark.parametrize('kind', ['bar', 'histogram'])
@pytest.mark.parametrize('cancelled', [False, True])
def test_native_parquet_failure_is_normalized_cleaned_and_retryable(tmp_path, monkeypatch, kind, cancelled):
    from csv_workbench import column_profile

    path = source(tmp_path, [('1', '2', ''), ('2', '3', '')])
    before = path.read_bytes()
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 1)
    scratch = tracked_scratch(monkeypatch, tmp_path)
    monkeypatch.setattr(column_profile, 'TemporaryDirectory', charts.TemporaryDirectory)
    token = Cancellation()
    settings = ChartSettings(kind=kind, x='x', x_type='integer')

    def fail_write(*args, **kwargs):
        if cancelled:
            token.cancel()
        raise charts.pl.exceptions.ComputeError('simulated temporary disk failure')

    with monkeypatch.context() as patch:
        patch.setattr(charts.pl.DataFrame, 'write_parquet', fail_write)
        with pytest.raises(CancelledError if cancelled else ValueError) as raised:
            chart_csv_view(path, Selection(), {}, settings, cancel=token)
        retained = Future()
        retained.set_exception(raised.value)
    assert retained.exception() is raised.value
    assert scratch and all(not item.exists() for item in scratch)
    assert path.read_bytes() == before
    assert chart_csv_view(path, Selection(), {}, settings).rows == 2

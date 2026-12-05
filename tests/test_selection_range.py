import sqlite3
from concurrent.futures import CancelledError
from contextlib import closing, contextmanager
from dataclasses import FrozenInstanceError
from decimal import Decimal, localcontext

import pytest

from csv_workbench import core
from csv_workbench.core import (
    Cancellation,
    CsvFormat,
    Selection,
    prepare_editable_result,
    read_page,
)
from csv_workbench.edits import NEW_ROW, DiskEdits
from csv_workbench.selection_range import (
    VirtualRange,
    aggregate_range,
    clear_range,
    count_view,
    export_range,
    fill_range,
    locate_row,
)


@pytest.fixture(params=['narrow', 'wide'])
def view(tmp_path, monkeypatch, request):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 4 if request.param == 'wide' else 2048)
    path = tmp_path / 'source.csv'
    columns = ['id', 'group', 'value', 'other', 'hidden']
    rows = [
        (f'{index:04}', 'keep' if index % 2 == 0 else 'gone',
         None if index == 6 else ('' if index == 2 else ('text' if index == 4 else str(index))),
         'ёж|строка' if index == 1203 else '0.1', 'hidden')
        for index in range(1205)
    ]
    core.write_csv_records(columns, rows, path, CsvFormat(), Cancellation())
    edits = DiskEdits().updated([
        ((0, core.DELETED_COLUMN), None), ((1202, 1), 'gone'), ((1203, 1), 'keep'),
        ((1204, 2), '7.5'), ((NEW_ROW, 0), '9999'), ((NEW_ROW, 1), 'keep'),
        ((NEW_ROW, 2), '2'),
    ], cancel=Cancellation())
    selection = Selection(
        filters=(('group', 'keep'),), sort_column='id', descending=True,
        visible_columns=('id', 'value', 'other'), column_order=('other', 'id', 'value'),
    )
    return path, selection, edits


def test_virtual_range_is_immutable_and_validates_geometry():
    names = ['value']
    span = VirtualRange(0, 10000000, names)
    names.append('later')
    assert span.columns == ('value',)
    with pytest.raises(FrozenInstanceError):
        span.top = 1
    for args in [(-1, 0, ('a',)), (1, 0, ('a',)), (0, 0, ()), (0, 0, ('a', 'a'))]:
        with pytest.raises(ValueError):
            VirtualRange(*args)


def test_count_and_aggregates_use_the_entire_effective_view(view):
    path, selection, edits = view
    assert count_view(path, selection, edits) == 603
    span = VirtualRange(0, 602, ('value',))
    result = aggregate_range(path, selection, edits, span)
    numbers = [Decimal(index) for index in range(2, 1205, 2) if index not in {2, 4, 6, 1202, 1204}]
    numbers.extend((Decimal('7.5'), Decimal(1203), Decimal(2)))
    with localcontext() as context:
        context.prec = 38
        assert result.average == sum(numbers) / len(numbers)
    assert (result.count, result.nulls, result.empty, result.numeric, result.skipped) == (603, 1, 1, 600, 1)
    assert result.total == sum(numbers)
    assert result.minimum == 2 and result.maximum == 1203


def test_export_range_retains_requested_order_format_null_and_unicode(view, tmp_path):
    path, selection, edits = view
    before = path.read_bytes()
    output = tmp_path / 'selected.csv'
    fmt = CsvFormat('|', quote='^', encoding='cp1251', header=False)
    assert export_range(
        path, output, selection, edits, VirtualRange(0, 2, ('other', 'value')), output_format=fmt,
    ) == 3
    assert read_page(output, 0, fmt=fmt)[1] == [(None, '2'), ('0.1', '7.5'), ('ёж|строка', '1203')]
    assert path.read_bytes() == before


def test_fill_uses_stable_source_keys_and_forms_one_disk_undo_batch(view):
    path, selection, edits = view
    original = edits.copy()
    span = VirtualRange(0, 2, ('value', 'id'))
    batch = fill_range(path, selection, edits, span, 'changed')
    assert len(batch) == 6
    assert batch.before == original and edits == original
    assert {(rid, col): value for (rid, col), value in batch.after.items() if value == 'changed'} == {
        (NEW_ROW, 2): 'changed', (NEW_ROW, 0): 'changed',
        (1204, 2): 'changed', (1204, 0): 'changed',
        (1203, 2): 'changed', (1203, 0): 'changed',
    }
    assert batch.before[(1204, 2)] == '7.5'
    assert batch.after[(1204, 2)] == 'changed'
    # Undo/Redo publishes either immutable snapshot, rather than a list of selected cells.
    assert batch.before.copy() == edits and batch.after.copy() == batch.after
    cleared = clear_range(path, selection, edits, VirtualRange(0, 2, ('other',)))
    assert len(cleared) == 2  # The inserted row already contains NULL.
    assert cleared.after[(1204, 3)] is None and cleared.after[(1203, 3)] is None


def test_cached_identified_result_is_reused_and_remains_owned_by_caller(view, monkeypatch):
    import csv_workbench.selection_range as module

    path, selection, edits = view
    prepared = prepare_editable_result(path, selection, edits, cancel=Cancellation())
    try:
        monkeypatch.setattr(module, 'prepare_editable_result', lambda *_args, **_kwargs: pytest.fail('restaged view'))
        assert count_view(path, selection, edits, result=prepared) == 603
        result = aggregate_range(path, selection, edits, VirtualRange(601, 602, ('value',)), result=prepared)
        assert result.count == 2 and result.empty == 1 and result.skipped == 1
        no_change = fill_range(path, selection, edits, VirtualRange(1, 1, ('value',)), '7.5', result=prepared)
        assert len(no_change) == 0 and no_change.before == no_change.after
        assert prepared.path.exists()
    finally:
        prepared.scratch.cleanup()


def test_unidentified_cached_result_is_rejected_without_disposal(view):
    path, selection, edits = view
    prepared = core.prepare_result(path, selection, cancel=Cancellation())
    try:
        with pytest.raises(ValueError, match='identified result'):
            aggregate_range(path, selection, edits, VirtualRange(0, 0, ('value',)), result=prepared)
        assert prepared.path.exists()
    finally:
        prepared.scratch.cleanup()


def test_locate_stable_identity_respects_current_sorted_filtered_edits(view):
    path, selection, edits = view
    assert locate_row(path, selection, edits, NEW_ROW) == 0
    assert locate_row(path, selection, edits, 1203) == 2  # Included by an unsaved filter edit.
    assert locate_row(path, selection, edits, 2) == 602  # Beyond the normal GUI buffer.
    for row_id in (0, 1, 1202, 999999):
        assert locate_row(path, selection, edits, row_id) is None
    assert selection.sort_column == 'id' and selection.filters == (('group', 'keep'),)


def test_locate_reuses_cache_and_wide_identity_lookup_does_not_decode_payload(view, monkeypatch):
    import csv_workbench.selection_range as module

    path, selection, edits = view
    prepared = prepare_editable_result(path, selection, edits, cancel=Cancellation())
    monkeypatch.setattr(module, 'prepare_editable_result', lambda *_args, **_kwargs: pytest.fail('restaged view'))
    monkeypatch.setattr(module.WideResult, 'iter_rows', lambda *_args, **_kwargs: pytest.fail('decoded payload'))
    try:
        assert locate_row(path, selection, edits, 2, result=prepared) == 602
        assert prepared.path.exists()
    finally:
        prepared.scratch.cleanup()


def test_locate_cancellation_after_native_lookup_starts_never_returns_late_position(view, monkeypatch):
    import csv_workbench.selection_range as module

    path, selection, edits = view
    prepared = prepare_editable_result(path, selection, edits, cancel=Cancellation())
    token = Cancellation()

    class Proxy:
        def __init__(self, value):
            self.value = value

        def __getattr__(self, name):
            return getattr(self.value, name)

    if isinstance(prepared, module.WideResult):
        connection = module._connection

        class Database(Proxy):
            def execute(self, sql, *args):
                cursor = self.value.execute(sql, *args)
                if sql.startswith('SELECT pos FROM positions'):
                    token.cancel()
                return cursor

        @contextmanager
        def observed(*args, **kwargs):
            with connection(*args, **kwargs) as db:
                yield Database(db)

        monkeypatch.setattr(module, '_connection', observed)
    else:
        connection = token.connection

        class Cursor(Proxy):
            def fetchmany(self, size):
                rows = self.value.fetchmany(size)
                token.cancel()
                return rows

        class Relation(Proxy):
            def project(self, fields):
                return Cursor(self.value.project(fields))

        class Database(Proxy):
            def read_parquet(self, *args, **kwargs):
                return Relation(self.value.read_parquet(*args, **kwargs))

        @contextmanager
        def observed():
            with connection() as db:
                yield Database(db)

        monkeypatch.setattr(token, 'connection', observed)
    try:
        with pytest.raises(CancelledError):
            locate_row(path, selection, edits, 2, result=prepared, cancel=token)
        assert token.active is None and prepared.path.exists()
        assert locate_row(path, selection, edits, 2, result=prepared) == 602
    finally:
        prepared.scratch.cleanup()


def test_locate_detects_source_revision_change_before_publishing_position(view, monkeypatch):
    import csv_workbench.selection_range as module

    path, selection, edits = view
    original = module._result_info

    def changed(*args):
        count = original(*args)
        path.write_text('changed\nsource\n')
        return count

    monkeypatch.setattr(module, '_result_info', changed)
    with pytest.raises(ValueError, match='source CSV changed'):
        locate_row(path, selection, edits, NEW_ROW)


@pytest.mark.parametrize('bad_range', [VirtualRange(0, 603, ('value',)), VirtualRange(0, 0, ('hidden',))])
def test_stale_bounds_and_hidden_columns_are_rejected_without_partial_edits(view, bad_range, tmp_path):
    path, selection, edits = view
    original = edits.copy()
    output = tmp_path / 'existing.csv'
    output.write_bytes(b'previous')
    with pytest.raises(ValueError):
        fill_range(path, selection, edits, bad_range, 'changed')
    with pytest.raises(ValueError):
        export_range(path, output, selection, edits, bad_range)
    assert edits == original and output.read_bytes() == b'previous'


@pytest.mark.parametrize('operation', ['aggregate', 'fill', 'export'])
def test_cancel_during_real_range_scan_cleans_owned_result(view, tmp_path, monkeypatch, operation):
    import csv_workbench.selection_range as module

    path, selection, edits = view
    original, temporary = module._selected_rows, module.prepare_editable_result
    prepared_paths = []
    token = Cancellation()

    def prepare(*args, **kwargs):
        result = temporary(*args, **kwargs)
        prepared_paths.append(result.path.parent)
        return result

    def interrupted(*args):
        with closing(original(*args)) as rows:
            for row in rows:
                yield row
                token.cancel()

    monkeypatch.setattr(module, 'prepare_editable_result', prepare)
    monkeypatch.setattr(module, '_selected_rows', interrupted)
    span = VirtualRange(0, 602, ('value',))
    output = tmp_path / 'existing.csv'
    output.write_bytes(b'previous')
    before = edits.copy()
    with pytest.raises(CancelledError):
        if operation == 'aggregate':
            aggregate_range(path, selection, edits, span, cancel=token)
        elif operation == 'fill':
            fill_range(path, selection, edits, span, 'changed', cancel=token)
        else:
            export_range(path, output, selection, edits, span, cancel=token)
    assert prepared_paths and all(not path.exists() for path in prepared_paths)
    assert token.active is None and edits == before
    assert output.read_bytes() == b'previous'
    assert not list(tmp_path.glob('csv-range-export-*'))


@pytest.mark.parametrize('operation', ['aggregate', 'fill', 'export', 'page', 'values'])
def test_cancelled_wide_owned_result_closes_cursor_before_cleanup_with_traceback_kept(
    tmp_path, monkeypatch, operation,
):
    import csv_workbench.selection_range as module
    from csv_workbench import wide

    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 2)
    path = tmp_path / 'source.csv'
    path.write_text('id,value,other\n1,before,x\n2,before,y\n3,before,z\n')
    output = tmp_path / 'existing.csv'
    output.write_bytes(b'previous')
    token, edits = Cancellation(), DiskEdits()
    connect, prepare, selected = wide._connection, module.prepare_editable_result, module._selected_rows
    cursors, directories, cleanups = [], [], []

    class ObservedDatabase:
        def __init__(self, db):
            self.db = db

        def __getattr__(self, name):
            return getattr(self.db, name)

        def execute(self, sql, *args):
            cursor = self.db.execute(sql, *args)
            if sql.startswith(('SELECT p.', 'SELECT json_extract(r.cells')):
                # Retain the native cursor just as a Future's exception traceback does.
                cursors.append(cursor)
            return cursor

    @contextmanager
    def observed_connection(*args, **kwargs):
        with connect(*args, **kwargs) as db:
            yield ObservedDatabase(db) if kwargs.get('readonly') else db

    def prepared(*args, **kwargs):
        result = prepare(*args, **kwargs)
        directories.append(result.path.parent)
        cleanup = result.scratch.cleanup

        def windows_cleanup():
            assert cursors, 'Cancellation must follow an actual wide SQLite read'
            for cursor in cursors:
                # Connection.close alone leaves the pending statement/Windows handle alive.
                with pytest.raises(sqlite3.ProgrammingError, match='closed cursor'):
                    cursor.execute('SELECT 1')
            cleanups.append(result.path)
            cleanup()

        monkeypatch.setattr(result.scratch, 'cleanup', windows_cleanup)
        return result

    def interrupted(*args):
        with closing(selected(*args)) as rows:
            for row in rows:
                yield row
                token.cancel()

    monkeypatch.setattr(wide, '_connection', observed_connection)
    monkeypatch.setattr(module, 'prepare_editable_result', prepared)
    monkeypatch.setattr(module, '_selected_rows', interrupted)
    span = VirtualRange(0, 2, ('value',))
    result = None
    with pytest.raises(CancelledError) as caught:
        if operation == 'aggregate':
            aggregate_range(path, Selection(), edits, span, cancel=token)
        elif operation == 'fill':
            fill_range(path, Selection(), edits, span, 'changed', cancel=token)
        elif operation == 'export':
            export_range(path, output, Selection(), edits, span, cancel=token)
        else:
            result = prepared(path, Selection(), edits, cancel=token)
            if operation == 'page':
                decode = wide.json.loads

                def cancel_after_first_row(cells):
                    values = decode(cells)
                    token.cancel()
                    return values

                monkeypatch.setattr(wide.json, 'loads', cancel_after_first_row)
                result.page(0, cancel=token)
            else:
                with closing(result.values('value', cancel=token)) as rows:
                    assert next(rows) == 'before'
                    token.cancel()
                    next(rows)
    traceback = caught.value.__traceback__
    if result is not None:
        result.scratch.cleanup()
    assert traceback is not None and cleanups and cursors
    assert all(not directory.exists() for directory in directories)
    assert token.active is None and not edits
    assert output.read_bytes() == b'previous'
    assert not list(tmp_path.glob('csv-range-export-*'))


def test_failed_export_encoding_and_source_destination_protection(view, tmp_path):
    path, selection, edits = view
    output = tmp_path / 'existing.csv'
    output.write_bytes(b'previous')
    with pytest.raises(UnicodeEncodeError):
        export_range(path, output, selection, edits, VirtualRange(0, 2, ('other',)),
                     output_format=CsvFormat(encoding='cp1252'))
    assert output.read_bytes() == b'previous'
    assert not list(tmp_path.glob('csv-range-export-*'))
    with pytest.raises(ValueError, match='other than the source'):
        export_range(path, path, selection, edits, VirtualRange(0, 0, ('value',)))
    with pytest.raises(ValueError, match='other than the source'):
        export_range(path, output, selection, edits, VirtualRange(0, 0, ('value',)), document=output)


def test_cancellation_after_a_disk_edit_batch_rolls_back(tmp_path, monkeypatch):
    import csv_workbench.selection_range as module

    path = tmp_path / 'source.csv'
    path.write_text('value\n' + 'before\n' * 5000)
    edits = DiskEdits()
    edits[(0, 0)] = 'earlier edit'
    versions = edits.store.db.execute('SELECT count(*) FROM versions').fetchone()[0]
    token, rows = Cancellation(), module._selected_rows

    def interrupted(*args):
        with closing(rows(*args)) as stream:
            for position, row in enumerate(stream):
                if position == 2200:
                    token.cancel()
                yield row

    monkeypatch.setattr(module, '_selected_rows', interrupted)
    with pytest.raises(CancelledError):
        fill_range(path, Selection(), edits, VirtualRange(0, 4999, ('value',)), 'after', cancel=token)
    assert len(edits) == 1 and edits[(0, 0)] == 'earlier edit'
    assert edits.store.db.execute('SELECT count(*) FROM versions').fetchone()[0] == versions


def test_source_change_rolls_back_prepared_batch(tmp_path, monkeypatch):
    import csv_workbench.selection_range as module

    path = tmp_path / 'source.csv'
    path.write_text('value\nbefore\nbefore\n')
    edits = DiskEdits()
    rows = module._selected_rows

    def changed(*args):
        with closing(rows(*args)) as stream:
            for row in stream:
                yield row
                path.write_text('value\nexternal change\n')

    monkeypatch.setattr(module, '_selected_rows', changed)
    with pytest.raises(ValueError, match='source CSV changed'):
        fill_range(path, Selection(), edits, VirtualRange(0, 1, ('value',)), 'after')
    assert not edits
    assert edits.store.db.execute('SELECT count(*) FROM versions').fetchone()[0] == 0


def test_empty_view_count_and_cancel_before_reading(tmp_path):
    path = tmp_path / 'empty.csv'
    path.write_text('value\n')
    assert count_view(path, Selection(), {}) == 0
    assert locate_row(path, Selection(), {}, 0) is None
    token = Cancellation()
    token.cancel()
    with pytest.raises(CancelledError):
        aggregate_range(tmp_path / 'missing.csv', Selection(), {}, VirtualRange(0, 0, ('value',)), cancel=token)
    with pytest.raises(CancelledError):
        locate_row(tmp_path / 'missing.csv', Selection(), {}, 0, cancel=token)


@pytest.mark.parametrize('row_id', [-1, True, '1'])
def test_locate_rejects_invalid_source_identity_before_reading(tmp_path, row_id):
    with pytest.raises(ValueError, match='nonnegative integer'):
        locate_row(tmp_path / 'missing.csv', Selection(), {}, row_id)


def test_headerless_custom_format_and_or_filters_preserve_source_column_keys(tmp_path):
    path = tmp_path / 'source.csv'
    path.write_bytes('^ёж|строка^|001|\n^^|002|^x^^y^\n'.encode('cp1251'))
    fmt = CsvFormat('|', header=False, quote='^', encoding='cp1251')
    selection = Selection(
        filters=(('column0', 'ЁЖ'), ('column1', '002')), match_any=True,
        sort_column='column1', descending=True, visible_columns=('column0', 'column2'),
        column_order=('column2', 'column0'),
    )
    assert count_view(path, selection, {}, fmt=fmt) == 2
    assert locate_row(path, selection, {}, 1, fmt=fmt) == 0
    assert locate_row(path, selection, {}, 0, fmt=fmt) == 1
    result = aggregate_range(path, selection, {}, VirtualRange(0, 1, ('column0',)), fmt=fmt)
    assert result.count == 2 and result.empty == 1 and result.skipped == 1
    output = tmp_path / 'export.csv'
    assert export_range(path, output, selection, {}, VirtualRange(0, 1, ('column2', 'column0')), fmt=fmt) == 2
    assert read_page(output, 0)[1] == [('x^y', ''), (None, 'ёж|строка')]
    batch = fill_range(path, selection, {}, VirtualRange(0, 0, ('column0',)), 'changed', fmt=fmt)
    assert len(batch) == 1 and batch.after[(1, 0)] == 'changed'

import csv
import hashlib
from concurrent.futures import CancelledError

import pytest

from csv_workbench import column_values, core
from csv_workbench.column_values import column_values_page, prepare_column_values
from csv_workbench.core import Cancellation, CsvFormat, Selection
from csv_workbench.edits import NEW_ROW, DiskEdits


def source_file(tmp_path, columns, rows, *, fmt=None):
    fmt = fmt or CsvFormat()
    source = tmp_path / 'values.csv'
    with source.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(
            handle, delimiter=fmt.delimiter, quotechar=fmt.quote, quoting=csv.QUOTE_NOTNULL,
        )
        if fmt.header:
            writer.writerow(columns)
        writer.writerows(rows)
    return source


@pytest.mark.parametrize('wide', [False, True])
@pytest.mark.parametrize('disk_edits', [False, True])
def test_counts_effective_rows_and_keeps_other_filters(tmp_path, monkeypatch, wide, disk_edits):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 1 if wide else 1000)
    source = source_file(tmp_path, ['id', 'group', 'status', 'note'], [
        ['0', 'keep', 'red', 'allow'], ['1', 'keep', 'blue', 'deny'],
        ['2', 'keep', None, 'allow'], ['3', 'keep', '', 'allow'],
        ['4', 'hide', 'red', 'allow'], ['5', 'keep', 'NULL', 'deny'],
        ['6', 'keep', 'ΟΣ İt', 'allow'], ['7', 'keep', 'Ος it', 'allow'],
        ['8', 'keep', 'οσ IT', 'allow'], ['9', 'keep', "x%_[]'", 'allow'],
    ])
    digest = hashlib.sha256(source.read_bytes()).digest()
    selection = Selection(
        filters=(('id', '1'), ('note', 'allow')), match_any=True,
        value_filters=(('status', ('red',)), ('group', ('keep',))),
        sort_column='id', descending=True, visible_columns=('id',),
        column_order=('note', 'id'), pinned_columns=('id',),
    )
    changes = [((0, 2), 'blue'), ((2, -1), None), ((NEW_ROW, 0), 'new'),
               ((NEW_ROW, 1), 'keep'), ((NEW_ROW, 2), 'blue'), ((NEW_ROW, 3), 'allow')]
    edits = DiskEdits().updated(changes, cancel=Cancellation()) if disk_edits else dict(changes)
    result = prepare_column_values(source, selection, edits, 'status', cancel=Cancellation())
    scratch = result.path.parent
    with result.scratch:
        rows, more = column_values_page(result, '', 0, cancel=Cancellation())
        assert not more
        assert dict(rows) == {'': 1, 'blue': 3, 'ΟΣ İt': 1, 'Ος it': 1, 'οσ IT': 1, "x%_[]'": 1}
        assert selection.value_filters == (('status', ('red',)), ('group', ('keep',)))
        assert hashlib.sha256(source.read_bytes()).digest() == digest
    assert not scratch.exists()


@pytest.mark.parametrize('wide', [False, True])
def test_unedited_hidden_values_search_all_pages_and_preserve_null_empty(tmp_path, monkeypatch, wide):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 1 if wide else 1000)
    source = source_file(tmp_path, ['id', 'value'], [
        *[[str(i), f'value-{i:04}'] for i in range(405)],
        ['duplicate', 'value-0404'], ['null', None], ['empty', ''],
    ])
    selection = Selection(visible_columns=('id',), value_filters=(('value', ('value-0000',)),))
    result = prepare_column_values(source, selection, {}, 'value', cancel=Cancellation())
    source.unlink()
    with result.scratch:
        first, more = column_values_page(result, '', 0, cancel=Cancellation())
        assert len(first) == 200 and more and first[0] == ('', 1)
        second, more = column_values_page(result, '', 200, cancel=Cancellation())
        assert len(second) == 200 and more
        last, more = column_values_page(result, '', 400, cancel=Cancellation())
        assert len(last) == 7 and not more and last[-1] == (None, 1)
        assert len({value for value, _ in [*first, *second, *last]}) == 407
        assert column_values_page(result, 'VALUE-0404', 0, cancel=Cancellation()) == (
            [('value-0404', 2)], False,
        )
        assert column_values_page(result, 'missing', 0, cancel=Cancellation()) == ([], False)


@pytest.mark.parametrize('wide', [False, True])
@pytest.mark.parametrize('edited', [False, True])
def test_literal_unicode_search_agrees_with_csv_filter(tmp_path, monkeypatch, wide, edited):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 1 if wide else 1000)
    source = source_file(tmp_path, ['id', 'value'], [
        ['0', 'ΟΣ İt'], ['1', 'Ος it'], ['2', 'οσ IT'], ['3', "x%_[]'"],
        ['4', 'NULL'], ['5', None], ['6', ''],
    ])
    edits = {(0, 1): 'ΟΣ İt'} if edited else {}
    result = prepare_column_values(source, Selection(), edits, 'value', cancel=Cancellation())
    with result.scratch:
        for needle in ['οσ it', "x%_[]'", 'NULL', "' OR 1=1 --"]:
            expected = core.read_editable_page(
                source, 0, Selection(filters=(('value', needle),), visible_columns=('value',)),
                edits, cancel=Cancellation(),
            )[1]
            rows, more = column_values_page(result, needle, 0, cancel=Cancellation())
            assert not more
            assert {value for value, _ in rows} == {row[-1] for row in expected}


def test_empty_result_retains_queryable_frequency_schema(tmp_path):
    source = source_file(tmp_path, ['value', 'group'], [['x', 'keep']])
    selection = Selection(value_filters=(('group', ()),))
    result = prepare_column_values(source, selection, {}, 'value', cancel=Cancellation())
    with result.scratch:
        assert column_values_page(result, '', 0, cancel=Cancellation()) == ([], False)


def test_custom_format_and_same_column_legacy_filter_remain(tmp_path):
    fmt = CsvFormat(';', False, None, "'")
    source = source_file(tmp_path, ['ignored', 'ignored'], [
        ['0', 'keep;one'], ['1', 'keep;two'], ['2', 'other'],
    ], fmt=fmt)
    selection = Selection(
        filters=(('column1', 'keep'),), value_filters=(('column1', ('other',)),),
    )
    result = prepare_column_values(source, selection, {}, 'column1', cancel=Cancellation(), fmt=fmt)
    with result.scratch:
        assert column_values_page(result, '', 0, cancel=Cancellation()) == (
            [('keep;one', 1), ('keep;two', 1)], False,
        )


def test_late_prepare_cancellation_cleans_published_backend_result(tmp_path, monkeypatch):
    source = source_file(tmp_path, ['value'], [['x']])
    token = Cancellation()
    original = column_values.prepare_result
    results = []

    def cancelled_after_prepare(*args, **kwargs):
        result = original(*args, **kwargs)
        results.append(result.path.parent)
        token.cancel()
        return result

    monkeypatch.setattr(column_values, 'prepare_result', cancelled_after_prepare)
    with pytest.raises(CancelledError):
        prepare_column_values(source, Selection(), {}, 'value', cancel=token)
    assert results and not results[0].exists()


@pytest.mark.parametrize('wide', [False, True])
def test_cancel_during_preparation_cleans_all_scratch(tmp_path, monkeypatch, wide):
    import tempfile

    from csv_workbench import wide as wide_module

    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    monkeypatch.setattr(tempfile, 'tempdir', str(scratch))
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 1 if wide else 1000)
    source = source_file(tmp_path, ['id', 'value'], [[str(i), str(i)] for i in range(20)])
    original_bytes = source.read_bytes()
    token = Cancellation()
    if wide:
        original = wide_module.effective_rows

        def cancel_after_two(*args, **kwargs):
            for i, record in enumerate(original(*args, **kwargs)):
                if i == 2:
                    token.cancel()
                yield record

        monkeypatch.setattr(wide_module, 'effective_rows', cancel_after_two)
    else:
        original = core.editable_query

        def cancel_after_query(*args, **kwargs):
            result = original(*args, **kwargs)
            token.cancel()
            return result

        monkeypatch.setattr(core, 'editable_query', cancel_after_query)
    with pytest.raises(CancelledError):
        prepare_column_values(source, Selection(), {}, 'value', cancel=token)
    assert token.cancelled
    assert not list(scratch.iterdir())
    assert source.read_bytes() == original_bytes


def test_cancelled_page_keeps_result_reusable(tmp_path):
    source = source_file(tmp_path, ['value'], [['x'], ['y']])
    result = prepare_column_values(source, Selection(), {}, 'value', cancel=Cancellation())
    token = Cancellation()
    token.cancel()
    with result.scratch:
        with pytest.raises(CancelledError):
            column_values_page(result, '', 0, cancel=token)
        assert column_values_page(result, '', 0, cancel=Cancellation()) == (
            [('x', 1), ('y', 1)], False,
        )


@pytest.mark.parametrize('offset,limit', [(-1, 200), (0, 0), (0, 201), (True, 1), (0, True)])
def test_page_rejects_unbounded_or_invalid_ranges(offset, limit):
    with pytest.raises(ValueError, match='page size'):
        column_values_page(None, '', offset, cancel=Cancellation(), limit=limit)

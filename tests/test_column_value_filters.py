"""Column alternatives remain an AND group over every effective CSV path."""

import csv
from dataclasses import replace

import pytest

from csv_workbench import core
from csv_workbench.core import (
    DELETED_COLUMN,
    NEW_ROW,
    Cancellation,
    Selection,
    export_csv,
    export_edited_csv,
    file_revision,
    prepare_editable_result,
    prepare_result,
    read_editable_page,
    read_page,
    save_csv,
    selection_sql,
)
from csv_workbench.edits import DiskEdits


def write_rows(path, headers, rows):
    with path.open('w', encoding='utf-8', newline='') as output:
        writer = csv.writer(output, quoting=csv.QUOTE_NOTNULL, lineterminator='\n')
        writer.writerow(headers)
        writer.writerows(rows)


@pytest.mark.parametrize('wide', [False, True])
@pytest.mark.parametrize(
    ('match_any', 'ids', 'counts'),
    [(False, ['0210'], [('A', 1)]),
     (True, ['0210', '0204', '0203'], [('A', 2), ('B', 1)])],
)
def test_column_groups_intersect_legacy_or_across_view_unique_and_export(
    tmp_path, monkeypatch, wide, match_any, ids, counts,
):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 3 if wide else 2048)
    source = tmp_path / 'source.csv'
    headers = ['id', 'status', 'bucket', 'note', 'tag']
    write_rows(source, headers, [
        *((f'{i:04}', 'C', 'x', 'ΟΣ', 'keep') for i in range(203)),
        ('0203', 'A', 'x', 'nothing', 'keep'),
        ('0204', 'B', None, 'ΟΣ', 'hide'),
        ('0205', 'A', 'x', 'nothing', 'hide'),
        ('0206', 'C', 'x', 'ΟΣ', 'keep'),
        ('0207', 'B', 'y', 'ΟΣ', 'keep'),
        ('0208', None, 'x', 'ΟΣ', 'keep'),
        ('0209', '', 'x', 'ΟΣ', 'keep'),
        ('0210', 'A', 'x', 'ΟΣ', 'keep'),
    ])
    original = source.read_bytes()
    selection = Selection(
        filters=(('note', 'οσ'),), exact_filters=(('tag', 'equals', 'keep'),),
        match_any=match_any, value_filters=(('status', ('A', 'B')), ('bucket', ('x', None))),
        sort_column='id', descending=True, visible_columns=('id',),
    )
    expected = (['id'], [(value,) for value in ids], False)
    assert selection.filter_columns == {'note', 'tag', 'status', 'bucket'}
    assert read_page(source, 0, selection) == expected
    result = prepare_result(source, selection)
    with result.scratch:
        assert result.page(0) == expected
    unique = prepare_result(source, selection, distinct='status')
    with unique.scratch:
        assert unique.page(0) == (['Value', 'Frequency'], counts, False)
    destination = tmp_path / 'selection.csv'
    assert export_csv(source, destination, selection) == len(ids)
    assert read_page(destination, 0) == expected
    assert source.read_bytes() == original


@pytest.mark.parametrize('wide', [False, True])
@pytest.mark.parametrize(
    ('values', 'expected_ids'),
    [
        ((), []),
        ((None,), ['0']),
        (('',), ['1']),
        (('NULL',), ['2']),
        ((None, ''), ['0', '1']),
        (('ΟΣ',), ['3']),
        (('οσ',), ['4']),
        (("x') OR TRUE --",), ['5']),
    ],
)
def test_column_values_preserve_exact_null_empty_unicode_and_bound_literals(
    tmp_path, monkeypatch, wide, values, expected_ids,
):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 1 if wide else 2048)
    source = tmp_path / 'values.csv'
    write_rows(source, ['id', 'value'], [
        ('0', None), ('1', ''), ('2', 'NULL'), ('3', 'ΟΣ'), ('4', 'οσ'),
        ('5', "x') OR TRUE --"),
    ])
    selection = Selection(value_filters=(('value', values),), visible_columns=('id',))
    expected = (['id'], [(value,) for value in expected_ids], False)
    assert read_page(source, 0, selection) == expected
    result = prepare_result(source, selection)
    with result.scratch:
        assert result.page(0) == expected
    sql, parameters = selection_sql(['id', 'value'], selection)
    assert parameters == [value for value in values if value is not None]
    assert "x') OR TRUE --" not in sql


@pytest.mark.parametrize('wide', [False, True])
def test_unloaded_cell_row_and_disk_edits_reenter_column_filtered_view(
    tmp_path, monkeypatch, wide,
):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 3 if wide else 2048)
    source = tmp_path / 'edits.csv'
    write_rows(source, ['id', 'status', 'bucket', 'note'], [
        ('0000', 'A', 'x', 'original'),
        *((f'{i:04}', 'C', 'x', 'original') for i in range(1, 405)),
    ])
    changes = [
        ((0, DELETED_COLUMN), None), ((403, 1), 'A'), ((404, 1), 'B'),
        ((NEW_ROW, 0), '0405'), ((NEW_ROW, 1), 'A'), ((NEW_ROW, 2), None),
    ]
    edits = DiskEdits().updated(changes, cancel=Cancellation())
    selection = Selection(
        sort_column='id', descending=True, visible_columns=('id',),
        value_filters=(('status', ('A', 'B')), ('bucket', ('x', None))),
    )
    expected = [(NEW_ROW, '0405'), (404, '0404'), (403, '0403')]
    try:
        page = read_editable_page(source, 0, selection, edits, cancel=Cancellation())
        assert page[0][1:] == ['id']
        assert page[1:] == (expected, False)
        result = prepare_editable_result(source, selection, edits, cancel=Cancellation())
        with result.scratch:
            assert result.page(0)[1:] == (expected, False)
        unique = prepare_editable_result(
            source, selection, edits, distinct='status', cancel=Cancellation(),
        )
        with unique.scratch:
            assert unique.page(0) == (['Value', 'Frequency'], [('A', 2), ('B', 1)], False)
        destination = tmp_path / 'edited-selection.csv'
        assert export_edited_csv(source, destination, edits, file_revision(source), selection) == 3
        assert read_page(destination, 0) == (['id'], [('0405',), ('0404',), ('0403',)], False)
    finally:
        edits.store._finalizer()


@pytest.mark.parametrize('disk_edits', [False, True])
@pytest.mark.parametrize('singletons', [False, True])
def test_edited_distinct_and_singletons_count_null_empty_and_duplicate_values(
    tmp_path, monkeypatch, disk_edits, singletons,
):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 2048)
    source = tmp_path / 'distinct.csv'
    write_rows(source, ['id', 'value', 'scope'], [
        ('z', 'old', 'keep'), ('a', None, 'keep'), ('m', '', 'keep'),
        ('b', 'old', 'keep'), ('y', 'x', 'keep'), ('c', 'x', 'keep'),
        ('d', 'old', 'drop'), ('e', 'NULL', 'keep'),
    ])
    original = source.read_bytes()
    changes = [
        ((0, 1), None), ((3, 1), ''), ((5, DELETED_COLUMN), None), ((6, 1), 'out'),
        ((NEW_ROW, 0), 'n'), ((NEW_ROW, 1), 'unique'), ((NEW_ROW, 2), 'keep'),
    ]
    edits = DiskEdits().updated(changes, cancel=Cancellation()) if disk_edits else dict(changes)
    selection = Selection(
        value_filters=(('scope', ('keep',)),), visible_columns=('id',),
        sort_column='id', descending=True, extra_sort=(('scope', False),),
    )
    expected = [('NULL', 1), ('unique', 1), ('x', 1)]
    if not singletons:
        expected = [('', 2), *expected, (None, 2)]
    try:
        result = prepare_editable_result(
            source, selection, edits, distinct='value', singletons=singletons,
            cancel=Cancellation(),
        )
        with result.scratch:
            assert result.page(0) == (['Value', 'Frequency'], expected, False)
        assert source.read_bytes() == original
    finally:
        if disk_edits:
            edits.store._finalizer()


@pytest.mark.parametrize(
    'groups',
    [
        [], (('status', ['A']),), (('status', (1,)),), (('status', (True,)),),
        (('status', ('A',)), ('status', ('B',))), (('status', ('A', 'A')),),
        (('status', (None, None)),), (('status', ('', '')),),
    ],
)
def test_invalid_column_value_filter_structure_is_rejected(groups):
    with pytest.raises(ValueError, match='column value filters'):
        Selection(value_filters=groups)


def test_column_group_is_query_significant_and_survives_sort_changes():
    selection = Selection(value_filters=(('status', ()),))
    assert selection != Selection()
    assert replace(selection, match_any=True).value_filters == selection.value_filters
    assert selection.cycle_sort('id').value_filters == selection.value_filters


@pytest.mark.parametrize('wide', [False, True])
def test_empty_column_group_exports_no_rows_and_has_no_unique_values(tmp_path, monkeypatch, wide):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 1 if wide else 2048)
    source, destination = tmp_path / 'values.csv', tmp_path / 'empty.csv'
    write_rows(source, ['id', 'value'], [('0', 'A')])
    selection = Selection(value_filters=(('value', ()),))
    result = prepare_result(source, selection, distinct='value')
    with result.scratch:
        assert result.page(0) == (['Value', 'Frequency'], [], False)
    assert export_csv(source, destination, selection) == 0
    assert read_page(destination, 0) == (['id', 'value'], [], False)


@pytest.mark.parametrize('wide', [False, True])
def test_unknown_filtered_column_is_rejected_even_for_empty_group(tmp_path, monkeypatch, wide):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 1 if wide else 2048)
    source = tmp_path / 'values.csv'
    write_rows(source, ['id', 'value'], [('0', 'A')])
    selection = Selection(value_filters=(('missing', ()),))
    with pytest.raises(ValueError, match='Unknown CSV column'):
        read_page(source, 0, selection)
    with pytest.raises(ValueError, match='Unknown CSV column'):
        prepare_result(source, selection)


@pytest.mark.parametrize('wide', [False, True])
@pytest.mark.parametrize('direct', [False, True], ids=['save_csv', 'save_true'])
def test_save_keeps_all_source_columns_rows_and_order_after_column_filter(
    tmp_path, monkeypatch, wide, direct,
):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 1 if wide else 2048)
    source, destination = tmp_path / 'source.csv', tmp_path / 'saved.csv'
    headers = ['id', 'status', 'note']
    write_rows(source, headers, [
        ('z', 'A', 'original'), ('a', 'B', 'original'),
        ('m', 'A', 'original'), ('b', 'A', 'original'),
    ])
    edits = {(0, 1): 'B', (1, 2): 'outside selection', (2, 2): 'inside selection'}
    selection = Selection(
        value_filters=(('status', ('A',)),), sort_column='id', visible_columns=('id',),
    )
    assert read_editable_page(source, 0, selection, edits, cancel=Cancellation())[1] == [
        (3, 'b'), (2, 'm'),
    ]
    revision = file_revision(source)
    if direct:
        assert export_edited_csv(source, destination, edits, revision, selection, save=True) == 4
    else:
        assert save_csv(source, destination, edits, revision)[0] == destination.resolve()
    assert read_page(destination, 0) == (headers, [
        ('z', 'B', 'original'), ('a', 'B', 'outside selection'),
        ('m', 'A', 'inside selection'), ('b', 'A', 'original'),
    ], False)

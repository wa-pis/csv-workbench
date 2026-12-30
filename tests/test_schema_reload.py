"""Discarded schema edits cannot redirect retained view settings by position."""

import pytest

from csv_workbench.core import Cancellation, CsvFormat, Selection
from csv_workbench.edits import DiskEdits
from csv_workbench.reload import prepare_reload, reload_selection
from csv_workbench.schema import DocumentSchema


def test_reload_rebinds_every_view_rule_to_saved_ids_and_drops_new_fields():
    original = DocumentSchema.initial(('id', 'value', 'old'))
    saved = DiskEdits().with_schema(original)
    schema = original.rename(0, 'identifier').rename(1, 'amount').delete(2).add('transient')
    current = saved.with_schema(schema)
    selection = Selection(
        filters=(('identifier', '01'), ('transient', 'gone')), match_any=True,
        sort_column='transient', descending=True, extra_sort=(('identifier', False),),
        visible_columns=('transient',), column_order=('transient', 'amount', 'identifier'),
        exact_filters=(('amount', 'equals', None),), pinned_columns=('amount', 'transient'),
        value_filters=(('amount', (None, '', '4')),),
        operator_filters=(('amount', 'gt', 'integer', '1', None),),
        column_types=(('amount', 'integer', False),), sort_types=(('amount', 'integer'),),
    )
    restored = reload_selection(selection, current, saved)
    assert restored.filters == (('id', '01'),) and restored.match_any
    assert restored.sort_keys == (('id', False),)
    assert restored.visible_columns is None
    assert restored.column_order == ('value', 'id')
    assert restored.pinned_columns == ('value',)
    assert restored.exact_filters == (('value', 'equals', None),)
    assert restored.value_filters == (('value', (None, '', '4')),)
    assert restored.operator_filters == (('value', 'gt', 'integer', '1', None),)
    assert restored.column_types == (('value', 'integer', False),)
    assert restored.sort_types == (('value', 'integer'),)
    assert current.schema.headers == ['identifier', 'amount', 'transient']


def test_reload_after_undo_uses_saved_schema_rather_than_physical_base_names():
    base = DiskEdits().with_schema(DocumentSchema.initial(('id', 'note')))
    saved = base.with_schema(base.schema.rename(1, 'saved_name'))
    restored = reload_selection(Selection(sort_column='note', pinned_columns=('note',)), base, saved)
    assert restored.sort_column == 'saved_name' and restored.pinned_columns == ('saved_name',)


def test_reload_legacy_without_schema_preserves_selection_identity():
    selection = Selection(sort_column='note')
    assert reload_selection(selection, DiskEdits(), DiskEdits()) is selection


def test_reload_schema_without_saved_baseline_fails_closed():
    current = DiskEdits().with_schema(DocumentSchema.initial(('id', 'note')).rename(1, 'new'))
    with pytest.raises(ValueError, match='saved column schema is unavailable'):
        reload_selection(Selection(), current, None)


def test_reload_refuses_incompatible_source_schema_lineages():
    current = DiskEdits().with_schema(DocumentSchema.initial(('id', 'note')))
    saved = DiskEdits().with_schema(DocumentSchema.initial(('id', 'other')))
    with pytest.raises(ValueError, match='different source'):
        reload_selection(Selection(), current, saved)


def test_reload_guard_requires_explicit_discard_before_reading(tmp_path):
    original = DocumentSchema.initial(('id', 'note'))
    changed = original.rename(1, 'new')
    path = tmp_path / 'not-even-opened.csv'
    with pytest.raises(ValueError, match='unsaved column changes'):
        prepare_reload(path, Selection(), CsvFormat(), cancel=Cancellation(),
                       current_schema=changed, saved_schema=original)
    with pytest.raises(FileNotFoundError):
        prepare_reload(path, Selection(), CsvFormat(), cancel=Cancellation(),
                       current_schema=changed, saved_schema=original, discard_schema=True)


def test_saved_schema_may_differ_from_base_without_being_dirty(tmp_path):
    schema = DocumentSchema.initial(('id', 'note')).rename(1, 'saved')
    source = tmp_path / 'input.csv'
    source.write_text('id,saved\n1,value\n', encoding='utf-8')
    _, page, result, headers = prepare_reload(
        source, Selection(), CsvFormat(), cancel=Cancellation(), current_schema=schema,
        saved_schema=schema,
    )
    assert headers == ['id', 'saved'] and page[1] == [('1', 'value')] and result is None

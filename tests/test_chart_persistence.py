"""Chart preferences persist as identity-safe metadata without modifying CSV data."""

import json
from dataclasses import FrozenInstanceError, asdict, replace

import pytest

from csv_workbench.chart_settings import (
    ChartSettings,
    chart_columns,
    chart_settings,
    parse_chart_settings,
)
from csv_workbench.column_bindings import column_dependencies, schema_selection
from csv_workbench.core import (
    NEW_ROW,
    Cancellation,
    CsvFormat,
    Selection,
    file_revision,
    selection_sql,
)
from csv_workbench.edits import DiskEdits
from csv_workbench.recovery import RecoveryJournal, checkpoint_data, read_checkpoint
from csv_workbench.reload import prepare_reload, reload_selection
from csv_workbench.schema import DocumentSchema
from csv_workbench.session import (
    load_session,
    load_workspace_session,
    save_session,
    save_workspace_session,
)


def settings(**overrides):
    return ChartSettings(**({'x': 'note', 'y': 'amount', 'aggregate': 'sum'} | overrides))


@pytest.fixture
def source(tmp_path):
    path = tmp_path / 'input.csv'
    path.write_text('id,amount,note\n01,00012.345,Юникод\n02,,""\n', encoding='utf-8')
    return path


@pytest.fixture
def journal(tmp_path):
    value = RecoveryJournal(tmp_path / 'recovery')
    yield value
    value.close(discard=True).result(timeout=5)


def test_settings_are_frozen_and_normalized_without_changing_query_identity():
    config = settings()
    with pytest.raises(FrozenInstanceError):
        config.x = 'id'
    base = Selection(sort_column='amount', visible_columns=('amount',))
    chart = replace(base, chart_settings=list(config.to_tuple()))
    assert chart.chart_settings == config.to_tuple()
    assert chart == base and hash(chart) == hash(base)
    assert selection_sql(['id', 'amount', 'note'], chart) == selection_sql(
        ['id', 'amount', 'note'], base,
    )
    assert chart_columns(chart.chart_settings) == {'amount', 'note'}
    assert chart_settings(chart.chart_settings) == config
    chart.validate_chart_columns(['id', 'amount', 'note'])
    with pytest.raises(ValueError, match='Unknown chart column'):
        chart.validate_chart_columns(['id', 'note'])


@pytest.mark.parametrize('value', [(), [], ChartSettings(), asdict(ChartSettings())])
def test_unconfigured_settings_remain_disabled(value):
    assert parse_chart_settings(value) == ()
    assert chart_settings(value) is None
    assert not chart_columns(value)
    assert Selection(chart_settings=value).chart_settings == ()


def test_complete_named_settings_normalize_to_primitive_tuple():
    config = settings(kind='line', x_type='date', reduction='top')
    assert parse_chart_settings(asdict(config)) == config.to_tuple()
    assert parse_chart_settings(config) == config.to_tuple()


@pytest.mark.parametrize('value', [
    None, True, 1, {}, 'bar', ['bar'], [None] * 6,
    ['future', 'note', None, 'count', 'text', 'error'],
    ['bar', None, None, 'count', 'text', 'error'],
    ['bar', '', None, 'count', 'text', 'top'],
    ['bar', 'note', '', 'sum', 'text', 'error'],
    ['bar', 'note', True, 'sum', 'text', 'error'],
    ['bar', 'note', None, 'sum', 'text', 'error'],
    ['bar', 'note', 'amount', 'count', 'text', 'error'],
    ['bar', 'note', None, 'count', 'future', 'error'],
    ['bar', 'note', None, 'count', 'text', 'silent'],
    ['histogram', 'amount', None, 'count', 'text', 'error'],
    ['histogram', 'amount', 'amount', 'sum', 'number', 'error'],
    {**asdict(ChartSettings(x='note')), 'future': 'option'},
])
def test_malformed_or_future_settings_are_rejected(value):
    with pytest.raises(ValueError):
        Selection(chart_settings=value)


@pytest.mark.parametrize('kind', ['integer', 'number', 'date'])
def test_histogram_requires_explicit_typed_source(kind):
    config = ChartSettings(kind='histogram', x='amount', x_type=kind)
    assert chart_settings(parse_chart_settings(config)) == config


def test_session_automatically_binds_chart_to_ordered_saved_schema(source, tmp_path):
    destination = tmp_path / 'chart.csvsession'
    selection = Selection(chart_settings=settings())
    original = source.read_bytes()
    save_session(destination, source, selection)
    data = json.loads(destination.read_text(encoding='utf-8'))
    assert data['schema_headers'] == ['id', 'amount', 'note']
    assert data['selection']['chart_settings'] == list(settings().to_tuple())
    restored_path, restored, fmt = load_session(destination)
    assert restored_path == source.resolve() and fmt == CsvFormat()
    assert restored.chart_settings == selection.chart_settings
    assert source.read_bytes() == original


@pytest.mark.parametrize('changed', [
    'note,amount,id\ntext,1,1\n', 'id,total,note\n1,2,text\n', 'id,amount\n1,2\n',
])
def test_chart_session_rejects_external_schema_changes(source, tmp_path, changed):
    destination = tmp_path / 'chart.csvsession'
    save_session(destination, source, Selection(chart_settings=settings()))
    saved = destination.read_bytes()
    source.write_text(changed, encoding='utf-8')
    with pytest.raises(ValueError, match='column schema does not match'):
        load_session(destination)
    assert destination.read_bytes() == saved


@pytest.mark.parametrize('field', ['x', 'y'])
def test_missing_chart_field_cannot_overwrite_session(source, tmp_path, field):
    destination = tmp_path / 'chart.csvsession'
    save_session(destination, source, Selection())
    original = destination.read_bytes()
    with pytest.raises(ValueError, match='Unknown chart column'):
        save_session(destination, source, Selection(chart_settings=replace(settings(), **{field: 'missing'})))
    assert destination.read_bytes() == original


def test_nonempty_chart_preferences_require_saved_session_binding(source, tmp_path):
    destination = tmp_path / 'chart.csvsession'
    save_session(destination, source, Selection(chart_settings=settings()))
    data = json.loads(destination.read_text(encoding='utf-8'))
    data.pop('schema_headers')
    destination.write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError, match='Chart preferences require a saved column schema binding'):
        load_session(destination)
    assert destination.exists()


def test_bound_session_rejects_unknown_chart_name_on_load(source, tmp_path):
    destination = tmp_path / 'chart.csvsession'
    save_session(destination, source, Selection(chart_settings=settings()))
    data = json.loads(destination.read_text(encoding='utf-8'))
    data['selection']['chart_settings'][1] = 'missing'
    destination.write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError, match='Unknown chart column'):
        load_session(destination)


def test_malformed_chart_session_is_retained(source, tmp_path):
    destination = tmp_path / 'chart.csvsession'
    save_session(destination, source, Selection(chart_settings=settings()))
    data = json.loads(destination.read_text(encoding='utf-8'))
    data['selection']['chart_settings'][0] = 'future'
    destination.write_text(json.dumps(data), encoding='utf-8')
    original = destination.read_bytes()
    with pytest.raises(ValueError, match='Invalid chart settings'):
        load_session(destination)
    assert destination.read_bytes() == original


def test_legacy_session_without_chart_settings_needs_no_source_read(tmp_path):
    destination = tmp_path / 'legacy.csvsession'
    source = tmp_path / 'missing.csv'
    save_session(destination, source, Selection(visible_columns=('legacy',)))
    data = json.loads(destination.read_text(encoding='utf-8'))
    data['selection'].pop('chart_settings')
    destination.write_text(json.dumps(data), encoding='utf-8')
    restored = load_session(destination)[1]
    assert restored.chart_settings == () and restored.visible_columns == ('legacy',)


def test_workspace_keeps_independent_chart_settings_and_active_tab(source, tmp_path):
    second = tmp_path / 'second.tsv'
    second.write_text('id\tdate\n1\t2024-02-29\n', encoding='utf-8')
    destination = tmp_path / 'workspace.csvsession'
    first = Selection(chart_settings=settings(), pinned_columns=('amount',))
    other = Selection(chart_settings=ChartSettings(kind='histogram', x='date', x_type='date'))
    save_workspace_session(destination, [(source, first, CsvFormat()),
                                        (second, other, CsvFormat(delimiter='\t'))], 1)
    restored, active = load_workspace_session(destination)
    assert active == 1
    assert restored[0][1].chart_settings == first.chart_settings
    assert restored[1][1].chart_settings == other.chart_settings
    assert restored[0][1].pinned_columns == ('amount',)
    assert restored[1][2].delimiter == '\t'


def test_rename_keeps_both_chart_bindings_and_duplicate_keeps_original_field():
    selection = Selection(chart_settings=settings(x='amount'))
    renamed = schema_selection(selection, 'rename', ['id', 'amount', 'note'],
                               ['id', 'сумма', 'note'], 1)
    assert chart_settings(renamed.chart_settings) == settings(x='сумма', y='сумма')
    duplicate = schema_selection(renamed, 'duplicate', ['id', 'сумма', 'note'],
                                 ['id', 'сумма', 'note', 'copy'], 1)
    assert duplicate.chart_settings == renamed.chart_settings
    assert selection.chart_settings == settings(x='amount').to_tuple()


@pytest.mark.parametrize('name,index,remaining', [
    ('note', 2, ['id', 'amount']), ('amount', 1, ['id', 'note']),
])
def test_delete_either_chart_axis_previews_and_disables_whole_config(name, index, remaining):
    selection = Selection(chart_settings=settings())
    assert 'chart settings' in column_dependencies(selection, name)
    removed = schema_selection(selection, 'delete', ['id', 'amount', 'note'], remaining, index)
    recreated = schema_selection(removed, 'add', remaining, [*remaining, name])
    assert removed.chart_settings == recreated.chart_settings == ()
    assert selection.chart_settings == settings().to_tuple()


def test_unrelated_schema_changes_leave_chart_bound_to_original_fields():
    selection = Selection(chart_settings=settings())
    removed = schema_selection(selection, 'delete', ['id', 'amount', 'note'],
                               ['amount', 'note'], 0)
    added = schema_selection(removed, 'add', ['amount', 'note'], ['amount', 'note', 'new'])
    assert added.chart_settings == removed.chart_settings == selection.chart_settings
    assert 'chart settings' not in column_dependencies(selection, 'id')


def checkpoint(source, selection, edits, history=(), *, saved=None):
    schema = getattr(edits, 'schema', None)
    return checkpoint_data(
        source, selection, CsvFormat(), file_revision(source),
        schema.headers if schema is not None else ['id', 'amount', 'note'],
        edits, list(history), len(history), 0, NEW_ROW, saved=saved,
    )


def edits_for(version):
    if version == 1:
        return {(0, 1): '001.2300'}
    edits = DiskEdits().updated([((0, 1), '001.2300')], cancel=Cancellation())
    return (edits.with_schema(DocumentSchema.initial(('id', 'amount', 'note')))
            if version == 3 else edits)


@pytest.mark.parametrize('version', [1, 2, 3])
def test_all_recovery_versions_preserve_chart_and_raw_edits(source, journal, version):
    selection = Selection(chart_settings=settings())
    edits = edits_for(version)
    original = source.read_bytes()
    data = checkpoint(source, selection, edits)
    assert data['version'] == version and 'schema_headers' not in data
    journal.write(data).result(timeout=5)
    restored = read_checkpoint(journal.directory)
    assert restored.selection.chart_settings == selection.chart_settings
    assert restored.edits[(0, 1)] == '001.2300'
    assert source.read_bytes() == original


@pytest.mark.parametrize('version', [1, 2, 3])
def test_legacy_recovery_without_chart_preferences_defaults_disabled(source, journal, version):
    journal.write(checkpoint(source, Selection(), edits_for(version))).result(timeout=5)
    path = journal.directory / 'state.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    data['selection'].pop('chart_settings')
    path.write_text(json.dumps(data), encoding='utf-8')
    restored = read_checkpoint(journal.directory)
    assert restored.selection.chart_settings == ()
    assert restored.edits[(0, 1)] == '001.2300'


@pytest.mark.parametrize('version', [1, 2, 3])
@pytest.mark.parametrize('field', [1, 2])
def test_recovery_rejects_missing_chart_columns_without_deleting_checkpoint(
    source, journal, version, field,
):
    journal.write(checkpoint(source, Selection(chart_settings=settings()), edits_for(version))).result(timeout=5)
    path = journal.directory / 'state.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    data['selection']['chart_settings'][field] = 'missing'
    path.write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError, match='Unknown chart column'):
        read_checkpoint(journal.directory)
    assert path.exists() and source.exists()


def chart_schema_batch():
    before = DiskEdits().updated([((0, 1), '001.2300')], cancel=Cancellation())
    batch = before.schema_change('rename', headers=('id', 'amount', 'note'), column=1,
                                 name='сумма', cancel=Cancellation())
    batch.before_selection = Selection(chart_settings=settings())
    batch.after_selection = schema_selection(batch.before_selection, 'rename',
                                              ['id', 'amount', 'note'], ['id', 'сумма', 'note'], 1)
    return batch


def test_recovery_retains_chart_at_each_schema_history_boundary(source, journal):
    batch = chart_schema_batch()
    journal.write(checkpoint(source, batch.after_selection, batch.after, [batch],
                             saved=batch.before)).result(timeout=5)
    restored = read_checkpoint(journal.directory)
    assert chart_settings(restored.selection.chart_settings).y == 'сумма'
    assert restored.history[0].before_selection.chart_settings == settings().to_tuple()
    assert restored.history[0].after_selection.chart_settings == settings(y='сумма').to_tuple()
    assert restored.history[0].after[(0, 1)] == '001.2300'


@pytest.mark.parametrize('boundary', ['before_selection', 'after_selection'])
def test_recovery_validates_historical_chart_bindings(source, journal, boundary):
    batch = chart_schema_batch()
    journal.write(checkpoint(source, batch.after_selection, batch.after, [batch],
                             saved=batch.before)).result(timeout=5)
    path = journal.directory / 'state.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    data['history'][0][boundary]['chart_settings'][1] = 'missing'
    path.write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError, match='Recovery selection references missing columns'):
        read_checkpoint(journal.directory)
    assert path.exists()


def test_reload_discard_rebinds_chart_to_saved_stable_ids():
    initial = DiskEdits().with_schema(DocumentSchema.initial(('id', 'amount', 'note')))
    current = initial.with_schema(initial.schema.rename(1, 'сумма').rename(2, 'группа'))
    selection = Selection(chart_settings=settings(x='группа', y='сумма'))
    restored = reload_selection(selection, current, initial)
    assert restored.chart_settings == settings().to_tuple()
    assert chart_settings(selection.chart_settings).x == 'группа'


@pytest.mark.parametrize('field', ['x', 'y'])
def test_reload_drops_chart_bound_to_unsaved_new_column(field):
    initial = DiskEdits().with_schema(DocumentSchema.initial(('id', 'amount', 'note')))
    current = initial.with_schema(initial.schema.add('transient'))
    selection = Selection(chart_settings=settings(**{field: 'transient'}))
    assert reload_selection(selection, current, initial).chart_settings == ()


def test_reload_same_name_recreated_field_cannot_redirect_chart_to_saved_column():
    initial = DiskEdits().with_schema(DocumentSchema.initial(('id', 'amount', 'note')))
    changed = initial.schema.delete(1).add('amount')
    current = initial.with_schema(changed)
    assert changed.columns[-1].id != initial.schema.columns[1].id
    assert reload_selection(Selection(chart_settings=settings()), current, initial).chart_settings == ()


def test_chart_metadata_reload_keeps_raw_fast_path_and_original_values(source, monkeypatch):
    import csv_workbench.reload as reload_module

    def forbidden(*args, **kwargs):
        pytest.fail('Chart metadata cannot switch to identified query preparation.')

    monkeypatch.setattr(reload_module, 'prepare_editable_result', forbidden)
    monkeypatch.setattr(reload_module, 'read_editable_page', forbidden)
    original = source.read_bytes()
    _, page, result, headers = prepare_reload(
        source, Selection(chart_settings=settings()), CsvFormat(), cancel=Cancellation(),
    )
    assert headers == ['id', 'amount', 'note']
    assert page[1] == [('01', '00012.345', 'Юникод'), ('02', None, '')]
    assert result is None and source.read_bytes() == original


def test_reload_rejects_missing_chart_column_before_replacing_view(source):
    original = source.read_bytes()
    with pytest.raises(ValueError, match='CSV columns used by the current view are missing'):
        prepare_reload(source, Selection(chart_settings=settings(y='missing')), CsvFormat(),
                       cancel=Cancellation())
    assert source.read_bytes() == original

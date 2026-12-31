"""Presentation settings retain schema identities without changing query values."""

import json
from dataclasses import replace

import pytest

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


def rule(column='amount', *, kind='number', precision=2, grouping=True,
         date_format='YYYY-MM-DD', wrap=False):
    return column, kind, precision, grouping, date_format, wrap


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


def test_display_metadata_is_immutable_and_does_not_change_query_equality_or_hash():
    base = Selection(sort_column='amount', visible_columns=('amount',))
    display = replace(base, display_formats=[list(rule())])
    assert display.display_formats == (rule(),)
    assert display == base and hash(display) == hash(base)
    assert selection_sql(['id', 'amount', 'note'], display) == selection_sql(
        ['id', 'amount', 'note'], base,
    )
    display.validate_display_columns(['id', 'amount', 'note'])
    with pytest.raises(ValueError, match='Unknown display column'):
        display.validate_display_columns(['id', 'note'])


def test_session_automatically_binds_display_preferences_to_ordered_saved_headers(source, tmp_path):
    destination = tmp_path / 'display.csvsession'
    settings = Selection(display_formats=(rule(), rule('note', kind='raw', wrap=True)))
    original = source.read_bytes()
    save_session(destination, source, settings)
    data = json.loads(destination.read_text(encoding='utf-8'))
    assert data['schema_headers'] == ['id', 'amount', 'note']
    assert data['selection']['display_formats'] == [list(value) for value in settings.display_formats]
    restored_source, restored, fmt = load_session(destination)
    assert restored_source == source.resolve() and fmt == CsvFormat()
    assert restored.display_formats == settings.display_formats
    assert source.read_bytes() == original


@pytest.mark.parametrize('changed', [
    'note,amount,id\ntext,1,1\n', 'id,total,note\n1,2,text\n', 'id,amount\n1,2\n',
])
def test_display_session_rejects_external_schema_changes(source, tmp_path, changed):
    destination = tmp_path / 'display.csvsession'
    save_session(destination, source, Selection(display_formats=(rule(),)))
    checkpoint = destination.read_bytes()
    source.write_text(changed, encoding='utf-8')
    with pytest.raises(ValueError, match='column schema does not match'):
        load_session(destination)
    assert destination.read_bytes() == checkpoint


def test_unknown_format_column_cannot_overwrite_session(source, tmp_path):
    destination = tmp_path / 'display.csvsession'
    save_session(destination, source, Selection())
    original = destination.read_bytes()
    with pytest.raises(ValueError, match='Unknown display column'):
        save_session(destination, source, Selection(display_formats=(rule('missing'),)))
    assert destination.read_bytes() == original


def test_nonempty_display_preferences_require_saved_session_binding(source, tmp_path):
    destination = tmp_path / 'display.csvsession'
    save_session(destination, source, Selection(display_formats=(rule(),)))
    data = json.loads(destination.read_text(encoding='utf-8'))
    data.pop('schema_headers')
    destination.write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError, match='require a saved column schema binding'):
        load_session(destination)
    assert destination.exists()


@pytest.mark.parametrize('malformed', [
    None, True, {}, 'raw', [['amount', 'future-format', 2, False, 'YYYY-MM-DD', False]],
    [['amount', 'number', True, False, 'YYYY-MM-DD', False]],
    [['amount', 'date', 2, False, '%x', False]],
    [['amount', 'raw', 2, False, 'YYYY-MM-DD', 'yes']],
    [['amount', 'number', 2, False, 'YYYY-MM-DD', False]] * 2,
])
def test_malformed_display_metadata_is_rejected_without_removing_session(
    source, tmp_path, malformed,
):
    destination = tmp_path / 'display.csvsession'
    save_session(destination, source, Selection(display_formats=(rule(),)))
    data = json.loads(destination.read_text(encoding='utf-8'))
    data['selection']['display_formats'] = malformed
    destination.write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError):
        load_session(destination)
    assert destination.exists()


def test_bound_session_rejects_unknown_format_name_on_load(source, tmp_path):
    destination = tmp_path / 'display.csvsession'
    save_session(destination, source, Selection(display_formats=(rule(),)))
    data = json.loads(destination.read_text(encoding='utf-8'))
    data['selection']['display_formats'][0][0] = 'missing'
    destination.write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError, match='Unknown display column'):
        load_session(destination)


def test_legacy_session_without_display_settings_needs_no_source_read(tmp_path):
    source = tmp_path / 'missing.csv'
    destination = tmp_path / 'legacy.csvsession'
    save_session(destination, source, Selection(visible_columns=('legacy',)))
    data = json.loads(destination.read_text(encoding='utf-8'))
    data['selection'].pop('display_formats')
    destination.write_text(json.dumps(data), encoding='utf-8')
    restored = load_session(destination)[1]
    assert restored.display_formats == () and restored.visible_columns == ('legacy',)


def test_workspace_keeps_per_tab_display_and_format_settings(source, tmp_path):
    second = tmp_path / 'second.tsv'
    second.write_text('id\tdate\n1\t2024-02-29\n', encoding='utf-8')
    first_selection = Selection(display_formats=(rule(),), pinned_columns=('amount',))
    second_selection = Selection(display_formats=(rule('date', kind='date',
                                                     date_format='DD.MM.YYYY'),))
    destination = tmp_path / 'workspace.csvsession'
    save_workspace_session(destination, [
        (source, first_selection, CsvFormat()),
        (second, second_selection, CsvFormat(delimiter='\t')),
    ], 1)
    restored, active = load_workspace_session(destination)
    assert active == 1
    assert restored[0][1].display_formats == first_selection.display_formats
    assert restored[1][1].display_formats == second_selection.display_formats
    assert restored[0][1].pinned_columns == ('amount',)
    assert restored[1][2].delimiter == '\t'


def test_rename_and_duplicate_retain_format_parameters_and_independent_preferences():
    settings = Selection(display_formats=(rule(), rule('note', kind='raw', wrap=True)))
    renamed = schema_selection(settings, 'rename', ['id', 'amount', 'note'],
                               ['id', 'сумма', 'note'], 1)
    assert renamed.display_formats == (rule('сумма'), rule('note', kind='raw', wrap=True))
    duplicate = schema_selection(renamed, 'duplicate', ['id', 'сумма', 'note'],
                                 ['id', 'сумма', 'note', 'copy'], 1)
    assert duplicate.display_formats[-1] == rule('copy')
    changed = replace(duplicate, display_formats=(rule('сумма', precision=0),
                                                 *duplicate.display_formats[1:]))
    assert changed.display_formats[-1] == rule('copy')
    assert renamed.display_formats[0] == rule('сумма')


def test_delete_and_recreate_same_name_does_not_inherit_removed_format():
    selection = Selection(display_formats=(rule(),))
    assert 'display formats' in column_dependencies(selection, 'amount')
    removed = schema_selection(selection, 'delete', ['id', 'amount', 'note'], ['id', 'note'], 1)
    recreated = schema_selection(removed, 'add', ['id', 'note'], ['id', 'note', 'amount'])
    assert removed.display_formats == recreated.display_formats == ()
    assert selection.display_formats == (rule(),)


def test_add_column_does_not_inherit_other_column_presentation():
    selection = Selection(display_formats=(rule(),))
    added = schema_selection(selection, 'add', ['id', 'amount'], ['id', 'amount', 'new'])
    assert added.display_formats == selection.display_formats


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
def test_recovery_keeps_raw_values_and_display_metadata_in_all_checkpoint_versions(
    source, journal, version,
):
    settings = Selection(display_formats=(rule(precision=1),))
    edits = edits_for(version)
    original = source.read_bytes()
    data = checkpoint(source, settings, edits)
    assert data['version'] == version
    assert 'schema_headers' not in data
    journal.write(data).result(timeout=5)
    restored = read_checkpoint(journal.directory)
    assert restored.selection.display_formats == settings.display_formats
    assert restored.edits[(0, 1)] == '001.2300'
    assert source.read_bytes() == original


@pytest.mark.parametrize('version', [1, 2, 3])
def test_legacy_recovery_without_display_preferences_defaults_to_raw(source, journal, version):
    journal.write(checkpoint(source, Selection(), edits_for(version))).result(timeout=5)
    path = journal.directory / 'state.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    data['selection'].pop('display_formats')
    path.write_text(json.dumps(data), encoding='utf-8')
    restored = read_checkpoint(journal.directory)
    assert restored.selection.display_formats == ()
    assert restored.edits[(0, 1)] == '001.2300'


@pytest.mark.parametrize('version', [1, 2, 3])
def test_recovery_rejects_missing_display_columns_and_retains_checkpoint(source, journal, version):
    settings = Selection(display_formats=(rule(),))
    journal.write(checkpoint(source, settings, edits_for(version))).result(timeout=5)
    path = journal.directory / 'state.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    data['selection']['display_formats'][0][0] = 'missing'
    path.write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError, match='display column'):
        read_checkpoint(journal.directory)
    assert path.exists() and source.exists()


def formatted_schema_batch():
    before = DiskEdits().updated([((0, 1), '001.2300')], cancel=Cancellation())
    batch = before.schema_change('rename', headers=('id', 'amount', 'note'), column=1,
                                 name='сумма', cancel=Cancellation())
    batch.before_selection = Selection(display_formats=(rule(),))
    batch.after_selection = schema_selection(batch.before_selection, 'rename',
                                              ['id', 'amount', 'note'], ['id', 'сумма', 'note'], 1)
    return batch


def test_recovery_restores_presentation_at_each_schema_undo_boundary(source, journal):
    batch = formatted_schema_batch()
    data = checkpoint(source, batch.after_selection, batch.after, [batch], saved=batch.before)
    journal.write(data).result(timeout=5)
    state = read_checkpoint(journal.directory)
    assert state.selection.display_formats == (rule('сумма'),)
    assert state.history[0].before_selection.display_formats == (rule(),)
    assert state.history[0].after_selection.display_formats == (rule('сумма'),)
    assert state.history[0].before.schema.headers == ['id', 'amount', 'note']
    assert state.history[0].after.schema.headers == ['id', 'сумма', 'note']
    assert state.history[0].before[(0, 1)] == '001.2300'
    assert state.history[0].after[(0, 1)] == '001.2300'


@pytest.mark.parametrize('boundary', ['before_selection', 'after_selection'])
def test_recovery_checks_historical_display_column_bindings(source, journal, boundary):
    batch = formatted_schema_batch()
    journal.write(checkpoint(source, batch.after_selection, batch.after, [batch],
                             saved=batch.before)).result(timeout=5)
    path = journal.directory / 'state.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    data['history'][0][boundary]['display_formats'][0][0] = 'missing'
    path.write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError, match='Recovery selection references missing columns'):
        read_checkpoint(journal.directory)
    assert path.exists()


def test_reload_discard_rebinds_display_rules_to_saved_stable_ids():
    initial = DiskEdits().with_schema(DocumentSchema.initial(('id', 'amount', 'note')))
    current = initial.with_schema(initial.schema.rename(1, 'сумма').add('transient'))
    selection = Selection(display_formats=(rule('сумма'), rule('transient', wrap=True)))
    restored = reload_selection(selection, current, initial)
    assert restored.display_formats == (rule(),)
    assert selection.display_formats == (rule('сумма'), rule('transient', wrap=True))


def test_reload_same_name_recreated_field_does_not_redirect_display_preferences():
    initial = DiskEdits().with_schema(DocumentSchema.initial(('id', 'amount', 'note')))
    changed = initial.schema.delete(1).add('amount')
    assert changed.columns[-1].id != initial.schema.columns[1].id
    current = initial.with_schema(changed)
    restored = reload_selection(Selection(display_formats=(rule(),)), current, initial)
    assert restored.display_formats == ()


def test_display_only_reload_keeps_raw_fast_path_and_original_values(source, monkeypatch):
    import csv_workbench.reload as reload_module

    def forbidden(*args, **kwargs):
        pytest.fail('Display-only metadata cannot switch to identified query preparation.')

    monkeypatch.setattr(reload_module, 'prepare_editable_result', forbidden)
    monkeypatch.setattr(reload_module, 'read_editable_page', forbidden)
    settings = Selection(display_formats=(rule(),))
    original = source.read_bytes()
    _, page, result, headers = prepare_reload(
        source, settings, CsvFormat(), cancel=Cancellation(),
    )
    assert headers == ['id', 'amount', 'note']
    assert page[1] == [('01', '00012.345', 'Юникод'), ('02', None, '')]
    assert result is None and source.read_bytes() == original


def test_reload_rejects_missing_formatted_column_before_replacing_view(source):
    original = source.read_bytes()
    with pytest.raises(ValueError, match='CSV columns used by the current view are missing'):
        prepare_reload(source, Selection(display_formats=(rule('missing'),)), CsvFormat(),
                       cancel=Cancellation())
    assert source.read_bytes() == original

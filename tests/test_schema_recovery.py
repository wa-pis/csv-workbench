"""Schema snapshots keep stable patch identities through crash recovery."""

import json
from tempfile import TemporaryDirectory

import pytest

from csv_workbench.core import NEW_ROW, Cancellation, CsvFormat, Selection, file_revision
from csv_workbench.edits import DiskBatch, DiskEdits
from csv_workbench.recovery import RecoveryJournal, checkpoint_data, read_checkpoint
from csv_workbench.schema import DocumentSchema


@pytest.fixture
def source(tmp_path):
    path = tmp_path / 'input.csv'
    path.write_text('id,note\n1,original\n2,""\n', encoding='utf-8')
    return path


@pytest.fixture
def journal(tmp_path):
    value = RecoveryJournal(tmp_path / 'recovery')
    yield value
    value.close(discard=True).result(timeout=5)


def data_for(source, edits, history, *, selection=None, position=None, clean=0, saved=None):
    return checkpoint_data(
        source, selection or Selection(), CsvFormat(), file_revision(source),
        edits.schema.headers if edits.schema is not None else ['id', 'note'],
        edits, history, len(history) if position is None else position, clean, NEW_ROW,
        saved=saved,
    )


def rename_batch():
    before = DiskEdits().updated([((0, 1), 'unsaved'), ((1, 1), None)], cancel=Cancellation())
    batch = before.schema_change('rename', headers=('id', 'note'), column=1, name='заметка',
                                 cancel=Cancellation())
    batch.before_selection = Selection(filters=(('note', 'unsaved'),), pinned_columns=('note',))
    batch.after_selection = Selection(filters=(('заметка', 'unsaved'),), pinned_columns=('заметка',))
    return batch


def test_schema_recovery_keeps_patch_keys_and_before_after_view_bindings(source, journal, monkeypatch):
    batch = rename_batch()

    def forbidden(*args, **kwargs):
        pytest.fail('Checkpointing must not materialize disk patches or history.')

    with monkeypatch.context() as patch:
        patch.setattr(DiskEdits, 'items', forbidden)
        patch.setattr(DiskBatch, '__iter__', forbidden)
        data = data_for(source, batch.after, [batch], selection=batch.after_selection, saved=batch.before)
        assert data['version'] == 3
        assert data['headers'] == ['id', 'заметка'] and data['base_headers'] == ['id', 'note']
        journal.write(data).result(timeout=5)
        state = read_checkpoint(journal.directory)
    assert state.headers == state.logical_headers == ['id', 'заметка']
    assert state.base_headers == ['id', 'note']
    assert state.edits[(0, 1)] == 'unsaved' and state.edits[(1, 1)] is None
    assert state.saved.schema.headers == ['id', 'note']
    assert state.history[0].before_selection == batch.before_selection
    assert state.history[0].after_selection == batch.after_selection
    assert state.history[0].before.schema.headers == ['id', 'note']
    assert state.history[0].after.schema.headers == ['id', 'заметка']
    assert source.read_text(encoding='utf-8').startswith('id,note\n')


def test_deleted_ids_remain_in_store_and_return_with_undo(source, journal):
    initial = DiskEdits().with_schema(DocumentSchema.initial(('id', 'note')))
    before = initial.updated([((0, 1), 'keep my identity')], cancel=Cancellation())
    batch = before.schema_change('delete', column=0, cancel=Cancellation())
    batch.before_selection = Selection(sort_column='id', visible_columns=('note',))
    batch.after_selection = Selection(visible_columns=('note',))
    journal.write(data_for(source, batch.after, [batch], selection=batch.after_selection,
                           saved=initial)).result(timeout=5)
    state = read_checkpoint(journal.directory)
    assert state.edits.schema.columns[0].id == 1
    assert state.edits[(0, 0)] == 'keep my identity'
    assert state.history[0].before[(0, 1)] == 'keep my identity'
    assert state.history[0].before_selection.sort_column == 'id'
    assert state.edits.store.db.execute('SELECT DISTINCT col FROM patches').fetchall() == [(1,)]


def test_recovery_after_saved_rename_and_undo_uses_physical_base_snapshot(source, journal):
    batch = rename_batch()
    with TemporaryDirectory() as directory:
        from pathlib import Path

        (Path(directory) / 'source.csv').write_bytes(source.read_bytes())
        snapshot = type('Snapshot', (), {'name': directory})()
        source.write_text('id,заметка\n1,saved\n2,""\n', encoding='utf-8')
        data = data_for(source, batch.before, [batch], position=0, clean=1,
                        selection=batch.before_selection, saved=batch.after)
        journal.write(data, snapshot).result(timeout=5)
    state = read_checkpoint(journal.directory)
    assert state.position == 0 and state.clean == 1
    assert state.edits.schema.headers == ['id', 'note']
    assert state.saved.schema.headers == ['id', 'заметка']
    assert state.base.read_text(encoding='utf-8').startswith('id,note\n')


@pytest.mark.parametrize('bad', [
    'missing-base', 'wrong-base', 'logical-mismatch', 'missing-current-schema',
    'missing-history-schema', 'changed-original-id', 'missing-history-selection',
    'wrong-history-selection',
])
def test_corrupt_schema_manifest_is_rejected_and_preserved(source, journal, bad):
    batch = rename_batch()
    journal.write(data_for(source, batch.after, [batch], selection=batch.after_selection,
                           saved=batch.before)).result(timeout=5)
    path = journal.directory / 'state.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    if bad == 'missing-base':
        data.pop('base_headers')
    elif bad == 'wrong-base':
        data['base_headers'] = ['different', 'columns']
    elif bad == 'logical-mismatch':
        data['headers'] = ['id', 'wrong']
    elif bad == 'missing-current-schema':
        data['edits'].pop('schema')
    elif bad == 'missing-history-schema':
        data['history'][0]['before'].pop('schema')
    elif bad == 'changed-original-id':
        data['edits']['schema']['columns'][1]['source_index'] = 0
    elif bad == 'missing-history-selection':
        data['history'][0].pop('before_selection')
    else:
        data['history'][0]['after_selection']['pinned_columns'] = ['unknown']
    path.write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError):
        read_checkpoint(journal.directory)
    assert path.exists() and (journal.directory / data['store']).exists()


def test_checkpoint_rejects_mismatched_logical_headers(source):
    batch = rename_batch()
    with pytest.raises(ValueError, match='current document schema'):
        checkpoint_data(source, Selection(), CsvFormat(), file_revision(source), ['id', 'note'],
                        batch.after, [batch], 1, 0, NEW_ROW)


def test_legacy_v2_snapshots_remain_unbound_and_address_identically(source, journal):
    before = DiskEdits()
    after = before.updated([((0, 1), 'legacy')], cancel=Cancellation())
    journal.write(data_for(source, after, [DiskBatch(before, after, 1)])).result(timeout=5)
    state = read_checkpoint(journal.directory)
    assert state.edits.schema is None and state.edits[(0, 1)] == 'legacy'
    assert state.headers == state.base_headers == ['id', 'note']
    assert state.history[0].before_selection is None


def test_snapshot_identity_cannot_change_defaults_across_history(source, journal):
    base = DiskEdits().with_schema(DocumentSchema.initial(('id', 'note')))
    batch = base.schema_change('add', name='new', default='first', cancel=Cancellation())
    batch.before_selection = batch.after_selection = Selection()
    journal.write(data_for(source, batch.after, [batch], saved=base)).result(timeout=5)
    path = journal.directory / 'state.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    data['edits']['schema']['columns'][-1]['default'] = 'redirected'
    path.write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError, match='Conflicting stable column identity'):
        read_checkpoint(journal.directory)
    assert path.exists()


def test_checkpoint_rejects_history_from_another_document(source):
    edits = DiskEdits().with_schema(DocumentSchema.initial(('id', 'note')))
    foreign = DiskEdits()
    with pytest.raises(ValueError, match='another document'):
        data_for(source, edits, [DiskBatch(foreign, foreign, 1)])


def test_headerless_aliases_are_recovered_without_writing_a_csv_header(tmp_path, journal):
    source = tmp_path / 'headerless.csv'
    source.write_text('1,original\n2,""\n', encoding='utf-8')
    initial = DiskEdits().with_schema(DocumentSchema.initial(('column0', 'column1')))
    batch = initial.schema_change('rename', column=1, name='значение', cancel=Cancellation())
    batch.before_selection = Selection(pinned_columns=('column1',))
    batch.after_selection = Selection(pinned_columns=('значение',))
    data = checkpoint_data(
        source, batch.after_selection, CsvFormat(header=False), file_revision(source),
        ['column0', 'значение'], batch.after, [batch], 1, 0, NEW_ROW, saved=initial,
    )
    journal.write(data).result(timeout=5)
    state = read_checkpoint(journal.directory)
    assert state.headers == ['column0', 'значение']
    assert state.base_headers == ['column0', 'column1']
    assert not state.fmt.header and source.read_text(encoding='utf-8').startswith('1,original\n')

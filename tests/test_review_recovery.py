import json

import pytest

from csv_workbench.change_review import review_changes
from csv_workbench.core import NEW_ROW, Cancellation, CsvFormat, Selection, file_revision
from csv_workbench.edits import DiskBatch, DiskEdits
from csv_workbench.recovery import (
    RecoveryJournal,
    checkpoint_data,
    disk_recovery,
    read_checkpoint,
)


@pytest.fixture
def source(tmp_path):
    path = tmp_path / 'input.csv'
    path.write_text('id,note\n1,original\n2,""\n', encoding='utf-8')
    return path


@pytest.fixture
def journal(tmp_path):
    journal = RecoveryJournal(tmp_path / 'recovery')
    yield journal
    journal.close(discard=True).result(timeout=5)


def checkpoint(source, edits, history, *, position, clean, **kwargs):
    return checkpoint_data(
        source, Selection(), CsvFormat(), file_revision(source), ['id', 'note'],
        edits, history, position, clean, NEW_ROW, **kwargs,
    )


def test_saved_snapshot_survives_undo_branch_and_discarded_history(source, journal, monkeypatch):
    base = DiskEdits()
    saved = base.updated([((0, 1), 'saved'), ((1, 1), None)], cancel=Cancellation())
    # Undo the saved batch, then edit another cell: the saved history branch disappears.
    branch = base.updated([((0, 0), 'branch')], cancel=Cancellation())
    history = [DiskBatch(base, branch, 1)]
    data = checkpoint(source, branch, history, position=1, clean=-1, saved=saved)
    assert set(saved.versions).isdisjoint(branch.versions)
    assert data['saved'] == saved.descriptor()

    def unexpected(*_, **__):
        pytest.fail('Recovery snapshots must not materialize patches or history.')

    with monkeypatch.context() as patch:
        patch.setattr(DiskEdits, 'items', unexpected)
        patch.setattr(DiskBatch, '__iter__', unexpected)
        journal.write(data).result(timeout=5)
        state = read_checkpoint(journal.directory)
    assert state.clean == -1 and state.position == 1 and len(state.history) == 1
    assert state.edits[(0, 0)] == 'branch' and (0, 1) not in state.edits
    assert state.saved[(0, 1)] == 'saved' and state.saved[(1, 1)] is None
    assert state.saved.store is state.edits.store
    assert all(state.saved != snapshot for snapshot in (state.history[0].before, state.history[0].after))
    for version in saved.versions:
        assert state.edits.store.db.execute('SELECT 1 FROM versions WHERE id=?', (version,)).fetchone()
    plan = review_changes(source, ('id', 'note'), state.saved, state.edits)
    try:
        assert [(entry.row_id, entry.column, entry.before, entry.after) for entry in plan.page()] == [
            (0, 0, '1', 'branch'), (0, 1, 'saved', 'original'), (1, 1, None, ''),
        ]
    finally:
        plan.close()
    # The recovered baseline can itself be checkpointed again without rebuilding old history.
    journal.write(checkpoint(source, state.edits, state.history, position=1,
                             clean=-1, saved=state.saved)).result(timeout=5)
    assert read_checkpoint(journal.directory).saved[(0, 1)] == 'saved'


@pytest.mark.parametrize('clean', [-1, 0, 1, 2])
def test_old_v2_derives_saved_snapshot_only_when_clean_history_is_available(source, journal, clean):
    base = DiskEdits().updated([((0, 1), 'baseline')], cancel=Cancellation())
    first = base.updated([((0, 1), 'first')], cancel=Cancellation())
    second = first.updated([((0, 1), 'second')], cancel=Cancellation())
    history = [DiskBatch(base, first, 1), DiskBatch(first, second, 1)]
    data = checkpoint(source, first, history, position=1, clean=clean)
    assert data['version'] == 2 and 'saved' not in data
    journal.write(data).result(timeout=5)
    state = read_checkpoint(journal.directory)
    assert state.edits[(0, 1)] == 'first' and state.clean == clean
    if clean < 0:
        assert state.saved is None
    else:
        assert state.saved[(0, 1)] == ('baseline', 'first', 'second')[clean]
        assert state.saved.store is state.edits.store


def test_old_v2_without_history_has_an_empty_saved_baseline(source, journal):
    edits = DiskEdits()
    journal.write(checkpoint(source, edits, [], position=0, clean=0)).result(timeout=5)
    state = read_checkpoint(journal.directory)
    assert isinstance(state.saved, DiskEdits) and not state.saved
    assert state.saved.store is state.edits.store


@pytest.mark.parametrize('invalid', [
    None, [], 'bad', {}, {'versions': [], 'count': 1},
    {'versions': [True], 'count': 1}, {'versions': [0], 'count': 1},
    {'versions': [1, 1], 'count': 1}, {'versions': [2, 1], 'count': 1},
    {'versions': [999], 'count': 1}, {'versions': [], 'count': False},
    {'versions': [], 'count': -1},
])
def test_invalid_saved_descriptor_is_rejected_without_removing_checkpoint(source, journal, invalid):
    base = DiskEdits()
    edits = base.updated([((0, 1), 'changed')], cancel=Cancellation())
    journal.write(checkpoint(source, edits, [DiskBatch(base, edits, 1)],
                             position=1, clean=0, saved=base)).result(timeout=5)
    path = journal.directory / 'state.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    path.write_text(json.dumps({**data, 'saved': invalid}), encoding='utf-8')
    with pytest.raises(ValueError):
        read_checkpoint(journal.directory)
    assert path.exists() and (journal.directory / data['store']).exists()


def test_checkpoint_rejects_saved_snapshot_from_another_document(source):
    with pytest.raises(ValueError, match='another document'):
        checkpoint(source, DiskEdits(), [], position=0, clean=0, saved=DiskEdits())


@pytest.mark.parametrize('clean', [-1, 0, 1, 2])
def test_v1_migration_derives_saved_snapshot_including_redo_history(source, journal, clean):
    history = [[((0, 1), 'original', 'saved')], [((0, 1), 'saved', 'latest')]]
    data = checkpoint(source, {(0, 1): 'saved'}, history, position=1, clean=clean)
    assert data['version'] == 1 and 'saved' not in data
    journal.write(data).result(timeout=5)
    state = read_checkpoint(journal.directory)
    assert state.saved is None
    disk_recovery(state, Cancellation())
    assert isinstance(state.edits, DiskEdits) and state.edits[(0, 1)] == 'saved'
    assert all(isinstance(batch, DiskBatch) for batch in state.history)
    if clean < 0:
        assert state.saved is None
    else:
        assert state.saved[(0, 1)] == ('original', 'saved', 'latest')[clean]
        assert state.saved.store is state.edits.store
    migrated_saved = state.saved
    disk_recovery(state, Cancellation())
    assert state.saved is migrated_saved

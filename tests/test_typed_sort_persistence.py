import json

import pytest

from csv_workbench.core import NEW_ROW, Cancellation, CsvFormat, Selection, file_revision
from csv_workbench.recovery import RecoveryJournal, checkpoint_data, read_checkpoint
from csv_workbench.reload import prepare_reload
from csv_workbench.session import (
    load_session,
    load_workspace_session,
    save_session,
    save_workspace_session,
)


def test_typed_sort_session_workspace_and_legacy_round_trip(tmp_path):
    first, second = tmp_path / 'first.csv', tmp_path / 'second.tsv'
    view = Selection(
        filters=(('bucket', 'keep'),), sort_column='amount', descending=True,
        extra_sort=(('date', False),), pinned_columns=('id',),
        column_types=(('amount', 'text', True),),
        sort_types=(('amount', 'number'), ('date', 'date'), ('inactive', 'integer')),
    )
    session = tmp_path / 'view.csvsession'
    save_session(session, first, view)
    assert load_session(session) == (first.resolve(), view, CsvFormat())
    assert load_session(session)[1].column_types == (('amount', 'text', True),)

    workspace = tmp_path / 'workspace.csvsession'
    other = Selection(sort_column='flag', sort_types=(('flag', 'boolean'),))
    tabs = [(second, other, CsvFormat('\t')), (first, view, CsvFormat())]
    save_workspace_session(workspace, tabs, 1)
    assert load_workspace_session(workspace) == (
        [(path.resolve(), selection, fmt) for path, selection, fmt in tabs], 1,
    )

    data = json.loads(session.read_text())
    data['selection'].pop('sort_types')
    session.write_text(json.dumps(data))
    assert load_session(session)[1].sort_types == ()
    assert load_session(session)[1].sort_column == 'amount'


@pytest.mark.parametrize('invalid', [
    None, 'integer', [['id', 'money']], [['', 'integer']],
    [['id', 'integer'], ['id', 'date']], [['id']], [[42, 'integer']],
])
def test_sessions_reject_corrupt_sort_preferences(tmp_path, invalid):
    session = tmp_path / 'view.csvsession'
    save_session(session, tmp_path / 'source.csv', Selection())
    data = json.loads(session.read_text())
    data['selection']['sort_types'] = invalid
    session.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='[Ss]ort'):
        load_session(session)


def test_recovery_retains_typed_sort_and_edits_and_rejects_bad_types(tmp_path):
    source = tmp_path / 'source.csv'
    source.write_text('id,amount\n0,10\n1,2\n')
    selection = Selection(sort_column='amount', pinned_columns=('id',),
                          sort_types=(('amount', 'integer'),))
    data = checkpoint_data(
        source, selection, CsvFormat(), file_revision(source), ['id', 'amount'],
        {(0, 1): '-3'}, [[((0, 1), '10', '-3')]], 1, 0, NEW_ROW,
    )
    journal = RecoveryJournal(tmp_path / 'recovery')
    try:
        journal.write(data).result(timeout=5)
        state = read_checkpoint(journal.directory)
        assert state.selection == selection
        assert state.selection.pinned_columns == ('id',)
        assert state.edits == {(0, 1): '-3'}
        checkpoint = journal.directory / 'state.json'
        legacy = json.loads(checkpoint.read_text())
        legacy['selection'].pop('sort_types')
        checkpoint.write_text(json.dumps(legacy))
        assert read_checkpoint(journal.directory).selection.sort_types == ()
        legacy['selection']['sort_types'] = [['amount', 'unsupported']]
        checkpoint.write_text(json.dumps(legacy))
        with pytest.raises(ValueError, match='[Ss]ort'):
            read_checkpoint(journal.directory)
        assert checkpoint.exists()
    finally:
        journal.close(discard=True).result(timeout=5)


def test_reload_keeps_typed_order_and_rejects_removed_inactive_sort_column(tmp_path):
    source = tmp_path / 'source.csv'
    source.write_text('id,amount\n0,10\n1,2\n2,1\n')
    selection = Selection(sort_column='amount', pinned_columns=('id',),
                          sort_types=(('amount', 'integer'),))
    _, page, result, _ = prepare_reload(source, selection, CsvFormat(), cancel=Cancellation())
    try:
        assert page[1] == [(2, '2', '1'), (1, '1', '2'), (0, '0', '10')]
    finally:
        result.scratch.cleanup()
    source.write_text('id\n0\n')
    with pytest.raises(ValueError, match='current view are missing: amount'):
        prepare_reload(source, Selection(sort_types=(('amount', 'integer'),)),
                       CsvFormat(), cancel=Cancellation())

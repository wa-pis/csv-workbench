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


def test_operator_conditions_round_trip_with_workspace_and_legacy_sessions(tmp_path):
    source, other = tmp_path / 'source.csv', tmp_path / 'other.tsv'
    selection = Selection(
        filters=(('bucket', 'keep'),), exact_filters=(('flag', 'equals', 'yes'),),
        value_filters=(('id', ('1', '2')),), sort_column='amount', descending=True,
        extra_sort=(('day', False),), visible_columns=('id', 'amount'),
        column_order=('amount', 'id', 'day', 'flag', 'bucket'), pinned_columns=('id',),
        column_types=(('amount', 'text', True),), sort_types=(('amount', 'number'),),
        operator_filters=(('amount', 'between', 'number', '1.5', '20'),
                          ('day', 'gte', 'date', '2026-01-01', None),
                          ('flag', 'is_not_null', 'boolean', None, None)),
    )
    path = tmp_path / 'view.csvsession'
    save_session(path, source, selection)
    restored = load_session(path)
    assert restored == (source.resolve(), selection, CsvFormat())
    assert restored[1].pinned_columns == ('id',)
    assert restored[1].column_types == selection.column_types

    workspace = tmp_path / 'workspace.csvsession'
    second = Selection(operator_filters=(('value', 'is_empty', 'text', None, None),))
    tabs = [(other, second, CsvFormat('\t')), (source, selection, CsvFormat())]
    save_workspace_session(workspace, tabs, 1)
    assert load_workspace_session(workspace) == (
        [(file.resolve(), view, fmt) for file, view, fmt in tabs], 1,
    )
    data = json.loads(path.read_text())
    data['selection'].pop('operator_filters')
    path.write_text(json.dumps(data))
    restored = load_session(path)[1]
    assert restored.operator_filters == ()
    assert restored.filters == selection.filters
    assert restored.sort_types == selection.sort_types


@pytest.mark.parametrize('workspace', [False, True])
@pytest.mark.parametrize('invalid', [
    None, 'integer', [['amount', 'gt', 'money', '2', None]],
    [['amount', 'gt', 'integer', 'not a number', None]],
    [['amount', 'between', 'integer', '5', '2']],
    [['day', 'between', 'date', '2026-01-02', 'bad date']],
    [['amount', 'is_null', 'number', '2', None]],
    [['amount', 'contains', 'integer', '2', None]], [['amount']],
])
def test_sessions_reject_invalid_operator_conditions(tmp_path, workspace, invalid):
    path, source = tmp_path / 'view.csvsession', tmp_path / 'source.csv'
    if workspace:
        save_workspace_session(path, [(source, Selection(), CsvFormat())], 0)
    else:
        save_session(path, source, Selection())
    data = json.loads(path.read_text())
    target = data['tabs'][0] if workspace else data
    target['selection']['operator_filters'] = invalid
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        (load_workspace_session if workspace else load_session)(path)


def test_recovery_keeps_operator_conditions_edits_and_legacy_compatibility(tmp_path):
    source = tmp_path / 'source.csv'
    source.write_text('id,amount\n0,10\n1,2\n')
    selection = Selection(
        sort_column='amount', pinned_columns=('id',), sort_types=(('amount', 'number'),),
        operator_filters=(('amount', 'gt', 'integer', '5', None),),
    )
    data = checkpoint_data(
        source, selection, CsvFormat(), file_revision(source), ['id', 'amount'],
        {(1, 1): '12'}, [[((1, 1), '2', '12')]], 1, 0, NEW_ROW,
    )
    journal = RecoveryJournal(tmp_path / 'recovery')
    try:
        journal.write(data).result(timeout=5)
        recovered = read_checkpoint(journal.directory)
        assert recovered.selection == selection
        assert recovered.selection.pinned_columns == ('id',)
        assert recovered.edits == {(1, 1): '12'}
        checkpoint = journal.directory / 'state.json'
        saved = json.loads(checkpoint.read_text())
        saved['selection'].pop('operator_filters')
        checkpoint.write_text(json.dumps(saved))
        assert read_checkpoint(journal.directory).selection.operator_filters == ()
        saved['selection']['operator_filters'] = [['amount', 'between', 'integer', '12', '1']]
        checkpoint.write_text(json.dumps(saved))
        with pytest.raises(ValueError):
            read_checkpoint(journal.directory)
        assert checkpoint.exists()
    finally:
        journal.close(discard=True).result(timeout=5)


def test_reload_keeps_typed_conditions_and_validates_all_referenced_columns(tmp_path):
    source = tmp_path / 'source.csv'
    source.write_text('id,amount,bucket\n0,10,keep\n1,2,keep\n2,20,hide\n3,12,keep\n')
    selection = Selection(
        filters=(('bucket', 'keep'),), sort_column='amount', pinned_columns=('id',),
        sort_types=(('amount', 'integer'),),
        operator_filters=(('amount', 'between', 'integer', '5', '15'),),
    )
    _, page, result, headers = prepare_reload(source, selection, CsvFormat(), cancel=Cancellation())
    try:
        assert headers == ['id', 'amount', 'bucket']
        assert page[1] == [(0, '0', '10', 'keep'), (3, '3', '12', 'keep')]
    finally:
        result.scratch.cleanup()

    source.write_text('id\n0\n')
    with pytest.raises(ValueError, match='current view are missing: amount'):
        prepare_reload(source, Selection(operator_filters=(('amount', 'is_null', 'text', None, None),)),
                       CsvFormat(), cancel=Cancellation())

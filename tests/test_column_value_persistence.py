import json
from dataclasses import replace

import pytest

from csv_workbench.core import NEW_ROW, Cancellation, CsvFormat, Selection, file_revision
from csv_workbench.edits import DiskBatch, DiskEdits
from csv_workbench.recovery import RecoveryJournal, checkpoint_data, disk_recovery, read_checkpoint
from csv_workbench.session import (
    load_session,
    load_workspace_session,
    save_session,
    save_workspace_session,
)

VALUE_FILTERS = (("status", (None, "", "NULL", "готово")), ("id", ()))


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "input.csv"
    path.write_text('id,status,note\n001,готово,old\n', encoding="utf-8")
    return path


@pytest.fixture
def selection():
    return Selection(
        filters=(("note", "old"),), match_any=True, pinned_columns=("id",),
        column_types=(("note", "text", True),), value_filters=VALUE_FILTERS,
    )


def test_v1_session_preserves_null_empty_unicode_and_empty_group(tmp_path, source, selection):
    path = tmp_path / "view.csvsession"
    save_session(path, source, selection)
    encoded = json.loads(path.read_text(encoding="utf-8"))["selection"]["value_filters"]
    assert encoded == [["status", [None, "", "NULL", "готово"]], ["id", []]]
    assert load_session(path) == (source.resolve(), selection, CsvFormat())


def test_workspace_keeps_independent_value_filters_order_and_active_tab(tmp_path, source, selection):
    path = tmp_path / "workspace.csvsession"
    other = tmp_path / "other.tsv"
    other_selection = Selection(value_filters=(("status", ("other",)),))
    tabs = [(source, selection, CsvFormat()), (other, other_selection, CsvFormat("\t", False))]
    save_workspace_session(path, tabs, 1)
    assert load_workspace_session(path) == (tabs, 1)


@pytest.mark.parametrize("workspace", [False, True])
def test_legacy_sessions_without_value_filters_are_unrestricted(tmp_path, source, selection, workspace):
    path = tmp_path / "legacy.csvsession"
    if workspace:
        save_workspace_session(path, [(source, selection, CsvFormat())], 0)
    else:
        save_session(path, source, selection)
    data = json.loads(path.read_text(encoding="utf-8"))
    tab = data["tabs"][0] if workspace else data
    tab["selection"].pop("value_filters")
    path.write_text(json.dumps(data), encoding="utf-8")
    tabs, active = load_workspace_session(path)
    assert (tabs, active) == ([(source, replace(selection, value_filters=()), CsvFormat())], 0)
    if not workspace:
        assert load_session(path)[1].value_filters == ()


@pytest.mark.parametrize("invalid", [
    None, True, {}, "status", [None], [["status"]], [["status", [], "extra"]],
    [[True, ["ready"]]], [["status", None]], [["status", "ready"]],
    [["status", [True]]], [["status", [1]]], [["status", [{}]]],
    [["status", []], ["status", ["ready"]]],
    [["status", [None, None]]], [["status", ["", ""]]],
])
@pytest.mark.parametrize("workspace", [False, True])
def test_session_rejects_malformed_value_filters(tmp_path, source, invalid, workspace):
    path = tmp_path / "invalid.csvsession"
    if workspace:
        save_workspace_session(path, [(source, Selection(), CsvFormat())], 0)
    else:
        save_session(path, source, Selection())
    data = json.loads(path.read_text(encoding="utf-8"))
    tab = data["tabs"][0] if workspace else data
    tab["selection"]["value_filters"] = invalid
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="session value filter"):
        load_workspace_session(path) if workspace else load_session(path)


def recovery_data(source, selection, disk):
    changes = [((0, 2), "old", "новое")]
    if disk:
        before = DiskEdits()
        edits = before.updated([((0, 2), "новое")], cancel=Cancellation())
        history = [DiskBatch(before, edits, 1)]
    else:
        edits, history = {(0, 2): "новое"}, [changes]
    return checkpoint_data(
        source, selection, CsvFormat(), file_revision(source), ["id", "status", "note"],
        edits, history, 1, 0, NEW_ROW,
    )


@pytest.mark.parametrize("disk", [False, True])
def test_recovery_keeps_value_filters_with_edits_and_history(tmp_path, source, selection, disk):
    original = source.read_bytes()
    journal = RecoveryJournal(tmp_path / "recovery")
    try:
        journal.write(recovery_data(source, selection, disk)).result(timeout=5)
        state = read_checkpoint(journal.directory)
        assert state.selection == selection
        assert state.edits[(0, 2)] == "новое"
        assert state.position == 1 and state.clean == 0 and len(state.history) == 1
        disk_recovery(state, Cancellation())
        assert state.selection.value_filters == VALUE_FILTERS
        assert source.read_bytes() == original
    finally:
        journal.close(discard=True).result(timeout=5)


@pytest.mark.parametrize("disk", [False, True])
@pytest.mark.parametrize("legacy", [False, True])
def test_recovery_uses_same_value_filter_validation(tmp_path, source, selection, disk, legacy):
    original = source.read_bytes()
    journal = RecoveryJournal(tmp_path / "recovery")
    try:
        journal.write(recovery_data(source, selection, disk)).result(timeout=5)
        path = journal.directory / "state.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        if legacy:
            data["selection"].pop("value_filters")
        else:
            data["selection"]["value_filters"] = [["status", [False]]]
        path.write_text(json.dumps(data), encoding="utf-8")
        checkpoint = path.read_bytes()
        if legacy:
            assert read_checkpoint(journal.directory).selection.value_filters == ()
        else:
            with pytest.raises(ValueError, match="session value filter"):
                read_checkpoint(journal.directory)
        assert path.read_bytes() == checkpoint
        assert source.read_bytes() == original
    finally:
        journal.close(discard=True).result(timeout=5)

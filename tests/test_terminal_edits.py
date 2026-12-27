"""Qt-free terminal editing against stable source identities and disk history."""

import csv
import os
from concurrent.futures import CancelledError
from dataclasses import replace
from pathlib import Path

import pytest

from csv_workbench.core import Cancellation, CsvFormat, Selection, file_revision
from csv_workbench.terminal_edits import (
    EditHistory,
    prepare_clear,
    prepare_edit,
    prepare_fill,
    prepare_history,
    save_document,
)
from csv_workbench.terminal_model import (
    SourceChangedError,
    export_selection,
    find_in_document,
    load_page,
    load_view_page,
    open_document,
    prepare_distinct,
    prepare_view,
)

_FORMAT = CsvFormat()


def source(tmp_path, rows=None, *, fmt=_FORMAT, headers=("id", "value", "bucket")):
    path = tmp_path / "source.csv"
    rows = rows if rows is not None else [("0001", "old", "keep"), ("0002", "last", "skip")]
    with path.open("w", encoding=fmt.encoding or "utf-8", newline="") as handle:
        writer = csv.writer(
            handle,
            delimiter=fmt.delimiter,
            quotechar=fmt.quote,
            quoting=csv.QUOTE_NOTNULL,
            lineterminator="\r\n",
        )
        if fmt.header:
            writer.writerow(headers)
        writer.writerows(rows)
    document, _ = open_document(path, fmt)
    return EditHistory(document)


def test_sorted_filtered_range_uses_source_ids_after_first_page_and_hidden_keys(tmp_path):
    rows = [(f"{i:04}", f"v{i}", "keep" if i % 2 == 0 else "skip") for i in range(1001)]
    history = source(tmp_path, rows)
    before = history.document.path.read_bytes()
    selection = Selection(
        filters=(("bucket", "KEEP"),),
        sort_column="id",
        descending=True,
        visible_columns=("id", "value"),
    )
    view, _ = prepare_view(history.document, selection)
    changed = prepare_edit(history, selection, (205, 1), (("а",), ("б",), ("в",)), view=view)
    try:
        assert changed.changed == 3 and changed.history.dirty
        assert changed.history.position == 1 and changed.history.can_undo
        assert changed.view.columns == ("id", "value")
        assert changed.view.total == 501
        page = load_view_page(changed.view, 205)
        assert page.rows[:3] == (("0590", "а"), ("0588", "б"), ("0586", "в"))
        assert changed.history.document.edits[(590, 1)] == "а"
        assert history.document.edits is None and not history.dirty
        assert history.document.path.read_bytes() == before
        old_page = load_view_page(view, 205)
        assert old_page.rows[0] == ("0590", "v590")
        undone = prepare_history(changed.history, selection, -1)
        try:
            assert not undone.history.dirty and undone.history.can_redo
            assert load_view_page(undone.view, 205).rows[0] == ("0590", "v590")
            redone = prepare_history(undone.history, selection, 1)
            try:
                assert redone.history.dirty
                assert load_view_page(redone.view, 205).rows[0] == ("0590", "а")
            finally:
                redone.close()
        finally:
            undone.close()
    finally:
        changed.close()
        view.close()


def test_edit_immediately_refilters_and_sorting_reorders_without_mutating_previous_view(tmp_path):
    history = source(tmp_path, [("01", "b", "keep"), ("02", "a", "keep")])
    selection = Selection(filters=(("bucket", "keep"),), sort_column="value")
    view, _ = prepare_view(history.document, selection)
    moved = prepare_edit(history, selection, (0, 1), (("z",),), view=view)
    removed = None
    try:
        assert moved.page.rows == (("01", "b", "keep"), ("02", "z", "keep"))
        assert moved.history.document.edits[(1, 1)] == "z"
        removed = prepare_edit(moved.history, selection, (1, 2), (("skip",),), view=moved.view)
        assert removed.view.total == 1
        assert removed.page.rows == (("01", "b", "keep"),)
        assert moved.view.total == 2 and view.total == 2
        assert load_view_page(view, 0).rows[0] == ("02", "a", "keep")
    finally:
        if removed:
            removed.close()
        moved.close()
        view.close()


@pytest.mark.parametrize("width", [3, 2050])
def test_wide_and_reserved_source_identity_columns_are_not_confused_with_visible_values(
    tmp_path, width
):
    headers = ["__csv_source_row", "__csv_source_row_", *(f"c{i}" for i in range(2, width))]
    history = source(
        tmp_path,
        [[f"r{row}c{column}" for column in range(width)] for row in range(3)],
        headers=headers,
    )
    selection = Selection(sort_column=headers[0], descending=True, visible_columns=(headers[-1],))
    view, _ = prepare_view(history.document, selection)
    changed = prepare_edit(history, selection, (1, 0), (("ёж\n\t[red]",),), view=view)
    try:
        assert changed.page.rows == ((f"r2c{width - 1}",), ("ёж\n\t[red]",), (f"r0c{width - 1}",))
        assert changed.history.document.edits[(1, width - 1)] == "ёж\n\t[red]"
        assert load_page(changed.history.document, 1, width - 1).rows[0] == ("ёж\n\t[red]",)
    finally:
        changed.close()
        view.close()


def test_search_unique_and_export_use_edited_snapshot_and_preserve_null_empty(tmp_path):
    history = source(
        tmp_path, [("01", "old", "keep"), ("02", "old", "keep"), ("03", "NULL", "keep")]
    )
    selection = Selection(visible_columns=("value",))
    changed = prepare_edit(history, selection, (0, 0), ((None,), ("",)))
    distinct = None
    try:
        document = changed.history.document
        assert changed.page.rows == ((None,), ("",), ("NULL",))
        assert find_in_document(document, selection, "NULL", (-1, -1), view=changed.view) == (2, 0)
        distinct, page = prepare_distinct(document, selection, "value", view=changed.view)
        assert page.rows == (("", 1), ("NULL", 1), (None, 1))
        destination = tmp_path / "export.tsv"
        assert (
            export_selection(document, selection, destination, CsvFormat("\t"), view=changed.view)
            == 3
        )
        exported, page = open_document(destination, CsvFormat("\t"))
        assert exported.columns == ("value",)
        assert page.rows == ((None,), ("",), ("NULL",))
    finally:
        if distinct:
            distinct.close()
        changed.close()


def test_virtual_fill_and_clear_beyond_buffer_are_each_one_undo_without_matrix(tmp_path):
    history = source(tmp_path, [(f"{i:04}", "old", "keep") for i in range(1201)])
    selection = Selection(visible_columns=("value", "bucket"))
    filled = prepare_fill(history, selection, (201, 0), (1200, 1), "")
    cleared = undone = None
    try:
        assert filled.changed == 2000 and filled.history.position == 1
        assert len(filled.history.document.edits) == 2000
        assert filled.history.document.edits[(1200, 2)] == ""
        assert load_view_page(filled.view, 1200).rows == (("", ""),)
        cleared = prepare_clear(filled.history, selection, (1000, 0), (1200, 1), view=filled.view)
        assert cleared.changed == 402 and cleared.history.position == 2
        assert load_view_page(cleared.view, 1200).rows == ((None, None),)
        undone = prepare_history(cleared.history, selection, -1)
        assert undone.history.position == 1
        assert load_view_page(undone.view, 1200).rows == (("", ""),)
    finally:
        for result in (undone, cleared, filled):
            if result:
                result.close()


def test_noop_preserves_history_redo_and_clean_point(tmp_path):
    history = source(tmp_path)
    edited = prepare_edit(history, Selection(), (0, 1), (("new",),))
    undone = prepare_history(edited.history, Selection(), -1)
    noop = prepare_edit(undone.history, Selection(), (0, 1), (("old",),))
    try:
        assert noop.changed == 0
        assert noop.history is undone.history
        assert noop.history.position == 0 and not noop.history.dirty and noop.history.can_redo
    finally:
        for result in (noop, undone, edited):
            result.close()


@pytest.mark.parametrize("save_as", [False, True])
def test_save_writes_all_source_rows_columns_ignores_filter_and_keeps_undo_after_save(
    tmp_path, save_as
):
    history = source(
        tmp_path, [(f"{i:04}", f"v{i}", "keep" if i % 2 else "skip") for i in range(501)]
    )
    original = history.document.path.read_bytes()
    selection = Selection(
        filters=(("bucket", "keep"),), sort_column="id", descending=True, visible_columns=("value",)
    )
    edited = prepare_edit(history, selection, (100, 0), (("NEW",),))
    target = tmp_path / "saved.csv" if save_as else None
    saved = save_document(edited.history, selection, target)
    undone = redone = None
    try:
        assert saved.committed and not saved.history.dirty
        assert saved.history.can_undo and saved.history.document.base is not None
        assert saved.history.document.path == (target or history.document.path)
        assert file_revision(saved.history.document.path) == saved.history.document.revision
        disk_doc, disk_page = open_document(saved.history.document.path, CsvFormat())
        assert disk_doc.columns == ("id", "value", "bucket")
        assert len(disk_page.rows) == 200
        assert load_page(disk_doc, 299).rows[0] == ("0299", "NEW", "keep")
        assert load_page(disk_doc, 500).rows == (("0500", "v500", "skip"),)
        assert saved.view.total == 250 and saved.view.columns == ("value",)
        assert load_view_page(saved.view, 100).rows[0] == ("NEW",)
        if save_as:
            assert history.document.path.read_bytes() == original
        undone = prepare_history(saved.history, selection, -1)
        assert undone.history.dirty
        assert load_view_page(undone.view, 100).rows[0] == ("v299",)
        redone = prepare_history(undone.history, selection, 1)
        assert not redone.history.dirty
        assert load_view_page(redone.view, 100).rows[0] == ("NEW",)
        assert load_page(disk_doc, 299).rows[0][1] == "NEW"  # Undo did not silently save.
    finally:
        for result in (redone, undone, saved, edited):
            if result:
                result.close()


def test_undo_save_again_and_branch_after_save_keep_original_base_and_dirty_point(tmp_path):
    history = source(tmp_path)
    one = prepare_edit(history, Selection(), (0, 1), (("one",),))
    two = prepare_edit(one.history, Selection(), (1, 1), (("two",),))
    saved = save_document(two.history, Selection())
    undone = prepare_history(saved.history, Selection(), -1)
    branch = prepare_edit(undone.history, Selection(), (0, 1), (("branch",),))
    saved_again = save_document(branch.history, Selection())
    original = prepare_history(
        prepare_history(saved_again.history, Selection(), -1).history, Selection(), -1
    )
    try:
        assert branch.history.clean_position == -1 and branch.history.dirty
        assert not branch.history.can_redo
        assert saved_again.history.document.base is saved.history.document.base
        assert not saved_again.history.dirty
        assert original.page.rows == (("0001", "old", "keep"), ("0002", "last", "skip"))
        disk_doc, disk_page = open_document(saved_again.history.document.path, CsvFormat())
        assert disk_page.rows == (("0001", "branch", "keep"), ("0002", "last", "skip"))
        assert disk_doc.revision == saved_again.history.document.revision
    finally:
        for result in (original, saved_again, branch, undone, saved, two, one):
            result.close()


@pytest.mark.parametrize(
    "fmt", [CsvFormat(";", False, "cp1251", "^"), CsvFormat("\t", True, "utf-16", "'")]
)
def test_save_as_preserves_explicit_format_encoding_quotes_and_header_setting(tmp_path, fmt):
    history = source(tmp_path, [("0001", "ёж", "keep"), ("0002", "", None)], fmt=fmt)
    value_column = history.document.columns[1]
    changed = prepare_edit(
        history, Selection(visible_columns=(value_column,)), (0, 0), (("чай\n^\t'",),)
    )
    saved = save_document(
        changed.history, Selection(visible_columns=(value_column,)), tmp_path / "saved.tsv"
    )
    try:
        assert saved.history.document.fmt == fmt
        document, page = open_document(saved.history.document.path, fmt)
        assert document.columns == history.document.columns
        assert page.rows == (("0001", "чай\n^\t'", "keep"), ("0002", "", None))
    finally:
        saved.close()
        changed.close()


@pytest.mark.parametrize("operation", ["edit", "fill", "undo", "save"])
def test_external_source_change_blocks_mutations_and_preserves_history(tmp_path, operation):
    history = source(tmp_path)
    changed = prepare_edit(history, Selection(), (0, 1), (("unsaved",),))
    changed.history.document.path.write_text("id,value,bucket\nexternal,change,keep\n")
    calls = {
        "edit": lambda: prepare_edit(changed.history, Selection(), (0, 1), (("new",),)),
        "fill": lambda: prepare_fill(changed.history, Selection(), (0, 0), (0, 1), None),
        "undo": lambda: prepare_history(changed.history, Selection(), -1),
        "save": lambda: save_document(changed.history, Selection()),
    }
    try:
        with pytest.raises(SourceChangedError):
            calls[operation]()
        assert changed.history.dirty and changed.history.document.edits[(0, 1)] == "unsaved"
        assert changed.history.document.path.read_text().startswith("id,value,bucket\nexternal")
    finally:
        changed.close()


@pytest.mark.parametrize(
    "values,start",
    [
        ([], (0, 0)),
        ([["x"], ["x", "y"]], (0, 0)),
        ([[1]], (0, 0)),
        ([["x"]], (-1, 0)),
        ([["x"]], (0, 3)),
        ([["x"]], (2, 0)),
        ([["x"]], (False, 0)),
    ],
)
def test_invalid_rectangles_do_not_mutate_source_or_history(tmp_path, values, start):
    history = source(tmp_path)
    before = history.document.path.read_bytes()
    with pytest.raises(ValueError):
        prepare_edit(history, Selection(), start, values)
    assert history.document.edits is None and not history.dirty
    assert history.document.path.read_bytes() == before


@pytest.mark.parametrize("operation", ["edit", "fill", "save"])
def test_pre_cancelled_operation_leaves_files_and_history_unchanged(tmp_path, operation):
    history = source(tmp_path)
    token = Cancellation()
    token.cancel()
    before = history.document.path.read_bytes()
    calls = {
        "edit": lambda: prepare_edit(history, Selection(), (0, 1), (("new",),), token),
        "fill": lambda: prepare_fill(history, Selection(), (0, 0), (1, 1), None, token),
        "save": lambda: save_document(history, Selection(), cancel=token),
    }
    with pytest.raises(CancelledError):
        calls[operation]()
    assert history.document.path.read_bytes() == before and not history.dirty


@pytest.mark.parametrize("failure", ["cancel", "revision", "view"])
def test_failure_after_disk_edit_generation_does_not_publish_history(
    tmp_path, monkeypatch, failure
):
    from csv_workbench import terminal_edits as editing

    history = source(tmp_path)
    token = Cancellation()
    original = editing.prepare_view
    directories = []

    def failed(*args, **kwargs):
        if failure == "view":
            raise OSError("view failed")
        result = original(*args, **kwargs)
        directories.append(result[0].result.path.parent)
        if failure == "cancel":
            token.cancel()
        else:
            history.document.path.write_text("id,value,bucket\nexternal,changed,keep\n")
        return result

    monkeypatch.setattr(editing, "prepare_view", failed)
    with pytest.raises(
        {"cancel": CancelledError, "revision": SourceChangedError, "view": OSError}[failure]
    ):
        prepare_edit(history, Selection(), (0, 1), (("new",),), token)
    assert history.document.edits is None and history.position == 0
    assert all(not directory.exists() for directory in directories)


def test_save_as_confirmation_alias_protection_and_export_original_base_protection(tmp_path):
    history = source(tmp_path)
    alias = tmp_path / "alias.csv"
    os.link(history.document.path, alias)
    history = EditHistory(replace(history.document, revision=file_revision(history.document.path)))
    changed = prepare_edit(history, Selection(), (0, 1), (("saved",),))
    target = tmp_path / "existing.csv"
    target.write_bytes(b"old bytes")
    try:
        with pytest.raises(FileExistsError):
            save_document(changed.history, Selection(), target)
        assert target.read_bytes() == b"old bytes"
        with pytest.raises(ValueError, match="source"):
            save_document(changed.history, Selection(), history.document.path, overwrite=True)
        with pytest.raises(ValueError, match="source"):
            save_document(changed.history, Selection(), alias, overwrite=True)
        saved = save_document(changed.history, Selection(), target, overwrite=True)
        try:
            assert saved.history.document.path == target
            assert open_document(target, CsvFormat())[1].rows[0][1] == "saved"
            base = saved.history.document.source
            before = base.read_bytes()
            with pytest.raises(ValueError):
                save_document(saved.history, Selection(), base, overwrite=True)
            with pytest.raises(ValueError):
                export_selection(saved.history.document, Selection(), base, overwrite=True)
            assert base.read_bytes() == before
        finally:
            saved.close()
    finally:
        changed.close()


@pytest.mark.parametrize("failure", ["cancel", "encoding", "target-race", "source-race"])
def test_save_before_publication_failure_preserves_destination_and_dirty_history(
    tmp_path, monkeypatch, failure
):
    from csv_workbench import terminal_edits as editing

    fmt = CsvFormat(encoding="cp1251") if failure == "encoding" else CsvFormat()
    history = source(tmp_path, fmt=fmt)
    changed = prepare_edit(
        history, Selection(), (0, 1), (("🙂" if failure == "encoding" else "new",),)
    )
    token = Cancellation()
    target = tmp_path / "target.csv"
    target.write_bytes(b"existing target")
    original = editing.prepare_view

    def late(*args, **kwargs):
        result = original(*args, **kwargs)
        if failure == "cancel":
            token.cancel()
        elif failure == "target-race":
            target.write_bytes(b"external target")
        elif failure == "source-race":
            history.document.path.write_text("id,value,bucket\nexternal,source,keep\n")
        return result

    monkeypatch.setattr(editing, "prepare_view", late)
    try:
        error = {
            "cancel": CancelledError,
            "encoding": UnicodeEncodeError,
            "target-race": ValueError,
            "source-race": SourceChangedError,
        }[failure]
        with pytest.raises(error):
            save_document(changed.history, Selection(), target, token, overwrite=True)
        assert target.read_bytes() == (
            b"external target" if failure == "target-race" else b"existing target"
        )
        assert changed.history.dirty and changed.history.clean_position == 0
        assert not list(tmp_path.glob("csv-terminal-save-*"))
    finally:
        changed.close()


def test_cancel_after_successful_publication_returns_committed_result(tmp_path, monkeypatch):
    from csv_workbench import terminal_edits as editing

    history = source(tmp_path)
    changed = prepare_edit(history, Selection(), (0, 1), (("saved",),))
    token = Cancellation()
    original = editing.file_revision

    def completed(path):
        revision = original(path)
        token.cancelled = True
        return revision

    monkeypatch.setattr(editing, "file_revision", completed)
    saved = save_document(changed.history, Selection(), cancel=token)
    try:
        assert saved.committed and not saved.history.dirty
        assert open_document(saved.history.document.path, CsvFormat())[1].rows[0][1] == "saved"
        assert saved.history.document.revision == file_revision(saved.history.document.path)
    finally:
        saved.close()
        changed.close()


@pytest.mark.parametrize("operation", ["edit", "fill"])
def test_cancel_after_generation_write_removes_unpublished_disk_rows(
    tmp_path, monkeypatch, operation
):
    from csv_workbench.edits import DiskEdits

    history = source(tmp_path)
    accepted = prepare_edit(history, Selection(), (0, 1), (("accepted",),))
    accepted.accept()
    store = accepted.history.document.edits.store
    original = DiskEdits.updated
    token = Cancellation()

    def cancelled_after_write(*args, **kwargs):
        result = original(*args, **kwargs)
        token.cancel()
        return result

    monkeypatch.setattr(DiskEdits, "updated", cancelled_after_write)
    try:
        for _ in range(3):
            token = Cancellation()
            with pytest.raises(CancelledError):
                if operation == "edit":
                    prepare_edit(accepted.history, Selection(), (1, 1), (("rejected",),), token)
                else:
                    prepare_fill(accepted.history, Selection(), (0, 1), (1, 1), "rejected", token)
            assert store.db.execute("SELECT count(*) FROM versions").fetchone()[0] == 1
            assert store.db.execute("SELECT count(*) FROM patches").fetchone()[0] == 1
        assert accepted.history.document.edits[(0, 1)] == "accepted"
    finally:
        accepted.close()


def test_failed_view_and_late_discard_remove_only_owned_generation(tmp_path, monkeypatch):
    from csv_workbench import terminal_edits as editing

    history = source(tmp_path)
    accepted = prepare_edit(history, Selection(), (0, 1), (("accepted",),))
    accepted.accept()
    store = accepted.history.document.edits.store
    rejected = prepare_edit(accepted.history, Selection(), (1, 1), (("rejected",),))
    rejected.discard()
    assert store.db.execute("SELECT count(*) FROM versions").fetchone()[0] == 1
    original = editing.prepare_view

    def failed(*args, **kwargs):
        raise OSError("controlled candidate page failure")

    monkeypatch.setattr(editing, "prepare_view", failed)
    try:
        for _ in range(3):
            with pytest.raises(OSError, match="controlled"):
                prepare_edit(accepted.history, Selection(), (1, 1), (("rejected",),))
            assert store.db.execute("SELECT count(*) FROM versions").fetchone()[0] == 1
            assert store.db.execute("SELECT count(*) FROM patches").fetchone()[0] == 1
        monkeypatch.setattr(editing, "prepare_view", original)
        next_edit = prepare_edit(accepted.history, Selection(), (1, 1), (("next",),))
        next_edit.accept()
        next_edit.discard()  # Accepted history continues to own both generations.
        assert store.db.execute("SELECT count(*) FROM versions").fetchone()[0] == 2
        assert load_view_page(accepted.view, 0).rows[1][1] == "last"
        assert load_page(next_edit.history.document, 0).rows[1][1] == "next"
    finally:
        accepted.close()


def test_failed_save_removes_new_original_snapshot_immediately(tmp_path, monkeypatch):
    from csv_workbench import terminal_edits as editing

    history = source(tmp_path)
    edited = prepare_edit(history, Selection(), (0, 1), (("unsaved",),))
    original = editing._source_snapshot
    directories = []

    def tracked(*args, **kwargs):
        scratch = original(*args, **kwargs)
        directories.append(Path(scratch.name))
        return scratch

    def failed(*args, **kwargs):
        raise OSError("controlled prepublication view failure")

    monkeypatch.setattr(editing, "_source_snapshot", tracked)
    monkeypatch.setattr(editing, "prepare_view", failed)
    try:
        with pytest.raises(OSError, match="controlled"):
            save_document(edited.history, Selection())
        assert directories and all(not directory.exists() for directory in directories)
        assert edited.history.document.base is None and edited.history.dirty
        assert open_document(history.document.path, CsvFormat())[1].rows[0][1] == "old"
    finally:
        edited.close()


def test_postpublication_metadata_error_remains_a_committed_save(tmp_path, monkeypatch):
    from csv_workbench import terminal_edits as editing

    history = source(tmp_path)
    edited = prepare_edit(history, Selection(), (0, 1), (("saved",),))

    def failed(*args, **kwargs):
        raise OSError("controlled postpublication metadata failure")

    monkeypatch.setattr(editing, "file_revision", failed)
    saved = save_document(edited.history, Selection())
    try:
        assert saved.committed and not saved.history.dirty
        assert "metadata" in saved.warning
        assert saved.history.document.revision == file_revision(saved.history.document.path)
        assert open_document(saved.history.document.path, CsvFormat())[1].rows[0][1] == "saved"
    finally:
        saved.close()
        edited.close()


def test_auto_encoding_save_uses_shared_utf8_output_contract(tmp_path):
    path = tmp_path / "source.csv"
    path.write_text('id,value,bucket\n"0001","ёж","keep"\n', encoding="utf-16")
    document, _ = open_document(path, CsvFormat())
    edited = prepare_edit(EditHistory(document), Selection(), (0, 1), (("чай",),))
    saved = save_document(edited.history, Selection())
    try:
        assert saved.history.document.fmt.encoding is None
        assert path.read_bytes().decode("utf-8").startswith('"id","value","bucket"')
        assert open_document(path, CsvFormat())[1].rows[0] == ("0001", "чай", "keep")
        undone = prepare_history(saved.history, Selection(), -1)
        try:
            assert undone.page.rows[0][1] == "ёж"
        finally:
            undone.close()
    finally:
        saved.close()
        edited.close()

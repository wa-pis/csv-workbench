import csv
from concurrent.futures import CancelledError
from dataclasses import replace
from threading import Event, get_ident

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from csv_workbench import ui
from csv_workbench.core import Selection
from csv_workbench.recovery import read_checkpoint
from csv_workbench.session import load_session, save_session
from csv_workbench.ui import BUFFER_ROWS, MainWindow, WorkspaceWindow


def settle(document):
    for _ in range(20):
        jobs = [job for job in document.jobs() if job]
        if not jobs:
            return
        for _, future in jobs:
            try:
                future.result(timeout=10)
            except CancelledError:
                pass
        document.collect_reads()
    raise AssertionError("Document jobs did not settle")


@pytest.fixture
def grid(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(["column-layout-test", "-platform", "offscreen"])
    monkeypatch.setattr(ui, "QSettings", lambda *_: QSettings(
        str(tmp_path / "settings.ini"), QSettings.Format.IniFormat,
    ))
    monkeypatch.setattr(MainWindow, "recovery_root", property(lambda _: tmp_path / "recovery"))
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "warning", lambda *_: None)
    monkeypatch.setattr(QMessageBox, "critical", lambda *_: None)
    workspace = WorkspaceWindow()
    workspace.resize(700, 420)
    workspace.show()
    workspace.activateWindow()
    document = workspace.tabs.currentWidget()
    path = tmp_path / "columns.csv"
    path.write_text("id,bucket,value,note\n" + "".join(
        f"{row:05},{'keep' if row % 2 == 0 else 'other'},value{row},note{row}\n"
        for row in range(2601)
    ), encoding="utf-8")
    document.load_view(path, Selection(), new_file=True)
    settle(document)
    document.table.setCurrentIndex(document.model.index(0, 0))
    document.table.setFocus()
    document.source_poll.stop()
    app.processEvents()
    yield document
    documents = workspace.documents()
    workspace.close()
    workspace.heavy_executor.shutdown(wait=True)
    for item in documents:
        item.executor.shutdown(wait=True)
    workspace.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("record_panel", [False, True])
def test_hidden_column_go_preserves_deep_filtered_sorted_row_and_edits(grid, monkeypatch, record_panel):
    selection = Selection(
        filters=(("bucket", "keep"),), sort_column="id", descending=True,
        visible_columns=("id", "bucket", "value"), pinned_columns=("note",),
        column_types=(("id", "integer", False),), sort_types=(("id", "integer"),),
    )
    grid.load_view(grid.path, selection)
    settle(grid)
    grid.go_to_row(1001, column=2)
    settle(grid)
    assert grid.model.setData(grid.table.currentIndex(), "unsaved at deep row")
    settle(grid)
    grid.go_to_row(1001, column=2)
    settle(grid)
    if record_panel:
        grid.show_record()
    before_key = grid.model.cell_key(grid.table.currentIndex())
    before_offset = grid.model.offset
    history = grid.history_pos

    def forbidden(*args, **kwargs):
        raise AssertionError("Layout navigation attempted a row-identity scan")

    monkeypatch.setattr("csv_workbench.selection_range.locate_row", forbidden)

    def choose(dialog):
        dialog.search.setText("note")
        assert dialog.go_button.text() == "Show and Go"
        dialog.go_button.click()
        return dialog.result()

    monkeypatch.setattr(ui.ColumnManagerDialog, "exec", choose)
    grid.manage_columns()
    assert grid.view_job is not None
    settle(grid)
    QApplication.processEvents()
    current = grid.table.currentIndex()
    assert grid.model.offset == before_offset
    assert grid.model.offset + current.row() == 1000
    assert grid.model.cell_key(current)[0] == before_key[0]
    assert grid.model.headers[current.column()] == "note"
    assert grid.model.cell_value(grid.model.index(current.row(), 2)) == "unsaved at deep row"
    assert grid.table.pinned_sections == (3,)
    assert grid.history_pos == history and grid.dirty
    assert grid.selection.filters == selection.filters
    assert grid.selection.sort_keys == selection.sort_keys
    assert grid.selection.column_types == selection.column_types
    assert grid.selection.sort_types == selection.sort_types
    assert grid.model.rowCount() <= BUFFER_ROWS and grid.page_job is None
    assert QApplication.focusWidget() is grid.table


def test_visible_navigation_and_pin_only_changes_do_not_submit_work(grid, monkeypatch):
    grid.go_to_row(500, column=1)
    settle(grid)
    before = grid.model.cell_key(grid.table.currentIndex())
    result = grid.result

    def forbidden(*args, **kwargs):
        raise AssertionError("Pin-only/navigation-only command started data work")

    monkeypatch.setattr(grid, "submit", forbidden)
    assert grid.apply_column_layout(replace(grid.selection, pinned_columns=("value",)),
                                    target_name="value")
    assert grid.result is result and grid.view_job is None
    assert grid.model.cell_key(grid.table.currentIndex())[0] == before[0]
    assert grid.model.headers[grid.table.currentIndex().column()] == "value"
    assert grid.table.pinned_sections == (2,)


def test_go_scrolls_a_far_pinned_target_into_the_overlay(grid, tmp_path):
    headers = [f"col{column}" for column in range(60)]
    path = tmp_path / "wide.csv"
    path.write_text(",".join(headers) + "\n" + ",".join(headers) + "\n")
    grid.load_view(path, Selection(), new_file=True)
    settle(grid)
    grid.apply_column_layout(replace(grid.selection, pinned_columns=tuple(headers[:-1])),
                             target_name=headers[-2])
    QApplication.processEvents()
    index = grid.table.currentIndex()
    frozen = grid.table.pinned
    assert index.column() == 58
    assert frozen.visualRect(index).intersects(frozen.viewport().rect())
    assert frozen.horizontalScrollBar().value() > 0
    grid.apply_column_layout(grid.selection, target_name=headers[-1])
    QApplication.processEvents()
    assert grid.table.currentIndex().column() == 59
    assert grid.table.visualRect(grid.table.currentIndex()).left() >= frozen.width()


@pytest.mark.parametrize("stale", ["cancel", "selection", "tab", "source"])
def test_manager_does_not_apply_cancelled_or_stale_drafts(grid, monkeypatch, stale):
    original = grid.selection
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))

    def choose(dialog):
        dialog.search.setText("note")
        dialog.model.set_visibility(("note",), False)
        if stale == "cancel":
            dialog.reject()
            return QDialog.DialogCode.Rejected
        if stale == "selection":
            grid.selection = replace(grid.selection, sort_types=(("id", "integer"),))
        elif stale == "tab":
            grid.workspace.add_document_tab()
        elif stale == "source":
            with grid.path.open("a") as output:
                output.write("99999,new,value,note\n")
        dialog.apply_button.click()
        return dialog.result()

    monkeypatch.setattr(ui.ColumnManagerDialog, "exec", choose)
    grid.manage_columns()
    assert grid.view_job is None and grid.model.headers == ["id", "bucket", "value", "note"]
    assert grid.selection.visible_columns is None
    assert grid.selection.sort_types == ((("id", "integer"),) if stale == "selection" else ())
    assert len(warnings) == (1 if stale == "source" else 0)
    assert original.visible_columns is None


@pytest.mark.parametrize("cancelled", [True, False], ids=["cancel", "error"])
def test_active_layout_refresh_cancel_or_error_retains_accepted_view(grid, monkeypatch, cancelled):
    started, release = Event(), Event()
    caller_thread = get_ident()
    original = ui.read_editable_page
    before = grid.selection, list(grid.model.rows), grid.model.offset, grid.has_more

    def blocked(*args, cancel, **kwargs):
        assert get_ident() != caller_thread
        started.set()
        assert release.wait(5)
        cancel.check()
        raise OSError("Layout projection failed")

    monkeypatch.setattr(ui, "read_editable_page", blocked)
    try:
        grid.apply_column_layout(replace(grid.selection, visible_columns=("id", "note")))
        future = grid.view_job[1]
        assert started.wait(5)
        if cancelled:
            grid.cancel_operations()
        release.set()
        with pytest.raises(CancelledError if cancelled else OSError):
            future.result(timeout=5)
        grid.collect_reads()
        assert (grid.selection, grid.model.rows, grid.model.offset, grid.has_more) == before
        assert grid.history_pos == 0 and not grid.dirty
    finally:
        release.set()
        monkeypatch.setattr(ui, "read_editable_page", original)
    grid.apply_column_layout(replace(grid.selection, visible_columns=("id", "note")))
    settle(grid)
    assert grid.model.headers == ["id", "note"]


def test_layout_refresh_in_inactive_tab_does_not_steal_focus(grid, monkeypatch):
    started, release = Event(), Event()
    original = ui.read_editable_page

    def blocked(*args, **kwargs):
        started.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(ui, "read_editable_page", blocked)
    try:
        grid.apply_column_layout(replace(grid.selection, visible_columns=("id", "note")),
                                 target_name="note")
        assert started.wait(5)
        other = grid.workspace.add_document_tab()
        other.open_button.setFocus()
        release.set()
        settle(grid)
        QApplication.processEvents()
        assert grid.workspace.tabs.currentWidget() is other
        assert QApplication.focusWidget() is other.open_button
        assert grid.model.headers[grid.table.currentIndex().column()] == "note"
        assert other.selection == Selection()
    finally:
        release.set()


def test_layout_persists_in_session_recovery_and_save_keeps_whole_schema(grid, tmp_path):
    assert grid.model.setData(grid.model.index(0, 3), "edited note")
    settle(grid)
    layout = replace(grid.selection, visible_columns=("note", "id"),
                     column_order=("note", "id", "bucket", "value"),
                     pinned_columns=("note", "bucket"))
    grid.apply_column_layout(layout)
    settle(grid)
    session = tmp_path / "layout.csvsession"
    save_session(session, grid.path, grid.selection, grid.csv_format)
    _, restored, _ = load_session(session)
    assert restored.visible_columns == ("note", "id")
    assert restored.column_order == layout.column_order
    assert restored.pinned_columns == ("note", "bucket")
    grid.checkpoint_recovery()
    grid.recovery_future.result(timeout=10)
    recovered = read_checkpoint(grid.recovery_journal.directory)
    assert recovered.selection.visible_columns == restored.visible_columns
    assert recovered.selection.column_order == restored.column_order
    assert recovered.selection.pinned_columns == restored.pinned_columns
    assert recovered.edits[(0, 3)] == "edited note"
    del recovered
    grid.save_document()
    settle(grid)
    with grid.path.open(newline="") as source:
        records = list(csv.reader(source))
    assert records[0] == ["id", "bucket", "value", "note"]
    assert len(records) == 2602 and records[1] == ["00000", "keep", "value0", "edited note"]
    assert grid.selection.pinned_columns == ("note", "bucket")
    grid.undo_action.trigger()
    settle(grid)
    assert grid.model.index(0, 0).data() == "note0"


def test_empty_result_can_reveal_column_without_inventing_a_row(grid):
    grid.load_view(grid.path, Selection(filters=(("bucket", "missing"),),
                                        visible_columns=("id",)))
    settle(grid)
    assert grid.model.rowCount() == 0
    grid.apply_column_layout(replace(grid.selection, visible_columns=("id", "note")),
                             target_name="note")
    settle(grid)
    assert grid.model.headers == ["id", "note"] and grid.model.rowCount() == 0
    assert not grid.table.currentIndex().isValid() and grid.page_job is None


def test_hiding_current_column_preserves_row_and_selects_nearby_field(grid):
    grid.go_to_row(500, column=2)
    settle(grid)
    row_id = grid.model.cell_key(grid.table.currentIndex())[0]
    grid.apply_column_layout(replace(grid.selection, visible_columns=("id", "bucket", "note")))
    settle(grid)
    current = grid.table.currentIndex()
    assert grid.model.offset + current.row() == 499
    assert grid.model.cell_key(current)[0] == row_id
    assert grid.model.headers[current.column()] == "bucket"


def test_reordering_only_hidden_fields_does_not_rebuild_projection(grid, monkeypatch):
    grid.apply_column_layout(replace(grid.selection, visible_columns=("id", "value")))
    settle(grid)

    def forbidden(*args, **kwargs):
        raise AssertionError("Hidden-only order change rebuilt unchanged projection")

    monkeypatch.setattr(grid, "submit", forbidden)
    order = ("id", "note", "value", "bucket")
    grid.apply_column_layout(replace(grid.selection, column_order=order))
    assert grid.selection.column_order == order
    assert grid.model.headers == ["id", "value"] and grid.view_job is None

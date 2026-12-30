from concurrent.futures import CancelledError, Future

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from csv_workbench.core import Cancellation, Selection
from csv_workbench.ui import MainWindow, WorkspaceWindow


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
def workspace(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(["actions-test", "-platform", "offscreen"])
    monkeypatch.setattr("csv_workbench.ui.QSettings", lambda *_: QSettings(
        str(tmp_path / "settings.ini"), QSettings.Format.IniFormat,
    ))
    monkeypatch.setattr(MainWindow, "recovery_root", property(lambda _: tmp_path / "recovery"))
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    window = WorkspaceWindow()
    window.show()
    window.activateWindow()
    app.processEvents()
    yield window
    documents = window.tab_widgets()
    window.close()
    window.heavy_executor.shutdown(wait=True)
    for document in documents:
        document.executor.shutdown(wait=True)
    window.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def open_csv(workspace, tmp_path, name="input.csv"):
    path = tmp_path / name
    path.write_text("id,value\n1,one\n2,two\n3,one\n", encoding="utf-8")
    document = workspace.tabs.currentWidget()
    document.load_view(path, Selection(), new_file=True)
    settle(document)
    document.table.setCurrentIndex(document.model.index(0, 1))
    document.table.setFocus()
    QApplication.processEvents()
    return document


def select(palette, text):
    palette.query.setText(text)
    QApplication.processEvents()
    candidates = [command for command in palette.matches
                  if text.replace("…", "").endswith(command.title)]
    assert len(candidates) == 1, [command.title for command in palette.matches]
    command = candidates[0]
    palette.results.setCurrentItem(palette.results.topLevelItem(palette.matches.index(command)))
    return command


def test_empty_tab_shortcut_visible_entry_and_escape_restore_focus(workspace):
    document = workspace.tabs.currentWidget()
    document.open_button.setFocus()
    QTest.keySequence(document.open_button, QKeySequence("Ctrl+Shift+A"))
    QApplication.processEvents()
    palette = workspace.action_palette
    assert palette is not None and palette.isVisible()
    assert workspace.find_action in workspace.actions_menu.actions()
    assert workspace.find_action in document.menuBar().actions()[1].menu().actions()
    assert QApplication.focusWidget() is palette.query
    command = select(palette, "File Save As")
    assert not command.enabled and "Open a CSV" in command.reason
    QTest.keyClick(palette.query, Qt.Key.Key_Return)
    assert palette.isVisible()
    QTest.keyClick(palette.query, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert workspace.action_palette is None
    assert QApplication.focusWidget() is document.open_button


def test_find_runs_once_in_active_csv_and_restores_command_focus(workspace, tmp_path):
    first = open_csv(workspace, tmp_path)
    second = workspace.add_document_tab()
    open_csv(workspace, tmp_path, "second.csv")
    first_spy, second_spy = QSignalSpy(first.find_action.triggered), QSignalSpy(second.find_action.triggered)
    palette = workspace.find_desktop_actions()
    assert "second.csv" in palette.context
    command = select(palette, "Edit Find…")
    assert command.control is second.find_action
    assert command.shortcut_text == ", ".join(
        sequence.toString(QKeySequence.SequenceFormat.NativeText)
        for sequence in second.find_action.shortcuts()
    )
    QTest.keyClick(palette.query, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert first_spy.count() == 0 and second_spy.count() == 1
    assert not second.find_bar.isHidden() and first.find_bar.isHidden()
    assert QApplication.focusWidget() is second.find_input


def test_switched_or_closed_tab_cannot_dispatch_old_selection(workspace, tmp_path):
    document = open_csv(workspace, tmp_path)
    spy = QSignalSpy(document.find_action.triggered)
    palette = workspace.find_desktop_actions()
    select(palette, "Edit Find…")
    workspace.add_document_tab()
    assert workspace.action_palette is None
    palette.run_current()
    assert spy.count() == 0
    workspace.tabs.setCurrentWidget(document)
    palette = workspace.find_desktop_actions()
    select(palette, "Edit Find…")
    workspace.close_tab(workspace.tabs.indexOf(document))
    palette.run_current()
    assert spy.count() == 0
    document.executor.shutdown(wait=True)


def test_lookup_does_not_read_or_schedule_csv_operations(workspace, tmp_path, monkeypatch):
    document = open_csv(workspace, tmp_path)
    before = (document.history_pos, document.selection, list(document.model.rows))

    def forbidden(*args, **kwargs):
        raise AssertionError("Command lookup attempted data work")

    monkeypatch.setattr(document, "submit", forbidden)
    monkeypatch.setattr(document.executor, "submit", forbidden)
    monkeypatch.setattr(workspace.heavy_executor, "submit", forbidden)
    monkeypatch.setattr(workspace, "activate_document", forbidden)
    monkeypatch.setattr("csv_workbench.ui.count_rows", forbidden)
    palette = workspace.find_desktop_actions()
    for query in ("unique", "SQL", "export", "данные", "Edit", ""):
        palette.query.setText(query)
        palette.refresh_commands()
    palette.reject()
    assert document.jobs() == (None,) * len(document.jobs())
    assert (document.history_pos, document.selection, document.model.rows) == before


def test_lookup_with_record_panel_skips_value_and_profile_refresh(workspace, tmp_path, monkeypatch):
    document = open_csv(workspace, tmp_path)
    document.show_record()
    assert document.record_panel is not None
    document.source_poll.stop()

    def forbidden(*args, **kwargs):
        raise AssertionError("Command lookup refreshed data panels")

    with monkeypatch.context() as patch:
        patch.setattr(document, "refresh_record_panel", forbidden)
        patch.setattr(document.column_profile, "sync", forbidden)
        palette = workspace.find_desktop_actions()
        for query in ("Save", "record", "SQL", ""):
            palette.query.setText(query)
            palette.refresh_commands()
        palette.reject()


def test_live_disabled_action_and_cancel_use_existing_state(workspace, tmp_path):
    document = open_csv(workspace, tmp_path)
    assert document.model.setData(document.model.index(0, 1), "edited")
    settle(document)
    palette = workspace.find_desktop_actions()
    command = select(palette, "Edit Undo")
    assert command.enabled
    spy = QSignalSpy(document.undo_action.triggered)
    # Work becomes busy after the palette was opened, before dispatch.
    token, future = Cancellation(), Future()
    document.save_job = token, future
    palette.run_current()
    assert spy.count() == 0 and palette.isVisible()
    assert not command.enabled and "operation" in command.reason
    command = select(palette, "Toolbar Cancel")
    assert command.control is document.cancel_button and command.enabled
    palette.run_current()
    assert token.cancelled and future.cancelled()
    document.save_job = None
    document.update_status()


def test_unique_palette_keeps_readonly_commands_and_back_to_csv(workspace, tmp_path):
    document = open_csv(workspace, tmp_path)
    document.load_view(document.path, document.selection, distinct="value")
    settle(document)
    palette = workspace.find_desktop_actions()
    assert palette.context.startswith("Unique")
    edit = select(palette, "Edit Edit Cell")
    assert not edit.enabled and "read-only" in edit.reason
    find = select(palette, "Edit Find…")
    assert find.enabled
    back = select(palette, "Back to CSV")
    assert back.control is document.selection_button and back.enabled
    palette.run_current()
    settle(document)
    assert document.distinct is None


class SQLResult:
    count = 2

    def __init__(self, source):
        self.source = source
        self.headers = ["id", "value"]

    def page(self, offset, *, cancel):
        cancel.check()
        return self.headers, [("1", "one"), ("2", "two")], False

    def close(self):
        pass


def test_sql_palette_and_workspace_shortcuts_target_current_result(workspace, tmp_path):
    csv = open_csv(workspace, tmp_path)
    viewer = workspace.add_sql_result(SQLResult(csv.path))
    viewer.tasks["page"][1].result(timeout=5)
    viewer.collect_reads()
    viewer.table.setFocus()
    QApplication.processEvents()
    QTest.keySequence(viewer.table, QKeySequence("Ctrl+Shift+A"))
    palette = workspace.action_palette
    assert "SQL" in palette.context and "read-only" in palette.context
    assert not any(command.title in ("Save", "Edit Cell", "Undo") for command in palette.commands)
    command = select(palette, "SQL Result Find")
    spy = QSignalSpy(viewer.find_action.triggered)
    assert command.control is viewer.find_action and command.shortcut_text
    palette.run_current()
    QApplication.processEvents()
    assert spy.count() == 1 and not viewer.find_bar.isHidden() and csv.find_bar.isHidden()
    palette = workspace.find_desktop_actions()
    select(palette, "Workspace New Tab")
    palette.run_current()
    assert workspace.tabs.count() == 3 and isinstance(workspace.tabs.currentWidget(), MainWindow)


@pytest.mark.parametrize("pinned", [False, True])
def test_palette_edit_cell_opens_existing_editor_in_correct_view(workspace, tmp_path, pinned):
    document = open_csv(workspace, tmp_path)
    if pinned:
        document.load_view(document.path, Selection(pinned_columns=("value",)))
        settle(document)
        document.table.setCurrentIndex(document.model.index(0, 1))
    palette = workspace.find_desktop_actions()
    command = select(palette, "Edit Edit Cell")
    assert command.control is document.edit_action
    palette.run_current()
    QApplication.processEvents()
    delegate = document.completion_delegates[1 if pinned else 0]
    assert delegate.editor is not None and delegate.editor.hasFocus()
    QTest.keyClick(delegate.editor, Qt.Key.Key_Escape)
    assert not document.dirty


@pytest.mark.parametrize("pinned", [False, True])
def test_editor_focusout_commits_once_and_palette_escape_preserves_undo(workspace, tmp_path, pinned):
    document = open_csv(workspace, tmp_path)
    if pinned:
        document.load_view(document.path, Selection(pinned_columns=("value",)))
        settle(document)
        document.table.setCurrentIndex(document.model.index(0, 1))
    document.table.setFocus()
    document.edit_current_cell()
    editor = document.completion_delegate.editor
    assert editor is not None
    editor.setText("changed in editor")
    QTest.keySequence(editor, QKeySequence("Ctrl+Shift+A"))
    QApplication.processEvents()
    palette = workspace.action_palette
    assert palette is not None
    settle(document)
    palette.query.setText("never write this query into the CSV")
    QTest.keyClick(palette.query, Qt.Key.Key_Escape)
    QApplication.processEvents()
    settle(document)
    assert document.model.index(0, 1).data() == "changed in editor"
    assert document.history_pos == 1
    assert QApplication.focusWidget() is document.table
    document.undo_action.trigger()
    settle(document)
    assert document.model.index(0, 1).data() == "one" and document.history_pos == 0

import csv
from concurrent.futures import CancelledError, Future
from dataclasses import replace
from pathlib import Path
from threading import Event, current_thread, main_thread

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from csv_workbench import transpose_ui, ui
from csv_workbench.accessibility import MAX_CELLS, factory
from csv_workbench.core import Selection
from csv_workbench.transpose import TransposeWindow
from csv_workbench.transpose_ui import TransposeModel
from csv_workbench.ui import MainWindow, WorkspaceWindow


def settle(document):
    for _ in range(50):
        jobs = [job for job in document.jobs() if job]
        if not jobs:
            return
        for _, future in jobs:
            try:
                future.result(timeout=15)
            except (CancelledError, OSError, ValueError, RuntimeError):
                pass
        document.collect_reads()
    raise AssertionError('Transposed view jobs did not settle')


@pytest.fixture
def environment(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['transpose-test', '-platform', 'offscreen'])
    monkeypatch.setattr(ui, 'QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Yes)
    messages = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: messages.append(args[-1]))
    monkeypatch.setattr(QMessageBox, 'critical', lambda *args: messages.append(args[-1]))
    yield app, messages
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def document(environment, tmp_path):
    source = tmp_path / 'data.csv'
    with source.open('w', encoding='utf-8', newline='') as output:
        writer = csv.writer(output)
        writer.writerow(('id', 'group', 'note'))
        writer.writerows((f'{row:04}', 'keep' if row % 2 == 0 else 'drop', f'note-{row}')
                         for row in range(601))
    doc = MainWindow()
    doc.load_view(source, Selection(), new_file=True)
    settle(doc)
    yield doc
    doc.close()
    doc.executor.shutdown(wait=True)
    doc.deleteLater()


def open_view(document):
    dialog = document.transpose_view()
    assert dialog is not None
    settle(document)
    assert dialog.result is not None, dialog.message.text()
    return dialog


def parent_state(document):
    current = document.table.currentIndex()
    return (document.selection, document.model.offset, tuple(document.model.rows),
            tuple(document.model.headers), current.row(), current.column(),
            tuple((s.top(), s.left(), s.bottom(), s.right())
                  for s in document.table.selectionModel().selection()),
            document.table.horizontalScrollBar().value(), document.table.verticalScrollBar().value(),
            document.history_pos, document.clean_pos)


def test_whole_view_command_needs_no_selection_is_single_instance_and_preserves_parent(document):
    document.table.clearSelection()
    before = parent_state(document)
    source = document.path.read_bytes()
    assert document.transpose_view_action.isEnabled()
    names = [command.control.text() for command in document.desktop_commands()
             if hasattr(command.control, 'text')]
    assert 'Transpose View…' in names and 'Transpose Selection…' in names
    dialog = open_view(document)
    assert document.transpose_view() is dialog
    assert dialog.model.rowCount() == 3 and dialog.model.columnCount() == 32
    assert dialog.result.total_rows == 601
    assert not dialog.table.editTriggers()
    assert not dialog.model.flags(dialog.model.index(0, 0)) & Qt.ItemFlag.ItemIsEditable
    dialog.load_window(600, 2)
    settle(document)
    assert dialog.record == 600
    assert dialog.model.data(dialog.model.index(2, 600 % 32)) == 'note-600'
    dialog.reject()
    assert document.transpose_dialog is None
    assert parent_state(document) == before
    assert document.path.read_bytes() == source


def test_current_filtered_sorted_view_includes_unloaded_unsaved_values(document):
    document.edit_batch({(600, 2): 'ёж-東京\nunsaved'})
    settle(document)
    document.load_view(document.path, Selection(filters=(('group', 'keep'),),
                                               sort_column='id', descending=True))
    settle(document)
    before = parent_state(document)
    dialog = open_view(document)
    assert dialog.result.total_rows == 301
    assert dialog.model.headerData(0, Qt.Orientation.Horizontal) == '1'
    assert dialog.model.data(dialog.model.index(0, 0)) == '0600'
    assert dialog.model.data(dialog.model.index(2, 0)) == 'ёж-東京\nunsaved'
    dialog.record_input.setText('301')
    dialog.field_input.setText('1')
    dialog.go_to_address()
    settle(document)
    assert dialog.record == 300 and dialog.model.window.row_ids[-1] == 0
    assert dialog.model.data(dialog.table.currentIndex()) == '0000'
    assert dialog.model.headerData(dialog.table.currentIndex().column(), Qt.Orientation.Horizontal) == '301'
    assert parent_state(document) == before


def test_edit_undo_redo_and_layout_refresh_effective_values(document):
    dialog = open_view(document)
    original = dialog.result
    document.edit_batch({(0, 2): 'changed-Ω'})
    settle(document)
    assert original.closed and dialog.result is not original
    assert dialog.model.data(dialog.model.index(2, 0)) == 'changed-Ω'
    document.undo_action.trigger()
    settle(document)
    assert dialog.model.data(dialog.model.index(2, 0)) == 'note-0'
    document.redo_action.trigger()
    settle(document)
    assert dialog.model.data(dialog.model.index(2, 0)) == 'changed-Ω'
    document.apply_column_layout(replace(document.selection, visible_columns=('note', 'id'),
                                        column_order=('note', 'id', 'group'), pinned_columns=('id',)))
    settle(document)
    assert dialog.result.headers == document.paste_columns()
    assert set(dialog.result.headers) == {'id', 'note'}
    assert dialog.model.rowCount() == 2
    note = dialog.result.headers.index('note')
    assert dialog.model.data(dialog.model.index(note, 0)) == 'changed-Ω'


def test_non_query_display_and_validation_metadata_do_not_rescan(document, monkeypatch):
    dialog = open_view(document)
    original = dialog.result
    monkeypatch.setattr(transpose_ui.transpose, 'prepare_transpose',
                        lambda *_a, **_kw: pytest.fail('Display-only metadata caused a full scan'))
    document.selection = replace(document.selection, column_types=(('id', 'integer', False),),
                                 display_formats=(('id', 'number', 2, False, 'YYYY-MM-DD', False),))
    document.update_status(metadata_only=True)
    assert dialog.result is original and dialog.job is None
    assert 'Raw text previews' in dialog.scope.text()
    assert dialog.model.data(dialog.model.index(0, 0)) == '0000'


def test_keyboard_crosses_both_window_axes_and_reaches_edges(document, tmp_path):
    source = tmp_path / 'wide.csv'
    with source.open('w', encoding='utf-8', newline='') as output:
        writer = csv.writer(output)
        writer.writerow([f'c{column}' for column in range(70)])
        writer.writerows([f'{row}:{column}' for column in range(70)] for row in range(75))
    document.load_view(source, Selection(), new_file=True)
    settle(document)
    before = parent_state(document)
    dialog = open_view(document)
    dialog.select_cursor(31, 63)
    QTest.keyClick(dialog.table, Qt.Key.Key_Right)
    settle(document)
    assert (dialog.record, dialog.field) == (32, 63)
    QTest.keyClick(dialog.table, Qt.Key.Key_Down)
    settle(document)
    assert (dialog.record, dialog.field) == (32, 64)
    assert dialog.model.data(dialog.table.currentIndex()) == '32:64'
    QTest.keyClick(dialog.table, Qt.Key.Key_Left)
    settle(document)
    QTest.keyClick(dialog.table, Qt.Key.Key_Up)
    settle(document)
    assert (dialog.record, dialog.field) == (31, 63)
    QTest.keyClick(dialog.table, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
    settle(document)
    assert (dialog.record, dialog.field) == (74, 69)
    assert dialog.model.data(dialog.table.currentIndex()) == '74:69'
    QTest.keyClick(dialog.table, Qt.Key.Key_Home, Qt.KeyboardModifier.MetaModifier)
    settle(document)
    assert (dialog.record, dialog.field) == (0, 0)
    QTest.keyClick(dialog.table, Qt.Key.Key_PageDown)
    settle(document)
    assert (dialog.record, dialog.field) == (0, 64)
    QTest.keyClick(dialog.table, Qt.Key.Key_PageUp)
    settle(document)
    assert (dialog.record, dialog.field) == (0, 0)
    QTest.keyClick(dialog.table, Qt.Key.Key_End)
    settle(document)
    assert (dialog.record, dialog.field) == (74, 0)
    QTest.keyClick(dialog.table, Qt.Key.Key_Home)
    settle(document)
    assert (dialog.record, dialog.field) == (0, 0)
    assert parent_state(document) == before


class LogicalResult:
    def __init__(self, total_rows=2**31 + 19, total_fields=10_000):
        self.total_rows, self.total_fields = total_rows, total_fields
        self.headers = tuple(f'field-{i}' for i in range(total_fields))
        self.closed = False
        self.calls = []

    def window(self, record_offset, field_offset, *, cancel=None):
        cancel.check()
        self.calls.append((record_offset, field_offset, current_thread()))
        fields = self.headers[field_offset:field_offset + 64]
        records = range(record_offset, min(record_offset + 32, self.total_rows))
        rows = tuple(tuple(f'{record}:{field}' for field in range(field_offset, field_offset + len(fields)))
                     for record in records)
        return TransposeWindow(record_offset, field_offset, fields, rows,
                               tuple(range(record_offset, record_offset + len(rows))),
                               self.total_rows, self.total_fields)

    def close(self):
        self.closed = True


def test_huge_logical_view_uses_bounded_models_and_background_windows(document, monkeypatch, environment):
    result = LogicalResult()
    prepares = []

    def prepare(*_args, **_kwargs):
        prepares.append(current_thread())
        return result

    monkeypatch.setattr(transpose_ui.transpose, 'prepare_transpose', prepare)
    before = parent_state(document)
    dialog = open_view(document)
    dialog.record_input.setText(str(result.total_rows))
    dialog.field_input.setText(str(result.total_fields))
    dialog.go_to_address()
    settle(document)
    assert dialog.record == result.total_rows - 1 and dialog.field == result.total_fields - 1
    assert dialog.model.data(dialog.table.currentIndex()) == f'{result.total_rows - 1}:{result.total_fields - 1}'
    assert dialog.model.headerData(dialog.table.currentIndex().column(), Qt.Orientation.Horizontal) == f'{result.total_rows:,}'
    assert len(prepares) == 1 and prepares[0] is not main_thread()
    assert len(result.calls) == 2 and all(call[2] is not main_thread() for call in result.calls)
    assert dialog.model.rowCount() <= 64 and dialog.model.columnCount() <= 32
    assert dialog.model.rowCount() * dialog.model.columnCount() <= 2048
    QAccessible.installFactory(factory)
    environment[0].processEvents()
    interface = QAccessible.queryAccessibleInterface(dialog.table)
    assert interface.role() == QAccessible.Role.Grouping
    assert interface.childCount() <= MAX_CELLS + 2
    assert parent_state(document) == before


@pytest.mark.parametrize('row,field', [('0', '1'), ('602', '1'), ('1', '0'), ('1', '4'),
                                        ('x', '1'), ('9' * 30, '1')])
def test_go_to_rejects_invalid_addresses_without_replacing_window(document, row, field):
    dialog = open_view(document)
    window = dialog.model.window
    dialog.record_input.setText(row)
    dialog.field_input.setText(field)
    dialog.go_to_address()
    assert dialog.job is None and dialog.model.window is window
    assert 'Enter existing' in dialog.message.text()


def test_empty_result_has_counts_and_no_navigable_cells(document):
    document.load_view(document.path, Selection(filters=(('id', 'absent'),)))
    settle(document)
    dialog = open_view(document)
    assert dialog.result.total_rows == 0 and dialog.model.columnCount() == 0
    assert 'of 0' in dialog.position.text()
    assert not dialog.go_button.isEnabled() and not dialog.next_records.isEnabled()
    dialog.navigate_key(Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
    settle(document)
    assert dialog.result.total_rows == 0


def test_model_distinguishes_null_empty_literal_and_explicit_prefixes(environment):
    window = TransposeWindow(100, 4, ('missing', 'empty', 'literal', 'large'),
                             ((None, '', 'NULL', 'Ω' * 4096),), (25,), 601, 8,
                             frozenset({(0, 3)}))
    model = TransposeModel()
    model.replace(window)
    assert [model.data(model.index(i, 0)) for i in range(3)] == ['NULL', '""', 'NULL']
    assert model.data(model.index(0, 0), Qt.ItemDataRole.ToolTipRole) == 'NULL (missing value)'
    assert model.data(model.index(2, 0), Qt.ItemDataRole.ToolTipRole) == 'NULL (text)'
    assert 'preview truncated to 4,096' in model.data(model.index(3, 0))
    assert len(model.data(model.index(3, 0))) < 1200
    assert model.headerData(0, Qt.Orientation.Horizontal) == '101'
    assert model.data(model.index(1, 0), Qt.ItemDataRole.AccessibleTextRole) == (
        'View row 101, field 6 (empty): Empty string ("")')


def test_accessibility_speaks_logical_field_names_and_rows_after_window_reset(document, environment):
    from csv_workbench.accessibility import CellAccessible, CellWidget

    dialog = open_view(document)
    QAccessible.installFactory(factory)
    environment[0].processEvents()
    interface = QAccessible.queryAccessibleInterface(dialog.table)
    assert 'Read-only transposed CSV' in interface.text(QAccessible.Text.Description)
    assert '601 current view rows' in interface.text(QAccessible.Text.Description)
    token = CellWidget(dialog.table, dialog.model.index(2, 0))
    cell = CellAccessible(token)
    assert cell.text(QAccessible.Text.Name) == 'View row 1, field 3 (note): note-0'
    dialog.load_window(600, 2)
    settle(document)
    assert not cell.isValid() and cell.text(QAccessible.Text.Name) == ''
    token.deleteLater()
    current = CellWidget(dialog.table, dialog.table.currentIndex())
    current_cell = CellAccessible(current)
    assert current_cell.text(QAccessible.Text.Name) == 'View row 601, field 3 (note): note-600'
    assert 'Enter to edit' not in interface.text(QAccessible.Text.Description)
    current.deleteLater()


def test_cancel_preparation_keeps_failed_future_alive_closes_owned_late_result(document, monkeypatch):
    started, release = Event(), Event()
    result = LogicalResult(10, 3)

    def prepare(*_args, **_kwargs):
        started.set()
        assert release.wait(5)
        return result

    monkeypatch.setattr(transpose_ui.transpose, 'prepare_transpose', prepare)
    before = parent_state(document)
    dialog = document.transpose_view()
    try:
        assert started.wait(5)
        job = dialog.job
        dialog.stop()
        assert job[0].cancelled and dialog.result is None and document.transpose_job is None
        release.set()
        with pytest.raises(CancelledError):
            job[1].result(timeout=5)
        assert result.closed and job[1].exception() is not None
        document.collect_reads()
        assert dialog.result is None and dialog.job is None and 'cancelled' in dialog.message.text()
        assert parent_state(document) == before
        fresh = LogicalResult(10, 3)
        monkeypatch.setattr(transpose_ui.transpose, 'prepare_transpose', lambda *_a, **_kw: fresh)
        dialog.refresh()
        settle(document)
        assert dialog.result is fresh
    finally:
        release.set()


def test_close_after_worker_success_before_collection_disposes_snapshot(document, monkeypatch):
    result = LogicalResult(10, 3)
    monkeypatch.setattr(transpose_ui.transpose, 'prepare_transpose', lambda *_a, **_kw: result)
    dialog = document.transpose_view()
    future = dialog.job[1]
    future.result(timeout=5)
    dialog.reject()
    assert result.closed and document.transpose_dialog is None and document.transpose_job is None
    document.collect_reads()
    assert future.result()[0] is result


def test_loading_a_navigation_window_retains_table_keyboard_focus(document, monkeypatch, environment):
    dialog = open_view(document)
    original = dialog.result.window
    started, release = Event(), Event()

    def read(*args, **kwargs):
        started.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(dialog.result, 'window', read)
    dialog.table.setFocus()
    environment[0].processEvents()
    try:
        assert dialog.table.hasFocus()
        dialog.load_window(600, 0)
        assert started.wait(5)
        assert dialog.table.isEnabled() and dialog.table.hasFocus()
        release.set()
        settle(document)
        assert dialog.record == 600 and dialog.table.hasFocus()
    finally:
        release.set()


@pytest.mark.parametrize('row', [10, 600])
def test_go_to_enter_returns_focus_to_the_requested_cell_for_arrow_navigation(document, row, environment):
    dialog = open_view(document)
    environment[0].processEvents()
    dialog.record_input.setText(str(row))
    dialog.field_input.setText('1')
    dialog.record_input.setFocus()
    QTest.keyClick(dialog.record_input, Qt.Key.Key_Return)
    settle(document)
    assert dialog.record == row - 1 and dialog.table.hasFocus()
    QTest.keyClick(dialog.table, Qt.Key.Key_Right)
    settle(document)
    assert dialog.record == row and dialog.model.data(dialog.table.currentIndex()) == f'{row:04}'


def test_cancel_active_window_defers_scratch_cleanup_until_reader_stops(document, monkeypatch):
    dialog = open_view(document)
    result = dialog.result
    scratch = Path(result._prepared.scratch.name)
    original = result._narrow_window
    started, release = Event(), Event()

    def read(*args, **kwargs):
        started.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(result, '_narrow_window', read)
    dialog.load_window(600, 0)
    try:
        assert started.wait(5)
        job = dialog.job
        dialog.stop()
        assert job[0].cancelled and result.closed
        assert scratch.exists()  # The worker is inside the result's active lease.
        release.set()
        with pytest.raises(CancelledError):
            job[1].result(timeout=5)
        assert not scratch.exists()
        assert job[1].exception() is not None  # Keep the failed traceback alive.
        assert dialog.result is None and dialog.job is None
        dialog.refresh()
        settle(document)
        assert dialog.result is not None
    finally:
        release.set()


def test_old_context_success_is_rejected_and_refresh_uses_new_view(document, monkeypatch):
    old = LogicalResult(10, 3)
    new = LogicalResult(4, 3)
    results = iter((old, new))
    monkeypatch.setattr(transpose_ui.transpose, 'prepare_transpose', lambda *_a, **_kw: next(results))
    dialog = document.transpose_view()
    old_future = dialog.job[1]
    old_future.result(timeout=5)
    document.selection = Selection(filters=(('id', '0'),))
    document.update_status()
    settle(document)
    assert old.closed and dialog.result is new
    assert old_future.result()[0].closed


@pytest.mark.parametrize('operation', ['prepare', 'window'])
def test_changed_source_between_worker_success_and_gui_publication_is_rejected(document, operation):
    dialog = document.transpose_view() if operation == 'prepare' else open_view(document)
    if operation == 'window':
        dialog.load_window(600, 0)
    future = dialog.job[1]
    value = future.result(timeout=5)
    result = value[0] if operation == 'prepare' else dialog.result
    with document.path.open('a', encoding='utf-8') as output:
        output.write('9999,keep,late\n')
    document.collect_reads()
    assert result.closed and dialog.result is None and dialog.model.columnCount() == 0
    assert 'changed' in dialog.message.text()


def test_external_change_blocks_navigation_and_clears_stale_values(document):
    dialog = open_view(document)
    result = dialog.result
    with document.path.open('a', encoding='utf-8') as output:
        output.write('9999,keep,external\n')
    dialog.load_window(600, 0)
    settle(document)
    assert dialog.result is None and result.closed
    assert 'changed' in dialog.message.text()
    document.check_external_change()
    assert document.source_changed and not document.transpose_view_action.isEnabled()
    assert dialog.job is None and dialog.model.columnCount() == 0


def test_source_snapshot_revision_is_guarded(document, monkeypatch, tmp_path):
    from tempfile import TemporaryDirectory

    document.source_snapshot = TemporaryDirectory(dir=tmp_path)
    baseline = Path(document.source_snapshot.name) / 'source.csv'
    baseline.write_bytes(document.path.read_bytes())
    dialog = open_view(document)
    baseline.write_text('id,group,note\nother,keep,new\n', encoding='utf-8')
    dialog.load_window(600, 0)
    settle(document)
    assert dialog.result is None and 'changed' in dialog.message.text()


def test_inactive_tab_completion_keeps_its_owner_and_does_not_move_focus(environment, tmp_path, monkeypatch):
    workspace = WorkspaceWindow()
    first, second = tmp_path / 'one.csv', tmp_path / 'two.csv'
    for path in (first, second):
        path.write_text('id\n1\n2\n', encoding='utf-8')
    try:
        workspace.open_document(first, Selection(), None)
        owner = workspace.tabs.currentWidget()
        settle(owner)
        result = LogicalResult(10, 1)
        monkeypatch.setattr(transpose_ui.transpose, 'prepare_transpose', lambda *_a, **_kw: result)
        dialog = owner.transpose_view()
        future = dialog.job[1]
        future.result(timeout=5)
        workspace.open_document(second, Selection(), None)
        active = workspace.tabs.currentWidget()
        settle(active)
        owner.collect_reads()
        assert workspace.tabs.currentWidget() is active and active.transpose_dialog is None
        assert owner.transpose_dialog is dialog and dialog.result is result
    finally:
        documents = [workspace.tabs.widget(i) for i in range(workspace.tabs.count())]
        workspace.close()
        workspace.heavy_executor.shutdown(wait=True)
        for doc in documents:
            doc.executor.shutdown(wait=True)
        workspace.deleteLater()


def test_discard_late_ignores_failed_or_cancelled_futures():
    failed, cancelled = Future(), Future()
    failed.set_exception(ValueError('expected'))
    cancelled.cancel()
    transpose_ui.TransposeDialog.discard_late(failed)
    transpose_ui.TransposeDialog.discard_late(cancelled)

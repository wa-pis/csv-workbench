import csv
import gc
import weakref
from concurrent.futures import CancelledError
from dataclasses import replace
from pathlib import Path
from threading import Event, current_thread, main_thread

import pytest
from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QItemSelection,
    QItemSelectionModel,
    QPoint,
    QSettings,
    QSignalBlocker,
    Qt,
)
from PySide6.QtWidgets import QApplication, QMessageBox

from csv_workbench import transform_ui, ui
from csv_workbench.core import DELETED_COLUMN, Selection
from csv_workbench.edits import NEW_ROW, DiskBatch
from csv_workbench.recovery import RecoveryJournal, checkpoint_data, read_checkpoint
from csv_workbench.selection_range import VirtualRange
from csv_workbench.transforms import TransformPlan
from csv_workbench.ui import MainWindow, WorkspaceWindow


def settle(document):
    for _ in range(40):
        jobs = [job for job in document.jobs() if job]
        if not jobs:
            return
        for _, future in jobs:
            try:
                future.result(timeout=15)
            except (CancelledError, OSError, ValueError, RuntimeError):
                pass
        document.collect_reads()
    raise AssertionError('Transformation jobs did not settle')


@pytest.fixture
def environment(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['transform-test', '-platform', 'offscreen'])
    monkeypatch.setattr(ui, 'QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Yes)
    messages = []
    monkeypatch.setattr(QMessageBox, 'critical', lambda *args: messages.append(args[-1]))
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: messages.append(args[-1]))
    yield app, messages
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def window(environment, tmp_path):
    source = tmp_path / 'input.csv'
    with source.open('w', encoding='utf-8', newline='') as output:
        writer = csv.writer(output)
        writer.writerow(('id', 'bucket', 'note', 'hidden'))
        writer.writerows((i, 'keep' if i % 2 else 'hide', f'  Value-{i}  ', f'secret-{i}')
                         for i in range(1501))
    document = MainWindow()
    document.load_view(source, Selection(), new_file=True)
    settle(document)
    yield document
    document.close()
    document.executor.shutdown(wait=True)
    document.deleteLater()


def select(document, row=0, column=2, *, bottom=None, right=None):
    index = document.model.index(row, column)
    document.table.setCurrentIndex(index)
    document.table.selectionModel().select(QItemSelection(
        index, document.model.index(bottom if bottom is not None else row,
                                    right if right is not None else column)),
        QItemSelectionModel.SelectionFlag.ClearAndSelect)


def open_dialog(document, *, column=None, operation='strip'):
    document.transform_values(column)
    dialog = document.transform_dialog
    assert dialog is not None
    dialog.transform.setCurrentIndex(dialog.transform.findData(operation))
    return dialog


def preview(document, **options):
    dialog = open_dialog(document, **options)
    dialog.preview_button.click()
    settle(document)
    assert dialog.plan is not None, dialog.message.text()
    return dialog


def apply(document, dialog):
    assert dialog.apply_button.isEnabled(), dialog.message.text()
    dialog.apply_button.click()
    settle(document)
    assert document.transform_dialog is None


def checked(dialog):
    return tuple(dialog.columns.item(i).data(Qt.ItemDataRole.UserRole)
                 for i in range(dialog.columns.count())
                 if dialog.columns.item(i).checkState() == Qt.CheckState.Checked)


def test_current_column_default_explicit_all_rows_ignores_buffered_selection(window, monkeypatch):
    select(window, 2, 2, bottom=4, right=3)
    real = transform_ui.preview_transform
    threads = []

    def calculate(*args, **kwargs):
        threads.append(current_thread())
        return real(*args, **kwargs)

    monkeypatch.setattr(transform_ui, 'preview_transform', calculate)
    dialog = preview(window)
    assert dialog.windowModality() == Qt.WindowModality.NonModal
    assert checked(dialog) == ('note',) and dialog.scope.currentData() == 'all'
    assert 'All rows' in dialog.scope_note.text() and 'unloaded' in dialog.scope_note.text()
    assert dialog.plan.cells == 1501 and dialog.plan.scanned_rows == 1501
    assert dialog.table.rowCount() == 100 and '1,501 changed cells' in dialog.message.text()
    assert dialog.table.editTriggers() == dialog.table.EditTrigger.NoEditTriggers
    assert threads and all(thread is not main_thread() for thread in threads)
    assert not window.model.edits and window.history_pos == 0
    apply(window, dialog)
    assert window.history_pos == 1 and len(window.history) == 1
    assert isinstance(window.history[0], DiskBatch) and len(window.history[0]) == 1501
    assert window.history[0].after.store.path.exists()
    assert dict(window.model.edits.items()) == {(i, 2): f'Value-{i}' for i in range(1501)}
    window.move_history(-1)
    settle(window)
    assert not window.model.edits and window.history_pos == 0
    window.move_history(1)
    settle(window)
    assert window.model.edits[(1500, 2)] == 'Value-1500' and window.history_pos == 1


def test_filtered_sorted_projected_unloaded_structural_targets_and_save(window):
    window.edit_batch({(1301, 2): '  edited  ', (1499, DELETED_COLUMN): '1',
                       (NEW_ROW, 0): '2001', (NEW_ROW, 1): 'keep',
                       (NEW_ROW, 2): '  inserted  ', (NEW_ROW, 3): 'new-secret'})
    settle(window)
    selection = Selection(filters=(('bucket', 'keep'),), sort_column='id', descending=True,
                          sort_types=(('id', 'integer'),),
                          visible_columns=('note', 'id', 'bucket'),
                          column_order=('note', 'id', 'bucket'), pinned_columns=('note',))
    window.load_view(window.path, selection)
    settle(window)
    select(window, 0, window.model.headers.index('note'))
    assert window.table.pinned_sections
    dialog = preview(window)
    expected = {(i, 2): f'Value-{i}' for i in range(1, 1501, 2) if i != 1499}
    expected[(1301, 2)] = 'edited'
    expected[(NEW_ROW, 2)] = 'inserted'
    assert dialog.plan.cells == len(expected)
    assert dialog.table.item(0, 2).text() == '  inserted  '
    apply(window, dialog)
    for key, value in expected.items():
        assert window.model.edits[key] == value
    assert all((i, 2) not in window.model.edits for i in range(0, 1501, 2))
    assert window.selection == selection and window.next_row_id == NEW_ROW
    assert window.history_pos == 2
    window.move_history(-1)
    settle(window)
    assert window.model.edits[(1301, 2)] == '  edited  '
    assert (1, 2) not in window.model.edits
    window.move_history(1)
    settle(window)
    window.save_document()
    settle(window)
    with window.path.open(encoding='utf-8', newline='') as source:
        saved = list(csv.DictReader(source))
    rows = {row['id']: row for row in saved}
    assert len(rows) == 1501 and '1499' not in rows
    assert rows['1301']['note'] == 'edited' and rows['2001']['note'] == 'inserted'
    assert rows['0']['note'] == '  Value-0  ' and rows['0']['hidden'] == 'secret-0'


def test_full_range_is_explicit_and_keeps_entire_unloaded_span(window):
    select(window, 0, 2)
    span = VirtualRange(5, 1405, ('note', 'bucket'))
    window.model.virtual_range = span
    window.update_status()
    dialog = open_dialog(window)
    assert dialog.scope.currentData() == 'all' and checked(dialog) == ('note',)
    dialog.scope.setCurrentIndex(dialog.scope.findData('range'))
    assert not dialog.columns.isEnabled() and '1,406' in dialog.scope_note.text()
    dialog.preview()
    settle(window)
    assert dialog.plan.cells == 1401 and dialog.plan.scanned_cells == 2802
    assert dialog.table.item(0, 0).text() == '6'
    apply(window, dialog)
    assert dict(window.model.edits.items()) == {(i, 2): f'Value-{i}' for i in range(5, 1406)}
    assert window.model.virtual_range is None


def test_multiple_checked_columns_freeze_original_filter_and_sort_identities(window):
    selection = Selection(exact_filters=(('bucket', 'equals', 'keep'),),
                          sort_column='note', descending=True)
    window.load_view(window.path, selection)
    settle(window)
    select(window, 0, 1)
    dialog = open_dialog(window, operation='upper')
    dialog.columns.item(2).setCheckState(Qt.CheckState.Checked)
    dialog.preview()
    settle(window)
    assert dialog.plan.cells == 1500 and checked(dialog) == ('bucket', 'note')
    apply(window, dialog)
    assert window.model.rowCount() == 0  # Changed filter values leave the original view.
    expected = {(row, column): ('KEEP' if column == 1 else f'  VALUE-{row}  ')
                for row in range(1, 1501, 2) for column in (1, 2)}
    assert dict(window.model.edits.items()) == expected
    window.move_history(-1)
    settle(window)
    assert not window.model.edits and window.model.rowCount() > 0


def test_long_column_and_unicode_values_are_explicit_bounded_previews(window):
    column = 'column-' + 'z' * 5000
    source = window.path.parent / 'long.csv'
    with source.open('w', encoding='utf-8', newline='') as output:
        writer = csv.writer(output)
        writer.writerow((column,))
        writer.writerow((' ß' + 'x' * 5000,))
    assert source.read_bytes() == (column + '\r\n ß' + 'x' * 5000 + '\r\n').encode('utf-8')
    window.load_view(source, Selection(), new_file=True)
    settle(window)
    assert window.model.rows[0] == (' ß' + 'x' * 5000,)
    dialog = preview(window, column=column, operation='upper')
    assert checked(dialog) == (column,) and dialog.plan.cells == 1
    assert len(dialog.columns.item(0).text()) < 1100
    assert '5,007 characters' in dialog.table.item(0, 1).text()
    assert '5,003 characters' in dialog.table.item(0, 3).text()
    apply(window, dialog)
    assert window.model.edits[(0, 0)] == ' SS' + 'X' * 5000


@pytest.mark.parametrize('saved_then_undone', [False, True])
def test_recovery_preserves_transformation_history_and_saved_snapshot(window, tmp_path, saved_then_undone):
    window.edit_batch({(0, 2): '  ordinary edit  '})
    select(window)
    apply(window, preview(window))
    if saved_then_undone:
        window.save_document()
        settle(window)
        window.move_history(-1)
        settle(window)
    original = dict(window.model.edits.items())
    saved = dict(window.saved_edits.items())
    data = checkpoint_data(
        window.path, window.selection, window.csv_format, window.revision,
        window.source_headers, window.model.edits, window.history,
        window.history_pos, window.clean_pos, window.next_row_id, saved=window.saved_edits,
    )
    journal = RecoveryJournal(tmp_path / 'transform-roundtrip')
    restored = None
    try:
        journal.write(data, window.source_snapshot).result(timeout=10)
        state = read_checkpoint(journal.directory)
        assert dict(state.edits.items()) == original and dict(state.saved.items()) == saved
        assert [len(batch) for batch in state.history] == [1, 1501]
        restored = MainWindow()
        restored.load_view(state.source, state.selection, new_file=True, fmt=state.fmt, recovery=state)
        settle(restored)
        assert restored.history_pos == window.history_pos and restored.clean_pos == window.clean_pos
        assert dict(restored.saved_edits.items()) == saved
        if saved_then_undone:
            assert restored.history_pos == 1 and restored.clean_pos == 2
            restored.move_history(1)
            settle(restored)
            assert not restored.dirty and restored.model.edits[(0, 2)] == 'ordinary edit'
        else:
            restored.move_history(-1)
            settle(restored)
            assert dict(restored.model.edits.items()) == {(0, 2): '  ordinary edit  '}
            restored.move_history(1)
            settle(restored)
            assert restored.model.edits[(1500, 2)] == 'Value-1500'
        restored.move_history(-1)
        settle(restored)
        restored.move_history(-1)
        settle(restored)
        assert not restored.model.edits and restored.history_pos == 0
        assert dict(restored.saved_edits.items()) == saved
        restored.move_history(1)
        settle(restored)
        restored.move_history(1)
        settle(restored)
        assert restored.model.setData(restored.model.index(0, 2), '  ANOTHER  ')
        settle(restored)
        select(restored)
        apply(restored, preview(restored, operation='lower'))
        select(restored)
        apply(restored, preview(restored))
        store = restored.model.edits.store
        assert restored.saved_edits.store is store and restored.applied_edits.store is store
        assert all(batch.before.store is store and batch.after.store is store
                   for batch in restored.history)
        assert dict(restored.saved_edits.items()) == saved
        latest = checkpoint_data(
            restored.path, restored.selection, restored.csv_format, restored.revision,
            restored.source_headers, restored.model.edits, restored.history,
            restored.history_pos, restored.clean_pos, restored.next_row_id,
            saved=restored.saved_edits,
        )
        journal.write(latest, restored.source_snapshot).result(timeout=10)
        roundtrip = read_checkpoint(journal.directory)
        assert len(roundtrip.history) == 5 and roundtrip.edits[(0, 2)] == 'another'
        assert roundtrip.edits[(1500, 2)] == 'value-1500'
        assert dict(roundtrip.saved.items()) == saved
    finally:
        if restored is not None:
            restored.close()
            restored.executor.shutdown(wait=True)
            restored.deleteLater()
        journal.close(discard=True).result(timeout=10)


@pytest.mark.parametrize('pinned', [False, True])
def test_header_action_uses_logical_visible_column(window, monkeypatch, pinned):
    window.selection = replace(window.selection, pinned_columns=('note',) if pinned else ())
    window.table.set_pins(window.selection.pinned_columns)
    window.update_status()
    header = (window.table.pinned if pinned else window.table).horizontalHeader()
    chosen = []

    class Menu(ui.QMenu):
        def exec(self, *_):
            action = next(action for action in self.actions()
                          if action.text() == 'Transform Cell Values…')
            chosen.append(action.isEnabled())
            return action

    monkeypatch.setattr(ui, 'QMenu', Menu)
    section = window.model.headers.index('note')
    point = QPoint(header.sectionViewportPosition(section) + 1, 4)
    window.column_layout_menu(point, header)
    assert chosen == [True] and checked(window.transform_dialog) == ('note',)


def test_literals_nullable_preview_bounds_noop_and_empty_view(window):
    window.edit_batch({(0, 2): None, (1, 2): '', (2, 2): 'NULL', (3, 2): 'x' * 5000})
    settle(window)
    select(window)
    dialog = preview(window, operation='empty-to-null')
    assert dialog.plan.cells == 1
    assert dialog.table.item(0, 2).text() == '""' and dialog.table.item(0, 3).text() == 'NULL'
    dialog.transform.setCurrentIndex(dialog.transform.findData('add-prefix'))
    dialog.preview()
    settle(window)
    assert dialog.plan is None and not dialog.apply_button.isEnabled()
    dialog.literal.setText('é' * 40000)
    dialog.preview()
    settle(window)
    assert dialog.plan is None and '65' in dialog.message.text()
    dialog.literal.setText('P:')
    dialog.preview()
    settle(window)
    assert dialog.plan.cells == 1500
    assert dialog.table.item(1, 2).text() == 'NULL (text)'
    assert '5,000 characters' in dialog.table.item(2, 2).text()
    assert len(dialog.table.item(2, 2).text()) < 1100
    dialog.reject()
    history = window.history_pos
    dialog = preview(window, column='id')
    assert dialog.plan.cells == 0 and not dialog.apply_button.isEnabled()
    dialog.reject()
    assert window.history_pos == history
    window.load_view(window.path, Selection(filters=(('bucket', 'missing'),)))
    settle(window)
    assert window.model.rowCount() == 0 and window.transform_action.isEnabled()
    dialog = preview(window, column='note')
    assert dialog.plan.scanned_rows == 0 and dialog.plan.cells == 0


@pytest.mark.parametrize('change', ['source', 'snapshot', 'layout', 'edit', 'store', 'filter', 'type', 'target'])
def test_preview_rejects_changed_document_or_targets(window, change):
    select(window)
    dialog = preview(window)
    if change == 'source':
        with window.path.open('a', encoding='utf-8') as output:
            output.write('9999,keep,late,late\n')
    elif change == 'snapshot':
        window.source_snapshot = object()
    elif change == 'layout':
        with QSignalBlocker(window.table.horizontalHeader()):
            window.table.horizontalHeader().moveSection(0, 1)
    elif change == 'edit':
        window.edit_batch({(0, 2): 'another'})
    elif change == 'store':
        from csv_workbench.edits import DiskEdits
        window.model.edits = DiskEdits()
    elif change == 'filter':
        window.selection = replace(window.selection, filters=(('bucket', 'keep'),))
    elif change == 'type':
        window.selection = replace(window.selection, column_types=(('note', 'integer', False),))
    else:
        window.model.virtual_range = VirtualRange(0, 100, ('note',))
    history = window.history_pos
    dialog.apply_button.click()
    assert dialog.plan is None and 'changed' in dialog.message.text()
    assert window.history_pos == history and (1500, 2) not in window.model.edits
    if change == 'snapshot':
        window.source_snapshot = None


@pytest.mark.parametrize('cancel', ['stop', 'global', 'operation', 'columns', 'close', 'document'])
def test_late_preview_cancel_closes_plan_without_publication(window, monkeypatch, cancel):
    select(window)
    real, close = transform_ui.preview_transform, TransformPlan.close
    started, release, closed = Event(), Event(), Event()

    def delayed(*args, **kwargs):
        value = real(*args, **kwargs)
        started.set()
        assert release.wait(10)
        return value

    def cleanup(plan):
        closed.set()
        close(plan)

    monkeypatch.setattr(transform_ui, 'preview_transform', delayed)
    monkeypatch.setattr(TransformPlan, 'close', cleanup)
    dialog = open_dialog(window)
    dialog.preview()
    assert started.wait(10)
    job = dialog.job
    try:
        if cancel == 'stop':
            dialog.stop_button.click()
        elif cancel == 'global':
            window.cancel_operations()
        elif cancel == 'operation':
            dialog.transform.setCurrentIndex(dialog.transform.findData('upper'))
        elif cancel == 'columns':
            dialog.columns.item(0).setCheckState(Qt.CheckState.Checked)
        elif cancel == 'close':
            dialog.reject()
        else:
            window.close()
        release.set()
        with pytest.raises(CancelledError):
            job[1].result(timeout=15)
        settle(window)
        assert closed.wait(5) and dialog.job is None and dialog.plan is None
        assert not window.model.edits and window.history_pos == 0
    finally:
        release.set()


@pytest.mark.parametrize('cancel', ['stop', 'global', 'operation', 'close', 'document'])
def test_prepare_cancel_defers_plan_cleanup_until_worker_stops(window, monkeypatch, cancel):
    select(window)
    dialog = preview(window)
    plan = dialog.plan
    real_prepare, real_close = TransformPlan.prepare, TransformPlan.close
    started, release, closed = Event(), Event(), Event()

    def delayed(value, *args, **kwargs):
        if value is plan:
            started.set()
            assert release.wait(10)
            assert not closed.is_set(), 'Plan scratch was closed while prepare still owned it'
        return real_prepare(value, *args, **kwargs)

    def close(value):
        if value is plan:
            closed.set()
        real_close(value)

    monkeypatch.setattr(TransformPlan, 'prepare', delayed)
    monkeypatch.setattr(TransformPlan, 'close', close)
    dialog.apply_button.click()
    job = dialog.job
    try:
        assert started.wait(10)
        if cancel == 'stop':
            dialog.stop_button.click()
        elif cancel == 'global':
            window.cancel_operations()
        elif cancel == 'operation':
            dialog.transform.setCurrentIndex(dialog.transform.findData('upper'))
        elif cancel == 'close':
            dialog.reject()
        else:
            window.close()
        assert not closed.is_set()
        release.set()
        with pytest.raises(CancelledError):
            job[1].result(timeout=15)
        assert closed.wait(5)
        settle(window)
        assert window.history_pos == 0 and not window.model.edits
    finally:
        release.set()


@pytest.mark.parametrize('change', ['stop', 'global', 'close', 'source', 'type'])
def test_complete_unpublished_batch_is_disposed_with_retained_future(window, monkeypatch, change):
    select(window)
    dialog = preview(window)
    original_store = window.model.edits.store.path
    prepare = TransformPlan.prepare
    started, release = Event(), Event()
    stores = []

    def delayed(plan, *args, **kwargs):
        batch = prepare(plan, *args, **kwargs)
        stores.append(batch.after.store.path)
        started.set()
        assert release.wait(10)
        return batch

    monkeypatch.setattr(TransformPlan, 'prepare', delayed)
    dialog.apply_button.click()
    future = dialog.job[1]
    try:
        assert started.wait(10)
        assert stores[0] != original_store and stores[0].exists()
        if change == 'stop':
            dialog.stop()
        elif change == 'global':
            window.cancel_operations()
        elif change == 'close':
            dialog.reject()
        elif change == 'source':
            with window.path.open('a', encoding='utf-8') as output:
                output.write('9999,keep,late,late\n')
        else:
            window.selection = replace(window.selection, column_types=(('note', 'integer', False),))
        release.set()
        try:
            future.result(timeout=15)
        except (CancelledError, ValueError):
            pass
        settle(window)
        assert not stores[0].exists() and original_store.exists()
        assert not window.model.edits and window.history_pos == 0
    finally:
        release.set()


@pytest.mark.parametrize('operation', ['preview', 'apply'])
def test_closed_document_worker_keeps_saved_base_until_it_stops(window, environment, monkeypatch, operation):
    app, _ = environment
    window.edit_batch({(0, 3): 'saved edit'})
    window.save_document()
    settle(window)
    assert window.source_snapshot is not None
    base = Path(window.source_snapshot.name) / 'source.csv'
    released = Event()
    lease = weakref.ref(window.source_snapshot)
    finalizer = weakref.finalize(window.source_snapshot, released.set)
    select(window)
    dialog = open_dialog(window)
    started, release = Event(), Event()
    if operation == 'preview':
        calculate = transform_ui.preview_transform

        def delayed(*args, **kwargs):
            started.set()
            assert release.wait(10)
            return calculate(*args, **kwargs)

        monkeypatch.setattr(transform_ui, 'preview_transform', delayed)
        dialog.preview()
    else:
        dialog.preview()
        settle(window)
        calculate = TransformPlan.prepare

        def delayed(*args, **kwargs):
            started.set()
            assert release.wait(10)
            return calculate(*args, **kwargs)

        monkeypatch.setattr(TransformPlan, 'prepare', delayed)
        dialog.apply_button.click()
    future = dialog.job[1]
    try:
        assert started.wait(10)
        window.close()
        del dialog
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        gc.collect()
        assert lease() is not None and base.exists()
        release.set()
        with pytest.raises(CancelledError):
            future.result(timeout=15)
        gc.collect()
        assert released.wait(5), 'A retained cancelled Future kept the saved-base lease'
        assert not base.exists() and not finalizer.alive
    finally:
        release.set()


@pytest.mark.parametrize('late_error', [False, True])
def test_stale_preview_success_and_error_are_guarded_before_reporting(window, monkeypatch, late_error):
    select(window)
    real = transform_ui.preview_transform
    started, release = Event(), Event()

    def delayed(*args, **kwargs):
        started.set()
        assert release.wait(10)
        if late_error:
            raise OSError('obsolete backend failure')
        return real(*args, **kwargs)

    monkeypatch.setattr(transform_ui, 'preview_transform', delayed)
    dialog = open_dialog(window)
    dialog.preview()
    try:
        assert started.wait(10)
        window.selection = replace(window.selection, column_types=(('note', 'integer', False),))
        release.set()
        settle(window)
        assert dialog.plan is None and 'changed' in dialog.message.text()
        assert 'obsolete' not in dialog.message.text() and not window.model.edits
    finally:
        release.set()


@pytest.mark.parametrize('late_error', [False, True])
def test_changed_options_can_retry_while_obsolete_work_finishes(window, monkeypatch, late_error):
    select(window)
    real = transform_ui.preview_transform
    started, release = Event(), Event()
    calls = []

    def delayed(*args, **kwargs):
        calls.append(args[4].operation)
        if len(calls) == 1:
            started.set()
            assert release.wait(10)
            if late_error:
                raise OSError('obsolete option failure')
        return real(*args, **kwargs)

    monkeypatch.setattr(transform_ui, 'preview_transform', delayed)
    dialog = open_dialog(window)
    dialog.preview()
    old = dialog.job[1]
    try:
        assert started.wait(10)
        dialog.transform.setCurrentIndex(dialog.transform.findData('upper'))
        dialog.preview()
        release.set()
        settle(window)
        assert old.done() and calls == ['strip', 'upper']
        assert dialog.plan.spec.operation == 'upper'
        assert 'obsolete' not in dialog.message.text() and dialog.apply_button.isEnabled()
        assert dialog.table.item(0, 3).text() == '  VALUE-0  '
    finally:
        release.set()


def test_refresh_gui_failure_rolls_back_view_history_and_snapshot(window, environment, monkeypatch):
    _, messages = environment
    window.edit_batch({(0, 3): 'saved hidden edit'})
    window.save_document()
    settle(window)
    assert window.source_snapshot is not None
    window.load_view(window.path, Selection(sort_column='id', descending=True,
                                           sort_types=(('id', 'integer'),)))
    settle(window)
    select(window)
    dialog = preview(window)
    result, rows = window.result, window.model.rows.copy()
    edits, snapshot = window.model.edits, window.source_snapshot
    history, position = window.history.copy(), window.history_pos
    real_pins = window.table.set_pins
    prepare = TransformPlan.prepare
    failed = []
    stores = []

    def prepared(plan, *args, **kwargs):
        batch = prepare(plan, *args, **kwargs)
        stores.append(batch.after.store.path)
        return batch

    def fail_once(names):
        if not failed:
            failed.append(window.result)
            raise RuntimeError('injected transformation refresh failure')
        real_pins(names)

    monkeypatch.setattr(window.table, 'set_pins', fail_once)
    monkeypatch.setattr(TransformPlan, 'prepare', prepared)
    apply(window, dialog)
    assert messages == ['injected transformation refresh failure']
    assert window.result is result and result.path.exists() and not failed[0].path.exists()
    assert window.model.rows == rows and window.model.edits == edits
    assert window.source_snapshot is snapshot and window.next_row_id == NEW_ROW
    assert window.history_pos == position and window.history == history
    assert window.pending_paste is None
    assert stores and not stores[0].exists()


@pytest.mark.parametrize('action', ['cancel', 'close'])
def test_pending_first_page_cancel_or_close_releases_batch_after_reader_stops(window, monkeypatch, action):
    window.load_view(window.path, Selection(exact_filters=(('bucket', 'equals', 'keep'),),
                                           visible_columns=('note',)))
    settle(window)
    select(window, 0, 0)
    dialog = preview(window)
    prior_rows, prior_store = window.model.rows.copy(), window.model.edits.store.path
    started, release = Event(), Event()
    read_page = ui.read_editable_page

    def delayed(*args, **kwargs):
        value = read_page(*args, **kwargs)
        started.set()
        assert release.wait(10)
        return value

    monkeypatch.setattr(ui, 'read_editable_page', delayed)
    dialog.apply_button.click()
    window.range_job[1].result(timeout=15)
    window.collect_reads()
    try:
        assert started.wait(10) and window.pending_paste is not None
        batch = window.pending_paste['batch']
        store = batch.after.store.path
        future = window.view_job[1]
        closed = Event()
        close_batch = batch.close

        def dispose():
            close_batch()
            closed.set()

        monkeypatch.setattr(batch, 'close', dispose)
        assert store.exists() and store != prior_store
        if action == 'cancel':
            window.cancel_operations()
        else:
            window.close()
        assert store.exists(), 'Refresh reader still owns the batch store'
        release.set()
        try:
            future.result(timeout=15)
        except CancelledError:
            pass
        settle(window)
        assert closed.wait(5)
        assert not store.exists() and window.pending_paste is None
        if action == 'cancel':
            assert window.model.rows == prior_rows and window.history_pos == 0
            assert not window.model.edits and prior_store.exists() and window.model.editable
    finally:
        release.set()


def test_queued_preview_cancel_and_other_tab_stays_usable(environment, tmp_path, monkeypatch):
    workspace = WorkspaceWindow()
    first = workspace.tabs.widget(0)
    second = workspace.add_document_tab()
    source = tmp_path / 'queued.csv'
    source.write_text('value\n  first  \n  second  \n', encoding='utf-8')
    first.load_view(source, Selection(), new_file=True)
    settle(first)
    second.load_view(source, Selection(), new_file=True)
    settle(second)
    started, release = Event(), Event()

    def block():
        started.set()
        assert release.wait(10)

    blocking = workspace.heavy_executor.submit(block)
    calls = []
    monkeypatch.setattr(transform_ui, 'preview_transform', lambda *args, **kwargs: calls.append(args))
    try:
        assert started.wait(10)
        dialog = open_dialog(first)
        dialog.preview()
        token, future = dialog.job
        assert not future.running() and 'Queued' in dialog.message.text()
        workspace.tabs.setCurrentWidget(second)
        select(second, 0, 0)
        assert second.table.currentIndex().isValid() and dialog.isVisible()
        first.cancel_operations()
        assert token.cancelled and future.cancelled() and first.range_job is None
        assert dialog.preview_button.isEnabled() and dialog.message.text() == 'Cancelled'
        assert not calls and not first.model.edits
    finally:
        release.set()
        blocking.result(timeout=15)
        workspace.close()
        workspace.heavy_executor.shutdown(wait=True)
        for document in (first, second):
            document.executor.shutdown(wait=True)
        workspace.deleteLater()

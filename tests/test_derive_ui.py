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
    Qt,
)
from PySide6.QtWidgets import QApplication, QMessageBox

from csv_workbench import derive_ui, ui
from csv_workbench.core import DELETED_COLUMN, Selection
from csv_workbench.derive import DerivePlan
from csv_workbench.edits import NEW_ROW, DiskBatch, DiskEdits
from csv_workbench.recovery import RecoveryJournal, checkpoint_data, read_checkpoint
from csv_workbench.selection_range import VirtualRange
from csv_workbench.transforms import PreviewValue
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
    raise AssertionError('Derived-column jobs did not settle')


@pytest.fixture
def environment(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['derive-test', '-platform', 'offscreen'])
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
        writer.writerows((i, 'keep' if i % 2 else 'hide', f'item|{i}|tail', f'secret-{i}')
                         for i in range(1501))
    document = MainWindow()
    document.load_view(source, Selection(), new_file=True)
    settle(document)
    yield document
    document.close()
    document.executor.shutdown(wait=True)
    document.deleteLater()


def open_dialog(document, *, column='note', operation='split', names=None):
    document.derive_columns(column)
    dialog = document.derive_dialog
    assert dialog is not None
    dialog.transform.setCurrentIndex(dialog.transform.findData(operation))
    if names is not None:
        dialog.names.setPlainText('\n'.join(names))
    return dialog


def preview(document, dialog=None, **options):
    dialog = dialog or open_dialog(document, **options)
    dialog.preview_button.click()
    settle(document)
    assert dialog.plan is not None, dialog.message.text()
    return dialog


def apply(document, dialog):
    assert dialog.apply_button.isEnabled(), dialog.message.text()
    dialog.apply_button.click()
    settle(document)
    assert document.derive_dialog is None


def checked(dialog):
    return tuple(dialog.columns.item(i).data(Qt.ItemDataRole.UserRole)
                 for i in range(dialog.columns.count())
                 if dialog.columns.item(i).checkState() == Qt.CheckState.Checked)


def test_opening_does_not_scan_and_scope_ignores_cell_selection(window, monkeypatch):
    calls = []
    monkeypatch.setattr(derive_ui, 'prepare_derivation', lambda *a, **k: calls.append((a, k)))
    window.table.setCurrentIndex(window.model.index(2, 2))
    window.model.virtual_range = VirtualRange(0, 1400, ('id',))
    dialog = open_dialog(window)
    assert not calls and dialog.plan is None and dialog.job is None
    assert not dialog.apply_button.isEnabled() and dialog.preview_button.isEnabled()
    assert dialog.windowModality() == Qt.WindowModality.NonModal
    assert dialog.source.currentData() == 'note'
    assert dialog.names.toPlainText() == 'note_part1\nnote_part2'
    assert 'every document row' in dialog.scope_note.text()
    assert 'filtered-out and unloaded' in dialog.scope_note.text()
    assert 'unsaved edits' in dialog.scope_note.text()
    assert dialog.scope_note.textFormat() == Qt.TextFormat.PlainText
    assert dialog.message.textFormat() == Qt.TextFormat.PlainText
    assert dialog.table.editTriggers() == dialog.table.EditTrigger.NoEditTriggers
    dialog.apply()
    assert not calls and window.history_pos == 0


def test_preview_is_background_bounded_and_does_not_modify_document(window, monkeypatch):
    prepare = derive_ui.prepare_derivation
    threads = []

    def calculate(*args, **kwargs):
        threads.append(current_thread())
        return prepare(*args, **kwargs)

    monkeypatch.setattr(derive_ui, 'prepare_derivation', calculate)
    dialog = preview(window)
    assert dialog.plan.scanned_rows == 1501 and dialog.plan.cells == 3002
    assert dialog.plan.nulls == dialog.plan.errors == 0
    assert dialog.table.rowCount() == 100 and dialog.table.columnCount() == 4
    assert '1,501 document rows' in dialog.message.text()
    assert '3,002 output cells' in dialog.message.text()
    assert '100 rows' in dialog.message.text() and 'one Undo' in dialog.message.text()
    assert dialog.table.item(0, 1).text() == 'note = item|0|tail'
    assert dialog.table.item(0, 2).text() == 'note_part1 = item; note_part2 = 0|tail'
    assert threads and all(thread is not main_thread() for thread in threads)
    assert not window.model.edits and window.history_pos == 0
    assert window.source_headers == ['id', 'bucket', 'note', 'hidden']


def test_split_all_rows_includes_filtered_hidden_edits_insertions_and_deletions(window):
    window.edit_batch({(1300, 2): 'changed|1300|rest', (1499, DELETED_COLUMN): '1',
                       (NEW_ROW, 0): '2001', (NEW_ROW, 1): 'keep',
                       (NEW_ROW, 2): 'inserted|2001|rest', (NEW_ROW, 3): 'new-secret'})
    settle(window)
    selection = Selection(filters=(('bucket', 'keep'),), sort_column='id', descending=True,
                          sort_types=(('id', 'integer'),), visible_columns=('id', 'bucket'),
                          column_order=('id', 'bucket'), pinned_columns=('id',))
    window.load_view(window.path, selection)
    settle(window)
    prior = dict(window.model.edits.items())
    dialog = preview(window, names=('first', 'remaining'))
    assert dialog.plan.scanned_rows == 1501 and dialog.plan.cells == 3002
    assert dialog.source.findData('hidden') >= 0  # Hidden fields remain valid recipe inputs.
    apply(window, dialog)
    assert window.source_headers == ['id', 'bucket', 'note', 'hidden', 'first', 'remaining']
    assert window.model.edits[(1300, 4)] == 'changed'
    assert window.model.edits[(1300, 5)] == '1300|rest'
    assert window.model.edits[(NEW_ROW, 4)] == 'inserted'
    assert window.model.edits[(1500, 5)] == '1500|tail'
    assert (1499, 4) not in window.model.edits
    assert window.selection.filters == selection.filters
    assert window.selection.sort_column == selection.sort_column
    assert window.selection.pinned_columns == selection.pinned_columns
    assert window.history_pos == 2 and isinstance(window.history[-1], DiskBatch)
    window.move_history(-1)
    settle(window)
    assert window.source_headers == ['id', 'bucket', 'note', 'hidden']
    assert dict(window.model.edits.items()) == prior and window.history_pos == 1
    window.move_history(1)
    settle(window)
    assert window.model.edits[(1300, 4)] == 'changed' and window.history_pos == 2
    window.save_document()
    settle(window)
    with window.path.open(encoding='utf-8', newline='') as source:
        rows = {row['id']: row for row in csv.DictReader(source)}
    assert len(rows) == 1501 and '1499' not in rows
    assert rows['1300']['first'] == 'changed' and rows['2001']['remaining'] == '2001|rest'
    assert rows['0']['remaining'] == '0|tail' and rows['0']['hidden'] == 'secret-0'


def test_combine_order_is_explicit_and_nullable_values_are_distinct(window):
    window.edit_batch({(0, 0): None, (1, 0): '', (2, 0): 'NULL'})
    settle(window)
    dialog = open_dialog(window, operation='combine', names=('joined',))
    assert checked(dialog) == ('id', 'bucket')
    dialog.columns.setCurrentRow(1)
    dialog.up_button.click()
    assert checked(dialog) == ('bucket', 'id')
    dialog.separator.setText(r'\t')  # Literal characters, not TSV escape conversion.
    preview(window, dialog)
    assert dialog.plan.nulls == 1 and dialog.table.item(0, 2).text() == 'joined = NULL'
    assert dialog.table.item(1, 1).text() == 'bucket = keep; id = ""'
    assert dialog.table.item(1, 2).text() == r'joined = keep\t'
    assert dialog.table.item(2, 1).text() == 'bucket = hide; id = NULL (text)'
    apply(window, dialog)
    assert window.model.rows[0][4] is None  # NULL is the new column's sparse default.
    assert window.model.edits[(1, 4)] == r'keep\t'
    assert window.model.edits[(1500, 4)] == r'hide\t1500'


def test_calculate_exact_decimal_half_even_and_materialized_values(window):
    window.edit_batch({(0, 0): '9007199254740993', (1, 0): '0.1', (2, 0): None})
    settle(window)
    dialog = open_dialog(window, operation='calculate', names=('amount',))
    dialog.expression.setText('col("id") * 0.1 + 1 / 8')
    dialog.scale.setValue(2)
    preview(window, dialog)
    assert dialog.plan.columns == ('id',) and dialog.plan.nulls == 1
    assert dialog.table.item(0, 2).text() == 'amount = 900719925474099.42'
    assert dialog.table.item(1, 2).text() == 'amount = 0.13'
    assert 'half to even' in dialog.operation_note.text()
    apply(window, dialog)
    assert window.model.edits[(1500, 4)] == '150.12'
    window.edit_batch({(1500, 0): '2000'})
    settle(window)
    assert window.model.edits[(1500, 4)] == '150.12'  # No live formulas.


def test_errors_outside_preview_block_apply_until_fresh_successful_preview(window):
    window.edit_batch({(1301, 0): 'not a decimal', (1401, 0): ''})
    settle(window)
    dialog = open_dialog(window, operation='calculate', names=('number',))
    dialog.expression.setText('col("id") / 3')
    preview(window, dialog)
    assert dialog.plan.errors == 2 and dialog.plan.scanned_rows == 1501
    assert dialog.plan.nulls == 0
    assert dialog.table.rowCount() == 100 and not dialog.apply_button.isEnabled()
    error_rows = [row for row, item in enumerate(dialog.plan.preview) if item.error]
    assert error_rows  # Include a late invalid row even outside the ordinary preview window.
    assert all(dialog.table.item(row, 2).text() == 'Not generated (row error)'
               and dialog.table.item(row, 3).text() for row in error_rows)
    assert '2 rows with errors' in dialog.message.text() and 'Correct the errors' in dialog.message.text()
    dialog.apply()
    assert window.history_pos == 1 and len(window.source_headers) == 4
    dialog.expression.setText('1 / 3')
    assert dialog.plan is None and not dialog.apply_button.isEnabled()
    preview(window, dialog)
    assert not dialog.plan.errors and dialog.table.item(0, 2).text() == 'number = 0.333333'
    apply(window, dialog)
    assert window.model.edits[(1401, 4)] == '0.333333'


@pytest.mark.parametrize('operation,names,separator,expression', [
    ('split', ('x', 'x'), '|', ''),
    ('split', ('x', 'X'), '|', ''),
    ('split', ('x',), '', ''),
    ('split', (), '|', ''),
    ('split', tuple(f'n{i}' for i in range(17)), '|', ''),
    ('combine', ('x', 'y'), '|', ''),
    ('calculate', ('x',), '', '__import__("os")'),
    ('calculate', ('x',), '', 'col("id") ** 2'),
])
def test_invalid_recipe_does_not_start_a_worker(window, monkeypatch, operation, names,
                                               separator, expression):
    dialog = open_dialog(window, operation=operation, names=names)
    dialog.separator.setText(separator)
    dialog.expression.setText(expression)
    calls = []
    monkeypatch.setattr(derive_ui, 'prepare_derivation', lambda *a, **k: calls.append((a, k)))
    dialog.preview()
    assert dialog.job is None and dialog.plan is None and not calls
    assert not dialog.apply_button.isEnabled() and window.history_pos == 0


def test_long_plain_text_names_and_values_have_bounded_four_column_preview(window):
    name = '<b>column</b>' + 'z' * 5000
    source = window.path.parent / 'long.csv'
    with source.open('w', encoding='utf-8', newline='') as output:
        writer = csv.writer(output)
        writer.writerow((name,))
        writer.writerow(('NULL|' + 'é' * 5000,))
    window.load_view(source, Selection(), new_file=True)
    settle(window)
    dialog = preview(window, column=name, names=('<b>first</b>', 'remainder'))
    assert len(dialog.source.currentText()) < 180 and dialog.source.currentData() == name
    assert dialog.table.columnCount() == 4 and dialog.table.rowCount() == 1
    assert '5,005 characters' in dialog.table.item(0, 1).text()
    assert '<b>first</b> = NULL (text)' in dialog.table.item(0, 2).text()
    assert '5,000 characters' in dialog.table.item(0, 2).text()
    assert len(dialog.table.item(0, 1).text()) < 2200
    assert len(dialog.table.item(0, 2).text()) < 2200
    assert dialog.message.textFormat() == Qt.TextFormat.PlainText


def test_preview_cells_distinguishes_null_empty_text_and_explicit_truncation():
    values = (PreviewValue(None, 0, False), PreviewValue('', 0, False),
              PreviewValue('NULL', 4, False), PreviewValue('x' * 1024, 5000, True))
    text = derive_ui.preview_cells(('missing', 'empty', 'text', 'long'), values)
    assert text.startswith('missing = NULL; empty = ""; text = NULL (text); long = ')
    assert '[truncated; 5,000 characters]' in text


@pytest.mark.parametrize('pinned', [False, True])
def test_header_action_targets_normal_and_pinned_columns(window, monkeypatch, pinned):
    window.selection = replace(window.selection, pinned_columns=('note',) if pinned else ())
    window.table.set_pins(window.selection.pinned_columns)
    window.update_status()
    header = (window.table.pinned if pinned else window.table).horizontalHeader()
    chosen = []

    class Menu(ui.QMenu):
        def exec(self, *_):
            action = next(action for action in self.actions() if action.text() == 'Derive Columns…')
            chosen.append(action.isEnabled())
            return action

    monkeypatch.setattr(ui, 'QMenu', Menu)
    section = window.model.headers.index('note')
    window.column_layout_menu(QPoint(header.sectionViewportPosition(section) + 1, 4), header)
    assert chosen == [True] and window.derive_dialog.source.currentData() == 'note'


@pytest.mark.parametrize('change', ['source', 'snapshot', 'edit', 'store', 'filter', 'type', 'format', 'schema'])
def test_context_changes_prevent_old_preview_application(window, change):
    dialog = preview(window)
    candidate = dialog.plan.batch.after.store.path
    original_snapshot = window.source_snapshot
    if change == 'source':
        with window.path.open('a', encoding='utf-8') as output:
            output.write('9999,keep,late,late\n')
    elif change == 'snapshot':
        window.source_snapshot = object()
    elif change == 'edit':
        window.edit_batch({(0, 2): 'another'})
        settle(window)
    elif change == 'store':
        window.model.edits = DiskEdits()
    elif change == 'filter':
        window.selection = replace(window.selection, filters=(('bucket', 'keep'),))
    elif change == 'type':
        window.selection = replace(window.selection, column_types=(('note', 'integer', False),))
    elif change == 'format':
        window.csv_format = replace(window.csv_format, delimiter=';')
    else:
        window.source_headers = [*window.source_headers, 'other']
    try:
        history = window.history_pos
        dialog.apply()
        assert dialog.plan is None and 'changed' in dialog.message.text()
        assert not candidate.exists() and window.history_pos == history
    finally:
        window.source_snapshot = original_snapshot


def test_recipe_change_and_close_discard_materialized_preview(window):
    dialog = preview(window)
    first = dialog.plan.batch.after.store.path
    assert first.exists()
    dialog.names.setPlainText('different\nremaining')
    assert not first.exists() and dialog.plan is None
    assert not dialog.apply_button.isEnabled() and window.history_pos == 0
    preview(window, dialog)
    second = dialog.plan.batch.after.store.path
    dialog.reject()
    assert not second.exists() and window.derive_dialog is None and window.history_pos == 0


@pytest.mark.parametrize('action', ['stop', 'global', 'recipe', 'close', 'document'])
def test_late_preview_cancel_cleans_candidate_without_publication(window, monkeypatch, action):
    prepare, close = derive_ui.prepare_derivation, DerivePlan.close
    started, release, closed = Event(), Event(), Event()
    stores = []

    def delayed(*args, **kwargs):
        value = prepare(*args, **kwargs)
        stores.append(value.batch.after.store.path)
        started.set()
        assert release.wait(10)
        return value

    def cleanup(plan):
        closed.set()
        close(plan)

    monkeypatch.setattr(derive_ui, 'prepare_derivation', delayed)
    monkeypatch.setattr(DerivePlan, 'close', cleanup)
    dialog = open_dialog(window)
    dialog.preview()
    future = dialog.job[1]
    try:
        assert started.wait(10)
        if action == 'stop':
            dialog.stop()
        elif action == 'global':
            window.cancel_operations()
        elif action == 'recipe':
            dialog.separator.setText(':')
        elif action == 'close':
            dialog.reject()
        else:
            window.close()
        release.set()
        with pytest.raises(CancelledError):
            future.result(timeout=15)
        settle(window)
        assert closed.wait(5) and not stores[0].exists()
        assert dialog.job is None and dialog.plan is None
        assert not window.model.edits and window.history_pos == 0
    finally:
        release.set()


@pytest.mark.parametrize('action', ['stop', 'global', 'recipe', 'close', 'document'])
def test_apply_cancel_keeps_plan_alive_until_worker_stops(window, monkeypatch, action):
    dialog = preview(window)
    plan = dialog.plan
    prepare, close = DerivePlan.prepare, DerivePlan.close
    started, release, closed = Event(), Event(), Event()
    store = plan.batch.after.store.path

    def delayed(value, *args, **kwargs):
        if value is plan:
            started.set()
            assert release.wait(10)
            assert not closed.is_set(), 'Candidate closed while worker still owns it'
        return prepare(value, *args, **kwargs)

    def cleanup(value):
        if value is plan:
            closed.set()
        close(value)

    monkeypatch.setattr(DerivePlan, 'prepare', delayed)
    monkeypatch.setattr(DerivePlan, 'close', cleanup)
    dialog.apply()
    future = dialog.job[1]
    try:
        assert started.wait(10)
        if action == 'stop':
            dialog.stop()
        elif action == 'global':
            window.cancel_operations()
        elif action == 'recipe':
            dialog.names.setPlainText('other')
        elif action == 'close':
            dialog.reject()
        else:
            window.close()
        assert not closed.is_set() and store.exists()
        release.set()
        with pytest.raises(CancelledError):
            future.result(timeout=15)
        assert closed.wait(5)
        settle(window)
        assert not store.exists() and not window.model.edits and window.history_pos == 0
    finally:
        release.set()


@pytest.mark.parametrize('change', ['stop', 'close', 'source', 'filter'])
def test_completed_unpublished_batch_is_disposed_with_retained_future(window, monkeypatch, change):
    dialog = preview(window)
    prepare = DerivePlan.prepare
    started, release = Event(), Event()
    stores = []
    original = window.model.edits.store.path

    def delayed(plan, *args, **kwargs):
        batch = prepare(plan, *args, **kwargs)
        stores.append(batch.after.store.path)
        started.set()
        assert release.wait(10)
        return batch

    monkeypatch.setattr(DerivePlan, 'prepare', delayed)
    dialog.apply()
    future = dialog.job[1]
    try:
        assert started.wait(10) and stores[0].exists()
        if change == 'stop':
            dialog.stop()
        elif change == 'close':
            dialog.reject()
        elif change == 'source':
            with window.path.open('a', encoding='utf-8') as output:
                output.write('9999,keep,late,late\n')
        else:
            window.selection = replace(window.selection, filters=(('bucket', 'keep'),))
        release.set()
        try:
            future.result(timeout=15)
        except (CancelledError, ValueError):
            pass
        settle(window)
        assert not stores[0].exists() and original.exists()
        assert not window.model.edits and window.history_pos == 0
    finally:
        release.set()


@pytest.mark.parametrize('late_error', [False, True])
def test_stale_preview_is_guarded_before_success_or_backend_error(window, monkeypatch, late_error):
    prepare = derive_ui.prepare_derivation
    started, release = Event(), Event()

    def delayed(*args, **kwargs):
        started.set()
        assert release.wait(10)
        if late_error:
            raise OSError('obsolete backend failure')
        return prepare(*args, **kwargs)

    monkeypatch.setattr(derive_ui, 'prepare_derivation', delayed)
    dialog = open_dialog(window)
    dialog.preview()
    try:
        assert started.wait(10)
        window.selection = replace(window.selection, filters=(('bucket', 'keep'),))
        release.set()
        settle(window)
        assert dialog.plan is None and 'changed' in dialog.message.text()
        assert 'obsolete' not in dialog.message.text() and not window.model.edits
    finally:
        release.set()


@pytest.mark.parametrize('operation', ['preview', 'apply'])
def test_closed_document_worker_releases_saved_base_even_with_retained_future(
        window, environment, monkeypatch, operation):
    app, _ = environment
    window.edit_batch({(0, 3): 'saved edit'})
    window.save_document()
    settle(window)
    assert window.source_snapshot is not None
    base = Path(window.source_snapshot.name) / 'source.csv'
    released = Event()
    lease = weakref.ref(window.source_snapshot)
    finalizer = weakref.finalize(window.source_snapshot, released.set)
    dialog = open_dialog(window)
    started, release = Event(), Event()
    if operation == 'preview':
        calculate = derive_ui.prepare_derivation

        def delayed(*args, **kwargs):
            started.set()
            assert release.wait(10)
            return calculate(*args, **kwargs)

        monkeypatch.setattr(derive_ui, 'prepare_derivation', delayed)
        dialog.preview()
    else:
        preview(window, dialog)
        calculate = DerivePlan.prepare

        def delayed(value, *args, **kwargs):
            started.set()
            assert release.wait(10)
            return calculate(value, *args, **kwargs)

        monkeypatch.setattr(DerivePlan, 'prepare', delayed)
        dialog.apply()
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


def test_queued_cancel_and_inactive_tab_apply_are_isolated(environment, tmp_path, monkeypatch):
    workspace = WorkspaceWindow()
    first = workspace.tabs.widget(0)
    second = workspace.add_document_tab()
    source = tmp_path / 'queued.csv'
    source.write_text('a,b\n1,2\n3,4\n', encoding='utf-8')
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
    prepare = derive_ui.prepare_derivation
    monkeypatch.setattr(derive_ui, 'prepare_derivation', lambda *a, **k: calls.append((a, k)))
    try:
        assert started.wait(10)
        workspace.tabs.setCurrentWidget(first)
        dialog = open_dialog(first, column='a')
        dialog.preview()
        token, future = dialog.job
        assert not future.running() and 'Queued' in dialog.message.text()
        workspace.tabs.setCurrentWidget(second)
        first.cancel_operations()
        assert token.cancelled and future.cancelled() and not calls
        assert dialog.message.text() == 'Cancelled' and not dialog.preview_button.isEnabled()
        second.edit_batch({(0, 0): 'second-tab edit'})
        settle(second)
        assert second.model.edits[(0, 0)] == 'second-tab edit'
        release.set()
        blocking.result(timeout=15)
        monkeypatch.setattr(derive_ui, 'prepare_derivation', prepare)
        workspace.tabs.setCurrentWidget(first)
        dialog.update_actions()
        preview(first, dialog)
        workspace.tabs.setCurrentWidget(second)
        dialog.update_actions()
        assert not dialog.apply_button.isEnabled()
        dialog.apply()
        assert first.history_pos == 0 and second.history_pos == 1
        workspace.tabs.setCurrentWidget(first)
        dialog.update_actions()
        apply(first, dialog)
        assert first.history_pos == 1 and workspace.tabs.currentWidget() is first
    finally:
        release.set()
        blocking.result(timeout=15)
        workspace.close()
        workspace.heavy_executor.shutdown(wait=True)
        for document in (first, second):
            document.executor.shutdown(wait=True)
            document.deleteLater()
        workspace.deleteLater()


def test_recovery_keeps_derived_schema_and_one_undo_operation(window, tmp_path):
    window.edit_batch({(0, 2): 'edited|tail'})
    settle(window)
    apply(window, preview(window, names=('part1', 'part2')))
    data = checkpoint_data(
        window.path, window.selection, window.csv_format, window.revision,
        window.source_headers, window.model.edits, window.history, window.history_pos,
        window.clean_pos, window.next_row_id, saved=window.saved_edits,
    )
    journal = RecoveryJournal(tmp_path / 'roundtrip')
    restored = None
    try:
        journal.write(data, window.source_snapshot).result(timeout=10)
        record = read_checkpoint(journal.directory)
        restored = MainWindow()
        restored.load_view(record.source, record.selection, new_file=True,
                           fmt=record.fmt, recovery=record)
        settle(restored)
        assert restored.source_headers[-2:] == ['part1', 'part2']
        assert restored.model.edits[(0, 4)] == 'edited' and restored.history_pos == 2
        restored.move_history(-1)
        settle(restored)
        assert restored.source_headers == ['id', 'bucket', 'note', 'hidden']
        assert dict(restored.model.edits.items()) == {(0, 2): 'edited|tail'}
        restored.move_history(1)
        settle(restored)
        assert restored.model.edits[(1500, 5)] == '1500|tail'
    finally:
        if restored is not None:
            restored.close()
            restored.executor.shutdown(wait=True)
            restored.deleteLater()
        journal.close(discard=True).result(timeout=10)


@pytest.mark.parametrize('empty', [False, True])
def test_zero_rows_and_all_null_outputs_still_publish_schema_and_undo(window, empty):
    if empty:
        source = window.path.parent / 'empty.csv'
        source.write_text('note\n', encoding='utf-8')
        window.load_view(source, Selection(), new_file=True)
    else:
        window.edit_batch({(i, 2): None for i in range(1501)})
    settle(window)
    headers, position = list(window.source_headers), window.history_pos
    dialog = preview(window, names=('first', 'second'))
    assert dialog.plan.scanned_rows == (0 if empty else 1501)
    assert dialog.plan.nulls == (0 if empty else 3002)
    assert dialog.apply_button.isEnabled() and dialog.plan.batch is not None
    apply(window, dialog)
    assert window.source_headers == [*headers, 'first', 'second']
    assert window.history_pos == position + 1
    assert isinstance(window.history[-1], DiskBatch)
    if not empty:
        assert window.model.rows[0][-2:] == (None, None)
    window.move_history(-1)
    settle(window)
    assert window.source_headers == headers and window.history_pos == position
    window.move_history(1)
    settle(window)
    assert window.source_headers[-2:] == ['first', 'second']


def stable_document(document):
    return (document.selection, tuple(document.source_headers), document.model.edits.copy(),
            document.saved_edits.copy(), document.applied_edits.copy(),
            list(document.history), document.history_pos, document.clean_pos,
            list(document.model.rows), document.source_snapshot, document.next_row_id)


@pytest.mark.parametrize('action', ['cancel', 'source', 'worker-error', 'gui-error'])
def test_schema_publication_failure_preserves_document_history_and_owned_store(
        window, environment, monkeypatch, action):
    _, messages = environment
    window.edit_batch({(0, 3): 'saved hidden edit'})
    window.save_document()
    settle(window)
    window.edit_batch({(1, 2): 'redo edit'})
    window.move_history(-1)
    settle(window)
    window.load_view(window.path, Selection(filters=(('bucket', 'keep'),),
                                           visible_columns=('note', 'bucket'),
                                           pinned_columns=('note',)))
    settle(window)
    window.table.setCurrentIndex(window.model.index(5, 1))
    before = stable_document(window)
    current = window.table.currentIndex()
    previous_cell = (current.row(), current.column())
    dialog = preview(window, names=('first', 'second'))
    batch = dialog.plan.batch
    store = batch.after.store.path
    started, release, closed = Event(), Event(), Event()
    read_page, close, pins = ui.read_editable_page, batch.close, window.table.set_pins

    def delayed(*args, **kwargs):
        value = read_page(*args, **kwargs)
        started.set()
        assert release.wait(10)
        if action == 'worker-error':
            raise RuntimeError('injected derive first-page failure')
        return value

    def disposed():
        close()
        closed.set()

    failed = []

    def fail_once(names):
        if not failed:
            failed.append(True)
            raise RuntimeError('injected derive GUI refresh failure')
        pins(names)

    monkeypatch.setattr(ui, 'read_editable_page', delayed)
    monkeypatch.setattr(batch, 'close', disposed)
    if action == 'gui-error':
        monkeypatch.setattr(window.table, 'set_pins', fail_once)
    dialog.apply()
    window.range_job[1].result(timeout=15)
    window.collect_reads()
    future = window.view_job[1]
    try:
        assert started.wait(10) and store.exists() and window.derive_dialog is None
        assert stable_document(window) == before
        if action == 'cancel':
            window.cancel_operations()
        elif action == 'source':
            with window.path.open('a', encoding='utf-8') as output:
                output.write('9999,keep,late,late\n')
        release.set()
        try:
            future.result(timeout=15)
        except (CancelledError, OSError, ValueError, RuntimeError):
            pass
        settle(window)
        assert closed.wait(5) and not store.exists()
        assert stable_document(window) == before
        current = window.table.currentIndex()
        assert (current.row(), current.column()) == previous_cell
        assert window.pending_paste is None
        assert window.model.editable == (not window.source_changed)
        if action.endswith('error'):
            assert messages and 'injected derive' in messages[-1]
    finally:
        release.set()


def test_gui_publication_failure_restores_full_selection_scroll_and_column_metadata(
        window, environment, monkeypatch):
    app, messages = environment
    selection = Selection(
        filters=(('bucket', 'keep'),), pinned_columns=('id',),
        column_types=(('id', 'integer', False), ('note', 'text', True)),
        sort_types=(('id', 'integer'),),
        display_formats=(('id', 'number', 2, True, 'YYYY-MM-DD', False),))
    window.load_view(window.path, selection)
    settle(window)
    window.resize(900, 600)
    window.show()
    app.processEvents()
    settle(window)
    window.load_page(200, target_row=250, target_column=2, limit=600)
    settle(window)
    assert window.model.offset == 200 and window.has_more is False
    was_adjusting, window.adjusting = window.adjusting, True
    try:
        for column in range(window.model.columnCount()):
            window.table.setColumnWidth(column, 350)
        app.processEvents()
        buffered = QItemSelection(window.model.index(40, 0), window.model.index(60, 2))
        window.table.selectionModel().select(buffered,
                                             QItemSelectionModel.SelectionFlag.ClearAndSelect)
        window.table.selectionModel().setCurrentIndex(window.model.index(50, 2),
                                                       QItemSelectionModel.SelectionFlag.NoUpdate)
        span = VirtualRange(240, 650, ('id', 'note'))
        window.model.virtual_range = span
        vertical, horizontal = window.table.verticalScrollBar(), window.table.horizontalScrollBar()
        vertical.setValue(max(1, vertical.maximum() // 3))
        horizontal.setValue(max(1, horizontal.maximum() // 3))
    finally:
        window.adjusting = was_adjusting
    assert vertical.value() > 0 and horizontal.value() > 0
    before = stable_document(window)
    anchor = (window.model.offset, vertical.value(), horizontal.value(),
              window.table.currentIndex().row(), window.table.currentIndex().column())
    selected = [(r.top(), r.left(), r.bottom(), r.right())
                for r in window.table.selectionModel().selection()]
    metadata = (dict(window.model.column_types), dict(window.model.display_formats),
                set(window.model.filtered_columns), set(window.table.pinned_sections))
    dialog = preview(window, names=('first', 'second'))
    batch = dialog.plan.batch
    candidate = batch.after.store.path
    closed = Event()
    close, set_pins = batch.close, window.table.set_pins
    failed, edge_requests = [], []

    def fail_once(names):
        if not failed:
            failed.append(True)
            raise RuntimeError('injected derive full-selection refresh failure')
        set_pins(names)

    def dispose():
        close()
        closed.set()

    monkeypatch.setattr(window.table, 'set_pins', fail_once)
    monkeypatch.setattr(window, 'load_page', lambda *a, **k: edge_requests.append((a, k)))
    monkeypatch.setattr(batch, 'close', dispose)
    apply(window, dialog)
    assert closed.wait(5) and not candidate.exists()
    assert messages == ['injected derive full-selection refresh failure']
    assert stable_document(window) == before
    assert window.model.virtual_range == span
    assert [(r.top(), r.left(), r.bottom(), r.right())
            for r in window.table.selectionModel().selection()] == selected
    assert (window.model.offset, vertical.value(), horizontal.value(),
            window.table.currentIndex().row(), window.table.currentIndex().column()) == anchor
    assert (dict(window.model.column_types), dict(window.model.display_formats),
            set(window.model.filtered_columns), set(window.table.pinned_sections)) == metadata
    assert window.page_job is None and not edge_requests and not window.adjusting


def test_closing_during_schema_publication_keeps_saved_source_until_reader_stops(
        window, environment, monkeypatch):
    app, _ = environment
    window.edit_batch({(0, 3): 'saved hidden edit'})
    window.save_document()
    settle(window)
    base = Path(window.source_snapshot.name) / 'source.csv'
    source_lease = weakref.ref(window.source_snapshot)
    released = Event()
    finalizer = weakref.finalize(window.source_snapshot, released.set)
    dialog = preview(window)
    batch = dialog.plan.batch
    store = batch.after.store.path
    started, release, closed = Event(), Event(), Event()
    read_page, close = ui.read_editable_page, batch.close

    def delayed(*args, **kwargs):
        started.set()
        assert release.wait(10)
        assert base.exists(), 'Saved source deleted while its schema reader is running'
        return read_page(*args, **kwargs)

    def disposed():
        close()
        closed.set()

    monkeypatch.setattr(ui, 'read_editable_page', delayed)
    monkeypatch.setattr(batch, 'close', disposed)
    dialog.apply()
    window.range_job[1].result(timeout=15)
    window.collect_reads()
    future = window.view_job[1]
    try:
        assert started.wait(10)
        window.close()
        del dialog
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        gc.collect()
        assert source_lease() is not None and base.exists()
        assert store.exists(), 'Candidate deleted before its reader stops'
        release.set()
        with pytest.raises(CancelledError):
            future.result(timeout=15)
        assert closed.wait(5) and not store.exists()
        gc.collect()
        assert released.wait(5) and source_lease() is None
        assert not base.exists() and not finalizer.alive
    finally:
        release.set()


def test_queued_schema_publication_cancel_does_not_run_reader(environment, tmp_path, monkeypatch):
    workspace = WorkspaceWindow()
    document = workspace.tabs.widget(0)
    source = tmp_path / 'queued-publish.csv'
    source.write_text('note\none|two\nthree|four\n', encoding='utf-8')
    document.load_view(source, Selection(), new_file=True)
    settle(document)
    dialog = preview(document)
    store = dialog.plan.batch.after.store.path
    before = stable_document(document)
    dialog.apply()
    document.range_job[1].result(timeout=15)
    started, release = Event(), Event()

    def block():
        started.set()
        assert release.wait(10)

    blocking = workspace.heavy_executor.submit(block)
    calls = []
    monkeypatch.setattr(ui, 'read_editable_page', lambda *a, **k: calls.append((a, k)))
    try:
        assert started.wait(10)
        document.collect_reads()
        token, future = document.view_job
        assert not future.running() and store.exists()
        document.cancel_operations()
        assert future.cancelled() and token.cancelled
        settle(document)
        assert not store.exists() and stable_document(document) == before and not calls
    finally:
        release.set()
        blocking.result(timeout=15)
        workspace.close()
        workspace.heavy_executor.shutdown(wait=True)
        document.executor.shutdown(wait=True)
        document.deleteLater()
        workspace.deleteLater()


def test_inactive_schema_publication_does_not_change_active_tab_or_focus(
        environment, tmp_path, monkeypatch):
    app, _ = environment
    workspace = WorkspaceWindow()
    first = workspace.tabs.widget(0)
    second = workspace.add_document_tab()
    source = tmp_path / 'inactive.csv'
    source.write_text('note\none|two\nthree|four\n', encoding='utf-8')
    for document in (first, second):
        document.load_view(source, Selection(), new_file=True)
        settle(document)
    workspace.show()
    workspace.tabs.setCurrentWidget(first)
    dialog = preview(first)
    started, release = Event(), Event()
    read_page = ui.read_editable_page

    def delayed(*args, **kwargs):
        value = read_page(*args, **kwargs)
        started.set()
        assert release.wait(10)
        return value

    monkeypatch.setattr(ui, 'read_editable_page', delayed)
    dialog.apply()
    first.range_job[1].result(timeout=15)
    first.collect_reads()
    try:
        assert started.wait(10)
        workspace.tabs.setCurrentWidget(second)
        second.table.setCurrentIndex(second.model.index(1, 0))
        second.table.setFocus()
        app.processEvents()
        focus = QApplication.focusWidget()
        release.set()
        settle(first)
        assert first.source_headers[-2:] == ['note_part1', 'note_part2']
        assert workspace.tabs.currentWidget() is second and QApplication.focusWidget() is focus
        assert second.table.currentIndex().row() == 1 and second.history_pos == 0
    finally:
        release.set()
        workspace.close()
        workspace.heavy_executor.shutdown(wait=True)
        for document in (first, second):
            document.executor.shutdown(wait=True)
            document.deleteLater()
        workspace.deleteLater()

from concurrent.futures import CancelledError
from dataclasses import replace
from threading import Event, current_thread, main_thread

import pytest
from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QItemSelection,
    QItemSelectionModel,
    QMimeData,
    QSettings,
    QSignalBlocker,
    Qt,
)
from PySide6.QtWidgets import QApplication, QMessageBox

from csv_workbench import paste_ui, ui
from csv_workbench.core import Selection, read_page
from csv_workbench.edits import NEW_ROW
from csv_workbench.paste import MIME_TYPE, encode_mime, parse_clipboard
from csv_workbench.ui import MainWindow, WorkspaceWindow


def settle(document):
    for _ in range(40):
        jobs = [job for job in document.jobs() if job]
        if not jobs:
            return
        for _, future in jobs:
            try:
                future.result(timeout=15)
            except (CancelledError, OSError, ValueError):
                pass
        document.collect_reads()
    raise AssertionError('Paste jobs did not settle')


@pytest.fixture
def environment(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['paste-test', '-platform', 'offscreen'])
    monkeypatch.setattr(ui, 'QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Yes)
    messages = []
    monkeypatch.setattr(QMessageBox, 'critical', lambda *args: messages.append(args[-1]))
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: messages.append(args[-1]))
    yield app, messages
    app.clipboard().clear()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def window(environment, tmp_path):
    source = tmp_path / 'input.csv'
    source.write_text('id,bucket,note,hidden\n' + ''.join(
        f'{i},{"keep" if i % 2 else "hide"},old-{i},secret-{i}\n' for i in range(1501)))
    document = MainWindow()
    document.load_view(source, Selection(), new_file=True)
    settle(document)
    yield document
    document.close()
    document.executor.shutdown(wait=True)
    document.deleteLater()


def select(document, row, column, *, bottom=None, right=None):
    index = document.model.index(row, column)
    document.table.setCurrentIndex(index)
    document.table.selectionModel().select(
        QItemSelection(index, document.model.index(bottom if bottom is not None else row,
                                                   right if right is not None else column)),
        QItemSelectionModel.SelectionFlag.ClearAndSelect,
    )


def preview(document, text=None, *, rows=None):
    clipboard = QApplication.clipboard()
    if rows is not None:
        mime = QMimeData()
        mime.setData(MIME_TYPE, encode_mime(rows))
        mime.setText('external text is ignored')
        clipboard.setMimeData(mime)
    elif text is not None:
        clipboard.setText(text)
    document.paste_range()
    dialog = document.paste_dialog
    assert dialog is not None
    settle(document)
    return dialog


def accept(document, dialog, *, append=False):
    if append:
        dialog.append.setChecked(True)
    assert dialog.apply_button.isEnabled(), dialog.message.text()
    dialog.apply_button.click()
    settle(document)
    assert document.paste_dialog is None


def test_external_preview_format_controls_and_nullable_cells(window):
    select(window, 0, 0)
    dialog = preview(window, "first|second\n'with|pipe'|''\nNULL|\n")
    assert dialog.windowModality() == Qt.WindowModality.NonModal
    assert not dialog.fields.header.isChecked()
    assert window.history_pos == 0
    dialog.fields.delimiter.setCurrentIndex(dialog.fields.delimiter.findData(None))
    dialog.fields.custom.setText('|')
    dialog.fields.quote.setText("'")
    dialog.fields.header.setChecked(True)
    assert dialog.plan is None
    assert not dialog.apply_button.isEnabled()
    dialog.preview_button.click()
    settle(window)
    assert dialog.plan.data.rows == (('with|pipe', ''), ('NULL', None))
    assert dialog.table.rowCount() == 4
    assert {dialog.table.item(row, 3).text() for row in range(4)} == {'with|pipe', '""', 'NULL'}
    accept(window, dialog)
    assert [[window.model.cell_value(window.model.index(row, col)) for col in range(4)]
            for row in range(2)] == [['with|pipe', '', 'old-0', 'secret-0'],
                                    ['NULL', None, 'old-1', 'secret-1']]
    assert window.history_pos == 1
    assert read_page(window.path, 0)[1][0][0] == '0'
    window.undo_action.trigger()
    settle(window)
    assert window.model.rows[0][0] == '0'
    window.redo_action.trigger()
    settle(window)
    assert window.model.cell_value(window.model.index(0, 0)) == 'with|pipe'
    assert window.model.cell_value(window.model.index(0, 1)) == ''


def test_whole_view_targets_survive_scroll_and_copy_visual_pin_order(window, monkeypatch):
    selection = Selection(filters=(('bucket', 'keep'),), sort_column='id', descending=True,
                          sort_types=(('id', 'integer'),), pinned_columns=('note',))
    window.load_view(window.path, selection)
    settle(window)
    header = window.table.horizontalHeader()
    with QSignalBlocker(header):
        header.moveSection(header.visualIndex(3), 2)
    window.table.setColumnHidden(3, True)
    assert window.paste_columns() == ('note', 'id', 'bucket')
    select(window, 0, 2)
    window.table.selectionModel().select(window.model.index(0, 0), QItemSelectionModel.SelectionFlag.Select)
    window.copy_range()
    copied = QApplication.clipboard().mimeData()
    assert parse_clipboard('', mime=bytes(copied.data(MIME_TYPE))).rows == (('old-1499', '1499'),)
    assert copied.text() == 'old-1499\t1499\r\n'
    real_columns = window.paste_columns

    def gui_only():
        assert current_thread() is main_thread(), 'Worker accessed a Qt header'
        return real_columns()

    monkeypatch.setattr(window, 'paste_columns', gui_only)
    select(window, 180, 2)
    rows = [(f'edited-{n}', str(9000 + n), 'hide') for n in range(300)]
    dialog = preview(window, rows=rows)
    assert dialog.plan.target_ids[:2] == (1139, 1137)
    assert dialog.plan.target_ids[-1] == 541
    assert dialog.table.rowCount() == 100
    assert dialog.plan.changed_cells == 900
    assert window.model.rowCount() <= 600
    window.load_page(400, target_row=400, target_column=0)
    settle(window)
    assert window.model.offset != 0
    accept(window, dialog)
    assert window.history_pos == 1
    assert window.model.edits[1139, 2] == 'edited-0'
    assert window.model.edits[541, 0] == '9299'
    assert window.model.edits[541, 1] == 'hide'
    assert (540, 2) not in window.model.edits
    assert all(row[1] == 'keep' for row in window.model.rows)
    window.undo_action.trigger()
    settle(window)
    assert not window.model.edits
    window.redo_action.trigger()
    settle(window)
    assert window.model.edits[1139, 2] == 'edited-0'


def test_append_requires_approval_and_allocator_is_monotonic_across_undo(window):
    window.load_view(window.path, Selection(filters=(('id', '1500'),), visible_columns=('note',)))
    settle(window)
    select(window, 0, 0)
    dialog = preview(window, rows=[['changed'], [None], ['new']])
    assert dialog.plan.overwritten_rows == 1 and dialog.plan.appended_rows == 2
    assert not dialog.append.isChecked() and not dialog.apply_button.isEnabled()
    assert window.next_row_id == NEW_ROW
    accept(window, dialog, append=True)
    assert window.next_row_id == NEW_ROW + 2
    assert window.history_pos == 1
    assert window.model.edits[NEW_ROW, 2] is None
    assert window.model.edits[NEW_ROW + 1, 2] == 'new'
    assert len(window.model.edits) == 3
    window.undo_action.trigger()
    settle(window)
    assert not window.model.edits
    assert window.next_row_id == NEW_ROW + 2
    window.redo_action.trigger()
    settle(window)
    assert window.model.edits[NEW_ROW + 1, 2] == 'new'
    window.save_document()
    settle(window)
    headers, rows, _ = read_page(window.path, 1400)
    assert headers == ['id', 'bucket', 'note', 'hidden']
    assert rows[-3:] == [('1500', 'hide', 'changed', 'secret-1500'),
                         (None, None, None, None), (None, None, 'new', None)]


def test_empty_filtered_view_can_append_without_current_cell(window):
    window.load_view(window.path, Selection(filters=(('id', 'missing'),), visible_columns=('note',)))
    settle(window)
    assert window.model.rowCount() == 0 and window.paste_action.isEnabled()
    dialog = preview(window, rows=[['new']])
    assert dialog.top == 0 and dialog.plan.appended_rows == 1
    accept(window, dialog, append=True)
    assert window.model.rowCount() == 0
    assert window.model.edits[NEW_ROW, 2] == 'new'
    assert window.next_row_id == NEW_ROW + 1


@pytest.mark.parametrize('payload,fragment', [
    (b'{"version":2,"rows":[["x"]]}', 'version'),
    (b'{"version":1,"rows":[["x"],["y","z"]]}', 'rectangle'),
])
def test_malformed_internal_never_falls_back_to_plain_text(window, payload, fragment):
    select(window, 0, 0)
    mime = QMimeData()
    mime.setData(MIME_TYPE, payload)
    mime.setText('valid text')
    QApplication.clipboard().setMimeData(mime)
    dialog = preview(window)
    assert dialog.plan is None and fragment in dialog.message.text().lower()
    assert not dialog.apply_button.isEnabled() and not window.model.edits


@pytest.mark.parametrize('change', ['source', 'layout', 'edit', 'selection', 'allocator'])
def test_preview_rejects_stale_document_without_publication(window, change):
    select(window, 0, 0)
    dialog = preview(window, rows=[['new']])
    if change == 'source':
        with window.path.open('a') as output:
            output.write('9999,keep,late,late\n')
    elif change == 'layout':
        with QSignalBlocker(window.table.horizontalHeader()):
            window.table.horizontalHeader().moveSection(0, 1)
    elif change == 'edit':
        window.edit_batch({(2, 2): 'another change'})
    elif change == 'selection':
        window.selection = replace(window.selection, pinned_columns=('id',))
        window.table.set_pins(('id',))
    else:
        window.next_row_id += 1
    history = window.history_pos
    dialog.apply_button.click()
    assert dialog.plan is None and 'changed' in dialog.message.text()
    assert window.history_pos == history and (0, 0) not in window.model.edits


def test_copy_limits_preserve_previous_clipboard_and_disjoint_visual_holes(window, environment):
    app, messages = environment
    select(window, 0, 0)
    header = window.table.horizontalHeader()
    with QSignalBlocker(header):
        header.moveSection(2, 0)
    window.table.selectionModel().select(window.model.index(0, 2), QItemSelectionModel.SelectionFlag.Select)
    window.copy_range()
    assert parse_clipboard('', mime=bytes(app.clipboard().mimeData().data(MIME_TYPE))).rows == (
        ('old-0', '0'),)
    old_mime = bytes(app.clipboard().mimeData().data(MIME_TYPE))
    old_text = app.clipboard().text()
    window.model.rows[0] = ('\x00' * 750000, 'hide', 'old-0', 'secret-0')
    select(window, 0, 0)
    window.copy_range()
    assert messages and '4 MiB' in messages[-1]
    assert bytes(app.clipboard().mimeData().data(MIME_TYPE)) == old_mime
    assert app.clipboard().text() == old_text


def test_refresh_failure_restores_history_allocator_and_buffer(window, monkeypatch, environment):
    _, messages = environment
    window.load_view(window.path, Selection(filters=(('id', '1500'),), visible_columns=('note',)))
    settle(window)
    select(window, 0, 0)
    dialog = preview(window, rows=[['changed'], ['append']])
    before = window.model.rows.copy(), window.next_row_id, window.model.edits.descriptor(), window.history_pos

    def fail(*args, **kwargs):
        raise OSError('injected refresh failure')

    monkeypatch.setattr(ui, 'read_editable_page', fail)
    dialog.append.setChecked(True)
    dialog.apply_button.click()
    window.range_job[1].result(timeout=15)
    window.collect_reads()
    assert window.pending_paste is not None and window.next_row_id == NEW_ROW
    settle(window)
    assert window.pending_paste is None
    assert (window.model.rows, window.next_row_id, window.model.edits.descriptor(), window.history_pos) == before
    assert messages == ['injected refresh failure']
    assert window.model.editable


@pytest.mark.parametrize('cancel', ['stop', 'global', 'format', 'close'])
def test_late_preview_cancel_never_publishes_and_releases_plan(window, monkeypatch, cancel):
    select(window, 0, 0)
    started, release, closed = Event(), Event(), Event()
    real = paste_ui.preview_paste
    from csv_workbench.paste import PastePlan

    original_close = PastePlan.close

    def close(plan):
        closed.set()
        original_close(plan)

    monkeypatch.setattr(PastePlan, 'close', close)

    def delayed(*args, **kwargs):
        plan = real(*args, **kwargs)
        started.set()
        assert release.wait(10)
        return plan

    monkeypatch.setattr(paste_ui, 'preview_paste', delayed)
    QApplication.clipboard().setText('replacement')
    window.paste_range()
    dialog = window.paste_dialog
    assert started.wait(10)
    job = dialog.job
    try:
        if cancel == 'stop':
            dialog.stop_button.click()
        elif cancel == 'global':
            assert window.cancel_button.isEnabled()
            window.cancel_operations()
        elif cancel == 'format':
            dialog.fields.header.setChecked(True)
        else:
            dialog.reject()
        release.set()
        try:
            job[1].result(timeout=15)
        except CancelledError:
            pass
        settle(window)
        assert closed.wait(5)
        assert not window.model.edits and window.history_pos == 0 and window.next_row_id == NEW_ROW
        assert dialog.job is None and dialog.plan is None
        if cancel == 'global':
            assert dialog.message.text() == 'Cancelled'
            assert dialog.preview_button.isEnabled()
    finally:
        release.set()


def test_modeless_preview_other_tab_stays_usable(environment, tmp_path):
    app, _ = environment
    source = tmp_path / 'tabs.csv'
    source.write_text('id,note\n1,a\n2,b\n')
    workspace = WorkspaceWindow()
    first = workspace.tabs.currentWidget()
    first.load_view(source, Selection(), new_file=True)
    settle(first)
    second = workspace.add_document_tab()
    second.load_view(source, Selection(), new_file=True)
    settle(second)
    workspace.tabs.setCurrentWidget(first)
    select(first, 0, 0)
    dialog = preview(first, rows=[['new']])
    assert not dialog.isModal()
    workspace.tabs.setCurrentWidget(second)
    select(second, 1, 1)
    second.edit_batch({(1, 1): 'other tab'})
    assert second.model.edits[1, 1] == 'other tab'
    assert first.paste_dialog is dialog and first.history_pos == 0
    workspace.tabs.setCurrentWidget(first)
    accept(first, dialog)
    assert first.model.edits[0, 0] == 'new'
    assert second.model.edits[1, 1] == 'other tab'
    workspace.close()
    workspace.heavy_executor.shutdown(wait=True)
    for document in (first, second):
        document.executor.shutdown(wait=True)
    workspace.deleteLater()
    app.processEvents()


def test_copy_disjoint_rectangle_holes_preserves_typed_null_and_empty(window):
    window.edit_batch({(0, 0): None, (0, 2): ''})
    select(window, 0, 0)
    window.table.selectionModel().select(window.model.index(0, 2), QItemSelectionModel.SelectionFlag.Select)
    window.copy_range('CSV')
    mime = QApplication.clipboard().mimeData()
    assert parse_clipboard('', mime=bytes(mime.data(MIME_TYPE))).rows == ((None, '', ''),)
    assert mime.text() == ',"",""\r\n'
    dialog = preview(window)
    assert dialog.plan.data.rows == ((None, '', ''),)
    assert dialog.plan.changed_cells == 1
    accept(window, dialog)
    assert window.model.cell_value(window.model.index(0, 0)) is None
    assert window.model.cell_value(window.model.index(0, 1)) == ''
    assert window.model.cell_value(window.model.index(0, 2)) == ''


@pytest.mark.parametrize('cancel', ['stop', 'global', 'close'])
def test_cancel_prepared_write_does_not_advance_history_or_allocator(window, monkeypatch, cancel):
    from csv_workbench.paste import PastePlan

    window.load_view(window.path, Selection(filters=(('id', '1500'),), visible_columns=('note',)))
    settle(window)
    select(window, 0, 0)
    dialog = preview(window, rows=[['changed'], ['append']])
    started, release = Event(), Event()
    real_prepare = PastePlan.prepare

    def delayed(plan, *args, **kwargs):
        result = real_prepare(plan, *args, **kwargs)
        started.set()
        assert release.wait(10)
        return result

    monkeypatch.setattr(PastePlan, 'prepare', delayed)
    dialog.append.setChecked(True)
    dialog.apply_button.click()
    job = dialog.job
    try:
        assert started.wait(10)
        if cancel == 'stop':
            dialog.stop_button.click()
        elif cancel == 'global':
            window.cancel_operations()
        else:
            dialog.reject()
        release.set()
        with pytest.raises(CancelledError):
            job[1].result(timeout=15)
        settle(window)
        assert not window.model.edits and window.history_pos == 0 and window.next_row_id == NEW_ROW
        assert window.model.rows == [('old-1500',)]
        if cancel != 'close':
            assert dialog.plan is not None
            assert dialog.apply_button.isEnabled()
            monkeypatch.setattr(PastePlan, 'prepare', real_prepare)
            accept(window, dialog, append=True)
            assert window.next_row_id == NEW_ROW + 1 and window.history_pos == 1
    finally:
        release.set()


def test_cancel_refresh_rolls_back_paste_atomically(window, monkeypatch):
    window.load_view(window.path, Selection(filters=(('id', '1500'),), visible_columns=('note',)))
    settle(window)
    select(window, 0, 0)
    dialog = preview(window, rows=[['changed'], ['append']])
    started, release = Event(), Event()
    real = ui.read_editable_page

    def delayed(*args, **kwargs):
        result = real(*args, **kwargs)
        started.set()
        assert release.wait(10)
        return result

    monkeypatch.setattr(ui, 'read_editable_page', delayed)
    dialog.append.setChecked(True)
    dialog.apply_button.click()
    window.range_job[1].result(timeout=15)
    window.collect_reads()
    try:
        assert started.wait(10)
        assert window.history_pos == 0 and window.next_row_id == NEW_ROW
        assert window.pending_paste is not None
        window.cancel_operations()
        release.set()
        settle(window)
        assert window.pending_paste is None
        assert not window.model.edits and window.history_pos == 0 and window.next_row_id == NEW_ROW
        assert window.model.rows == [('old-1500',)] and window.model.editable
    finally:
        release.set()


def test_stale_during_prepare_rejects_complete_batch(window, monkeypatch):
    from csv_workbench.paste import PastePlan

    select(window, 0, 0)
    dialog = preview(window, rows=[['new']])
    real_prepare = PastePlan.prepare
    started, release = Event(), Event()

    def delayed(plan, *args, **kwargs):
        result = real_prepare(plan, *args, **kwargs)
        started.set()
        assert release.wait(10)
        return result

    monkeypatch.setattr(PastePlan, 'prepare', delayed)
    dialog.apply_button.click()
    try:
        assert started.wait(10)
        with QSignalBlocker(window.table.horizontalHeader()):
            window.table.horizontalHeader().moveSection(0, 1)
        release.set()
        settle(window)
        assert 'changed' in dialog.message.text()
        assert window.paste_dialog is dialog
        assert not window.model.edits and window.history_pos == 0
    finally:
        release.set()


def test_refresh_gui_failure_restores_prior_result_and_cleans_unpublished_cache(window, monkeypatch, environment):
    _, messages = environment
    window.load_view(window.path, Selection(sort_column='id', descending=True,
                                           sort_types=(('id', 'integer'),)))
    settle(window)
    select(window, 0, 2)
    dialog = preview(window, rows=[['changed']])
    original_result = window.result
    original_rows = window.model.rows.copy()
    original_edits = window.model.edits.descriptor()
    real_pins = window.table.set_pins
    failed = []

    def fail_once(names):
        if not failed:
            failed.append(window.result)
            raise RuntimeError('injected table refresh failure')
        real_pins(names)

    monkeypatch.setattr(window.table, 'set_pins', fail_once)
    accept(window, dialog)
    assert messages == ['injected table refresh failure']
    assert window.result is original_result and window.result.path.exists()
    assert not failed[0].path.exists()
    assert window.model.rows == original_rows and window.model.edits.descriptor() == original_edits
    assert window.history_pos == 0 and window.next_row_id == NEW_ROW and window.pending_paste is None


def test_closing_document_discards_running_preview_without_qt_worker_calls(window, monkeypatch):
    from csv_workbench.paste import PastePlan

    select(window, 0, 0)
    started, release, closed = Event(), Event(), Event()
    real_preview, real_close = paste_ui.preview_paste, PastePlan.close

    def delayed(*args, **kwargs):
        plan = real_preview(*args, **kwargs)
        started.set()
        assert release.wait(10)
        return plan

    def close(plan):
        closed.set()
        real_close(plan)

    monkeypatch.setattr(paste_ui, 'preview_paste', delayed)
    monkeypatch.setattr(PastePlan, 'close', close)
    QApplication.clipboard().setText('replacement')
    window.paste_range()
    dialog = window.paste_dialog
    job = dialog.job
    try:
        assert started.wait(10)
        window.close()
        assert window.paste_dialog is None and dialog.job is None
        release.set()
        with pytest.raises(CancelledError):
            job[1].result(timeout=15)
        assert closed.wait(5)
        assert window.next_row_id == NEW_ROW and window.history_pos == 0
    finally:
        release.set()


@pytest.mark.parametrize('branch', ['sorted', 'wide', 'distinct', 'edited-distinct', 'recovery'])
@pytest.mark.parametrize('failure', ['page-error', 'page-cancel', 'source-changed'])
def test_unpublished_native_view_releases_scratch_with_failed_future_retained(
    window, monkeypatch, branch, failure,
):
    from pathlib import Path

    from csv_workbench.core import read_columns
    from csv_workbench.recovery import RecoveryState
    from csv_workbench.wide import prepare_wide_result

    def native(path, selection, edits=None, *, cancel, fmt, **kwargs):
        return prepare_wide_result(path, read_columns(path, cancel=cancel, fmt=fmt), selection,
                                   edits or {}, cancel=cancel, fmt=fmt, identified=True)

    monkeypatch.setattr(ui, 'prepare_editable_result', native)
    window.load_view(window.path, Selection(sort_column='id'))
    settle(window)
    if branch == 'edited-distinct':
        window.edit_batch({(0, 2): 'before native failure'})
        settle(window)
    borrowed = window.result
    prior_rows, prior_position = window.model.rows.copy(), window.history_pos
    failed_paths, snapshots = [], []
    real_temporary = ui.TemporaryDirectory

    def temporary(*args, **kwargs):
        scratch = real_temporary(*args, **kwargs)
        if kwargs.get('prefix') == 'csv-history-':
            snapshots.append(Path(scratch.name))
        return scratch

    def faulty_native(*args, **kwargs):
        result = native(*args, **kwargs)
        failed_paths.append(result.path)
        real_page = result.page

        def page(*values, **options):
            if failure == 'page-error':
                raise OSError('native first-page failure')
            if failure == 'page-cancel':
                options['cancel'].cancel()
                options['cancel'].check()
            outcome = real_page(*values, **options)
            with window.path.open('a') as source:
                source.write('9999,keep,externally changed,late\n')
            return outcome

        result.page = page
        return result

    monkeypatch.setattr(ui, 'TemporaryDirectory', temporary)
    monkeypatch.setattr(ui, 'prepare_editable_result', faulty_native)
    monkeypatch.setattr(ui, 'prepare_result', faulty_native)
    selection = Selection(sort_column='id')
    options = {}
    if branch == 'wide':
        monkeypatch.setattr(ui, 'WIDE_CSV_COLUMNS', 1)
        selection = Selection(filters=(('bucket', 'keep'),))
    elif branch in ('distinct', 'edited-distinct'):
        options['distinct'] = 'note'
    elif branch == 'recovery':
        options['recovery'] = RecoveryState(
            window.path, selection, window.csv_format, window.revision, window.source_headers,
            window.model.edits.copy(), [], 0, 0, window.next_row_id, base=window.path,
        )
    window.load_view(window.path, selection, **options)
    # Keep the failed Future (and its exception traceback) alive through shutdown.
    future = window.view_job[1]
    expected_error = {'page-error': OSError, 'page-cancel': CancelledError,
                      'source-changed': ValueError}[failure]
    try:
        with pytest.raises(expected_error):
            future.result(timeout=15)
        assert failed_paths and all(not path.exists() for path in failed_paths)
        assert all(not path.exists() for path in snapshots)
        window.collect_reads()
        assert window.result is borrowed and borrowed.path.exists()
        assert window.model.rows == prior_rows and window.history_pos == prior_position
        window.close()
        assert all(not path.exists() for path in failed_paths)
        assert future.exception() is not None
    finally:
        borrowed.scratch.cleanup()

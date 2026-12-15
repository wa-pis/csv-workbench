"""Reload replaces a document only after a stable, explicitly accepted read."""

import csv
from concurrent.futures import CancelledError, Future
from dataclasses import asdict
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt
from PySide6.QtGui import QFocusEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox

from csv_workbench.core import Cancellation, CsvFormat, Selection
from csv_workbench.sql_results import prepare_sql_result
from csv_workbench.ui import MainWindow, WorkspaceWindow


def settle(window):
    for _ in range(12):
        jobs = [job for job in window.jobs() if job]
        if not jobs:
            return
        for _, future in jobs:
            try:
                future.result(timeout=10)
            except (CancelledError, OSError, ValueError):
                pass
        window.collect_reads()
    raise AssertionError('Document jobs did not settle')


@pytest.fixture
def errors(monkeypatch):
    messages = []
    monkeypatch.setattr(QMessageBox, 'critical', lambda *args: messages.append(args[-1]))
    return messages


@pytest.fixture
def window(tmp_path, monkeypatch, errors):
    app = QApplication.instance() or QApplication(['reload-test', '-platform', 'offscreen'])
    monkeypatch.setattr('csv_workbench.ui.QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    source = tmp_path / 'source.csv'
    source.write_text('id,label\n01,before\n02,other\n', encoding='utf-8')
    widget = MainWindow()
    widget.load_view(source, Selection(), new_file=True)
    settle(widget)
    yield widget
    widget.shutdown_document()
    widget.executor.shutdown(wait=True)
    widget.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def dirty_state(window):
    return (
        window.model.edits.copy(), tuple(window.history), window.history_pos,
        window.clean_pos, window.revision, window.source_snapshot,
        window.applied_edits.copy(), window.saved_edits.copy(),
        tuple(window.model.rows), tuple(window.model.row_ids), window.recovery_journal,
    )


def make_dirty(window):
    assert window.model.setData(window.model.index(0, 1), 'local edit')
    settle(window)
    assert window.dirty
    return dirty_state(window)


@pytest.mark.parametrize('change', ['rewrite', 'replace', 'delete'])
def test_detection_is_non_destructive_and_non_modal(window, tmp_path, monkeypatch, change):
    before = make_dirty(window)
    def unexpected_question(*_):
        pytest.fail('A filesystem notification must not open a modal confirmation')
    monkeypatch.setattr(QMessageBox, 'question', unexpected_question)
    if change == 'rewrite':
        window.path.write_text('id,label\n10,externally changed\n', encoding='utf-8')
    elif change == 'replace':
        replacement = tmp_path / 'replacement.csv'
        replacement.write_text('id,label\n20,replaced\n', encoding='utf-8')
        replacement.replace(window.path)
    else:
        window.path.unlink()

    window.check_external_change()

    assert window.source_changed
    assert not window.source_banner.isHidden()
    assert window.view_job is None
    assert dirty_state(window) == before
    assert window.model.cell_value(window.model.index(0, 1)) == 'local edit'


def test_clean_reload_preserves_format_and_all_selection_settings(window):
    source = window.path
    fmt = CsvFormat(';', True, 'cp1251', "'")
    selection = Selection(
        filters=(('label', 'keep'),), sort_column='id', descending=True,
        visible_columns=('label', 'id'), column_order=('label', 'id', 'group'),
        pinned_columns=('label',), column_types=(('id', 'integer', False),),
    )
    def write(rows):
        with source.open('w', encoding='cp1251', newline='') as handle:
            writer = csv.writer(handle, delimiter=';', quotechar="'")
            writer.writerow(('id', 'label', 'group'))
            writer.writerows(rows)
    write([('01', 'keep;ёж', 'g0'), ('02', 'hide', 'g1'), ('03', 'keep z', 'g0')])
    window.load_view(source, selection, new_file=True, fmt=fmt)
    settle(window)
    write([('01', 'keep;ёж', 'g0'), ('02', 'hide new', 'g1'), ('04', 'keep new', 'g0')])
    window.check_external_change()

    window.reload_document()
    settle(window)

    assert asdict(window.selection) == asdict(selection)
    assert window.csv_format == fmt
    assert window.source_headers == ['id', 'label', 'group']
    assert window.model.headers == ['label', 'id']
    assert window.model.rows == [('keep new', '04'), ('keep;ёж', '01')]
    assert window.table.pinned_sections == (0,)
    assert window.model.column_types == {'id': ('integer', False)}
    assert not window.source_changed and window.source_banner.isHidden()
    assert not window.dirty and window.history == []
    assert window.total_rows == 3


def test_dirty_reload_defaults_to_cancel_and_keeps_history(window, monkeypatch):
    before = make_dirty(window)
    window.path.write_text('id,label\n10,external\n', encoding='utf-8')
    window.check_external_change()
    calls = []
    def cancel(*args):
        calls.append(args)
        assert args[-1] == QMessageBox.StandardButton.Cancel
        assert args[-2] & QMessageBox.StandardButton.Cancel
        assert args[-2] & QMessageBox.StandardButton.Discard
        return QMessageBox.StandardButton.Cancel
    monkeypatch.setattr(QMessageBox, 'question', cancel)

    window.reload_document()

    assert len(calls) == 1 and window.view_job is None
    assert dirty_state(window) == before
    assert window.source_changed and window.dirty


def test_confirmed_dirty_reload_discards_only_on_success(window, monkeypatch):
    before = make_dirty(window)
    window.path.write_text('id,label\n10,external\n', encoding='utf-8')
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Discard)

    window.reload_document()

    assert window.view_job is not None
    assert dirty_state(window) == before
    settle(window)
    assert window.model.rows == [('10', 'external')]
    assert not window.dirty and not window.model.edits
    assert window.history == [] and window.history_pos == window.clean_pos == 0
    assert window.saved_edits == {} and window.applied_edits == {}
    assert not window.source_changed


@pytest.mark.parametrize('failure', ['missing', 'schema'])
def test_failed_dirty_reload_preserves_saved_base_and_undo(window, monkeypatch, errors, failure):
    make_dirty(window)
    window.save_document()
    settle(window)
    assert window.source_snapshot is not None
    assert window.model.setData(window.model.index(0, 1), 'second local edit')
    settle(window)
    before = dirty_state(window)
    snapshot_path = window.source_snapshot.name
    if failure == 'missing':
        window.path.unlink()
    else:
        window.load_view(window.path, Selection(sort_column='label'))
        settle(window)
        before = dirty_state(window)
        window.path.write_text('id,renamed\n10,external\n', encoding='utf-8')
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Discard)

    window.reload_document()
    settle(window)

    assert errors
    assert dirty_state(window) == before
    assert window.source_snapshot.name == snapshot_path
    assert window.dirty


def test_changed_again_after_worker_finishes_does_not_replace_dirty_document(window, monkeypatch, errors):
    before = make_dirty(window)
    window.path.write_text('id,label\n10,first external version\n', encoding='utf-8')
    window.check_external_change()
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Discard)

    window.reload_document()
    window.view_job[1].result(timeout=10)
    window.path.write_text('id,label\n20,second external version\n', encoding='utf-8')
    window.collect_reads()

    assert errors
    assert dirty_state(window) == before
    assert window.dirty and window.source_changed


def test_cancelled_reload_rejects_late_success_without_discard(window, monkeypatch):
    before = make_dirty(window)
    window.path.write_text('id,label\n10,external\n', encoding='utf-8')
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Discard)
    token, future, operations = Cancellation(), Future(), []
    assert future.set_running_or_notify_cancel()
    def submit(operation, *args, **kwargs):
        operations.append(operation)
        return token, future
    monkeypatch.setattr(window, 'submit', submit)

    window.reload_document()
    outcome = operations[0](cancel=Cancellation())
    window.cancel_operations()
    future.set_result(outcome)
    window.collect_reads()

    assert token.cancelled and window.view_job is None
    assert dirty_state(window) == before
    assert window.dirty


def test_own_save_is_not_reported_as_external_change(window):
    make_dirty(window)
    window.save_document()
    settle(window)

    window.check_external_change()

    assert not window.source_changed
    assert window.source_banner.isHidden()
    assert not window.dirty


@pytest.mark.parametrize('job_name', ['count_job', 'page_job'])
def test_reload_detaches_older_reads_so_late_results_cannot_replace_new_data(window, job_name):
    token, future = Cancellation(), Future()
    assert future.set_running_or_notify_cancel()
    setattr(window, job_name, (token, future))
    window.path.write_text('id,label\n10,new first\n20,new second\n30,new third\n', encoding='utf-8')

    window.reload_document()
    settle(window)
    future.set_result(999 if job_name == 'count_job' else (['id', 'label'], [('99', 'stale')], False))
    window.collect_reads()

    assert token.cancelled
    assert window.model.rows == [('10', 'new first'), ('20', 'new second'), ('30', 'new third')]
    assert window.total_rows == 3


def test_reload_keeps_uncommitted_cell_editor_text(window, monkeypatch):
    warnings = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: warnings.append(args[-1]))
    index = window.model.index(0, 1)
    window.table.setCurrentIndex(index)
    window.table.edit(index)
    editor = window.completion_delegate.editor
    assert editor is not None
    editor.setText('uncommitted editor text')
    window.path.write_text('id,label\n10,external\n', encoding='utf-8')

    window.reload_document()

    assert warnings and window.view_job is None
    assert editor.text() == 'uncommitted editor text'
    assert window.model.cell_value(index) == 'before'
    QTest.keyClick(editor, Qt.Key.Key_Escape)


def test_reload_does_not_race_an_active_save(window, monkeypatch):
    before = make_dirty(window)
    token, future = Cancellation(), Future()
    window.save_job = token, future
    def unexpected_question(*_):
        pytest.fail('A busy document must not offer to discard while saving')
    monkeypatch.setattr(QMessageBox, 'question', unexpected_question)

    window.reload_document()

    assert window.view_job is None and not token.cancelled
    assert dirty_state(window) == before
    future.cancel()
    window.save_job = None


@pytest.mark.parametrize('filtered', [False, True], ids=['plain', 'filtered-sorted'])
@pytest.mark.parametrize('commit', ['enter', 'focus-out'])
def test_detection_keeps_active_editor_commit_as_local_patch_without_requery(window, filtered, commit):
    selection = Selection(filters=(('label', 'before'),), sort_column='id') if filtered else Selection()
    if filtered:
        window.load_view(window.path, selection)
        settle(window)
    before_rows = list(window.model.rows)
    before_ids = list(window.model.row_ids)
    before_revision = window.revision
    index = window.model.index(0, 1)
    key = window.model.cell_key(index)
    window.table.setCurrentIndex(index)
    window.table.edit(index)
    editor = window.completion_delegate.editor
    assert editor is not None
    editor.setText('draft outside the filter')
    window.path.write_text('id,label\n10,external replacement\n', encoding='utf-8')
    window.check_external_change()

    if commit == 'enter':
        QTest.keyClick(editor, Qt.Key.Key_Return)
    else:
        QApplication.sendEvent(editor, QFocusEvent(
            QEvent.Type.FocusOut, Qt.FocusReason.OtherFocusReason))
    QApplication.processEvents()

    assert window.view_job is None
    assert window.dirty and window.history_pos == 1 and window.clean_pos == 0
    assert window.model.edits[key] == 'draft outside the filter'
    assert window.model.cell_value(index) == 'draft outside the filter'
    assert window.model.rows == before_rows and window.model.row_ids == before_ids
    assert window.revision == before_revision and window.selection == selection
    assert window.source_changed and window.recovery_journal is not None
    assert len(window.history) == 1
    assert window.history[0].before == {} and window.history[0].after[key] == 'draft outside the filter'


@pytest.mark.parametrize('filtered', [False, True], ids=['plain', 'filtered-sorted'])
def test_record_editor_survives_detection_and_blocks_reload_until_commit(window, monkeypatch, filtered):
    warnings = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: warnings.append(args[-1]))
    selection = Selection(filters=(('label', 'before'),), sort_column='id') if filtered else Selection()
    if filtered:
        window.load_view(window.path, selection)
        settle(window)
    index = window.model.index(0, 1)
    key = window.model.cell_key(index)
    before_rows = list(window.model.rows)
    window.table.setCurrentIndex(index)
    window.show_record()
    panel = window.record_panel
    target = panel.proxy.mapFromSource(panel.model.index(panel.model.headers.index('label'), 1))
    panel.table.edit(target)
    editors = panel.table.viewport().findChildren(QLineEdit)
    editor = next(editor for editor in editors if not editor.isHidden())
    editor.setText('record draft outside the filter')
    generation = panel.generation
    window.path.write_text('id,label\n10,external replacement\n', encoding='utf-8')

    window.check_external_change()
    window.reload_document()

    assert warnings and window.view_job is None
    assert editor.text() == 'record draft outside the filter'
    assert panel.generation == generation
    QTest.keyClick(editor, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert window.view_job is None and window.source_changed and window.dirty
    assert window.model.edits[key] == 'record draft outside the filter'
    assert window.model.cell_value(index) == 'record draft outside the filter'
    assert window.model.rows == before_rows and window.selection == selection
    assert window.history_pos == 1 and len(window.history) == 1
    assert window.history[0].after[key] == 'record draft outside the filter'


def test_periodic_metadata_detection_stops_when_document_closes(window):
    assert window.source_poll.isActive() and window.source_poll.interval() == 1000
    before_rows = list(window.model.rows)
    window.path.write_text('id,label\n99,external replacement\n', encoding='utf-8')

    window.source_poll.timeout.emit()

    assert window.source_changed and window.model.rows == before_rows
    assert window.view_job is None
    window.close()
    assert not window.source_poll.isActive()


def test_closing_reload_cleans_up_a_late_prepared_disk_result(window, monkeypatch):
    window.load_view(window.path, Selection(sort_column='id'))
    settle(window)
    window.path.write_text('id,label\n20,external z\n10,external a\n', encoding='utf-8')
    token, future, operations = Cancellation(), Future(), []
    assert future.set_running_or_notify_cancel()
    def submit(operation, *args, **kwargs):
        operations.append(operation)
        return token, future
    monkeypatch.setattr(window, 'submit', submit)

    window.reload_document()
    outcome = operations[0](cancel=Cancellation())
    assert outcome[2] is not None
    scratch = Path(outcome[2].scratch.name)
    assert scratch.exists()
    window.shutdown_document()
    assert token.cancelled

    future.set_result(outcome)

    assert not scratch.exists()
    assert window.view_job is None and not window.source_poll.isActive()


def test_reload_from_unique_returns_to_preserved_underlying_selection(window):
    selection = Selection(filters=(('label', 'before'),), sort_column='label')
    window.load_view(window.path, selection, distinct='label')
    settle(window)
    assert window.distinct == 'label'
    window.path.write_text(
        'id,label\n11,before later\n12,discard\n13,before earlier\n', encoding='utf-8')

    window.reload_document()
    settle(window)

    assert window.distinct is None and window.selection == selection
    assert window.model.headers == ['id', 'label']
    assert window.model.rows == [('13', 'before earlier'), ('11', 'before later')]


def test_external_change_in_inactive_tab_does_not_touch_active_document(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['reload-tabs-test', '-platform', 'offscreen'])
    monkeypatch.setattr('csv_workbench.ui.QSettings', lambda *_: QSettings(
        str(tmp_path / 'tabs.ini'), QSettings.Format.IniFormat))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    workspace = WorkspaceWindow()
    documents = []
    try:
        for name, value in [('first.csv', 'first'), ('second.csv', 'second')]:
            path = tmp_path / name
            path.write_text(f'id,label\n01,{value}\n', encoding='utf-8')
            workspace.open_document(path, Selection(), CsvFormat())
            document = workspace.tabs.currentWidget()
            settle(document)
            documents.append(document)
        first, active = documents
        result = prepare_sql_result(first.path, 'SELECT id, label FROM csv_data ORDER BY id')
        sql_view = workspace.add_sql_result(result)
        sql_view.tasks['page'][1].result(timeout=10)
        sql_view.collect_reads()
        assert sql_view.model.rows == [('01', 'first')]
        workspace.tabs.setCurrentWidget(active)
        first.path.write_text('id,label\n99,new first\n', encoding='utf-8')
        first.check_external_change()
        assert first.source_changed and not active.source_changed
        assert workspace.tabs.currentWidget() is active

        first.reload_document()
        settle(first)

        assert first.model.rows == [('99', 'new first')]
        assert active.model.rows == [('01', 'second')]
        assert sql_view.model.rows == [('01', 'first')]
        assert workspace.tabs.currentWidget() is active
    finally:
        widgets = workspace.tab_widgets()
        for document in widgets:
            document.shutdown_document()
        workspace.heavy_executor.shutdown(wait=True)
        for document in widgets:
            document.executor.shutdown(wait=True)
        workspace.deleteLater()
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

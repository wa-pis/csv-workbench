from concurrent.futures import CancelledError
from dataclasses import asdict, replace
from pathlib import Path
from threading import Event, current_thread, main_thread

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QTableWidget,
)

from csv_workbench import search_ui, ui
from csv_workbench.core import CsvFormat, Selection
from csv_workbench.search import SearchSpec
from csv_workbench.search_ui import SearchControls
from csv_workbench.sql_results import prepare_sql_result
from csv_workbench.sql_results_ui import SQLResultTab
from csv_workbench.ui import MainWindow, WorkspaceWindow


def settle(document):
    for _ in range(30):
        jobs = list(document.tasks.values()) if isinstance(document, SQLResultTab) else document.jobs()
        pending = [job for job in jobs if job]
        if not pending:
            return
        for _, future in pending:
            try:
                future.result(timeout=15)
            except (CancelledError, ValueError):
                pass
        document.collect_reads()
    raise AssertionError('Background document operations did not settle')


def settle_highlights(document):
    controller = document.highlights
    for _ in range(500):
        QApplication.processEvents()
        controller.debounce.stop()
        if controller.job is None and controller.pending:
            controller.start()
        if controller.job is not None:
            try:
                controller.job[1].result(timeout=15)
            except (CancelledError, ValueError):
                pass
            controller.collect()
        if not controller.pending and controller.job is None:
            return
    raise AssertionError('Viewport highlighting did not settle')


@pytest.fixture
def environment(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['search-test', '-platform', 'offscreen'])
    monkeypatch.setattr(ui, 'QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Yes)

    def unexpected(*args):
        raise AssertionError(args[-1])

    monkeypatch.setattr(QMessageBox, 'critical', unexpected)
    monkeypatch.setattr(QMessageBox, 'warning', unexpected)
    yield app
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def window(environment, tmp_path):
    source = tmp_path / 'input.csv'
    source.write_text('id,code,note,bucket\n' + ''.join(
        f'{i},value-{i},{"hit" if i % 400 == 0 else "plain"},keep\n' for i in range(1201)
    ) + 'hidden,hit code,hit,hide\n')
    document = MainWindow()
    document.load_view(source, Selection(filters=(('bucket', 'keep'),), pinned_columns=('id',)),
                       new_file=True)
    settle(document)
    document.show()
    environment.processEvents()
    yield document
    document.close()
    document.executor.shutdown(wait=True)
    document.deleteLater()


def find(window, forward=True):
    window.start_find(forward)
    settle(window)
    return window.model.offset + window.table.currentIndex().row(), window.table.currentIndex().column()


def buttons(dialog):
    return {button.text(): button for button in dialog.findChildren(QPushButton)}


def finish_preview(dialog, jobs):
    try:
        result = jobs[-1][1].result(timeout=15)
    except ValueError:
        result = None
    timer, = dialog.findChildren(QTimer, options=Qt.FindChildOption.FindDirectChildrenOnly)
    timer.timeout.emit()
    return result


def record_jobs(window, monkeypatch):
    submitted = []
    submit = window.submit

    def track(*args, **kwargs):
        job = submit(*args, **kwargs)
        submitted.append(job)
        return job

    monkeypatch.setattr(window, 'submit', track)
    return submitted


def test_find_options_scope_and_unloaded_edited_navigation_use_real_indices(window):
    assert window.model.setData(window.model.index(0, 2), 'HIT edit')
    settle(window)
    selection, history = window.selection, window.history_pos
    window.open_find()
    window.find_input.setText('hit')
    window.search_controls.set_scope(('note',))
    window.search_controls.match_case.setChecked(True)
    window.search_controls.whole_word.setChecked(True)
    assert find(window) == (400, 2)
    assert find(window) == (800, 2)
    assert window.model.offset > 0
    window.search_controls.match_case.setChecked(False)
    assert find(window) == (0, 2)
    assert window.table.currentIndex().data() == 'HIT edit'
    assert find(window) == (400, 2)
    assert find(window, False) == (0, 2)
    assert window.selection == selection and window.history_pos == history and window.dirty
    settle_highlights(window)
    assert window.table.currentIndex().data(Qt.ItemDataRole.BackgroundRole) is not None


def test_empty_and_hidden_scope_never_fall_back_to_all_columns(window):
    window.open_find()
    window.find_input.setText('hit')
    window.search_controls.set_scope(())
    assert not window.find_next.isEnabled() and 'at least one' in window.find_message.text()
    window.start_find(True)
    assert window.find_job is None
    window.search_controls.set_scope(('note',))
    window.load_view(window.path, replace(window.selection, visible_columns=('id', 'code')))
    settle(window)
    assert window.search_controls.columns == () and not window.find_next.isEnabled()
    assert window.model.headers == ['id', 'code']
    window.search_controls.set_scope(None)
    assert window.find_next.isEnabled()


def test_column_picker_disallows_cleared_scope_and_keeps_explicit_subset(window, monkeypatch):
    class Picker(QDialog):
        def exec(self):
            all_columns = self.findChild(QCheckBox)
            listing = self.findChild(QListWidget)
            action = self.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Apply)
            buttons(self)['Clear selection'].click()
            assert not all_columns.isChecked() and not action.isEnabled()
            assert any('at least one' in label.text() for label in self.findChildren(QLabel))
            listing.item(2).setCheckState(Qt.CheckState.Checked)
            assert action.isEnabled()
            action.click()
            return self.result()

    monkeypatch.setattr(search_ui, 'QDialog', Picker)
    window.search_controls.choose_columns()
    assert window.search_controls.columns == ('note',)
    assert window.search_controls.spec('hit') == SearchSpec('hit', columns=('note',))


def test_column_picker_explains_ambiguous_sql_names_and_allows_unique_scope(environment, monkeypatch):
    controls = SearchControls()
    controls.set_columns(('duplicate', 'duplicate', 'unique'))

    class Picker(QDialog):
        def exec(self):
            all_columns = self.findChild(QCheckBox)
            listing = self.findChild(QListWidget)
            assert all_columns.isChecked()
            for index in (0, 1):
                assert not listing.item(index).flags() & Qt.ItemFlag.ItemIsEnabled
                assert listing.item(index).checkState() == Qt.CheckState.Unchecked
            assert any('unique SQL aliases' in label.text() for label in self.findChildren(QLabel))
            all_columns.setChecked(False)
            self.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Apply).click()
            return self.result()

    try:
        monkeypatch.setattr(search_ui, 'QDialog', Picker)
        controls.choose_columns()
        assert controls.columns == ('unique',)
        assert controls.spec('hit').columns == ('unique',)
        controls.set_scope(('duplicate',))
        with pytest.raises(ValueError, match='unique SQL aliases'):
            controls.spec('hit')
        controls.set_scope(None)
        assert controls.spec('hit').columns is None
    finally:
        controls.deleteLater()


def test_highlights_tile_the_viewport_and_pins_without_gui_matching(window, monkeypatch):
    monkeypatch.setattr(search_ui, 'HIGHLIGHT_CELLS', 7)
    monkeypatch.setattr(search_ui, 'HIGHLIGHT_BYTES', 128)
    calls = []
    original = search_ui.match_cells

    def matching(values, spec, *, cancel):
        assert current_thread() is not main_thread()
        calls.append(tuple(values))
        assert len(values) <= 7 and sum(len(v) * 4 for v in values if v is not None) <= 128
        return original(values, spec, cancel=cancel)

    monkeypatch.setattr(search_ui, 'match_cells', matching)
    window.open_find()
    window.find_input.setText('0')
    settle_highlights(window)
    expected = set()
    for row in range(window.model.rowCount()):
        for column in range(window.model.columnCount()):
            index = window.model.index(row, column)
            visible = any(view.isVisible() and view.viewport().rect().intersects(view.visualRect(index))
                          for view in (window.table, window.table.pinned))
            if visible and '0' in window.model.cell_value(index):
                expected.add((window.model.offset + row, column))
    assert window.model.find_cells == expected
    assert (0, 0) in expected and (0, 1) in expected and len(calls) > 1
    count = len(calls)
    for _ in range(50):
        for row, column in expected:
            assert window.model.index(row, column).data(Qt.ItemDataRole.BackgroundRole) is not None
    assert len(calls) == count
    window.close_find()
    assert not window.model.find_cells


def test_highlight_cache_and_large_cell_limits_are_explicit(window, monkeypatch):
    monkeypatch.setattr(search_ui, 'HIGHLIGHT_CACHE_CELLS', 3)
    window.open_find()
    window.find_input.setText('0')
    settle_highlights(window)
    assert len(window.highlights.covered) == 3 and 'cache limit' in window.find_message.text()
    assert window.find_next.isEnabled()
    monkeypatch.setattr(search_ui, 'HIGHLIGHT_BYTES', 1)
    window.highlights.invalidate()
    settle_highlights(window)
    assert not window.model.find_cells and 'size limit' in window.find_message.text()


@pytest.mark.parametrize('change', ['options', 'scroll', 'edit', 'view', 'close'])
def test_late_highlights_are_discarded_and_worker_does_not_block_qt(window, monkeypatch, change):
    entered, release = Event(), Event()

    def delayed(values, spec, *, cancel):
        entered.set()
        assert release.wait(5)
        return [True] * len(values)

    monkeypatch.setattr(search_ui, 'match_cells', delayed)
    window.open_find()
    window.find_input.setText('hit')
    window.highlights.debounce.stop()
    window.highlights.start()
    token, future, *_ = window.highlights.job
    assert entered.wait(5)
    heartbeat = []
    QTimer.singleShot(0, lambda: heartbeat.append(True))
    QApplication.processEvents()
    assert heartbeat
    if change == 'options':
        window.search_controls.match_case.setChecked(True)
    elif change == 'scroll':
        window.table.verticalScrollBar().setValue(40)
    elif change == 'edit':
        assert window.model.setData(window.model.index(0, 2), 'changed while searching')
    elif change == 'view':
        window.load_view(window.path, replace(window.selection, visible_columns=('id', 'code')))
    else:
        window.close_find()
    assert token.cancelled and not window.model.find_cells
    window.highlights.debounce.stop()
    window.highlights.pending = False
    release.set()
    future.result(timeout=5)
    window.highlights.collect()
    assert not window.model.find_cells
    settle(window)


def test_late_find_after_option_change_does_not_navigate(window, monkeypatch):
    entered, release = Event(), Event()

    def delayed(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return 1200, 2

    window.open_find()
    window.find_input.setText('hit')
    monkeypatch.setattr(ui, 'find_csv_cell', delayed)
    window.start_find(True)
    token, future = window.find_job
    assert entered.wait(5)
    window.search_controls.whole_word.setChecked(True)
    release.set()
    future.result(timeout=5)
    window.collect_reads()
    assert token.cancelled and window.find_match is None and window.model.offset == 0


@pytest.mark.parametrize('action', ['stop', 'global'])
def test_highlight_only_pending_and_active_jobs_can_be_cancelled(window, monkeypatch, action):
    entered, release = Event(), Event()

    def delayed(values, spec, *, cancel):
        entered.set()
        assert release.wait(5)
        return [True] * len(values)

    monkeypatch.setattr(search_ui, 'match_cells', delayed)
    window.open_find()
    window.find_input.setText('hit')
    QApplication.processEvents()
    assert not any(window.jobs()) and window.highlights.pending
    assert window.find_stop.isEnabled() and window.cancel_button.isEnabled()
    window.highlights.debounce.stop()
    window.highlights.start()
    token, future, *_ = window.highlights.job
    try:
        assert entered.wait(5)
        assert window.find_stop.isEnabled() and window.cancel_button.isEnabled()
        (window.find_stop if action == 'stop' else window.cancel_button).click()
        assert token.cancelled and not window.highlights.busy
        assert not window.find_stop.isEnabled() and not window.cancel_button.isEnabled()
        release.set()
        future.result(timeout=5)
        window.highlights.collect()
        assert not window.model.find_cells and not window.highlights.pending
        assert not window.highlights.debounce.isActive()
    finally:
        release.set()


def test_stale_csv_find_error_does_not_overwrite_current_scope_error(window, monkeypatch):
    entered, release = Event(), Event()

    def delayed(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        raise ValueError('obsolete regex compilation failure')

    monkeypatch.setattr(ui, 'find_csv_cell', delayed)
    window.open_find()
    window.find_input.setText('hit')
    window.start_find(True)
    _, future = window.find_job
    try:
        assert entered.wait(5)
        window.search_controls.set_scope(())
        expected = window.find_message.text()
        assert 'at least one' in expected
        release.set()
        with pytest.raises(ValueError, match='obsolete'):
            future.result(timeout=5)
        window.collect_reads()
        assert window.find_message.text() == expected and window.find_match is None
    finally:
        release.set()


def test_regex_find_and_inline_compile_error_allow_retry(window):
    window.open_find()
    window.search_controls.regex.setChecked(True)
    window.search_controls.set_scope(('note',))
    window.find_input.setText('(?=hit)')
    window.start_find(True)
    settle(window)
    assert window.find_match is None and window.find_message.text()
    assert window.find_next.isEnabled()
    window.find_input.setText('^h.t$')
    assert find(window) == (0, 2)
    assert find(window) == (400, 2)
    settle_highlights(window)
    assert window.table.currentIndex().data(Qt.ItemDataRole.BackgroundRole) is not None


def test_regex_replace_scoped_unloaded_edits_is_one_undo(window, monkeypatch):
    assert window.model.setData(window.model.index(0, 2), 'HIT edit')
    settle(window)
    prior, position = window.model.edits.copy(), window.history_pos
    jobs = record_jobs(window, monkeypatch)

    class ReplaceDialog(QDialog):
        def exec(self):
            needle, replacement = self.findChildren(QLineEdit)
            controls = self.findChild(SearchControls)
            needle.setText('(hit)')
            replacement.setText(r'\g<1>!')
            controls.regex.setChecked(True)
            controls.set_scope(('note',))
            self.findChild(QComboBox).setCurrentIndex(1)
            actions = buttons(self)
            actions['Preview'].click()
            plan = finish_preview(self, jobs)
            assert plan.cells == 4 and plan.occurrences == 4
            assert len(plan.preview) == 4 and plan.preview[-1][0] == 1201
            assert actions['Replace All'].isEnabled()
            actions['Replace All'].click()
            finish_preview(self, jobs)
            return self.result()

    monkeypatch.setattr(ui, 'QDialog', ReplaceDialog)
    window.open_replace()
    settle(window)
    assert window.history_pos == position + 1
    assert window.model.edits[(0, 2)] == 'HIT! edit' and window.model.edits[(1200, 2)] == 'hit!'
    assert window.search_controls.regex.isChecked() and window.search_controls.columns == ('note',)
    window.move_history(-1)
    settle(window)
    assert window.model.edits == prior and window.history_pos == position
    window.move_history(1)
    settle(window)
    assert window.model.edits[(1200, 2)] == 'hit!'


def test_replace_capture_error_and_option_change_reject_stale_plan(window, monkeypatch):
    prior, position = window.model.edits.copy(), window.history_pos
    jobs = record_jobs(window, monkeypatch)

    class ReplaceDialog(QDialog):
        def exec(self):
            needle, replacement = self.findChildren(QLineEdit)
            controls = self.findChild(SearchControls)
            needle.setText('(hit)')
            replacement.setText(r'\g<missing>')
            controls.regex.setChecked(True)
            actions = buttons(self)
            actions['Preview'].click()
            finish_preview(self, jobs)
            assert not actions['Replace One'].isEnabled() and actions['Preview'].isEnabled()
            assert any('capture' in label.text().lower() or 'group' in label.text().lower()
                       for label in self.findChildren(QLabel))
            replacement.setText(r'\g<1>!')
            actions['Preview'].click()
            plan = finish_preview(self, jobs)
            assert actions['Replace One'].isEnabled()
            controls.match_case.setChecked(True)
            assert not actions['Replace One'].isEnabled()
            assert self.findChild(QTableWidget).rowCount() == 0 and not Path(plan.scratch.name).exists()
            self.reject()
            return self.result()

    monkeypatch.setattr(ui, 'QDialog', ReplaceDialog)
    window.open_replace()
    assert window.model.edits == prior and window.history_pos == position


def test_late_replacement_preview_is_disposed_after_inputs_change(window, monkeypatch):
    entered, release, cleaned = Event(), Event(), Event()
    original = ui.preview_replacement
    prepared = []

    def delayed(*args, **kwargs):
        plan = original(*args, **kwargs)
        cleanup = plan.scratch.cleanup

        def dispose():
            cleanup()
            cleaned.set()

        plan.scratch.cleanup = dispose
        prepared.append(plan)
        entered.set()
        assert release.wait(5)
        return plan

    monkeypatch.setattr(ui, 'preview_replacement', delayed)
    jobs = record_jobs(window, monkeypatch)

    class ReplaceDialog(QDialog):
        def exec(self):
            needle, replacement = self.findChildren(QLineEdit)
            needle.setText('hit')
            replacement.setText('before')
            actions = buttons(self)
            actions['Preview'].click()
            assert entered.wait(5)
            replacement.setText('after')
            assert jobs[-1][0].cancelled and not actions['Replace One'].isEnabled()
            release.set()
            jobs[-1][1].result(timeout=5)
            assert cleaned.wait(5)
            assert not Path(prepared[0].scratch.name).exists()
            assert self.findChild(QTableWidget).rowCount() == 0
            self.reject()
            return self.result()

    monkeypatch.setattr(ui, 'QDialog', ReplaceDialog)
    window.open_replace()
    assert not window.dirty and not window.model.edits


def test_sql_search_uses_display_text_full_indices_and_clears_on_close(environment, tmp_path):
    source = tmp_path / 'sql.csv'
    source.write_text('seed\nx\n')
    result = prepare_sql_result(source, 'SELECT 42::INTEGER AS number, true AS flag, NULL AS missing, '
                                "'NULL' AS text UNION ALL SELECT 7, false, NULL, 'other'")
    viewer = SQLResultTab(result)
    viewer.show()
    try:
        settle(viewer)
        viewer.open_find()
        viewer.search_controls.regex.setChecked(True)
        viewer.find_text.setText('(?=NULL)')
        viewer.find_next()
        settle(viewer)
        assert viewer.match is None and viewer.notice
        viewer.search_controls.regex.setChecked(False)
        viewer.search_controls.set_scope(('flag',))
        viewer.search_controls.match_case.setChecked(True)
        viewer.find_text.setText('True')
        viewer.find_next()
        settle(viewer)
        assert viewer.match == (0, 1) and viewer.table.currentIndex().data() == 'True'
        settle_highlights(viewer)
        assert viewer.model.find_cells == {(0, 1)}
        viewer.search_controls.set_scope(('text',))
        viewer.search_controls.regex.setChecked(True)
        viewer.find_text.setText('^NULL$')
        viewer.find_next()
        settle(viewer)
        assert viewer.match == (0, 3)
        settle_highlights(viewer)
        assert viewer.model.find_cells == {(0, 3)}
        viewer.close_find()
        assert not viewer.model.find_cells and viewer.match is None
    finally:
        viewer.close()
        viewer.executor.shutdown(wait=True)
        viewer.deleteLater()


@pytest.mark.parametrize('change', ['close', 'options'])
def test_sql_late_find_cannot_navigate_after_close_or_option_change(environment, tmp_path, monkeypatch, change):
    source = tmp_path / 'sql-late.csv'
    source.write_text('note\nhit\nother\n')
    result = prepare_sql_result(source, 'SELECT * FROM csv_data')
    viewer = SQLResultTab(result)
    entered, release = Event(), Event()

    def delayed(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return 1, 0

    monkeypatch.setattr(result, 'find', delayed)
    viewer.show()
    try:
        settle(viewer)
        viewer.open_find()
        viewer.find_text.setText('hit')
        viewer.find_next()
        token, future = viewer.tasks['find']
        assert entered.wait(5)
        if change == 'close':
            viewer.close_find()
        else:
            viewer.search_controls.whole_word.setChecked(True)
        assert token.cancelled and viewer.match is None and not viewer.model.find_cells
        release.set()
        future.result(timeout=5)
        viewer.collect_reads()
        assert viewer.match is None and viewer.table.currentIndex().row() != 1
        assert not viewer.model.find_cells
    finally:
        release.set()
        viewer.close()
        viewer.executor.shutdown(wait=True)
        viewer.deleteLater()


def test_sql_duplicate_headers_keep_all_visible_and_unique_scopes(environment, tmp_path):
    source = tmp_path / 'sql-duplicates.csv'
    source.write_text('id,note\n1,hit\n')
    result = prepare_sql_result(source, 'SELECT note AS duplicate, note AS duplicate, id AS identifier FROM csv_data')
    viewer = SQLResultTab(result)
    viewer.show()
    try:
        settle(viewer)
        viewer.open_find()
        viewer.find_text.setText('hit')
        viewer.find_next()
        settle(viewer)
        assert viewer.match == (0, 0)
        viewer.find_next()
        settle(viewer)
        assert viewer.match == (0, 1)
        viewer.search_controls.set_scope(('duplicate',))
        viewer.find_next()
        assert 'find' not in viewer.tasks and 'unique SQL aliases' in viewer.notice
        viewer.search_controls.set_scope(('identifier',))
        viewer.find_text.setText('1')
        viewer.find_next()
        settle(viewer)
        assert viewer.match == (0, 2)
    finally:
        viewer.close()
        viewer.executor.shutdown(wait=True)
        viewer.deleteLater()


@pytest.mark.parametrize('action', ['stop', 'global'])
def test_sql_highlight_only_jobs_enable_cancel_controls(environment, tmp_path, monkeypatch, action):
    source = tmp_path / 'sql-highlights.csv'
    source.write_text('note\nhit\n')
    result = prepare_sql_result(source, 'SELECT * FROM csv_data')
    viewer = SQLResultTab(result)
    entered, release = Event(), Event()

    def delayed(values, spec, *, cancel):
        entered.set()
        assert release.wait(5)
        return [True] * len(values)

    monkeypatch.setattr(search_ui, 'match_cells', delayed)
    viewer.show()
    try:
        settle(viewer)
        viewer.open_find()
        viewer.find_text.setText('hit')
        QApplication.processEvents()
        assert not viewer.tasks and viewer.highlights.pending
        assert viewer.find_stop.isEnabled() and viewer.cancel_button.isEnabled()
        viewer.highlights.debounce.stop()
        viewer.highlights.start()
        token, future, *_ = viewer.highlights.job
        assert entered.wait(5)
        (viewer.find_stop if action == 'stop' else viewer.cancel_button).click()
        assert token.cancelled and not viewer.highlights.busy
        assert not viewer.find_stop.isEnabled() and not viewer.cancel_button.isEnabled()
        release.set()
        future.result(timeout=5)
        viewer.highlights.collect()
        assert not viewer.model.find_cells and not viewer.highlights.pending
        assert not viewer.highlights.debounce.isActive()
    finally:
        release.set()
        viewer.close()
        viewer.executor.shutdown(wait=True)
        viewer.deleteLater()


@pytest.mark.parametrize('outcome', ['error', 'cancelled'])
def test_stale_sql_find_failure_does_not_overwrite_current_scope_error(environment, tmp_path, monkeypatch, outcome):
    source = tmp_path / 'sql-stale.csv'
    source.write_text('note\nhit\n')
    result = prepare_sql_result(source, 'SELECT * FROM csv_data')
    viewer = SQLResultTab(result)
    entered, release = Event(), Event()

    def delayed(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        if outcome == 'error':
            raise ValueError('obsolete regex compilation failure')
        raise CancelledError()

    monkeypatch.setattr(result, 'find', delayed)
    viewer.show()
    try:
        settle(viewer)
        viewer.open_find()
        viewer.find_text.setText('hit')
        viewer.find_next()
        _, future = viewer.tasks['find']
        assert entered.wait(5)
        viewer.search_controls.set_scope(())
        expected = viewer.notice
        assert 'at least one' in expected
        release.set()
        with pytest.raises(ValueError if outcome == 'error' else CancelledError):
            future.result(timeout=5)
        viewer.collect_reads()
        assert viewer.notice == expected and viewer.match is None
    finally:
        release.set()
        viewer.close()
        viewer.executor.shutdown(wait=True)
        viewer.deleteLater()


def test_search_options_are_transient_and_independent_per_tab(environment, tmp_path):
    first, second = tmp_path / 'first.csv', tmp_path / 'second.csv'
    first.write_text('note\nhit\n')
    second.write_text('note\nHIT\n')
    workspace = WorkspaceWindow()
    try:
        workspace.open_document(first, Selection(), CsvFormat())
        a = workspace.tabs.currentWidget()
        settle(a)
        a.search_controls.set_options((True, True, True, ('note',)))
        workspace.open_document(second, Selection(), CsvFormat())
        b = workspace.tabs.currentWidget()
        settle(b)
        assert b.search_controls.options() == (False, False, False, None)
        workspace.tabs.setCurrentWidget(a)
        assert a.search_controls.options() == (True, True, True, ('note',))
        assert a.selection == b.selection == Selection() and 'search' not in asdict(a.selection)
    finally:
        documents = workspace.documents()
        workspace.close()
        workspace.heavy_executor.shutdown(wait=True)
        for document in documents:
            document.executor.shutdown(wait=True)
        workspace.deleteLater()

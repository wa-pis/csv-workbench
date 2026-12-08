from concurrent.futures import CancelledError, Future

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QFileDialog, QPushButton

from csv_workbench.core import Cancellation, Selection
from csv_workbench.sql_editor_ui import SQLQueryEditor
from csv_workbench.sql_history import QUERY_LIMIT, query_history, remember_query
from csv_workbench.ui import MainWindow


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['sql-query-test', '-platform', 'offscreen'])
    monkeypatch.setattr('csv_workbench.ui.QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    source = tmp_path / 'source.csv'
    source.write_text('id,first name\n1,ёж\n2,other\n', encoding='utf-8')
    grid = MainWindow()
    grid.load_view(source, Selection(visible_columns=('id',)), new_file=True)
    for _ in range(10):
        jobs = [job for job in grid.jobs() if job]
        if not jobs:
            break
        for _, future in jobs:
            try:
                future.result(timeout=5)
            except CancelledError:
                pass
        grid.collect_reads()
    yield grid
    grid.close()
    grid.executor.shutdown(wait=True)
    grid.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def open_dialog(window, monkeypatch, action):
    class TestDialog(QDialog):
        def exec(self):
            self.show()
            QApplication.processEvents()
            action(self)
            return self.result()

    monkeypatch.setattr('csv_workbench.ui.QDialog', TestDialog)
    window.edit_sql()


def button(dialog, text):
    return next(widget for widget in dialog.findChildren(QPushButton) if widget.text() == text)


def capture_submissions(window, monkeypatch):
    calls = []

    def submit(operation, *args, **kwargs):
        calls.append((operation, args, kwargs))
        return Cancellation(), Future()

    monkeypatch.setattr(window, 'submit', submit)
    return calls


def test_history_load_is_explicit_preserves_exact_text_and_never_runs(window, monkeypatch):
    query = 'WITH x AS (\n SELECT "first name" FROM csv_data\n) SELECT * FROM x;\n'
    remember_query(window.settings, query)
    original = window.sql_text
    calls = capture_submissions(window, monkeypatch)

    def interact(dialog):
        editor = dialog.findChild(SQLQueryEditor)
        history = dialog.findChild(QComboBox)
        assert history.currentData() == query
        assert editor.toPlainText() == original
        assert 'first name' in editor.columns  # A hidden source column is still available to SQL.
        button(dialog, 'Load query').click()
        assert editor.toPlainText() == query and calls == []
        button(dialog, 'Remove').click()
        assert editor.toPlainText() == query and history.count() == 0
        assert query_history(window.settings) == []
        assert not button(dialog, 'Load query').isEnabled()
        dialog.reject()

    open_dialog(window, monkeypatch, interact)
    assert not calls and window.sql_text == original and not window.dirty


def test_clear_history_does_not_replace_draft_or_run_sql(window, monkeypatch):
    remember_query(window.settings, 'SELECT id FROM csv_data')
    remember_query(window.settings, 'SELECT count(*) FROM csv_data')
    calls = capture_submissions(window, monkeypatch)

    def interact(dialog):
        editor = dialog.findChild(SQLQueryEditor)
        original = editor.toPlainText()
        button(dialog, 'Clear history').click()
        assert query_history(window.settings) == []
        assert editor.toPlainText() == original
        assert not button(dialog, 'Remove').isEnabled()
        dialog.reject()

    open_dialog(window, monkeypatch, interact)
    assert not calls and not window.dirty


@pytest.mark.parametrize('history_error', [False, True])
def test_run_records_attempt_and_submits_exact_text_to_existing_backend(window, monkeypatch, history_error):
    from csv_workbench.sql_results import prepare_sql_result

    query = 'SELECT "first name" FROM csv_data ORDER BY id DESC;\n'
    if history_error:
        def fail(*_):
            raise OSError('History storage unavailable')
        monkeypatch.setattr('csv_workbench.ui.remember_query', fail)
    calls = capture_submissions(window, monkeypatch)

    def interact(dialog):
        dialog.findChild(SQLQueryEditor).setPlainText(query)
        button(dialog, 'Run').click()

    open_dialog(window, monkeypatch, interact)
    assert calls == [(prepare_sql_result, (window.path, query), {'fmt': window.csv_format})]
    assert window.sql_text == query and window.query_job is not None
    if history_error:
        assert 'History storage unavailable' in window.statusBar().currentMessage()
    else:
        assert query_history(window.settings) == [query]
    window.cancel_operations()
    assert window.query_job[0].cancelled and window.query_job[1].cancelled()
    assert not window.dirty


def test_long_sql_still_runs_but_is_not_stored(window, monkeypatch):
    query = "SELECT '" + 'x' * QUERY_LIMIT + "' FROM csv_data"
    calls = capture_submissions(window, monkeypatch)

    def interact(dialog):
        dialog.findChild(SQLQueryEditor).setPlainText(query)
        button(dialog, 'Run').click()

    open_dialog(window, monkeypatch, interact)
    assert calls[0][1] == (window.path, query)
    assert query_history(window.settings) == []
    assert 'history stores queries up to' in window.statusBar().currentMessage()


def test_completion_and_open_save_sql_preserve_source_and_do_not_execute(window, monkeypatch, tmp_path):
    from PySide6.QtGui import QTextCursor

    source_bytes = window.path.read_bytes()
    query_file, saved = tmp_path / 'query.sql', tmp_path / 'saved.sql'
    text = 'SELECT "first name" FROM csv_data\n'
    query_file.write_text('\ufeff' + text, encoding='utf-8')
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *_: (str(query_file), ''))
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_: (str(saved), ''))
    calls = capture_submissions(window, monkeypatch)

    def interact(dialog):
        editor = dialog.findChild(SQLQueryEditor)
        editor.setPlainText('SELECT "first n')
        editor.moveCursor(QTextCursor.MoveOperation.End)
        button(dialog, 'Complete SQL').click()
        assert editor.completer.model().stringList() == ['"first name"']
        editor.accept_current_completion()
        assert editor.toPlainText() == 'SELECT "first name"'
        button(dialog, 'Open SQL…').click()
        assert editor.toPlainText() == text
        button(dialog, 'Save SQL…').click()
        assert saved.read_text(encoding='utf-8') == text
        assert calls == []
        dialog.reject()

    open_dialog(window, monkeypatch, interact)
    assert window.path.read_bytes() == source_bytes and not window.dirty


def test_blank_query_cannot_run(window, monkeypatch):
    calls = capture_submissions(window, monkeypatch)

    def interact(dialog):
        dialog.findChild(SQLQueryEditor).setPlainText(' \n\t')
        assert not button(dialog, 'Run').isEnabled()
        button(dialog, 'Run').click()
        assert dialog.result() == QDialog.DialogCode.Rejected
        dialog.reject()

    open_dialog(window, monkeypatch, interact)
    assert not calls and query_history(window.settings) == []


def test_run_shortcut_submits_query(window, monkeypatch):
    calls = capture_submissions(window, monkeypatch)

    def interact(dialog):
        editor = dialog.findChild(SQLQueryEditor)
        editor.setFocus()
        QTest.keyClick(editor, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
        assert dialog.result() == QDialog.DialogCode.Accepted

    open_dialog(window, monkeypatch, interact)
    assert len(calls) == 1 and calls[0][1] == (window.path, window.sql_text)

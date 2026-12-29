from concurrent.futures import CancelledError
from threading import Event

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QSettings
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QMenu,
    QMessageBox,
)

from csv_workbench.core import CsvFormat, Selection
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
    raise AssertionError('Background work did not finish')


@pytest.fixture
def ui_environment(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['typed-sort-test', '-platform', 'offscreen'])
    monkeypatch.setattr('csv_workbench.ui.QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Yes)

    def unexpected_dialog(*args):
        raise AssertionError(args[-1])

    monkeypatch.setattr(QMessageBox, 'critical', unexpected_dialog)
    monkeypatch.setattr(QMessageBox, 'warning', unexpected_dialog)
    yield app
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def window(ui_environment, tmp_path):
    source = tmp_path / 'input.csv'
    source.write_text('id,value,bucket\n' + ''.join(f'{i},{i},keep\n' for i in range(1001))
                      + 'excluded,-99,hide\n')
    grid = MainWindow()
    grid.load_view(source, Selection(filters=(('bucket', 'keep'),), pinned_columns=('id',),
                                     column_types=(('value', 'text', True),)), new_file=True)
    settle(grid)
    grid.show()
    ui_environment.processEvents()
    yield grid
    grid.close()
    grid.executor.shutdown(wait=True)
    grid.deleteLater()


def test_header_type_change_sorts_full_filtered_view_and_unsaved_edits(window, monkeypatch):
    window.cycle_column_sort(1, False)
    settle(window)
    assert window.model.rows[:3] == [('0', '0', 'keep'), ('1', '1', 'keep'), ('10', '10', 'keep')]
    assert window.model.setData(window.model.index(1, 1), '1001')
    settle(window)
    original_history = window.history_pos

    def choose_integer(menu, *_):
        submenu = next(action.menu() for action in menu.actions()
                       if action.menu() and action.menu().title() == 'Sort Values As')
        choices = submenu.actions()
        assert [action.text() for action in choices] == ['Text', 'Integer', 'Number', 'Date', 'Boolean']
        assert [action.text() for action in choices if action.isChecked()] == ['Text']
        assert all(action.isCheckable() for action in choices)
        assert 'empty strings, then NULL' in choices[0].toolTip()
        return next(action for action in choices if action.text() == 'Integer')

    class HeaderMenu(QMenu):
        def exec(self, *args):
            return choose_integer(self, *args)

    monkeypatch.setattr('csv_workbench.ui.QMenu', HeaderMenu)
    header = window.table.horizontalHeader()
    window.column_layout_menu(QPoint(header.sectionViewportPosition(1) + 2, 2))
    assert window.view_job is not None
    settle(window)
    assert window.model.rows[:3] == [('0', '0', 'keep'), ('2', '2', 'keep'), ('3', '3', 'keep')]
    assert window.selection.sort_types == (('value', 'integer'),)
    assert window.selection.column_types == (('value', 'text', True),)
    assert window.table.pinned_sections == (0,)
    assert window.history_pos == original_history and window.dirty
    window.go_to_edge(True)
    settle(window)
    assert window.model.offset > 0
    assert window.model.rows[-1] == ('1', '1001', 'keep')
    assert not window.has_more
    window.move_history(-1)
    settle(window)
    window.go_to_edge(True)
    settle(window)
    assert window.model.rows[-1] == ('1000', '1000', 'keep')


def test_inactive_type_preference_waits_for_sort_and_alt_keeps_other_keys(window):
    rows = list(window.model.rows)
    window.set_sort_type('value', 'integer')
    assert window.view_job is None
    assert window.selection.sort_keys == () and window.model.rows == rows
    window.cycle_column_sort(1, False)
    settle(window)
    assert window.model.rows[2] == ('2', '2', 'keep')
    window.cycle_column_sort(0, True)
    settle(window)
    assert window.selection.sort_keys == (('value', False), ('id', False))
    window.set_sort_type('id', 'integer')
    settle(window)
    assert window.selection.sort_keys == (('value', False), ('id', False))
    assert dict(window.selection.sort_types) == {'value': 'integer', 'id': 'integer'}
    window.cycle_column_sort(1, False)
    settle(window)
    assert window.model.rows[0] == ('1000', '1000', 'keep')


def test_selection_dialog_primary_type_preserves_inactive_preferences(window, monkeypatch):
    window.set_sort_type('id', 'integer')
    window.cycle_column_sort(1, False)
    settle(window)

    def choose_number(dialog):
        value_type = dialog.findChild(QComboBox, 'sort-value-type')
        assert value_type.currentData() == 'text'
        value_type.setCurrentIndex(value_type.findData('number'))
        buttons = dialog.findChild(QDialogButtonBox)
        buttons.button(QDialogButtonBox.StandardButton.Apply).click()
        return QDialog.DialogCode.Accepted

    class SelectionDialog(QDialog):
        def exec(self):
            return choose_number(self)

    monkeypatch.setattr('csv_workbench.ui.QDialog', SelectionDialog)
    window.edit_selection()
    settle(window)
    assert dict(window.selection.sort_types) == {'id': 'integer', 'value': 'number'}
    assert window.model.rows[2] == ('2', '2', 'keep')


def test_cancelled_type_change_preserves_previous_view_and_edits(window, monkeypatch):
    window.cycle_column_sort(1, False)
    settle(window)
    assert window.model.setData(window.model.index(0, 1), '1001')
    settle(window)
    previous = window.selection
    rows = list(window.model.rows)
    edits = dict(window.model.edits)
    entered, release = Event(), Event()

    def blocked_result(*_args, cancel, **_kwargs):
        entered.set()
        assert release.wait(5)
        cancel.check()
        raise AssertionError('Cancelled work continued')

    with monkeypatch.context() as patch:
        patch.setattr('csv_workbench.ui.prepare_editable_result', blocked_result)
        window.set_sort_type('value', 'integer')
        token, future = window.view_job
        assert entered.wait(5)
        try:
            assert not window.columns_action.isEnabled()
            window.cancel_button.click()
            assert token.cancelled
        finally:
            release.set()
        with pytest.raises(CancelledError):
            future.result(timeout=5)
        settle(window)
    assert window.selection == previous
    assert window.model.rows == rows and dict(window.model.edits) == edits
    assert window.dirty and window.columns_action.isEnabled()
    window.set_sort_type('value', 'integer')
    settle(window)
    assert window.model.rows[0] == ('1', '1', 'keep')
    assert window.selection.sort_types == (('value', 'integer'),)


def test_type_preferences_and_edits_remain_in_their_tab(ui_environment, tmp_path):
    first, second = tmp_path / 'a.csv', tmp_path / 'b.csv'
    first.write_text('value\n10\n2\n')
    second.write_text('value\n3\n11\n')
    workspace = WorkspaceWindow()
    try:
        workspace.open_document(first, Selection(sort_column='value', pinned_columns=('value',)),
                                CsvFormat())
        a = workspace.tabs.currentWidget()
        settle(a)
        a.set_sort_type('value', 'integer')
        settle(a)
        assert a.model.rows == [('2',), ('10',)]
        assert a.model.setData(a.model.index(0, 0), '12')
        settle(a)
        workspace.open_document(second, Selection(sort_column='value'), CsvFormat())
        b = workspace.tabs.currentWidget()
        settle(b)
        assert b.model.rows == [('11',), ('3',)]
        assert b.selection.sort_types == ()
        workspace.tabs.setCurrentWidget(a)
        assert a.model.rows == [('10',), ('12',)]
        assert a.selection.sort_types == (('value', 'integer'),)
        assert a.table.pinned_sections == (0,) and a.dirty
    finally:
        documents = workspace.documents()
        workspace.close()
        workspace.heavy_executor.shutdown(wait=True)
        for document in documents:
            document.executor.shutdown(wait=True)
        workspace.deleteLater()

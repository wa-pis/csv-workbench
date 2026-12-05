import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QModelIndex, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QWidget

from csv_workbench.accessibility import MAX_CELLS, AccessibleTableView, visible_cells
from csv_workbench.record_ui import RecordPanel


@pytest.fixture
def panel():
    app = QApplication.instance() or QApplication(['record-test', '-platform', 'offscreen'])
    panel = RecordPanel()
    panel.resize(640, 480)
    panel.show()
    app.processEvents()
    yield panel
    panel.close()
    panel.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def accept_edits(panel):
    def apply(column, value):
        values = list(panel.model.values)
        values[column] = value
        panel.set_record(panel.row_number, panel.model.headers, values, panel.model.editable)

    panel.cellEdited.connect(apply)


def test_record_values_distinguish_null_empty_and_preserve_raw_text(panel):
    values = (None, '', '001', 'ёж 漢字', 'first\nsecond')
    panel.set_record(1234, ['missing', 'empty', 'id', 'text', 'multiline'], values, True)
    assert panel.row_label.text() == 'Row 1,234'
    assert panel.model.values == values
    assert [panel.model.index(row, 1).data() for row in range(5)] == [
        'NULL', '""', '001', 'ёж 漢字', 'first\nsecond',
    ]
    assert panel.model.index(0, 1).data(Qt.ItemDataRole.ToolTipRole) == 'NULL (missing value)'
    assert panel.model.index(1, 1).data(Qt.ItemDataRole.ToolTipRole) == 'Empty string ("")'
    assert panel.model.rowCount(panel.model.index(0, 0)) == 0
    assert panel.model.columnCount(panel.model.index(0, 0)) == 0


def test_filtered_edit_uses_original_column_and_owner_accepts_snapshot(panel):
    panel.set_record(2, ['first', 'second', 'third'], ['a', 'b', 'c'], True)
    requests = []
    panel.cellEdited.connect(lambda column, value: requests.append((column, value)))
    panel.search.setText('second')
    assert panel.proxy.rowCount() == 1
    assert panel.proxy.setData(panel.proxy.index(0, 1), '001')
    assert requests == [(1, '001')]
    assert panel.model.values == ('a', 'b', 'c')
    accept_edits(panel)
    assert panel.proxy.setData(panel.proxy.index(0, 1), 'ёж')
    assert requests[-1] == (1, 'ёж')
    assert panel.model.values == ('a', 'ёж', 'c')
    assert panel.search.text() == 'second'
    assert panel.proxy.mapToSource(panel.table.currentIndex()).row() == 1


def test_null_empty_actions_and_read_only_guard(panel):
    panel.set_record(1, ['value'], ['initial'], True)
    requests = []
    panel.cellEdited.connect(lambda column, value: requests.append((column, value)))
    accept_edits(panel)
    panel.null_button.click()
    assert panel.model.values == (None,)
    panel.empty_button.click()
    assert panel.model.values == ('',)
    assert requests == [(0, None), (0, '')]
    assert panel.model.setData(panel.model.index(0, 1), '')
    assert len(requests) == 2
    assert not panel.model.setData(panel.model.index(0, 0), 'renamed')
    assert not panel.model.setData(QModelIndex(), 'invalid')
    assert not panel.model.setData(panel.model.index(0, 1), 42)
    panel.set_record(1, ['value'], ['saved'], False)
    assert not panel.model.index(0, 1).flags() & Qt.ItemFlag.ItemIsEditable
    assert not panel.null_button.isEnabled() and not panel.empty_button.isEnabled()
    assert not panel.proxy.setData(panel.proxy.index(0, 1), 'rejected')
    assert requests == [(0, None), (0, '')]


def test_search_matches_field_and_unicode_value_without_changing_column_mapping(panel):
    panel.set_record(1, ['first', 'second', 'third'], ['a', 'ёж', 'c'], True)
    panel.search.setText('ЁЖ')
    assert panel.proxy.rowCount() == 1
    assert panel.proxy.mapToSource(panel.proxy.index(0, 0)).row() == 1
    panel.search.setText('THIRD')
    assert panel.proxy.index(0, 0).data() == 'third'
    panel.search.setText('not present')
    assert panel.proxy.rowCount() == 0
    assert not panel.null_button.isEnabled() and not panel.empty_button.isEnabled()
    assert panel.model.headers == ('first', 'second', 'third')


def test_new_record_discards_editor_and_late_commit_from_previous_context(panel):
    panel.set_record(1, ['value'], ['first record'], True)
    requests = []
    panel.cellEdited.connect(lambda column, value: requests.append((column, value)))
    panel.table.edit(panel.proxy.index(0, 1))
    QApplication.processEvents()
    editor = next(editor for editor in panel.table.findChildren(QLineEdit) if editor.isVisible())
    editor.setText('stale edit')
    panel.set_record(2, ['value'], ['second record'], True)
    panel.table.itemDelegate().setModelData(editor, panel.proxy, panel.proxy.index(0, 1))
    assert not editor.isVisible()
    assert requests == []
    assert panel.model.values == ('second record',)


def test_current_editor_commit_and_escape_follow_normal_delegate_path(panel):
    panel.set_record(1, ['value'], ['before'], True)
    requests = []
    panel.cellEdited.connect(lambda column, value: requests.append((column, value)))
    accept_edits(panel)
    panel.table.edit(panel.proxy.index(0, 1))
    QApplication.processEvents()
    editor = next(editor for editor in panel.table.findChildren(QLineEdit) if editor.isVisible())
    editor.setText('after')
    QTest.keyClick(editor, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert requests == [(0, 'after')]
    assert panel.model.values == ('after',)
    panel.table.edit(panel.proxy.index(0, 1))
    QApplication.processEvents()
    editor = next(editor for editor in panel.table.findChildren(QLineEdit) if editor.isVisible())
    editor.setText('cancelled')
    QTest.keyClick(editor, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert requests == [(0, 'after')]
    assert panel.model.values == ('after',)


def test_navigation_is_explicit_and_clearing_record_disables_edit_actions(panel):
    navigation = []
    panel.previousRequested.connect(lambda: navigation.append('previous'))
    panel.nextRequested.connect(lambda: navigation.append('next'))
    assert not panel.previous_button.isEnabled() and not panel.next_button.isEnabled()
    panel.set_navigation(True, True)
    panel.previous_button.click()
    panel.next_button.click()
    assert navigation == ['previous', 'next']
    panel.set_record(None, [], [], False)
    assert panel.row_label.text() == 'No record'
    assert panel.proxy.rowCount() == 0
    assert not panel.null_button.isEnabled() and not panel.empty_button.isEnabled()


def test_wide_record_uses_virtual_cells_and_bounded_accessibility(panel):
    before = len(panel.findChildren(QWidget))
    headers = [f'column {column}' for column in range(4000)]
    panel.set_record(9, headers, ['value'] * 4000, True)
    QApplication.processEvents()
    assert isinstance(panel.table, AccessibleTableView)
    assert panel.model.rowCount() == panel.proxy.rowCount() == 4000
    assert len(panel.findChildren(QLineEdit)) == 1  # Search; cell editors are created only on demand.
    assert len(panel.findChildren(QWidget)) < before + MAX_CELLS
    assert 0 < len(visible_cells(panel.table)) <= MAX_CELLS
    panel.table.setCurrentIndex(panel.proxy.index(3999, 1))
    panel.table.scrollTo(panel.proxy.index(3999, 1))
    QApplication.processEvents()
    panel.set_record(10, headers, ['next'] * 4000, True)
    assert panel.proxy.mapToSource(panel.table.currentIndex()).row() == 3999
    assert panel.table.currentIndex().data() == 'next'


def test_invalid_snapshot_keeps_the_existing_record(panel):
    panel.set_record(1, ['value'], ['before'], True)
    with pytest.raises(ValueError, match='same length'):
        panel.set_record(2, ['value', 'extra'], ['bad'], True)
    assert panel.row_number == 1
    assert panel.model.values == ('before',)

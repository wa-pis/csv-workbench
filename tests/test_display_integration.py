"""Desktop display preferences are metadata over the complete raw document."""

import csv
from concurrent.futures import CancelledError
from dataclasses import replace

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
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMenu, QMessageBox

from csv_workbench import ui
from csv_workbench.core import CsvFormat, Selection
from csv_workbench.display_formats import MAX_WRAP_LINES
from csv_workbench.ui import BUFFER_ROWS, MainWindow, WorkspaceWindow


def rule(name, kind='number', precision=2, grouping=False, date_format='YYYY-MM-DD', wrap=False):
    return name, kind, precision, grouping, date_format, wrap


def pump():
    for _ in range(3):
        QApplication.processEvents()


def settle(document):
    for _ in range(25):
        jobs = [job for job in document.jobs() if job]
        if not jobs:
            pump()
            return
        for _, future in jobs:
            try:
                future.result(timeout=15)
            except CancelledError:
                pass
        document.collect_reads()
    raise AssertionError('Display integration jobs did not settle')


@pytest.fixture
def grid(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['display-integration', '-platform', 'offscreen'])
    monkeypatch.setattr(ui, 'QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat,
    ))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, 'information', lambda *_: None)
    warnings = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: warnings.append(args))
    monkeypatch.setattr(QMessageBox, 'critical', lambda *args: warnings.append(args))
    workspace = WorkspaceWindow()
    workspace.resize(800, 500)
    workspace.show()
    document = workspace.tabs.currentWidget()
    document.display_test_warnings = warnings
    source = tmp_path / 'display.csv'
    with source.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['id', 'amount', 'date', 'note', 'bucket'])
        writer.writerows((
            f'{i:05}', f'{i:05}.125', '2024-02-29',
            'one\ntwo\nthree\nfour' if i % 2 == 0 else 'ordinary text',
            'keep' if i % 2 == 0 else 'other',
        ) for i in range(1501))
    document.load_view(source, Selection(), new_file=True)
    settle(document)
    document.source_poll.stop()
    document.table.setCurrentIndex(document.model.index(0, 1))
    document.table.setFocus()
    pump()
    yield document
    app.clipboard().clear()
    documents = workspace.documents()
    for item in documents:
        if item.recovery_future:
            item.recovery_future.result(timeout=15)
    workspace.close()
    workspace.heavy_executor.shutdown(wait=True)
    for item in documents:
        item.executor.shutdown(wait=True)
    workspace.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def current_key(document):
    return document.model.cell_key(document.table.currentIndex())


def select_cell(document, row, column):
    index = document.model.index(row, column)
    document.table.setCurrentIndex(index)
    document.table.selectionModel().select(
        QItemSelection(index, index), QItemSelectionModel.SelectionFlag.ClearAndSelect,
    )
    return index


def test_format_change_preserves_edit_history_selection_scroll_and_accepted_view(grid, monkeypatch):
    assert grid.model.setData(grid.model.index(1, 1), '0009.995')
    settle(grid)
    grid.go_to_row(801, column=1)
    settle(grid)
    table = grid.table
    for column in range(grid.model.columnCount()):
        table.setColumnWidth(column, 240)
    grid.adjusting = True
    table.horizontalScrollBar().setValue(70)
    table.verticalScrollBar().setValue(100)
    grid.adjusting = False
    pump()
    before = (
        current_key(grid), table.selectionModel().selection(),
        table.horizontalScrollBar().value(), table.verticalScrollBar().value(),
        grid.history_pos, grid.clean_pos, tuple(grid.history), grid.model.edits.copy(),
        list(grid.model.rows), list(grid.model.row_ids), grid.result,
    )

    def forbidden(*args, **kwargs):
        pytest.fail('A display preference submitted CSV work')

    monkeypatch.setattr(grid, 'submit', forbidden)
    grid.set_display_formats((rule('amount', grouping=True), rule('date', kind='date',
                              date_format='DD/MM/YYYY')))
    pump()
    after = (
        current_key(grid), table.selectionModel().selection(),
        table.horizontalScrollBar().value(), table.verticalScrollBar().value(),
        grid.history_pos, grid.clean_pos, tuple(grid.history), grid.model.edits.copy(),
        list(grid.model.rows), list(grid.model.row_ids), grid.result,
    )
    assert after == before
    assert grid.dirty and grid.view_job is grid.page_job is None
    cell = table.currentIndex()
    assert cell.data(Qt.ItemDataRole.EditRole).endswith('.125')
    assert cell.data().endswith('.12')
    assert not grid.display_test_warnings


@pytest.mark.parametrize('pinned', [False, True], ids=['ordinary', 'pinned'])
def test_inline_edit_copy_and_history_keep_raw_text_in_formatted_cell(grid, pinned):
    if pinned:
        grid.apply_column_layout(replace(grid.selection, pinned_columns=('amount',)))
    grid.set_display_formats((rule('amount', grouping=True),))
    index = select_cell(grid, 0, 1)
    assert index.data() == '0.12'
    grid.edit_current_cell()
    pump()
    editor = grid.completion_delegate.editor
    assert editor is not None and editor.text() == '00000.125'
    editor.setText('0009.995')
    QTest.keyClick(editor, Qt.Key.Key_Return)
    settle(grid)
    index = select_cell(grid, 0, 1)
    assert grid.model.cell_value(index) == '0009.995'
    assert index.data() == '10.00'
    assert grid.history_pos == 1 and grid.dirty
    if pinned:
        assert grid.table.pinned.model().index(0, 1).data() == '10.00'
    grid.copy_range('TSV')
    assert QApplication.clipboard().text() == '0009.995\r\n'
    grid.move_history(-1)
    settle(grid)
    assert grid.model.index(0, 1).data() == '0.12'
    assert grid.model.index(0, 1).data(Qt.ItemDataRole.EditRole) == '00000.125'
    grid.move_history(1)
    settle(grid)
    assert grid.model.index(0, 1).data() == '10.00'
    assert grid.model.index(0, 1).data(Qt.ItemDataRole.EditRole) == '0009.995'
    assert not grid.display_test_warnings


def test_quick_filter_uses_raw_value_instead_of_rounded_display(grid):
    grid.set_display_formats((rule('amount'),))
    target = grid.model.index(0, 1)
    assert target.data() == '0.12'
    grid.quick_filter(target, 'equals')
    settle(grid)
    assert grid.selection.exact_filters == (('amount', 'equals', '00000.125'),)
    assert grid.model.rows == [('00000', '00000.125', '2024-02-29', 'one\ntwo\nthree\nfour', 'keep')]
    assert grid.model.index(0, 1).data() == '0.12'


def test_save_and_export_preserve_raw_hidden_and_unloaded_values(grid, tmp_path, monkeypatch):
    grid.load_view(grid.path, Selection(
        filters=(('bucket', 'keep'),), sort_column='amount',
        sort_types=(('amount', 'number'),), visible_columns=('amount', 'date'),
        pinned_columns=('amount',),
    ))
    settle(grid)
    grid.set_display_formats((rule('amount', grouping=True), rule('date', kind='date',
                              date_format='DD.MM.YYYY')))
    grid.go_to_edge(True)
    settle(grid)
    cell = grid.table.currentIndex()
    assert grid.model.cell_key(cell)[0] == 1500
    assert grid.model.setData(cell, '001999.995')
    settle(grid)
    grid.save_document()
    settle(grid)
    with grid.path.open(encoding='utf-8', newline='') as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == ['id', 'amount', 'date', 'note', 'bucket']
    assert len(rows) == 1502
    assert rows[1][1:3] == ['00000.125', '2024-02-29']
    assert rows[2][1:3] == ['00001.125', '2024-02-29']
    assert rows[-1][1:3] == ['001999.995', '2024-02-29']
    output = tmp_path / 'view.csv'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_: (str(output), ''))
    monkeypatch.setattr(MainWindow, 'configure_export_format', lambda _: CsvFormat())
    grid.save_selection()
    settle(grid)
    with output.open(encoding='utf-8', newline='') as handle:
        exported = list(csv.reader(handle))
    assert exported[0] == ['amount', 'date'] and len(exported) == 752
    assert exported[1] == ['00000.125', '2024-02-29']
    assert exported[-1] == ['001999.995', '2024-02-29']
    assert grid.selection.display_formats
    grid.move_history(-1)
    settle(grid)
    grid.go_to_edge(True)
    settle(grid)
    assert grid.model.cell_value(grid.table.currentIndex()) == '01500.125'
    assert grid.table.currentIndex().data() == '1,500.12'
    assert grid.dirty and not grid.display_test_warnings


def test_formats_follow_schema_identities_and_full_schema_undo_redo(grid):
    original = (rule('amount', grouping=True), rule('note', kind='raw', wrap=True))
    grid.set_display_formats(original)
    grid.change_document_column('rename', column='amount', name='Amount')
    settle(grid)
    assert {row[0]: row[1:] for row in grid.selection.display_formats}['Amount'] == original[0][1:]
    assert not any(row[0] == 'amount' for row in grid.selection.display_formats)
    grid.change_document_column('duplicate', column='Amount', name='snapshot')
    settle(grid)
    assert next(row for row in grid.selection.display_formats if row[0] == 'snapshot')[1:] == original[0][1:]
    grid.change_document_column('delete', column='Amount')
    settle(grid)
    assert not any(row[0] == 'Amount' for row in grid.selection.display_formats)
    assert grid.model.index(0, grid.model.headers.index('snapshot')).data() == '0.12'
    grid.change_document_column('add', name='Amount')
    settle(grid)
    assert not any(row[0] == 'Amount' for row in grid.selection.display_formats)
    grid.move_history(-1)
    settle(grid)
    grid.move_history(-1)
    settle(grid)
    assert next(row for row in grid.selection.display_formats if row[0] == 'Amount')[1:] == original[0][1:]
    grid.move_history(-1)
    settle(grid)
    grid.move_history(-1)
    settle(grid)
    assert grid.selection.display_formats == original
    for _ in range(4):
        grid.move_history(1)
        settle(grid)
    assert 'Amount' in grid.source_headers and not any(
        row[0] == 'Amount' for row in grid.selection.display_formats
    )
    assert not grid.display_test_warnings


def test_independent_tab_preferences_and_inactive_updates_preserve_focus(grid, tmp_path):
    grid.set_display_formats((rule('amount', grouping=True),))
    other_path = tmp_path / 'other.csv'
    other_path.write_text('amount\n001234.567\n', encoding='utf-8')
    other = grid.workspace.add_document_tab()
    other.load_view(other_path, Selection(), new_file=True)
    settle(other)
    other.source_poll.stop()
    other.set_display_formats((rule('amount', precision=0),))
    other.table.setFocus()
    pump()
    focus = QApplication.focusWidget()
    grid.set_display_formats((rule('amount', precision=3, grouping=True),))
    pump()
    assert grid.workspace.tabs.currentWidget() is other and QApplication.focusWidget() is focus
    assert other.model.index(0, 0).data() == '1235'
    grid.workspace.tabs.setCurrentWidget(grid)
    pump()
    assert grid.model.index(0, 1).data() == '0.125'
    assert other.selection.display_formats == (rule('amount', precision=0),)


def test_wrapping_caps_uniform_height_and_preserves_anchor_without_work(grid, monkeypatch):
    grid.apply_column_layout(replace(grid.selection, pinned_columns=('note',)))
    grid.load_page(200)
    settle(grid)
    grid.load_page(400)
    settle(grid)
    table = grid.table
    for column in range(grid.model.columnCount()):
        table.setColumnWidth(column, 240)
    grid.adjusting = True
    select_cell(grid, 450, 1)
    table.verticalScrollBar().setValue(400 * table.verticalHeader().defaultSectionSize() + 7)
    table.horizontalScrollBar().setValue(80)
    grid.adjusting = False
    pump()
    anchor = table.rowAt(0)
    before = (grid.model.offset + anchor, table.rowViewportPosition(anchor), current_key(grid),
              table.selectionModel().selection(), table.horizontalScrollBar().value())
    compact = table.verticalHeader().defaultSectionSize()

    def forbidden(*args, **kwargs):
        pytest.fail('Wrapping scanned CSV or resized rows from all cell contents')

    monkeypatch.setattr(grid, 'submit', forbidden)
    monkeypatch.setattr(table, 'resizeRowsToContents', forbidden)
    monkeypatch.setattr(table.pinned, 'resizeRowsToContents', forbidden)
    grid.set_display_formats((rule('note', kind='raw', wrap=True),))
    pump()
    wrapped = table.verticalHeader().defaultSectionSize()
    assert compact < wrapped <= (table.fontMetrics().lineSpacing() + 2) * MAX_WRAP_LINES + 12
    anchor = table.rowAt(0)
    after = (grid.model.offset + anchor, table.rowViewportPosition(anchor), current_key(grid),
             table.selectionModel().selection(), table.horizontalScrollBar().value())
    assert after == before
    assert table.pinned.verticalHeader().defaultSectionSize() == wrapped
    assert all(table.rowHeight(row) == table.pinned.rowHeight(row) == wrapped
               for row in (0, len(grid.model.rows) // 2, len(grid.model.rows) - 1))
    assert table.verticalScrollBar().value() == table.pinned.verticalScrollBar().value()
    grid.set_display_formats(())
    pump()
    assert table.verticalHeader().defaultSectionSize() == compact
    assert not grid.display_test_warnings


def test_wrapped_buffer_eviction_prepend_and_keyboard_edges_keep_source_ordinals(grid):
    grid.set_display_formats((rule('note', kind='raw', wrap=True),))
    grid.load_page(200)
    settle(grid)
    grid.load_page(400)
    settle(grid)
    assert len(grid.model.rows) == BUFFER_ROWS
    table = grid.table
    grid.adjusting = True
    select_cell(grid, 400, 1)
    table.verticalScrollBar().setValue(300 * table.verticalHeader().defaultSectionSize() + 5)
    grid.adjusting = False
    pump()
    anchor = table.rowAt(0)
    before = grid.model.offset + anchor, table.rowViewportPosition(anchor), current_key(grid)
    grid.load_page(600)
    settle(grid)
    anchor = table.rowAt(0)
    assert (grid.model.offset + anchor, table.rowViewportPosition(anchor), current_key(grid)) == before
    assert len(grid.model.rows) <= BUFFER_ROWS and grid.model.offset == 200
    grid.load_page(0)
    settle(grid)
    anchor = table.rowAt(0)
    assert (grid.model.offset + anchor, table.rowViewportPosition(anchor), current_key(grid)) == before
    grid.adjusting = True
    table.setCurrentIndex(grid.model.index(len(grid.model.rows) - 1, 1))
    grid.adjusting = False
    next_ordinal = grid.model.offset + len(grid.model.rows)
    table.moveCursor(table.CursorAction.MoveDown, Qt.KeyboardModifier.NoModifier)
    settle(grid)
    assert grid.model.offset + table.currentIndex().row() == next_ordinal
    assert table.currentIndex().column() == 1 and len(grid.model.rows) <= BUFFER_ROWS
    grid.go_to_edge(True)
    settle(grid)
    assert grid.model.offset + table.currentIndex().row() == 1500
    assert grid.model.index(table.currentIndex().row(), 1).data(Qt.ItemDataRole.EditRole) == '01500.125'
    assert table.verticalHeader().defaultSectionSize() == table.rowHeight(0)
    assert not grid.display_test_warnings


def test_accepted_display_dialog_reads_only_loaded_sample_and_does_not_dirty_csv(grid, monkeypatch):
    original = grid.path.read_bytes()

    def forbidden(*args, **kwargs):
        pytest.fail('A display dialog submitted CSV work')

    def choose(dialog):
        assert dialog.column.currentText() == 'amount'
        assert dialog.raw_preview.text() == '00000.125'
        dialog.kind.setCurrentIndex(dialog.kind.findData('number'))
        dialog.grouping.setChecked(True)
        assert dialog.preview.text() == '0.12'
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(grid, 'submit', forbidden)
    monkeypatch.setattr(ui.DisplayFormatDialog, 'exec', choose)
    grid.configure_display_formats('amount')
    pump()
    assert grid.selection.display_formats == (rule('amount', grouping=True),)
    assert not grid.dirty and grid.history_pos == 0 and not grid.history
    assert grid.path.read_bytes() == original


@pytest.mark.parametrize('stale', ['cancel', 'selection', 'tab', 'source'])
def test_cancelled_or_stale_display_dialog_keeps_accepted_preferences(grid, monkeypatch, stale):
    def choose(dialog):
        dialog.kind.setCurrentIndex(dialog.kind.findData('number'))
        dialog.grouping.setChecked(True)
        if stale == 'selection':
            grid.selection = replace(grid.selection, sort_types=(('id', 'integer'),))
        elif stale == 'tab':
            grid.workspace.add_document_tab()
        elif stale == 'source':
            with grid.path.open('a', encoding='utf-8', newline='') as source:
                source.write('99999,09999.125,2024-02-29,new,other\r\n')
        return QDialog.DialogCode.Rejected if stale == 'cancel' else QDialog.DialogCode.Accepted

    monkeypatch.setattr(ui.DisplayFormatDialog, 'exec', choose)
    grid.configure_display_formats('amount')
    assert not grid.selection.display_formats and not grid.model.display_formats
    assert grid.history_pos == 0 and not grid.dirty and grid.view_job is None
    assert not grid.display_test_warnings


@pytest.mark.parametrize('pinned', [False, True], ids=['ordinary', 'pinned'])
@pytest.mark.parametrize('stale', [False, True], ids=['current', 'stale'])
def test_header_format_action_uses_clicked_column_and_rejects_stale_context(
    grid, monkeypatch, pinned, stale,
):
    if pinned:
        grid.apply_column_layout(replace(grid.selection, pinned_columns=('date',)))
    seen = []

    class HeaderMenu(QMenu):
        def exec(self, *_):
            option = next(action for action in self.actions()
                          if action.text() == 'Column Display Format…')
            assert option.isEnabled()
            if stale:
                grid.selection = replace(grid.selection, sort_types=(('id', 'integer'),))
            return option

    monkeypatch.setattr(ui, 'QMenu', HeaderMenu)
    monkeypatch.setattr(grid, 'configure_display_formats', lambda name: seen.append(name))
    header = (grid.table.pinned if pinned else grid.table).horizontalHeader()
    grid.column_layout_menu(QPoint(header.sectionViewportPosition(2) + 3, 3), header)
    assert seen == ([] if stale else ['date'])


def test_display_action_is_discoverable_and_disabled_for_editor_or_changed_source(grid):
    command = next(command for command in grid.desktop_commands()
                   if command.control is grid.display_formats_action)
    assert command.title == 'Column Display Format' and command.enabled
    assert 'Edit' in command.path
    grid.source_changed = True
    grid.update_status()
    assert not command.enabled and command.reason
    assert not grid.set_display_formats((rule('amount'),))
    grid.source_changed = False
    grid.update_status()
    grid.edit_current_cell()
    pump()
    editor = grid.completion_delegate.editor
    assert editor is not None and editor.text() == '00000.125'
    assert not grid.can_format_columns()
    assert not grid.set_display_formats((rule('amount'),))
    assert not grid.selection.display_formats and editor.text() == '00000.125'
    QTest.keyClick(editor, Qt.Key.Key_Escape)
    pump()


def test_hiding_and_reshowing_wrapped_column_retains_its_presentation_preferences(grid):
    compact = grid.table.verticalHeader().defaultSectionSize()
    rules = (rule('amount'), rule('note', kind='raw', wrap=True))
    grid.set_display_formats(rules)
    pump()
    wrapped = grid.table.verticalHeader().defaultSectionSize()
    assert wrapped > compact
    grid.apply_column_layout(replace(grid.selection, visible_columns=('amount', 'date')))
    settle(grid)
    assert grid.model.headers == ['amount', 'date']
    assert grid.table.verticalHeader().defaultSectionSize() == compact
    assert grid.selection.display_formats == rules
    grid.set_visible_columns(grid.source_headers)
    settle(grid)
    assert grid.table.verticalHeader().defaultSectionSize() == wrapped
    assert grid.selection.display_formats == rules
    assert grid.model.index(0, 1).data() == '0.12'

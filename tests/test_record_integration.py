from concurrent.futures import CancelledError

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt
from PySide6.QtWidgets import QApplication, QDockWidget, QLineEdit, QMessageBox

from csv_workbench.core import CsvFormat, Selection
from csv_workbench.ui import BUFFER_ROWS, MainWindow, WorkspaceWindow


def settle(document):
    for _ in range(20):
        jobs = [job for job in document.jobs() if job]
        if not jobs:
            QApplication.processEvents()
            if not any(document.jobs()):
                return
            continue
        for _, future in jobs:
            try:
                future.result(timeout=5)
            except CancelledError:
                pass
        document.collect_reads()
        QApplication.processEvents()
    raise AssertionError('Document jobs did not settle.')


@pytest.fixture
def windows(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['record-integration', '-platform', 'offscreen'])
    monkeypatch.setattr('csv_workbench.ui.QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat,
    ))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, 'warning', lambda *_: None)
    monkeypatch.setattr(QMessageBox, 'critical', lambda *_: None)
    created = []

    def create(*, workspace=False):
        window = WorkspaceWindow() if workspace else MainWindow()
        window.resize(900, 600)
        window.show()
        created.append(window)
        app.processEvents()
        return window

    yield create
    for window in reversed(created):
        documents = window.documents() if isinstance(window, WorkspaceWindow) else [window]
        window.close()
        if isinstance(window, WorkspaceWindow):
            window.heavy_executor.shutdown(wait=True)
        for document in documents:
            document.executor.shutdown(wait=True)
        window.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def source(tmp_path):
    path = tmp_path / 'records.csv'
    path.write_text('id,group,note,hidden\n1,keep,first,x\n2,drop,second,y\n'
                    '3,keep,third,z\n4,keep,,z\n5,keep,"",z\n')
    return path


def open_record(document, path, selection=None, *, row=0, column=0):
    document.load_view(path, selection or Selection(), new_file=True)
    settle(document)
    document.table.setCurrentIndex(document.model.index(row, column))
    document.show_record()
    QApplication.processEvents()
    return document.record_panel


def panel_index(panel, name):
    return panel.proxy.mapFromSource(panel.model.index(panel.model.headers.index(name), 1))


def test_modeless_record_preserves_visual_order_and_edits_filtered_source_id(windows, source):
    window = windows()
    selection = Selection(
        filters=(('group', 'keep'),), sort_column='id', descending=True,
        visible_columns=('id', 'note'), column_order=('note', 'id'), pinned_columns=('note',),
    )
    panel = open_record(window, source, selection)
    assert isinstance(window.record_dock, QDockWidget) and window.record_dock.isVisible()
    assert window.dockWidgetArea(window.record_dock) == Qt.DockWidgetArea.RightDockWidgetArea
    assert window.record_dock.windowModality() == Qt.WindowModality.NonModal
    header = window.table.horizontalHeader()
    header.moveSection(0, 1)
    settle(window)
    window.table.setCurrentIndex(window.model.index(0, 0))
    expected = [header.logicalIndex(visual) for visual in range(header.count())]
    window.refresh_record_panel()
    assert tuple(window.record_columns) == tuple(expected)
    assert panel.model.headers == tuple(window.model.headers[column] for column in expected)
    assert 'hidden' not in panel.model.headers and 'group' not in panel.model.headers
    assert panel.proxy.setData(panel_index(panel, 'note'), 'from panel')
    settle(window)
    assert window.model.edits[(4, 2)] == 'from panel'
    assert window.history_pos == 1 and window.dirty
    assert panel_index(panel, 'note').data() == 'from panel'
    window.undo_action.trigger()
    settle(window)
    assert panel_index(panel, 'note').data() == '""'
    assert window.history_pos == 0
    window.redo_action.trigger()
    settle(window)
    assert panel_index(panel, 'note').data() == 'from panel'


def test_record_null_empty_and_undo_refresh_keep_search(windows, source):
    window = windows()
    panel = open_record(window, source, row=3, column=2)
    panel.search.setText('note')
    panel.table.setCurrentIndex(panel.proxy.index(0, 1))
    assert panel.proxy.index(0, 1).data() == 'NULL'
    panel.empty_button.click()
    settle(window)
    assert window.model.cell_value(window.model.index(3, 2)) == ''
    assert panel.proxy.index(0, 1).data() == '""' and window.history_pos == 1
    panel.null_button.click()
    settle(window)
    assert window.model.cell_value(window.model.index(3, 2)) is None
    assert panel.proxy.index(0, 1).data() == 'NULL' and window.history_pos == 2
    window.undo_action.trigger()
    settle(window)
    assert panel.proxy.index(0, 1).data() == '""'
    window.redo_action.trigger()
    settle(window)
    assert panel.proxy.index(0, 1).data() == 'NULL'
    assert panel.search.text() == 'note'


def test_record_navigation_crosses_evicted_buffer_and_keeps_field_search(windows, tmp_path):
    path = tmp_path / 'many.csv'
    path.write_text('id,note\n' + ''.join(f'{index:04},row-{index:04}\n' for index in range(803)))
    window = windows()
    panel = open_record(window, path, row=199)
    panel.search.setText('note')
    assert panel.row_number == 200 and panel.next_button.isEnabled()
    panel.next_button.click()
    settle(window)
    assert panel.row_number == 201 and panel.proxy.index(0, 1).data() == 'row-0200'
    window.go_to_row(BUFFER_ROWS)
    settle(window)
    assert panel.row_number == BUFFER_ROWS
    panel.next_button.click()
    settle(window)
    assert panel.row_number == BUFFER_ROWS + 1
    assert panel.proxy.index(0, 1).data() == f'row-{BUFFER_ROWS:04}'
    assert window.model.rowCount() <= BUFFER_ROWS and window.model.offset > 0
    panel.previous_button.click()
    settle(window)
    assert panel.row_number == BUFFER_ROWS and panel.search.text() == 'note'
    window.go_to_row(803)
    settle(window)
    assert panel.row_number == 803 and not panel.next_button.isEnabled()
    window.go_to_row(1)
    settle(window)
    assert panel.row_number == 1 and not panel.previous_button.isEnabled()


def test_record_edit_beyond_first_page_follows_source_id_when_sort_key_changes(windows, tmp_path):
    path = tmp_path / 'sorted.csv'
    path.write_text('id,note\n' + ''.join(f'{index:04},row-{index:04}\n' for index in range(803)))
    window = windows()
    panel = open_record(window, path, Selection(sort_column='id', descending=True))
    window.go_to_row(650)
    settle(window)
    assert panel.row_number == 650
    assert window.model.cell_key(window.table.currentIndex())[0] == 153
    assert panel.proxy.setData(panel_index(panel, 'id'), '9999')
    settle(window)
    assert window.model.edits[(153, 0)] == '9999'
    assert panel.row_number == 1 and panel_index(panel, 'note').data() == 'row-0153'
    assert window.model.cell_key(window.table.currentIndex())[0] == 153
    window.undo_action.trigger()
    settle(window)
    assert panel.row_number == 650 and panel_index(panel, 'id').data() == '0153'
    assert window.model.cell_key(window.table.currentIndex())[0] == 153
    window.redo_action.trigger()
    settle(window)
    assert panel.row_number == 1 and panel_index(panel, 'id').data() == '9999'
    assert window.model.rowCount() <= BUFFER_ROWS


def test_record_relocation_rejects_source_change_even_when_target_was_filtered_out(
    windows, source, monkeypatch,
):
    import csv_workbench.selection_range as module

    window = windows()
    original_selection = Selection(sort_column='id', descending=True)
    open_record(window, source, original_selection)
    original_rows = list(window.model.rows)
    locate = module.locate_row
    unpublished = []

    def changed(*args, **kwargs):
        position = locate(*args, **kwargs)
        assert position is None
        unpublished.append(kwargs['result'].path.parent)
        source.write_text('id,group,note,hidden\nexternal,keep,changed,x\n')
        return position

    monkeypatch.setattr(module, 'locate_row', changed)
    # The current row is id=5. The replacement view contains only id=1.
    window.load_view(source, Selection(filters=(('id', '1'),), sort_column='id', descending=True))
    with pytest.raises(ValueError, match='source CSV changed'):
        window.view_job[1].result(timeout=5)
    window.collect_reads()
    assert window.selection == original_selection and window.model.rows == original_rows
    assert not window.model.edits and window.history_pos == 0
    assert unpublished and all(not path.exists() for path in unpublished)


def test_record_context_change_discards_stale_delegate_commit(windows, source):
    window = windows()
    panel = open_record(window, source, column=2)
    panel.search.setText('note')
    panel.table.edit(panel.proxy.index(0, 1))
    QApplication.processEvents()
    editor = next(editor for editor in panel.table.findChildren(QLineEdit) if editor.isVisible())
    editor.setText('stale')
    window.table.setCurrentIndex(window.model.index(1, 2))
    panel.table.itemDelegate().setModelData(editor, panel.proxy, panel.proxy.index(0, 1))
    assert panel.row_number == 2 and panel.proxy.index(0, 1).data() == 'second'
    assert not window.model.edits and window.history_pos == 0


def test_record_busy_and_unique_states_reject_document_edits(windows, source):
    window = windows()
    panel = open_record(window, source, column=2)
    window.load_view(source, Selection(sort_column='id', descending=True))
    assert not panel.model.editable
    assert not panel.proxy.setData(panel.proxy.index(0, 1), 'blocked')
    settle(window)
    assert panel.model.editable
    window.load_view(source, window.selection, distinct='note')
    settle(window)
    assert not panel.model.editable
    assert not panel.proxy.setData(panel.proxy.index(0, 1), 'blocked')
    assert not window.model.edits and window.history_pos == 0


def test_record_panels_and_edit_ownership_remain_independent_between_tabs(windows, source, tmp_path):
    workspace = windows(workspace=True)
    workspace.open_document(source, Selection(), CsvFormat())
    first = workspace.tabs.currentWidget()
    settle(first)
    first.table.setCurrentIndex(first.model.index(0, 2))
    first.show_record()
    first.record_panel.search.setText('note')
    other_path = tmp_path / 'other.csv'
    other_path.write_text('id,note\n9,other tab\n')
    workspace.open_document(other_path, Selection(), CsvFormat())
    second = workspace.tabs.currentWidget()
    settle(second)
    second.table.setCurrentIndex(second.model.index(0, 1))
    second.show_record()
    second.record_panel.search.setText('id')
    assert first.record_panel is not second.record_panel
    assert first.record_panel.search.text() == 'note'
    assert second.record_panel.search.text() == 'id'
    # A queued signal remains owned by its original document, regardless of the active tab.
    first.record_panel.cellEdited.emit(first.record_panel.model.headers.index('note'), 'first only')
    settle(first)
    assert not second.model.edits and second.history_pos == 0
    assert second.record_panel.proxy.index(0, 1).data() == '9'
    workspace.tabs.setCurrentWidget(first)
    QApplication.processEvents()
    assert first.record_panel.search.text() == 'note'
    assert first.record_panel.proxy.index(0, 1).data() == 'first only'
    first.undo_action.trigger()
    settle(first)
    assert first.record_panel.proxy.index(0, 1).data() == 'first'
    assert second.model.cell_value(second.model.index(0, 1)) == 'other tab'

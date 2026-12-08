from concurrent.futures import CancelledError
from threading import Event
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QMenu, QMessageBox

from csv_workbench.core import PAGE_SIZE, Selection
from csv_workbench.ui import MainWindow


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['column-values-test', '-platform', 'offscreen'])
    monkeypatch.setattr('csv_workbench.ui.QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Yes)
    source = tmp_path / 'input.csv'
    source.write_text('id,status,tag\n' + ''.join(
        f'{i:04},value{i:04},keep\n' for i in range(601)), encoding='utf-8')
    grid = MainWindow()
    grid.load_view(source, Selection(), new_file=True)
    settle_window(grid)
    yield grid
    grid.close()
    grid.executor.shutdown(wait=True)
    grid.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def settle_window(grid):
    for _ in range(12):
        jobs = [job for job in grid.jobs() if job]
        if not jobs:
            return
        for _, future in jobs:
            try:
                future.result(timeout=5)
            except CancelledError:
                pass
        grid.collect_reads()
    raise AssertionError('Document jobs did not settle')


def settle_dialog(dialog):
    dialog.debounce.stop()
    dialog.start_pending()
    for _ in range(12):
        if dialog.job is None:
            return
        try:
            dialog.job[1].result(timeout=5)
        except CancelledError:
            pass
        dialog.collect()
    raise AssertionError('Value search did not settle')


def choose(dialog, value, checked=True):
    row = next(i for i, entry in enumerate(dialog.entries) if entry[0] == value)
    dialog.table.item(row, 0).setCheckState(
        Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked,
    )


def test_header_value_filter_keeps_choices_across_pages_and_search(window, monkeypatch):
    # Exercise the actual header menu entry, not a separately-created dialog.
    class ChooseValuesMenu(QMenu):
        def exec(self, *_):
            return next(action for action in self.actions() if action.text() == 'Choose values…')

    monkeypatch.setattr('csv_workbench.ui.QMenu', ChooseValuesMenu)
    window.open_column_menu(1)
    dialog = window.column_values_dialog
    settle_dialog(dialog)
    assert len(dialog.entries) == PAGE_SIZE and dialog.has_more
    assert not dialog.apply_button.isEnabled()  # Opening the picker cannot hide all rows.
    choose(dialog, 'value0010')
    dialog.next_button.click()
    settle_dialog(dialog)
    assert dialog.offset == PAGE_SIZE and len(dialog.entries) == PAGE_SIZE
    choose(dialog, 'value0250')
    dialog.search.setText('value0600')
    settle_dialog(dialog)
    assert dialog.entries == [('value0600', 1)]  # Beyond the CSV's initial buffer.
    choose(dialog, 'value0600')
    dialog.apply_button.click()
    settle_window(window)
    assert window.selection.value_filters == (
        ('status', ('value0010', 'value0250', 'value0600')),
    )
    assert [row[0] for row in window.model.rows] == ['0010', '0250', '0600']
    assert window.model.filtered_columns == {'status'}
    assert not window.dirty


def test_null_empty_and_literal_null_are_distinct_and_filter_can_be_cleared(window, tmp_path):
    source = tmp_path / 'nulls.csv'
    source.write_text('id,status,tag\n1,,keep\n2,"",keep\n3,NULL,keep\n4,A,hide\n')
    original = source.read_bytes()
    selection = Selection(filters=(('tag', 'keep'),))
    window.load_view(source, selection, new_file=True)
    settle_window(window)
    window.open_column_values(1)
    dialog = window.column_values_dialog
    settle_dialog(dialog)
    assert dialog.entries == [('', 1), ('NULL', 1), (None, 1)]
    assert [dialog.table.item(i, 0).text() for i in range(3)] == [
        '""', '"NULL"', 'NULL (missing value)',
    ]
    choose(dialog, None)
    choose(dialog, '')
    dialog.apply_button.click()
    settle_window(window)
    assert [row[0] for row in window.model.rows] == ['1', '2']
    window.open_column_values(1)
    dialog = window.column_values_dialog
    settle_dialog(dialog)
    assert dialog.selected == {None, ''}
    assert dialog.entries == [('', 1), ('NULL', 1), (None, 1)]
    dialog.clear_button.click()
    settle_window(window)
    assert window.selection == selection
    assert [row[0] for row in window.model.rows] == ['1', '2', '3']
    assert source.read_bytes() == original


def test_unchecking_last_value_is_an_explicit_empty_selection(window):
    window.open_column_values(1)
    dialog = window.column_values_dialog
    settle_dialog(dialog)
    choose(dialog, 'value0000')
    choose(dialog, 'value0000', False)
    assert 'selects no rows' in dialog.summary.text()
    dialog.apply_button.click()
    settle_window(window)
    assert window.selection.value_filters == (('status', ()),)
    assert window.model.rows == [] and not window.has_more
    window.open_column_values(1)
    dialog = window.column_values_dialog
    settle_dialog(dialog)
    assert len(dialog.entries) == PAGE_SIZE
    dialog.clear_button.click()
    settle_window(window)
    assert window.total_rows == 601


def test_general_selection_dialog_preserves_and_removes_value_groups(window, monkeypatch):
    selection = Selection(value_filters=(('status', ('value0001', 'value0600')),))
    window.load_view(window.path, selection)
    settle_window(window)

    def apply_existing(dialog):
        buttons = dialog.findChild(QDialogButtonBox)
        buttons.button(QDialogButtonBox.StandardButton.Apply).click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, 'exec', apply_existing)
    window.edit_selection()
    settle_window(window)
    assert window.selection.value_filters == selection.value_filters
    assert [row[0] for row in window.model.rows] == ['0001', '0600']

    def reset(dialog):
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Reset).click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, 'exec', reset)
    window.edit_selection()
    settle_window(window)
    assert window.selection.value_filters == () and window.total_rows == 601


def test_header_clear_removes_only_target_column_filters(window, monkeypatch):
    selection = Selection(
        filters=(('status', 'value'), ('tag', 'keep')),
        exact_filters=(('status', 'equals', 'value0000'),),
        value_filters=(('status', ('value0000',)), ('tag', ('keep',))),
    )
    window.load_view(window.path, selection)
    settle_window(window)

    class ClearMenu(QMenu):
        def exec(self, *_):
            return next(action for action in self.actions()
                        if action.text() == 'Clear filters for this column')

    monkeypatch.setattr('csv_workbench.ui.QMenu', ClearMenu)
    window.open_column_menu(1)
    settle_window(window)
    assert window.selection.filters == (('tag', 'keep'),)
    assert not window.selection.exact_filters
    assert window.selection.value_filters == (('tag', ('keep',)),)
    assert window.model.filtered_columns == {'tag'} and window.has_more


def test_cancel_close_and_late_prepare_cleanup_do_not_block_ui(window, monkeypatch):
    started, release, cleaned = Event(), Event(), Event()

    def delayed(*_, cancel, **kwargs):
        started.set()
        assert release.wait(5)
        # A result can finish just before cancellation is collected by Qt.
        return SimpleNamespace(scratch=SimpleNamespace(cleanup=cleaned.set))

    monkeypatch.setattr('csv_workbench.column_values_ui.prepare_column_values', delayed)
    window.open_column_values(1)
    dialog = window.column_values_dialog
    token, future = dialog.job
    try:
        assert started.wait(5)
        heartbeat = []
        QTimer.singleShot(0, lambda: heartbeat.append(True))
        QTest.keyClicks(dialog.search, 'new')
        QApplication.processEvents()
        assert heartbeat and token.cancelled
        dialog.cancel_button.click()
        dialog.reject()
        assert window.column_values_dialog is None
        assert dialog.closed and not dialog.poll.isActive()
    finally:
        release.set()
    with pytest.raises(CancelledError):
        future.result(timeout=5)
    assert cleaned.wait(5)
    assert window.selection.value_filters == () and not window.dirty


@pytest.mark.parametrize('close_owner', [False, True])
def test_close_during_page_read_releases_result_only_after_reader_finishes(window, monkeypatch, close_owner):
    started, release = Event(), Event()

    def delayed(*_, cancel, **kwargs):
        started.set()
        assert release.wait(5)
        return [('late', 99)], False

    monkeypatch.setattr('csv_workbench.column_values_ui.column_values_page', delayed)
    window.open_column_values(1)
    dialog = window.column_values_dialog
    dialog.job[1].result(timeout=5)
    dialog.collect()
    token, future = dialog.job
    path = dialog.result.path
    try:
        assert started.wait(5)
        window.close() if close_owner else dialog.reject()
        assert token.cancelled and path.exists()
    finally:
        release.set()
    with pytest.raises(CancelledError):
        future.result(timeout=5)
    for _ in range(100):
        if not path.exists():
            break
        QTest.qWait(10)
    assert not path.exists()
    assert not window.dirty and window.selection.value_filters == ()


def test_stale_selection_closes_picker_without_applying(window):
    window.open_column_values(1)
    dialog = window.column_values_dialog
    settle_dialog(dialog)
    path = dialog.result.path
    choose(dialog, 'value0000')
    window.selection = Selection(filters=(('tag', 'other'),))
    dialog.collect()
    assert dialog.closed and window.column_values_dialog is None
    assert window.selection.value_filters == ()
    assert not path.exists()


def test_edit_closes_picker_without_applying_stale_choices(window):
    window.open_column_values(1)
    dialog = window.column_values_dialog
    settle_dialog(dialog)
    choose(dialog, 'value0000')
    path = dialog.result.path
    assert window.model.setData(window.model.index(0, 1), 'edited')
    dialog.collect()
    assert dialog.closed and window.column_values_dialog is None
    assert not path.exists() and not window.selection.value_filters
    settle_window(window)
    window.open_column_values(1)
    fresh = window.column_values_dialog
    settle_dialog(fresh)
    assert fresh.entries[0] == ('edited', 1)


def test_values_after_structural_save_and_undo_use_original_row_ids(window):
    window.table.setCurrentIndex(window.model.index(0, 0))
    window.delete_rows()
    settle_window(window)
    window.save_document()
    settle_window(window)
    assert window.source_snapshot is not None
    window.open_column_values(1)
    dialog = window.column_values_dialog
    settle_dialog(dialog)
    assert dialog.entries[0] == ('value0001', 1)  # Saved deletion is applied exactly once.
    dialog.reject()
    window.undo_action.trigger()
    settle_window(window)
    window.open_column_values(1)
    dialog = window.column_values_dialog
    settle_dialog(dialog)
    assert dialog.entries[0] == ('value0000', 1)  # Undo restores the deleted source row.


def test_cancelled_next_preserves_page_and_does_not_skip_values(window, monkeypatch):
    from csv_workbench.column_values import column_values_page

    window.open_column_values(1)
    dialog = window.column_values_dialog
    settle_dialog(dialog)
    original = dialog.entries
    started, release = Event(), Event()

    def delayed(*_, cancel, **kwargs):
        started.set()
        assert release.wait(5)
        cancel.check()

    monkeypatch.setattr('csv_workbench.column_values_ui.column_values_page', delayed)
    dialog.next_button.click()
    try:
        assert started.wait(5)
        dialog.cancel_button.click()
    finally:
        release.set()
    settle_dialog(dialog)
    assert dialog.offset == 0 and dialog.entries == original
    monkeypatch.setattr('csv_workbench.column_values_ui.column_values_page', column_values_page)
    dialog.next_button.click()
    settle_dialog(dialog)
    assert dialog.offset == PAGE_SIZE and dialog.entries[0] == ('value0200', 1)


def test_cancelled_search_restarts_new_query_at_first_page(window, monkeypatch):
    from csv_workbench.column_values import column_values_page

    window.open_column_values(1)
    dialog = window.column_values_dialog
    settle_dialog(dialog)
    dialog.next_button.click()
    settle_dialog(dialog)
    assert dialog.offset == PAGE_SIZE
    started, release = Event(), Event()

    def delayed(*_, cancel, **kwargs):
        started.set()
        assert release.wait(5)
        cancel.check()

    monkeypatch.setattr('csv_workbench.column_values_ui.column_values_page', delayed)
    dialog.search.setText('value04')
    dialog.debounce.stop()
    dialog.start_pending()
    try:
        assert started.wait(5)
        dialog.cancel_button.click()
    finally:
        release.set()
    settle_dialog(dialog)
    assert dialog.offset == PAGE_SIZE
    monkeypatch.setattr('csv_workbench.column_values_ui.column_values_page', column_values_page)
    dialog.next_button.click()
    settle_dialog(dialog)
    assert dialog.offset == 0 and dialog.entries[0] == ('value0400', 1)


def test_external_change_blocks_apply_and_discards_late_result(window):
    window.open_column_values(1)
    dialog = window.column_values_dialog
    dialog.job[1].result(timeout=5)
    late = dialog.job[1].result()
    window.path.write_text('id,status,tag\n1,changed,keep\n')
    dialog.collect()
    assert not late.path.exists() and dialog.result is None
    assert 'source CSV changed' in dialog.status.text()
    dialog.selected.add('value0000')
    dialog.changed = True
    dialog.apply()
    assert not dialog.closed and dialog.action is None
    assert window.selection.value_filters == ()

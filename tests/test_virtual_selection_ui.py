from concurrent.futures import CancelledError
from decimal import Decimal
from threading import Event

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from csv_workbench.core import Cancellation, Selection
from csv_workbench.selection_range import VirtualRange
from csv_workbench.ui import BUFFER_ROWS, MainWindow


def settle(window):
    for _ in range(10):
        if not any(window.jobs()):
            return
        for job in window.jobs():
            if job:
                try:
                    job[1].result(timeout=10)
                except CancelledError:
                    pass
        window.collect_reads()
    raise AssertionError('Jobs did not settle')


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['test', '-platform', 'offscreen'])
    monkeypatch.setattr('csv_workbench.ui.QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Yes)
    source = tmp_path / 'source.csv'
    source.write_text('id,label,value\n' + ''.join(
        f'{i:04},{"keep" if i % 2 == 0 else "hide"},{i}\n' for i in range(1501)))
    widget = MainWindow()
    widget.load_view(source, Selection(), new_file=True)
    settle(widget)
    yield widget
    widget.close()
    widget.executor.shutdown(wait=True)
    widget.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def select(window, span):
    window.start_range_job('select', span=span)
    settle(window)
    assert window.model.virtual_range == span


def test_virtual_range_survives_buffer_navigation_and_aggregates_all(window):
    span = VirtualRange(100, 1400, ('value',))
    select(window, span)
    assert '1,301 cells' in window.selection_status.text()
    window.go_to_row(1201)
    settle(window)
    assert window.model.virtual_range == span
    assert window.model.rowCount() <= BUFFER_ROWS
    assert window.model.index(0, 2).data(Qt.ItemDataRole.BackgroundRole) is not None
    window.start_aggregate()
    settle(window)
    assert window.aggregate_result.count == 1301
    assert window.aggregate_result.total == Decimal(sum(range(100, 1401)))
    assert 'Full selection' in window.aggregate_label.text()
    window.table.setCurrentIndex(window.model.index(1, 0))
    assert window.model.virtual_range is None


def test_whole_filtered_column_fill_uses_source_ids_and_one_undo(window):
    view = Selection(filters=(('label', 'keep'),), sort_column='id', descending=True,
                     column_order=('value', 'id', 'label'), pinned_columns=('value',))
    window.load_view(window.path, view)
    settle(window)
    window.table.setCurrentIndex(window.model.index(0, 0))
    window.select_whole_column()
    settle(window)
    span = VirtualRange(0, 750, ('value',))
    assert window.model.virtual_range == span
    assert not window.delete_action.isEnabled()
    before = window.history_pos
    window.start_range_job('fill', span=span, value='9')
    assert not window.model.editable
    settle(window)
    assert window.history_pos == before + 1
    assert window.model.edits[0, 2] == '9'
    assert window.model.edits[1500, 2] == '9'
    assert (1, 2) not in window.model.edits
    window.move_history(-1)
    settle(window)
    assert not window.model.edits
    window.move_history(1)
    settle(window)
    assert window.model.edits[0, 2] == '9'


def test_select_all_shortcut_and_full_export(window, tmp_path):
    window.show()
    window.table.setFocus()
    QApplication.processEvents()
    QTest.keySequence(window.table, QKeySequence(QKeySequence.StandardKey.SelectAll))
    settle(window)
    span = VirtualRange(0, 1500, ('id', 'label', 'value'))
    assert window.model.virtual_range == span
    destination = tmp_path / 'all.csv'
    window.start_range_job('export', span=span, destination=destination)
    settle(window)
    assert len(destination.read_text().splitlines()) == 1502
    assert destination.read_text().splitlines()[-1] == '"1500","keep","1500"'
    assert window.write_destination is None
    assert window.model.virtual_range == span


def test_cancelled_fill_never_applies_late_result(window, monkeypatch):
    from csv_workbench.edits import DiskBatch

    span = VirtualRange(0, 1500, ('value',))
    select(window, span)
    entered, release = Event(), Event()

    def fill(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        before = window.model.edits.copy()
        return DiskBatch(before, before.updated([((0, 2), 'bad')], cancel=Cancellation()), 1)

    monkeypatch.setattr('csv_workbench.ui.fill_range', fill)
    window.start_range_job('fill', span=span, value='bad')
    assert entered.wait(5)
    window.cancel_operations()
    release.set()
    settle(window)
    assert not window.model.edits and window.history_pos == 0
    assert window.model.editable


def test_export_reservations_cannot_overlap(window, tmp_path, monkeypatch):
    from concurrent.futures import Future

    from csv_workbench.core import Cancellation

    destination = tmp_path / 'reserved.csv'
    window.export_job = Cancellation(), Future()
    window.write_destination = destination
    window.update_status()
    assert not window.range_export_action.isEnabled()
    window.start_range_job('export', span=VirtualRange(0, 1000, ('id',)),
                           destination=tmp_path / 'second.csv')
    assert window.range_job is None
    assert window.write_destination == destination
    window.export_job[1].cancel()
    window.collect_reads()
    window.start_range_job('select', columns=('id',))
    settle(window)
    window.start_range_job('export', span=window.model.virtual_range,
                           destination=tmp_path / 'second.csv')
    monkeypatch.setattr(window, 'configure_export_format', lambda: pytest.fail('overlapping export'))
    window.save_selection()
    settle(window)

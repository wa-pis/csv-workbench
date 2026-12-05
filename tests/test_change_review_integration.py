from concurrent.futures import CancelledError
from threading import Event

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from csv_workbench.core import Selection
from csv_workbench.ui import MainWindow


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
    source.write_text('id,value\n0,old\n1,\n2,""\n')
    widget = MainWindow()
    widget.load_view(source, Selection(), new_file=True)
    settle(widget)
    yield widget
    widget.close()
    widget.executor.shutdown(wait=True)
    widget.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def dialog_action(monkeypatch, action, check=lambda _: None):
    def run(dialog):
        check(dialog)
        dialog.action = action
        if action == 'revert':
            dialog.selected_ids = [dialog.entries[0].id]
        if action == 'go':
            entry = dialog.entries[0]
            dialog.target = entry.row_id, entry.column
        return 1
    monkeypatch.setattr('csv_workbench.change_review_ui.ChangeReviewDialog.exec', run)


def test_selective_revert_and_undo_preserve_other_edits(window, monkeypatch):
    window.model.setData(window.model.index(0, 1), 'new')
    window.model.setData(window.model.index(1, 1), '')
    def check(dialog):
        assert dialog.plan.total == 2

    dialog_action(monkeypatch, 'revert', check)
    before = window.history_pos
    window.start_changes_review()
    settle(window)
    assert window.history_pos == before + 1
    assert window.model.cell_value(window.model.index(0, 1)) == 'old'
    assert window.model.cell_value(window.model.index(1, 1)) == ''
    window.move_history(-1)
    settle(window)
    assert window.model.cell_value(window.model.index(0, 1)) == 'new'
    window.move_history(1)
    settle(window)
    assert window.model.cell_value(window.model.index(0, 1)) == 'old'


def test_save_then_branch_preserves_independent_saved_baseline(window, monkeypatch):
    window.model.setData(window.model.index(0, 1), 'saved')
    window.save_document()
    settle(window)
    assert not window.dirty
    window.move_history(-1)
    settle(window)
    window.model.setData(window.model.index(0, 1), 'branch')
    settle(window)
    assert window.clean_pos == -1

    def check(dialog):
        assert dialog.entries[0].before == 'saved'
        assert dialog.entries[0].after == 'branch'

    dialog_action(monkeypatch, 'revert-all', check)
    before = window.history_pos
    window.start_changes_review()
    settle(window)
    assert window.history_pos == before + 1
    assert window.model.cell_value(window.model.index(0, 1)) == 'saved'
    window.move_history(-1)
    settle(window)
    assert window.model.cell_value(window.model.index(0, 1)) == 'branch'


def test_go_to_changed_cell_reveals_column_without_losing_filter(window, monkeypatch):
    window.model.setData(window.model.index(0, 1), 'changed')
    view = Selection(filters=(('id', '0'),), visible_columns=('id',))
    window.load_view(window.path, view)
    settle(window)
    dialog_action(monkeypatch, 'go')
    window.start_changes_review()
    settle(window)
    assert window.selection.filters == view.filters
    assert window.model.headers == ['id', 'value']
    assert window.table.currentIndex().column() == 1
    assert window.model.cell_value(window.table.currentIndex()) == 'changed'


def test_cancelled_review_releases_late_plan_and_does_not_open_dialog(window, monkeypatch):
    from csv_workbench.change_review import review_changes
    from csv_workbench.core import Cancellation

    window.model.setData(window.model.index(0, 1), 'new')
    entered, release = Event(), Event()
    plans = []

    def delayed(*args, **kwargs):
        plan = review_changes(*args, **{**kwargs, 'cancel': Cancellation()})
        plans.append(plan)
        entered.set()
        assert release.wait(5)
        return plan

    monkeypatch.setattr('csv_workbench.change_review.review_changes', delayed)
    monkeypatch.setattr('csv_workbench.change_review_ui.ChangeReviewDialog.exec',
                        lambda _: pytest.fail('cancelled review opened'))
    window.start_changes_review()
    assert entered.wait(5)
    window.cancel_operations()
    release.set()
    settle(window)
    assert not plans[0].path.parent.exists()
    assert window.model.cell_value(window.model.index(0, 1)) == 'new'

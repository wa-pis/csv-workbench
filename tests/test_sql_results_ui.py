from threading import Event

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from csv_workbench.core import PAGE_SIZE
from csv_workbench.sql_results_ui import SQLResultTab
from csv_workbench.ui import BUFFER_ROWS, MainWindow, WorkspaceWindow


class Result:
    count = 1401

    def __init__(self, path):
        self.headers = ["id", "value"]
        self.source = path
        self.closed = False
        self.exports = []

    def page(self, offset, *, limit=PAGE_SIZE, cancel):
        cancel.check()
        return self.headers, [(str(i), f"value-{i}") for i in range(
            offset, min(self.count, offset + limit),
        )], offset + limit < self.count

    def find(self, needle, anchor, forward, *, cancel):
        cancel.check()
        return (1300, 1) if needle == "tail" else None

    def export(self, destination, fmt, *, cancel):
        cancel.check()
        self.exports.append((destination, fmt))
        return self.count

    def close(self):
        self.closed = True


@pytest.fixture
def viewer(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])
    monkeypatch.setattr(MainWindow, "recovery_root", property(lambda _: tmp_path / "recovery"))
    monkeypatch.setattr("csv_workbench.ui.QSettings", lambda *_: QSettings(
        str(tmp_path / "settings.ini"), QSettings.Format.IniFormat,
    ))
    monkeypatch.setattr(QMessageBox, "warning", lambda *_: None)
    result = Result(tmp_path / "source.csv")
    widget = SQLResultTab(result)
    widget.show()
    widget.tasks["page"][1].result(timeout=5)
    widget.collect_reads()
    app.processEvents()
    yield app, widget, result
    widget.close()
    widget.executor.shutdown(wait=True)
    widget.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def finish(widget, name):
    widget.tasks[name][1].result(timeout=5)
    widget.collect_reads()


def test_result_scroll_keeps_bounded_buffer_and_can_revisit(viewer):
    _, widget, _ = viewer
    for offset in range(200, 1400, 200):
        widget.load_page(offset, append=True)
        finish(widget, "page")
        assert widget.model.rowCount() <= BUFFER_ROWS
        assert widget.model.rows[-1][0] == str(min(offset + 199, 1400))
    assert widget.model.offset == 800
    widget.table.verticalScrollBar().setValue(0)
    if "page" not in widget.tasks:
        widget.scroll_changed(0)
    finish(widget, "page")
    assert widget.model.offset == 600
    assert widget.model.rowCount() == BUFFER_ROWS
    assert widget.table.verticalScrollBar().value() > 0
    assert widget.more
    widget.go_to(5, 1)
    finish(widget, "page")
    assert widget.table.currentIndex().row() == 5
    assert widget.model.rows[5] == ("5", "value-5")


def test_find_loads_unbuffered_match_and_export_uses_whole_result(viewer, monkeypatch, tmp_path):
    _, widget, result = viewer
    widget.find_text.setText("tail")
    widget.find_next()
    finish(widget, "find")
    finish(widget, "page")
    assert widget.model.offset + widget.table.currentIndex().row() == 1300
    assert widget.table.currentIndex().column() == 1
    destination = tmp_path / "all.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(destination), ""))
    widget.export_format.setCurrentText("JSON")
    widget.export_file()
    finish(widget, "export")
    assert result.exports == [(destination, "JSON")]
    assert "1,401" in widget.status.text()


def test_go_to_and_wrapped_find_show_target_in_viewport(viewer):
    app, widget, result = viewer
    result.count = 1400
    widget.resize(600, 350)
    app.processEvents()
    widget.go_to(result.count - 1, 1)
    finish(widget, "page")
    app.processEvents()
    target = widget.table.currentIndex()
    assert widget.model.offset + target.row() == result.count - 1
    assert widget.table.viewport().rect().contains(widget.table.visualRect(target))

    result.find = lambda *_, cancel: (0, 1)
    widget.find_text.setText("first")
    widget.find_next()
    finish(widget, "find")
    finish(widget, "page")
    app.processEvents()
    target = widget.table.currentIndex()
    assert widget.model.offset + target.row() == 0
    assert widget.table.viewport().rect().contains(widget.table.visualRect(target))


def test_cancelled_find_cannot_move_table_and_close_cancels_worker(viewer):
    _, widget, result = viewer
    started, release = Event(), Event()

    def slow(*args, cancel):
        started.set()
        assert release.wait(5)
        return (1300, 1)

    result.find = slow
    widget.find_text.setText("tail")
    widget.find_next()
    assert started.wait(5)
    widget.cancel_operations()
    release.set()
    finish(widget, "find")
    assert widget.match is None
    assert widget.model.offset == 0
    assert "page" not in widget.tasks
    assert not widget.cancel_button.isEnabled()
    widget.close()
    assert result.closed


def test_changing_search_cancels_page_for_previous_match(viewer):
    _, widget, result = viewer
    original_page = result.page
    started, release = Event(), Event()

    def slow_page(offset, *, cancel):
        started.set()
        assert release.wait(5)
        return original_page(offset, cancel=type("Token", (), {"check": lambda _: None})())

    result.page = slow_page
    widget.find_text.setText("tail")
    widget.find_next()
    finish(widget, "find")
    assert started.wait(5)
    widget.find_text.setText("different")
    release.set()
    finish(widget, "page")
    assert widget.model.offset == 0
    assert widget.match is None


def test_sql_tabs_do_not_become_csv_session_documents(viewer):
    app, _, result = viewer
    workspace = WorkspaceWindow()
    csv = workspace.tabs.currentWidget()
    tab = workspace.add_sql_result(result)
    try:
        finish(tab, "page")
        assert workspace.documents() == [csv]
        assert workspace.tabs.currentWidget() is tab
        assert "SQL result" in workspace.windowTitle()
        workspace.close_tab(workspace.tabs.indexOf(tab))
        assert result.closed
        assert workspace.tabs.currentWidget() is csv
    finally:
        workspace.close()
        workspace.heavy_executor.shutdown(wait=True)
        csv.executor.shutdown(wait=True)
        tab.executor.shutdown(wait=True)
        workspace.deleteLater()
        app.processEvents()

"""Wide SQL/comparison results use the same bounded accessibility as CSV views."""

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt
from PySide6.QtGui import QAccessible
from PySide6.QtWidgets import QApplication, QDialog, QTableView

from csv_workbench import ui
from csv_workbench.accessibility import MAX_CELLS, AccessibleTableView, factory


@pytest.mark.parametrize('operation,width', [('sql', 4000), ('compare', 8000)])
def test_wide_result_dialog_bounds_accessibility_and_remains_readonly(
        tmp_path, monkeypatch, operation, width):
    monkeypatch.setattr(ui.MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    monkeypatch.setattr(ui, 'QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat,
    ))
    app = QApplication.instance() or QApplication(['wide-results', '-platform', 'offscreen'])
    QAccessible.installFactory(factory)
    window = ui.MainWindow()
    headers = [f'n{i}' for i in range(width)]
    rows = [('001',) * width] * 3
    inspected = []

    def inspect(dialog):
        table = dialog.findChild(QTableView)
        assert isinstance(table, AccessibleTableView)
        dialog.show()
        app.processEvents()
        table.selectAll()
        iface = QAccessible.queryAccessibleInterface(table)
        assert iface.role() == QAccessible.Role.Grouping
        assert 0 < iface.childCount() <= MAX_CELLS + 5
        assert f'{width * 3} selected cells' in iface.text(QAccessible.Text.Name)
        assert table.model().columnCount() == width
        assert table.model().data(table.model().index(2, width - 1)) == '001'
        assert not table.model().flags(table.model().index(0, 0)) & Qt.ItemFlag.ItemIsEditable
        inspected.append(dialog.windowTitle())
        dialog.hide()
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, 'exec', inspect)
    try:
        if operation == 'sql':
            window.show_query_result(headers, rows, True)
        else:
            window.compare_sources = tmp_path / 'before.csv', tmp_path / 'after.csv'
            window.show_comparison(None, {'Changed': 3}, (headers, rows, True))
        assert len(inspected) == 1
    finally:
        window.close()
        window.executor.shutdown(wait=True)
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()

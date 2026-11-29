"""Viewport bounds and real cell semantics, independently of Cocoa permissions."""

import os
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject
from PySide6.QtGui import QAccessible
from PySide6.QtWidgets import QApplication, QLineEdit

from csv_workbench import accessibility
from csv_workbench.accessibility import (
    MAX_CELLS,
    CellAccessible,
    ViewAccessible,
    factory,
    visible_cells,
)
from csv_workbench.ui import CsvTable, PageModel


@pytest.fixture
def grid():
    app = QApplication.instance() or QApplication([])
    # Explicit installation also exercises the implementation on Linux/Windows CI.
    QAccessible.installFactory(factory)
    model = PageModel()
    model.editable = True
    model.replace([f'n{i}' for i in range(2000)], [('1',) * 2000] * 200)
    view = CsvTable(model)
    view.resize(900, 500)
    view.show()
    app.processEvents()
    yield app, view, model
    view.close()
    view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    # Factory is intentionally kept for the process, just as on macOS.


def test_wide_selection_does_not_enumerate_selected_or_offscreen_cells(grid, monkeypatch):
    _, view, model = grid
    iface = QAccessible.queryAccessibleInterface(view)
    assert isinstance(iface, ViewAccessible)
    monkeypatch.setattr(view.selectionModel(), 'selectedIndexes',
                        lambda: pytest.fail('expanded the entire selected buffer'))
    view.selectAll()
    assert '400000 selected cells' in iface.text(QAccessible.Text.Name)
    keys = visible_cells(view)
    assert 0 < len(keys) < MAX_CELLS
    cells = [iface.child(i) for i in range(iface.childCount())]
    assert len(iface.cells) == len(keys)
    assert all(cell.state().selected for cell in cells if isinstance(cell, CellAccessible))
    assert iface.child(-1) is None and iface.child(iface.childCount()) is None
    assert iface.child(2002) == iface.child(0)  # Qt's legacy first-cell notification
    assert model.rowCount() * model.columnCount() == 400000


@pytest.mark.parametrize('column', [0, 1])
def test_active_accessibility_selection_bounds_flags_and_repaints_both_panes(
        grid, monkeypatch, column):
    app, view, model = grid
    # Exercise the macOS path on every CI platform, with Qt's AX notifications
    # active. Patching selectedIndexes() alone misses Qt's C++ range.indexes().
    monkeypatch.setattr(accessibility, 'sys', SimpleNamespace(platform='darwin'))
    view.set_pins(('n0',))
    app.processEvents()
    root = QAccessible.queryAccessibleInterface(view)
    pinned = QAccessible.queryAccessibleInterface(view.pinned)
    was_active = QAccessible.isActive()
    QAccessible.setActive(True)
    flags_calls = 0
    original_flags = model.flags

    def counted_flags(index):
        nonlocal flags_calls
        flags_calls += 1
        return original_flags(index)

    class Paints(QObject):
        def __init__(self):
            super().__init__()
            self.painted = set()

        def eventFilter(self, watched, event):
            if event.type() == QEvent.Type.Paint:
                self.painted.add(watched)
            return False

    paints = Paints()
    panes = {view.viewport(), view.pinned.viewport()}
    for pane in panes:
        pane.installEventFilter(paints)
    monkeypatch.setattr(model, 'flags', counted_flags)
    try:
        assert QAccessible.isActive(), 'regression requires active Qt accessibility'
        view.selectAll()
        assert flags_calls < MAX_CELLS * 4, 'Qt expanded the full selected range'
        app.processEvents()
        assert '400000 selected cells' in root.text(QAccessible.Text.Name)
        assert all(cell.state().selected for iface in (root, pinned)
                   for cell in iface.children() if isinstance(cell, CellAccessible))
        assert paints.painted == panes

        flags_calls = 0
        paints.painted.clear()
        current = model.index(0, column)
        view.setCurrentIndex(current)
        assert flags_calls < MAX_CELLS * 4, 'Qt expanded the full deselected range'
        app.processEvents()
        assert view.currentIndex() == view.pinned.currentIndex() == current
        assert '1 selected cells' in root.text(QAccessible.Text.Name)
        assert view.selectionModel().selection().contains(current)
        assert paints.painted == panes
        for iface in (root, pinned):
            for cell in iface.children():
                if isinstance(cell, CellAccessible):
                    assert cell.state().selected == (cell.widget().index == current)
    finally:
        QAccessible.setActive(was_active)
        for pane in panes:
            pane.removeEventFilter(paints)


def test_scroll_hidden_and_reordered_columns_bound_cache(grid):
    app, view, _ = grid
    iface = QAccessible.queryAccessibleInterface(view)
    view.horizontalHeader().moveSection(1999, 0)
    view.setColumnHidden(0, True)
    first = visible_cells(view)
    assert first[0] == (0, 1999)
    assert all(col != 0 for _, col in first)
    iface.childCount()
    old_tokens = list(iface.cells.values())
    for position in range(0, view.horizontalScrollBar().maximum(), 20000):
        view.horizontalScrollBar().setValue(position)
        view.verticalScrollBar().setValue(1000)
        app.processEvents()
        iface.childCount()
        assert set(iface.cells) == set(visible_cells(view))
        assert len(iface.cells) <= MAX_CELLS
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not any(token in iface.cells.values() for token in old_tokens)


def test_cell_actions_edited_values_null_empty_and_model_reset(grid):
    app, view, model = grid
    iface = QAccessible.queryAccessibleInterface(view)
    cell = iface.child(0)
    assert cell.text(QAccessible.Text.Name) == 'Row 1, n0: 1'
    cell.doAction(cell.pressAction())
    assert view.currentIndex() == model.index(0, 0)
    assert cell.state().selected and cell.state().focused
    assert iface.focusChild() == cell
    assert iface.indexOfChild(cell) == 0
    assert iface.childAt(cell.rect().center().x(), cell.rect().center().y()) == cell
    model.setData(model.index(0, 0), '42')
    assert cell.text(QAccessible.Text.Value) == '42'
    model.setData(model.index(0, 0), None)
    assert cell.text(QAccessible.Text.Value) == 'NULL'
    model.setData(model.index(0, 0), '')
    assert cell.text(QAccessible.Text.Value) == '""'
    model.edits.clear()
    model.replace(['new'], [('replacement',)])
    assert not cell.isValid()
    cell.doAction(cell.pressAction())  # stale AX reference cannot edit a different cell
    assert cell.text(QAccessible.Text.Value) == ''
    app.processEvents()
    assert iface.child(0).text(QAccessible.Text.Name) == 'Row 1, new: replacement'


def test_pinned_shared_selection_and_native_editor_remain_reachable(grid):
    app, view, model = grid
    view.set_pins(('n0',))
    app.processEvents()
    root = QAccessible.queryAccessibleInterface(view)
    pinned = QAccessible.queryAccessibleInterface(view.pinned)
    assert pinned in root.children()
    cell = pinned.child(0)
    cell.doAction(cell.pressAction())
    assert view.currentIndex() == view.pinned.currentIndex() == model.index(0, 0)
    assert view.selectionModel().isSelected(model.index(0, 0))
    assert root.focusChild() == cell
    assert not any(col == 0 for _, col in root.cells)
    view.pinned.edit(model.index(0, 0))
    app.processEvents()
    editor = view.pinned.findChild(QLineEdit)
    assert editor is not None and editor.isVisible()
    assert QAccessible.queryAccessibleInterface(editor) in pinned.children()
    editor.setText('7.5')
    view.pinned.commitData(editor)
    assert cell.text(QAccessible.Text.Value) == '7.5'
    view.pinned.setColumnHidden(0, True)
    app.processEvents()
    assert visible_cells(view.pinned) == []


def test_native_smoke_editor_uses_visible_owning_pane_after_scrolling(grid):
    from csv_workbench.accessibility_smoke import _cell_editor

    app, view, model = grid
    view.set_pins(('n0',))
    view.activateWindow()
    app.processEvents()
    for position in (0, 90000, 180000, 0):
        view.horizontalScrollBar().setValue(position)
        app.processEvents()
        ordinary = view.columnAt(view.pinned.width() + 10)
        assert ordinary >= 0 and ordinary not in view.pinned_sections
        if position:
            assert not view.visualRect(model.index(0, 0)).intersects(view.viewport().rect())
        for column in (0, ordinary):
            pane = view.pinned if column == 0 else view
            with _cell_editor(view, model.index(0, column)) as editor:
                assert editor.parentWidget() is pane.viewport()
                # Cocoa may deliver this layout after edit(); an offscreen main
                # editor is then hidden, while the real pinned editor stays visible.
                pane.updateEditorGeometries()
                app.processEvents()
                assert editor.isVisible() and editor.hasFocus()
                assert editor.geometry().intersects(pane.viewport().rect())
            assert not any(editor.isVisible() for editor in view.findChildren(QLineEdit))


@pytest.mark.parametrize('failed_wait', ['active', 'focused'])
def test_native_smoke_requires_one_bounded_activation_before_editing(grid, monkeypatch, failed_wait):
    from csv_workbench import accessibility_smoke

    _, view, model = grid
    waits = []

    def active(window, timeout):
        waits.append(('active', window, timeout))
        return failed_wait != 'active'

    def focused(window, timeout):
        waits.append(('focused', window, timeout))
        return False

    monkeypatch.setattr(accessibility_smoke.QTest, 'qWaitForWindowActive', active)
    monkeypatch.setattr(accessibility_smoke.QTest, 'qWaitForWindowFocused', focused)
    monkeypatch.setattr(view, 'edit', lambda *_: pytest.fail('edited before native activation'))
    with (
        pytest.raises(AssertionError, match='native test window did not (become active|receive focus)'),
        accessibility_smoke._cell_editor(view, model.index(0, 0)),
    ):
        pytest.fail('editor opened without native activation')
    assert waits == ([('active', view, 2000)] if failed_wait == 'active' else
                     [('active', view, 2000), ('focused', view, 2000)])


@pytest.mark.parametrize('pinned', [False, True])
def test_cell_focus_follows_keyboard_owner_and_native_editor(grid, pinned):
    app, view, model = grid
    view.set_pins(('n0',) if pinned else ())
    view.activateWindow()
    app.processEvents()
    root = QAccessible.queryAccessibleInterface(view)
    target = view.pinned if pinned else view
    cell = QAccessible.queryAccessibleInterface(target).child(0)
    cell.doAction(cell.pressAction())
    app.processEvents()
    assert view.hasFocus() and cell.state().focused
    assert root.focusChild() == cell

    target.edit(model.index(0, 0))
    app.processEvents()
    editor = target.findChild(QLineEdit)
    assert editor is not None and editor.hasFocus()
    assert not cell.state().focused
    assert root.focusChild() == QAccessible.queryAccessibleInterface(editor)

    toolbar = QLineEdit()
    try:
        toolbar.show()
        toolbar.activateWindow()
        toolbar.setFocus()
        app.processEvents()
        assert toolbar.hasFocus() and not view.hasFocus()
        assert not cell.state().focused
        assert root.focusChild() is None
    finally:
        toolbar.close()
        toolbar.deleteLater()


@pytest.mark.parametrize('pinned', [False, True])
def test_focus_query_does_not_inspect_unrelated_cell_states_or_flags(grid, monkeypatch, pinned):
    app, view, model = grid
    view.set_pins(('n0', 'n1'))
    view.activateWindow()
    index = model.index(3, 1 if pinned else 3)
    view.setCurrentIndex(index)
    view.setFocus()
    app.processEvents()
    root = QAccessible.queryAccessibleInterface(view)
    target = QAccessible.queryAccessibleInterface(view.pinned if pinned else view)
    # Populate both visible panes first: a focus request must remain local even
    # when many unrelated cells already have accessible interfaces.
    root.children()
    QAccessible.queryAccessibleInterface(view.pinned).children()
    cell = next(child for child in target.children()
                if isinstance(child, CellAccessible) and child.widget().index == index)
    assert len(root.cells) > 1
    assert len(QAccessible.queryAccessibleInterface(view.pinned).cells) > 1
    original_state = CellAccessible.state
    original_flags = model.flags
    inspected_states = []
    inspected_flags = []

    def focused_state(accessible):
        queried = accessible.widget().index
        assert queried == index, 'focus query inspected an unrelated cell state'
        inspected_states.append(queried)
        return original_state(accessible)

    def focused_flags(queried):
        assert queried == index, 'focus query inspected unrelated model flags'
        inspected_flags.append(queried)
        return original_flags(queried)

    monkeypatch.setattr(CellAccessible, 'state', focused_state)
    monkeypatch.setattr(model, 'flags', focused_flags)
    assert root.focusChild() == cell
    assert len(inspected_states) <= 1
    assert len(inspected_flags) <= 1

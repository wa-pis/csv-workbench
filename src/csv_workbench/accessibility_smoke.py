"""Native Cocoa regression probe for QTBUG-149612, run in an isolated process."""

import csv
import ctypes
import json
import weakref
from concurrent.futures import CancelledError, ThreadPoolExecutor
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractItemDelegate, QApplication, QLineEdit, QTableView

from csv_workbench import core
from csv_workbench.accessibility import MAX_CELLS
from csv_workbench.core import Cancellation, Selection, prepare_result
from csv_workbench.ui import CsvTable, PageModel

_started = monotonic()


def phase(name, **details):
    """Flush one JSON record so a stalled native call leaves its last phase visible."""
    print(json.dumps({'accessibility_phase': name,
                      'elapsed_seconds': monotonic() - _started, **details}), flush=True)


class _FocusTrace(QObject):
    """Observe only this probe's widgets, without replacing their delegate."""

    def __init__(self, table):
        super().__init__()
        self.app = QApplication.instance()
        self.table = table
        self.panes = {'main': table, 'pinned': table.pinned}
        self.viewports = {owner: pane.viewport() for owner, pane in self.panes.items()}
        self.window = table.windowHandle()
        self.editors = {}
        self.connections = []
        self.sequence = self.attempt = self.next_editor = 0
        self.closed = False
        for owner, pane in self.panes.items():
            delegate = pane.itemDelegate()
            for name in ('closeEditor', 'commitData'):
                def observed(editor, *args, owner=owner, name=name):
                    token = self.observe_editor(editor, owner)
                    self.record('delegate-' + name, owner=owner, editor=token,
                                **({'hint': args[0].name} if args else {}))
                signal = getattr(delegate, name)
                self.connections.append(signal.connect(observed))
        self.app.installEventFilter(self)
        self.connections.append(self.app.focusChanged.connect(self.focus_changed))
        self.record('observer-start')

    def record(self, event, **details):
        if not self.closed:
            self.sequence += 1
            phase('focus-event', sequence=self.sequence, attempt=self.attempt,
                  event=event, **details)

    def role(self, widget):
        if widget is None:
            return 'none'
        for owner, pane in self.panes.items():
            if widget is pane or widget is self.viewports[owner]:
                return owner
        if widget is self.window:
            return 'window'
        entry = self.editors.get(id(widget))
        return 'editor' if entry is not None and entry[0]() is widget else 'other'

    def observe_editor(self, editor, owner):
        if self.closed or not isinstance(editor, QLineEdit):
            return None
        key = id(editor)
        if key not in self.editors:
            self.next_editor += 1
            token = self.next_editor

            def destroyed():
                self.editors.pop(key, None)
                self.record('editor-destroyed', owner=owner, editor=token)

            self.editors[key] = (weakref.ref(editor), owner, token)
            self.connections.append(editor.destroyed.connect(destroyed))
            # First safe observation, not the editor constructor's timestamp.
            self.record('editor-observed', owner=owner, editor=token)
        return self.editors[key][2]

    def snapshot(self, event, **details):
        self.window = self.table.windowHandle()
        editors = []
        for owner, pane in self.panes.items():
            for editor in pane.findChildren(QLineEdit):
                if editor.parentWidget() is self.viewports[owner]:
                    token = self.observe_editor(editor, owner)
                    editors.append({'owner': owner, 'editor': token, 'visible': editor.isVisible(),
                                    'focused': self.app.focusWidget() is editor})
        self.record(event, application_state=self.app.applicationState().name,
                    window_active=self.table.isActiveWindow(),
                    active_window=self.role(self.app.activeWindow()),
                    focus_window=self.role(self.app.focusWindow()),
                    focus=self.role(self.app.focusWidget()), editors=editors, **details)

    def focus_changed(self, old, new):
        self.record('focus-changed', previous=self.role(old), current=self.role(new))

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.ApplicationStateChange and watched is self.app:
            self.record(kind.name, state=self.app.applicationState().name)
        for owner, viewport in self.viewports.items():
            if watched is viewport:
                if kind == QEvent.Type.ChildAdded:
                    # ChildAdded can precede QWidget construction: do not inspect its child.
                    self.record('viewport-child-added', owner=owner)
                elif kind == QEvent.Type.ChildPolished:
                    self.record('viewport-child-polished', owner=owner)
                elif kind == QEvent.Type.ChildRemoved:
                    self.record('viewport-child-removed', owner=owner)
        role = self.role(watched)
        if role != 'other' and kind in (
                QEvent.Type.WindowActivate, QEvent.Type.WindowDeactivate,
                QEvent.Type.FocusIn, QEvent.Type.FocusOut, QEvent.Type.Show, QEvent.Type.Hide):
            details = {'reason': event.reason().name} if kind in (
                QEvent.Type.FocusIn, QEvent.Type.FocusOut) else {}
            entry = self.editors.get(id(watched))
            self.record(kind.name, receiver=role,
                        **({'editor': entry[2], 'owner': entry[1]} if entry else {}), **details)
        return False

    def close(self):
        if self.closed:
            return
        self.record('observer-stop')
        self.closed = True
        self.app.removeEventFilter(self)
        for connection in self.connections:
            QObject.disconnect(connection)
        self.editors.clear()
        self.connections.clear()


@contextmanager
def _cell_editor(table, index, trace=None):
    with (
        closing(_FocusTrace(table)) if trace is None else nullcontext(trace) as observer,
        _observed_cell_editor(table, index, observer) as editor,
    ):
        yield editor


@contextmanager
def _observed_cell_editor(table, index, trace):
    pane = table.pinned if index.column() in table.pinned_sections else table
    owner = 'pinned' if pane is table.pinned else 'main'
    trace.attempt += 1
    assert pane.visualRect(index).intersects(pane.viewport().rect()), 'edit target is offscreen'
    trace.snapshot('editor-open-start', owner=owner, row=index.row(), column=index.column(),
                   horizontal_offset=table.horizontalScrollBar().value(), pane_state=pane.state().name)
    _activate_window(table, trace)
    table.setCurrentIndex(index)
    table.setFocus()
    try:
        trace.snapshot('editor-edit-before', owner=owner)
        pane.edit(index)
        trace.snapshot('editor-edit-after', owner=owner)
        trace.snapshot('editor-dispatch-before', owner=owner)
        QApplication.processEvents()
        trace.snapshot('editor-dispatch-after', owner=owner)
        editors = [child for child in pane.findChildren(QLineEdit)
                   if child.parentWidget() is pane.viewport() and child.isVisible()]
        assert len(editors) == 1, 'expected one visible editor in the owning pane'
        editor = editors[0]
        trace.snapshot('editor-focus-before', owner=owner)
        editor.setFocus()
        trace.snapshot('editor-focus-dispatch-before', owner=owner)
        QApplication.processEvents()
        trace.snapshot('editor-open-ready', owner=owner, pane_state=pane.state().name)
        assert QApplication.focusWidget() is editor and editor.parentWidget() is pane.viewport()
        assert editor.isVisible(), 'native cell editor is not visible in its owning pane'
        yield editor
    finally:
        trace.snapshot('editor-cleanup-before', owner=owner)
        for editor in pane.findChildren(QLineEdit):
            if editor.parentWidget() is pane.viewport() and editor.isVisible():
                trace.record('cleanup-close-requested', owner=owner,
                             editor=trace.observe_editor(editor, owner))
                pane.closeEditor(editor, QAbstractItemDelegate.EndEditHint.RevertModelCache)
        table.setFocus()
        trace.snapshot('editor-cleanup-dispatch-before', owner=owner)
        QApplication.processEvents()
        trace.snapshot('editor-cleanup-after', owner=owner, pane_state=pane.state().name)


def _activate_window(table, trace=None):
    window = table.windowHandle()
    assert window is not None, 'native test window is missing'
    record = trace.snapshot if trace is not None else phase
    record('window-activate-start', native_window_active=window.isActive())
    table.activateWindow()
    window.requestActivate()
    record('window-activate-requested', native_window_active=window.isActive())
    active = QTest.qWaitForWindowActive(table, 2000)
    record('window-active-result', wait_succeeded=active)
    assert active, 'native test window did not become active'
    focused = QTest.qWaitForWindowFocused(table, 2000)
    record('window-focus-result', wait_succeeded=focused)
    assert focused, 'native test window did not receive focus'
    record('window-activate-end', native_window_active=window.isActive(),
           native_window_focused=QApplication.focusWindow() is window)


def check_tables():
    # Call Cocoa on our own test widgets; no external app or AX permission is needed.
    objc = ctypes.CDLL('/usr/lib/libobjc.A.dylib')
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p

    def send(obj, name, result=ctypes.c_void_p, *args):
        signature = ctypes.CFUNCTYPE(
            result, ctypes.c_void_p, ctypes.c_void_p, *([ctypes.c_void_p] * len(args)))
        return signature(('objc_msgSend', objc))(
            obj, objc.sel_registerName(name.encode()), *args)

    def children(obj, name):
        array = send(obj, name)
        return [send(array, 'objectAtIndex:', ctypes.c_void_p, i)
                for i in range(send(array, 'count', ctypes.c_ulong))] if array else []

    def supported(obj, name):
        return send(obj, 'respondsToSelector:', ctypes.c_bool,
                    objc.sel_registerName(name.encode()))

    def tables(obj, depth=0):
        if depth > 12:
            return []
        role = send(obj, 'accessibilityRole')
        if role and send(role, 'UTF8String', ctypes.c_char_p) == b'AXTable':
            return [obj]
        return [table for child in children(obj, 'accessibilityChildren')
                for table in tables(child, depth + 1)]

    app = QApplication.instance()
    if app.platformName() != 'cocoa':
        raise RuntimeError('Accessibility regression requires native Cocoa, not offscreen')
    for pinned in (False, True):
        phase('legacy-start', pinned=pinned)
        model = PageModel()
        model.replace(['a', 'b'], [('one', 'two')] * 4)
        views = [QTableView() for _ in range(2 if pinned else 1)]
        for view in views:
            view.setModel(model)
            view.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
            view.show()
        app.processEvents()
        ids = [QAccessible.uniqueId(QAccessible.queryAccessibleInterface(view)) for view in views]
        for count in (2, 3, 2) * 5:
            model.replace(['a', 'b', 'c'][:count], [tuple('abc'[:count])] * 4)
            app.processEvents()
            for view, ident in zip(views, ids, strict=True):
                native = tables(int(view.winId()))
                assert native, 'native table missing'
                for element in native:
                    # Materialize placeholder cells before querying selected real cells.
                    for row in children(element, 'accessibilityRows'):
                        children(row, 'accessibilityChildren')
                    for row in range(4):
                        view.selectRow(row)
                        app.processEvents()
                        selected = children(element, 'accessibilitySelectedChildren')
                        assert QAccessible.accessibleInterface(ident) is not None, (
                            'QTBUG-149612: parent table interface deleted')
                        assert selected, 'native selected cells missing'
        for view in views:
            view.close()
            view.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        phase('legacy-end', pinned=pinned)
    # Reproduce the actual wide, fully selected hierarchy through Cocoa. Python-only
    # childCount checks cannot detect native synthetic-table expansion.
    class CountingModel(PageModel):
        flags_calls = 0

        def flags(self, index):
            self.flags_calls += 1
            return super().flags(index)

    phase('wide-setup-start')
    model = CountingModel()
    model.editable = True
    model.replace([f'n{i}' for i in range(2000)], [('1',) * 2000] * 200)
    table = CsvTable(model)
    with closing(_FocusTrace(table)) as trace:
        table.resize(900, 500)
        table.set_pins(('n0',))
        table.show()

        def selection_change(name, action):
            phase('selection-start', action=name)
            assert QAccessible.isActive(), 'selection regression requires active native accessibility'
            model.flags_calls = 0
            selection_started = monotonic()
            action()
            phase('selection-end', action=name,
                  selection_seconds=monotonic() - selection_started,
                  model_flags_calls=model.flags_calls)
            assert model.flags_calls < MAX_CELLS * 4, 'selection enumerated the full CSV buffer'

        selection_change('select-all', table.selectAll)
        assert sum(r.width() * r.height() for r in table.selectionModel().selection()) == 400000
        app.processEvents()
        phase('wide-setup-end')

        def walk(obj, depth=0, roles=None):
            assert depth < 20, 'accessible hierarchy cycle'
            for attribute in ('accessibilityFocusedUIElement', 'accessibilityTitle',
                              'accessibilityValue', 'accessibilityParent'):
                if supported(obj, attribute):
                    send(obj, attribute)
            for attribute in ('isAccessibilityFocused', 'isAccessibilityEnabled'):
                if supported(obj, attribute):
                    send(obj, attribute, ctypes.c_bool)
            if roles is not None:
                role = send(obj, 'accessibilityRole')
                roles.append(send(role, 'UTF8String', ctypes.c_char_p) if role else None)
            return 1 + sum(walk(child, depth + 1, roles)
                           for child in children(obj, 'accessibilityChildren'))

        walk_seconds = []

        def timed_walk(*, roles=None):
            window = int(table.winId())
            # Editor setup and event dispatch are separate from native hierarchy traversal.
            phase('native-walk-start', walk=len(walk_seconds) + 1)
            walk_started = monotonic()
            count = walk(window, roles=roles)
            elapsed = monotonic() - walk_started
            walk_seconds.append(elapsed)
            phase('native-walk-end', native_walk_seconds=elapsed, native_walk_nodes=count)
            assert elapsed < 10, 'native viewport traversal blocked UI'
            return count

        counts = []
        started = monotonic()
        # An external AX hierarchy query also asks for native focus/value/state while
        # Python is scanning a CSV. Keep a real bounded workload active until cancel.
        phase('fixture-start')
        with TemporaryDirectory(prefix='csv-accessibility-') as directory:
            source = Path(directory) / 'wide.csv'
            with source.open('w', newline='', encoding='utf-8') as stream:
                writer = csv.writer(stream)
                writer.writerow([f'n{i}' for i in range(4000)])
                row = ['value' * 20] * 4000
                for index in range(128):
                    writer.writerow([str(index), *row[1:]])
            phase('fixture-end')
            cancellation = Cancellation()
            worker_started = Event()
            operations = []
            original_rows = core.iter_csv_rows

            def observed_rows(*args, **kwargs):
                with closing(original_rows(*args, **kwargs)) as rows:
                    for row in rows:
                        worker_started.set()
                        yield row

            def busy_worker():
                try:
                    while True:
                        cancellation.check()
                        result = prepare_result(source, Selection(), distinct='n0', cancel=cancellation)
                        try:
                            assert result.page(0, limit=200)[1] == [(str(i), 1) for i in sorted(
                                range(128), key=str)]
                            operations.append(True)
                        finally:
                            result.scratch.cleanup()
                except CancelledError:
                    return

            core.iter_csv_rows = observed_rows
            try:
                with ThreadPoolExecutor(max_workers=1) as executor:
                    phase('worker-start')
                    worker = executor.submit(busy_worker)
                    try:
                        assert worker_started.wait(10), 'CSV worker did not enter its real scan'
                        phase('worker-scan-ready')
                        for step, (column, editing) in enumerate(((1, False), (0, False), (1, True))):
                            phase('busy-focus-events-start', column=column, editing=editing)
                            _activate_window(table, trace)
                            index = model.index(0, column)
                            if step == 0:
                                selection_change('busy-current-index',
                                                 lambda index=index: table.setCurrentIndex(index))
                            else:
                                table.setCurrentIndex(index)
                            table.setFocus()
                            with _cell_editor(table, index, trace) if editing else nullcontext():
                                app.processEvents()
                                focused = QApplication.focusWidget()
                                phase('busy-focus-ready', column=column, editing=editing,
                                      focus_role=trace.role(focused),
                                      focus_is_main=focused is table,
                                      focus_is_pinned=focused is table.pinned,
                                      focus_window_role=trace.role(QApplication.focusWindow()),
                                      focus_window_is_table=QApplication.focusWindow() is table.windowHandle(),
                                      window_active=table.isActiveWindow())
                                if editing:
                                    editor = QApplication.focusWidget()
                                    assert isinstance(editor, QLineEdit) and table.isAncestorOf(editor)
                                else:
                                    assert table.hasFocus(), 'native busy query needs real keyboard focus'
                                phase('busy-focus-events-end', busy_native_column=column,
                                      busy_native_editor=editing)
                                assert not worker.done(), 'CSV workload ended before native query'
                                counts.append(timed_walk())
                                assert not worker.done(), 'CSV workload ended during native query'
                                assert 10 < counts[-1] < MAX_CELLS * 4
                        table.setFocus()
                    finally:
                        phase('worker-cancel-start')
                        cancellation.cancel()
                    worker.result(timeout=10)
                    phase('worker-cancel-end', busy_native_worker_operations=len(operations),
                          busy_native_cancelled=cancellation.cancelled)
            finally:
                core.iter_csv_rows = original_rows
            phase('fixture-cleanup-start')
        phase('fixture-cleanup-end')
        for position in (0, 90000, 180000, 0):
            table.horizontalScrollBar().setValue(position)
            model.setData(model.index(0, 0), 'edited')
            trace.snapshot('scroll-dispatch-before', horizontal_offset=position)
            app.processEvents()
            trace.snapshot('scroll-dispatch-after', horizontal_offset=position)
            counts.append(timed_walk())
            assert 10 < counts[-1] < MAX_CELLS * 4, 'unbounded or missing native hierarchy'
            for view in (table, table.pinned):
                iface = QAccessible.queryAccessibleInterface(view)
                assert iface.role() == QAccessible.Role.Grouping
                assert iface.childCount() <= MAX_CELLS + 5
            visible_column = table.columnAt(table.pinned.width() + 10)
            assert visible_column >= 0 and visible_column not in table.pinned_sections
            for column in (0, visible_column):
                with _cell_editor(table, model.index(0, column), trace):
                    roles = []
                    assert timed_walk(roles=roles) < MAX_CELLS * 4
                    assert b'AXTextField' in roles, 'native cell editor missing'
        model.edits.clear()
        model.replace(['a', 'b'], [('new', 'value')])
        app.processEvents()
        assert timed_walk() < MAX_CELLS * 4
        assert model.data(model.index(0, 0), Qt.ItemDataRole.DisplayRole) == 'new'
        phase('wide-end', wide_cocoa_seconds=monotonic() - started,
              native_max_walk_seconds=max(walk_seconds), native_node_counts=counts)
        phase('table-cleanup-start')
        table.close()
        table.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        phase('table-cleanup-end')
        return 0

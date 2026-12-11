"""Native probe diagnostics can be checked without opening a Cocoa window."""

import io
import json
import sys
from contextlib import closing

import pytest
from PySide6 import QtWidgets
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer
from PySide6.QtGui import QFocusEvent
from PySide6.QtTest import QTest
from shiboken6 import isValid

from csv_workbench import accessibility_smoke, main
from csv_workbench.ui import CsvTable, PageModel


class FlushedOutput(io.StringIO):
    flushed = ''

    def flush(self):
        self.flushed = self.getvalue()


def test_phase_flushes_one_complete_json_record(monkeypatch):
    output = FlushedOutput()
    monkeypatch.setattr(sys, 'stdout', output)
    accessibility_smoke.phase('selection-end', model_flags_calls=12, label='ёж')

    assert output.flushed == output.getvalue()
    lines = output.flushed.splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record['accessibility_phase'] == 'selection-end'
    assert record['model_flags_calls'] == 12
    assert record['label'] == 'ёж'
    assert record['elapsed_seconds'] >= 0


@pytest.mark.parametrize('failure', [False, True])
def test_entrypoint_flushes_before_application_creation_and_preserves_probe_outcome(
        monkeypatch, failure):
    output = FlushedOutput()
    monkeypatch.setattr(sys, 'stdout', output)
    monkeypatch.setattr(sys, 'argv', ['csv-workbench', '--accessibility-smoke-test'])
    calls = []

    def application(arguments):
        records = [json.loads(line) for line in output.flushed.splitlines()]
        assert [record['accessibility_phase'] for record in records] == [
            'application-create-start']
        assert arguments == sys.argv
        calls.append('application')
        return object()

    def probe():
        records = [json.loads(line) for line in output.flushed.splitlines()]
        assert [record['accessibility_phase'] for record in records] == [
            'application-create-start', 'application-create-end']
        calls.append('probe')
        if failure:
            raise RuntimeError('native probe failed')
        return 7

    monkeypatch.setattr(main, 'start_diagnostics', lambda mode: None)
    monkeypatch.setattr(QtWidgets, 'QApplication', application)
    monkeypatch.setattr(accessibility_smoke, 'check_tables', probe)
    if failure:
        with pytest.raises(RuntimeError, match='native probe failed'):
            main.main()
    else:
        assert main.main() == 7
    assert calls == ['application', 'probe']


@pytest.fixture
def focus_grid(monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(
        ['focus-smoke-test', '-platform', 'offscreen'])
    model = PageModel()
    model.editable = True
    model.replace(['pinned', 'ordinary'], [('private CSV value', 'private SQL value')])
    table = CsvTable(model)
    table.resize(640, 250)
    table.set_pins(('pinned',))
    table.show()
    table.activateWindow()
    app.processEvents()
    delegates = [pane.itemDelegate() for pane in (table, table.pinned)]
    records = []
    monkeypatch.setattr(accessibility_smoke, 'phase',
                        lambda name, **details: records.append(dict(phase=name, **details)))
    yield app, table, model, records
    assert [pane.itemDelegate() for pane in (table, table.pinned)] == delegates
    table.close()
    table.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def event_names(records):
    return [record['event'] for record in records]


def snapshot(records, name):
    return next(record for record in records if record['event'] == name)


@pytest.mark.parametrize('column,owner', [(0, 'pinned'), (1, 'main')])
def test_real_standard_editor_before_dispatch_and_reverting_cleanup(focus_grid, column, owner):
    _app, table, model, records = focus_grid
    pane = table.pinned if column == 0 else table
    with closing(accessibility_smoke._FocusTrace(table)) as trace:
        with accessibility_smoke._cell_editor(table, model.index(0, column), trace) as editor:
            assert editor.parentWidget() is pane.viewport() and editor.isVisible()
            before = snapshot(records, 'editor-edit-after')['editors']
            assert before == [{'owner': owner, 'editor': 1, 'visible': True, 'focused': True}]
            editor.setText('uncommitted secret /private/data.csv')
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert not isValid(editor)
    names = event_names(records)
    assert names.index('editor-observed') < names.index('editor-edit-after')
    assert names.index('editor-edit-after') < names.index('editor-dispatch-before')
    assert names.index('cleanup-close-requested') < names.index('Hide')
    assert names.index('Hide') < names.index('editor-destroyed') < names.index('observer-stop')
    assert model.edits == {}
    assert model.data(model.index(0, column)) == ('private CSV value', 'private SQL value')[column]
    assert [row['sequence'] for row in records] == list(range(1, len(records) + 1))


@pytest.mark.parametrize('column,owner', [(0, 'pinned'), (1, 'main')])
def test_early_real_editor_close_during_first_dispatch_remains_failure(
        focus_grid, monkeypatch, column, owner):
    _app, table, model, records = focus_grid
    pane = table.pinned if column == 0 else table
    original_edit = pane.edit

    def close_on_dispatch(index, *args):
        if args:
            return original_edit(index, *args)
        result = original_edit(index)
        editor = next(child for child in pane.findChildren(QtWidgets.QLineEdit)
                      if child.parentWidget() is pane.viewport() and child.isVisible())
        QTimer.singleShot(0, lambda: QTest.keyClick(editor, Qt.Key.Key_Escape))
        return result

    with monkeypatch.context() as patch:
        patch.setattr(pane, 'edit', close_on_dispatch)
        with closing(accessibility_smoke._FocusTrace(table)) as trace:
            with (
                pytest.raises(AssertionError, match='expected one visible editor in the owning pane'),
                accessibility_smoke._cell_editor(table, model.index(0, column), trace),
            ):
                pytest.fail('closed editor passed the unchanged native assertion')
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    names = event_names(records)
    assert snapshot(records, 'editor-edit-after')['editors'][0]['visible'] is True
    assert not any(row['visible'] for row in snapshot(records, 'editor-dispatch-after')['editors'])
    assert names.index('editor-observed') < names.index('editor-dispatch-before')
    assert names.index('editor-dispatch-before') < names.index('delegate-closeEditor')
    assert names.index('delegate-closeEditor') < names.index('editor-dispatch-after')
    assert 'editor-destroyed' in names and 'cleanup-close-requested' not in names
    assert snapshot(records, 'delegate-closeEditor')['owner'] == owner
    assert model.edits == {}


@pytest.mark.parametrize('column', [0, 1])
def test_missing_editor_does_not_invent_creation_or_retry(focus_grid, column):
    _app, table, model, records = focus_grid
    model.editable = False
    with (
        pytest.raises(AssertionError, match='expected one visible editor in the owning pane'),
        accessibility_smoke._cell_editor(table, model.index(0, column)),
    ):
        pytest.fail('missing editor passed the unchanged native assertion')
    assert event_names(records).count('editor-edit-before') == 1
    assert snapshot(records, 'editor-edit-after')['editors'] == []
    assert snapshot(records, 'editor-dispatch-after')['editors'] == []
    assert 'editor-observed' not in event_names(records)
    assert event_names(records)[-1] == 'observer-stop'


def test_exception_disconnects_before_late_editor_destruction(focus_grid):
    app, table, model, records = focus_grid
    trace = accessibility_smoke._FocusTrace(table)
    with (
        pytest.raises(RuntimeError, match='controlled failure'),
        closing(trace),
        accessibility_smoke._cell_editor(table, model.index(0, 0), trace) as editor,
    ):
        raise RuntimeError('controlled failure')
    assert trace.closed and trace.connections == [] and trace.editors == {}
    count = len(records)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not isValid(editor)
    app.sendEvent(table, QEvent(QEvent.Type.WindowDeactivate))
    table.pinned.edit(model.index(0, 0))
    app.processEvents()
    assert len(records) == count
    assert event_names(records)[-1] == 'observer-stop'
    assert model.edits == {}


@pytest.mark.parametrize('failed_wait', ['active', 'focused'])
def test_activation_failure_disconnects_without_editing(focus_grid, monkeypatch, failed_wait):
    app, table, model, records = focus_grid
    with monkeypatch.context() as patch:
        patch.setattr(accessibility_smoke.QTest, 'qWaitForWindowActive',
                            lambda *_: failed_wait != 'active')
        patch.setattr(accessibility_smoke.QTest, 'qWaitForWindowFocused', lambda *_: False)
        patch.setattr(table.pinned, 'edit', lambda *_: pytest.fail('edit before activation'))
        with (
            pytest.raises(AssertionError, match='native test window did not (become active|receive focus)'),
            accessibility_smoke._cell_editor(table, model.index(0, 0)),
        ):
            pytest.fail('activation failure was suppressed')
    assert event_names(records)[-1] == 'observer-stop'
    count = len(records)
    app.sendEvent(table, QEvent(QEvent.Type.WindowActivate))
    assert len(records) == count
    assert 'editor-edit-before' not in event_names(records)


@pytest.mark.parametrize('column', [0, 1])
def test_real_delegate_commit_signal_is_observed_without_changing_values(focus_grid, column):
    app, table, model, records = focus_grid
    with closing(accessibility_smoke._FocusTrace(table)) as trace:
        with accessibility_smoke._cell_editor(table, model.index(0, column), trace) as editor:
            QTest.keyClick(editor, Qt.Key.Key_Return)
            app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    names = event_names(records)
    assert names.index('editor-observed') < names.index('delegate-commitData')
    assert names.index('delegate-commitData') < names.index('delegate-closeEditor')
    assert model.data(model.index(0, column)) == ('private CSV value', 'private SQL value')[column]


def test_focus_observer_is_passive_private_and_preserves_transient_event_order(
        focus_grid, monkeypatch):
    app, table, _model, records = focus_grid
    sentinel = object()
    with monkeypatch.context() as patch:
        patch.setattr(app, 'keyboard_trace', sentinel, raising=False)
        foreign = QtWidgets.QLineEdit('private cell value')
        foreign.setWindowTitle('private window title')
        foreign.setObjectName('/private/data.csv SELECT secret')
        for method in ('text', 'windowTitle', 'objectName', 'parentWidget'):
            patch.setattr(foreign, method, lambda: pytest.fail('read foreign widget property'))
        with closing(accessibility_smoke._FocusTrace(table)) as trace:
            expected = ['ApplicationStateChange', 'WindowDeactivate', 'FocusOut',
                        'WindowActivate', 'FocusIn']
            events = [
                (app, QEvent(QEvent.Type.ApplicationStateChange)),
                (table, QEvent(QEvent.Type.WindowDeactivate)),
                (table, QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.ActiveWindowFocusReason)),
                (table, QEvent(QEvent.Type.WindowActivate)),
                (table, QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.ActiveWindowFocusReason)),
            ]
            for receiver, event in events:
                assert trace.eventFilter(receiver, event) is False
            trace.focus_changed(table, foreign)
            assert trace.eventFilter(foreign, QFocusEvent(QEvent.Type.FocusIn)) is False
            trace.snapshot('privacy-snapshot')
        assert event_names(records)[1:6] == expected
        assert snapshot(records, 'FocusOut')['reason'] == 'ActiveWindowFocusReason'
        assert snapshot(records, 'focus-changed')['current'] == 'other'
        assert app.keyboard_trace is sentinel
        encoded = json.dumps(records)
        for secret in ('private cell value', 'private window title', '/private/data.csv', 'SELECT secret',
                       'private CSV value', 'private SQL value', 'QLineEdit'):
            assert secret not in encoded
    foreign.deleteLater()

from concurrent.futures import CancelledError
from dataclasses import replace
from pathlib import Path
from threading import Event, current_thread, main_thread

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QSettings, QSize, Qt
from PySide6.QtGui import QHelpEvent, QImage
from PySide6.QtWidgets import QApplication, QMessageBox

from csv_workbench import chart_ui, ui
from csv_workbench.chart_settings import ChartSettings, chart_settings
from csv_workbench.charts import ChartPoint, ChartResult
from csv_workbench.core import Selection
from csv_workbench.ui import MainWindow, WorkspaceWindow


def result(settings=None, *, values=(2.0, -1.0, None), note='Exact full scan.'):
    settings = settings or ChartSettings(x='bucket')
    points = tuple(ChartPoint(f'g{index}', value, str(value), index + 1)
                   for index, value in enumerate(values))
    return ChartResult(settings, points, 1204, 1200, 1, 1, 2, 0, 0, 0,
                       len(points), 0, 0, True, note)


def settle(document):
    for _ in range(40):
        jobs = [job for job in document.jobs() if job]
        if not jobs:
            return
        for _, future in jobs:
            try:
                future.result(timeout=15)
            except (CancelledError, OSError, ValueError):
                pass
        document.collect_reads()
    raise AssertionError('Chart operations did not settle')


@pytest.fixture
def environment(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['chart-test', '-platform', 'offscreen'])
    monkeypatch.setattr(ui, 'QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Yes)
    messages = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: messages.append(args[-1]))
    monkeypatch.setattr(QMessageBox, 'critical', lambda *args: messages.append(args[-1]))
    yield app, messages
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def window(environment, tmp_path):
    source = tmp_path / 'input.csv'
    source.write_text('id,value,bucket\n' + ''.join(
        f'{index},{index % 3},{"keep" if index % 2 else "hide"}\n' for index in range(1201))
        + '1201,,keep\n1202,"",keep\n1203,bad,keep\n', encoding='utf-8')
    document = MainWindow()
    assert not document.chart_action.isEnabled()
    document.load_view(source, Selection(), new_file=True)
    settle(document)
    yield document
    document.close()
    document.executor.shutdown(wait=True)
    document.deleteLater()


@pytest.mark.parametrize('kind', ['bar', 'line', 'histogram'])
def test_png_contains_real_bounded_chart_for_each_kind(environment, tmp_path, kind):
    settings = ChartSettings(kind=kind, x='value', x_type='integer' if kind == 'histogram' else 'text')
    value = result(settings)
    path = tmp_path / f'{kind}.png'
    chart_ui.export_chart_png(path, value)
    image = QImage(str(path))
    assert not image.isNull() and image.size() == QSize(1600, 1000)
    colors = {image.pixelColor(x, y).name() for x in range(0, 1600, 10)
              for y in range(0, 1000, 10)}
    rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
    assert b'\x28\x74\xb8\xff' in bytes(rgba.constBits()) and len(colors) > 4
    assert path.read_bytes().startswith(b'\x89PNG\r\n\x1a\n')


def test_png_all_exclusion_precision_and_reduction_caption_is_not_silently_clipped(environment, tmp_path):
    value = replace(result(note='precision ' * 70), exact=False, groups=1200,
                    omitted_groups=1197, omitted_rows=9000, y_nulls=4, y_empty=5, y_invalid=6)
    caption = chart_ui._caption(value)
    for term in ('unsaved edits', 'Approximate DOUBLE', 'NULL 1', 'empty 1', 'invalid 2',
                 'NULL 4', 'empty 5', 'invalid 6', '1,197 groups', '9,000 rows', 'categorical X'):
        assert term in caption
    path = tmp_path / 'small.png'
    path.write_bytes(b'old destination')
    with pytest.raises(ValueError, match='taller'):
        chart_ui.export_chart_png(path, value, size=QSize(320, 240))
    assert path.read_bytes() == b'old destination'
    chart_ui.export_chart_png(path, value, size=QSize(1000, 1000))
    assert not QImage(str(path)).isNull()


@pytest.mark.parametrize('value', [float('inf'), float('-inf'), float('nan')])
def test_nonfinite_coordinates_never_replace_destination(environment, tmp_path, value):
    path = tmp_path / 'chart.png'
    path.write_bytes(b'old')
    with pytest.raises(ValueError, match='finite'):
        chart_ui.export_chart_png(path, result(values=(value,)))
    assert path.read_bytes() == b'old'


def test_bound_1000_points_extreme_finite_range_and_all_missing_values(environment, tmp_path):
    canvas = chart_ui.ChartCanvas()
    value = result(values=tuple(float(i) for i in range(1000)))
    canvas.set_result(value)
    chart_ui.export_chart_png(tmp_path / '1000.png', value)
    with pytest.raises(ValueError, match='1,000'):
        canvas.set_result(result(values=tuple(range(1001))))
    chart_ui.export_chart_png(tmp_path / 'extreme.png', result(values=(-1.7e308, 1.7e308)))
    chart_ui.export_chart_png(tmp_path / 'missing.png', result(values=(None, None)))
    canvas.close()
    canvas.deleteLater()


def test_point_tooltip_is_bounded_and_escapes_rich_text(environment, monkeypatch):
    shown = []
    monkeypatch.setattr(chart_ui.QToolTip, 'showText', lambda *args: shown.append(args[1]))
    canvas = chart_ui.ChartCanvas()
    canvas.resize(600, 400)
    value = replace(result(values=(2.0,)), points=(ChartPoint('<b>' * 1000, 2.0, '2.00001', 1201),))
    canvas.set_result(value)
    event = QHelpEvent(QEvent.Type.ToolTip, QPoint(300, 100), QPoint(300, 100))
    QApplication.sendEvent(canvas, event)
    assert shown and '&lt;b&gt;' in shown[0] and '<b>' not in shown[0]
    assert '2.00001' in shown[0] and '1,201' in shown[0] and len(shown[0]) < 1600
    canvas.close()
    canvas.deleteLater()


def test_dock_stages_controls_without_scan_and_calculation_is_background_metadata_only(window, monkeypatch):
    calls = []
    def calculate(path, selection, edits, settings, **kwargs):
        assert current_thread() is not main_thread()
        calls.append(settings)
        return result(settings)
    monkeypatch.setattr(chart_ui, 'chart_csv_view', calculate)
    before = window.path.read_bytes(), window.history_pos, window.model.edits.descriptor()
    window.show_csv_chart('bucket')
    chart, dock = window.csv_chart, window.csv_chart.dock
    assert window.chart_job is None and not calls
    assert not dock.isFloating() and dock.allowedAreas() & Qt.DockWidgetArea.RightDockWidgetArea
    dock.kind.setCurrentIndex(dock.kind.findData('line'))
    assert not calls and not window.selection.chart_settings
    dock.refresh.click()
    settle(window)
    assert calls == [ChartSettings(kind='line', x='bucket')]
    assert chart.result is not None and dock.export.isEnabled()
    assert chart_settings(window.selection.chart_settings) == calls[0]
    assert (window.path.read_bytes(), window.history_pos, window.model.edits.descriptor()) == before
    assert dock.canvas.result is chart.result and '1,204' in dock.summary.text()


def test_restored_preferences_configure_without_automatic_query(window, monkeypatch):
    calls = []
    monkeypatch.setattr(chart_ui, 'chart_csv_view', lambda *args, **kwargs: calls.append(args))
    settings = ChartSettings(kind='histogram', x='value', x_type='integer')
    assert window.set_chart_settings(settings)
    window.show_csv_chart('bucket')
    dock = window.csv_chart.dock
    assert dock.settings() == settings and not calls and window.chart_job is None
    assert not dock.aggregate.isEnabled() and not dock.y.isEnabled() and not dock.top.isEnabled()


@pytest.mark.parametrize('action', ['stop', 'global', 'dock-close', 'document-close'])
def test_active_cancel_late_success_does_not_publish(window, monkeypatch, action):
    entered, release = Event(), Event()
    def calculate(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return result(args[3])
    monkeypatch.setattr(chart_ui, 'chart_csv_view', calculate)
    window.show_csv_chart('bucket')
    chart = window.csv_chart
    chart.dock.refresh.click()
    assert entered.wait(5)
    token, future = window.chart_job
    try:
        if action == 'stop':
            chart.dock.stop.click()
        elif action == 'global':
            window.cancel_operations()
        elif action == 'dock-close':
            chart.dock.close()
        else:
            window.close()
        assert token.cancelled and window.chart_job is None
    finally:
        release.set()
    with pytest.raises(CancelledError):
        future.result(timeout=10)
    window.collect_reads()
    assert chart.result is None and not chart.dock.export.isEnabled()
    if action != 'document-close':
        assert 'cancelled' in chart.dock.status.text()
        window.load_page(200, target_row=200)
        settle(window)
        assert window.model.rowCount() and chart.result is None


@pytest.mark.parametrize('change', ['metadata', 'controls', 'filter', 'source', 'edit'])
def test_stale_success_and_old_export_are_rejected(window, monkeypatch, change):
    entered, release = Event(), Event()
    def calculate(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return result(args[3])
    monkeypatch.setattr(chart_ui, 'chart_csv_view', calculate)
    window.show_csv_chart('bucket')
    chart = window.csv_chart
    chart.dock.refresh.click()
    assert entered.wait(5)
    _token, future = window.chart_job
    try:
        if change == 'metadata':
            window.set_chart_settings(ChartSettings(x='id'))
        elif change == 'controls':
            chart.dock.kind.setCurrentIndex(chart.dock.kind.findData('line'))
        elif change == 'filter':
            window.load_view(window.path, replace(window.selection, filters=(('bucket', 'keep'),)))
        elif change == 'source':
            with window.path.open('a', encoding='utf-8') as file:
                file.write('1204,4,keep\n')
            window.check_external_change()
        else:
            window.edit_batch({(1199, 1): 'changed'})
    finally:
        release.set()
    try:
        future.result(timeout=10)
    except CancelledError:
        pass
    settle(window)
    assert chart.result is None and not chart.dock.export.isEnabled()


def test_real_chart_uses_unloaded_edits_filter_and_undo_without_mutation(window):
    window.edit_batch({(1199, 2): 'changed'})
    settle(window)
    selection = replace(window.selection, filters=(('bucket', 'changed'),),
                        sort_column='id', descending=True, visible_columns=('id',))
    window.load_view(window.path, selection)
    settle(window)
    before = window.path.read_bytes(), window.history_pos, window.model.edits.descriptor()
    window.show_csv_chart('bucket')
    chart = window.csv_chart
    chart.dock.refresh.click()
    settle(window)
    assert chart.result.rows == 1 and chart.result.points[0].label == 'changed'
    assert chart.result.points[0].value_text == '1'
    assert (window.path.read_bytes(), window.history_pos, window.model.edits.descriptor()) == before
    window.move_history(-1)
    settle(window)
    assert chart.result is None
    chart.dock.refresh.click()
    settle(window)
    assert chart.result.rows == 0


def test_png_dialog_rechecks_staleness_and_preserves_existing_destination(window, monkeypatch, tmp_path):
    monkeypatch.setattr(chart_ui, 'chart_csv_view', lambda *args, **kwargs: result(args[3]))
    window.show_csv_chart('bucket')
    chart = window.csv_chart
    chart.dock.refresh.click()
    settle(window)
    destination = tmp_path / 'export.png'
    destination.write_bytes(b'old')
    def choose(*_):
        window.set_chart_settings(ChartSettings(x='id'))
        return str(destination), ''
    monkeypatch.setattr(chart_ui.QFileDialog, 'getSaveFileName', choose)
    chart.export()
    assert destination.read_bytes() == b'old' and chart.result is None


def test_png_dialog_rejects_source_or_snapshot_and_successfully_exports_current(window, monkeypatch, tmp_path, environment):
    monkeypatch.setattr(chart_ui, 'chart_csv_view', lambda *args, **kwargs: result(args[3]))
    window.show_csv_chart('bucket')
    chart = window.csv_chart
    chart.dock.refresh.click()
    settle(window)
    before = window.path.read_bytes()
    monkeypatch.setattr(chart_ui.QFileDialog, 'getSaveFileName', lambda *_: (str(window.path), ''))
    chart.export()
    assert window.path.read_bytes() == before and environment[1]
    destination = tmp_path / 'chart.png'
    monkeypatch.setattr(chart_ui.QFileDialog, 'getSaveFileName', lambda *_: (str(destination), ''))
    chart.export()
    assert not QImage(str(destination)).isNull()


def test_queued_cancel_keeps_other_tab_editable_and_inactive_completion_does_not_change_tab(environment, tmp_path, monkeypatch):
    source = tmp_path / 'tabs.csv'
    source.write_text('value\na\nb\n', encoding='utf-8')
    workspace = WorkspaceWindow()
    first = workspace.tabs.currentWidget()
    first.load_view(source, Selection(), new_file=True)
    settle(first)
    second = workspace.add_document_tab()
    second.load_view(source, Selection(), new_file=True)
    settle(second)
    occupied, release = Event(), Event()
    def block():
        occupied.set()
        release.wait(10)
    blocking = workspace.heavy_executor.submit(block)
    assert occupied.wait(5)
    monkeypatch.setattr(chart_ui, 'chart_csv_view', lambda *args, **kwargs: result(args[3]))
    try:
        first.show_csv_chart('value')
        first.csv_chart.dock.refresh.click()
        token, future = first.chart_job
        assert not future.running() and 'Queued' in first.csv_chart.dock.status.text()
        workspace.tabs.setCurrentWidget(second)
        second.edit_batch({(0, 0): 'changed'})
        assert second.model.edits[0, 0] == 'changed'
        first.csv_chart.stop()
        assert token.cancelled and future.cancelled()
    finally:
        release.set()
        blocking.result(timeout=10)
    first.csv_chart.dock.refresh.click()
    settle(first)
    assert first.csv_chart.result is not None and workspace.tabs.currentWidget() is second
    workspace.close()
    workspace.heavy_executor.shutdown(wait=True)
    for document in (first, second):
        document.executor.shutdown(wait=True)
    workspace.deleteLater()


def test_open_dock_tracks_renamed_and_newfile_columns_without_automatic_query(window, tmp_path, monkeypatch):
    calls = []
    def calculate(*args, **kwargs):
        calls.append(args[3])
        return result(args[3])
    monkeypatch.setattr(chart_ui, 'chart_csv_view', calculate)
    window.show_csv_chart('bucket')
    chart = window.csv_chart
    chart.dock.refresh.click()
    settle(window)
    assert len(calls) == 1
    window.change_document_column('rename', column='bucket', name='renamed')
    settle(window)
    assert chart.result is None and chart.dock.settings().x == 'renamed'
    assert 'bucket' not in [chart.dock.x.itemData(i) for i in range(chart.dock.x.count())]
    assert len(calls) == 1
    chart.dock.refresh.click()
    settle(window)
    assert calls[-1].x == 'renamed'
    other = tmp_path / 'other.csv'
    other.write_text('a,b\n1,2\n', encoding='utf-8')
    window.load_view(other, Selection(), new_file=True)
    settle(window)
    assert chart.result is None and chart.dock.settings() == ChartSettings(x='a')
    assert not window.selection.chart_settings and len(calls) == 2


def test_same_context_staged_controls_survive_status_refresh(window):
    window.show_csv_chart('bucket')
    dock = window.csv_chart.dock
    dock.kind.setCurrentIndex(dock.kind.findData('line'))
    dock.x.setCurrentIndex(dock.x.findData('value'))
    window.update_status()
    assert dock.settings() == ChartSettings(kind='line', x='value')
    assert not window.selection.chart_settings


def test_png_encoder_failure_preserves_existing_destination(environment, tmp_path, monkeypatch):
    destination = tmp_path / 'chart.png'
    destination.write_bytes(b'old destination')
    monkeypatch.setattr(chart_ui.QImage, 'save', lambda *_: False)
    with pytest.raises(OSError, match='encode'):
        chart_ui.export_chart_png(destination, result())
    assert destination.read_bytes() == b'old destination'
    assert list(tmp_path.iterdir()) == [destination]


def test_png_export_refuses_hardlink_to_source_and_original_snapshot(window, tmp_path, monkeypatch, environment):
    import os

    monkeypatch.setattr(chart_ui, 'chart_csv_view', lambda *args, **kwargs: result(args[3]))
    window.edit_batch({(1199, 1): 'changed'})
    settle(window)
    window.save_document()
    settle(window)
    assert window.source_snapshot is not None
    window.show_csv_chart('bucket')
    window.csv_chart.dock.refresh.click()
    settle(window)
    for index, source in enumerate((window.path, Path(window.source_snapshot.name) / 'source.csv')):
        link = tmp_path / f'source-link-{index}.png'
        os.link(source, link)
        before = source.read_bytes()
        monkeypatch.setattr(chart_ui.QFileDialog, 'getSaveFileName', lambda *_, link=link: (str(link), ''))
        window.csv_chart.export()
        assert source.read_bytes() == before and link.read_bytes() == before
        assert 'source CSV' in environment[1][-1]


def test_histogram_requires_explicit_typed_x_then_calculates(window, monkeypatch):
    monkeypatch.setattr(chart_ui, 'chart_csv_view', lambda *args, **kwargs: result(args[3]))
    window.show_csv_chart('value')
    dock = window.csv_chart.dock
    dock.kind.setCurrentIndex(dock.kind.findData('histogram'))
    dock.refresh.click()
    assert window.chart_job is None and 'integer, number or date' in dock.status.text()
    dock.x_type.setCurrentIndex(dock.x_type.findData('number'))
    dock.refresh.click()
    settle(window)
    assert window.csv_chart.result.settings == ChartSettings(kind='histogram', x='value', x_type='number')


def test_numeric_aggregation_controls_stage_value_column_and_approximate_caption(window, monkeypatch):
    monkeypatch.setattr(chart_ui, 'chart_csv_view', lambda *args, **kwargs: replace(result(args[3]), exact=False))
    window.show_csv_chart('bucket')
    dock = window.csv_chart.dock
    dock.aggregate.setCurrentIndex(dock.aggregate.findData('average'))
    assert dock.y.isEnabled()
    dock.y.setCurrentIndex(dock.y.findData('value'))
    dock.refresh.click()
    settle(window)
    assert window.csv_chart.result.settings == ChartSettings(x='bucket', y='value', aggregate='average')
    assert 'Approximate DOUBLE' in dock.summary.text()


def test_unique_view_disables_chart_without_discarding_preferences(window, monkeypatch):
    monkeypatch.setattr(chart_ui, 'chart_csv_view', lambda *args, **kwargs: result(args[3]))
    window.show_csv_chart('bucket')
    window.csv_chart.dock.refresh.click()
    settle(window)
    settings = window.selection.chart_settings
    window.load_view(window.path, window.selection, distinct='bucket')
    settle(window)
    assert not window.chart_action.isEnabled() and window.csv_chart.result is None
    assert not window.csv_chart.dock.refresh.isEnabled() and window.selection.chart_settings == settings
    window.load_view(window.path, window.selection)
    settle(window)
    assert window.chart_action.isEnabled() and window.chart_job is None


def test_workspace_png_guard_protects_other_open_sources_snapshots_and_writes(environment, tmp_path, monkeypatch):
    import os

    source = tmp_path / 'first.csv'
    source.write_text('value\na\nb\n', encoding='utf-8')
    other = tmp_path / 'other.png'
    other.write_text('value\nx\ny\n', encoding='utf-8')
    workspace = WorkspaceWindow()
    first = workspace.tabs.currentWidget()
    first.load_view(source, Selection(), new_file=True)
    settle(first)
    second = workspace.add_document_tab()
    second.load_view(other, Selection(), new_file=True)
    settle(second)
    second.edit_batch({(0, 0): 'changed'})
    settle(second)
    second.save_document()
    settle(second)
    monkeypatch.setattr(chart_ui, 'chart_csv_view', lambda *args, **kwargs: result(args[3]))
    first.show_csv_chart('value')
    first.csv_chart.dock.refresh.click()
    settle(first)
    pending = tmp_path / 'pending.png'
    pending.write_bytes(b'active write destination')
    second.write_destination = pending
    protected = (second.path, Path(second.source_snapshot.name) / 'source.csv', pending)
    try:
        for index, protected_source in enumerate(protected):
            for alias in (False, True):
                destination = protected_source
                if alias:
                    destination = tmp_path / f'protected-{index}.png'
                    os.link(protected_source, destination)
                original = protected_source.read_bytes()
                monkeypatch.setattr(chart_ui.QFileDialog, 'getSaveFileName',
                                    lambda *_, destination=destination: (str(destination), ''))
                first.csv_chart.export()
                assert protected_source.read_bytes() == original
                assert destination.read_bytes() == original
                assert environment[1]
        assert first.csv_chart.result is not None
    finally:
        second.write_destination = None
        workspace.close()
        workspace.heavy_executor.shutdown(wait=True)
        for document in (first, second):
            document.executor.shutdown(wait=True)
        workspace.deleteLater()


@pytest.mark.parametrize('missing', ['pending-write', 'deleted-open-source'])
def test_unrelated_missing_protected_path_does_not_block_existing_png_export(environment, tmp_path, monkeypatch, missing):
    source = tmp_path / 'first.csv'
    source.write_text('value\na\nb\n', encoding='utf-8')
    other = tmp_path / 'other.csv'
    other.write_text('value\nx\ny\n', encoding='utf-8')
    workspace = WorkspaceWindow()
    first = workspace.tabs.currentWidget()
    first.load_view(source, Selection(), new_file=True)
    settle(first)
    second = workspace.add_document_tab()
    second.load_view(other, Selection(), new_file=True)
    settle(second)
    monkeypatch.setattr(chart_ui, 'chart_csv_view', lambda *args, **kwargs: result(args[3]))
    first.show_csv_chart('value')
    first.csv_chart.dock.refresh.click()
    settle(first)
    pending = tmp_path / 'not-created-yet.csv'
    if missing == 'pending-write':
        second.write_destination = pending
    else:
        other.unlink()
    destination = tmp_path / 'existing.png'
    destination.write_bytes(b'old image')
    monkeypatch.setattr(chart_ui.QFileDialog, 'getSaveFileName', lambda *_: (str(destination), ''))
    try:
        first.csv_chart.export()
        assert not QImage(str(destination)).isNull()
        assert not environment[1]
        assert not pending.exists()
        assert source.read_text(encoding='utf-8') == 'value\na\nb\n'
    finally:
        second.write_destination = None
        workspace.close()
        workspace.heavy_executor.shutdown(wait=True)
        for document in (first, second):
            document.executor.shutdown(wait=True)
        workspace.deleteLater()


def test_workspace_png_export_protects_sql_tab_pending_write_hardlink(environment, tmp_path, monkeypatch):
    import os

    class QueryResult:
        def __init__(self):
            self.source = tmp_path / 'query.csv'
            self.headers = ['value']
            self.count = 2

        def page(self, offset, *, limit=200, cancel):
            cancel.check()
            return self.headers, [('a',), ('b',)][offset:offset + limit], False

        def close(self):
            pass

    source = tmp_path / 'input.csv'
    source.write_text('value\na\nb\n', encoding='utf-8')
    workspace = WorkspaceWindow()
    document = workspace.tabs.currentWidget()
    document.load_view(source, Selection(), new_file=True)
    settle(document)
    viewer = workspace.add_sql_result(QueryResult())
    viewer.tasks['page'][1].result(timeout=5)
    viewer.collect_reads()
    assert viewer not in workspace.documents()
    destination = tmp_path / 'pending-sql.png'
    destination.write_bytes(b'SQL export in progress')
    alias = tmp_path / 'pending-sql-alias.png'
    os.link(destination, alias)
    viewer.write_destination = destination
    monkeypatch.setattr(chart_ui, 'chart_csv_view', lambda *args, **kwargs: result(args[3]))
    document.show_csv_chart('value')
    document.csv_chart.dock.refresh.click()
    settle(document)
    monkeypatch.setattr(chart_ui.QFileDialog, 'getSaveFileName', lambda *_: (str(alias), ''))
    try:
        document.csv_chart.export()
        assert destination.read_bytes() == alias.read_bytes() == b'SQL export in progress'
        assert 'active write' in environment[1][-1]
        assert document.csv_chart.result is not None
    finally:
        viewer.write_destination = None
        workspace.close()
        workspace.heavy_executor.shutdown(wait=True)
        document.executor.shutdown(wait=True)
        viewer.executor.shutdown(wait=True)
        workspace.deleteLater()

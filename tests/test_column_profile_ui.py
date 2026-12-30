from concurrent.futures import CancelledError
from dataclasses import replace
from threading import Event, current_thread, main_thread

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QSettings, Qt
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox

from csv_workbench import profile_ui, ui
from csv_workbench.column_profile import ColumnProfile, HistogramBin, ValueFrequency, ValuePreview
from csv_workbench.core import DELETED_COLUMN, Cancellation, Selection
from csv_workbench.edits import NEW_ROW
from csv_workbench.profile_numbers import NumericMetric
from csv_workbench.ui import MainWindow, WorkspaceWindow


def summary(column='value', *, kind='text', nullable=True, text='value', rows=4):
    value = ValuePreview(text, len(text), False)
    return ColumnProfile(column, kind, nullable, rows, 0, 0, 1, 0, 0, rows,
                         (ValueFrequency(value, rows),), None, None, None, None, (), 'not_applicable')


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
    raise AssertionError('Column profile operations did not settle')


@pytest.fixture
def environment(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['profile-test', '-platform', 'offscreen'])
    monkeypatch.setattr(ui, 'QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Yes)
    messages = []
    monkeypatch.setattr(QMessageBox, 'critical', lambda *args: messages.append(args[-1]))
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: messages.append(args[-1]))
    yield app, messages
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def window(environment, tmp_path):
    source = tmp_path / 'input.csv'
    source.write_text('id,value,bucket\n' + ''.join(
        f'{index},{index % 3},{"keep" if index % 2 else "hide"}\n' for index in range(1201))
        + '1201,,keep\n1202,"",keep\n1203,bad,keep\n')
    document = MainWindow()
    assert not document.profile_action.isEnabled()
    document.load_view(source, Selection(), new_file=True)
    settle(document)
    yield document
    document.close()
    document.executor.shutdown(wait=True)
    document.deleteLater()


def test_dock_bounds_precise_metric_labels_and_read_only_preview(window, monkeypatch):
    preview = ValuePreview('x' * 1024, 5000, True)
    result = replace(summary(kind='number', nullable=False), nulls=1, empty=1, invalid=3,
                     nonempty_invalid=1, valid=1, raw_distinct=3,
                     top=(ValueFrequency(ValuePreview(None, 0, False), 1),
                          ValueFrequency(ValuePreview('', 0, False), 1),
                          ValueFrequency(ValuePreview('NULL', 4, False), 1),
                          ValueFrequency(preview, 1)), minimum=ValuePreview('1', 1, False),
                     maximum=ValuePreview('2', 1, False), total=NumericMetric('1', 'exact'),
                     average=NumericMetric('0.333', 'rounded', precision=38),
                     histogram=tuple(HistogramBin(ValuePreview(str(i), len(str(i)), False),
                                                  ValuePreview(str(i), len(str(i)), False), 1)
                                     for i in range(64)), histogram_status='complete')
    calls = []

    def calculate(*args, **kwargs):
        assert current_thread() is not main_thread()
        calls.append(kwargs)
        return result

    monkeypatch.setattr(profile_ui, 'profile_csv_column', calculate)
    window.set_column_types((('value', 'number', False),))
    before = window.path.read_bytes(), window.history_pos, window.model.edits.descriptor()
    window.show_column_profile('value')
    settle(window)
    profile = window.column_profile
    dock = profile.dock
    assert not dock.isFloating() and dock.allowedAreas() & Qt.DockWidgetArea.RightDockWidgetArea
    assert calls[0]['kind'] == 'number' and not calls[0]['nullable']
    assert 'Exact' in dock.scope.text() and 'entire' in dock.scope.text()
    assert 'Validation errors 3' in dock.summary.text() and 'not additive' in dock.explanation.text()
    assert '≈ 0.333; 38 significant digits, half-even' in dock.metrics.text()
    assert [dock.top.item(row, 0).text() for row in range(3)] == ['NULL', '""', 'NULL (text)']
    assert 'truncated; 5,000 characters' in dock.top.item(3, 0).text()
    assert dock.histogram.rowCount() == 64 and 'duplicate groups' in dock.histogram_note.text()
    assert dock.top.editTriggers() == dock.top.EditTrigger.NoEditTriggers
    assert (window.path.read_bytes(), window.history_pos, window.model.edits.descriptor()) == before
    empty = replace(result, total=NumericMetric(None, 'unavailable', 'digit budget'),
                    average=NumericMetric(None, 'empty'), histogram=(), histogram_status='empty')
    dock.display(empty)
    assert 'unavailable (digit budget)' in dock.metrics.text()
    assert 'no valid values' in dock.metrics.text() and 'No valid' in dock.histogram_note.text()


def test_header_main_pinned_and_current_action_choose_logical_name(window, monkeypatch):
    monkeypatch.setattr(profile_ui, 'profile_csv_column', lambda *args, **kwargs: summary(args[3]))
    window.selection = replace(window.selection, pinned_columns=('value',))
    window.table.set_pins(('value',))
    selected = []

    class Menu(QMenu):
        def exec(self, *_):
            action = next(action for action in self.actions() if action.text() == 'Column Profile…')
            selected.append(action.isEnabled())
            return action

    monkeypatch.setattr(ui, 'QMenu', Menu)
    for table in (window.table, window.table.pinned):
        header = table.horizontalHeader()
        point = QPoint(header.sectionViewportPosition(1) + 5, 5)
        window.column_layout_menu(point, header)
        settle(window)
        assert window.column_profile.column == 'value'
    window.table.setCurrentIndex(window.model.index(0, 0))
    window.profile_action.trigger()
    settle(window)
    assert window.column_profile.column == 'id' and selected == [True, True]


def test_cache_is_bounded_and_sort_scroll_layout_reuse_distribution(window, monkeypatch):
    calls = []

    def calculate(*args, **kwargs):
        calls.append(args[3])
        return summary(args[3])

    monkeypatch.setattr(profile_ui, 'profile_csv_column', calculate)
    for column in ('value', 'id', 'bucket'):
        window.show_column_profile(column)
        settle(window)
    profile = window.column_profile
    assert len(profile.cache) == 2 and profile.cache_bytes <= profile_ui.CACHE_BYTES
    window.load_view(window.path, Selection(sort_column='id', descending=True,
                                            visible_columns=('bucket', 'id'),
                                            pinned_columns=('bucket',)))
    settle(window)
    window.load_page(400, target_row=400)
    settle(window)
    window.show_column_profile('bucket')
    settle(window)
    assert calls == ['value', 'id', 'bucket'] and '(cached)' in profile.dock.status.text()
    window.show_column_profile('value')
    settle(window)
    assert calls[-1] == 'value' and len(calls) == 4
    monkeypatch.setattr(profile_ui, 'CACHE_BYTES', 1)
    profile.invalidate(clear_cache=True)
    window.show_column_profile('value')
    settle(window)
    assert profile.result is not None and not profile.cache and profile.cache_bytes == 0


def test_cache_key_tracks_rules_store_and_divergent_history(window, monkeypatch):
    def calculate(path, selection, edits, column, **kwargs):
        return summary(column, text=edits.get((0, 1), 'original'),
                       kind=kwargs['kind'], nullable=kwargs['nullable'])

    monkeypatch.setattr(profile_ui, 'profile_csv_column', calculate)
    profile = window.column_profile
    window.show_column_profile('value')
    settle(window)
    assert profile.result.top[0].value.text == 'original'
    window.edit_batch({(0, 1): 'first'})
    settle(window)
    assert profile.result is None
    window.show_column_profile('value')
    settle(window)
    assert profile.result.top[0].value.text == 'first'
    window.move_history(-1)
    settle(window)
    window.edit_batch({(0, 1): 'different'})
    settle(window)
    assert window.history_pos == 1
    window.show_column_profile('value')
    settle(window)
    assert profile.result.top[0].value.text == 'different'
    window.set_column_types((('value', 'integer', False),))
    assert profile.result is None and 'integer' in profile.dock.rule.text()
    window.show_column_profile('value')
    settle(window)
    assert profile.result.kind == 'integer' and not profile.result.nullable
    old_key = profile.current_key('value')
    old = window.model.edits
    window.model.edits = type(old)().updated(old.items(), cancel=Cancellation())
    assert profile.current_key('value') != old_key


@pytest.mark.parametrize('action', ['stop', 'global', 'dock-close', 'document-close'])
def test_active_cancel_late_success_is_not_cached_or_published(window, monkeypatch, action):
    entered, release = Event(), Event()

    def calculate(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return summary(args[3])

    monkeypatch.setattr(profile_ui, 'profile_csv_column', calculate)
    profile = window.column_profile
    window.show_column_profile('value')
    assert entered.wait(5)
    token, future = window.profile_job
    assert profile.dock.stop.isEnabled() and window.cancel_button.isEnabled()
    try:
        if action == 'stop':
            profile.dock.stop.click()
        elif action == 'global':
            window.cancel_operations()
        elif action == 'dock-close':
            profile.dock.close()
        else:
            window.close()
        assert token.cancelled and window.profile_job is None
    finally:
        release.set()
    with pytest.raises(CancelledError):
        future.result(timeout=10)
    window.collect_reads()
    assert profile.result is None and not profile.cache
    if action != 'document-close':
        assert 'Cancelled' in profile.dock.status.text() and profile.dock.refresh.isEnabled()
        window.load_page(200, target_row=200)
        settle(window)
        assert window.profile_job is None and profile.result is None


@pytest.mark.parametrize('late_error', [False, True])
def test_changed_column_discards_late_success_and_error(window, monkeypatch, late_error):
    entered, release = Event(), Event()

    def calculate(*args, **kwargs):
        if args[3] == 'value':
            entered.set()
            assert release.wait(10)
            if late_error:
                raise OSError('obsolete profile failure')
        return summary(args[3])

    monkeypatch.setattr(profile_ui, 'profile_csv_column', calculate)
    profile = window.column_profile
    window.show_column_profile('value')
    assert entered.wait(5)
    old_future = window.profile_job[1]
    try:
        window.show_column_profile('id')
        settle(window)
        assert profile.result.column == 'id'
    finally:
        release.set()
    with pytest.raises(OSError if late_error else CancelledError):
        old_future.result(timeout=10)
    window.collect_reads()
    assert profile.result.column == 'id' and 'Complete' in profile.dock.status.text()
    assert all(key[-3] != 'value' for key in profile.cache)


def test_queued_cancel_uses_shared_executor_and_other_tab_keeps_working(environment, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(profile_ui, 'profile_csv_column', lambda *args, **kwargs: calls.append(args))
    source = tmp_path / 'tabs.csv'
    source.write_text('value\na\nb\n')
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
    try:
        first.show_column_profile('value')
        token, future = first.profile_job
        assert not future.running() and 'Queued' in first.column_profile.dock.status.text()
        workspace.tabs.setCurrentWidget(second)
        second.edit_batch({(0, 0): 'changed'})
        assert second.model.edits[0, 0] == 'changed'
        assert first.profile_job is not None
        first.column_profile.stop()
        assert token.cancelled and future.cancelled() and first.profile_job is None
    finally:
        release.set()
        blocking.result(timeout=10)
        workspace.close()
        workspace.heavy_executor.shutdown(wait=True)
        for document in (first, second):
            document.executor.shutdown(wait=True)
        workspace.deleteLater()
    assert not calls


def test_real_full_view_profile_includes_unloaded_edits_own_filter_and_history(window, monkeypatch):
    from csv_workbench.column_profile import profile_csv_column

    calls = []

    def background_only(*args, **kwargs):
        assert current_thread() is not main_thread()
        calls.append(args[1])
        return profile_csv_column(*args, **kwargs)

    monkeypatch.setattr(profile_ui, 'profile_csv_column', background_only)
    assert window.model.rowCount() < 1199
    before = window.path.read_bytes()
    window.edit_batch({(1199, 1): '4', (1197, 1): '2', (5, DELETED_COLUMN): None,
                       (NEW_ROW, 1): None, (NEW_ROW, 2): 'keep',
                       (NEW_ROW + 1, 1): '2', (NEW_ROW + 1, 2): 'keep',
                       (NEW_ROW + 2, 1): '2', (NEW_ROW + 2, 2): 'hide'})
    settle(window)
    selection = Selection(filters=(('bucket', 'keep'),),
                          value_filters=(('value', ('2', None, '', 'bad')),),
                          visible_columns=('id', 'value'), pinned_columns=('value',),
                          sort_column='id', descending=True,
                          column_types=(('value', 'integer', False),),
                          sort_types=(('value', 'text'),))
    window.load_view(window.path, selection)
    settle(window)
    history = window.history_pos, window.model.edits.descriptor()
    window.show_column_profile('value')
    settle(window)
    result = window.column_profile.result
    assert result.rows == 204 and result.valid == 200
    assert (result.nulls, result.empty, result.raw_distinct, result.invalid,
            result.nonempty_invalid) == (2, 1, 3, 4, 1)
    assert [(entry.value.text, entry.frequency) for entry in result.top] == [
        ('2', 200), (None, 2), ('', 1), ('bad', 1)]
    assert result.total.value == '400' and result.average.value == '2'
    assert sum(bin.count for bin in result.histogram) == 200
    assert len(result.histogram) == 1 and result.kind == 'integer'
    assert calls[0].value_filters == selection.value_filters
    assert (window.history_pos, window.model.edits.descriptor()) == history
    assert window.path.read_bytes() == before
    window.move_history(-1)
    settle(window)
    assert window.column_profile.result is None
    window.show_column_profile('value')
    settle(window)
    assert window.column_profile.result.rows == 203
    assert window.column_profile.result.invalid == 3
    window.move_history(1)
    settle(window)
    window.show_column_profile('value')
    settle(window)
    assert window.column_profile.result == result


def test_real_empty_view_and_save_preserve_effective_profile(window):
    window.load_view(window.path, Selection(filters=(('id', 'does-not-exist'),),
                                            column_types=(('value', 'number', False),)))
    settle(window)
    assert not window.model.rowCount() and window.profile_action.isEnabled()
    window.show_column_profile('value')
    settle(window)
    result = window.column_profile.result
    assert result.rows == result.invalid == 0 and not result.top and not result.histogram
    assert result.total.status == result.average.status == 'empty'
    assert 'no valid values' in window.column_profile.dock.metrics.text()
    window.load_view(window.path, Selection())
    settle(window)
    window.edit_batch({(1199, 1): 'changed'})
    settle(window)
    window.show_column_profile('value')
    settle(window)
    before = window.column_profile.result
    old_key = window.column_profile.accepted_key
    window.save_document()
    assert window.column_profile.result is None
    settle(window)
    window.show_column_profile('value')
    settle(window)
    assert window.column_profile.result == before
    assert window.column_profile.accepted_key != old_key


@pytest.mark.parametrize('change', ['source', 'filter', 'rule', 'reload'])
def test_mutation_invalidates_active_work_and_late_errors(window, monkeypatch, change):
    entered, release = Event(), Event()

    def calculate(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        raise OSError('obsolete calculation error')

    monkeypatch.setattr(profile_ui, 'profile_csv_column', calculate)
    profile = window.column_profile
    window.show_column_profile('value')
    assert entered.wait(5)
    token, future = window.profile_job
    try:
        if change == 'source':
            with window.path.open('a') as file:
                file.write('1204,new,keep\n')
            window.check_external_change()
            assert 'source CSV changed' in profile.dock.status.text()
        elif change == 'filter':
            window.load_view(window.path, Selection(filters=(('bucket', 'keep'),)))
        elif change == 'rule':
            window.set_column_types((('value', 'date', False),))
        else:
            window.load_view(window.path, window.selection, reloading=True)
        assert token.cancelled and window.profile_job is None and not profile.cache
    finally:
        release.set()
    with pytest.raises(OSError, match='obsolete'):
        future.result(timeout=10)
    settle(window)
    assert profile.result is None and 'obsolete' not in profile.dock.status.text()
    assert not profile.dock.stop.isEnabled()


def test_unique_view_disables_profile_and_return_requires_explicit_refresh(window, monkeypatch):
    calls = []

    def calculate(*args, **kwargs):
        calls.append(args[3])
        return summary(args[3])

    monkeypatch.setattr(profile_ui, 'profile_csv_column', calculate)
    window.show_column_profile('value')
    settle(window)
    window.load_view(window.path, window.selection, distinct='value')
    settle(window)
    assert not window.profile_action.isEnabled() and window.column_profile.result is None
    assert not window.column_profile.dock.refresh.isEnabled()
    window.show_column_profile('value')
    assert window.profile_job is None and len(calls) == 1
    window.load_view(window.path, window.selection)
    settle(window)
    assert window.profile_action.isEnabled() and window.column_profile.result is None
    assert window.profile_job is None and len(calls) == 1
    window.column_profile.dock.refresh.click()
    settle(window)
    assert window.column_profile.result is not None and len(calls) == 1


def test_long_exact_metric_is_explicit_bounded_preview(window, monkeypatch):
    metric = NumericMetric('9' * 16448, 'exact')
    result = replace(summary(), total=metric)
    monkeypatch.setattr(profile_ui, 'profile_csv_column', lambda *args, **kwargs: result)
    window.show_column_profile('value')
    settle(window)
    text = window.column_profile.dock.metrics.text()
    assert 'truncated; 16,448 characters' in text and len(text) < 1200
    assert '≈' not in text and window.column_profile.result.total == metric
    assert window.column_profile.dock.minimumSizeHint().height() < 600


def test_real_worker_active_cancel_cleans_up_and_refresh_retries(window, monkeypatch):
    from csv_workbench import column_profile

    entered, release = Event(), Event()
    original = column_profile._FrequencyWriter.add
    writer_paths = []

    def block_first(writer, value):
        if not entered.is_set():
            writer_paths.append(writer.db.execute('PRAGMA database_list').fetchone()[2])
            entered.set()
            assert release.wait(10)
        return original(writer, value)

    monkeypatch.setattr(column_profile._FrequencyWriter, 'add', block_first)
    window.show_column_profile('value')
    assert entered.wait(5)
    future = window.profile_job[1]
    try:
        window.column_profile.stop()
    finally:
        release.set()
    with pytest.raises(CancelledError):
        future.result(timeout=10)
    from pathlib import Path

    assert writer_paths and all(not Path(path).exists() for path in writer_paths)
    assert window.column_profile.result is None and not window.column_profile.cache
    window.column_profile.dock.refresh.click()
    settle(window)
    assert window.column_profile.result.rows == 1204
    assert 'Complete' in window.column_profile.dock.status.text()


def test_real_high_cardinality_top_previews_stay_bounded(window):
    from csv_workbench.core import write_csv_records

    values = [f'value-{index:04}' for index in range(1000)] + ['Ω' * 3000] * 3
    source = window.path.with_name('long-values.csv')
    write_csv_records(['value'], [(value,) for value in values], source,
                      window.csv_format, Cancellation())
    window.load_view(source, Selection(), new_file=True)
    settle(window)
    window.show_column_profile('value')
    settle(window)
    profile = window.column_profile
    assert profile.result.rows == 1003 and profile.result.raw_distinct == 1001
    assert profile.dock.top.rowCount() == len(profile.result.top) == 20
    assert profile.result.top[0].value.text == 'Ω' * 1024
    assert profile.dock.top.item(0, 0).text().endswith('[truncated; 3,000 characters]')
    assert profile.cache_bytes < 512 * 1024 and profile.dock.histogram.rowCount() == 0


def test_cache_admission_stops_before_traversing_high_cardinality_filter(window, monkeypatch):
    visited = []

    class Values(tuple):
        def __iter__(self):
            for item in super().__iter__():
                visited.append(True)
                yield item

        def __repr__(self):
            raise AssertionError('Cache admission must not render the entire filter')

    monkeypatch.setattr(profile_ui, 'profile_csv_column', lambda *args, **kwargs: summary(args[3]))
    window.show_column_profile('value')
    settle(window)
    profile = window.column_profile
    assert len(profile.cache) == 1
    profile.invalidate(clear_cache=True)
    values = Values(('x',) * 100_000)
    key = (*profile.current_key('value'), values)
    profile.publish(key, summary())
    assert profile.result is not None and 'Complete' in profile.dock.status.text()
    assert 0 < len(visited) < 10_000 and not profile.cache and profile.cache_bytes == 0


def test_cache_admission_uses_bounded_utf8_chunks_and_depth():
    encoded = []

    class Text(str):
        def __repr__(self):
            raise AssertionError('A full string repr must not be materialized')

        def __getitem__(self, key):
            return Text(super().__getitem__(key))

        def encode(self, *args, **kwargs):
            assert len(self) <= profile_ui.CACHE_CHUNK
            encoded.append(len(self))
            return super().encode(*args, **kwargs)

    text = Text('Ω' * 2**20)
    assert profile_ui.cache_size((text,), 4096) == 4097
    assert 0 < len(encoded) <= 2
    assert profile_ui.cache_size(('normal', 1, None, NumericMetric('2', 'exact')), 4096) < 4096
    nested = ()
    for _ in range(profile_ui.CACHE_DEPTH + 1):
        nested = (nested,)
    assert profile_ui.cache_size(nested, profile_ui.CACHE_BYTES) == profile_ui.CACHE_BYTES + 1

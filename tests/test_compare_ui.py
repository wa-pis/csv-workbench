import csv
import gc
import weakref
from concurrent.futures import CancelledError
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, current_thread, main_thread

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from csv_workbench import compare_ui, ui
from csv_workbench.compare_ui import ComparisonDialog
from csv_workbench.core import CsvFormat, Selection
from csv_workbench.ui import MainWindow, WorkspaceWindow


def settle(document):
    for _ in range(40):
        jobs = [job for job in document.jobs() if job]
        if not jobs:
            return
        for _, future in jobs:
            try:
                future.result(timeout=15)
            except (CancelledError, OSError, ValueError, RuntimeError):
                pass
        document.collect_reads()
    raise AssertionError('Comparison jobs did not settle')


@pytest.fixture
def environment(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['comparison-test', '-platform', 'offscreen'])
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
    before, after = tmp_path / 'before.csv', tmp_path / 'after.csv'
    for path, note in ((before, 'old'), (after, 'new')):
        with path.open('w', encoding='utf-8', newline='') as output:
            writer = csv.writer(output)
            writer.writerow(('id', 'note', 'ignored'))
            writer.writerows((f'{row:04}', note, 'same') for row in range(601))
    document = MainWindow()
    document.load_view(before, Selection(), new_file=True)
    settle(document)
    yield document, after
    document.close()
    document.executor.shutdown(wait=True)
    document.deleteLater()


def open_dialog(document, right, fmt=None):
    dialog = ComparisonDialog(document, right, fmt or CsvFormat())
    document.comparison_dialog = dialog
    dialog.finished.connect(lambda: document.finish_comparison_dialog(dialog))
    dialog.show()
    settle(document)
    return dialog


def run(document, right):
    dialog = open_dialog(document, right)
    dialog.compare_button.click()
    settle(document)
    assert dialog.result is not None, dialog.message.text()
    return dialog


def pick(fields, name):
    fields.setCurrentRow(next(i for i in range(fields.count())
                              if fields.item(i).data(Qt.ItemDataRole.UserRole) == name))


def pair(dialog, left, right, *, key=False):
    pick(dialog.left_fields, left)
    pick(dialog.right_fields, right)
    (dialog.add_key if key else dialog.add_value).click()


def test_schema_discovery_is_background_and_opening_does_not_compare(window, monkeypatch):
    document, right = window
    original = compare_ui.read_columns
    threads, comparisons = [], []

    def discover(*args, **kwargs):
        threads.append(current_thread())
        return original(*args, **kwargs)

    monkeypatch.setattr(compare_ui, 'read_columns', discover)
    monkeypatch.setattr(compare_ui.compare, 'compare_csv', lambda *a, **k: comparisons.append((a, k)))
    dialog = open_dialog(document, right)
    assert dialog.schemas == (['id', 'note', 'ignored'], ['id', 'note', 'ignored'])
    assert dialog.compare_button.isEnabled() and dialog.result is None and not comparisons
    assert threads and all(thread is not main_thread() for thread in threads)
    assert 'unsaved edits are ignored' in dialog.scope.text()
    assert 'NULL and empty strings differ' in dialog.scope.text()
    assert dialog.scope.textFormat() == Qt.TextFormat.PlainText
    assert document.history_pos == 0 and not document.model.edits


def test_explicit_composite_mapping_and_ignored_fields(window, tmp_path):
    document, _ = window
    before, after = tmp_path / 'mapped-before.csv', tmp_path / 'mapped-after.csv'
    before.write_text('a,b,old,drop\nA,1,old,ignore\nA,2,same,ignore\nB,1,NULL,ignore\n', encoding='utf-8')
    after.write_text('x,y,new,skip\nA,1,new,other\nA,2,same,other\nB,1,"",other\n', encoding='utf-8')
    document.load_view(before, Selection(), new_file=True)
    settle(document)
    dialog = open_dialog(document, after)
    assert not dialog.compare_button.isEnabled() and dialog.left_fields.count() == 4
    pair(dialog, 'a', 'x', key=True)
    assert not dialog.compare_button.isEnabled()
    pair(dialog, 'b', 'y', key=True)
    pair(dialog, 'old', 'new')
    assert not dialog.compare_button.isEnabled()  # Unmapped columns cannot disappear implicitly.
    pick(dialog.left_fields, 'drop')
    dialog.ignore_left.click()
    pick(dialog.right_fields, 'skip')
    dialog.ignore_right.click()
    assert dialog.compare_button.isEnabled()
    dialog.mappings.setCurrentRow(1)
    dialog.up.click()
    spec = dialog.spec()
    assert tuple((p.left, p.right) for p in spec.keys) == (('b', 'y'), ('a', 'x'))
    assert spec.ignored_left == ('drop',) and spec.ignored_right == ('skip',)
    dialog.compare_button.click()
    settle(document)
    assert dialog.result.key_count == 2 and dialog.result.total_rows == 2
    assert dialog.model.headers == ['Status', 'Key: b', 'Key: a', 'Before: old', 'After: new']
    assert dialog.model.rows == [('Changed', '1', 'A', 'old', 'new'),
                                  ('Changed', '1', 'B', 'NULL', '')]
    assert dialog.model.data(dialog.model.index(1, 4)) == '""'
    assert dialog.model.changes == (frozenset((3, 4)), frozenset((3, 4)))


def test_result_pages_navigation_raw_nulls_and_export_every_unloaded_difference(window, monkeypatch, tmp_path):
    document, right = window
    document.edit_batch({(0, 1): 'new'})
    document.load_view(document.path, Selection(filters=(('note', 'absent'),)))
    settle(document)
    assert document.model.rowCount() == 0
    dialog = run(document, right)
    assert dialog.result.total_rows == 601 and dialog.model.rowCount() == 200
    assert dialog.model.rows[0][:4] == ('Changed', '0000', 'old', 'new')
    assert not dialog.model.flags(dialog.model.index(0, 2)) & Qt.ItemFlag.ItemIsEditable
    assert dialog.model.data(dialog.model.index(0, 2), Qt.ItemDataRole.BackgroundRole) is not None
    assert dialog.model.data(dialog.model.index(0, 1), Qt.ItemDataRole.BackgroundRole) is None
    dialog.table.setCurrentIndex(dialog.model.index(199, 2))
    dialog.next_difference.click()
    settle(document)
    assert dialog.model.offset == 200 and dialog.table.currentIndex().row() == 0
    assert dialog.model.rows[0][1] == '0200'
    dialog.previous_difference.click()
    settle(document)
    assert dialog.model.offset == 0 and dialog.table.currentIndex().row() == 199
    dialog.next.click()
    settle(document)
    assert dialog.model.offset == 200 and dialog.previous.isEnabled()
    destination = tmp_path / 'all-differences.tsv'
    monkeypatch.setattr(document, 'configure_export_format', lambda: CsvFormat('\t', False, 'utf-8-sig', "'"))
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_: (str(destination), ''))
    dialog.export_button.click()
    settle(document)
    with destination.open(encoding='utf-8-sig', newline='') as source:
        rows = list(csv.reader(source, delimiter='\t', quotechar="'"))
    assert len(rows) == 601 and rows[0][:4] == ['Changed', '0000', 'old', 'new']
    assert rows[-1][:4] == ['Changed', '0600', 'old', 'new']
    assert '601 differences' in dialog.message.text() and document.write_destination is None
    assert document.model.rowCount() == 0 and document.model.edits[(0, 1)] == 'new'


def test_accepted_snapshot_still_pages_and_exports_after_source_change(window, monkeypatch, tmp_path):
    document, right = window
    dialog = run(document, right)
    right.write_text('id,note,ignored\nreplacement,other,same\n', encoding='utf-8')
    document.path.write_text('id,note,ignored\nreplacement,changed,same\n', encoding='utf-8')
    dialog.next.click()
    settle(document)
    assert dialog.model.rows[0][1] == '0200'
    destination = tmp_path / 'snapshot.csv'
    monkeypatch.setattr(document, 'configure_export_format', lambda: CsvFormat())
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_: (str(destination), ''))
    dialog.export()
    settle(document)
    with destination.open(encoding='utf-8', newline='') as source:
        rows = list(csv.DictReader(source))
    assert len(rows) == 601 and rows[0]['Key'] == '0000'


def test_accepted_comparison_does_not_pin_the_documents_old_undo_baseline(window, tmp_path):
    document, right = window
    document.source_snapshot = TemporaryDirectory(dir=tmp_path, prefix='old-undo-baseline-')
    baseline = Path(document.source_snapshot.name) / 'source.csv'
    baseline.write_text('id,note,ignored\nundo-only,obsolete,same\n', encoding='utf-8')
    lease = weakref.ref(document.source_snapshot)
    dialog = run(document, right)
    assert dialog.result.total_rows == 601 and dialog.context is None
    document.source_snapshot = None
    gc.collect()
    assert lease() is None and not baseline.exists()
    dialog.discover()  # An accepted immutable result cannot restart metadata discovery.
    assert dialog.job is None
    dialog.next.click()
    settle(document)
    assert dialog.model.rows[0][1] == '0200'


@pytest.mark.parametrize('change', ['source', 'format', 'save'])
def test_configured_context_changes_block_comparison(window, change):
    document, right = window
    dialog = open_dialog(document, right)
    if change == 'source':
        with right.open('a', encoding='utf-8') as output:
            output.write('9999,late,same\n')
    elif change == 'format':
        document.csv_format = CsvFormat(';')
    else:
        document.clean_pos += 1
    dialog.start_comparison()
    assert dialog.job is None and dialog.result is None and 'changed' in dialog.message.text()


def test_command_rejects_context_changed_inside_format_dialog(window, monkeypatch, environment):
    document, right = window
    _, messages = environment
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *_: (str(right), ''))

    def configure(_path):
        document.csv_format = CsvFormat(';')
        return CsvFormat()

    monkeypatch.setattr(document, 'configure_format', configure)
    document.compare_saved_csv()
    assert document.comparison_dialog is None and document.compare_job is None
    assert messages and 'changed' in messages[-1]


@pytest.mark.parametrize('action', ['stop', 'global', 'close', 'document'])
def test_late_comparison_cancellation_closes_owned_result_even_with_retained_future(
        window, monkeypatch, action):
    document, right = window
    dialog = open_dialog(document, right)
    calculate = compare_ui.compare.compare_csv
    started, release, closed = Event(), Event(), Event()
    stores = []

    def delayed(*args, **kwargs):
        value = calculate(*args, **kwargs)
        result = value[0]
        stores.append(result.path)
        close = result.close

        def cleanup():
            close()
            closed.set()

        monkeypatch.setattr(result, 'close', cleanup)
        started.set()
        assert release.wait(10)
        return value

    monkeypatch.setattr(compare_ui.compare, 'compare_csv', delayed)
    dialog.start_comparison()
    future = dialog.job[1]
    try:
        assert started.wait(10) and stores[0].exists()
        if action == 'stop':
            dialog.stop()
        elif action == 'global':
            document.cancel_operations()
        elif action == 'close':
            dialog.reject()
        else:
            document.close()
        release.set()
        with pytest.raises(CancelledError):
            future.result(timeout=15)
        settle(document)
        assert closed.wait(5) and not stores[0].exists() and dialog.result is None
    finally:
        release.set()


@pytest.mark.parametrize('operation', ['page', 'export'])
@pytest.mark.parametrize('stop_first', [False, True])
def test_closed_result_waits_for_current_and_cancelled_readers_before_cleanup(
        window, monkeypatch, tmp_path, operation, stop_first):
    document, right = window
    dialog = run(document, right)
    result = dialog.result
    started, release, closed = Event(), Event(), Event()
    method = result.page if operation == 'page' else compare_ui.compare.export_comparison
    close, path = result.close, result.path

    def delayed(*args, **kwargs):
        started.set()
        assert release.wait(10)
        assert path.exists() and not closed.is_set(), 'Comparison closed while its worker was reading'
        return method(*args, **kwargs)

    def cleanup():
        close()
        closed.set()

    monkeypatch.setattr(result, 'close', cleanup)
    destination = tmp_path / 'cancelled-export.csv'
    if operation == 'page':
        monkeypatch.setattr(result, 'page', delayed)
        dialog.next.click()
    else:
        monkeypatch.setattr(compare_ui.compare, 'export_comparison', delayed)
        monkeypatch.setattr(document, 'configure_export_format', lambda: CsvFormat())
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_: (str(destination), ''))
        dialog.export()
    future = dialog.job[1]
    try:
        assert started.wait(10)
        if stop_first:
            dialog.stop()
        dialog.reject()
        assert path.exists() and not closed.is_set()
        if operation == 'export':
            assert document.write_destination == destination
        release.set()
        with pytest.raises(CancelledError):
            future.result(timeout=15)
        assert closed.wait(5) and not path.exists()
        assert document.write_destination is None and not destination.exists()
    finally:
        release.set()


@pytest.mark.parametrize('phase', ['schema', 'compare'])
@pytest.mark.parametrize('late_error', [False, True])
def test_stale_success_does_not_publish_or_show_obsolete_backend_error(
        window, monkeypatch, phase, late_error):
    document, right = window
    started, release = Event(), Event()
    dialog = None
    if phase == 'schema':
        read = compare_ui.read_columns

        def delayed(*args, **kwargs):
            started.set()
            assert release.wait(10)
            if late_error:
                raise OSError('obsolete schema error')
            return read(*args, **kwargs)

        monkeypatch.setattr(compare_ui, 'read_columns', delayed)
        dialog = ComparisonDialog(document, right, CsvFormat())
        document.comparison_dialog = dialog
        dialog.finished.connect(lambda: document.finish_comparison_dialog(dialog))
    else:
        dialog = open_dialog(document, right)
        calculate = compare_ui.compare.compare_csv

        def delayed(*args, **kwargs):
            if late_error:
                started.set()
                assert release.wait(10)
                raise OSError('obsolete comparison error')
            value = calculate(*args, **kwargs)
            started.set()
            assert release.wait(10)
            return value

        monkeypatch.setattr(compare_ui.compare, 'compare_csv', delayed)
        dialog.start_comparison()
    try:
        assert started.wait(10)
        document.clean_pos += 1
        release.set()
        settle(document)
        assert dialog.result is None and 'changed' in dialog.message.text()
        assert 'obsolete' not in dialog.message.text()
    finally:
        release.set()


def test_queued_schema_cancellation_and_inactive_completion_do_not_steal_focus(
        environment, tmp_path, monkeypatch):
    app, _ = environment
    workspace = WorkspaceWindow()
    first = workspace.tabs.widget(0)
    second = workspace.add_document_tab()
    source, right = tmp_path / 'left.csv', tmp_path / 'right.csv'
    source.write_text('id,note\n1,old\n', encoding='utf-8')
    right.write_text('id,note\n1,new\n', encoding='utf-8')
    for document in (first, second):
        document.load_view(source, Selection(), new_file=True)
        settle(document)
    workspace.show()
    workspace.tabs.setCurrentWidget(first)
    started, release = Event(), Event()

    def block():
        started.set()
        assert release.wait(10)

    blocker = workspace.heavy_executor.submit(block)
    try:
        assert started.wait(10)
        dialog = ComparisonDialog(first, right, CsvFormat())
        first.comparison_dialog = dialog
        dialog.finished.connect(lambda: first.finish_comparison_dialog(dialog))
        token, future = dialog.job
        assert not future.running() and 'Queued' in dialog.message.text()
        first.cancel_operations()
        assert token.cancelled and future.cancelled()
        release.set()
        blocker.result(timeout=15)
        dialog.discover()
        settle(first)
        calculate = compare_ui.compare.compare_csv
        begin, finish = Event(), Event()

        def delayed(*args, **kwargs):
            value = calculate(*args, **kwargs)
            begin.set()
            assert finish.wait(10)
            return value

        monkeypatch.setattr(compare_ui.compare, 'compare_csv', delayed)
        dialog.start_comparison()
        assert begin.wait(10)
        workspace.tabs.setCurrentWidget(second)
        second.table.setCurrentIndex(second.model.index(0, 1))
        second.table.setFocus()
        app.processEvents()
        focus = QApplication.focusWidget()
        finish.set()
        settle(first)
        assert dialog.result is not None and workspace.tabs.currentWidget() is second
        assert QApplication.focusWidget() is focus and not dialog.export_button.isEnabled()
    finally:
        release.set()
        if 'finish' in locals():
            finish.set()
        blocker.result(timeout=15)
        workspace.close()
        workspace.heavy_executor.shutdown(wait=True)
        for document in (first, second):
            document.executor.shutdown(wait=True)
            document.deleteLater()
        workspace.deleteLater()


def test_wide_mapping_lists_are_bounded_and_searchable_without_losing_coverage(window, tmp_path):
    document, _ = window
    before, after = tmp_path / 'wide-before.csv', tmp_path / 'wide-after.csv'
    names = [f'field-{i}' for i in range(4001)]
    for path in (before, after):
        path.write_text(','.join(names) + '\n', encoding='utf-8')
    document.load_view(before, Selection(), new_file=True)
    settle(document)
    dialog = open_dialog(document, after)
    assert len(dialog.entries()) == 4001 and dialog.mappings.count() == 100
    assert len(dialog.spec().columns) == 4000 and dialog.compare_button.isEnabled()
    dialog.mapping_picker.next.click()
    assert dialog.mapping_picker.offset == 100 and dialog.mappings.count() == 100
    dialog.mapping_picker.search.setText('field-4000')
    assert dialog.mappings.count() == 1 and dialog.mapping_picker.offset == 0
    dialog.remove.click()
    assert len(dialog.entries()) == 4000 and not dialog.compare_button.isEnabled()
    assert dialog.left_fields.count() == dialog.right_fields.count() == 1
    pair(dialog, 'field-4000', 'field-4000')
    assert dialog.compare_button.isEnabled() and len(dialog.spec().columns) == 4000
    assert dialog.mappings.count() == 1  # Filtered display, complete specification.


def test_null_empty_and_unicode_differences_remain_visible_as_raw_values(window, tmp_path):
    document, _ = window
    before, after = tmp_path / 'null-before.csv', tmp_path / 'null-after.csv'
    before.write_text('id,note\n1,\n2,""\n3,ß\n', encoding='utf-8')
    after.write_text('id,note\n1,""\n2,\n3,SS\n', encoding='utf-8')
    document.load_view(before, Selection(), new_file=True)
    settle(document)
    dialog = run(document, after)
    assert dialog.model.rows == [('Changed', '1', None, ''), ('Changed', '2', '', None),
                                  ('Changed', '3', 'ß', 'SS')]
    assert dialog.model.data(dialog.model.index(0, 2)) == 'NULL'
    assert dialog.model.data(dialog.model.index(0, 3)) == '""'
    assert dialog.model.data(dialog.model.index(1, 2)) == '""'
    assert dialog.model.data(dialog.model.index(1, 3)) == 'NULL'
    assert dialog.model.data(dialog.model.index(2, 2)) == 'ß'


def test_close_waits_for_multiple_cancelled_result_readers_in_any_completion_order(window, monkeypatch):
    document, right = window
    dialog = run(document, right)
    result = dialog.result
    read, close, path = result.page, result.close, result.path
    started = {200: Event(), 400: Event()}
    release = {200: Event(), 400: Event()}
    closed = Event()

    def delayed(offset, *args, **kwargs):
        started[offset].set()
        assert release[offset].wait(10)
        assert path.exists() and not closed.is_set()
        return read(offset, *args, **kwargs)

    def cleanup():
        close()
        closed.set()

    monkeypatch.setattr(result, 'page', delayed)
    monkeypatch.setattr(result, 'close', cleanup)
    dialog.load_page(200)
    first = dialog.job[1]
    try:
        assert started[200].wait(10)
        dialog.stop()
        dialog.load_page(400)
        second = dialog.job[1]
        assert started[400].wait(10)
        dialog.reject()
        release[400].set()
        with pytest.raises(CancelledError):
            second.result(timeout=15)
        assert path.exists() and not closed.is_set()
        release[200].set()
        with pytest.raises(CancelledError):
            first.result(timeout=15)
        assert closed.wait(5) and not path.exists()
    finally:
        for event in release.values():
            event.set()

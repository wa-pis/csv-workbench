import csv
from concurrent.futures import CancelledError
from dataclasses import asdict, replace
from threading import Event, get_ident

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox

from csv_workbench import core, ui
from csv_workbench.column_bindings import column_dependencies, schema_selection
from csv_workbench.core import Selection
from csv_workbench.recovery import read_checkpoint
from csv_workbench.ui import MainWindow, WorkspaceWindow


def settle(document):
    for _ in range(25):
        jobs = [job for job in document.jobs() if job]
        if not jobs:
            return
        for _, future in jobs:
            try:
                future.result(timeout=15)
            except CancelledError:
                pass
        document.collect_reads()
    raise AssertionError('Document jobs did not settle')


@pytest.fixture
def grid(tmp_path, monkeypatch, request):
    app = QApplication.instance() or QApplication(['schema-ui-test', '-platform', 'offscreen'])
    monkeypatch.setattr(ui, 'QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat,
    ))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Yes)
    warnings = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: warnings.append(args))
    monkeypatch.setattr(QMessageBox, 'critical', lambda *args: warnings.append(args))
    if getattr(request, 'param', False):
        monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 2)
        monkeypatch.setattr(ui, 'WIDE_CSV_COLUMNS', 2)
    workspace = WorkspaceWindow()
    workspace.resize(700, 420)
    workspace.show()
    workspace.activateWindow()
    document = workspace.tabs.currentWidget()
    document.schema_test_warnings = warnings
    path = tmp_path / 'columns.csv'
    path.write_text('id,bucket,value,note\n' + ''.join(
        f'{row:05},{"keep" if row % 2 == 0 else "other"},value{row},note{row}\n'
        for row in range(2601)
    ), encoding='utf-8')
    document.load_view(path, Selection(), new_file=True)
    settle(document)
    document.table.setCurrentIndex(document.model.index(0, 0))
    document.table.setFocus()
    document.source_poll.stop()
    app.processEvents()
    yield document
    documents = workspace.documents()
    for item in documents:
        if item.recovery_future:
            item.recovery_future.result(timeout=15)
    workspace.close()
    workspace.heavy_executor.shutdown(wait=True)
    for item in documents:
        item.executor.shutdown(wait=True)
    workspace.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def edit_unloaded(document, name, value):
    document.go_to_row(2201, column=document.model.headers.index(name))
    settle(document)
    current = document.table.currentIndex()
    assert document.model.cell_key(current)[0] == 2200
    assert document.model.setData(current, value)
    settle(document)


def change(document, operation, **kwargs):
    before = document.history_pos
    document.change_document_column(operation, **kwargs)
    assert document.view_job is not None
    settle(document)
    assert document.history_pos == before + 1
    assert not document.schema_test_warnings


@pytest.mark.parametrize('grid', [False, True], indirect=True, ids=['narrow', 'wide'])
def test_schema_chain_saves_complete_document_and_undo_survives_save(grid):
    edit_unloaded(grid, 'value', 'deep fix')
    change(grid, 'rename', column='value', name='renamed')
    change(grid, 'duplicate', column='renamed', name='copy')
    edit_unloaded(grid, 'renamed', 'later original')
    change(grid, 'delete', column='id')
    change(grid, 'add', name='extra')
    assert grid.source_headers == ['bucket', 'renamed', 'note', 'copy', 'extra']
    grid.load_view(grid.path, Selection(filters=(('bucket', 'keep'),), sort_column='renamed',
                                        visible_columns=('renamed',), pinned_columns=('copy',),
                                        column_order=('copy', 'note', 'renamed', 'bucket', 'extra')))
    settle(grid)
    grid.save_document()
    settle(grid)
    with grid.path.open(newline='') as source:
        rows = list(csv.reader(source))
    assert rows[0] == ['bucket', 'renamed', 'note', 'copy', 'extra']
    assert len(rows) == 2602
    assert rows[2201] == ['keep', 'later original', 'note2200', 'deep fix', '']
    assert rows[2202] == ['other', 'value2201', 'note2201', 'value2201', '']
    assert not grid.dirty and grid.source_snapshot is not None
    saved_position = grid.history_pos
    grid.move_history(-1)
    settle(grid)
    assert grid.source_headers == ['bucket', 'renamed', 'note', 'copy']
    assert grid.dirty and grid.history_pos == saved_position - 1
    grid.move_history(-1)
    settle(grid)
    assert grid.source_headers == ['id', 'bucket', 'renamed', 'note', 'copy']
    grid.move_history(-1)
    settle(grid)
    assert grid.model.edits[(2200, 2)] == grid.model.edits[(2200, 4)] == 'deep fix'
    for _ in range(3):
        grid.move_history(1)
        settle(grid)
    assert grid.source_headers == ['bucket', 'renamed', 'note', 'copy', 'extra']
    assert grid.model.edits[(2200, 1)] == 'later original'
    assert grid.model.edits[(2200, 3)] == 'deep fix'
    assert not grid.dirty and grid.history_pos == saved_position
    assert not grid.schema_test_warnings


@pytest.mark.parametrize('grid', [False, True], indirect=True, ids=['narrow', 'wide'])
def test_schema_crash_checkpoint_restores_history_after_save_and_undo(grid, tmp_path, monkeypatch):
    edit_unloaded(grid, 'value', 'recover deep edit')
    change(grid, 'rename', column='value', name='renamed')
    change(grid, 'duplicate', column='renamed', name='copy')
    change(grid, 'delete', column='id')
    grid.save_document()
    settle(grid)
    grid.move_history(-1)
    settle(grid)
    grid.checkpoint_recovery()
    grid.recovery_future.result(timeout=15)
    state = read_checkpoint(grid.recovery_journal.directory)
    assert state.edits.schema.headers == ['id', 'bucket', 'renamed', 'note', 'copy']
    assert state.saved.schema.headers == ['bucket', 'renamed', 'note', 'copy']
    restored = grid.workspace.add_document_tab()
    restored.load_view(grid.path, state.selection, new_file=True, fmt=state.fmt, recovery=state)
    settle(restored)
    assert restored.dirty and restored.history_pos == grid.history_pos
    assert restored.source_headers == ['id', 'bucket', 'renamed', 'note', 'copy']
    assert restored.model.edits[(2200, 2)] == restored.model.edits[(2200, 4)] == 'recover deep edit'
    restored.move_history(1)
    settle(restored)
    assert not restored.dirty and restored.source_headers == ['bucket', 'renamed', 'note', 'copy']
    restored.move_history(-1)
    settle(restored)
    copy = tmp_path / 'restored-copy.csv'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_: (str(copy), ''))
    restored.save_document(as_copy=True)
    settle(restored)
    with copy.open(newline='') as source:
        rows = list(csv.reader(source))
    assert rows[0] == ['id', 'bucket', 'renamed', 'note', 'copy']
    assert len(rows) == 2602 and rows[2201][2:] == ['recover deep edit', 'note2200', 'recover deep edit']
    with grid.path.open(newline='') as source:
        assert next(csv.reader(source)) == ['bucket', 'renamed', 'note', 'copy']
    assert not grid.schema_test_warnings


@pytest.mark.parametrize('cancelled', [True, False], ids=['cancel', 'error'])
def test_schema_preparation_cancel_or_failure_keeps_view_history_and_can_retry(grid, monkeypatch, cancelled):
    started, release = Event(), Event()
    caller_thread = get_ident()
    original = ui.read_editable_page
    before = (grid.schema_context(), list(grid.model.rows), grid.history_pos, grid.clean_pos, grid.result)

    def blocked(*args, cancel, **kwargs):
        assert get_ident() != caller_thread
        started.set()
        assert release.wait(5)
        cancel.check()
        raise OSError('Schema page failed')

    monkeypatch.setattr(ui, 'read_editable_page', blocked)
    try:
        grid.change_document_column('duplicate', column='value', name='copy')
        future = grid.view_job[1]
        assert started.wait(5)
        if cancelled:
            grid.cancel_operations()
        release.set()
        with pytest.raises(CancelledError if cancelled else OSError):
            future.result(timeout=5)
        grid.collect_reads()
        assert grid.schema_context() == before[0]
        assert (grid.model.rows, grid.history_pos, grid.clean_pos, grid.result) == before[1:]
        assert not grid.dirty and grid.source_headers == ['id', 'bucket', 'value', 'note']
        assert grid.model.edits.store.db.execute('SELECT count(*) FROM versions').fetchone()[0] == 0
    finally:
        release.set()
        monkeypatch.setattr(ui, 'read_editable_page', original)
    grid.schema_test_warnings.clear()
    change(grid, 'rename', column='value', name='renamed')
    assert grid.source_headers == ['id', 'bucket', 'renamed', 'note']


@pytest.mark.parametrize('stale', ['cancel', 'selection', 'tab', 'source'])
def test_schema_modal_does_not_apply_cancelled_or_stale_name(grid, monkeypatch, stale):
    def choose(*args, **kwargs):
        if stale == 'selection':
            grid.selection = replace(grid.selection, sort_types=(('id', 'integer'),))
        elif stale == 'tab':
            grid.workspace.add_document_tab()
        elif stale == 'source':
            with grid.path.open('a') as source:
                source.write('99999,keep,new,note\n')
        return 'renamed', stale != 'cancel'

    monkeypatch.setattr(QInputDialog, 'getText', choose)
    grid.prompt_column_change('rename', 'value')
    assert grid.view_job is None and grid.history_pos == 0 and not grid.dirty
    assert grid.source_headers == ['id', 'bucket', 'value', 'note']
    assert grid.model.edits.schema is None


def test_delete_confirmation_lists_dependencies_and_no_leaves_everything_unchanged(grid, monkeypatch):
    selection = Selection(filters=(('value', 'value'),), sort_column='value',
                          visible_columns=('value',), column_order=('value',),
                          pinned_columns=('value',), column_types=(('value', 'text', True),),
                          sort_types=(('value', 'integer'),))
    grid.load_view(grid.path, selection)
    settle(grid)
    messages = []

    def decline(*args):
        messages.append(args[2])
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, 'question', decline)
    grid.prompt_column_change('delete', 'value')
    assert grid.selection is selection and grid.history_pos == 0 and grid.view_job is None
    assert grid.source_headers == ['id', 'bucket', 'value', 'note']
    for label in ('filters', 'sort keys', 'validation types', 'sort types', 'visible columns',
                  'column order', 'pinned columns', 'Saved SQL text will remain unchanged'):
        assert label in messages[0]


def test_schema_completion_in_inactive_tab_does_not_steal_focus(grid, monkeypatch):
    started, release = Event(), Event()
    original = ui.read_editable_page

    def blocked(*args, **kwargs):
        started.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(ui, 'read_editable_page', blocked)
    try:
        grid.change_document_column('rename', column='value', name='renamed')
        assert started.wait(5)
        other = grid.workspace.add_document_tab()
        other.open_button.setFocus()
        release.set()
        settle(grid)
        QApplication.processEvents()
        assert grid.workspace.tabs.currentWidget() is other
        assert QApplication.focusWidget() is other.open_button
        assert grid.source_headers == ['id', 'bucket', 'renamed', 'note']
    finally:
        release.set()


def test_schema_selection_rename_and_delete_preserve_all_binding_families():
    selection = Selection(
        filters=(('value', 'x'), ('id', '1')), sort_column='value', descending=True,
        visible_columns=('value',), match_any=True, extra_sort=(('id', False),),
        column_order=('note', 'value', 'id'), exact_filters=(('value', 'equals', None),),
        pinned_columns=('value', 'note'), column_types=(('value', 'integer', False),),
        value_filters=(('value', (None, '', '2')),), sort_types=(('value', 'integer'),),
        operator_filters=(('value', 'gte', 'number', '2', None),),
    )
    before = ['id', 'value', 'note']
    renamed = schema_selection(selection, 'rename', before, ['id', 'renamed', 'note'], 1)
    expected = replace(
        selection, filters=(('renamed', 'x'), ('id', '1')), sort_column='renamed',
        visible_columns=('renamed',), column_order=('note', 'renamed', 'id'),
        exact_filters=(('renamed', 'equals', None),), pinned_columns=('renamed', 'note'),
        column_types=(('renamed', 'integer', False),), value_filters=(('renamed', (None, '', '2')),),
        sort_types=(('renamed', 'integer'),), operator_filters=(('renamed', 'gte', 'number', '2', None),),
    )
    assert asdict(renamed) == asdict(expected)
    assert column_dependencies(renamed, 'renamed') == (
        'filters', 'sort keys', 'validation types', 'sort types', 'visible columns',
        'column order', 'pinned columns',
    )
    deleted = schema_selection(renamed, 'delete', ['id', 'renamed', 'note'], ['id', 'note'], 1)
    expected = Selection(filters=(('id', '1'),), sort_column='id', visible_columns=('id',),
                         match_any=True, column_order=('note', 'id'), pinned_columns=('note',))
    assert asdict(deleted) == asdict(expected)


@pytest.mark.parametrize('grid', [False, True], indirect=True, ids=['narrow', 'wide'])
def test_shutdown_discards_completed_uncollected_schema_candidate(grid):
    store = grid.model.edits.store
    original = grid.path.read_bytes()
    grid.change_document_column('duplicate', column='value', name='copy')
    outcome = grid.view_job[1].result(timeout=15)
    scratch = outcome[2].scratch.name if outcome[2] is not None else None
    assert store.db.execute('SELECT count(*) FROM versions').fetchone()[0] == 1
    grid.shutdown_document()
    grid.executor.shutdown(wait=True)
    for future in grid.schema_cleanup_jobs:
        future.result(timeout=15)
    assert store.db.execute('SELECT count(*) FROM versions').fetchone()[0] == 0
    assert store.db.execute('SELECT count(*) FROM patches').fetchone()[0] == 0
    if scratch is not None:
        from pathlib import Path
        assert not Path(scratch).exists()
    assert grid.path.read_bytes() == original


def test_cancel_after_schema_worker_finishes_discards_candidate_and_allows_retry(grid):
    store = grid.model.edits.store
    grid.change_document_column('duplicate', column='value', name='copy')
    token, future = grid.view_job
    future.result(timeout=15)
    assert store.db.execute('SELECT count(*) FROM versions').fetchone()[0] == 1
    token.cancel()
    grid.collect_reads()
    for cleanup in tuple(grid.schema_cleanup_jobs):
        cleanup.result(timeout=15)
    grid.collect_reads()
    assert store.db.execute('SELECT count(*) FROM versions').fetchone()[0] == 0
    assert grid.source_headers == ['id', 'bucket', 'value', 'note']
    assert not grid.dirty and grid.history_pos == 0
    change(grid, 'duplicate', column='value', name='accepted')
    assert grid.source_headers == ['id', 'bucket', 'value', 'note', 'accepted']


@pytest.mark.parametrize('name', ['bucket', ' \t', 'bad\x00name'])
def test_invalid_schema_name_does_not_change_accepted_document(grid, monkeypatch, name):
    before = grid.schema_context(), list(grid.model.rows)
    monkeypatch.setattr(QInputDialog, 'getText', lambda *args, **kwargs: (name, True))
    grid.prompt_column_change('rename', 'value')
    with pytest.raises(ValueError):
        grid.view_job[1].result(timeout=15)
    grid.collect_reads()
    assert grid.schema_context() == before[0] and grid.model.rows == before[1]
    assert grid.history_pos == 0 and not grid.dirty
    assert len(grid.schema_test_warnings) == 1


def test_live_filter_type_pin_and_order_bindings_follow_rename_delete_and_undo(grid):
    selection = Selection(
        filters=(('id', '000'),), sort_column='id', descending=True,
        extra_sort=(('bucket', False),), visible_columns=('id', 'value'),
        column_order=('note', 'id'), exact_filters=(('id', 'not_equals', 'missing'),),
        value_filters=(('id', ('00002', '00004')),), pinned_columns=('id',),
        column_types=(('id', 'integer', False),), sort_types=(('id', 'integer'),),
        operator_filters=(('id', 'gte', 'integer', '1', None),),
    )
    grid.load_view(grid.path, selection)
    settle(grid)
    assert [row[0] for row in grid.model.rows] == ['00004', '00002']
    change(grid, 'rename', column='id', name='Key')
    renamed = grid.selection
    assert [row[0] for row in grid.model.rows] == ['00004', '00002']
    assert grid.model.headers == ['Key', 'value'] and grid.table.pinned_sections == (0,)
    assert renamed.column_types == (('Key', 'integer', False),)
    assert renamed.sort_types == (('Key', 'integer'),)
    grid.prompt_column_change('delete', 'Key')
    settle(grid)
    assert grid.selection.filters == ()
    assert grid.selection.sort_keys == (('bucket', False),)
    assert grid.model.headers == ['value'] and grid.table.pinned_sections == ()
    assert grid.selection.column_types == grid.selection.sort_types == ()
    grid.move_history(-1)
    settle(grid)
    assert asdict(grid.selection) == asdict(renamed)
    assert [row[0] for row in grid.model.rows] == ['00004', '00002']
    grid.move_history(-1)
    settle(grid)
    assert asdict(grid.selection) == asdict(selection)
    assert grid.source_headers == ['id', 'bucket', 'value', 'note']

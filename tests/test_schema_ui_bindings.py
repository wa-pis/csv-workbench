"""Saved-file commands and schema Undo use the accepted document context."""

import csv
import json
from threading import Event

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox
from test_schema_ui import change, settle
from test_schema_ui import grid as _grid_fixture

from csv_workbench import ui
from csv_workbench.core import CsvFormat, Selection
from csv_workbench.session import load_session, save_session
from csv_workbench.sql_editor_ui import SQLQueryEditor

grid = _grid_fixture


def inspect_sql_editor(document, monkeypatch, expected):
    seen = []
    sql = document.sql_text

    def reject(dialog):
        assert dialog.windowTitle() == 'SQL editor'
        editor = dialog.findChild(SQLQueryEditor)
        assert editor is not None
        seen.append(editor.columns)
        assert editor.toPlainText() == sql
        return QDialog.DialogCode.Rejected

    with monkeypatch.context() as patch:
        patch.setattr(QDialog, 'exec', reject)
        document.edit_sql()
    assert seen == [tuple(expected)]
    assert document.sql_text == sql and document.query_job is None


@pytest.mark.parametrize('saved_then_undone', [False, True], ids=['unsaved-rename', 'save-undo'])
def test_sql_editor_uses_saved_headers_and_preserves_query_text(grid, monkeypatch, saved_then_undone):
    grid.sql_text = 'SELECT value FROM csv_data'
    change(grid, 'rename', column='value', name='renamed')
    if saved_then_undone:
        grid.save_document()
        settle(grid)
        grid.move_history(-1)
        settle(grid)
    expected = ['id', 'bucket', 'renamed' if saved_then_undone else 'value', 'note']
    inspect_sql_editor(grid, monkeypatch, expected)
    assert not grid.sql_button.isEnabled()
    grid.preview_sql()
    assert len(grid.schema_test_warnings) == 1
    assert 'Save column changes before previewing SQL' in grid.schema_test_warnings[0][2]


def test_headerless_sql_metadata_uses_regenerated_names_before_and_after_save(grid, tmp_path, monkeypatch):
    source = tmp_path / 'headerless.csv'
    source.write_text(','.join(str(column) for column in range(11)) + '\n', encoding='utf-8')
    grid.load_view(source, Selection(), new_file=True, fmt=CsvFormat(header=False))
    settle(grid)
    canonical = [f'column{column:02d}' for column in range(11)]
    assert grid.source_headers == canonical
    grid.sql_text = 'SELECT column10 FROM csv_data'
    change(grid, 'rename', column='column10', name='live_alias')
    inspect_sql_editor(grid, monkeypatch, canonical)
    grid.save_document()
    settle(grid)
    assert grid.source_headers[-1] == 'live_alias' and not grid.csv_format.header
    inspect_sql_editor(grid, monkeypatch, canonical)
    assert not grid.sql_button.isEnabled()
    with source.open(newline='') as handle:
        assert next(csv.reader(handle)) == [str(column) for column in range(11)]
    grid.move_history(-1)
    settle(grid)
    assert grid.source_headers == canonical
    inspect_sql_editor(grid, monkeypatch, canonical)
    assert grid.sql_button.isEnabled()


@pytest.mark.parametrize('workspace', [False, True], ids=['single-session', 'workspace-session'])
def test_recreated_column_identity_requires_save_even_with_identical_headers(
    grid, tmp_path, monkeypatch, workspace,
):
    source_headers = list(grid.source_headers)
    change(grid, 'delete', column='note')
    change(grid, 'add', name='note')
    assert grid.source_headers == source_headers
    assert grid.model.edits.schema.columns[-1].id != 3
    session = tmp_path / 'layout.csvsession'
    save_session(session, grid.path, Selection())
    previous = session.read_bytes()
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_: (str(session), ''))
    save = grid.workspace.save_workspace_file if workspace else grid.save_session_file
    save()
    assert session.read_bytes() == previous
    assert len(grid.schema_test_warnings) == 1
    assert 'Save schema changes before saving a session' in grid.schema_test_warnings[0][2]
    grid.schema_test_warnings.clear()
    grid.save_document()
    settle(grid)
    save()
    assert not grid.schema_test_warnings
    data = json.loads(session.read_text(encoding='utf-8'))
    tab = data['tabs'][0] if workspace else data
    assert tab['schema_headers'] == source_headers and 'edits' not in tab
    if not workspace:
        assert load_session(session)[0] == grid.path


def test_noop_rename_starts_no_job_and_adds_no_history(grid, monkeypatch):
    before = grid.schema_context()

    def forbidden(*args, **kwargs):
        pytest.fail('A no-op rename submitted work.')

    monkeypatch.setattr(grid, 'submit', forbidden)
    grid.change_document_column('rename', column='value', name='value')
    monkeypatch.setattr(QInputDialog, 'getText', lambda *_args, **_kwargs: ('value', True))
    grid.prompt_column_change('rename', 'value')
    assert grid.schema_context() == before and grid.view_job is None
    assert grid.history_pos == 0 and not grid.history and not grid.dirty


def test_schema_undo_waits_for_active_page_read(grid, monkeypatch):
    change(grid, 'rename', column='value', name='renamed')
    started, release = Event(), Event()
    original = ui.read_editable_page

    def blocked(*args, **kwargs):
        started.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(ui, 'read_editable_page', blocked)
        try:
            grid.load_page(600)
            assert started.wait(5)
            assert grid.model.editable and grid.page_job is not None
            grid.move_history(-1)
            assert grid.view_job is None and grid.history_pos == 1
            assert grid.source_headers[2] == 'renamed'
        finally:
            release.set()
            settle(grid)
    grid.move_history(-1)
    settle(grid)
    assert grid.history_pos == 0 and grid.source_headers[2] == 'value'


def test_schema_undo_leaves_active_inline_input_until_editor_is_closed(grid):
    change(grid, 'rename', column='value', name='renamed')
    grid.table.setCurrentIndex(grid.model.index(0, 2))
    grid.edit_current_cell()
    QApplication.processEvents()
    editor = grid.completion_delegate.editor
    assert editor is not None and grid.has_cell_editor()
    editor.setText('uncommitted input')
    grid.move_history(-1)
    assert grid.view_job is None and grid.history_pos == 1
    assert editor.text() == 'uncommitted input'
    assert grid.model.cell_value(grid.model.index(0, 2)) == 'value0'
    QTest.keyClick(editor, Qt.Key.Key_Escape)
    QApplication.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not grid.has_cell_editor()
    grid.move_history(-1)
    settle(grid)
    assert grid.history_pos == 0 and grid.source_headers[2] == 'value'


def test_reload_discard_rebinds_renamed_filters_and_clears_schema_history(grid, monkeypatch):
    selection = Selection(
        filters=(('bucket', 'keep'), ('value', 'value')), sort_column='value', descending=True,
        visible_columns=('value', 'note'), pinned_columns=('value',),
        column_types=(('value', 'text', True),), sort_types=(('value', 'text'),),
    )
    grid.load_view(grid.path, selection)
    settle(grid)
    change(grid, 'rename', column='value', name='renamed')
    assert grid.selection.sort_column == 'renamed'
    assert grid.model.setData(grid.model.index(0, 0), 'value changed')
    settle(grid)
    messages = []

    def discard(*args):
        messages.append(args[2])
        return QMessageBox.StandardButton.Discard

    monkeypatch.setattr(QMessageBox, 'question', discard)
    grid.reload_document()
    assert grid.view_job is not None
    settle(grid)
    assert messages and 'discard unsaved edits' in messages[0]
    assert grid.source_headers == ['id', 'bucket', 'value', 'note']
    assert grid.selection == selection and grid.selection.pinned_columns == ('value',)
    assert grid.selection.column_types == selection.column_types
    assert grid.model.edits.schema is None and not grid.model.edits
    assert grid.history_pos == grid.clean_pos == 0 and not grid.history and not grid.dirty
    assert not grid.undo_action.isEnabled() and not grid.redo_action.isEnabled()
    assert all(value != 'value changed' for row in grid.model.rows for value in row)
    assert not grid.schema_test_warnings

"""Exercise the real value dialog through CSV edits, history and persistence."""

from concurrent.futures import CancelledError

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox

from csv_workbench.core import Cancellation, CsvFormat, Selection, read_page, write_csv_records
from csv_workbench.structured_value_ui import StructuredValueDialog
from csv_workbench.ui import MainWindow

RAW_JSON = '{"n":1.2300e+4,"text":"\\u0451"}\r\n'
FORMATTED_JSON = '{\n  "n": 1.2300e+4,\n  "text": "\\u0451"\n}'
VALUES = (None, '', RAW_JSON, '{"broken":}', 'plain\r\ntext\r\n')


def settle(window):
    for _ in range(20):
        jobs = [job for job in window.jobs() if job]
        if not jobs:
            QApplication.processEvents()
            if not any(window.jobs()):
                return
            continue
        for _, future in jobs:
            try:
                future.result(timeout=5)
            except CancelledError:
                pass
        window.collect_reads()
        QApplication.processEvents()
    raise AssertionError('Document jobs did not settle.')


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['structured-integration', '-platform', 'offscreen'])
    monkeypatch.setattr('csv_workbench.ui.QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat,
    ))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, 'information', lambda *_: None)
    monkeypatch.setattr(QMessageBox, 'warning', lambda *_: None)
    monkeypatch.setattr(QMessageBox, 'critical', lambda *_: None)
    path = tmp_path / 'values.csv'
    write_csv_records(['id', 'payload'], [(str(i + 1), value) for i, value in enumerate(VALUES)],
                      path, CsvFormat(), Cancellation())
    document = MainWindow()
    document.load_view(path, Selection(), new_file=True)
    settle(document)
    yield document
    document.close()
    document.executor.shutdown(wait=True)
    document.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def select_payload(window, row=2):
    index = window.model.index(row, window.model.headers.index('payload'))
    window.table.setCurrentIndex(index)
    return index


def accept(dialog):
    dialog.accept()
    return dialog.result()


@pytest.mark.parametrize('row', [0, 1, 2, 4], ids=['null', 'empty', 'json-crlf', 'text-crlf'])
def test_unchanged_dialog_receives_raw_value_and_creates_no_edit(window, monkeypatch, row):
    index = select_payload(window, row)
    original = window.model.cell_value(index)
    assert original == VALUES[row]
    before = window.path.read_bytes()
    seen = []

    def unchanged(dialog):
        seen.append(dialog.original)
        assert dialog.original == VALUES[row]
        assert dialog.null.isChecked() == (VALUES[row] is None)
        assert dialog.value() == VALUES[row]
        return accept(dialog)

    monkeypatch.setattr(StructuredValueDialog, 'exec', unchanged)
    window.edit_cell_value()
    settle(window)
    assert seen == [VALUES[row]]
    assert window.model.cell_value(index) == VALUES[row]
    assert not window.model.edits and window.history_pos == 0 and not window.dirty
    assert window.path.read_bytes() == before


def test_explicit_json_format_is_one_document_undo_and_redo(window, monkeypatch):
    select_payload(window)
    before = window.path.read_bytes()

    def format_then_accept(dialog):
        assert dialog.original == RAW_JSON
        assert dialog.syntax.currentData() == 'json'
        dialog.format_button.click()
        assert dialog.value() == FORMATTED_JSON
        assert not window.model.edits and window.history_pos == 0
        return accept(dialog)

    monkeypatch.setattr(StructuredValueDialog, 'exec', format_then_accept)
    window.edit_cell_value()
    settle(window)
    assert window.model.cell_value(select_payload(window)) == FORMATTED_JSON
    assert window.history_pos == 1 and len(window.history) == 1 and window.dirty
    window.undo_action.trigger()
    settle(window)
    assert window.model.cell_value(select_payload(window)) == RAW_JSON
    assert window.history_pos == 0 and not window.dirty
    window.redo_action.trigger()
    settle(window)
    assert window.model.cell_value(select_payload(window)) == FORMATTED_JSON
    assert window.history_pos == 1 and len(window.history) == 1
    assert window.path.read_bytes() == before


@pytest.mark.parametrize('row,replacement', [(0, ''), (1, None)], ids=['null-to-empty', 'empty-to-null'])
def test_null_and_empty_changes_use_document_history(window, monkeypatch, row, replacement):
    select_payload(window, row)

    def change(dialog):
        dialog.null.setChecked(replacement is None)
        dialog.editor.clear()
        assert dialog.value() == replacement
        return accept(dialog)

    monkeypatch.setattr(StructuredValueDialog, 'exec', change)
    window.edit_cell_value()
    settle(window)
    assert window.model.cell_value(select_payload(window, row)) == replacement
    assert window.history_pos == 1
    window.undo_action.trigger()
    settle(window)
    assert window.model.cell_value(select_payload(window, row)) == VALUES[row]
    window.redo_action.trigger()
    settle(window)
    assert window.model.cell_value(select_payload(window, row)) == replacement


def test_escape_discards_dialog_edits(window, monkeypatch):
    select_payload(window)

    def escape(dialog):
        dialog.editor.setPlainText('discard this')
        dialog.show()
        QApplication.processEvents()
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        assert dialog.result() == QDialog.DialogCode.Rejected
        return dialog.result()

    monkeypatch.setattr(StructuredValueDialog, 'exec', escape)
    window.edit_cell_value()
    settle(window)
    assert window.model.cell_value(select_payload(window)) == RAW_JSON
    assert not window.model.edits and window.history_pos == 0


@pytest.mark.parametrize('syntax,raw', [('json', '{"unfinished":}'), ('xml', '<root>ёж &unknown;')])
def test_malformed_raw_can_be_accepted_without_automatic_format(window, monkeypatch, syntax, raw):
    select_payload(window)

    def raw_accept(dialog):
        dialog.syntax.setCurrentIndex(dialog.syntax.findData(syntax))
        dialog.editor.setPlainText(raw)
        dialog.validate_button.click()
        assert dialog.status.text().startswith(syntax.upper() + ':')
        assert dialog.editor.toPlainText() == raw
        return accept(dialog)

    monkeypatch.setattr(StructuredValueDialog, 'exec', raw_accept)
    window.edit_cell_value()
    settle(window)
    assert window.model.cell_value(select_payload(window)) == raw
    assert window.history_pos == 1 and window.dirty


def test_accepted_raw_exports_unsaved_view_and_saves_entire_filtered_csv(window, monkeypatch, tmp_path):
    path = window.path
    window.load_view(path, Selection(filters=(('id', '3'),), visible_columns=('payload',)))
    settle(window)
    select_payload(window, 0)
    raw = '{"invalid": ёж}'

    def raw_accept(dialog):
        dialog.editor.setPlainText(raw)
        return accept(dialog)

    monkeypatch.setattr(StructuredValueDialog, 'exec', raw_accept)
    window.edit_cell_value()
    settle(window)
    assert window.dirty and window.history_pos == 1
    destination = tmp_path / 'selected.csv'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_: (str(destination), ''))
    monkeypatch.setattr(MainWindow, 'configure_export_format', lambda _: CsvFormat())
    window.save_selection()
    settle(window)
    assert read_page(destination, 0)[:2] == (['payload'], [(raw,)])
    assert read_page(path, 0)[1][2][1] == RAW_JSON
    window.save_action.trigger()
    settle(window)
    assert not window.dirty
    assert read_page(path, 0)[1] == [(str(i + 1), raw if i == 2 else value)
                                  for i, value in enumerate(VALUES)]
    assert window.selection.visible_columns == ('payload',) and window.model.rowCount() == 1


@pytest.mark.parametrize('context', ['path', 'view', 'model-reset', 'edit-generation'])
def test_stale_dialog_cannot_write_into_changed_document(window, monkeypatch, tmp_path, context):
    select_payload(window)
    original_path = window.path
    other = tmp_path / 'other.csv'
    other.write_text('id,payload\n9,other document\n')

    def stale(dialog):
        dialog.editor.setPlainText('stale result')
        if context == 'path':
            window.load_view(other, Selection(), new_file=True)
            settle(window)
        elif context == 'view':
            window.load_view(window.path, Selection(sort_column='id', descending=True))
            settle(window)
        elif context == 'model-reset':
            window.model.replace(list(window.model.headers), list(window.model.rows),
                                 window.model.offset, tuple(window.model.row_ids))
        else:
            # A background generation can change without moving history or resetting indices.
            window.model.edits = window.model.edits.updated([((2, 1), 'newer value')], cancel=Cancellation())
        return accept(dialog)

    monkeypatch.setattr(StructuredValueDialog, 'exec', stale)
    window.edit_cell_value()
    settle(window)
    assert window.history_pos == 0 and len(window.history) == 0
    if context == 'path':
        assert window.path == other.resolve() and window.model.rows == [('9', 'other document')]
    elif context == 'edit-generation':
        assert len(window.model.edits) == 1 and window.model.edits[(2, 1)] == 'newer value'
    else:
        assert window.path == original_path and not window.model.edits
        assert dict(window.model.rows)['3'] == RAW_JSON
    assert read_page(original_path, 0)[1][2][1] == RAW_JSON

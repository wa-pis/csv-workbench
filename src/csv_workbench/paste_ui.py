"""Review bounded clipboard values and prepare an atomic whole-view paste."""

import csv
from concurrent.futures import CancelledError
from pathlib import Path

import duckdb
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from csv_workbench.core import CsvFormat, file_revision
from csv_workbench.paste import parse_clipboard, preview_paste, suggest_format

CLIPBOARD_BYTES = 4 * 2**20


class PastePreviewDialog(QDialog):
    def __init__(self, owner, text, mime, top, columns):
        super().__init__(owner)
        from csv_workbench.ui import CsvFormatFields

        self.owner, self.text, self.mime = owner, text, mime
        self.top, self.columns = top, tuple(columns)
        self.snapshot = self.document_state()
        self.path, self.revision, self.selection, self.fmt = (
            owner.path, owner.revision, owner.selection, owner.csv_format,
        )
        self.edits = owner.model.edits.copy()
        self.base = Path(owner.source_snapshot.name) / 'source.csv' if owner.source_snapshot else owner.path
        self.result = owner.result if owner.identified else None
        self.next_row_id = owner.next_row_id
        self.job = self.plan = None
        self.operation = self.request = self.plan_options = self.accepted_result = None
        self.generation = 0
        self.setWindowTitle('Paste CSV / TSV — review targets')
        self.resize(850, 550)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.fields = CsvFormatFields(form)
        form.setRowVisible(self.fields.encoding, False)
        self.fields.apply(CsvFormat('\t', header=False))
        self.format_notice = QLabel('Internal clipboard: typed NULL and empty strings are preserved.'
                                   if mime is not None else 'Review the suggested format before applying.')
        self.format_notice.setWordWrap(True)
        layout.addWidget(self.format_notice)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.message)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['View row', 'Column', 'Before', 'After'])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)
        self.append = QCheckBox('Append missing rows at the end of the CSV')
        self.append.toggled.connect(self.update_actions)
        layout.addWidget(self.append)
        note = QLabel('Targets use the original current view. Filters and sorting may hide or reposition '
                      'changed and appended rows. Other columns in new rows are NULL. '
                      'The entire paste is one Undo operation; the CSV changes only on Save.')
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.preview_button = buttons.addButton('Preview', QDialogButtonBox.ButtonRole.ActionRole)
        self.apply_button = buttons.addButton('Apply Paste', QDialogButtonBox.ButtonRole.ActionRole)
        self.stop_button = buttons.addButton('Stop', QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.reject)
        self.preview_button.clicked.connect(self.preview)
        self.apply_button.clicked.connect(self.apply)
        self.stop_button.clicked.connect(self.stop)
        layout.addWidget(buttons)
        for signal in (self.fields.delimiter.currentIndexChanged, self.fields.custom.textChanged,
                       self.fields.quote.textChanged, self.fields.header.toggled):
            signal.connect(self.inputs_changed)
        self.finished.connect(self.shutdown_document)
        self.update_actions()

    def document_state(self):
        owner = self.owner
        return (owner.range_state(), owner.source_snapshot, owner.paste_columns(), owner.next_row_id,
                owner.selection.pinned_columns)

    def unchanged(self, *, layout=True):
        state = self.document_state() if layout else (
            self.owner.range_state(), self.owner.source_snapshot, self.snapshot[2], self.owner.next_row_id,
            self.owner.selection.pinned_columns,
        )
        if self.snapshot != state or file_revision(self.path) != self.revision:
            raise ValueError('The CSV, edits or column layout changed. Close and prepare a new paste.')

    def options(self):
        return self.fields.value()

    @staticmethod
    def dispose(value):
        if hasattr(value, 'close'):
            value.close()
        elif isinstance(value, tuple) and value and hasattr(value[0], 'close'):
            value[0].close()

    @classmethod
    def discard_late(cls, future):
        if not future.cancelled() and future.exception() is None:
            cls.dispose(future.result())

    def cancel_job(self):
        if self.job is not None:
            token, future = self.job
            token.cancel()
            future.cancel()
            future.add_done_callback(self.discard_late)
            if self.owner.range_job is self.job:
                self.owner.range_job = None
                self.owner.range_request = None
            self.job = None

    def inputs_changed(self, *_):
        self.generation += 1
        self.cancel_job()
        if self.plan is not None:
            self.plan.close()
            self.plan = None
        self.table.setRowCount(0)
        self.append.setChecked(False)
        self.message.setText('Format changed. Prepare a new preview.')
        self.update_actions()
        self.owner.update_status()

    def start(self, operation, action):
        if self.owner.range_job is not None:
            return
        self.operation, self.request = operation, self.generation
        self.job = self.owner.submit(action)
        self.owner.range_job = self.job
        self.owner.range_request = 'paste', self.snapshot, None, None
        self.owner.poll.start()
        self.update_actions()
        self.owner.update_status()

    def preview(self, _checked=False, *, suggest=False):
        self.inputs_changed()
        try:
            self.unchanged()
            fmt = self.options()
        except (OSError, ValueError) as error:
            self.message.setText(str(error))
            return

        def prepare(*, cancel):
            cancel.check()
            self.unchanged(layout=False)
            actual, ambiguous = suggest_format(self.text) if suggest and self.mime is None else (fmt, False)
            data = parse_clipboard(self.text, mime=self.mime, fmt=actual, cancel=cancel)
            if data.width > len(self.columns):
                raise ValueError('The clipboard extends beyond the visible columns. No columns were added.')
            plan = preview_paste(
                self.base, self.selection, self.edits, self.top, self.columns[:data.width], data,
                next_row_id=self.next_row_id, fmt=self.fmt, cancel=cancel, result=self.result,
                document=self.path,
            )
            try:
                cancel.check()
                self.unchanged(layout=False)
                cancel.check()
            except BaseException:
                plan.close()
                raise
            return plan, actual, ambiguous

        self.message.setText('Preparing clipboard and targets…')
        self.start('preview', prepare)

    def apply(self):
        if self.plan is None or not self.apply_button.isEnabled():
            return
        try:
            self.unchanged()
            if self.plan_options != self.options():
                raise ValueError('Format changed. Prepare a new preview.')
        except (OSError, ValueError) as error:
            self.inputs_changed()
            self.message.setText(str(error))
            return
        plan, allow_append = self.plan, self.append.isChecked()

        def prepare(*, cancel):
            cancel.check()
            self.unchanged(layout=False)
            output = plan.prepare(self.edits, allow_append=allow_append, cancel=cancel)
            cancel.check()
            self.unchanged(layout=False)
            cancel.check()
            return output

        self.message.setText('Preparing one disk-backed Undo operation…')
        self.start('apply', prepare)

    def collect(self, token, future):
        if self.job is None or future is not self.job[1]:
            self.discard_late(future)
            return
        self.job = None
        self.owner.range_request = None
        try:
            value = future.result()
            token.check()
            self.unchanged()
            if self.request != self.generation:
                raise CancelledError()
            if self.operation == 'apply':
                self.accepted_result = value
                self.accept()
                return
            self.plan, fmt, ambiguous = value
            self.fields.apply(fmt)
            self.plan_options = self.options()
            self.format_notice.setText(
                'Internal clipboard: typed NULL and empty strings are preserved.' if self.mime is not None
                else ('Format is ambiguous; review delimiter, quotes and header before applying.'
                      if ambiguous else 'Suggested format; review delimiter, quotes and header before applying.')
            )
            self.table.setRowCount(len(self.plan.preview))
            for row, values in enumerate(self.plan.preview):
                for column, item in enumerate(values):
                    text = 'NULL' if item is None else ('""' if item == '' else str(item))
                    self.table.setItem(row, column, QTableWidgetItem(text))
            self.message.setText(
                f'{self.plan.data.height:,} rows × {self.plan.data.width:,} columns; '
                f'{self.plan.overwritten_rows:,} existing rows; {self.plan.appended_rows:,} rows to append; '
                f'{self.plan.changed_cells:,} changed cells. Showing up to 100 changes. '
                f'Target columns: {", ".join(self.plan.columns)}.'
            )
        except (CancelledError, csv.Error, duckdb.Error, OSError, ValueError, RuntimeError) as error:
            if not future.cancelled() and future.exception() is None:
                self.dispose(future.result())
            if self.operation == 'preview':
                self.plan = None
                self.table.setRowCount(0)
            self.message.setText('Cancelled' if isinstance(error, CancelledError) else str(error))
        self.update_actions()

    def update_actions(self):
        busy = self.job is not None
        applying = busy and self.operation == 'apply'
        for widget in (self.fields.delimiter, self.fields.custom, self.fields.quote, self.fields.header):
            widget.setEnabled(not applying and self.mime is None)
        self.preview_button.setEnabled(not busy)
        self.stop_button.setEnabled(busy)
        self.append.setEnabled(not busy and self.plan is not None and bool(self.plan.appended_rows))
        self.apply_button.setEnabled(not busy and self.plan is not None and bool(self.plan.changed_cells)
                                     and (not self.plan.appended_rows or self.append.isChecked()))

    def stop(self):
        self.cancel_job()
        self.message.setText('Cancelled')
        self.update_actions()
        self.owner.update_status()

    def shutdown_document(self, *_):
        self.cancel_job()
        if self.plan is not None:
            self.plan.close()
            self.plan = None
        self.owner.update_status()

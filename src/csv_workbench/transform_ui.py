"""Review complete CSV targets before publishing one value transformation."""

from concurrent.futures import CancelledError
from pathlib import Path

import duckdb
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from csv_workbench.core import file_revision
from csv_workbench.transforms import TransformSpec, preview_transform

OPERATIONS = (
    ('Trim Unicode whitespace', 'strip'),
    ('Upper case', 'upper'),
    ('Lower case', 'lower'),
    ('Add literal prefix', 'add-prefix'),
    ('Add literal suffix', 'add-suffix'),
    ('Remove literal prefix once', 'remove-prefix'),
    ('Remove literal suffix once', 'remove-suffix'),
    ('Empty string → NULL', 'empty-to-null'),
    ('NULL → empty string', 'null-to-empty'),
)
LITERAL_OPERATIONS = frozenset(('add-prefix', 'add-suffix', 'remove-prefix', 'remove-suffix'))


def bounded_text(text, limit=1024):
    if len(text) <= limit:
        return text
    return text[:limit] + f' … [truncated; {len(text):,} characters]'


def preview_text(value):
    if value.text is None:
        return 'NULL'
    text = ('""' if value.text == '' else
            'NULL (text)' if value.text == 'NULL' else value.text)
    if value.truncated:
        text += f' … [truncated; {value.length:,} characters]'
    return text


def check_revisions(path, revision, base, base_revision, cancel):
    """Workers inspect frozen filesystem inputs, never live Qt/document state."""
    cancel.check()
    if file_revision(path) != revision or file_revision(base) != base_revision:
        raise ValueError('The source CSV changed. Close and prepare a new transformation.')
    cancel.check()


class TransformDialog(QDialog):
    def __init__(self, owner, column):
        super().__init__(owner)
        self.owner = owner
        self.path, self.revision = owner.path, owner.revision
        self.selection, self.fmt = owner.selection, owner.csv_format
        self.source_snapshot = owner.source_snapshot
        self.base = (Path(self.source_snapshot.name) / 'source.csv'
                     if self.source_snapshot else self.path)
        self.base_revision = file_revision(self.base)
        self.edits = owner.model.edits.copy()
        self.visible_columns = owner.paste_columns()
        self.full_range = owner.model.virtual_range
        self.snapshot = self.document_state()
        self.job = self.plan = self.accepted_result = None
        self.request = self.plan_options = self.operation = None
        self.generation = 0
        self.closed = False
        self.setWindowTitle('Transform Cell Values — review targets')
        self.resize(850, 650)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.scope = QComboBox()
        self.scope.addItem('Chosen visible columns — all rows in current view', 'all')
        if self.full_range is not None:
            self.scope.addItem('Current full selection — every row in its range', 'range')
        form.addRow('Target rows', self.scope)
        self.columns = QListWidget()
        self.columns.setAccessibleName('Visible columns to transform across all current view rows')
        self.columns.setMaximumHeight(130)
        for name in self.visible_columns:
            item = QListWidgetItem(bounded_text(name), self.columns)
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if name == column else Qt.CheckState.Unchecked)
        form.addRow('Target columns', self.columns)
        self.transform = QComboBox()
        for label, operation in OPERATIONS:
            self.transform.addItem(label, operation)
        form.addRow('Operation', self.transform)
        self.literal = QLineEdit()
        self.literal.setMaxLength(65536)
        self.literal.setPlaceholderText('Literal, case-sensitive text; at most 65,536 UTF-8 bytes')
        form.addRow('Literal text', self.literal)
        self.scope_note = QLabel()
        self.message = QLabel('Choose columns and an operation, then Preview all affected cells.')
        note = QLabel('All rows includes unloaded rows, current filters, sorting and unsaved edits. '
                      'Ordinary buffered cell selection does not set the row scope. Original target '
                      'identities stay fixed even if changes move or hide rows. Text operations '
                      'preserve NULL; only the explicit NULL/empty operations convert them. '
                      'The entire transformation is one Undo operation; the CSV changes on Save.')
        for label in (self.scope_note, self.message, note):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['View row', 'Column', 'Before', 'After'])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.preview_button = buttons.addButton('Preview', QDialogButtonBox.ButtonRole.ActionRole)
        self.apply_button = buttons.addButton('Apply Transformation', QDialogButtonBox.ButtonRole.ActionRole)
        self.stop_button = buttons.addButton('Stop', QDialogButtonBox.ButtonRole.ActionRole)
        layout.addWidget(buttons)
        buttons.rejected.connect(self.reject)
        self.preview_button.clicked.connect(self.preview)
        self.apply_button.clicked.connect(self.apply)
        self.stop_button.clicked.connect(self.stop)
        for signal in (self.scope.currentIndexChanged, self.columns.itemChanged,
                       self.transform.currentIndexChanged, self.literal.textChanged):
            signal.connect(self.inputs_changed)
        self.finished.connect(self.shutdown_document)
        self.update_actions()

    def document_state(self):
        owner = self.owner
        return (owner.range_state(), owner.source_snapshot, owner.paste_columns(),
                owner.selection.pinned_columns, owner.model.virtual_range,
                owner.selection.column_types, getattr(owner.model.edits, 'store', None),
                owner.next_row_id)

    def unchanged(self):
        if (self.owner.source_changed or self.snapshot != self.document_state()
                or file_revision(self.path) != self.revision
                or file_revision(self.base) != self.base_revision):
            raise ValueError('The CSV, edits, view, column layout or full selection changed. '
                             'Close and prepare a new transformation.')

    def options(self):
        operation = self.transform.currentData()
        spec = TransformSpec(operation, self.literal.text() if operation in LITERAL_OPERATIONS else '')
        span = self.full_range if self.scope.currentData() == 'range' else None
        columns = (span.columns if span is not None else tuple(
            item.data(Qt.ItemDataRole.UserRole) for index in range(self.columns.count())
            if (item := self.columns.item(index)).checkState() == Qt.CheckState.Checked))
        if not columns:
            raise ValueError('Choose at least one visible column.')
        return columns, spec, span

    @staticmethod
    def discard_late(future):
        if not future.cancelled() and future.exception() is None:
            value = future.result()
            if hasattr(value, 'close'):
                value.close()

    def cancel_job(self):
        if self.job is None:
            return
        job, self.job = self.job, None
        token, future = job
        token.cancel()
        future.cancel()
        future.add_done_callback(self.discard_late)
        if self.operation == 'apply' and self.plan is not None:
            # The worker owns this plan until it stops reading its disk changes.
            plan, self.plan = self.plan, None
            future.add_done_callback(lambda _future, owned=plan: owned.close())
        if self.owner.range_job is job:
            self.owner.range_job = None
            self.owner.range_request = None

    def clear_plan(self):
        if self.plan is not None:
            self.plan.close()
            self.plan = None
        self.plan_options = None
        self.table.setRowCount(0)

    def inputs_changed(self, *_):
        self.generation += 1
        self.cancel_job()
        self.clear_plan()
        self.message.setText('Targets or operation changed. Prepare a new preview.')
        self.update_actions()
        self.owner.update_status()

    def start(self, operation, action, source_lease):
        if self.owner.range_job is not None or self.closed:
            return
        self.operation, self.request = operation, self.generation
        self.job = self.owner.submit(action)
        # Queued cancellation never enters the worker's finally block.
        self.job[1].add_done_callback(lambda _future, lease=source_lease: lease.clear())
        self.owner.range_job = self.job
        self.owner.range_request = 'transform', self.snapshot, None, None
        self.owner.poll.start()
        self.update_actions()
        self.owner.update_status()

    def preview(self, _checked=False):
        self.inputs_changed()
        try:
            self.unchanged()
            options = self.options()
        except (OSError, ValueError) as error:
            self.message.setText(str(error))
            return
        columns, spec, span = options
        path, revision, base, base_revision = self.path, self.revision, self.base, self.base_revision
        selection, edits, fmt = self.selection, self.edits, self.fmt
        source_lease = [self.source_snapshot]

        def prepare(*, cancel):
            # Keep the saved base alive if the document/dialog closes while this
            # worker reads it. Drop the lease even when a Future retains errors.
            try:
                check_revisions(path, revision, base, base_revision, cancel)
                plan = preview_transform(base, selection, edits, columns, spec, span=span, fmt=fmt,
                                         cancel=cancel, document=path)
                try:
                    check_revisions(path, revision, base, base_revision, cancel)
                except BaseException:
                    plan.close()
                    raise
                return plan
            finally:
                source_lease.clear()

        self.plan_options = options
        self.message.setText('Preparing complete original targets and changed-cell preview…')
        self.start('preview', prepare, source_lease)

    def apply(self):
        if self.plan is None or not self.apply_button.isEnabled():
            return
        try:
            self.unchanged()
            if self.plan_options != self.options():
                raise ValueError('Targets or operation changed. Prepare a new preview.')
        except (OSError, ValueError) as error:
            self.inputs_changed()
            self.message.setText(str(error))
            return
        plan, edits = self.plan, self.edits
        path, revision, base, base_revision = self.path, self.revision, self.base, self.base_revision
        source_lease = [self.source_snapshot]

        def prepare(*, cancel):
            try:
                check_revisions(path, revision, base, base_revision, cancel)
                output = plan.prepare(edits, cancel=cancel)
                try:
                    check_revisions(path, revision, base, base_revision, cancel)
                except BaseException:
                    if hasattr(output, 'close'):
                        output.close()
                    raise
                return output
            finally:
                source_lease.clear()

        self.message.setText('Preparing one disk-backed Undo operation…')
        self.start('apply', prepare, source_lease)

    def collect(self, token, future):
        if self.job is None or future is not self.job[1]:
            self.discard_late(future)
            return
        self.job = None
        self.owner.range_request = None
        # Guard obsolete errors exactly like obsolete results, before inspecting them.
        try:
            token.check()
            self.unchanged()
            if self.request != self.generation or self.plan_options != self.options():
                raise CancelledError()
        except (CancelledError, OSError, ValueError) as error:
            self.discard_late(future)
            self.clear_plan()
            self.message.setText('Cancelled' if isinstance(error, CancelledError) else str(error))
            self.update_actions()
            return
        try:
            value = future.result()
            if self.operation == 'apply':
                self.accepted_result = value
                self.accept()
                return
            self.plan = value
            self.table.setRowCount(len(value.preview))
            for row, cell in enumerate(value.preview):
                for column, text in enumerate((f'{cell.row:,}', preview_text(cell.column),
                                                preview_text(cell.before), preview_text(cell.after))):
                    self.table.setItem(row, column, QTableWidgetItem(text))
            self.message.setText(
                f'{value.scanned_rows:,} original view rows; {value.scanned_cells:,} cells scanned; '
                f'{value.cells:,} changed cells. Showing at most 100 changes.'
            )
        except (CancelledError, duckdb.Error, OSError, ValueError, RuntimeError) as error:
            self.discard_late(future)
            self.clear_plan()
            self.message.setText('Cancelled' if isinstance(error, CancelledError) else str(error))
        self.update_actions()

    def update_actions(self):
        busy = self.job is not None
        full = self.scope.currentData() == 'range'
        self.columns.setEnabled(not full)
        self.literal.setEnabled(self.transform.currentData() in LITERAL_OPERATIONS)
        if full:
            span = self.full_range
            self.scope_note.setText(f'Full selection: original view rows {span.top + 1:,}–'
                                    f'{span.bottom + 1:,}; {len(span.columns):,} columns.')
        else:
            self.scope_note.setText('All rows in the entire current CSV view, including unloaded rows. '
                                    'Only checked visible columns will change.')
        self.preview_button.setEnabled(not busy and not self.closed)
        self.apply_button.setEnabled(not busy and not self.closed and self.plan is not None
                                     and bool(self.plan.cells))
        self.stop_button.setEnabled(busy)
        if busy and not self.job[1].running() and not self.job[1].done():
            self.message.setText('Queued for transformation ' + self.operation + '…')
        elif busy and self.job[1].running() and self.message.text().startswith('Queued'):
            self.message.setText('Preparing transformation ' + self.operation + '…')

    def stop(self):
        self.generation += 1
        self.cancel_job()
        self.clear_plan()
        self.message.setText('Cancelled')
        self.update_actions()
        self.owner.update_status()

    def shutdown_document(self, *_):
        self.closed = True
        self.cancel_job()
        self.clear_plan()
        self.owner.update_status()

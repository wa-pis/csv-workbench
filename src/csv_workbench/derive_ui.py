"""Review complete-document derived columns before one atomic history change."""

import json
from concurrent.futures import CancelledError
from pathlib import Path
from unicodedata import category

import duckdb
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from csv_workbench.core import file_revision
from csv_workbench.transform_ui import bounded_text, preview_text

OPERATIONS = (('Split a column', 'split'), ('Combine columns', 'combine'),
              ('Calculate a column', 'calculate'))


def prepare_derivation(*args, **kwargs):
    from csv_workbench.derive import prepare_derivation as prepare

    return prepare(*args, **kwargs)


def recipe(**kwargs):
    from csv_workbench.derive import DeriveRecipe

    return DeriveRecipe(**kwargs)


def check_revisions(path, revision, base, base_revision, cancel):
    """Workers inspect frozen filesystem inputs, never live document widgets."""
    cancel.check()
    if file_revision(path) != revision or file_revision(base) != base_revision:
        raise ValueError('The source CSV changed. Prepare a new derived-column preview.')
    cancel.check()


def preview_cells(names, values):
    # A fixed four-column preview bounds native Accessibility exposure to 400
    # table cells, independently of source width and generated-column count.
    return bounded_text('; '.join(f'{bounded_text(name, 128)} = {preview_text(value)}'
                                 for name, value in zip(names, values, strict=True)), 2048)


class DeriveDialog(QDialog):
    def __init__(self, owner, column=None):
        super().__init__(owner)
        self.owner = owner
        self.path, self.revision = owner.path, owner.revision
        self.fmt = owner.csv_format
        self.source_snapshot = owner.source_snapshot
        self.base = (Path(self.source_snapshot.name) / 'source.csv'
                     if self.source_snapshot else self.path)
        self.base_revision = file_revision(self.base)
        self.edits = owner.model.edits.copy()
        self.headers = tuple(owner.source_headers)
        self.snapshot = self.document_state()
        self.job = self.plan = self.accepted_result = None
        self.operation = self.request = self.plan_options = None
        self.generation = 0
        self.closed = False
        self.setWindowTitle('Derive Columns — entire CSV document')
        self.resize(900, 700)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.transform = QComboBox()
        for label, operation in OPERATIONS:
            self.transform.addItem(label, operation)
        self.transform.setAccessibleName('Derived-column operation')
        form.addRow('Operation', self.transform)
        self.source = QComboBox()
        self.source.setAccessibleName('Column to split')
        self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.source.setMinimumContentsLength(12)
        for name in self.headers:
            self.source.addItem(bounded_text(name, 128), name)
        self.source.setCurrentIndex(max(0, self.source.findData(column)))
        form.addRow('Split source', self.source)
        self.columns = QListWidget()
        self.columns.setAccessibleName('Ordered columns to combine')
        self.columns.setMaximumHeight(100)
        for index, name in enumerate(self.headers):
            item = QListWidgetItem(bounded_text(name, 128), self.columns)
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if index < 2 else Qt.CheckState.Unchecked)
        self.columns.setCurrentRow(0)
        self.combine = QWidget()
        combine_layout = QVBoxLayout(self.combine)
        combine_layout.setContentsMargins(0, 0, 0, 0)
        combine_layout.addWidget(self.columns)
        movement = QHBoxLayout()
        self.up_button, self.down_button = QPushButton('Move Up'), QPushButton('Move Down')
        for button in (self.up_button, self.down_button):
            movement.addWidget(button)
        movement.addStretch(1)
        combine_layout.addLayout(movement)
        form.addRow('Combine order', self.combine)
        self.separator = QLineEdit('|')
        self.separator.setMaxLength(4096)
        self.separator.setAccessibleName('Literal separator')
        self.separator.setPlaceholderText('Literal separator; no regular expression or escape conversion')
        form.addRow('Literal separator', self.separator)
        self.names = QPlainTextEdit()
        self.names.setAccessibleName('New column names, one per line')
        self.names.setMaximumHeight(72)
        self.names.setPlaceholderText('One new name per line; 1–16 names for Split')
        form.addRow('New column names', self.names)
        self.expression = QLineEdit()
        self.expression.setAccessibleName('Exact decimal calculation')
        self.expression.setMaxLength(4096)
        self.expression.setPlaceholderText('col("quantity") * col("unit_price"); + - * / and parentheses')
        self.expression.setText('col(' + json.dumps(self.source.currentData(), ensure_ascii=False) + ')')
        form.addRow('Expression', self.expression)
        self.scale = QSpinBox()
        self.scale.setAccessibleName('Division decimal places')
        self.scale.setRange(0, 12)
        self.scale.setValue(6)
        form.addRow('Division decimal places', self.scale)
        self.scope_note = QLabel(
            'Scope: every document row, including filtered-out and unloaded rows and unsaved edits. '
            'View filters, sorting, selected cells and hidden columns do not restrict this operation.')
        self.operation_note = QLabel()
        self.message = QLabel('Choose an operation and names, then Preview the entire document.')
        for label in (self.scope_note, self.operation_note, self.message):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['Document row', 'Inputs', 'Outputs', 'Issue'])
        self.table.setAccessibleName('Derived-column preview; at most 100 document rows')
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.preview_button = buttons.addButton('Preview', QDialogButtonBox.ButtonRole.ActionRole)
        self.apply_button = buttons.addButton('Apply Columns', QDialogButtonBox.ButtonRole.ActionRole)
        self.stop_button = buttons.addButton('Cancel calculation', QDialogButtonBox.ButtonRole.ActionRole)
        layout.addWidget(buttons)
        buttons.rejected.connect(self.reject)
        self.preview_button.clicked.connect(self.preview)
        self.apply_button.clicked.connect(self.apply)
        self.stop_button.clicked.connect(self.stop)
        self.up_button.clicked.connect(lambda: self.move_column(-1))
        self.down_button.clicked.connect(lambda: self.move_column(1))
        self.transform.currentIndexChanged.connect(self.mode_changed)
        for signal in (self.source.currentIndexChanged, self.columns.itemChanged,
                       self.separator.textChanged, self.names.textChanged,
                       self.expression.textChanged, self.scale.valueChanged):
            signal.connect(self.inputs_changed)
        self.finished.connect(self.shutdown_document)
        self.suggest_names()
        self.update_actions()

    def document_state(self):
        owner = self.owner
        edits = owner.model.edits
        return (owner.path, owner.revision, id(owner.selection), owner.csv_format,
                owner.source_snapshot, edits.store, edits.versions, edits.schema,
                tuple(owner.source_headers), owner.next_row_id)

    def unchanged(self):
        if (self.owner.source_changed or self.snapshot != self.document_state()
                or file_revision(self.path) != self.revision
                or file_revision(self.base) != self.base_revision):
            raise ValueError('The CSV, edits, columns, format or view changed. '
                             'Close and prepare a new derived-column preview.')

    def active(self):
        workspace = self.owner.workspace
        return workspace is None or workspace.tabs.currentWidget() is self.owner

    def ready(self):
        owner = self.owner
        return (owner.path is not None and owner.distinct is None and not owner.source_changed
                # MainWindow refreshes model.editable after dialog actions in
                # update_status(). Read actual jobs here rather than that cache.
                and not any(getattr(owner, name) for name in (
                    'view_job', 'page_job', 'save_job', 'export_job', 'review_job'))
                and (owner.range_job is None or owner.range_job is self.job)
                and not owner.has_cell_editor())

    def suggest_names(self):
        mode = self.transform.currentData()
        prefix = (str(self.source.currentData()) + '_part' if mode == 'split' else
                  'combined' if mode == 'combine' else 'calculated')
        prefix = ''.join('_' if category(char) == 'Cc' else char for char in prefix)
        occupied = {name.casefold() for name in self.headers}
        names = []
        for index in range(2 if mode == 'split' else 1):
            stem = prefix + str(index + 1) if mode == 'split' else prefix
            name, number = stem, 2
            while name.casefold() in occupied:
                name = f'{stem}_{number}'
                number += 1
            occupied.add(name.casefold())
            names.append(name)
        with QSignalBlocker(self.names):
            self.names.setPlainText('\n'.join(names))

    def mode_changed(self, *_):
        self.suggest_names()
        self.inputs_changed()

    def move_column(self, step):
        row = self.columns.currentRow()
        target = row + step
        if row < 0 or not 0 <= target < self.columns.count():
            return
        with QSignalBlocker(self.columns):
            item = self.columns.takeItem(row)
            self.columns.insertItem(target, item)
            self.columns.setCurrentRow(target)
        self.inputs_changed()

    def options(self):
        mode = self.transform.currentData()
        text = self.names.toPlainText()
        if len(text) > 65536:
            raise ValueError('New column names may contain at most 65,536 characters.')
        names = tuple(text.splitlines())
        columns = ((self.source.currentData(),) if mode == 'split' else tuple(
            item.data(Qt.ItemDataRole.UserRole) for row in range(self.columns.count())
            if (item := self.columns.item(row)).checkState() == Qt.CheckState.Checked)
            if mode == 'combine' else ())
        return recipe(operation=mode, columns=columns, names=names,
                      separator=self.separator.text() if mode != 'calculate' else '',
                      expression=self.expression.text() if mode == 'calculate' else '',
                      scale=self.scale.value())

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
        self.message.setText('Recipe changed. Prepare a new preview of the entire document.')
        self.update_actions()
        self.owner.update_status()

    def start(self, operation, action, source_lease):
        if self.owner.range_job is not None or self.closed:
            source_lease.clear()
            return
        self.operation, self.request = operation, self.generation
        self.job = self.owner.submit(action)
        self.job[1].add_done_callback(lambda _future, lease=source_lease: lease.clear())
        self.owner.range_job = self.job
        self.owner.range_request = 'derive', self.snapshot, None, None
        self.owner.poll.start()
        self.update_actions()
        self.owner.update_status()

    def preview(self, _checked=False):
        if self.closed or not self.active() or not self.ready() or self.job is not None:
            return
        self.inputs_changed()
        try:
            self.unchanged()
            options = self.options()
        except (OSError, ValueError) as error:
            self.message.setText(bounded_text(str(error)))
            return
        path, revision, base, base_revision = self.path, self.revision, self.base, self.base_revision
        edits, fmt = self.edits, self.fmt
        source_lease = [self.source_snapshot]

        def prepare(*, cancel):
            try:
                check_revisions(path, revision, base, base_revision, cancel)
                plan = prepare_derivation(base, edits, options, fmt=fmt, cancel=cancel, document=path)
                try:
                    check_revisions(path, revision, base, base_revision, cancel)
                except BaseException:
                    plan.close()
                    raise
                return plan
            finally:
                source_lease.clear()

        self.plan_options = options
        self.message.setText('Calculating new columns across every document row…')
        self.start('preview', prepare, source_lease)

    def apply(self, _checked=False):
        if self.plan is None or not self.apply_button.isEnabled():
            return
        try:
            self.unchanged()
            if not self.active() or not self.ready() or self.plan_options != self.options():
                raise ValueError('Activate this ready CSV tab and prepare a current recipe preview.')
        except (OSError, ValueError) as error:
            self.inputs_changed()
            self.message.setText(bounded_text(str(error)))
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
                    output.close()
                    raise
                return output
            finally:
                source_lease.clear()

        self.message.setText('Publishing the prepared columns as one Undo operation…')
        self.start('apply', prepare, source_lease)

    def collect(self, token, future):
        if self.job is None or future is not self.job[1]:
            self.discard_late(future)
            return
        self.job = None
        self.owner.range_request = None
        try:
            token.check()
            self.unchanged()
            if self.request != self.generation or self.plan_options != self.options():
                raise CancelledError()
        except (CancelledError, OSError, ValueError) as error:
            self.discard_late(future)
            self.clear_plan()
            self.message.setText('Cancelled' if isinstance(error, CancelledError) else bounded_text(str(error)))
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
            for row, item in enumerate(value.preview):
                texts = (f'{item.row:,}', preview_cells(value.columns, item.inputs),
                         'Not generated (row error)' if item.error else
                         preview_cells(value.names, item.outputs), bounded_text(item.error or ''))
                for column, text in enumerate(texts):
                    self.table.setItem(row, column, QTableWidgetItem(text))
            self.message.setText(
                f'{value.scanned_rows:,} document rows; {len(value.names):,} new columns; '
                f'{value.cells:,} output cells; {value.nulls:,} NULL output cells; '
                f'{value.errors:,} rows with errors. '
                'Showing at most 100 rows; long values are explicitly truncated. '
                + ('Correct the errors and prepare a new preview before Apply.' if value.errors else
                   'Apply creates one Undo operation. New values are materialized and do not recalculate later.'))
        except (CancelledError, duckdb.Error, OSError, ValueError, RuntimeError) as error:
            self.discard_late(future)
            self.clear_plan()
            self.message.setText('Cancelled' if isinstance(error, CancelledError) else bounded_text(str(error)))
        self.update_actions()

    def update_actions(self):
        busy = self.job is not None
        mode = self.transform.currentData()
        self.source.setEnabled(mode == 'split')
        self.combine.setEnabled(mode == 'combine')
        self.separator.setEnabled(mode != 'calculate')
        self.expression.setEnabled(mode == 'calculate')
        self.scale.setEnabled(mode == 'calculate')
        self.operation_note.setText(
            'Split uses a literal separator. The last output keeps the remainder; missing parts '
            'become NULL and empty parts remain empty strings.' if mode == 'split' else
            'Checked columns are combined in list order. Any NULL input produces NULL; '
            'empty strings remain text.' if mode == 'combine' else
            'Use col("name"), decimal literals, + - * / and parentheses. Arithmetic is exact decimal; '
            'division rounds half to even at the chosen decimal places. NULL propagates; '
            'invalid numbers, empty input and calculation errors block Apply.')
        ready = not busy and not self.closed and self.active() and self.ready()
        self.preview_button.setEnabled(ready)
        current = False
        if self.plan is not None and ready:
            try:
                self.unchanged()
                current = self.plan_options == self.options()
            except (OSError, ValueError) as error:
                self.clear_plan()
                self.message.setText(bounded_text(str(error)))
        self.apply_button.setEnabled(ready and current and not self.plan.errors)
        self.stop_button.setEnabled(busy)
        if busy and not self.job[1].running() and not self.job[1].done():
            self.message.setText('Queued for derived-column ' + self.operation + '…')
        elif busy and self.job[1].running() and self.message.text().startswith('Queued'):
            self.message.setText('Preparing derived-column ' + self.operation + '…')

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

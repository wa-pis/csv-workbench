"""Bounded, read-only navigation through a complete effective CSV view."""

from concurrent.futures import CancelledError
from dataclasses import replace
from pathlib import Path

import duckdb
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from csv_workbench import transpose
from csv_workbench.accessibility import AccessibleTableView
from csv_workbench.core import file_revision
from csv_workbench.transform_ui import bounded_text

ROOT = QModelIndex()
RECORDS = 32
FIELDS = 64


def view_context(owner):
    """Small value descriptors; do not retain the ordinary table's disk result."""
    snapshot = owner.source_snapshot
    edits = owner.model.edits
    columns = owner.paste_columns()
    selection = replace(owner.selection, visible_columns=columns, column_order=columns,
                        pinned_columns=(), column_types=(), display_formats=(), chart_settings=())
    return (owner.path, owner.revision, owner.csv_format, selection,
            str(Path(snapshot.name) / 'source.csv') if snapshot else str(owner.path),
            str(edits.store.path), tuple(edits.versions), edits.count, edits.schema,
            tuple(owner.source_headers), columns)


def check_sources(path, revision, base, base_revision, cancel):
    cancel.check()
    if file_revision(path) != revision or file_revision(base) != base_revision:
        raise ValueError('The CSV changed. Reload the document before opening the transposed view.')
    cancel.check()


class TransposeModel(QAbstractTableModel):
    """Only a 64-field by 32-record display-prefix window belongs to Qt."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.window = None
        self.editable = False

    def replace(self, window=None):
        self.beginResetModel()
        self.window = window
        self.endResetModel()

    def rowCount(self, parent=ROOT):
        return 0 if parent.isValid() or self.window is None else len(self.window.fields)

    def columnCount(self, parent=ROOT):
        return 0 if parent.isValid() or self.window is None else len(self.window.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or self.window is None:
            return None
        record, field = index.column(), index.row()
        value = self.window.rows[record][field]
        truncated = (record, field) in self.window.truncated
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole,
                    Qt.ItemDataRole.AccessibleTextRole):
            text = ('NULL (missing value)' if value is None else 'Empty string ("")' if value == ''
                    else 'NULL (text)' if value == 'NULL' else value)
            if role == Qt.ItemDataRole.DisplayRole:
                text = 'NULL' if value is None else '""' if value == '' else value
            text = bounded_text(text)
            if truncated:
                text += ' … [preview truncated to 4,096 characters]'
            if role == Qt.ItemDataRole.AccessibleTextRole:
                name = bounded_text(self.window.fields[field], 300)
                return (f'View row {self.window.record_offset + record + 1:,}, '
                        f'field {self.window.field_offset + field + 1:,} ({name}): {text}')
            return text
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole or self.window is None:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return f'{self.window.record_offset + section + 1:,}'
        return bounded_text(self.window.fields[section], 300)


class TransposeTable(AccessibleTableView):
    def keyPressEvent(self, event):
        if self.parent().navigate_key(event.key(), event.modifiers()):
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if self.parent().job is not None:
            event.accept()
            return
        super().mousePressEvent(event)


class TransposeDialog(QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.closed = False
        self.context = self.result = self.job = self.operation = self.request = None
        self.record = self.field = 0
        self.stopped = False
        self.focus_first_window = True
        current = owner.table.currentIndex()
        if current.isValid():
            self.record = owner.model.offset + current.row()
            name = owner.model.headers[current.column()]
            columns = owner.paste_columns()
            self.field = columns.index(name) if name in columns else 0
        self.setWindowTitle('Transpose View — all current rows')
        self.resize(1000, 650)
        layout = QVBoxLayout(self)
        self.scope = QLabel('Read-only current CSV view: all filtered/sorted rows, visible fields in '
                            'table order and unsaved edits. Fields run vertically; records run '
                            'horizontally. Raw text previews preserve NULL versus empty; number/date '
                            'display formats are not applied. Long values show a bounded prefix. '
                            'Document changes refresh this view; edits continue in the ordinary table.')
        self.scope.setWordWrap(True)
        self.scope.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.scope)
        address = QHBoxLayout()
        self.record_input, self.field_input = QLineEdit(), QLineEdit()
        self.record_input.setAccessibleName('Current view row number, starting at 1')
        self.field_input.setAccessibleName('Visible field number, starting at 1')
        self.record_input.setMaxLength(30)
        self.field_input.setMaxLength(30)
        self.go_button = QPushButton('Go to Row / Field')
        for label, widget in (('View row', self.record_input), ('Field', self.field_input)):
            address.addWidget(QLabel(label))
            address.addWidget(widget)
        address.addWidget(self.go_button)
        layout.addLayout(address)
        self.table = TransposeTable(self)
        self.table.setAccessibleName('Transposed current CSV window, fields by records')
        self.table.setAccessibleDescription('Read-only transposed CSV. No window loaded.')
        self.model = TransposeModel(self.table)
        self.table.setModel(self.model)
        self.table.setEditTriggers(self.table.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.horizontalHeader().setDefaultSectionSize(145)
        layout.addWidget(self.table)
        navigation = QHBoxLayout()
        self.previous_records = QPushButton('Previous 32 Rows')
        self.next_records = QPushButton('Next 32 Rows')
        self.previous_fields = QPushButton('Previous 64 Fields')
        self.next_fields = QPushButton('Next 64 Fields')
        for button in (self.previous_records, self.next_records, self.previous_fields, self.next_fields):
            navigation.addWidget(button)
        layout.addLayout(navigation)
        self.position, self.message = QLabel(), QLabel()
        for label in (self.position, self.message):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(label)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.refresh_button = buttons.addButton('Refresh', QDialogButtonBox.ButtonRole.ActionRole)
        self.stop_button = buttons.addButton('Stop', QDialogButtonBox.ButtonRole.ActionRole)
        layout.addWidget(buttons)
        self.go_button.clicked.connect(self.go_to_address)
        self.record_input.returnPressed.connect(self.go_to_address)
        self.field_input.returnPressed.connect(self.go_to_address)
        self.previous_records.clicked.connect(lambda: self.move(-RECORDS, 0, focus=True))
        self.next_records.clicked.connect(lambda: self.move(RECORDS, 0, focus=True))
        self.previous_fields.clicked.connect(lambda: self.move(0, -FIELDS, focus=True))
        self.next_fields.clicked.connect(lambda: self.move(0, FIELDS, focus=True))
        self.refresh_button.clicked.connect(self.refresh)
        self.stop_button.clicked.connect(self.stop)
        buttons.rejected.connect(self.reject)
        self.finished.connect(self.shutdown_document)
        self.table.selectionModel().currentChanged.connect(self.cursor_changed)
        self.update_actions()

    def ready(self):
        owner = self.owner
        return (not self.closed and owner.path is not None and owner.distinct is None
                and not owner.source_changed and not any((owner.view_job, owner.save_job,
                                                         owner.range_job, owner.review_job)))

    @staticmethod
    def discard_late(future):
        if not future.cancelled() and future.exception() is None:
            value = future.result()
            result = value[0] if isinstance(value, tuple) and value else value
            if hasattr(result, 'close'):
                result.close()

    def cancel_job(self):
        if self.job is None:
            return
        job, self.job = self.job, None
        token, future = job
        token.cancel()
        future.cancel()
        future.add_done_callback(self.discard_late)
        if self.owner.transpose_job is job:
            self.owner.transpose_job = None

    def clear_result(self):
        self.model.replace()
        self.table.setAccessibleDescription('Read-only transposed CSV. No window loaded.')
        if self.result is not None:
            result, self.result = self.result, None
            result.close()
        self.position.clear()

    def start(self, operation, action, request, *, heavy=True):
        self.operation, self.request = operation, request
        self.job = self.owner.submit(action, heavy=heavy)
        self.owner.transpose_job = self.job
        self.owner.poll.start()
        self.update_actions()
        self.owner.update_status()

    def refresh(self, *_):
        if not self.ready():
            return
        self.cancel_job()
        self.clear_result()
        self.stopped = False
        self.context = view_context(self.owner)
        path, revision, fmt, selection, base_name, *_ = self.context
        base = Path(base_name)
        try:
            base_revision = file_revision(base)
        except OSError as error:
            self.message.setText(bounded_text(str(error)))
            self.stopped = True
            self.update_actions()
            return
        edits = self.owner.model.edits.copy()
        lease = self.owner.source_snapshot
        record, field = self.record, self.field

        def prepare(*, cancel):
            result = None
            try:
                check_sources(path, revision, base, base_revision, cancel)
                result = transpose.prepare_transpose(base, selection, edits, fmt=fmt, cancel=cancel)
                target_record = max(0, min(record, result.total_rows - 1))
                target_field = max(0, min(field, result.total_fields - 1))
                window = result.window(target_record // RECORDS * RECORDS,
                                       target_field // FIELDS * FIELDS, cancel=cancel)
                check_sources(path, revision, base, base_revision, cancel)
                # Keep the optional saved baseline alive through the entire job.
                _ = lease
                return result, window, target_record, target_field, base_revision
            except BaseException:
                if result is not None:
                    result.close()
                raise

        self.message.setText('Preparing the complete current view in the background…')
        self.start('prepare', prepare, self.context)

    def sync(self):
        if self.closed:
            return
        current = view_context(self.owner)
        if self.context != current or not self.ready():
            self.cancel_job()
            self.clear_result()
            changed = self.context != current
            self.context = current
            if changed:
                self.stopped = False
            if not self.ready():
                self.message.setText('Waiting for the document. Resolve external changes before refreshing.'
                                     if self.owner.source_changed else 'Waiting for the current CSV view…')
        if self.ready() and self.result is None and self.job is None and not self.stopped:
            self.refresh()
        self.update_actions()

    def load_window(self, record, field, *, focus=False):
        if self.closed or self.job or self.result is None:
            return
        result = self.result
        record = max(0, min(record, result.total_rows - 1))
        field = max(0, min(field, result.total_fields - 1))
        window = self.model.window
        if (window is not None and window.record_offset <= record < window.record_offset + len(window.rows)
                and window.field_offset <= field < window.field_offset + len(window.fields)):
            self.select_cursor(record, field, focus=focus)
            return
        path, revision, _fmt, _selection, base_name, *_ = self.context
        base, base_revision = Path(base_name), self.base_revision

        def read(*, cancel):
            check_sources(path, revision, base, base_revision, cancel)
            window = result.window(record // RECORDS * RECORDS, field // FIELDS * FIELDS, cancel=cancel)
            check_sources(path, revision, base, base_revision, cancel)
            return window

        self.message.setText('Loading the bounded transposed window…')
        self.start('window', read, (self.context, record, field, focus), heavy=False)

    def collect(self, token, future):
        if self.job is None or self.job[1] is not future:
            self.discard_late(future)
            return
        operation, request = self.operation, self.request
        self.job = None
        if self.owner.transpose_job is not None and self.owner.transpose_job[1] is future:
            self.owner.transpose_job = None
        try:
            token.check()
            if self.closed or not self.ready() or self.context != view_context(self.owner):
                raise CancelledError()
            value = future.result()
            if operation == 'prepare':
                if request != self.context:
                    raise CancelledError()
                result, window, record, field, base_revision = value
                focus = self.focus_first_window
            else:
                context, record, field, focus = request
                if context != self.context:
                    raise CancelledError()
                window = value
                base_revision = self.base_revision
            path, revision, _fmt, _selection, base_name, *_ = self.context
            check_sources(path, revision, Path(base_name), base_revision, token)
            if operation == 'prepare':
                self.result, self.base_revision = result, base_revision
                self.focus_first_window = False
            self.model.replace(window)
            self.select_cursor(record, field, focus=focus)
            self.message.setText('Read-only current view. Arrow keys cross windows; Home/End reach '
                                 'first/last record; Ctrl/⌘+Home/End reach first/last cell.')
        except (CancelledError, duckdb.Error, OSError, ValueError, RuntimeError) as error:
            self.discard_late(future)
            self.clear_result()
            self.stopped = True
            self.message.setText('Loading cancelled — Refresh to retry.' if isinstance(error, CancelledError)
                                 else bounded_text(str(error)))
        self.update_actions()

    def select_cursor(self, record, field, *, focus=False):
        window = self.model.window
        if window is None:
            return
        self.record, self.field = record, field
        index = self.model.index(field - window.field_offset, record - window.record_offset)
        if index.isValid():
            self.table.setCurrentIndex(index)
            self.table.scrollTo(index)
            if focus and self.isActiveWindow():
                self.table.setFocus(Qt.FocusReason.OtherFocusReason)
        self.show_position()

    def cursor_changed(self, current, _previous):
        window = self.model.window
        if current.isValid() and window is not None:
            self.record = window.record_offset + current.column()
            self.field = window.field_offset + current.row()
            self.show_position()
            self.update_actions()

    def show_position(self):
        window = self.model.window
        if window is None:
            return
        self.record_input.setText(str(self.record + 1 if window.total_rows else 0))
        self.field_input.setText(str(self.field + 1 if window.total_fields else 0))
        self.position.setText(f'View row {self.record + 1 if window.total_rows else 0:,} of '
                              f'{window.total_rows:,}; field {self.field + 1 if window.total_fields else 0:,} '
                              f'of {window.total_fields:,}. Buffered: {len(window.rows):,} records × '
                              f'{len(window.fields):,} fields (maximum {RECORDS * FIELDS:,} cells).')
        self.table.setAccessibleDescription(
            f'Read-only transposed CSV: {window.total_rows:,} current view rows and '
            f'{window.total_fields:,} visible fields. Bounded window: {len(window.rows):,} '
            f'records by {len(window.fields):,} fields. Fields run vertically and records '
            'horizontally. Use arrows to navigate; Home and End reach first and last records.')

    def go_to_address(self):
        if self.result is None or self.job:
            return
        try:
            record, field = int(self.record_input.text()) - 1, int(self.field_input.text()) - 1
            if not 0 <= record < self.result.total_rows or not 0 <= field < self.result.total_fields:
                raise ValueError()
        except ValueError:
            self.message.setText('Enter existing view row and visible field numbers, starting at 1.')
            return
        self.load_window(record, field, focus=True)

    def move(self, records, fields, *, focus=False):
        if self.result is not None:
            self.load_window(self.record + records, self.field + fields, focus=focus)

    def navigate_key(self, key, modifiers):
        arrows = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
                  Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1),
                  Qt.Key.Key_PageUp: (0, -FIELDS), Qt.Key.Key_PageDown: (0, FIELDS)}
        if key not in (*arrows, Qt.Key.Key_Home, Qt.Key.Key_End):
            return False
        if modifiers & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier):
            return False
        if self.job or self.result is None:
            return True
        if key in arrows:
            self.move(*arrows[key])
        else:
            last = key == Qt.Key.Key_End
            record = max(0, self.result.total_rows - 1) if last else 0
            field = self.field
            if modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
                field = max(0, self.result.total_fields - 1) if last else 0
            self.load_window(record, field)
        return True

    def stop(self):
        self.cancel_job()
        self.clear_result()
        self.stopped = True
        self.message.setText('Loading cancelled — Refresh to retry.')
        self.update_actions()
        self.owner.update_status()

    def update_actions(self):
        ready = not self.closed and self.job is None and self.result is not None
        cells = ready and self.result.total_rows > 0 and self.result.total_fields > 0
        for control in (self.record_input, self.field_input, self.go_button):
            control.setEnabled(cells)
        # Keep keyboard focus while a navigation window is reading. Disabling a
        # focused widget moves focus to another control at every buffer edge.
        self.table.setEnabled(not self.closed and self.result is not None)
        self.previous_records.setEnabled(cells and self.record > 0)
        self.next_records.setEnabled(cells and self.record + 1 < self.result.total_rows)
        self.previous_fields.setEnabled(cells and self.field > 0)
        self.next_fields.setEnabled(cells and self.field + 1 < self.result.total_fields)
        self.refresh_button.setEnabled(self.ready() and self.job is None)
        self.stop_button.setEnabled(self.job is not None)
        if self.job and not self.job[1].running() and not self.job[1].done():
            self.message.setText('Queued: preparing transposed view…')

    def shutdown_document(self, *_):
        if self.closed:
            return
        self.closed = True
        self.cancel_job()
        self.clear_result()
        self.context = None

"""Explicit saved-file mappings and owned, cancellable comparison snapshots."""

from concurrent.futures import CancelledError
from pathlib import Path
from threading import Lock

import duckdb
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from csv_workbench import compare
from csv_workbench.accessibility import AccessibleTableView
from csv_workbench.core import PAGE_SIZE, file_revision, read_columns
from csv_workbench.transform_ui import bounded_text

ROOT = QModelIndex()
LIST_ROWS = 100


def comparison_context(owner):
    saved = owner.saved_edits
    return (owner.path, owner.revision, owner.csv_format, owner.source_snapshot,
            saved.store if saved is not None else None,
            saved.versions if saved is not None else (),
            saved.schema if saved is not None else None, owner.clean_pos)


def check_context(owner, context):
    if owner.source_changed or comparison_context(owner) != context:
        raise ValueError('The saved CSV or its format changed. Close and configure a new comparison.')
    if file_revision(context[0]) != context[1]:
        raise ValueError('The saved CSV changed. Close and configure a new comparison.')


def check_sources(paths, revisions, cancel):
    cancel.check()
    if tuple(map(file_revision, paths)) != revisions:
        raise ValueError('A source CSV changed. Close and configure a new comparison.')
    cancel.check()


def changed_cells(result, rows):
    return tuple(frozenset(result.changed_columns(row)) for row in rows)


def close_after(result, futures):
    futures = tuple(dict.fromkeys(futures))
    if not futures:
        result.close()
        return
    remaining, lock = [len(futures)], Lock()

    def finished(_future):
        with lock:
            remaining[0] -= 1
            if not remaining[0]:
                result.close()

    for future in futures:
        future.add_done_callback(finished)


class ComparisonModel(QAbstractTableModel):
    """Only one bounded page is resident; raw values remain read-only."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.headers, self.rows, self.changes = [], [], ()
        self.offset = 0
        self.editable = False

    def replace(self, page, changes, offset):
        headers, rows, _ = page
        self.beginResetModel()
        self.headers, self.rows, self.changes, self.offset = headers, rows, changes, offset
        self.endResetModel()

    def rowCount(self, parent=ROOT):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=ROOT):
        return 0 if parent.isValid() else len(self.headers)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        value = self.rows[index.row()][index.column()]
        if role == Qt.ItemDataRole.BackgroundRole and index.column() in self.changes[index.row()]:
            return QBrush(QColor('#fff0ce'))
        if role == Qt.ItemDataRole.ToolTipRole:
            return bounded_text('NULL (missing value)' if value is None else
                                'Empty string ("")' if value == '' else str(value))
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            return 'NULL' if value is None else ('""' if value == '' else str(value))
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        return self.headers[section] if orientation == Qt.Orientation.Horizontal else f'{self.offset + section + 1:,}'


class PagedList(QWidget):
    """Keep wide mapping metadata out of the native Accessibility item tree."""

    def __init__(self, title):
        super().__init__()
        self.items, self.offset = [], 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel(title))
        self.search = QLineEdit()
        self.search.setPlaceholderText('Find column or mapping…')
        self.search.setAccessibleName('Find ' + title)
        layout.addWidget(self.search)
        self.list = QListWidget()
        self.list.setAccessibleName(title)
        layout.addWidget(self.list)
        navigation = QHBoxLayout()
        self.previous, self.next = QPushButton('←'), QPushButton('→')
        self.previous.setAccessibleName('Previous 100 ' + title)
        self.next.setAccessibleName('Next 100 ' + title)
        self.position = QLabel()
        self.position.setTextFormat(Qt.TextFormat.PlainText)
        for control in (self.previous, self.next, self.position):
            navigation.addWidget(control)
        layout.addLayout(navigation)
        self.search.textChanged.connect(self.filter_changed)
        self.previous.clicked.connect(lambda: self.move(-LIST_ROWS))
        self.next.clicked.connect(lambda: self.move(LIST_ROWS))

    def filtered(self):
        text = self.search.text().casefold()
        return [(label, value) for label, value in self.items if text in label.casefold()]

    def set_items(self, items):
        self.items = items
        self.render()

    def filter_changed(self):
        self.offset = 0
        self.render()

    def move(self, step):
        self.offset = max(0, self.offset + step)
        self.render()

    def render(self):
        items = self.filtered()
        self.offset = min(self.offset, max(0, ((len(items) - 1) // LIST_ROWS) * LIST_ROWS))
        self.list.clear()
        for label, value in items[self.offset:self.offset + LIST_ROWS]:
            item = QListWidgetItem(bounded_text(label, 300), self.list)
            item.setData(Qt.ItemDataRole.UserRole, value)
        if self.list.count():
            self.list.setCurrentRow(0)
        self.previous.setEnabled(self.offset > 0)
        self.next.setEnabled(self.offset + LIST_ROWS < len(items))
        self.position.setText(f'{self.offset + 1 if items else 0:,}–'
                              f'{min(self.offset + LIST_ROWS, len(items)):,} of {len(items):,}')

    def reveal(self, value):
        items = self.filtered()
        match = next((index for index, (_, data) in enumerate(items) if data == value), None)
        if match is not None:
            self.offset = (match // LIST_ROWS) * LIST_ROWS
            self.render()
            self.list.setCurrentRow(match - self.offset)


class ComparisonDialog(QDialog):
    def __init__(self, owner, right, right_format, *, context=None):
        super().__init__(owner)
        self.owner = owner
        self.context = context or comparison_context(owner)
        check_context(owner, self.context)
        self.paths = self.context[0], Path(right)
        self.formats = self.context[2], right_format
        self.revisions = tuple(map(file_revision, self.paths))
        self.schemas = None
        self.mapping_entries = []
        self.result = self.job = self.operation = self.request = None
        self.readers = []
        self.offset, self.more, self.closed, self.generation = 0, False, False, 0
        self.destination = None
        self.setWindowTitle('Compare Saved CSV — map columns')
        self.resize(1000, 700)
        layout = QVBoxLayout(self)
        self.scope = QLabel(
            'Saved files only, every row. Table filters, sorting and unsaved edits are ignored. '
            'Keys are exact, unique tuples; every component must be nonempty and non-NULL. '
            'Values use exact Unicode text: NULL and empty strings differ.')
        self.sources = QLabel('Before: ' + bounded_text(str(self.paths[0]), 512) +
                              '\nAfter: ' + bounded_text(str(self.paths[1]), 512))
        self.message = QLabel('Reading saved column names in the background…')
        for label in (self.scope, self.sources, self.message):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(label)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack)
        self.mapping = QWidget()
        mapping_layout = QVBoxLayout(self.mapping)
        lists = QHBoxLayout()
        self.left_picker = PagedList('Before: unmapped columns')
        self.right_picker = PagedList('After: unmapped columns')
        self.left_fields, self.right_fields = self.left_picker.list, self.right_picker.list
        for picker in (self.left_picker, self.right_picker):
            picker.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
            lists.addWidget(picker)
        mapping_layout.addLayout(lists)
        controls = QHBoxLayout()
        self.add_key, self.add_value = QPushButton('Map Key Pair'), QPushButton('Map Value Pair')
        self.ignore_left, self.ignore_right = QPushButton('Ignore Before'), QPushButton('Ignore After')
        for button in (self.add_key, self.add_value, self.ignore_left, self.ignore_right):
            controls.addWidget(button)
        mapping_layout.addLayout(controls)
        self.mapping_picker = PagedList('Explicit key, value and ignored-column mappings')
        self.mappings = self.mapping_picker.list
        self.mappings.setMaximumHeight(170)
        mapping_layout.addWidget(self.mapping_picker)
        movement = QHBoxLayout()
        self.remove = QPushButton('Remove Mapping')
        self.up, self.down = QPushButton('Move Up'), QPushButton('Move Down')
        for button in (self.remove, self.up, self.down):
            movement.addWidget(button)
        self.reload = QPushButton('Read Column Names')
        movement.addWidget(self.reload)
        mapping_layout.addLayout(movement)
        self.mapping_notice = QLabel()
        self.mapping_notice.setTextFormat(Qt.TextFormat.PlainText)
        self.mapping_notice.setWordWrap(True)
        mapping_layout.addWidget(self.mapping_notice)
        self.stack.addWidget(self.mapping)
        self.results = QWidget()
        result_layout = QVBoxLayout(self.results)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        result_layout.addWidget(self.summary)
        self.table = AccessibleTableView(self)
        self.model = ComparisonModel(self.table)
        self.table.setModel(self.model)
        self.table.setEditTriggers(self.table.EditTrigger.NoEditTriggers)
        result_layout.addWidget(self.table)
        navigation = QHBoxLayout()
        self.previous, self.next = QPushButton('Previous Page'), QPushButton('Next Page')
        self.previous_difference = QPushButton('Previous Difference')
        self.next_difference = QPushButton('Next Difference')
        self.position = QLabel()
        self.position.setTextFormat(Qt.TextFormat.PlainText)
        for control in (self.previous, self.next, self.previous_difference,
                        self.next_difference, self.position):
            navigation.addWidget(control)
        result_layout.addLayout(navigation)
        self.export_button = QPushButton('Export All Differences…')
        result_layout.addWidget(self.export_button)
        self.stack.addWidget(self.results)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.compare_button = buttons.addButton('Compare', QDialogButtonBox.ButtonRole.ActionRole)
        self.stop_button = buttons.addButton('Cancel Operation', QDialogButtonBox.ButtonRole.ActionRole)
        layout.addWidget(buttons)
        buttons.rejected.connect(self.reject)
        self.compare_button.clicked.connect(self.start_comparison)
        self.stop_button.clicked.connect(self.stop)
        self.reload.clicked.connect(self.discover)
        self.add_key.clicked.connect(lambda: self.add_pair('key'))
        self.add_value.clicked.connect(lambda: self.add_pair('value'))
        self.ignore_left.clicked.connect(lambda: self.ignore('left'))
        self.ignore_right.clicked.connect(lambda: self.ignore('right'))
        self.remove.clicked.connect(self.remove_mapping)
        self.up.clicked.connect(lambda: self.move_mapping(-1))
        self.down.clicked.connect(lambda: self.move_mapping(1))
        self.previous.clicked.connect(lambda: self.load_page(max(0, self.offset - PAGE_SIZE)))
        self.next.clicked.connect(lambda: self.load_page(self.offset + len(self.model.rows)))
        self.previous_difference.clicked.connect(lambda: self.navigate(-1))
        self.next_difference.clicked.connect(lambda: self.navigate(1))
        self.export_button.clicked.connect(self.export)
        self.table.selectionModel().currentChanged.connect(self.update_actions)
        self.finished.connect(self.shutdown_document)
        self.discover()

    def active(self):
        return self.owner.workspace is None or self.owner.workspace.tabs.currentWidget() is self.owner

    def unchanged(self):
        check_context(self.owner, self.context)
        check_sources(self.paths, self.revisions, _Check())

    def entries(self):
        return list(self.mapping_entries)

    def append(self, role, left, right):
        self.mapping_entries.append((role, left, right))

    def render_mappings(self):
        items = []
        for index, (role, left, right) in enumerate(self.mapping_entries):
            label = 'Key' if role == 'key' else 'Value' if role == 'value' else 'Ignored'
            items.append((label + ': ' + (left or '—') + ' → ' + (right or '—'), index))
        self.mapping_picker.set_items(items)

    def refresh_fields(self):
        used_left = {left for _, left, _ in self.entries() if left is not None}
        used_right = {right for _, _, right in self.entries() if right is not None}
        for picker, names, used in ((self.left_picker, self.schemas[0], used_left),
                                    (self.right_picker, self.schemas[1], used_right)):
            picker.set_items([(name, name) for name in names if name not in used])
        self.render_mappings()
        self.update_actions()

    def default_mapping(self):
        self.mapping_entries.clear()
        available = set(self.schemas[1])
        common = [name for name in self.schemas[0] if name in available]
        for index, name in enumerate(common):
            self.append('value' if index else 'key', name, name)
        self.refresh_fields()

    def add_pair(self, role):
        if self.job or self.schemas is None:
            return
        left, right = self.left_fields.selectedItems(), self.right_fields.selectedItems()
        if len(left) != 1 or len(right) != 1:
            self.message.setText('Select exactly one unmapped column on each side to map a pair.')
            return
        self.append(role, left[0].data(Qt.ItemDataRole.UserRole), right[0].data(Qt.ItemDataRole.UserRole))
        self.refresh_fields()

    def ignore(self, side):
        fields = self.left_fields if side == 'left' else self.right_fields
        for item in fields.selectedItems():
            name = item.data(Qt.ItemDataRole.UserRole)
            self.append('ignore', name if side == 'left' else None, name if side == 'right' else None)
        self.refresh_fields()

    def remove_mapping(self):
        if not self.job:
            item = self.mappings.currentItem()
            if item is not None:
                self.mapping_entries.pop(item.data(Qt.ItemDataRole.UserRole))
            if self.schemas is not None:
                self.refresh_fields()

    def move_mapping(self, step):
        item = self.mappings.currentItem()
        row = item.data(Qt.ItemDataRole.UserRole) if item is not None else -1
        target = row + step
        if not self.job and row >= 0 and 0 <= target < len(self.mapping_entries):
            entries = self.mapping_entries
            entries[row], entries[target] = entries[target], entries[row]
            self.render_mappings()
            self.mapping_picker.reveal(target)
            self.update_actions()

    def spec(self):
        entries = self.entries()
        value = compare.ComparisonSpec(
            keys=tuple(compare.ColumnPair(left, right) for role, left, right in entries if role == 'key'),
            columns=tuple(compare.ColumnPair(left, right) for role, left, right in entries if role == 'value'),
            ignored_left=tuple(left for role, left, _ in entries if role == 'ignore' and left is not None),
            ignored_right=tuple(right for role, _, right in entries if role == 'ignore' and right is not None))
        value.validate(*self.schemas)
        return value

    @staticmethod
    def discard_late(future):
        if not future.cancelled() and future.exception() is None:
            value = future.result()
            result = value[0] if isinstance(value, tuple) and value else value
            if hasattr(result, 'close'):
                result.close()

    def start(self, operation, action, *, request=None, heavy=True):
        if self.closed or self.job or self.owner.compare_job:
            self.clear_destination()
            self.message.setText('Finish the current comparison operation before starting another.')
            return False
        self.readers[:] = [future for future in self.readers if not future.done()]
        self.operation, self.request = operation, request
        self.job = self.owner.submit(action, heavy=heavy)
        self.owner.compare_job = self.job
        self.owner.poll.start()
        self.update_actions()
        self.owner.update_status()
        return True

    def discover(self):
        if self.closed or self.job or self.result is not None:
            return
        try:
            self.unchanged()
        except (OSError, ValueError) as error:
            self.message.setText(bounded_text(str(error)))
            self.update_actions()
            return
        paths, formats, revisions = self.paths, self.formats, self.revisions

        def schema(*, cancel):
            check_sources(paths, revisions, cancel)
            values = tuple(read_columns(path, fmt=fmt, cancel=cancel)
                           for path, fmt in zip(paths, formats, strict=True))
            check_sources(paths, revisions, cancel)
            return values

        self.message.setText('Reading saved column names in the background…')
        self.start('schema', schema)

    def start_comparison(self):
        if self.closed or self.job or not self.active() or self.schemas is None or self.result:
            return
        try:
            self.unchanged()
            spec = self.spec()
        except (OSError, ValueError) as error:
            self.message.setText(bounded_text(str(error)))
            return
        paths, formats, revisions = self.paths, self.formats, self.revisions

        def calculate(*, cancel):
            check_sources(paths, revisions, cancel)
            result, counts, page = compare.compare_csv(
                *paths, spec=spec, left_format=formats[0], right_format=formats[1], cancel=cancel)
            try:
                changes = changed_cells(result, page[1])
                check_sources(paths, revisions, cancel)
                return result, counts, page, changes
            except BaseException:
                result.close()
                raise

        self.message.setText('Comparing every saved row with the explicit mappings…')
        self.start('compare', calculate, request=spec)

    def apply_page(self, page, changes, offset, target=None):
        self.offset, self.more = offset, page[2]
        self.model.replace(page, changes, offset)
        if page[1]:
            row = max(0, min((target - offset) if target is not None else 0, len(page[1]) - 1))
            columns = changes[row]
            self.table.setCurrentIndex(self.model.index(row, min(columns) if columns else 0))
        self.position.setText(f'Differences {offset + 1 if page[1] else 0:,}–{offset + len(page[1]):,}')

    def load_page(self, offset, target=None):
        if self.closed or self.job or self.result is None:
            return
        result = self.result

        def read(*, cancel):
            page = result.page(offset, cancel=cancel, limit=PAGE_SIZE)
            changes = changed_cells(result, page[1])
            cancel.check()
            return page, changes

        self.message.setText('Loading the comparison snapshot page…')
        self.start('page', read, request=(offset, target), heavy=False)

    def navigate(self, step):
        if self.result is None or self.job or not self.model.rows:
            return
        current = self.table.currentIndex()
        target = self.offset + (current.row() if current.isValid() else 0) + step
        if not 0 <= target < self.result.total_rows:
            return
        if self.offset <= target < self.offset + len(self.model.rows):
            row = target - self.offset
            columns = self.model.changes[row]
            self.table.setCurrentIndex(self.model.index(row, min(columns) if columns else 0))
        else:
            self.load_page((target // PAGE_SIZE) * PAGE_SIZE, target)

    def export(self):
        if self.closed or self.job or self.result is None or not self.active():
            return
        if self.owner.write_destination is not None or self.owner.save_job or self.owner.export_job:
            self.message.setText('Finish the current file write before exporting this comparison.')
            return
        result = self.result
        output_format = self.owner.configure_export_format()
        if output_format is None or self.closed or result is not self.result or not self.active():
            return
        extension = '.tsv' if output_format.delimiter == '\t' else '.csv'
        filename, _ = QFileDialog.getSaveFileName(
            self, 'Export all comparison differences',
            str(self.paths[0].with_name(self.paths[0].stem + '-differences' + extension)),
            'TSV (*.tsv)' if extension == '.tsv' else 'CSV (*.csv)')
        if not filename or self.closed or result is not self.result or not self.active():
            return
        destination = Path(filename)
        workspace = self.owner.workspace
        if workspace and workspace.destination_busy(destination, except_document=self.owner):
            self.message.setText('The destination is open or being written in another tab.')
            return
        self.destination = self.owner.write_destination = destination

        def write(*, cancel):
            return compare.export_comparison(result, destination, output_format=output_format, cancel=cancel)

        self.message.setText('Exporting every difference in this snapshot, including unloaded rows…')
        self.start('export', write)

    def collect(self, token, future):
        self.readers[:] = [reader for reader in self.readers if not reader.done()]
        if self.job is None or self.job[1] is not future:
            self.discard_late(future)
            return
        operation, request = self.operation, self.request
        self.job = None
        if self.owner.compare_job is not None and self.owner.compare_job[1] is future:
            self.owner.compare_job = None
        self.clear_destination()
        try:
            if operation != 'export':
                token.check()
            if operation in ('schema', 'compare'):
                self.unchanged()
            value = future.result()
            if operation == 'schema':
                self.schemas = value
                self.default_mapping()
                self.message.setText('Review key/value mappings and explicitly ignore unused fields, then Compare.')
            elif operation == 'compare':
                if request != self.spec():
                    raise ValueError('The mappings changed. Run the comparison again.')
                self.result, counts, page, changes = value
                self.stack.setCurrentWidget(self.results)
                self.setWindowTitle('Saved CSV differences — snapshot')
                self.summary.setText(' • '.join(f'{name}: {counts.get(name, 0):,}'
                                               for name in ('Added', 'Removed', 'Changed')) +
                                     '\nRead-only saved-file snapshot. Highlighted before/after cells differ. '
                                     'Later source changes do not alter this snapshot.')
                self.apply_page(page, changes, 0)
                self.message.setText('Comparison complete. Export includes every difference, not just this page.')
                # The accepted result is a separate immutable saved-file
                # snapshot. Do not retain the document's old edit store or
                # potentially multi-gigabyte Undo baseline through its context.
                self.context = None
            elif operation == 'page':
                self.apply_page(*value, *request)
                self.message.setText('Read-only comparison snapshot; NULL and empty strings remain distinct.')
            else:
                self.message.setText(f'Exported all {value:,} differences.')
        except (CancelledError, duckdb.Error, OSError, ValueError, RuntimeError) as error:
            self.discard_late(future)
            if operation == 'compare' and self.result is not None:
                self.result = None
                self.stack.setCurrentWidget(self.mapping)
                self.model.replace(([], [], False), (), 0)
            self.message.setText('Operation cancelled' if isinstance(error, CancelledError) else bounded_text(str(error)))
        self.update_actions()

    def clear_destination(self, defer=None):
        owner, destination = self.owner, self.destination

        def release(_future=None):
            # Only Python reservation state is touched; no Qt methods are called
            # from a completing worker, including after its dialog was deleted.
            if destination is not None and owner.write_destination == destination:
                owner.write_destination = None

        if defer is not None and not defer.done():
            defer.add_done_callback(release)
        else:
            release()
        self.destination = None

    def stop(self):
        self.readers[:] = [future for future in self.readers if not future.done()]
        deferred = None
        if self.job:
            job, self.job = self.job, None
            token, future = job
            token.cancel()
            future.cancel()
            future.add_done_callback(self.discard_late)
            if self.operation in ('page', 'export'):
                self.readers.append(future)
            if self.operation == 'export':
                deferred = future
            if self.owner.compare_job is job:
                self.owner.compare_job = None
        self.clear_destination(defer=deferred)
        self.message.setText('Operation cancelled')
        self.update_actions()
        self.owner.update_status()

    def update_actions(self, *_):
        self.readers[:] = [future for future in self.readers if not future.done()]
        busy = self.job is not None
        ready = not busy and not self.closed
        for control in (self.left_fields, self.right_fields, self.mappings, self.add_key,
                        self.add_value, self.ignore_left, self.ignore_right, self.remove,
                        self.up, self.down, self.reload):
            control.setEnabled(ready)
        valid = False
        if ready and self.schemas is not None and self.result is None:
            try:
                self.unchanged()
                self.spec()
                valid = True
                self.mapping_notice.setText('Every column is mapped or explicitly ignored. Ready to compare.')
            except (OSError, ValueError) as error:
                self.mapping_notice.setText(bounded_text(str(error)))
        self.compare_button.setEnabled(ready and self.active() and valid)
        self.compare_button.setVisible(self.result is None)
        self.stop_button.setEnabled(busy)
        self.previous.setEnabled(ready and self.result is not None and self.offset > 0)
        self.next.setEnabled(ready and self.result is not None and self.more)
        row = self.table.currentIndex().row()
        ordinal = self.offset + max(0, row)
        self.previous_difference.setEnabled(ready and self.result is not None and ordinal > 0)
        self.next_difference.setEnabled(ready and self.result is not None and
                                        ordinal + 1 < self.result.total_rows)
        self.export_button.setEnabled(ready and self.active() and self.result is not None)
        if busy and not self.job[1].running() and not self.job[1].done():
            self.message.setText('Queued: comparison ' + self.operation + '…')

    def shutdown_document(self, *_):
        if self.closed:
            return
        self.closed = True
        self.stop()
        if self.result is not None:
            result, self.result = self.result, None
            close_after(result, self.readers)


class _Check:
    @staticmethod
    def check():
        pass

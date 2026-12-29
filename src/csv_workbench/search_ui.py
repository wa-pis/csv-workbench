"""Transient search controls and bounded background viewport highlighting."""

from collections import Counter
from concurrent.futures import CancelledError

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from csv_workbench.core import Cancellation
from csv_workbench.search import SearchSpec, match_cells

HIGHLIGHT_CELLS = 4096
HIGHLIGHT_BYTES = 4 * 2**20
HIGHLIGHT_CACHE_CELLS = 65536
COLOR_ROLES = [Qt.ItemDataRole.BackgroundRole, Qt.ItemDataRole.ForegroundRole]


class SearchControls(QWidget):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.headers = ()
        self.ambiguous = set()
        self.columns = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.match_case = QCheckBox('Match case')
        self.whole_word = QCheckBox('Whole word')
        self.regex = QCheckBox('Regex')
        self.whole_word.setToolTip('Word neighbours are Unicode letters, marks, numbers or underscore.')
        self.regex.setToolTip(
            'RE2 syntax: captures are supported; lookaround and pattern backreferences are not. '
            'Replacement captures use \\g<name> or \\g<1>.'
        )
        for name, checkbox in (('search-match-case', self.match_case),
                               ('search-whole-word', self.whole_word),
                               ('search-regex', self.regex)):
            checkbox.setObjectName(name)
            checkbox.toggled.connect(self.changed)
            layout.addWidget(checkbox)
        self.scope_button = QPushButton()
        self.scope_button.setObjectName('search-columns')
        self.scope_button.setAccessibleName('Choose visible search columns')
        self.scope_button.clicked.connect(self.choose_columns)
        layout.addWidget(self.scope_button)
        layout.addStretch()
        self.update_label()

    def options(self):
        return (self.match_case.isChecked(), self.whole_word.isChecked(),
                self.regex.isChecked(), self.columns)

    def set_options(self, options):
        previous = self.options()
        blocked = self.blockSignals(True)
        try:
            match_case, whole_word, regex, columns = options
            self.match_case.setChecked(match_case)
            self.whole_word.setChecked(whole_word)
            self.regex.setChecked(regex)
            self.columns = columns
            self.update_label()
        finally:
            self.blockSignals(blocked)
        if self.options() != previous:
            self.changed.emit()

    def set_columns(self, headers):
        self.headers = tuple(headers)
        self.ambiguous = {name for name, count in Counter(self.headers).items() if count > 1}
        if self.columns is not None:
            self.set_scope(tuple(name for name in self.columns if name in self.headers))

    def set_scope(self, columns):
        if columns is not None:
            columns = tuple(columns)
        if columns != self.columns:
            self.columns = columns
            self.update_label()
            self.changed.emit()

    def update_label(self):
        self.scope_button.setText('Columns: all visible' if self.columns is None
                                  else f'Columns: {len(self.columns)} selected')

    def scope_error(self):
        if self.columns == ():
            return 'Choose at least one visible column.'
        if self.columns is not None and set(self.columns).difference(self.headers):
            return 'Choose columns that are visible in the current view.'
        if self.columns is not None and self.ambiguous.intersection(self.columns):
            return 'Use unique SQL aliases before selecting duplicate column names.'
        return ''

    def spec(self, text):
        if error := self.scope_error():
            raise ValueError(error)
        return SearchSpec(text, *self.options()[:3], columns=self.columns)

    def choose_columns(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Search visible columns')
        layout = QVBoxLayout(dialog)
        all_visible = QCheckBox('All visible columns')
        all_visible.setChecked(self.columns is None)
        layout.addWidget(all_visible)
        if self.ambiguous:
            notice = QLabel('Duplicate column names require unique SQL aliases for an explicit scope. '
                            'All visible columns can still be searched.')
            notice.setWordWrap(True)
            layout.addWidget(notice)
        columns = QListWidget()
        for name in self.headers:
            item = QListWidgetItem(name, columns)
            item.setCheckState(Qt.CheckState.Checked if name not in self.ambiguous and (
                self.columns is None or name in self.columns)
                               else Qt.CheckState.Unchecked)
            if name in self.ambiguous:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled & ~Qt.ItemFlag.ItemIsUserCheckable)
                item.setToolTip('Give this SQL result column a unique alias before selecting it.')
        layout.addWidget(columns)
        clear = QPushButton('Clear selection')
        layout.addWidget(clear)
        error = QLabel()
        error.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply
                                  | QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(buttons)

        def selected():
            return tuple(columns.item(i).text() for i in range(columns.count())
                         if columns.item(i).checkState() == Qt.CheckState.Checked
                         and columns.item(i).text() not in self.ambiguous)

        def update():
            columns.setEnabled(not all_visible.isChecked())
            valid = all_visible.isChecked() or bool(selected())
            error.setText('' if valid else 'Choose at least one visible column.')
            buttons.button(QDialogButtonBox.StandardButton.Apply).setEnabled(valid)

        def clear_columns():
            all_visible.setChecked(False)
            for i in range(columns.count()):
                columns.item(i).setCheckState(Qt.CheckState.Unchecked)

        clear.clicked.connect(clear_columns)
        all_visible.toggled.connect(update)
        columns.itemChanged.connect(update)
        buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        update()
        if dialog.exec():
            self.set_scope(None if all_visible.isChecked() else selected())
        dialog.deleteLater()


def highlight_cells(values, spec, *, cancel):
    """Only this worker invokes the shared matching engine."""
    return match_cells(values, spec, cancel=cancel)


def search_kwargs(spec):
    """Keep default literal calls compatible with existing result adapters."""
    return {'search': spec} if (spec.match_case or spec.whole_word or spec.regex
                               or spec.columns is not None) else {}


class SearchHighlights(QObject):
    state_changed = Signal()

    def __init__(self, owner, table, executor, specification, report_error):
        super().__init__(owner)
        self.table, self.model, self.executor = table, table.model(), executor
        self.specification, self.report_error = specification, report_error
        self.generation = 0
        self.job = None
        self.pending = False
        self.closed = False
        self.covered = set()
        self.debounce = QTimer(self, interval=70, singleShot=True)
        self.debounce.timeout.connect(self.start)
        self.poll = QTimer(self, interval=30)
        self.poll.timeout.connect(self.collect)
        self.model.modelAboutToBeReset.connect(self.invalidate)
        self.model.rowsAboutToBeRemoved.connect(self.invalidate)
        self.model.modelReset.connect(self.invalidate)
        self.model.rowsInserted.connect(self.invalidate)
        self.model.rowsRemoved.connect(self.invalidate)
        self.model.dataChanged.connect(self.content_changed)
        for view in (table, table.pinned):
            view.viewport().installEventFilter(self)
            view.verticalScrollBar().valueChanged.connect(self.invalidate)
            view.horizontalScrollBar().valueChanged.connect(self.invalidate)
            header = view.horizontalHeader()
            header.sectionMoved.connect(self.invalidate)
            header.sectionResized.connect(self.invalidate)
            header.geometriesChanged.connect(self.invalidate)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide):
            self.invalidate()
        return super().eventFilter(watched, event)

    def content_changed(self, _top, _bottom, roles):
        if not roles or any(role not in COLOR_ROLES for role in roles):
            self.invalidate()

    def publish(self, cells):
        self.model.find_cells = frozenset(cells)
        for view in (self.table, self.table.pinned):
            view.viewport().update()

    @property
    def busy(self):
        return self.pending or (self.job is not None and not self.job[0].cancelled)

    def cancel(self):
        self.generation += 1
        self.pending = False
        self.covered.clear()
        self.debounce.stop()
        if self.job is not None:
            token, future, *_ = self.job
            token.cancel()
            future.cancel()
        self.publish(())
        self.state_changed.emit()

    def invalidate(self, *_):
        if self.closed:
            return
        self.cancel()
        try:
            if self.specification() is None:
                return
        except ValueError as error:
            self.report_error(str(error))
            return
        self.pending = True
        self.debounce.start()
        self.state_changed.emit()

    def snapshot(self, spec):
        allowed = set(self.model.headers if spec.columns is None else spec.columns)
        cells, values, seen = [], [], set()
        used = 0
        for view in (self.table.pinned, self.table):
            if not view.isVisible():
                continue
            viewport = view.viewport()
            top = view.rowAt(0)
            if top < 0:
                continue
            bottom = view.rowAt(max(0, viewport.height() - 1))
            if bottom < 0:
                bottom = self.model.rowCount() - 1
            left = self.table.pinned.width() if view is self.table and self.table.pinned.isVisible() else 0
            header = view.horizontalHeader()
            columns = []
            position = left
            while position < viewport.width():
                column = view.columnAt(position)
                if column < 0:
                    break
                if (not view.isColumnHidden(column)
                        and self.model.headers[column] in allowed
                        and header.sectionViewportPosition(column) + header.sectionSize(column) > left):
                    columns.append(column)
                position = max(position + 1, header.sectionViewportPosition(column) + header.sectionSize(column))
            for row in range(top, bottom + 1):
                for column in columns:
                    key = self.model.offset + row, column
                    if key in seen or key in self.covered:
                        continue
                    seen.add(key)
                    value = self.model.cell_value(self.model.index(row, column))
                    value = None if value is None else str(value)
                    size = 0 if value is None else len(value) * 4
                    if size > HIGHLIGHT_BYTES:
                        raise ValueError('A cell exceeds the highlight size limit; use Next or Previous.')
                    if len(self.covered) + len(cells) >= HIGHLIGHT_CACHE_CELLS:
                        return tuple(cells), tuple(values), False, 'Highlight cache limit reached; use Next or Previous.'
                    if len(cells) >= HIGHLIGHT_CELLS or used + size > HIGHLIGHT_BYTES:
                        return tuple(cells), tuple(values), True, ''
                    cells.append(key)
                    values.append(value)
                    used += size
        return tuple(cells), tuple(values), False, ''

    def start(self):
        if self.closed or not self.pending:
            return
        if self.job is not None:
            self.poll.start()
            return
        self.pending = False
        try:
            spec = self.specification()
            if spec is None:
                self.state_changed.emit()
                return
            cells, values, more, notice = self.snapshot(spec)
        except ValueError as error:
            self.covered.clear()
            self.publish(())
            self.report_error(str(error))
            self.state_changed.emit()
            return
        if not cells:
            if notice:
                self.report_error(notice)
            self.state_changed.emit()
            return
        token = Cancellation()
        future = self.executor.submit(highlight_cells, values, spec, cancel=token)
        self.job = token, future, self.generation, cells, more, notice
        self.poll.start()
        self.state_changed.emit()

    def collect(self):
        if self.job is None or not self.job[1].done():
            return
        token, future, generation, cells, more, notice = self.job
        self.job = None
        self.poll.stop()
        try:
            flags = future.result()
            token.check()
            if not self.closed and generation == self.generation:
                self.covered.update(cells)
                self.publish((*self.model.find_cells,
                              *(cell for cell, matched in zip(cells, flags, strict=True) if matched)))
                self.pending = self.pending or more
                if notice:
                    self.report_error(notice)
        except CancelledError:
            pass
        except (OSError, ValueError, RuntimeError) as error:
            if not self.closed and generation == self.generation:
                self.covered.clear()
                self.publish(())
                self.report_error(str(error))
        if self.pending and not self.closed:
            self.debounce.start(0)
        self.state_changed.emit()

    def known_match(self, row, column):
        if self.closed:
            return
        local = row - self.model.offset
        if 0 <= local < self.model.rowCount():
            index = self.model.index(local, column)
            if any(view.isVisible() and view.viewport().rect().intersects(view.visualRect(index))
                   for view in (self.table, self.table.pinned)):
                cells = set(self.model.find_cells)
                if len(cells) >= HIGHLIGHT_CACHE_CELLS:
                    cells.pop()
                self.publish((*cells, (row, column)))

    def close(self):
        self.closed = True
        self.cancel()
        self.poll.stop()

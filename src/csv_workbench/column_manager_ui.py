"""Virtual, staged column-layout controls using known view metadata only."""

from dataclasses import replace

from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QModelIndex,
    QSortFilterProxyModel,
    Qt,
    Signal,
)
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from csv_workbench.accessibility import AccessibleTableView

ROOT_INDEX = QModelIndex()


class ColumnLayoutModel(QAbstractTableModel):
    """One metadata record per source column, with no source-row access."""

    NAME, VALIDATION, SORT, PIN = range(4)
    changed = Signal()
    message = Signal(str)

    def __init__(self, headers, selection, parent=None):
        super().__init__(parent)
        self.headers = tuple(headers)
        self.original = selection
        self.names = selection.ordered_columns(self.headers)
        self.search_names = {name: name.casefold() for name in self.headers}
        self.visible = set(self.headers if selection.visible_columns is None
                           else selection.visible_columns)
        self.pins = set(selection.pinned_columns)
        self.rules = {name: (kind, nullable) for name, kind, nullable in selection.column_types}
        self.sort_types = dict(selection.sort_types)

    def rowCount(self, parent=ROOT_INDEX):
        return 0 if parent.isValid() else len(self.names)

    def columnCount(self, parent=ROOT_INDEX):
        return 0 if parent.isValid() else 4

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Vertical:
            return section + 1
        return ('Column / Visible', 'Validation / NULL', 'Sort Values As', 'Pinned')[section]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        name, column = self.names[index.row()], index.column()
        if role == Qt.ItemDataRole.CheckStateRole and column in (self.NAME, self.PIN):
            values = self.visible if column == self.NAME else self.pins
            return Qt.CheckState.Checked if name in values else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.DisplayRole:
            if column == self.NAME:
                return name
            if column == self.VALIDATION:
                kind, nullable = self.rules.get(name, ('text', True))
                return f'{kind.title()} · NULL {"allowed" if nullable else "disallowed"}'
            if column == self.SORT:
                return self.sort_types.get(name, 'text').title()
        if role == Qt.ItemDataRole.ToolTipRole:
            if column == self.NAME:
                return name
            if column == self.VALIDATION:
                return 'Configured validation type and NULL policy; no type inference.'
            if column == self.SORT:
                return 'Configured sort interpretation, independent of validation and raw values.'
            if column == self.PIN:
                return 'Pinned columns stay on the left. Hidden pins remain remembered.'
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() in (self.NAME, self.PIN):
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if (not index.isValid() or role != Qt.ItemDataRole.CheckStateRole
                or index.column() not in (self.NAME, self.PIN)):
            return False
        try:
            state = Qt.CheckState(value)
        except (TypeError, ValueError):
            return False
        if state not in (Qt.CheckState.Checked, Qt.CheckState.Unchecked):
            return False
        name = self.names[index.row()]
        enabled = state == Qt.CheckState.Checked
        if index.column() == self.NAME:
            return self.set_visibility((name,), enabled)
        pins = self.pins | {name} if enabled else self.pins - {name}
        if pins != self.pins:
            self.pins = pins
            self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
            self.changed.emit()
        self.message.emit('')
        return True

    def set_visibility(self, names, show):
        names = set(names).intersection(self.search_names)
        visible = self.visible | names if show else self.visible - names
        if not visible:
            self.message.emit('Keep at least one column visible. No columns were changed.')
            return False
        changed = visible.symmetric_difference(self.visible)
        if changed:
            self.visible = visible
            rows = [row for row, name in enumerate(self.names) if name in changed]
            self.dataChanged.emit(self.index(min(rows), self.NAME), self.index(max(rows), self.NAME),
                                  [Qt.ItemDataRole.CheckStateRole])
            self.changed.emit()
        self.message.emit('')
        return True

    def swap(self, first, second):
        if first == second or not (0 <= first < len(self.names) and 0 <= second < len(self.names)):
            return
        self.beginResetModel()
        self.names[first], self.names[second] = self.names[second], self.names[first]
        self.endResetModel()
        self.message.emit('')
        self.changed.emit()

    def restore(self):
        self.beginResetModel()
        self.names = self.original.ordered_columns(self.headers)
        self.visible = set(self.headers if self.original.visible_columns is None
                           else self.original.visible_columns)
        self.pins = set(self.original.pinned_columns)
        self.endResetModel()
        self.message.emit('')
        self.changed.emit()

    def selection_result(self):
        original = self.original
        old_visible = set(self.headers if original.visible_columns is None
                          else original.visible_columns)
        visible = original.visible_columns
        if self.visible != old_visible:
            visible = (None if self.visible == set(self.headers)
                       else tuple(name for name in self.names if name in self.visible))
        order = original.column_order
        if self.names != original.ordered_columns(self.headers):
            order = tuple(self.names)
        pins = original.pinned_columns
        if self.pins != set(pins):
            pins = (*[name for name in pins if name in self.pins],
                    *[name for name in self.names if name in self.pins and name not in pins])
        if (visible == original.visible_columns and order == original.column_order
                and pins == original.pinned_columns):
            return original
        return replace(original, visible_columns=visible, column_order=order, pinned_columns=pins)


class ColumnNameProxy(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.needle = ''

    def set_query(self, value):
        self.needle = value.casefold()
        # This invalidates filtering on all supported Qt versions without deprecated APIs.
        self.setFilterFixedString(value)

    def filterAcceptsRow(self, row, parent):
        model = self.sourceModel()
        return self.needle in model.search_names[model.names[row]]


class ColumnManagerDialog(QDialog):
    def __init__(self, headers, selection, parent=None, current_column=None):
        super().__init__(parent)
        self.target_column = None
        self.setWindowTitle('Manage Columns')
        self.resize(900, 520)
        layout = QVBoxLayout(self)
        intro = QLabel('Visibility and order affect the view and export, not the saved CSV schema.')
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Find columns by name')
        self.search.setAccessibleName('Find columns')
        self.search.installEventFilter(self)
        layout.addWidget(self.search)
        self.model = ColumnLayoutModel(headers, selection, self)
        self.proxy = ColumnNameProxy(self)
        self.proxy.setSourceModel(self.model)
        self.table = AccessibleTableView()
        self.table.setModel(self.proxy)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.setAccessibleName('Column layout')
        self.table.installEventFilter(self)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in range(1, self.model.columnCount()):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table, 1)
        controls = QHBoxLayout()
        self.show_button = QPushButton('Show Matching')
        self.hide_button = QPushButton('Hide Matching')
        self.up_button = QPushButton('Move Up')
        self.down_button = QPushButton('Move Down')
        self.up_button.setToolTip('Swap with the previous matching column (Alt+Up).')
        self.down_button.setToolTip('Swap with the next matching column (Alt+Down).')
        for button in (self.show_button, self.hide_button, self.up_button, self.down_button):
            controls.addWidget(button)
        controls.addStretch()
        layout.addLayout(controls)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.summary)
        self.notice = QLabel()
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel,
        )
        self.apply_button = buttons.button(QDialogButtonBox.StandardButton.Apply)
        self.go_button = buttons.addButton('Go to Column', QDialogButtonBox.ButtonRole.AcceptRole)
        for button in (*buttons.buttons(), self.show_button, self.hide_button,
                       self.up_button, self.down_button):
            button.setAutoDefault(False)
            button.setDefault(False)
        layout.addWidget(buttons)
        self.apply_button.clicked.connect(self.apply_layout)
        self.go_button.clicked.connect(self.go_to_column)
        buttons.rejected.connect(self.reject)
        self.search.textChanged.connect(self.filter_columns)
        self.model.message.connect(self.notice.setText)
        self.model.changed.connect(self.update_controls)
        self.table.selectionModel().currentChanged.connect(lambda *_: self.update_controls())
        self.show_button.clicked.connect(lambda: self.set_matching_visibility(True))
        self.hide_button.clicked.connect(lambda: self.set_matching_visibility(False))
        self.up_button.clicked.connect(lambda: self.move_column(-1))
        self.down_button.clicked.connect(lambda: self.move_column(1))
        for key, direction in (('Alt+Up', -1), ('Alt+Down', 1)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda direction=direction: self.move_column(direction))
        if self.proxy.rowCount():
            self.select_name(current_column if current_column in self.model.names
                             else self.model.names[0])
        self.update_controls()

    def selected_name(self):
        index = self.table.currentIndex()
        if not index.isValid():
            return None
        source = self.proxy.mapToSource(index)
        return self.model.names[source.row()] if source.isValid() else None

    def select_name(self, name):
        if name not in self.model.names:
            return
        source = self.model.index(self.model.names.index(name), self.model.NAME)
        index = self.proxy.mapFromSource(source)
        if index.isValid():
            self.table.setCurrentIndex(index)
            self.table.scrollTo(index)

    def matching_names(self):
        return [self.proxy.index(row, self.model.NAME).data()
                for row in range(self.proxy.rowCount())]

    def filter_columns(self, value):
        current = self.selected_name()
        self.proxy.set_query(value)
        if current in self.matching_names():
            self.select_name(current)
        elif self.proxy.rowCount():
            self.table.setCurrentIndex(self.proxy.index(0, self.model.NAME))
        self.notice.clear()
        self.update_controls()

    def set_matching_visibility(self, show):
        names = self.matching_names()
        if names:
            self.model.set_visibility(names, show)

    def move_column(self, direction):
        current = self.table.currentIndex()
        other = current.row() + direction
        if not current.isValid() or not 0 <= other < self.proxy.rowCount():
            return
        name = self.selected_name()
        first = self.proxy.mapToSource(current).row()
        second = self.proxy.mapToSource(self.proxy.index(other, self.model.NAME)).row()
        self.model.swap(first, second)
        self.select_name(name)
        self.update_controls()

    def update_controls(self):
        count = self.proxy.rowCount()
        name = self.selected_name()
        row = self.table.currentIndex().row()
        self.show_button.setEnabled(bool(count))
        self.hide_button.setEnabled(bool(count))
        self.up_button.setEnabled(name is not None and row > 0)
        self.down_button.setEnabled(name is not None and row + 1 < count)
        self.go_button.setEnabled(name is not None)
        self.go_button.setText('Show and Go' if name is not None and name not in self.model.visible
                               else 'Go to Column')
        self.apply_button.setEnabled(bool(self.model.visible))
        self.summary.setText(f'{count:,} matching columns · {len(self.model.visible):,} visible'
                             f' · {len(self.model.names):,} total')

    def selection_result(self):
        return self.model.selection_result()

    def apply_layout(self):
        if self.model.visible:
            self.target_column = None
            self.accept()

    def go_to_column(self):
        name = self.selected_name()
        if name is not None and self.model.set_visibility((name,), True):
            self.target_column = name
            self.accept()

    def reject(self):
        self.target_column = None
        self.model.restore()
        super().reject()

    def showEvent(self, event):
        super().showEvent(event)
        self.search.setFocus(Qt.FocusReason.OtherFocusReason)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.go_to_column()
                return True
            if watched is self.search and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                if self.proxy.rowCount():
                    current = self.table.currentIndex().row()
                    step = 1 if event.key() == Qt.Key.Key_Down else -1
                    row = min(max(0, current + step), self.proxy.rowCount() - 1)
                    self.table.setCurrentIndex(self.proxy.index(row, self.model.NAME))
                    self.table.scrollTo(self.table.currentIndex())
                return True
            if watched is self.table and event.key() == Qt.Key.Key_Space:
                source = self.proxy.mapToSource(self.table.currentIndex())
                if source.isValid() and source.column() in (self.model.NAME, self.model.PIN):
                    state = source.data(Qt.ItemDataRole.CheckStateRole)
                    checked = state == Qt.CheckState.Checked
                    self.model.setData(source, Qt.CheckState.Unchecked if checked
                                       else Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
                    return True
        return super().eventFilter(watched, event)

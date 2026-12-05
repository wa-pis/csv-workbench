"""A virtual record editor whose document changes belong to the owning window."""

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemDelegate,
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from csv_workbench.accessibility import AccessibleTableView

ROOT = QModelIndex()


class RecordModel(QAbstractTableModel):
    valueEdited = Signal(int, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.headers = ()
        self.values = ()
        self.editable = False

    def replace(self, headers, values, editable):
        headers, values = tuple(headers), tuple(values)
        if len(headers) != len(values):
            raise ValueError("Record headers and values must have the same length.")
        changed_headers = headers != self.headers
        if changed_headers:
            self.beginResetModel()
        self.headers, self.values, self.editable = headers, values, bool(editable)
        if changed_headers:
            self.endResetModel()
        elif headers:
            self.dataChanged.emit(self.index(0, 0), self.index(len(headers) - 1, 1))

    def rowCount(self, parent=ROOT):
        return 0 if parent.isValid() else len(self.headers)

    def columnCount(self, parent=ROOT):
        return 0 if parent.isValid() else 2

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        if index.column() == 0:
            return self.headers[index.row()] if role in (
                Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole,
            ) else None
        value = self.values[index.row()]
        if role == Qt.ItemDataRole.EditRole:
            return "" if value is None else str(value)
        if role == Qt.ItemDataRole.DisplayRole:
            return "NULL" if value is None else ('""' if value == "" else str(value))
        if role == Qt.ItemDataRole.ToolTipRole:
            return 'NULL (missing value)' if value is None else (
                'Empty string ("")' if value == "" else str(value)
            )
        return None

    def flags(self, index):
        flags = super().flags(index)
        if self.editable and index.isValid() and index.column() == 1:
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if (not self.editable or not index.isValid() or index.column() != 1
                or role != Qt.ItemDataRole.EditRole or (value is not None and not isinstance(value, str))):
            return False
        if value != self.values[index.row()]:
            # The owner accepts or rejects the document edit, then refreshes this snapshot.
            self.valueEdited.emit(index.row(), value)
        return True

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return ("Field", "Value")[section]
        return None


class RecordDelegate(QStyledItemDelegate):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel

    def createEditor(self, parent, option, index):
        editor = super().createEditor(parent, option, index)
        if editor is not None:
            editor.setProperty("recordGeneration", self.panel.generation)
        return editor

    def setModelData(self, editor, model, index):
        if editor.property("recordGeneration") == self.panel.generation:
            super().setModelData(editor, model, index)


class RecordPanel(QWidget):
    cellEdited = Signal(int, object)
    previousRequested = Signal()
    nextRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.generation = 0
        self.row_number = None
        self.model = RecordModel(self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterKeyColumn(-1)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("Find field or value…")
        self.search.setAccessibleName("Search record fields")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.proxy.setFilterFixedString)
        self.row_label = QLabel("No record", self)
        self.previous_button = QPushButton("Previous", self)
        self.next_button = QPushButton("Next", self)
        self.previous_button.clicked.connect(self.previousRequested.emit)
        self.next_button.clicked.connect(self.nextRequested.emit)
        self.set_navigation(False, False)
        navigation = QHBoxLayout()
        navigation.addWidget(self.row_label, 1)
        navigation.addWidget(self.previous_button)
        navigation.addWidget(self.next_button)
        self.table = AccessibleTableView(self)
        self.table.setAccessibleName("Record fields")
        self.table.setModel(self.proxy)
        self.table.setItemDelegate(RecordDelegate(self))
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 180)
        self.null_button = QPushButton("Set NULL", self)
        self.empty_button = QPushButton("Set Empty", self)
        self.null_button.clicked.connect(lambda: self._set_value(None))
        self.empty_button.clicked.connect(lambda: self._set_value(""))
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(self.null_button)
        actions.addWidget(self.empty_button)
        layout = QVBoxLayout(self)
        layout.addLayout(navigation)
        layout.addWidget(self.search)
        layout.addWidget(self.table, 1)
        layout.addLayout(actions)
        self.model.valueEdited.connect(self.cellEdited.emit)
        self.table.selectionModel().currentChanged.connect(self._update_actions)
        self.proxy.modelReset.connect(self._update_actions)
        self._update_actions()

    def set_record(self, row_number, headers, values, editable):
        """Show a one-based view row; edits are requests until the owner refreshes values."""
        headers, values = tuple(headers), tuple(values)
        if len(headers) != len(values):
            raise ValueError("Record headers and values must have the same length.")
        current = self.proxy.mapToSource(self.table.currentIndex())
        column = current.row() if current.isValid() else 0
        self.generation += 1
        for editor in self.table.findChildren(QLineEdit):
            if editor.parentWidget() is self.table.viewport() and editor.isVisible():
                self.table.closeEditor(editor, QAbstractItemDelegate.EndEditHint.RevertModelCache)
        self.row_number = row_number
        self.row_label.setText(f"Row {row_number:,}" if row_number is not None else "No record")
        self.model.replace(headers, values, editable)
        index = self.proxy.mapFromSource(self.model.index(column, 1))
        if not index.isValid() and self.proxy.rowCount():
            index = self.proxy.index(0, 1)
        self.table.setCurrentIndex(index)
        self._update_actions()

    def set_navigation(self, previous, next):
        self.previous_button.setEnabled(bool(previous))
        self.next_button.setEnabled(bool(next))

    def _update_actions(self, *_):
        enabled = self.model.editable and self.table.currentIndex().isValid()
        self.null_button.setEnabled(enabled)
        self.empty_button.setEnabled(enabled)

    def _set_value(self, value):
        current = self.proxy.mapToSource(self.table.currentIndex())
        if current.isValid():
            self.model.setData(self.model.index(current.row(), 1), value)

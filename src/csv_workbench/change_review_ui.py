"""A fixed-size, read-only page of unsaved changes."""

import json

from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from csv_workbench.change_review import PAGE_SIZE
from csv_workbench.edits import NEW_ROW


def display_value(value, truncated=False):
    return 'NULL' if value is None else json.dumps(value, ensure_ascii=False) + ('…' if truncated else '')


class ChangeReviewDialog(QDialog):
    def __init__(self, plan, parent=None):
        super().__init__(parent)
        self.plan = plan
        self.action = None
        self.selected_ids = []
        self.target = None
        self.entries = []
        self.offset = 0
        self.setWindowTitle('Unsaved Changes')
        self.resize(900, 480)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            f'{plan.cells:,} cell changes · {plan.added:,} rows added · {plan.deleted:,} rows deleted',
        ))
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(['Change', 'Row', 'Column', 'Before', 'After'])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)
        tools = QHBoxLayout()
        self.previous_button = QPushButton('Previous')
        self.next_button = QPushButton('Next')
        self.go_button = QPushButton('Go to Cell')
        self.revert_button = QPushButton('Revert Selected')
        self.all_button = QPushButton('Revert All')
        for button in (self.previous_button, self.next_button, self.go_button,
                       self.revert_button, self.all_button):
            tools.addWidget(button)
        layout.addLayout(tools)
        self.status = QLabel()
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.previous_button.clicked.connect(lambda: self.load_page(max(0, self.offset - PAGE_SIZE)))
        self.next_button.clicked.connect(lambda: self.load_page(self.offset + PAGE_SIZE))
        self.go_button.clicked.connect(self.go_to_cell)
        self.revert_button.clicked.connect(lambda: self.revert(False))
        self.all_button.clicked.connect(lambda: self.revert(True))
        self.table.itemSelectionChanged.connect(self.update_actions)
        self.load_page(0)

    def selected_entries(self):
        return [self.entries[index.row()] for index in self.table.selectionModel().selectedRows()
                if index.row() < len(self.entries)]

    def update_actions(self):
        selected = self.selected_entries()
        self.go_button.setEnabled(len(selected) == 1 and selected[0].kind != 'row-deleted')
        self.revert_button.setEnabled(bool(selected))

    def load_page(self, offset):
        try:
            self.entries = self.plan.page(offset)
        except (OSError, ValueError) as error:
            self.entries = []
            self.status.setText(str(error))
            self.table.setRowCount(0)
            for button in (self.previous_button, self.next_button, self.all_button):
                button.setEnabled(False)
            self.update_actions()
            return
        self.offset = offset
        self.table.setRowCount(len(self.entries))
        for row, item in enumerate(self.entries):
            kind = {'cell': 'Cell', 'row-added': 'Row added', 'row-deleted': 'Row deleted'}[item.kind]
            number = str(item.row_id + 1) if item.row_id < NEW_ROW else f'New {item.row_id - NEW_ROW + 1}'
            values = [kind, number, self.plan.headers[item.column] if item.column >= 0 else 'Entire row']
            if item.kind == 'cell':
                values += [display_value(item.before, item.before_truncated),
                           display_value(item.after, item.after_truncated)]
            else:
                values += ['Absent' if item.kind == 'row-added' else 'Present',
                           'Present' if item.kind == 'row-added' else 'Absent']
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
        self.table.resizeColumnsToContents()
        self.table.clearSelection()
        if self.entries:
            self.table.selectRow(0)
        self.previous_button.setEnabled(offset > 0)
        self.next_button.setEnabled(offset + len(self.entries) < self.plan.total)
        self.all_button.setEnabled(bool(self.plan.total))
        self.status.setText(
            f'{offset + 1:,}–{offset + len(self.entries):,} of {self.plan.total:,}'
            if self.entries else 'No unsaved changes.',
        )
        self.update_actions()

    def go_to_cell(self):
        selected = self.selected_entries()
        if len(selected) != 1 or selected[0].kind == 'row-deleted':
            return
        entry = selected[0]
        self.target = entry.row_id, max(0, entry.column)
        self.action = 'go'
        self.accept()

    def revert(self, all_changes):
        self.selected_ids = [entry.id for entry in self.selected_entries()]
        if not all_changes and not self.selected_ids:
            return
        self.action = 'revert-all' if all_changes else 'revert'
        self.accept()

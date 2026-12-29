"""Editable typed conditions shared by column and selection filter dialogs."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from csv_workbench.filter_ops import (
    FILTER_TYPES,
    OPERATOR_LABELS,
    operators_for,
    parse_operator_filters,
)

UNARY_OPERATORS = frozenset(('is_null', 'is_not_null', 'is_empty', 'is_not_empty'))


class OperatorFilterRow(QWidget):
    def __init__(self, columns, rule=None, parent=None):
        super().__init__(parent)
        self.setObjectName('operator-filter-row')
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.column = QComboBox()
        self.column.setObjectName('filter-column')
        self.column.setAccessibleName('Filter column')
        self.column.addItems(columns)
        self.kind = QComboBox()
        self.kind.setObjectName('filter-type')
        self.kind.setAccessibleName('Filter value type')
        for kind in FILTER_TYPES:
            self.kind.addItem(kind.title(), kind)
        self.operator = QComboBox()
        self.operator.setObjectName('filter-operator')
        self.operator.setAccessibleName('Filter operator')
        self.value = QLineEdit()
        self.value.setObjectName('filter-value')
        self.value.setAccessibleName('Filter value or lower bound')
        self.upper = QLineEdit()
        self.upper.setObjectName('filter-upper')
        self.upper.setAccessibleName('Filter upper bound')
        self.upper.setPlaceholderText('Upper bound (inclusive)')
        for widget in (self.column, self.kind, self.operator, self.value, self.upper):
            layout.addWidget(widget)
        self.kind.currentIndexChanged.connect(self.update_operators)
        self.operator.currentIndexChanged.connect(self.update_operands)
        self.update_operators()
        if rule is not None:
            column, operator, kind, value, upper = rule
            self.column.setCurrentText(column)
            self.kind.setCurrentIndex(self.kind.findData(kind))
            self.operator.setCurrentIndex(self.operator.findData(operator))
            self.value.setText(value or '')
            self.upper.setText(upper or '')

    def update_operators(self):
        previous = self.operator.currentData()
        self.operator.clear()
        for operator in operators_for(self.kind.currentData()):
            self.operator.addItem(OPERATOR_LABELS[operator], operator)
        index = self.operator.findData(previous)
        if index >= 0:
            self.operator.setCurrentIndex(index)
        self.update_operands()

    def update_operands(self):
        operator = self.operator.currentData()
        self.value.setEnabled(operator not in UNARY_OPERATORS)
        self.upper.setEnabled(operator == 'between')
        self.value.setPlaceholderText('Lower bound (inclusive)' if operator == 'between' else 'Value')

    def condition(self):
        operator = self.operator.currentData()
        return (
            self.column.currentText(), operator, self.kind.currentData(),
            None if operator in UNARY_OPERATORS else self.value.text(),
            self.upper.text() if operator == 'between' else None,
        )


class OperatorFilterDialog(QDialog):
    def __init__(self, parent, column):
        super().__init__(parent)
        self.setWindowTitle(f'Filter condition — {column}')
        self.condition = None
        layout = QVBoxLayout(self)
        self.row = OperatorFilterRow([column], parent=self)
        self.row.column.setEnabled(False)
        layout.addWidget(self.row)
        help_text = QLabel(
            'Applies to every row in the current selection, including unsaved edits. '
            'Typed comparisons skip NULL and invalid values. Between includes both bounds.'
        )
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        self.error = QLabel()
        self.error.setObjectName('filter-error')
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel,
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.apply)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def apply(self):
        try:
            self.condition, = parse_operator_filters([self.row.condition()])
        except ValueError as error:
            self.error.setText(str(error))
            return
        self.accept()

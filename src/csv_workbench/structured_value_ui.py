"""An explicit JSON/XML mode for the existing cell-value editor."""

from PySide6.QtCore import QRegularExpression, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from csv_workbench.structured_value import (
    MAX_STRUCTURED_CHARS,
    detect_syntax,
    format_structured,
    validate_structured,
)


class StructuredHighlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.syntax = 'text'
        self.styles = {}
        for name, color in (
            ('key', '#8250a8'), ('string', '#2d8056'), ('number', '#1766ad'),
            ('keyword', '#a65323'), ('comment', '#6a737d'),
        ):
            style = QTextCharFormat()
            style.setForeground(QColor(color))
            if name == 'key':
                style.setFontWeight(QFont.Weight.Bold)
            if name == 'comment':
                style.setFontItalic(True)
            self.styles[name] = style
        self.json_rules = [
            (QRegularExpression(r'\b(?:true|false|null)\b'), 'keyword'),
            (QRegularExpression(r'-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?'), 'number'),
            (QRegularExpression(r'"(?:\\.|[^"\\])*"'), 'string'),
            (QRegularExpression(r'"(?:\\.|[^"\\])*"(?=\s*:)'), 'key'),
        ]
        self.xml_rules = [
            (QRegularExpression(r'</?[\w:.-]+|/?>'), 'keyword'),
            (QRegularExpression(r'[\w:.-]+(?=\s*=)'), 'key'),
            (QRegularExpression(r'"[^"]*"|\'[^\']*\''), 'string'),
        ]
        for pattern, _ in self.xml_rules:
            pattern.setPatternOptions(QRegularExpression.PatternOption.UseUnicodePropertiesOption)
        self.xml_markers = QRegularExpression(r'<!--|-->|<!\[CDATA\[|\]\]>')

    def set_syntax(self, syntax):
        if self.syntax != syntax:
            self.syntax = syntax
            self.rehighlight()

    def highlightBlock(self, text):
        self.setCurrentBlockState(0)
        # shortcut: Very long lines stay plain; use incremental lexing if they need styling.
        if self.syntax == 'text' or self.currentBlock().length() > 65_536:
            return
        for pattern, style in self.json_rules if self.syntax == 'json' else self.xml_rules:
            matches = pattern.globalMatch(text)
            while matches.hasNext():
                match = matches.next()
                self.setFormat(match.capturedStart(), match.capturedLength(), self.styles[style])
        if self.syntax != 'xml':
            return
        state = max(0, self.previousBlockState())
        start = 0
        matches = self.xml_markers.globalMatch(text)
        while matches.hasNext():
            match = matches.next()
            marker = match.captured()
            if not state and marker in ('<!--', '<![CDATA['):
                state = 1 if marker == '<!--' else 2
                start = match.capturedStart()
            elif (state == 1 and marker == '-->') or (state == 2 and marker == ']]>'):
                self.setFormat(
                    start, match.capturedEnd() - start,
                    self.styles['comment' if state == 1 else 'string'],
                )
                state = 0
        if state:
            self.setFormat(
                start, self.currentBlock().length() - 1 - start,
                self.styles['comment' if state == 1 else 'string'],
            )
        self.setCurrentBlockState(state)


class StructuredValueDialog(QDialog):
    def __init__(self, value, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Value Editor')
        self.resize(720, 480)
        self.original = value
        layout = QVBoxLayout(self)
        tools = QHBoxLayout()
        tools.addWidget(QLabel('Syntax:'))
        self.syntax = QComboBox()
        for label, syntax in (('Text', 'text'), ('JSON', 'json'), ('XML', 'xml')):
            self.syntax.addItem(label, syntax)
        self.syntax.setCurrentIndex(self.syntax.findData(detect_syntax(value)))
        self.syntax.setAccessibleName('Syntax')
        tools.addWidget(self.syntax)
        self.validate_button = QPushButton('Validate')
        self.format_button = QPushButton('Format')
        tools.addWidget(self.validate_button)
        tools.addWidget(self.format_button)
        tools.addStretch()
        self.null = QCheckBox('NULL')
        self.null.setChecked(value is None)
        tools.addWidget(self.null)
        layout.addLayout(tools)
        self.editor = QPlainTextEdit()
        self.editor.setAccessibleName('Cell value')
        self.editor.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.editor.setPlainText(value if value is not None else '')
        self.initial_text = self.editor.toPlainText()
        self.highlighter = StructuredHighlighter(self.editor.document())
        layout.addWidget(self.editor)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setAccessibleName('Structured value status')
        layout.addWidget(self.status)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.null.toggled.connect(self.update_state)
        self.syntax.currentIndexChanged.connect(self.update_state)
        self.editor.textChanged.connect(self.update_state)
        self.validate_button.clicked.connect(self.validate)
        self.format_button.clicked.connect(self.format_value)
        self.update_state()

    def value(self):
        if self.null.isChecked():
            return None
        text = self.editor.toPlainText()
        return self.original if self.original is not None and text == self.initial_text else text

    def update_state(self):
        syntax = self.syntax.currentData()
        units = self.editor.document().characterCount() - 1
        large = units > MAX_STRUCTURED_CHARS and (
            units > 2 * MAX_STRUCTURED_CHARS
            or len(self.editor.toPlainText()) > MAX_STRUCTURED_CHARS
        )
        active = not self.null.isChecked()
        self.editor.setEnabled(active)
        self.validate_button.setEnabled(active and syntax != 'text' and not large)
        self.format_button.setEnabled(active and syntax != 'text' and not large)
        self.highlighter.set_syntax(syntax if active and not large else 'text')
        if not active:
            message = 'NULL (missing value).'
        elif large and syntax != 'text':
            message = f'Validation and formatting support up to {MAX_STRUCTURED_CHARS:,} characters.'
        else:
            message = '' if syntax == 'text' else 'Validate checks syntax; Format changes text explicitly.'
        self.status.setText(message)

    def validate(self):
        try:
            validate_structured(self.editor.toPlainText(), self.syntax.currentData())
        except ValueError as error:
            self.status.setText(str(error))
        else:
            self.status.setText(f'Valid {self.syntax.currentText()}.')

    def format_value(self):
        try:
            formatted = format_structured(self.editor.toPlainText(), self.syntax.currentData())
        except ValueError as error:
            self.status.setText(str(error))
            return
        cursor = self.editor.textCursor()
        cursor.beginEditBlock()
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(formatted)
        cursor.endEditBlock()
        self.editor.setTextCursor(cursor)
        self.status.setText(f'Formatted {self.syntax.currentText()}.')

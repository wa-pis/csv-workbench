"""SQL text editing with a bounded identifier and keyword completion popup."""

from PySide6.QtCore import QCoreApplication, QEvent, QStringListModel, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QCompleter, QPlainTextEdit

from csv_workbench.sql_completion import complete_sql


class SQLQueryEditor(QPlainTextEdit):
    def __init__(self, text, columns, parent=None):
        super().__init__(parent)
        self.columns = tuple(columns)
        self.completion_state = None
        self.setPlainText(text)
        self.setAccessibleName('SQL query editor')
        self.setPlaceholderText('SELECT * FROM csv_data')
        self.completer = QCompleter(self)
        self.completer.setWidget(self)
        self.completer.setModel(QStringListModel([], self.completer))
        self.completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self.completer.setMaxVisibleItems(10)
        self.completer.popup().setAccessibleName('SQL suggestions (maximum 100)')
        self.completer.popup().installEventFilter(self)
        self.installEventFilter(self)
        self.completer.activated.connect(self.accept_completion)
        self.textChanged.connect(self.dismiss_completion)
        self.cursorPositionChanged.connect(self.dismiss_completion)

    def show_completion(self):
        self.dismiss_completion()
        self.setFocus()
        text, cursor = self.toPlainText(), self.textCursor()
        # QTextCursor counts UTF-16 units; the tokenizer uses Python code points.
        position = len(text.encode('utf-16-le')[:cursor.position() * 2].decode('utf-16-le'))
        start, end, choices = complete_sql(text, position, self.columns, limit=100)
        if not choices:
            return
        self.completion_state = text, cursor.position(), start, end
        self.completer.model().setStringList(choices[:100])
        popup = self.completer.popup()
        popup.setCurrentIndex(self.completer.completionModel().index(0, 0))
        rect = self.cursorRect()
        rect.setWidth(min(self.viewport().width(), popup.sizeHintForColumn(0)
                          + popup.verticalScrollBar().sizeHint().width()))
        self.completer.complete(rect)

    def dismiss_completion(self):
        if self.completion_state is None:
            return
        self.completion_state = None
        self.completer.popup().hide()
        self.completer.model().setStringList([])

    def accept_completion(self, choice):
        state = self.completion_state
        if state is None:
            return
        text, position, start, end = state
        if text != self.toPlainText() or position != self.textCursor().position():
            self.dismiss_completion()
            return
        self.dismiss_completion()
        cursor = self.textCursor()
        cursor.beginEditBlock()
        cursor.setPosition(len(text[:start].encode('utf-16-le')) // 2)
        cursor.setPosition(len(text[:end].encode('utf-16-le')) // 2,
                           QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(choice)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.setFocus()

    def accept_current_completion(self):
        index = self.completer.popup().currentIndex()
        if index.isValid():
            self.accept_completion(index.data())

    def eventFilter(self, watched, event):
        if (watched in (self, self.completer.popup()) and event.type() == QEvent.Type.KeyPress
                and self.completer.popup().isVisible()):
            if watched is self and event.key() in (
                Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown,
            ):
                QCoreApplication.sendEvent(self.completer.popup(), event)
                return True
            if event.key() == Qt.Key.Key_Escape:
                self.dismiss_completion()
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
                self.accept_current_completion()
                return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        if (event.key() == Qt.Key.Key_Space
                and event.modifiers() in (Qt.KeyboardModifier.ControlModifier,
                                          Qt.KeyboardModifier.MetaModifier)):
            self.show_completion()
            event.accept()
            return
        if self.completer.popup().isVisible():
            if event.key() == Qt.Key.Key_Escape:
                self.dismiss_completion()
                event.accept()
                return
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
                self.accept_current_completion()
                event.accept()
                return
        super().keyPressEvent(event)

    def hideEvent(self, event):
        self.dismiss_completion()
        super().hideEvent(event)

"""Metadata-only discovery and guarded dispatch of existing desktop controls."""

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QAction, QBrush, QColor, QKeySequence
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)
from shiboken6 import isValid


def command_text(text):
    """Remove Qt mnemonics and ellipses without losing literal ampersands."""
    literal = '\0'
    return ' '.join(text.replace('&&', literal).replace('&', '').replace(literal, '&')
                    .replace('…', '').replace('...', '').split())


def _available(control):
    if not isValid(control) or not control.isEnabled():
        return False
    return control.isVisible() if isinstance(control, QAction) else True


@dataclass(eq=False)
class DesktopCommand:
    control: QAction | QAbstractButton
    path: str
    unavailable: Callable[[], str] | None = None
    ancestors: tuple[QAction, ...] = ()
    shortcuts: tuple[QKeySequence, ...] = ()

    @property
    def title(self):
        return command_text(self.control.text()) if isValid(self.control) else 'Unavailable command'

    @property
    def enabled(self):
        return _available(self.control) and all(_available(action) for action in self.ancestors)

    @property
    def shortcut_text(self):
        if not isValid(self.control):
            return ''
        keys = self.control.shortcuts() if isinstance(self.control, QAction) else self.shortcuts
        return ', '.join(key.toString(QKeySequence.SequenceFormat.NativeText) for key in keys)

    @property
    def reason(self):
        if self.enabled:
            return ''
        if not isValid(self.control) or any(not isValid(action) for action in self.ancestors):
            return 'This command is no longer available.'
        if any(not _available(action) for action in self.ancestors):
            return 'The parent menu is unavailable in the current tab.'
        if self.unavailable is not None and (reason := self.unavailable()):
            return reason
        return 'Unavailable in the current tab. Check the selection or wait for running operations.'

    def invoke(self):
        if not self.enabled:
            return False
        if isinstance(self.control, QAction):
            self.control.trigger()
        else:
            self.control.click()
        return True


def collect_menu_commands(menu_bar, *, excluded=(), unavailable=None):
    """Read existing menu metadata without opening or populating dynamic menus."""
    result = []
    seen = set()
    excluded_ids = {id(item) for item in excluded}

    def visit(actions, path, ancestors):
        for action in actions:
            if (not isValid(action) or id(action) in excluded_ids
                    or not action.isVisible() or action.isSeparator()):
                continue
            menu = action.menu()
            if menu is not None:
                title = command_text(action.text())
                if id(menu) not in excluded_ids and title.casefold() != 'open recent':
                    visit(menu.actions(), (*path, title), (*ancestors, action))
            elif id(action) not in seen:
                seen.add(id(action))
                result.append(DesktopCommand(action, ' / '.join(path), unavailable, ancestors))

    visit(menu_bar.actions(), (), ())
    return result


def find_commands(commands, query):
    tokens = command_text(query).casefold().split()
    return [command for command in commands if all(
        token in f'{command.title} {command_text(command.path)}'.casefold() for token in tokens
    )]


class ActionPalette(QDialog):
    """A modeless palette bound to the tab that opened it, never a mutable tab target."""

    def __init__(self, commands, owner, context, is_current, refresh=None, parent=None):
        self.previous_focus = QApplication.focusWidget()
        super().__init__(parent if parent is not None else owner.window())
        self.owner = owner
        self.context = context
        self.commands = list(commands)
        self.matches = []
        self.is_current = is_current
        self.refresh = refresh
        self._finished = self._dispatching = False
        self._rebuilding = False
        self._snapshot = None
        self.setWindowTitle('Find Action')
        self.setModal(False)
        self.resize(760, 460)
        layout = QVBoxLayout(self)
        context_label = QLabel(f'Commands for {context}')
        context_label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(context_label)
        self.query = QLineEdit()
        self.query.setPlaceholderText('Search actions by name or menu path')
        self.query.setAccessibleName('Find Action query')
        self.query.installEventFilter(self)
        layout.addWidget(self.query)
        self.results = QTreeWidget()
        self.results.setHeaderLabels(['Command', 'Location', 'Shortcut'])
        self.results.setRootIsDecorated(False)
        self.results.setUniformRowHeights(True)
        self.results.setAccessibleName('Matching desktop commands')
        self.results.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2):
            self.results.header().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.results.installEventFilter(self)
        layout.addWidget(self.results, 1)
        self.reason_label = QLabel()
        self.reason_label.setTextFormat(Qt.TextFormat.PlainText)
        self.reason_label.setWordWrap(True)
        layout.addWidget(self.reason_label)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.run_button = buttons.addButton('Run', QDialogButtonBox.ButtonRole.ActionRole)
        for button in buttons.buttons():
            button.setAutoDefault(False)
            button.setDefault(False)
        buttons.rejected.connect(self.reject)
        self.run_button.clicked.connect(lambda: self.run_current())
        layout.addWidget(buttons)
        self.query.textChanged.connect(self.refresh_commands)
        self.results.currentItemChanged.connect(lambda *_: self.update_selection())
        self.results.itemDoubleClicked.connect(lambda *_: self.run_current())
        self.timer = QTimer(self, interval=200)
        self.timer.timeout.connect(self.refresh_commands)
        self.refresh_commands()

    def current_context(self):
        return bool(isValid(self.owner) and self.is_current())

    def selected_command(self):
        if not isValid(self.results):
            return None
        item = self.results.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None

    def refresh_commands(self, *_):
        if not isValid(self) or self._finished or self._dispatching:
            return
        if not self.current_context():
            self.reject()
            return
        if self.refresh is not None:
            self.refresh()
        if not isValid(self):
            return
        if not self.current_context():
            self.reject()
            return
        selected = self.selected_command()
        matches = find_commands(self.commands, self.query.text())
        snapshot = [(id(command), command.title, command.path, command.shortcut_text,
                     command.enabled, command.reason) for command in matches]
        if snapshot != self._snapshot:
            self._snapshot = snapshot
            self.matches = matches
            self._rebuilding = True
            self.results.clear()
            selected_item = None
            for command, (_, title, path, shortcut, enabled, reason) in zip(
                    matches, snapshot, strict=True):
                item = QTreeWidgetItem([title, path, shortcut])
                item.setData(0, Qt.ItemDataRole.UserRole, command)
                if not enabled:
                    for column in range(3):
                        item.setForeground(column, QBrush(QColor('gray')))
                        item.setToolTip(column, reason)
                self.results.addTopLevelItem(item)
                if command is selected:
                    selected_item = item
            self.results.setCurrentItem(selected_item or self.results.topLevelItem(0))
            self._rebuilding = False
        self.update_selection()

    def update_selection(self):
        if self._rebuilding:
            return
        command = self.selected_command()
        self.run_button.setEnabled(command is not None and command.enabled)
        self.reason_label.setText(command.reason if command is not None else 'No matching commands.')

    def restore_focus(self):
        if not self.current_context():
            return
        widget = self.previous_focus
        if widget is None or not isValid(widget) or not widget.isVisible() or not widget.isEnabled():
            widget = getattr(self.owner, 'table', self.owner) if isValid(self.owner) else None
        if widget is not None and isValid(widget) and widget.isEnabled():
            widget.window().activateWindow()
            widget.setFocus(Qt.FocusReason.OtherFocusReason)

    def run_current(self):
        if not isValid(self) or self._finished or self._dispatching:
            return False
        self.refresh_commands()
        if not isValid(self):
            return False
        command = self.selected_command()
        if self._finished or command is None or not command.enabled:
            self.update_selection()
            return False
        self._dispatching = True
        self.accept()
        # Focus restoration may update editing/operation state. Recheck before dispatch.
        if not self.current_context():
            return False
        if self.refresh is not None:
            self.refresh()
        return self.current_context() and command.invoke()

    def done(self, result):
        if not isValid(self) or self._finished:
            return
        self._finished = True
        self.timer.stop()
        super().done(result)
        self.restore_focus()
        if isValid(self):
            self.deleteLater()

    def showEvent(self, event):
        super().showEvent(event)
        self.query.setFocus(Qt.FocusReason.OtherFocusReason)
        self.timer.start()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.run_current()
                return True
            if watched is self.query and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                current = self.results.indexOfTopLevelItem(self.results.currentItem())
                step = 1 if event.key() == Qt.Key.Key_Down else -1
                row = min(max(0, current + step), len(self.matches) - 1)
                self.results.setCurrentItem(self.results.topLevelItem(row))
                return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.run_current()
            event.accept()
        else:
            super().keyPressEvent(event)

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QMenuBar, QPushButton, QVBoxLayout, QWidget
from shiboken6 import delete, isValid

from csv_workbench.desktop_actions import (
    ActionPalette,
    DesktopCommand,
    collect_menu_commands,
    command_text,
    find_commands,
)


@pytest.fixture
def owner():
    app = QApplication.instance() or QApplication(['test-actions', '-platform', 'offscreen'])
    window = QWidget()
    window.table = QLineEdit('cell value', window)
    layout = QVBoxLayout(window)
    layout.addWidget(window.table)
    window.show()
    window.activateWindow()
    window.table.setFocus()
    app.processEvents()
    yield window
    if isValid(window):
        window.close()
        window.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_lookup_matches_unicode_names_paths_and_qt_labels(owner):
    command = DesktopCommand(QAction('&Straße && Café…', owner), '&Edit / Transform...')
    other = DesktopCommand(QAction('Find…', owner), 'Edit')
    assert command.title == 'Straße & Café'
    assert command_text('  Save &As...  ') == 'Save As'
    assert find_commands([command, other], 'STRASSE café') == [command]
    assert find_commands([command, other], 'transform edit') == [command]
    assert find_commands([command, other], 'café missing') == []
    assert find_commands([command, other], '') == [command, other]
    assert find_commands([command, other], '&&') == [command]


def test_shortcut_text_uses_native_qt_format_for_actions_and_buttons(owner):
    action = QAction('Find…', owner)
    action.setShortcuts([QKeySequence(QKeySequence.StandardKey.Find), QKeySequence('F3')])
    command = DesktopCommand(action, 'Edit')
    assert command.shortcut_text == ', '.join(
        key.toString(QKeySequence.SequenceFormat.NativeText) for key in action.shortcuts()
    )
    button = QPushButton('Go to Row…', owner)
    key = QKeySequence('Ctrl+G')
    assert DesktopCommand(button, 'SQL', shortcuts=(key,)).shortcut_text == key.toString(
        QKeySequence.SequenceFormat.NativeText,
    )


def test_menu_collection_skips_dynamic_entries_and_checks_ancestors(owner):
    bar = QMenuBar(owner)
    menu = bar.addMenu('&Edit')
    copy_as = menu.addMenu('Copy &As')
    action = copy_as.addAction('CSV')
    menu.addAction(action)
    menu.addSeparator()
    hidden = menu.addAction('Hidden')
    hidden.setVisible(False)
    excluded = menu.addAction('Find Action…')
    recent = menu.addMenu('Open Recent')
    recent.addAction('/private/data.csv')
    populated = []
    recent.aboutToShow.connect(lambda: populated.append(True))
    commands = collect_menu_commands(bar, excluded=(excluded,))
    assert [command.control for command in commands] == [action]
    assert commands[0].path == 'Edit / Copy As'
    assert commands[0].enabled
    copy_as.setEnabled(False)
    assert not commands[0].enabled
    assert commands[0].reason
    assert populated == []


def test_command_rechecks_button_and_action_state_before_invoking(owner):
    called = []
    button = QPushButton('Back to CSV', owner)
    button.clicked.connect(lambda: called.append('button'))
    command = DesktopCommand(button, 'Unique', lambda: 'A file must be loaded.')
    assert command.invoke()
    button.setEnabled(False)
    assert command.reason == 'A file must be loaded.'
    assert not command.invoke()
    button.setText('Selection…')
    assert command.title == 'Selection'
    action = QAction('Undo', owner)
    action.triggered.connect(lambda: called.append('action'))
    action_command = DesktopCommand(action, 'Edit')
    action.setVisible(False)
    assert not action_command.invoke()
    action.setVisible(True)
    assert action_command.invoke()
    delete(action)
    assert not action_command.invoke()
    assert action_command.reason == 'This command is no longer available.'
    assert called == ['button', 'action']


def make_palette(owner, commands, **kwargs):
    dialog = ActionPalette(commands, owner, 'CSV — sample.csv',
                           kwargs.pop('is_current', lambda: True), **kwargs)
    dialog.show()
    dialog.activateWindow()
    QApplication.processEvents()
    return dialog


def test_palette_search_navigation_and_enter_invoke_once(owner):
    called = []
    actions = [QAction(title, owner) for title in ('Save', 'Save As…')]
    for index, action in enumerate(actions):
        action.triggered.connect(lambda checked=False, index=index: called.append(index))
    commands = [DesktopCommand(action, 'File') for action in actions]
    dialog = make_palette(owner, commands)
    assert dialog.query.hasFocus()
    assert dialog.context == 'CSV — sample.csv'
    QTest.keyClicks(dialog.query, 'save')
    assert dialog.matches == commands
    QTest.keyClick(dialog.query, Qt.Key.Key_Down)
    assert dialog.selected_command() is commands[1]
    QTest.keyClick(dialog.query, Qt.Key.Key_Return)
    assert called == [1]
    assert not dialog.isVisible()
    assert not dialog.run_current()
    assert called == [1]


def test_double_click_invokes_once_and_releases_palette(owner):
    action = QAction('Go to Row…', owner)
    called = []
    action.triggered.connect(lambda: called.append(True))
    dialog = make_palette(owner, [DesktopCommand(action, 'Edit')])
    item = dialog.results.topLevelItem(0)
    point = dialog.results.visualItemRect(item).center()
    QTest.mouseClick(dialog.results.viewport(), Qt.MouseButton.LeftButton, pos=point)
    QTest.mouseDClick(dialog.results.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert called == [True]
    assert not dialog.run_current()
    QApplication.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not isValid(dialog)
    assert not dialog.run_current()
    assert called == [True]


def test_disabled_result_remains_selectable_with_live_reason_and_cannot_run(owner):
    action = QAction('Save', owner)
    action.setEnabled(False)
    called = []
    action.triggered.connect(lambda: called.append(True))
    command = DesktopCommand(action, 'File', lambda: 'There are no unsaved edits.')
    dialog = make_palette(owner, [command])
    assert dialog.selected_command() is command
    assert dialog.reason_label.text() == 'There are no unsaved edits.'
    assert not dialog.run_button.isEnabled()
    QTest.keyClick(dialog.query, Qt.Key.Key_Return)
    assert dialog.isVisible() and called == []
    action.setEnabled(True)
    dialog.refresh_commands()
    assert dialog.selected_command() is command
    assert dialog.run_button.isEnabled()
    assert dialog.reason_label.text() == ''
    assert dialog.run_current() and called == [True]


def test_dispatch_refresh_prevents_a_stale_enabled_result(owner):
    action = QAction('Export CSV…', owner)
    called = []
    action.triggered.connect(lambda: called.append(True))
    busy = [False]
    dialog = make_palette(owner, [DesktopCommand(action, 'File')],
                          refresh=lambda: action.setEnabled(not busy[0]))
    assert dialog.run_button.isEnabled()
    busy[0] = True
    assert not dialog.run_current()
    assert dialog.isVisible() and not dialog.run_button.isEnabled()
    assert dialog.reason_label.text()
    assert called == []


def test_stale_tab_context_dismisses_without_invocation(owner):
    action = QAction('Clear cells', owner)
    called = []
    action.triggered.connect(lambda: called.append(True))
    active = [True]
    dialog = make_palette(owner, [DesktopCommand(action, 'Edit')], is_current=lambda: active[0])
    active[0] = False
    assert not dialog.run_current()
    assert not dialog.isVisible() and called == []


def test_escape_restores_focus_without_writing_query_to_the_origin(owner):
    dialog = make_palette(owner, [DesktopCommand(QAction('Undo', owner), 'Edit')])
    QTest.keyClicks(dialog.query, 'search text')
    QTest.keyClick(dialog.query, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert not isValid(dialog) or not dialog.isVisible()
    assert owner.table.text() == 'cell value'
    assert QApplication.focusWidget() is owner.table


def test_deleted_prior_focus_falls_back_to_originating_table(owner):
    prior = QLineEdit(owner)
    prior.show()
    prior.setFocus()
    QApplication.processEvents()
    dialog = make_palette(owner, [DesktopCommand(QAction('Undo', owner), 'Edit')])
    delete(prior)
    dialog.reject()
    QApplication.processEvents()
    assert QApplication.focusWidget() is owner.table


def test_deleted_command_and_owner_do_not_dispatch(owner):
    action = QAction('Save', owner)
    dialog = make_palette(owner, [DesktopCommand(action, 'File')])
    delete(action)
    dialog.refresh_commands()
    assert not dialog.run_current()
    assert dialog.reason_label.text() == 'This command is no longer available.'
    delete(owner)
    assert not dialog.run_current()

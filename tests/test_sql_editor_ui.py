import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QVBoxLayout

from csv_workbench.sql_editor_ui import SQLQueryEditor


@pytest.fixture
def editor():
    app = QApplication.instance() or QApplication(['sql-editor-test', '-platform', 'offscreen'])
    widget = SQLQueryEditor('', ('id', 'name', 'total amount', 'a"b', '😀 note'))
    widget.resize(600, 300)
    widget.show()
    widget.activateWindow()
    widget.setFocus()
    app.processEvents()
    yield widget
    widget.close()
    widget.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def at(editor, text, position=None):
    editor.setPlainText(text)
    cursor = editor.textCursor()
    if position is None:
        cursor.movePosition(QTextCursor.MoveOperation.End)
    else:
        cursor.setPosition(len(text[:position].encode('utf-16-le')) // 2)
    editor.setTextCursor(cursor)


@pytest.mark.parametrize('modifier', [Qt.KeyboardModifier.ControlModifier,
                                    Qt.KeyboardModifier.MetaModifier])
def test_shortcut_completes_keyword_without_changing_query_and_escape_dismisses(editor, modifier):
    at(editor, 'SEL')
    QTest.keyClick(editor, Qt.Key.Key_Space, modifier)
    popup = editor.completer.popup()
    assert popup.isVisible() and popup.model().index(0, 0).data() == 'SELECT'
    assert editor.toPlainText() == 'SEL' and not editor.document().isUndoAvailable()
    QTest.keyClick(editor, Qt.Key.Key_Escape)
    assert not popup.isVisible() and editor.completion_state is None
    assert editor.completer.model().rowCount() == 0
    assert editor.toPlainText() == 'SEL'


@pytest.mark.parametrize('target', ['editor', 'popup'])
@pytest.mark.parametrize('key', [Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab])
def test_enter_and_tab_accept_one_suggestion_as_one_undo_operation(editor, target, key):
    at(editor, 'SELECT tot')
    editor.show_completion()
    QTest.keyClick(editor if target == 'editor' else editor.completer.popup(), key)
    assert editor.toPlainText() == 'SELECT "total amount"'
    assert not editor.completer.popup().isVisible()
    editor.undo()
    assert editor.toPlainText() == 'SELECT tot' and not editor.document().isUndoAvailable()
    editor.redo()
    assert editor.toPlainText() == 'SELECT "total amount"'


def test_accept_replaces_entire_token_and_translates_non_bmp_cursor_positions(editor):
    text = 'SELECT \'😀\', csv_data.naXXX FROM csv_data'
    at(editor, text, text.index('naXXX') + 2)
    editor.show_completion()
    assert editor.completer.model().stringList() == ['"name"']
    editor.completer.activated.emit('"name"')
    assert editor.toPlainText() == 'SELECT \'😀\', csv_data."name" FROM csv_data'
    editor.undo()
    assert editor.toPlainText() == text


@pytest.mark.parametrize('glyph', ['😀', '👩\u200d💻'])
@pytest.mark.parametrize(('tail', 'remaining'), [('', ''), ('TAIL FROM csv_data', ' FROM csv_data')])
def test_unquoted_emoji_and_zwj_prefix_replaces_whole_token_and_undoes(editor, glyph, tail, remaining):
    editor.columns = (f'{glyph}name', 'name')
    original = f'SELECT \'🐍\', {glyph}na{tail}'
    at(editor, original, original.index(glyph) + len(glyph + 'na'))
    QTest.keyClick(editor, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
    assert editor.completer.model().stringList() == [f'"{glyph}name"']
    QTest.keyClick(editor, Qt.Key.Key_Return)
    accepted = f'SELECT \'🐍\', "{glyph}name"'
    assert editor.toPlainText() == accepted + remaining
    assert editor.textCursor().position() == len(accepted.encode('utf-16-le')) // 2
    editor.undo()
    assert editor.toPlainText() == original and not editor.document().isUndoAvailable()
    editor.redo()
    assert editor.toPlainText() == accepted + remaining


@pytest.mark.parametrize('target', ['editor', 'popup'])
def test_popup_keyboard_navigation_and_real_mouse_activation(editor, target):
    at(editor, 'SELECT csv_data.')
    editor.show_completion()
    popup = editor.completer.popup()
    QTest.keyClick(editor if target == 'editor' else popup, Qt.Key.Key_Down)
    assert popup.currentIndex().data() == '"name"'
    QTest.keyClick(popup, Qt.Key.Key_Return)
    assert editor.toPlainText() == 'SELECT csv_data."name"'
    editor.undo()
    editor.show_completion()
    index = popup.model().index(2, 0)
    QTest.mouseClick(popup.viewport(), Qt.MouseButton.LeftButton,
                     pos=popup.visualRect(index).center())
    QApplication.processEvents()
    assert editor.toPlainText() == 'SELECT csv_data."total amount"'
    assert not popup.isVisible()


@pytest.mark.parametrize('column', ['a"b', '😀 note'])
def test_quoted_identifier_accepts_safely_and_preserves_surrounding_sql(editor, column):
    prefix = column[:1]
    text = f'SELECT "{prefix}" FROM csv_data'
    at(editor, text, text.index(prefix) + len(prefix))
    editor.show_completion()
    choice = '"' + column.replace('"', '""') + '"'
    assert choice in editor.completer.model().stringList()
    editor.completer.activated.emit(choice)
    assert editor.toPlainText() == f'SELECT {choice} FROM csv_data'


def test_dismissed_or_obsolete_popup_cannot_insert_late_completion(editor):
    at(editor, 'SELECT na')
    editor.show_completion()
    QTest.keyClicks(editor, 'x')
    assert not editor.completer.popup().isVisible() and editor.completion_state is None
    editor.completer.activated.emit('"name"')
    assert editor.toPlainText() == 'SELECT nax'
    at(editor, 'SELECT na')
    editor.show_completion()
    cursor = editor.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.Start)
    editor.setTextCursor(cursor)
    assert not editor.completer.popup().isVisible()
    editor.completer.activated.emit('"name"')
    assert editor.toPlainText() == 'SELECT na'


@pytest.mark.parametrize('text', ["SELECT 'na", 'SELECT 1 -- na', 'SELECT 1 /* na'])
def test_no_popup_inside_literals_or_comments(editor, text):
    at(editor, text)
    editor.show_completion()
    assert not editor.completer.popup().isVisible()
    assert editor.toPlainText() == text and not editor.document().isUndoAvailable()


@pytest.mark.parametrize('marked', [
    'SELECT $$a na|me b$$ FROM csv_data',
    'SELECT $tag$a na|me b$tag$ FROM csv_data',
    'SELECT $tag$a na|me',
    r"SELECT E'it\'s na|me' FROM csv_data",
    r"SELECT E'it\'s na|me",
])
def test_dollar_quoted_and_escape_literals_cannot_open_sql_suggestions(editor, marked):
    at(editor, 'SELECT na')
    editor.show_completion()
    assert editor.completer.popup().isVisible()
    text = marked.replace('|', '')
    at(editor, text, marked.index('|'))
    QTest.keyClick(editor, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
    assert not editor.completer.popup().isVisible() and editor.completion_state is None
    assert editor.completer.model().rowCount() == 0
    assert editor.toPlainText() == text and not editor.document().isUndoAvailable()


def test_hidden_popup_does_not_consume_enter_or_tab(editor):
    at(editor, 'SELECT id')
    QTest.keyClick(editor, Qt.Key.Key_Return)
    QTest.keyClick(editor, Qt.Key.Key_Tab)
    assert editor.toPlainText() == 'SELECT id\n\t'


def test_wide_schema_popup_and_model_stay_bounded_and_stable(editor):
    editor.columns = tuple(f'column_{i:05}' for i in range(20_000))
    model = editor.completer.model()
    at(editor, 'SELECT col')
    editor.show_completion()
    assert model.rowCount() == 100
    assert editor.completer.maxVisibleItems() <= 10
    assert 'maximum 100' in editor.completer.popup().accessibleName()
    editor.dismiss_completion()
    assert model.rowCount() == 0
    editor.show_completion()
    assert editor.completer.model() is model and model.rowCount() == 100
    editor.hide()
    assert not editor.completer.popup().isVisible() and model.rowCount() == 0


def test_completion_button_focus_and_escape_do_not_close_query_dialog(editor):
    dialog = QDialog()
    layout = QVBoxLayout(dialog)
    query = SQLQueryEditor('SELECT na', ('name',), dialog)
    layout.addWidget(query)
    complete = QPushButton('Complete SQL', dialog)
    complete.clicked.connect(query.show_completion)
    layout.addWidget(complete)
    dialog.show()
    at(query, 'SELECT na')
    complete.setFocus()
    complete.click()
    assert query.completer.popup().isVisible()
    QTest.keyClick(query.completer.popup(), Qt.Key.Key_Escape)
    assert dialog.isVisible() and query.completion_state is None
    assert query.toPlainText() == 'SELECT na'
    dialog.close()
    dialog.deleteLater()

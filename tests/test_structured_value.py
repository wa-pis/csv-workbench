import json

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from csv_workbench import structured_value, structured_value_ui
from csv_workbench.structured_value import detect_syntax, format_structured, validate_structured
from csv_workbench.structured_value_ui import StructuredValueDialog


@pytest.mark.parametrize(('value', 'syntax'), [
    (None, 'text'), ('', 'text'), ('ordinary text', 'text'), ('42', 'text'),
    ('true', 'text'), ('  {"a": 1}', 'json'), ('\n[1,2]', 'json'), (' <r/>', 'xml'),
])
def test_syntax_detection_does_not_parse_or_change_values(value, syntax):
    assert detect_syntax(value) == syntax


def test_json_format_preserves_numbers_duplicate_keys_unicode_and_escape_spelling():
    value = ' {"n":-0,"exp":1.2300e+09,"n":2,"s":"ёж😀\\n\\u00e9","a":[]} '
    expected = (
        '{\n  "n": -0,\n  "exp": 1.2300e+09,\n  "n": 2,\n'
        '  "s": "ёж😀\\n\\u00e9",\n  "a": []\n}'
    )
    assert format_structured(value, 'json') == expected
    assert format_structured(expected, 'json') == expected
    assert json.loads(value) == json.loads(expected)
    huge_integer = '9' * 6000
    assert format_structured(f'[{huge_integer}]', 'json') == f'[\n  {huge_integer}\n]'


@pytest.mark.parametrize('value', ['{}', '[]', 'null', 'true', 'false', '-0', '1e10000', '"x"'])
def test_json_scalars_and_empty_containers_are_valid_without_numeric_conversion(value):
    assert validate_structured(value, 'json') is None
    assert format_structured(value, 'json') == value


@pytest.mark.parametrize('value', [
    '', '{"x":}', '[01]', '{"x":NaN}', 'Infinity', '-Infinity', '{} []', '"raw\nnewline"',
])
def test_invalid_or_nonstandard_json_is_reported(value):
    with pytest.raises(ValueError, match='JSON'):
        validate_structured(value, 'json')
    with pytest.raises(ValueError, match='JSON'):
        format_structured(value, 'json')


def test_json_error_identifies_line_and_column():
    with pytest.raises(ValueError, match=r'line 2, column 5'):
        validate_structured('{\n"x":,\n}', 'json')


def test_xml_format_preserves_declaration_namespace_attributes_comments_and_cdata():
    start = '<?xml version="1.0" encoding="UTF-8"?><p:root xmlns:p="urn:x" a=\'&#10;&#9;&amp;>\'>'
    child = '<p:item n="x>y"><![CDATA[a < b <!-- raw -->]]></p:item>'
    value = start + child + '<!--keep--><?note ok?></p:root>'
    expected = start + '\n  ' + child + '\n  <!--keep-->\n  <?note ok?>\n</p:root>'
    assert format_structured(value, 'xml') == expected
    assert format_structured(expected, 'xml') == expected
    assert validate_structured(expected, 'xml') is None


@pytest.mark.parametrize('value', [
    '<p> left <b x="&#10;">bold</b> right <![CDATA[<raw>]]></p>',
    '<r> \t\n<a/>  <b/>\r\n</r>',
    '<r xml:space="preserve"><a><b/></a><c/></r>',
    '<r><![CDATA[]]><a/></r>',
    '<ёж a="é">строка</ёж>',
])
def test_xml_text_whitespace_cdata_and_preserved_subtrees_are_not_rewritten(value):
    assert format_structured(value, 'xml') == value


def test_xml_space_default_can_opt_back_into_indentation():
    value = '<r xml:space="preserve"><a xml:space="default"><b/></a></r>'
    assert format_structured(value, 'xml') == (
        '<r xml:space="preserve"><a xml:space="default">\n    <b/>\n  </a></r>'
    )


@pytest.mark.parametrize('value', [
    '<r><x></r>', '<r/><x/>', '<unbound:r/>', '', '<r a="unterminated/>',
])
def test_invalid_xml_is_reported(value):
    with pytest.raises(ValueError, match=r'XML:.*line \d+, column \d+'):
        validate_structured(value, 'xml')


@pytest.mark.parametrize('value', [
    '<!DOCTYPE r SYSTEM "file:///private/secret"><r/>',
    '<!DOCTYPE r [<!ENTITY x SYSTEM "https://example.invalid/secret">]><r>&x;</r>',
    '<!DOCTYPE r [<!ENTITY a "ha"><!ENTITY b "&a;&a;"><!ENTITY c "&b;&b;">]><r>&c;</r>',
    '<!DOCTYPE r><r/>',
])
def test_xml_declarations_are_rejected_before_external_or_expanding_entities(value, monkeypatch):
    def unexpected(*_, **__):
        pytest.fail('Structured XML must not read external files.')

    with monkeypatch.context() as patch:
        patch.setattr('builtins.open', unexpected)
        with pytest.raises(ValueError, match='DTD and entity declarations'):
            format_structured(value, 'xml')


def test_structured_parsing_nesting_and_output_have_limits(monkeypatch):
    monkeypatch.setattr(structured_value, 'MAX_STRUCTURED_CHARS', 64)
    for syntax in ('json', 'xml'):
        with pytest.raises(ValueError, match='64 characters'):
            validate_structured(' ' * 65, syntax)
    assert format_structured(' ' * 100, 'text') == ' ' * 100
    monkeypatch.setattr(structured_value, 'MAX_DEPTH', 3)
    for text, syntax in (('[[[[]]]]', 'json'), ('<a><b><c><d/></c></b></a>', 'xml')):
        with pytest.raises(ValueError, match='3 levels'):
            format_structured(text, syntax)
    monkeypatch.setattr(structured_value, 'MAX_FORMATTED_CHARS', 20)
    for text, syntax in (('{"a":[1,2]}', 'json'), ('<r><a/><b/></r>', 'xml')):
        with pytest.raises(ValueError, match='Formatted text would exceed'):
            format_structured(text, syntax)


@pytest.fixture
def dialog_factory():
    app = QApplication.instance() or QApplication(['structured-test', '-platform', 'offscreen'])
    dialogs = []

    def create(value):
        dialog = StructuredValueDialog(value)
        dialogs.append(dialog)
        return dialog

    yield create
    for dialog in dialogs:
        dialog.close()
        dialog.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_dialog_keeps_null_empty_and_unchanged_line_endings_distinct(dialog_factory):
    null = dialog_factory(None)
    assert null.value() is None and not null.editor.isEnabled()
    null.null.setChecked(False)
    assert null.value() == '' and null.editor.isEnabled()
    empty = dialog_factory('')
    assert empty.value() == '' and not empty.null.isChecked()
    empty.null.setChecked(True)
    assert empty.value() is None
    value = 'first\r\nsecond\r\n'
    raw = dialog_factory(value)
    assert raw.editor.toPlainText() != value
    raw.accept()
    assert raw.result() == QDialog.DialogCode.Accepted and raw.value() == value


def test_validation_is_explicit_and_does_not_block_accepting_raw_text(dialog_factory):
    dialog = dialog_factory('{bad')
    assert dialog.syntax.currentData() == 'json' and dialog.value() == '{bad'
    dialog.validate_button.click()
    assert 'JSON:' in dialog.status.text() and dialog.value() == '{bad'
    dialog.format_button.click()
    assert 'JSON:' in dialog.status.text() and dialog.value() == '{bad'
    dialog.accept()
    assert dialog.result() == QDialog.DialogCode.Accepted and dialog.value() == '{bad'


def test_explicit_format_has_one_editor_undo_and_escape_rejects(dialog_factory):
    original = '{"a":[1,2]}'
    dialog = dialog_factory(original)
    dialog.format_button.click()
    assert dialog.value() == '{\n  "a": [\n    1,\n    2\n  ]\n}'
    dialog.editor.undo()
    assert dialog.value() == original
    dialog.editor.insertPlainText('changed')
    dialog.show()
    QTest.keyClick(dialog.editor, Qt.Key.Key_Escape)
    assert dialog.result() == QDialog.DialogCode.Rejected


def test_large_values_remain_editable_without_structured_work(dialog_factory, monkeypatch):
    monkeypatch.setattr(structured_value_ui, 'MAX_STRUCTURED_CHARS', 32)
    original = '{"long":"' + 'x' * 100 + '"}'
    dialog = dialog_factory(original)
    assert not dialog.format_button.isEnabled() and not dialog.validate_button.isEnabled()
    assert dialog.editor.isEnabled() and dialog.highlighter.syntax == 'text'
    dialog.accept()
    assert dialog.value() == original


def test_structured_character_limit_does_not_count_emoji_twice(dialog_factory, monkeypatch):
    monkeypatch.setattr(structured_value_ui, 'MAX_STRUCTURED_CHARS', 32)
    original = '["' + '😀' * 15 + '"]'
    assert len(original) < 32
    dialog = dialog_factory(original)
    assert dialog.validate_button.isEnabled() and dialog.format_button.isEnabled()
    assert dialog.value() == original


def test_json_highlighting_uses_utf16_positions_without_editing_text(dialog_factory):
    text = '{"😀": "ёж", "n": 12}'
    dialog = dialog_factory(text)
    dialog.highlighter.rehighlight()
    formats = dialog.editor.document().firstBlock().layout().formats()
    key_start = len(text[:text.index('"n"')].encode('utf-16-le')) // 2
    assert any(
        item.start == key_start and item.length == 3 and item.format.fontWeight() == QFont.Weight.Bold
        for item in formats
    )
    assert len({item.format.foreground().color().name() for item in formats}) >= 3
    assert dialog.value() == text
    dialog.syntax.setCurrentIndex(dialog.syntax.findData('text'))
    assert not dialog.editor.document().firstBlock().layout().formats()
    assert dialog.value() == text


@pytest.mark.parametrize(('opening', 'closing', 'state'), [
    ('<!--', '-->', 1), ('<![CDATA[', ']]>', 2),
])
def test_xml_highlighting_tracks_multiline_comment_and_cdata(dialog_factory, opening, closing, state):
    text = f'<r>{opening}first\n<fake attr="x">\n{closing}<x/></r>'
    dialog = dialog_factory(text)
    dialog.highlighter.rehighlight()
    first = dialog.editor.document().firstBlock()
    middle = first.next()
    assert first.userState() == middle.userState() == state
    assert middle.next().userState() == 0
    formats = middle.layout().formats()
    assert len(formats) == 1 and formats[0].start == 0
    assert formats[0].format.fontItalic() == (state == 1)
    assert dialog.value() == text

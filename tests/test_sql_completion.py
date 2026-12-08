"""SQL completion replaces one token using metadata alone."""

import pytest

from csv_workbench.sql_completion import complete_sql


def complete(marked, columns=(), limit=100):
    position = marked.index('|')
    text = marked.replace('|', '')
    start, end, choices = complete_sql(text, position, columns, limit)
    return text, start, end, choices


def accepted(marked, columns, choice):
    text, start, end, choices = complete(marked, columns)
    assert choice in choices
    return text[:start] + choice + text[end:]


def test_keyword_prefix_is_case_insensitive_and_replaces_the_whole_middle_token():
    assert accepted('sE|leCbad FROM csv_data', [], 'SELECT') == 'SELECT FROM csv_data'
    assert complete('SE|', ['other'])[3] == ['SELECT']


@pytest.mark.parametrize('context', ['FROM', 'JOIN', 'left join', 'from /* ignored */'])
def test_table_context_offers_only_csv_data(context):
    assert complete(f'SELECT * {context} |', ['csv_column'])[3] == ['csv_data']
    assert accepted(f'SELECT * {context} cs|wrong', ['csv_column'], 'csv_data') == (
        f'SELECT * {context} csv_data'
    )
    assert complete(f'SELECT * {context} missing|', ['missing'])[3] == []


@pytest.mark.parametrize('qualifier', ['d.', 'csv_data.', '"alias name".'])
def test_qualified_identifier_keeps_qualifier_and_replaces_middle_token(qualifier):
    assert accepted(f'SELECT {qualifier}na|wrong FROM csv_data d', ['name'], '"name"') == (
        f'SELECT {qualifier}"name" FROM csv_data d'
    )
    assert complete(f'SELECT {qualifier}|', ['name', 'other'])[3] == ['"name"', '"other"']


@pytest.mark.parametrize('marked', [
    'SELECT "First Na|wrong" FROM csv_data',
    'SELECT "First Na|wrong FROM csv_data',
])
def test_quoted_identifier_spaces_and_unclosed_suffix(marked):
    assert accepted(marked, ['First Name'], '"First Name"') == (
        'SELECT "First Name"' + (' FROM csv_data' if 'wrong"' in marked else '')
    )


@pytest.mark.parametrize('marked', [
    'SELECT "a""|wrong" FROM csv_data',
    'SELECT "a"|"wrong" FROM csv_data',
])
def test_doubled_identifier_quote_is_unescaped_for_prefix_and_escaped_for_insertion(marked):
    assert accepted(marked, ['a"b'], '"a""b"') == 'SELECT "a""b" FROM csv_data'


def test_quoted_identifier_at_closing_quote_and_after_it_keeps_its_span():
    assert accepted('SELECT "na|"', ['name'], '"name"') == 'SELECT "name"'
    assert accepted('SELECT "na"|', ['name'], '"name"') == 'SELECT "name"'


def test_columns_are_always_quoted_without_interpreting_sql_or_literal_metacharacters():
    columns = ['select', 'First Name', 'a"b', "x'); DROP TABLE csv_data; --", 'a%_[x]']
    choices = complete('SELECT |', columns)[3]
    for column in columns:
        assert '"' + column.replace('"', '""') + '"' in choices
    assert complete('SELECT "a%_|', columns)[3] == ['"a%_[x]"']
    assert 'csv_data' in choices


def test_table_name_is_available_outside_from_and_join_with_safe_column_alternatives():
    assert complete('SELECT CSV_|', ['csv_data', 'csv_other'])[3] == [
        'csv_data', '"csv_data"', '"csv_other"',
    ]
    assert complete('SELECT "csv_|', ['csv_data'])[3] == ['"csv_data"']


@pytest.mark.parametrize('prefix', ['ПРИ', 'при', 'При'])
def test_unicode_prefix_and_python_cursor_offsets(prefix):
    assert accepted(f'SELECT "😀", {prefix}|wrong', ['Привет'], '"Привет"') == (
        'SELECT "😀", "Привет"'
    )


def test_casefold_prefix_handles_sigma_and_combining_identifier_characters():
    assert complete('SELECT οσ|', ['ΟΣ', 'Ος'])[3] == ['"ΟΣ"', '"Ος"']
    assert complete('SELECT é|bad', ['éclair'])[3] == ['"éclair"']


@pytest.mark.parametrize(('marked', 'column'), [
    ('SELECT 😀na|', '😀name'), ('SELECT 😀|wrong', '😀name'),
    ('SELECT a\u200dna|wrong', 'a\u200dname'), ('SELECT d.😀|wrong', '😀name'),
    ('SELECT d.a\u200d|wrong', 'a\u200dname'), ('SELECT a€na|wrong', 'a€name'),
    ('SELECT a\u0085na|wrong', 'a\u0085name'), ('SELECT a\u1680na|wrong', 'a\u1680name'),
    ('SELECT a\u2028na|wrong', 'a\u2028name'), ('SELECT a\u2029na|wrong', 'a\u2029name'),
])
def test_non_ascii_bare_identifier_replaces_its_entire_span_without_duplication(marked, column):
    text, start, end, choices = complete(marked, [column])
    assert choices == [f'"{column}"']
    assert start == len('SELECT d.' if 'd.' in marked else 'SELECT ')
    assert end == len(text)
    assert text[:start] + choices[0] + text[end:] == text[:start] + f'"{column}"'


@pytest.mark.parametrize('separator', [
    '.', ',', '+', '-', '/', '*', '(', ')', '=', ' ', '\u00a0', '\u2000', '\u200b',
    '\u202f', '\u205f', '\u2060', '\u3000', '\ufeff',
])
def test_ascii_punctuation_and_unicode_whitespace_stay_outside_identifier_span(separator):
    text, start, end, choices = complete(f'SELECT other{separator}😀na|', ['😀name'])
    assert choices == ['"😀name"']
    assert text[:start] == f'SELECT other{separator}'
    assert text[start:end] == '😀na'


@pytest.mark.parametrize('space', ['\u00a0', '\u2000', '\u200b', '\u2060', '\ufeff'])
def test_duckdb_unicode_whitespace_keeps_from_context(space):
    assert complete(f'SELECT * FROM{space}cs|')[3] == ['csv_data']


@pytest.mark.parametrize('marked', [
    "SELECT 'sel|ect'", "SELECT 'unclosed|", "SELECT 'a''sel|ect'",
    'SELECT -- sel|ect\nFROM csv_data', 'SELECT -- end|',
    'SELECT -- end|\r\nFROM csv_data', 'SELECT /* sel|ect */ 1',
    'SELECT /* unclosed|', 'SELECT /* outer /* nested */ se|lect */ 1',
    'SELECT $$a sel|ect b$$', 'SELECT $tag$a sel|ect b$tag$',
    'SELECT $$unterminated|', 'SELECT $tag$unterminated|',
    'SELECT $tag$wrong closing $TAG$ sel|ect $tag$',
    'SELECT $$quotes \' /* -- sel|ect $$',
    r"SELECT E'it\'s sel|ect'", r"SELECT e'it\'s sel|ect'",
    r"SELECT E'it\'s unterminated|", r"SELECT E'a\\ sel|ect'",
])
def test_literals_and_comments_never_offer_completions(marked):
    text, start, end, choices = complete(marked, ['select_column'])
    assert (start, end, choices) == (marked.index('|'), marked.index('|'), [])
    assert isinstance(text, str)


@pytest.mark.parametrize('prefix', [
    "SELECT 'closed' ", 'SELECT -- comment\n', 'SELECT -- comment\r',
    'SELECT /* closed */ ', 'SELECT /* outer /* nested */ closed */ ',
    'SELECT $$closed$$ ', 'SELECT $tag$closed$tag$ ',
    r"SELECT E'it\'s closed' ", r"SELECT E'backslash\\' ",
])
def test_completion_resumes_after_literals_and_comments(prefix):
    assert complete(prefix + 'sel|')[3] == ['SELECT']


def test_comment_like_characters_in_identifier_do_not_start_comments_or_literals():
    for column in ['a--b', 'a/*b*/', "a'b"]:
        assert complete(f'SELECT "{column}|"', [column])[3] == [f'"{column}"']


def test_dollar_in_unquoted_identifiers_does_not_start_a_string_mid_token():
    assert complete('SELECT a$tag$na|', ['a$tag$name'])[3] == ['"a$tag$name"']


def test_empty_prefix_is_bounded_and_preserves_metadata_order_without_duplicates():
    assert len(complete('|', [f'column{i}' for i in range(5000)])[3]) == 100
    assert complete('SELECT d.|', ['b', 'a', 'b', 'a'], 2)[3] == ['"b"', '"a"']
    assert complete('SELECT d.|', ['b', 'a'], 1)[3] == ['"b"']
    assert len(complete('SELECT d.|', [f'c{i}' for i in range(205)], 100)[3]) == 100


@pytest.mark.parametrize(('text', 'position', 'columns', 'limit'), [
    (None, 0, [], 100), (b'SELECT', 0, [], 100),
    ('SELECT', -1, [], 100), ('SELECT', 7, [], 100), ('SELECT', True, [], 100),
    ('SELECT', 0.5, [], 100), ('SELECT', 0, None, 100), ('SELECT', 0, 'id', 100),
    ('SELECT', 0, [None], 100), ('SELECT', 0, [1], 100),
    ('SELECT', 0, [], 0), ('SELECT', 0, [], -1), ('SELECT', 0, [], True),
    ('SELECT', 0, [], 1.5), ('SELECT', 0, [], 101), ('SELECT', 0, [], 205),
])
def test_invalid_text_cursor_metadata_or_limit_is_rejected(text, position, columns, limit):
    with pytest.raises(ValueError):
        complete_sql(text, position, columns, limit)

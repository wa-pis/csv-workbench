"""Literal SQL completion from column metadata, without parsing or running a query."""

from collections.abc import Sequence
from itertools import chain

KEYWORDS = (
    'SELECT', 'FROM', 'WHERE', 'AND', 'OR', 'NOT', 'AS', 'DISTINCT',
    'GROUP', 'BY', 'HAVING', 'ORDER', 'ASC', 'DESC', 'LIMIT', 'OFFSET',
    'JOIN', 'LEFT', 'RIGHT', 'FULL', 'INNER', 'OUTER', 'CROSS', 'ON',
    'UNION', 'ALL', 'EXCEPT', 'INTERSECT', 'WITH', 'NULL', 'IS', 'LIKE',
    'ILIKE', 'IN', 'BETWEEN', 'CASE', 'WHEN', 'THEN', 'ELSE', 'END',
    'CAST', 'COUNT', 'SUM', 'AVG', 'MIN', 'MAX', 'TRUE', 'FALSE',
    'NULLS', 'FIRST', 'LAST', 'OVER', 'PARTITION',
)

# DuckDB normalizes these Unicode spaces; Python's isspace() uses a different set.
SQL_SPACES = frozenset(' \t\n\r\f\u00a0\u202f\u205f\u2060\u3000\ufeff').union(
    map(chr, range(0x2000, 0x200C)),
)


def _word(character):
    # DuckDB accepts non-ASCII symbols, including emoji and joiners, in bare names.
    return (
        character.isalnum() or character in '_$'
        or ord(character) >= 128 and character not in SQL_SPACES
    )


def _dollar_delimiter(text, index):
    end = index + 1
    while end < len(text) and text[end] != '$' and _word(text[end]):
        end += 1
    if end == len(text) or text[end] != '$':
        return None
    if end > index + 1 and text[index + 1] in '0123456789':
        return None
    return text[index:end + 1]


def _tokens(text):
    index = 0
    while index < len(text):
        start = index
        character = text[index]
        if character in SQL_SPACES:
            index += 1
            continue
        closed = True
        if text.startswith('--', index):
            kind = 'line_comment'
            while index < len(text) and text[index] not in '\r\n':
                index += 1
        elif text.startswith('/*', index):
            kind, depth = 'comment', 1
            index += 2
            while index < len(text) and depth:
                if text.startswith('/*', index):
                    depth += 1
                    index += 2
                elif text.startswith('*/', index):
                    depth -= 1
                    index += 2
                else:
                    index += 1
            closed = depth == 0
        elif character == '$' and (delimiter := _dollar_delimiter(text, index)):
            kind = 'literal'
            closing = text.find(delimiter, index + len(delimiter))
            closed = closing >= 0
            index = closing + len(delimiter) if closed else len(text)
        elif character in "'\"" or character in 'eE' and text.startswith("'", index + 1):
            escaped = character in 'eE'
            kind = 'identifier' if character == '"' else 'literal'
            if escaped:
                index += 1
                character = "'"
            index += 1
            closed = False
            while index < len(text):
                if escaped and text[index] == '\\':
                    index = min(index + 2, len(text))
                elif text[index] != character:
                    index += 1
                elif text.startswith(character * 2, index):
                    index += 2
                else:
                    index += 1
                    closed = True
                    break
        elif _word(character):
            kind = 'word'
            while index < len(text) and _word(text[index]):
                index += 1
        else:
            kind = 'punctuation'
            index += 1
        yield kind, start, index, closed


def complete_sql(text, position, columns, limit=100):
    """Return Python string offsets and at most limit replacement strings.

    Only the immediately preceding FROM/JOIN or dot supplies context. Identifiers
    are always quoted; aliases and query validity remain the SQL engine's job.
    """
    if not isinstance(text, str) or type(position) is not int or not 0 <= position <= len(text):
        raise ValueError('Choose a valid SQL text and cursor position.')
    if (
        not isinstance(columns, Sequence) or isinstance(columns, (str, bytes))
        or any(not isinstance(column, str) for column in columns)
    ):
        raise ValueError('SQL columns must be a sequence of text names.')
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('Choose a SQL completion limit from 1 to 100.')

    start = end = position
    prefix, previous, quoted = '', None, False
    for kind, left, right, closed in _tokens(text):
        if left > position:
            break
        if kind in {'literal', 'comment', 'line_comment'}:
            if left <= position < right or position == right and (not closed or kind == 'line_comment'):
                return position, position, []
        elif kind in {'word', 'identifier'} and left <= position <= right:
            start, end = left, right
            quoted = kind == 'identifier'
            prefix = (
                text[left + 1:min(position, right - int(closed))].replace('""', '"')
                if quoted else text[left:position]
            )
            break
        if right <= position and kind not in {'comment', 'line_comment'}:
            previous = kind, text[left:right].upper()

    table = previous in {('word', 'FROM'), ('word', 'JOIN')}
    qualified = previous == ('punctuation', '.')
    keywords = () if table or quoted or qualified else KEYWORDS
    candidates = (
        [('csv_data', 'csv_data')] if table else chain(
            ((word, word) for word in keywords),
            [('csv_data', 'csv_data')] if not quoted and not qualified else (),
            ((column, '"' + column.replace('"', '""') + '"') for column in columns),
        )
    )
    choices, seen = [], set()
    for name, replacement in candidates:
        if name.casefold().startswith(prefix.casefold()) and replacement not in seen:
            choices.append(replacement)
            seen.add(replacement)
            if len(choices) == limit:
                break
    return start, end, choices

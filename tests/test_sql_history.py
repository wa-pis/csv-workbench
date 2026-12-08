import json

import pytest
from PySide6.QtCore import QSettings

from csv_workbench.sql_history import (
    HISTORY_CHAR_LIMIT,
    HISTORY_KEY,
    HISTORY_LIMIT,
    QUERY_LIMIT,
    clear_query_history,
    query_history,
    remember_query,
    remove_query,
)


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / 'history.ini'), QSettings.Format.IniFormat)


def test_history_persists_exact_queries_deduplicates_and_is_shared(settings):
    first = 'WITH x AS (\n SELECT "ёж 🦔" FROM csv_data\n) SELECT * FROM x;\n'
    second = 'SELECT \'quoted "value"\', NULL, \'\' FROM csv_data'
    assert remember_query(settings, first)
    assert remember_query(settings, second)
    other_tab = QSettings(settings.fileName(), QSettings.Format.IniFormat)
    assert query_history(other_tab) == [second, first]
    assert remember_query(other_tab, first)
    assert query_history(settings) == [first, second]


def test_history_retains_only_fifty_recent_distinct_queries(settings):
    for i in range(HISTORY_LIMIT + 10):
        remember_query(settings, f'SELECT {i} FROM csv_data')
    assert query_history(settings) == [
        f'SELECT {i} FROM csv_data' for i in range(HISTORY_LIMIT + 9, 9, -1)
    ]


def test_whitespace_is_preserved_and_distinguishes_queries(settings):
    remember_query(settings, 'SELECT 1')
    remember_query(settings, ' SELECT 1\r\n')
    assert query_history(settings) == [' SELECT 1\r\n', 'SELECT 1']


def test_history_limits_query_and_total_size_without_affecting_execution_text(settings):
    assert not remember_query(settings, 'x' * (QUERY_LIMIT + 1))
    assert not remember_query(settings, ' \n\t')
    for i in range(HISTORY_LIMIT):
        # JSON escapes expand NUL sixfold; the persisted JSON must still be bounded.
        remember_query(settings, f'SELECT {i},\'' + '\0' * (QUERY_LIMIT - 30) + "'")
    raw = settings.value(HISTORY_KEY, type=str)
    assert len(raw) <= HISTORY_CHAR_LIMIT
    assert 0 < len(query_history(settings)) < HISTORY_LIMIT
    assert query_history(settings)[0].startswith(f'SELECT {HISTORY_LIMIT - 1},')


@pytest.mark.parametrize('raw', [
    'null', 'true', '42', '{}', '"query"', '[', 'x' * (HISTORY_CHAR_LIMIT + 1),
    '[' * 10_000 + ']' * 10_000,
])
def test_corrupt_or_unbounded_history_is_ignored(settings, raw):
    settings.setValue(HISTORY_KEY, raw)
    assert query_history(settings) == []
    remember_query(settings, 'SELECT * FROM csv_data')
    assert query_history(settings) == ['SELECT * FROM csv_data']


def test_invalid_entries_are_skipped_and_removal_does_not_change_other_queries(settings):
    settings.setValue(HISTORY_KEY, json.dumps([
        None, True, 3, ['SELECT'], '', ' ', 'SELECT 1', 'SELECT 1', 'x' * (QUERY_LIMIT + 1), 'SELECT 2',
    ]))
    assert query_history(settings) == ['SELECT 1', 'SELECT 2']
    remove_query(settings, 'SELECT 1')
    assert query_history(settings) == ['SELECT 2']
    remove_query(settings, 'missing')
    assert query_history(settings) == ['SELECT 2']
    clear_query_history(settings)
    assert query_history(QSettings(settings.fileName(), QSettings.Format.IniFormat)) == []


def test_history_keeps_failed_or_cancelled_attempts_without_executing_them(settings):
    # Recording a query is a preferences operation; no SQL parser or connection is needed.
    text = 'SELECT invalid syntax; DROP TABLE csv_data'
    remember_query(settings, text)
    assert query_history(settings) == [text]


def test_invalid_query_type_is_rejected(settings):
    with pytest.raises(ValueError, match='must be text'):
        remember_query(settings, None)

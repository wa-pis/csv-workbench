"""Bounded local history of attempted SQL queries, shared by document tabs."""

import json

from PySide6.QtCore import QSettings

HISTORY_KEY = 'sqlQueryHistory'
HISTORY_LIMIT = 50
QUERY_LIMIT = 65_536
HISTORY_CHAR_LIMIT = 1_048_576


def _bounded(queries):
    result = []
    seen = set()
    for query in queries:
        if (isinstance(query, str) and query.strip() and len(query) <= QUERY_LIMIT
                and query not in seen):
            result.append(query)
            seen.add(query)
            if len(result) == HISTORY_LIMIT:
                break
    while len(json.dumps(result, ensure_ascii=False)) > HISTORY_CHAR_LIMIT:
        result.pop()
    return result


def query_history(settings):
    raw = settings.value(HISTORY_KEY, '[]', type=str)
    if len(raw) > HISTORY_CHAR_LIMIT:
        return []
    try:
        queries = json.loads(raw)
    except (ValueError, RecursionError):
        return []
    return _bounded(queries) if isinstance(queries, list) else []


def _save(settings, queries):
    settings.setValue(HISTORY_KEY, json.dumps(_bounded(queries), ensure_ascii=False))
    settings.sync()
    if settings.status() != QSettings.Status.NoError:
        raise OSError('Could not save local SQL query history.')


def remember_query(settings, query):
    if not isinstance(query, str):
        raise ValueError('SQL query must be text.')  # noqa: TRY004
    if not query.strip() or len(query) > QUERY_LIMIT:
        return False
    _save(settings, [query, *query_history(settings)])
    return True


def remove_query(settings, query):
    _save(settings, [entry for entry in query_history(settings) if entry != query])


def clear_query_history(settings):
    _save(settings, [])

"""Reusable frequencies for a column filter, with bounded search pages."""

from dataclasses import replace

from csv_workbench.core import (
    PAGE_SIZE,
    CsvFormat,
    prepare_editable_result,
    prepare_result,
)


def prepare_column_values(path, selection, edits, column, *, cancel, fmt=None):
    """Count effective values, ignoring only this column's value-list filter.

    The caller owns the returned DiskResult and must release its scratch directory.
    """
    cancel.check()
    fmt = fmt or CsvFormat()
    selection = replace(
        selection,
        value_filters=tuple(group for group in selection.value_filters if group[0] != column),
        sort_column=None,
        descending=False,
        extra_sort=(),
        visible_columns=(column,),
        column_order=(),
        pinned_columns=(),
    )
    if edits:
        result = prepare_editable_result(
            path, selection, edits, distinct=column, cancel=cancel, fmt=fmt,
        )
    else:
        result = prepare_result(path, selection, distinct=column, cancel=cancel, fmt=fmt)
    try:
        cancel.check()
    except BaseException:
        result.scratch.cleanup()
        raise
    return result


def column_values_page(result, search, offset, *, cancel, limit=PAGE_SIZE):
    """Return at most one page of (raw value, frequency) and a continuation flag."""
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= PAGE_SIZE:
        raise ValueError(f'Choose a nonnegative offset and a page size from 1 to {PAGE_SIZE}.')
    if not isinstance(search, str):
        raise ValueError('Column value search must be text.')  # noqa: TRY004
    cancel.check()
    where = ' WHERE contains(lower("Value"), lower(?))' if search else ''
    params = [str(result.path), *([search] if search else []), limit + 1, offset]
    with cancel.connection() as connection:
        # Distinct output is already sorted; this single-file scan, WHERE and LIMIT
        # preserve that order with Cancellation's preserve_insertion_order setting.
        rows = connection.execute(
            'SELECT "Value", "Frequency" FROM read_parquet(?)'
            f'{where} LIMIT ? OFFSET ?',
            params,
        ).fetchall()
    cancel.check()
    return rows[:limit], len(rows) > limit

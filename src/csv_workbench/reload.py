"""Prepare a replacement view without changing the open document or its edits."""

from csv_workbench.core import (
    WIDE_CSV_COLUMNS,
    Selection,
    file_revision,
    prepare_editable_result,
    prepare_result,
    read_columns,
    read_editable_page,
    read_page,
)


def prepare_reload(path, selection, fmt, *, cancel):
    cancel.check()
    revision = file_revision(path)
    result = None
    try:
        headers = read_columns(path, cancel=cancel, fmt=fmt)
        referenced = {name for name, _ in selection.filters}
        referenced.update(name for name, _, _ in selection.exact_filters)
        referenced.update(name for name, _ in selection.value_filters)
        referenced.update(name for name, *_ in selection.operator_filters)
        referenced.update(name for name, _ in selection.extra_sort)
        if selection.sort_column is not None:
            referenced.add(selection.sort_column)
        referenced.update(selection.visible_columns or ())
        referenced.update(selection.column_order)
        referenced.update(selection.pinned_columns)
        referenced.update(name for name, _, _ in selection.column_types)
        referenced.update(name for name, _ in selection.sort_types)
        if missing := referenced.difference(headers):
            raise ValueError(
                "Cannot reload: CSV columns used by the current view are missing: "
                + ", ".join(sorted(missing))
                + ". The current view and edits have been kept."
            )

        identified = selection != Selection()
        if selection.sort_column is not None or len(headers) > WIDE_CSV_COLUMNS:
            if identified:
                result = prepare_editable_result(path, selection, {}, cancel=cancel, fmt=fmt)
            else:
                result = prepare_result(path, selection, cancel=cancel, fmt=fmt)
            page = result.page(0, cancel=cancel)
        elif identified:
            page = read_editable_page(path, 0, selection, {}, cancel=cancel, fmt=fmt)
        else:
            page = read_page(path, 0, selection, cancel=cancel, fmt=fmt)
        if file_revision(path) != revision:
            raise ValueError("The source CSV changed during reload. Try reloading again.")
        cancel.check()
        return revision, page, result, headers
    except BaseException:
        if result is not None:
            result.scratch.cleanup()
        raise

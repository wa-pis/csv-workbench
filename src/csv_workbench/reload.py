"""Prepare a replacement view without changing the open document or its edits."""

from dataclasses import replace

from csv_workbench.chart_settings import chart_columns, chart_settings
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


def reload_selection(selection, edits, saved_edits):
    """Rebind view settings to saved column identities after explicit Discard."""
    from csv_workbench.schema import DocumentSchema

    current = getattr(edits, 'schema', None)
    saved = getattr(saved_edits, 'schema', None)
    if current is None and saved is None:
        return selection
    if saved_edits is None:
        raise ValueError("The saved column schema is unavailable. Save As before reloading.")
    basis = current or saved
    current = current or DocumentSchema.initial(basis.base_headers)
    saved = saved or DocumentSchema.initial(basis.base_headers)
    if current.base_headers != saved.base_headers:
        raise ValueError("The saved column schema belongs to a different source.")
    saved_names = {column.id: column.name for column in saved.columns}
    names = {column.name: saved_names.get(column.id) for column in current.columns}

    def rules(values):
        return tuple((names[name], *values) for name, *values in values if names.get(name) is not None)

    def fields(values):
        return tuple(names[name] for name in values if names.get(name) is not None)

    sort = rules(selection.sort_keys)
    first, descending = sort[0] if sort else (None, False)
    visible = None if selection.visible_columns is None else fields(selection.visible_columns)
    chart = chart_settings(selection.chart_settings)
    if chart is not None:
        if any(names.get(name) is None for name in chart_columns(selection.chart_settings)):
            chart = None
        else:
            chart = replace(chart, x=names[chart.x], y=names[chart.y] if chart.y is not None else None)
    return replace(
        selection,
        filters=rules(selection.filters), exact_filters=rules(selection.exact_filters),
        value_filters=rules(selection.value_filters), operator_filters=rules(selection.operator_filters),
        sort_column=first, descending=descending, extra_sort=sort[1:],
        visible_columns=visible or None, column_order=fields(selection.column_order),
        pinned_columns=fields(selection.pinned_columns), column_types=rules(selection.column_types),
        sort_types=rules(selection.sort_types), display_formats=rules(selection.display_formats),
        chart_settings=chart if chart is not None else (),
    )


def prepare_reload(path, selection, fmt, *, cancel, current_schema=None, saved_schema=None,
                   discard_schema=False):
    cancel.check()
    if current_schema is not None:
        from csv_workbench.schema import DocumentSchema

        saved = saved_schema or DocumentSchema.initial(current_schema.base_headers)
        if current_schema.columns != saved.columns and not discard_schema:
            raise ValueError(
                "The document has unsaved column changes. "
                "Save them or explicitly discard them before reloading."
            )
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
        referenced.update(name for name, *_ in selection.display_formats)
        referenced.update(chart_columns(selection.chart_settings))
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

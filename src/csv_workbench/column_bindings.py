"""Name bindings for stable document schema operations, independent of Qt."""

from dataclasses import replace

from csv_workbench.chart_settings import chart_columns, chart_settings


def column_dependencies(selection, name):
    groups = {
        "filters": (*selection.filters, *selection.exact_filters,
                    *selection.value_filters, *selection.operator_filters),
        "sort keys": selection.sort_keys,
        "validation types": selection.column_types,
        "sort types": selection.sort_types,
        "display formats": selection.display_formats,
        "chart settings": tuple((value,) for value in chart_columns(selection.chart_settings)),
        "visible columns": tuple((value,) for value in (selection.visible_columns or ())),
        "column order": tuple((value,) for value in selection.column_order),
        "pinned columns": tuple((value,) for value in selection.pinned_columns),
    }
    return tuple(label for label, rules in groups.items() if any(rule[0] == name for rule in rules))


def schema_selection(selection, operation, before_headers, after_headers, column=None):
    """Keep every named binding on rename; delete only explicitly approved bindings."""
    old = before_headers[column] if column is not None else None
    new = after_headers[column] if operation == "rename" else None

    def names(values):
        return tuple(new if value == old and operation == "rename" else value
                     for value in values if not (operation == "delete" and value == old))

    def rules(values):
        return tuple((new if rule[0] == old and operation == "rename" else rule[0], *rule[1:])
                     for rule in values if not (operation == "delete" and rule[0] == old))

    keys = rules(selection.sort_keys)
    visible = None if selection.visible_columns is None else names(selection.visible_columns)
    if visible is not None:
        if operation in {"add", "duplicate"}:
            visible = (*visible, after_headers[-1])
        if not visible:
            visible = (after_headers[0],)
    display = rules(selection.display_formats)
    if operation == "duplicate":
        display += tuple((after_headers[-1], *rule[1:]) for rule in selection.display_formats
                         if rule[0] == old)
    chart = chart_settings(selection.chart_settings)
    if chart is not None and operation == "rename":
        chart = replace(chart, x=new if chart.x == old else chart.x,
                        y=new if chart.y == old else chart.y)
    elif operation == "delete" and old in chart_columns(selection.chart_settings):
        chart = None
    return replace(
        selection, filters=rules(selection.filters), exact_filters=rules(selection.exact_filters),
        value_filters=rules(selection.value_filters), operator_filters=rules(selection.operator_filters),
        sort_column=keys[0][0] if keys else None, descending=keys[0][1] if keys else False,
        extra_sort=keys[1:], visible_columns=visible, column_order=names(selection.column_order),
        pinned_columns=names(selection.pinned_columns), column_types=rules(selection.column_types),
        sort_types=rules(selection.sort_types), display_formats=display,
        chart_settings=chart if chart is not None else (),
    )

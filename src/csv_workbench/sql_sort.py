"""Select row identities without carrying wide CSV payloads through DuckDB sorts."""

import json

import duckdb

_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _contains(expression, classes=(), *, functions=()):
    if isinstance(expression, dict):
        return (
            expression.get("class") in classes
            or (expression.get("class") == "FUNCTION"
                and expression.get("function_name", "").lower() in functions)
            or any(_contains(value, classes, functions=functions) for value in expression.values())
        )
    return isinstance(expression, list) and any(
        _contains(value, classes, functions=functions) for value in expression
    )


def _plain_star(expression, *, columns):
    return (
        expression.get("class") == "STAR"
        and expression.get("columns") is columns
        and not any(expression.get(key) for key in (
            "alias", "exclude_list", "replace_list", "qualified_exclude_list", "rename_list", "expr",
        ))
    )


def _column(qualifier, name):
    return {"class": "COLUMN_REF", "type": "COLUMN_REF", "column_names": [qualifier, name]}


def _whole_row_reference(expression, qualifier):
    if isinstance(expression, dict):
        if expression.get("class") == "COLUMN_REF":
            names = expression.get("column_names", [])
            if len(names) == 1 and names[0].translate(_ASCII_LOWER) == qualifier.translate(_ASCII_LOWER):
                return True
        return any(_whole_row_reference(value, qualifier) for value in expression.values())
    return isinstance(expression, list) and any(
        _whole_row_reference(value, qualifier) for value in expression
    )


def thin_sorted_query(connection, sql, columns, *, source_query, rowid_name):
    """Return an equivalent identity-only SELECT, or None for unsupported SQL.

    The trusted ``source_query`` exposes canonical CSV columns and an immutable
    hidden identity. DuckDB owns parsing, binding and printing; SQL is not patched.
    """
    document = json.loads(connection.execute("SELECT json_serialize_sql(?)", [sql]).fetchone()[0])
    statements = document.get("statements", [])
    if document.get("error") or len(statements) != 1 or not columns:
        return None
    node = statements[0]["node"]
    modifiers = node.get("modifiers", [])
    orders = [modifier for modifier in modifiers if modifier["type"] == "ORDER_MODIFIER"]
    expressions = node.get("select_list", [])
    source = node.get("from_table", {})
    if (
        node["type"] != "SELECT_NODE"
        or len(orders) != 1
        or any(modifier["type"] not in {"ORDER_MODIFIER", "LIMIT_MODIFIER"}
               for modifier in modifiers)
        or node.get("cte_map", {}).get("map")
        or node.get("group_expressions") or node.get("group_sets")
        or node.get("having") or node.get("qualify") or node.get("sample")
        or node.get("aggregate_handling") != "STANDARD_HANDLING"
        or len(expressions) != 1 or not _plain_star(expressions[0], columns=False)
        or source.get("type") != "BASE_TABLE" or source.get("table_name", "").lower() != "csv_data"
        or source.get("schema_name", "").lower() not in {"", "main"}
        or any(source.get(key) for key in ("sample", "catalog_name", "column_name_alias", "at_clause"))
        or _contains(node.get("where_clause"), {
            "STAR", "SUBQUERY", "LAMBDA", "WINDOW", "POSITIONAL_REFERENCE",
        })
        or _contains(modifiers, {"SUBQUERY", "LAMBDA", "WINDOW"})
        or _contains(node, functions={"current_query"})
    ):
        return None

    qualifier = source.get("alias") or source["table_name"]
    relation = expressions[0].get("relation_name")
    if relation and relation.translate(_ASCII_LOWER) != qualifier.translate(_ASCII_LOWER):
        return None
    if _whole_row_reference(node.get("where_clause"), qualifier) or _whole_row_reference(orders, qualifier):
        return None
    for modifier in orders:
        rewritten = []
        for order in modifier["orders"]:
            expression = order["expression"]
            if expression["class"] == "STAR":
                # ALL and COLUMNS(*) have the same AST and the same meaning for SELECT *.
                if not _plain_star(expression, columns=True) or expression.get("relation_name"):
                    return None
                rewritten.extend({**order, "expression": _column(qualifier, name)} for name in columns)
                continue
            if _contains(expression, {"STAR"}) or (
                expression["class"] != "POSITIONAL_REFERENCE"
                and _contains(expression, {"POSITIONAL_REFERENCE"})
            ):
                return None
            ordinal = None
            if expression["class"] == "POSITIONAL_REFERENCE":
                ordinal = expression["index"]
            elif expression["class"] == "CONSTANT":
                value = expression.get("value", {}).get("value")
                if type(value) is int:
                    ordinal = value
            if ordinal is not None:
                if not 1 <= ordinal <= len(columns):
                    return None
                expression = _column(qualifier, columns[ordinal - 1])
            rewritten.append({**order, "expression": expression})
        modifier["orders"] = rewritten

    template = json.loads(connection.execute(
        "SELECT json_serialize_sql(?)", [f"SELECT * FROM ({source_query})"]
    ).fetchone()[0])
    if template.get("error"):
        return None
    replacement = template["statements"][0]["node"]["from_table"]
    replacement["alias"] = qualifier
    node["from_table"] = replacement
    node["select_list"] = [_column(qualifier, rowid_name)]
    narrow = connection.execute("SELECT json_deserialize_sql(?)", [json.dumps(document)]).fetchone()[0]
    try:
        _ = connection.sql(narrow).description
    except duckdb.BinderException:
        return None
    return narrow

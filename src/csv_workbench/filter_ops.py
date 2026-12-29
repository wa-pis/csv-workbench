"""Strict, non-coercing filter predicates shared by narrow and wide CSV paths."""

import math
import re
from datetime import date

from csv_workbench.validation import PATTERNS

FILTER_TYPES = ("text", "integer", "number", "date", "boolean")
OPERATOR_LABELS = {
    "contains": "Contains", "not_contains": "Does not contain",
    "starts_with": "Starts with", "ends_with": "Ends with",
    "equals": "Equals", "not_equals": "Does not equal",
    "gt": "Greater than", "gte": "Greater than or equal",
    "lt": "Less than", "lte": "Less than or equal", "between": "Between",
    "is_null": "Is NULL", "is_not_null": "Is not NULL",
    "is_empty": "Is empty", "is_not_empty": "Is not empty",
}
_UNARY = ("is_null", "is_not_null", "is_empty", "is_not_empty")
_EQUALITY = ("equals", "not_equals")
_ORDERED = (*_EQUALITY, "gt", "gte", "lt", "lte", "between")
_TEXT = ("contains", "not_contains", "starts_with", "ends_with", *_EQUALITY)


def operators_for(kind):
    if kind not in FILTER_TYPES:
        raise ValueError(f"Unknown filter type: {kind}")
    return (*(_TEXT if kind == "text" else _EQUALITY if kind == "boolean" else _ORDERED),
            *_UNARY)


def _ascii_integer(value):
    """Parse exponent digits without changing Python's process-wide digit limit."""
    negative = value.startswith("-")
    digits = value.lstrip("+-").lstrip("0")
    number = 0
    for start in range(0, len(digits), 9):
        chunk = digits[start:start + 9]
        number = number * 10 ** len(chunk) + int(chunk)
    return -number if negative else number


def _integer_text(value):
    negative = value < 0
    value = abs(value)
    chunks = []
    while value >= 10**9:
        value, remainder = divmod(value, 10**9)
        chunks.append(f"{remainder:09d}")
    return ("-" if negative else "") + str(value) + "".join(reversed(chunks))


def _numeric_parts(value):
    mantissa, *power = value.lower().split("e")
    digits = mantissa.lstrip("+-").replace(".", "").lstrip("0")
    if not digits:
        return 0, 0, ""
    exponent = _ascii_integer(power[0]) if power else 0
    exponent += len(digits) - (len(mantissa.split(".", 1)[1]) if "." in mantissa else 0)
    return (-1 if value.startswith("-") else 1), exponent, digits.rstrip("0")


def _compare_numbers(left, right):
    if left[0] != right[0]:
        return (left[0] > right[0]) - (left[0] < right[0])
    if not left[0]:
        return 0
    return left[0] * ((left[1:] > right[1:]) - (left[1:] < right[1:]))


def _parsed(value, kind):
    if kind == "text":
        return value
    if value is None or re.fullmatch(PATTERNS[kind], value) is None:
        raise ValueError(f"Invalid {kind} filter value.")
    if kind == "number":
        if not math.isfinite(float(value)):
            raise ValueError("Number filter values must be finite.")
        return _numeric_parts(value)
    if kind == "integer":
        return _numeric_parts(value)
    if kind == "date":
        return date.fromisoformat(value)
    return value.lower() == "true"


def parse_operator_filters(rules):
    if not isinstance(rules, (tuple, list)):
        raise ValueError("Invalid operator filters.")  # noqa: TRY004
    parsed = []
    for rule in rules:
        if (not isinstance(rule, (tuple, list)) or len(rule) != 5
                or not isinstance(rule[0], str) or not rule[0]
                or not isinstance(rule[1], str) or not isinstance(rule[2], str)
                or rule[2] not in FILTER_TYPES or rule[1] not in operators_for(rule[2])):
            raise ValueError("Invalid operator filter.")
        _, operator, kind, value, upper = rule
        if operator in _UNARY:
            if value is not None or upper is not None:
                raise ValueError("NULL and empty filters do not accept values.")
        else:
            if not isinstance(value, str):
                raise ValueError("Filter value must be a string.")
            lower_value = _parsed(value, kind)
            if operator == "between":
                if not isinstance(upper, str):
                    raise ValueError("Between requires two values.")
                upper_value = _parsed(upper, kind)
                comparison = (_compare_numbers(lower_value, upper_value)
                              if kind in {"number", "integer"}
                              else (lower_value > upper_value) - (lower_value < upper_value))
                if comparison > 0:
                    raise ValueError("Lower filter bound must not exceed the upper bound.")
            elif upper is not None:
                raise ValueError("This filter accepts one value.")
        parsed.append(tuple(rule))
    return tuple(parsed)


def _number_comparison(value, bound):
    sign, exponent, significant = _numeric_parts(bound)
    mantissa = f"split_part(lower({value}), 'e', 1)"
    digits = f"ltrim(regexp_replace({mantissa}, '[^0-9]', '', 'g'), '0')"
    actual_sign = f"CASE WHEN {digits} = '' THEN 0 WHEN starts_with({value}, '-') THEN -1 ELSE 1 END"
    if not sign:
        return actual_sign, []
    actual_exponent = (
        f"(try_cast(coalesce(nullif(regexp_extract({value}, "
        "'[eE]([+-]?[0-9]+)$', 1), ''), '0') AS BIGNUM)"
        f" + cast(length({digits}) - length(split_part({mantissa}, '.', 2)) AS BIGNUM))"
    )
    actual_significant = f"rtrim({digits}, '0')"
    comparison = (
        f"CASE WHEN ({actual_sign}) < {sign} THEN -1 "
        f"WHEN ({actual_sign}) > {sign} THEN 1 "
        f"WHEN {actual_exponent} < cast(? AS BIGNUM) THEN {-sign} "
        f"WHEN {actual_exponent} > cast(? AS BIGNUM) THEN {sign} "
        f"WHEN {actual_significant} < ? THEN {-sign} "
        f"WHEN {actual_significant} > ? THEN {sign} ELSE 0 END"
    )
    exponent = _integer_text(exponent)
    return comparison, [exponent, exponent, significant, significant]


def operator_sql(rule, quoted_value):
    """Return a parameterized predicate for an already validated/quoted column."""
    _, operator, kind, value, upper = parse_operator_filters((rule,))[0]
    name = quoted_value
    if operator in _UNARY:
        return {
            "is_null": f"{name} IS NULL",
            "is_not_null": f"{name} IS NOT NULL",
            "is_empty": f"coalesce({name} = '', false)",
            "is_not_empty": f"({name} IS NOT NULL AND {name} <> '')",
        }[operator], []
    if kind == "text":
        if operator in _EQUALITY:
            expression = f"{name} {'=' if operator == 'equals' else '<>'} ?"
        else:
            function = {"contains": "contains", "not_contains": "contains",
                        "starts_with": "starts_with", "ends_with": "ends_with"}[operator]
            expression = f"{function}(lower({name}), lower(?))"
            if operator == "not_contains":
                expression = f"NOT {expression}"
        return f"coalesce(({expression}), false)", [value]
    valid = f"regexp_full_match({name}, '{PATTERNS[kind]}')"
    integer = f"try_cast(CASE WHEN {valid} THEN {name} END AS BIGNUM)"
    if kind == "number":
        valid += f" AND isfinite(try_cast({name} AS DOUBLE))"
    elif kind == "integer":
        valid += f" AND {integer} IS NOT NULL"
    elif kind == "date":
        valid += (f" AND try_cast({name} AS DATE) IS NOT NULL"
                  f" AND year(try_cast({name} AS DATE)) BETWEEN 1 AND 9999")
    operators = {"equals": "=", "not_equals": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}

    def compare(bound, operation):
        if kind == "number":
            expression, params = _number_comparison(name, bound)
            return f"({expression}) {operators[operation]} 0", params
        parsed, cast = {
            "integer": (integer, "BIGNUM"),
            "date": (f"try_cast({name} AS DATE)", "DATE"),
            "boolean": (f"lower({name}) = 'true'", "BOOLEAN"),
        }[kind]
        return f"({parsed}) {operators[operation]} cast(? AS {cast})", [bound]

    expression, params = compare(value, "gte" if operator == "between" else operator)
    if operator == "between":
        second, second_params = compare(upper, "lte")
        expression = f"({expression}) AND ({second})"
        params.extend(second_params)
    return f"coalesce(({valid}) AND ({expression}), false)", params


def operator_matcher(rule, column):
    """Compile one condition for a streamed effective row, parsing bounds once."""
    from csv_workbench.core import search_lower

    _, operator, kind, value, upper = parse_operator_filters((rule,))[0]
    if operator in _UNARY:
        checks = {
            "is_null": lambda actual: actual is None,
            "is_not_null": lambda actual: actual is not None,
            "is_empty": lambda actual: actual == "",
            "is_not_empty": lambda actual: actual is not None and actual != "",
        }
        return lambda row: checks[operator](row[column])
    bound = _parsed(value, kind)
    upper_bound = _parsed(upper, kind) if upper is not None else None
    needle = search_lower(value) if kind == "text" else None

    def matches(row):
        actual = row[column]
        if actual is None:
            return False
        if kind == "text":
            if operator in _EQUALITY:
                return (actual == value) == (operator == "equals")
            actual = search_lower(actual)
            if operator == "starts_with":
                return actual.startswith(needle)
            if operator == "ends_with":
                return actual.endswith(needle)
            return (needle in actual) == (operator == "contains")
        try:
            actual = _parsed(actual, kind)
        except (ValueError, OverflowError):
            return False
        comparison = (_compare_numbers(actual, bound) if kind in {"integer", "number"}
                      else (actual > bound) - (actual < bound))
        if operator == "between":
            upper_comparison = (_compare_numbers(actual, upper_bound)
                                if kind in {"integer", "number"}
                                else (actual > upper_bound) - (actual < upper_bound))
            return comparison >= 0 and upper_comparison <= 0
        return {"equals": comparison == 0, "not_equals": comparison != 0,
                "gt": comparison > 0, "gte": comparison >= 0,
                "lt": comparison < 0, "lte": comparison <= 0}[operator]

    return matches

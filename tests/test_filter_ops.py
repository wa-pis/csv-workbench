import math
import re
import sys
from datetime import date
from decimal import Decimal

import duckdb
import pytest

from csv_workbench.core import Selection
from csv_workbench.filter_ops import (
    FILTER_TYPES,
    OPERATOR_LABELS,
    operator_matcher,
    operator_sql,
    operators_for,
    parse_operator_filters,
)


def matching(values, operator, kind, value=None, upper=None):
    rule = ("v", operator, kind, value, upper)
    predicate, params = operator_sql(rule, '"v"')
    with duckdb.connect() as connection:
        connection.execute('CREATE TABLE cells (i INTEGER, v VARCHAR)')
        connection.executemany('INSERT INTO cells VALUES (?, ?)', enumerate(values))
        actual = [row[0] for row in connection.execute(
            f'SELECT i FROM cells WHERE {predicate} ORDER BY i', params,
        ).fetchall()]
    compiled = operator_matcher(rule, 0)
    assert actual == [index for index, cell in enumerate(values) if compiled((cell,))]
    return actual


def test_public_operators_and_canonical_metadata():
    assert FILTER_TYPES == ("text", "integer", "number", "date", "boolean")
    for kind in FILTER_TYPES:
        operators = operators_for(kind)
        assert len(set(operators)) == len(operators)
        assert set(operators) <= OPERATOR_LABELS.keys()
        assert set(operators[-4:]) == {"is_null", "is_not_null", "is_empty", "is_not_empty"}
    assert "between" not in operators_for("text")
    assert "gt" not in operators_for("boolean")
    with pytest.raises(ValueError):
        operators_for("float")
    rules = [["v", "gt", "integer", "001", None], ["v", "lt", "integer", "+9", None]]
    expected = (("v", "gt", "integer", "001", None), ("v", "lt", "integer", "+9", None))
    assert parse_operator_filters(rules) == expected
    assert Selection(operator_filters=rules).operator_filters == expected
    assert Selection(operator_filters=rules).filter_columns == {"v"}
    assert Selection(operator_filters=rules) != Selection()


@pytest.mark.parametrize("rules", [
    None, "text", {"v": "text"}, [None], [("v",)], [(1, "equals", "text", "a", None)],
    [("", "equals", "text", "a", None)], [("v", None, "text", "a", None)],
    [("v", "equals", None, "a", None)], [("v", "equals", "float", "1", None)],
    [("v", "like", "text", "%", None)], [("v", "gt", "text", "a", None)],
    [("v", "between", "boolean", "false", "true")], [("v", "equals", "text", None, None)],
    [("v", "equals", "integer", 1, None)], [("v", "equals", "text", "a", "b")],
    [("v", "is_null", "number", "", None)], [("v", "is_empty", "text", None, "")],
    [("v", "between", "integer", "2", None)], [("v", "between", "integer", "2", "1")],
    [("v", "between", "number", "-1.001", "-1.01")],
    [("v", "between", "date", "2024-02-29", "2023-12-31")],
])
def test_invalid_rule_metadata(rules):
    with pytest.raises(ValueError):
        Selection(operator_filters=rules)


@pytest.mark.parametrize("kind,invalid", [
    ("integer", ["", " 1", "1 ", "1.0", "1e2", "１２", "1_000", "+-1", "1' OR TRUE --"]),
    ("number", ["", " 1", "NaN", "Infinity", "1e309", "１２", "1_000", "1e", "."]),
    ("date", ["", "2023-02-29", "0000-01-01", "2024-2-01", "2024-01-01T00:00:00"]),
    ("boolean", ["", "1", "0", " true", "yes"]),
])
def test_invalid_typed_operands_and_upper_bounds(kind, invalid):
    for value in invalid:
        with pytest.raises(ValueError):
            parse_operator_filters((("v", "equals", kind, value, None),))
        if kind != "boolean":
            valid = {"integer": "0", "number": "0", "date": "0001-01-01"}[kind]
            with pytest.raises(ValueError):
                parse_operator_filters((("v", "between", kind, valid, value),))


@pytest.mark.parametrize("kind", FILTER_TYPES)
@pytest.mark.parametrize("operator,expected", [
    ("is_null", [0]), ("is_not_null", [1, 2, 3, 4]),
    ("is_empty", [1]), ("is_not_empty", [2, 3, 4]),
])
def test_unary_filters_preserve_raw_null_empty_distinction(kind, operator, expected):
    assert matching([None, "", "NULL", "invalid", "0"], operator, kind) == expected


@pytest.mark.parametrize("operator,bound,expected", [
    ("contains", "ΟΣ it", [0, 2]), ("not_contains", "ΟΣ it", [1, 3, 4, 5, 6, 7, 8]),
    ("starts_with", "i", [0, 3]), ("ends_with", "İT", [0, 1, 2]),
    ("contains", "ss", [4]), ("contains", "ß", [3]),
    ("contains", "𐐀", [5, 6]), ("equals", "NULL", [7]),
    ("not_equals", "NULL", [0, 1, 2, 3, 4, 5, 6, 8]), ("equals", "", [8]),
    ("contains", "", list(range(9))), ("not_contains", "", []),
])
def test_text_unicode_literal_and_case_sensitive_equality(operator, bound, expected):
    values = ["İ ΟΣ it", "Ος it", "οσ IT", "İß", "SS", "𐐀", "𐐨", "NULL", "", None]
    assert matching(values, operator, "text", bound) == expected


@pytest.mark.parametrize("kind,values,bound,upper,expected", [
    ("integer", ["-2", "0", "+001", "2", "3", "1.0", "x", "", None], "0", "2", [1, 2, 3]),
    ("number", ["-2", "0e9999999999999999999999999999999", "-0", ".1", "1.", "2e0",
                "2.000000000000000000000000001", "1e309", "NaN", "", None], "0", "2", [1, 2, 3, 4, 5]),
    ("date", ["2023-12-31", "2024-02-29", "2024-03-01", "2024-03-02", "2023-02-29",
              "2024-2-29", "0000-01-01", "", None], "2024-02-29", "2024-03-01", [1, 2]),
])
def test_between_is_inclusive_strict_and_exact(kind, values, bound, upper, expected):
    assert matching(values, "between", kind, bound, upper) == expected


@pytest.mark.parametrize("kind,values,bound,equal,unequal", [
    ("integer", ["9007199254740992", "9007199254740993", "+09007199254740993", "1.0", "x", "", None],
     "9007199254740993", [1, 2], [0]),
    ("number", ["1.0000000000000000000000000001", "1.0000000000000000000000000002", "10e-1",
                "1.0", "NaN", "1e309", "", None], "1", [2, 3], [0, 1]),
    ("date", ["0001-01-01", "9999-12-31", "0000-01-01", "2023-02-29", "", None],
     "0001-01-01", [0], [1]),
    ("boolean", ["true", "TRUE", "True", "false", "FALSE", "1", " true", "", None],
     "TRUE", [0, 1, 2], [3, 4]),
])
def test_typed_equality_excludes_invalid_and_null_even_for_not_equals(
    kind, values, bound, equal, unequal,
):
    assert matching(values, "equals", kind, bound) == equal
    assert matching(values, "not_equals", kind, bound) == unequal


@pytest.mark.parametrize("operator", ["equals", "not_equals", "gt", "gte", "lt", "lte", "between"])
def test_number_comparisons_agree_with_independent_decimal_oracle(operator):
    values = [f"{sign}{mantissa}e{exponent:+}" for sign in ("", "-", "+")
              for mantissa in ("0", "1", "12", "1201", "119999999999999999999999999", ".012")
              for exponent in (-300, -2, 0, 2, 200)]
    bound, upper = "1.2", "1201"
    low, high = Decimal(bound), Decimal(upper)
    checks = {"equals": lambda n: n == low, "not_equals": lambda n: n != low,
              "gt": lambda n: n > low, "gte": lambda n: n >= low,
              "lt": lambda n: n < low, "lte": lambda n: n <= low,
              "between": lambda n: low <= n <= high}
    expected = [index for index, value in enumerate(values) if checks[operator](Decimal(value))]
    assert matching(values, operator, "number", bound, upper if operator == "between" else None) == expected


def test_underflow_exponent_beyond_python_digit_limit_and_arbitrary_integer_precision():
    limit = sys.get_int_max_str_digits()
    tiny = "1e-" + "9" * 4500
    smaller = "1e-1" + "0" * 4500
    assert matching([smaller, tiny, "-" + tiny, "0", "0e" + "9" * 4500, None, ""],
                    "between", "number", tiny, "0.1") == [1]
    assert sys.get_int_max_str_digits() == limit
    bound = "1" + "0" * 4500
    assert matching(["9" * 4500, bound, "1" + "0" * 4499 + "1", "invalid", None],
                    "gt", "integer", bound) == [2]


def test_parameters_keep_sql_metacharacters_literal():
    injection = "' OR TRUE; DROP TABLE cells; --"
    assert matching([injection, "ordinary", "", None], "equals", "text", injection) == [0]
    predicate, params = operator_sql(('strange"column', "contains", "text", injection, None),
                                     '"strange""column"')
    assert injection not in predicate and params == [injection]


@pytest.mark.parametrize("kind,values", [
    ("integer", ["10", "+02", "-1", "1.0", "", None]),
    ("date", ["2024-01-01", "2023-01-01", "2023-02-29", "0000-01-01", "", None]),
])
@pytest.mark.parametrize("operator", ["gt", "gte", "lt", "lte"])
def test_integer_and_date_ordering_operator_oracle(kind, values, operator):
    bound = "2" if kind == "integer" else "2024-01-01"
    expected = []
    for index, value in enumerate(values):
        try:
            if value is None or (kind == "integer" and not re.fullmatch(r"[+-]?[0-9]+", value)):
                continue
            actual = int(value) if kind == "integer" else date.fromisoformat(value)
        except ValueError:
            continue
        target = int(bound) if kind == "integer" else date.fromisoformat(bound)
        if {"gt": actual > target, "gte": actual >= target,
            "lt": actual < target, "lte": actual <= target}[operator]:
            expected.append(index)
    assert matching(values, operator, kind, bound) == expected


def test_number_validity_uses_finite_double_but_comparison_never_rounds():
    assert math.isfinite(float("1e-999999999999999999999999999999"))
    assert matching(["1e-999999999999999999999999999999", "1e-999999999999999999999999999998",
                     "0", "-1e-999999999999999999999999999999"],
                    "gt", "number", "0") == [0, 1]

from dataclasses import FrozenInstanceError, replace
from decimal import ROUND_UP, Inexact, localcontext

import pytest

from csv_workbench.display_formats import (
    DATE_FORMATS,
    DISPLAY_KINDS,
    MAX_FORMAT_INPUT_CHARS,
    MAX_FORMAT_OUTPUT_CHARS,
    CellFormat,
    DisplayValue,
    display_formats,
    format_cell,
    parse_display_formats,
)


@pytest.mark.parametrize("kind", DISPLAY_KINDS)
def test_missing_empty_and_literal_null_remain_distinct(kind):
    spec = CellFormat(kind=kind)
    assert format_cell(None, spec) == DisplayValue("NULL")
    assert format_cell("", spec) == DisplayValue('""')
    literal = format_cell("NULL", spec)
    assert literal.text == "NULL"
    assert (literal.error is None) == (kind == "raw")


@pytest.mark.parametrize("value", ["000123.4500", "2024-02-29", " 1 ", "Ω Ж", "a\nb\r\nc", "\t"])
def test_default_and_wrap_only_formats_retain_complete_raw_text(value):
    assert format_cell(value) == DisplayValue(value)
    assert format_cell(value, CellFormat(wrap=True)) == DisplayValue(value)


@pytest.mark.parametrize(("value", "precision", "expected"), [
    ("000123.4500", 2, "123.45"),
    ("+000123.4500", 3, "123.450"),
    ("1.005", 2, "1.00"),
    ("1.015", 2, "1.02"),
    ("-1.005", 2, "-1.00"),
    ("-1.015", 2, "-1.02"),
    ("2.5", 0, "2"),
    ("3.5", 0, "4"),
    ("-2.5", 0, "-2"),
    ("9.999", 2, "10.00"),
    ("9007199254740993.555", 2, "9007199254740993.56"),
    ("1.0000000000015", 12, "1.000000000002"),
    ("1.0000000000005", 12, "1.000000000000"),
    (".125", 3, "0.125"),
    ("1.", 2, "1.00"),
    ("1.234E2", 2, "123.40"),
    ("12.345e-2", 4, "0.1234"),
    ("-0", 2, "-0.00"),
    ("-0.0001", 2, "-0.00"),
    ("+0", 0, "0"),
])
def test_number_fixed_precision_uses_exact_half_even_rounding(value, precision, expected):
    assert format_cell(value, CellFormat(kind="number", precision=precision)) == DisplayValue(expected)


@pytest.mark.parametrize(("kind", "value", "expected"), [
    ("number", "001234567.895", "1,234,567.90"),
    ("number", "-1234567.125", "-1,234,567.12"),
    ("integer", "+0001234567", "1,234,567"),
    ("integer", "-0001234567", "-1,234,567"),
    ("integer", "-000", "-0"),
    ("integer", "9007199254740993", "9,007,199,254,740,993"),
])
def test_grouping_is_explicit_and_locale_independent(kind, value, expected):
    assert format_cell(value, CellFormat(kind=kind, grouping=True)) == DisplayValue(expected)


def test_integer_format_avoids_float_and_integer_conversion_limits():
    raw = "123" * 1000
    result = format_cell(raw, CellFormat(kind="integer", grouping=True))
    assert result == DisplayValue(",".join(["123"] * 1000))
    assert len(result.text) <= MAX_FORMAT_OUTPUT_CHARS
    assert format_cell(raw, CellFormat(kind="number")).text == raw
    assert format_cell(raw, CellFormat(kind="number")).error


def test_maximum_bounded_integer_and_leading_zero_number_format_exactly():
    raw = "1" * MAX_FORMAT_INPUT_CHARS
    displayed = format_cell(raw, CellFormat(kind="integer", grouping=True))
    assert displayed.error is None
    assert displayed.text.replace(",", "") == raw
    assert len(displayed.text) <= MAX_FORMAT_OUTPUT_CHARS
    leading = "0" * (MAX_FORMAT_INPUT_CHARS - 1) + "1"
    assert format_cell(leading, CellFormat(kind="number")) == DisplayValue("1.00")


@pytest.mark.parametrize(("value", "expected"), [
    ("1e308", "1" + "0" * 308 + ".00"),
    ("1e-999999999999999", "0.00"),
    ("-1e-999999999999999", "-0.00"),
    ("1e-" + "9" * 3000, "0.00"),
    ("-1e-" + "9" * 3000, "-0.00"),
    ("0e" + "9" * 3000, "0.00"),
    ("-0e" + "9" * 3000, "-0.00"),
    ("0e-" + "9" * 3000, "0.00"),
])
def test_extreme_valid_exponents_have_bounded_deterministic_output(value, expected):
    result = format_cell(value, CellFormat(kind="number"))
    assert result == DisplayValue(expected)
    assert len(result.text) <= MAX_FORMAT_OUTPUT_CHARS


@pytest.mark.parametrize("value", [
    "NaN", "nan", "Infinity", "-Infinity", "1e309", "1e" + "9" * 3000,
    " 1", "1 ", "1,000", "1_000", "１２", "+", "1e", "1.2.3", "Ω Ж",
])
def test_invalid_numbers_keep_raw_text_and_expose_error(value):
    result = format_cell(value, CellFormat(kind="number"))
    assert result.text == value
    assert result.error == "Expected number"


@pytest.mark.parametrize("value", ["1.0", "1e2", " 1", "1,000", "１２", "-", "Ω Ж"])
def test_integer_interpretation_is_stricter_than_number(value):
    assert format_cell(value, CellFormat(kind="integer")) == DisplayValue(value, "Expected integer")


@pytest.mark.parametrize(("pattern", "expected"), [
    ("YYYY-MM-DD", "2024-02-29"),
    ("DD/MM/YYYY", "29/02/2024"),
    ("MM/DD/YYYY", "02/29/2024"),
    ("DD.MM.YYYY", "29.02.2024"),
])
def test_portable_date_output_and_leap_day(pattern, expected):
    assert format_cell("2024-02-29", CellFormat(kind="date", date_format=pattern)) == DisplayValue(expected)


@pytest.mark.parametrize(("raw", "expected"), [("0001-01-02", "02.01.0001"), ("9999-12-31", "31.12.9999")])
def test_date_year_padding_does_not_depend_on_platform_strftime(raw, expected):
    assert format_cell(raw, CellFormat(kind="date", date_format="DD.MM.YYYY")) == DisplayValue(expected)


@pytest.mark.parametrize("raw", [
    "2023-02-29", "0000-01-01", "10000-01-01", "2024-2-29", "2024-02-30",
    "29/02/2024", "2024-02-29T00:00:00", "20240229", " 2024-02-29", "Ω Ж",
])
def test_invalid_date_is_never_reinterpreted_as_local_day_or_null(raw):
    result = format_cell(raw, CellFormat(kind="date"))
    assert result == DisplayValue(raw, "Expected date (YYYY-MM-DD)")


def test_decimal_context_and_flags_are_not_read_or_mutated():
    with localcontext() as context:
        context.prec = 2
        context.rounding = ROUND_UP
        context.Emax = 2
        context.Emin = -2
        context.traps[Inexact] = True
        context.clear_flags()
        assert format_cell("123456.125", CellFormat(kind="number")) == DisplayValue("123456.12")
        assert format_cell("-1e-999999999999999", CellFormat(kind="number")) == DisplayValue("-0.00")
        assert context.prec == 2 and context.rounding == ROUND_UP
        assert context.Emax == 2 and context.Emin == -2
        assert context.traps[Inexact] is True and not any(context.flags.values())


def test_long_typed_values_retain_raw_text_without_running_validation(monkeypatch):
    import csv_workbench.display_formats as module

    raw = "1" * (MAX_FORMAT_INPUT_CHARS + 1)
    monkeypatch.setattr(module, "cell_error", lambda *_: pytest.fail("Unbounded validation"))
    result = format_cell(raw, CellFormat(kind="integer"))
    assert result.text == raw and "too long" in result.error
    assert format_cell(raw, CellFormat(wrap=True)) == DisplayValue(raw)


def test_rule_parser_freezes_lists_and_builds_independent_column_specs():
    rules = [["amount Ω", "number", 4, True, "YYYY-MM-DD", False],
             ["date", "date", 2, False, "DD.MM.YYYY", True]]
    canonical = parse_display_formats(rules)
    assert canonical == (tuple(rules[0]), tuple(rules[1]))
    settings = display_formats(rules)
    assert settings == {
        "amount Ω": CellFormat(kind="number", precision=4, grouping=True),
        "date": CellFormat(kind="date", date_format="DD.MM.YYYY", wrap=True),
    }
    rules[0][2] = 0
    assert canonical[0][2] == 4 and settings["amount Ω"].precision == 4
    with pytest.raises(FrozenInstanceError):
        settings["date"].wrap = False
    assert parse_display_formats([]) == ()


@pytest.mark.parametrize("rule", [
    None, "amount", [], ["amount"], ["", "raw", 2, False, "YYYY-MM-DD", False],
    [1, "raw", 2, False, "YYYY-MM-DD", False],
    ["amount", None, 2, False, "YYYY-MM-DD", False],
    ["amount", [], 2, False, "YYYY-MM-DD", False],
    ["amount", "float", 2, False, "YYYY-MM-DD", False],
    ["amount", "raw", True, False, "YYYY-MM-DD", False],
    ["amount", "raw", 2.0, False, "YYYY-MM-DD", False],
    ["amount", "raw", -1, False, "YYYY-MM-DD", False],
    ["amount", "raw", 13, False, "YYYY-MM-DD", False],
    ["amount", "raw", 2, 1, "YYYY-MM-DD", False],
    ["amount", "raw", 2, False, None, False],
    ["amount", "raw", 2, False, "%Y-%m-%d", False],
    ["amount", "raw", 2, False, [], False],
    ["amount", "raw", 2, False, "YYYY-MM-DD", 0],
    ["amount", "raw", 2, False, "YYYY-MM-DD", False, "extra"],
])
def test_malformed_rule_metadata_is_rejected_consistently(rule):
    with pytest.raises(ValueError):
        parse_display_formats([rule])


@pytest.mark.parametrize("rules", [None, "amount", {}, 1, {("amount", "raw", 2, False, "YYYY-MM-DD", False)}])
def test_malformed_rule_containers_are_rejected(rules):
    with pytest.raises(ValueError):
        parse_display_formats(rules)


def test_duplicate_column_rule_and_invalid_direct_specs_fail():
    rule = ("amount", "raw", 2, False, DATE_FORMATS[0], False)
    with pytest.raises(ValueError):
        parse_display_formats([rule, rule])
    with pytest.raises(ValueError):
        replace(CellFormat(), precision=True)
    with pytest.raises(ValueError):
        format_cell("1", None)

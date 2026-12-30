"""Independent arithmetic and bounded-output regressions for numeric profiles."""

import itertools
import random
import sys
from concurrent.futures import CancelledError
from decimal import ROUND_HALF_EVEN, Decimal, Inexact, localcontext
from fractions import Fraction

import pytest

from csv_workbench.profile_numbers import (
    AVERAGE_PRECISION,
    MAX_DIGITS,
    MAX_RENDER_CHARS,
    NumericAccumulator,
    NumericMetric,
    NumericPreview,
    bounded_preview,
    canonical_key,
    compare_keys,
)


def rational(raw):
    # Exact standard-library parsing, independent of application keys/rendering.
    return Fraction(Decimal(raw))


def assert_oracle(values):
    total = sum((rational(raw) * count for raw, count in values), Fraction())
    count = sum(count for _, count in values)
    with NumericAccumulator() as accumulator:
        for raw, weight in values:
            accumulator.add(raw, weight)
        actual_total, average = accumulator.total(), accumulator.average()
        assert accumulator.count == count
        if not count:
            assert actual_total.status == average.status == "empty"
            assert actual_total.value is average.value is None
            return
        assert actual_total.status == "exact" and rational(actual_total.value) == total
        with localcontext() as context:
            context.prec = 38
            context.rounding = ROUND_HALF_EVEN
            expected = Decimal(total.numerator) / Decimal(total.denominator * count)
            rounded = context.flags[Inexact]
        assert Decimal(average.value) == expected
        assert average.status == ("rounded" if rounded else "exact")
        assert average.precision == AVERAGE_PRECISION
        admitted = [rational(raw) for raw, weight in values if weight]
        assert rational(accumulator.minimum().text) == min(admitted)
        assert rational(accumulator.maximum().text) == max(admitted)


@pytest.mark.parametrize("raw", ["0", "-0", "+000", "-0.000e9999999999999999999999", ".0"])
def test_signed_zero_keys_share_one_value(raw):
    assert canonical_key(raw) == (0, 0, "")


@pytest.mark.parametrize("left,right", [("+01", "1.0"), ("00100.00", "1e2"), ("-.010", "-1e-2"), ("0", "-0e-99999999999999999999999")])
def test_equivalent_raw_forms_share_canonical_keys(left, right):
    assert canonical_key(left) == canonical_key(right)
    assert compare_keys(canonical_key(left), canonical_key(right)) == 0


def test_keys_compare_without_float_or_decimal_exponent_limits():
    values = ["-2e99999999999999999999", "-1e99999999999999999999", "-1", "-1e-99999999999999999999", "0", "1e-99999999999999999999", "1", "1.0000000000000000000000000000000000000001", "2"]
    keys = [canonical_key(raw) for raw in values]
    for index, left in enumerate(keys):
        for other, right in enumerate(keys):
            assert compare_keys(left, right) == (index > other) - (index < other)


def test_empty_and_zero_are_distinct_metrics():
    accumulator = NumericAccumulator()
    assert accumulator.total() == NumericMetric(None, "empty")
    assert accumulator.average() == NumericMetric(None, "empty", precision=38)
    assert accumulator.minimum() is accumulator.maximum() is None
    accumulator.add("-0", 17)
    assert accumulator.total() == NumericMetric("0", "exact")
    assert accumulator.average() == NumericMetric("0", "exact", precision=38)
    assert accumulator.count == 17


@pytest.mark.parametrize("values", [[], [("1", 1)], [("0.1", 1), ("0.2", 1)], [("1", 1), ("0", 2)], [("-1.25", 4), ("2.5", 2)], [("+0007.0", 7), ("-0", 3), ("1e-12", 2)], [("999999999999999999999999999999999999999", 1)], [("1e5000", 1), ("-1e5000", 1)]])
def test_weighted_arithmetic_matches_fraction_and_decimal(values):
    assert_oracle(values)


def test_deterministic_random_weighted_oracle():
    randomizer = random.Random(987654321)
    for _ in range(100):
        values = [(f"{randomizer.randrange(-100000, 100001)}e{randomizer.randrange(-12, 13)}", randomizer.randrange(1, 8))
                  for _ in range(randomizer.randrange(1, 16))]
        assert_oracle(values)


def test_weighting_matches_repeated_values():
    weighted, repeated = NumericAccumulator(), NumericAccumulator()
    for raw, count in [("-3.25", 7), ("+1.000", 19), ("0", 11), ("1e-8", 3)]:
        weighted.add(raw, count)
        for _ in range(count):
            repeated.add(raw)
    assert weighted.count == repeated.count
    assert weighted.total() == repeated.total()
    assert weighted.average() == repeated.average()
    assert weighted.minimum() == repeated.minimum()
    assert weighted.maximum() == repeated.maximum()


@pytest.mark.parametrize("last,ending", [("25", "2"), ("35", "4"), ("-25", "2"), ("-35", "4")])
def test_average_rounds_exact_halfway_cases_to_even(last, ending):
    raw = ("-" if last.startswith("-") else "") + "1" * 37 + last.lstrip("-")
    accumulator = NumericAccumulator("integer")
    accumulator.add(raw)
    metric = accumulator.average()
    assert metric.status == "rounded" and metric.precision == 38
    with localcontext() as context:
        context.prec = 38
        expected = +Decimal(raw)
    assert Decimal(metric.value) == expected
    assert str(expected.copy_abs().as_tuple().digits[-1]) == ending


def test_finite_average_needing_more_than_38_digits_is_rounded():
    accumulator = NumericAccumulator("integer")
    raw = "1234567890" * 8 + "1"
    accumulator.add(raw)
    assert accumulator.total().value == raw
    assert accumulator.total().status == "exact"
    assert accumulator.average().status == "rounded"


@pytest.mark.parametrize("exponent", ["-5000", "5000", "-999999999999999999999999999999999999"])
def test_absolute_exponents_render_symbolically_without_zero_collapse(exponent):
    accumulator = NumericAccumulator()
    accumulator.add("1e" + exponent)
    accumulator.add("2e" + exponent)
    assert accumulator.total() == NumericMetric("3e" + exponent, "exact")
    assert accumulator.average() == NumericMetric("1.5e" + exponent, "exact", precision=38)
    assert accumulator.minimum().text == "1e" + exponent
    assert accumulator.maximum().text == "2e" + exponent


def test_float_underflow_does_not_merge_extrema_or_total():
    assert float("1e-10000") == float("2e-10000") == 0
    accumulator = NumericAccumulator()
    accumulator.add("2e-10000")
    accumulator.add("1e-10000")
    assert accumulator.total().value == "3e-10000"
    assert accumulator.average().value == "1.5e-10000"
    assert accumulator.minimum().text == "1e-10000"


def test_5000_digit_coefficient_preserves_process_integer_string_limit():
    before = sys.get_int_max_str_digits()
    raw = "1234567890" * 500 + "1"
    accumulator = NumericAccumulator("integer")
    accumulator.add(raw)
    assert accumulator.total() == NumericMetric(raw, "exact")
    assert accumulator.minimum() == NumericPreview(raw[:256], len(raw), True)
    accumulator.add("-" + raw)
    assert accumulator.total().value == accumulator.average().value == "0"
    assert sys.get_int_max_str_digits() == before


def test_5001_digit_exponent_formats_without_global_int_conversion():
    exponent = "1" + "0" * 5000
    raw = "1e-" + exponent
    accumulator = NumericAccumulator()
    accumulator.add(raw)
    assert accumulator.total() == NumericMetric(raw, "exact")
    assert accumulator.average() == NumericMetric(raw, "exact", precision=38)
    assert canonical_key(raw)[1] == -(10**5000) + 1


def test_unrenderable_exponent_keeps_counts_and_bounded_extrema():
    raw = "1e-1" + "0" * MAX_RENDER_CHARS
    accumulator = NumericAccumulator()
    accumulator.add(raw, 3)
    assert accumulator.count == 3
    assert accumulator.total().status == accumulator.average().status == "unavailable"
    assert accumulator.total().value is accumulator.average().value is None
    assert "exponent" in accumulator.total().reason
    assert accumulator.minimum() == NumericPreview(raw[:256], len(raw), True)


def test_single_coefficient_at_limit_and_next_digit_boundary():
    accumulator = NumericAccumulator("integer")
    raw = "9" * MAX_DIGITS
    accumulator.add(raw)
    assert accumulator.total() == NumericMetric(raw, "exact")
    assert len(accumulator.total().value) <= MAX_RENDER_CHARS
    assert accumulator.average().status == "rounded"
    over = NumericAccumulator("integer")
    over.add("1" + "2" * MAX_DIGITS)
    assert over.total().status == over.average().status == "unavailable"
    assert over.count == 1


def test_carry_budget_cannot_recover_through_cancellation_or_reordering():
    positive = "9" * MAX_DIGITS
    metrics = []
    for values in itertools.permutations([positive, "-" + positive, "0"]):
        accumulator = NumericAccumulator("integer")
        for raw in values:
            accumulator.add(raw)
        assert accumulator.count == 3
        assert accumulator.minimum().text.startswith("-")
        assert accumulator.maximum().length == MAX_DIGITS
        metrics.append((accumulator.total(), accumulator.average()))
    assert all(metric == metrics[0] for metric in metrics)
    assert metrics[0][0].status == metrics[0][1].status == "unavailable"


def test_cancellation_inside_budget_has_order_independent_exact_total():
    metrics = []
    for values in itertools.permutations(["1", "-1", "1e-16382"]):
        accumulator = NumericAccumulator()
        for raw in values:
            accumulator.add(raw)
        assert accumulator.total() == NumericMetric("1e-16382", "exact")
        metrics.append(accumulator.average())
    assert all(metric == metrics[0] for metric in metrics)
    assert metrics[0].status == "rounded"


def test_exponent_gap_checked_before_expansion_stays_unavailable():
    accumulator = NumericAccumulator()
    accumulator.add("1e-99999999999999999999999999999999999")
    accumulator.add("1")
    accumulator.add("-1")
    assert accumulator.total().status == accumulator.average().status == "unavailable"
    assert accumulator.count == 3
    assert accumulator.maximum().text == "1"
    assert accumulator.minimum().text == "-1"


def test_weighted_carry_boundary_and_huge_zero_denominator():
    accumulator = NumericAccumulator()
    accumulator.add("1", 10 ** (MAX_DIGITS - 1))
    assert accumulator.total() == NumericMetric("1e16383", "exact")
    assert accumulator.average() == NumericMetric("1", "exact", precision=38)
    over = NumericAccumulator()
    over.add("1", 10**MAX_DIGITS)
    assert over.count == 10**MAX_DIGITS
    assert over.total().status == over.average().status == "unavailable"
    zeros = NumericAccumulator()
    zeros.add("0", 10 ** (MAX_DIGITS + 10))
    assert zeros.total().value == zeros.average().value == "0"
    zeros.add("1")
    assert zeros.total().value == "1"
    assert zeros.average().status == "unavailable"


def test_equivalent_extrema_previews_are_order_independent():
    for values in itertools.permutations(["+01", "1.0", "1e0", "1"]):
        accumulator = NumericAccumulator()
        for raw in values:
            accumulator.add(raw)
        assert accumulator.minimum() == accumulator.maximum() == NumericPreview("1", 1, False)


def test_close_releases_canonical_keys_but_preserves_summary():
    raw = "1" + "2" * (MAX_DIGITS + 100)
    with NumericAccumulator("integer") as accumulator:
        accumulator.add(raw)
        accumulator.add("-" + raw)
        minimum, maximum = accumulator.minimum(), accumulator.maximum()
        metric = accumulator.total()
    assert accumulator._minimum_key is accumulator._maximum_key is None
    assert accumulator.minimum() == minimum and accumulator.maximum() == maximum
    assert accumulator.total() == metric
    with pytest.raises(ValueError, match="closed"):
        accumulator.add("1")


def test_preview_supports_zero_and_1024_character_bounds():
    raw = "1234" * 2000
    assert bounded_preview(raw, limit=1024) == NumericPreview(raw[:1024], len(raw), True)
    assert bounded_preview(raw, limit=0) == NumericPreview("", len(raw), True)
    assert bounded_preview("1", limit=1024) == NumericPreview("1", 1, False)


@pytest.mark.parametrize("count", [-1, 0.5, True, None])
def test_invalid_frequencies_rejected(count):
    with pytest.raises(ValueError, match="frequency"):
        NumericAccumulator().add("1", count)


def test_zero_frequency_has_no_values_or_extrema():
    accumulator = NumericAccumulator()
    accumulator.add("not parsed", 0)
    assert accumulator.count == 0 and accumulator.minimum() is None
    assert accumulator.total().status == "empty"


def test_cancel_check_interrupts_long_coefficient_work_atomically():
    calls = 0

    def check():
        nonlocal calls
        calls += 1
        if calls == 30:
            raise CancelledError

    accumulator = NumericAccumulator("integer", check=check)
    with pytest.raises(CancelledError):
        accumulator.add("9" * 5000)
    assert accumulator.count == 0 and accumulator.minimum() is None
    assert accumulator.total().status == "empty"


def test_cancel_check_interrupts_result_reads():
    armed = False

    def check():
        if armed:
            raise CancelledError

    accumulator = NumericAccumulator("integer", check=check)
    accumulator.add("9" * 5000)
    armed = True
    with pytest.raises(CancelledError):
        accumulator.total()
    with pytest.raises(CancelledError):
        accumulator.average()


def test_checked_keys_preserve_shared_canonical_normalization():
    from csv_workbench.filter_ops import _numeric_parts

    values = ["+0001.2000e-09", "-.00100e+0007", "1e-1" + "0" * 5000,
              "-000e" + "9" * 5000, "1234567890" * 500 + "1", ".25E+12"]
    for raw in values:
        calls = []
        assert canonical_key(raw, check=lambda calls=calls: calls.append(True)) == _numeric_parts(raw)
        assert calls


def test_cancel_interrupts_actual_long_exponent_parse_before_mutating_counts():
    calls = 0

    def check():
        nonlocal calls
        calls += 1
        if calls == 30:
            raise CancelledError

    accumulator = NumericAccumulator(check=check)
    with pytest.raises(CancelledError):
        accumulator.add("1e-1" + "0" * 5000)
    assert calls == 30
    assert accumulator.count == 0 and accumulator.minimum() is None
    assert accumulator.total().status == "empty"

"""Bounded exact decimal statistics for already validated CSV numeric strings."""

from dataclasses import dataclass

from csv_workbench.filter_ops import _compare_numbers, _numeric_parts

MAX_DIGITS = 16_384
AVERAGE_PRECISION = 38
PREVIEW_LIMIT = 256
MAX_RENDER_CHARS = MAX_DIGITS + 64
_BASE = 10**9
_DIGIT_BOUND = 10**MAX_DIGITS
_BUDGET_REASON = "Exact total exceeds the 16,384-digit coefficient/span/carry budget."
_RENDER_REASON = "The numeric exponent cannot be rendered within the bounded result size."


@dataclass(frozen=True)
class NumericMetric:
    value: str | None
    status: str
    reason: str | None = None
    precision: int | None = None


@dataclass(frozen=True)
class NumericPreview:
    text: str
    length: int
    truncated: bool


def canonical_key(raw, kind="number", *, check=None):
    """Return an exact key; the caller owns validation, with no float coercion.

    The exponent is an arbitrary Python integer, not a Decimal/float exponent.
    Every signed zero shares (0,0,''); significant digits have no outer zeroes.
    """
    if kind not in {"integer", "number"}:
        raise ValueError("Numeric profiles require an integer or number type.")
    if check is None:
        return _numeric_parts(raw)
    check()
    mantissa, *power = raw.lower().split("e")
    # Reuse the shared mantissa normalization without asking its unchecked
    # arbitrary-exponent loop to run a second time after the checked parse.
    sign, exponent, significant = _numeric_parts(mantissa)
    if sign and power:
        digits = power[0].lstrip("+-").lstrip("0")
        adjustment = _coefficient(digits, check)
        exponent += -adjustment if power[0].startswith("-") else adjustment
    check()
    return sign, exponent, significant


def compare_keys(left, right):
    return _compare_numbers(left, right)


def bounded_preview(raw, limit=PREVIEW_LIMIT):
    if type(limit) is not int or limit < 0:
        raise ValueError("Numeric preview length must be a nonnegative integer.")
    return NumericPreview(raw[:limit], len(raw), len(raw) > limit)


def _integer_text(value, check):
    """Format integers without changing or depending on the global digit cap."""
    negative = value < 0
    value = abs(value)
    chunks = []
    while value >= _BASE:
        check()
        value, remainder = divmod(value, _BASE)
        chunks.append(f"{remainder:09d}")
    return ("-" if negative else "") + str(value) + "".join(reversed(chunks))


def _coefficient(digits, check):
    value = 0
    for start in range(0, len(digits), 9):
        check()
        part = digits[start:start + 9]
        value = value * 10 ** len(part) + int(part)
    return value


def _carry_digits(count, check):
    if count <= 1:
        return 0
    if count - 1 >= _DIGIT_BOUND:
        return MAX_DIGITS + 1
    return len(_integer_text(count - 1, check))


def _bounded_integer_text(value, limit, check):
    remaining = limit - int(value < 0)
    if remaining < 1 or abs(value) >= 10**remaining:
        return None
    return _integer_text(value, check)


def _render(coefficient, power, check):
    """Render a bounded coefficient times an arbitrary power of ten."""
    if coefficient == 0:
        return "0"
    check()
    sign = "-" if coefficient < 0 else ""
    raw = _integer_text(abs(coefficient), check)
    digits = raw.rstrip("0")
    power += len(raw) - len(digits)
    if -6 <= power <= 6:
        point = len(digits) + power
        if power >= 0:
            plain = digits + "0" * power
        elif point > 0:
            plain = digits[:point] + "." + digits[point:]
        else:
            plain = "0." + "0" * -point + digits
        if len(sign) + len(plain) <= MAX_RENDER_CHARS:
            return sign + plain
    mantissa = digits[0] + ("." + digits[1:] if len(digits) > 1 else "")
    exponent = power + len(digits) - 1
    tail = _bounded_integer_text(exponent, MAX_RENDER_CHARS - len(sign) - len(mantissa) - 1, check)
    return None if tail is None else sign + mantissa + "e" + tail


class NumericAccumulator:
    """Exact weighted totals and 38-significant-digit averages.

    Only two canonical extrema keys are retained, bounded by the source field
    width rather than cardinality. Public extrema retain only bounded previews.
    close() releases those potentially large keys; metric/preview reads remain
    available. The caller must validate raw strings before add().

    Availability uses a monotonic span plus ceil(log10(nonzero term count))
    bound, including weights. Cancellation of large opposite terms never resets
    that input bound, so input order cannot change exact-total availability.
    """

    def __init__(self, kind="number", *, check=None):
        if kind not in {"integer", "number"}:
            raise ValueError("Numeric profiles require an integer or number type.")
        if check is not None and not callable(check):
            raise ValueError("Numeric cancellation check must be callable.")
        self.kind = kind
        self._check = check or (lambda: None)
        self.count = self._terms = 0
        self._lower = self._upper = None
        self._sum = 0
        self._unavailable = self._closed = False
        self._minimum_key = self._maximum_key = None
        self._minimum_preview = self._maximum_preview = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self._minimum_key = self._maximum_key = None
        self._closed = True

    def minimum(self):
        return self._minimum_preview

    def maximum(self):
        return self._maximum_preview

    @staticmethod
    def _prefer(preview, previous):
        return (preview.length, preview.text) < (previous.length, previous.text)

    def add(self, raw, count=1):
        self._check()
        if self._closed:
            raise ValueError("The numeric accumulator is closed.")
        if type(count) is not int or count < 0:
            raise ValueError("Numeric frequency must be a nonnegative integer.")
        if not count:
            return
        key = canonical_key(raw, self.kind, check=self._check)
        preview = bounded_preview(raw)
        self._check()
        lower, upper, terms, total = self._lower, self._upper, self._terms, self._sum
        unavailable = self._unavailable
        if key[0]:
            power = key[1] - len(key[2])
            lower = power if lower is None else min(lower, power)
            upper = key[1] if upper is None else max(upper, key[1])
            terms += count
            if not unavailable:
                span = upper - lower
                unavailable = span > MAX_DIGITS or span + _carry_digits(terms, self._check) > MAX_DIGITS
                if not unavailable:
                    # Both differences are checked through the monotonic span
                    # before any power allocation, even after exact cancellation.
                    old_shift = self._lower - lower if self._lower is not None else 0
                    term_shift = power - lower
                    assert 0 <= old_shift <= MAX_DIGITS and 0 <= term_shift <= MAX_DIGITS
                    self._check()
                    total = total * 10**old_shift + key[0] * _coefficient(key[2], self._check) * count * 10**term_shift
        self._check()
        minimum = compare_keys(key, self._minimum_key) if self._minimum_key is not None else -1
        maximum = compare_keys(key, self._maximum_key) if self._maximum_key is not None else 1
        if minimum < 0 or minimum == 0 and self._prefer(preview, self._minimum_preview):
            self._minimum_key, self._minimum_preview = key, preview
        if maximum > 0 or maximum == 0 and self._prefer(preview, self._maximum_preview):
            self._maximum_key, self._maximum_preview = key, preview
        self.count += count
        self._lower, self._upper, self._terms = lower, upper, terms
        self._sum, self._unavailable = total, unavailable

    def total(self):
        self._check()
        if not self.count:
            return NumericMetric(None, "empty")
        if self._unavailable:
            return NumericMetric(None, "unavailable", _BUDGET_REASON)
        value = _render(self._sum, self._lower or 0, self._check)
        return NumericMetric(value, "exact") if value is not None else NumericMetric(None, "unavailable", _RENDER_REASON)

    def average(self):
        self._check()
        precision = AVERAGE_PRECISION
        if not self.count:
            return NumericMetric(None, "empty", precision=precision)
        if self._unavailable:
            return NumericMetric(None, "unavailable", _BUDGET_REASON, precision)
        if not self._sum:
            return NumericMetric("0", "exact", precision=precision)
        if self.count >= _DIGIT_BOUND:
            return NumericMetric(None, "unavailable", "Average denominator exceeds the calculation budget.", precision)
        numerator, denominator = abs(self._sum), self.count
        order = len(_integer_text(numerator, self._check)) - len(_integer_text(denominator, self._check))
        self._check()
        below = numerator < denominator * 10**order if order >= 0 else numerator * 10**-order < denominator
        order -= int(below)
        shift = precision - 1 - order
        # Absolute source exponents never enter these powers. Input coefficient
        # and denominator digit caps bound the relative rounding work.
        assert abs(shift) <= MAX_DIGITS + precision
        self._check()
        if shift >= 0:
            numerator *= 10**shift
        else:
            denominator *= 10**-shift
        quotient, remainder = divmod(numerator, denominator)
        self._check()
        if 2 * remainder > denominator or 2 * remainder == denominator and quotient % 2:
            quotient += 1
        signed = -quotient if self._sum < 0 else quotient
        value = _render(signed, (self._lower or 0) - shift, self._check)
        if value is None:
            return NumericMetric(None, "unavailable", _RENDER_REASON, precision)
        return NumericMetric(value, "rounded" if remainder else "exact", precision=precision)

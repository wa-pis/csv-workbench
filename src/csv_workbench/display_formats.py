"""Bounded, non-coercing presentation of raw CSV cell values.

These settings never participate in parsing, queries, editing or persistence of
CSV values. Formatting is locale independent: decimal points are ``.`` and
optional thousands separators are ``,``. Dates accept the same strict ISO
source text as validation and sorting.
"""

from dataclasses import dataclass
from datetime import date
from decimal import (
    ROUND_HALF_EVEN,
    Context,
    Decimal,
    DecimalException,
    DivisionByZero,
    InvalidOperation,
    Overflow,
    localcontext,
)

from csv_workbench.validation import cell_error

DISPLAY_KINDS = ("raw", "integer", "number", "date")
DATE_FORMATS = ("YYYY-MM-DD", "DD/MM/YYYY", "MM/DD/YYYY", "DD.MM.YYYY")
MAX_PRECISION = 12
MAX_WRAP_LINES = 3
MAX_LAYOUT_CHARS = 2048
MAX_FORMAT_INPUT_CHARS = 4096
MAX_FORMAT_OUTPUT_CHARS = 8192


@dataclass(frozen=True)
class CellFormat:
    kind: str = "raw"
    precision: int = 2
    grouping: bool = False
    date_format: str = "YYYY-MM-DD"
    wrap: bool = False

    def __post_init__(self):
        if (not isinstance(self.kind, str) or self.kind not in DISPLAY_KINDS
                or type(self.precision) is not int or not 0 <= self.precision <= MAX_PRECISION
                or type(self.grouping) is not bool
                or not isinstance(self.date_format, str) or self.date_format not in DATE_FORMATS
                or type(self.wrap) is not bool):
            raise ValueError("Invalid cell display format.")


@dataclass(frozen=True)
class DisplayValue:
    text: str
    error: str | None = None


def parse_display_formats(rules):
    """Validate the immutable six-field metadata used by Selection and sessions."""
    if not isinstance(rules, (tuple, list)):
        raise ValueError("Invalid column display formats.")  # noqa: TRY004
    parsed, names = [], set()
    for rule in rules:
        if (not isinstance(rule, (tuple, list)) or len(rule) != 6
                or not isinstance(rule[0], str) or not rule[0] or rule[0] in names):
            raise ValueError("Invalid column display format.")
        CellFormat(*rule[1:])
        names.add(rule[0])
        parsed.append(tuple(rule))
    return tuple(parsed)


def display_formats(rules):
    return {rule[0]: CellFormat(*rule[1:]) for rule in parse_display_formats(rules)}


def _integer(value, grouping):
    negative = value.startswith("-")
    digits = value.lstrip("+-").lstrip("0") or "0"
    if grouping:
        # Avoid Python's integer-string conversion limits and precision loss.
        first = len(digits) % 3 or 3
        digits = ",".join((digits[:first], *(digits[i:i + 3]
                                           for i in range(first, len(digits), 3))))
    return ("-" if negative else "") + digits


def _number(value, spec):
    negative = value.startswith("-")
    mantissa, _, exponent = value.lower().partition("e")
    digits = mantissa.lstrip("+-").replace(".", "")
    zero = Decimal("-0" if negative else "0")
    # Decimal's exponent is finite-sized even when float validation accepts an
    # arbitrarily tiny value (or zero with an arbitrarily large exponent).
    if not digits.strip("0") or exponent.startswith("-") and len(exponent.lstrip("-+0")) > 16:
        number = zero
    else:
        number = Decimal(value)
        if number.adjusted() < -spec.precision - 1:
            number = zero
    # Finite validated nonzero numbers have at most 309 integer places. Include
    # source significant digits for exact rounding, without inheriting the
    # caller's Decimal precision, traps or exponent limits.
    context = Context(
        prec=max(len(digits), max(number.adjusted() + 1, 1)) + spec.precision + 4,
        rounding=ROUND_HALF_EVEN, Emin=-999999, Emax=999999,
        traps=[InvalidOperation, DivisionByZero, Overflow],
    )
    with localcontext(context):
        rounded = number.quantize(Decimal((0, (1,), -spec.precision)), rounding=ROUND_HALF_EVEN)
        return format(rounded, f"{',' if spec.grouping else ''}.{spec.precision}f")


def _date(value, pattern):
    parsed = date.fromisoformat(value)
    year, month, day = f"{parsed.year:04d}", f"{parsed.month:02d}", f"{parsed.day:02d}"
    return {
        "YYYY-MM-DD": f"{year}-{month}-{day}",
        "DD/MM/YYYY": f"{day}/{month}/{year}",
        "MM/DD/YYYY": f"{month}/{day}/{year}",
        "DD.MM.YYYY": f"{day}.{month}.{year}",
    }[pattern]


def format_cell(value, spec=CellFormat()):
    """Return display text plus a formatting error, retaining invalid raw text.

    NULL and quoted empty strings stay distinct. The UI limits layout work;
    returned raw values are never truncated here and must not be used to write
    back edits or exports. Huge valid integers/exponents cannot expand into
    unbounded strings or change the process's Decimal context.
    """
    if not isinstance(spec, CellFormat):
        raise ValueError("Invalid cell display format.")  # noqa: TRY004
    if value is None:
        return DisplayValue("NULL")
    raw = str(value)
    if not raw:
        return DisplayValue('""')
    if spec.kind == "raw":
        return DisplayValue(raw)
    if len(raw) > MAX_FORMAT_INPUT_CHARS:
        return DisplayValue(raw, "Value is too long to format; showing raw text.")
    if error := cell_error(raw, spec.kind):
        return DisplayValue(raw, error)
    try:
        if spec.kind == "integer":
            text = _integer(raw, spec.grouping)
        elif spec.kind == "number":
            text = _number(raw, spec)
        else:
            text = _date(raw, spec.date_format)
    except (DecimalException, ValueError, OverflowError):
        return DisplayValue(raw, "Value cannot be displayed in this format; showing raw text.")
    if len(text) > MAX_FORMAT_OUTPUT_CHARS:
        return DisplayValue(raw, "Formatted value is too long; showing raw text.")
    return DisplayValue(text)

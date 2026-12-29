"""Non-coercing value types for ordering CSV strings in every query backend."""

from csv_workbench.validation import PATTERNS

SORT_TYPES = ("text", "integer", "number", "date", "boolean")


def parse_sort_types(rules):
    if not isinstance(rules, (tuple, list)):
        # Session/recovery parsing consistently reports malformed data as ValueError.
        raise ValueError("Invalid column sort types.")  # noqa: TRY004
    names = set()
    for rule in rules:
        if (not isinstance(rule, (tuple, list)) or len(rule) != 2
                or not isinstance(rule[0], str) or not rule[0]
                or not isinstance(rule[1], str) or rule[1] not in SORT_TYPES
                or rule[0] in names):
            raise ValueError("Invalid column sort type.")
        names.add(rule[0])
    return tuple(tuple(rule) for rule in rules)


def sort_terms(value, kind, descending=False):
    """Return SQL ordering terms; identifiers are already quoted by the caller.

    Parsed values never replace the displayed/exported strings. Typed keys keep
    invalid strings, empty strings and NULL after valid values in either direction.
    Decimal ordering uses significant digits and a BIGNUM adjusted exponent, so
    neither binary floating point rounding nor underflow can merge distinct keys.
    The finite DOUBLE check only defines validity, matching column validation.
    """
    direction = "DESC" if descending else "ASC"
    reverse = "ASC" if descending else "DESC"
    if kind == "text":
        return [f"{value} {direction} NULLS LAST"]
    valid = f"regexp_full_match({value}, '{PATTERNS[kind]}')"
    # DuckDB 1.4's BIGNUM TRY_CAST can throw for a nonnumeric string. Mask
    # invalid input before the cast rather than relying on boolean evaluation.
    integer = f"try_cast(CASE WHEN {valid} THEN {value} END AS BIGNUM)"
    if kind == "number":
        valid += f" AND isfinite(try_cast({value} AS DOUBLE))"
    elif kind == "date":
        valid += (f" AND try_cast({value} AS DATE) IS NOT NULL"
                  f" AND year(try_cast({value} AS DATE)) BETWEEN 1 AND 9999")
    elif kind == "integer":
        valid += f" AND {integer} IS NOT NULL"
    valid = f"({valid})"
    terms = [
        (f"CASE WHEN {value} IS NULL THEN 3 WHEN {value} = '' THEN 2 "
         f"WHEN {valid} THEN 0 ELSE 1 END ASC"),
    ]
    if kind == "number":
        mantissa = f"split_part(lower({value}), 'e', 1)"
        digits = f"ltrim(regexp_replace({mantissa}, '[^0-9]', '', 'g'), '0')"
        significant = f"rtrim({digits}, '0')"
        exponent = (
            f"(try_cast(coalesce(nullif(regexp_extract({value}, "
            "'[eE]([+-]?[0-9]+)$', 1), ''), '0') AS BIGNUM)"
            f" + cast(length({digits}) - length(split_part({mantissa}, '.', 2)) AS BIGNUM))"
        )
        negative = f"starts_with({value}, '-')"
        nonzero = f"{valid} AND {digits} <> ''"
        terms += [
            (f"CASE WHEN {valid} THEN CASE WHEN {digits} = '' THEN 0 "
             f"WHEN {negative} THEN -1 ELSE 1 END END {direction} NULLS LAST"),
            (f"CASE WHEN {nonzero} THEN CASE WHEN {negative} THEN -{exponent} "
             f"ELSE {exponent} END END {direction} NULLS LAST"),
            f"CASE WHEN {nonzero} AND {negative} THEN {significant} END {reverse} NULLS LAST",
            f"CASE WHEN {nonzero} AND NOT {negative} THEN {significant} END {direction} NULLS LAST",
        ]
    else:
        parsed = {
            "integer": integer,
            "date": f"try_cast({value} AS DATE)",
            "boolean": f"lower({value}) = 'true'",
        }[kind]
        terms.append(f"CASE WHEN {valid} THEN {parsed} END {direction} NULLS LAST")
    terms.append(
        f"CASE WHEN NOT {valid} AND {value} <> '' THEN {value} END ASC NULLS LAST"
    )
    return terms

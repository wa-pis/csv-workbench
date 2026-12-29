## Context

Rows and edits are stored as strings or NULL. Narrow inputs use bounded Polars staging and DuckDB disk-backed sorting; very wide schemas use a narrow key table with disk-backed payloads. Both paths must agree. Validation types are currently metadata excluded from `Selection` equality, so they cannot safely determine ordering or cache identity.

## Goals / Non-Goals

**Goals:** explicit per-column query types; exact integer/decimal ordering; stable whole-view results with edits; shared narrow/wide semantics; compatible sessions and recovery; background work and active cancellation; reproducible measurements at 5/20 million rows.

**Non-goals:** automatic type inference, typed filtering, locale-specific number/date formats, display formatting, source conversion, schema editing or a new release. These remain separate roadmap stages.

## Decisions

### Explicit selection metadata

Append `sort_types: tuple[tuple[str, str], ...] = ()` to `Selection`. Allowed values are `text`, `integer`, `number`, `date` and `boolean`; absent entries mean text. Validate structure, unique column names and allowed types. Validate referenced columns even when a configured type has no active sort key. Sorting types participate in equality and therefore cache invalidation; validation-only `column_types` stays independent. Serialization uses named fields, older documents default to an empty tuple, and malformed metadata fails clearly rather than changing the view silently. Reload must detect removed referenced columns.

### Ordering contract

Text mode retains existing raw Unicode text ordering and NULL-last behavior. Every non-text key sorts these groups in this fixed order for both directions:

1. Valid typed values, ordered in the requested direction.
2. Invalid nonempty raw strings, in ascending raw Unicode text order.
3. Empty strings.
4. NULL.

Integer syntax is an optional sign followed by ASCII digits. Integers are exact beyond IEEE-754 and 38-digit decimal precision. Number syntax follows the existing strict decimal/exponent grammar and finite-number validation; NaN/Infinity and overflow are invalid. Ordering uses the original sign, significant digits and decimal exponent rather than rounded floating point, including finite underflow. Equivalent representations such as `1`, `01.0` and `1e0` are ties. Date accepts real calendar dates in exact `YYYY-MM-DD` form, years 0001–9999, without implicit timezone or locale parsing. Boolean accepts case-insensitive `true`/`false`; false precedes true in ascending order. Whitespace is not trimmed implicitly. After each key's group and value terms, subsequent active keys apply. Source-row identity is the final ascending tie-breaker, including appended-row identities.

Raw values never change as a consequence of sorting. Save still writes the complete edited document in source order; export writes the current sorted view.

### Shared SQL keys and effective rows

A small shared module defines parsing and SQL ordering terms. DuckDB BIGNUM supports variable-length integer/exponent ordering; number keys use vector SQL expressions instead of a per-cell Python callback. The minimum DuckDB version is raised to 1.4, whose [numeric type documentation](https://duckdb.org/docs/1.4/sql/data_types/numeric.html) includes BIGNUM. Integer inputs are guarded before casting, including when using TRY_CAST, because 1.4.0 throws on some malformed BIGNUM strings. Narrow queries and wide staged key aliases call the same helper. Filters and edits are applied before ordering, and row identities are retained. The final payload and paging cache remain disk-backed. The existing per-connection 512 MiB DuckDB budget remains; it is not a bound on total process RSS.

### Controls and persistence

The header context menu adds an exclusive **Sort Values As** submenu. Choosing a type for an inactive column remembers the preference; the sort arrow starts ordering and retains its existing ASC/DESC/off cycle and Alt/Option multi-key behavior. Changing an active key's type triggers normal background view preparation, preserving effective edits and rejecting stale results. Selection exposes the primary key's type and preserves other keys' preferences. Sessions, workspace tabs, crash recovery and safe reload round-trip the setting. The UI explains the fixed invalid/empty/NULL tail.

## Risks / Trade-offs

- Exact decimal keys use more expressions and sorting memory than text or bounded doubles. Benchmark both narrow and 256-byte-payload profiles, high/low cardinality, edits and a 50% filter. Report observed RSS and temporary disk rather than claiming a hard process cap.
- SQL type details can diverge from Python validation or wide sorting. Share expressions and add independent expected-order tests for boundary values, mixed Unicode, invalid dates, large integers, decimal ties and extreme exponents.
- Changing a key type invalidates the previous result. Exercise background replacement, inactive preferences, pinned/hidden keys, sessions and recovery; cancellation must preserve the prior accepted view and clean temporary results.

## Validation Plan

Run focused backend, Qt and persistence regression tests, then the full suite and Ruff/OpenSpec checks. The benchmark runs each operation in an isolated child, records operation time, process peak RSS and temporary-file sampling, and independently checks the complete result and unchanged source. Measure 5 and 20 million rows and cancel during actual active preparation or sorting, recording phase and cleanup. Commit and push, then confirm the exact implementation SHA's Windows, Linux, Intel Mac and Apple Silicon standalone CI before archiving the stage.

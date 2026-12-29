## Context

DuckDB handles narrow schemas; bounded Python predicates and disk-backed payloads handle very wide schemas. Legacy substring/exact conditions share an AND/OR group. Value lists are separate AND groups. Sorting has explicit query types; validation remains non-query metadata.

## Goals / Non-Goals

Goals: expressive whole-view predicates, exact comparisons and backend agreement, safe controls/durability, cancellation and large-file measurements. Non-goals: nested expressions, arbitrary SQL, inference, regex, locale parsing, schema changes or source conversion. Later roadmap stages are separate changes.

## Decisions

### Metadata and comparison contract

Append `operator_filters` after `sort_types` in Selection. Each rule is `(column, operator, kind, value, upper)`. Canonicalization accepts JSON lists/Python tuples, validates names/operators/strict operands/range order, and returns immutable tuples. Multiple rules may target one column. Rules affect query/cache identity and required filter columns. Old documents default to none. Interpretation is per condition, independent of validation and sorting types. Keep legacy fields to preserve their existing semantics. Quote identifiers and bind all SQL operands.

| Kind | Operators |
| --- | --- |
| Text | contains, not_contains, starts_with, ends_with, equals, not_equals |
| Integer / Number / Date | equals, not_equals, gt, gte, lt, lte, between |
| Boolean | equals, not_equals |
| Every kind | is_null, is_not_null, is_empty, is_not_empty |

Single-operand rules require a string and `upper=None`; an intentional empty text operand is valid. Inclusive `between` requires two valid bounds with lower ≤ upper. Unary rules require both operands to be None. All ordinary comparisons, including inequality/not-contains, exclude NULL. Typed comparisons also exclude invalid/empty source text; no implicit zero/NULL conversion occurs. is-empty matches only a non-NULL empty string; is-not-empty requires non-NULL nonempty text. The text NULL remains ordinary text. Legacy NULL-safe exact inequality is unchanged.

Text equality is case sensitive. Contains/not-contains/starts/ends use DuckDB simple Unicode lowercasing and the existing matching wide helper. Percent, underscore, quotes and backslashes are literal, not LIKE wildcards. Whitespace is preserved. An intentional empty substring/prefix/suffix matches non-NULL text; an untouched legacy empty placeholder retains its existing ignored behavior.

Integer/Number syntax matches typed sorting and validation. Integers compare exactly beyond floating-point/38-digit precision. Number comparisons use exact sign, decimal magnitude and significant digits; finite DOUBLE conversion defines validity only. Adjacent decimals and finite underflow with huge negative exponents remain distinct. Dates are real YYYY-MM-DD dates in years 0001–9999; booleans accept case-insensitive true/false. Mask integer BIGNUM input before casting for DuckDB 1.4 compatibility. Retain engine budgets.

### Composition and consumers

New rules join legacy substring/exact conditions in one AND/OR group controlled by `match_any`. Value lists retain independent AND groups. Clearing a column removes only its rules from every filter family, retaining other columns and layout/sort/type settings. Value choices ignore only their own value-list constraint; operator rules, including same-column rules, continue to apply.

SQL and compiled wide predicates process effective edits before sorting/distinct/projection. Table pages, frequencies, choices, find/replace views, validation, aggregates and export reuse Selection. Hidden filter columns survive required-column staging. Save still writes all effective document rows in source order, independently of filters.

### Controls and persistence

Add a column-menu condition dialog and editable Selection rows: column/type/operator and one/two operands when required. Disable irrelevant fields and prevent stale hidden operands. Invalid input keeps the dialog, accepted view, edits and history intact with a clear message. Preserve existing contains, exact-cell and value-list workflows. Reuse background loading, busy guards, cancellation and stale-result rejection.

Persist the field in sessions/workspaces/recovery. Reject malformed metadata and invalid bounds; absent settings remain compatible. Reload validates referenced columns before replacing the accepted snapshot. Reset removes predicates while retaining existing pins, validation and sorting-type preferences.

## Risks / Trade-offs

- SQL/Python can differ on Unicode, dates or precision. Use independent expected-result oracles and forced-wide tests, not one backend as the other's oracle.
- Exact decimal predicates cost more than floating-point comparisons. Measure edited narrow/wide high/low-cardinality 5/20-million-row workloads; distinguish process RSS from the 512 MiB engine budget.
- Edits can change membership. Test unloaded/structural rows, cancellation, export and source-order Save. Invalid/cancelled preparation must retain the accepted state and clean rejected scratch data.

## Validation Plan

Cover every operator/boundary, AND/OR with legacy/value rules, NULL/empty/text NULL, literal special characters, Unicode casing, exact numbers, dates, invalid metadata and identifier quoting. Verify direct/cached/forced-wide views and frequencies/choices/find/export with edits. Run Qt/persistence regressions, full suite, Ruff/lock/whitespace/OpenSpec checks. Benchmarks use isolated workers, independent full-result checks, source hashes and active cancellation; record methods and limits. Commit/push and require exact-SHA standalone CI on Windows, Linux, Intel and ARM, including source/frozen Cocoa, before archiving.

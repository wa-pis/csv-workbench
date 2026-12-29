# Operator-filter verification

## Implementation

The query-affecting `Selection.operator_filters` field stores explicit condition types and operands, independently of validation and sort preferences. Parameterized SQL and compiled streamed predicates share strict syntax and exact number comparisons. Existing legacy inequality and AND/OR/value-list composition remain compatible. Column/Selection controls, session/workspace/recovery settings and reload validation support the new metadata.

The new modules contain **116 backend/consumer tests and 34 UI/persistence tests**. They cover all operators, inclusive/reversed bounds, large integers, adjacent decimals, finite underflow and 4,500-digit exponents without changing Python's global integer limits, dates/booleans, Unicode, literal special characters, NULL/empty, hidden columns and mixed filters. Integration coverage includes unloaded edits, inserted/deleted rows, frequencies, choices, find, validation, aggregates, export versus whole-document Save, Undo, tabs/pins, cancellation/cleanup/retry, malformed/legacy sessions and recovery/reload.

Focused checks passed: **355 tests** spanning backend/new UI and neighboring consumers; a separate UI/persistence/neighborhood run passed **219 tests**. Ruff passed for `src tests scripts`. An independent read-only audit compared 74 numeric rules over 525 values against a Decimal oracle and both backends, including equivalent representations, signed zero, extreme exponents and quoted column names; no actionable finding was found. Nine malformed session variants were rejected.

## Minimum supported DuckDB

An isolated Python 3.12 / DuckDB **1.4.0** environment passed all **84 predicate-module tests in 1.70 s**. The lock remains at DuckDB 1.5.6. Integer casts mask invalid inputs for minimum-version compatibility; Number validity uses finite conversion only as a guard, with exact decimal comparison afterward.

## Full local suite and native limitation

The full local run was **1521 passed, 1 failed in 55.25 s**. The unchanged native Cocoa subprocess failed before window creation with `Cannot create window: no screens available`, pasteboard errors and an unavailable XPC service. [Complete local output](local-pytest.txt) preserves the failure. No test was removed or weakened; both macOS CI runners must still pass source and frozen native checks. All 150 new tests passed in this run, including the final narrow/forced-wide consumer regression sharing one edited operator view between validation, range aggregates and replacement.

## Resource measurements

All eight measured operations and both active-spill cancellations passed, with complete independent result checks and unchanged input SHA-256 values. See [the report](benchmarks.md), [machine-readable results](benchmark-results.json) and [reproduction script](../../../scripts/benchmark_filter_ops.py). The byte-wide profile has six columns including a 256-byte payload; it is distinct from the forced-wide-schema unit coverage.

## Remaining delivery gates

Exact implementation-SHA four-platform standalone CI will be recorded here before closure. Offscreen Qt tests do not claim manual native macOS or VoiceOver acceptance. The milestone remains in progress until its actual delivery gates pass.

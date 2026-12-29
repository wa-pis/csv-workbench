# Typed CSV sorting verification

## Implementation and tests

Explicit query types are independent of validation metadata and shared by direct, staged and very-wide-schema ordering. Header/Selection controls, sessions/workspaces/recovery and safe reload support them. Raw cells and source-order Save are preserved.

The three new test modules contain 47 backend and 15 UI/persistence tests. Coverage includes exact integers/decimals, extreme exponents, equivalent representations, dates/booleans, invalid/empty/NULL/Unicode, multiple/hidden keys, narrow/wide parity, unloaded edits, inserted/deleted rows, complete export versus Save, Undo snapshots, cancellation/cleanup/retry, pinned columns, tabs, old/invalid sessions and recovery/reload.

Focused results: 96 backend/new-neighbor tests passed in 2.27 s; 15 UI/persistence tests passed in 1.38 s; 130 neighboring UI/session/reload tests passed in 6.21 s. Ruff passed for `src tests scripts`.

Qt cancellation uses a controlled worker barrier and verifies the previous view, disk edit snapshot and dirty state before a successful retry. Offscreen tests are not manual native macOS acceptance. An independent integration audit found no actionable issue; 8,008 mixed Decimal/invalid/empty/NULL values matched an independent oracle in both directions. Committed tests include 405 signed mantissa/exponent combinations per direction across every prepared page.

## Minimum-version compatibility

Python 3.12.13 / DuckDB 1.4.0 in an isolated environment passed all four non-text modes in both directions with invalid/empty/NULL values and large integers. The first probe exposed a 1.4.0 TRY_CAST/BIGNUM error on invalid strings; guarding the integer cast input fixed it before benchmarks. Minimum DuckDB is now 1.4; the lock remains at 1.5.6. The complete 47-test backend module also passed under DuckDB 1.4.0 in 5.30 s in a separate environment.

## Resource measurements

See [benchmarks.md](benchmarks.md) and [benchmark script](../../../scripts/benchmark_typed_sort.py) for operation time, process peak RSS, sampled temporary disk, full-result verification and active cancellation.

## Delivery

The full local run finished with **1371 passed, 1 failed in 51.28 s**. The sole failure was the unchanged native Cocoa Accessibility subprocess: the host returned `Cannot create window: no screens available`, with pasteboard/XPC errors, before a window could be created. This is an environment-blocked local native check, not a passing full run. [Full output](local-pytest.txt) retains the failure. CI must still run the full native and frozen checks on both macOS architectures; no test is removed or weakened.

All twelve large sorts and both active cancellations passed; all input hashes were unchanged. Strict OpenSpec, Ruff, lock consistency and whitespace checks passed. Commit/push and exact-SHA four-platform CI are pending.

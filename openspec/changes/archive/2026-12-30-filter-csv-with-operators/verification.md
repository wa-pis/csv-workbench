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

All eight measured operations and both active-spill cancellations passed, with complete independent result checks and unchanged input SHA-256 values. See [the report](benchmarks.md), [machine-readable results](benchmark-results.json) and [reproduction script](../../../../scripts/benchmark_filter_ops.py). The byte-wide profile has six columns including a 256-byte payload; it is distinct from the forced-wide-schema unit coverage.

## Complete: delivery and four-platform CI

Implementation [`02695c409e31e30fe1b6d7adf3f2b30935f60f6c`](https://github.com/wa-pis/csv-workbench/commit/02695c409e31e30fe1b6d7adf3f2b30935f60f6c) is pushed to main. Its exact-SHA [Desktop CI run 52615796883, attempt 3](https://github.com/wa-pis/csv-workbench/actions/runs/52615796883/attempts/3) completed successfully on all four platforms. [Machine-readable provenance](ci-summary.json) records original/inherited jobs, exact head SHA, tests, required checks and artifact sizes/digests.

| Platform | Tests | Standalone result |
| --- | --- | --- |
| Windows x64 | 1520 passed, 2 skipped; 262.40 s | Build, mandatory frozen smoke and upload passed; [artifact](https://github.com/wa-pis/csv-workbench/actions/runs/52615796883/artifacts/18184413092). |
| Linux x64 | 1521 passed, 1 skipped; 126.41 s | Build, mandatory frozen smoke and upload passed; [artifact](https://github.com/wa-pis/csv-workbench/actions/runs/52615796883/artifacts/18184633748). |
| macOS Intel | 1522 passed | Source/frozen Cocoa, x86_64 bundle, version 0.2.1, signature and upload passed; [artifact](https://github.com/wa-pis/csv-workbench/actions/runs/52615796883/artifacts/18186165405). |
| macOS Apple Silicon | 1522 passed; 143.55 s | Source/frozen Cocoa, arm64 bundle, version 0.2.1, signature and upload passed; [artifact](https://github.com/wa-pis/csv-workbench/actions/runs/52615796883/artifacts/18188785812). |

All four artifact wrappers were unexpired and reported the implementation SHA. Their digests identify the GitHub artifact wrappers, not independent public release archives. Metadata/log verification does not claim fresh package downloads or manual GUI/VoiceOver acceptance. Mandatory ordinary frozen smoke is inferred from the successful build step and checked subprocess ordering; Cocoa emits its own detailed phase journal. Frozen Cocoa completed through cleanup in 27.47 s on Intel and 6.84 s on ARM. Both macOS source and frozen native checks passed without removing or weakening the unchanged local failing test. The local no-screen result remains a failure recorded above.

### Runner-capacity history

| Attempt | ARM job | Result |
| --- | --- | --- |
| 1 | 162817380068 | Cancelled at 21:32:45Z without a runner or steps. |
| 2 | 162827235292 | Queued from 21:34:32Z, cancelled at 21:57:56Z without a runner or steps. |
| 3 | 162843793747 | Acquired runner 1000068537 at 22:03:54Z and completed successfully at 22:07:29Z. |

GitHub annotations for attempts 1 and 2 reported failure to acquire a hosted runner and ARM capacity constraints. No application code ran in those jobs. Only failed jobs were retried; Windows/Linux/Intel results and artifacts were inherited. No runner label, tested SHA or smoke assertion changed. Transient TLS/EOF errors were separated from application results; a failed rerun prefetch was checked against the live attempt before the successful failed-only REST retry.

The closure changes documentation/specification only; runtime, tests, dependencies and workflows remain identical to the verified implementation SHA. No new public version is published by this milestone. The five-minute release automation stays active and continues with extended find/replace, then the remaining approved v0.3 stages; it stops after the public release and final push.

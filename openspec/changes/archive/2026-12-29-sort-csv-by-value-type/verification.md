# Typed CSV sorting verification

## Implementation and tests

Explicit query types are independent of validation metadata and shared by direct, staged and very-wide-schema ordering. Header/Selection controls, sessions/workspaces/recovery and safe reload support them. Raw cells and source-order Save are preserved.

The three new test modules contain 47 backend and 15 UI/persistence tests. Coverage includes exact integers/decimals, extreme exponents, equivalent representations, dates/booleans, invalid/empty/NULL/Unicode, multiple/hidden keys, narrow/wide parity, unloaded edits, inserted/deleted rows, complete export versus Save, Undo snapshots, cancellation/cleanup/retry, pinned columns, tabs, old/invalid sessions and recovery/reload.

Focused results: 96 backend/new-neighbor tests passed in 2.27 s; 15 UI/persistence tests passed in 1.38 s; 130 neighboring UI/session/reload tests passed in 6.21 s. Ruff passed for `src tests scripts`.

Qt cancellation uses a controlled worker barrier and verifies the previous view, disk edit snapshot and dirty state before a successful retry. Offscreen tests are not manual native macOS acceptance. An independent integration audit found no actionable issue; 8,008 mixed Decimal/invalid/empty/NULL values matched an independent oracle in both directions. Committed tests include 405 signed mantissa/exponent combinations per direction across every prepared page.

## Minimum-version compatibility

Python 3.12.13 / DuckDB 1.4.0 in an isolated environment passed all four non-text modes in both directions with invalid/empty/NULL values and large integers. The first probe exposed a 1.4.0 TRY_CAST/BIGNUM error on invalid strings; guarding the integer cast input fixed it before benchmarks. Minimum DuckDB is now 1.4; the lock remains at 1.5.6. The complete 47-test backend module also passed under DuckDB 1.4.0 in 5.30 s in a separate environment.

## Resource measurements

See [benchmarks.md](benchmarks.md) and [benchmark script](../../../../scripts/benchmark_typed_sort.py) for operation time, process peak RSS, sampled temporary disk, full-result verification and active cancellation.

## Complete: delivery and local limits

Implementation commit [`deb43bc81b991a3970af1731dd2ab88bdb1723d1`](https://github.com/wa-pis/csv-workbench/commit/deb43bc81b991a3970af1731dd2ab88bdb1723d1) is pushed to main. [Desktop CI, attempt 4](https://github.com/wa-pis/csv-workbench/actions/runs/52580972596/attempts/4) completed successfully for that exact SHA on all four platforms. The sorting milestone is complete. [Machine-readable evidence](ci-summary.json) includes original and inherited job IDs, tests, artifact sizes/digests and runner history.

The full local run remains **1371 passed, 1 failed in 51.28 s**. The unchanged native Cocoa subprocess failed with `Cannot create window: no screens available` and pasteboard/XPC errors before window creation. [Full local output](local-pytest.txt) retains this environment failure. Successful source/frozen Cocoa on both macOS CI runners satisfies native CI acceptance; it does not convert the local result into a pass or claim a manual GUI/VoiceOver check. No test was removed or weakened.

All twelve large sorts and both active cancellations passed; all input hashes were unchanged. Strict OpenSpec, Ruff, lock consistency and whitespace checks passed. This closure changes documentation/specification only; runtime code, tests, dependencies and workflows remain identical to the verified implementation SHA. No new public release was created.

## Four-platform CI and artifacts

| Platform | Full tests | Standalone result / artifact |
| --- | --- | --- |
| Linux x64 | 1371 passed, 1 skipped; 129.26 s | Build, frozen smoke and upload passed; [artifact](https://github.com/wa-pis/csv-workbench/actions/runs/52580972596/artifacts/18169408340) |
| Windows x64 | 1370 passed, 2 skipped; 184.79 s | Build, frozen smoke and upload passed; [artifact](https://github.com/wa-pis/csv-workbench/actions/runs/52580972596/artifacts/18171245507) |
| macOS Intel | 1372 passed; 332.30 s | Source/frozen Cocoa, x86_64 bundle, version 0.2.1, signature and upload passed; [artifact](https://github.com/wa-pis/csv-workbench/actions/runs/52580972596/artifacts/18172275293) |
| macOS Apple Silicon | 1372 passed; 160.34 s | Source/frozen Cocoa, arm64 bundle, version 0.2.1, signature and upload passed; [artifact](https://github.com/wa-pis/csv-workbench/actions/runs/52580972596/artifacts/18177867102) |

Windows, Linux and Intel results from attempt 1 were inherited into later attempts; only the cancelled ARM job was rerun. All four artifacts exist, were unexpired at verification and report the exact implementation SHA. The digests apply to GitHub artifact wrappers. Metadata verification is not a fresh download or manual desktop acceptance.

### Apple Silicon acceptance

ARM job `162754020861` acquired runner `GitHub Actions 1000068198` at `19:42:33Z` and completed at `19:46:46Z` on December 29, 2026. All 1372 tests passed, including `tests/test_macos_accessibility.py`. PyInstaller targeted arm64; ordinary frozen smoke, frozen Cocoa, bundle version 0.2.1, code signature and artifact upload passed. Frozen Cocoa reached wide-end and table-cleanup-end (8.90421 s to table cleanup, 5.41730 s wide phase, maximum native walk 0.848506 s). Intel independently passed the native testcase and x86_64 frozen Cocoa through table cleanup in 23.68085 s.

### Runner-capacity history

| Attempt | ARM job | Result |
| --- | --- | --- |
| 1 | `162697486989` | Cancelled at 18:19:48Z without a runner or steps. |
| 2 | `162719765561` | Cancelled at 18:51:43Z after 15 minutes without a runner or steps. |
| 3 | `162739756506` | Queued 19:09:12Z–19:24:13Z, then cancelled without a runner or steps. |
| 4 | `162754020861` | Acquired a runner and passed all checks; three other platforms retained their successful results. |

GitHub annotations for attempts 1–3 reported failure to acquire a hosted runner and macOS arm64 capacity constraints. No application code ran in those cancelled jobs. These events are separate from the local no-screen failure. Attempt 4 resolves the outstanding acceptance without changing runner labels, the tested SHA or smoke assertions.

The five-minute completion automation is removed after the closure commit is pushed. This finite stage ends here; later roadmap stages remain planned.

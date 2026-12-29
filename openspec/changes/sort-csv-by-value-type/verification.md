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

The full local run finished with **1371 passed, 1 failed in 51.28 s**. The sole failure was the unchanged native Cocoa Accessibility subprocess: the host returned `Cannot create window: no screens available`, with pasteboard/XPC errors, before a window could be created. This is an environment-blocked local native check, not a passing full run. [Full output](local-pytest.txt) retains the failure. Full native and frozen checks remain mandatory on both macOS architectures; Intel passed and ARM is pending. No test is removed or weakened.

All twelve large sorts and both active cancellations passed; all input hashes were unchanged. Strict OpenSpec, Ruff, lock consistency and whitespace checks passed. Implementation commit [`deb43bc81b991a3970af1731dd2ab88bdb1723d1`](https://github.com/wa-pis/csv-workbench/commit/deb43bc81b991a3970af1731dd2ab88bdb1723d1) is pushed to main. [Desktop CI run 52580972596](https://github.com/wa-pis/csv-workbench/actions/runs/52580972596), attempt 3, checks that exact SHA. Windows, Linux and Intel passed; Apple Silicon is pending. The stage remains active until all four platforms pass.

## CI progress and runner capacity

| Platform | Full tests | Standalone result |
| --- | --- | --- |
| Linux x64 | 1371 passed, 1 skipped; 129.26 s | Build, frozen smoke and artifact upload passed. |
| Windows x64 | 1370 passed, 2 skipped; 184.79 s | Build, frozen smoke and artifact upload passed. |
| macOS Intel | 1372 passed; 332.30 s | Source Cocoa, x86_64 bundle, frozen smoke/Cocoa, version 0.2.1, signature and artifact upload passed. |
| macOS Apple Silicon | Pending | Awaiting hosted runner in attempt 3. |

Attempt 1 ARM job `162697486989` was cancelled at 18:19:48 UTC with runner ID 0, no runner name and no steps. GitHub annotations reported failure to acquire a hosted runner and macOS arm64 capacity constraints. No application code ran in that job. Only the unsuccessful ARM job was rerun; successful platform results were inherited into attempt 2. Attempt 2 used ARM job `162719765561`. This runner-capacity cancellation is separate from the local no-screen environment failure recorded above.

Attempt 2 ARM job `162719765561` was also cancelled for hosted runner capacity at 18:51:43 UTC after 15 minutes without a runner or steps. Annotations repeat the same acquisition/capacity notices. Only ARM was rerun again in attempt 3; application checks are not waived.

Attempt 3 ARM job: `162739756506`. [Machine-readable current evidence](ci-summary.json). A five-minute heartbeat in this chat is active to finish the exact-SHA CI check, archive this change, update the roadmap, commit/push closure and pause itself. It is scoped to this stage only.

Artifact IDs, wrapper sizes/digests and links are recorded from CI metadata. This does not claim a fresh package download or manual GUI acceptance. The documentation follow-up does not change runtime code, tests, dependencies or workflows from the implementation SHA.

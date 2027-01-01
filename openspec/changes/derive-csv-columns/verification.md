# Derived document columns verification

## Behavior

Edit → Derive Columns and ordinary/pinned header actions open a modeless Split/Combine/Calculate dialog without an automatic scan. Preview includes every effective document row, ignoring current view filters, sorting and projection, while retaining unsaved cell/row/schema changes. Inputs bind to the frozen schema; outputs are new materialized columns. NULL/empty/error semantics, expression/size bounds and division rounding are documented in the [user guide](../../../docs/USAGE.md#derive-document-columns-v05-development) and [design](design.md).

The preview retains at most 100 rows and renders a fixed four-column table; displayed text is clipped explicitly. Complete row/output/valid-NULL/error counts do not depend on preview size. A later invalid row is surfaced, and any row error blocks Apply. Error output placeholders are marked “Not generated (row error)”.

Preview prepares the complete candidate in a private cloned edit store. Apply rechecks context and transfers the candidate, then prepares its first table page in the background before publishing schema, data and one history entry. Existing saved/applied/history snapshots remap by descriptor and preserve cached active counts without a GUI-thread regroup. Stable output identities are reserved monotonically even across discarded candidates and Undo branches. Cancellation/error/staleness closes owned storage, including retained late Futures; saved-base leases outlive queued/active workers. A failed publication restores current cell, buffered/virtual selections, scroll, pins, types, formats and history under the layout guard without an edge fetch.

## Local checks

Python 3.12.13, PySide6 6.12.1, DuckDB 1.5.6 and Polars 1.44.2 on macOS Apple Silicon. Qt unit/integration checks use offscreen mode; they are not a manual native UI or VoiceOver acceptance claim.

The initial unrestricted full suite passed 2,733 tests and failed the existing native Cocoa Accessibility launch with SIGABRT (-6), “Cannot create window: no screens available” and pasteboard/XPC errors in this local sandbox (102.15 seconds). No required CI gate is waived. A later full offscreen run excluding that environment-only native module passed 2,745 tests in 100.78 seconds; subsequent focused runs cover the final fixes/additions. The final combined derive/UI/storage/transform/mixed-record regression run passed all 262 tests in 8.07 seconds. It includes the final large-cell streaming/byte-bounded Parquet/SQLite, long-record ASCII/Unicode Save/reopen, cursor/virtual-range/scroll rollback and cached history-remap fixes. Source smoke, Ruff, strict change validation, offline lock and whitespace checks passed. Four-platform exact-SHA source/frozen/native results will be recorded after delivery gates complete.

Focused regression coverage includes split remainder/missing/empty/NULL/Unicode; ordered nullable combination; exact decimal literals/large integer values/rounding/bounded arithmetic; invalid unloaded rows and output size boundaries; hidden/filtered/sorted/unloaded/inserted/deleted/schema-edited data; complete Save/export/recovery and mixed history; zero-row/all-NULL schema changes; stable identities; queued/active/late cancellation; source/edit/format/view staleness; clone/lease cleanup; inactive tabs and publication failure rollback.

Source smoke includes all three recipes, effective edits, Unicode, NULL/empty, disk snapshots and complete Save. Ruff, lock, whitespace and strict OpenSpec checks pass. The final pilot benchmark verifies complete independent derived SQLite values, NULL defaults, preserved original schema bindings and historical generations; small full Save, 4,096-column data, active cancellation/retry and real filtered/sorted first-page refresh are verified independently.

## Cancellation regression found by the large matrix

All fifteen ordinary cases on `3d504f8` passed complete independent result/history/Save oracles and source integrity checks. The first large cancellation case then exposed an outstanding SQLite reader after cancellation: the retained failed Future kept a cursor alive after its connection closed, blocking a later WAL checkpoint for the 60-second busy timeout. Small pilots consumed their shorter history before cancellation and did not expose this boundary. The failed sampled case and source-integrity evidence are retained separately; it is not counted as a passing cancellation check.

A small 100,000-patch reproducer confirms the outstanding reader without clearing traceback frames or forcing garbage collection. The correction explicitly closes the SQLite cursors before their connections exit in the history iterator and Parquet bridge. Two new 100,000-patch regressions retain the failed Futures and require immediate zero-busy-timeout checkpoints, later writes, complete reader/Parquet retries and final store removal. Both pass; the final focused cursor/derive/transform/schema/history gate passed 232 tests in 5.01 seconds with Ruff clean. Fresh exact-SHA CI, six observed-active cancellation/complete-retry cases and real post-Apply refresh checks remain pending. Pre-fix ordinary measurements will retain their own provenance; they will not be described as measurements of the corrected runtime.

## Resource verification and delivery

Implementation/test/harness commit [`3d504f812bfedab2d98765f1d6b9efdf23906ae2`](https://github.com/wa-pis/csv-workbench/commit/3d504f812bfedab2d98765f1d6b9efdf23906ae2) was committed and pushed to main. [Desktop builds run 53119723324](https://github.com/wa-pis/csv-workbench/actions/runs/53119723324) passed all four platforms on attempt 1, without reruns or cancellations.

| Platform | Successful job | Standalone artifact |
| --- | --- | --- |
| Windows x64 | [164492026972](https://github.com/wa-pis/csv-workbench/actions/runs/53119723324/job/164492026972) | [csv-workbench-Windows-X64](https://github.com/wa-pis/csv-workbench/actions/runs/53119723324/artifacts/18394540414) — 110,071,547 bytes |
| Linux x64 | [164492027032](https://github.com/wa-pis/csv-workbench/actions/runs/53119723324/job/164492027032) | [csv-workbench-Linux-X64](https://github.com/wa-pis/csv-workbench/actions/runs/53119723324/artifacts/18393483796) — 134,709,062 bytes |
| macOS Intel | [164492026943](https://github.com/wa-pis/csv-workbench/actions/runs/53119723324/job/164492026943) | [csv-workbench-macOS-X64](https://github.com/wa-pis/csv-workbench/actions/runs/53119723324/artifacts/18394091776) — 102,784,755 bytes |
| macOS Apple Silicon | [164492026618](https://github.com/wa-pis/csv-workbench/actions/runs/53119723324/job/164492026618) | [csv-workbench-macOS-ARM64](https://github.com/wa-pis/csv-workbench/actions/runs/53119723324/artifacts/18394520592) — 90,131,736 bytes |

Root independently checked the run/job/artifact APIs: exactly four nonempty, nonexpired artifacts bind to this run ID and full head SHA. Source pytest passed: Linux 2,761 passed/1 skipped, Windows 2,760 passed/2 skipped, and each macOS 2,762 passed. Packaging and upload gates passed, including frozen smoke on all platforms and native Cocoa checks on both Macs. The new derived-column smoke marker appears in Linux/macOS logs; Windows is a windowed executable without stdout and its checked packaged-smoke exit code is the evidence. No local native failure was waived. These are CI artifacts, not a public release or a fresh-download/manual GUI/VoiceOver acceptance claim.

Large measurements and archive remain pending. The public release remains v0.4.0; remaining proposed v0.5 milestones and automation have not been started.

# Extended column manager verification

## Accepted behavior

The existing Manage Columns command now opens a virtual, staged metadata table with visibility, configured validation type/NULL policy, independent sort interpretation and pin state. Name search uses Unicode casefolding. Enter/Go targets a matching field, with explicit Show and Go for hidden fields. Alt/Option+Up/Down and move controls swap matching neighbors while unmatched positions remain unchanged. Bulk visibility affects matches only and rejects removal of the final visible field atomically. Cancel discards staging; hidden pins remain remembered.

Shared header/manager layout application preserves non-layout Selection fields and source-indexed edits/history. A projection change carries the accepted buffer offset, current result ordinal and target name into a bounded background read of at most 600 rows, avoiding a separate identity-location scan. Unchanged projections, including pin-only and hidden-only ordering, do not rebuild queries. Ordinary/pinned targets scroll into view; completion in an inactive tab does not steal focus. Source/Selection/tab guards reject stale modal results. Existing session/recovery formats retain layout; Save still writes the complete source schema and document.

The manager uses the existing viewport-bounded AccessibleTableView, including focused proxy-cell identity after filtering/reordering, rather than exposing all 10,000 metadata rows to Cocoa. This is a bounded hierarchy regression, not full checkbox/VoiceOver acceptance.

## Local checks — December 30, 2026

Environment: Python 3.12.13, PySide6 6.12.1, macOS Apple Silicon. Qt unit/integration checks use the offscreen platform.

| Check | Result |
| --- | --- |
| New manager and layout-navigation suites | 36 unit/Qt tests passed. |
| Relevant suites: manager, layout navigation, existing UI, tabs, Find Action and projected edits | 112 passed in 8.11 seconds. |
| `PYTHONPATH=src QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q --tb=short` | 2101 passed, 1 failed in 82.58 seconds. The failure is the existing native Cocoa Accessibility subprocess: SIGABRT with `Cannot create window: no screens available`, pasteboard and XPC-service errors. This is a local native-environment failure; it is not passing native acceptance. |
| `PYTHONPATH=src QT_QPA_PLATFORM=offscreen .venv/bin/python -m csv_workbench.main --smoke-test` | Exit 0; real profile, clipboard, transformations, disk history/Save, opening/export, RE2 and SQL checks completed. |
| `.venv/bin/ruff check src tests scripts` | Passed. |
| `openspec validate --all --strict --no-interactive` | 3 items passed, 0 failed; existing long-requirement informational notices remain. The updated change also passed strict validation. |
| `git diff --check` | Passed. |

Regressions cover independent/default types, Unicode, 10,000 virtual names with data reads and worker submissions forbidden, matching-neighbor ordering, Space/Enter/arrows, last-visible rejection, staged cancellation, hidden pins, and bounded accessibility after scrolling/filtering/reordering. Integration coverage includes an edited row at ordinal 1000 in a filtered/typed-sorted result, an open record panel with identity scanning forbidden, far pinned/ordinary navigation, asynchronous active cancellation/error and retry, stale modal contexts, inactive tabs, nearest visible fallback, empty results, session/recovery roundtrips and whole-schema Save followed by Undo.

No 5/20-million-row data-operation measurements were repeated: this stage concerns column metadata lookup and reuses the established background projection/query engine. The metadata stress test is not a time/RAM/disk benchmark or a whole-process resource-cap claim.

## Delivery

Implementation commit `c70eba352d09d6f1ce298072e333b0726dafb054` was pushed to main. [Desktop builds run 52823151243](https://github.com/wa-pis/csv-workbench/actions/runs/52823151243) completed successfully for that exact SHA on all four platforms, on the first attempt.

| Platform | Successful job | Standalone artifact |
| --- | --- | --- |
| Windows x64 | [163513739220](https://github.com/wa-pis/csv-workbench/actions/runs/52823151243/job/163513739220) | [csv-workbench-Windows-X64](https://github.com/wa-pis/csv-workbench/actions/runs/52823151243/artifacts/18270109128) — 109,944,315 bytes |
| Linux x64 | [163513738784](https://github.com/wa-pis/csv-workbench/actions/runs/52823151243/job/163513738784) | [csv-workbench-Linux-X64](https://github.com/wa-pis/csv-workbench/actions/runs/52823151243/artifacts/18271790280) — 134,584,401 bytes |
| macOS Intel | [163513739001](https://github.com/wa-pis/csv-workbench/actions/runs/52823151243/job/163513739001) | [csv-workbench-macOS-X64](https://github.com/wa-pis/csv-workbench/actions/runs/52823151243/artifacts/18270534467) — 102,659,214 bytes |
| macOS Apple Silicon | [163513739170](https://github.com/wa-pis/csv-workbench/actions/runs/52823151243/job/163513739170) | [csv-workbench-macOS-ARM64](https://github.com/wa-pis/csv-workbench/actions/runs/52823151243/artifacts/18270234287) — 90,007,986 bytes |

The artifact API confirms four nonexpired, nonempty artifacts with run ID 52823151243 and exact head SHA `c70eba352d09d6f1ce298072e333b0726dafb054`. Required pytest and standalone build gates passed, including source/frozen smoke and native Cocoa checks on the macOS runners. The local native-environment failure above is retained separately and did not waive any CI gate. These are CI artifacts, not a new public release; no fresh package-download/manual GUI or VoiceOver acceptance is claimed.

The accepted requirements are applied to the main specification and this change is archived. Post-archive strict validation passed both main specifications (2 passed, 0 failed), and `git diff --check` passed. The documentation-only closure commit records this evidence without changing the tested implementation. Public v0.3.0 packages and later proposed v0.4 stages remain unchanged; no automation or next-stage implementation was started.

# Find Action verification

## Scope

Find Action searches existing CSV/Unique menu actions and toolbar controls, SQL-result commands and workspace tab actions. It displays native shortcuts, menu paths, tab context and disabled explanations. Existing controls remain the dispatch/availability authority, including ancestor menus. Lookup is metadata-only, including when a record panel is open. The originating tab and availability are checked again before exactly-once execution.

Dynamic individual recent-file entries and ephemeral header/cell actions are outside the initial catalog. No backend, dependency, persistent format, source data or public v0.3.0 package changed.

## Local checks — December 30, 2026

Environment: Python 3.12.13, PySide6 6.12.1, macOS Apple Silicon; Qt unit/integration checks use the offscreen platform.

| Check | Result |
| --- | --- |
| `PYTHONPATH=src QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests/test_desktop_actions.py tests/test_find_actions_ui.py -q` | 24 passed in 1.03 seconds. |
| Relevant integration suites: Find Action, tabs, SQL results, completion and projected edits | 53 passed in 3.12 seconds before the isolated 12-test catalog suite was added. |
| `PYTHONPATH=src QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q --tb=short` | 2064 passed, 1 failed in 75.08 seconds. The failure is the existing native Cocoa Accessibility subprocess: SIGABRT with `Cannot create window: no screens available`, pasteboard and XPC-service errors. This is a local native-environment failure, not a passing native acceptance result. |
| `PYTHONPATH=src QT_QPA_PLATFORM=offscreen .venv/bin/python -m csv_workbench.main --smoke-test` | Exit 0; real profile, clipboard, transformation/history/Save, opening/export, RE2 and SQL checks completed. |
| `.venv/bin/ruff check src tests scripts` | Passed. |
| `openspec validate --all --strict --no-interactive` | 3 items passed, 0 failed; existing long-requirement informational notices remain. |
| `git diff --check` | Passed. |

The new tests cover Unicode casefolding, mnemonic/ellipsis normalization, paths, native shortcut strings, parent-menu gates, dynamic-menu exclusion, live state/deleted controls, Up/Down, Enter and actual double-click exactly once, Escape/focus fallback, active CSV/Unique/SQL routing, switched/closed tabs, busy-state cancellation and ordinary/pinned editors with Undo. Metadata-only regressions reject job submissions and record/profile data refreshes during lookup.

## Delivery

Implementation commit `9770f6be2ec83fbd797dea66d3161121a155e46a` was pushed to main. [Desktop builds run 52794226595](https://github.com/wa-pis/csv-workbench/actions/runs/52794226595) completed successfully for that exact SHA on all four platforms, on the first attempt.

| Platform | Successful job | Standalone artifact |
| --- | --- | --- |
| Windows x64 | [163415066158](https://github.com/wa-pis/csv-workbench/actions/runs/52794226595/job/163415066158) | [csv-workbench-Windows-X64](https://github.com/wa-pis/csv-workbench/actions/runs/52794226595/artifacts/18259052279) — 109,929,862 bytes |
| Linux x64 | [163415065205](https://github.com/wa-pis/csv-workbench/actions/runs/52794226595/job/163415065205) | [csv-workbench-Linux-X64](https://github.com/wa-pis/csv-workbench/actions/runs/52794226595/artifacts/18258942480) — 134,565,900 bytes |
| macOS Intel | [163415065946](https://github.com/wa-pis/csv-workbench/actions/runs/52794226595/job/163415065946) | [csv-workbench-macOS-X64](https://github.com/wa-pis/csv-workbench/actions/runs/52794226595/artifacts/18260076261) — 102,643,853 bytes |
| macOS Apple Silicon | [163415065873](https://github.com/wa-pis/csv-workbench/actions/runs/52794226595/job/163415065873) | [csv-workbench-macOS-ARM64](https://github.com/wa-pis/csv-workbench/actions/runs/52794226595/artifacts/18259699227) — 89,993,361 bytes |

The artifact API confirms four nonexpired, nonempty artifacts with run ID 52794226595 and exact head SHA `9770f6be2ec83fbd797dea66d3161121a155e46a`. These are CI artifacts, not a new public release. The existing required pytest and standalone build gates passed, including source/frozen smoke and native Cocoa checks on the macOS runners. The local native-environment failure above is retained separately and did not waive any CI gate. No fresh package-download/manual GUI or VoiceOver acceptance is claimed.

The accepted requirements are applied to the main specification and this change is archived. The documentation-only closure commit records this evidence without changing the tested implementation. Remaining v0.4 stages remain proposed; no new automation or next-stage implementation was started.

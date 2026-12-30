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

Implementation commit/push and exact-SHA four-platform standalone CI are pending. CI must retain its required source, frozen and native checks; the local native-environment failure does not waive them. No manual GUI or VoiceOver acceptance is claimed. Final CI evidence will be recorded before archiving this change.

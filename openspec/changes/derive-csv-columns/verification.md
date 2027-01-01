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

## Resource verification and delivery

Large measurements, implementation commit, four-platform CI and archive remain pending. The public release remains v0.4.0; remaining proposed v0.5 milestones and automation have not been started.

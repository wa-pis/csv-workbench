## Context

The legacy Transpose Selection command creates a small modal snapshot of a buffered rectangle. Existing effective-view preparation already materializes filters, typed sorting and disk-backed edits to native Parquet or the wide SQLite result. The application has a shared heavy-operation queue, cancellation and bounded AccessibleTableView support.

## Goals / Non-Goals

Goals: inspect the whole current effective CSV view with fields vertically and records horizontally; bound both axes and retained cell text; navigate unloaded records without repeated CSV scans; reflect current edits and view changes safely; preserve the ordinary table.

Non-goals: editing through the transposed table, persisting its transient position in sessions, transposing SQL/Unique result tabs, changing exports, replacing the existing small-range command or implementing split panes.

## Decisions

### Effective view and independent storage

Freeze source/base revisions, format, effective edit/schema state and the accepted selection before background preparation. Retain source-snapshot/edit leases through pending preparation. Materialize the complete effective view once using existing out-of-core machinery and obtain its exact row count. The transpose result owns its storage independently of the ordinary table. Initial preparation may scan and spill; ordinary navigation must read only the prepared snapshot.

Records retain stable original identities internally, but horizontal labels and Go to Row use one-based positions in the current filtered/sorted result. Synthetic identity fields are never displayed. Visible fields follow current display order, including pinned fields; hidden fields are excluded. NULL and empty text remain distinguishable and presentation must not change raw values.

### Bounded projection

Expose at most 32 record columns and 64 field rows (2,048 cells) through the Qt model. Project only requested fields from prepared Parquet using a file-row-number range rather than a prefix-scanning OFFSET; for wide SQLite, use indexed record-position ranges and requested JSON field extraction, avoiding ordinary full-width page decoding. A source field named `file_row_number` requires a one-time owned Parquet copy with a private physical alias; preserve its original display name and values. Retain at most 4,096 Unicode characters per cell preview and mark truncation explicitly. Bound rendered labels/tooltips too and use the existing bounded Accessibility table, never one Qt column or widget per logical CSV record. Complete column-name metadata and disk storage may still scale with schema/input size; this is not a hard whole-process RAM limit.

### Navigation, refresh and ownership

Arrows crossing a window boundary request the corresponding next window while retaining the logical target field/record. Provide direct record and field navigation, first/last positions and Go to Row without 32-bit spin-box limits. All page reads run in background workers; late/cancelled/stale results cannot replace a newer target or move the ordinary table.

Keep one modeless viewer per CSV document. Changes to effective edits, schema, filters, sorting or layout invalidate the old accepted context and refresh once the document is ready. External source changes pause stale work until the document is safely reloaded. Closing cancels owned preparation/page jobs and defers private-store disposal until readers finish, including retained failed Futures. Switching tabs must not retarget one document's viewer or cancel unrelated work.

## Risks / Trade-offs

Independent preparation can duplicate an existing ordinary-table cache; it provides clear ownership and avoids destroying storage still used by either view. Very large fields and thousands of columns require projection and explicit text caps as well as row caps. Initial preparation can require substantial disk/time; quick random navigation is a property of the prepared snapshot. Formatting, NULL/empty and elision must stay explicit. Retained worker exceptions must not keep database connections or file handles open through cleanup.

## Validation Strategy

Backend tests cover complete filtered/sorted effective values, cell/row/schema edits, NULL/empty/Unicode, field order, narrow/wide projection, last/empty windows, bounds, truncation, cancellation and deferred close. Qt tests cover action availability, both-axis keyboard crossings, unloaded Go to Row including large ordinals, unchanged parent state, refresh and stale/late/cancel/close ownership. Verify bounded windows on large logical results and no CSV rereads during prepared navigation; distinguish real data checks from synthetic large-count tests. Run source/frozen smoke, relevant existing native Accessibility checks, full tests, Ruff, offline lock and strict OpenSpec. Commit/push the implementation and verify four-platform exact-source CI before applying/archiving requirements and pushing closure.

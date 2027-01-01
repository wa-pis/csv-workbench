## Why

Transpose Selection currently displays at most 10,000 already-buffered cells. It cannot navigate the complete filtered/sorted CSV. A separate whole-view command should let users inspect unloaded records and wide schemas without turning millions of records into Qt columns.

## What Changes

- Retain Transpose Selection and add a read-only Transpose View desktop command.
- Prepare the entire effective current CSV view, including filters, sorting, visible column order and unsaved cell/row/schema edits, in cancellable background work.
- Keep an independent disk-backed snapshot and project windows of at most 32 records by 64 fields; cap retained cell previews and Accessibility exposure.
- Navigate both axes across unloaded windows with keyboard, explicit controls and Go to Row, without changing the ordinary table or rereading the CSV for each move.
- Invalidate and refresh on document/view revision changes; cancel and release owned work safely on close.
- Add backend, Qt, source/frozen smoke and large-logical-view verification, English documentation, commit/push and exact-source four-platform CI.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `csv-preview`: bounded navigation of the complete effective CSV view in transposed orientation.

## Impact

New transpose backend and desktop modules, menu/lifecycle integration, tests and English documentation. The viewer is transient and read-only; edits continue through existing editors. No saved CSV, Undo/Redo history or workspace layout is changed by navigation. Split editor panes and the v0.5 release remain separate stages.

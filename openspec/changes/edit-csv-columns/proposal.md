## Why

Manage Columns changes a view layout only. Users need to change the document schema without exporting/reopening or losing edits, history and recovery. Numeric patch positions and name-based view settings must not silently bind to different fields after a schema change.

## What Changes

- Add stable document column identities and immutable schema revisions to disk edit snapshots.
- Add, rename, duplicate and delete document columns from Edit and header context menus.
- Remap named settings on rename; preview deletion dependencies and require explicit removal confirmation.
- Duplicate effective values independently of filters, visibility and loaded rows, freezing current patches transactionally on disk.
- Keep schema/cell operations in one Undo/Redo history; retain schema in crash recovery and keep Save whole-document.
- Bind new sessions to saved headers, requiring schema changes to be saved first; preserve legacy session/recovery compatibility.
- Record meaningful regressions, resource measurements and exact-SHA four-platform CI before archive.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `csv-preview`: editable document columns with stable identities, persistence and history.

## Impact

Core effective-row/query boundaries, disk edits/history, recovery/session validation and desktop actions. SQL/source text retain their saved-file contract and SQL text is never rewritten. Headerless files keep their format: live/recovery names are aliases and are not written as a CSV header. No TUI or VoiceOver work.

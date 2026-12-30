## Why

Paste currently assumes TSV and only addresses loaded model rows. Copying CSV from another application, pasting across a buffer boundary or reaching the end of a filtered view requires explicit parsing, whole-view target mapping and safe append behavior.

## What Changes

- Parse bounded CSV/TSV clipboard data with delimiter, quote and optional header controls; validate the entire rectangle and preview targets before applying.
- Preserve NULL, empty strings, Unicode and quoted multiline values, including lossless internal copy/paste through a versioned MIME representation.
- Freeze current-view row identities and actual visual column order, including pinned/reordered columns, and address unloaded rows without overwriting filtered-out rows.
- Offer explicit append approval when the rectangle reaches beyond the current view; reject column overflow and append sparse new rows at document end.
- Prepare work in the background with cancellation, stale-result/source checks and one atomic disk-backed Undo/Redo batch. Source CSVs change only on Save.
- Handle the measured edited-view allocation failure through the existing disk-payload sorting engine without raising the DuckDB budget; preserve native result ownership and atomic whole-file Save/current-view CSV export.
- Add meaningful unit/Qt regressions, bounded-clipboard measurements on 5/20-million-row narrow/wide source files, English guides and exact-SHA four-platform standalone CI before closure.

## Capabilities

### Modified Capabilities

- `csv-preview`: previewed whole-view clipboard paste and safe row appends.

## Impact

Clipboard parsing and copy MIME, range editing backend, paste dialog/background lifecycle, disk-backed history integration, bounded-memory edited-view preparation/paging and CSV writing, tests, measurement script and English documentation. Sessions and recovery retain their existing representation. Schema editing, TUI and VoiceOver remain outside this stage.

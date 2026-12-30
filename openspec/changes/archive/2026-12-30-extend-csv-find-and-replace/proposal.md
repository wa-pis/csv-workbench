## Why

Whole-view find/replace currently supports case-insensitive literal text in visible columns. Users need case-sensitive matching, whole words, an explicit column scope and optional regular expressions with captures, without losing cancellation or atomic disk-backed history on large edited CSVs.

## What Changes

- Add one immutable search specification and a shared matching contract for navigation, cell highlighting, replacement counts/previews and application.
- Retain case-insensitive literal defaults; add Match case, Whole word, selected visible columns and optional regex controls.
- Declare the supported regex dialect, Unicode/word behavior, capture syntax and zero-width rules in the design. Compilation and matching must be bounded and cancellable, including malformed/pathological patterns.
- Prepare highlights off the GUI thread with bounded caches and stale-result rejection. Preserve forward/backward whole-view cell navigation and SQL-result compatibility.
- Keep replacement previews bounded to 100 changed cells, freeze original targets and use one atomic disk-backed Undo/Redo operation; timeout, cancellation or invalid input must not publish partial changes.
- Add meaningful semantic/backend/Qt regressions, reproducible 5/20-million-row measurements, English guides and exact-SHA four-platform standalone verification before closure.

## Capabilities

### Modified Capabilities

- `csv-preview`: configurable whole-view search and safe capture-based replacement over effective edited rows.

## Impact

Search engine/backend, Find and Replace controls, background highlight handling, tests, dependency/build verification if needed, benchmarks and documentation. Source CSVs still change only through Save; filters and exports retain the accepted query contract. TUI, VoiceOver and later schema/chart backlog remain excluded.

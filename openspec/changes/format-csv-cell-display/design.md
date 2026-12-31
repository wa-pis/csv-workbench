## Context

CSV values are strings or NULL; disk-backed edits preserve their raw representation. Queries interpret values explicitly for sorting and validation. Document schemas now provide stable column identities, and schema history stores before/after Selection snapshots. The desktop keeps at most 600 rows and compensates buffer movement using one uniform row height.

## Goals / Non-Goals

Improve readability without coercing data, rescanning CSVs, changing query identity or adding data-history entries. Preserve existing navigation and pinned-table behavior. Do not infer formats, parse localized input, rewrite values, offer arbitrary `strftime` patterns or add full-file wrapping/size-to-content operations.

## Decisions

### Immutable display metadata

Add `Selection.display_formats` as immutable six-field rules `(name, kind, precision, grouping, date_pattern, wrap)`, excluded from query equality and hashing. Validate types, unique nonempty names, known kinds/patterns and integer precision 0–12. Raw is the default when no rule exists. A settings update changes neither CSV patches nor dirty state nor data Undo/Redo history.

Kinds are Raw, Integer, Number and Date. Integer and Number reuse the existing explicit value-validity rules; dates require strict `YYYY-MM-DD` source text. Number formatting uses exact Decimal arithmetic and round-half-even at the chosen precision. Optional grouping uses commas and the decimal separator is a dot, independent of OS locale. Portable date choices are `YYYY-MM-DD`, `DD/MM/YYYY`, `MM/DD/YYYY` and `DD.MM.YYYY`.

NULL renders as `NULL` and the empty string as `""`. Invalid or excessively large formatting input retains its raw text and exposes a formatting explanation rather than becoming zero or NULL. Numeric input/output guards prevent unbounded expansion, and formatting does not inherit or mutate the caller's Decimal context. Presentation must never become the input to data operations.

### Staged desktop configuration

Edit and the header menu open a per-column dialog. Switching the chosen column stages settings independently; Apply publishes the complete validated set once, while Cancel leaves accepted settings unchanged. Preview reads only the current already loaded effective cell and clips its raw/formatted text to 256 characters. A missing loaded sample is labeled explicitly.

Capture the document, source revision, exact Selection object, edit snapshot, headers and active tab. Reject a dialog result when that context changed, even when two Selections compare equal because their only difference is display metadata. Disable changes during incompatible view/save/export/edit operations. Apply updates model display metadata and both viewports without a model reset, data query, data-history command or invalidation of unrelated aggregates/profiles.

### Bounded fixed-height wrapping

The delegate retains the existing raw-value editor and caps painted text at 2,048 characters plus an ellipsis. Only configured columns wrap. If any visible field wraps, both ordinary and pinned tables use one uniform fixed three-line row height; otherwise they use a compact single-line height. Row dragging is disabled to keep buffer compensation correct. This deliberately leaves unused vertical space in shorter rows instead of using data-dependent row heights.

Height changes inspect metadata and at most the 600 buffered row geometries, never cell contents or CSV data. Keep the viewport's ordinal/pixel anchor, current cell, selection and horizontal position, subject to normal scrollbar limits. Pin geometry and vertical scroll stay synchronized. Suppress edge fetching during the geometry update. Existing page insertion/removal arithmetic continues to use that uniform default height. Repaint both views even when a formatting change leaves height unchanged.

### Identity-backed name bindings and persistence

Serialized rules use names, backed by the existing stable-schema identity layer. Rename remaps the rule; duplication copies its immutable preference to the new field; delete previews and removes the dependency; newly added or same-name recreated fields inherit nothing. Schema Undo/Redo restores the complete stored Selection snapshots. Reload after explicit Discard rebinds through stable IDs and drops preferences for unsaved added/recreated fields.

New sessions with display preferences require an ordered saved-header binding, validating names and schema before publication/reopening. Legacy documents without this optional field default to raw presentation. Recovery uses its logical schema rather than forcing unsaved aliases to match the saved CSV; current and historical settings are validated against the corresponding schemas. Recovery checkpoints persist preferences when there are unsaved data edits, not as a separate automatic journal for format-only changes.

## Risks / Trade-offs

- A formatted value can omit leading zeros or round digits visually; raw tooltips, editors and data operations must retain the full original text.
- Fixed-height wrapping protects paging but does not expand every cell to its complete contents; users can open the raw editor for the full value.
- Metadata is excluded from query equality, so asynchronous dialogs must guard Selection identity and accepted model metadata explicitly.
- Malformed or externally incompatible preferences must fail clearly rather than attach to a different field.

## Validation

Use pure formatting tests, persistence/schema-history regressions and Qt tests for raw-versus-display behavior, ordinary/pinned views, staged cancellation/stale contexts and bounded wrapping across buffer boundaries. Test numeric/date edge cases, NULL/empty, Unicode, Save/export, sessions/recovery and schema Undo/Redo. Do not repeat unrelated 20-million-row data scans: this stage changes presentation metadata and bounded rendering only, as specified by the roadmap. Require relevant/full tests, source smoke, Ruff, strict OpenSpec and exact implementation-SHA Windows/Linux/macOS Intel/Apple Silicon CI before archiving.

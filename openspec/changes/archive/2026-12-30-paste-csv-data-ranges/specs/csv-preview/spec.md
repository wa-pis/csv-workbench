## ADDED Requirements

### Requirement: Bounded typed clipboard parsing
The application SHALL parse the complete clipboard rectangle with explicit delimiter, quote and optional header settings, enforcing a 4 MiB input limit and 10,000 decoded cells. It SHALL preserve Unicode, quoted multiline values, NULL, empty strings and literal NULL text through quote-aware parsing and versioned typed internal MIME. Invalid, ragged, empty, unsupported-version or oversized input SHALL fail without publishing partial changes or silently dropping invalid tail records.

#### Scenario: Invalid tail outside preview
- **WHEN** a clipboard has valid initial records but malformed quoting or inconsistent width after the preview limit
- **THEN** the entire paste is rejected and the accepted document/history remain unchanged

#### Scenario: Lossless internal copy
- **WHEN** a copied rectangular range contains NULL, an empty string and the text NULL
- **THEN** versioned MIME retains each value distinctly, with interoperable text alongside it and no silent fallback from malformed internal data

### Requirement: Previewed stable whole-view paste
Paste SHALL preview target columns, changed cells and complete overwrite/append counts before applying. It SHALL map global current-view positions to stable source identities across unloaded, filtered, sorted and edited rows, using explicit actual visual column order including pinned columns. All original targets SHALL be frozen before any update, and overflow columns SHALL be rejected.

#### Scenario: Paste changes filtering and sorting keys
- **WHEN** a pasted block crosses the loaded buffer and changes its own filter or sort columns
- **THEN** every cell is applied to the original mapped identities and filtered-out source rows are not implicitly overwritten

#### Scenario: Layout changes after preview
- **WHEN** target column order, visibility, pinning, source or edit state changes while a preview is pending
- **THEN** the obsolete plan is discarded and cannot redirect patches to the new layout

### Requirement: Explicit sparse paste appends
Paste beyond the remaining current-view rows SHALL require explicit append approval before publishing any changes. New rows SHALL use safe monotonic stable identities at whole-document end, with unmapped columns defaulting to NULL through sparse storage. The proposed allocator SHALL advance only when the full batch is successfully accepted and SHALL not rewind after Undo.

#### Scenario: Decline missing rows
- **WHEN** a rectangle requires additional rows and append is not approved
- **THEN** no prefix is applied, no row identity is consumed and the source/history remain unchanged

#### Scenario: Append to an empty filtered view
- **WHEN** the current view is empty and the user approves appending a bounded rectangle
- **THEN** the rows are appended without overwriting filtered-out rows, all-NULL rows still exist and wide hidden schemas do not require a dense NULL patch matrix

### Requirement: Cancellable atomic paste history
Paste preview and disk-backed application SHALL run through cancellable background work with bounded preview data and source/snapshot checks. A successful paste SHALL create one Undo/Redo operation compatible with whole-document Save, current-view export, existing sessions and recovery. Cancellation, invalid input, stale work or failed publication SHALL preserve accepted data/history/allocator and clean owned temporary results.

#### Scenario: Cancel actual disk preparation
- **WHEN** paste is cancelled during target preparation or actual edit-database writes
- **THEN** no partial batch is accepted, owned scratch is released, borrowed view data remains valid and retry succeeds

#### Scenario: Undo and Save under a filter
- **WHEN** a paste changes existing and appended rows while a filter is active
- **THEN** one Undo/Redo restores/reapplies the complete batch and Save persists the entire edited document independently of that filter

#### Scenario: Byte-wide edited view exceeds narrow preparation memory
- **WHEN** ordered materialization of an edited CSV exceeds the existing 512 MiB DuckDB budget
- **THEN** failed owned data is cleaned and a disk-payload/key-only-sort fallback preserves stable target identities, typed ordering, cancellation and complete Save/export without increasing the budget or publishing a partial file

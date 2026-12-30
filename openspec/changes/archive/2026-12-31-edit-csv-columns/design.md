## Context

Patch rows are already stored in immutable SQLite generations and source row identities survive filters and sorting. Patch column integers currently mean physical offsets. Selection and layout settings use names. Save retains an immutable original source snapshot while history exists.

## Goals / Non-Goals

Change actual document columns, preserving effective values and column bindings through Save, Undo/Redo and crash recovery. Keep memory bounded and background publication atomic. Do not rewrite SQL text, infer new types, modify the source before explicit Save, or restart terminal/VoiceOver work.

## Decisions

### Stable storage, positional consumer facade

Carry an immutable schema manifest with each DiskEdits snapshot: original physical headers, active stable IDs, current names, source bindings/defaults and revision. Initial IDs match physical offsets; new IDs are allocated monotonically in the edit store and never reused by a branch. SQLite stores stable IDs. The mapping/query facade translates current logical positions to stable IDs so existing consumers cannot redirect edits after deletion. Deleted IDs remain in old snapshots for Undo.

Project original physical fields into the effective schema before applying the positional patch facade in narrow queries and wide streaming rows. Validate original headers against the manifest; stale/incompatible physical files fail closed. Shared effective-header metadata feeds search, validation, profiles, transformations, unique and export.

### Operations and duplication

Add appends a NULL-default field. Rename changes its name without moving identity. Duplicate appends a new identity sharing the immutable physical base binding and copying only the source field's current effective patch values into a transactional disk generation, including inserted rows. Later original edits do not change the duplicate. Delete removes an active binding, never the final column. Reject blank, control-character or case-insensitively duplicate names.

### Dependencies and history

Rename maps every named Selection setting to the new name. Delete previews affected filters, sort keys, validation/sort types and layout, and requires explicit removal confirmation; remaining fields stay visible. SQL text is preserved verbatim. Each schema command is one DiskBatch with before/after edit/schema snapshots and before/after Selection settings. Undo/Redo restores them together. Ordinary cell operations continue to use current logical addresses.

### Background publication

Prepare the candidate schema/patch generation and complete validated view in the existing background job pipeline. Accepted edits, headers, Selection and history change only after success and final source/context validation. Cancellation, errors and stale completions retain the prior accepted document and clean unpublished scratch data. Other tabs remain usable.

### Persistence and compatibility

Save / Save As writes every effective document column and row regardless of filtering, visibility or sort; export remains view-specific. Retain the immutable physical baseline while history exists, including after Save. Recovery serializes schema for current, saved and history snapshots and validates both base binding and history. Older schema-free checkpoints migrate as physical identities when row mapping is unambiguous. Corrected CSV parsing retains a unary blank record as NULL, including at the beginning of a headerless file; new checkpoints identify these row semantics explicitly. Legacy checkpoints for ambiguous leading-blank unary headerless data fail clearly and remain intact rather than risking shifted patch row IDs. Sessions contain no unsaved data: new bindings require current schema to match saved headers and validate on reopening; older sessions retain compatibility. Headerless Save stays headerless; aliases survive live history/recovery but reopening regenerates names, and a session cannot pretend aliases were saved.

## Risks / Trade-offs

- Hidden/deleted raw patches must not affect logical patch counts or column attribution.
- Duplicate uses immutable base inheritance plus sparse patch copy, avoiding an O(rows) materialized column; verify inserted rows and NULL/empty values.
- Change review must reject incompatible schema baselines explicitly rather than attributing values to the wrong field.
- Pure metadata schema changes still refresh a filtered/sorted view in the background. Do not claim a whole-process resource cap from bounded batches.

## Validation

Unit/backend/Qt tests cover stable identities, sparse duplication isolation, mixed schema/cell history, naming, dependencies, unloaded rows, narrow/wide parity, Save after filters, Save then Undo, headerless data, old/new recovery/session and cancellation/failure/stale contexts. Measure elapsed time, peak RSS and temporary disk at 5/20 million rows with independent full-result checks, plus a separate thousands-column fixture. Run relevant/full suites, source smoke, Ruff, strict OpenSpec and exact implementation-SHA four-platform CI before archive.

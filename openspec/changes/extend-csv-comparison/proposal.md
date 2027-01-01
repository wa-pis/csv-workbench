## Why

Saved-file comparison currently requires identical schemas and one key field. Real CSV snapshots often rename fields or identify a record with multiple fields. The existing paged viewer cannot export all differences. This stage extends the released read-only workflow without merging changes into the edited document.

## What Changes

- Explicit ordered key/value field mappings and explicitly ignored fields for differently structured saved CSV/TSV files.
- Unique nonempty composite keys, exact raw text equality and distinct NULL/empty values, independent of validation/display types.
- Bounded asynchronous difference pages, changed-cell presentation and navigation through all differences.
- Atomic cancellable export of every prepared difference, including unloaded rows, using CSV/TSV output settings.
- Unit/Qt/source/frozen verification and reproducible time/RAM/temporary-disk measurements on 5/20-million-row sources, with independent complete oracles and generated CSV cleanup.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `csv-preview`: saved-file comparison supports explicit schema mappings, composite keys and complete diff export.

## Impact

Comparison backend, desktop configuration/result dialogs, shared worker ownership, source/frozen smoke, tests and English documentation. Inputs remain saved snapshots; live edits, typed equivalence and applying/merging differences are outside this stage. Public packages remain v0.4.0.

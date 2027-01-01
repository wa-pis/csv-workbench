## Why

Desktop users can change existing cell values and document columns, but splitting an identifier, combining fields or calculating an amount still requires SQL/export/reopening. The first accepted v0.5 stage adds materialized columns directly to the document while preserving its disk-backed history.

## What Changes

- Add a modeless **Derive Columns…** workflow to the Edit menu and ordinary/pinned CSV headers.
- Preview literal splitting, ordered field combination and bounded exact decimal expressions across every effective document row, independent of filters, ordering and visible columns.
- Prepare new schema identities and all output values in an owned disk candidate; publish them atomically as one Undo/Redo step after a complete preview without errors.
- Retain whole-document Save, view export and crash recovery behavior; later input edits do not recalculate materialized output.
- Add backend/Qt/persistence regressions, source/frozen smoke coverage and measured 5/20-million-row narrow and byte-wide workloads with independent complete-result oracles, RAM/disk and active cancellation evidence.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `csv-preview`: whole-document derived columns with bounded previews, disk-backed atomic history and cancellable background preparation.

## Impact

Adds derive backend/dialog modules, integrates existing schema publication and cloned disk history, and extends English usage/benchmark/roadmap documentation. No new dependency, release version, terminal client or public release is introduced. Public downloads remain v0.4.0.

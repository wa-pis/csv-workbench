## Why

Manage Columns already supports name search and visibility, but wide CSVs still require finding a header manually to navigate, inspect configured types, pin or reorder fields. Extend that workflow rather than adding a second column browser.

## What Changes

- Replace the item-per-column list with a virtual table of names, validation type/NULL policy, independent sort interpretation and pin state.
- Add Go to Column, including explicit Show and Go for hidden fields, with Enter and focus restoration.
- Add staged pin/visibility controls, Alt+Up/Down ordering, move buttons and atomic Show/Hide Matching controls.
- Apply accepted changes through shared layout behavior, preserving the current row, edits, filters, sorting and CSV schema; retain at least one visible field.
- Persist layout using existing session/recovery fields and reject stale dialog contexts.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `csv-preview`: searchable column management, navigation and staged layout operations.

## Impact

Desktop dialog, shared layout/navigation integration, unit/Qt tests and English documentation. No dependency, schema operation, persistent-format migration or public release change. Heavy projection refreshes remain asynchronous/cancellable; metadata search does not scan data.

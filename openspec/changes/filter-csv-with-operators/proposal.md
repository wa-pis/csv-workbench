## Why

Whole-file filtering currently offers substrings, exact cell comparisons and value lists. Number/date comparisons and ranges, literal starts/ends-with conditions and explicit NULL/empty tests require SQL. These predicates must process the same effective edited rows in every consumer and backend.

## What Changes

- Add explicit per-condition Text, Integer, Number, Date or Boolean interpretation, operators and validated operands in the column filter menu and Selection.
- Add text operators, exact numeric/date comparisons and inclusive ranges, boolean equality and explicit NULL/empty tests.
- Combine new conditions with legacy substring/exact rules under AND/OR; retain value lists as independent AND groups.
- Apply predicates to the complete table, unique/frequencies, choices, search, validation and export, including unloaded rows and unsaved edits.
- Persist conditions in sessions/workspaces/recovery, protect reload compatibility, test cancellation and measure resources at 5/20 million rows.

## Capabilities

### Modified Capabilities

- `csv-preview`: typed operator conditions, controls, durable settings and consumer/backend agreement.

## Impact

Selection metadata, shared SQL/Python predicates, required-column staging, controls, session/recovery parsing and reload checks change. Legacy filters retain their behavior. Sorting types and validation rules remain independent. Raw CSV values and format are unchanged. Save writes the whole edited document; export writes the current view.

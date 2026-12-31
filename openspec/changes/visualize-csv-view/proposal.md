# Visualize the current CSV view

## Why
The desktop can profile columns and calculate aggregates, but cannot draw the full filtered view. A bounded chart beside the table enables comparisons and distributions without exporting data or loading millions of Qt items.

## What Changes
- Add a modeless table/chart split with bar, line and histogram presentations and explicit axis/group/aggregate choices.
- Prepare full-view results in the shared background queue, including effective unsaved edits and unloaded rows, with cancellation and stale-result guards.
- Bound group/bin output and rendered labels; require explicit, labeled reduction for excessive cardinality.
- Show NULL, empty and invalid exclusions and calculation/rendering precision boundaries.
- Persist chart settings in sessions/recovery and map column references through existing schema identities.
- Export accepted current charts with scope and caveats to PNG without changing CSV values.

## Impact
Desktop Qt controls, bounded rendering, full-view aggregation, metadata/session/recovery/schema bindings, tests and packaging smoke. No new public release, scatter sampling, arbitrary expressions or changes to CSV data. Required delivery includes exact-SHA four-platform CI and original standalone artifact provenance.

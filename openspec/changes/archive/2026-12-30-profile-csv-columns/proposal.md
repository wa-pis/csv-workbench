# Exact whole-view column profiles

## Why

Validation, unique values and selection aggregates currently require separate actions. A column profile should explain the entire current CSV view without loading its values into the grid or allocating a Python object per distinct value. It must include unsaved edits and retain the distinction between NULL, empty strings and literal text.

## What changes

- Add a read-only, modeless Column Profile dock accessible from ordinary/pinned column headers and the current-column action.
- Report complete row, NULL, empty, non-NULL raw-distinct and validation-error counts, plus numeric/date ranges and numeric sum/average.
- Show at most 20 frequent raw values and 64 duplicate-preserving equal-frequency numeric/date bins. Explicitly truncate long labels and retain original character counts.
- Use the column's validation type and nullable rule independently of query sort types. Retain all filters, including value filters on the profiled column.
- Run extraction and disk-backed reductions through cancellable background work. Cache only bounded completed summaries by immutable source/filter/edit/type provenance; reject stale successes and errors.
- Keep exact numeric ordering for large integers and tiny exponents. Bound exact-sum arithmetic explicitly, show unavailable metrics with a reason beyond that budget and label rounded averages.

## Scope

This stage profiles editable CSV document views, including unloaded, inserted and deleted rows. SQL and Unique result tabs remain separate modes. Profiles are read-only, do not add history or change session/recovery schemas, and do not sample silently. Persisted validation rules remain the source of type settings. Public release packaging follows the remaining v0.3 stages.

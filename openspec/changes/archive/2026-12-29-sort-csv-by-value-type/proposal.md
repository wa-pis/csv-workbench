## Why

CSV fields remain text so that editing and saving preserve their exact representation. Text ordering places `10` before `2`, however, and cannot order dates or booleans by value. Large files need an explicit typed ordering over the complete edited view without loading all rows into the table or converting the source document.

## What Changes

- Add explicit Text, Integer, Number, Date and Boolean sorting modes per column in the header menu and primary Selection sort control.
- Apply the chosen types to all active sort keys over the whole filtered view, including unloaded rows, hidden keys, inserted/deleted rows and unsaved cell edits.
- Preserve raw values, use deterministic groups for valid, invalid, empty and NULL values, and retain source-row identity as the final tie-breaker.
- Keep sorting types separate from validation rules; persist them in sessions, workspace tabs and recovery and include them in query/cache identity.
- Reuse background preparation, cancellation and bounded result paging. Measure elapsed time, process peak RSS and observed temporary disk on 5/20-million-row narrow and wide inputs.

## Capabilities

### Modified Capabilities

- `csv-preview`: explicit typed whole-view sorting, its controls, persistence and resource/cancellation requirements.

## Impact

The selection model, shared DuckDB ordering expressions, wide-file disk-result preparation, header/Selection controls, session/recovery parsing, reload column compatibility and tests change. Source CSV files and format settings are unchanged. Existing sessions continue to use text sorting until a sorting type is explicitly chosen. No new dependency or release version is introduced.

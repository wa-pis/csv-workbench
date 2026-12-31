## Why

Large CSVs often contain numeric text, ISO dates and long notes that are hard to read in their stored form. The desktop currently shows the raw text uniformly. Add explicit per-column presentation settings while preserving the original values and the existing bounded table buffer.

## What Changes

- Add staged **Column Display Format…** commands in Edit and column-header menus, with a preview of one already loaded effective value.
- Offer Raw text, Integer, Number and Date presentation, 0–12 decimal places, optional comma grouping, four portable date patterns and bounded text wrapping.
- Keep raw editing, copy, search, filters, sorting, Save and export independent of presentation. Invalid values remain visible with an explanation; NULL and empty strings remain distinct.
- Retain settings through schema identity changes, sessions and crash recovery without making them data edits or query changes.
- Use fixed three-line wrapped rows and capped painted text rather than scanning data or sizing every cell.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `csv-preview`: non-coercing column presentation, bounded desktop rendering, staged configuration and identity-safe preferences.

## Impact

Touches the value-presentation helper, the Qt table/delegate/dialog, Selection metadata and session/recovery/schema bindings. No new runtime dependency or CSV format is introduced. The public v0.3.0 downloads remain unchanged. This stage does not implement locale-specific input parsing, arbitrary date patterns, charts, TUI or VoiceOver work.

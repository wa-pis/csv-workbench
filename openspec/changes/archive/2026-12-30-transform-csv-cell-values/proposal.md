## Why

Cleaning a large CSV currently requires individual edits or SQL. Desktop users need a reviewed operation on chosen columns or an existing full-view range that also reaches unloaded rows and preserves one-step Undo/Redo.

## What Changes

- Add explicit Unicode whitespace trimming, upper/lower case, literal prefix/suffix insertion/removal and separate empty-string/NULL conversions.
- Preview at most 100 changed cells, report the complete affected count and freeze original source identities before applying.
- Stage changes on disk and publish one atomic history operation through the existing background and disk-backed edit machinery.
- Add cancellation, revision/late-result protection, bounded previews and unit/Qt/resource verification over complete edited views.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `csv-preview`: reviewed whole-view/range transformations with atomic history and desktop lifecycle protection.

## Impact

Add a Qt-free transformation backend and a desktop review dialog; reuse identified preparation, virtual ranges, shared heavy workers and disk history. Existing CSV bytes change only on Save. Session/recovery schemas and table structure remain unchanged. No new dependencies, schema editing, TUI or VoiceOver work.

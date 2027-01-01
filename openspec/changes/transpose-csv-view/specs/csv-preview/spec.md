## ADDED Requirements

### Requirement: Navigate the complete CSV view transposed

The application SHALL provide a separate read-only Transpose View command for the entire current filtered/sorted CSV view, including unloaded rows and effective unsaved cell, row and schema edits. Fields SHALL appear vertically in visible display order and records horizontally with one-based current-view positions. The ordinary table's position, selection, query, edits and export settings SHALL remain unchanged. The existing bounded Transpose Selection command SHALL remain available.

#### Scenario: Inspect effective unloaded records

- **WHEN** a user opens Transpose View on a filtered, sorted and edited CSV
- **THEN** the complete effective selection is prepared in cancellable background work
- **AND** navigation reaches unloaded and last records with correct values, visible field order and current-view numbers
- **AND** NULL, empty text and truncated previews are distinguishable without changing source values

#### Scenario: Cross both window boundaries

- **WHEN** keyboard navigation or direct record/field navigation targets an unloaded transposed cell
- **THEN** a bounded window around the logical target is read asynchronously from the prepared snapshot
- **AND** repeated navigation does not reread the source CSV or create a model column for every logical record

### Requirement: Bound and refresh transposed view resources

The transposed viewer SHALL expose at most 32 records by 64 fields per window, cap retained cell previews at 4,096 Unicode characters and bound rendered labels, tooltips and Accessibility exposure. It SHALL own independent prepared storage and reject stale worker results. Effective document/view changes SHALL invalidate and refresh the viewer; external source changes SHALL require safe document reload. Closing or cancellation SHALL preserve the source and ordinary table and release owned resources after active workers finish.

#### Scenario: Inspect a very large or wide selection

- **WHEN** the logical view has millions of records or thousands of fields
- **THEN** only the requested field projection and bounded record window are retained for rendering
- **AND** record/field counts and Go to Row represent the complete logical view without 32-bit control truncation

#### Scenario: Refresh edits and reject late work

- **WHEN** edits, schema, filters, sorting or visible layout change while a viewer job is pending
- **THEN** the old request cannot publish into the new view and the accepted document revision is refreshed
- **AND** closing the viewer or cancelling a job does not delete storage an active reader still needs or affect unrelated tab operations

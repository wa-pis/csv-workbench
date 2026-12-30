## ADDED Requirements

### Requirement: Explicit Unicode and nullable cell transformations
The application SHALL provide Unicode whitespace trim, upper/lower case, case-sensitive literal prefix/suffix insertion or single removal, and separate empty-string-to-NULL and NULL-to-empty-string operations. Text operations SHALL preserve NULL and use the same Unicode semantics in every processing route without normalization or regex interpretation. Literal operations SHALL require nonempty valid UTF-8 text limited to 65,536 encoded bytes. Unchanged values SHALL remain unchanged and SHALL NOT create a history operation by themselves.

#### Scenario: Unicode case expansion and literal removal
- **WHEN** selected values contain Unicode whitespace, case-expanding characters and repeated literal prefixes
- **THEN** the chosen operation follows its declared Unicode behavior, removes at most one requested literal occurrence and preserves unrelated text and NULL values

#### Scenario: Convert empty separately from NULL
- **WHEN** a user selects empty-to-NULL or NULL-to-empty on cells containing NULL, empty and literal NULL text
- **THEN** only the explicitly requested category changes and an entirely unchanged result adds no Undo entry

### Requirement: Complete frozen transformation targets and preview
Transformation preview SHALL process chosen visible columns across the complete current effective CSV view or an explicit inclusive full-view range, including unloaded rows, filters, typed sorting and unsaved cell/structural edits. It SHALL freeze original source identities and source/document/edit revisions outside parser retries. It SHALL report the complete changed-cell count while displaying at most 100 changed cells with explicitly truncated bounded labels and original character lengths. Buffered selection SHALL NOT silently restrict or widen the declared target scope.

#### Scenario: Transform a filtered sort key beyond the buffer
- **WHEN** a transformation changes an edited/filter/sort column across a current view containing unloaded, inserted and deleted rows
- **THEN** exactly the original selected identities and requested columns are processed once, even if changed values would move or leave the view

#### Scenario: Preview a full virtual range with long values
- **WHEN** an explicit full-view range reaches unloaded rows and contains long Unicode values
- **THEN** preview reports every changed cell but retains at most 100 explicitly bounded records, and full values still determine staged changes

### Requirement: Atomic disk-backed transformation history
Prepared transformations SHALL stage changes on disk without Python state proportional to all target rows or changed cells. Applying a valid plan SHALL publish one transactional disk-backed Undo/Redo operation using its original immutable snapshot. Source/document or edit changes SHALL reject stale plans. Error/cancellation before publication SHALL preserve accepted data and history and clean owned temporary state, including when failed futures are retained. Save SHALL continue to write the whole document independently of the active filter; session/recovery schemas SHALL remain compatible.

#### Scenario: Apply and undo a complete transformation
- **WHEN** a reviewed transformation changes unloaded cells while a filter is active
- **THEN** one Undo restores all original values, one Redo restores all changes, and Save writes the whole CSV including filtered-out rows

#### Scenario: Cancel preparation or reject a stale plan
- **WHEN** actual staging/application is cancelled or the source/edit snapshot changes after preview
- **THEN** no partial history or data is accepted, owned scratch is removed and navigation or an explicit fresh retry remains possible

### Requirement: Revision-safe cancellable desktop transformation review
The desktop SHALL expose transformation review from Edit and ordinary/pinned CSV headers with explicit all-view column or full-range targets. Preview and application SHALL use shared background work with queued/active Stop, global cancellation, close and shutdown handling. Generation, option, source, edit, view/layout and target checks SHALL reject obsolete successes and errors. In-flight plan storage SHALL remain owned until its worker stops, and late results SHALL be disposed without affecting current documents or other tabs.

#### Scenario: Change targets while an older request finishes
- **WHEN** the user changes columns, scope, operation or view before an earlier preview or preparation completes
- **THEN** neither its result nor its late error replaces the current review or publishes edits

#### Scenario: Close during preparation and continue in another tab
- **WHEN** a transformation is queued/running and its dialog or tab closes
- **THEN** cancellation and deferred disposal clean owned state safely while other tabs and subsequent explicit transformations continue working

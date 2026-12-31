## ADDED Requirements

### Requirement: Non-coercing column display formats
The desktop SHALL offer explicit Raw, Integer, Number and Date presentation per column. Number presentation SHALL support 0–12 decimal places with exact round-half-even and optional comma grouping with a dot decimal separator. Dates SHALL accept strict ISO source values and four declared portable output patterns. NULL and empty strings SHALL remain distinct; invalid values SHALL retain raw text with a formatting explanation. Display settings SHALL NOT change stored values, raw editing, copy, search, filters, sorting, Save or export.

#### Scenario: Display a rounded numeric string
- **WHEN** a column containing `00012.345` is displayed with two decimal places
- **THEN** it displays `12.34`, while editing, copying and saving retain `00012.345`

#### Scenario: Display an invalid date
- **WHEN** Date presentation is selected for an invalid ISO date
- **THEN** the raw value remains visible with an explanation and is not converted to NULL

### Requirement: Staged column display configuration
Edit and column-header commands SHALL stage per-column formats with a preview of at most 256 characters from one already loaded effective cell. Apply SHALL publish validated settings atomically without a data query, model reset, dirty-state change or data Undo command. Cancel or stale document/source/Selection/edit/tab context SHALL leave accepted settings unchanged. Metadata-only changes SHALL repaint ordinary and pinned views even when their row height does not change.

#### Scenario: Cancel a staged format
- **WHEN** the user changes precision and wrapping in the dialog and chooses Cancel
- **THEN** the table, accepted preferences, patches and data history remain unchanged

#### Scenario: Reject a stale dialog
- **WHEN** the originating Selection object or document revision changes before Apply
- **THEN** the dialog cannot overwrite the accepted preferences of the changed context

### Requirement: Bounded wrapped cell presentation
Painted text SHALL be capped at 2,048 characters plus an ellipsis while raw data remains available to editing and data operations. A visible wrapped column SHALL use fixed uniform three-line row heights in ordinary and pinned views; compact single-line height SHALL apply otherwise. Geometry work SHALL inspect metadata and at most the 600 buffered row geometries, without scanning cell data or the CSV. Height changes SHALL preserve the viewport anchor, current-cell identity, selection, horizontal position and pin synchronization subject to scrollbar limits, and SHALL NOT trigger edge fetching. User row resizing SHALL be disabled to preserve uniform buffer navigation.

#### Scenario: Page through wrapped rows
- **WHEN** the user crosses a buffer boundary with a wrapped pinned column
- **THEN** the buffer remains bounded, paging uses the uniform row height and pinned rows stay vertically aligned

### Requirement: Identity-safe display preferences
Presentation rules SHALL remain metadata outside query identity. Schema rename SHALL retain them, duplication SHALL inherit an independent preference, and delete SHALL preview/remove the dependency. A new or same-name recreated field SHALL NOT inherit deleted preferences; schema Undo/Redo SHALL restore its Selection snapshots. Sessions SHALL bind nonempty preferences to the saved ordered schema, and recovery/current/history/reload bindings SHALL validate the corresponding logical column identities. Legacy documents without preferences SHALL use raw display. Format-only changes SHALL NOT create unsaved data or a separate automatic recovery journal.

#### Scenario: Rename and recover a formatted column
- **WHEN** a formatted column is renamed with unsaved edits and its checkpoint is restored
- **THEN** the preference follows the same stable field and schema Undo restores the previous name and preference

#### Scenario: Recreate a deleted field name
- **WHEN** a formatted field is deleted and a new field receives its old name
- **THEN** the new field has no inherited preference and reload cannot redirect that preference to the saved field

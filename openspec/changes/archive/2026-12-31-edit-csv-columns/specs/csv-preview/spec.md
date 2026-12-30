## ADDED Requirements

### Requirement: Stable editable document columns
The application SHALL add, rename, duplicate and delete actual document columns using immutable schema revisions and stable identities. Existing patches SHALL remain bound to the same field across all schema/history operations. New fields SHALL default to NULL. Invalid or case-insensitively duplicate names and deletion of the final field SHALL be rejected. Physical source schema mismatch SHALL fail without redirecting edits.

#### Scenario: Edit after removing an earlier field
- **WHEN** a field before an edited field is deleted, then the remaining field is edited
- **THEN** both patches remain bound to the intended stable field and Undo restores the removed field

### Requirement: Whole-document schema duplication and persistence
Duplication SHALL freeze current effective values for every document row, including unloaded and inserted rows, independently of filtering and visibility. Subsequent original-field edits SHALL NOT change the duplicate. Save / Save As SHALL write all effective document rows and columns; export SHALL remain view-specific. NULL and empty strings SHALL remain distinct. Headerless files SHALL remain headerless, with explicit disclosure that logical aliases are not persisted as headers.

#### Scenario: Duplicate and save a filtered file
- **WHEN** a field is duplicated with unloaded effective edits while a filter hides rows
- **THEN** Save writes the complete changed schema and document, and later original edits leave duplicated values unchanged

### Requirement: Schema dependency and history safety
Rename SHALL retain all named filters, sort keys, types and layouts by identity. Delete SHALL preview affected bindings and require explicit confirmation to remove them. SQL text SHALL remain unchanged. Each schema command SHALL be one Undo/Redo operation with atomic schema, patch and binding restoration.

#### Scenario: Delete a field used by filters
- **WHEN** the user cancels the dependency confirmation
- **THEN** schema, filters, edits and history remain unchanged

### Requirement: Recoverable cancellable column operations
Schema work and view preparation SHALL run in the background with cancellation and bounded batches. Only complete validated candidates SHALL publish; cancellation, failure or stale source/context SHALL retain accepted state. Recovery SHALL preserve current/saved/history schemas and read older schema-free checkpoints when row and column identities are unambiguous. An ambiguous legacy row mapping SHALL fail clearly while retaining the checkpoint, never redirecting edits. Sessions SHALL not silently bind unsaved or externally incompatible schemas to saved files.

#### Scenario: Cancel a schema refresh
- **WHEN** an in-progress schema operation or its resulting view refresh is cancelled
- **THEN** the accepted schema, cells and history remain usable and unpublished work is cleaned up

#### Scenario: Recover schema history after Save
- **WHEN** a schema edit is saved and another edit is checkpointed before a crash
- **THEN** recovery restores the complete effective document and Undo across the Save boundary retains original field identities

#### Scenario: Preserve an ambiguous legacy checkpoint
- **WHEN** an older checkpoint cannot distinguish whether a leading blank record in a single-column headerless file was counted as a NULL row
- **THEN** recovery explains the incompatible row mapping and retains the checkpoint without applying its patches

## MODIFIED Requirements

### Requirement: Disk backed edit history

The application SHALL store cell patches and Undo/Redo values on disk, with memory usage independent of the number of cells changed by a bulk replacement.

#### Scenario: Replace millions of cells

- **WHEN** a prepared replacement is applied to a large current selection
- **THEN** the plan SHALL be consumed in bounded batches and published atomically
- **AND** one Undo or Redo SHALL switch the complete operation without loading its cells into RAM
- **AND** filters, sorting, unique, search, Save and export SHALL include the disk backed patches

#### Scenario: Cancel or fail preparation

- **WHEN** preparation is cancelled or disk writing fails
- **THEN** the prior document and its history SHALL remain intact

#### Scenario: Recover disk backed edits

- **WHEN** a recovery checkpoint is written and reopened
- **THEN** patches and history SHALL be saved and restored without materializing all cell values in RAM
- **AND** legacy version 1 checkpoints SHALL remain readable when their row mapping is unambiguous
- **AND** an ambiguous legacy row mapping SHALL fail clearly while retaining the checkpoint, never redirecting edits

## MODIFIED Requirements

### Requirement: Replace text across the current CSV view

The application SHALL preview and apply literal case-insensitive replacement across all rows and visible columns of the current selection, including unloaded rows and unsaved edits. Preview readiness SHALL depend on completion of the current background task; cancellation, invalidation and a handled backend error SHALL preserve document edits and history.

#### Scenario: Preview and replace

- **WHEN** the user previews replacement of the first occurrence or all occurrences
- **THEN** the preview shows before/after values and counts without changing the document
- **AND** confirmation applies only the prepared snapshot, using the existing filter and sort order
- **AND** Undo reverts the complete replacement as one operation and Redo reapplies it

#### Scenario: Cancel or invalidate a preview

- **WHEN** preparation is cancelled, the replacement options change, or the source or document no longer matches the preview
- **THEN** stale changes SHALL NOT be applied and the original edits remain intact

#### Scenario: Literal replacement semantics

- **WHEN** text contains Unicode, multiple matches, newlines, or an empty replacement
- **THEN** matches use the existing search case rules, inserted text is not searched again, and unrelated or hidden cells remain unchanged

#### Scenario: Pending background preview

- **WHEN** the preview worker has started but has not completed
- **THEN** the application continues processing UI events, cancellation remains available and replacement confirmation stays disabled
- **AND** the document and history remain unchanged

#### Scenario: Late result after cancellation or invalidation

- **WHEN** the user stops a pending preview or changes replacement options before its worker finishes
- **THEN** a late result from that task SHALL NOT populate the active preview or enable confirmation for stale options
- **AND** a subsequent preview can complete and be used normally

#### Scenario: Preview backend error

- **WHEN** the current preview task returns a handled backend error
- **THEN** the dialog exposes an error state, keeps replacement confirmation disabled and preserves document edits and history
- **AND** the user can request another preview without reopening the document

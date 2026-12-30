## ADDED Requirements

### Requirement: Searchable column layout metadata
Manage Columns SHALL present all known source column names, including hidden fields, with visibility, configured validation type/NULL policy, independent sort interpretation and pin state. Unicode case-insensitive lookup SHALL use header/view metadata only and SHALL NOT read CSV values, submit data work or create a widget for each field. The list SHALL retain the existing macOS viewport accessibility bound rather than exposing every metadata row. Existing type rules SHALL remain unchanged.

#### Scenario: Inspect thousands of hidden and visible fields
- **WHEN** a wide file has Unicode names, configured types and hidden pinned columns
- **THEN** filtering the virtual list shows accurate metadata without scanning the CSV or fetching rows

### Requirement: Staged keyboard column layout changes
The manager SHALL stage visibility, pinning and order until Apply or Go; Cancel SHALL discard staging. Alt+Up/Down and move controls SHALL swap the current field with its neighboring search match while preserving unmatched positions. Bulk show/hide SHALL affect only matching fields and reject hiding the final visible field atomically with an explanation. Hidden pins SHALL remain remembered. Layout SHALL use existing session/recovery fields and SHALL NOT modify saved CSV schema or raw values.

#### Scenario: Reorder search matches and cancel
- **WHEN** the user moves matches and changes pins/visibility, then cancels
- **THEN** the accepted document layout, edits and history remain unchanged

#### Scenario: Hide every visible match
- **WHEN** a bulk or single visibility change would leave no visible field
- **THEN** the entire attempted change is rejected with an explanation

### Requirement: Context-safe column navigation and application
Enter or Go SHALL navigate to the selected matching column, with explicit Show and Go for hidden targets. Accepted layout SHALL preserve filters, sorting, effective edits and current result row, keeping the current column when possible or choosing a nearby visible field. Ordinary/pinned targets SHALL scroll into view and receive table focus. Projection refresh SHALL be asynchronous/cancellable with bounded target pages; lookup/pin-only navigation SHALL NOT rebuild queries. A stale owner/source/Selection or failed/cancelled refresh SHALL NOT overwrite accepted layout or edits.

#### Scenario: Reveal a hidden field deep in a sorted result
- **WHEN** the user activates Show and Go for a hidden field with unsaved edits beyond the first buffer
- **THEN** it becomes visible at the same effective row position, the target cell is shown and edits remain bound to original source identities

#### Scenario: Context changes or refresh fails
- **WHEN** the originating view is replaced or layout refresh is cancelled or fails
- **THEN** staged/partial results cannot overwrite accepted view, layout or history

## ADDED Requirements

### Requirement: Materialized whole-document derived columns
The desktop SHALL offer literal splitting, ordered field combination and bounded exact-decimal calculation into new document columns. Derivation SHALL process all effective rows, including filtered-out and unloaded rows and unsaved cell/row/schema edits, independently of view filters, sorting and projection. The preview SHALL state this scope. Outputs SHALL be materialized values; later input changes SHALL NOT silently recalculate them. Inputs and outputs SHALL retain stable schema identities within the frozen document revision.

#### Scenario: Derive from a hidden edited input
- **WHEN** an input is hidden and a matching edited row is outside the filtered table buffer
- **THEN** the complete document derivation includes that effective input and row and preserves the existing view bindings

### Requirement: Explicit recipe and error semantics
Split SHALL use a nonempty literal separator, retain the remainder in its last output, preserve empty parts and fill missing parts with NULL. Combine SHALL preserve source order and empty strings and propagate any NULL. Calculate SHALL accept only documented decimal references/literals/operators, perform bounded exact arithmetic and round division ties-to-even to the chosen scale. NULL references SHALL propagate NULL; invalid/empty numbers, division by zero and exceeded limits SHALL be counted as row errors. Any row error SHALL prevent the entire candidate from being applied. Actual output SHALL NOT be silently truncated.

#### Scenario: Reject an invalid unloaded calculation
- **WHEN** a numeric input beyond the preview window is empty or invalid
- **THEN** preview reports the complete error count and Apply remains unavailable without changing accepted schema or history

### Requirement: Bounded cancellable derivation preview
Preparation SHALL run through the shared background queue and scan the complete frozen effective document. Preview SHALL retain at most 100 displayed rows and clip displayed cell text with its full length marked while reporting complete row/output/error/NULL counts. Stop, global cancel, dialog close and shutdown SHALL cancel queued/active work and clean unpublished storage, including completed late Future results. Changed source/edit/schema/format/view contexts SHALL reject publication. Other tabs SHALL remain usable.

#### Scenario: Cancel after actual materialization begins
- **WHEN** preparation is cancelled after output work has started
- **THEN** the owned candidate is discarded, the accepted document remains unchanged and a fresh retry can complete

### Requirement: Atomic disk-backed derivation history
A successful Apply SHALL publish all new columns and values atomically as one disk-backed Undo/Redo operation after source/context validation and successful schema-view preparation. Cancellation, stale inputs or failed publication SHALL preserve the previous accepted document. Existing saved/history snapshots SHALL remain valid, and derived values/schema SHALL participate in whole-document Save, view export and crash recovery. Undo/Redo SHALL switch disk snapshots without loading all output cells into memory.

#### Scenario: Save with an active filter and undo the derivation
- **WHEN** a derivation is accepted while a filter is active and the document is saved and later undone
- **THEN** Save writes every effective document row and column, the one Undo step restores the prior schema/values, and Redo restores the materialized outputs

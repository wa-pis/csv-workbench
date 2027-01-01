## MODIFIED Requirements

### Requirement: Compare saved CSV files by key

The application SHALL compare all rows of two saved CSV/TSV snapshots using one to sixteen explicitly mapped key fields and show added, removed and changed records. Each complete key tuple SHALL be unique per file and each component SHALL be non-NULL and nonempty. Repeated individual components SHALL be allowed. Filters and unsaved table edits SHALL not affect this operation. Key and mapped-value equality SHALL use exact raw Unicode text without normalization or type coercion, preserving NULL versus empty text. Legacy single-key comparison SHALL remain supported.

#### Scenario: Compare compatible files

- **WHEN** saved files have a valid explicit key/value mapping, including differently named fields
- **THEN** exact tuple identities and null-safe mapped-value comparisons identify every differing record
- **AND** the read-only result shows counts, keys and before/after values in bounded asynchronously loaded pages ordered componentwise by raw key text

#### Scenario: Reject ambiguous keys or incompatible schemas

- **WHEN** either file contains duplicate complete keys, NULL/empty key components, unknown or reused bindings, or unaccounted source fields
- **THEN** comparison reports the problem instead of producing ambiguous or silently partial matches
- **AND** explicit ignored fields may differ without creating a difference

#### Scenario: Cancel comparison

- **WHEN** the user cancels preparation or closes a result with pending work
- **THEN** owned work is cancelled without modifying either source or publishing partial results
- **AND** temporary resources are released after active workers finish, including late retained Futures

## ADDED Requirements

### Requirement: Configure and inspect mapped saved CSV differences

The desktop application SHALL discover saved schemas in the background and require an explicit one-to-one role for every field: ordered key mapping, ordered value mapping or ignore. The configuration SHALL state saved-only scope and raw equality. The result SHALL distinguish changed cells, expose complete difference counts and support previous/next navigation through unloaded differences without exposing an unbounded table or Accessibility tree. A stale or inactive configuration/result SHALL not replace a newer document context.

#### Scenario: Rename and ignore fields

- **WHEN** a user maps two differently named key fields and a renamed value field and explicitly ignores other fields
- **THEN** all saved records are compared using those bindings and only mapped values determine Changed status
- **AND** filters, validation/display types and unsaved edits do not change the result

#### Scenario: Navigate a result beyond the first page

- **WHEN** differences exceed the displayed page
- **THEN** previous/next navigation loads bounded pages and reaches the last difference with correct counts and before/after values

### Requirement: Export the complete prepared CSV difference snapshot

The application SHALL export every row of a prepared comparison in accepted key order, including unloaded rows, using configurable CSV/TSV output settings. Export SHALL read the prepared snapshot rather than rereading source files. It SHALL preserve NULL versus empty text, protect source files and their aliases and private result storage, and publish atomically only after successful cancellable writing. Errors or cancellation SHALL leave an existing destination unchanged. Viewer shutdown SHALL not delete storage that an active export still reads.

#### Scenario: Export unloaded differences

- **WHEN** a user exports a prepared result larger than the visible page using a chosen delimiter, encoding, quote and header setting
- **THEN** every difference is exported with its status, keys and paired values in the accepted order
- **AND** later input-file changes do not change the prepared snapshot

#### Scenario: Cancel or reject an export

- **WHEN** export is cancelled, fails or targets a source alias or private prepared storage
- **THEN** sources and any existing destination remain intact and owned partial output is removed

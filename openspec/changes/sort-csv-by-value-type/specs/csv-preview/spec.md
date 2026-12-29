## ADDED Requirements

### Requirement: Explicit value types for whole-view sorting
The application SHALL allow each column to use text, integer, number, date or boolean sorting independently of validation rules. Text SHALL remain the default. The chosen types SHALL affect every active sort key over the entire current filtered view, including unloaded rows, effective unsaved edits, appended rows and deleted-row exclusion. Sorting SHALL preserve raw cell values and use stable source-row identity as the final tie-breaker.

#### Scenario: Sort edited values outside the loaded buffer
- **WHEN** a numeric key is changed in an unloaded row, a new matching row is appended and another row is deleted while a filter is active
- **THEN** numeric sorting of the full view includes the effective edit and appended row, excludes the deleted/nonmatching rows and returns correctly ordered pages and complete export
- **AND** Save continues to write all effective rows in source order without converting raw strings or leading zeros

#### Scenario: Precision and equal values
- **WHEN** integer values exceed floating-point precision or 38 digits, or number values have differing exact decimal/exponent magnitudes
- **THEN** sorting compares their exact numeric values without rounding distinct values into ties
- **AND** equivalent numeric representations retain source identity order unless a subsequent sort key distinguishes them

#### Scenario: Typed groups and strict syntax
- **WHEN** a non-text key contains valid values, invalid nonempty text, empty strings and NULL
- **THEN** valid values come first in the requested direction, followed by invalid raw text in ascending Unicode order, empty strings and NULL in both directions
- **AND** integer/number syntax is strict, date values are real YYYY-MM-DD dates in years 0001–9999, booleans are case-insensitive true/false and whitespace is not implicitly trimmed

#### Scenario: Multiple keys and backend agreement
- **WHEN** a view uses several typed/text keys, including hidden or pinned columns, on a narrow or very wide CSV
- **THEN** every key uses the same ordering/group semantics and source identity resolves final ties in both backends
- **AND** changing validation metadata alone does not reinterpret or invalidate the query

### Requirement: Typed sorting controls and durable settings
The application SHALL expose an exclusive Sort Values As choice in the column header context menu and a primary sorting-type choice in Selection. Active type changes SHALL rebuild the view in the background using effective edits; inactive choices SHALL be remembered without starting sorting. Existing arrow cycles and Alt/Option multi-key sorting SHALL remain available. Sorting types SHALL participate in query/cache identity and persist in sessions, workspaces and crash recovery separately from validation metadata.

#### Scenario: Choose a type before sorting
- **WHEN** the user chooses Integer on an unsorted column and then clicks its sort arrow
- **THEN** the preference is retained without an initial data operation and the arrow starts ascending integer sorting across the full view
- **AND** changing the active type cancels/replaces stale work through the existing background view mechanism

#### Scenario: Restore compatible and legacy documents
- **WHEN** a session, workspace or recovery entry is restored
- **THEN** explicit per-column sort types round-trip and missing type settings in older documents default to text
- **AND** malformed settings or references to removed columns fail clearly without losing accepted data or edits

### Requirement: Bounded cancellable typed sorting
Typed sorting SHALL retain bounded table paging, disk-backed result preparation and the existing DuckDB memory budget. Active work SHALL be cancellable without changing source files or accepting stale results, and rejected temporary results SHALL be cleaned. Verification SHALL report operation time, process peak RSS and observed temporary disk independently on narrow and wide 5- and 20-million-row inputs with edits and filtering.

#### Scenario: Cancel active typed preparation
- **WHEN** typed result preparation or sorting is cancelled while work is active
- **THEN** the previous accepted view and edits remain usable, the source is unchanged and operation-owned temporary results are cleaned
- **AND** another operation can complete afterwards

#### Scenario: Reproduce resource measurements
- **WHEN** the large-file benchmark is run
- **THEN** it records input schemas, engine versions, the temporary-disk sampling interval, isolated-process time/RSS/disk results and the phase of cancellation
- **AND** complete sorted output is independently checked rather than validating only the loaded page

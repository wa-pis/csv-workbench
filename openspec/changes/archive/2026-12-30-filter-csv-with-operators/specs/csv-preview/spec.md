## ADDED Requirements

### Requirement: Explicit whole-view filter operators
The application SHALL support explicit Text, Integer, Number, Date and Boolean condition types independently of validation and sorting metadata. Text SHALL support contains, not-contains, starts-with, ends-with, equality and inequality. Integer, Number and Date SHALL additionally support ordered comparisons and inclusive ranges. Boolean SHALL support equality and inequality. Every type SHALL support NULL, not-NULL, empty and not-empty predicates. Conditions SHALL evaluate all effective rows, including unloaded rows and unsaved cell/row edits, before sorting and projection, without changing raw values.

#### Scenario: Exact typed comparisons
- **WHEN** a user applies a valid typed condition to values beyond floating-point precision, adjacent decimals, finite underflow exponents or valid calendar dates
- **THEN** the application compares their exact represented values consistently in narrow and wide paths, excludes invalid/empty values from ordinary typed comparisons, and retains the original strings

#### Scenario: Distinct NULL and empty predicates
- **WHEN** a column contains NULL, an empty string and the literal text NULL
- **THEN** is-NULL matches only NULL, is-empty matches only the empty string, is-not-empty excludes NULL and the empty string, and ordinary comparisons including inequality exclude NULL

#### Scenario: Literal Unicode text conditions
- **WHEN** contains, not-contains, starts-with or ends-with conditions contain Unicode, percent, underscore, quotes or backslashes
- **THEN** both backends use the existing simple Unicode lowercase behavior and literal matching, while text equality remains case sensitive and whitespace is preserved

### Requirement: Operator composition and current-view agreement
Operator conditions SHALL join legacy substring and exact conditions in the existing AND/OR group. Value-list constraints SHALL remain independent AND groups. Table pages, unique/frequencies, value choices, find, validation, aggregates and export SHALL use the same effective rows. Hidden predicate columns SHALL remain available to query staging. Save SHALL continue writing the whole effective document in source order independently of its filters.

#### Scenario: Combined conditions and values
- **WHEN** a user combines typed operator conditions with legacy conditions in OR mode and a selected-value list
- **THEN** the application evaluates the OR group before ANDing the value-list constraint, and table, unique and exported results agree over the entire edited selection

#### Scenario: Choices retain typed predicates
- **WHEN** a user opens value choices for a column that has both a value-list constraint and an operator condition
- **THEN** the choices ignore only that column's value list and retain all operator conditions, including the condition on that column

#### Scenario: Legacy inequality remains compatible
- **WHEN** an older session contains an existing NULL-safe exact inequality and no operator metadata
- **THEN** the application preserves its established NULL-safe behavior and does not reinterpret it as a new typed inequality

### Requirement: Safe operator controls and durable settings
The column header menu and Selection dialog SHALL provide operator conditions with a type and appropriate zero, one or two operands. Invalid typed operands, reversed ranges and malformed metadata SHALL be rejected before accepting a new view. Sessions, workspace tabs and recovery SHALL preserve validated conditions; older documents without them SHALL default to none. Reload SHALL validate referenced columns before replacing the accepted snapshot. Clearing a column SHALL remove only that column's conditions, and reset SHALL retain existing pin/type preferences.

#### Scenario: Invalid range leaves accepted state intact
- **WHEN** a user submits invalid numeric/date input or a range whose lower bound exceeds its upper bound
- **THEN** the dialog remains open with an explanation and the accepted table, unsaved edits and Undo history remain unchanged

#### Scenario: Restore or reload operator conditions
- **WHEN** a session or recovery snapshot is restored, or its source is safely reloaded
- **THEN** the conditions retain their explicit types and operands, and incompatible or corrupt settings fail clearly without replacing the accepted document

### Requirement: Bounded cancellable operator preparation
Operator preparation SHALL retain the bounded table buffer, background queue, engine memory budget, active cancellation and stale-result rejection. A cancelled or failed preparation SHALL retain the accepted view and edits and clean rejected temporary data. Verification SHALL include independent full-result checks and elapsed time, total-process peak RSS and sampled temporary-disk measurements on edited narrow and wide CSVs of 5 and 20 million rows.

#### Scenario: Cancel filtering and sorting
- **WHEN** a user cancels a running filtered sort or frequency operation
- **THEN** no late result replaces the accepted view, temporary files are removed, and the document remains usable for navigation, retry and edits

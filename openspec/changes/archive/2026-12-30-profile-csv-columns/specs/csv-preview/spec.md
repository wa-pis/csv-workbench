## ADDED Requirements

### Requirement: Exact whole-view column profile
The application SHALL profile the complete effective current CSV selection, including unloaded rows, unsaved cell and structural edits, all active predicates and filters on the profiled column. It SHALL report exact total, NULL, empty, non-NULL raw-distinct and validation-error counts using the column's explicit validation type/nullable setting. Raw equality SHALL preserve Unicode, NULL, empty and literal NULL distinctions, with overlapping validation-error counts explained.

#### Scenario: Profile keeps its own value filter and unloaded edits
- **WHEN** a filtered column has edits beyond the table buffer, inserted rows and deleted rows
- **THEN** its profile counts exactly the effective selected rows without removing that column's filter or changing the document

#### Scenario: Nonnullable typed empty and NULL values
- **WHEN** a nonnullable numeric column contains NULL, an empty string, literal NULL and valid numbers
- **THEN** NULL and empty counts remain distinct, validation errors include the corresponding invalid values, and numeric statistics include only valid non-NULL values

### Requirement: Bounded exact profile distributions
Profile frequency state SHALL remain disk-backed and SHALL NOT allocate Python or Qt objects proportional to all distinct values. Completed summaries SHALL contain at most 20 frequent raw values and 64 numeric/date histogram bins, with explicitly truncated bounded labels. Frequencies SHALL use deterministic raw ordering for ties. Typed equal-frequency bins SHALL merge equivalent values and never split a repeated value between bins.

#### Scenario: Many unique values with equivalent numeric spellings
- **WHEN** a complete high-cardinality column includes raw spellings 1, +01 and 1.0
- **THEN** raw distinct/frequency statistics preserve their differences, the valid numeric histogram groups equal values together, and the returned profile remains bounded

#### Scenario: Long values in a completed profile
- **WHEN** frequent values or exact extrema have representations exceeding the display-label bound
- **THEN** full values still determine equality and ordering while labels explicitly report truncation and original character length

### Requirement: Explicit column profile precision
Numeric profile comparisons and extrema SHALL preserve exact valid decimal/integer values, including nonzero underflow values and arbitrary-length integer or exponent spellings. Exact sum SHALL have a documented order-independent 16,384-digit span/carry budget; exceeding it SHALL yield an unavailable metric with a reason while other statistics continue. Average SHALL declare exact, rounded, unavailable or empty status, with rounded values limited to 38 significant digits using half-even rounding. Empty populations SHALL differ from a zero sum.

#### Scenario: Tiny nonzero values and a repeating average
- **WHEN** valid numbers include values below binary floating-point range and an average requiring rounding
- **THEN** extrema and sums do not silently turn those values into zero and the average explicitly identifies its rounding

#### Scenario: Input span exceeds exact arithmetic budget
- **WHEN** the exact coefficient span/carry budget is exceeded, regardless of row order or cancelling terms
- **THEN** sum and average are unavailable with an explicit reason while exact counts, raw frequencies, extrema and bounded bins still complete

### Requirement: Cancellable revision-safe desktop profiles
Column profiles SHALL open from ordinary/pinned CSV headers or the current-column action and run through shared cancellable background work. Completed-summary caches SHALL be bounded by entries and text size and include source, predicate, immutable edit-store/version, column and validation-rule provenance. Source changes, edits, filters, rule changes and document lifecycle SHALL reject obsolete successes and errors. Cancellation SHALL clean owned temporary state, preserve the document/history and allow continued navigation/retry; profiles SHALL NOT require session/recovery schema changes.

#### Scenario: Stop an active profile and continue working
- **WHEN** the user stops a profile during real scanning or grouping
- **THEN** no partial profile is accepted, temporary data is cleaned, other tabs/navigation continue and an explicit retry succeeds

#### Scenario: Divergent edits or a late error
- **WHEN** Undo followed by a new edit, a filter/type change or closing the profile makes an earlier request obsolete
- **THEN** neither its cached result nor its late error can replace the current profile, even if history positions coincide

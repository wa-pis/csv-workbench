## ADDED Requirements

### Requirement: Shared configurable whole-view search
Find, cell highlighting and replacement SHALL share immutable search options for literal or RE2 matching, case sensitivity, whole words and a nonempty subset of visible columns. Case-insensitive literal matching SHALL remain the default with the established simple Unicode lowercase behavior. Whole words SHALL use Unicode letter/mark/number and underscore neighbours. NULL SHALL never match. Navigation SHALL cover effective unloaded/edited rows and cached SQL display values in current view order, returning real model column indices.

#### Scenario: Scoped search across edited rows
- **WHEN** a user selects visible search columns and enables case or whole-word matching
- **THEN** navigation, highlights and replacement agree across every effective matching cell, including unloaded edits, and preserve unrelated filters, sorting and raw values

#### Scenario: Reject unavailable columns
- **WHEN** an explicit search scope is empty or references hidden or missing columns
- **THEN** the operation reports a clear error before scanning or changing data

#### Scenario: Ambiguous SQL column names
- **WHEN** an explicit search scope names a duplicated SQL-result header
- **THEN** the operation rejects the ambiguous scope with unique-alias guidance while default all-visible search still visits every real column

### Requirement: Bounded isolated RE2 execution
The application SHALL declare RE2 syntax and capture replacement rules, preserve macOS 14 compatibility and confine regex compilation/matching to a Qt-free spawned service with bounded memory, IPC, inputs, matches and output. Startup, compilation and batches SHALL have external watchdogs and cancellation polling. Cancellation, timeout or invalid input SHALL terminate and reap owned workers without publishing partial results. Regex SHALL never execute in GUI model data callbacks.

#### Scenario: Unsupported or pathological expression
- **WHEN** compilation fails, an engine/resource limit is exceeded or a deadline expires
- **THEN** the accepted document and history remain intact, owned processes/scratch are cleaned and retry remains available

#### Scenario: Zero-width matching remains finite
- **WHEN** RE2 produces a zero-width match
- **THEN** the shared iterator advances one Unicode code point, emits the final boundary at most once, highlights the matching cell and never visits NULL as a match

### Requirement: Capture replacement with atomic history
Regex replacement SHALL support validated numbered/named capture references and literal backslashes while literal replacement SHALL preserve replacement text verbatim. Preview SHALL retain at most 100 changed cells while counting the whole effective view. Replace One SHALL change the first occurrence in the first matching cell; Replace All SHALL freeze original source/view/edit/options identity and publish one complete disk-backed Undo/Redo operation. Cancellation, errors or stale state SHALL leave data unchanged.

#### Scenario: Replacement changes its own filter membership
- **WHEN** a replacement changes a predicate column or sorting key
- **THEN** every target comes from the original frozen view, and one Undo restores all affected cells with Save retaining whole-document semantics

#### Scenario: Invalid capture or late result
- **WHEN** a capture reference is invalid or a prepared result no longer matches the document revision and search options
- **THEN** no partial replacement or stale preview is accepted

### Requirement: Background bounded search highlighting
Each document SHALL retain transient search options independently of other tabs. Highlight preparation SHALL use bounded viewport/pinned-cell snapshots in background work, and option, source, view, edit, scroll or Find-close changes SHALL cancel or invalidate prior requests. Older session/recovery formats SHALL remain compatible.

#### Scenario: Scroll or switch options during highlighting
- **WHEN** a highlight request completes after its snapshot is invalidated
- **THEN** its flags are discarded and model callbacks only read the current accepted cache without running regex

#### Scenario: Cancel automatic highlighting
- **WHEN** highlighting is the only pending or active search work
- **THEN** Stop and the applicable global Cancel action remain available and cancel that work without automatically restarting it

#### Scenario: Obsolete navigation error
- **WHEN** a Find request fails after its search options or generation have changed
- **THEN** its error does not overwrite the current search status or navigate the table

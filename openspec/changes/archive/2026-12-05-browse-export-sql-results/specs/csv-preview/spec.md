## ADDED Requirements

### Requirement: Browse immutable full SQL results

The application SHALL execute one read-only SELECT over the saved CSV and retain its complete ordered result on disk, preserving SQL types, NULL, empty text, Unicode, user LIMIT and OFFSET. A separate result tab SHALL load bounded pages smoothly without repeating the source query or modifying the CSV. Closing a tab SHALL cancel its jobs, reject late results and release temporary storage after active readers finish. Existing CSV sessions SHALL preserve their file-only semantics.

#### Scenario: Browse beyond the preview cap

- **WHEN** a query returns more than 200 rows and the user scrolls past the initially loaded rows
- **THEN** the tab loads further rows of the same immutable result with a bounded GUI buffer

### Requirement: Search and export the complete SQL result

The application SHALL provide cancellable background literal case-insensitive search and CSV, JSON and Markdown export over all SQL result rows, including unloaded rows. Export SHALL preserve row/column order, reject the source CSV as a destination and publish atomically; cancellation SHALL preserve an existing destination. The source sandbox, DuckDB budget and bounded wide-sort path SHALL remain enforced.

#### Scenario: Cancel export or search

- **WHEN** the user cancels an active search or full-result export
- **THEN** the tab remains usable, no stale match is applied and an existing destination is unchanged

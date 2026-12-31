## ADDED Requirements

### Requirement: Bounded full-view CSV charts
The desktop SHALL offer bar, line and typed histogram charts beside the table. Preparation SHALL include every effective row of the current filtered CSV view, including unloaded rows and unsaved cell/row/schema changes, independent of visible columns and table buffer. Charting SHALL NOT modify source values or data history. Axis/group/aggregate choices and NULL, empty and invalid exclusions SHALL be explicit. Exact calculation and approximate plotting/reduced output SHALL be distinguished.

#### Scenario: Chart an edited unloaded row
- **WHEN** a filtered view includes an edited row outside the table buffer
- **THEN** the complete chart calculation includes the effective edited values and excludes filtered-out rows

### Requirement: Explicit chart output bounds
Chart output SHALL contain at most 1,000 groups and at most 64 histogram bins, with bounded rendered labels and no graphical object per CSV row. Excessive cardinality SHALL require an explicit coarser choice or labeled top-group reduction; an incomplete result SHALL NOT be described as a complete distribution. Numeric/date histograms SHALL preserve full valid-row counts and identify excluded values.

#### Scenario: Reject implicit category truncation
- **WHEN** a complete group chart exceeds supported cardinality and reduction was not selected
- **THEN** preparation reports an actionable error and publishes no silently truncated chart

### Requirement: Cancellable revision-safe chart preparation
Chart preparation SHALL run in the shared background scheduler with a frozen document/source/format/filter/edit/settings context. Stop, close, global cancellation and shutdown SHALL cancel or detach work and clean unpublished temporary resources. Changed or obsolete contexts SHALL NOT publish or export results. Other document tabs SHALL remain usable.

#### Scenario: Edit while chart work finishes
- **WHEN** a pending chart's document edits or filter settings change before completion
- **THEN** its late result is discarded and the chart requests a refresh

### Requirement: Persistent chart settings and PNG export
Validated chart settings SHALL persist with sessions and recovery, map through existing stable column identities and default safely for legacy documents. Rename SHALL retain bindings; deletion SHALL preview/remove dependencies, and same-name recreation SHALL NOT inherit them. PNG export SHALL write only an accepted current bounded chart, including scope, exclusions and reduction/precision notes, without changing CSV data. A failed export SHALL preserve an existing destination.

#### Scenario: Restore a chart configuration
- **WHEN** a compatible saved workspace is restored
- **THEN** each document retains its own chart choices without an unsolicited scan

#### Scenario: Export a reduced chart
- **WHEN** a user explicitly exports an accepted top-group chart
- **THEN** the PNG identifies the reduction and full-view exclusions as well as chart values

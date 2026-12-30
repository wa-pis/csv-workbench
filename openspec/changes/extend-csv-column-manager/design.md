## Context

Selection stores visible_columns, column_order, pinned_columns, validation rules and sort types. Header pinning is view metadata; projection/reordering uses asynchronous load_view. Pins display as a left prefix in configured order and do not change export order. Source-indexed disk edits and Save remain independent of layout.

## Goals / Non-Goals

Extend Manage Columns with metadata, navigation, keyboard order and bulk visibility. Preserve filters, sorting, source identities, edits and history. Do not edit schema/type rules, infer types, scan values while searching, change stored data or add persistent formats. Display configured validation and sorting types separately.

## Decisions

### Virtual metadata table and staging

Use QAbstractTableModel and a name-filter proxy rather than a widget/item per cell, with the existing AccessibleTableView viewport bound on macOS instead of exposing every metadata row through Cocoa. Rows are source names in configured order, including hidden fields; show visibility, validation type/NULL policy, sort type and pin state. Search uses Unicode casefolding. Opening, filtering and staging use known header/Selection metadata only. Apply accepts one combined layout; Cancel discards staging. Hidden pins remain remembered. Pins stay a left-prefix presentation rule; configured order also controls projection/export order.

### Keyboard and bulk semantics

Alt+Up/Down (Option on macOS) and move buttons swap the current field with the preceding/following matching field. Unmatched fields retain their full-list positions. Selection follows the same name after movement/filtering. Show/Hide Matching affects only matches. Hiding the final visible field, singly or in bulk, is rejected atomically with an inline explanation. Enter/Go targets the selected matching row; a hidden target explicitly offers Show and Go and is revealed only upon activation. Escape cancels. No search match disables navigation/reorder/bulk controls.

### Shared layout application and navigation

Share header/manager helpers. Pin-only and navigation-only actions do not rebuild queries. Projection/order changes use asynchronous cancellable loading, carrying current buffer offset/result row position/target name into bounded target paging. Pure layout cannot change result row ordering, so avoid a separate full-view identity scan. Keep current column if still visible; otherwise choose a nearby remaining field. Go scrolls the target into view in the ordinary/pinned grid and restores table focus. Empty results accept layout without inventing a row.

Recheck originating owner/source/immutable Selection context and existing availability after the modal dialog returns; do not overwrite newer filters/types/layouts. Preserve revision guards and cancellation cleanup. Error/cancellation retains accepted layout, row and edits; success uses existing session/recovery fields.

## Risks / Trade-offs

- Selection equality ignores pin/type metadata; detect layout changes explicitly and avoid no-op or pin-only query rebuilds.
- Projection refresh may prepare a full sorted result under existing backend rules, outside the GUI. Searching/staging never submits this work.
- Preserve viewport row position during asynchronous handoff, including a scrolled buffer and open record panel; suppress edge-triggered loads during restoration.
- Thousands of metadata rows must not create thousands of child controls or read source-cell values.

## Validation

Unit/Qt tests cover Unicode, known/default/independent types, hidden pins, filtered reordering, atomic last-visible protection, staged cancellation, Enter/Show and Go, empty matches/results and thousands of names without source reads/jobs. Integration tests cover current row/column and edits under sorted/filtered projection changes, ordinary/pinned navigation/focus, cancellation/error/stale contexts, tabs, session/recovery and source-order Save. Run relevant/full suites, Ruff, source smoke and strict OpenSpec. Commit/push and verify exact-SHA four-platform CI before archive/closure. Keep offscreen/native/frozen/manual acceptance distinct; no unrelated 20-million-row benchmark is required.

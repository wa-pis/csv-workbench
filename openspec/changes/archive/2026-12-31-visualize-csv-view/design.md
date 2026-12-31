# Design

## Context and scope
Use editable query/filter/schema primitives and the shared heavy-operation scheduler. A per-document modeless dock splits the chart beside the bounded table. Bar/line views aggregate groups rather than representing individual source rows. Histograms reuse full-column typed distributions.

## Settings and identities
ChartSettings declares kind, x, optional y, aggregate, x_type and reduction. Selection stores its validated canonical tuple with compare=False; legacy absence disables saved settings. It cannot change raw editing, copy, query identity, sorting, Save or CSV export. Sessions bind references to the ordered saved schema; recovery/history and reload use existing logical/stable schema mappings. Rename follows identities; deletion removes the dependency explicitly and same-name recreation starts clean. Restoring settings never initiates an unsolicited scan.

## Full-view preparation
Freeze source/document revisions, format, effective edit/schema generation and filters. Prepare the complete effective view, ignoring visible-column projection and source sorting where aggregation makes them irrelevant. NULL, empty and invalid typed values have explicit counters. Counts are exact; numeric aggregates and plotted coordinates declare any DOUBLE approximation. Return immutable bounded results without temporary owners. Use spillable/disk-backed paths and a wide-schema projection fallback, without a Python container per source row. Enforce at most 1,000 groups and 64 histogram bins. Default excessive cardinality returns an actionable error; explicit top-group reduction reports omitted groups/rows. Numeric/date histograms reuse the existing equal-frequency distribution.

## UI and lifecycle
Use Qt Essentials QPainter for bounded charts, avoiding another chart runtime. Controls choose kind, axes/types, aggregate and reduction. Start submits to the shared queue; Stop/close/global cancellation detach requests and discard late results. Recheck document, source, settings, filter and edits before publication or export. Edits/schema/reload/filter changes invalidate results; other tabs stay usable. Export writes a bounded QImage with title, scope, exclusions and reduction/precision notes and publishes PNG atomically, preserving an existing destination on failure.

## Verification
Unit tests cover strict settings, full-view aggregation/histograms, NULL/empty/invalid/Unicode, effective edits/schema, cardinality, narrow/wide parity, cancellation/cleanup and changed sources. Qt tests cover real painter/PNG output, scheduling/stale/cancel/shutdown, tab independence and unchanged raw values. Fresh-worker 5/20-million-row narrow and byte-wide measurements record time, peak process RSS and sampled temporary disk with independent complete-result oracles; thousands-column and actual-work cancellation cases are separate. Backend/offscreen checks are not native/manual acceptance. Required exact implementation-SHA four-platform CI precedes archive.

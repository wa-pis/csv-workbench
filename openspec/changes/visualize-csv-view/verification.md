# Whole-view chart verification

## Accepted behavior and limits

Edit/header commands open a per-document modeless chart dock beside the table. Opening/restoring controls does not start a scan: Calculate explicitly submits through the shared background scheduler. Bar/line modes offer Count, Sum, Average, Min and Max, group/X interpretation and numeric Y selection. Charts use all filtered effective CSV rows, including hidden/unloaded columns and unsaved cell/row/schema changes, rather than table-buffer data. Raw source values, CSV Save/export, edit history and dirty state are unchanged.

Distinct raw X strings remain separate groups; interpretation validates/orders them. Line X positions are equally spaced ordered categories, not proportional numeric/date distances. NULL/empty/invalid X exclusions are disjoint; Y exclusions count only valid-X rows. Counts and their value text are exact; numeric aggregates explicitly use approximate DOUBLE and reject nonfinite results. Floating-point graph coordinates are renderings, not exact numeric exports.

A complete group result is capped at 1,000 groups. Excessive cardinality fails by default; explicit top-group reduction keeps the top 1,000 by included-row frequency and reports omitted groups/rows. Histograms reuse complete typed profiles: at most 64 equal-frequency bins retain all valid-row counts and keep typed duplicate groups together. They are not equal-width numeric density plots. Long labels are explicit bounded previews; the canvas draws at most ten axis labels and offers bounded point-value tooltips.

Narrow preparation materializes only required projected values through the existing 512 MiB DuckDB connection budget; wide schemas project effective rows into row/byte-bounded Parquet batches before grouping. Returned immutable results own no scratch resources. Whole-process memory is not capped at the engine budget. Source/document revisions and edit generations are frozen and rechecked. Stop/close/global cancellation detach requests; obsolete filter/settings/source/schema/edit results cannot publish or export. Other tabs remain usable.

Validated canonical chart settings are compare=False Selection metadata, with legacy absence disabled. Sessions require ordered saved-schema binding; recovery/current/history and explicit reload retain logical/stable field bindings. Rename retains axes; duplicate keeps original bindings; deleting an axis previews/removes the dependency and disables the chart. Same-name recreation cannot inherit it. Schema/new-file changes refresh open controls without scanning or overwriting same-context staged choices. Settings alone do not create unsaved data or an automatic recovery journal.

PNG export paints a bounded QImage using Qt Essentials, without QtCharts or new dependencies. It includes scope, exclusions, reduction and precision notes. Caption fit is calculated; insufficient custom sizes fail before writing. QSaveFile publishes atomically, and failures preserve an existing destination. The accepted context is checked again after the native file dialog; current/other document sources, snapshots, active destinations and resolved/samefile aliases are protected.

## Local verification

Python 3.12.13, PySide6 6.12.1, macOS Apple Silicon; Qt checks use the offscreen platform. The feature adds 152 cases: 53 backend, 64 settings/persistence/identity and 35 Qt/controller/PNG tests. The backend includes four real native-Parquet failure/cancellation cleanup/retry regressions: public chart preparation normalizes Polars errors and preserves cancellation precedence.

The latest full local run passed 2,609 tests with one existing native Cocoa Accessibility environment failure in 74.83 seconds. The failure is SIGABRT (-6), Cannot create window: no screens available, with pasteboard/XPC errors. Three subsequent PNG path/alias regressions passed in 0.77 seconds; they protect unrelated missing paths and SQL pending-write aliases. This is not native acceptance; required CI gates remain unchanged. Source --smoke-test passed with a new full-view edited aggregate, exclusions, histogram and real PNG export. The final combined feature run passed all 152 cases in 2.59 seconds. Ruff, whitespace checks and strict OpenSpec validation passed (3 items, 0 failures; existing long-requirement informational notices remain).

Coverage includes full filtered/hidden/unloaded edited views, all numeric aggregates, exclusion accounting, Unicode/NULL/empty/typed invalid values, raw group identity, histograms, explicit reduction/error, narrow/wide/OOM paths, cancellation/cleanup with retained failed Futures, source changes and logical schema edits. Persistence covers strict malformed options, legacy/session/recovery histories, saved bindings, schema history and stable-ID reload/recreation. Qt tests cover real painter/PNG output and atomic encoder failure, protected workspace paths/aliases, shared queued/active cancellation, stale settings/filter/edit/source contexts, tab independence, schema/new-file controls and unchanged data/history.

Three offscreen sample PNGs (bar, line and histogram) were rendered and visually inspected for signed values, labels and full captions. This is static raster inspection, not manual native application acceptance.

## Resource verification

The reproducible runner is scripts/benchmark_charts.py. The final [benchmark report](benchmarks.md) and [raw observations](chart-results.json) cover 16 ordinary fresh-worker calculations over 5/20-million-row narrow and byte-wide CSVs, six cancellation/complete-retry lifecycles, four complete independent expected-result oracles and a separate 4,096-column fixture. All result, exclusion/omission, cleanup and source/runtime/support/script hash assertions passed. Root independently confirmed the final 22 cases, four complete verifiers, width-fixture oracle and current listed runtime/script hashes. Cancellation and memory/disk measurement limits are retained in the report. No GUI latency, manual/VoiceOver acceptance or public release is claimed.

## Delivery

Implementation commit/push and exact-SHA Windows, Linux, macOS Intel and Apple Silicon CI are pending. Archive only after required tests, standalone/source/frozen/native gates and original artifact provenance pass. The v0.4 release remains proposed; no automation or next-stage implementation was started.

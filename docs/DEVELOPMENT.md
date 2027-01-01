<a id="разработка-csv-workbench"></a>

# Developing CSV Workbench

[README](../README.md) · [User guide](USAGE.md) · [Roadmap](../ROADMAP.md)

<a id="окружение"></a>

## Environment

You need Python 3.12+ and uv. From the project root, install the application, test, and packaging dependencies:

```sh
uv sync --locked --python 3.12 --extra desktop --extra dev --extra build
uv run --locked --extra desktop csv-workbench
```

The `desktop` extra installs PySide6 for the graphical interface; `dev` installs pytest and Ruff; `build` installs PyInstaller. The shared engine uses DuckDB, Polars, charset-normalizer and google-re2. On macOS, PySide6-Essentials and shiboken6 versions are pinned together in `pyproject.toml` and `uv.lock`. RE2 is also pinned; check the binary wheels and their deployment targets before upgrading it.

On Ubuntu 24.04, CI installs the Qt system libraries with:

```sh
sudo apt-get update
sudo apt-get install -y libegl1 libxcb-cursor0 libxkbcommon-x11-0
```

<a id="устройство-проекта"></a>

## Project structure

| Area | Main files |
| --- | --- |
| Startup and diagnostics | [`main.py`](../src/csv_workbench/main.py), [`app_diagnostics.py`](../src/csv_workbench/app_diagnostics.py) |
| Window, table, and background operations | [`ui.py`](../src/csv_workbench/ui.py), [`accessibility.py`](../src/csv_workbench/accessibility.py) |
| Desktop command discovery | [`desktop_actions.py`](../src/csv_workbench/desktop_actions.py), with tab integration in `ui.py` and `sql_results_ui.py` |
| Column management | [`column_manager_ui.py`](../src/csv_workbench/column_manager_ui.py), with shared layout/paging helpers in `ui.py` |
| CSV formats, queries, and results on disk | [`core.py`](../src/csv_workbench/core.py), [`wide.py`](../src/csv_workbench/wide.py), [`csv_cache.py`](../src/csv_workbench/csv_cache.py) |
| Document column schema | [`schema.py`](../src/csv_workbench/schema.py), [`column_bindings.py`](../src/csv_workbench/column_bindings.py), with disk snapshots in `edits.py` |
| Edits, history, and recovery | [`edits.py`](../src/csv_workbench/edits.py), [`recovery.py`](../src/csv_workbench/recovery.py), [`reload.py`](../src/csv_workbench/reload.py) |
| Search and replacement | [`search.py`](../src/csv_workbench/search.py), [`search_worker.py`](../src/csv_workbench/search_worker.py), [`search_ui.py`](../src/csv_workbench/search_ui.py), [`replace.py`](../src/csv_workbench/replace.py) |
| Whole-view column profiles | [`column_profile.py`](../src/csv_workbench/column_profile.py), [`profile_numbers.py`](../src/csv_workbench/profile_numbers.py), [`profile_ui.py`](../src/csv_workbench/profile_ui.py) |
| SQL | [`sql_source.py`](../src/csv_workbench/sql_source.py), [`sql_results.py`](../src/csv_workbench/sql_results.py), [`sql_sort.py`](../src/csv_workbench/sql_sort.py), [`sql_completion.py`](../src/csv_workbench/sql_completion.py) |
| Saved-file comparison | [`compare.py`](../src/csv_workbench/compare.py), [`compare_ui.py`](../src/csv_workbench/compare_ui.py) |
| Complete transposed view | [`transpose.py`](../src/csv_workbench/transpose.py), [`transpose_ui.py`](../src/csv_workbench/transpose_ui.py), [`transpose_smoke.py`](../src/csv_workbench/transpose_smoke.py) |
| Sessions and settings | [`session.py`](../src/csv_workbench/session.py), [`presets.py`](../src/csv_workbench/presets.py), [`recent.py`](../src/csv_workbench/recent.py) |
| Whole-view charts | [`chart_settings.py`](../src/csv_workbench/chart_settings.py), [`charts.py`](../src/csv_workbench/charts.py), [`chart_ui.py`](../src/csv_workbench/chart_ui.py) |
| Derived document columns | [`derive.py`](../src/csv_workbench/derive.py), [`derive_ui.py`](../src/csv_workbench/derive_ui.py), schema publication/history handoff in `ui.py` |
| Cell presentation | [`display_formats.py`](../src/csv_workbench/display_formats.py), [`display_ui.py`](../src/csv_workbench/display_ui.py) |

The table reads a bounded window of data. Filters, sorting, unique-value queries, search, and export process the whole current result. Heavy tasks run in the background; cancellation and stale results are tested separately. Edits and history are stored on temporary disk. Save writes the whole document; export writes the selected view.

Find Action reuses existing QAction/button objects and their enabled states. Its CSV availability refresh calls `update_status(metadata_only=True)` to skip record/profile data synchronization; never call tab activation or populate dynamic menus while matching command metadata. Keep the originating tab guard and live recheck when adding commands. The palette uses Qt's existing cell-editor focus-out commit policy and restores focus before dispatch.

Manage Columns stages known header/Selection metadata in a virtual model and name-filter proxy. Shared layout application preserves non-layout fields and current result ordinal/name; layout-only changes cannot alter result row order. Carry the accepted buffer offset/ordinal into bounded worker paging rather than scanning for source identity, and retain source-indexed edits. Hidden-only ordering and pin-only changes reuse the existing projection. Keep the modal source/Selection/owner guard, suppress edge fetches during restoration and avoid moving focus from another tab. Existing session/recovery fields persist layout; schema editing uses the separate document identity layer.

Document column changes carry immutable schema revisions in DiskEdits snapshots. SQLite patch columns are stable IDs; the public mapping/Parquet bridge exposes current logical positions. Narrow SQL and wide effective_rows project physical base fields/defaults before patches. Duplicate shares immutable source bindings and copies effective sparse patches, including inserted rows. Never renumber stored patch IDs after delete or rebase the original baseline after Save while history exists.

Schema workers prepare a complete view before publishing edits, headers, Selection and history together. Keep the final file/context check, cancellation cleanup and inactive-tab focus guard. Recovery v3 stores logical and physical schemas separately and snapshots per history boundary; legacy checkpoints normalize to physical identities when row mapping is unambiguous. New checkpoints mark corrected row identity semantics, including leading unary NULL records in headerless CSVs; ambiguous legacy checkpoints fail closed and remain on disk. Sessions store no unsaved schema: new ordered-header bindings require Save first and fail closed on mismatch. SQL metadata follows saved headers and SQL text is never rewritten.

Cell display formats are immutable Selection metadata with `compare=False`. Resolve their name bindings through the existing stable schema layer, including duplicate inheritance, deletion/recreation, history and reload. Session files with formats require ordered saved headers; generic recovery serialization must still support unsaved aliases. `PageModel.DisplayRole` formats effective raw values, while `EditRole` and `cell_value` stay raw. Presentation updates repaint the existing view without model resets or data-change signals that would invalidate raw aggregates/search. The delegate inherits the completion/editor lifecycle and caps painted layout text at 2,048 characters. Uniform compact/three-line heights, fixed vertical sections, coalesced metadata layout and the edge-fetch guard retain bounded-buffer pixel arithmetic and pinned scroll geometry. Numeric formatting uses a bounded independent Decimal context; dates use portable explicit components rather than locale-dependent strftime.

<a id="тесты-и-проверки"></a>

## Tests and checks

```sh
uv run --locked --extra desktop --extra dev --extra build pytest
uv run --locked --extra desktop --extra dev --extra build ruff check src tests scripts
uv lock --check
```

When specifications change, run the installed OpenSpec CLI:

```sh
openspec validate --all --strict
```

The quick smoke test exercises real opening/export, spawned RE2, clipboard paste/history/Save and edited whole-view column profiles with reference data:

```sh
uv run --locked --extra desktop csv-workbench --smoke-test
```

A native Cocoa/Accessibility check is also available on macOS:

```sh
uv run --locked --extra desktop csv-workbench --accessibility-smoke-test
```

The native test opens a window and checks the actual editor, focus, Accessibility traversal, active cancellation, and table cleanup. The window must remain active during the check: losing focus may close the editor and fail the test. Record that result as a failed check; passing unit tests do not replace it. The full manual VoiceOver workflow is tracked separately.

<a id="автономная-сборка"></a>

## Standalone build

On the target OS and architecture:

```sh
uv run --locked --extra desktop --extra build python scripts/build_desktop.py
```

The script builds the application, checks that it launches, and creates an archive in `dist/`. On macOS, it also verifies the bundle version, signature, and native Cocoa smoke test in the frozen application. Failure of a required check stops packaging.

For a macOS package compatible with macOS 14, select that deployment target when installing wheels. The same pinned RE2 version also offers macOS 15 wheels, which a newer host can otherwise select. On Apple Silicon:

```sh
MACOSX_DEPLOYMENT_TARGET=14.0 uv sync --locked --python 3.12 --extra desktop --extra dev --extra build --python-platform aarch64-apple-darwin
uv run --locked --no-sync --extra desktop --extra dev --extra build pytest
uv run --locked --no-sync --extra desktop --extra build python scripts/build_desktop.py
```

Use `x86_64-apple-darwin` on Intel. Keep `--no-sync` on subsequent test/build commands so uv retains the selected wheels. CI uses this installation policy on both Macs, while Windows and Linux use their native targets. The frozen smoke must exercise the real spawned RE2 service; successful import in the build interpreter alone is insufficient.

| Platform | Executable |
| --- | --- |
| Windows | `dist/csv-workbench/csv-workbench.exe` |
| Linux | `dist/csv-workbench/csv-workbench` |
| macOS | `dist/csv-workbench.app/Contents/MacOS/csv-workbench` |

[`Desktop builds`](../.github/workflows/desktop.yml) runs the full pytest suite and builds separately on Windows x64, Linux x64, macOS Intel, and Apple Silicon. The Linux job installs the required Qt system libraries. A build for one architecture does not verify another; CI results apply to the exact commit SHA. Current verification status is recorded in the [roadmap](../ROADMAP.md) and OpenSpec reports.

<a id="большие-файлы-и-замеры"></a>

## Large files and benchmarks

[BENCHMARK.md](../BENCHMARK.md) contains the methodology, input schemas, results, and limitations. To repeat a measurement, use the relevant script and data with the same profile, for example:

```sh
uv run --locked --extra desktop python scripts/benchmark_csv.py path/to/small.csv path/to/large.csv
uv run --locked --extra desktop python scripts/benchmark_multitab.py wide-5000000.csv wide-20000000.csv
```

Scripts that use `resource` target macOS/Linux. Check the CSV schema against the relevant report section. Changes to large-data processing should include measurements of elapsed time, peak RSS, and temporary disk usage on 5 and 20 million rows. State the proportion of rows selected, data width, number of unique values, engine versions, and whether Qt is included in the measurement. DuckDB's memory budget is not a limit on the whole application's RSS.

Column profiles use disk-backed raw frequencies and typed ordering, with bounded batches, top values, bins and completed-summary caching. Their [separate report](../openspec/changes/archive/2026-12-30-profile-csv-columns/benchmarks.md) distinguishes operation-process HWM from sampled process-tree RSS, raw visible temporary disk from the retained-evidence adjustment, and coordinated cooperative cancellation from unpaused native COPY cancellation. The independent verifier checks every actual frequency group and typed input weight, not just top values or a small preview. Keep the complete raw result and frozen source hashes when repeating this profile; do not run local tests or builds alongside timed workers.

Reviewed cell transformations own a projected identified view rather than borrowing the table result. Freeze physical/public source revisions and immutable edit versions before retrying shared read helpers. Stream original source identities into a disk plan and retain only 100 bounded changed-cell previews. Applying clones the entire edit database in a worker, preserving every historical generation before appending a transactional change. This copying cost belongs in resource measurements. The GUI rebinds history/saved/applied/current descriptor wrappers to the clone, preserving the single-store recovery-v2 invariant; copying active patches alone would lose historical states or collide generation IDs. A rejected standalone batch closes its owned clone; accepted history retains it and releases old-store provenance. The caller's store remains untouched. Never delete plan scratch while a prepare worker still reads it. Guards reject stale errors as well as successes, and failed refresh restores the original model/view/history/saved snapshots before disposing a clone. Unit/Qt and complete identity/change/history/Save oracles cover these boundaries; coordinated cooperative cancellation is not native interruption latency.

The [transformation report](../openspec/changes/archive/2026-12-30-transform-csv-cell-values/benchmarks.md) records the twelve frozen 5/20-million-row workloads and both small route-parity matrices. Repeat with `PYTHONPATH=src .venv/bin/python scripts/benchmark_transforms.py --root build/transforms/full --cancel` and the immutable typed-sort fixtures already present. The complete independent verifier runs after operation sampling and checks every prepared identity, staged change, physical history generation and saved row. Keep diagnostic target logs/history backups in the raw resource total, label the retained-only disk adjustment separately, and do not infer a whole-process RSS cap from bounded Python batches or DuckDB's connection budget. Saved-base leases must outlive active workers and be released even when failed futures or queued cancellations remain retained.

Clipboard paste has separate input limits: 4 MiB and 10,000 decoded cells. Its large-source measurements exercise whole-view target preparation and atomic disk-backed edits on 5/20-million-row files, not a clipboard containing millions of rows. Keep owned versus borrowed prepared-view cleanup explicit, verify original target identities independently, and include append refusal/approval, sparse all-NULL rows, one Undo/Redo and whole-document Save under a filter. Python 3.12's CSV reader does not distinguish quoted and bare empty fields by itself; clipboard parsing must retain the shared quote-aware NULL contract without mutating the process-global field-size limit in the threaded application.

Byte-heavy values can exceed narrow-query memory even in a six-column CSV. Editable preparation and direct paging retry a genuine DuckDB allocation failure through the existing disk-payload/key-only-sort engine, retaining a native `WideResult`; consumers must not assume a narrow schema always returns Parquet. Edited CSV Save/export uses the equivalent atomic writer fallback. Release the failed connection/scratch before retrying, preserve the 512 MiB budget, and never retry unrelated errors. The first-page/revision handoff owns new results until success, including when a failed Future retains its traceback. `tests/test_editable_result_memory.py` and the native-result cases in `tests/test_paste_ui.py` cover these paths.

<a id="изменения-через-openspec"></a>

## Changes through OpenSpec

A functional stage has a proposal, design, tasks, and requirement deltas in `openspec/changes/`. Implementation includes meaningful regression tests; results and limitations go in a report, and status goes in the roadmap. Once the stage is complete, it is archived and the active specifications are updated.

Current contracts: [CSV and table](../openspec/specs/csv-preview/spec.md), [desktop application distribution](../openspec/specs/desktop-distribution/spec.md). Current guides and active specifications are maintained in English. Historical manual-check reports and plans in `openspec/changes/archive/` retain their original language and describe the state of their respective commits.

README and package-description changes do not require new CSV benchmarks. Before publishing a new version, verify the exact release commit, four standalone packages, and their checksums. Instructions and reports for previous releases are in [`docs/releases/`](releases/).

## Whole-view chart integration

Chart settings are canonical immutable Selection metadata with compare=False and saved-schema/identity guards. Backend preparation freezes filters/source/edit context, projects only required fields before spillable aggregation, and uses the wide effective-row fallback for thousands-column inputs. Histograms reuse full-column profiles. Return at most 1,000 immutable points; counts are exact, numeric group aggregates explicitly use approximate DOUBLE, and coordinates are only renderings. Default cardinality overflow is an error; explicit top-group reduction carries omitted counts.

A per-document ChartController submits through the shared scheduler, rejects obsolete contexts and releases unpublished scratch data on cancellation/error. QPainter draws one bounded canvas without optional QtCharts dependencies. PNG export uses bounded QImage allocation and atomic QSaveFile publication, rechecks accepted context after the native file dialog and protects source files. Session restoration retains settings without starting a chart calculation. Chart settings and display formats never redirect data query identity or mark CSV data dirty.

## Materialized document derivation

Derive recipes resolve input names against a frozen schema, reserve monotonically allocated output identities on the origin store, clone its complete history and stream effective document rows into one new SQLite generation. NULL defaults avoid storing redundant NULL patches. `DiskEdits.updated(appended_columns=...)` uses a strict new-column generation: reject prior-column addresses, deletions and duplicate addresses before using the additive patch count. This avoids a global latest-patch regroup for tens of millions of newly addressed cells. Existing callers retain the original general update behavior.

Preview owns the materialized candidate; Apply transfers it without rescanning. Reuse TransformBatch ownership/remapping so all history and saved/applied snapshots still share a complete store for recovery. Schema first-page preparation runs before accepted GUI state changes; stage_snapshot_batch retains the old schema, Selection, values and history until commit, and late/queued cancellation closes the candidate explicitly. A derivation remains one schema-aware history step even when all outputs are NULL or the document has zero rows. The modeless four-column preview bounds Accessibility exposure independently of input/output width.

Fresh-column JSON writes and SQLite-to-Parquet bridge buffers use both row and conservative byte limits (4 MiB, with one oversized existing cell permitted); streaming history readers do not prefetch thousands of large values. Preserve this byte limit when changing batch sizes. CSV read retry recognizes DuckDB's specific oversized-record diagnostic, including its truncated-Unicode error form, and grows only scoped max_line_size/buffer_size up to 64 MiB after cancellation/source checks. Ordinary reads retain default options; unrelated errors and strict malformed-CSV behavior are unchanged. Derived long-record Save/reopen and real bounded Parquet/cancellation regressions cover these paths.

Close SQLite cursors explicitly before closing their connections in streamed history and Parquet bridges. sqlite3 connection close can defer native finalization while a failed Future keeps a cursor's traceback frame alive; a later writer/checkpoint can then block on that reader. Regression tests retain cancelled Futures without clearing tracebacks or forcing GC, require an immediate zero-busy-timeout WAL checkpoint, and verify complete reader/load retry and store removal.

The [derivation report](../openspec/changes/archive/2027-01-01-derive-csv-columns/benchmarks.md) separates the ordinary pre-cursor-fix baseline from six complete cancellation/retry cases and two actual 20-million-row filtered/sorted first-page rebuilds on the corrected runtime. Preserve those per-run source revisions and the historical failed checkpoint diagnostic. Benchmark real backend rebuilding as well as snapshot publication: it adds substantial time and memory, even when the first prepared page is fast. The complete independent verifier checks actual derived SQLite values, NULL defaults, preserved history and global first-page ordering; its resources are excluded from operation measurements.

## Mapped saved-file comparisons

`ColumnPair` and `ComparisonSpec` account for every saved source field exactly once across ordered keys, values and ignored fields. Unique complete key tuples have non-NULL/nonempty components; repeated components are valid. Equality and ordering use raw strings, without type coercion or Unicode normalization. Project mapped fields into synthetic query aliases before native joining, and use separate SQLite key columns for the streaming wide path. Retry only actual DuckDB memory exhaustion after closing the failed native connection and deleting partial files; preserve the production connection budget.

Comparison results own their prepared snapshot independently of subsequent source changes. Keep both resolved and requested input paths and frozen inode identities for export guards, including current aliases after replacement. Complete export streams every prepared row to an owned temporary sibling and publishes atomically. Callers must retain result storage until all active page/export Futures finish. The dialog owns that discipline, rejects stale preparation, prunes completed cancelled readers and drops its saved-document context after accepting the snapshot. Mapping lists retain complete Python metadata but create at most 100 searchable/paged Qt items each; result Accessibility uses the shared bounded table.

`scripts/benchmark_comparison.py` verifies complete immutable source/partner streams, actual ordered diffs and exported cells with independent formulas and SQLite ordering. Its native cancellation observer requires positive query progress or actual COPY bytes; export cancellation follows genuinely consumed writer records. Keep failed Futures alive through cleanup and full retries. Delete generated CSV partners, small inputs and exports after verification. Retain committed reports/manifests; keep large canonical fixtures only while they are useful for ongoing work and remove them when cleaning disposable build data. Preparation/verifier resources are separate from operation metrics, and the 512 MiB engine budget is not a process RAM ceiling.

## Complete transposed CSV views

`prepare_transpose` owns a full effective CSV snapshot prepared with existing filtering/sorting/schema/history semantics. `TransposeResult.window` projects at most 32 records and 64 fields, excluding the synthetic identity from visible fields. Native reads use a `file_row_number` range on Parquet; wide reads use indexed SQLite positions and requested JSON fields. A physical `file_row_number` field is privately aliased in one preparation copy. Source names/values remain unchanged. Prepared navigation does not reopen the CSV or decode ordinary full-width pages.

Core cell previews retain at most 4,096 Unicode characters. Wide projection preserves NULL, empty text and embedded NUL when slicing UTF-8 bytes; incomplete final scalars are discarded only at the preview boundary. The Qt model further bounds display/header/tooltip text. Reuse the bounded Accessibility factory and report logical field/record names, rather than exposing the complete logical record count as Qt columns.

Keep preparation's frozen edit/source-snapshot leases alive until queued/running work finishes. Context changes invalidate old jobs and refresh; the ordinary table owns no transpose position or selection. The result's reader lease defers scratch cleanup after close, including active/cancelled readers and retained failed Futures. No whole-process RAM limit follows from these buffer caps or the engine's 512 MiB budget. Source/frozen smoke exercises actual native/wide windows, effective edits, both axes, long Unicode previews and unchanged input bytes.

`build/` contains disposable local outputs, not authoritative reports. It was fully cleaned at the user's request during this stage, including old release packages and canonical benchmark CSVs. New tests/probes use temporary directories and remove generated data. Do not silently regenerate multi-million-row CSVs just to replace a cleaned fixture.

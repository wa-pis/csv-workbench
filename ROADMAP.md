# CSV Workbench — roadmap

Desktop editor and analyzer for large CSV/TSV files on macOS, Windows and Linux. Stack: Python 3.12+, PySide6, DuckDB and Polars; development tools: uv, pytest, Ruff and OpenSpec.

<a id="текущий-статус"></a>

## Current status

The public release is **[v0.4.0](https://github.com/wa-pis/csv-workbench/releases/tag/v0.4.0)**, with standalone builds for Windows x64, Linux x64, macOS Intel and Apple Silicon. The product is developed as a desktop application.

Implemented features include CSV/TSV opening and format configuration, a bounded table buffer, whole-file filtering and sorting, unique values with frequencies, search, SQL, editing with disk-backed Undo/Redo history, Save / Save As, view export, tabs and sessions. Large operations run in the background and can be cancelled. Detailed workflows are in the [user guide](docs/USAGE.md); development instructions are in [DEVELOPMENT.md](docs/DEVELOPMENT.md), and measurements and their limitations are in [BENCHMARK.md](BENCHMARK.md).

The v0.4 desktop cycle is complete: all five feature stages and the public release are closed. The versioned candidate passed exact-SHA four-platform CI; original package provenance, architectures/versions, macOS signatures, SHA256SUMS and all five fresh anonymous public downloads passed verification. See the [v0.4.0 release verification](docs/releases/v0.4.0-verification.md). In the v0.5 desktop cycle, derived document columns, extended saved-file comparison and complete transposed-view navigation are closed; split editor views and the release remain proposed. No release automation is active. Completed milestones remain below.

## v0.5: derive, compare and navigate data

Proposed target: **v0.5.0**. Build on the released column identities, disk-backed edits, profiles and charts: create useful document columns, compare differently structured files, navigate wide records and inspect two views of one document. Derive, comparison and transpose are closed with source/frozen/native four-platform CI. Derive/comparison retain 5/20-million-row resource measurements; transpose retains prepared 5/20-million-row navigation checks. Split views and the release remain proposed in order. Create a separate English OpenSpec proposal/design/tasks/delta when each stage starts.

The released v0.4 baseline has cell transformations, a single-key saved-file comparison, a read-only transpose snapshot of up to 10,000 buffered cells, tabs, pinned columns, SQL completion/history and saved query chains. The stages below extend those workflows. All v0.4 features remain available in the current public downloads.

### Recommended order

| Order | OpenSpec change | User-visible result | Acceptance criteria and boundaries | Status |
| --- | --- | --- | --- | --- |
| 1 | `derive-csv-columns` | Split a field into columns, combine fields and calculate a new column, such as `quantity * unit_price`. | Produce materialized document columns from an explicit recipe, with bounded preview and complete result/error counts. Initial scope is every document row, including filtered-out/unloaded rows and effective edits; state that scope in the preview. Define a small typed expression/function vocabulary, exact numeric arithmetic, NULL/empty/invalid and overflow behavior before implementation. Bind inputs by stable column identity and freeze the accepted source/edit/schema revision. Preparation is cancellable; publishing columns and values is atomic, creates one disk-backed Undo/Redo operation and participates in whole-document Save/recovery. | Closed: [verification](openspec/changes/archive/2027-01-01-derive-csv-columns/verification.md), [5/20M measurements](openspec/changes/archive/2027-01-01-derive-csv-columns/benchmarks.md). |
| 2 | `extend-csv-comparison` | Compare files using several key columns, map differently named fields and inspect/export cell-level differences. | Extend the existing disk-backed comparison of two saved-file snapshots across all rows. Declare duplicate/missing/NULL-key rules and raw-versus-typed equality; mapping must be explicit, including ignored fields. Show added/deleted/changed records, before/after cells, bounded pages and next/previous difference navigation. Export the complete diff, including unloaded results. Cancellation, changed sources and errors reject partial results. The first stage compares saved files and produces a read-only diff. | Closed: [verification and four-platform CI](openspec/changes/archive/2027-01-01-extend-csv-comparison/verification.md), [15 measured cases](openspec/changes/archive/2027-01-01-extend-csv-comparison/benchmarks.md), including real 20M byte-wide OOM-to-SQLite costs. |
| 3 | `transpose-csv-view` | Navigate the whole filtered/sorted CSV view with fields vertically and records horizontally. | Extend the existing read-only transpose workflow with a bounded window on both axes, including effective edits and unloaded records. Support Go to Row and keyboard navigation across window boundaries; preserve the ordinary table's position and settings. Cap rendered cells and Accessibility exposure explicitly rather than creating one Qt column/widget per source record. This stage is a navigable read-only CSV view; mutations continue through the existing editors and are reflected when its revision changes. | Closed: [verification and four-platform CI](openspec/changes/archive/2027-01-01-transpose-csv-view/verification.md), [prepared 5/20M navigation checks](openspec/changes/archive/2027-01-01-transpose-csv-view/navigation.md). |
| 4 | `split-csv-editor-views` | Show two ordinary table panes for one CSV, with independent filters, sorting and scroll positions and shared edits. | Design shared document/history ownership separately from per-pane view/query state before implementation: current per-tab state couples both. Share stable identities, unsaved edits, Undo/Redo, Save/reload/recovery and schema state; retain each pane's selection, column layout and query independently. Commands and cancellation follow the correct active pane/operation; a late result cannot move focus or replace a newer view. Closing one pane retains the document, and closing the last view preserves unsaved-change protection. Persist pane layout/settings with backward-compatible workspace loading. Bound both buffers and retain the shared heavy-operation queue. | Proposed; largest architecture stage, scheduled last. |
| 5 | `release-v0-5-0` | Publish the accepted desktop cycle with English guides and four standalone packages. | Close the four feature stages with their tests and relevant resource evidence. Verify exact-candidate Windows/Linux/macOS Intel/Apple Silicon source/frozen/native CI, original artifact provenance, versions/architectures/signatures, SHA256SUMS and all five fresh public downloads. Update current downloads only after acceptance; stop any finite release automation after the verified closure push. | Proposed; after stages 1–4. |

### Verification and resource boundaries

- **Correctness and persistence:** preserve Unicode, original row/column identities and NULL versus empty text. Derived columns use materialized values; a later edit to an input does not silently recalculate them. Save writes every document row and column; view export follows its accepted selection. Keep sessions, recovery and mixed schema/value history compatible.
- **Responsiveness:** prepare heavy operations in the background, cancel during observed actual work, clean owned temporary data and reject stale/partial results. Split panes must remain usable while another pane calculates; closing a view must not destroy shared document state or cancel unrelated operations.
- **Meaningful automated tests:** cover preview/Apply/Undo/Redo/Save/recovery for derived columns; complete comparison outputs, key ambiguities and mappings; navigation across both transposed window boundaries; and cross-pane edit visibility, focus, history, close ownership and workspace restoration. Include pinned/hidden fields, filtered/sorted views, schema edits and errors. Keep source/offscreen, frozen/native and any manual acceptance evidence distinct.
- **Measurements where relevant:** derive/comparison stages need reproducible 5/20-million-row narrow and byte-wide workloads, low/high key cardinality, substantial existing edit history where relevant, independent full-result oracles, active cancellation, elapsed time, total-process peak RSS and observed temporary disk. Describe separate thousands-column fixtures explicitly. For transpose, verify bounded navigation through large logical results without unrelated full-file scans. For split panes, measure concurrent heavy work, cancellation and the combined buffers on 5/20-million-row sources. The engine's 512 MiB connection budget is not a whole-process RAM limit.
- **Delivery:** implement each stage through OpenSpec with relevant unit/Qt tests, evidence, commit/push and successful four-platform CI on the exact implementation SHA before archiving. The current public release remains v0.4.0 throughout development until a separately verified release.

### JetBrains references and our adaptation

References checked against official documentation on January 1, 2027:

- [Data comparison and its Diff Viewer](https://www.jetbrains.com/help/datagrip/compare-data.html): before/after data and differing-cell presentation. JetBrains documents database-object comparison and page-size limits; composite keys, explicit field mapping and full saved-CSV semantics in stage 2 are our adaptation.
- [Transpose mode](https://www.jetbrains.com/help/datagrip/tables-view-data.html#data-view-modes): exchanging rows and columns. Our stage adds bounded navigation over a very large effective CSV view to the existing selection snapshot.
- [Split screen with independent filtering and ordering](https://www.jetbrains.com/help/datagrip/using-code-editor.html#split-screen): two views of a table with separate filter/order settings. Our local-file design must also define shared disk-backed history, Save, recovery and cancellation ownership.
- **Derived CSV columns** are our product extension built on existing schema/history and transformation tools. This plan does not assert that JetBrains CSV-grid mode provides the proposed split/combine/expression workflow.

### After v0.5 — unselected candidates

| Candidate | Scope and boundary |
| --- | --- |
| `query-multiple-csv-sources` | Named saved-CSV sources and read-only SQL JOIN/UNION across files. The existing editor registers only `csv_data`; retain its sandbox rather than allowing arbitrary file access. Define source formats/snapshots, names/completion, join cardinality, disk budgets and cancellation first. |
| `highlight-csv-by-rules` | User-defined value conditions and display colors, beyond current validation/find/error highlighting. Reuse typed predicates against effective raw values, evaluate only the bounded visible buffer, define color precedence and persist by column identity. This is our proposed extension, not a verified JetBrains CSV feature. |
| `merge-csv-comparison-changes` | Review selected differences and apply them to an edited document as one disk-backed Undo operation. Depends on accepted comparison/key semantics and explicit source-revision/conflict checks. |

These later candidates are unselected; no implementation or automation is scheduled for them.

## v0.4: desktop workflow and document structure — released

**[v0.4.0](https://github.com/wa-pis/csv-workbench/releases/tag/v0.4.0)** was published on January 1, 2027 with standalone packages for all four platforms. It adds command discovery, navigation through wide tables, document-column editing, value presentation settings and full-view charts. The five feature stages retain their individual correctness/resource evidence and delivery boundaries below.

The extended column manager builds on header reordering/pinning, the record panel, a buffered selection-transpose viewer, column profiles and saved-file comparison. Layout changes remain distinct from changes to the saved CSV schema.

### Milestones

| Order | OpenSpec change | User-visible result | Acceptance criteria and boundaries | Status |
| --- | --- | --- | --- | --- |
| 1 | [`find-desktop-actions`](openspec/changes/archive/2026-12-30-find-desktop-actions/proposal.md) | Find an application command by name, see its shortcut and run it from the keyboard. | Reuse the same actions and availability rules as menus and shortcuts. Include context for CSV, SQL and Unique tabs; unavailable actions explain why they cannot run. Enter executes once, Escape restores focus, and active cell editors follow the existing commit/cancel policy. Searching commands must not scan CSV data or start background operations. Use platform-appropriate shortcuts and meaningful Qt tests. | Closed December 30, 2026; 24 new unit/Qt tests, implementation `9770f6b` pushed. [Four-platform CI](https://github.com/wa-pis/csv-workbench/actions/runs/52794226595) and all four standalone artifacts passed. [Verification](openspec/changes/archive/2026-12-30-find-desktop-actions/verification.md) retains the separate local native-environment limitation. |
| 2 | [`extend-csv-column-manager`](openspec/changes/archive/2026-12-30-extend-csv-column-manager/proposal.md) | Extend Manage Columns with jump-to-column, type/pin information, keyboard reordering and bulk show/hide of matching columns. | Preserve the existing search and visibility workflow. Enter navigates to the chosen column, revealing it explicitly when hidden; pinning/reordering use the existing layout actions. Preserve the current cell and layout across tabs, sessions and recovery. Test thousands of column names, pinned/hidden columns, Unicode and keyboard focus without fetching the whole file. These are layout changes, not changes to the saved CSV schema. | Closed December 30, 2026; 36 new unit/Qt tests, including 10,000 names and bounded Accessibility, implementation `c70eba3` pushed. [Four-platform CI](https://github.com/wa-pis/csv-workbench/actions/runs/52823151243) and all four standalone artifacts passed. [Verification](openspec/changes/archive/2026-12-30-extend-csv-column-manager/verification.md) retains the separate local native-environment limitation. |
| 3 | [`edit-csv-columns`](openspec/changes/archive/2026-12-31-edit-csv-columns/proposal.md) | Add, rename, duplicate and delete actual document columns, with Save, Undo/Redo and crash recovery. | Design stable column identities and schema revisions before changing numeric-index edit/history storage or name-based filters/layouts. Rename must retain edits and bindings; delete must preview dependent filters, types and layouts and require an explicit dependency policy. No silent rewriting of saved SQL text. Define headerless files, duplicate/invalid names, older session/recovery migration and external reload. Save writes the complete edited schema and all rows; export remains view-specific. Whole-column duplication and existing history stay disk-backed, cancellable and atomic, including unloaded rows. | Closed December 31, 2026; 177 new unit/Qt regressions, complete 5/20-million-row output/history oracles and active Save cancellations. Implementation `ac3073f` pushed; [four-platform CI](https://github.com/wa-pis/csv-workbench/actions/runs/52844440905) and all four standalone artifacts passed. [Verification](openspec/changes/archive/2026-12-31-edit-csv-columns/verification.md) and [resource measurements](openspec/changes/archive/2026-12-31-edit-csv-columns/benchmarks.md) retain their limits. |
| 4 | [`format-csv-cell-display`](openspec/changes/archive/2026-12-31-format-csv-cell-display/proposal.md) | Per-column number/date presentation, decimal precision/grouping and bounded text wrapping. | Formatting changes presentation only: editing, ordinary copy, filters, sorting, Save and export retain raw values, leading zeros and NULL/empty distinctions. Reuse explicit type interpretation and display invalid values clearly. Persist preferences by column identity and migrate older sessions safely. Render only the bounded table buffer; capped wrapping must preserve navigation and scroll positions on large files. Test ordinary/pinned cells, typed edge cases and Undo/Redo integration with schema edits. | Closed December 31, 2026; 182 new pure/persistence/Qt cases passed, including raw data workflows and 10,000-column bounded layout. Implementation `c699621` pushed; [four-platform CI](https://github.com/wa-pis/csv-workbench/actions/runs/52915297476) and all four standalone artifacts passed. [Verification](openspec/changes/archive/2026-12-31-format-csv-cell-display/verification.md) retains the separate local native no-screen limitation. |
| 5 | [`visualize-csv-view`](openspec/changes/archive/2026-12-31-visualize-csv-view/proposal.md) | A table/chart split with bar, line and histogram views, axis/group choices and PNG export. | Reuse profile/aggregate primitives over the complete current view with effective edits and unloaded rows. Keep at most 1,000 displayed groups/bins; excessive cardinality requires an explicit coarser grouping or labeled reduction. Never create one chart object per source row. Show NULL/empty/invalid exclusions and exact versus reduced results. Background preparation supports cancellation, cleanup and stale-result rejection; save chart settings in the session. Sampling-based scatter plots are deferred. | Closed December 31, 2026; 152 new cases passed, with [complete 5/20-million-row oracles and cancellation/resource measurements](openspec/changes/archive/2026-12-31-visualize-csv-view/benchmarks.md). Implementation `a4fb1bf` pushed; [four-platform CI](https://github.com/wa-pis/csv-workbench/actions/runs/52926808946) and all four standalone artifacts passed. [Verification](openspec/changes/archive/2026-12-31-visualize-csv-view/verification.md) retains the separate local native no-screen limitation. |
| 6 | [`release-v0-4-0`](openspec/changes/archive/2027-01-01-release-v0-4-0/proposal.md) | Publish the desktop cycle with English guides and four standalone packages. | Close stages 1–5 with their relevant tests and measurements. Pass exact-candidate Windows/Linux/macOS Intel/Apple Silicon CI and required source/frozen/native packaging gates. Verify original artifact provenance, versions/architectures, SHA256SUMS and all five fresh public downloads; update current downloads only after verification. Stop the finite release automation after closure push if one is enabled for this cycle. | Closed January 1, 2027; candidate `041291bc22ba501d81d326e2c66866d2dd1b8930`, [four-platform CI](https://github.com/wa-pis/csv-workbench/actions/runs/53112524478), original package provenance, architecture/version/macOS-signature checks, SHA256SUMS and all five fresh anonymous public downloads passed. [Release verification](docs/releases/v0.4.0-verification.md). |

### Acceptance and resource boundaries

- **Data and history:** retain whole-view correctness, original row identities, Unicode and NULL/empty parity. Schema edits use stable column identities and atomic disk-backed Undo/Redo; cancellation, errors or obsolete results must not publish partial schema/history changes. Recovery and older sessions must not redirect an edit to a different column.
- **Safe persistence:** Save / Save As writes the complete edited document even when filtered. Display formatting and layout do not silently rewrite stored data. External reload must detect incompatible schema instead of discarding edits or bindings.
- **Appropriate verification:** stages 1–2 need meaningful action/focus/layout tests and stress cases with thousands of columns, without repeating unrelated 20-million-row scans. Stage 4 needs raw-versus-display and bounded-scroll regressions. Data-heavy schema duplication/Save/history and chart aggregation need reproducible 5/20-million-row narrow/byte-wide measurements plus a separately described thousands-column fixture: elapsed time, peak process RSS, temporary disk, independent full-result oracles and cancellation during actual work.
- **Delivery:** implement through OpenSpec, record evidence, commit/push each completed stage and verify exact implementation-SHA four-platform CI before archiving. Keep source/offscreen, frozen/native and manual acceptance distinct. This completed cycle did not reopen TUI or VoiceOver work.

### JetBrains references for the desktop cycle

These are workflow references, checked against official documentation. Database schema operations are inspiration for our local-file design; they are not asserted to be supported by JetBrains CSV-grid editing.

- [Find Action / Search Everywhere](https://www.jetbrains.com/help/datagrip/search-in-ide.html): keyboard lookup of commands. Our palette reuses existing application actions.
- [Manage columns](https://www.jetbrains.com/help/datagrip/tables-view-data.html#manage-columns): column search/navigation and layout controls. Our extended dialog includes these layout workflows after stage 2; type rules remain separate settings.
- [Column operations](https://www.jetbrains.com/help/datagrip/columns.html): database column modification. Stable local CSV schema/history migration is our own required design.
- [Data editor presentation settings](https://www.jetbrains.com/help/datagrip/settings-tools-database-data-views.html): custom number and date presentation. Our contract explicitly protects raw CSV values.
- [Charts in the data editor](https://www.jetbrains.com/help/datagrip/tables-view-data.html#visualize-data): chart/table split for DSV files and image export. Our full-view aggregation and rendering bounds are specific acceptance requirements for large files.


## v0.3: desktop data tools — released

**[v0.3.0](https://github.com/wa-pis/csv-workbench/releases/tag/v0.3.0)** was published on December 30, 2026 with standalone packages for all four platforms. All seven OpenSpec milestones below are complete. Source pytest, frozen/native gates, original artifact provenance and fresh public-download acceptance are recorded separately; no new manual GUI or VoiceOver acceptance is implied.

The baseline already includes tabs, pinned/hidden/reordered columns, type validation, whole-view selection and aggregates, unique values, literal find/replace, SQL and saved query chains, record/JSON/XML editors, disk-backed edits, recovery and safe reload. The new stages extend those workflows. This cycle remains desktop-only; the cancelled VoiceOver stage stays excluded.

### Milestones

| Order | OpenSpec change | User-visible result | Acceptance criteria | Status |
| --- | --- | --- | --- | --- |
| 1 | [`sort-csv-by-value-type`](openspec/changes/archive/2026-12-29-sort-csv-by-value-type/proposal.md) | Choose text, integer, number, date or boolean sorting per key. Numeric values `2, 10, 100` sort numerically; text IDs keep their original representation. | Apply all sort keys to the entire current view with edits, including unloaded rows. Preserve raw strings and leading zeros. Specify stable tie-breaking and placement of NULL, empty and invalid values. Keep text sorting as the default. Save explicit query-type settings in sessions and recovery, with correct cache invalidation. | Closed December 29, 2026; 62 new tests, [5/20-million-row results](openspec/changes/archive/2026-12-29-sort-csv-by-value-type/benchmarks.md). [Exact-SHA CI, attempt 4](https://github.com/wa-pis/csv-workbench/actions/runs/52580972596/attempts/4) passed all four platforms, including source/frozen Cocoa on both Macs; [final evidence and local no-screen failure](openspec/changes/archive/2026-12-29-sort-csv-by-value-type/verification.md). |
| 2 | [`filter-csv-with-operators`](openspec/changes/archive/2026-12-30-filter-csv-with-operators/proposal.md) | Number/date comparisons and ranges, text starts/ends-with, and explicit NULL/empty predicates in column filters and Selection. | Extend existing AND/OR and value lists. The table, unique/frequencies, profiles, find and export use the same predicates over all effective rows. Invalid typed values never silently become zero or NULL; validation rules do not silently change existing filters. Persist settings and load older sessions safely. | Closed December 30, 2026; 150 new tests, [5/20-million-row measurements](openspec/changes/archive/2026-12-30-filter-csv-with-operators/benchmarks.md), and [exact-SHA four-platform CI, attempt 3](https://github.com/wa-pis/csv-workbench/actions/runs/52615796883/attempts/3), including source/frozen Cocoa on both Macs. [Verification and local no-screen limit](openspec/changes/archive/2026-12-30-filter-csv-with-operators/verification.md). |
| 3 | [`extend-csv-find-and-replace`](openspec/changes/archive/2026-12-30-extend-csv-find-and-replace/proposal.md) | Match case, whole-word search, selected search columns and an optional regex mode with capture-based replacement. | Keep literal mode as the default. Declare one supported regex dialect, Unicode/word-boundary behavior, replacement syntax and zero-length-match rules across all backends. Find, highlighting, preview and replacement agree across unloaded rows and edits. Invalid patterns leave data unchanged; active work is cancellable, preview stays bounded and Replace All creates one disk-backed Undo operation. | Closed December 30, 2026; [eight complete 5/20-million-row workloads and six cancellations passed](openspec/changes/archive/2026-12-30-extend-csv-find-and-replace/benchmarks.md). Final local suite: 1,634 passed; [unchanged local Cocoa limitation](openspec/changes/archive/2026-12-30-extend-csv-find-and-replace/verification.md) retained. [Exact-SHA four-platform CI, attempt 2](https://github.com/wa-pis/csv-workbench/actions/runs/52641390112/attempts/2) passed, including source/frozen Cocoa and RE2 packaging on both Macs. |
| 4 | [`paste-csv-data-ranges`](openspec/changes/archive/2026-12-30-paste-csv-data-ranges/proposal.md) | Paste CSV/TSV copied from another application, preview ambiguous formats and paste beyond the loaded buffer. Offer to append missing rows. | Reuse format parsing with an explicit delimiter/quote/header choice when needed. Preview target rows/visible columns and appended-row counts; freeze target identities before applying. Preserve NULL/empty and Unicode, respect filtering/sorting/pinning, and never overwrite filtered-out rows implicitly. Reject column overflow; adding columns belongs to a later stage. Enforce documented clipboard limits. Preparation is cancellable and the complete paste is one disk-backed Undo operation. | Closed December 30, 2026; [all twelve 5/20-million-row workloads passed](openspec/changes/archive/2026-12-30-paste-csv-data-ranges/benchmarks.md), including full saved-file oracles and active cancellation. [Exact-SHA four-platform CI](https://github.com/wa-pis/csv-workbench/actions/runs/52664633465) passed, including source/frozen Cocoa on both Macs; [verification and local environment limit](openspec/changes/archive/2026-12-30-paste-csv-data-ranges/verification.md). |
| 5 | [`profile-csv-columns`](openspec/changes/archive/2026-12-30-profile-csv-columns/proposal.md) | Open a column profile with total, NULL, empty, distinct and invalid counts, numeric/date ranges, numeric sum/average, top values and a bounded histogram. | Analyze the entire current view with edits, not just the table buffer. Reuse existing validation, distinct and aggregate primitives. Show exact results for a completed full scan; any sample/approximation must be explicitly labeled. Keep at most 20 top values and 64 histogram bins in the panel. Cache by source/view/edit/type revision, reject stale results and support cancellation at high cardinality. | Closed December 30, 2026; [all fourteen 5/20-million-row profiles/cancellations passed complete independent oracles](openspec/changes/archive/2026-12-30-profile-csv-columns/benchmarks.md). [Exact-SHA four-platform CI](https://github.com/wa-pis/csv-workbench/actions/runs/52678310622) passed, including source/frozen Cocoa on both Macs; [verification and local environment limit](openspec/changes/archive/2026-12-30-profile-csv-columns/verification.md). |
| 6 | [`transform-csv-cell-values`](openspec/changes/archive/2026-12-30-transform-csv-cell-values/proposal.md) | Clean selected columns or a full virtual range without SQL: trim whitespace, change case, add/remove literal prefixes/suffixes, and explicitly convert empty strings to NULL or NULL to empty strings. | Preview up to 100 changed cells and report the full affected count. Freeze the original target view and edit revision so edits cannot change which rows are processed mid-operation. Apply atomically through disk-backed history with one Undo/Redo step; cancellation/error leaves the document unchanged. Define Unicode behavior and preserve untouched values. The first stage changes existing values only; creating/splitting/combining columns follows schema editing. | Closed December 30, 2026; 92 backend and 44 Qt cases, [all twelve complete 5/20-million-row workloads and active cancellation/retry checks](openspec/changes/archive/2026-12-30-transform-csv-cell-values/benchmarks.md), and [exact delivery-SHA four-platform CI](https://github.com/wa-pis/csv-workbench/actions/runs/52703503133) passed. [Full source/frozen/native/artifact evidence and the corrected Windows test fixture](openspec/changes/archive/2026-12-30-transform-csv-cell-values/verification.md). |
| 7 | [`release-v0-3-0`](openspec/changes/archive/2026-12-30-release-v0-3-0/proposal.md) | Publish the desktop release with updated English guides and standalone packages for Windows, Linux, Intel Mac and Apple Silicon. | Close stages 1–6 with their tests and resource reports. Verify CI for the exact release SHA on all four platforms, required native/frozen macOS checks, package versions/architectures, release notes, SHA256SUMS and fresh public downloads. | Closed December 30, 2026; [exact candidate four-platform CI](https://github.com/wa-pis/csv-workbench/actions/runs/52713682823), verified original archives, separate public publication, all five fresh anonymous downloads and fresh package architecture/version/signature checks passed. [Release notes](docs/releases/v0.3.0.md) and [full verification](docs/releases/v0.3.0-verification.md). |

### Shared acceptance rules

- **Whole-view correctness.** Filters, sorting, profiles, search and transformations include unloaded rows and effective unsaved edits. Retain the distinction between NULL, empty strings and the text `NULL`, consistent Unicode handling and deterministic results across narrow and wide backends.
- **Data safety and history.** Source CSV files change only through explicit Save / Save As. Save writes the whole document; export writes the current view. Bulk edits use atomic disk-backed history and one Undo operation. Sessions store settings; recovery stores edits and history. Old session/recovery formats must remain readable or fail clearly without losing data.
- **Responsiveness and cancellation.** Retain the bounded grid buffer and shared background queue. Other tabs remain usable. Test cancellation during actual work, temporary-data cleanup, errors and rejection of late/stale results. Regex execution needs bounded behavior or an interruptible worker; a pattern must not prevent cancellation indefinitely.
- **Meaningful automated tests.** Cover backend semantics and Qt integration, filtered/sorted/edited views, pinned and hidden columns, NULL/empty, Unicode, invalid input, Undo/Redo, Save/Export, session migration and recovery. Use controlled tests for races; repeat manual GUI checks when a new integration risk requires them.
- **Measured resource use.** For data-heavy stages, measure 5 and 20 million rows on narrow and wide profiles, low/high cardinality and edited views. Include typed invalid/empty values, regex workloads and operations whose targets change the filter after editing. Record elapsed time, total-process peak RSS and observed temporary disk separately, with input schema, engine versions, sampling interval and cancellation phase. Paste uses a bounded clipboard on those source files; it does not promise a 20-million-row clipboard. Keep DuckDB's 512 MiB budget and report whole-process RSS separately.
- **Completion and delivery.** Per stage: validate OpenSpec, run relevant unit/integration tests and required checks, record evidence, commit and push. Confirm four-platform CI on the exact implementation SHA before marking the stage verified and archiving it. Do not equate local offscreen tests with native macOS checks.

### Design boundaries and dependencies

Typed sorting establishes explicit query-affecting type settings for the next stages. Current column rules are validation metadata; changing a validation rule must not silently reinterpret an existing view. Cache keys, paging, exports, sessions and recovery need the new query semantics explicitly.

Regex search and replacement need a shared supported dialect across DuckDB and wide-file paths. OpenSpec must settle cancellation, captures and zero-length matches before implementation. Value transformations operate on the effective edited document; existing saved SQL chains continue to read the saved source and produce separate results.

Profile histograms render aggregated buckets only. High-cardinality values remain disk-backed, and millions of values must never become Qt widgets or chart points. Clipboard parsing and append behavior need an explicit preview/mapping contract, especially when filters or hidden columns are active.

### Follow-up desktop planning

The former post-v0.3 candidates shipped in v0.4.0: Find Action, the extended column manager, document-column editing, display formats and charts are closed, together with the verified public release. See [v0.4.0 release verification](docs/releases/v0.4.0-verification.md). The proposed next desktop cycle is described in the v0.5 section above.

### JetBrains references and scope

The references cover CSV/DSV, database data editors and the IDE text editor. The acceptance criteria above define CSV Workbench's local-file adaptation; features documented for a database or text editor are not asserted to exist in JetBrains CSV-grid mode.

- **Typed CSV sorting:** JetBrains explicitly described automatic CSV column types and numeric sorting in its [2021.3 EAP announcement](https://blog.jetbrains.com/datagrip/2021/10/27/datagrip-2021-3-eap-2/). This is a historical reference; our explicit query modes preserve source text.
- **Filter conditions:** [DataGrip filtering](https://www.jetbrains.com/help/datagrip/tables-filter.html) documents conditions and WHERE filters, with server-side filtering limited to database-object data. Typed whole-CSV operators are our adaptation.
- **Search and text cleanup:** [Regex find/replace](https://www.jetbrains.com/help/datagrip/tutorial-finding-and-replacing-text-using-regular-expressions.html) documents case options, captures, replacement previews and case transformations in the text editor. Applying these workflows to an edited CSV view requires our own bounded-execution and Undo contracts.
- **Clipboard paste:** [Data editor paste](https://www.jetbrains.com/help/datagrip/update-data-in-data-editor.html) describes pasted CSV format detection, and [CSV-line paste](https://www.jetbrains.com/help/idea/rows.html#paste-csv-lines) describes appending missing rows. Our stage adds explicit preview, whole-view mapping and disk-backed history.
- **Profiles and charts:** [Data visualization](https://www.jetbrains.com/help/datagrip/tables-view-data.html#visualize-data) includes charts, histograms and grouping, with split mode for DSV files. The consolidated exact full-column profile is our design, reusing existing CSV Workbench analysis primitives.
- **Later usability ideas:** [Data editor settings](https://www.jetbrains.com/help/datagrip/settings-tools-database-data-views.html) document numeric/date presentation; [Find Action](https://www.jetbrains.com/help/datagrip/search-in-ide.html) provides command lookup. [Column operations](https://www.jetbrains.com/help/datagrip/columns.html) include database schema editing; file-schema editing requires our own design.

<a id="последние-изменения-main-и-проверки"></a>

## Latest main changes and verification

| Milestone | Result | Verification |
| --- | --- | --- |
| [`sort-csv-by-value-type`](openspec/changes/archive/2026-12-29-sort-csv-by-value-type/proposal.md) | Explicit Text/Integer/Number/Date/Boolean ordering over the complete edited view, independent of validation; header/Selection controls and durable type settings preserve raw values. | Closed; 62 new tests and complete 5/20-million-row oracles. [CI `deb43bc`, attempt 4](https://github.com/wa-pis/csv-workbench/actions/runs/52580972596/attempts/4) passed Windows, Linux, Intel and ARM; [verification](openspec/changes/archive/2026-12-29-sort-csv-by-value-type/verification.md) retains three capacity cancellations and the separate local native no-screen failure. |
| [`remove-terminal-client`](openspec/changes/archive/2026-12-29-remove-terminal-client/proposal.md) | The terminal client has been retired: its code, command, dependencies, tests, helper scripts and dedicated workflow have been removed. The current specification covers the desktop application. | Closed on December 29, 2026. 1310 desktop/backend tests passed locally; the wheel was checked. [CI for the exact `61b822c`, attempt 5](https://github.com/wa-pis/csv-workbench/actions/runs/52380416451/attempts/5) passed Windows, Linux, Intel Mac and Apple Silicon. ARM: 1310 passed / 131.92 s; standalone build, source/frozen Cocoa, version/signature and artifact upload passed. [Final report and historical local focus failure](openspec/changes/archive/2026-12-29-remove-terminal-client/verification.md). |

The removal milestone and its four-platform CI check are complete. Earlier ARM runner-capacity cancellations and the separate failed local native ARM focus check remain documented in the report; CI success does not establish a fix for the unknown local deactivation. macOS user-facing limitations and diagnostics are covered in [TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md). Historical terminal plans remain in the OpenSpec archive.

<a id="завершённые-desktop-релизы-и-этапы"></a>

## Completed desktop releases and milestones

**[v0.1.0](https://github.com/wa-pis/csv-workbench/releases/tag/v0.1.0) was released on November 16, 2026.** The first public release includes CSV/TSV viewing and editing, filters, sorting, unique values, configurable export and tab sessions. Standalone builds are available for Windows x64, Linux x64, macOS Intel and macOS Apple Silicon. [CI for the release commit](https://github.com/wa-pis/csv-workbench/actions/runs/43760681420) passed on all four platforms.

**[v0.2.0](https://github.com/wa-pis/csv-workbench/releases/tag/v0.2.0) was released on December 9, 2026.** Four standalone packages and SHA256SUMS were published; [CI for the exact release commit](https://github.com/wa-pis/csv-workbench/actions/runs/48272431359) and [verification of public downloads](docs/releases/v0.2.0-verification.md) passed. VoiceOver was not tested.

<a id="выпуск-v021--завершён-2026-12-15"></a>

## v0.2.1 release — completed 2026-12-15

**[v0.2.1](https://github.com/wa-pis/csv-workbench/releases/tag/v0.2.1) was released on December 15, 2026.** Safe CSV reload, macOS lifecycle logs and stabilization are included in four standalone packages. Release commit `7356f186178dbb8f7f306c097b0ec806970a75d7`, [CI for the exact SHA](https://github.com/wa-pis/csv-workbench/actions/runs/49567698038) on four platforms, package architectures/versions and SHA256SUMS were confirmed; [repeated public downloads](docs/releases/v0.2.1-verification.md) were verified. The [OpenSpec milestone](openspec/changes/archive/2026-12-15-release-v0-2-1/proposal.md) is closed.

<a id="безопасная-перезагрузка-csv--завершена-2026-12-15"></a>

## Safe CSV reload — completed 2026-12-15

| Milestone | Acceptance criteria | Status |
| --- | --- | --- |
| [`reload-externally-changed-csv`](openspec/changes/archive/2026-12-15-reload-externally-changed-csv/proposal.md) | Detect external changes, replacement and deletion of CSV/TSV files; provide explicit, cancellable reload that preserves format, filters, sorting and compatible layout. Unsaved edits require confirmation and survive errors/cancellation; a new revision is accepted as a whole without mixing data. Unit tests, commit and push. | Closed; [48 new tests and 1295 tests in the full local run](openspec/changes/archive/2026-12-15-reload-externally-changed-csv/verification.md), commit `b1459ec` pushed to main; [four-platform CI](https://github.com/wa-pis/csv-workbench/actions/runs/49480187724) passed on the first attempt, standalone/frozen/native macOS checks and four artifacts verified. [Manual ARM acceptance of `ecb75a2` on 5 million rows](docs/manual-checks/2026-12-15-arm64-external-reload-ecb75a2.md): filter/sort retention, edit protection, declining Reload, active Reload cancellation, successful retry and normal Quit passed. [Fresh acceptance of the exact `90e5fe0`](docs/manual-checks/2026-12-15-arm64-external-reload-90e5fe0.md) repeated these workflows on a new 5 million × 8 working copy — PASS |

This milestone is complete and included in public release v0.2.1.

<a id="стабилизация-после-ci--2026-12-12"></a>

## Post-CI stabilization — 2026-12-12

The stabilization plan following report `66359b5` covered observed failures and diagnostics. All three milestones are complete; their results are included in v0.2.1.

| Order | Milestone | Acceptance criteria | Status |
| --- | --- | --- | --- |
| 1 | [`stabilize-csv-replace-preview`](openspec/changes/archive/2026-12-12-stabilize-csv-replace-preview/proposal.md) | The replacement integration check waits for the actual background task; controlled regressions verify UI responsiveness, cancellation, no late result and error diagnostics while preserving checks of all rows, edits and a single Undo operation. | Closed; [10 targeted tests and 1235 tests in the full local run](openspec/changes/archive/2026-12-12-stabilize-csv-replace-preview/verification.md), [CI 0abdb24](https://github.com/wa-pis/csv-workbench/actions/runs/48869094939) passed on the first attempt and four standalone artifacts were verified; production behavior unchanged |
| 2 | [`diagnose-macos-window-focus`](openspec/changes/archive/2026-12-12-diagnose-macos-window-focus/proposal.md) | Record activation/focus changes and editor creation/closure in the Cocoa smoke test without cell text; retain assertions, native traversal and the 60 s limit. Change behavior only for a proven defect. | Closed; [32 targeted tests and 1247 tests in the full non-native local run](openspec/changes/archive/2026-12-12-diagnose-macos-window-focus/verification.md), [CI 672f453](https://github.com/wa-pis/csv-workbench/actions/runs/48874372185) passed on all four platforms on the first attempt, source/frozen Cocoa checks and four artifacts verified; the cause of the historical deactivation remains unknown |
| 3 | [`triage-macos-launch-failures`](openspec/changes/archive/2026-12-12-triage-macos-launch-failures/proposal.md) | Correlate only CSV Workbench logs and crash reports; fix a reproducible defect with a regression test or preserve specific observations and limits without claiming that an unknown cause is fixed. | Closed as a limited investigation; the [snapshot of ten launches](openspec/changes/archive/2026-12-12-triage-macos-launch-failures/verification.md) and newly observed end of PID 61815 are recorded separately; [CI ee45eeb](https://github.com/wa-pis/csv-workbench/actions/runs/48877668345) passed on all four platforms on the first attempt. No reproducible defect was found; the cause of the OS alert remains unknown |

The three milestones in this finite plan are closed in OpenSpec; changes were pushed to main, and CI for the exact commits and standalone artifacts for four platforms were verified. Documentation closure and final CI checks are complete.

<a id="после-v020--диагностика-macos"></a>

## After v0.2.0 — macOS diagnostics

| Milestone | Acceptance criteria | Status |
| --- | --- | --- |
| [`diagnose-macos-app-lifecycle`](openspec/changes/archive/2026-12-09-diagnose-macos-app-lifecycle/proposal.md) | Early stdlib logging of startup/Qt/window/aboutToQuit/main_returned and a separate atexit process_exit event; safe Python hooks, native faulthandler and retention of ten inactive runs while preserving active runs. Unit tests and real isolated normal/uncaught/abort subprocesses; filesystem errors do not prevent the application from working. | Closed; [verification](openspec/changes/archive/2026-12-09-diagnose-macos-app-lifecycle/verification.md), [four-platform CI 3728611](https://github.com/wa-pis/csv-workbench/actions/runs/48280957589) and [manual ARM lifecycle acceptance](docs/manual-checks/2026-12-09-arm64-app-lifecycle.md) passed: two normal exits and reopening, with logs and PIDs verified. Included in public v0.2.1 packages. The cause of the earlier OS alert was not established |

Additional [verification of the exact ARM package 66359b5](docs/manual-checks/2026-12-09-arm64-app-lifecycle-66359b5.md) is complete: offscreen and two Cocoa self-tests passed; earlier focus failures remain recorded in the report. After the user performed Quit, all seven events and disappearance of the PID were confirmed; reopening created a new process and a separate log. This run did not include visual CUA acceptance.

This milestone collects evidence about the next launch/failure rather than claiming an unconfirmed fix; absence of process_exit is not proof of a crash. The subsequent stabilization plan above is also complete.

<a id="v02-повседневная-работа-с-csv"></a>

## v0.2: everyday CSV work

<a id="завершение-v02--план-закрыт"></a>

### Completing v0.2 — plan closed

The v0.2 completion plan included verification, large-file optimization and release v0.2.0. Work was completed through OpenSpec with tests, commit/push and CI for exact commits on four platforms; the cancelled check was excluded from the plan. Automation stopped after this finite plan was complete.

| Order | Milestone | Acceptance criteria | Status |
| --- | --- | --- | --- |
| 1 | [`cache-mixed-csv-normalization`](openspec/changes/archive/2026-12-08-cache-mixed-csv-normalization/proposal.md) | Faster initial strict normalization and rereading without a full pass; bounded revision/format-aware cache, leases, cancellation and cleanup; time/RSS/TMP on 5/20 million rows. | Closed; [measurements](openspec/changes/archive/2026-12-08-cache-mixed-csv-normalization/benchmarks.md), 1151 local tests and [four-platform CI](https://github.com/wa-pis/csv-workbench/actions/runs/48081090417) |
| 2 | [`bound-csv-distinct-memory`](openspec/changes/archive/2026-12-08-bound-csv-distinct-memory/proposal.md) | Reduce peak memory in the value filter and unique operation for millions of distinct values, preserving edits/Unicode/NULL/empty/frequencies/cancellation; unit tests and 5/20 million-row measurements at low and high cardinality. | Closed; [14 measurements](openspec/changes/archive/2026-12-08-bound-csv-distinct-memory/benchmarks.md), 1196 local tests; [CI for the exact `156a161`](https://github.com/wa-pis/csv-workbench/actions/runs/48087899467) succeeded on four platforms after retrying the ARM job |
| 3 | [`use-stable-macos-qt`](openspec/changes/archive/2026-12-08-use-stable-macos-qt/proposal.md) | Replace the temporary snapshot with verified stable PySide6 containing the Accessibility fix; source/frozen Cocoa and Intel/ARM CI alongside Windows/Linux. | Closed; [CI `156a161`](https://github.com/wa-pis/csv-workbench/actions/runs/48087899467) succeeded on four platforms, including source/frozen Cocoa on both macOS architectures; [verification and artifacts](openspec/changes/archive/2026-12-08-use-stable-macos-qt/verification.md) |
| 4 | [`accept-csv-value-filter-and-sql`](openspec/changes/archive/2026-12-09-accept-csv-value-filter-and-sql/proposal.md) | Verify the exact standalone Apple Silicon build: value filter/edits/cancellation, SQL popup/Undo/history/restart; preserve the actual report. | Closed; [manual acceptance on December 9](docs/manual-checks/2026-12-09-arm64-filter-sql.md): filter/edits/pages, SQL popup through the button and history on 5 million rows; active cancellation separately on 20 million, no late result, Retry, navigation and cleanup. Cancellation on 5 million was not observed; popup geometry/Ctrl+Space were not confirmed. The [SQL-with-edits fix](openspec/changes/archive/2026-12-09-allow-sql-with-unsaved-edits/verification.md) was verified in CI app `36c93f8`; both CSVs remained unchanged and settings were restored |
| 5 | [`verify-macos-voiceover`](openspec/changes/archive/2026-12-15-verify-macos-voiceover/cancellation.md) | Full real VoiceOver: regular/pinned cell, editor, filter, SQL popup and focus restoration. | **Cancelled by the user on 2026-12-15** and excluded from the plan; will not resume automatically. The check was not performed |
| 6 | [`release-v0-2-0`](openspec/changes/archive/2026-12-09-release-v0-2-0/proposal.md) | After verification, publish v0.2.0 with release notes and standalone packages for four platforms; update README/roadmap. | Closed; [v0.2.0 published](https://github.com/wa-pis/csv-workbench/releases/tag/v0.2.0), four-platform CI `cb1a513` and all public downloads/SHA-256 verified; [release log](docs/releases/v0.2.0-verification.md). VoiceOver was not tested |

The references are [Edit as Table in IntelliJ IDEA](https://www.jetbrains.com/help/idea/editing-csv-and-tsv-files.html) and the [DataGrip data editor](https://www.jetbrains.com/help/datagrip/data-editor-and-viewer.html). Cell and range editing, row operations, Undo/Redo, multi-column sorting with Alt, filters, visible-column selection and CSV/TSV export are already available. Large-file work retains a bounded buffer and cancellable background operations.

| Order | OpenSpec change | Acceptance criteria | Status |
| --- | --- | --- | --- |
| 1. Large files in tabs | [`large-csv-multitab-performance`](openspec/changes/archive/2026-11-16-large-csv-multitab-performance/proposal.md) | Sorting and unique do not block tab switching. Cancellation applies to active and queued tasks. [Measurements on 5 and 20 million rows](BENCHMARK.md#v02-sorting-and-unique-values-in-two-tabs). | Closed |
| 2. Go to row | [`go-to-csv-row`](openspec/changes/archive/2026-11-18-go-to-csv-row/proposal.md) | Go to a numbered row in the current view with background loading and a bounded buffer. | Closed; covered by tests |
| 3. Table search | [`find-in-csv-view`](openspec/changes/archive/2026-11-18-find-in-csv-view/proposal.md) | Ctrl/⌘+F, highlighting and navigation in both directions across the entire current view with edits. Cancellation leaves the table in place. | Closed; tests and last-row search on 20 million rows |
| 4. Value editor | [`edit-csv-cell-value`](openspec/changes/archive/2026-11-18-edit-csv-cell-value/proposal.md) | Shift+Enter opens a multiline editor. Confirmation adds one Undo operation, Escape cancels the edit, and Save and Export preserve line breaks. | Closed; covered by tests |
| 5. Column management | [`manage-csv-columns`](openspec/changes/archive/2026-11-18-manage-csv-columns/proposal.md) | Hide from the header, search, restore and drag columns. Sessions store the layout; export follows it, while Save preserves the file's original order. | Closed; covered by tests |
| 6. Quick cell filter | [`quick-filter-csv-values`](openspec/changes/archive/2026-11-18-quick-filter-csv-values/proposal.md) | Exact comparison from the context menu, individual condition removal in Selection; one predicate for the table, unique and export, including empty values. | Closed; covered by tests |

The core v0.2 feature milestones, verification and performance improvements in the completion plan above are done.

<a id="фильтр-значений-столбца--реализован-2026-12-08"></a>

## Column value filter — implemented 2026-12-08

| OpenSpec change | Acceptance criteria | Status |
| --- | --- | --- |
| [`filter-csv-column-values`](openspec/changes/archive/2026-12-08-filter-csv-column-values/proposal.md) | Header popup: search, multiple exact values, separate NULL/empty and frequencies across the entire current view with edits. Pages of up to 200 values, background processing, cancellation and stale-response protection; checks persist across searches/pages. Groups apply to unique/export and are saved in sessions/recovery. | Closed; [verification and limitations](openspec/changes/archive/2026-12-08-filter-csv-column-values/verification.md), [5/20 million-row measurements](openspec/changes/archive/2026-12-08-filter-csv-column-values/benchmarks.md) |

120 unit tests were added; the final local run excluding the single native Cocoa test was **915 passed / 40.64 s**. The local native retry did not acquire window focus, but [CI `41056fe`](https://github.com/wa-pis/csv-workbench/actions/runs/48023408464) passed on all four platforms: source and frozen Cocoa on both macOS architectures and frozen smoke tests everywhere; manual acceptance of the new filter had not been performed at that milestone. Subsequent [filter and SQL acceptance](docs/manual-checks/2026-12-09-arm64-filter-sql.md) was completed on December 9. On 20 million rows / 8 columns with half the rows filtered in, counting four distinct values takes 5.61 s / 193 MiB RSS; 10 million distinct values take 6.98 s / 1159 MiB RSS / 251 MiB temporary disk. Active cancellation took 1.73 ms and temporary files were removed. Removing an unnecessary sort before GROUP BY lowered low-cardinality peak RAM from 698 to 193 MiB. Further memory reduction for millions of distinct values is covered by the completed [`bound-csv-distinct-memory`](openspec/changes/archive/2026-12-08-bound-csv-distinct-memory/proposal.md).

<a id="sql-автодополнение-и-история--закрыт-2026-12-08"></a>

## SQL completion and history — closed 2026-12-08

| OpenSpec change | Acceptance criteria | Status |
| --- | --- | --- |
| [`complete-csv-sql-queries`](openspec/changes/archive/2026-12-08-complete-csv-sql-queries/proposal.md) | Ctrl+Space and a button complete SQL from the known schema without reading the CSV: `csv_data`, keywords and quoted column names, up to 100 suggestions. Local history of the 50 most recent distinct Run attempts persists across restarts; loading, deleting and clearing history do not execute SQL. Existing background execution, cancellation and the SELECT-only backend are preserved. | Closed; 151 new tests, [verification](openspec/changes/archive/2026-12-08-complete-csv-sql-queries/verification.md), [suggestion overhead](openspec/changes/archive/2026-12-08-complete-csv-sql-queries/benchmarks.md) and [four-platform CI](https://github.com/wa-pis/csv-workbench/actions/runs/48027340932) |

The implementation was published to `main` as commit `77e7842`: locally **1066 passed / 38.87 s**; Windows/Linux CI had 1066 passed and one Cocoa-only skip, and both macOS architectures had 1067 passed. Standalone packages, frozen smoke tests and native macOS checks passed. Suggestions over 4000/40,000 columns take a median 0.089–1.077 ms without reading the CSV. Manual [SQL editor and filter acceptance](docs/manual-checks/2026-12-09-arm64-filter-sql.md) was completed on December 9; the report states its actual coverage. The v0.2 completion plan is done.

<a id="этапы-редактора--завершены-2026-12-05"></a>

## Editor milestones — completed 2026-12-05

These milestones were implemented through OpenSpec with separate commits and unit tests. Large-view operations were checked for bounded memory, background execution, cancellation and resource use. The five core milestones approved on December 5 and three subsequent fixes are complete; the completed value-filter and SQL-editor milestones are described above.

| Order | OpenSpec change | Acceptance criteria | Status |
| --- | --- | --- | --- |
| 1 | `browse-export-sql-results` | Separate SQL result tab; incremental loading of all rows, result search and atomic export of the entire result to CSV/JSON/Markdown. One immutable disk-backed result, cancellation and a bounded buffer. | Done, 2026-12-05 |
| 2 | `virtual-csv-selection` | Ranges and entire columns beyond the buffer; aggregates, export and bulk edits use the whole selection with filters, sorting and edits, as one Undo operation. | Done, 2026-12-05 |
| 3 | `review-unsaved-csv-changes` | Paged review of unsaved edits with original/new values, navigation to the cell and selective reversion as one Undo operation without undoing other edits. | Done, 2026-12-05 |
| 4 | `editable-csv-record-panel` | Side panel for the current row: field search, editing with shared history, NULL/empty and row navigation without losing focus/edits. | Done, 2026-12-05 |
| 5 | `structured-csv-value-editor` | Highlighting, explicit validation and JSON/XML formatting in the multiline editor; confirmation creates one Undo operation, Escape leaves the original value. | Done, 2026-12-05 |

<a id="исправления-после-ручной-проверки--2026-12-06"></a>

### Fixes after manual verification — 2026-12-06

| Order | OpenSpec change | Acceptance criteria | Status |
| --- | --- | --- | --- |
| 1 | [`accept-mixed-csv-line-endings`](openspec/changes/archive/2026-12-06-accept-mixed-csv-line-endings/proposal.md) | Headerless CSV with mixed CR/LF/CRLF is read consistently in preview, schema detection and queries, preserving embedded line breaks, Unicode and NULL/empty. [5/20 million-row measurements](openspec/changes/archive/2026-12-06-accept-mixed-csv-line-endings/benchmarks.md). | Closed; four-platform CI |
| 2 | [`fit-sql-row-number-gutter`](openspec/changes/archive/2026-12-06-fit-sql-row-number-gutter/proposal.md) | The complete final SQL row number for 5/20 million rows fits in the header with the existing bounded buffer and without reading the full result. [Verification](openspec/changes/archive/2026-12-06-fit-sql-row-number-gutter/verification.md). | Closed; four-platform CI |
| 3 | [`close-duckdb-cancel-start-race`](openspec/changes/archive/2026-12-06-close-duckdb-cancel-start-race/proposal.md) | Cancellation between the final check and DuckDB startup is not lost; the notifier finishes before the connection closes, and the normal path creates no thread. | Closed; four-platform CI |

[CI `cce885d`](https://github.com/wa-pis/csv-workbench/actions/runs/47628928515) confirmed the first two fixes on all four platforms: 795 tests on both macOS architectures, 794 and one Cocoa-only skip on Windows/Linux, frozen smoke tests everywhere and native Cocoa on macOS. The first run, `7f18d59`, exposed a timeout in the old completion-cancellation test on ARM. The race was fixed in a separate third milestone without increasing the timeout; [CI `e0a6064`](https://github.com/wa-pis/csv-workbench/actions/runs/47629901797) passed on all four platforms, including frozen smoke tests and native Cocoa.

**[Manual Apple Silicon verification of `3a07bb1`, 2026-12-07](docs/manual-checks/2026-12-07-arm64-mixed-sql-completion.md) passed:** the headerless CSV opened all six records with mixed CR/LF/CRLF, preserving exact embedded line breaks and NULL/empty. In a 5 million-row result, the full number `5000000` is visible without truncation and the width remains after returning to the beginning. Completion was cancelled during an active search over 5 million rows; the growing temporary file was deleted, and a new completion request and arrow-key navigation worked. Source SHA-256 hashes were unchanged. This was a GUI check in a normal window on 5 million rows; the exact DuckDB start race is covered by a regression, and no separate 20 million-row GUI run was performed.

**[Repeat verification of the exact Apple Silicon CI build `539271b`, 2026-12-07](docs/manual-checks/2026-12-07-arm64-mixed-sql-completion.md#повтор-539271b) also passed:** the same six mixed-line-ending records and exact line breaks, full SQL row number `5000000`, active completion cancellation with partial Parquet cleanup, a new search and arrow-key navigation after cancellation. Sources were unchanged; GUI coverage remained the same.

**[Repeat verification of the exact Apple Silicon CI build `d170de8`, 2026-12-08](docs/manual-checks/2026-12-07-arm64-mixed-sql-completion.md#повтор-d170de8) passed:** mixed CR/LF/CRLF and exact embedded line breaks across six records, full SQL row number `5000000` with a 200-row buffer, active completion cancellation with removal of growing Parquet. A new search and navigation after cancellation worked, and source SHA-256 hashes were unchanged. A normal window and a 5 million-row CSV were checked; coverage remained the same.

**Portability verification, 2026-12-05:** the initial `4d2e81d` matrix passed Linux and both macOS architectures, including native Accessibility. Windows revealed retained SQLite cursors after cancellation and result closure; `close-cancelled-wide-selection-readers` closes cursors before closing the connection and removing scratch data, without suppressing cleanup errors. Ten regressions were added, including a retained traceback; the JSON check explicitly reads UTF-8. Locally, 764 tests passed (Cocoa is checked in CI); the [repeat `d958039` matrix](https://github.com/wa-pis/csv-workbench/actions/runs/47513134473) passed Windows, Linux, macOS Intel and Apple Silicon. Time/RAM/disk measurements for large selections are recorded in the first two milestone reports; measurements were not repeated after changing only cursor-close order.

**Manual Apple Silicon verification, 2026-12-05:** [five-feature report](docs/manual-checks/2026-12-05-arm64-workbench-features.md) on a 5 million-row / 508 MiB CSV. The CI build was checked for the SQL tab and full export, virtual selection and aggregates, filling 1200 rows, edit review and selective reversion, the record panel, JSON/XML, cancellation of SQL/aggregates/bulk edits/JSON export, and Undo/Redo. Both complete CSV exports were independently compared across all 5 million records; the source CSV was unchanged. The SQL-target visibility failure found in that run was fixed by [`show-sql-navigation-target`](openspec/changes/archive/2026-12-05-show-sql-navigation-target/proposal.md), with a viewport regression added. The [fix matrix `4b5fc5d`](https://github.com/wa-pis/csv-workbench/actions/runs/47517309271) passed all four platforms. **[Manual repeat on the new Apple Silicon CI build, 2026-12-06](docs/manual-checks/2026-12-06-arm64-sql-navigation.md) passed:** the final SQL row and backward search from the end immediately show the target cell; arrow keys cross unloaded 200/201 and 600/601 boundaries. Untested additional cases and visual polish are listed in the reports.

**Other completed features:** [`pin-csv-columns`](openspec/changes/archive/2026-11-18-pin-csv-columns/proposal.md) is closed. Columns can be pinned to the left from the header menu; settings persist in the session.

[`csv-record-view`](openspec/changes/archive/2026-11-18-csv-record-view/proposal.md) is closed. The record view shows the current row's visible fields with unsaved edits.

[`transpose-csv-range`](openspec/changes/archive/2026-11-18-transpose-csv-range/proposal.md) is closed. View a transposed rectangular range of up to 10,000 cells with current edits without loading more of the CSV.

[`csv-text-preview`](openspec/changes/archive/2026-11-18-csv-text-preview/proposal.md) is closed. The Table/Text switch displays the first 128 Ki characters of the saved file in the selected encoding; reading runs in the background and table edits are retained.

[`csv-clipboard-formats`](openspec/changes/archive/2026-11-18-csv-clipboard-formats/proposal.md) is closed. Copy As supports TSV, CSV, JSON and Markdown with current edits; limits are 10,000 cells and 4 MiB.

[`export-json-markdown`](openspec/changes/archive/2026-11-18-export-json-markdown/proposal.md) is closed. Streaming export of the entire view to JSON and Markdown, including unloaded rows and edits; cancellation preserves the existing destination file.

[`compare-csv-by-key`](openspec/changes/archive/2026-11-18-compare-csv-by-key/proposal.md) is closed. Compare saved CSVs by a unique nonempty key: added, removed and changed records, before/after values, a disk-backed result and background page reading. Column-name sets must match; their order may differ.

[`recover-unsaved-csv-edits`](openspec/changes/archive/2026-11-18-recover-unsaved-csv-edits/proposal.md) is closed. A background journal stores unsaved edits separately from the CSV; recovery is offered at startup, with source-revision checks, Undo/Redo history and row operations. Tests cover abrupt process termination, multiple tabs and write failures.

[`replace-in-csv-view`](openspec/changes/archive/2026-11-20-replace-in-csv-view/proposal.md) is closed. Find and replace the first/all matches across the entire current view with edits: preview, cancellation, stale-plan detection and one Undo/Redo step. Preview is limited to 100 cells; application covers all discovered changes.

[`disk-backed-csv-edits`](openspec/changes/archive/2026-11-20-disk-backed-csv-edits/proposal.md) is closed. Disk-backed edits and Undo/Redo, streaming bulk replacement, Parquet for queries and recovery without loading every cell into RAM. [Measurements on 5 and 20 million rows](openspec/changes/archive/2026-11-20-disk-backed-csv-edits/benchmarks.md).

The core milestones are complete. All four table-interaction polish milestones are also complete (below).

Database connections, database import and IDE features are outside this plan.

Cell keyboard-menu focus fix: [`fix-csv-cell-menu-focus`](openspec/changes/archive/2026-11-21-fix-csv-cell-menu-focus/proposal.md) — complete; 235 tests passed.

macOS diagnostics and real-popup verification: [`diagnose-macos-cell-menu`](openspec/changes/archive/2026-11-21-diagnose-macos-cell-menu/proposal.md) — closed; 243 tests passed. [Manual Apple Silicon acceptance](openspec/changes/archive/2026-11-21-diagnose-macos-cell-menu/manual-validation.md) of CI build `3a52c0c` on November 21, 2026 confirmed all four cases on a 5 million-row CSV: regular and pinned cells, each before and during editing. An actual QMenu was confirmed by the Down/Enter and Escape delivery log.

<a id="полировка-таблицы-по-сценариям-jetbrains"></a>

## Table polish based on JetBrains workflows

[Comparison, sources and intentional differences](GRID_POLISH.md). All four milestones were implemented through OpenSpec and verified with unit tests.

| Order | OpenSpec change | Acceptance criteria | Status |
|---|---|---|---|
| 1 | `polish-csv-keyboard-navigation` | Arrow keys, Tab and page navigation cross buffer boundaries; Go to Row supports column:row | [Complete](openspec/changes/archive/2026-11-20-polish-csv-keyboard-navigation/proposal.md) |
| 2 | `polish-csv-selection` | Select Row/Column and Extend/Shrink, clear selection boundaries and size | [Complete](openspec/changes/archive/2026-11-21-polish-csv-selection/proposal.md) |
| 3 | `polish-csv-cell-editing` | Enter/F2, double-click, Enter/Escape and one Undo operation | [Complete](openspec/changes/archive/2026-11-21-polish-csv-cell-editing/proposal.md) |
| 4 | `polish-csv-context-menus` | Shared Edit actions, correct right-click target, Menu/Shift+F10 | [Complete](openspec/changes/archive/2026-11-21-polish-csv-context-menus/proposal.md) |

<a id="автодополнение-значений-ячейки"></a>

## Cell value completion

Milestone [`complete-csv-cell-values`](openspec/changes/archive/2026-11-21-complete-csv-cell-values/proposal.md) is **closed**. Reference: [DataGrip column value completion](https://www.jetbrains.com/help/datagrip/settings-tools-database-data-views.html). Particularly useful for categories, statuses and other repeated text values.

Implemented and covered by unit tests:

- Complete Value in the editor for regular and pinned cells; Ctrl+Space where the OS does not intercept the shortcut. The menu command is available regardless of the system keyboard layout.
- Literal-prefix suggestions from the same column across the entire current view, including unloaded rows and unsaved edits. Empty prefixes are allowed; duplicates are removed, ordering is deterministic, and at most 100 suggestions are shown with an indication of the limit.
- Search runs in the background with bounded memory; closing the editor or changing the prefix or view cancels/invalidates the previous request. Results cannot be applied to another cell or tab.
- Arrow keys select a suggestion and accepting it inserts it into the editor; only confirming the cell creates a single Undo operation. Escape closes suggestions without committing the edit.
- Unit tests cover filtered/sorted views, edits, Unicode, pinned columns, cancellation and stale responses. Separate measurements on 5 and 20 million rows check time, peak RAM and temporary disk at low and high column cardinality.

[Measurements on 5 and 20 million rows](openspec/changes/archive/2026-11-21-complete-csv-cell-values/benchmarks.md): on 20 million rows, category took 3.42 s / 275 MiB RSS / 0.58 MiB temporary disk; id took 6.66 s / 410 MiB / 93.5 MiB. Active-query cancellation took about 2 ms in this run.

Selection aggregates were implemented by `aggregate-csv-selection` (below). Virtual range selection beyond the 600-row buffer and its aggregates were implemented in [`virtual-csv-selection`](openspec/changes/archive/2026-12-05-virtual-csv-selection/proposal.md). Both milestones are closed.

<a id="история-v01"></a>

## v0.1 history

| Milestone | OpenSpec change | Acceptance criteria | Status |
| --- | --- | --- | --- |
| 1. Preview | [`open-csv-preview`](openspec/changes/archive/2026-11-14-open-csv-preview/proposal.md) | `uv run csv-workbench` opens a window; a local CSV can be opened and paged through without loading the entire table into the GUI. | Closed; verified on macOS |
| 2. View queries | [`filter-sort-csv`](openspec/changes/archive/2026-11-14-filter-sort-csv/proposal.md) | Visual filtering and sorting apply to the entire dataset; users can keep only the columns they need. | Closed; covered by tests |
| Scrolling preview | [`lazy-csv-preview`](openspec/changes/archive/2026-11-14-lazy-csv-preview/proposal.md) | Background incremental loading on scroll and file statistics. | Closed; covered by tests |
| 3. Export (v0.1) | [`export-csv-view`](openspec/changes/archive/2026-11-14-export-csv-view/proposal.md) | All rows of the current view are exported to a separate CSV in the specified order, including rows not yet loaded into the table. The main workflow is verified on three OSes. | Closed; export workflow passed CI on three OSes |
| 4. Large files | [`scale-csv-operations`](openspec/changes/archive/2026-11-14-scale-csv-operations/proposal.md) | The interface responds during heavy operations and they can be cancelled; time, RAM and temporary-disk measurements on small and multi-gigabyte CSVs are published. | Closed; [macOS measurements](BENCHMARK.md) |
| 5. Distribution | [`package-desktop-app`](openspec/changes/archive/2026-11-14-package-desktop-app/proposal.md) | A standalone build runs without installing Python on each of the three OSes. | Closed; builds and binary verification passed CI on three OSes |

**Large CSV support in v0.1.0:** [`large-csv-sort-and-distinct`](openspec/changes/archive/2026-11-14-large-csv-sort-and-distinct/proposal.md). Opening a 5 million-record CSV, a 20 million-row control run, whole-view sorting and unique values with frequencies. Implemented a 600-row buffer, disk-backed sort results and unique values. [5 and 20 million-row measurements](BENCHMARK.md) confirmed lower peak RAM after adopting Polars: sorting used 941 MiB and unique IDs used 402 MiB on the wide 20 million-row file.

AND/OR conditions: [`combine-csv-filters`](openspec/changes/archive/2026-11-14-combine-csv-filters/proposal.md) is closed.

SQL preview: [`preview-selection-sql`](openspec/changes/archive/2026-11-14-preview-selection-sql/proposal.md) is closed.

SQL editor: [`query-csv-with-sql`](openspec/changes/archive/2026-11-14-query-csv-with-sql/proposal.md) is closed.

Saved sessions: [`save-csv-session`](openspec/changes/archive/2026-11-14-save-csv-session/proposal.md) is closed.

Transformation pipelines: [`reusable-csv-transformations`](openspec/changes/archive/2026-11-14-reusable-csv-transformations/proposal.md) is closed. Data processing already uses DuckDB and Polars. Support for additional input formats is not included in the approved plan.

CSV saving and edit history: [`save-and-undo-csv`](openspec/changes/archive/2026-11-15-save-and-undo-csv/proposal.md) is closed.

Range and row operations: [`edit-csv-ranges-and-rows`](openspec/changes/archive/2026-11-15-edit-csv-ranges-and-rows/proposal.md) is closed.

Header controls and multi-column sorting: [`column-header-controls`](openspec/changes/archive/2026-11-15-column-header-controls/proposal.md) is closed.

macOS Intel build: [`package-macos-intel`](openspec/changes/archive/2026-11-15-package-macos-intel/proposal.md) is closed; [CI](https://github.com/wa-pis/csv-workbench/actions/runs/43642899420) confirmed Windows x64, Linux x64, macOS x64 and macOS ARM64 builds.

Open-format configuration and CSV/TSV preview: [`configure-csv-format`](openspec/changes/archive/2026-11-15-configure-csv-format/proposal.md) is closed.

Manual encoding and quote-character selection: [`csv-encoding-and-quote`](openspec/changes/archive/2026-11-15-csv-encoding-and-quote/proposal.md) is closed.

CSV/TSV export format settings: [`configure-csv-export`](openspec/changes/archive/2026-11-15-configure-csv-export/proposal.md) is closed.

Open and export format presets: [`csv-format-presets`](openspec/changes/archive/2026-11-15-csv-format-presets/proposal.md) is closed.

CSV/TSV preset management: [`manage-csv-format-presets`](openspec/changes/archive/2026-11-15-manage-csv-format-presets/proposal.md) is closed.

CSV/TSV preset transfer through JSON: [`transfer-csv-format-presets`](openspec/changes/archive/2026-11-15-transfer-csv-format-presets/proposal.md) is closed.

Recent CSV/TSV files: [`recent-csv-files`](openspec/changes/archive/2026-11-15-recent-csv-files/proposal.md) is closed.

Recent-file management: [`manage-recent-csv-files`](openspec/changes/archive/2026-11-15-manage-recent-csv-files/proposal.md) is closed.

Drag-and-drop CSV/TSV opening: [`drop-csv-files`](openspec/changes/archive/2026-11-15-drop-csv-files/proposal.md) is closed.

CSV/TSV tabs: [`tabbed-csv-documents`](openspec/changes/archive/2026-11-16-tabbed-csv-documents/proposal.md) is closed.

Saving and restoring tabs: [`workspace-csv-sessions`](openspec/changes/archive/2026-11-16-workspace-csv-sessions/proposal.md) is closed.

The roadmap defines order and acceptance criteria. Each milestone starts with a proposal, scenarios, design and task list in `openspec/changes/`. After implementation and verification, the change is archived and the agreed behavior becomes part of `openspec/specs/`.


macOS Accessibility fix: [`fix-macos-table-accessibility`](openspec/changes/archive/2026-11-22-fix-macos-table-accessibility/proposal.md) is complete. The upstream Qt defect was reproduced before the fix; an official snapshot with Qt 6.12.1 was pinned for macOS at that time. A native regression is included in standalone builds; manual verification of suggestions, edits, Undo and active cancellation on 20 million rows passed without crashes. The move to published stable PySide6 6.12.1 was closed by [`use-stable-macos-qt`](openspec/changes/archive/2026-12-08-use-stable-macos-qt/proposal.md); source/frozen Cocoa passed on Intel and Apple Silicon, while full real VoiceOver verification was not performed.

<a id="проверка-значений-столбцов"></a>

## Column value validation

[`validate-csv-cell-values`](openspec/changes/archive/2026-11-22-validate-csv-cell-values/proposal.md) is closed: text/integer/number/date/boolean types, nullable rules, local highlighting and error explanations; rules are saved per tab. Cancellable background validation of the entire view includes configured hidden columns, unloaded rows and edits. NULL and empty strings remain distinct during reading, editing, Undo/Redo, Save and Export. Covered by unit tests. [Manual verification of standalone Apple Silicon build b25a343 on 2026-11-23](openspec/changes/archive/2026-11-22-validate-csv-cell-values/manual-check.md) passed on 5 million rows / 182,777,804 bytes: types and highlighting, NULL/empty in the main table, a complete pass (4 expected errors), active cancellation and restoration of all rules/nullable settings from the workspace. A repeat pass after restoration produced the same 4 errors. No crashes or visible freezes were observed; new peak-RAM/disk measurements were not performed.

[`distinguish-preview-null-empty`](openspec/changes/archive/2026-11-23-distinguish-preview-null-empty/proposal.md) is closed: the format-preview issue found during manual verification was fixed. Preview distinguishes NULL and `""` with manually selected delimiter, encoding and quotes, including single-column files and setting changes. The fix is covered by backend/UI unit tests. [Manual verification of standalone Apple Silicon build 0419d57 on 2026-11-23](openspec/changes/archive/2026-11-23-distinguish-preview-null-empty/manual-check.md) passed: NULL and empty strings are distinct; switching delimiters `,` ↔ `;` and quotes `"` ↔ `'` immediately updates the preview, including switching back. No crashes were observed. TSV, other encodings and other OSes were not checked in this manual run.

<a id="агрегаты-выделения"></a>

## Selection aggregates

[`aggregate-csv-selection`](openspec/changes/archive/2026-11-24-aggregate-csv-selection/proposal.md) is closed: a command in Edit/the cell menu, a bottom panel for count/NULL/empty/numeric/skipped and numeric sum/average/min/max. Calculation includes edits in regular and pinned columns, runs in the background with cancellation and discards stale results. Overlapping ranges do not count cells twice; sum/average arithmetic uses 38 significant decimal digits. Covered by backend/UI unit tests. The original milestone covered selected cells in the current buffer; virtual ranges across the entire CSV were added by the completed [`virtual-csv-selection`](openspec/changes/archive/2026-12-05-virtual-csv-selection/proposal.md). A manual standalone-build run was outside the original milestone.

Manual Apple Silicon aggregate verification of `ab1e08f` on 2026-11-24: [report](openspec/changes/archive/2026-11-24-aggregate-csv-selection/manual-check.md). On 5 million rows, NULL/empty, numeric aggregates and unsaved edits in regular and pinned cells were confirmed. Active cancellation was not confirmed manually: on an additional 600 × 2000 table, a macOS Accessibility request blocked the main thread before aggregation started. The Accessibility traversal defect found in that run and repeat cancellation verification were closed by the next milestone below.


Wide-table macOS fix: [`bound-macos-csv-accessibility`](openspec/changes/archive/2026-11-25-bound-macos-csv-accessibility/proposal.md) **closed on 2026-11-25**. Accessibility is bounded to the visible area, with individual cells, focus, an editor and pinned columns. 323 tests passed, including real Cocoa traversal; the standalone Apple Silicon build was checked manually. On 600 × 2000, selection and complete aggregation of 1.2 million cells were confirmed without the previous freeze; on a CSV containing numeric-looking text (242,410,890 bytes), Cancel stopped calculation twice with `Selection aggregation cancelled`. No late result appeared; cell selection, scrolling and a new calculation worked. [Report and limitations](openspec/changes/archive/2026-11-25-bound-macos-csv-accessibility/manual-check.md): macOS uses AXGroup/AXCell instead of AXTable; the full VoiceOver workflow was not checked. The 4000-column opening failure found then and subsequent wide-view operations were fixed in separate milestones below; independent wide-file comparison and SQL paths were later verified by `scale-wide-csv-sql-and-compare` below.

Repeat manual Apple Silicon verification from CI for `1223514` on 2026-11-25 **passed**: the same 600 × 2000 table confirmed active cancellation of 1.2 million cells, no late result, cell selection and Page Down after cancellation; a new one-cell calculation returned Count/Skipped text 1. The artifact, SHA-256 and window-control obstacles are recorded in the [report](openspec/changes/archive/2026-11-25-bound-macos-csv-accessibility/manual-check.md). [CI](https://github.com/wa-pis/csv-workbench/actions/runs/45484227211) successfully built Windows, Linux, macOS Intel and Apple Silicon.

<a id="потоковый-просмотр-широких-csv"></a>

## Streaming preview of wide CSVs

[`fix-wide-csv-import-memory`](openspec/changes/archive/2026-11-25-fix-wide-csv-import-memory/proposal.md) **closed on 2026-11-25**: source CSVs wider than 2048 columns are read in chunks by the standard CSV parser; the DuckDB budget remains 512 MiB. Verification covered pages and navigation to the end, cancellation, NULL/empty, Unicode, custom delimiters/quotes, encodings, headerless files and LF/CRLF/CR line endings. A nonempty preamble of a different width is explicitly rejected instead of displaying the header as data.

[Measurements](openspec/changes/archive/2026-11-25-fix-wide-csv-import-memory/benchmarks.md) on 600 × 4000 / 242,422,890 bytes: first page — 1.47 s / 672 MiB RSS, next page — 2.00 s / 680 MiB, end — 3.48 s / 820 MiB; observed temporary disk — 0–4 bytes. 345 tests passed, including the native Cocoa regression. This was backend verification, without a new standalone build or manual UI acceptance.

<a id="операции-широкой-выборки"></a>

### Wide-view operations

[`wide-csv-query-performance`](openspec/changes/archive/2026-11-25-wide-csv-query-performance/proposal.md) **closed on 2026-11-25**: complete row values are stored in SQLite; DuckDB receives only sort keys and identifiers. Filtered wide views are cached on disk and read in pages. Edits, insertions and deletions are applied before AND/OR, sorting and unique; stable identifiers, NULL/empty and consistent Unicode handling are preserved. Search, completion, replacement and value validation use the same path. Save writes the entire document in its original order regardless of filtering; export writes the current view. Cancellation and revision checks and atomic publication are preserved; ordinary CSV export also rejects source changes before publication.

[Measurements](openspec/changes/archive/2026-11-25-wide-csv-query-performance/benchmarks.md) on the same 600 × 4000 CSV: sorting — 3.60 s / 769 MiB RSS, with an edit — 3.46 s / 789 MiB, unique on a single-value column — 2.62 s / 652 MiB, Save with an inserted row — 4.09 s / 622 MiB. Sort preparation was cancelled in 5.5 ms. The DuckDB budget remained 512 MiB; observed temporary disk for sorting was about 237 MiB and for Save about 235 MiB, excluding the destination file. The full run had 398 tests in 22.69 s, including the native Cocoa regression; Ruff and strict OpenSpec validation passed. Standalone builds, manual UI acceptance and new 5/20 million-row measurements were outside this milestone.

Independent file-comparison and SQL-editor paths were verified separately in `scale-wide-csv-sql-and-compare` below. Virtual selection beyond 600 rows and its operations were implemented in [`virtual-csv-selection`](openspec/changes/archive/2026-12-05-virtual-csv-selection/proposal.md); the move to stable PySide6 was closed by `use-stable-macos-qt`.

<a id="ручная-приёмка-и-найденные-регрессии--2026-11-27"></a>

### Manual acceptance and discovered regressions — 2026-11-27

[Initial verification of CI build `3aaaa24`](openspec/changes/archive/2026-11-25-wide-csv-query-performance/manual-check.md) confirmed opening 600 × 4000, Unicode filtering, sorting, edits in rows 1 and 599, reordering after an edit, hiding a column, full Save As and view export. Files were checked separately: Save — 600 × 4000, export — 2 × 3999; the source was unchanged. Acceptance remained open at the time: edits were being overlaid twice on the unique table, and schema detection ran out of memory on 6000 × 4000 / 2,469,773,890 bytes. Active cancellation could not be confirmed on the smaller workload because operations finished first.

Fixes [`fix-projected-csv-edit-overlay`](openspec/changes/archive/2026-11-27-fix-projected-csv-edit-overlay/proposal.md), [`bound-wide-csv-schema-detection`](openspec/changes/archive/2026-11-27-bound-wide-csv-schema-detection/proposal.md) and [`keep-wide-csv-accessibility-responsive`](openspec/changes/archive/2026-11-27-keep-wide-csv-accessibility-responsive/proposal.md) **closed on 2026-11-27**. Derived tables are isolated from duplicate CSV edit overlays; schema detection and wide-file counting do not require full materialization; Accessibility finds focus directly. 420 tests passed in 27.61 s, including the strengthened native check; Ruff and OpenSpec passed. [CI `1b7832e`](https://github.com/wa-pis/csv-workbench/actions/runs/45897916923) passed Windows, Linux, macOS Intel and Apple Silicon.

[Manual acceptance of the exact ARM build `1b7832e`](openspec/changes/archive/2026-11-27-keep-wide-csv-accessibility-responsive/manual-check.md) on a **6000 × 4000 / 2.47 GB** CSV is complete: Cancel was pressed during active reading separately for unique and `n0 DESC` sorting; the previous view was retained. Navigation to row 6000 with expected values and back to the first cell, no late result, and a bounded 200–600-row buffer were confirmed. Unique included the control unsaved edit (`000001: 9`) without the erroneous overlay; Undo/Redo after returning to the CSV passed and the control edit was removed. The source file's SHA-256 was unchanged. Attempts that finished before cancellation was pressed were not counted as cancellation.

In fullscreen mode, CUA sometimes lost the window or returned an old frame; the user confirmed that arrow keys still worked in the table, and access was restored after reselecting the window. Navigation values were checked with fresh Record View/Value Editor views. Separate acceptance of fullscreen rendering, tab switching in this manual run, full VoiceOver and new 5/20 million-row measurements were not performed. Independent Windows permission-test fix `3f9d56f` was verified by [CI on all four platforms](https://github.com/wa-pis/csv-workbench/actions/runs/45891799570); that commit did not change application code.

<a id="native-проверка-macos-intel--закрыта-2026-11-27"></a>

### Native macOS Intel check — closed 2026-11-27

[`fix-intel-accessibility-smoke-timeout`](openspec/changes/archive/2026-11-27-fix-intel-accessibility-smoke-timeout/proposal.md) is **closed** after resolving two 60-second timeouts in CI `2cc02d7`. A sample of the exact Intel bundle and a counter-based regression confirmed expansion of a 400,000-cell range in `QTableView::selectionChanged`: two panes called `flags` 800,000 times to obtain the first index. On macOS, base repainting through `QAbstractItemView` and bounded Accessibility notifications are preserved, with flushed diagnostic phases and selection/Paint checks for both panes added. Other OSes use the previous handler; the 60 s limit and all native checks are retained.

[CI `db01999`](https://github.com/wa-pis/csv-workbench/actions/runs/45956278622) passed Windows, Linux, macOS Intel and Apple Silicon on the first attempt, including source and frozen Cocoa smoke tests on both macOS architectures. Locally, 425 tests, Ruff and strict OpenSpec validation passed; both macOS CI jobs also ran 425 tests. Frozen Intel reached cleanup in 8.73 s according to internal phases (excluding cold import/process startup), and ARM in 5.59 s; selectAll now calls `flags` 0 times, while navigation with a live worker calls it 5 times. Worker cancellation was confirmed. The [report with root cause, metrics and four artifacts](openspec/changes/archive/2026-11-27-fix-intel-accessibility-smoke-timeout/verification.md) distinguishes Rosetta diagnostics from actual Intel CI acceptance. This milestone did not include new manual GUI acceptance or full VoiceOver.

<a id="sql-и-сравнение-широких-csv--2026-11-29"></a>

### SQL and wide-CSV comparison — 2026-11-29

[`scale-wide-csv-sql-and-compare`](openspec/changes/archive/2026-11-29-scale-wide-csv-sql-and-compare/proposal.md) is **closed** for control aggregations, narrow SQL projection sorting, wide preview and saved-CSV comparison. SQL uses a lazy view over immutable Parquet chunks, an exact allowlist of internal files and the existing 512 MiB DuckDB budget; a single SELECT, CTE, self-join and result types are preserved. Comparison stores rows on disk in SQLite and performs an exact key merge, preserving NULL/empty, Unicode, categories and pages. The threshold accounts for the doubled result width. Both dialogs use a bounded Accessibility hierarchy.

[Before/after measurements on 600 × 4000 and 6000 × 4000](openspec/changes/archive/2026-11-29-scale-wide-csv-sql-and-compare/benchmarks.md): the previous SQL and comparison paths failed during loading. On the **2,469,779,891-byte** source, final SQL takes **34.29–34.62 s** including preparation, with peak RSS **748–1299 MiB** and observed temporary disk **928 MiB**. Comparison of two such files takes **74.18 s / 438 MiB RSS / 4738 MiB temporary disk**. All 200 × 4000 SQL-preview cells and three complete comparison rows of 8000 fields each were checked. Cancellation of SQL/compare reading took **11.6/27.2 ms** and active SQL/merging **23.7/134.4 ms**, including cleanup. All 16 final cases passed, temporary files were removed and input SHA-256 hashes were unchanged. The engine limit is not a bound on total process RSS.

**462 tests passed in 30.62 s**, including the real Cocoa smoke test; Ruff, lock-check and strict OpenSpec validation passed. During verification, native smoke setup was fixed: it selects the visible editor pane and waits for native keyboard focus before each case; AXTextField, an active worker and the 60 s limit are retained. This milestone did not include a new build, CI or manual GUI/VoiceOver acceptance.

Ordinary SQL sorting of all 4000 output columns (`SELECT * ... ORDER BY`) was fixed by the next milestone below. The rejection of headerless CSVs with mixed line endings inside/outside quotes reproduced at that time was fixed in [`accept-mixed-csv-line-endings`](openspec/changes/archive/2026-12-06-accept-mixed-csv-line-endings/proposal.md): a strict temporary fallback preserves values without modifying the source. [Measurements and remaining normalization cost](openspec/changes/archive/2026-12-06-accept-mixed-csv-line-endings/benchmarks.md) are recorded separately; [CI `cce885d`](https://github.com/wa-pis/csv-workbench/actions/runs/47628928515) passed on four platforms.

<a id="sql-сортировка-тысяч-выходных-столбцов--2026-11-30"></a>

### SQL sorting of thousands of output columns — 2026-11-30

[`bound-wide-csv-sql-sort`](openspec/changes/archive/2026-11-30-bound-wide-csv-sql-sort/proposal.md) is **closed**: row-preserving `SELECT * FROM csv_data [WHERE ...] ORDER BY ... [LIMIT ... OFFSET ...]` sorts only keys and stable identifiers. After DuckDB closes, page values are retrieved from the required immutable Parquet chunks; the source CSV is not reread and wide payloads are not sorted. Expressions and multiple keys, NULL/empty, Unicode, user LIMIT/OFFSET and the continuation indicator are preserved. DuckDB performs the AST changes itself; complex SELECT statements retain the previous backend.

[Measurements](openspec/changes/archive/2026-11-30-bound-wide-csv-sql-sort/benchmarks.md): 600 × 4000 — **3.65 s / 741 MiB RSS / 93 MiB temporary disk**; 6000 × 4000 — **31.69 s / 1056 MiB RSS / 928 MiB temporary disk**. All 200 × 4000 cells were checked for sorting and LIMIT/OFFSET at both sizes; active cancellation took **4.8/24.6 ms**, cleanup was complete and source hashes were unchanged. **538 tests** and source smoke passed. [CI 3423d44](https://github.com/wa-pis/csv-workbench/actions/runs/46480651905) passed Windows, Linux, macOS Intel and Apple Silicon; packaged applications check sorting of 4000 columns, and both macOS architectures check native Accessibility. ARM CI moved to standard macOS 26 after GitHub failed to allocate a macOS 15 runner.

[Manual Apple Silicon verification of 450ad7d — 2026-12-01](openspec/changes/archive/2026-11-30-bound-wide-csv-sql-sort/manual-check.md) passed in the standalone build from CI 46481869138. On new 600/6000 × 4000 CSVs (247 MB / 2.47 GB), the first and last SQL-sort rows, last column, NULL/empty and Unicode were checked. SQL-operation cancellation finished without a late result; arrow keys and repeat sorting of the same file worked afterward, and tabs could be switched during SQL. Source SHA-256 hashes were unchanged. Manual comparison was sampled; the UI does not establish the exact internal cancellation phase.

The DuckDB budget remains **512 MiB**, with total process RSS measured separately. Thousands of ORDER BY ALL keys themselves, arbitrary projections, CTEs, JOINs, aggregates and individual record sizes have no unconditional resource guarantee; extending the optimization to these cases is outside the approved plan.

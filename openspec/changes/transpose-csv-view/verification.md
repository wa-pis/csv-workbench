# Complete transposed CSV view verification

## Accepted scope and implementation

This stage preserves the existing buffered Transpose Selection command and adds **Edit → Transpose View…**, an independently owned, modeless read-only view over the complete effective CSV selection. It includes filters, typed sorting, unsaved cell/row/schema edits and visible fields in actual table order, including pinned fields. Records use one-based positions in the current selection. Ordinary table position, selection, query, edits and export settings remain unchanged. The viewer is transient; SQL/Unique tabs and later roadmap stages are outside this change. Public packages remain v0.4.0.

`prepare_transpose` materializes the complete effective view once. Native navigation projects requested fields with a Parquet `file_row_number` range; wide navigation uses indexed SQLite positions and requested JSON fields. Neither reads the CSV again for each window or decodes ordinary full-width pages. A source field named `file_row_number` is preserved through a one-time privately aliased preparation copy. Source guards cover requested and resolved paths, saved baseline and publication after worker completion.

The physical model retains at most 32 records × 64 fields (2,048 cells). Each core preview retains at most 4,096 Unicode characters; visible value/tooltip text uses a 1,024-character bound and field labels use 300, plus truncation notices. NULL, empty text, literal NULL, embedded NUL, multiline and Unicode remain distinct in raw data. Number/date display formats are explicitly outside this raw preview. Accessibility exposes at most 512 visible cells and bounded logical field/record labels, with read-only descriptions. These are buffer/exposure bounds, not a whole-process RAM limit; schema metadata and prepared disk use still scale with input.

Arrows cross both window boundaries, record/field controls reach unloaded data, Home/End reach first/last records and Ctrl/⌘+Home/End first/last cells. Text addresses accept ordinals above 2^31. Edits, Undo/Redo, filters, sorting and visible layout invalidate and refresh the accepted context. External changes pause it until safe document reload. Closing/cancellation rejects late output, preserves the ordinary table and defers storage cleanup until active readers release their leases. Failed Futures remain alive through tested cleanup/retry lifecycles; background refresh does not steal focus or retarget another tab.

## Automated verification

- 33 backend tests passed, including actual native/wide values, row/schema edits, projection/order, source mutation/symlink retarget, private-name collisions, Unicode prefix bounds, NULL/empty/NUL, real cancellation and retained-Future cleanup/retry.
- 28 new Qt tests passed. The focused UI group also passed 13 existing Accessibility tests and the unchanged legacy Transpose Selection test (42 checks).
- The complete local suite passed **2,913 tests in 99.51 seconds**, run outside the filesystem sandbox so the existing native Cocoa subprocess had its required access. No required native gate was waived.
- Source smoke passed, including a 300-row filtered/sorted edited source, unloaded records and both field windows, an actual 2,100-field wide source, NULL/empty/Unicode and elision, read-only bounded Qt dimensions, navigation while the original source path is temporarily unavailable, and unchanged input bytes. CI will run the same mandatory smoke from frozen packages.
- Independent backend/UI/Accessibility/ownership reviews found no unresolved blocker. Ruff, offline lock, whitespace and strict OpenSpec checks pass. No manual GUI or VoiceOver acceptance is claimed.

## Large navigation and cleanup

The separate [navigation report](navigation.md) and [raw evidence](navigation-results.json) cover real `TransposeResult.window` calls over generated 5/20-million-row prepared Parquet files. Initial CSV preparation, user edits, Qt rendering and whole-process RAM/disk benchmarking are explicitly outside that probe; real edited CSV integration is checked separately above. A sparse indexed backend fixture spans 20 million logical positions and 4,096 fields, and a synthetic Qt fixture covers more than 2^31 records and 10,000 logical fields, while keeping physical windows bounded. Neither is represented as a dense millions-by-thousands CSV measurement.

At the user's request, all disposable `build/` contents were removed during this stage: 3,969 inventoried files, 16,237,045,459 logical bytes (about 16.2 GB). This included old release outputs and canonical benchmark CSVs; committed reports and source files were preserved. New tests/probes use temporary directories and remove generated data. The local build directory remains absent after validation. Historical benchmark reports retain their original conditions; their large source fixtures are no longer retained locally.

## Delivery

A [212-file source/test/helper/workflow/dependency manifest](source-manifest.json) is frozen after implementation and checks. Code, tests, helper and evidence were committed and pushed to main as [`a6e6a1203680f934bf420e6f3a127a028158503d`](https://github.com/wa-pis/csv-workbench/commit/a6e6a1203680f934bf420e6f3a127a028158503d). The first [Desktop builds run 53180532595](https://github.com/wa-pis/csv-workbench/actions/runs/53180532595) passed Linux source/frozen checks and Intel source tests, but Windows found one new test fixture retaining an SQLite connection during cleanup (2,910 passed, 2 skipped, 1 failed). Transaction context management had committed without closing the fixture connection, causing WinError 32.

Both fixture connections and the EXPLAIN cursor now close explicitly, with no production-code change or cleanup-error suppression. The corrected 33-test backend group passed again in 1.68 seconds; navigation/helper/runtime hashes are unchanged. The manifest includes this test-only correction. Exact corrected-source four-platform source/frozen/native CI remains required before requirements are archived.

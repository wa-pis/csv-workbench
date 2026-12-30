# Editable document column verification

## Accepted behavior

Edit/header commands add, rename, duplicate and delete actual document columns. Disk patch addresses retain stable identities; the positional facade follows the current logical schema. Duplicates inherit immutable physical base values and clone effective patches transactionally, including inserted rows, without a whole-column Python allocation. Later original edits are independent. The final field and invalid/case-insensitively duplicate names are protected.

Rename remaps every Selection binding family. Delete requires confirmation listing dependent filters/sort/type/layout settings; SQL text is unchanged. Each schema command is one mixed history step, restoring its complete before/after Selection snapshot on Undo/Redo. Save preserves source row order and writes the whole effective document regardless of view filters, ordering or visibility; export remains view-specific. Schema Save uses streaming source-order writes to avoid a full-payload synthetic-ID sort.

Candidates and bounded pages are prepared off the GUI thread. Publication rechecks document, source revision, Selection and accepted edits. Cancellation, errors, stale completions and shutdown discard unpublished results/generations. Cleanup runs off the GUI; freed SQLite pages remain reusable rather than promising a shrinking file. Inactive completion does not steal focus.

Recovery v3 retains physical/logical schemas, current/saved/history snapshots and stable bindings. Older schema-free checkpoints remain readable when their row mapping is unambiguous. New checkpoints mark corrected row identity semantics; an ambiguous legacy leading-blank unary headerless checkpoint is retained and rejected with a clear error instead of risking redirected edits. New sessions require schema Save first and verify saved ordered names; the desktop additionally checks identities, including delete/recreate with identical headers. Explicit reload Discard remaps view bindings to saved identities. SQL completion follows saved headers; preview is unavailable when logical and saved headers differ.

Headerless files remain headerless: aliases survive live history/recovery but are not persisted as headers. Cell-only changes review is unavailable for an incompatible column baseline; Undo or Save and reopen establishes a suitable schema. No manual GUI or VoiceOver acceptance or public release is claimed.

## Local verification

Python 3.12.13, PySide6 6.12.1, macOS Apple Silicon; Qt checks use the offscreen platform. The final full local suite completed with **2278 passed and 1 failed in 76.74 seconds**. The failure is the existing native Cocoa Accessibility subprocess: SIGABRT (-6), `Cannot create window: no screens available`, pasteboard and XPC-service errors. The earlier full run had the same environment failure (2227 passed / 1 failed, 81.44 seconds). This is a local native-environment failure, not native acceptance; required CI gates remain unchanged.

The final suite includes **177 new feature/regression cases**: the 131 schema/backend/persistence/Qt cases after name-validator hardening, eight additional unary NULL Save cases, and 38 recovery row-identity cases. The earlier 131-case focused run passed in 4.66 seconds; the final targeted recovery run passed 94 cases in 0.73 seconds. Ruff and whitespace checks passed. Strict OpenSpec validation passed all 3 items (0 failed); existing long-requirement informational notices remain.

The new tests cover narrow/forced-wide schemas, unloaded rows, defaults, NULL/empty/Unicode, effective search/completion/profile/validation, unique, replacement/ranges/paste/transforms, complete Save and Undo across Save. Disk tests cover schema validation, branch IDs, clone isolation, deleted identities and cancellation/cleanup. Persistence tests cover old/new recovery, malformed/conflicting bindings, session Save-first and reload. Qt tests include mixed history, recovery, dependency cancellation, stale dialogs/source, active cancellation/error/retry, inactive tabs, completed/uncollected shutdown, late cancellation, SQL metadata and identity-aware session guards.

A final single-column probe exposed NULL record loss in the new streaming Save path. The correction retains unary blank records separately from quoted empty strings, including leading NULL records in headerless data, and preserves physical row identities before schema projection. Eight new narrow/forced-wide header/headerless regressions cover rename and deletion down to one field with exact output bytes and reopened values. The corrected backend suite passed 469 tests and the format/encoding/mixed-line suite passed another 71 before the final full run. Recovery regressions cover new v1/v2/v3 markers, legacy ambiguity rejection without deleting files, source-baseline precedence, BOMs/encodings, quoted empty/multiline data and malformed markers.

Source `--smoke-test` passed again after the NULL/recovery fixes with a new schema chain: Unicode rename, edited-value duplicate isolation, delete/add, whole-schema Save, Undo and original-source preservation. The same smoke is required in frozen packages.

## Resource measurements

The final [benchmark report](benchmarks.md) and [raw observations](schema-results.json) cover 5/20-million-row narrow and byte-wide files plus 4,096 columns × 32 rows. Every case passed independent complete-output, raw SQLite history and unchanged-source checksum oracles; all runtime/script hashes matched the corrected working tree. All four active Save cancellations preserved the existing destination and cleaned unpublished files.

Whole Save took 14.61/30.14 seconds at 5 million rows and 58.31/121.16 seconds at 20 million rows (narrow/byte-wide). Save worker RSS high-water marks were 1,199.53/360.88 MiB and 1,299.73/360.83 MiB respectively. Observed scratch and allocated disk, exact output sizes, sparse duplication costs, cancellation timings and measurement limits are recorded separately. The initial synthetic-ID path was replaced with streaming source-order Save; narrow-file RSS remains an optimization opportunity. These are backend measurements, not GUI latency, dense-patch duplication or a whole-process memory-cap guarantee. The first desktop Save also retains an additional source-sized history baseline; that copying time/disk and recovery-backup costs are excluded from these backend figures.

## Delivery

Final implementation/test commit `ac3073fd81b01005e5687317d9859eb9ec948a1f` was pushed to main. [Desktop builds run 52844440905](https://github.com/wa-pis/csv-workbench/actions/runs/52844440905) passed all four platforms on attempt 1.

| Platform | Successful job | Standalone artifact |
| --- | --- | --- |
| Windows x64 | [163586029446](https://github.com/wa-pis/csv-workbench/actions/runs/52844440905/job/163586029446) | [csv-workbench-Windows-X64](https://github.com/wa-pis/csv-workbench/actions/runs/52844440905/artifacts/18280625233) — 109,977,225 bytes |
| Linux x64 | [163586029830](https://github.com/wa-pis/csv-workbench/actions/runs/52844440905/job/163586029830) | [csv-workbench-Linux-X64](https://github.com/wa-pis/csv-workbench/actions/runs/52844440905/artifacts/18279539051) — 134,616,327 bytes |
| macOS Intel | [163586029892](https://github.com/wa-pis/csv-workbench/actions/runs/52844440905/job/163586029892) | [csv-workbench-macOS-X64](https://github.com/wa-pis/csv-workbench/actions/runs/52844440905/artifacts/18279999459) — 102,691,520 bytes |
| macOS Apple Silicon | [163586029838](https://github.com/wa-pis/csv-workbench/actions/runs/52844440905/job/163586029838) | [csv-workbench-macOS-ARM64](https://github.com/wa-pis/csv-workbench/actions/runs/52844440905/artifacts/18278254127) — 90,042,722 bytes |

The artifact API confirms exactly four nonempty, nonexpired artifacts with the same run ID and full head SHA. Required pytest, standalone build and upload gates passed, including source/frozen smoke and native Cocoa checks on both macOS runners. The local native-environment failure remains documented above and waived no CI gate. These are CI artifacts, not a public release or a fresh package-download/manual GUI or VoiceOver check.

Initial implementation `c468137` was pushed, then its [run 52839864419](https://github.com/wa-pis/csv-workbench/actions/runs/52839864419) was cancelled after the unary NULL defect was reproduced. Corrected runtime `2440969` passed Linux and both macOS architectures in [run 52842620075](https://github.com/wa-pis/csv-workbench/actions/runs/52842620075), including their native/frozen gates. Windows exposed two test-only JSON decoding failures (2275 passed / 2 failed / 2 skipped, 421.91 seconds): assertions used locale-default cp1252 to read valid UTF-8 output. The final test-only commit selects UTF-8 explicitly; all eight new test modules were audited, and the focused schema-core suite passed 28 cases in 1.37 seconds. No application or measured benchmark runtime changed.

The closure also changes the benchmark runner’s default result destination to the ignored build directory, preventing reproduction from recreating an archived OpenSpec change. The measured runner remains in `ac3073f`; measurement logic and application runtime are unchanged. Its `--help` and Ruff checks passed.

Four added requirements and one clarified legacy-recovery requirement are applied to the main specification, and this change is archived. Post-archive strict validation passed both main specifications (2 passed, 0 failed); Ruff and whitespace checks passed. The application source is identical to the exact CI-tested `ac3073f`, and all measured runtime hashes plus the runner retained in that commit match the raw benchmark provenance. The closure updates documentation/specifications and the benchmark output default only. Public v0.3.0 downloads and later proposed v0.4 stages remain unchanged; no automation or next-stage implementation was started.

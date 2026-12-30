# Editable document column verification

## Accepted behavior

Edit/header commands add, rename, duplicate and delete actual document columns. Disk patch addresses retain stable identities; the positional facade follows the current logical schema. Duplicates inherit immutable physical base values and clone effective patches transactionally, including inserted rows, without a whole-column Python allocation. Later original edits are independent. The final field and invalid/case-insensitively duplicate names are protected.

Rename remaps every Selection binding family. Delete requires confirmation listing dependent filters/sort/type/layout settings; SQL text is unchanged. Each schema command is one mixed history step, restoring its complete before/after Selection snapshot on Undo/Redo. Save preserves source row order and writes the whole effective document regardless of view filters, ordering or visibility; export remains view-specific. Schema Save uses streaming source-order writes to avoid a full-payload synthetic-ID sort.

Candidates and bounded pages are prepared off the GUI thread. Publication rechecks document, source revision, Selection and accepted edits. Cancellation, errors, stale completions and shutdown discard unpublished results/generations. Cleanup runs off the GUI; freed SQLite pages remain reusable rather than promising a shrinking file. Inactive completion does not steal focus.

Recovery v3 retains physical/logical schemas, current/saved/history snapshots and stable bindings. Older schema-free checkpoints remain readable. New sessions require schema Save first and verify saved ordered names; the desktop additionally checks identities, including delete/recreate with identical headers. Explicit reload Discard remaps view bindings to saved identities. SQL completion follows saved headers; preview is unavailable when logical and saved headers differ.

Headerless files remain headerless: aliases survive live history/recovery but are not persisted as headers. Cell-only changes review is unavailable for an incompatible column baseline; Undo or Save and reopen establishes a suitable schema. No manual GUI or VoiceOver acceptance or public release is claimed.

## Local verification

Python 3.12.13, PySide6 6.12.1, macOS Apple Silicon; Qt checks use the offscreen platform. The full local suite completed with 2227 passed and 1 failed in 81.44 seconds. The failure is the existing native Cocoa Accessibility subprocess: SIGABRT (-6), `Cannot create window: no screens available`, pasteboard and XPC-service errors. This is a local native-environment failure, not native acceptance; required CI gates remain unchanged. A final recovery-name validator hardening is checked separately after this run. Final resource results will be recorded before delivery.

Final feature suites after validator hardening: **131 passed in 4.66 seconds**. Ruff and whitespace checks passed. Strict OpenSpec validation passed all 3 items (0 failed); existing long-requirement informational notices remain.

The new tests cover narrow/forced-wide schemas, unloaded rows, defaults, NULL/empty/Unicode, effective search/completion/profile/validation, unique, replacement/ranges/paste/transforms, complete Save and Undo across Save. Disk tests cover schema validation, branch IDs, clone isolation, deleted identities and cancellation/cleanup. Persistence tests cover old/new recovery, malformed/conflicting bindings, session Save-first and reload. Qt tests include mixed history, recovery, dependency cancellation, stale dialogs/source, active cancellation/error/retry, inactive tabs, completed/uncollected shutdown, late cancellation, SQL metadata and identity-aware session guards.

Source `--smoke-test` passed with a new schema chain: Unicode rename, edited-value duplicate isolation, delete/add, whole-schema Save, Undo and original-source preservation. The same smoke is required in frozen packages.

## Resource measurements

Reproducible 5/20-million-row narrow and byte-wide measurements plus a separate thousands-column fixture are being recorded in the accompanying benchmark report. The initial synthetic-ID Save path had a high process RAM peak; final measurements must use streaming Save and exact runtime hashes. Sparse duplication and full Save costs are reported separately, with independent complete-output and raw history oracles. No whole-process memory-cap claim follows from the DuckDB budget or bounded batches.

## Delivery

Commit/push and exact implementation-SHA Windows/Linux/macOS Intel/Apple Silicon CI are pending. Archive only after required pytest, source/frozen smoke, native Cocoa and all four standalone artifact gates pass. Later v0.4 stages remain proposed; no automation was started.

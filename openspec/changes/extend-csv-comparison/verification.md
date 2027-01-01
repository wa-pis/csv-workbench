# Extended saved-file comparison verification

## Accepted scope

Two saved CSV/TSV snapshots, one to sixteen explicitly mapped key pairs, mapped value pairs and explicit ignored fields. Complete tuples are unique and every component is non-NULL and nonempty. Raw exact Unicode equality preserves NULL/empty and numeric spellings. Complete differences are ordered componentwise by raw key text, read-only and stored on disk. Full export reads that prepared snapshot with independently configured output format, atomic destination replacement and source/alias/result-storage protection.

Unsaved edits, live filters and display/validation types do not affect saved-file comparison. Applying/merging differences and later roadmap milestones are outside this stage. Public packages remain v0.4.0.

## Implementation and automated checks

The comparison backend and desktop workflow are implemented. The backend preserves legacy single-key calls and uses projected Parquet/DuckDB preparation with a genuine OutOfMemoryException-only streaming SQLite fallback. SQLite composite primary keys and componentwise merges avoid delimiter collisions. Results provide complete counts, bounded pages, paired changed-cell metadata, immutable snapshot streaming and idempotent close.

Export protects resolved and originally requested source paths, original inode aliases, aliases to currently replaced source inodes, retargeted symlinks and private result storage. Both guards run before writing and before atomic publication. Failed Futures remain alive through actual ingestion/merge/export cancellation, cleanup and complete retries. A genuine native DuckDB allocation failure under a test-only 1 MiB narrow-operation budget verifies connection cleanup and complete SQLite fallback, while production keeps the existing 512 MiB connection budget.

The modeless dialog discovers schemas asynchronously and accounts explicitly for every field. Each searchable field/mapping list creates at most 100 Qt items, while complete mapping metadata stays available. The read-only result keeps one page of at most 200 rows and uses the existing bounded AccessibleTableView. Previous/next pages and differences cross page boundaries. Cancelled-reader Futures are pruned; closing defers result cleanup and destination-reservation release until active workers finish, including previously cancelled readers and late results. Accepted results release their saved-document context rather than pinning an old Undo baseline.

Targeted backend checks passed 90 comparison tests (27 legacy and 63 new mapping/export/ownership cases). The focused Qt/integration/Accessibility group passed 28 tests, including 25 new comparison-UI cases, the updated real command/paging test and two existing wide-result Accessibility cases. Independent backend and UI ownership reviews found no unresolved code defects. Source smoke passed with mapped composite keys, renamed/ignored fields, NULL/empty, UTF-16 TSV export and unchanged inputs. Ruff, offline lock, whitespace and strict OpenSpec validation pass.

The complete local run passed 2,851 tests and failed the existing native Cocoa launch in the sandbox: SIGABRT (-6), pasteboard/XPC errors and “Cannot create window: no screens available” (99.02 seconds). Running that exact native test separately outside the sandbox passed in 2.64 seconds. All 2,852 collected checks are therefore covered by successful local runs, with the original sandbox limitation recorded rather than hidden. No required native gate is waived; exact-source four-platform source/frozen/native CI remains required. No manual GUI or VoiceOver acceptance is claimed.

## Resource evidence

Pending frozen 5/20-million-row narrow/byte-wide composite-key measurements with independent complete result/export oracles, low/high component cardinality, active cancellation/retry, time, process-tree RSS and observed temporary disk. Canonical reusable inputs are retained; generated partners and successful outputs are removed after independent verification.

## Delivery

Pending implementation commit/push and exact-source four-platform source/frozen/native CI, followed by specification archive and closure push.

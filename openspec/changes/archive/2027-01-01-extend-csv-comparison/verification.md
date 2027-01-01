# Extended saved-file comparison verification

## Accepted scope

Two saved CSV/TSV snapshots, one to sixteen explicitly mapped key pairs, mapped value pairs and explicit ignored fields. Complete tuples are unique and every component is non-NULL and nonempty. Raw exact Unicode equality preserves NULL/empty and numeric spellings. Complete differences are ordered componentwise by raw key text, read-only and stored on disk. Full export reads that prepared snapshot with independently configured output format, atomic destination replacement and source/alias/result-storage protection.

Unsaved edits, live filters and display/validation types do not affect saved-file comparison. Applying/merging differences and later roadmap milestones are outside this stage. Public packages remain v0.4.0.

## Implementation and automated checks

The comparison backend and desktop workflow are implemented. The backend preserves legacy single-key calls and uses projected Parquet/DuckDB preparation with a genuine OutOfMemoryException-only streaming SQLite fallback. SQLite composite primary keys and componentwise merges avoid delimiter collisions. Results provide complete counts, bounded pages, paired changed-cell metadata, immutable snapshot streaming and idempotent close.

Export protects resolved and originally requested source paths, original inode aliases, aliases to currently replaced source inodes, retargeted symlinks and private result storage. Both guards run before writing and before atomic publication. Failed Futures remain alive through actual ingestion/merge/export cancellation, cleanup and complete retries. A genuine native DuckDB allocation failure under a test-only 1 MiB narrow-operation budget verifies connection cleanup and complete SQLite fallback, while production keeps the existing 512 MiB connection budget.

The modeless dialog discovers schemas asynchronously and accounts explicitly for every field. Each searchable field/mapping list creates at most 100 Qt items, while complete mapping metadata stays available. The read-only result keeps one page of at most 200 rows and uses the existing bounded AccessibleTableView. Previous/next pages and differences cross page boundaries. Cancelled-reader Futures are pruned; closing defers result cleanup and destination-reservation release until active workers finish, including previously cancelled readers and late results. Accepted results release their saved-document context rather than pinning an old Undo baseline.

Targeted backend checks passed 90 comparison tests (27 legacy and 63 new mapping/export/ownership cases). The focused Qt/integration/Accessibility group passed 28 tests, including 25 new comparison-UI cases, the updated real command/paging test and two existing wide-result Accessibility cases. Independent backend and UI ownership reviews found no unresolved code defects. Source smoke passed with mapped composite keys, renamed/ignored fields, NULL/empty, UTF-16 TSV export and unchanged inputs. Ruff, offline lock, whitespace and strict OpenSpec validation pass.

The complete local run passed 2,851 tests and failed the existing native Cocoa launch in the sandbox: SIGABRT (-6), pasteboard/XPC errors and “Cannot create window: no screens available” (99.02 seconds). Running that exact native test separately outside the sandbox passed in 2.64 seconds. All 2,852 collected checks are therefore covered by successful local runs, with the original sandbox limitation recorded rather than hidden. No required native gate was waived; exact-source four-platform source/frozen/native CI also passed as recorded below. No manual GUI or VoiceOver acceptance is claimed.

## Resource evidence

The frozen 15-case matrix passed complete independent input, difference and export oracles: eight ordinary 5/20-million-row narrow/byte-wide mappings, three observed-work cancellation/full-retry lifecycles, two 4,096-column/32-row cases and two tuple-collision cases. See the [complete report](benchmarks.md) and [raw measurements](comparison-results.json). Both key orders have unique full tuples; the high-leading variant additionally ignores the integer field, so the two variants are different workloads.

Native comparison/export pipelines took 2.46–6.99 seconds on 5 million rows and 14.50–22.38 seconds on 20-million-row narrow inputs. Both 20-million-row byte-wide variants genuinely exhausted the native connection budget and completed through the production SQLite fallback. The all-field case took 557.17 seconds for comparison, 2.89 seconds for export and 560.28 seconds for the complete pipeline, with 1,893.0 MiB sampled RSS/worker lifetime HWM and 13.282 GiB observed allocated temporary disk. The ignored-integer case took 483.99/1.59/485.76 seconds respectively, 1,817.5 MiB RSS/HWM and 12.626 GiB allocated disk. Every failed native attempt is included in those costs; no timer was reset for fallback.

Cancellation was witnessed during actual native staging, native join and writer consumption, with a pending, unpaused worker and retained failed Future through cleanup and successful complete retry. Observed cancellation-to-failed-Future times were 1.15–5.54 ms at these checkpoints, not a universal latency bound. Export cancellation preserved its pre-existing destination and immutable prepared result.

Process-tree samples, lifetime HWM, logical/allocated temporary disk and compare/export/pipeline times are kept distinct. The requested 20 ms sampler had a maximum actual gap of 3.46 seconds on the heaviest case; observed disk values can miss brief peaks and open-unlinked files. Input generation/full verification and the isolated result/export oracle are excluded from operation timings; full input hashing warms the filesystem cache. The byte-wide input has six columns and a 256-byte payload, not millions of rows with 4,096 columns. The 512 MiB connection budget is not a whole-process RAM limit. Four reusable canonical sources/manifests remain unchanged; all generated partners, small sources, result stores and exports were removed after full verification.

## Delivery

Implementation, tests and frozen harness were committed and pushed to main as [`3233d7788ef70fbebfbc05dea0902d338aa228ae`](https://github.com/wa-pis/csv-workbench/commit/3233d7788ef70fbebfbc05dea0902d338aa228ae). A 206-file source/test/harness/workflow/dependency manifest matches that implementation before measurements. The harness SHA-256 is `ab19cbc3bfc4fdf6d5f2fcd78f785d6fdeb0ee053b1094bc4bba4f3b1f117f8f`.

[Desktop builds run 53162688151](https://github.com/wa-pis/csv-workbench/actions/runs/53162688151) passed on all four platforms at that exact full source SHA, attempt 1, without reruns. Root independently verified run/job/artifact APIs: exactly four nonempty, nonexpired artifacts bind to this run and implementation SHA.

| Platform | Successful job | Standalone artifact |
| --- | --- | --- |
| Windows x64 | [164626600783](https://github.com/wa-pis/csv-workbench/actions/runs/53162688151/job/164626600783) | [csv-workbench-Windows-X64](https://github.com/wa-pis/csv-workbench/actions/runs/53162688151/artifacts/18410324730) — 110,104,532 bytes |
| Linux x64 | [164626600744](https://github.com/wa-pis/csv-workbench/actions/runs/53162688151/job/164626600744) | [csv-workbench-Linux-X64](https://github.com/wa-pis/csv-workbench/actions/runs/53162688151/artifacts/18411003780) — 134,746,675 bytes |
| macOS Intel | [164626600449](https://github.com/wa-pis/csv-workbench/actions/runs/53162688151/job/164626600449) | [csv-workbench-macOS-X64](https://github.com/wa-pis/csv-workbench/actions/runs/53162688151/artifacts/18410638395) — 102,816,684 bytes |
| macOS Apple Silicon | [164626600636](https://github.com/wa-pis/csv-workbench/actions/runs/53162688151/job/164626600636) | [csv-workbench-macOS-ARM64](https://github.com/wa-pis/csv-workbench/actions/runs/53162688151/artifacts/18410697656) — 90,165,970 bytes |

Full source pytest passed: each macOS 2,852 passed; Linux 2,851 passed/1 skipped; Windows 2,850 passed/2 skipped. Packaging, checked frozen-smoke execution, native Cocoa legacy/wide/cleanup checks on both Macs and uploads passed. The new mapped-comparison smoke marker appears in Linux and macOS logs. Windows uses a windowed executable without stdout; its mandatory checked packaged-smoke exit code is the evidence. These are CI artifacts, not a public release or a fresh-download/manual GUI acceptance claim. Implementation hashes remained unchanged throughout all measurements.

Independent final review passed all 15 case identities, complete oracles, active cancellation/retained-Future retries, cleanup, source provenance and all 30 resource-table rows. The final raw JSON SHA-256 is `6b33032bfad11ba5c6a63e233fb143e38510de86ee3207f4f1b47d35a9b28e3a`; hardware metadata was added after the run without changing any measured field. Accepted requirements were applied and the change archived on January 1, 2027 after these gates. The closure commit contains documentation, specification and resource evidence; runtime/tests/harness/dependencies remain identical to the four-platform-tested implementation. Later roadmap stages and public release v0.4.0 are unchanged.

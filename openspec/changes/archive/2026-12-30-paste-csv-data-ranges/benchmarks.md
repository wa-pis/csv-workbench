# Bounded CSV range paste: 5 and 20 million rows

## Result and reproduction

All **eight ordinary workloads and four actual cancellation workers passed**. Independent verification checked every actual prepared view row, source identity and order, every bounded clipboard target/plan/preview/history entry, and every saved document row in append workloads. All four complete source SHA-256 digests and the measured script/runtime start/end hashes remained unchanged.

The completed post-fix run started at **2026-12-30T01:13:41.118738+00:00** and finished at **2026-12-30T02:08:47.147441+00:00**. Environment: macOS-27.2.1-arm64-arm-64bit, Python 3.12.13, DuckDB 1.5.6 and Polars 1.44.2. Workers ran sequentially in fresh non-Qt processes, with separate verifier processes and no concurrent project tests/builds. These are single observations, not repeated-run averages; filesystem caches were not flushed.

Generate standard inputs only if missing, then use a fresh report directory:

```sh
PYTHONPATH=src .venv/bin/python scripts/benchmark_typed_sort.py --generate-only
PYTHONPATH=src .venv/bin/python scripts/benchmark_paste.py --root build/paste/reproduction --sizes 5000000 20000000 --cancel
```

The actual measured command used `--root build/paste/full-fixed`. Large inputs are reused read-only; this harness refuses to generate missing large fixtures. Its own 10,000-row smoke inputs live under its report root. Both final six-case normal and forced-native-storage smokes passed before the matrix. `--force-wide` is restricted to small smoke inputs and was **false in every full-run worker**.

The [benchmark-results.json](benchmark-results.json) preserves exact options, clipboard hashes/recipes, overlays, allocators, per-phase timings, process inventories, limits, verifier observations and provenance. Only the four fixture `source` paths were normalized to project-relative `build/typed-sort/` names; every other field matches the raw JSON. Unmodified logs remain in ignored `build/paste/full-fixed/results.json` and `build/paste/full-fixed-output.jsonl`. Complete bounded plan/target/preview artifacts remain as `<rows>-<case>-operation.json` under that root. Large prepared/history/Save artifacts are removed only after their separate verifier succeeds; failed artifacts are retained.

## Allocation failure found and fixed

The original frozen trial stopped on a real **5M byte-wide owned-view allocation failure**, before publishing a paste plan: DuckDB could not allocate 30.5 MiB with 490.9 MiB of its unchanged 512 MiB connection budget in use. Its stderr/metrics remain in `build/paste/full/5000000-wide-boundary-i646ikes/`, and incomplete report in `build/paste/full/results.json`.

The runtime now closes failed narrow resources and retries genuine allocation failures through the existing native disk-payload route: raw projected rows stay in SQLite while only sort keys/identities enter bounded query stages. It does not reassemble the full payload as a replacement Parquet. Editable navigation and atomic Save/export have corresponding allocation-retry protection. The entire matrix below was rerun from a fresh root after the fix, without increasing the budget or weakening the workload.

The 5M narrow ordinary views remained Parquet; all byte-wide views and both 20M narrow views used actual native SQLite. The verifier reads that actual format directly. Pre-entry elapsed time below includes source/setup and the failed attempt; it is **not an isolated DuckDB timer**. Save timing includes its complete actual path and any retry; Save retry counts are not separately instrumented.

| Rows | Workload | Elapsed before native entry, s | Native materialization, s | Total prepare, s |
| --- | --- | --- | --- | --- |
| 5M | Byte-wide boundary | 1.923 | 62.483 | 64.406 |
| 5M | Byte-wide append | 2.055 | 62.747 | 64.803 |
| 20M | Narrow boundary | 3.620 | 156.908 | 160.528 |
| 20M | Byte-wide boundary | 1.210 | 145.646 | 146.856 |
| 20M | Narrow append | 2.092 | 106.357 | 108.449 |
| 20M | Byte-wide append | 0.974 | 212.028 | 213.002 |

## Inputs and workloads

Narrow schema: `id,integer,number,date,bucket`. Byte-wide adds a compressible, per-row-varying 256-byte hexadecimal payload. This is six-column **byte width**, not thousands of columns. Source data contains NULL, quoted empty strings, Unicode invalid-value text, NaN, signs, leading zeroes, exponent spellings and invalid dates. The independent fixture formulas are unchanged from typed-sort measurements.

| Rows | Profile | Bytes | SHA-256 |
| --- | --- | --- | --- |
| 5,000,000 | narrow | 255,178,802 | `be523efff15b651d546aaddfc7a5ac35f2af9b370e35f0dff547df5c4fbdb041` |
| 5,000,000 | wide | 1,550,178,812 | `cc6ed08944a75c576f6a1a4596f26ce4a7fedde8480319d0a7f981a62e48b46d` |
| 20,000,000 | narrow | 1,034,048,615 | `f15d14291554c372dfe59ae0beebbaf235e149a4a46b92646052623987b9702f` |
| 20,000,000 | wide | 6,214,048,625 | `b2e9a010958c33118d743fea9aad21889c5d7f3e124e277f29cd444b9f461837` |

Initial narrow/byte-wide snapshots contain 23/24 sparse patches: the existing 17 cell edits, deletion of original even row `N-4`, and an earlier inserted row at `NEW_ROW+5` with numeric `id=999999999999`. The document still contains N effective rows. Current view filters `bucket contains keep`, sorts numeric `id` descending and selects **2,500,002 or 10,000,002 rows**. Exact patches are in JSON.

Every generated clipboard contains NULL, empty string, literal text `NULL`, Cyrillic text, multiline fields, CR, tabs and embedded quotes/delimiters; data row index 3 is entirely NULL. Complete parsed rectangles are compared to independent typed values, not just a preview. Inputs are at most 10,000 decoded cells and well below the 4 MiB byte cap; byte-limit stress is a separate focused regression.

- **Narrow boundary:** 2,000×5 external TSV cells without a header, mixed CR/LF/CRLF endings, visual order `bucket,id,integer,number,date`. Borrowed prepared cache setup is timed separately.
- **Byte-wide boundary:** 2,500×4 cells from versioned internal typed JSON MIME, order `payload,bucket,integer,date`; `id`/`number` hidden. Preview owns and cleans preparation.
- **Narrow append:** 1,999×5 data cells plus five header cells totals 10,000 decoded cells. External delimiter `;`, quote `'`, header and mixed endings. Owned mapping overwrites three existing rows and proposes 1,996 new rows.
- **Byte-wide append:** 2,500×4 external TSV cells, no header, borrowed cache. It overwrites three rows and proposes 2,497 new rows; hidden new columns remain NULL.

Boundary paste begins at zero-based current-view position 197, crossing the 200-row page and many unloaded rows. Final-view paste starts at `view_count-3`, targeting source identities 3, 1 and 0 before appending. Targets are frozen before incoming values change predicate/sort keys. Allocator starts at `NEW_ROW+100`, leaving a gap after the earlier inserted row; accepted appends advance it, and Undo keeps the accepted value.

Append cases first refuse Apply without approval, verifying the caller descriptor, allocator and SQLite version/patch counts remain unchanged. They then accept one disk batch, publish its after snapshot, Undo/Redo it and Save As the **entire document in source identity order**, despite the filter/projection. The all-NULL first appended row, hidden original columns and rows excluded from the view are preserved.

## Complete counts

Logical changed cells differ from physical sparse patches: mapped new cells count even when NULL; sparse appends omit NULL patches except one normal-column NULL marker for an all-NULL new row. Existing equal cells add no change.

| Rows | Workload | Actual view / storage | Targets: existing + new | Logical changed cells | Sparse plan patches | Saved document rows |
| --- | --- | --- | --- | --- | --- | --- |
| 5M | Narrow boundary | 2,500,002 / Parquet | 2,000 + 0 | 10,000 | 10,000 | — |
| 5M | Byte-wide boundary | 2,500,002 / SQLite | 2,500 + 0 | 10,000 | 10,000 | — |
| 5M | Narrow append | 2,500,002 / Parquet | 3 + 1,996 | 9,995 | 9,084 | 5,001,996 |
| 5M | Byte-wide append | 2,500,002 / SQLite | 3 + 2,497 | 9,999 | 9,088 | 5,002,497 |
| 20M | Narrow boundary | 10,000,002 / SQLite | 2,000 + 0 | 10,000 | 10,000 | — |
| 20M | Byte-wide boundary | 10,000,002 / SQLite | 2,500 + 0 | 10,000 | 10,000 | — |
| 20M | Narrow append | 10,000,002 / SQLite | 3 + 1,996 | 9,995 | 9,084 | 20,001,996 |
| 20M | Byte-wide append | 10,000,002 / SQLite | 3 + 2,497 | 9,999 | 9,088 | 20,002,497 |

Each ordinary workload uses one `DiskBatch`. All before/Undo and after/Redo descriptors and active patch values were independently verified. Preview remains bounded to 100 entries while full target/plan contents are checked.

## Timings

Entries are elapsed `perf_counter` seconds. Prepare is borrowed-cache setup or the nested owned materialization. **Preview remainder** is the borrowed-preview timer, or owned-preview total minus nested prepare; for owned cases it is a derived remainder, not an independently timed phase. Raw JSON retains both original timers; preparation is counted once.

Pipeline starts after initial edit construction and includes bounded input generation, parsing, cache/owned mapping, append refusal, one SQLite batch, snapshot copies, assertions and whole-document Save. It excludes Python startup, final artifact publication/cleanup and the separate oracle. Small instrumentation/retention costs inside a phase remain included. Rounded named phases need not sum exactly to pipeline or total UTC duration.

| Rows | Workload | Parse, s | Prepare view, s | Preview remainder, s | Apply batch, s | Whole Save, s | Pipeline, s | Separate oracle, s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 5M | Narrow boundary | 0.026 | 3.331 | 0.085 | 0.039 | — | 3.488 | 9.260 |
| 5M | Byte-wide boundary | 0.018 | 64.406 | 0.087 | 0.039 | — | 64.555 | 15.834 |
| 5M | Narrow append | 0.034 | 3.142 | 0.096 | 0.031 | 30.227 | 33.539 | 25.410 |
| 5M | Byte-wide append | 0.032 | 64.803 | 0.077 | 0.031 | 60.135 | 125.088 | 37.174 |
| 20M | Narrow boundary | 0.032 | 160.528 | 0.059 | 0.021 | — | 160.647 | 31.571 |
| 20M | Byte-wide boundary | 0.011 | 146.856 | 0.070 | 0.021 | — | 146.961 | 36.845 |
| 20M | Narrow append | 0.018 | 108.449 | 0.217 | 0.088 | 145.794 | 254.572 | 59.220 |
| 20M | Byte-wide append | 0.017 | 213.002 | 0.053 | 0.015 | 204.624 | 417.715 | 141.811 |

Immutable publish/Undo/Redo copies took 0.375–2.250 / 0.250–1.958 / 0.167–1.208 microseconds. These measure snapshot references, **not GUI requery/repaint or Undo responsiveness**. Whole-file Save and uncached preparation dominate larger cases; cached preview and admitted patch preparation are separately visible.

## RAM and temporary disk

MiB means 1,048,576 bytes. DuckDB keeps two threads and its **512 MiB per-connection budget**. This is **not a whole-process RAM cap**: Python/Polars/native SQLite, CSV buffers, allocator retention and failed-attempt/retry allocations remain included in RSS. Highest recorded pipeline-end worker HWM was **2,128.25 MiB**; highest sampled tree RSS was **2,093.9 MiB**, in 20M narrow-boundary. No sub-512 MiB application or constant RSS across source sizes is claimed.

Worker HWM is `ru_maxrss` observed after operation/retry phases, including imports and initial edits up to that point. The independent tree sampler continues through later artifact/cleanup work and sums simultaneous current worker/descendant RSS, excluding outer harness and verifier. It can miss brief peaks or exceed the earlier HWM observation after later allocations. Shared pages would count in each process; true child-lifetime HWM upper bounds are unavailable and explicitly null.

macOS sampling uses native `libproc`, PID/birth identities and recursive discovery. Linux discovery enumerates every task TID's children, but was not executed locally. Nominal sampling is 20 ms; largest actual interval was **200.417 ms**. Sampling/scanning adds overhead and can miss short-lived peaks/files.

**Raw disk** is observed temporary-root footprint: edit SQLite/WAL/cache, prepared view, key partitions/spill, bounded metadata and the **complete new saved CSV**. Input CSVs are excluded. This is not internal spill alone or disk beyond the requested output's size. Logical bytes and allocated `st_blocks*512` bytes are sampled separately. Preflight required 19,715,887,699 free bytes and observed 210,534,400,000.

For independent verification, owned results are retained with a same-inode hard link; borrowed results are renamed after operation phases. The sampler counts an inode once while both links exist. Owned retention extends allocation beyond production cleanup, so raw peaks can overstate the application-only lifetime peak. The **adjusted disk proxy** additionally subtracts retained-only Parquet/SQLite main-file bytes per sample once `st_nlink==1`; borrowed/document-owned caches are not subtracted. SQLite retention first checks no nonempty WAL/SHM/rollback journal is omitted.

Adjustment is sample-by-sample, not “raw maximum minus largest retained file.” Raw and adjusted peaks can coincide when production preparation already establishes the maximum, even if later retained bytes are excluded. Sampling, metadata and benchmark lifecycle differences still make the adjustment a proxy, not an exact GUI application peak.

| Rows | Workload | Worker HWM, MiB | Sampled tree RSS, MiB | Raw logical, MiB | Raw allocated, MiB | Adjusted logical proxy, MiB | Adjusted allocated proxy, MiB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 5M | Narrow boundary | 741.4 | 743.5 | 54.9 | 55.3 | 54.9 | 55.3 |
| 5M | Byte-wide boundary | 947.0 | 946.2 | 788.3 | 799.3 | 788.3 | 799.3 |
| 5M | Narrow append | 1,437.0 | 1,435.6 | 303.0 | 311.4 | 249.4 | 257.3 |
| 5M | Byte-wide append | 1,181.3 | 1,181.3 | 2,266.8 | 2,274.8 | 2,266.8 | 2,274.8 |
| 5M | Cancel owned mapping | 1,087.0 | 1,087.0 | 790.5 | 799.3 | 790.5 | 799.3 |
| 5M | Cancel SQLite write | 702.8 | 702.7 | 54.3 | 54.8 | 54.3 | 54.8 |
| 20M | Narrow boundary | 2,128.2 | 2,093.9 | 781.7 | 793.5 | 781.7 | 793.5 |
| 20M | Byte-wide boundary | 915.4 | 906.2 | 3,186.9 | 3,194.3 | 3,186.9 | 3,194.3 |
| 20M | Narrow append | 1,955.0 | 1,955.0 | 1,743.3 | 1,761.2 | 1,006.5 | 1,009.2 |
| 20M | Byte-wide append | 1,512.0 | 1,512.0 | 9,087.9 | 9,105.5 | 9,087.9 | 9,105.5 |
| 20M | Cancel owned mapping | 1,512.8 | 1,512.8 | 3,186.2 | 3,194.3 | 3,186.2 | 3,194.3 |
| 20M | Cancel SQLite write | 1,595.9 | 1,593.4 | 782.8 | 793.5 | 782.8 | 793.5 |

Cancellation resource totals include follow-up navigation/retry, not only the interruption instant. Borrowed caches remain legitimately document-owned during Save and are counted with the complete saved output.

## Actual cancellation, cleanup and retry

Both source sizes exercise two real-work phases:

- **Owned mapping:** prepare the full byte-wide current view, then cancel after **200 actual selected target rows** are consumed. The API raises `CancelledError`, publishes no plan and removes owned scratch. This is cooperative target-row cancellation; it does **not** establish interruption inside a native sort/CSV instruction or during preceding materialization.
- **SQLite apply:** prepare the narrow view and complete 10,000-cell plan, then cancel after the first **actual 2,048-row INSERT**. The observer reads the real writer connection's uncommitted rows, rather than inferring an INSERT from generator consumption or another reader connection. The unpublished transaction rolls back; borrowed-cache navigation remains valid.

| Rows | Observed phase | Before cancellation, s | Cancellation including cleanup, ms | Follow-up navigation/retry, s |
| --- | --- | --- | --- | --- |
| 5M | Cancel owned mapping | 64.832 | 9.899 | 67.629 |
| 5M | Cancel SQLite write | 3.447 | 0.118 | 1.284 |
| 20M | Cancel owned mapping | 195.200 | 51.267 | 256.041 |
| 20M | Cancel SQLite write | 134.600 | 0.074 | 3.439 |

Checks compare the complete original edit map, descriptors, allocator and SQLite version/patch counts, and verify only legitimate edit/borrowed-cache scratch remains. Fresh tokens read exact first editable `id,bucket` rows and complete an actual paste retry, checking every target/patch and before/after snapshot. Owned mapping retry prepares the full source again; its large follow-up time is excluded from cancellation latency. These cancellation workloads do not append; large append refusal/allocator/Save semantics are covered by ordinary append cases and focused tests.

## Independent verification and provenance

The view oracle generates effective raw rows from fixture formulas and initial structural/cell patches, independently determines membership/numeric-ID order and compares **every actual projected row**. Parquet is read directly. Native SQLite is opened read-only: complete `positions`, exact source identities and raw JSON payloads are checked, positions must be contiguous, and both payload/position table counts must equal the full selection. No application view reader or reconstructed Parquet supplies expected values. Full sequence/count equality covers completeness, uniqueness, bounds, order and unchanged projected cells.

A separately generated rectangle and explicit visual/source-column mapping provide every expected target, change, sparse patch, preview item, append count and allocator. All before/Undo and after/Redo generations are independently streamed through read-only SQLite and compared with complete expected patch maps; expected changes never come from the produced plan.

Append Save oracle generates all original effective rows, including rows excluded by the filter, then prior/new inserted rows in source identity order. Every saved raw field is compared, including hidden columns, NULL/empty/literal `NULL`, multiline/Unicode values and all-NULL appended rows. Saved CSV is parsed using explicit DuckDB all-string/quote/NULL rules and compared with the independent generator; it does not reuse the application preview parser. The parser engine is shared, a stated limitation, while the source/order/value oracle remains independent. Verifier timing/RSS are separate from operation sampling.

Checkout base was `410bf244f2c62f9014b712b3c8ee559727ded472`; this is the pre-stage base, not a claim that measured files were committed. Exact hashes identify the working implementation. Benchmark SHA-256: `9379cc2f0b42470aef10182229d6fcc81102842689a437a7b2cb20a8d1c8942a`. Fixture generator: `b7bdf7b9c0c45de33615e2ccfaeffa2ce10d461e6bc7b8951defae062edde1b8`. RSS helper: `43239af4b2bd8319e4da14c8db41f9162dbce85410e62e06e439b5a78e15e49d`; both helper hashes were also checked after the matrix.

| Runtime file | SHA-256 |
| --- | --- |
| paste.py | `0d972c52ebc524f9ee156d7722835537efe301dab1121093ea2a2ff824a83042` |
| core.py | `8455aab35a0958c3febc3ff2c6133762045851e3d7397ed2e805f0fc14195cfc` |
| selection_range.py | `e26bcfb9c2caa4c298c45cec53a2ceb61e80895ee6bd33413008393a0f536740` |
| edits.py | `a99a331bc413795518aba150647b71daa177d21b4155383877fe679cf5675d78` |
| wide.py | `88e6f8d7de8232d8e9c70f3849b5b6f19e9c4d33017d5fda668c02e3e90ed1be` |
| sort_types.py | `58bf7191a9c038ed0e4fe9b1368291c883042a0694504ce59ce32ab4fd066a1c` |
| csv_cache.py | `72ada8ab4f0023a30c0aaa612464c3ab7f0d3a9a216086eb4031404c2f4651ae` |
| csv_lines.py | `3c9ea65a327ef92bf09a792e548e2166bca7d2af557dbe7f7c4fe7ec9ad6c917` |
| text_formats.py | `e9fbdb27343d28becdc074d783cfd3b6d0db55c03745da0c706e49dbca5135b8` |
| filter_ops.py | `2f3e4c892d1f116210c5ba4084191ef99df2817d7e502e995eea9d8a10662e00` |

All four complete source files were hashed again after all workers and matched the input table. Script/runtime start/end integrity flags are true in raw and published JSON. Prior failed-trial evidence is kept separate from these post-fix results.

## Limits

These are single local Apple Silicon non-Qt observations. Six-column compressible byte-wide inputs and small forced-native-storage smoke are not measurements of thousands of columns, arbitrary payload compressibility/cardinality, concurrent tabs, other systems, all clipboard formats or multi-million-cell clipboard input. Admission intentionally caps input at 10,000 cells/4 MiB; the full run does not stress the maximum byte cap. Invalid input/limit/GUI-guard cases have separate regressions.

All projected prepared cells are checked. Hidden original fields in boundary-only workloads are established through unchanged complete history; all saved document fields are exhaustively checked in append cases. Post-paste filtered requery/paint and actual OS clipboard interactions are outside this benchmark. No GUI responsiveness, frozen/Cocoa acceptance, VoiceOver or native-instruction interruption is claimed. Source/frozen packaging and exact-commit four-platform CI remain separate delivery gates. Hardware, OS scheduling, cache state and data shape can alter time, RAM and disk.

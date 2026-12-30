# Configurable search and capture replacement: 5 and 20 million rows

## Result and reproduction

All eight ordinary workload pipelines and all six cancellation workers passed. Every actual prepared view, complete replacement plan, selected raw source identity/order, bounded preview and navigation probe was independently verified. Both history workloads at both sizes passed complete SQLite before/after verification and one-batch Undo/Redo snapshot checks. All four full source SHA-256 digests and the benchmark/runtime code hashes remained unchanged.

Run from the repository root:

```sh
PYTHONPATH=src .venv/bin/python scripts/benchmark_search.py --cancel
```

The completed run started at **2026-12-29T23:28:09.892329+00:00** and finished at **2026-12-29T23:50:29.400252+00:00**. Environment: macOS-27.2.1-arm64-arm-64bit, Python 3.12.13, DuckDB 1.5.6, Polars 1.44.2 and google-re2 1.1.20251105. Workers ran sequentially without concurrent project tests/builds. Each workload was measured once in a fresh non-Qt process. The filesystem cache was not flushed; these are observations rather than repeated-run averages or throughput guarantees. A final 10,000-row smoke run passed the four full-view/plan oracles and three cancellation phases before these measurements.

The [benchmark-results.json](benchmark-results.json) preserves all observations, exact options, overlays, limits, per-phase timings, process inventories, verifier measurements and provenance. Only the four fixture source paths were normalized to project-relative `build/typed-sort/` paths. Unmodified incremental logs remain in ignored `build/search/run.jsonl`, `run.stderr` and `results.json`; stderr was empty. Inputs are reused read-only when present; missing inputs are generated under this benchmark's own `build/search/fixtures/` directory.

## Measurement scope

Each ordinary worker constructs the small disk-backed unsaved edit snapshot, prepares the current filtered/sorted view, runs three actual cached-view navigation probes, prepares a complete replacement plan and, for two workloads, prepares one disk-backed history batch and copies its before/after snapshots for Undo/Redo. Phase timers exclude Python startup, initial edit construction, artifact retention/cleanup and independent verification. The phase sum below includes exactly the named ordinary phases; it is not the entire subprocess lifetime. Every ordinary result is verified in another process after the measured worker exits.

Worker RSS is the process lifetime high-water mark from `ru_maxrss`, recorded after the operation phases; it includes imports, initial edits, DuckDB and matching allocations. macOS reports bytes directly. The separate tree metric is the largest sampled simultaneous sum of current RSS for the worker and all discovered descendants, including regex services, resource tracker and retry helpers. It is a **sampled lower bound**, counts shared resident pages in each process and excludes the outer harness/verifier. It can be slightly below the worker's high-water mark if a brief peak falls between samples. True child lifetime HWMs, particularly for terminated services, are unavailable, so the component-HWM upper bound is explicitly null; sampled component maxima are not presented as an upper bound or as exact total memory.

The native macOS sampler uses `libproc` with PID/birth identities and recursive child discovery. Every measured service PID in every case appeared in its process inventory. Linux discovery enumerates every task TID's child list, including children spawned from executor threads, but that introspection path was not executed locally. Nominal sampling is every 20 ms; the largest observed interval was 188.278 ms. Disk scanning and process introspection add sampling overhead, and short-lived files/peaks can be missed.

Temporary disk records logical sizes and allocated `st_blocks * 512` bytes separately in the worker temporary root. It includes edit SQLite/WAL/cache, prepared view, plans, DuckDB spill and retained history, while excluding input CSVs. View and history artifacts are retained by same-filesystem renames for verification, rather than duplicating the large history. The sampled worker totals also cover retention/checkpoint/cleanup; cancellation-worker totals include subsequent navigation/retry. Artifacts are removed after verification.

DuckDB keeps its existing two threads and 512 MiB connection budget; this is not a whole-process RAM cap. RE2 is compiled/matched in an owned spawned service with an 8 MiB engine budget. Recorded limits are 4096 UTF-8 pattern bytes, a 1 MiB replacement template, 64 captures, 1 MiB per input cell, at most 4096 cells/1 MiB input per batch, 100,000 candidate matches per cell, 8 MiB output per cell and 16 MiB responses. Startup has a 15-second watchdog; compilation and batches have two-second watchdogs with 20 ms cancellation polling. These service/IPC limits supplement the engine budget and do not bound every Python/DuckDB allocation.

The largest observed request pickle envelope was 1,048,619 bytes, including framing/control data; maximum batch cell content was 1,048,576 UTF-8 bytes. The largest observed successful response envelope was 69,668 bytes. Request sizes are equivalent Python-pickle envelope diagnostics; response sizes use the service's protocol-5 response encoding. The benchmark observes the real service calls/transport without substituting an engine. This bounded diagnostic serialization overhead is included in operation timing/RSS.

## Inputs and workloads

The narrow schema is `id,integer,number,date,bucket`. The byte-wide profile adds a 256-byte payload: a distinct per-row hexadecimal prefix repeated 16 times. It is compressible, not one constant blob. Numeric formulas cycle through 1,000,003 values; dates cycle through 8,000 days. Raw input includes NULL, quoted empty strings, invalid Unicode text, NaN, invalid dates, signs, leading zeroes and exponent spellings.

There are 29 deterministic unsaved cell patches per ordinary source. They include the earlier 17 typed-sort edits plus case/word sentinels at the first, middle, tail and unloaded rows: `KEEP`, `keeper`, `keep_1`, `keep.keep`, `keep—keep`, combining marks and Cyrillic neighbours. Exact overlay tuples are in JSON. The current view filters case-insensitive `bucket contains keep` and sorts typed integer `id` descending, selecting 2,500,007 or 10,000,007 effective rows. Every full payload column remains in wide prepared results.

| Source rows | Profile | Bytes | SHA-256 |
| --- | --- | --- | --- |
| 5,000,000 | narrow | 255,178,802 | `be523efff15b651d546aaddfc7a5ac35f2af9b370e35f0dff547df5c4fbdb041` |
| 5,000,000 | wide | 1,550,178,812 | `cc6ed08944a75c576f6a1a4596f26ce4a7fedde8480319d0a7f981a62e48b46d` |
| 20,000,000 | narrow | 1,034,048,615 | `f15d14291554c372dfe59ae0beebbaf235e149a4a46b92646052623987b9702f` |
| 20,000,000 | wide | 6,214,048,625 | `b2e9a010958c33118d743fea9aad21889c5d7f3e124e277f29cd444b9f461837` |

The four workloads are:

- **Narrow case-sensitive literal:** scope `bucket`, replace literal `keep` with `changed`. Case variants remain distinct. Replacing this predicate column changes filter membership; the full frozen original plan is applied through one history batch.
- **Narrow whole word:** scope `bucket`, case-insensitive literal `keep`, Whole word enabled, replacement `found`. The oracle independently checks Unicode L/M/N/underscore neighbours. This case verifies the full disk plan and preview/counts without preparing a bulk history generation.
- **Wide date captures:** scope `date`, regex `^([0-9]{4})-([0-9]{2})-([0-9]{2})$`, replacement `\g<3>/\g<2>/\g<1>`. It deliberately matches date spellings, not calendar validation; for example a syntactically shaped invalid calendar date still matches. One disk history batch is prepared and verified.
- **Wide scoped integer:** scope `integer`, regex `^([+-]?)([0-9]+)$`, replacement `\g<1>n\g<2>`. Display order is `bucket,date,integer,id,number,payload`, so Find must return real model column index 2 while the plan must retain original source column index 1. The complete plan is checked without bulk history preparation.

Every workload probes first, unloaded-middle and last matching cells through the actual cached-view Find API. These probes are not called exhaustive navigation tests; completeness is separately established by verifying all prepared rows and complete replacement plans.

## Full result counts

| Source rows | Workload | Actual prepared rows | Changed cells | Occurrences | One disk batch |
| --- | --- | --- | --- | --- | --- |
| 5,000,000 | Narrow case-sensitive literal | 2,500,007 | 2,500,005 | 2,500,009 | Yes |
| 5,000,000 | Narrow whole word | 2,500,007 | 2,500,001 | 2,500,004 | Plan only |
| 5,000,000 | Wide date captures | 2,500,007 | 2,499,257 | 2,499,257 | Yes |
| 5,000,000 | Wide scoped integer | 2,500,007 | 2,499,258 | 2,499,258 | Plan only |
| 20,000,000 | Narrow case-sensitive literal | 10,000,007 | 10,000,005 | 10,000,009 | Yes |
| 20,000,000 | Narrow whole word | 10,000,007 | 10,000,001 | 10,000,004 | Plan only |
| 20,000,000 | Wide date captures | 10,000,007 | 9,997,016 | 9,997,016 | Yes |
| 20,000,000 | Wide scoped integer | 10,000,007 | 9,997,009 | 9,997,009 | Plan only |

Preview storage remained bounded to the first 100 changed cells. Full occurrence counts include multiple matches within a cell; changed-cell counts are independent of occurrence counts. NULL never matched. Empty/invalid/nonmatching values and unrelated columns were retained in the actual prepared view and initial snapshots.

## Timings

All ordinary timings are seconds. Find contains the three separately timed probes in first / middle / last order. Independent oracle time is excluded from operation phases and operation memory sampling.

| Source rows | Workload | Prepare view, s | Find first / middle / last, s | Preview, s | Prepare history, s | Phase sum, s | Separate oracle, s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 5,000,000 | Narrow case-sensitive literal | 1.876 | 0.078 / 0.049 / 0.135 | 8.875 | 7.765 | 18.777 | 34.624 |
| 5,000,000 | Narrow whole word | 2.279 | 0.259 / 0.199 / 0.260 | 9.132 | — | 12.129 | 23.278 |
| 5,000,000 | Wide date captures | 3.748 | 0.917 / 0.603 / 0.897 | 31.507 | 8.368 | 46.040 | 40.117 |
| 5,000,000 | Wide scoped integer | 3.780 | 0.936 / 0.607 / 0.875 | 27.431 | — | 33.630 | 26.236 |
| 20,000,000 | Narrow case-sensitive literal | 9.425 | 0.363 / 0.216 / 0.567 | 38.650 | 35.590 | 84.811 | 148.195 |
| 20,000,000 | Narrow whole word | 11.532 | 1.675 / 0.982 / 1.500 | 43.046 | — | 58.736 | 90.986 |
| 20,000,000 | Wide date captures | 15.816 | 2.857 / 1.809 / 3.427 | 130.856 | 34.383 | 189.148 | 161.804 |
| 20,000,000 | Wide scoped integer | 16.244 | 3.606 / 2.264 / 3.339 | 116.832 | — | 142.286 | 104.550 |

The snapshot-copy timings below are microseconds. They measure immutable history publication/Undo/Redo references, rather than rebuilding the filtered table or painting a GUI. The complete before/after contents were independently verified; one DiskBatch represents the full replacement.

| Source rows | Workload | Publish snapshot, µs | Undo snapshot, µs | Redo snapshot, µs |
| --- | --- | --- | --- | --- |
| 5,000,000 | Narrow case-sensitive literal | 0.292 | 0.333 | 0.250 |
| 5,000,000 | Wide date captures | 0.417 | 0.292 | 0.292 |
| 20,000,000 | Narrow case-sensitive literal | 0.458 | 0.292 | 0.375 |
| 20,000,000 | Wide date captures | 0.500 | 0.292 | 0.250 |

## RAM and temporary disk

MiB means 1,048,576 bytes. Worker HWM and sampled tree RSS have the distinct scopes described above. Cancellation resource totals include follow-up navigation/retry and therefore are not resource peaks solely at the interruption instant.

| Source rows | Workload | Worker HWM RSS, MiB | Sampled tree RSS, MiB | Logical temporary, MiB | Allocated temporary, MiB |
| --- | --- | --- | --- | --- | --- |
| 5,000,000 | Narrow case-sensitive literal | 745.1 | 745.1 | 425.8 | 439.1 |
| 5,000,000 | Narrow whole word | 714.2 | 714.1 | 181.9 | 192.6 |
| 5,000,000 | Wide date captures | 860.5 | 910.5 | 701.4 | 720.5 |
| 5,000,000 | Wide scoped integer | 799.5 | 848.7 | 689.4 | 720.0 |
| 5,000,000 | Compile request cancellation | 577.0 | 614.0 | 0.1 | 0.1 |
| 5,000,000 | Batch request cancellation | 718.4 | 765.9 | 523.3 | 527.5 |
| 5,000,000 | History cancellation | 717.6 | 758.2 | 88.7 | 89.0 |
| 20,000,000 | Narrow case-sensitive literal | 757.9 | 757.8 | 1838.3 | 1875.1 |
| 20,000,000 | Narrow whole word | 792.3 | 792.3 | 1620.7 | 1650.8 |
| 20,000,000 | Wide date captures | 886.8 | 934.4 | 7072.5 | 7134.0 |
| 20,000,000 | Wide scoped integer | 906.4 | 947.2 | 7127.1 | 7178.9 |
| 20,000,000 | Compile request cancellation | 690.8 | 736.9 | 568.5 | 593.0 |
| 20,000,000 | Batch request cancellation | 922.5 | 974.6 | 4894.2 | 4939.6 |
| 20,000,000 | History cancellation | 727.1 | 772.0 | 1422.8 | 1439.5 |

## Actual cancellation, cleanup and retry

For each source size, three different phases were exercised:

- **Compile request:** a 64-capture pattern with repeated bounded groups is sent to the real service. The harness records completed request transmission and service-process CPU-counter progress while that compilation request remains pending, then cancels. This occurs before the CSV scan; the row-count label identifies the associated fixture, not a scanned-row throughput measurement.
- **Batch request:** a 1 MiB `a` payload is added as one unsaved tail-cell patch, within the cell/input cap. An actual capture replacement request processes that admitted cell after source/view preparation. Cancellation follows completed transmission and service CPU progress while the request is pending.
- **History apply:** after the full literal plan exists, the iterator resumes after the first actual 2,048-row SQLite INSERT batch, then cancellation aborts the unpublished transaction. Caller snapshots and all original edits remain intact.

The service evidence establishes an **active compilation/batch service request**. It does not identify a native RE2 instruction or prove that cancellation interrupted the native engine at a particular instruction. The exact evidence and native CPU counter units are retained in JSON. Normal watchdog/invalid-pattern/limit semantics are also covered by focused tests; they are not claimed as separate large-file timeout measurements here.

| Source rows | Phase | Work before cancellation, s | Cancellation, ms | Follow-up navigation/retry, s |
| --- | --- | --- | --- | --- |
| 5,000,000 | Compile request cancellation | 0.055 | 10.137 | 3.303 |
| 5,000,000 | Batch request cancellation | 4.679 | 52.326 | 3.468 |
| 5,000,000 | History cancellation | 9.903 | 0.324 | 1.854 |
| 20,000,000 | Compile request cancellation | 0.063 | 9.174 | 14.304 |
| 20,000,000 | Batch request cancellation | 18.675 | 192.242 | 14.257 |
| 20,000,000 | History cancellation | 38.460 | 0.510 | 7.953 |

The four regex cancellations raised `CancelledError` without publishing a replacement plan. Both history cancellations raised `CancelledError` without publishing an after snapshot; their already completed input plans were discarded after the check. Owned scratch was cleaned, all recorded target service processes were reaped and the caller's complete initial edit snapshot was unchanged. Fresh tokens then read the exact first two and final two editable `id,bucket` rows from the same source and successfully ran a fresh regex service retry over matching, nonmatching, NULL and empty values. Follow-up time and its resource costs are recorded separately from cancellation latency. The original source files stayed unchanged.

## Independent verification and provenance

Every actual prepared Parquet row is streamed and compared to an independently generated effective raw row in expected numeric-ID descending order. This includes every selected source ID, every visible raw column, NULL/empty distinction and the full 256-byte wide payload. Exact sequence comparison proves completeness, bounds, uniqueness and order, including unchanged and nonmatching cells; it does not infer prepared-view completeness merely from change counts.

The verifier independently walks all effective source IDs again, applies raw string/Unicode-category or fixed ASCII-format logic and compares every ordered disk-plan entry: source ID, original source column, before value and after value. It counts all occurrences, rejects duplicates with a bounded source-ID bitmap, compares the complete plan and first 100 preview cells, and checks all navigation probes. Date captures are checked by fixed-position digit/hyphen checks and rearrangement; integer captures use explicit ASCII digit/sign logic. It does not invoke the application's matchers or RE2 as its oracle.

History verification independently streams the immutable SQLite versions through a readonly connection, checks all original patches and every expected bulk after-patch, and verifies Undo/Redo descriptors refer to the completely checked before/after generations. It retains only the current row, bounded batches, small initial overlay and source-ID bitmap, rather than millions of Python changes. Save As/export and post-Undo GUI/query refresh timing are not part of this benchmark.

The checkout base was `9ccd8623ed81a4699ce382b6ec6a59bc329af8c0`. That is the base commit, not a claim that the implementation was already committed: exact runtime source hashes identify the measured working files. Benchmark SHA-256 was `43239af4b2bd8319e4da14c8db41f9162dbce85410e62e06e439b5a78e15e49d` and fixture generator SHA-256 was `b7bdf7b9c0c45de33615e2ccfaeffa2ce10d461e6bc7b8951defae062edde1b8`. Start/end checks confirmed all of these runtime/script hashes remained unchanged throughout the run:

| File | SHA-256 |
| --- | --- |
| core.py | `cad0f4a81cf0bc8c59fcc0e529a45f221cb8b1cbcdd3fadb8f3af7a9403e4e42` |
| replace.py | `a999ac8eb45ab1ed940beb4d31aedf210573a3d4e941f177cc215124f1245f01` |
| search.py | `cadfb12eabd112c9b128d2dd9606b1fecc930e0aad049facb5d9edff1b0aa62e` |
| search_worker.py | `897223aca54d887b0ae2eb784c7b73d679484155f882fa5b65f392ffa339751f` |
| edits.py | `a99a331bc413795518aba150647b71daa177d21b4155383877fe679cf5675d78` |

After all workloads and cancellations finished, the four complete source files were hashed again and matched the input digests above. Both source-integrity and code-integrity flags are true in the preserved JSON.

## Limits

These are single local Apple Silicon measurements with a compressible byte-wide six-column profile. They do not measure a thousands-of-columns/forced-wide backend, other operating systems, concurrent tabs, every regex dialect feature, structural row edits or all source/SQL paths. Those cases require their focused regressions or separate measurements. Linux all-task child discovery is implemented but untested locally. Worker/service RSS sampling is a lower bound with shared-page double counting, not exact peak physical memory; missing service HWMs are explicitly identified. The unchanged engine limits are not whole-process RAM limits.

No GUI responsiveness, native instruction-level interruption, VoiceOver or frozen/Cocoa acceptance is claimed by this non-Qt benchmark. Source/frozen packaging and four-platform exact-SHA CI are separate delivery gates. Different selection rates, cardinalities, payload compressibility, cache state, hardware and OS load can change timing, RAM and disk costs.

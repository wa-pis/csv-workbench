# Whole-view column profile measurements

## Status and scope

The sequential frozen-code matrix completed **14/14 cases** with complete independent verification, from **2026-12-30T03:46:17.977391+00:00** to **2026-12-30T04:10:18.936533+00:00** (**1440.959 seconds**, including separate verifiers and full-file hash checks). All eight ordinary workloads and all six cancellation workloads passed. Final full source hashes and runtime/harness equality checks passed. This establishes the resource matrix result; exact-SHA standalone delivery remains a separate acceptance gate.

The raw, incrementally checkpointed results remain in ignored `build/column-profile/full/results.json`. The [published complete results](benchmark-results.json) preserve all recorded values except the four fixture `source` paths, normalized to project-relative `build/typed-sort/...` paths. No input fixture was modified. Exact-SHA standalone CI and native delivery acceptance are separate gates.

Every operation profiles the complete effective `bucket contains keep` selection, including a filter on the profiled bucket itself. The caller displays only `id` and requests integer `id DESC` sorting: profiling ignores layout/order while retaining predicates. Unsaved cell edits, a deleted original row and one prior inserted row are present. The selected population is **2,500,002** from 5 million source rows and **10,000,002** from 20 million. No result is limited to loaded table rows.

## Ordinary workloads

All sizes below use binary MiB (1,048,576 bytes). Times are seconds. Worker HWM is the fresh operation process lifetime `ru_maxrss`; sampled RSS is the simultaneous operation worker plus observed descendants, excluding harness and verifier. These are different measurements.

| Source rows | Target / kind | Operation s | Worker HWM MiB | Sampled tree RSS MiB | Raw temp logical / allocated MiB | Adjusted temp logical / allocated MiB |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 5,000,000 | bucket / text (narrow) | 2.759 | 208.95 | 208.89 | 0.30 / 0.32 | 0.30 / 0.32 |
| 5,000,000 | number / number (narrow) | 20.381 | 453.53 | 445.30 | 52.89 / 53.13 | 52.89 / 53.13 |
| 5,000,000 | id / integer (wide) | 16.718 | 512.88 | 512.88 | 42.44 / 43.15 | 42.44 / 43.15 |
| 5,000,000 | date / date (wide) | 4.135 | 226.50 | 226.44 | 11.79 / 12.51 | 11.79 / 12.51 |
| 20,000,000 | bucket / text (narrow) | 49.474 | 216.98 | 216.97 | 8.07 / 8.07 | 8.07 / 8.07 |
| 20,000,000 | number / number (narrow) | 55.957 | 422.36 | 414.22 | 112.32 / 116.59 | 112.32 / 116.59 |
| 20,000,000 | id / integer (wide) | 75.735 | 848.48 | 848.47 | 298.98 / 316.68 | 298.98 / 316.68 |
| 20,000,000 | date / date (wide) | 38.000 | 267.06 | 267.03 | 46.90 / 47.78 | 46.90 / 47.78 |

The 20M high-cardinality ID workload used **848.48 MiB worker HWM** and **848.47 MiB sampled RSS**. The largest worker/process-tree RSS across the combined cancellation/navigation/retry cases was **907.31 MiB**, from the 20M scan-cancel lifecycle. The unchanged **512 MiB DuckDB limit is per connection, not a whole-process RSS cap**. Frequency and typed ordering use disk; the returned summary stays bounded. Fresh processes do not imply cold OS filesystem caches, and single-run results are observations rather than confidence intervals.

### Phase evidence

Nested phases overlap and must not be added. Extraction includes COPY, scan and frequency flushes; summarization includes typed staging, sort and histogram processing. Operation time additionally includes setup, revision checks and cleanup. Instrumentation hashes every scanned raw value and independently parses/hashes/checks every histogram typed input; these diagnostic costs are included.

| Source rows | Case | COPY s | Extraction s | Frequency SQL flush s | Summary s | Typed sort s | Histogram s |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 5,000,000 | narrow-bucket | 0.616 | 2.742 | 0.001 | 0.000 | — | 0.000 |
| 5,000,000 | narrow-number | 0.759 | 7.940 | 5.076 | 12.397 | 1.489 | 6.553 |
| 5,000,000 | wide-id | 1.251 | 4.767 | 1.436 | 11.917 | 0.376 | 5.400 |
| 5,000,000 | wide-date | 1.243 | 4.101 | 0.767 | 0.017 | 0.006 | 0.014 |
| 20,000,000 | narrow-bucket | 13.703 | 49.391 | 0.020 | 0.000 | — | 0.000 |
| 20,000,000 | narrow-number | 3.454 | 42.562 | 30.457 | 13.341 | 1.720 | 7.173 |
| 20,000,000 | wide-id | 5.191 | 20.572 | 6.384 | 55.074 | 2.100 | 25.431 |
| 20,000,000 | wide-date | 25.426 | 37.895 | 3.373 | 0.019 | 0.007 | 0.016 |

The number column has roughly two million distinct raw spellings but 1,000,005 exact typed groups after filtering; equivalent spellings merge only for typed bins. The byte-wide date fixture cycles through 8,000 dates before filtering; the even-row predicate leaves 4,002 valid typed date groups after edits. The bucket workload has one selected raw value and has no numeric histogram.

### Independently verified counts

`Invalid` follows validation and can overlap NULL/empty counts. `Nonempty invalid` is disjoint. Raw distinct excludes NULL and includes empty strings; typed groups include valid nonempty values only.

| Source rows | Target | NULL | Empty | Invalid | Nonempty invalid | Valid | Raw distinct | Typed groups | Bins |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 5,000,000 | bucket | 0 | 0 | 0 | 0 | 2,500,002 | 1 | 0 | 0 |
| 5,000,000 | number | 251 | 251 | 1,001 | 499 | 2,499,001 | 1,999,413 | 1,000,005 | 64 |
| 5,000,000 | id | 0 | 0 | 0 | 0 | 2,500,002 | 2,500,002 | 2,500,002 | 64 |
| 5,000,000 | date | 250 | 251 | 999 | 498 | 2,499,003 | 4,005 | 4,002 | 64 |
| 20,000,000 | bucket | 0 | 0 | 0 | 0 | 10,000,002 | 1 | 0 | 0 |
| 20,000,000 | number | 1,001 | 1,000 | 3,999 | 1,998 | 9,996,003 | 2,000,013 | 1,000,005 | 64 |
| 20,000,000 | id | 0 | 0 | 0 | 0 | 10,000,002 | 10,000,002 | 10,000,002 | 64 |
| 20,000,000 | date | 997 | 998 | 3,987 | 1,992 | 9,996,015 | 4,005 | 4,002 | 64 |

Numeric totals below were checked against independent integer/Fraction arithmetic. Every displayed average has `status="rounded"`, `precision=38`, half-even rounding and no unavailability reason. Exact totals have `status="exact"`; bounded extrema are verified against the complete valid population.

| Source rows | Target | Exact total | 38-significant-digit average (rounded) |
| ---: | --- | --- | --- |
| 5,000,000 | number | `499960924.69` | `2.0006431557650437114671022540607226648e2` |
| 5,000,000 | id | `7249997500004` | `2.8999966800042559965952027238378209297e6` |
| 20,000,000 | number | `499931570.04` | `5.0013147258959406074608020825924121872e1` |
| 20,000,000 | id | `100999990000004` | `1.0099996980001003999799200040159991968e7` |

## Cancellation and continued operation

The canceled future remains retained while asserting that owned scratch is already removed. No partial summary is accepted. Each case verifies the caller edit descriptor and complete initial patch map, checks the source revision, navigates to the first two effective rows, then performs and independently verifies a complete retry. Resource measurements for these cases cover the **combined canceled operation, navigation and complete retry lifecycle**, not the canceled phase alone.

| Source rows | Phase | Work before request s | Request to failed future ms | Navigation + complete retry s | Worker HWM MiB | Sampled tree RSS MiB |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 5,000,000 | value-scan | 1.260 | 0.386 | 18.123 | 517.38 | 517.38 |
| 5,000,000 | typed-grouping | 11.979 | 12.686 | 18.004 | 518.30 | 511.23 |
| 5,000,000 | extract-native | 0.031 | 1.828 | 21.261 | 502.08 | 493.84 |
| 20,000,000 | value-scan | 5.584 | 0.852 | 91.383 | 907.31 | 907.31 |
| 20,000,000 | typed-grouping | 126.359 | 51.359 | 131.640 | 872.97 | 872.91 |
| 20,000,000 | extract-native | 0.042 | 2.109 | 80.667 | 423.34 | 415.23 |

| Source rows | Phase | Raw temp logical / allocated MiB | Adjusted temp logical / allocated MiB |
| ---: | --- | ---: | ---: |
| 5,000,000 | value-scan | 42.44 / 43.15 | 42.44 / 43.15 |
| 5,000,000 | typed-grouping | 43.42 / 44.15 | 43.42 / 44.15 |
| 5,000,000 | extract-native | 52.89 / 53.13 | 52.89 / 53.13 |
| 20,000,000 | value-scan | 293.41 / 310.59 | 293.41 / 310.59 |
| 20,000,000 | typed-grouping | 301.67 / 319.37 | 301.67 / 319.37 |
| 20,000,000 | extract-native | 112.32 / 116.09 | 112.32 / 116.09 |

The scan and grouping cases cancel after **200 actual callbacks**. The scan boundary follows real `_FrequencyWriter.add` work (before its first SQL flush); grouping follows complete frequency extraction and SQLite writes, typed staging/sorting and 200 real histogram inputs. An Event handshake briefly holds that observed cooperative boundary while the controller requests cancellation and releases it. Their latency is **boundary-coordinated release/check/completion latency**, not free-running cancellation or native-sort interruption. Grouping proves 306 actual frequency flushes and 2,500,002 fully counted rows at 5M, and 1,221 flushes and 10,000,002 fully counted rows at 20M before cancellation.

The native-extraction case uses no worker pause or Event barrier. The controller observes a running future, active `_copy_values`/DuckDB connection, zero Python-scanned values and at least **65,536 bytes of actual `values.parquet` output**, beyond a mere Parquet header. It rechecks those observations immediately before requesting cancellation. The 5M case recorded **83,146 bytes at both observations**, active connection/copy, zero scanned values, `future_done_at_request_observation=false` and `worker_paused_for_cancellation=false`. This establishes an unpaused in-flight COPY request, without claiming the exact instruction at which native execution was interrupted. The 20M case recorded **66,459 bytes at both observations** with the same active/zero-scan/running-future/unpaused conditions. Native request-to-failed-future latency was **1.828 ms at 5M** and **2.109 ms at 20M**. Both cleanups and complete retried number profiles passed their full independent oracles.

## Independent verification and preserved evidence

Each measured operation runs in a fresh child. A different fresh child performs verification after operation sampling stops; its wall time, memory and scratch do not enter operation resource figures. The verifier never calls the application numeric parser, sum, binning, profile reducer or query preparation as its expected-result oracle. It independently reconstructs the edit overlay and selected source membership from immutable SHA-anchored fixture formulas. It computes the complete expected source-ID/raw-value stream hash and raw-value multiset digest, rebuilds every raw frequency on disk in a separate bounded-cache SQLite database and compares every actual `(is_null, raw value, frequency)` record. No high-cardinality Python frequency dictionary is retained.

The actual frequency database is hard-linked only after production commit and connection close, with no nonempty WAL/SHM/journal sidecar. The verifier compares all rows from that actual artifact, rather than a reconstruction or a preview. Every scanned actual raw value additionally contributes to the order-independent type-tagged SHA256 modular-sum/XOR diagnostic. The public API exposes values rather than a source-ID trace: the report therefore claims complete raw-value/multiset/frequency verification, **not an observed actual source-ID or prepared-row identity trace**. The expected source-ID/raw-value digest separately documents independent membership.

Numeric fixture values are independently parsed into exact integer cents; IDs use exact integers and dates use strict ISO validation and ordinal days. Disk typed frequencies merge equivalent keys with complete weights. Every actual histogram input is independently checked for exact key order and contributes to a weighted typed-key multiset and full group count. These are compared with all independently rebuilt typed weights, then every bounded bin lower/upper/raw representative and count is checked. Cuts are independently constructed at ceil(j*N/64); repeated typed values remain indivisible. All valid weights, counts, top-20 raw tie ordering, NULL/empty flags, preview text/length/truncation and extrema membership are checked.

Exact numeric totals use independent integer/Fraction arithmetic; averages use an independent 38-digit Decimal half-even context and its inexact flag. This fixture-specific oracle covers the complete large result, while arbitrary-length integers/exponents, underflow, precision budgets, carry, cancellation during exponent parsing and order-invariant availability have independent focused unit/arithmetic tests. A fixture with integral cents does not by itself verify every arbitrary decimal grammar case.

Acceptance requires all four verification booleans per case: `complete_observed_value_multiset_digest_verified`, `complete_sqlite_frequencies_and_weights_verified`, `complete_counts_top20_extrema_numeric_metrics_bins_verified` and `complete_actual_typed_input_multiset_order_group_count_verified`. Recorded scalar fields include `verified_complete_selected_value_count`, `verified_complete_raw_frequency_groups`, `oracle_counts`, `oracle_typed_group_count`, `oracle_histogram_bins` and `oracle_numeric_metrics`. Cancellation retries receive the same full oracle as ordinary operations. Failed worker evidence is preserved rather than erased or silently retried.

## Sampling, disk scope and numeric limits

The sampler targets a nominal **20 ms** interval using the reused process-tree inspector, recording simultaneous worker/descendant RSS, process identity/birth, per-component sampled maxima and the largest actual sampling gap. The macOS run uses process introspection rather than a shell process listing. Linux traversal includes all task TIDs to discover services spawned from executor threads; that Linux implementation was not exercised by this macOS measurement. There is no claimed service HWM upper bound: `component_hwm_upper_bound_bytes` is null and sampled component maxima are not substituted for one. Shared pages count once in each process. The operation process lifetime HWM is reported separately.

Across all 14 completed cases, the largest observed sampler gap is **150.386 ms**. Per-case `rss_sample_count`, `maximum_sampling_gap_ms`, `process_inventory` and `rss_sampling_method` remain in raw JSON. The interval is not a guarantee that all short-lived memory or disk peaks were observed.

Each worker sets **TMPDIR, SQLITE_TMPDIR and POLARS_TEMP_DIR** to its own isolated sampled directory. Disk sampling walks visible files, uses logical file length and allocated `st_blocks * 512` separately, and de-duplicates hard links by device/inode. It covers initial edit storage, SQLite/journals, extracted/staged/ordered Parquet and visible native spill; original source files and independent verifier work are excluded. Hidden or unlinked native temporary files and between-sample peaks can escape filesystem enumeration, so these are observed visible-file measurements rather than proof of total OS temporary I/O.

The retained verifier frequency inode can outlive the production-owned path. Raw footprint includes it; an additional application-disk proxy subtracts that inode only when `st_nlink==1` proves the original production link has been removed. While both links exist it counts once. The closed/committed main file has no missing nonempty journal/WAL sidecars. Metadata and diagnostic overhead remain, and the adjusted proxy is not an exact GUI lifetime measurement. Raw and adjusted maxima coincide for all 14 completed cases because their peaks occur while production owns the same data. Cancellation figures also include complete retry work.

Frequencies and typed staging use batches bounded by **8,192 rows / 8 MiB**, profile Parquet consumption uses 512-row batches, and SQLite cache/mmap policy remains bounded. Results retain at most 20 top records and 64 bins; labels carry explicit full character length and truncation metadata with at most 1,024 characters (numeric extrema may use a smaller bounded helper preview). Returned summaries have no scratch, reader or edit-store owner. Existing maximum source-field/record width can still affect transient parser and comparison memory.

Exact sum is limited by the **16,384-digit monotonic input-span/carry budget**. Average has **38 significant digits**, exact when no rounding is needed and otherwise explicitly half-even rounded. Empty and numeric zero differ; unavailable metrics carry a reason while counts/frequencies/extrema continue. Huge exponent rendering is bounded symbolic scientific notation and can independently make a scalar unavailable. These are calculation/display bounds, not approximate sampling of the population.

## Fixtures, environment and provenance

This sequential run uses **macOS-27.2.1-arm64-arm-64bit**, Python **3.12.13**, DuckDB **1.5.6**, Polars **1.44.2** and SQLite **3.53.1**. Disk preflight recorded **173,260,800,000 free bytes** against **19,715,887,699 required bytes**. No competing local test/build/benchmark workload was intentionally run during the measured matrix.

Narrow input has five columns; byte-wide input has six, adding a 256-byte payload with varying prefixes. This is **byte width, not thousands of columns**. Both retain Unicode/NULL/empty/invalid numeric and date examples. High-cardinality ID measurements use every distinct selected ID; number spellings deliberately contain typed-equivalent forms.

| Rows | Profile | Bytes | Immutable fixture SHA256 |
| ---: | --- | ---: | --- |
| 5,000,000 | narrow | 255,178,802 | `be523efff15b651d546aaddfc7a5ac35f2af9b370e35f0dff547df5c4fbdb041` |
| 5,000,000 | wide | 1,550,178,812 | `cc6ed08944a75c576f6a1a4596f26ce4a7fedde8480319d0a7f981a62e48b46d` |
| 20,000,000 | narrow | 1,034,048,615 | `f15d14291554c372dfe59ae0beebbaf235e149a4a46b92646052623987b9702f` |
| 20,000,000 | wide | 6,214,048,625 | `b2e9a010958c33118d743fea9aad21889c5d7f3e124e277f29cd444b9f461837` |

Fixtures remain under `build/typed-sort/typed-sort-{narrow,wide}-{5000000,20000000}.csv`. The harness verifies full file hashes against their manifests before work and recomputes them after the complete matrix. Every fixture start/end hash equals its immutable manifest SHA256; `all_source_sha256_unchanged=true` records the completed check. All generated small smoke inputs are separate. Large fixtures are prerequisites and are never regenerated by this harness.

The source checkout base is `0ae8b1315b6844cb94d72ff3e1511ae713d32610`; this is not a claim that the new stage files were already committed. Frozen runtime/harness hashes identify the exact measured content. Harness SHA256 is `e7cf5bf24306bcdb32704d8b81a3ed7776f2a68f532f46176c7c1d538e14cda2`. Supporting harness hashes are:

| File | SHA256 |
| --- | --- |
| `benchmark_typed_sort.py` | `b7bdf7b9c0c45de33615e2ccfaeffa2ce10d461e6bc7b8951defae062edde1b8` |
| `benchmark_search.py` | `43239af4b2bd8319e4da14c8db41f9162dbce85410e62e06e439b5a78e15e49d` |
| `benchmark_paste.py` | `9379cc2f0b42470aef10182229d6fcc81102842689a437a7b2cb20a8d1c8942a` |

Measured runtime start hashes:

| File | SHA256 |
| --- | --- |
| `column_profile.py` | `9ddadc3b85d89f8b7a69993804ecb72fb896db48be87000a3a394189225db108` |
| `profile_numbers.py` | `df651aa0992f56e3f1d5a2f93d24418bc3beb132c72e98247dc4e4cd5b7123ad` |
| `core.py` | `8455aab35a0958c3febc3ff2c6133762045851e3d7397ed2e805f0fc14195cfc` |
| `edits.py` | `a99a331bc413795518aba150647b71daa177d21b4155383877fe679cf5675d78` |
| `wide.py` | `88e6f8d7de8232d8e9c70f3849b5b6f19e9c4d33017d5fda668c02e3e90ed1be` |
| `filter_ops.py` | `2f3e4c892d1f116210c5ba4084191ef99df2817d7e502e995eea9d8a10662e00` |
| `sort_types.py` | `58bf7191a9c038ed0e4fe9b1368291c883042a0694504ce59ce32ab4fd066a1c` |
| `validation.py` | `ef4d3b79d547ebf6f61aacfc70114098f2e88d2d4264991741334bc3333f125e` |
| `csv_lines.py` | `3c9ea65a327ef92bf09a792e548e2166bca7d2af557dbe7f7c4fe7ec9ad6c917` |
| `csv_cache.py` | `72ada8ab4f0023a30c0aaa612464c3ab7f0d3a9a216086eb4031404c2f4651ae` |
| `text_formats.py` | `e9fbdb27343d28becdc074d783cfd3b6d0db55c03745da0c706e49dbca5135b8` |

Final acceptance requires all 14 unique `(rows,case)` results with the production route (`forced_wide_for_smoke=false`), `finished_utc`, `all_source_sha256_unchanged=true`, equal fixture start/end/manifest hashes, and `provenance.code_unchanged_during_run=true` across the script, runtime and supporting harnesses. All these final checks passed. The published JSON copy normalizes **only each fixture `source` path** to its project-relative `build/typed-sort/...` spelling. All other values, including isolated temporary environment paths and timings, remain unchanged; raw ignored JSON is preserved verbatim.

## Reproduction

Run from the project root with the locked development environment and the four immutable large fixtures already present. Use a fresh output directory: the harness refuses to overwrite earlier `results.json` evidence. The script is [benchmark_column_profile.py](../../../../scripts/benchmark_column_profile.py).

```sh
PYTHONPATH=src .venv/bin/python scripts/benchmark_column_profile.py \
  --root build/column-profile/full --sizes 5000000 20000000 --cancel
```

Root first ran the four ordinary and two cooperative checkpoint cases on 10,000-row inputs, then repeated them through forced native streaming. These small runs explicitly exclude native-COPY cancellation because a tiny COPY may finish before honest in-flight payload evidence is observable; exclusion is not a native cancellation pass. Forced routing is limited to <=10,000 rows and cannot be combined with native-COPY cancellation.

```sh
PYTHONPATH=src .venv/bin/python scripts/benchmark_column_profile.py \
  --root build/column-profile/smoke-normal --sizes 10000 --cancel \
  --cancel-cases cancel-value-scan cancel-typed-grouping
PYTHONPATH=src .venv/bin/python scripts/benchmark_column_profile.py \
  --root build/column-profile/smoke-forced --sizes 10000 --cancel --force-wide \
  --cancel-cases cancel-value-scan cancel-typed-grouping
```

Both small matrices passed their complete oracles before the full production-route matrix. Neither the resource matrix nor source/frozen smoke claims manual GUI, operating-system clipboard, Accessibility or VoiceOver acceptance. Required exact-SHA Windows, Linux, macOS Intel and Apple Silicon standalone CI remains a separate delivery gate.

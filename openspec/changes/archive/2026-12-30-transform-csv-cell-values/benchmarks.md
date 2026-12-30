# Complete-view cell transformation measurements

## Status

**The large-file resource matrix completed 12/12 cases with complete independent verification.** The frozen sequential 5/20-million-row run covered eight ordinary workloads and four cooperative cancellation workloads. Final full-source/manifest hashes and runtime/harness/support equality checks all passed. The process exited zero after completing the end checks. Exact delivery-SHA four-platform CI and required native/frozen macOS/package checks subsequently passed; see [final delivery evidence](verification.md).

Two correctness matrices have completed: six cases on 10,000-row inputs with normal routing, and the same six cases with forced native-wide routing. Both passed their complete oracles and final fixture/manifest/code equality checks. These are route-parity and cancellation correctness smokes, not large-file performance results. Those correctness smokes remain separate from the successful exact-SHA delivery checks in [verification.md](verification.md).

## Workloads and immutable inputs

The harness is [scripts/benchmark_transforms.py](../../../../scripts/benchmark_transforms.py). Large runs reuse the existing deterministic typed-sort fixtures and manifests under `build/typed-sort`; the harness does not regenerate large inputs. Narrow fixtures have five columns (`id`, `integer`, `number`, `date`, `bucket`). Byte-wide fixtures add a sixth `payload` column containing a 256-byte value with varying prefixes. This measures byte width, not thousands of columns.

| Source rows | Profile | Bytes | Published immutable fixture SHA-256 |
| ---: | --- | ---: | --- |
| 5,000,000 | narrow | 255,178,802 | `be523efff15b651d546aaddfc7a5ac35f2af9b370e35f0dff547df5c4fbdb041` |
| 5,000,000 | wide | 1,550,178,812 | `cc6ed08944a75c576f6a1a4596f26ce4a7fedde8480319d0a7f981a62e48b46d` |
| 20,000,000 | narrow | 1,034,048,615 | `f15d14291554c372dfe59ae0beebbaf235e149a4a46b92646052623987b9702f` |
| 20,000,000 | wide | 6,214,048,625 | `b2e9a010958c33118d743fea9aad21889c5d7f3e124e277f29cd444b9f461837` |

Every workload starts with disk-backed edits over those unchanged source bytes. The constant-size overlay includes the existing typed-sort edits, one deleted original row, one previously inserted row, Unicode case examples (`Straße`, `İΣ`, final sigma and combining marks), Unicode whitespace, sparse NULL/empty/literal `NULL`, and multiline/quoted payloads longer than the preview limit. The original prior history contains one generation with **33 active patch entries on narrow inputs or 39 on wide inputs**. This is deliberately small prior history; it does not measure the cost of cloning a pre-existing database containing millions of historical edits or many abandoned branches.

The effective view uses case-insensitive `bucket contains keep`, numeric `id DESC` sorting, and a column layout different from physical CSV order. Membership changes from prior edits, the deletion and the inserted row are included. The view formula is half the source population plus two rows. Transform preparation owns its complete projected identified view; no previously loaded GUI page or borrowed result supplies targets.

| Ordinary case | Profile | Transformation | Original target scope |
| --- | --- | --- | --- |
| `narrow-upper-bucket` | narrow | Python Unicode uppercase of `bucket` | All rows in the original complete view |
| `narrow-null-to-empty` | narrow | NULL to empty string in `number` and `date` | All rows in the original complete view |
| `wide-literal-suffix` | byte-wide | Add the literal tab, `Ω`, comma, newline, double quote and `suffix` to `payload` | All rows in the original complete view |
| `wide-range-strip` | byte-wide | Python Unicode whitespace stripping in `payload` and `bucket` | Inclusive virtual range, excluding the first and last 197 original view positions |

The upper-case workload rewrites the filter column. Its case-insensitive predicate can retain membership after uppercase conversion; this workload is not evidence of rows disappearing from the filter during application. The verifier still compares the complete actual immutable original target identities and order. Broader predicate/identity behavior belongs to the separate backend and Qt regression coverage.

## Operation phases and history cost

Each case runs sequentially in a fresh non-Qt child process. Each successful ordinary operation, and each successful cancellation retry, performs the actual complete preview, builds one `TransformBatch`/`DiskBatch`, remaps an original snapshot wrapper to the cloned store, switches through that batch's after/before/after snapshots, accepts it, closes the plan, and saves the entire document in source order. The active filter controls transform targets; it does not limit Save. Undo/Redo figures describe real immutable batch snapshot switches, without GUI first-page refresh or requery.

Preparation clones the **entire original EditStore database**, preserving every prior generation ID and physical patch, before writing the transform generation. Clone work remains inside `prepare-one-sqlite-DiskBatch` timing, RSS and disk use. The caller's store and snapshot remain unchanged. Full history cloning is necessary for the existing single-database recovery descriptors; its cost grows with actual historical database size, independently of the number of newly transformed cells. This fixture's 33/39-entry prior history limits the historical-copy cost represented here.

Recorded phases distinguish owned complete-view preparation, the combined scan/transform/target logging, disk-batch preparation, wrapper remapping/publication, Undo/Redo, plan close, whole-document Save and diagnostic history backups. Preparation and scan are nested inside preview. Nested phases overlap their parent and must not be added twice. Native-wide diagnostics record materialization and time before native entry; pre-entry time includes setup and any failed DuckDB attempt, and is not an isolated failed-engine timer.

The pipeline uses Python's `perf_counter()` elapsed timer, starting before disk-overlay initialization and including the operation and diagnostic artifact work. The lifetime resource sampler also sees fresh-worker startup and shutdown. Whole target logging, artifact retention and history backups add measured work. These are instrumented core measurements, not pure GUI latency, and no estimated diagnostic-time subtraction is made. The complete matrix's UTC start/end span is a separate clock observation and must not be substituted for a phase's elapsed timer or interpreted as uninterrupted throughput.

## Complete independent verification

A different fresh process verifies each operation after operation sampling has stopped. Its `perf_counter()` elapsed time and peak RSS are recorded separately and excluded from operation figures. Expected values come from the deterministic fixture formula and constant-size overlay, independent of application query construction, CSV parsing and transform functions. No population-sized Python target/change map or list is used.

The verifier checks the complete actual data, rather than accepting previews, samples or digest equality alone:

1. Every retained prepared row's original source identity, original order and raw projected values, using a direct Parquet reader or the native SQLite `positions`/`rows` tables.
2. Every actually consumed target identity and view position, logged while the production target generator runs. The entire log must match the independently generated original target population and order.
3. Every `(source identity, physical column index, new full value)` entry of the actual closed disk plan, in target order. Counts and the at-most-100 bounded previews are checked separately, including text lengths and truncation.
4. Every effective active patch of the actual before/Undo and after/Redo snapshots. The physical original generations, generation metadata and all original patch rows must be preserved exactly in the clone. The new physical generation must contain exactly the independently expected changed addresses/values, with no unrelated or missing writes.
5. Every saved document row, in original source order followed by the prior inserted row, including rows outside the transform view and unaffected physical columns. One deletion and one prior insertion leave the saved row count equal to the source count. An independent quote-aware UTF-8 scanner distinguishes bare NULL from quoted empty strings and literal `NULL`, including doubled quotes, commas, Unicode and embedded CR/LF/CRLF.

The operation checks the original caller descriptor, complete constant-size initial patch population, and physical generation/patch counts remain unchanged. Actual origin/before/after DiskEdits databases are preserved using SQLite online backups with closed destination files. A live SQLite main file with a nonempty WAL is not silently treated as a complete artifact.

Complete prepared views and closed JSONL plans are retained by hard link before their production-owned directory is removed. Their owned-directory cleanup is still checked before verification. The same inode remains only to permit independent inspection. This deliberate retention extends disk allocation beyond production lifetime and is reported separately below. Successful cases normally remove the retained artifacts after verification; failures keep their case directory and stderr/metrics. `--keep-artifacts` retains successful cases too and needs additional disk.

## Resource accounting and limits

Worker peak RSS is process-lifetime `ru_maxrss`, converted to bytes according to the host platform. A separate `TreeSampler` from `benchmark_search.py` observes simultaneous worker-and-descendant current RSS, using macOS libproc on this host. Sampling is nominally every 20 ms; actual sample count, maximum gap and process inventory are recorded. The harness and verifier are excluded. Shared pages count in each process, short-lived processes or between-sample peaks may be missed, and sampled component maxima are not a component lifetime-HWM upper bound.

Each operation process has an isolated `TMPDIR`, `SQLITE_TMPDIR` and `POLARS_TEMP_DIR`. Disk samples include all visible files there: query/cache/spill files, original and cloned edit stores and sidecars, the transform plan, complete target log, retained prepared data, diagnostic history backups and whole Save output. Inputs live outside that directory and are excluded. Logical file sizes and allocated `st_blocks × 512` bytes are separate measurements; each `(device, inode)` is counted once, including hard links.

Both raw and adjusted sampled peak metrics are retained. **Raw visible footprint** includes all retained verification artifacts. The separately labelled **diagnostic-adjusted proxy** subtracts target logs, metadata and diagnostic history backups, and subtracts a retained prepared-view or plan inode only after removal of its production link leaves `st_nlink == 1`. Save output remains included. The proxy is not exact GUI/application disk use: sampling cannot observe every transient peak, open-unlinked file, filesystem metadata cost or change between observations. Raw peak metrics remain available rather than being replaced by that proxy; the JSON does not retain every individual disk/RSS sample.

Per-phase resource samples use a current-phase file read separately from RSS and disk; boundaries can race, and short phases can receive no samples. Phase peaks and their sum do not reconstruct a simultaneous pipeline peak. Cancellation cases include the canceled operation, cleanup, navigation and complete successful retry in one worker/resource lifetime.

DuckDB's unchanged **512 MiB budget is per connection, not a whole-process RSS ceiling**. The disk plan and history are streamed, while one full field/logical CSV record and the bounded literal still contribute transient memory. These fixtures do not establish an absolute process-memory bound independent of field width. Single observations are not confidence intervals or throughput guarantees.

## Cancellation evidence and scope

`cancel-target-scan` uses the byte-wide suffix workload. It requests cancellation only after the production stream has delivered and processed **200 actual targets**, following complete owned view preparation. `cancel-history-apply` uses narrow bucket uppercase. It observes the actual separate writer connection and requests cancellation after a real first **2,048-input SQLite INSERT batch**; the writer's uncommitted physical patch population must have increased by exactly **2,048**. Both smokes reported `writer_uses_caller_store=false`, matching application in the owned clone.

Both are **cooperative cancellation at an observed real-work boundary**. The worker-side observer records the request and calls the real cancellation token; the recorded interval ends when the controller receives the failed future. It must not be described as free-running native query interruption, native-sort interruption or unpaused native COPY cancellation latency. There is no native-COPY cancellation benchmark in this matrix.

The failed future remains retained through cleanup, navigation and retry. The harness requires the owned prepared/plan/clone scratch to be gone, the caller descriptor and complete initial patch map to be unchanged, original physical generation/patch counts to be unchanged, and the source revision to match. It then navigates to independently expected rows and performs a new complete preview/application/Undo/Redo/whole-document Save. That accepted retry passes the same complete independent oracle as an ordinary case. Resource totals for cancellation therefore describe this combined lifecycle, not only time before Stop.

## Completed small-input correctness runs

The normal smoke completed from **2026-12-30T05:26:34.916476+00:00** to **2026-12-30T05:26:39.249923+00:00**. The forced smoke completed from **2026-12-30T05:27:04.501284+00:00** to **2026-12-30T05:27:09.638314+00:00**. Raw results are retained in ignored `build/transforms/smoke-normal/results.json` and `build/transforms/smoke-forced/results.json`. Both have six unique case results, `finished_utc`, `all_full_source_and_manifest_sha256_unchanged=true` and `provenance.code_unchanged_during_run=true`.

Every normal result used a retained Parquet view. Every forced result used a retained `native-wide-sqlite` view and recorded actual native preparation. The worker-only force switch sets the routing threshold to zero and is restricted to at most 10,000 source rows. It establishes small-input route parity, not genuine allocation failure, large native throughput or thousands-column behavior.

The counts below passed in **both** runs. Counts on cancellation rows describe the complete accepted retry, separately from the observed 200-target/2,048-insert canceled attempt. Every row also verified all 10,000 saved document rows, the complete before/Undo and after/Redo history, preserved original physical history and the actual new physical generation.

| Case | Complete prepared view rows | Actual target rows | Changed cells |
| --- | ---: | ---: | ---: |
| `narrow-upper-bucket` | 5,002 | 5,002 | 5,002 |
| `narrow-null-to-empty` | 5,002 | 5,002 | 5 |
| `wide-literal-suffix` | 5,002 | 5,002 | 5,001 |
| `wide-range-strip` | 5,002 | 4,608 | 4 |
| `cancel-target-scan` retry | 5,002 | 5,002 | 5,001 |
| `cancel-history-apply` retry | 5,002 | 5,002 | 5,002 |

Separate smoke fixture copies had identical data bytes in both runs: narrow **487,075 bytes**, SHA-256 `9fe884899959e8e7f27ef938627c474c14918b6ef54084e7a6031ebd7d3fb253`; wide **3,077,085 bytes**, SHA-256 `e0000440098549b7447db141bc815841e509b0686bad263dae01dc6cc484966c`. Each run checked its own manifest hash and complete data hash before/after. Manifest hashes need not equal across separately generated copies because the manifest also records run-specific source/generation metadata.

The recorded smoke environment was **macOS 27.2.1 arm64**, **Python 3.12.13**, **DuckDB 1.5.6** and **Polars 1.44.2**. The checkout base was `87e469aa622cbd12c133e0cfc51f0e7e82ad02b5`; that is the preceding closed stage's commit, not a claim that these new stage files were committed there. The measured harness SHA-256 was `38cb243fb5590f70ac4c8762f2800553172850a3691a79ba10ef547cff999929`. Each smoke's complete runtime/harness/support hash map remained equal at the end. Root's final source/test freeze is recorded separately in [source-test-manifest.json](source-test-manifest.json).

## Source hashes, cache conditions and reproduction

The harness hashes its own script, `benchmark_typed_sort.py`, `benchmark_search.py`, `benchmark_paste.py` and all Python runtime files under `src/csv_workbench` before and after the matrix. It verifies every complete source CSV against its immutable manifest before starting work, checks source stat revisions during each operation, and recomputes complete source and manifest hashes after the full matrix. Every large fixture's full start/end hash matched its immutable SHA-256 in the input table above, every manifest hash remained equal, and every recorded runtime/harness/support start/end hash matched.

Full source hashing and preceding workloads can warm OS filesystem caches. Fresh operation processes do not imply cold caches; no cache flush or cold-cache claim is made. The raw report records the platform, actual engine versions, command, checkout base, complete hash maps, disk preflight and sampling conditions. Keep resource-consuming tests, builds and other benchmarks out of the measured sequence.

Run from the project root with the locked environment and the immutable fixtures already present. Choose a fresh output directory to preserve prior evidence; the harness's `results.json` is an incremental checkpoint, not an acceptance marker while a case or final hash scan is still running.

```sh
PYTHONPATH=src .venv/bin/python scripts/benchmark_transforms.py \
  --root build/transforms/smoke-normal --sizes 10000 --cancel
PYTHONPATH=src .venv/bin/python scripts/benchmark_transforms.py \
  --root build/transforms/smoke-forced --sizes 10000 --cancel --force-wide
PYTHONPATH=src .venv/bin/python scripts/benchmark_transforms.py \
  --root build/transforms/full --sizes 5000000 20000000 --cancel
```

Only missing small fixtures can be generated by this harness. The default large fixture root is `build/typed-sort`; `--fixture-root` selects an existing alternative. `--cases` can narrow ordinary workloads, but such a subset is not the twelve-case acceptance matrix. The full run must use production routing (`forced_wide_for_smoke=false`).


## Accepted large-file results

The complete matrix ran from **2026-12-30T05:27:45.173383+00:00** to **2026-12-30T07:08:01.789580+00:00**. The UTC timestamp interval is **6016.616197 seconds**. The sum of measured worker pipeline `perf_counter` timers is **2548.485581 seconds**, and the separate verifier timers sum to **2523.548842 seconds**. These are different scopes and clock domains, not interchangeable totals. UTC covers the surrounding matrix lifecycle; the report does not allocate their difference to any particular phase or infer a clock change. Verifier time and resources are excluded from operation figures.

The [complete published results](benchmark-results.json) preserve the raw `build/transforms/full/results.json` text with exactly four substitutions: each `fixtures[*].source` prefix `/Users/agrudin/dev/csv-workbench/` becomes the literal `<repo>/`, yielding `<repo>/build/typed-sort/...csv`. No other field or value is normalized: absolute `manifest_path` values, process inventory, timings, hashes, previews and all resource metrics remain unchanged. Reversing those four substitutions restores the original file byte-for-byte. The raw ignored report remains preserved.

### Pipeline resources

All memory/disk sizes below use binary **MiB = 1,048,576 bytes**. Wall times are seconds, rounded to three decimals; sizes are rounded to two decimals from the JSON's exact byte counts. `Parquet` and `SQLite` label the actual accepted ordinary-operation or successful retry view. Cancellation rows cover the entire canceled operation/navigation/retry lifecycle. Raw and adjusted disk columns are separate sample-wise peak series; their difference is not necessarily the peak excluded-artifact size.

| Source rows | Case | Pipeline s | Worker HWM MiB | Sampled tree RSS MiB | Raw temp logical / allocated MiB | Adjusted proxy logical / allocated MiB | View |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | --- |
| 5,000,000 | `narrow-upper-bucket` | 45.952 | 1903.73 | 1901.28 | 916.11 / 940.55 | 539.99 / 563.28 | Parquet |
| 5,000,000 | `narrow-null-to-empty` | 28.413 | 1736.73 | 1732.81 | 319.74 / 328.11 | 248.13 / 256.36 | Parquet |
| 5,000,000 | `wide-literal-suffix` | 142.855 | 1554.17 | 1554.17 | 8765.67 / 8815.31 | 4451.11 / 4470.89 | SQLite |
| 5,000,000 | `wide-range-strip` | 100.010 | 973.41 | 973.41 | 2253.13 / 2267.10 | 1483.13 / 1488.29 | SQLite |
| 5,000,000 | `cancel-target-scan` | 189.368 | 1533.64 | 1533.64 | 9437.76 / 9488.83 | 4451.08 / 4470.30 | SQLite |
| 5,000,000 | `cancel-history-apply` | 60.114 | 1794.36 | 1794.17 | 1017.96 / 1044.56 | 539.97 / 563.82 | Parquet |
| 20,000,000 | `narrow-upper-bucket` | 269.556 | 1585.41 | 1584.11 | 5632.66 / 5693.31 | 4953.53 / 5004.34 | SQLite |
| 20,000,000 | `narrow-null-to-empty` | 200.570 | 2168.03 | 2168.03 | 1651.60 / 1664.86 | 1005.47 / 1008.59 | SQLite |
| 20,000,000 | `wide-literal-suffix` | 421.084 | 1259.47 | 1258.19 | 35133.92 / 35175.30 | 17839.28 / 17860.37 | SQLite |
| 20,000,000 | `wide-range-strip` | 268.044 | 1518.81 | 1518.81 | 9046.31 / 9057.52 | 5945.25 / 5952.35 | SQLite |
| 20,000,000 | `cancel-target-scan` | 524.094 | 2106.61 | 2106.61 | 37874.80 / 37952.90 | 17839.28 / 17869.80 | SQLite |
| 20,000,000 | `cancel-history-apply` | 298.427 | 1973.70 | 1973.70 | 6184.83 / 6246.12 | 4826.57 / 4867.89 | SQLite |

### Measured phases

`View` and `Scan` are included in `Preview`; do not sum them again. Scan includes actual-target JSONL logging and transform/plan writing. `Batch` includes full prior-history cloning and application. `Backups` sums the three diagnostic origin/before/after history-backup phases. On cancellation rows these columns describe the successful retry; the preceding canceled attempt remains in Pipeline above. Undo/Redo are microsecond snapshot-switch probes near timer/dispatch resolution, not GUI refresh latencies. Verifier columns remain excluded from operation time/resources.

| Source rows | Case | View s | Scan s | Preview s | Batch s | Whole Save s | Backups s | Undo / Redo µs | Verifier s |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 5,000,000 | `narrow-upper-bucket` | 1.979 | 8.404 | 10.417 | 8.295 | 26.717 | 0.501 | 1.083 / 0.792 | 70.444 |
| 5,000,000 | `narrow-null-to-empty` | 1.838 | 5.236 | 7.102 | 0.004 | 21.292 | 0.002 | 0.917 / 0.750 | 62.500 |
| 5,000,000 | `wide-literal-suffix` | 46.029 | 15.516 | 61.579 | 22.574 | 54.823 | 3.797 | 1.000 / 0.708 | 149.657 |
| 5,000,000 | `wide-range-strip` | 46.370 | 9.709 | 56.110 | 0.003 | 43.882 | 0.002 | 0.834 / 0.667 | 148.411 |
| 5,000,000 | `cancel-target-scan` | 45.629 | 15.637 | 61.294 | 21.754 | 54.714 | 3.749 | 1.000 / 0.667 | 148.436 |
| 5,000,000 | `cancel-history-apply` | 1.912 | 8.651 | 10.593 | 8.846 | 28.683 | 0.508 | 1.333 / 0.916 | 73.268 |
| 20,000,000 | `narrow-upper-bucket` | 134.993 | 47.154 | 182.197 | 35.867 | 49.425 | 2.012 | 0.958 / 0.792 | 219.742 |
| 20,000,000 | `narrow-null-to-empty` | 88.035 | 23.535 | 111.605 | 0.006 | 88.948 | 0.002 | 0.542 / 0.459 | 192.432 |
| 20,000,000 | `wide-literal-suffix` | 125.167 | 50.889 | 176.099 | 76.513 | 158.205 | 10.031 | 0.709 / 0.583 | 420.722 |
| 20,000,000 | `wide-range-strip` | 121.678 | 25.863 | 147.578 | 0.002 | 120.453 | 0.001 | 0.417 / 0.375 | 411.065 |
| 20,000,000 | `cancel-target-scan` | 121.973 | 43.561 | 165.567 | 68.555 | 154.637 | 9.640 | 0.667 / 0.541 | 414.023 |
| 20,000,000 | `cancel-history-apply` | 88.266 | 31.368 | 119.667 | 24.212 | 30.641 | 1.363 | 0.792 / 0.667 | 212.849 |

### Complete verified populations

Each row passed every complete original-identity/order/raw-value, actual-target, closed-plan, physical-generation, four-snapshot history and whole-Save oracle described above. The changed population equals the exact new physical generation population. Prior physical history contains 33 narrow or 39 wide entries and is preserved in every clone. Cancellation rows report the accepted retry; the canceled attempt is not accepted as a partial transform.

| Source rows | Case | Prepared view rows | Actual target rows | Scanned cells | Changed cells | Active after-history entries | Saved rows |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 5,000,000 | `narrow-upper-bucket` | 2,500,002 | 2,500,002 | 2,500,002 | 2,500,002 | 2,500,027 | 5,000,000 |
| 5,000,000 | `narrow-null-to-empty` | 2,500,002 | 2,500,002 | 5,000,004 | 503 | 533 | 5,000,000 |
| 5,000,000 | `wide-literal-suffix` | 2,500,002 | 2,500,002 | 2,500,002 | 2,500,001 | 2,500,035 | 5,000,000 |
| 5,000,000 | `wide-range-strip` | 2,500,002 | 2,499,608 | 4,999,216 | 4 | 39 | 5,000,000 |
| 5,000,000 | `cancel-target-scan` | 2,500,002 | 2,500,002 | 2,500,002 | 2,500,001 | 2,500,035 | 5,000,000 |
| 5,000,000 | `cancel-history-apply` | 2,500,002 | 2,500,002 | 2,500,002 | 2,500,002 | 2,500,027 | 5,000,000 |
| 20,000,000 | `narrow-upper-bucket` | 10,000,002 | 10,000,002 | 10,000,002 | 10,000,002 | 10,000,027 | 20,000,000 |
| 20,000,000 | `narrow-null-to-empty` | 10,000,002 | 10,000,002 | 20,000,004 | 2,000 | 2,030 | 20,000,000 |
| 20,000,000 | `wide-literal-suffix` | 10,000,002 | 10,000,002 | 10,000,002 | 10,000,001 | 10,000,035 | 20,000,000 |
| 20,000,000 | `wide-range-strip` | 10,000,002 | 9,999,608 | 19,999,216 | 4 | 39 | 20,000,000 |
| 20,000,000 | `cancel-target-scan` | 10,000,002 | 10,000,002 | 10,000,002 | 10,000,001 | 10,000,035 | 20,000,000 |
| 20,000,000 | `cancel-history-apply` | 10,000,002 | 10,000,002 | 10,000,002 | 10,000,002 | 10,000,027 | 20,000,000 |

### Cooperative cancellation and retry

All four cases observed the requested real work before cancellation. Both scan cases recorded 200 actually consumed targets. Both application cases recorded 2,048 consumed change inputs and exactly 2,048 additional uncommitted physical patch rows in the separate clone writer, with `writer_uses_caller_store=false`. Every failed future stayed retained during verified owned-scratch cleanup, unchanged caller/source checks, navigation and the fully verified retry.

The intervals below are coordinated boundary-request-to-failed-future completion, rounded to milliseconds from `perf_counter`, not native COPY/query interruption measurements. `Before request` includes earlier preparation/preview work. The resource table above includes the complete canceled/navigation/retry lifecycle; retry phase and verifier details are in the preceding tables.

| Source rows | Cancellation case | Before request s | Boundary request to failed future ms | Navigation s | Observed work before request |
| ---: | --- | ---: | ---: | ---: | --- |
| 5,000,000 | `cancel-target-scan` | 46.147 | 0.885 | 1.646 | 200 consumed targets |
| 5,000,000 | `cancel-history-apply` | 10.572 | 0.758 | 0.890 | 2,048 real inserted patch rows; clone writer |
| 20,000,000 | `cancel-target-scan` | 121.106 | 0.834 | 4.316 | 200 consumed targets |
| 20,000,000 | `cancel-history-apply` | 120.206 | 0.572 | 2.291 | 2,048 real inserted patch rows; clone writer |

### Preparation routes and sampling observations

At 5M, both narrow ordinary workloads and the narrow application-cancellation retry used Parquet. The other nine accepted ordinary/retry preparations used native SQLite, including every 20M case. These observed route changes, changing cache conditions and single-run variability prevent a size-only scaling inference. The table identifies the accepted operation/retry route; cancellation attempt work is additionally covered by its recorded canceled phases and whole-lifecycle resources.

Native diagnostics below retain their original scope: pre-entry elapsed includes setup and any failed DuckDB attempt; it is not isolated failed-query time. Native materialization is included in View, which is included in Preview. They must not be added again.

| Source rows | Case | Accepted/retry view | Pre-native-entry s | Native materialization s | RSS samples | Maximum sample gap ms |
| ---: | --- | --- | ---: | ---: | ---: | ---: |
| 5,000,000 | `narrow-upper-bucket` | Parquet | — | — | 1,496 | 35.329 |
| 5,000,000 | `narrow-null-to-empty` | Parquet | — | — | 945 | 31.285 |
| 5,000,000 | `wide-literal-suffix` | SQLite | 1.615 | 44.414 | 4,582 | 120.830 |
| 5,000,000 | `wide-range-strip` | SQLite | 1.389 | 44.982 | 3,231 | 35.351 |
| 5,000,000 | `cancel-target-scan` | SQLite | 1.418 | 44.211 | 6,051 | 72.822 |
| 5,000,000 | `cancel-history-apply` | Parquet | — | — | 1,956 | 33.135 |
| 20,000,000 | `narrow-upper-bucket` | SQLite | 3.961 | 131.032 | 7,810 | 66.598 |
| 20,000,000 | `narrow-null-to-empty` | SQLite | 2.429 | 85.606 | 6,489 | 56.684 |
| 20,000,000 | `wide-literal-suffix` | SQLite | 1.109 | 124.059 | 15,241 | 151.004 |
| 20,000,000 | `wide-range-strip` | SQLite | 1.025 | 120.653 | 8,423 | 44.369 |
| 20,000,000 | `cancel-target-scan` | SQLite | 0.963 | 121.011 | 15,994 | 127.148 |
| 20,000,000 | `cancel-history-apply` | SQLite | 2.590 | 85.675 | 9,092 | 43.772 |

Across all twelve workers, the largest worker HWM and sampled tree RSS were both **2168.03 MiB**, in 20M `narrow-null-to-empty`. The largest raw visible disk peaks were **37874.80 MiB logical / 37952.90 MiB allocated**, in the 20M scan-cancellation lifecycle. The largest separately sampled adjusted proxy peaks were **17839.28 MiB logical / 17869.80 MiB allocated**. The unchanged 512 MiB DuckDB limit therefore cannot be reported as a whole-process bound.

The sampler recorded **81,310 RSS samples** in total. The largest actual sampling gap was **151.004 ms**, in 20M `wide-literal-suffix`, despite the nominal 20 ms sleep interval. Sampling overhead, filesystem traversal and scheduling contribute to actual gaps; peaks remain observations rather than guaranteed maxima.

### Environment, final hashes and acceptance

The full matrix recorded **macOS 27.2.1 arm64**, **Python 3.12.13**, **DuckDB 1.5.6** and **Polars 1.44.2**, matching the smoke environment. Disk preflight recorded **154,009,600,000 bytes free** against **44,572,082,199 bytes required**. The preflight allowance is not a peak prediction. Runtime/harness/support sources stayed frozen; no competing test/build/benchmark workload was intentionally run during the sequence.

The checkout base remained `87e469aa622cbd12c133e0cfc51f0e7e82ad02b5`. Exact measured uncommitted stage content is identified by the complete start/end maps in [benchmark-results.json](benchmark-results.json), not by treating that earlier stage commit as this implementation SHA. The maps contain **56 runtime/harness/support file hashes** and match exactly. Selected hashes are repeated below; every other recorded hash remains available in the JSON.

| File | Equal start/end SHA-256 |
| --- | --- |
| `scripts/benchmark_transforms.py` | `38cb243fb5590f70ac4c8762f2800553172850a3691a79ba10ef547cff999929` |
| `scripts/benchmark_typed_sort.py` | `b7bdf7b9c0c45de33615e2ccfaeffa2ce10d461e6bc7b8951defae062edde1b8` |
| `scripts/benchmark_search.py` | `43239af4b2bd8319e4da14c8db41f9162dbce85410e62e06e439b5a78e15e49d` |
| `scripts/benchmark_paste.py` | `9379cc2f0b42470aef10182229d6fcc81102842689a437a7b2cb20a8d1c8942a` |
| `src/csv_workbench/transforms.py` | `310a6e0969faf4844beb858bdeab1e93041d9c66608f5cc39162043d0ea7d342` |
| `src/csv_workbench/transform_ui.py` | `6343d05ec3b987dc90e7072e82c11e862cf2ea16b9563049f2e8bc652f9362c3` |
| `src/csv_workbench/core.py` | `8455aab35a0958c3febc3ff2c6133762045851e3d7397ed2e805f0fc14195cfc` |
| `src/csv_workbench/edits.py` | `a99a331bc413795518aba150647b71daa177d21b4155383877fe679cf5675d78` |
| `src/csv_workbench/wide.py` | `88e6f8d7de8232d8e9c70f3849b5b6f19e9c4d33017d5fda668c02e3e90ed1be` |

All four complete source hashes equal their immutable fixture hashes in the input table, before and after this matrix. Each complete fixture manifest hash also remained equal:

| Source rows | Profile | Equal manifest start/end SHA-256 |
| ---: | --- | --- |
| 5,000,000 | narrow | `1e110b8ef1dbaa88a75bf9c4773c3af7c27151722c665b963995c9435234c30f` |
| 5,000,000 | wide | `278fe2a175ebebc255c537dc487df628f7a9d410c5526225e76d844a86947bdf` |
| 20,000,000 | narrow | `09661018eee872f0ab006c398aa3e11b171373013d9c6df7bf898921f1de79e4` |
| 20,000,000 | wide | `c8b6c5b621c3cff3807df82ef28e49b37475460d07230c1329d83d7b5df8c558` |

Final admission checks passed: exactly twelve unique `(source rows, case)` results, eight ordinary and four cooperative cancellation lifecycles; all complete identity/change/history/whole-Save oracles; complete retried oracles; unchanged caller physical stores; verified owned cleanup; production routing (`forced_wide_for_smoke=false`); `finished_utc`; matching complete fixture/manifest hashes; `all_full_source_and_manifest_sha256_unchanged=true`; and `provenance.code_unchanged_during_run=true`.

This completes the resource matrix and its independent correctness evidence. Exact corrected delivery-SHA four-platform CI and required source/frozen macOS/package checks subsequently passed; [complete evidence](ci-summary.json) remains distinct from these resource observations. Neither these measurements nor the smokes establish manual desktop interaction, operating-system clipboard behavior, VoiceOver acceptance, Apple notarization or an absolute memory cap.

## Post-matrix test-fixture delivery correction

The initial implementation CI exposed a Windows default-encoding assumption in a Unicode UI-test fixture. The correction adds explicit UTF-8 and exact input assertions without changing any measured runtime/harness/support file. The original resource/source manifests remain preserved; the [delivery manifest](delivery-source-manifest.json) records the sole test-file delta and [verification](verification.md) preserves the original failure and corrected focused test result. Resource measurements are not rerun for this test-only correction. The exact corrected delivery SHA passed all four standalone CI jobs; [verification](verification.md) preserves the full source/frozen/native/artifact evidence.

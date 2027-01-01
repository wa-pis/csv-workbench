# Whole-document column derivation benchmarks

Ordinary baseline: `3d504f812bfedab2d98765f1d6b9efdf23906ae2`.
Final cursor-cleanup implementation: `ef84f44ca99b245088f6538f41ba237663d291a4`.
The frozen harness is `scripts/benchmark_derive.py` (SHA-256
`9470e23d16c7b972b5fb053a828f4f4fcad0a291e4faec24c26fcbe2f4d35b0b`).

Complete observations, per-run frozen source manifests, source checksums and the failed
diagnostic are in [derive-results.json](derive-results.json). The successful matrix
contains 23 cases; the historical failed attempt remains explicitly failed.

The 15 ordinary and thousands-column cases passed on the baseline implementation. The
first retained-Future cancellation case exposed a real SQLite reader lock after the
cancelled Future's traceback kept an unfinished cursor alive. Its post-retry checkpoint
waited about 60 seconds and failed. The complete failure evidence is preserved; both
immutable source and manifest hashes were recomputed afterward and were unchanged.

The final implementation explicitly closes SQLite cursors before their connections in
`EditStore.rows` and `DiskEdits.load`; it does not clear exception tracebacks. All six fresh
cancellation/full-retry and both actual post-Apply first-page cases passed on that exact
fix SHA. The ordinary numbers below remain explicitly a pre-fix baseline: those successful scans fully
consumed their readers. They are not relabeled as post-fix measurements.

## Whole-document materialization

Single observations on macOS-27.2.1-arm64-arm-64bit, Python 3.12.13, DuckDB 1.5.6, Polars 1.44.2.
Pipeline time starts before prior-history initialization, after backend imports, and ends after retained-history cleanup. Materialize is the complete preview/candidate phase. Process startup/import RSS is still sampled.

| Rows | Source | Recipe | Materialize s | Pipeline s | Sampled RSS MiB | Worker HWM MiB | Temp logical GiB | Temp allocated GiB |
|---:|---|---|---:|---:|---:|---:|---:|---:|
| 5,000,000 | narrow | split | 30.58 | 30.81 | 1222.1 | 1225.2 | 0.671 | 0.697 |
| 5,000,000 | narrow | combine | 23.47 | 23.65 | 1220.8 | 1225.7 | 0.488 | 0.509 |
| 5,000,000 | narrow | calculate | 37.25 | 37.43 | 940.8 | 941.0 | 0.390 | 0.415 |
| 5,000,000 | byte-wide | split | 37.88 | 38.10 | 388.9 | 388.9 | 0.671 | 0.697 |
| 5,000,000 | byte-wide | combine | 30.89 | 31.07 | 389.1 | 389.1 | 0.488 | 0.509 |
| 5,000,000 | byte-wide | calculate | 45.39 | 45.58 | 388.8 | 388.8 | 0.390 | 0.415 |
| 20,000,000 | narrow | split | 120.83 | 121.28 | 1027.6 | 1033.7 | 2.735 | 2.746 |
| 20,000,000 | narrow | combine | 98.52 | 98.84 | 1228.8 | 1229.8 | 1.955 | 1.979 |
| 20,000,000 | narrow | calculate | 156.51 | 156.83 | 1038.9 | 1038.9 | 1.592 | 1.604 |
| 20,000,000 | byte-wide | split | 158.39 | 158.85 | 389.0 | 389.0 | 2.735 | 2.746 |
| 20,000,000 | byte-wide | combine | 128.36 | 128.67 | 389.3 | 389.3 | 1.955 | 1.979 |
| 20,000,000 | byte-wide | calculate | 192.55 | 192.87 | 388.2 | 388.2 | 1.592 | 1.604 |

All twelve cases passed the complete independent derived-value, NULL-default, preserved-history and Undo/Redo snapshot oracles. The 20M byte-wide cases stayed near 389 MiB sampled RSS, matching their 5M equivalents. Narrow cases reached about 1.0–1.2 GiB. The observations do not establish a universal RSS ceiling or causally attribute that working set to one parser/allocator.

## Separate thousands-column fixture

| Source shape | Recipe | Pipeline s | Sampled RSS MiB | Temp logical MiB | Temp allocated MiB | Whole Save rows verified |
|---|---|---:|---:|---:|---:|---:|
| 4,096 columns × 32 rows | split | 0.276 | 234.6 | 3.28 | 3.29 | 32 |
| 4,096 columns × 32 rows | combine | 0.262 | 239.6 | 5.27 | 5.28 | 32 |
| 4,096 columns × 32 rows | calculate | 0.262 | 210.3 | 5.27 | 5.28 | 32 |

## Post-fix cancellation and complete retry

All six cases below ran on `ef84f44ca99b245088f6538f41ba237663d291a4`. Cancellation resolved after real private SQLite writes; the failed Future remained alive through cleanup and the complete retry. Full pipeline includes history setup, failed materialization, cancellation, retry, snapshot publication/Undo/Redo and checkpoint/retention. Retry materialization is also reported separately.

| Rows | Recipe | Cancel → Future ms | Actual uncommitted patches before request | Retry materialize s | Full pipeline s | Sampled RSS MiB | Temp logical GiB | Temp allocated GiB |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 5,000,000 | split | 12.22 | 18,432 | 39.68 | 40.16 | 391.4 | 0.671 | 0.697 |
| 5,000,000 | combine | 11.48 | 8,192 | 32.80 | 33.21 | 390.7 | 0.488 | 0.509 |
| 5,000,000 | calculate | 8.69 | 8,192 | 47.82 | 48.26 | 390.7 | 0.390 | 0.415 |
| 20,000,000 | split | 10.75 | 18,432 | 163.73 | 164.46 | 390.6 | 2.735 | 2.746 |
| 20,000,000 | combine | 10.84 | 8,192 | 134.92 | 135.47 | 392.9 | 1.955 | 1.979 |
| 20,000,000 | calculate | 10.21 | 8,192 | 198.55 | 199.18 | 391.3 | 1.592 | 1.604 |

Every retry passed the same complete independent output/NULL/history oracle. The original-store checkpoint with the failed Future still alive took 0.96–5.60 ms across these cases, replacing the historical approximately 60-second busy wait and failure. These observed row-boundary cancellation latencies are not a worst-case UI responsiveness guarantee.

The historical failed attempt remains recorded separately as failed in the machine-readable evidence. Its source files and manifests were checked again after failure and were unchanged. The production fix explicitly closes cursors; no traceback clearing or weakened assertions were used.

## Actual post-Apply first-page refresh on the final implementation

These fresh cases include complete materialization followed by the same backend requery and 600-row page path used by the desktop worker. They exclude Qt rendering/event dispatch. Both returned `WideResult` through the existing bounded fallback path. The full pipeline includes history setup, materialization, publication/Undo/Redo snapshots, requery, page fetch and result/cache/history cleanup.

| 20M source | Materialize s | Filtered/sorted/projected requery s | First 600 rows ms | Full pipeline s |
|---|---:|---:|---:|---:|
| narrow | 158.66 | 131.00 | 0.82 | 292.34 |
| byte-wide | 193.63 | 162.97 | 0.76 | 357.16 |

| 20M source | Sampled RSS MiB | Worker lifetime HWM MiB | Temp logical GiB | Temp allocated GiB | Independently verified first-page rows |
|---|---:|---:|---:|---:|---:|
| narrow | 1861.2 | 1861.2 | 2.740 | 2.774 | 600 |
| byte-wide | 1186.9 | 1186.9 | 2.688 | 2.732 | 600 |

The independent verifier scanned all effective rows, maintained a bounded global top-600 heap using Python integer ordering, and compared the exact returned IDs/raw/derived values and `has_more`. The edited ID beyond binary floating-point precision and the inserted row must rank correctly; the deleted high-ranked row must be absent. Both cases also passed complete materialized SQLite/history verification and result/private-cache cleanup.

The rebuild cost is substantial and reaches higher RSS than a snapshot switch. It is included above rather than presenting snapshot timing as the complete Apply cost. No whole-process 512 MiB ceiling is claimed.

## Method

Each case runs in a fresh non-Qt process. A separate fresh verifier streams the actual
materialized SQLite result and every preserved physical history patch. Verifier time
and memory are excluded from operation measurements. All observations are single runs;
full source hashing may warm the filesystem cache, so these are not cold-cache results.

The existing immutable typed-sort fixtures have 5 or 20 million source rows. The narrow
files have five columns; the byte-wide files add a 256-byte changing payload and have
six columns. A separate 4,096-column fixture has only 32 source rows. It is not a
20-million-row, thousands-column measurement.

Every ordinary case initializes 100,000 actual prior cell patches, a separate generation
rewriting 1,024 of them, and sparse input edits including NULL, quoted empty strings,
Unicode, one deletion and one insertion. Small fixtures use one quarter of their row
count for the initial history instead. Actual generation counts, physical/active patch
counts, main/WAL sizes and clone costs are recorded. The prior history is not described
as millions of edits. Effective row count equals source row count because one original
row is deleted and one inserted row is added.

Recipes operate on the complete effective document:

- Split `date` into `year` and `rest` using literal `-` and one split; the last output
  retains the remainder. Missing parts become NULL and empty tokens stay empty.
- Combine `bucket` and `date` using ` Ω `; any NULL input yields NULL.
- Calculate `col("id") * 0.125 + 7`; the edited ID `9007199254740993` checks exact decimal
  arithmetic beyond binary floating-point integer precision. The independent oracle
  uses integer arithmetic for this recipe, without the application evaluator.

The ordinary cases record representative filter/sort/hidden-column metadata but do not
instantiate Qt. Their complete result includes rows outside that metadata's filter.
Two additional 20-million-row cases measure the real desktop worker backend path after
Apply: `prepare_editable_result`, a `bucket` filter, descending integer-ID sorting,
projection including the derived column, and the first 600-row page. An independent
full-scan bounded heap verifies every first-page value, ID, membership and order. The
prepared result and private generated Parquet caches are removed before the isolated
full SQLite verifier runs. These phases exclude Qt rendering and event dispatch.

Undo/Redo use actual batch before/after snapshots and metadata remapping. The verifier
checks complete original active history, all overwritten physical generations, the
new materialized generation, exact original source bindings, generated NULL defaults,
preview values and snapshot descriptors. Full CSV Save is independently parsed and
verified on small and 4,096-column fixtures. Large cases stream their complete actual
materialized SQLite results; they do not write another 6+ GB CSV by default.

Cancellation runs the actual materialization on a background thread. After at least
10,000 consumed source rows, a diagnostic query on its live private writer transaction
proves that at least one full SQLite INSERT batch has executed. The source generator
continues without a synchronization pause. The main thread verifies the Future is
still pending and requests cancellation. Caller snapshots and physical history must
remain unchanged, operation scratch must disappear, and a complete successful retry
must pass the same independent full-result oracle while the failed Future stays alive.
The witness query and retry are included in measured resources. This is cooperative
Python-row/SQLite cancellation, not native SQL/COPY cancellation latency.

## Resource interpretation

The sampler requests 20 ms intervals and measures simultaneous worker-plus-descendant
RSS, with actual maximum sampling gaps retained. Worker `ru_maxrss` is a separate
lifetime high water mark; it cannot isolate a phase's allocation peak. The largest observed sampling gap in the 23 successful cases was 105.33 ms. Short phases may
have no samples and phase-file/resource reads are not atomic.

Temporary disk has separate observed logical and allocated-byte peaks. The sampler
counts hard-linked inodes once and includes private SQLite files/WAL, generated caches,
prepared results, optional Save and harness logs. Immutable inputs and the separate
verifier are excluded. Checkpointed actual history files are retained by one hard link
only until verification; each owned case directory is then removed. Sampling cannot
observe open-unlinked files or between-sample peaks.

Output storage grows with the number and width of generated cells. Buffer bounds and
DuckDB's per-connection 512 MiB setting are not whole-process RSS ceilings. Native
allocator retention, Python CSV blocks, one logical record and individual fields all
contribute to process memory. The observed 5/20-million-row measurements describe this
fixture/recipe matrix, not a universal bound for arbitrary source width or cell size.

## Reproduction

Run from the repository root with the documented project environment and existing
`build/typed-sort` fixture manifests. The harness refuses to regenerate large sources
or overwrite an existing report. Operation workers run sequentially. Use the corresponding exact source revisions listed above: the first command records the pre-fix baseline; the other two record the final cursor fix. Running the first command on current code instead produces a new post-fix ordinary measurement.

```sh
PYTHONPATH=src .venv/bin/python scripts/benchmark_derive.py --root build/derive-large --fixture-root build/typed-sort
PYTHONPATH=src .venv/bin/python scripts/benchmark_derive.py --root build/derive-cancel-fixed --fixture-root build/typed-sort --profiles wide --cancel-only
PYTHONPATH=src .venv/bin/python scripts/benchmark_derive.py --root build/derive-refresh-fixed --fixture-root build/typed-sort --sizes 20000000 --refresh-only
```

Each run freezes and records its own backend/harness/support hashes. The ordinary
baseline precedes the retained-cursor fix; the fresh cancellation and refresh runs
identify the later fix SHA rather than claiming identical provenance. Complete input
and manifest SHA-256 values are checked before and after each run. Each case also checks
source stat revisions and caller history. Backend source hashes are checked around
every case and again at run completion. Only desktop startup/UI modules are excluded
from that backend freeze because workers do not import them.

## Final evidence checks

All 23 successful cases passed their complete independent materialized-output and
preserved-history oracles. All eight final-runtime cases use the exact same frozen
backend/harness manifest; the 15 pre-fix baseline cases keep their original manifest.
Only `src/csv_workbench/edits.py` differs between those backend manifests. Every
successful run verified complete input and manifest SHA-256 values before and after,
frozen code hashes around each case and at completion, unchanged source stat
revisions, and removal of each owned case directory after verification. The failed
historical attempt retains its real stderr/resource samples and separately verified
unchanged inputs.

# Composite saved CSV comparison benchmarks

All **15 final cases passed** on exact pushed implementation `3233d7788ef70fbebfbc05dea0902d338aa228ae`. [Complete raw evidence](comparison-results.json) contains the single final run, source/runtime hashes, complete per-phase resources, input/output checksums and a separately labeled rejected pilot witness diagnostic. The runtime and harness did not change during the matrix; all 206 frozen source/test/workflow/dependency files were rechecked afterward.

**The 20M byte-wide cases took real DuckDB OOM → SQLite fallback.** The all-field case needed **560.28 s**, **1,893.02 MiB worker HWM** and **13.2817 GiB observed allocated temporary disk**. The ignored-field case needed **485.76 s**, **1,817.52 MiB** and **12.6257 GiB**. These complete costs include the failed native attempt, fallback, complete export and evidence overhead. The 512 MiB DuckDB setting is **not** a process-RSS ceiling, and temporary disk grows with the inputs/results.

## Runtime and reproduction

- Platform: `macOS-27.2.1-arm64-arm-64bit`; Python `3.12.13`; DuckDB `1.5.6`; Polars `1.44.2`; SQLite `3.53.1`.
- Host: Apple M4 Max, Mac16,6, 36 GiB physical RAM, 14 physical/logical CPU cores. Hardware metadata was read with `sysctl` after the matrix, outside the sandbox, and is retained with the exact command in the JSON. Fresh sequential operation workers use the application settings, including a 512 MiB DuckDB setting and two DuckDB threads.
- Times below exclude fixture preparation, independent verifier processes and application/Qt startup. The pipeline includes result/export hashing and inode retention. It measures the backend worker lifecycle, not Qt rendering or interactive latency.

```sh
PYTHONPATH=src .venv/bin/python scripts/benchmark_comparison.py --cancel
```

The four existing immutable `build/typed-sort` 5/20M files are required; missing large sources are never generated or overwritten. The byte-wide source has **six columns and a 256-byte payload**, not thousands of columns. A separate 4,096-column input has only 32 rows. Generated partners, tiny sources and every result/export are deleted after full verification; exactly four reusable canonical CSVs remain.

## Complete large comparisons and exports

`all` uses keys `(bucket, id)` with component cardinalities `(2, N)` and compares every non-key field. `ignore` uses `(id, bucket)` with cardinalities `(N, 2)` and explicitly ignores `integer` on both sides. Both complete composite keys are unique. A right-only note field is ignored in both. The cases change both mapping and key order; their timings are not a controlled causal comparison of key cardinality alone.

| Source / mapping | Actual route | Full diffs/exported rows | Compare s | Export s | Instrumented pipeline s |
|---|---|---:|---:|---:|---:|
| 5M narrow / all | native Parquet | 115,336 | 2.886 | 0.195 | 3.090 |
| 5M narrow / ignore | native Parquet | 66,438 | 2.369 | 0.089 | 2.464 |
| 5M wide / all | native Parquet | 115,336 | 6.298 | 0.657 | 6.989 |
| 5M wide / ignore | native Parquet | 66,438 | 5.211 | 0.377 | 5.621 |
| 20M narrow / all | native Parquet | 461,317 | 21.592 | 0.760 | 22.378 |
| 20M narrow / ignore | native Parquet | 265,732 | 14.131 | 0.347 | 14.498 |
| 20M wide / all | OOM → SQLite | 461,317 | 557.169 | 2.886 | 560.281 |
| 20M wide / ignore | OOM → SQLite | 265,732 | 483.991 | 1.592 | 485.763 |

Both large SQLite outcomes are genuine production OOM fallback, not forced-width or synthetic error injection: the inputs have 5/6 source fields, the mapped partners have 6/7, and all result widths are below the native-width threshold. Six other large cases completed natively. Every complete result and export was checked independently, including rows beyond the 200-row preview.

| Source / mapping | Sampled tree RSS MiB | Worker lifetime HWM MiB | Temp logical GiB | Temp allocated GiB | Max sampling gap ms |
|---|---:|---:|---:|---:|---:|
| 5M narrow / all | 881.88 | 881.92 | 0.4310 | 0.4310 | 30.73 |
| 5M narrow / ignore | 1,091.38 | 1,091.45 | 0.2703 | 0.2703 | 30.79 |
| 5M wide / all | 1,225.16 | 1,225.16 | 2.6750 | 2.7155 | 30.42 |
| 5M wide / ignore | 1,172.25 | 1,172.25 | 2.4693 | 2.5016 | 25.85 |
| 20M narrow / all | 1,135.41 | 1,135.41 | 2.9514 | 2.9920 | 156.03 |
| 20M narrow / ignore | 1,107.11 | 1,107.11 | 2.3900 | 2.4250 | 237.22 |
| 20M wide / all | 1,893.02 | 1,893.02 | 13.2653 | 13.2817 | 3459.90 |
| 20M wide / ignore | 1,817.48 | 1,817.52 | 12.6186 | 12.6257 | 2543.32 |

RSS and disk are observed peaks, not reserved ceilings. The sampler requests 20 ms, but the measured maximum gaps above show real scheduling/filesystem delays; peaks between samples and open-unlinked files can be missed. Worker `ru_maxrss` independently records its lifetime high-water mark, including imports and evidence work, and cannot attribute an allocation to one phase. Process-tree RSS counts shared resident pages once per process; component HWMs are never summed as a simultaneous peak. OS file-cache memory and unrelated applications are excluded.

Logical and allocated disk are separately sampled and deduplicated by device/inode. All engine `TMPDIR`, `SQLITE_TMPDIR` and `POLARS_TEMP_DIR` scratch is routed beneath the sampled case root. The full result, complete export, engine spills and harness metadata are included. Immutable source/partner files are outside it and excluded; their sizes/preparation costs are reported below. Verification SQLite files are created only after the operation sampler finishes.

## Preparation, excluded from operation timings

Each mapped partner is renamed/reordered, independently checked in full, reused for the two mappings and then removed. Number changes occur every 97th row, independent integer-only changes every 101st, date changes every 983rd and removed/added records every 1,009th; deterministic edge records cover NULL ↔ empty, exact Unicode and multiline tuple keys. No unsaved edits or historical edits are involved: these are saved snapshots.

| Source | Source MiB | Partner MiB | Generation s | Generation + complete input oracle s |
|---|---:|---:|---:|---:|
| 5M narrow | 243.36 | 288.50 | 7.889 | 37.385 |
| 5M wide | 1,478.37 | 1,523.51 | 11.349 | 112.979 |
| 20M narrow | 986.15 | 1,166.82 | 31.318 | 154.813 |
| 20M wide | 5,926.18 | 6,106.85 | 53.411 | 468.203 |

The preparation worker independently parsed **every source and partner cell** against the documented fixture/mutation formula. Another isolated verifier built its own SQLite diff oracle with componentwise Unicode key ordering, then compared every actual diff row and every exported field. It checks all count/status/key/value cells, NULL distinct from empty, exact raw Unicode, renamed/ignored fields and complete unloaded output. The all-field variant exports UTF-8 CSV with a header; the ignored-field variant exports UTF-16 TSV, single-quote quoting and no header. Complete source/partner/manifest/result/export hashes protect all inputs and outputs. Input hashing/checking may warm the filesystem cache; this is not a cold-cache or isolated-machine benchmark.

## Actual-work cancellation and complete retry

Cancellation was measured on the 5M narrow source in three separate fresh workers. Native observers enable progress reporting without terminal output and request cancellation only after positive real `query_progress()` (or actual COPY output ≥64 KiB), while the exact call is still active and its Future is rechecked pending. Export cancellation occurs only after 128 records have returned through the real CSV writer. The worker is never paused for the observer. Process-CPU advancement is supplemental, not the proof of native progress. A normal 1 ms Python thread timeslice is recorded for all operation workers.

| Cancel target | Native progress % / writer records | Cancel → failed Future ms | Cancelled attempt s | Complete compare/retry s | Complete export/retry s | Full pipeline s |
|---|---:|---:|---:|---:|---:|---:|
| native-stage | 3.9876% | 4.857 | 0.059 | 2.868 | 0.201 | 3.136 |
| native-join | 1.3653% | 5.537 | 2.069 | 2.814 | 0.195 | 5.088 |
| export | 128 rows | 1.153 | 0.010 | 2.810 | 0.231 | 3.064 |

| Cancel target | Sampled tree RSS MiB | Worker lifetime HWM MiB | Temp logical GiB | Temp allocated GiB | Max sampling gap ms |
|---|---:|---:|---:|---:|---:|
| native-stage | 932.88 | 932.92 | 0.4292 | 0.4292 | 30.77 |
| native-join | 892.45 | 892.50 | 0.4411 | 0.4411 | 31.33 |
| export | 880.41 | 890.66 | 0.4401 | 0.4401 | 43.48 |

All three failed Futures and their tracebacks remained alive through cleanup and successful complete retry. Owned native comparison/engine scratch was absent after cancellation; export cancellation preserved the pre-existing destination and immutable prepared result, removed new `csv-comparison-export-*` directories and allowed a full export retry. The full retry outputs again passed every-cell independent oracles. These cases measure native stage/join and export cancellation on 5M narrow data; they are not a large 20M SQLite-ingestion/merge cancellation benchmark. Separate retained-Future ingestion/merge regressions are recorded in [verification](verification.md).

The earlier 100k export pilot finished before active work could be witnessed. It was rejected, retained as a separately labeled diagnostic in the JSON and excluded from every final result/count above. The earlier witness was replaced before freeze; the subsequent nine-case pilot and final genuine cancellation cases passed. No final matrix failure or silent retry occurred.

## Separate width and tuple-identity boundaries

| Fixture / mapping | Actual route | Rows | Full diffs/exported rows | Compare s | Export s | Pipeline s |
|---|---|---:|---:|---:|---:|---:|
| columns4096 / low-leading-all | width → SQLite | 32 | 9 | 0.234 | 0.012 | 0.252 |
| columns4096 / high-leading-ignore | width → SQLite | 32 | 8 | 0.236 | 0.010 | 0.252 |
| collision / low-leading-all | native Parquet | 8 | 7 | 0.036 | 0.005 | 0.042 |
| collision / high-leading-ignore | native Parquet | 8 | 6 | 0.020 | 0.005 | 0.027 |

The width fixture verifies 4,096 source columns, Unicode field names/values, reordered renamed mappings and complete persisted output. The eight-row native fixture contains tuples that collide under delimiter concatenation, exact composed/decomposed Unicode, quotes and multiline key components. It verifies componentwise identity/order, not normalization or typed equivalence. Tiny-case RSS/HWM/logical/allocated samples and phase gaps remain in the JSON; no claim combines thousands of columns with 20M rows.

## Integrity and cleanup

- All 15 complete diff/export oracles passed, including every unloaded result cell.
- Every canonical input and manifest was hashed before/after use and rehashed after the entire matrix. All complete generated partner hashes remained unchanged through use.
- Runtime/harness hashes match before/after; the separately frozen 206-file source/test/workflow/dependency manifest also matches after the full run.
- Every generated partner, tiny source, sampled scratch, retained result, complete export and verifier database was removed after verification. The rejected pilot's generated CSVs/outputs were also removed; diagnostic logs remain.
- Exactly the four reusable 5/20M canonical CSVs remain. Final raw evidence contains the successful complete matrix once, with the older rejected pilot clearly separate.

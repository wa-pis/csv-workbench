# Full-view chart measurements

The frozen-code matrix completed **16 ordinary workloads, six actual-work cancellation/retry lifecycles, four complete independent fixture verifiers and one 4,096-column fixture**, from **2026-12-31T07:42:57.189448+00:00** to **2026-12-31T07:49:25.651205+00:00** (388.462 seconds including separate verifiers and source hashing). All checks passed. Listed runtime/support/harness hashes and all immutable source SHA-256 values matched at completion. Exact-SHA standalone delivery remains a separate gate.

The machine was macOS 27.2.1 Apple Silicon, Python 3.12.13, DuckDB 1.5.6 and Polars 1.44.2, with 45,056,000,000 bytes free before the run. [Complete observations](chart-results.json) retain the original metrics and point/bin results; only fixture source paths were normalized to project-relative paths. The original unmodified JSON remains in ignored `build/charts-final-v2/results.json`.

## Reproduction

Use a fresh root and output path; the harness refuses to overwrite an existing result or case directory. Large fixtures are read-only prerequisites, checksum-verified against generation manifests. Only small 10,000-row pilot fixtures may be generated.

```bash
PYTHONPATH=src QT_QPA_PLATFORM=offscreen .venv/bin/python \
  scripts/benchmark_charts.py --cancel \
  --root build/charts-repeat --output build/charts-repeat/results.json
```

The default result path is the ignored `build/charts/results.json`, so rerunning the script after OpenSpec archive does not recreate an active change. Runtime and supporting-script SHA-256 values in the JSON identify the measured files; they are checked after every workload and at completion.

## Fixtures and whole-view scope

The narrow fixtures have five columns. The byte-wide fixtures add a 256-byte nonconstant payload column; they are six-column files, not thousands-column files. Source sizes are 255,178,802 / 1,550,178,812 bytes at 5 million rows and 1,034,048,615 / 6,214,048,625 bytes at 20 million rows (narrow / byte-wide). A separate 4,096-column, 32-row fixture is described below.

Every workload filters `bucket contains keep`, displays only `integer`, requests numeric `id DESC` ordering, and configures rounded/wrapped number presentation. Chart computation ignores that layout/order/presentation while preserving the complete raw filtered population. Sparse effective edits include leading zeros, Unicode invalid values, NULL/empty changes, changed filter membership and dates/numbers, a deleted original row and a prior inserted row. Selected populations are **2,500,002** and **10,000,002**. Source CSV bytes and edit descriptors/mappings remain unchanged. The history assertion here checks immutable edit descriptors/mappings; it does not exercise GUI Undo/Redo, which has separate unit coverage.

The four ordinary cases are:

- `bar-count`: exact whole-view counts by low-cardinality raw bucket.
- `line-average`: date-valid raw groups, numeric-value validity and an explicitly requested top 1,000 groups by included-row frequency; numeric averages are explicitly approximate DOUBLE results.
- `histogram-number`: all valid numeric values, including effective edits and unloaded rows, summarized as at most 64 exact equal-frequency bins. Equivalent numeric spellings remain together in typed bins.
- `id-top`: a high-cardinality raw ID count grouped over the complete view, with explicit top-1,000 reduction. The engine computes all groups; only bounded points are returned. The default rejection path is separately unit-tested.

## Ordinary operation resources

Times are single observations in seconds. Sizes use binary MiB (1,048,576 bytes). Worker HWM is fresh-process lifetime `ru_maxrss`; sampled RSS is simultaneous worker plus observed descendants. Sampling targets 20 ms; the largest measured interval was 31.528 ms. Neither number is a whole-process cap.

| Source | Rows | Case | Operation s | Worker HWM MiB | Sampled tree RSS MiB | Temp logical MiB | Temp allocated MiB |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| narrow | 5,000,000 | bar-count | 0.633 | 269.22 | 269.02 | 0.07 | 0.08 |
| narrow | 5,000,000 | line-average | 1.016 | 305.44 | 306.12 | 0.07 | 0.08 |
| narrow | 5,000,000 | histogram-number | 14.577 | 507.45 | 499.22 | 52.89 | 53.13 |
| narrow | 5,000,000 | id-top | 0.825 | 386.64 | 387.44 | 0.07 | 0.08 |
| wide | 5,000,000 | bar-count | 1.140 | 269.61 | 269.59 | 0.07 | 0.08 |
| wide | 5,000,000 | line-average | 1.504 | 306.72 | 307.52 | 0.07 | 0.08 |
| wide | 5,000,000 | histogram-number | 15.074 | 501.64 | 493.41 | 52.83 | 53.44 |
| wide | 5,000,000 | id-top | 1.321 | 385.52 | 386.41 | 0.07 | 0.08 |
| narrow | 20,000,000 | bar-count | 2.627 | 480.02 | 479.50 | 0.07 | 0.08 |
| narrow | 20,000,000 | line-average | 4.159 | 622.42 | 621.16 | 0.07 | 0.08 |
| narrow | 20,000,000 | histogram-number | 38.148 | 423.59 | 415.45 | 112.32 | 116.57 |
| narrow | 20,000,000 | id-top | 3.480 | 956.22 | 956.20 | 127.79 | 127.80 |
| wide | 20,000,000 | bar-count | 4.547 | 481.08 | 481.06 | 0.07 | 0.08 |
| wide | 20,000,000 | line-average | 6.151 | 623.00 | 623.84 | 0.07 | 0.08 |
| wide | 20,000,000 | histogram-number | 41.368 | 423.59 | 415.45 | 112.12 | 115.91 |
| wide | 20,000,000 | id-top | 5.423 | 871.77 | 872.56 | 126.92 | 126.92 |

The largest ordinary worker HWM was **956.22 MiB**, for 20M narrow high-cardinality ID grouping. The largest combined cancellation/retry HWM was **1,127.55 MiB**, recorded below. These are retained observations, not a 512 MiB whole-process guarantee. DuckDB retains its **512 MiB per-connection budget**; Python, native allocations, Polars, CSV buffers and allocator retention contribute to total RSS. Returned charts remain bounded to 1,000 points / 64 bins.

Operation wall time starts after imports/settings/edit setup and includes full query preparation, reduction, source-revision checks and temporary cleanup. Lifetime RSS and sampled disk include worker startup/imports and sparse edit storage. Fixture generation, source files, harness and separate verifier are excluded. The isolated temporary environment covers `TMPDIR`, `SQLITE_TMPDIR` and `POLARS_TEMP_DIR`; visible SQLite/Parquet/native spill files and edit stores are sampled. No whole-source copy or output CSV is published.

## Complete result verification

A separate fresh verifier visits the complete selected population from SHA-anchored fixture formulas with an independently constructed edit/filter overlay. It uses no application parser, query builder, typed key, aggregate or histogram implementation for expected results. It independently computes exact integer-cent/date arithmetic, all typed numeric weights and weighted quantile boundaries. Every returned group/bin, exact count label, disjoint exclusion, full group count and omitted-row/group count is compared. Numeric means are checked against exact Fraction arithmetic with relative tolerance `1e-10` / absolute `1e-6`, matching the explicitly approximate chart contract.

Histograms cover **1,000,005 exact typed numeric groups** at both source sizes. Line means have 4,002 eligible raw date groups, retain 1,000 and label the other 3,002 groups as omitted. ID results retain 1,000 from 2,500,002 / 10,000,002 full groups. The exact expected selected ID/value stream hashes, every actual bounded point and verifier resource/timing observations are in the JSON. These are complete returned-result oracles; the public chart API does not expose an actual per-row identity trace or every reduced-away aggregate. No such intermediate trace/oracle is claimed.

| Source rows | Case | Included rows | Full groups/bins | Omitted groups |
| ---: | --- | ---: | ---: | ---: |
| 5,000,000 | bar-count | 2,500,002 | 1 | 0 |
| 5,000,000 | line-average | 2,498,005 | 4,002 | 3,002 |
| 5,000,000 | histogram-number | 2,499,001 | 64 | 0 |
| 5,000,000 | id-top | 2,500,002 | 2,500,002 | 2,499,002 |
| 20,000,000 | bar-count | 10,000,002 | 1 | 0 |
| 20,000,000 | line-average | 9,992,020 | 4,002 | 3,002 |
| 20,000,000 | histogram-number | 9,996,003 | 64 | 0 |
| 20,000,000 | id-top | 10,000,002 | 10,000,002 | 9,999,002 |

X NULL, empty and invalid counts are disjoint. Y exclusions apply only after a valid X, and numeric means exclude invalid/nonfinite Y inputs; thus the recorded row population equals included plus all displayed exclusion counters. Counts/histogram weights are exact; finite chart coordinates use floating-point rendering. Numerical chart aggregates are explicitly approximate DOUBLE arithmetic, and nonfinite aggregate results fail without publication. Unit tests cover those overflow and malformed-value paths.

## Cancellation during real work

All six cases retain the failed future while checking that owned chart scratch has already disappeared. No partial chart is returned. Each then performs a complete retry in the same source/selection/edit context, whose entire bounded result and counts are checked by the same independent verifier. The resource figures and overall operation seconds for these cases cover the **combined cancelled operation, cleanup and complete retry lifecycle**, not cancellation alone.

Only the cancellation token's connections enable internal DuckDB progress tracking, with progress printing disabled. Ordinary workloads and complete retries retain normal settings. Projection cancellation requires observed native partial progress `1 <= p < 100`, at least 100 ms of the same active native execute and at least 20 ms process CPU. Grouping cancellation requires partial progress `25 <= p < 100`, at least 20 ms active / process CPU, and an exact completed projection row count. The shorter grouping interval is necessary because the 5M native grouping phase can finish within 100 ms. The observer immediately rechecks phase, active connection, partial progress and pending future before requesting cancellation, without pausing the worker. **Progress percentages are engine observations, not exact processed-row counts.** The measured requests did not use the code's sustained-100%-input-scan fallback.

Histogram cancellation is different: after full extraction, raw-frequency SQL writes and typed ordering, the worker completes **200 actual typed histogram-input callbacks**, then an Event handshake briefly holds that observed cooperative boundary while cancellation is requested and released. It is an actual-work boundary check and cleanup/retry test, **not an unpaused native-interruption or general histogram-throughput latency measure**. The completed raw-frequency populations are 2,500,002 / 10,000,002, with 1,999,414 / 2,000,014 raw frequency entries, before that boundary.

| Source rows | Phase | Work before request s | Native progress % / typed inputs | Cancel-to-failed-future ms | Complete retry s | Combined worker HWM MiB | Combined sampled RSS MiB | Temp logical / allocated MiB |
| ---: | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 5,000,000 | cancel-projection | 0.128 | 3.694% | 1.495 | 1.308 | 388.14 | 388.92 | 0.07 / 0.08 |
| 5,000,000 | cancel-grouping | 1.232 | 30.945% | 5.174 | 1.304 | 389.33 | 389.95 | 0.07 / 0.08 |
| 5,000,000 | cancel-histogram | 13.598 | 200 inputs | 8.688 | 15.259 | 538.95 | 530.75 | 52.83 / 54.06 |
| 20,000,000 | cancel-projection | 0.135 | 1.039% | 1.586 | 5.301 | 841.12 | 840.64 | 119.07 / 119.08 |
| 20,000,000 | cancel-grouping | 5.033 | 27.098% | 3.011 | 5.348 | 1,127.55 | 1,127.53 | 121.92 / 121.92 |
| 20,000,000 | cancel-histogram | 40.470 | 200 inputs | 8.984 | 44.055 | 519.12 | 518.91 | 112.12 / 116.81 |

## Separate thousands-column fixture

A **4,096-column × 32-row** CSV of 1,142,656 bytes exercises the actual wide-schema projection route. A numeric cell edit, one removed row and one inserted row produce 32 effective groups. Only the two chosen chart fields enter bounded Parquet batches. All 32 labels/aggregates were compared against independent arithmetic within this small worker. Source SHA-256 remained unchanged. This is separate from the fresh complete verifier used for large fixtures.

The operation took **0.089 seconds**, worker HWM **190.31 MiB**, sampled RSS **173.36 MiB**, and sampled temporary logical / allocated space **0.07 / 0.07 MiB**. It is not a measurement of millions of rows with thousands of columns.

## Interpretation and limits

- These are backend aggregation and cancellation measurements, not GUI frame timing, native Accessibility, PNG-export performance, manual acceptance or a public release. The Qt worker/controller, bounded renderer and atomic PNG export have separate unit/source/frozen smoke checks.
- Fresh processes do not imply cold filesystem caches. Single observations provide no confidence interval or general latency guarantee.
- Sampled process-tree RSS / visible temporary files are lower bounds; between-sample peaks and unlinked/hidden native scratch may be missed. Shared pages count per observed process, and allocator retention can raise retry lifecycle RSS. Worker HWM and sampled tree RSS are distinct observations.
- The complete verifier intentionally keeps exact fixture-specific numeric group weights in its own process. Its memory and wall time are recorded separately and excluded from operation figures. General arbitrary exponents/precision, malformed inputs and schema/format variants are covered by unit tests rather than these deterministic fixtures.
- A preliminary ignored v1 run stopped rather than claiming native cancellation when progress tracking was disabled; small probes then established the appropriate supported observation gates. The published matrix is a fresh, complete frozen-script v2 run. No application/runtime change was made to satisfy the observer.

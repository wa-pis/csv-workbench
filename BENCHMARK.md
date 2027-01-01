<a id="csv-workbench-замеры-больших-csv"></a>

# CSV Workbench: large CSV benchmarks

This document collects historical performance profiles of the desktop application. Each section describes its own code version, data and measurement method; these are not a single run of the current release. Results from different profiles cannot be compared directly. Whole-process RSS, engine budgets and observed temporary disk use are reported separately and do not guarantee resource use for arbitrary CSV files.

<a id="навигация-по-замерам"></a>

## Benchmark index

| Profile | Report | Coverage |
| --- | --- | --- |
| Prepared transposed-view navigation | [2027-01-01 report](openspec/changes/archive/2027-01-01-transpose-csv-view/navigation.md) | Actual bounded first/middle/last windows on generated 5/20M Parquet, projected range addressing and controls. Excludes initial CSV preparation, Qt and RAM/disk peak measurements. |
| Mapped saved-file comparisons | [2027-01-01 report](openspec/changes/archive/2027-01-01-extend-csv-comparison/benchmarks.md) | Composite keys, renamed/ignored fields and complete diff export on 5/20-million-row narrow and byte-wide saved snapshots, including real OOM-to-SQLite fallback costs; full independent input/result/export oracles, time/RAM/disk and observed native/export cancellation with complete retries. |
| Materialized derived columns | [2027-01-01 report](openspec/changes/archive/2027-01-01-derive-csv-columns/benchmarks.md) | Split/combine/exact-decimal outputs on 5/20-million-row narrow and byte-wide CSVs, complete independent output/history oracles, RAM/disk, active cancellation/retry and real sorted first-page refresh. Pre-fix baseline and final-runtime measurements have separate provenance. |
| Editable document columns | [2026-12-30 report](openspec/changes/archive/2026-12-31-edit-csv-columns/benchmarks.md) | Sparse schema duplication/history, complete source-order Save on 5/20-million-row narrow and byte-wide CSVs, a separate 4,096-column fixture, full independent output/history oracles, RAM/disk and active Save cancellation. |
| Cell transformations with previews | [2026-12-30 report](openspec/changes/archive/2026-12-30-transform-csv-cell-values/benchmarks.md) | Twelve edited/filtered 5/20-million-row narrow and byte-wide cases; full original identities, changed cells, physical disk history, Undo/Redo and whole-document Save; RSS/disk and actual scan/INSERT cancellation with complete retry. |
| Whole-view column profiles | [2026-12-30 report](openspec/changes/archive/2026-12-30-profile-csv-columns/benchmarks.md) | All fourteen edited/filtered 5/20-million-row narrow and byte-wide cases; high/low-cardinality raw frequencies, exact typed statistics and bins, complete independent oracles, RSS/disk and active cancellation. |
| Previewed whole-view clipboard paste | [2026-12-30 report](openspec/changes/archive/2026-12-30-paste-csv-data-ranges/benchmarks.md) | Bounded CSV/TSV/MIME clipboard on 5/20-million-row edited views; actual complete Parquet/SQLite targets, append refusal/whole-file Save, disk Undo, RSS/disk and active mapping/INSERT cancellation. |
| Configurable find and replacement with edits | [5/20-million-row report](openspec/changes/archive/2026-12-30-extend-csv-find-and-replace/benchmarks.md) | Case-sensitive literals, Unicode whole words, scoped RE2/captures, full prepared views and change/history oracles, worker/service RSS and active cancellation. |
| Typed operator filters with edits | [2026-12-29 report](openspec/changes/archive/2026-12-30-filter-csv-with-operators/benchmarks.md) | 5/20 million rows, AND/OR, ranges, sorted views, low-cardinality frequencies, full export and active cancellation; complete independent oracles. |
| Typed sorting with edits | [2026-12-29 report](openspec/changes/archive/2026-12-29-sort-csv-by-value-type/benchmarks.md) | 5/20 million rows, integer/number/date and multiple keys, complete independent oracles and active cancellation. |
| Sorting and unique values after adopting Polars | [Section below](#rerun-after-adopting-polars) | Wide CSV files with 5/20 million rows, high and low cardinality. |
| Two tabs | [Section below](#v02-sorting-and-unique-values-in-two-tabs) | Concurrent sorting and unique values, memory and Qt timer intervals. |
| SQL sorting of wide CSV files | [2026-11-30 archive](openspec/changes/archive/2026-11-30-bound-wide-csv-sql-sort/benchmarks.md) | 4000 output columns, result correctness, DuckDB budget and active cancellation. |
| Disk-backed bulk edits | [2026-11-20 archive](openspec/changes/archive/2026-11-20-disk-backed-csv-edits/benchmarks.md) | Replacement, disk-backed history, switching Undo/Redo snapshots and recovery. |
| Virtual selection | [2026-12-05 archive](openspec/changes/archive/2026-12-05-virtual-csv-selection/benchmarks.md) | Aggregates, complete export and filling ranges of unloaded rows. |
| Exact-value column filter | [2026-12-08 archive](openspec/changes/archive/2026-12-08-filter-csv-column-values/benchmarks.md) | Frequencies and paged choices with filters and unsaved edits. |
| Lower memory use for unique values and filter choices | [2026-12-08 archive](openspec/changes/archive/2026-12-08-bound-csv-distinct-memory/benchmarks.md) | Partitioned distinct calculation, last page, high cardinality and cancellation during each phase. |

Archived reports retain their original language and include their own input data, limitations and reproduction commands. Current UI behavior is described in the [user guide](docs/USAGE.md), and stage status is in the [roadmap](ROADMAP.md). Each added report provides a separate measured profile; earlier sections retain their original observations.

<a id="ранний-профиль-открытие-выборка-и-экспорт"></a>

## Early profile: opening, selection and export

One run on macOS 26.6.2, Apple Silicon, Python 3.12 and DuckDB 1.5.6. Each query ran in a separate process with the application's settings: two DuckDB threads and `memory_limit=512MiB` per connection.

Small CSV: 1 040 017 bytes, 1 000 records. Large CSV: 2 184 000 017 bytes (2.03 GiB), 2 100 000 records. Fields: an eight-digit text ID, the label `match` on every tenth record and a 1 024-character payload. The selection filters on `match`, sorts ID in descending order and keeps ID and payload. The large-file export contains 210 000 records.

| Operation | Small: time | Small: peak RSS | Small: temporary disk | Large: time | Large: peak RSS | Large: temporary disk |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Open, first 200 rows | 0.010 s | 51.2 MiB | 0.0 MiB | 0.015 s | 80.9 MiB | 0.0 MiB |
| Count records | 0.010 s | 50.9 MiB | 0.0 MiB | 0.862 s | 111.5 MiB | 0.0 MiB |
| Filter and sort, first 200 rows | 0.013 s | 54.1 MiB | 0.0 MiB | 3.522 s | 3 272.0 MiB | 0.0 MiB |
| Export the entire selection | 0.015 s | 54.5 MiB | 0.0 MiB | 3.737 s | 3 276.6 MiB | 121.2 MiB |

Reproduce: `uv run python scripts/benchmark_csv.py path/to/small.csv path/to/large.csv`. Time is measured inside the child process, excluding Python startup. RSS is the process peak. Disk use is the maximum observed sum of temporary file sizes, sampled every 20 ms; the final output file is excluded, but its temporary copy is included. Brief peaks may be missed. Operations run sequentially, without Qt or clearing the filesystem cache.

The DuckDB limit is not a cap on RSS. These results do not guarantee that sorting will work on machines with little RAM. Loading through OFFSET may repeat some work, and previously loaded rows remain in the model.

<a id="5-и-20-млн-записей-сортировка-и-unique"></a>

## 5 and 20 million records: sorting and unique values

One run on macOS Apple Silicon, Python 3.12 and DuckDB 1.5.6. Input: eight-digit IDs in descending order, `match` on every tenth row and `other` on the rest, and a repeated payload of 8 or 256 characters. Sorting and unique values operate on 10% of records; the ID key has 500 thousand or 2 million distinct values. Sorting keeps ID and payload. Operations were measured separately, without Qt.

Each cell below is **seconds / peak RSS in MiB / observed temporary disk in MiB**. Cached sorting and unique values include writing Parquet and reading two batches. Baseline sorting is the previous query path, which returns only the first batch without saving the result. Zero disk use means that 20 ms sampling detected no files.

| Profile (bytes) | First 200 rows | Baseline sorting | Cached sorting | Unique values with frequencies |
| --- | ---: | ---: | ---: | ---: |
| 5 million, narrow (120 000 017) | 0.018 / 80.5 / 0 | 0.801 / 346.4 / 0 | 0.828 / 403.1 / 2.0 | 0.633 / 388.2 / 2.0 |
| 20 million, narrow (480 000 017) | 0.013 / 80.5 / 0 | 3.034 / 1 109.8 / 0 | 3.334 / 1 110.3 / 7.0 | 2.403 / 1 110.4 / 6.0 |
| 5 million, wide (1 360 000 017) | 0.011 / 80.4 / 0 | 2.738 / 2 165.7 / 0 | 2.780 / 2 169.0 / 1.5 | 2.107 / 2 168.1 / 0 |
| 20 million, wide (5 440 000 017) | 0.012 / 81.0 / 0 | 10.852 / 8 358.6 / 0 | 11.379 / 8 359.9 / 152.3 | 8.466 / 8 360.3 / 8.1 |

Reproduce: `uv run python scripts/benchmark_csv.py narrow-5000000.csv narrow-20000000.csv wide-5000000.csv wide-20000000.csv`. Each file has the header `id,label,payload`. For a row at index `i` from 0 to `N-1`: ID is `f"{N-i:08}"`, label is `match` when `i % 10 == 0` and `other` otherwise, and payload is `x` repeated 8 or 256 times. The delimiter is a comma and line endings are LF.

The Qt buffer is limited to 600 rows. The disk cache avoids repeated sorting during scrolling, but does not reduce initial peak RSS. On the wide CSV with 20 million rows, both heavy operations used about 8.17 GiB. At this stage, a RAM budget for heavy operations had not been confirmed; low-cardinality unique values and concurrent operations had not been measured.

<a id="повтор-после-внедрения-polars"></a>

## Rerun after adopting Polars

The same wide profile (256-character payloads, 1.36 and 5.44 GB). Polars 1.44.2 reads CSV in 8 MiB blocks and writes the required data to Parquet; DuckDB sorts or counts frequencies over those blocks. Sorting and unique IDs use the same filter selecting 10% of rows. Unique labels count both categories over **all** rows (5 or 20 million). Time includes preparation and reading two result batches; RSS and temporary disk are measured as above. One run on macOS, with operations measured separately.

| Operation | 5 million: s / RSS MiB / disk MiB | 20 million: s / RSS MiB / disk MiB |
| --- | ---: | ---: |
| First 200 rows | 0.011 / 80.4 / 0 | 0.011 / 80.7 / 0 |
| Cached sorting | 0.841 / 550.4 / 2.5 | 3.361 / 941.2 / 145.4 |
| Unique IDs | 0.782 / 267.6 / 1.4 | 3.014 / 402.0 / 8.7 |
| Unique labels (2 values) | 0.739 / 218.5 / 0.1 | 2.879 / 231.8 / 0.3 |

At 20 million rows, peak RSS fell by 89% for sorting and 95% for unique IDs compared with the previous run. This is a measured profile, not a hard RAM cap: wider selections, a higher match rate, less compressible data and concurrent operations change the result. The two-value benchmark has no baseline for direct comparison.

<a id="andor-фильтрация-перед-накоплением-parquet"></a>

## AND/OR: filtering before accumulating Parquet

The same wide CSV: 20 million rows, 5 440 000 017 bytes. Conditions: `label` contains `MATCH`, `id` contains `0000`. AND retains 3 260 rows; OR retains 2 013 140. Sorting by descending ID outputs ID and payload. Unique IDs have high cardinality; unique labels yield one value for AND and two for OR. Each variant ran once on macOS; results are not averages. Reproduce: `uv run python scripts/benchmark_csv.py --and-or wide-20000000.csv`.

Before the change, Polars wrote the required columns of all rows, then DuckDB filtered the accumulated files. After the change, DuckDB applies the same predicate to one temporary block, retaining only matches and required columns. Peak disk use is sampled every 20 ms and includes intermediate files, results and DuckDB spill. Accumulated Parquet size is measured after preparation, before sorting or aggregation.

| Operation | Time, s before → after | Peak RSS, MiB before → after | Peak disk, MiB before → after | Accumulated Parquet, MiB before → after |
| --- | ---: | ---: | ---: | ---: |
| AND, sorting | 3.960 → 5.051 | 266.5 → 279.6 | 8.2 → 0.9 | 8.2 → 0.9 |
| AND, unique IDs | 3.382 → 4.398 | 248.9 → 234.3 | 7.7 → 0.2 | 7.7 → 0.2 |
| AND, unique labels | 3.448 → 4.469 | 247.3 → 237.6 | 7.7 → 0.1 | 7.7 → 0.1 |
| OR, sorting | 5.016 → 5.995 | 817.5 → 922.4 | 131.2 → 170.8 | 8.2 → 9.0 |
| OR, unique IDs | 3.967 → 4.883 | 429.4 → 457.5 | 15.7 → 15.3 | 7.7 → 8.3 |
| OR, unique labels | 3.847 → 4.736 | 250.4 → 240.2 | 7.7 → 0.2 | 7.7 → 0.2 |

Block filtering reduces disk use for selective conditions and unique labels. For this OR case, sorting used more peak disk, while the extra block read/write added about a second. The dataset's payload repeats and compresses well; the benefit may differ for real data.

<a id="v02-сортировка-и-unique-в-двух-вкладках"></a>

## v0.2: sorting and unique values in two tabs

One run of each combination on macOS 26.6.2 ARM64. The baseline is release v0.1.0 code (`6eeee00`); the updated version uses a tab queue and schema reads through `LIMIT 0`. Two tabs open the same synthetic dataset through different paths. After initial loading and row counting, descending ID sorting with ID and payload output and unique IDs are requested almost simultaneously. Both selections filter `label` on `match` (10% of rows).

| Rows | Version | Time for both operations, s | Peak RSS, MiB | Peak temporary disk, MiB | Maximum Qt timer interval, ms |
| --- | --- | ---: | ---: | ---: | ---: |
| 5 million | v0.1.0 | 2.74 | 2 259 | 6.1 | 1 383 |
| 5 million | v0.2 | 2.40 | 812 | 6.2 | 14.9 |
| 20 million | v0.1.0 | 11.71 | 8 452 | 148.1 | 5 942 |
| 20 million | v0.2 | 9.35 | 1 139 | 150.4 | 15.5 |

Time runs from submitting both requests until their first pages are displayed. Peak RSS includes the entire application process, including initial loading; temporary disk is sampled every 20 ms and includes both disk-backed results. A 10 ms timer measures Qt event-loop pauses in offscreen mode. This measures one scenario, not a guarantee of peak memory or response time for arbitrary data. The queue itself limits concurrent scans; most of the RAM and latency improvement came from replacing CSV materialization during schema detection.

Reproduce: `uv run --locked python scripts/benchmark_multitab.py wide-5000000.csv wide-20000000.csv`. For the baseline, set `PYTHONPATH` to the `src` directory of a separate v0.1.0 checkout and use the same script. Files: header `id,label,payload`, eight-digit IDs starting at 0, label `match` for every tenth ID and `other` for the rest. The payload is four digits (`id % 10000`) followed by 252 `x` characters; line endings are LF. Sizes are 1 360 000 017 and 5 440 000 017 bytes. The script creates an additional hard link beside each input file and removes it after measurement.

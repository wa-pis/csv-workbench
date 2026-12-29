# Typed sorting: 5 and 20 million rows

## Reproduction and method

Run from the repository root:

```sh
PYTHONPATH=src .venv/bin/python scripts/benchmark_typed_sort.py --cancel
```

The script generates separate narrow/wide CSVs, performs six sorts per size and cancels an additional wide multi-key operation during actual work. Data and incremental raw results are in ignored `build/typed-sort`. Each operation runs once in a fresh non-Qt process; no filesystem cache flush or repeated-run average is claimed. The complete output is verified in another process, excluded from operation time and RSS.

Measured on macOS 27.2.1, Apple Silicon arm64, Python 3.12.13, DuckDB 1.5.6 and Polars 1.44.2. DuckDB retains two threads and its 512 MiB connection budget. Edited narrow-schema views use the existing DuckDB effective-row query; this profile does not claim to measure a Polars staging pass. RSS is the process lifetime high-water mark from `ru_maxrss`, recorded immediately after result preparation. Time excludes Python startup, fixture generation, constructing the 17-cell disk edit snapshot and independent verification.

Temporary disk is the largest observed sum of operation-owned file sizes sampled every 20 ms in the child's temporary root: edit storage, intermediate files, DuckDB spill and the result, excluding source fixtures. Allocated disk is recorded separately in raw JSON. These are sampled lower bounds; short-lived files can disappear between samples. A child's spill observation at cancellation can therefore exceed the parent's sampled disk peak.

## Input and oracle

Five string columns: `id,integer,number,date,bucket`. The wide profile adds a sixth `payload` column of 256 bytes: a per-row 16-character hexadecimal prefix repeated 16 times. It is compressible, but not one constant blob. Here “wide” means byte width, not thousands of columns; the very-wide-schema backend is covered by forced-wide parity unit tests.

Integer and number formulas cycle through 1,000,003 values, with mixed signs, leading zeros, decimal and exponent representations. Dates cycle through 8,000 days. Periodic invalid Unicode text, invalid dates, NaN, quoted empty strings and NULL are included. Seventeen unsaved cell changes alter keys at both ends of the source and filter membership. Filtering `bucket = keep` selects approximately half the effective rows: 2,500,002 and 10,000,002 respectively. The complete payload is retained in wide results.

| Rows | Profile | Input bytes |
| ---: | --- | ---: |
| 5,000,000 | Narrow | 255,178,802 |
| 5,000,000 | Wide | 1,550,178,812 |
| 20,000,000 | Narrow | 1,034,048,615 |
| 20,000,000 | Wide | 6,214,048,625 |

An independent Python Decimal/date oracle visits every result row, compares raw values against the generator and edits, checks filter membership and key/group order, and uses a bounded source-ID bitmap to reject duplicate identities. Unique IDs, valid membership and the exact expected count prove a full permutation, including unloaded rows. Equal keys must retain ascending source identity. All input SHA-256 digests are checked again after the complete run.

## Results

Each result cell is **seconds / peak process RSS MiB / sampled logical temporary MiB**. Raw observations, allocated disk and verification metrics are in [benchmark-results.json](benchmark-results.json).

| Operation | 5 million rows | 20 million rows |
| --- | ---: | ---: |
| Narrow: integer key as Text ASC | 1.338 / 688.4 / 51.9 | 5.880 / 894.8 / 758.7 |
| Narrow: Integer DESC | 1.767 / 708.7 / 47.1 | 7.965 / 841.6 / 835.9 |
| Narrow: Number ASC | 5.350 / 795.7 / 53.1 | 22.657 / 918.1 / 940.6 |
| Wide: date key as Text ASC | 2.907 / 998.1 / 538.1 | 12.884 / 1007.3 / 3290.0 |
| Wide: Date DESC | 3.054 / 1007.3 / 541.3 | 12.494 / 1143.8 / 3282.8 |
| Wide: Integer ASC, Number DESC, Date ASC | 7.458 / 923.0 / 598.5 | 30.854 / 1250.2 / 3591.6 |

All twelve sorts passed their complete independent oracle. All four source SHA-256 digests were unchanged. Result Parquet sizes and verifier time/RSS are recorded separately in JSON; source paths there are normalized for portability.

### Active cancellation

Cancellation waits for a nonempty DuckDB temporary spill file while the sorting connection is active, then calls the real cancellation token. It does not merely cancel a queued job.

| Source rows | Active work before spill, s | Cancellation latency, ms | Child-observed spill bytes | Sampled disk MiB | Peak RSS MiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 5,000,000 | 2.762 | 5.53 | 294,912 | 0.07 | 677.5 |
| 20,000,000 | 2.731 | 3.94 | 32,768 | 0.07 | 715.5 |

Both cancellations raised CancelledError without publishing a result, removed operation scratch data, preserved the disk edit snapshot and allowed subsequent editable navigation. The sampled cancellation disk peaks missed the very brief first spill; the independently observed spill bytes above are evidence of actual sorting, not a disk-peak estimate.

## Limits

These are single measurements of deterministic local inputs, not a throughput guarantee or a hard RAM cap. The DuckDB connection budget does not bound whole-process memory. More columns, less compressible payloads, different selection rates, concurrency and other machines change the result. Narrow numeric and wide date/text cases have different keys, directions and payload sizes; compare like cases only. Small unit tests cover syntax/precision extremes and structural edits beyond this benchmark's workload. No manual desktop/native acceptance is claimed by this non-Qt benchmark.

# Operator filters: 5 and 20 million rows

## Reproduction and measurement

Run from the repository root:

```sh
PYTHONPATH=src .venv/bin/python scripts/benchmark_filter_ops.py --cancel
```

The run completed on 2026-12-29 on macOS 27.2.1, Apple Silicon arm64, Python 3.12.13, DuckDB 1.5.6 and Polars 1.44.2. There are eight measured operations and two active cancellations, run sequentially without other project tests/builds during measurement. Each operation runs once in a fresh non-Qt child process; no filesystem cache flush, repeated-run average or desktop responsiveness result is claimed. A separate child verifies the complete result after each ordinary operation. A 10,000-row smoke run passed the same four ordinary cases before the large run.

DuckDB retains its 512 MiB connection budget and two threads. Unique grouping and its final sort use the existing 128 MiB phase budget. These five/six-column edited views use the DuckDB effective-row query, rather than the very-wide-schema Polars staging path. Operation time excludes process startup, fixture generation, construction of the 17-cell disk edit snapshot and independent verification. Process RSS is the lifetime high-water mark from `ru_maxrss`, including imports and edit construction, recorded immediately after preparing/exporting the result. It is not the DuckDB allocator alone or a hard RAM limit.

The parent samples the child temporary root at a nominal 20 ms interval, recording logical file sizes and allocated `st_blocks * 512` bytes separately. This includes operation-owned edit storage, staging, spill and the retained output, and excludes input CSVs. Recursive scanning adds overhead to the interval and files can disappear between observations, so disk figures are sampled lower bounds. Retained output is deleted after verification. Cancellation-worker disk/RSS totals also include the subsequent first/tail navigation checks; RSS at cancellation completion is recorded separately.

Incremental unmodified local observations remain in ignored `build/filter-ops/results.json` and `build/filter-ops/run.jsonl`. The committed [benchmark-results.json](benchmark-results.json) preserves all values and metadata, with only the four fixture source paths normalized to project-relative `build/typed-sort/` paths. A rerun reuses these deterministic fixtures read-only if present; otherwise it generates equivalent fixtures under `build/filter-ops/fixtures/`.

## Inputs and workloads

The narrow schema is `id,integer,number,date,bucket`. The wide profile retains an additional 256-byte `payload`: a per-row hexadecimal prefix repeated 16 times. The payload is compressible, but differs between rows. Here wide describes byte width, not thousands of columns; very-wide-schema equivalence is tested separately.

Integer and number generators cycle through 1,000,003 values, with signs, leading zeroes, decimals and exponent notation. Dates cycle through 8,000 days. Inputs include periodic NULL, quoted empty strings, invalid Unicode text, NaN and invalid dates. Seventeen unsaved cell changes alter values, filter membership and keys at both ends of each input. High-cardinality numeric filtering/sorting and low-cardinality date frequencies are both exercised.

| Source rows | Profile | Input bytes |
| ---: | --- | ---: |
| 5,000,000 | Narrow | 255,178,802 |
| 5,000,000 | Wide | 1,550,178,812 |
| 20,000,000 | Narrow | 1,034,048,615 |
| 20,000,000 | Wide | 6,214,048,625 |

The exact rule tuples, directions and filter kinds are preserved in JSON and the script. Workloads are:

- **Numeric AND sort:** Number between -2500 and 2500 inclusive, Integer at least -500000, text starts with `k`, and the existing case-insensitive substring rule `bucket contains EE`. Sort Number ascending, then Integer descending. This combines legacy/new predicates and selects approximately 25% of effective rows.
- **Date/NULL OR sort:** Date between 2005-01-01 and 2015-12-31 inclusive, OR Integer less than -450000, OR Integer is NULL. The value-list filter `bucket in [keep]` remains ANDed outside that OR group. Sort Integer ascending, then Number descending. Approximately 26.3% remain.
- **Date unique frequencies:** Number at least zero, OR Number is empty, OR Integer is NULL. Count raw `date` values, preserving NULL, empty and invalid dates as distinct values. Approximately 50% of rows contribute.
- **Full wide export:** Integer between -500000 and 500000 inclusive AND text ends with `eep`. Sort Integer ascending, then Date descending, and export all six columns. Approximately 50% remain; the exported result is much larger than a loaded preview page.

## Results

MiB means 1,048,576 bytes. Time is the ordinary operation only; independent full verification is excluded. Logical/allocated temporary disk includes the full exported CSV where applicable.

| Source rows | Operation | Selected input rows | Time, s | Process RSS, MiB | Logical temporary, MiB | Allocated temporary, MiB |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 5,000,000 | Numeric AND sort | 1,249,129 | 7.390 | 597.0 | 26.5 | 27.3 |
| 20,000,000 | Numeric AND sort | 4,996,487 | 30.914 | 840.0 | 346.2 | 356.1 |
| 5,000,000 | Wide date/NULL OR sort | 1,316,880 | 4.884 | 894.5 | 241.0 | 249.0 |
| 20,000,000 | Wide date/NULL OR sort | 5,267,538 | 20.734 | 1000.1 | 1412.4 | 1434.7 |
| 5,000,000 | Date unique frequencies | 2,499,747 | 2.003 | 208.7 | 5.1 | 5.4 |
| 20,000,000 | Date unique frequencies | 9,998,981 | 7.998 | 210.3 | 19.9 | 20.4 |
| 5,000,000 | Full wide CSV export | 2,499,246 | 10.261 | 839.2 | 1034.9 | 1042.4 |
| 20,000,000 | Full wide CSV export | 9,996,982 | 43.687 | 927.4 | 6070.2 | 6092.6 |

Both unique results contain 8,005 complete value/frequency pairs; their frequency sums exactly match the selected input counts above. The full CSV exports are 778,920,032 and 3,122,344,044 bytes. All eight ordinary cases passed complete independent verification, including source identities and raw edited payloads outside the preview page. Result Parquet sizes, verifier time/RSS, first/last source IDs and sample counts are retained in JSON.

## Active cancellation and subsequent navigation

Each cancellation uses the wide source, a typed `id >= 0` filter retaining every row, and Number/Integer sorting. The worker waits for an active connection and a nonempty DuckDB spill file before calling the actual cancellation token. Both observed spill files had 196,608 bytes when cancellation was requested. This exercises work already processing data, rather than cancelling a queued task.

| Source rows | Active work before spill, s | Cancel latency, ms | RSS at cancellation, MiB | RSS including retry, MiB | Logical temporary including retry, MiB | Allocated temporary including retry, MiB | First/tail retry, s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 5,000,000 | 2.729 | 6.11 | 706.6 | 994.5 | 873.3 | 892.9 | 3.926 |
| 20,000,000 | 2.693 | 5.08 | 724.8 | 1062.0 | 4306.7 | 4342.5 | 15.852 |

Both workers raised `CancelledError` without publishing a result, removed operation scratch data and preserved all 17 disk-backed edits. With fresh cancellation tokens, editable navigation returned the exact first two and final two effective rows, including the patched values and wide payload. Scratch cleanup and the edit snapshot were checked again after these retries. The larger cancellation-worker disk totals above primarily include the intentional full-file tail-navigation retry, so they are not presented as the short-lived spill size at cancellation.

## Independent oracle and source integrity

The verifier uses Python integer, Decimal and calendar-date parsing with the established strict grammar. It does not call application operator SQL/matchers. Every sort/export row must have the correct effective raw cells, satisfy the independent predicate and follow the typed multi-key ordering; tied keys retain ascending source identity. A compact bitmap rejects duplicate or out-of-range source IDs. A second streaming generator pass independently evaluates every possible source ID and checks exact membership against that bitmap, proving completeness and bounds across the entire selection. The largest bitmap is 2,500,000 bytes.

Unique verification independently streams the entire effective input into a bounded date Counter, compares every output value/frequency pair and checks output ordering. Export verification independently decodes this fixture's nullable CSV representation, distinguishing bare NULL from quoted empty fields. Fixtures/patches have no embedded comma, quote, CR or LF; the decoder asserts that constraint. This decoder does not claim general CSV parser coverage.

After all operations and cancellations, every full source file retained its manifest SHA-256 digest:

| Source | SHA-256 |
| --- | --- |
| Narrow, 5 million | `be523efff15b651d546aaddfc7a5ac35f2af9b370e35f0dff547df5c4fbdb041` |
| Wide, 5 million | `cc6ed08944a75c576f6a1a4596f26ce4a7fedde8480319d0a7f981a62e48b46d` |
| Narrow, 20 million | `f15d14291554c372dfe59ae0beebbaf235e149a4a46b92646052623987b9702f` |
| Wide, 20 million | `b2e9a010958c33118d743fea9aad21889c5d7f3e124e277f29cd444b9f461837` |

## Limits

These single local measurements demonstrate this workload's correctness and bounded execution, rather than a throughput guarantee or whole-process memory cap. Different cardinalities, payload compressibility, selection rates, concurrency and machines can change costs. The 512 MiB engine budget does not include all process allocations. Numeric precision/syntax extremes, Unicode case behavior, boolean rules, structural edits, validation metadata independence and forced-wide parity are covered by focused regression tests beyond these fixture cases. Cancellation was measured during sorting; unique/export correctness was verified but their cancellation latency was not measured separately. No native desktop or VoiceOver acceptance is claimed by this non-Qt benchmark.

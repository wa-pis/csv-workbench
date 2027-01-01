# Prepared transposed-view navigation

The [raw final run](navigation-results.json) invokes the real `TransposeResult.window` against generated **5-million and 20-million-row Parquet files**. All ten window/control queries returned 32 records and passed every-value checks. This isolates navigation after preparation; it is not a measurement of CSV loading, user edits, Qt rendering, application startup or whole-process RAM/temporary-disk peaks. Actual edited CSV integration is covered in [verification](verification.md).

## Method and reproduction

```sh
PYTHONPATH=src .venv/bin/python scripts/verify_transpose_navigation.py --output /private/tmp/transpose-navigation.json
```

Runtime: macOS 27.2.1 arm64, Python 3.12.13, DuckDB 1.5.6. Each query uses a fresh interpreter and the application's Cancellation connection, two DuckDB threads and the existing 512 MiB connection budget. Times include window/Python/connection work and profiling setup; interpreter startup, fixture generation and reading the profiling JSON are excluded. The operating-system cache is warm; no cold-cache or isolated-machine claim is made.

Each prepared fixture has an identity, two requested text fields and an unused payload. The window requests two fields and 32 records. First/middle/last offsets are 0, N/2 and N−32. The 5M file has 41 row groups and 205,677,196 bytes; the 20M file has 163 row groups and 822,644,230 bytes. These file sizes are fixture metadata, not peak disk measurements. Separate tests exercise full 64-field × 32-record buffers, thousands of fields and edited/filtered/sorted CSV preparation.

## Observed window timings

| Prepared records | First window, ms | Middle window, ms | Last window, ms | Tail OFFSET control, ms | Tail field-decoding control, ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| 5,000,000 | 7.932 | 7.874 | 8.448 | 14.740 | 85.377 |
| 20,000,000 | 8.181 | 8.571 | 8.885 | 33.273 | 310.179 |

The actual window path projects only the identity and requested fields, with a pushed-down `file_row_number` range and no OFFSET. The unused payload is absent from the projection. Controls read the same final values using OFFSET or a field-decoding predicate. The plans, verified values and timings support efficient range addressing for these fixtures; they are not a universal latency guarantee.

DuckDB reports nominal `operator_rows_scanned` counters equal to twice N even for the range path; they are not interpreted as literal decoded-record counts. Its `total_bytes_read` counters are also not claimed to be physical disk I/O or exact row-group reads. Complete profiles and these limitations are retained in the JSON.

## Integrity and cleanup

The final helper and runtime hashes match before/after. The helper SHA-256 is `ae26b37dfd762dd1a17c42e79a5e753996899c76df08acf701d08dd14bf4fc4b`; the raw JSON SHA-256 is `0527d1005eab3af936ad0b50052e6637ae71c932c459fe5866fc6a5f056e80e5`. The single final run replaces preliminary probes; results were not merged. Worker stdout uses ASCII JSON for Windows locale compatibility; the retained report is UTF-8.

All generated Parquet files and profiling directories were removed. No CSV was generated and `build/` was not recreated. The [complete source/test/helper/workflow/dependency manifest](source-manifest.json) records the implementation freeze; exact-source four-platform delivery is recorded separately in verification.

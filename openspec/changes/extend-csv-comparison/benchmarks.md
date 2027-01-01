# Saved CSV comparison measurements

Final 5/20-million-row measurements are pending the implementation commit and frozen-runtime gate. This document will be replaced with the measured results and links to the retained raw JSON before the change is closed.

## Reproduction and scope

```sh
PYTHONPATH=src .venv/bin/python scripts/benchmark_comparison.py --cancel
```

The harness requires the four existing immutable `build/typed-sort` canonical inputs: 5/20 million rows, five-column narrow and six-column byte-wide with a 256-byte payload. It refuses to generate missing large sources. The separate 4,096-column fixture has only 32 rows; the tuple-collision fixture has eight rows. Disposable small pilots may generate at most 100,000 rows. Every generated CSV partner, small source, result and complete export is deleted after verification; canonical sources and manifests are preserved.

One renamed/reordered partner is generated per canonical input and reused for two genuinely different mappings. `(bucket, id)` has component cardinalities `(2, N)` and compares every non-key field. `(id, bucket)` has component cardinalities `(N, 2)` and explicitly ignores `integer` on both sides. Both complete composite keys are unique. A right-only note field is explicitly ignored in both cases. Number changes occur every 97th row, independent integer-only changes every 101st, date changes every 983rd, and removed/added records every 1,009th; deterministic edge records cover NULL, quoted empty and Unicode. These are saved snapshots without unsaved edits or historical edits.

Generation and complete independent input verification run in a separate preparation process and are excluded from operation timings. The independent reader checks every source and partner cell against the fixture formula, preserving NULL versus empty and multiline values. Another isolated verifier constructs its own SQLite diff oracle with componentwise key ordering and checks every actual result row and every exported field, beyond the loaded 200-row preview. The ignored-field variant exports UTF-16 TSV, single-quote quoting and no header; the all-field variant exports UTF-8 CSV with a header. Full SHA-256 checks protect both complete inputs, manifests, actual result and export.

## Resources and cancellation

Fresh sequential operation workers use the application settings, including the 512 MiB DuckDB setting and two DuckDB threads. Process-tree RSS and visible temporary files are sampled at a requested 20 ms interval. Reports retain the actual maximum sampling gap, per-phase samples and worker lifetime RSS HWM. Simultaneous process-tree samples are not sums of component HWMs. Logical and allocated disk bytes are reported separately and deduplicated by inode. All engine `TMPDIR`, `SQLITE_TMPDIR` and `POLARS_TEMP_DIR` scratch is routed beneath the sampled case directory. Immutable input/partner files are outside it and excluded; complete result, export, spills and harness metadata are included. Open-unlinked files and brief between-sample peaks remain unobservable. Full pipeline time includes evidence hashing/retention; compare and export stages are separately timed.

Cancellation observes unpaused real work: positive native DuckDB `query_progress()` or at least 64 KiB of actual COPY output, and 128 genuinely writer-consumed export records. Native progress reporting is enabled without terminal output only for the cancellation observer. Before requesting cancellation, the controller rechecks that the actual call is running and its Future is pending. The failed Future and traceback remain alive through scratch cleanup and a complete successful retry. Export cancellation must preserve the pre-existing destination and immutable prepared result, remove the actual `csv-comparison-export-*` temporary directory, and permit a complete retry.

The initial 100,000-row export pilot completed before an active-work witness was established. That trial was rejected and retained as a harness diagnostic, not counted as passed. The observer now starts after 128 actual records and uses a normal 1 ms Python thread timeslice without pausing the worker. Subsequent pilots passed real native-stage, native-join and export cancellation plus complete independent retry; final large evidence will use the committed frozen harness.

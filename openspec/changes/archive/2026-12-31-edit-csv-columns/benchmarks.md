# Column editing: reproducible performance measurements

Final measurements completed on 2026-12-30, from 21:14:14 to 21:18:39 UTC.
All five cases passed a complete output comparison, an independent SQLite
history comparison, and unchanged-source checksum checks. The machine was
macOS 27.2.1 on Apple Silicon, Python 3.12.13, DuckDB 1.5.6, and Polars 1.44.2.
The run began with 75.53 GiB of free disk space.

The complete observations, source checksums, output checksums, phase timings,
process inventory, and runtime/script SHA-256 values are in
[schema-results.json](schema-results.json). The measured source includes the
single-column NULL preservation fix and the headerless `skip=0` row-identity
fix. Its five runtime hashes and the benchmark script hash were checked again
after the run and matched the working tree.

The measured runner is retained in commit `ac3073f`. The closure changes only
its default result destination to `build/schema-bench/results.json`, so a new
run does not recreate an archived OpenSpec change. The measurement logic and
the five runtime files are unchanged; the reproduction command below selects
its result destination explicitly.

## Reproduction

Run from the repository root with the project's installed dependencies:

```bash
PYTHONPATH=src QT_QPA_PLATFORM=offscreen .venv/bin/python \
  scripts/benchmark_schema.py --cancel \
  --output build/schema-bench/repeated-results.json
```

The script reuses checksum-verified fixtures in `build/typed-sort`, or generates
them if absent, and creates a separate 4,096-column fixture. It refuses to start
a case without at least three source-file sizes plus 1 GiB of free disk. Each
operation runs in a fresh worker, followed by a separate verifier. Per-case
temporary files are removed after verification; the original CSVs remain intact.

The narrow fixtures contain five columns. The byte-wide fixtures contain six
columns, including a 256-byte payload. The separate width case contains 4,096
columns and 32 rows; it does not represent 20 million rows with thousands of
columns. Source sizes are 255,178,802 / 1,550,178,812 bytes at 5 million rows and
1,034,048,615 / 6,214,048,625 bytes at 20 million rows, for narrow / byte-wide
respectively. The 4,096-column source is 1,412,992 bytes.

## Workload and correctness

Each case starts with seven sparse patches: Unicode, NULL and empty-string cell
edits, one removed source row, and one inserted row. It duplicates a source
column, renames the original, adds an empty-string-default column, and removes a
different column. Subsequent original-column edits must leave the duplicate's
earlier effective values intact, including those of the inserted row. The final
snapshot has eleven sparse patches.

Duplication shares the immutable source-column binding and clones the relevant
patches. It does not scan or copy the physical CSV column. The combined
rename/add/delete phase creates three new schema revisions. Undo and Redo here
copy and compare the earlier/later snapshot descriptors; they do not measure
table refresh or GUI history latency. Unit tests separately Save the before,
after, Undo, and Redo states, including forced narrow and wide read paths.

Save receives an explicit filter, sort, and one-column projection. It must ignore
that view state and write the complete edited document in source order. The
independent verifier walks every source and output row, checks every output
field and its order, and checks the raw latest-generation SQLite patch records
for both history snapshots. It uses no application parser, query builder, or
value resolver. Its byte-level oracle is deliberately limited to these
deterministic fixtures' quoted single-line fields. NULL/quoted-empty values,
headerless files, delimiters, and deleted-to-single-column Save are also covered
by focused unit regressions.

Every output contains exactly the original row count: one removed row is
replaced by the inserted row. Every case passed the complete output and history
oracles. Source SHA-256 values remained unchanged.

## Metadata operations

Times are single observations in milliseconds. RSS is the worker's lifetime
high-water mark observed after the metadata and later-original-edit phases;
it includes Python/library startup and header inspection.

| Source | Rows | Duplicate (ms) | Rename + add + delete (ms) | RSS before Save (MiB) |
| --- | ---: | ---: | ---: | ---: |
| Narrow | 5,000,000 | 0.652 | 0.736 | 88.55 |
| Byte-wide | 5,000,000 | 0.684 | 0.819 | 88.72 |
| Narrow | 20,000,000 | 0.675 | 0.740 | 88.63 |
| Byte-wide | 20,000,000 | 0.726 | 0.822 | 88.59 |
| 4,096 columns | 32 | 6.108 | 12.479 | 130.50 |

The edit-store directory after the schema changes occupied 164,616 logical bytes
in each case. The large row count does not itself expand sparse schema history.
These observations concern seven initial patches and eleven final patches;
they do not establish the cost of duplicating a column with millions of edited
cells. Such duplication must copy the relevant disk patches and may take much
longer and consume proportionally more temporary disk.

## Complete physical Save

Schema Save streams the immutable physical source, projects the logical schema,
and overlays sparse edits in document order. It avoids collecting an expanded
full-payload query or sorting all payload columns by a synthetic row ID. A
regression test rejects that query path for schema Save.

| Source | Rows | Save (s) | Worker RSS HWM (MiB) | Sampled tree RSS (MiB) | Sampled scratch (MiB) | Exact output (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Narrow | 5,000,000 | 14.609 | 1,199.53 | 1,194.84 | 256.11 | 257.47 |
| Byte-wide | 5,000,000 | 30.139 | 360.88 | 360.88 | 1,490.24 | 1,492.48 |
| Narrow | 20,000,000 | 58.312 | 1,299.73 | 1,298.95 | 1,042.65 | 1,042.58 |
| Byte-wide | 20,000,000 | 121.155 | 360.83 | 360.83 | 5,982.77 | 5,982.62 |
| 4,096 columns | 32 | 0.095 | 152.63 | 152.64 | 0.20 | 1.31 |

The exact output sizes are 269,973,786, 1,564,973,538, 1,093,228,541,
6,273,228,293, and 1,373,279 bytes respectively. Atomic Save needs room for at
least that complete unpublished output in addition to the existing destination.
The sampled full working-directory allocated peaks, which also include the
published output, were 274.33, 1,504.65, 1,057.53, 5,985.89, and 1.50 MiB.

The larger narrow-case RSS is a real observation and remains an optimization
opportunity. These results establish neither a 512 MiB whole-process cap nor a
constant-memory bound for every CSV. The figures exclude an existing desktop
process, other tabs, and concurrent operations.

This is the backend Save to a distinct destination, using the unchanged source
as its immutable baseline. On the first desktop Save / Save As with history,
the UI also copies that original source to a retained history baseline before
calling this backend. Its copying time and additional source-sized disk space,
and later recovery-checkpoint backup costs, are excluded here. Existing
baselines are reused on subsequent Saves; the complete desktop operation can
therefore require more time and disk than this measured backend operation.

## Cancellation during real Save work

Each large case starts a second Save over an existing sentinel destination.
Cancellation is sent only after the unpublished `edited.csv` exceeds 1 MiB and
the operation is still running. All four cases raised cancellation, preserved
the existing destination bytes, and removed unpublished output and spill files.

| Source | Rows | Active output observed (bytes) | Start to cancellation (s) | Token to completion (ms) |
| --- | ---: | ---: | ---: | ---: |
| Narrow | 5,000,000 | 1,395,855 | 0.380 | 0.927 |
| Byte-wide | 5,000,000 | 2,283,925 | 0.131 | 0.993 |
| Narrow | 20,000,000 | 1,379,487 | 0.368 | 0.936 |
| Byte-wide | 20,000,000 | 2,409,475 | 0.129 | 0.700 |

This measures worker cancellation after real writes, not button-to-screen GUI
latency. The small 4,096-column case has no active-work cancellation measurement.

## Measurement limits

- Fixture generation, fixture checksums, the harness, and the independent
  verifier are outside operation timings and RSS/disk samples. Pre-run checksum
  reads may warm the filesystem cache. These are single runs, not cold-start
  distributions or cross-platform comparisons.
- Process-tree RSS and directory usage are sampled nominally every 20 ms; the
  largest recorded sampling gap was 42.45 ms. Simultaneous sampled RSS is a lower
  bound and may count shared pages more than once. Worker `ru_maxrss` supplies
  the separate lifetime high-water mark; no terminated-service HWM upper bound
  is claimed.
- Scratch includes unpublished output, edit-store generations/cache, spill, and
  sampled diagnostics, while excluding `saved.csv` after it becomes published.
  Sampling can miss fast allocations or the final atomic rename. The tiny
  4,096-column case illustrates this: its 0.20 MiB sampled scratch is below its
  1.31 MiB complete output. Treat the sampled peaks as lower bounds, never disk
  capacity limits. Exact output size is a minimum atomic temporary-space need.
- The run measures backend metadata, Save, and cancellation. It does not certify
  manual desktop interaction, accessibility, GUI responsiveness, dense edit
  histories, or 20-million-row files with 4,096 columns.

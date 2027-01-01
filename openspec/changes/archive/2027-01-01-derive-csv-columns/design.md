## Context

CSV document values are source-backed with stable row/column identities and sparse, immutable SQLite edit generations. Existing schema actions and transformations already support disk-backed history, whole-document Save and recovery. Materializing derived data can produce tens of millions of patches; candidate ownership and full-result verification matter more than a table-buffer preview.

## Goals / Non-Goals

Goals: split/combine/calculate new materialized columns over the complete effective document; bound in-memory preview and arithmetic; show complete row/error/NULL counts; publish one atomic disk-backed history step; preserve Save/recovery and cancel/close/stale-result cleanup.

Non-goals: live formula dependencies, filtered-only structural derivation, a general expression language, SQL execution, date/string functions beyond the explicit split/combine recipes, replacing the source until Save, or starting the remaining proposed v0.5 stages.

## Decisions

### Scope, identities and semantics

Preparation freezes the source/format/edit/schema revision and reads every effective source row plus inserted rows, excluding deleted rows. Current filters, sorting and visible-column projection do not restrict the operation. Inputs are resolved against the frozen schema; new identities are reserved monotonically on the originating edit store so abandoned candidates and Undo branches cannot reuse them. Existing bindings remain on their fields; new outputs are visible and have default presentation/type settings.

Split uses one source, a nonempty case-sensitive literal separator and one to sixteen distinct output names. It performs at most output-count minus one splits: the last output keeps the remaining text. Missing parts become NULL, explicit empty parts remain empty strings, and NULL produces NULL in every output. Combine joins two to sixteen ordered distinct sources with a literal separator; any NULL propagates to NULL, while empty strings remain values.

Calculate accepts `col("field")`, finite decimal literals, parentheses, unary plus/minus and `+ - * /`. Inputs are strict decimal text with optional exponent and no whitespace. A NULL reference propagates to NULL for that row. Empty/invalid numbers, division by zero and bounded-arithmetic/size errors are row errors and block Apply for the entire candidate. Addition/subtraction/multiplication are exact within the documented bounds; each division rounds to the chosen 0–12 decimal places using ties-to-even. Output is canonical decimal text without insignificant fractional zeros. Expressions are limited to 4,096 UTF-8 bytes, 128 AST nodes, depth 24 and sixteen referenced inputs; numeric coefficient/exponent magnitude is limited to 1,024. Each generated cell is limited to 1,048,576 UTF-8 bytes; each output name/literal separator is limited to 65,536 UTF-8 bytes, with tighter bounded desktop controls. Limits are tested; values are rejected rather than silently truncated.

### Owned disk candidate and publication

Preview scans the complete document and materializes output into a private clone of the edit store, copying existing history rather than modifying the live store. Only the first 100 preview rows are retained; displayed cell text is clipped at 1,024 characters with its complete length marked. Complete counters remain independent of preview size. Fresh-column JSON writes and SQLite-to-Parquet reads also use a 4 MiB conservative text budget in addition to row limits, allowing a single oversized existing cell; history streams do not bulk-prefetch large cells. Invalid candidates never become accepted history.

Apply validates that the source and document still match and transfers the already prepared batch without rescanning input. A background first-page/schema refresh must succeed before the new schema, values and one history entry become accepted. The GUI remaps only small snapshot descriptors for existing Undo/Redo/saved history into the cloned store. Failure/cancellation keeps the prior accepted document and closes unpublished storage. Accepted Undo/Redo switches snapshots rather than constructing one Python value object per edited cell. Whole-document Save and recovery use the existing disk snapshot protocol; recipes are not live session formulas. Reopening a saved long derived row retries only the native oversized-CSV-record diagnostic with scoped record/read buffers up to 64 MiB, preserving ordinary read options and source/cancellation checks.

### Background lifecycle

Preview and Apply use the shared heavy-operation queue and document range-job lifecycle. Stop, global cancel, close and shutdown cancel queued/active work and explicitly discard owned late results, including results retained by Futures. Changing recipe, edits, schema, view context, file revision or format invalidates the candidate. A different active tab cannot receive a late publication or focus change. The file stays unchanged until explicit Save.

## Risks / Trade-offs

Materialized output uses disk proportional to rows × derived columns and cloning costs scale with existing edit history. A 512 MiB DuckDB connection budget is not a total-process cap. Measurements distinguish narrow/byte-wide and thousands-column data, preview/materialization from acceptance/GUI refresh, process RSS from allocation limits, and sampled logical versus allocated disk. Existing history is included in representative cases; no arbitrary-file performance guarantee is made.

## Validation Strategy

Use independent full-result oracles for outputs and history, meaningful backend/Qt tests for whole-document scope, NULL/empty/Unicode/decimal errors, inserted/deleted/schema-edited data, stable identities, stale/queued/active cancellation and ownership, plus Undo/Redo, Save/export and recovery. Run full source checks and frozen smoke; verify Windows/Linux/macOS Intel/Apple Silicon exact-implementation-SHA CI before archive. Benchmark all three operations at 5/20 million narrow and byte-wide rows in fresh workers, with active cancellation/retry and explicit resource reporting.

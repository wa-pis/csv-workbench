# Extended search and replacement verification

## Status

Implementation, local checks and all fourteen large measurement/cancellation cases are complete on top of `9ccd862`. Exact-SHA four-platform CI and stage closure remain pending. No manual GUI acceptance or public release is claimed. The release automation remains active through v0.3.0.

## Acceptance contract

[Design](design.md) defines one `SearchSpec` for navigation, background highlighting and replacement. Literal case-insensitive search remains the default. Case sensitivity, Unicode whole-word boundaries, an explicit subset of visible columns and optional RE2 matching must agree across direct/cached/forced-wide CSV paths and displayed SQL values, including unloaded rows and unsaved edits. NULL does not match; empty strings may match zero-width expressions.

Regex compilation and matching belong to a Qt-free spawned service with external startup/compile/batch deadlines, cancellation polling and process reaping. Pattern, capture, cell, match, output and IPC bounds fail explicitly. The dependency is pinned to `google-re2==1.1.20251105` to retain binary-wheel coverage for Python 3.12 on all four supported platforms without raising the macOS minimum above 14.

Replacement validates capture references before scanning, freezes original target identity, previews at most 100 changed cells while counting the whole view, and publishes a complete disk-backed edit plan in one Undo operation. Cancellation, invalid input, timeout and stale work must leave accepted data and history unchanged. Save remains whole-document; export remains current-view.

## Verified coverage

- Focused backend and Qt regressions for shared semantics, scope/model indices, Unicode and offsets, NULL/empty, captures and zero-width advancement; direct/cached/forced-wide and SQL display paths.
- Active cancellation and injected startup/compile/batch deadlines; no owned processes or partial plans after errors, and successful retry.
- Background viewport/pinned highlighting without matching in model callbacks, stale-generation rejection, per-tab options and unchanged old session/recovery formats.
- Frozen target membership, unloaded/edited/inserted/deleted rows, one Undo/Redo, whole-document Save and view export.
- Sequential reproducible 5/20-million-row narrow/byte-wide workloads with complete independent oracles, input hashes, wall time, worker plus service RSS, sampled logical/allocated temporary disk and active cancellation. Component high-water marks must not be presented as a simultaneous total.
- Full tests, Ruff, lock, whitespace and strict OpenSpec validation; retain local native-Cocoa environment failures separately from CI.

Delivery still requires a pushed implementation SHA and successful Windows/Linux/macOS Intel/Apple Silicon standalone CI, including bundled RE2 service dispatch, source/frozen Cocoa, artifact metadata, versions and architectures before archive/apply.

Offscreen tests, automated native smoke tests and CI metadata do not constitute manual GUI or VoiceOver acceptance. Public release download/hash checks belong to the final v0.3.0 release stage.

## Focused regressions and packaging policy

The expanded focused UI/backend/neighbourhood run passed **207 tests in 14.21 s**. The new Qt suite contains 28 cases for options, scopes, unloaded dirty replacement/Undo, SQL display values, tiled pinned highlighting, cancellation and stale work. A final focused search/replacement/wide-consumer run passed **93 tests in 7.59 s**. These runs supplement the full suite below.

A read-only semantic audit found an overlapping-candidate discrepancy: whole-word `a a` in `xa a a` matched in literal mode but was missed in regex mode after rejecting the first candidate. The matcher now retries after rejected boundaries; regressions check flags, replacement and navigation in both modes. An additional regex-only 1 MiB replacement-template cap is validated before spawning or scanning, bounding the compile command as well as matching batches.

Inspection also found that the pinned RE2 version's macOS 15 wheel was selected by ordinary sync on a newer host. CI now explicitly selects the macOS 14 target for both architectures and retains it with `--no-sync`. A targeted local sync selected the macOS 14 ARM wheel; installed and frozen extension metadata both verified **arm64 / minos 14.0**. Build checks reject missing, incompatible or unverifiable extensions. The runner labels and native smoke assertions are unchanged; exact-SHA CI is still required.

## Final local integration gate

The final full run was **1634 passed, 1 failed in 66.68 s**. [Full output](local-pytest.txt) records the unchanged native Cocoa test failing before window creation with `Cannot create window: no screens available`, pasteboard errors and unavailable XPC services. No test was removed or weakened. Archived log copies normalize trailing whitespace; raw files remain under ignored `build/search/`. Ruff for `src tests scripts`, offline lock validation, whitespace and strict OpenSpec checks passed.

The [local standalone build log](local-build.txt) confirms bundle version 0.2.1, signature and installed/bundled RE2 architecture/deployment checks. Mandatory ordinary frozen smoke passed, exercising the actual spawned RE2 service, captures, Unicode, active cancellation and reaping. The following native frozen check failed at application creation with pasteboard/XPC errors and SIGABRT; no distributable archive was published by this local failed build. Both macOS CI jobs must pass the native checks.

Read-only review identified ambiguous explicitly scoped SQL duplicate headers, cancellation controls for highlight-only work, and obsolete Find errors overwriting current status. These are corrected and covered by regressions in the final run. Default all-visible search continues to support duplicate SQL headers. Default positional replacement calls also reuse one operation-level matcher and token across bounded batches; cancellation tests interrupt after real batch work and verify both narrow and forced-wide cleanup.

## Complete resource measurements

All eight ordinary workloads and six active-service-request/history cancellations on 5/20-million-row narrow/byte-wide files passed. See [the complete report](benchmarks.md), [machine-readable evidence](benchmark-results.json) and [reproduction script](../../../scripts/benchmark_search.py). Every actual prepared row/raw value/source identity/order, complete change plan, preview and navigation probe was independently checked. Both history workloads at both sizes passed complete before/after SQLite checks and one-batch Undo/Redo snapshot verification. All input and runtime/script hashes stayed unchanged.

The two 20-million-row wide pipelines measured **189.148 s** for capture replacement/history and **142.286 s** for scoped regex. Sampled simultaneous worker/descendant RSS was **934.4 / 947.2 MiB**, with sampled allocated scratch **7134.0 / 7178.9 MiB**. This is a compressible six-column byte-wide profile, not thousands-of-columns coverage. Independent verification was performed separately and excluded from operation timing/RSS. Worker high-water marks and sampled aggregate RSS are reported separately; unavailable child HWMs are not invented.

Observed cancellation latency ranged from **0.324 to 192.242 ms**. All six cases preserved original snapshots, cleaned scratch, reaped owned service processes and successfully retried navigation/search. Cancellation evidence identifies an active service request, rather than a precise native-engine instruction. Linux all-task child discovery is implemented but was not measured locally. Full methodology, sampling gaps, source/code provenance and limits are retained in the report.

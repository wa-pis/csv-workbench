## 1. Shared semantics and bounded execution

- [x] 1.1 Settle and document one supported engine/dialect, Unicode/word boundaries, selected-column defaults, capture syntax and zero-width behavior.
- [x] 1.2 Implement immutable validated search metadata and a shared matcher with bounded compilation, matching, cancellation and explicit limit errors.
- [x] 1.3 Integrate direct/cached/wide and SQL-result navigation, keeping default literal behavior and stable view positions.
- [x] 1.4 Add independent semantic/backend regressions for precision of offsets, Unicode, NULL/empty, invalid patterns/captures, boundaries and active timeout/cancellation.

## 2. Replacement and history

- [x] 2.1 Apply the shared contract to bounded preview/counts, first/all replacement and capture expansion across the entire effective view.
- [x] 2.2 Retain frozen targets, atomic disk-backed preparation, one Undo/Redo, cleanup and source-order Save; reject stale results and partial application.
- [x] 2.3 Test unloaded/hidden/pinned/sorted/edited/structural rows, membership-changing replacements, Save/export and failure/cancellation/retry.

## 3. Controls and highlighting

- [x] 3.1 Add per-document Find/Replace options and selected visible columns without changing older session/recovery query semantics.
- [x] 3.2 Calculate bounded highlights in background work; never execute user regex in model data callbacks. Reject stale caches on options/view/edit/scroll changes.
- [x] 3.3 Add Qt integration regressions for controls, navigation, tabs, busy/cancel states, stale results, preview and one-step history.

## 4. Measurements and delivery

- [x] 4.1 Add reproducible 5/20-million-row narrow/wide measurements with independent complete oracles, edits, literal/regex/word workloads, actual cancellation, time, process RSS and sampled temporary disk.
- [x] 4.2 Update English guide, benchmark index, roadmap and verification with actual coverage and limits.
- [x] 4.3 Run focused/full tests, Ruff, lock, whitespace and strict OpenSpec checks; retain local environment failures separately.
- [x] 4.4 Commit/push implementation and reports; verify exact-SHA four-platform standalone CI, source/frozen Cocoa and dependency packaging.
- [x] 4.5 Record artifacts/evidence, apply/archive specification, update roadmap and push closure before the next stage.

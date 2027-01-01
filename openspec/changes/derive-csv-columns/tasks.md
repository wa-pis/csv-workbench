## 1. Whole-document derivation

- [x] 1.1 Define validated split/combine/exact-decimal recipes, NULL/empty/error semantics and bounded previews.
- [x] 1.2 Materialize complete effective-document output into owned disk candidates with stable identities, revision validation, cancellation and cleanup.
- [x] 1.3 Add meaningful backend regressions for complete results, invalid arithmetic/size boundaries, row/schema edits, identities, Save/export/recovery and disk snapshot Undo/Redo.

## 2. Desktop and history

- [x] 2.1 Add modeless Edit/header actions, ordered input/output controls and explicit whole-document preview/error counts.
- [x] 2.2 Integrate the shared queue, cancel/close/shutdown/stale guards and schema-aware atomic first-page publication with one Undo/Redo entry.
- [x] 2.3 Add Qt/history/persistence/lifecycle regressions and mandatory source/frozen smoke.

## 3. Measurement and delivery

- [ ] 3.1 Measure split/combine/calculate on 5/20-million-row narrow and byte-wide CSVs with existing history, independent full-result oracles, time/RAM/disk, thousands-column and active cancellation/retry evidence.
- [ ] 3.2 Update English usage/benchmark/roadmap/verification documents; run tests, smoke, Ruff, lock, whitespace and strict OpenSpec validation.
- [ ] 3.3 Commit and push main; verify exact implementation-SHA standalone/source/native CI for Windows, Linux, macOS Intel and Apple Silicon.
- [ ] 3.4 Apply/archive accepted requirements after gates pass; commit/push closure and report results.

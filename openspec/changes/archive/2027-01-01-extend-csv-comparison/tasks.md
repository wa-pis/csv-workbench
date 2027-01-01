## 1. Saved comparison semantics and backend

- [x] 1.1 Define validated explicit key/value/ignored mappings, raw equality and composite uniqueness semantics; retain legacy single-key behavior.
- [x] 1.2 Implement complete bounded disk-backed comparison with source guards, cancellation, wide/memory fallback and owned storage cleanup.
- [x] 1.3 Add atomic complete diff export, independent output formats, source/alias protection and cancellation/error preservation.
- [x] 1.4 Add meaningful backend regressions for mappings, keys, formats, NULL/empty/Unicode, complete export, routes, cleanup and cancellation.

## 2. Desktop integration

- [x] 2.1 Add asynchronous schema discovery and explicit mapping configuration for saved snapshots.
- [x] 2.2 Show counts and changed cells in bounded pages, navigate all differences and export the complete result in a cancellable worker.
- [x] 2.3 Verify lifecycle, inactive contexts, late results, source staleness and worker/storage ownership with Qt tests and source/frozen smoke.

## 3. Resource evidence and delivery

- [x] 3.1 Measure time, process-tree RSS and observed temporary disk on 5/20M narrow/byte-wide composite-key cases and separate thousands-column input; independently verify full results/exports and active cancellation/retry.
- [x] 3.2 Clean generated CSV partners/outputs after verification; retain reusable canonical fixtures and reports. Update English guides, roadmap and verification evidence; run required checks.
- [x] 3.3 Commit and push implementation; verify exact-source standalone/source/native CI for Windows, Linux, macOS Intel and Apple Silicon.
- [x] 3.4 Apply/archive accepted requirements after gates pass, commit/push closure and report results.

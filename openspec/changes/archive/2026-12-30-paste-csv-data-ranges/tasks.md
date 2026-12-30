## 1. Clipboard contract and whole-view backend

- [x] 1.1 Implement bounded full CSV/TSV parsing, format suggestions and versioned lossless internal MIME with explicit NULL/empty semantics.
- [x] 1.2 Prepare immutable stable-ID paste plans over the whole effective view and explicit visual columns; clean owned/retain borrowed results.
- [x] 1.3 Add confirmed sparse appends, safe monotonic IDs and atomic disk-backed preparation with cancellation/source/snapshot checks.
- [x] 1.4 Add independent backend/parser tests for unloaded/filtered/sorted/edited/structural/NULL/Unicode, limits, failures, cleanup and one Undo/Save/export.

- [x] 1.5 Fix the measured structural edited-view typed-sort memory failure and equivalent Save/edited-export path within the existing 512 MiB budget; preserve full semantics, atomic outputs and add bounded-path regressions.

## 2. Desktop integration

- [x] 2.1 Add format/target preview, full counts and explicit append control; keep detection reviewable and support empty views.
- [x] 2.2 Integrate background preview/apply, global cancellation, stale/layout/source guards and one-batch history/allocator publication.
- [x] 2.3 Preserve typed internal copy MIME and interoperable text without changing JSON/Markdown semantics; verify pinned/reordered/hidden mapping.
- [x] 2.4 Add Qt tests for controls, real workers, unloaded targets, append approval, Undo/Redo, cancellation/late work and refresh failure safety.

## 3. Measurement and delivery

- [x] 3.1 Measure 5/20-million-row narrow/byte-wide preparation and paste with bounded clipboards, full independent oracles, time/RSS/temp disk and active cancellations.
- [x] 3.2 Update English guide, benchmark index, verification and roadmap with actual results and limitations.
- [x] 3.3 Run focused/full tests, required checks and strict OpenSpec; keep local environment failures separate.
- [x] 3.4 Commit/push implementation and measurements; verify exact-SHA standalone CI/artifacts on Windows, Linux and both Macs with source/frozen Cocoa.
- [x] 3.5 Record final evidence, apply/archive OpenSpec and push closure before starting column profiles.

## 1. Full-view chart preparation

- [x] 1.1 Define validated immutable settings/results and grouping, aggregate, exclusion and precision semantics.
- [x] 1.2 Implement bounded full-view bar/line and histogram preparation with edits, spill/wide paths and cancellation/cleanup.
- [x] 1.3 Add unit regressions for filtered/hidden/unloaded/edited/schema data, typed edge cases, cardinality, cancellation and source changes.

## 2. Desktop and persistence

- [x] 2.1 Add a modeless chart/table split, bounded QPainter rendering and atomic PNG export.
- [x] 2.2 Integrate shared background queue, actions, cancellation, stale guards and tab/shutdown lifecycle.
- [x] 2.3 Persist settings and identity-safe schema/session/recovery/reload bindings with legacy defaults.
- [x] 2.4 Add meaningful Qt/persistence tests and source/frozen packaging smoke.

## 3. Verification and delivery

- [x] 3.1 Measure time, process RAM and temporary disk at 5/20 million narrow/byte-wide rows with complete independent oracles, plus thousands-column and active cancellation checks.
- [x] 3.2 Update English guides, roadmap and verification/benchmark reports; run full tests, smoke, Ruff, whitespace and strict OpenSpec checks.
- [ ] 3.3 Commit and push main; verify exact implementation-SHA four-platform CI and original standalone artifacts.
- [ ] 3.4 Apply/archive accepted requirements and push closure after required gates pass.

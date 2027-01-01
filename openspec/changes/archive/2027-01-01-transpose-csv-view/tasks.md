## 1. Complete effective-view backend

- [x] 1.1 Define and implement owned prepared-view/window contracts, exact counts, effective edits and narrow/wide projected reads.
- [x] 1.2 Enforce record/field/text bounds, source guards, cancellation and safe disposal with active/failed workers.
- [x] 1.3 Add backend tests for complete values, mappings/order, row/schema edits, bounds, truncation, large positions and resource ownership.

## 2. Desktop navigation and lifecycle

- [x] 2.1 Preserve Transpose Selection and add the modeless Transpose View command with a bounded read-only model and status.
- [x] 2.2 Implement both-axis keyboard/direct navigation, unloaded Go to Row, revision refresh and unchanged ordinary-table state.
- [x] 2.3 Add Qt regressions for navigation, field order, cancellation, stale/late results, close/reader ownership and bounded Accessibility.

## 3. Verification and delivery

- [x] 3.1 Verify bounded navigation on large logical results without repeated CSV scans; add source/frozen smoke and retain exact evidence.
- [x] 3.2 Update English guides/roadmap, clean generated CSVs and run full tests, Ruff, offline lock and strict OpenSpec checks.
- [x] 3.3 Commit/push implementation and verify exact-source standalone/source/native CI for Windows, Linux, macOS Intel and Apple Silicon.
- [x] 3.4 Apply/archive accepted requirements after gates pass, commit/push closure and report results.

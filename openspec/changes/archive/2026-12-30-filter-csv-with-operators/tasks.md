## 1. Predicates and integration

- [x] 1.1 Add validated immutable operator conditions to query identity and required-column projection.
- [x] 1.2 Implement parameterized SQL and equivalent wide predicates with exact numeric/date comparisons and explicit NULL/empty semantics.
- [x] 1.3 Integrate AND/OR, legacy/value rules and current-view consumers; retain whole-document Save and raw values.
- [x] 1.4 Add backend/consumer regressions for boundaries, precision, Unicode, hidden/unloaded/edited/structural rows and cancellation/cleanup.

## 2. Controls and durability

- [x] 2.1 Add header-menu and Selection controls with appropriate operands, validation, clear/reset and background loading.
- [x] 2.2 Persist conditions in sessions/workspaces/recovery; support legacy documents and reject incompatible reloads or corrupt metadata safely.
- [x] 2.3 Add Qt/persistence regressions for invalid input, tabs/pins, cancellation and retry with edits retained.

## 3. Measurements and guides

- [x] 3.1 Add reproducible isolated-process benchmarks and full independent result/source checks.
- [x] 3.2 Measure 5/20-million-row narrow/wide operations with edits, AND/OR, high/low cardinality, sorting/frequencies/export and active cancellation; record time, process RSS and sampled temporary disk.
- [x] 3.3 Update English guide, benchmark index, roadmap and evidence with methods and limitations.

## 4. Delivery

- [x] 4.1 Run focused/full tests, Ruff, lock, whitespace and strict OpenSpec checks; document local environment failures separately.
- [x] 4.2 Commit and push implementation, tests, specifications and measurements to main.
- [x] 4.3 Verify exact-SHA standalone CI/artifacts on all four platforms, including both source/frozen Cocoa checks; record evidence, apply/archive the specification, update roadmap and push closure.

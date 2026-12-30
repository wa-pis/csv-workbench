## 1. Stable schema foundation

- [x] 1.1 Define proposal/design/requirements and explicit dependency/headerless policies.
- [x] 1.2 Implement stable identities, schema revisions and positional disk patch facade.
- [x] 1.3 Implement transactional add/rename/duplicate/delete and unit tests.
- [x] 1.4 Integrate effective schemas in narrow/wide operations and consumers.

## 2. Desktop and persistence

- [x] 2.1 Add Edit/header actions, naming/dependency preview and atomic background publication.
- [x] 2.2 Integrate mixed schema/cell Undo/Redo and whole-document Save / Save As.
- [x] 2.3 Persist current/saved/history schemas in recovery; validate sessions and older formats.
- [x] 2.4 Add backend/Qt tests for dependencies, identities, cancellation, stale/error paths and persistence.

## 3. Verification and delivery

- [x] 3.1 Measure time, peak RSS and temporary disk on 5/20 million rows and a thousands-column fixture with full-result oracles.
- [x] 3.2 Update English guides/roadmap/report; run relevant/full tests, source smoke, Ruff and strict OpenSpec.
- [x] 3.3 Commit and push main; verify exact implementation-SHA four-platform CI.
- [x] 3.4 Record CI artifacts, apply/archive requirements and push closure.

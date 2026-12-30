## 1. Specification and metadata dialog

- [x] 1.1 Define English proposal, design and requirements before implementation.
- [x] 1.2 Implement a virtual searchable metadata table with visibility, validation/sort type and pin state.
- [x] 1.3 Add staged filtered keyboard ordering, bulk show/hide, last-visible protection, Show and Go and Cancel.
- [x] 1.4 Add unit/Qt tests including Unicode, hidden pins, empty matches and thousands of fields without data scans.

## 2. Shared layout and navigation

- [x] 2.1 Share header/manager layout helpers and reject unavailable or stale dialog contexts.
- [x] 2.2 Preserve current result position/column and edits across asynchronous layout refresh, with bounded target paging, cancellation and errors.
- [x] 2.3 Add integration tests for ordinary/pinned/hidden navigation, filtered/sorted edits, tabs, session/recovery and Save schema.

## 3. Documentation and delivery

- [x] 3.1 Update English guides, roadmap and verification evidence.
- [x] 3.2 Run relevant/full tests, source smoke, Ruff and strict OpenSpec; record environment limitations separately.
- [x] 3.3 Commit and push main; verify exact implementation-SHA standalone CI on all four platforms.
- [x] 3.4 Record CI evidence, apply/archive accepted requirements and push closure.

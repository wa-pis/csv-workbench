## Why

The five v0.4 desktop feature stages are closed in OpenSpec and pushed through `bb2bcca`. The user authorized a public GitHub v0.4.0 release with standalone Windows, Linux, macOS Intel and Apple Silicon packages, CI and download verification, and updated README/roadmap. At candidate preparation, public downloads remained v0.3.0.

## What Changes

- Set consistent 0.4.0 project/runtime/lock versions and write English release notes for Find Action, the extended column manager, document-column editing, cell display formats and charts.
- Freeze one full candidate SHA and verify its required four-platform tests/build/frozen/native checks.
- Download and verify complete original Actions artifacts, inspect package architectures and embedded versions/signatures, and extract the inner user archives unchanged under v0.4.0 names.
- Create an exact-candidate tag and draft, attach four verified archives and SHA256SUMS, verify the draft and publish the latest stable release.
- Freshly download all five public assets without authentication and verify complete bytes/checksums and package identity before switching current documentation and closing this stage.

## Capabilities

### Added Capabilities

None.

### Modified Capabilities

- `desktop-distribution`: exact v0.4.0 candidate, package provenance and independently verified public publication.

## Impact

Version metadata, [release notes](../../../../docs/releases/v0.4.0.md), delivery evidence/tooling, current README/guides/roadmap, a GitHub tag/release and four standalone packages. Accepted runtime features and their resource measurements are retained rather than repeated for a version-only release. No TUI, new manual GUI/VoiceOver acceptance or later backlog is included. A discovered runtime defect requires a regression, new candidate SHA and fresh required CI before publication.

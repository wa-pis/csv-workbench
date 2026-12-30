## Why

The six approved v0.3 desktop data-tool stages are implemented, measured, closed in OpenSpec and pushed through `dc43a18969c72095d5e2dd6e5643ce7e9d2a4d5c`. The user authorized a public v0.3.0 release with four standalone packages. At proposal time the public release was v0.2.1; release delivery requires one new versioned candidate and verified bytes.

## What Changes

- Set a consistent 0.3.0 project/runtime/lock version and write English release notes covering typed sorting, richer filters/find/replace, reviewed paste, column profiles and cell transformations.
- Freeze one full candidate SHA, pass its complete four-platform source/frozen/native CI gates and verify package provenance, architectures, embedded versions and macOS signatures.
- Extract the four user archives from complete verified Actions containers without rebuilding/repacking, name them for v0.3.0 and calculate SHA256SUMS.
- Prepare an exact-tag draft with five attachments, verify it, publish and independently download all five assets through public URLs without authentication.
- Update English download documentation and roadmap, archive final evidence, push closure and stop the finite release automation.

## Capabilities

### Added Capabilities

None.

### Modified Capabilities

- `desktop-distribution`: explicit v0.3.0 candidate, artifact integrity and verified public publication requirements.

## Impact

Version metadata, [release notes](../../../../docs/releases/v0.3.0.md), release tooling/pins, README/roadmap/user documentation, GitHub tag/release and four standalone packages. Runtime feature work and 5/20-million-row measurements are already complete and are not repeated for a version-only change. No TUI, later backlog, VoiceOver or new manual acceptance is claimed. A discovered real candidate defect requires a regression, a new SHA and fresh required CI before publication.

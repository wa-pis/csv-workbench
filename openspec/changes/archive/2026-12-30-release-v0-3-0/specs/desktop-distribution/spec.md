## ADDED Requirements

### Requirement: Exact v0.3.0 release candidate
The public v0.3.0 desktop release SHALL use a consistent 0.3.0 project/runtime/lock version and a tag on one full candidate commit from main. This exact SHA SHALL pass Windows x64, Linux x64, macOS Intel and Apple Silicon source pytest, standalone/frozen smoke and required macOS source/frozen Cocoa checks, architecture/minimum-OS, version and signature gates. All six approved feature stages SHALL be closed with their actual resource and correctness evidence before candidate preparation.

#### Scenario: Verify the candidate on all platforms
- **WHEN** a v0.3.0 candidate is selected after the six feature stages
- **THEN** its exact full SHA has a successful required four-platform matrix and consistent embedded/package version evidence
- **AND** previous-commit success or a differently versioned artifact does not substitute for that candidate

#### Scenario: Candidate or public tag conflicts
- **WHEN** required checks fail, candidate source/dependency/version changes or an existing public tag points elsewhere
- **THEN** publication waits for a newly verified candidate or explicit conflict resolution without silently moving the public tag

### Requirement: Verified v0.3.0 user archives
The four v0.3.0 user archives SHALL originate from complete verified exact-candidate Actions artifacts without local rebuilding or repackaging. Provenance SHALL retain run/head SHA, artifact identity/name/size/expiry, complete outer digest, exact inner-to-final mapping, user-archive size/hash, actual executable architecture and embedded 0.3.0 version/dependencies. Both macOS bundles SHALL retain matching version fields and valid deep/strict signatures. SHA256SUMS SHALL contain exactly the four final user-archive hashes, independently of outer-container digests.

#### Scenario: Preserve verified package bytes
- **WHEN** complete candidate artifacts are prepared for release
- **THEN** original inner archives are extracted and renamed unchanged, architecture/version/signature checks pass and the four final hashes populate SHA256SUMS

#### Scenario: Reject unverified or interrupted packages
- **WHEN** an artifact is expired, incomplete, mismatched or has an unverified version/architecture
- **THEN** it is excluded from verified publication until complete corrected bytes and provenance pass the same checks

### Requirement: Independently verified v0.3.0 publication
GitHub v0.3.0 SHALL first be a verified exact-tag/target draft containing reviewed English notes, four user archives and SHA256SUMS, with exactly five expected uploaded asset names/sizes/digests. Publication SHALL be separate from upload and completion SHALL require fresh unauthenticated downloads of all five assets with complete-byte/range validation, matching hashes/sums, architecture/version and final tag/release/latest identity. Documentation and OpenSpec SHALL record only actual results; automated checks SHALL NOT imply new manual GUI, VoiceOver or notarization acceptance. The finite release automation SHALL stop only after final verified publication and closure push.

#### Scenario: Publish the verified draft
- **WHEN** the exact candidate CI, tag/target, reviewed notes and five attachments pass final verification
- **THEN** the draft may be published as the latest stable non-prerelease release under the user's authorization

#### Scenario: Confirm fresh public downloads
- **WHEN** the release is public
- **THEN** all five assets are freshly downloaded without authentication, complete bytes and expected version/architecture/hashes/sums match, and final tag/release/asset identity is rechecked before documentation closure and automation shutdown

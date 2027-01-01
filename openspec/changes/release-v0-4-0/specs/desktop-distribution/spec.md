## ADDED Requirements

### Requirement: Exact v0.4.0 release candidate
The public v0.4.0 desktop release SHALL use consistent 0.4.0 project/runtime/lock versions and a tag at one full candidate commit from main. All five approved v0.4 feature stages SHALL be closed before candidate preparation. The candidate's exact SHA SHALL pass required Windows x64, Linux x64, macOS Intel and Apple Silicon source pytest, standalone/frozen smoke and artifact upload, including required source/frozen Cocoa, RE2 architecture/minimum-OS, version and signature checks on both Macs.

#### Scenario: Accept the versioned candidate
- **WHEN** a v0.4.0 candidate is selected after the five feature closures
- **THEN** its full SHA has successful required four-platform CI and consistent embedded/package version evidence
- **AND** success for a previous commit or differently versioned artifact does not substitute

#### Scenario: Required failure or candidate change
- **WHEN** required checks fail, candidate source/dependency/version changes or an existing public v0.4.0 tag points elsewhere
- **THEN** publication waits for a verified candidate or explicit conflict resolution without silently moving the public tag

### Requirement: Verified v0.4.0 standalone archives
The four v0.4.0 user archives SHALL originate from complete verified exact-candidate Actions artifacts without rebuilding or repackaging. Provenance SHALL retain run/head SHA, artifact identity/name/size/expiry, complete outer digest, exact inner-to-final mapping, user-archive size/hash, actual executable architecture and embedded 0.4.0 version/dependency metadata. Both macOS bundles SHALL retain matching plist versions and valid deep/strict signatures. SHA256SUMS SHALL contain exactly the four final user-archive hashes, separately from wrapper digests.

#### Scenario: Preserve verified original bytes
- **WHEN** candidate artifacts are prepared for publication
- **THEN** complete wrappers and exact inner paths pass verification, original user archives are extracted and renamed unchanged, and architecture/version/signature checks pass before calculating SHA256SUMS

#### Scenario: Reject incomplete or mismatched packages
- **WHEN** a package is expired, incomplete, mismatched or has unverified architecture/version
- **THEN** it is excluded from verified publication until corrected complete bytes and provenance pass the same checks

### Requirement: Independently verified v0.4.0 publication
GitHub v0.4.0 SHALL first be an exact-tag/target draft containing reviewed English notes, four verified archives and SHA256SUMS, with exactly five expected uploaded names/states/sizes/server digests. Publication SHALL be separate from upload. Completion SHALL require fresh unauthenticated downloads of all five public assets with complete-byte/range validation, matching hashes/sums, architecture/version and final tag/release/latest identity. Current README/guides/roadmap SHALL switch to v0.4.0 only after successful public verification. Actual results and limitations SHALL be retained without implying manual GUI, VoiceOver, notarization or macOS 14 execution acceptance.

#### Scenario: Publish the verified draft
- **WHEN** exact-candidate CI, tag/target, reviewed notes and all five attachments pass final checks
- **THEN** the draft may be published as the latest stable non-prerelease under the user's authorization

#### Scenario: Verify downloads before closure
- **WHEN** v0.4.0 becomes public
- **THEN** all five assets are freshly downloaded without authentication and complete bytes, architecture/version, hashes and published sums match the reviewed packages
- **AND** final tag/release/asset identity is rechecked before documentation closure and a verified closure push
- **AND** any finite release automation stops after that push, without starting unselected backlog

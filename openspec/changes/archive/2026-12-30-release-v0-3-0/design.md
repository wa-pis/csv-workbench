# Exact v0.3.0 desktop release

## Candidate and immutable source

Create this English OpenSpec change before release implementation. Start from the pushed six-stage closure. Change only canonical project/runtime/lock version values to 0.3.0 and release documentation for the candidate; the supported macOS spec already derives both plist versions from `csv_workbench.__version__`. Retain dependency locks, architecture selection, all tests/timeouts and source/frozen native checks. Do not overwrite the local macOS 14-compatible dependency environment.

Commit/push the candidate and retain its full SHA. Check for a conflicting tag/release; never silently move an existing public tag. Select an explicit successful Desktop builds run with that exact head SHA, not an arbitrary latest run. Verify all four source pytest/build/frozen/upload gates and both macOS source/frozen Cocoa, real busy-worker cancellation, wide-fixture/table cleanup, RE2 architecture/minimum OS, both version fields and deep/strict signature checks. A source/dependency/version change requires a new candidate and four-platform matrix. Capacity-only unexecuted job cancellations may retry failed jobs after live attempt/annotation verification while preserving successful jobs.

## Package identity and inspection

Download each complete outer Actions artifact ZIP with verified run/head SHA, artifact ID/name/size/expiry and API/upload digest. Enforce exact expected inner member paths, safe extraction and the single user-archive contract. Verify complete outer SHA-256, then extract the original inner bytes unchanged and only rename:

- Windows X64 → `csv-workbench-v0.3.0-windows-x64.zip`.
- Linux X64 → `csv-workbench-v0.3.0-linux-x64.tar.gz`.
- macOS X64 → `csv-workbench-v0.3.0-macos-x64.zip`.
- macOS ARM64 → `csv-workbench-v0.3.0-macos-arm64.zip`.

Inspect actual executable headers (PE AMD64, ELF64 x86_64, Mach-O x86_64/arm64), embedded runtime version 0.3.0 and packaged dependencies; inspect both macOS plist versions and strict/deep signatures without rewriting signed bundles. Static inspection is not launching the application. Calculate user-archive hashes independently of outer wrapper hashes. SHA256SUMS contains exactly the four final names/hashes; retain its own byte hash separately.

## Tag, draft and upload safeguards

Create/verify the exact v0.3.0 tag at the candidate SHA and a non-prerelease draft with reviewed notes and exact target. At the start of this change, the uploader/workflow pinned v0.2.1 identities; dispatching those unchanged pins was prohibited. After actual candidate/artifact/package/draft identities are known, safely update explicit independent pins and the manifest, preserving source/tag/CI checks, credential-isolated HTTPS wrapper downloads, exact extraction, byte/hash checks, no overwrite/repack, immediate pre-write draft rechecks and exact five server-side digest checks. Tooling/helper main commits may follow the candidate; released bytes must remain solely from the selected candidate CI. Never guess IDs/hashes, fall back to old constants or choose a latest run implicitly.

Upload only to the verified draft; publication is a separate action. If interrupted uploads leave starter assets, retain the evidence, identify only the incomplete intended attachment IDs and repair them without deleting good uploaded assets or weakening verification. Verify five names/states/sizes/digests, notes, tag/target SHA and current CI before publishing.

## Public completion and documentation

Publish a public latest stable non-prerelease release. Download all five public assets again without authentication into a fresh location. Require complete HTTP 200 bodies or independently validated full Content-Range reconstruction for 206 responses; verify complete sizes/hashes, actual archive architecture/version and published sums matching prepared bytes. Recheck release identity, exact tag SHA, five asset identities and latest/non-draft/non-prerelease status afterward. Publication alone is not completion.

Only then update current README/TROUBLESHOOTING downloads, development-versus-public guide wording and roadmap, retain exact evidence and release log, validate/archive OpenSpec and push the final closure. Delete the finite automation only after successful public verification and final remote push. Preserve actual local Cocoa environment failures and stage resource limits; do not claim new manual GUI, operating-system clipboard, VoiceOver or notarization acceptance.

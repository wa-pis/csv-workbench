# Exact v0.4.0 desktop release

## Candidate

Start from the pushed closure of all five approved feature stages. Set project, runtime and lock versions to 0.4.0 without changing dependency selections, build controls, tests or required timeouts. Both macOS plist versions already derive from the runtime version. Preserve the local macOS 14-compatible environment rather than resynchronizing it with a different platform selection.

Commit/push the candidate and retain its full SHA. Verify that no conflicting public v0.4.0 tag/release exists; never silently move a public tag. Select an explicit Desktop builds run with that exact head SHA. Require successful source pytest, standalone/frozen smoke and artifact upload on Windows x64, Linux x64, macOS Intel and Apple Silicon. Both Macs must retain required source/frozen Cocoa checks, RE2 architecture/minimum-OS checks, matching plist versions and deep/strict signatures. Previous feature CI does not substitute for versioned-candidate CI. Any source, dependency or version change requires a new candidate and four-platform matrix.

## Original packages

Download complete Actions artifact wrappers. Check the original run/head SHA, artifact IDs/names, size, expiry and SHA-256 digest; verify the exact inner archive path and preserve those original bytes. Rename only:

- Windows X64 → `csv-workbench-v0.4.0-windows-x64.zip`.
- Linux X64 → `csv-workbench-v0.4.0-linux-x64.tar.gz`.
- macOS X64 → `csv-workbench-v0.4.0-macos-x64.zip`.
- macOS ARM64 → `csv-workbench-v0.4.0-macos-arm64.zip`.

Inspect actual executable headers, embedded application version 0.4.0 and packaged dependency metadata. Inspect both macOS plist fields and deep/strict signatures without rewriting signed bundles. Static package inspection is distinct from launching a package. Calculate the four user-archive hashes separately from outer wrapper hashes. SHA256SUMS must contain exactly the four final names and hashes; retain its own hash separately.

## Draft and publication

Create or verify an exact-candidate v0.4.0 tag and non-prerelease draft with English release notes. Upload only reviewed original archives and SHA256SUMS to that draft, retaining original CI and package provenance. Do not dispatch the existing v0.3.0-pinned uploader for v0.4.0. Any adapted delivery helper must use actual observed v0.4.0 identities/hashes and preserve source/tag/CI verification, isolated HTTPS downloads, no-overwrite checks, immediate pre-write identity checks and all five final server-side digests. Never substitute arbitrary latest-run artifacts.

Recheck the draft's notes, tag/target SHA, exact five uploaded names/states/sizes/digests and successful source CI before the separate publication action. An interrupted or mismatched asset is a failed check, not permission to overwrite an unrelated release attachment.

## Public verification and closure

Publish as the latest stable release under the user's request. Freshly download four archives and SHA256SUMS from their public URLs without authentication into a new directory. Require full HTTP 200 bodies or validated contiguous Content-Range reconstruction for HTTP 206; complete sizes, hashes, published sums, architecture and embedded versions must match the reviewed original packages. Recheck exact tag/release/asset identities and latest/non-draft/non-prerelease status.

Only after those checks pass, update current README/download links, guide availability wording and roadmap. Record actual CI, artifact, upload and public-download evidence and retained limitations, validate/archive OpenSpec, commit/push closure and verify the remote. Do not imply manual GUI, VoiceOver, Apple notarization or macOS 14 execution acceptance. If a finite release automation is used, stop it after the verified closure push; otherwise record that no automation was started. Do not begin unselected later backlog.

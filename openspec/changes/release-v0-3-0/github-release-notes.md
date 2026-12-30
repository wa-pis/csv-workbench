# CSV Workbench v0.3.0

This desktop release adds tools for querying, cleaning and understanding large local CSV/TSV files. Operations use the complete current view, including unloaded rows and effective unsaved edits. Save writes the whole document; Export View writes the current selection.

## New data tools

- **Typed sorting.** Choose text, integer, number, date or boolean ordering for each sort key. Raw values and leading zeros are preserved, with defined placement for NULL, empty and invalid values.
- **Richer filters.** Use numeric/date comparisons and ranges, text starts/ends-with and explicit NULL/empty predicates together with AND/OR and value lists. Table results, unique/frequencies, search, profiles and export share those predicates.
- **Extended find and replace.** Match case, whole words and selected columns, or use the documented RE2 regular-expression mode and capture replacement. Preview changes, cancel background work and undo Replace All as one disk-backed operation.
- **Reviewed CSV/TSV paste.** Preview ambiguous formats and exact visible-column targets, paste beyond the table buffer and explicitly approve appended rows. Clipboard input is limited to 4 MiB and 10,000 decoded cells; the source file may be much larger.
- **Column profiles.** Inspect full-view NULL, empty, distinct and invalid counts, typed ranges, numeric sum/average, top values and a bounded histogram. Completed full-scan results are exact; high-cardinality work uses temporary disk.
- **Cell transformations.** Preview Unicode whitespace trim/case conversion, literal prefix/suffix changes and explicit empty↔NULL conversion across selected columns or a full virtual range. Targets keep their original identities; Apply creates one atomic disk-backed Undo/Redo operation.

Bulk operations preserve Unicode, NULL, empty strings, original source identities and recovery/history compatibility. Cancelled or obsolete pending edits are rejected without partially publishing changes. The table retains its bounded scrolling buffer and shared background queue.

## Packages and verification

Standalone packages target Windows x64, Linux x64, macOS Intel and Apple Silicon. No separate Python installation is needed. Candidate `dfe90fd4e5b9e193b1cc42709e5a0aa2d47cc521` passed [four-platform CI](https://github.com/wa-pis/csv-workbench/actions/runs/52713682823). The original Actions archives were downloaded in full, checked against their wrapper digests and statically inspected for architecture and embedded version 0.3.0. Both macOS bundles passed strict signature verification. Publication and independent public-download verification are recorded separately in the [verification report](https://github.com/wa-pis/csv-workbench/blob/main/docs/releases/v0.3.0-verification.md). See [installation instructions](https://github.com/wa-pis/csv-workbench/blob/main/README.md), the [user guide](https://github.com/wa-pis/csv-workbench/blob/main/docs/USAGE.md) and the [roadmap](https://github.com/wa-pis/csv-workbench/blob/main/ROADMAP.md).

All six feature stages have unit/Qt regressions and independently verified 5/20-million-row narrow/byte-wide measurements. [BENCHMARK.md](https://github.com/wa-pis/csv-workbench/blob/main/BENCHMARK.md) links complete reports, actual populations, cancellation boundaries, time, process memory and temporary disk. These profiles are observations rather than throughput guarantees or an absolute process-memory limit.

## Limits

- Large operations need temporary disk. DuckDB's 512 MiB connection budget does not cap whole-process RSS; field width and native query state affect memory. Reviewed transformations also copy existing disk history into an owned snapshot, adding cost proportional to that history.
- Whole-view transformations retain at most 100 explicitly truncated previews; complete values determine actual changes. Cell transformations change existing values, while adding/renaming/deleting columns remains outside this release.
- macOS requires 14 or later; the app is not notarized by Apple. Linux needs a graphical session and the documented Qt system libraries. Automated native Cocoa checks are separate from manual GUI or full VoiceOver acceptance; no new manual/VoiceOver verification of these release packages is claimed.

## Downloads

| Platform | Archive |
| --- | --- |
| Windows x64 | [csv-workbench-v0.3.0-windows-x64.zip](https://github.com/wa-pis/csv-workbench/releases/download/v0.3.0/csv-workbench-v0.3.0-windows-x64.zip) |
| Linux x64 | [csv-workbench-v0.3.0-linux-x64.tar.gz](https://github.com/wa-pis/csv-workbench/releases/download/v0.3.0/csv-workbench-v0.3.0-linux-x64.tar.gz) |
| macOS Intel | [csv-workbench-v0.3.0-macos-x64.zip](https://github.com/wa-pis/csv-workbench/releases/download/v0.3.0/csv-workbench-v0.3.0-macos-x64.zip) |
| macOS Apple Silicon | [csv-workbench-v0.3.0-macos-arm64.zip](https://github.com/wa-pis/csv-workbench/releases/download/v0.3.0/csv-workbench-v0.3.0-macos-arm64.zip) |

[SHA256SUMS](https://github.com/wa-pis/csv-workbench/releases/download/v0.3.0/SHA256SUMS) lists the four user-archive digests.

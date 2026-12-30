# Whole-view column profile verification

## Status

Closed December 30, 2026. The implementation, focused unit/Qt gates, full local integration run and all fourteen frozen-code 5/20-million-row resource cases are complete. Implementation `08db4a7068c65aee51a8e6cb5363a8870eef2157` is committed and pushed. [Exact-SHA standalone CI](https://github.com/wa-pis/csv-workbench/actions/runs/52678310622), attempt 1, passed all four platforms, including source/frozen Cocoa on both Macs. The English change is archived and its four requirements/eight scenarios are applied to the main specification. Final evidence is recorded below; the historical local native Cocoa environment failure remains separate from successful native CI.

## Acceptance gates

- Complete effective current selection, all filter families including the target column's own filters, unloaded and structural edits, immutable inputs and source/document revision checks.
- Strict validation parity, exact row/NULL/empty/raw-distinct/error counts, explicit overlap categories and Unicode/NULL/empty/literal-NULL distinctions.
- Disk-backed high-cardinality frequencies, deterministic top 20, bounded previews and no summary-owned scratch/readers/stores.
- Exact numeric/date extrema and at most 64 duplicate-preserving typed bins; independently verified sum/average arithmetic and explicit empty/rounded/unavailable status.
- Modeless ordinary/pinned/current-column controls, shared cancellable background work, bounded revision cache and stale success/error rejection.
- Actual scan/group cancellation, cleanup with retained failed futures, source changes, continued navigation and retry.
- Meaningful focused/full unit and Qt checks, local source profile CLI smoke, mandatory frozen profile smoke, required checks and exact-SHA Windows/Linux/Intel/ARM standalone CI, including source/frozen Cocoa on both Macs.
- Frozen-code 5/20-million-row narrow/byte-wide high/low-cardinality measurements with complete independent oracles, time, process-tree RSS, temporary disk, conditions and limitations.

## Preliminary arithmetic and source smoke

The numeric helper's first focused gate passed **48 tests in 0.18 s**. A separate deterministic root audit (seed **30438**) checked **400 weighted random populations in both forward and reverse order** against independent `Fraction` totals and 38-digit `Decimal` half-even averages/status; every result agreed. The final numeric gate below also covers cancellation during very long exponent parsing.

The initial source `--smoke-test` exited successfully and explicitly logged **Verified column profile smoke** followed by the existing clipboard marker. It checks complete effective edits, hidden columns, nonnullable NULL/error/raw-frequency counts, preservation of the profiled column's own filter, exact numeric total/average and histogram counts. Output is retained under ignored `build/column-profile/source-smoke-initial.txt`. This programmatic offscreen source run is neither a frozen build nor manual/native Cocoa acceptance; final source checks and exact-SHA standalone CI remain required after implementation stabilizes.

## Focused backend and desktop gates

The backend passed **53 focused tests in 1.19 s**. The neighboring profile/numeric/UI/typed-filter/validation/value-list/memory integration set passed **358 tests in 7.18 s** before the final cache-admission refinement. Coverage includes complete edited/structural/hidden/unloaded membership, retained target-column value lists, all predicate families, strict overlapping errors, Unicode/NUL-safe raw frequencies and bounded previews, exact typed bins and empty/unavailable arithmetic. Cancellation follows actual extraction, SQLite writes, validation, stage flush, sort and bin work. Retained failed futures do not keep owned scratch or temporary edit stores alive. Source/document revisions and edit snapshots remain frozen outside parser retries; an actual canonicalization-retry regression rejects a changed public document.

The numeric helper then passed **50 tests in 0.19 s**, including the checked long-exponent parser, shared canonical parity and atomic cancellation during actual 5,000-digit exponent conversion. No global integer-string limit or shared filter predicate behavior changes. Long numeric keys conservatively bypass native cast limits and use exact cancellable SQLite collation; genuine narrow allocation failure separately releases its attempt before streamed extraction or exact grouping fallback.

The final desktop suite passed **23 tests in 1.20 s**. A prior expanded desktop/validation/aggregate/tabs/reload/projection set passed **124 tests in 7.68 s**; final integration is checked separately below. Tests cover real whole-view workers with own-column filters, edits, additions/deletions, Undo/Redo, Save/empty views, pinning, queues, Stop/global cancellation, late success/error, source/rule/divergent-history invalidation, close/shutdown and navigation/retry after actual writer cancellation. Top/bin tables remain read-only and bounded. Long exact scalar labels are explicitly truncated rather than mislabeled approximate, and the dock scrolls without imposing a huge window minimum height.

An independent root audit found that constructing a full key representation before cache rejection could duplicate a large exact-value filter in memory. Cache admission now walks tuples/dataclasses with a depth-bounded iterator stack, bounded UTF-8 string chunks and early rejection, including key/value text and conservative object overhead. Oversized keys are rejected before dictionary lookup/hash. Regressions exercise 100,000 tiny filter values, a million-character Unicode value, forbidden repr calls, bounded encoding and excessive nesting. Completed results remain visible when intentionally uncached. Cache state never retains source stores or prepared-result owners.

## Final local integration gate before measurement

The [complete final source suite](local-pytest-final.txt) reported **1,905 passed, 1 failed in 62.09 s**. The single failure is the unchanged native Cocoa subprocess environment error: pasteboard/XPC services are unavailable, `Cannot create window: no screens available`, and exit code -6. No test, watchdog or assertion was skipped or weakened. Keep this local environment limitation separate from required exact-SHA native source/frozen checks in CI.

The [final source smoke](source-smoke-final.txt) exited successfully with explicit column-profile and clipboard markers. Ruff for `src tests scripts`, strict OpenSpec (**3 passed**), offline lock validation with the existing Python and a writable `/private/tmp` uv cache, whitespace checks and local guide/OpenSpec links passed. The [source/test manifest](source-test-manifest.json) froze all **137 runtime/test files** after these checks; all hashes matched before and after the sequential resource matrix. It records both raw gate-log hashes and published-copy hashes: the complete published logs remove trailing whitespace only. These local checks do not establish standalone CI results.

The benchmark harness separately passed six ordinary/checkpoint-cancellation 10,000-row smoke cases through the normal route and six through the explicitly forced streamed route. Every smoke verified all 5,002 selected values, actual SQLite frequencies, typed grouping and complete profile statistics. Native COPY cancellation was deliberately not requested on these small fixtures; its evidence belongs to the full matrix. Runtime, harness and supporting benchmark sources remained unchanged throughout measurements.

## Completed frozen-code resource gate

The sequential matrix exited **0** after all **14/14 unique cases**, from **2026-12-30 03:46:17.977391 UTC** through **04:10:18.936533 UTC**. The [full report](benchmarks.md) and [machine-readable results](benchmark-results.json) record eight ordinary profiles and six cancellations across 5/20-million-row narrow and byte-wide sources. Every case independently verified all **2,500,002 / 10,000,002** effective selected values, every actual committed SQLite raw-frequency group/weight, complete typed-input order/group weights, counts, top values, extrema, exact totals, 38-digit averages and bounded bins. Both ordinary results and complete post-cancellation retries passed the same oracle. Source files, caller edits and measured code hashes matched throughout; all 137 tested source files still matched after the matrix.

Ordinary operation times ranged from **2.759 s to 75.735 s**. The 20M high-cardinality byte-wide ID profile used **848.48 MiB worker HWM**, **848.47 MiB sampled process-tree RSS**, and **298.98 / 316.68 MiB sampled logical / allocated temporary disk**. The 20M low-cardinality bucket used **216.98 MiB worker HWM**. The largest cancellation-lifecycle HWM was **907.31 MiB**, including navigation and a complete retry; it is not the memory cost of the cancelled phase alone. These sampled files and process measurements do not establish a total-memory ceiling or capture hidden/unlinked spill.

Both unpaused native COPY cancellations rechecked an active future/connection/COPY, zero Python values and at least 64 KiB actual Parquet payload immediately before requesting cancellation: **83,146 bytes at 5M**, **66,459 bytes at 20M**. Request-to-failed-future completion took **1.828 / 2.109 ms**. The four cooperative scan/group cases cancelled after 200 real callbacks, with **0.386–51.359 ms boundary-coordinated completion latency**; they do not claim native-sort interruption. All six retained failed futures passed owned-scratch cleanup, unchanged inputs, navigation and fully verified retries. The report separates these latency and resource scopes, instrumentation overhead, sampled lower bounds and the byte-wide fixture's six-column limit.

## Exact-SHA standalone delivery

Run **52678310622**, attempt **1**, completed successfully at **2026-12-30 04:32:32 UTC**. Every job, checkout and unexpired uploaded artifact uses implementation SHA `08db4a7068c65aee51a8e6cb5363a8870eef2157`. No production, test or measured harness files changed between local acceptance and CI. The [self-contained CI summary](ci-summary.json) retains complete job/step/artifact metadata, full log hashes, timestamped line excerpts and evidence limits.

| Platform | Complete source suite | Standalone artifact |
| --- | --- | --- |
| Windows x64 | 1,904 passed, 2 skipped; 314.39 s | [Windows X64](https://github.com/wa-pis/csv-workbench/actions/runs/52678310622/artifacts/18211296204) |
| Linux x64 | 1,905 passed, 1 skipped; 124.59 s | [Linux X64](https://github.com/wa-pis/csv-workbench/actions/runs/52678310622/artifacts/18211340606) |
| macOS Intel | 1,906 passed; 456.93 s | [macOS X64](https://github.com/wa-pis/csv-workbench/actions/runs/52678310622/artifacts/18211591413) |
| macOS Apple Silicon | 1,906 passed; 165.83 s | [macOS ARM64](https://github.com/wa-pis/csv-workbench/actions/runs/52678310622/artifacts/18211056682) |

The full source suite includes the profile backend, exact arithmetic and Qt lifecycle regressions. All four builds require the checked frozen `--smoke-test` before packaging/upload. Linux and both Macs explicitly log the column-profile marker covering hidden edited rows, NULL, exact arithmetic, retained filters and bounded distributions. Windows' windowed executable provides no captured profile marker: its successful mandatory execution follows from the checked synchronous build command and source ordering, rather than a claimed observed stdout marker. The unfrozen CLI marker remains local evidence.

Both source Cocoa regressions passed. Both frozen Cocoa logs show one active native worker operation cancelled with `busy_native_cancelled=true`, then reach wide/fixture/table cleanup. Installed and bundled RE2 binaries match `x86_64` / `arm64` and minimum macOS **14.0**; both bundles pass version **0.2.1** and strict deep code-signature checks. This is not a notarization claim. Four positive-size unexpired Actions artifacts match upload IDs/digests and exact-SHA metadata. These intermediate packages were not independently downloaded/unpacked; inner archive names follow the checked build source, and Actions-wrapper digests are not release-package checksums. Fresh downloads are required for `release-v0-3-0`.

## Evidence boundaries

Profiles do not sample silently. Numeric sum has a 16,384-digit input-span/carry budget and average has 38 significant digits; bounded representation can independently make a scalar unavailable. Truncation concerns displayed labels rather than equality, extrema selection or grouping. Existing maximum source-field width can affect transient parser/comparison memory. DuckDB's unchanged 512 MiB connection budget is not a whole-process RSS cap. Native CI is not manual GUI, operating-system clipboard or VoiceOver acceptance. Session/recovery schemas and source CSV files remain unchanged by read-only profiles.

The desktop workflow requires the full source pytest suite on all four platforms, followed by the checked frozen executable `--smoke-test` before packaging/upload. It does not separately run the unfrozen profile CLI smoke; that explicit marker belongs to the local source log above. Both Macs additionally run the source suite's native Cocoa regression and a checked frozen `--accessibility-smoke-test`. These shared native checks exercise table/focus/cancellation lifecycles; the profile CLI checks themselves use offscreen Qt. Windows' windowed executable may omit captured stdout, so frozen profile acceptance there must distinguish successful mandatory checked execution from an observed marker.

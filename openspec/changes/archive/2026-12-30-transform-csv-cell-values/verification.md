# CSV cell transformation verification

Implementation, complete resource verification and exact delivery-SHA standalone CI passed. The stage is closed on December 30, 2026. The English proposal/design/tasks/delta were written after the preceding column-profile closure `87e469aa622cbd12c133e0cfc51f0e7e82ad02b5` was pushed and before implementation began. All required stage delivery gates passed before archival.

## Source and regression evidence

The [164-file source/test/harness/control manifest](source-test-manifest.json) identifies the final tested implementation. [Source-log hashes and exact normalization](source-log-evidence.json) retain raw/published provenance; normalization replaces only the local repository prefix and trailing line whitespace. Root rehashed every entry after the complete large-file matrix; all matched then. The subsequent test-only delivery correction is identified separately by the [delivery manifest](delivery-source-manifest.json); only the UTF-8 UI fixture test file differs, and all 56 measured runtime/harness/support files still match. The matrix's separate 56-path runtime/harness/support start/end maps also equal current files.

| Gate | Actual result | Scope |
| --- | --- | --- |
| Complete final source suite | **2,041 passed; one unchanged local Cocoa environment failure; 101.78 seconds** | [Complete normalized output](source-full.txt); no assertion, watchdog or skip weakened |
| Final backend owner gate | **92 passed in 3.22 seconds** | All nine operations; Unicode/NULL/empty; literal budgets; both preparation routes; original identities; disk ownership/history; real cancellation |
| Final Qt/adjacent owner gate | **161 passed in 12.29 seconds** | 44 transform cases plus neighboring paste/range/profile/reload/projection/recovery cases |
| Earlier root focused integration gate | **229 passed in 13.51 seconds** | Before the final two lease and six backend format/filter integration cases; final complete suite includes those additions |
| Source CLI `--smoke-test` | **Exit zero; explicit transformation marker** | [Complete normalized output](source-smoke.txt); original sorted targets, Unicode edits, virtual range, NULL/empty, disk history and whole-document Save |
| Small normal/native-wide matrices | **Six cases passed in each run** | [Summaries and raw-report hashes](smoke-verification.json); full oracles, actual route/cancellation proof and unchanged fixture/code maps |

The local Cocoa subprocess aborted with XPC diagnostics and `Cannot create window: no screens available`. This existing local environment failure is retained separately from application assertions and CI; it is not passing native acceptance. Required source/frozen Cocoa checks are evaluated separately on the exact delivery SHA below. Automated offscreen/native checks are not manual GUI, system clipboard or VoiceOver evidence.

Backend cases include combined legacy/operator/value filters with AND/OR, Unicode/NULL/empty and structural edits; a headerless CP1251 file with custom delimiter/quote and byte-exact full Save; genuine-allocation-failure fallback and frozen provenance outside actual parser retry. Whole virtual ranges reach unloaded rows and preserve original identities even when transformed values leave the filter. Representative format cases and forced small native routes do not claim exhaustive encodings or actual thousands-column transformation coverage.

Qt cases cover explicit current-column/all-view versus buffered selection, full virtual ranges, ordinary/pinned actions, one Undo/Redo and filtered whole-document Save, stale results/errors, shared queues and other tabs, Stop/global/dialog/document cancellation, refresh rollback and deferred disposal. Real recovery-v2 checkpoint/restore tests cover prior edits, Save then Undo, both history sides and repeated transforms. Existing session schemas remain unchanged; session compatibility also uses the shared suite.

## Ownership safeguards

Preparation clones the complete original EditStore database, preserving every historical generation ID, and appends the new generation only in that unpublished clone. Recovery's single-database descriptors require more than copying active patches: saved snapshots and abandoned/redo generations must remain resolvable. Publication rebinds current/applied/saved/history wrappers to the clone. Rollback restores all originals before discarding it; acceptance releases original-store provenance. The source store stays unchanged, and failed or rejected operations cannot leave unreachable new generations there.

Both workers hold a mutable saved-base lease until work stops, then clear it in `finally` and on future completion, including cancellation before a queued worker starts. Actual blocked-worker/DeferredDelete/GC regressions prove both base-file lifetime and release with retained failed futures. A default argument alone retained that lease in traceback-held function defaults. Plan disposal also releases its borrowed before wrapper without closing a caller-owned store. Actual multi-page backup and transactional-write cancellation, old-store weak-reference release and complete historical branch/MISSING/NULL/empty preservation have independent regressions.

## Complete large-file acceptance

The frozen sequential matrix finished **2026-12-30 05:27:45.173383 UTC–07:08:01.789580 UTC**, with process exit zero, exactly **12 unique cases**, matching full source/manifest start/end hashes for all four immutable fixtures, and unchanged runtime/harness/support maps. Eight ordinary cases and four observed-real-work cancellation cases cover 5/20-million-row narrow and byte-wide files. See the [complete measurement report](benchmarks.md) and [actual result JSON](benchmark-results.json).

Each case passed complete independent checks of every actual prepared source identity/raw value/order, consumed target, staged full change, preserved/new physical SQLite generation and four active before/after/Undo/Redo snapshots, and every whole-document saved CSV row. Save verified all **5,000,000 or 20,000,000** rows despite the active transform filter. The report states actual target/change counts; sparse NULL conversion and whitespace workloads must not be described as millions of changed cells.

Both cancellation phases run at each size: after 200 actual scanned/transformed targets or an actual 2,048-input SQLite INSERT whose uncommitted patch increase is independently observed. The writer uses an owned clone. Every failed future remains retained through cleanup, unchanged caller/source checks, independently expected navigation and a complete successful retry with the same full oracles. These are cooperative boundary measurements, not unpaused native query/COPY or GUI interruption latency.

Resource totals include full history-copy work, target logging, diagnostic history backups, whole Save and, for cancellation, the failed operation/navigation/full retry. Worker lifetime HWM, sampled tree RSS and raw logical/allocated temporary disk remain separate from the diagnostic-adjusted disk proxy. The unchanged 512 MiB connection budget is not a process cap. Fields, cache conditions, sampled peaks/open-unlinked files, small prior history and the six-column byte-wide fixture limit the conclusions. `perf_counter()` phase/verification elapsed time is separate from the complete UTC span; verification is excluded from operation sampling. A scoped health observation during the long first 20M verifier showed ongoing CPU activity, but does not establish the cause of the elapsed/UTC gap.

Root and a second independent read-only reviewer accepted the final JSON/count/proof/hash admission. The second review checked all 12 records against raw operation files, independently derived population formulas and physical/history/Save counts, and rehashed all 164 manifest files, 56 runtime/harness/support paths and four fixture manifests without rereading the 9,053,454,854 source bytes already covered by the matrix's complete start/end hashes. Neither review found an admission blocker.

## Windows fixture correction

The initial implementation `c1a81c0a0cb62794365d9450854d49c1d3126dce` exposed a locale-dependent **test input** in Windows CI: its long-value fixture omitted a text encoding. Windows cp1252 writes `ß` as byte `DF`, which the detector interpreted as cp1251 `Я`, matching the logged U+042F and unchanged 5,002-character uppercase result. This is not a transformation/truncation defect. The fixture now writes explicit UTF-8 and asserts every source byte and the exact loaded original before retaining the original `SS`, 5,003-character and final edit checks. All new UI-test text file I/O uses explicit UTF-8. A second independent reviewer confirmed the diagnosis.

The [complete normalized Windows log](ci-original-windows.txt) and [metadata, raw/published hashes, byte proof and exact source delta](ci-correction.json) preserve that failure. The focused corrected local Qt gate passed **44 tests in 4.01 seconds**. Runtime, benchmark, packaging and engine/control files are unchanged, so the complete resource matrix remains valid without repeating it. The original 164-file manifest stays preserved; the delivery manifest explicitly records its sole test-file difference. Successful original CI jobs are historical evidence; the corrected delivery SHA passed the fresh four-platform run described below.

## Exact delivery-SHA CI

[Desktop builds 52703503133, attempt 1](https://github.com/wa-pis/csv-workbench/actions/runs/52703503133) completed successfully on the exact pushed delivery commit **`354d7bda99d9d1cb85c0678b55d160f59f40f03c`**. Runtime implementation remains **`c1a81c0a0cb62794365d9450854d49c1d3126dce`**; the delivery correction changes only the documented UI-test file plus evidence. No result is borrowed from the earlier failed run.

| Platform | Complete source pytest | Standalone build/frozen smoke/upload | Complete normalized log |
| --- | --- | --- | --- |
| Windows x64 | 2,040 passed, 2 skipped; 355.79 s | Success | [Windows](ci-windows.txt) |
| Linux x64 | 2,041 passed, 1 skipped; 122.19 s | Success | [Linux](ci-linux.txt) |
| macOS Intel | 2,042 passed; 501.95 s | Success | [Intel](ci-intel.txt) |
| Apple Silicon | 2,042 passed; 196.25 s | Success | [ARM64](ci-arm.txt) |

All four Actions artifacts are positive-sized, unexpired and bound to that exact run/head SHA. Artifact IDs, sizes and wrapper SHA-256 values agree between the API and upload logs. Thirteen relevant source/build/workflow/test control files match the checked CI commit byte-for-byte; the complete 164-file delivery manifest also matches current files. Raw log bytes remain in ignored `build/transforms`; published complete logs remove ANSI CSI escapes, trailing whitespace and CRLF differences while preserving every line and timestamp.

The ordinary frozen transformation marker is explicit on Linux and both Macs. Windows uses a windowed executable and does not capture that marker: its success is inferred only from the exact source's mandatory synchronous checked `--smoke-test` before archive/upload and the successful build step. CI runs full source pytest, including captured source ordinary-smoke/lifecycle subprocess regressions, and then the checked frozen CLI; the separately recorded standalone source CLI invocation remains local evidence.

Independent Windows/Linux and macOS admissions accepted the [complete run/job/artifact metadata, source controls, full-log hashes and actual quoted observations](ci-summary.json). Both Macs passed the source Cocoa subprocess and frozen application creation, busy native-worker cancellation (Intel two worker operations; ARM one), wide-fixture/table cleanup and observer shutdown. Each frozen run completed 16 native walks, nine editor cycles and 303 focus records. Installed and bundled RE2 match x86_64/arm64 with minimum macOS 14.0; both bundle version fields equal 0.2.1 and `codesign --verify --deep --strict` passed. These are checked build claims, not fresh local binary inspection. This run is not a public release, fresh artifact download, manual GUI/system clipboard/VoiceOver check or notarization.

## Delivery gates

Final Ruff (src/tests/scripts), offline lock, strict OpenSpec (3/3), whitespace and local Markdown file-link checks (260 links after the fixture correction) passed. The initial 164 frozen hashes matched before the documented test-only correction; the delivery manifest records current files, and reversing exactly four fixture-source prefix substitutions restores the published benchmark JSON to its raw bytes. Unchanged source hashes make another full source/resource rerun unnecessary. The implementation and correction were committed and pushed; all four exact delivery-SHA CI jobs passed. Detailed evidence admission passed. OpenSpec is applied and archived with all stage tasks complete; the documentation closure is committed and pushed separately from the verified implementation. No fresh artifact download is claimed.

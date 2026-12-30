# CSV cell transformation verification

Implementation and resource verification are complete; exact implementation-SHA standalone CI remains pending. The English proposal/design/tasks/delta were written after the preceding column-profile closure `87e469aa622cbd12c133e0cfc51f0e7e82ad02b5` was pushed and before implementation began. The change stays active until all required delivery gates pass.

## Source and regression evidence

The [164-file source/test/harness/control manifest](source-test-manifest.json) identifies the final tested implementation. [Source-log hashes and exact normalization](source-log-evidence.json) retain raw/published provenance; normalization replaces only the local repository prefix and trailing line whitespace. Root rehashed every entry after the complete large-file matrix; all remain unchanged. The matrix's separate 56-path runtime/harness/support start/end maps also equal current files.

| Gate | Actual result | Scope |
| --- | --- | --- |
| Complete final source suite | **2,041 passed; one unchanged local Cocoa environment failure; 101.78 seconds** | [Complete normalized output](source-full.txt); no assertion, watchdog or skip weakened |
| Final backend owner gate | **92 passed in 3.22 seconds** | All nine operations; Unicode/NULL/empty; literal budgets; both preparation routes; original identities; disk ownership/history; real cancellation |
| Final Qt/adjacent owner gate | **161 passed in 12.29 seconds** | 44 transform cases plus neighboring paste/range/profile/reload/projection/recovery cases |
| Earlier root focused integration gate | **229 passed in 13.51 seconds** | Before the final two lease and six backend format/filter integration cases; final complete suite includes those additions |
| Source CLI `--smoke-test` | **Exit zero; explicit transformation marker** | [Complete normalized output](source-smoke.txt); original sorted targets, Unicode edits, virtual range, NULL/empty, disk history and whole-document Save |
| Small normal/native-wide matrices | **Six cases passed in each run** | [Summaries and raw-report hashes](smoke-verification.json); full oracles, actual route/cancellation proof and unchanged fixture/code maps |

The local Cocoa subprocess aborted with XPC diagnostics and `Cannot create window: no screens available`. This existing local environment failure is retained separately from application assertions and CI; it is not passing native acceptance. Required source/frozen Cocoa checks on the exact implementation SHA remain mandatory. Automated offscreen/native checks are not manual GUI, system clipboard or VoiceOver evidence.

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

## Delivery gates

Final Ruff (src/tests/scripts), offline lock, strict OpenSpec (3/3), whitespace and local Markdown file-link checks (254 links across 12 current documents) passed. All 164 frozen source/test/control hashes still match, and reversing exactly four fixture-source prefix substitutions restores the published benchmark JSON to its raw bytes. Unchanged source hashes make another full source/resource rerun unnecessary. Commit/push, exact-SHA four-platform source/frozen/native/package/artifact evidence, and final specification application/archive remain pending. No packaging result or fresh artifact download is claimed yet.

# desktop-distribution Specification

## Purpose
Run CSV Workbench without a separately installed Python.

## Requirements

<a id="requirement-автономная-сборка"></a>

### Requirement: Standalone builds
The project SHALL build separately on Windows, Linux, macOS Apple Silicon and macOS Intel with Python, Qt and DuckDB included.

<a id="scenario-проверка-бинарника"></a>

#### Scenario: Check the binary
- **WHEN** the standalone binary runs on the target platform
- **THEN** it initializes Qt, opens a CSV through DuckDB and exports the selection

<a id="scenario-выбор-пакета-macos"></a>

#### Scenario: Choose a macOS package
- **WHEN** the CI matrix finishes both macOS builds
- **THEN** it publishes separate ARM64 and X64 artifacts

<a id="requirement-стабильные-qt-зависимости-macos"></a>

### Requirement: Stable macOS Qt dependencies

The project SHALL use jointly pinned stable PySide6-Essentials and shiboken6 with the QTBUG-149612 fix instead of a temporary snapshot. The lock SHALL pin verifiable registry wheels for macOS Intel and Apple Silicon, retaining macOS 14+ and Python 3.12.

<a id="scenario-проверка-автономного-macos-пакета"></a>

#### Scenario: Check the standalone macOS package

- **WHEN** a macOS package is built with stable dependencies
- **THEN** source and frozen Accessibility regressions confirm focus, active cancellation and table cleanup
- **AND** both macOS architectures, Windows and Linux pass mandatory tests/build/smoke for the exact commit
- **AND** actual manual acceptance and VoiceOver remain separate checks

<a id="requirement-версия-подписанного-macos-пакета"></a>

### Requirement: Signed macOS package version

The standalone macOS application SHALL contain string `CFBundleShortVersionString` and `CFBundleVersion` values matching `csv_workbench.__version__` in the current checkout. Both values SHALL be set through PyInstaller `BUNDLE` parameters before final signing; the build process SHALL NOT modify an already-signed plist to correct the version.

<a id="scenario-сборка-версии-проекта"></a>

#### Scenario: Build the project version

- **WHEN** macOS Intel or ARM64 is built from a checkout with a stable project version
- **THEN** both versions in the finished `Contents/Info.plist` match the project version
- **AND** the existing bundle identifier, windowed/onedir and hidden import `uuid` are preserved

<a id="scenario-неверная-версия-или-подпись"></a>

#### Scenario: Invalid version or signature

- **WHEN** a version is missing, differs from the project version or signature verification fails
- **THEN** the build fails before archiving and artifact upload
- **AND** the finished plist is not rewritten to bypass the error

<a id="scenario-сохранение-обязательных-проверок"></a>

#### Scenario: Retain mandatory checks

- **WHEN** the macOS package version and signature are verified
- **THEN** the existing frozen smoke and native Cocoa smoke run before archive creation
- **AND** Windows/Linux build paths, smoke checks and archive formats remain unchanged

<a id="requirement-ручная-приёмка-фильтра-значений-и-sql-в-автономной-сборке"></a>

### Requirement: Manual acceptance of value filters and SQL in a standalone build

Manual acceptance of a standalone Apple Silicon build SHALL check the value filter and SQL editor/history on a reference CSV with 5 million rows, record exact CI-artifact provenance and preserve source data and user settings. A plan or successful Cocoa smoke SHALL NOT replace an actual manual-run report.

<a id="scenario-проверка-происхождения-и-данных"></a>

#### Scenario: Verify provenance and data

- **WHEN** manual acceptance of the standalone application begins
- **THEN** the full commit SHA, CI run/head SHA, artifact and its digest, inner archive/executable hashes, ARM64 and Qt/PySide versions are recorded
- **AND** CSV format, reference values and frequencies are defined by an independent manifest
- **AND** the source CSV's SHA-256 matches before and after the run

<a id="scenario-фильтры-и-отмена-на-всей-текущей-выборке"></a>

#### Scenario: Filters and cancellation across the entire current selection

- **WHEN** the value filter of a large CSV is checked
- **THEN** NULL, an empty string and the text NULL remain distinct, and Unicode and exact frequencies are preserved
- **AND** values in one column act as OR, different columns as AND, and edits are included with Undo/Redo
- **AND** pages and search cover unloaded values and retain explicit choices
- **AND** cancellation counts only for observed active work followed by verification of no late result, cleanup and another read

<a id="scenario-sql-popup-и-сохранённый-csv"></a>

#### Scenario: SQL popup and the saved CSV

- **WHEN** completion and an SQL query are checked
- **THEN** actual suggestion acceptance replaces the entire token, preserves Unicode/escaping and is undone by one SQL-editor Undo
- **AND** Escape closes the popup, while comments and string literals receive no suggestions
- **AND** the query result matches the saved CSV independently of table filters and unsaved table edits

<a id="scenario-история-с-защищёнными-настройками"></a>

#### Scenario: History with protected settings

- **WHEN** SQL history and its deletion are checked
- **THEN** settings isolation or backup and restoration are confirmed before Remove/Clear history
- **AND** exact deduplication, Load query without execution, Remove, persistence of history and its clearing after restart are checked
- **AND** the actual report distinguishes these observations from full VoiceOver and acceptance on other platforms/file sizes

<a id="requirement-публичный-релиз-с-подтверждённой-приёмкой"></a>

### Requirement: Public release with confirmed acceptance

The public v0.2.0 release SHALL be published only after actual manual acceptance of value filters and SQL, correction of discovered runtime defects and successful exact-release-commit CI on all four target platforms. Full real VoiceOver verification MAY remain open/deferred by the user's explicit decision of 2026-12-08, with the unverified limitation explicitly stated in README and release notes. A plan, draft description, unit tests and Cocoa smoke SHALL NOT replace incomplete manual verification or assign VoiceOver a pass result.

<a id="scenario-незавершённая-ручная-проверка"></a>

#### Scenario: Incomplete manual verification

- **WHEN** a mandatory filter/SQL manual scenario is incomplete, a runtime defect is found, mandatory CI fails or a mandatory step requires user participation
- **THEN** the relevant item remains open and the release remains a nonpublic draft
- **AND** the report distinguishes actual observations from assumptions and lists incomplete checks

<a id="scenario-voiceover-явно-отложен-пользователем"></a>

#### Scenario: VoiceOver explicitly deferred by the user

- **WHEN** the user's explicit 2026-12-08 decision to defer VoiceOver for now applies
- **THEN** full VoiceOver remains open/deferred and receives no pass result
- **AND** README and release notes explicitly state that full real VoiceOver verification has not been performed
- **AND** after successful mandatory filter/SQL acceptance, correction of runtime defects and exact-release-commit CI on four platforms, the release may be published with this limitation

<a id="scenario-исправление-после-приёмки"></a>

#### Scenario: Fix after acceptance

- **WHEN** a fix changes runtime covered by manual acceptance
- **THEN** it receives a meaningful regression and CI, and the affected scenario is repeated on the relevant standalone CI artifact
- **AND** the release does not claim manual verification of a binary that was not actually checked

<a id="requirement-точный-релизный-коммит-и-автономные-пакеты"></a>

### Requirement: Exact release commit and standalone packages

The v0.2.0 tag SHALL point to a full release commit SHA with a consistent 0.2.0 version; all four standalone packages SHALL originate from a successful CI matrix with the same `head_sha`. The matrix SHALL include Windows x64, Linux x64, macOS Intel and Apple Silicon, frozen smoke on every platform and mandatory source/frozen Cocoa checks on both macOS architectures.

<a id="scenario-изменение-кандидата"></a>

#### Scenario: Candidate change

- **WHEN** sources, dependencies or release metadata change after candidate verification
- **THEN** the new commit SHA receives a new successful matrix on all four platforms before publication
- **AND** a successful matrix for another commit does not count as CI for the release SHA

<a id="scenario-происхождение-четырёх-архивов"></a>

#### Scenario: Provenance of four archives

- **WHEN** release assets are prepared
- **THEN** the release SHA, CI run, four artifact IDs/digests, architectures and mapping of inner archives to final names are retained
- **AND** Windows ZIP, Linux TAR.GZ, macOS Intel ZIP and macOS ARM64 ZIP are extracted from CI without local rebuilding or repackaging
- **AND** `SHA256SUMS` contains the SHA-256 of the actual user archive for each of the four names

<a id="requirement-проверяемое-скачивание-публичного-релиза"></a>

### Requirement: Verifiable public-release downloads

GitHub Release v0.2.0 SHALL contain release notes, four standalone archives and `SHA256SUMS`. README SHALL provide a direct link and short launch instructions for each platform, including current macOS/Linux limitations. Readiness and performance claims SHALL match recorded checks and measurement conditions.

<a id="scenario-проверка-после-публикации"></a>

#### Scenario: Verification after publication

- **WHEN** the release becomes public
- **THEN** the tag is rechecked against the release SHA and all four archives are downloaded through the public README links
- **AND** their SHA-256 values match the published `SHA256SUMS`
- **AND** the roadmap and release log record successful completion only after this verification

<a id="scenario-ограничения-описания-релиза"></a>

#### Scenario: Release-description limitations

- **WHEN** launch instructions and benchmark results are published
- **THEN** they state macOS 14+, actual Apple notarization status and the need for system Qt libraries/a Linux desktop environment
- **AND** measurements report source size and schema, effective selection, whole-process RSS, temporary disk and methodological limits without promising a universal RAM limit

<a id="requirement-журнал-жизненного-цикла-macos"></a>

### Requirement: macOS lifecycle log

The application SHALL initialize a standard-library log before importing Qt and the main GUI, by default only on macOS. Each run SHALL use a separate `~/Library/Logs/CSV Workbench/run-<pid>-<random>/` directory with `events.jsonl` and `native-fault.log`. Diagnostic errors SHALL NOT block the GUI or change the application's exit code.

<a id="scenario-ранний-запуск-и-безопасные-метаданные"></a>

#### Scenario: Early startup and safe metadata

- **WHEN** a macOS application process starts
- **THEN** startup records UTC, PID/PPID, application version, architecture, Python, frozen, sys.executable and the resolved entrypoint
- **AND** the log contains no argv, CSV paths, SQL or cell values
- **AND** Windows/Linux do not enable these diagnostics by default

<a id="scenario-возврат-main-и-выход-процесса-различаются"></a>

#### Scenario: Main return and process exit are distinct

- **WHEN** the Qt application is created, the window becomes ready, aboutToQuit is emitted and main returns
- **THEN** these stages are recorded separately from process_exit with phase=atexit, which means the atexit handler was reached rather than that the OS process has already ended
- **AND** live workers may keep the process alive after main_returned without a false process-termination record
- **AND** absence of process_exit is not declared proof of a crash, including SIGKILL, power loss and failure before Python

<a id="requirement-безопасная-регистрация-python-и-native-сбоев"></a>

### Requirement: Safe Python and native failure recording

Diagnostics SHALL intercept sys.excepthook/threading.excepthook and save only the exception type and filename/line/function of its stack frames, without exception message, source or locals. Previous hook behavior SHALL be preserved. If native faulthandler is not already enabled, diagnostics SHALL use a separate file kept open until exit. A preexisting faulthandler SHALL retain its previous handler and output without redirection or disabling.

<a id="scenario-исключение-python"></a>

#### Scenario: Python exception

- **WHEN** an exception reaches the system or threading exception hook
- **THEN** the application's log records safe metadata and invokes the previous hook with the previous arguments even if logging fails
- **AND** at most 20 detailed Python exception records and one summary of subsequent suppression are saved per run

<a id="scenario-faulthandler-был-включён-раньше"></a>

#### Scenario: Faulthandler enabled earlier

- **WHEN** faulthandler is enabled before diagnostics initialization
- **THEN** the previous handler and output are preserved without redirection or disabling
- **AND** startup contains native_fault_capture=False and faulthandler_preexisting=True, without attributing new native output to the application's file

#### Scenario: Native fatal signal

- **WHEN** an isolated test subprocess receives abort after diagnostics enable their own faulthandler
- **THEN** native-fault.log contains evidence of the fatal signal and stacks
- **AND** absence of process_exit is not replaced with an invented cause of the historical macOS OS alert

<a id="requirement-ограниченное-хранение-журналов-без-удаления-активных-запусков"></a>

### Requirement: Bounded log retention without deleting active runs

Diagnostics SHALL retain ten old inactive run directories and all active ones. Activity SHALL be checked through os.kill(pid, 0), and PermissionError SHALL be treated as a live process. Deletion SHALL affect only recognized run directories owned by diagnostics.

<a id="scenario-очистка-истории-при-живых-процессах"></a>

#### Scenario: Clean up history with live processes

- **WHEN** there are more than ten old inactive runs
- **THEN** excess inactive directories are removed while live/PermissionError PID directories and unrelated files are preserved
- **AND** deletion errors do not prevent the application from starting and exiting with its previous status

<a id="scenario-проверка-без-аварии-пользовательского-gui"></a>

#### Scenario: Verification without crashing the user's GUI

- **WHEN** diagnostics are checked
- **THEN** unit tests cover privacy, hooks, lifecycle, limits, filesystem failures and retention
- **AND** normal exit, uncaught exception and abort are checked in real isolated subprocesses without crash injection into the user's application

<a id="requirement-доказательный-разбор-macos-launch-failures"></a>

### Requirement: Evidence-based investigation of macOS launch failures

Investigation of the alert about a terminated CSV Workbench SHALL be limited to the application's lifecycle/native logs and corresponding application crash reports, correlate mode, PID, time and event order, and distinguish smoke assertions from ordinary runs. The report SHALL distinguish reaching atexit from independently confirmed OS-process termination. If the failure is not reproduced, it SHALL preserve the unknown cause, search boundaries and historical snapshots without claiming a fix.

<a id="scenario-позднее-завершение-ранее-живого-запуска"></a>

#### Scenario: Later termination of a previously live run
- **WHEN** a new snapshot contains an exit for a process that was alive at the time of an earlier report
- **THEN** the new result and its UTC are recorded separately and the previous snapshot is not rewritten
- **AND** atexit is not presented as an independently obtained OS exit code

<a id="scenario-доступные-журналы-не-объясняют-исходное-сообщение"></a>

#### Scenario: Available logs do not explain the original alert
- **WHEN** ordinary runs contain the expected exit sequence and no corresponding crash reports are found
- **THEN** the report states the time and scope of inspection, retention/failure before logger initialization and lack of an associated OS alert as limitations
- **AND** successful checks are not presented as resolution of an unknown cause

<a id="scenario-воспроизводимый-дефект"></a>

#### Scenario: Reproducible defect
- **WHEN** the application's evidence and reproduction establish a startup or shutdown violation
- **THEN** a minimal fix receives a meaningful unit regression and exact-SHA CI on four platforms

<a id="requirement-точный-кандидат-патч-релиза-v021"></a>

### Requirement: Exact v0.2.1 patch-release candidate

The public v0.2.1 patch release SHALL have a consistent 0.2.1 version and a tag on one full release commit SHA from main. This SHA MUST pass CI on Windows x64, Linux x64, macOS Intel and Apple Silicon, including pytest, standalone build/frozen smoke and mandatory source/frozen Cocoa checks on both macOS architectures.

<a id="scenario-изменение-проверенного-кандидата"></a>

#### Scenario: Verified candidate changes

- **WHEN** sources, dependencies or release metadata change after candidate selection
- **THEN** the new release SHA passes a new successful four-platform matrix before publication
- **AND** success for another commit does not count as CI for the selected candidate

<a id="scenario-конфликтующий-тег-или-обязательная-ошибка"></a>

#### Scenario: Conflicting tag or mandatory failure

- **WHEN** the v0.2.1 tag already points to another SHA or mandatory CI/package checks fail
- **THEN** the release remains incomplete and is not published with unverified packages
- **AND** an existing public tag is not silently moved

<a id="requirement-подтверждённые-автономные-архивы-v021"></a>

### Requirement: Verified v0.2.1 standalone archives

The four v0.2.1 release assets SHALL be extracted from a successful exact-SHA CI matrix without local rebuilding or repackaging. For each package, provenance SHALL be retained and all bytes of the outer artifact container, architecture and inner package version verified. `SHA256SUMS` MUST contain the actual SHA-256 values of the four user archives under their final names.

<a id="scenario-подготовка-пакетов"></a>

#### Scenario: Prepare packages

- **WHEN** Windows ZIP, Linux TAR.GZ, macOS Intel ZIP and macOS ARM64 ZIP are prepared
- **THEN** the release SHA, CI run/head SHA, artifact ID, size, expiry, outer digest and inner-archive-to-final-name mapping are retained
- **AND** inner packages have the expected platform/architecture and version 0.2.1
- **AND** outer artifact digests do not substitute for checksums of the inner user archives

<a id="scenario-недоступный-или-несовпадающий-артефакт"></a>

#### Scenario: Unavailable or mismatched artifact

- **WHEN** an artifact has expired, its digest does not match or its architecture or version is unverified
- **THEN** it is not included in the published release as verified
- **AND** the release waits for valid artifacts and another verification

<a id="requirement-проверяемая-публикация-v021"></a>

### Requirement: Verifiable v0.2.1 publication

GitHub Release v0.2.1 SHALL first be prepared as a draft with release notes, four standalone archives and `SHA256SUMS`, and published only after verification of the candidate and attachments. Release completion MUST be confirmed by downloading all five public assets again and checking the tag against the release SHA.

<a id="scenario-публикация-проверенного-draft"></a>

#### Scenario: Publish a verified draft

- **WHEN** the exact candidate, mandatory CI checks, five assets and direct links are verified
- **THEN** the draft may be published under the user's request for a new release
- **AND** its description distinguishes known changes and checks from unverified causes of historical failures
- **AND** manual verification of an older binary is not claimed as manual verification of a different release package

<a id="scenario-повторные-публичные-скачивания"></a>

#### Scenario: Repeat public downloads

- **WHEN** v0.2.1 becomes public
- **THEN** the four archives and `SHA256SUMS` are downloaded again through public URLs, the tag matches the release SHA, the four SHA-256 values match the published sums, and the sums file matches the prepared one
- **AND** the roadmap, log and OpenSpec record completion only after this verification

<a id="scenario-ошибка-после-публикации"></a>

#### Scenario: Error after publication

- **WHEN** a public asset is unavailable or its checksum does not match
- **THEN** the release is not declared successfully completed until correction and reverification
- **AND** the log retains the specific error rather than a pass result

<a id="requirement-единственный-поставляемый-интерфейс-приложения"></a>

### Requirement: Sole distributed application interface

The project SHALL distribute the desktop application through the `csv-workbench` command. Sources and wheels SHALL NOT contain a terminal client, the `csv-workbench-tui` command or a `tui` extra. Runtime and test helpers SHALL NOT require Textual/pywinpty; CI SHALL check the entire remaining desktop/backend suite and standalone builds on four platforms.

<a id="scenario-установка-актуального-проекта"></a>

#### Scenario: Install the current project

- **WHEN** the user installs the project with the desktop extra
- **THEN** the sole application command is `csv-workbench`, opening the desktop interface
- **AND** the wheel contains no terminal modules and declares no TUI dependencies or extra

<a id="scenario-проверка-после-удаления-tui"></a>

#### Scenario: Verification after TUI removal

- **WHEN** CI runs on current main
- **THEN** the complete remaining pytest suite and standalone Windows/Linux/macOS Intel/ARM64 builds pass the existing desktop smoke checks
- **AND** the separate terminal workflow and terminal helper scripts are absent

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

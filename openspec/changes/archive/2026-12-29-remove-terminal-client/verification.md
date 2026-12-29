<a id="проверка-remove-terminal-client"></a>

# remove-terminal-client verification

**Complete: removal is implemented and pushed to main, and CI for the exact implementation commit passed on all four platforms.** Apple Silicon completed successfully in attempt 5 on December 29, 2026; task 2.3 is now closed. Earlier runner-capacity cancellations and the separate failed local native ARM check remain recorded below.

<a id="объём"></a>

## Scope

At the owner's explicit request, five TUI modules, seven terminal test modules, the `csv-workbench-tui` command, the `tui` extra, Textual/pywinpty, two helper scripts and the dedicated workflow were removed. The lockfile was cleaned of nine TUI-only dependencies without updating other package versions. README, roadmap and OpenSpec context describe the desktop application. Shared CSV algorithms did not change; new 5/20-million-row benchmarks were not required.

`defer-terminal-open-validation` was archived as cancelled, with its full-CI task unfinished. Its earlier macOS jobs did not obtain a hosted runner, and its retry was stopped after the owner's decision to remove TUI. That historical report does not claim a successful matrix and is not closed as successful by this removal check.

<a id="локальные-результаты-2026-12-29-apple-silicon"></a>

## Local results (2026-12-29, Apple Silicon)

- Full remaining desktop/backend pytest suite: **1310 passed, 52.88 s**, including native macOS regressions.
- Desktop entry/packaging contract: 12 passed; checks the sole entry point, absence of the TUI extra/dependencies and the existing missing-Qt diagnostics.
- Ruff `check src tests scripts`, `uv lock --check --offline` and `git diff --check`: passed.
- The final wheel was built. Its METADATA and entry points expose only `csv-workbench`; terminal modules, the `tui` extra, Textual and pywinpty are absent. [Package check](package-check.json).
- `.venv` was synchronized with desktop/dev/build: Textual/Rich and the remaining TUI dependency closure were removed, and `.venv/bin/csv-workbench-tui` is absent. Generated `build/terminal*`, `dist/terminal` and terminal bytecode were removed.
- Independent review of runtime/packaging/lock/workflow confirmed that the desktop extra and platform-specific Qt pins were preserved. The desktop workflow runs the full remaining pytest suite without obsolete ignore rules.

<a id="дополнительная-локальная-arm-сборка"></a>

## Additional local ARM build

A local Apple Silicon bundle was built from the same code. Bundle version 0.2.1, signature verification and ordinary frozen smoke passed. The full build failed in native Accessibility smoke: WindowDeactivate/ApplicationInactive occurred during editing, the editor closed, and the visible/focused-editor assertion failed. One separate retry on the same binary also lost focus. Independent diff review confirmed that desktop UI, Accessibility, the build script and Qt pins were unchanged; only the missing-Qt hint in a branch not executed when Qt is present had changed.

This remains a **failed local native ARM check**; the cause of the deactivation is unknown. Desktop runtime logic did not change during TUI removal. Successful source/frozen checks in CI on both macOS architectures independently satisfy the required CI acceptance; they do not erase the local result or establish that its unknown cause was fixed.

## CI

Final evidence snapshot: **2026-12-29T07:47:26+00:00**.

Implementation commit: `61b822c1c008523efae2064b5b898052dd278a7d`. [Desktop CI, attempt 5](https://github.com/wa-pis/csv-workbench/actions/runs/52380416451/attempts/5) completed with overall **success** for this exact SHA. [Machine-readable summary](ci-summary.json).

| Platform | Tests | Pytest time | Standalone build and smoke |
| --- | --- | --- | --- |
| Linux x64 | 1309 passed, 1 skipped | 108.00 s | [success, artifact](https://github.com/wa-pis/csv-workbench/actions/runs/52380416451/artifacts/18086511190) |
| Windows x64 | 1308 passed, 2 skipped | 216.66 s | [success, artifact](https://github.com/wa-pis/csv-workbench/actions/runs/52380416451/artifacts/18086057685) |
| macOS Intel | 1310 passed | 350.98 s | [success, artifact](https://github.com/wa-pis/csv-workbench/actions/runs/52380416451/artifacts/18084404500) |
| macOS Apple Silicon | 1310 passed, no skips | 131.92 s | [success, artifact](https://github.com/wa-pis/csv-workbench/actions/runs/52380416451/artifacts/18125017442) |

Windows, Linux and Intel results and artifacts were retained from their successful original jobs; only unsuccessful ARM was rerun. Their original source job IDs and artifact sizes/digests are preserved in the summary, with the inherited job IDs for attempt 5 recorded separately. All four artifacts exist, are unexpired at verification time and report this exact source SHA. GitHub's artifact ZIP digests and sizes were checked against metadata; this check does not claim a new download or GUI acceptance of the packages. The dependency-graph workflow for this SHA also passed.

### Apple Silicon acceptance

Job `162329809405` obtained runner `GitHub Actions 1000067111` at `07:42:05Z` after entering the queue at `07:29:59Z`, and completed at `07:45:37Z`. The full suite passed with no skips, including `tests/test_macos_accessibility.py`. PyInstaller targeted `arm64`; the standalone build, ordinary frozen smoke, native frozen Cocoa, bundle version **0.2.1**, code-signature verification and artifact upload all passed.

Frozen Cocoa recorded 16 native walks, 9 editor attempts and 303 focus records, with an active CSV worker, cancellation, fixture/table cleanup and observer shutdown. These are native CI checks, not a new manual GUI or VoiceOver run.

Artifact `18125017442` is `csv-workbench-macOS-ARM64`, **89352153 bytes**. The GitHub artifact ZIP digest is `sha256:c112670e42e505e3bda3ee1876fe6eed4fabf6275a6010cf6f1836a5680bc72f`. This digest applies to the GitHub wrapper, not the inner desktop archive.

### Queue and retry history

| Attempt | ARM job | Outcome |
| --- | --- | --- |
| 1 | `162019199655` | Queued from December 28, `20:35:38Z`; manually cancelled at `20:55:59Z` after over 20 minutes without a runner or steps, then rerun separately. |
| 2 | `162031082506` | GitHub cancelled at December 28, `21:13:56Z`; no runner or steps. |
| 3 | `162299355260` | GitHub cancelled at December 29, `06:40:51Z`; no runner or steps. |
| 4 | `162307953806` | GitHub cancelled at December 29, `06:57:53Z`; no runner or steps. |
| 5 | `162329809405` | Executed and passed on December 29, `07:45:37Z`. |

For attempts 2–4, GitHub reported failure to acquire a hosted runner and an ARM capacity notice. Application code did not run in those cancelled ARM jobs. Attempt 5 resolves the outstanding CI check without weakening smoke tests, changing runner labels or changing the tested source commit.

The closure changes documentation only. Subsequent commits since `61b822c` updated documentation, specification wording and package descriptions/URLs; runtime code, tests, build scripts, workflows and dependency versions are unchanged. No new public release or manual GUI acceptance was performed.

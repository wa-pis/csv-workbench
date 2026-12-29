<a id="1-удаление"></a>

## 1. Removal

- [x] 1.1 Record the decision to retire TUI and cancel the previous stage.
- [x] 1.2 Remove the runtime, entry point, extra and dependencies, and clean the lockfile.
- [x] 1.3 Remove terminal tests, helper scripts and workflow; retain the full desktop CI suite.
- [x] 1.4 Update README, roadmap, OpenSpec context and the specification contract.

<a id="2-проверка-и-завершение"></a>

## 2. Verification and closure

- [x] 2.1 Run desktop/backend tests, Ruff and lock checks, and verify a wheel without TUI.
- [x] 2.2 Commit the implementation and push it to main.
- [x] 2.3 Confirm CI on all four platforms. [Attempt 5 for exact `61b822c`](https://github.com/wa-pis/csv-workbench/actions/runs/52380416451/attempts/5) passed Windows, Linux, Intel Mac and Apple Silicon, including required standalone, source/frozen Cocoa, version/signature and artifact checks. Preserve the earlier local native ARM focus failure separately in the report.
- [x] 2.4 Archive the removal implementation, retire the terminal capability, and finalize the roadmap and report with confirmed four-platform CI and the historical verification limits.

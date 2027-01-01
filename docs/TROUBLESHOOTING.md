<a id="устранение-проблем"></a>

# Troubleshooting

[CSV Workbench](../README.md) · [User guide](USAGE.md) · [Development and builds](DEVELOPMENT.md)

<a id="проверка-скачанного-пакета"></a>

## Verify a downloaded package

Download the archive for your OS and architecture from the [public v0.4.0 release](https://github.com/wa-pis/csv-workbench/releases/tag/v0.4.0). Compare its SHA-256 with [SHA256SUMS](https://github.com/wa-pis/csv-workbench/releases/download/v0.4.0/SHA256SUMS), then extract the entire archive. The standalone packages include Python and the required dependencies; you do not need to install Python separately.

macOS 14 or later is required. The application is not notarized by Apple. Linux requires a desktop environment and Qt system libraries; the packages used on Ubuntu are listed in the [desktop workflow](../.github/workflows/desktop.yml).

<a id="запуск-из-исходников-и-qt"></a>

## Run from source and install Qt

Run the application from the project root with Python 3.12+ and the desktop dependencies:

```sh
uv sync --locked --python 3.12 --extra desktop
uv run --locked --extra desktop csv-workbench
```

On macOS, stable PySide6-Essentials and shiboken6 **6.12.1** from PyPI are pinned with the fix for the [table Accessibility interface ownership bug](https://qt-project.atlassian.net/browse/QTBUG-149612). The temporary snapshot is no longer used. Run `uv sync --locked --extra desktop` to install the pinned versions; CI runs required native regressions against both source and standalone builds on both macOS architectures.

<a id="accessibility-и-voiceover-на-macos"></a>

## Accessibility and VoiceOver on macOS

For wide CSV files on macOS, Accessibility exposes a group of visible cells (up to 512 per view) so traversing the table does not block the interface. Cells report their row, column, value, and selection; the editor is exposed separately. Navigate with the arrow keys and press Enter to edit. VoiceOver table navigation may differ from a standard AXTable; the full VoiceOver workflow has not yet been verified.

Native Accessibility regression checks cover specific scenarios and do not replace testing with a screen reader.

<a id="журналы-запуска-завершения-и-сбоев-macos"></a>

## macOS startup, shutdown, and crash logs

[macOS lifecycle logging](../openspec/changes/archive/2026-12-09-diagnose-macos-app-lifecycle/proposal.md) is included in public packages starting with v0.2.1; v0.2.0 packages do not contain it. On macOS, each launch creates `~/Library/Logs/CSV Workbench/run-<pid>-<random>/` with `events.jsonl` for startup/shutdown stages and Python exceptions, plus `native-fault.log` for native-fault evidence available through faulthandler. To find the logs, choose **Go → Go to Folder…** in Finder and enter `~/Library/Logs/CSV Workbench/`; both files from the relevant run are needed for investigation.

The log records timestamps, PID, version/architecture, and Python/entrypoint paths; exceptions contain their type and stack locations without messages, source lines, or locals. Launch arguments, CSV paths, SQL, and cell values are not recorded. Ten old inactive runs and all active runs are retained; an inaccessible log directory must not prevent the application from working.

If faulthandler was already enabled, its handler and output are preserved without redirection or disabling; startup records `native_fault_capture=False`, `faulthandler_preexisting=True`, and native output is not attributed to the new file.

Returning from the main function is recorded separately: background workers may still keep the process alive. `process_exit` with `phase=atexit` only means atexit was reached, not that the OS process has already ended. A missing `process_exit` alone does not prove a crash: the record may also be absent after SIGKILL, power loss, or a failure before Python starts. The log helps gather facts if the macOS message appears again; the cause of the earlier system message remains unknown.

<a id="диагностика-клавиатуры-на-macos"></a>

## Keyboard diagnostics on macOS

Before launching, set `CSV_WORKBENCH_KEY_LOG` to a JSONL log path. Diagnostics are disabled by default. For example, with an extracted build in the current directory:

```sh
CSV_WORKBENCH_KEY_LOG=/tmp/csv-keyboard.jsonl ./csv-workbench.app/Contents/MacOS/csv-workbench
```

Open a CSV, select a cell, and press Shift+F10; repeat in the inline cell editor. The log contains Qt/native codes, modifiers, focus/receiver classes, shortcut ambiguity, and the stages `cell_menu_requested`, `cell_menu_target`, `cell_menu_opening`, and `cell_menu_closed`. Event text, CSV paths, and cell values are not recorded. Ordinary key codes are diagnostic data too: enable recording only for the check. The size limit is 1 MiB plus one `.1` backup; the directory must exist. A log-open error is written to stderr and does not prevent startup.

To compare event delivery, also press the down arrow. If F10 is absent while other events arrive, the problem occurs before Qt shortcut handling. `Shortcut` with `ambiguous=true` indicates a shortcut conflict; `cell_menu_target` with `valid=false` means there is no target cell. `cell_menu_opening` and events received by `QMenu` confirm the popup is working even when a main-window screenshot or Accessibility snapshot does not show it.

<a id="данные-и-длительные-операции"></a>

## Data and long-running operations

If columns or text look wrong, reopen the file through **Open CSV** and check the delimiter, encoding, quote character, and header setting in the preview. **Open Recent** reuses the last format settings, so use the regular open dialog to change them.

Use **Cancel** for a long-running operation. Heavy tasks from different tabs run one at a time; the status bar also shows queued work. Memory and temporary disk usage depend on the file and operation: see [large-file behavior and limits](USAGE.md#large-files-background-operations-and-temporary-disk) and [benchmarks](../BENCHMARK.md).

If the file changed externally, use **Reload from Disk**. Finish or cancel an active cell edit first; the [user guide](USAGE.md#changes-made-by-another-program) describes how unsaved edits are protected.

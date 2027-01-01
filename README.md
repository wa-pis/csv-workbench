# CSV Workbench

A desktop CSV and TSV editor for large files: open data as a table, find the rows you need, edit values, and save the result. Data is processed locally on Windows, Linux, and macOS.

<a id="возможности"></a>

## Features

- **Open CSV/TSV.** Delimiter and encoding detection, format preview, custom delimiters, quote characters, headerless files, and format presets.
- **Analyze the whole file.** AND/OR operator filters and value lists, typed multi-column sorting, column profiles, unique values with frequencies, and search across the current result, including rows that have not been loaded yet.
- **Charts.** Bar and line group aggregates and typed histograms over the whole current view, including edits; cancellable calculation and PNG export. See [chart workflows](docs/USAGE.md#visualize-the-current-view).
- **Edit data.** Cells, ranges, rows and document columns; reviewed CSV/TSV paste; literal/regex find and replace; value transformations and completion; a JSON/XML editor; Undo/Redo; and a review of unsaved changes. NULL and empty strings remain distinct.
- **SQL.** Run one `SELECT` against the entire saved CSV, open results in separate tabs, use completion and query history, and export the complete result.
- **Work with the table.** Find commands and shortcuts with Find Action, search and manage columns, pin fields, navigate with the keyboard, format numbers/dates and wrap text, use a record panel, validate column types, and calculate selection aggregates.
- **Work with several files.** Tabs, saved workspace layouts and settings, comparison of saved CSV files, protection for edits when a file changes externally, and crash recovery.

The table loads rows as you scroll. Heavy operations run in the background and can be cancelled while you continue switching between tabs.

v0.4.0 adds Find Action, an extended column manager, document-column editing with Undo/Redo and recovery, per-column display formats, and full-view charts with PNG export. See the [release notes](docs/releases/v0.4.0.md) and [user guide](docs/USAGE.md).

Development toward v0.5 adds [previewed split, combine and calculated document columns](docs/USAGE.md#derive-document-columns-v05-development) with disk-backed Undo/Redo, and extended [saved-file comparison](docs/USAGE.md#compare-saved-csv-files) with composite keys, renamed/ignored field mappings and complete difference export. Both stages have completed four-platform CI and 5/20-million-row measurements: [derived-column verification](openspec/changes/archive/2027-01-01-derive-csv-columns/verification.md), [comparison verification and resource limits](openspec/changes/archive/2027-01-01-extend-csv-comparison/verification.md). These changes are available from the source checkout; the public packages below remain v0.4.0.

The source checkout also includes [Transpose View](docs/USAGE.md#transpose-the-complete-current-view-v05-development): read-only navigation through the entire filtered/sorted edited selection with bounded record/field windows. [Verification is complete](openspec/changes/archive/2027-01-01-transpose-csv-view/verification.md), including four-platform CI and prepared 5/20-million-row navigation checks; the original buffered Transpose Selection remains available.

<a id="скачать-v021"></a>
<a id="download-v030"></a>
<a id="download-v040"></a>

## Download v0.4.0

**The current public release is v0.4.0, published on January 1, 2027.** The standalone packages do not require a separate Python installation.

[GitHub Release v0.4.0](https://github.com/wa-pis/csv-workbench/releases/tag/v0.4.0) · [Release notes](docs/releases/v0.4.0.md) · [SHA256SUMS](https://github.com/wa-pis/csv-workbench/releases/download/v0.4.0/SHA256SUMS)

| Platform | Download | Launch |
| --- | --- | --- |
| Windows x64 | [ZIP](https://github.com/wa-pis/csv-workbench/releases/download/v0.4.0/csv-workbench-v0.4.0-windows-x64.zip) | Extract the entire archive and run `csv-workbench.exe`. |
| Linux x64 | [TAR.GZ](https://github.com/wa-pis/csv-workbench/releases/download/v0.4.0/csv-workbench-v0.4.0-linux-x64.tar.gz) | Extract the archive and run `./csv-workbench` from the extracted directory. |
| macOS Intel | [ZIP](https://github.com/wa-pis/csv-workbench/releases/download/v0.4.0/csv-workbench-v0.4.0-macos-x64.zip) | Extract the ZIP and open `csv-workbench.app`. |
| macOS Apple Silicon | [ZIP](https://github.com/wa-pis/csv-workbench/releases/download/v0.4.0/csv-workbench-v0.4.0-macos-arm64.zip) | Extract the ZIP and open `csv-workbench.app`. |

After downloading, compare the archive's SHA-256 with the published `SHA256SUMS`. See [troubleshooting](docs/TROUBLESHOOTING.md) for system requirements and launch help.

<a id="быстрый-старт-из-исходников"></a>

## Quick start from source

You need Python 3.12+ and uv. From the project root:

```sh
uv sync --locked --python 3.12 --extra desktop
uv run --locked --extra desktop csv-workbench
```

Click **Open CSV** or drag a CSV/TSV file into the window, check the format preview, and open the file. Column headers provide filters and sorting; statistics appear at the bottom of the window. See the [user guide](docs/USAGE.md) for workflows and keyboard shortcuts.

<a id="сохранение-и-экспорт"></a>

## Save and export

| Command | Result |
| --- | --- |
| **Save / Save As…** | Saves the complete edited document: all rows in source order and all effective document columns, regardless of filters, view ordering or hidden columns. |
| **Export CSV… / Export JSON… / Export Markdown…** | Exports the whole current result with filters, sorting, selected columns, and edits, including rows that have not been loaded yet. |

A session file stores tabs and view settings; it does not contain unsaved edits. Use **Save / Save As…** to write the data.

<a id="большие-файлы"></a>

## Large files

For CSV files with millions of rows, the application uses a bounded table buffer and temporary data on disk. Full sorting, unique-value queries, SQL, and bulk-edit history require additional time and space. Peak memory depends on row width, the operation, and the number of open files; an engine memory budget is not a hard limit on the whole application's RAM.

[Benchmarks for 5 and 20 million rows and wide CSV files](BENCHMARK.md) include elapsed time, RAM, temporary disk usage, and test conditions. See the [user guide](docs/USAGE.md#large-files-background-operations-and-temporary-disk) for practical limits.

<a id="документация"></a>

## Documentation

- [User guide](docs/USAGE.md): opening files, filters, SQL, edits, sessions, and export.
- [Troubleshooting](docs/TROUBLESHOOTING.md): launch issues, Qt, logs, and macOS Accessibility limitations.
- [Development, testing, and standalone builds](docs/DEVELOPMENT.md).
- [Roadmap](ROADMAP.md) and [OpenSpec specifications](openspec/).
- [v0.4.0 release notes](docs/releases/v0.4.0.md) and [published package verification](docs/releases/v0.4.0-verification.md).

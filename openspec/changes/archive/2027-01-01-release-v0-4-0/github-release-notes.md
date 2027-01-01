# CSV Workbench v0.4.0

This desktop release makes commands easier to find, improves navigation through wide tables, adds document-column editing and display formats, and visualizes the complete current CSV view. Data stays local; Save writes the whole edited document, while Export View follows the current selection.

## What's new

- **Find Action.** Press Command+Shift+A on macOS or Ctrl+Shift+A on Windows/Linux to find commands by name or menu path, see their shortcuts and run them for the active CSV, SQL or Unique tab. Unavailable commands show a reason. Searching commands reads metadata without scanning CSV data.
- **Extended column manager.** Search known columns, inspect validation and sort interpretations, jump to a column, pin fields, reorder matching columns with the keyboard, and show or hide matching fields together. Layout changes remain separate from the saved document schema.
- **Edit document columns.** Add, rename, duplicate and delete columns with shared disk-backed Undo/Redo and crash recovery. Rename retains field bindings; deletion previews dependent settings. Duplication includes effective values from every document row, regardless of filtering, visibility or loaded rows. Save persists the complete edited schema and document.
- **Column display formats.** Choose integer, fixed-decimal or date presentation, optional thousands separators and bounded text wrapping. Settings follow column identities through schema history and saved sessions. Formatting changes appearance only: editing, copy, filters, sorting, Save and export retain original values, including leading zeros and the distinction between NULL and an empty string.
- **Full-view charts and PNG export.** Open a chart beside the table with **Edit → Visualize CSV View…**. Bar and line charts aggregate groups across the complete filtered view, including unsaved edits and unloaded rows. Typed histograms show distributions. Calculation runs in the background, can be cancelled and rejects obsolete results. Export an accepted current chart to PNG with its scope and calculation notes.

The five feature stages have unit/Qt regressions and exact-SHA four-platform CI. Data-heavy schema and chart stages also have independently checked 5/20-million-row narrow and byte-wide measurements, with separate thousands-column fixtures. See the [user guide](https://github.com/wa-pis/csv-workbench/blob/main/docs/USAGE.md), [roadmap](https://github.com/wa-pis/csv-workbench/blob/main/ROADMAP.md) and [benchmark reports](https://github.com/wa-pis/csv-workbench/blob/v0.4.0/BENCHMARK.md) for workflows, measured populations and resource limits.

## Packages

Standalone packages target Windows x64, Linux x64, macOS Intel and Apple Silicon. No separate Python installation is needed. The release includes the four archives and `SHA256SUMS`; compare the archive's SHA-256 after downloading and extract the whole package. [Download and launch instructions](https://github.com/wa-pis/csv-workbench#download-v040) describe each platform.

Release delivery verifies the exact versioned candidate, four-platform source/frozen/native CI, original Actions artifact provenance, executable architecture, embedded version, macOS bundle signatures and fresh public downloads. Automated packaging checks are separate from manual GUI or VoiceOver acceptance.

## Limits

- Charts retain at most 1,000 groups. Excessive cardinality is rejected unless you explicitly select top 1,000 groups by count; reduced charts report omitted groups and rows. Integer/Number/Date histograms use at most 64 equal-frequency bins, keeping equal typed values together. They are not equal-width density plots.
- Chart counts are exact; numeric chart aggregates use approximate DOUBLE arithmetic. Line points use equally spaced ordered categories rather than proportional numeric/date intervals. NULL, empty and invalid exclusions are reported separately. Display formatting does not affect chart calculations.
- Schema changes must be saved before writing a bound session/workspace. Sessions contain settings, not unsaved values or schema history. Headerless files retain their headerless format: custom field names are live/recovery aliases and are not written as a header. SQL text is never rewritten by column changes.
- Large operations need temporary disk, and the engine's 512 MiB connection budget is not a hard limit on whole-process RAM. Measurements are observations for the documented fixtures, not universal throughput or memory guarantees.
- macOS requires 14 or later; the application is not notarized by Apple. Linux requires a graphical session and the documented Qt system libraries. No new manual GUI, operating-system clipboard, full VoiceOver or macOS 14 execution acceptance is claimed for these release packages.

## Verification

Release candidate: `041291bc22ba501d81d326e2c66866d2dd1b8930`. [Four-platform CI](https://github.com/wa-pis/csv-workbench/actions/runs/53112524478). [Release verification](https://github.com/wa-pis/csv-workbench/blob/main/docs/releases/v0.4.0-verification.md).

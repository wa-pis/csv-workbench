<a id="руководство-пользователя"></a>

# User guide

[CSV Workbench](../README.md) is a local desktop application for CSV and TSV files. See the [README](../README.md) for standalone packages and running from source, and [troubleshooting](TROUBLESHOOTING.md) for launch help and logs.

- [Opening files and formats](#opening-files-and-formats)
- [Tabs and sessions](#tabs-and-sessions)
- [Find Action](#find-action)
- [Navigation](#navigation-and-table-layout), [selection](#selection-and-context-menu), and [filters](#filter-and-sort-the-whole-csv)
- [Editing and Undo/Redo](#editing-and-undoredo), [find and replace](#find-and-replace)
- [Types and NULL](#column-types-null-and-validation), [aggregates](#selection-aggregates)
- [Save and export](#save-save-as-and-view-export), [SQL](#sql-and-reusable-queries), and [file comparison](#compare-saved-csv-files)
- [External changes](#changes-made-by-another-program) and [recovery](#crash-recovery)
- [Large files and temporary disk](#large-files-background-operations-and-temporary-disk)

<a id="открытие-файла-и-формат"></a>

## Opening files and formats

Click **Open CSV** and choose a CSV or TSV file, or drag one file into the application window. The dialog suggests a delimiter (comma, semicolon, or tab) and previews up to 10 rows. To change the delimiter manually, choose **Custom…** and enter one printable ASCII character, such as `|` or `:`. Under **Quote character**, you can replace the double quote with another printable ASCII character, such as an apostrophe. **Encoding** lets you select an encoding manually. The preview updates when settings change. If the first record contains data, clear **First record contains column names**. Encoding is detected automatically: UTF-8, UTF-16/32 with a BOM, or a likely Windows-1251, Windows-1252, KOI8-R, or CP866 encoding.

**File → Open Recent** lists pinned files first, followed by up to 10 other recent files. In **Manage Recent Files…**, you can pin or unpin a file, remove one entry, or clear unpinned history. These actions change only the list. Choosing a file opens it immediately with its last delimiter, encoding, quote character, and header setting. To choose another format, open the file through **Open CSV**.

<a id="пресеты-открытия-и-экспорта"></a>

### Open and export presets

To reuse a format, click **Save Preset…**, enter a name, and choose it from the **Preset** list next time. The application keeps separate open and export lists between launches. Choosing an open preset updates the preview immediately. Under **Manage…**, you can rename or delete the selected preset, make it the default, or clear that default. The default preset is applied whenever the corresponding dialog opens.

To transfer presets to another computer, choose **Manage… → Export Presets to JSON…**. The file contains both lists and both default assignments. **Import Presets from JSON…** merges the lists and uses the defaults from the file. Presets absent from the file stay in the lists. If names conflict, the application lists them and asks for confirmation before replacing them; declining cancels the entire import.

<a id="вкладки-и-сессии"></a>

## Tabs and sessions

Each new file opens in a separate tab. Switching tabs preserves filters, sorting, and unsaved edits. An asterisk in the tab title marks edits; before closing it, the application asks whether they may be discarded. Opening an already-open file switches to its tab. To change that file's format, close the tab and open the file again.

The **Session** menu lets you save or open a `.csvsession` file. It stores the absolute CSV path, open format, and view settings. If the CSV is moved, the session cannot open it at the old path.

Save document-column changes before saving a session/workspace. New sessions verify saved column names and order when reopening; incompatible files produce an error. Sessions contain no unsaved values or schema history. Older session files remain supported.

**Session → Save workspace…** stores all open tabs in one `.csvsession`: their order, active tab, file formats, and each table's view settings. Drag tabs to reorder them. **Restore workspace…** replaces the current window after all files have opened successfully. Cancellation or an error leaves the current tabs open. Unsaved cell edits are not included in the session file; use **Save** or **Save As…** for them.

## Find Action

Press **Command+Shift+A** on macOS or **Ctrl+Shift+A** on Windows/Linux to find an application command. You can also choose **Actions → Find Action…** at the right of the tab bar, or **Edit → Find Action…** in a CSV tab.

Type words from the command name or menu path, such as `Save As`, `Edit Undo` or `SQL`. Matching ignores case and supports Unicode. Results show the command's location and its native shortcut, when assigned. Up/Down selects a result; Enter, double-click or **Run** executes it once. Escape closes the palette and restores focus. Disabled commands remain visible with a reason and cannot run.

The palette belongs to the tab that opened it. CSV and Unique views share their existing menus and toolbar availability; Unique remains read-only and offers **Back to CSV**. SQL result tabs offer their own Find, Go to Row, Export and Cancel commands, plus workspace tab actions. Switching or closing the originating tab dismisses its palette. Availability is checked again before execution, and normal Save/confirmation protections still apply.

Command search reads only application metadata, even on a large CSV. It does not scan values or start a data operation until you run a command. Individual recent-file paths and ephemeral header/cell menu entries are outside this initial catalog; use their existing menus. Cell editors retain their normal focus-out behavior; searching does not write query text into a cell, and dismissing the palette does not undo a previously committed edit.

<a id="навигация-и-представление-таблицы"></a>

## Navigation and table layout

New rows load automatically as you scroll down. The bottom of the window shows file size, total record count, and the number of rows already loaded.

Arrow keys, Tab/Shift+Tab, and Page Up/Down navigate across buffer boundaries by loading rows. Home/End move to the beginning/end of the current result.

**Edit → Go to Row…** (`⌘G` on macOS, `Ctrl+G` on Windows and Linux) selects a row by number in the current result. Numbering starts at 1 and follows filters and sorting. You can enter `column:row`, such as `2:1000`; the column number is its current position in the table.

In the header context menu, **Pin Column Left** keeps a column at the left during horizontal scrolling; **Unpin Column** releases it. Pinning is saved in the session and does not affect export order. **Hide Column** hides a column, and **Manage Columns…** lets you find and show it again. Drag a header to reorder columns. The layout is saved in the session and used for export; Save uses document column order rather than header layout.

### Manage columns

**Edit → Manage Columns…** lists all known fields, including hidden ones, with visibility and pin checkboxes. **Validation / NULL** shows the configured type and NULL policy; **Sort Values As** shows the separate sort interpretation. These are existing settings, not inferred types; use **Column Types / Validation…** or the header's **Sort Values As** menu to change them.

Search by name, then press Enter or **Go to Column** to navigate at the current result row. A hidden target offers **Show and Go**, which reveals it when activated. Up/Down in the search field selects a result. **Move Up/Down** or **Alt+↑/↓** (Option on macOS) swaps the selected field with the previous/next matching field; fields outside the search keep their list positions. Pinned fields still appear as a left prefix in configured order, independently of export order.

**Show Matching / Hide Matching** affects only names matching the current search; an empty search matches all fields. Hiding the final visible field is rejected without changing any of the attempted fields. Hidden pins remain remembered. Visibility, pins and order are staged until **Apply** or **Go**; **Cancel/Escape** discards them. These operations preserve filters, sorting, unsaved edits and the current result row; hiding the current field selects a nearby remaining one. Switching to another tab while an accepted background refresh runs does not move focus back.

Searching, inspecting and staging uses only known column metadata, including on very wide files. Pinning and navigation to a visible field do not rebuild the data query. Applying changed projection/order may refresh the full sorted selection in the background; the existing **Cancel** control stops it and leaves the accepted view available. Layout is retained in sessions and recovery for unsaved edits, while Save keeps every effective document column and row regardless of visibility.

<a id="текст-транспонирование-и-карточка-строки"></a>

### Text, transpose, and the record panel

The **Table / Text** switch shows the table or the saved file's original text. Text is read-only and limited to the first 128 Ki characters; it uses the encoding selected when opening the file. Filters and unsaved edits are not included in the text. Switching to Text again refreshes the preview from disk.

**Edit → Transpose Selection…** opens the selected rectangular range transposed: fields vertically and records horizontally. This view is available for rows already loaded and is limited to 10,000 cells; it includes edits and does not change the source table.

#### Transpose the complete current view (v0.5 development)

From a source checkout, **Edit → Transpose View…** opens a separate read-only window over every row of the current CSV selection. It includes filters, typed sorting and unsaved cell, row and document-column edits, including rows not loaded in the ordinary table. Only visible fields appear, in table order with pinned fields first. Horizontal record labels and **View row** use positions in the current filtered/sorted result, starting at 1; vertical labels name fields. Opening, navigating and closing this viewer preserve the ordinary table's position, selection and settings.

The first preparation runs in the background and can scan the whole effective selection and use temporary disk. After that, navigation reads an independent prepared snapshot. At most **32 records × 64 fields** are buffered for display. **Previous/Next 32 Rows** and **Previous/Next 64 Fields** move either axis. Enter a one-based **View row** and **Field**, then press **Go to Row / Field** to reach unloaded data directly. Arrow keys cross window boundaries; Home/End reach the first/last record in the current field, Ctrl/⌘+Home/End reach the first/last cell, and Page Up/Down move by a field window. Large row numbers are accepted without a 32-bit spin-box limit.

Values are raw text previews: number/date display formats are not applied here. `NULL` and `""` distinguish missing values from empty strings; tooltips also identify literal `NULL` text. Each retained preview is capped at 4,096 Unicode characters, with shorter displayed text/tooltips and an explicit truncation notice. This changes presentation only. The physical Qt model and Accessibility exposure are bounded; complete column metadata and prepared disk storage still depend on the input.

Document edits, Undo/Redo, filters, sorting and visible-column layout invalidate the old context and refresh once the document is ready. Make edits through the ordinary table or existing editors. External source changes pause the viewer until the document is safely reloaded. **Stop** cancels preparation/loading; **Refresh** retries. Closing cancels owned work and releases temporary storage after active readers finish. The viewer is transient and is unavailable for SQL and Unique result tabs. Public v0.4.0 packages retain the buffered-selection command.

**Edit → Record View…** opens a side panel for the current row, with search by field names and values. Values can be edited with shared Undo/Redo; **Set NULL / Set Empty** distinguish missing and empty text. **Previous / Next** move between rows in the current result, including unloaded rows, while preserving filters and sorting. The panel follows the current record and shows only visible columns in table order, including pinned columns. A wide row uses a virtual table rather than one widget per field. The panel is read-only during loading and in the unique-values view.

<a id="фильтры-и-сортировка-всего-csv"></a>

## Filter and sort the whole CSV

The header arrow cycles through ascending, descending, and no sorting. Hold Alt (Option on macOS) to keep other sort keys; the number beside the arrow indicates priority. The **F** button opens a column filter, and a dot marks an active filter. In **Selection…**, you can add several substring conditions, choose **All conditions (AND)** or **Any condition (OR)**, and set sorting and visible columns. Filters also apply to **Unique values…** and export.

**Apply** applies the view to the whole file; **Reset** restores the original view.

Right-click a cell → **Filter by** to add an exact **Equals this value** or **Does not equal this value** condition. It applies to the whole result, including frequency counts and export. You can remove individual conditions in **Selection…**. Empty values are distinct from the text `NULL`.

### Filter with explicit operators

Choose **F → Add condition…**, or add an operator condition in **Selection…**. Choose a column, its interpretation and an operator. This type applies only to that condition; it does not change validation rules, sorting types or the stored text.

| Condition type | Comparisons |
| --- | --- |
| Text | Contains, does not contain, starts with, ends with, equals, does not equal |
| Integer / Number / Date | Equals, does not equal, greater/less than, inclusive comparisons and between |
| Boolean | Equals and does not equal |
| Every type | Is NULL, is not NULL, is empty, is not empty |

**Between** includes both bounds. Integer and Number use exact comparisons, including large integers and decimal/exponent notation; Number must be finite. Dates require real `YYYY-MM-DD` dates (years 0001–9999); Boolean accepts `true`/`false` in any letter case. Whitespace is preserved. Invalid typed operands or reversed bounds keep the dialog open and leave the accepted view unchanged.

Ordinary comparisons, including does-not-equal and does-not-contain, exclude NULL. Typed comparisons also exclude empty or invalid values. **Is empty** matches only the empty string; **Is not empty** excludes both NULL and empty. The text `NULL` is ordinary text. Existing cell-menu exact inequality retains its earlier NULL-safe behavior.

Text equality is case sensitive. Contains, does-not-contain, starts-with and ends-with use simple Unicode lowercase matching, consistently with existing search. `%`, `_`, quotes and backslashes are literal characters. An explicitly entered empty substring matches every non-NULL string; an untouched blank legacy contains row remains ignored.

Operator conditions join substring and exact conditions in the selected **AND / OR** group. Value lists remain additional AND constraints. Filters include unloaded rows and unsaved edits and apply to frequencies, choices, search and export. Value choices ignore only their own value list, retaining same-column operator conditions. **Clear filters for this column** removes all condition families for that column. Conditions persist in sessions and recovery; Save continues to write the whole edited CSV in original order. Preparation runs in the background and can be cancelled.

### Sort numbers, dates and booleans

Available in v0.3.0. Text remains the default sorting mode.

Right-click a column header → **Sort Values As** → **Text**, **Integer**, **Number**, **Date** or **Boolean**. Then click the sort arrow. Choosing a type for an unsorted column remembers the preference; changing the type of an active key recalculates the whole view in the background. **Selection… → Sort values as** changes the primary key's type. Alt/Option still adds other sort keys, each with its own type.

Text is the default. Integer compares signed whole numbers exactly, including integers beyond floating-point precision. Number accepts decimal/exponent notation and compares exact decimal values, so `2`, `10`, `100` sort by value. Date accepts real calendar dates in `YYYY-MM-DD` form (years 0001–9999). Boolean accepts `true` and `false` in any letter case. Spaces are not stripped automatically; non-finite numbers are invalid.

For every non-text key, valid values come first in the chosen direction, then invalid nonempty text in ascending text order, empty strings, and NULL. This tail stays last for descending sorts too. Later keys break ties; otherwise original row order is retained. Text keeps its existing text ordering with NULL last.

Sorting includes all matching rows and unsaved edits, even outside the loaded buffer. It preserves raw values and leading zeros: `01`, `1.0` and `1e0` can compare equally as Number while remaining different text. Export follows the sorted view; Save writes the whole edited document in its original order. Sorting types are independent of **Column Types…** validation rules and are saved per tab in sessions and crash recovery. **Reset** clears filters and sort keys while retaining these type preferences. Older sessions without type preferences keep text sorting.

<a id="выбор-точных-значений"></a>

### Choose exact values

Under **F → Choose values…**, you can select several exact values in a column. The list and frequencies are calculated in the background across the whole result with edits; **Search** searches all distinct values, and pages contain up to 200 values. Selections persist across searches and pages. NULL, the empty string `""`, and the text `"NULL"` appear separately. **Apply** keeps the selected values; an empty set produces zero rows. **Clear value filter** removes only this list and preserves other conditions. Values within a list use OR; separate lists and other conditions use AND. When calculating choices, only that column's own value list is ignored. **Cancel search** stops calculation; closing without Apply keeps the previous filter. Selections are included in sessions and crash recovery.

<a id="уникальные-значения-и-частоты"></a>

### Unique values and frequencies

**Unique values…** shows distinct values and their frequencies across the whole current result. **Only values occurring once** keeps values with a frequency of 1. While scrolling, the table holds up to 600 rows; sorted results and frequencies are stored temporarily on disk. Millions of distinct values are counted in partitions to reduce peak RAM; additional passes can increase elapsed time and temporary disk usage. The value-filter list uses the same calculation and reads prepared pages without sorting the whole result again. [Benchmarks on 5/20 million rows](../openspec/changes/archive/2026-12-08-bound-csv-distinct-memory/benchmarks.md) show this tradeoff; the engine budget is not a limit on the whole process's RAM.

### Profile an entire column

Right-click an ordinary or pinned CSV column header and choose **Column Profile…**, or use the current-column action in the **Edit** menu. The modeless panel analyzes the entire current filtered view, including unloaded rows, unsaved edits and added/deleted rows. It keeps every active filter, including filters on the profiled column. SQL and Unique result tabs use their existing analysis tools.

The panel follows that column's **Column Types / Validation…** rule, defaulting to Text with NULL allowed. It shows rows, NULL, empty strings, distinct non-NULL raw values and validation errors. The empty string counts as a distinct raw value; NULL does not. Validation errors can overlap NULL when NULL is disallowed and empty strings for non-text types, so these counts are not additive. “Valid nonempty” excludes both NULL and empty strings.

Top values show at most 20 entries, ordered by frequency and then raw text for ties. NULL has a separate frequency group and appears in this table when it ranks among the top 20. Numeric/date profiles also show exact extrema and at most 64 equal-frequency bins. Equal typed values stay together: `1`, `+01` and `1.0` remain distinct raw strings but share a Number histogram group. Bin widths can differ. Text and Boolean profiles do not have a numeric/date histogram. Long labels explicitly show truncation and the original character count; calculations still use complete values.

Numeric sums use exact decimal/integer arithmetic within a documented **16,384-digit input-span/carry budget**. Wider spans produce **Unavailable** with a reason while counts, extrema and bins still complete. Number validity matches validation, and tiny nonzero decimals are preserved even below binary floating-point range. Average uses at most **38 significant digits**, half-even rounding; `≈` explicitly marks a rounded result. **Empty** differs from a sum of zero. Compact output also has a bounded representation length; exceeding it produces a reason rather than a misleading numeric value.

Use **Stop** or the main **Cancel** button to stop queued or running work, and **Refresh** to retry. Other tabs remain usable. Changes to data, filters, type settings or the source invalidate obsolete profiles; scrolling and column layout do not change distributions. Completed summaries have a small bounded cache. Profiles are read-only and add no Undo step; type settings continue to persist through existing sessions and recovery.

The [5/20-million-row profile report](../openspec/changes/archive/2026-12-30-profile-csv-columns/benchmarks.md) records the tested inputs, exact-result checks and resource limits. High-cardinality profiles use temporary disk. The engine's 512 MiB connection budget does not cap total application memory; a maximum-width field can also affect transient parsing and comparison memory.

### Clean cell values with a preview

Choose **Edit → Transform Cell Values…** or the same action from an ordinary or pinned CSV header. Choose visible columns across **all rows in the current view**, or use an existing full-view range. The initial all-row choice selects the current column. Ordinary buffered cell selection does not silently set row bounds. Filters, sorting, unsaved edits and added/deleted rows determine the original targets, including rows beyond the buffer; SQL and Unique results do not offer these document edits.

Choose one operation:

- Trim leading/trailing Unicode whitespace, convert to uppercase or convert to lowercase. Text operations preserve NULL and follow Unicode case expansion without locale rules, case folding or normalization.
- Add a literal prefix/suffix, or remove one matching literal prefix/suffix. Matching is case-sensitive; no regex or escape interpretation is applied. These operations require nonempty text limited to **64 KiB of UTF-8**.
- Convert exactly an empty string to NULL, or convert exactly NULL to an empty string. Literal `NULL` text and other values are preserved.

Choose **Preview** to calculate the complete changed-cell count. The table shows at most **100 changed cells** in original view order. Long column/value labels are explicitly truncated to **1,024 characters**, with their original lengths; full values determine changes. NULL and empty remain distinct. Choose **Apply** to make the complete transformation one disk-backed Undo/Redo operation. An unchanged result adds no history entry. Filters/sorting may hide or move changed rows afterward; they never retarget cells halfway through the operation.

Use **Stop**, the main **Cancel** action or close the dialog to cancel queued/running work. Cancellation or an obsolete source/edit/view/target rejects the pending operation. Other tabs remain usable. Changes stay in the document until **Save / Save As**, which writes the whole CSV even with a filter active; **Export View** remains separate. Large previews/application use temporary disk, and maximum source-field width can affect transient memory.

Preparing an application also copies the existing disk edit history into an owned snapshot so cancellation cannot leave unpublished changes in the document's database. Long existing histories can therefore add copying time and disk use. A successful application keeps all Undo/Redo and recovery state in the new snapshot; a rejected snapshot is discarded.

The [5/20-million-row transformation report](../openspec/changes/archive/2026-12-30-transform-csv-cell-values/benchmarks.md) records complete-result checks, measured time/RAM/temporary disk and cancellation. Its history-copy fixture starts with a small prior history; it does not estimate copying millions of existing historical edits. The engine's 512 MiB connection budget does not cap total application memory.

<a id="выделение-и-контекстное-меню"></a>

## Selection and context menu

The **Edit** menu provides selection of a row, column, or loaded table, plus Extend/Shrink Selection. Expansion follows “column → row → table”; shrinking restores the original selection. Shortcuts are Option+↑/↓ on macOS and Ctrl+Alt+↑/↓ on Windows/Linux. Ordinary selection through these commands is limited to the buffer (up to 600 rows); its size appears at the bottom of the window. Shift+arrow keys do not extend selection beyond the buffer. For a range across the whole result, use **Select Range in All Rows…**, **Select Column in All Rows**, or `Ctrl/⌘+A`.

**Edit → Select Range in All Rows…**, **Select Column in All Rows**, and `Ctrl/⌘+A` select a range across the whole current result regardless of the buffer. The bottom of the window shows the full selection dimensions; loaded selected cells are highlighted. **Aggregate Selection**, **Export Selected Range…**, **Fill Selected Range…**, and **Set NULL / Set Empty String** also process unloaded rows with filters, sorting, and edits. Calculation, export, and bulk edits can be cancelled; fill/clear add one Undo step. Scrolling preserves the range; changing the view or editing resets it. Use export for a full selection; clipboard copy, row deletion, and row duplication remain operations on ordinary selections of loaded cells. Paste starts at the current cell and can continue into unloaded rows after preview. **Reset Full Selection** returns to ordinary selection.

The cell context menu contains editing, copy/paste, clearing, row operations, selection, filtering, and Undo/Redo. Right-clicking inside a range preserves the selection; outside it, the cell under the pointer is selected. Open the menu with the Menu key or Shift+F10, including from the inline cell editor: current input is committed before the menu opens and can be reverted with one Undo. Search fields and other input fields do not open the table menu. Unavailable actions are disabled, including in the unique-values view.

Further [navigation decisions and limitations](../GRID_POLISH.md) are documented separately.

<a id="редактирование-и-undoredo"></a>

## Editing and Undo/Redo

Press Enter/F2 or double-click a cell to edit it. Enter commits the edit as one Undo operation; Escape cancels it.

Filters and sorting are recalculated in the background; edits persist when the view changes.

The **Edit** menu lets you copy and paste ranges, clear selected cells, and add, duplicate, or delete rows. Added and duplicated rows go at the end of the original order; while filtering, they are visible only if they match the filter. Show all columns before duplicating rows. Each operation is reverted in full by one **Undo**.

### Paste CSV / TSV ranges

Use `Ctrl/⌘+V` or **Edit → Paste range** to review a clipboard rectangle before applying it. For external text, choose the delimiter, quote character and whether the first record is a header; the default treats every record as data. Delimiter detection is a suggestion: review ambiguous data before applying. A header is discarded only when explicitly selected. The clipboard already contains Unicode text, so no file-encoding choice is needed.

The preview shows the original target columns, changed cells and full overwrite/append counts. Paste follows the actual left-to-right visible column order, including pinned and reordered columns. Rows follow the complete current filtered/sorted view, including unsaved edits and rows outside the loaded buffer. Targets are frozen before changes, so changing a filter or sorting key during the paste does not redirect later rows. Extra clipboard columns are rejected; paste does not create columns.

If the block exceeds the remaining view, explicitly approve appending the additional rows. Without approval, the entire block remains unapplied. Appends go at the end of the whole document and leave unmapped columns NULL; filtered-out source rows are never implicitly overwritten. The current filter or sorting may hide or reposition appended rows. An empty filtered view can accept appended rows starting at its first visible column.

Paste accepts at most **4 MiB** of UTF-8 text or internal MIME and **10,000 decoded cells**, including a selected external header. It validates the complete input even though the preview retains at most 100 changed cells. Empty input, blank records, ragged rows and malformed quoting are rejected. Quoted multiline cells and mixed CR/LF/CRLF endings are supported. A bare empty field means NULL, a quoted empty field means an empty string, and the text `NULL` stays text. Internal CSV Workbench copy/paste carries versioned typed data so these distinctions survive exactly.

Preview and application run in the background and can be cancelled. Changing the source, view, edits or target layout invalidates an obsolete preview. A successful paste creates one disk-backed **Undo/Redo** operation. **Save / Save As** persist the entire document, including hidden rows; **Export** remains limited to the current view. The source CSV changes only when explicitly saved.

<a id="копирование-в-других-форматах"></a>

### Copy in other formats

**Edit → Copy As** copies the selection as TSV, CSV, JSON, or Markdown in the current column order, including edits. JSON and Markdown include field names; Ctrl/⌘+C still copies TSV without a header. CSV/TSV also carry internal typed clipboard data; plain text quotes empty strings explicitly while NULL remains a bare field. The limit is 10,000 cells and 4 MiB for each UTF-8 text/internal representation; exceeding it leaves the clipboard unchanged. JSON/Markdown Copy As retain their plain-text formats.

<a id="редактор-text-json-и-xml"></a>

### Text, JSON, and XML editor

For long text or line breaks, press `Shift+Enter` (or **Edit → Open in Value Editor…**). The editor provides Text/JSON/XML modes with highlighting, **Validate**, and **Format**. Validation and formatting run explicitly; original JSON tokens and XML text are not converted automatically. Untouched text is preserved exactly, including CRLF; the NULL switch distinguishes a missing value from an empty string. Invalid JSON/XML can remain ordinary CSV text. Validation and formatting have a 1,000,000-character limit; this does not limit cell storage. Confirming changes the cell in one Undo operation; Escape closes the dialog without an edit.

### Visualize the current view

Choose **Edit → Visualize CSV View…** or the same command in a column header's context menu. The modeless chart dock opens beside the table. Choose **Bar**, **Line** or **Histogram**, a group/X column and its interpretation, then **Calculate**. Opening or restoring settings does not start a scan automatically.

Bar and line charts aggregate groups across the **entire filtered current CSV view**, including hidden/unloaded columns and unsaved cell/row/schema changes. Choose row **Count**, or **Sum / Average / Min / Max** of a numeric Y column. Distinct raw X strings remain separate groups: `01` and `1` do not silently merge. X interpretation validates and orders groups; line points are equally spaced categories, not proportional numeric/date intervals. Table sorting and number/date display formats do not alter calculations.

NULL, empty and invalid X values are excluded and reported separately. For numeric aggregates, Y NULL/empty/invalid counts apply only to valid-X rows; the counters are disjoint. Counts are exact; numeric aggregates use **approximate DOUBLE arithmetic**, and graph coordinates use floating-point rendering. A nonfinite aggregate produces an error instead of a misleading chart. Raw values, CSV Save/export and Undo history remain unchanged.

Charts display at most **1,000 groups**. Excessive cardinality is rejected by default: filter the view, choose a histogram, or explicitly enable **top 1,000 groups by count**. Reduced charts identify the omitted groups and rows; they are not complete distributions. Histograms require Integer, Number or Date and retain exact valid-row counts in at most **64 equal-frequency bins**, keeping duplicate typed values together. They are not equal-width numeric density plots. Long labels are explicit bounded previews; only a bounded subset of axis labels is drawn.

**Cancel calculation** stops work; other tabs remain usable. Changing filters, edits, columns, source or chart controls invalidates obsolete results. Calculate again for the current state. **Export PNG…** exports an accepted current chart with its scope, exclusions and reduction/precision notes; failed publication preserves an existing destination. No CSV data is modified by charting. Settings are per document and persist in saved sessions/recovery; save schema changes before a session, as with other identity-bound preferences. Settings alone do not mark data dirty or create a recovery journal.

### Format cell display

Choose **Edit → Column Display Format…** or the same action in a column header's context menu. Select a column, review its loaded-cell raw/display preview, and use **Apply** to accept the staged preferences. **Reset** resets the selected column; **Cancel** keeps the existing settings.

| Display as | Presentation |
| --- | --- |
| Raw text | Original text, including leading zeros. |
| Integer | Explicit integer text, with optional comma thousands separators. |
| Number | Fixed decimal places from 0 to 12, optional comma grouping and a decimal point. Rounding is exact decimal half to even: `001234.565` with two places and grouping displays `1,234.56`. |
| Date | Strict `YYYY-MM-DD` source dates shown as `YYYY-MM-DD`, `DD/MM/YYYY`, `MM/DD/YYYY` or `DD.MM.YYYY`. |

These settings change presentation only. Editors, completion, ordinary copy and Copy As, search, filters, sorting, aggregates, Save and export use the complete original value. A tooltip shows raw and displayed text. Invalid values remain raw with a format explanation; validation rules retain their own error highlighting. NULL and empty strings keep their separate labels.

**Wrap text** displays up to three lines. When a visible column wraps, the table uses a fixed three-line row height, including pinned columns; otherwise it stays compact. Long cells use an abbreviated painted preview while editing and copying retain the full value. Changing presentation keeps the current cell, selection and scroll anchor, subject to normal scrollbar limits at the start/end of the document. It does not scan the CSV or create a data Undo step.

Preferences follow column identities through rename, duplicate and schema Undo/Redo. Deletion previews/removes the setting, and a new same-name field starts without the deleted field's preference. Sessions retain formats with validated saved-column bindings; save schema changes first. Recovery retains them alongside unsaved edits/history. Older sessions without formats use raw display.

### Edit document columns

**Edit → Add Column… / Rename Column… / Duplicate Column… / Delete Column…** and the header context menu change the actual document schema. Manage Columns and header dragging continue to change presentation only.

Add appends a field containing NULL for existing rows. Duplicate appends an independent snapshot of the chosen field's current values for every document row, including unloaded rows, edits and added rows, regardless of filtering or visibility. Later changes to the original do not alter its duplicate. Names must be nonempty, contain no control characters and be unique without regard to case. The final document column cannot be deleted.

Rename keeps filters, sort keys, types, visibility, order and pins bound to that field. Delete asks for confirmation and lists settings that will be removed with it. SQL text is never rewritten. Each command is one Undo/Redo step, mixed with cell and row edits, including across Save. Undo/Redo of a schema command restores the view settings captured with that command. Preparation and view refresh run in the background; **Cancel**, errors and changed sources leave the accepted document intact.

Save / Save As writes the complete changed document schema and every row in source order, even with filters or hidden columns. Export follows the current view instead. Column values/history stay on disk; duplicating an unchanged source field shares its immutable baseline and copies sparse patches rather than loading the full column into memory.

For files without a header, names are live/recovery aliases: Save preserves the headerless format and reopening regenerates names. To persist custom names in the CSV or a bound session, export with a header and reopen that file; clear filters and show all columns first when exporting the whole document. Crash recovery retains aliases and schema history. Cell-only changes review is unavailable while column identities differ from the original schema; use Undo or Save and reopen before reviewing cell changes.

### Derive document columns (v0.5 development)

**Edit → Derive Columns…**, also available in an ordinary or pinned CSV header, creates new materialized columns. Choose a recipe and new names, then explicitly **Preview**. The scope is **every document row**, including filtered-out and unloaded rows and unsaved edits; selected cells, filters, sorting and hidden columns do not restrict it. Deleted rows are excluded and inserted rows are included. Hidden inputs are available in the controls. The current public v0.4.0 download predates this workflow.

| Recipe | Behavior |
| --- | --- |
| Split | Choose one input, a nonempty literal separator and one to sixteen output names, one per line. The final output keeps the unsplit remainder. Missing parts become NULL; empty parts remain empty strings. A NULL input produces NULL outputs. |
| Combine | Check two to sixteen input fields and arrange them with **Move Up/Down**. Join them with the literal separator, which may be empty. Any NULL input produces NULL; empty strings remain values. |
| Calculate | Use references such as `col("quantity") * col("unit_price")`, finite decimal literals, parentheses, unary `+`/`-` and `+ - * /`. Choose one output name. NULL references propagate NULL. Empty/invalid numbers, division by zero and exceeded limits are errors. |

Arithmetic uses decimal values rather than binary floating point. Addition, subtraction and multiplication are exact within the supported bounds. Each division rounds ties to even at the chosen **Division decimal places** (0–12); subsequent arithmetic uses that rounded result. Outputs use decimal text without insignificant fractional zeros. For example, `col("quantity") * col("unit_price")` with `2` and `1.25` produces `2.5`. Numeric inputs allow a sign and exponent, but no surrounding whitespace. Calculate does not support arbitrary functions, Python code or SQL.

Preview scans the complete document, stages the outputs on temporary disk and shows complete row/output/NULL/error counts. At most 100 preview rows are displayed, with long text visibly abbreviated and its full length marked; a later invalid row is surfaced in the preview. The NULL output count covers valid rows; error rows show “Not generated (row error)”. Errors anywhere in the document block **Apply Columns**. Names must be nonempty, free of control characters and unique without regard to case across the complete document. Expressions are limited to 4,096 UTF-8 bytes, 128 syntax nodes, nesting depth 24 and sixteen referenced inputs; decimals have bounded 1,024-digit coefficients/exponents. A generated cell is limited to 1,048,576 UTF-8 bytes; separators and individual output names are limited to 65,536 UTF-8 bytes in the backend, with bounded desktop text controls. Exceeded limits fail explicitly rather than truncating saved values. Opening a CSV whose record exceeds DuckDB’s normal size retries with scoped read buffers up to 64 MiB, so accepted long derived rows can be saved and reopened. Ordinary records keep their existing read settings.

**Apply Columns** uses the staged result after rechecking the document and preparing its new view. All added columns and values form one disk-backed Undo/Redo step, alongside earlier edits; cancelling or failing publication leaves the accepted document intact. Existing filters, sorting, pins and field settings remain bound to their original columns. New fields start with default settings and become visible. Changing a source cell later does not recalculate these materialized outputs: undo/reapply a recipe to derive them again.

**Cancel calculation**, the main **Cancel** button, dialog close and document shutdown discard unpublished work. Other tabs remain available while work runs. Changing recipe, view, source, edits or schema requires a fresh preview. Save / Save As writes every effective document row and column; view export still follows the chosen filter/order/columns. Crash recovery retains derived schema, values and history. Headerless names have the same live/recovery alias limitations as other document-column edits. Materialization and cloning existing history require temporary disk proportional to data and history size; see the [measured workloads](../BENCHMARK.md).

<a id="автодополнение-значения-ячейки"></a>

### Cell value completion

In the cell editor, **Edit → Complete Value** or **Ctrl+Space** shows up to 100 unique values from the same column matching the current prefix. Search runs in the background across the whole current result with unsaved edits, including unloaded rows. The prefix is literal and case-sensitive; an empty prefix shows the first values in Unicode order. If the OS intercepts Ctrl+Space (for example, for macOS keyboard layout switching), use the menu. After invocation, changing the text restarts search. Use the arrow keys to choose a suggestion and Enter to insert it into the editor; another Enter commits the cell and creates one Undo step. Escape closes suggestions/cancels the query; a second Escape cancels editing. The main **Cancel** button also stops search. With many values, the status bar reports the 100-suggestion limit. Completion also works in pinned columns.

<a id="обзор-несохранённых-правок"></a>

### Review unsaved changes

**Edit → Review Unsaved Changes…** pages through changes since the last Save: previous and new values, added rows, and deleted rows. NULL and empty strings remain distinct. **Revert Selected / Revert All** revert the chosen changes in one Undo step while preserving other edits. **Go to Cell** finds the source row in the current order; a hidden column is shown, and a row outside the filter does not silently change the filter. Review and reversion are prepared in the background, can be cancelled, and are stored on temporary disk. The saved baseline remains available after Undo with a new history branch and crash recovery; an older checkpoint without a saved baseline and with a discarded branch requires Save first.

<a id="поиск-и-замена"></a>

## Find and replace

**Edit → Find…** (`⌘F` or `Ctrl+F`) highlights matching cells in visible columns. **Next** (or Enter) and **Previous** search the whole current result, including unloaded rows and unsaved edits. **Stop** cancels search; **Close** or Escape hides the panel. SQL-result tabs search the displayed values of the whole result; NULL never matches.

**Match case** makes matching case-sensitive. **Whole word** accepts a match only when its outer neighbours are not Unicode letters, marks, numbers or underscores. **Columns: all visible** lets you choose a nonempty subset of visible columns; show a hidden column first to include it. Find and Replace share these controls. Options belong to each document and survive tab switching, but are not stored in session files. By default, search is literal and case-insensitive, using simple Unicode lowercase conversion rather than locale-dependent case folding.

Enable **Regex** to use [RE2 syntax](https://github.com/google/re2/wiki/Syntax). Capturing groups are supported; pattern backreferences, lookaround and recursion are rejected. RE2's `\b` uses ASCII word boundaries; the **Whole word** option uses the Unicode rule above. Inline RE2 flags can override the default case option. A zero-width match counts as a match, including in an empty string; matching then advances one Unicode code point and visits the final boundary once. For example, replacing `.*?` in `a` with `x` produces `xax`.

If a SQL result has duplicate column names, all-visible search includes every column. To select one of those columns explicitly, give it a unique alias in the SQL query; the column picker disables ambiguous names. Stop and the main Cancel action also cancel automatic highlighting when no navigation request is running.

**Edit → Find and Replace…** prepares replacement across all rows in the current result, including unloaded rows and edits, using the selected visible columns and options. Choose the first match from the beginning of the result or all matches, then **Preview**: the dialog shows the first 100 changed cells and counts the whole result. **Replace One** changes the first occurrence in the first matching cell. **Replace All** uses the original result even when a change affects its filter or sorting. Applying the prepared changes creates one disk-backed Undo/Redo step. **Stop** cancels preparation. An empty replacement removes matched text. Filters and sorting are recalculated after replacement; the source CSV changes only after Save, which still saves the whole document.

In regex replacement, use `\g<0>` for the complete match, `\g<1>` for a numbered capture, `\g<name>` for a named capture and `\\` for a literal backslash. An unmatched optional capture becomes empty text. Other escapes and unknown captures are errors; enter actual newlines or tabs when needed. Literal replacement preserves the entered text without interpreting escapes. Invalid expressions, cancellation, timeouts and stale previews leave the document and Undo history unchanged.

Regex work runs in an isolated background service. Limits are 4096 UTF-8 bytes per pattern, 64 captures, 1 MiB of UTF-8 input per cell or replacement template, 100,000 candidate matches per cell, and 8 MiB of output per cell. Startup has a 15-second deadline; compilation and each bounded batch have a 2-second deadline. Exceeding a limit reports an error rather than skipping cells or truncating values. Highlighting is prepared in the background for the current viewport, including pinned cells; scrolling or changing options invalidates old highlights. It processes tiles of at most 4096 cells / 4 MiB and retains at most 65,536 viewport cells. A larger viewport or oversized cell reports a highlight-limit message; **Next / Previous** still search the whole result under the operation limits above.

<a id="типы-столбцов-null-и-проверка-значений"></a>

## Column types, NULL, and validation

Under **Edit → Column Types / Validation…**, assign `text`, `integer`, `number`, `date`, or `boolean` and whether NULL is allowed for each column. Rules are stored per tab in the session. Errors are highlighted in the table, with an explanation in the cell tooltip. Values are not converted; editing and saving remain available. Dates use `YYYY-MM-DD`, booleans use `true`/`false`, and numbers use finite decimal notation with an optional exponent and no whitespace.

**Edit → Validate Current Selection** checks the whole filtered result in the background with unsaved edits, including unloaded rows and configured hidden columns. The bottom of the window shows error and checked-row counts; the tooltip shows per-column counts. **Cancel** stops validation; changes to data, the view, or rules invalidate the old result.

`NULL` (a missing value) and `""` (an empty string) are displayed separately in the table and open-format preview. **Set NULL / Clear cells** writes NULL; **Set Empty String** or committing empty text in the editor writes an empty string. These operations support Undo/Redo. In CSV, an unquoted empty field means NULL, and a quoted empty field means an empty string. Save and Export preserve this distinction.

<a id="агрегаты-выделения"></a>

## Selection aggregates

Select cells and choose **Edit → Aggregate Selection** or the same command in the cell menu. The lower panel shows Count for all selected cells; counts of NULL, empty strings, numeric values, and skipped text values; and numeric Sum, Average, Min, and Max. Unsaved edits are included, also in pinned columns of a filtered/sorted table.

Ordinary selection processes cells in the loaded buffer. **Select Range in All Rows…**, **Select Column in All Rows**, and `Ctrl/⌘+A` create a virtual range: aggregates include all its rows, including unloaded ones. Scrolling preserves this range; the bottom status line distinguishes **Buffered selection** and **Full selection**.

Numbers must use strict decimal notation with an optional exponent, no whitespace, and a finite double value; sum/average use 38 significant decimal digits. Text, NaN, and infinities are skipped. When there are no numbers, numeric aggregates show `—` rather than zero.

Calculation runs in the background; **Cancel** stops it. Run it again after changing the selection or data. Aggregation does not change the document or Undo history.

<a id="save-save-as-и-экспорт-выборки"></a>

## Save, Save As, and view export

| Action | Data written |
| --- | --- |
| **Save / Save As…** | The entire edited document with all rows and effective document columns in document order, regardless of filters, view ordering or hidden columns. |
| **Export CSV… / Export JSON… / Export Markdown…** | The whole current result with filters, sorting, selected columns, and edits, including unloaded rows. |
| **Export Selected Range…** | The selected range, including a virtual selection across the whole result. |

**Export CSV…** writes the current result with edits to a separate file. Under **File**, **Save** saves the current file, while **Save As…** writes to a new path and switches the document to that path. Both commands save all rows and effective document columns in document order, including those hidden by a filter. The delimiter, quote character, and header setting are preserved. A manually selected encoding is preserved too; in **Auto** mode, the file is written as UTF-8. **Edit → Undo / Redo** reverts and reapplies edits, including after saving.

**Export CSV…** writes the whole current result to a separate CSV or TSV, including rows not yet loaded into the table. Before writing, you can choose a delimiter (including a custom one), encoding, quote character, and whether to include a header. By default, export uses UTF-8 without a BOM, a comma, double quotes, and a header.

**File → Export JSON… / Export Markdown…** exports the whole current result with filters, sorting, selected columns, and edits, including unloaded rows. UTF-8 output is written in batches in the background; **Cancel** stops the operation and preserves the previous output file.

<a id="sql-и-повторное-применение-запросов"></a>

## SQL and reusable queries

SQL works with the last saved version of the CSV.

**Preview SQL…** shows the DuckDB query for the whole current result and its parameters in substitution order. The first parameter is the UTF-8 CSV path. The dialog does not execute the query.

**SQL editor…** executes one `SELECT` against the whole open file through the `csv_data` table. Columns are text; use explicit casts for calculations. The result opens in a separate tab and is stored on temporary disk: the table loads all rows as you scroll while keeping at most 600 rows in memory. **Go to Row…** and **Find…** (`Ctrl/⌘+F`) work across the whole result. **Export SQL Result…** exports the complete result to CSV, JSON, or Markdown, including rows that have not been loaded yet. **Cancel** interrupts a query, search, page load, or export; the source CSV is unchanged. The result is immutable and available until its tab closes; CSV sessions store only file tabs. JSON requires unique column names, writes dates in ISO format, and writes Decimal values as exact strings.

<a id="автодополнение-и-запуск"></a>

### Completion and execution

In **SQL editor…**, click **Complete SQL** or press `Ctrl+Space` to complete a keyword, `csv_data`, or a source column name. Up to 100 suggestions are available; names containing spaces, Unicode, or quotes are escaped. Enter/Tab accepts a suggestion, Escape closes the list, and Undo reverts the insertion. Suggestions use only known headers and do not read the CSV. If the OS intercepts the shortcut, use **Complete SQL**. `Ctrl/⌘+Enter` runs the query.

<a id="история-и-файлы-запросов"></a>

### History and query files

**Recent runs → Load query** inserts the exact text of an earlier run attempt without executing it; then click **Run**. **Remove** deletes an entry; **Clear history** clears the local history. History is shared across tabs and persists between launches: up to 50 distinct queries, each up to 65,536 characters, with a total JSON limit of 1,048,576 characters. Running the same text again moves it to the top; failed and cancelled attempts are also stored. Longer queries can be run and saved with Save SQL but are not included in history.

To reuse transformations, save a query with **Save SQL…**. Open another CSV with the same columns, choose **Open SQL…** in the editor, and click **Run**. Each `WITH` block can use the previous block's result:

```sql
WITH cleaned AS (
    SELECT trim(category) AS category FROM csv_data
), populated AS (
    SELECT category FROM cleaned WHERE category <> ''
)
SELECT category, count(*) AS frequency FROM populated GROUP BY category;
```

<a id="сравнение-сохранённых-csv"></a>

## Compare saved CSV files

**File → Compare Saved CSV…** compares the current saved file with a second CSV/TSV. The second file's format is configured separately. All saved rows are compared, without table filters or unsaved edits. The public v0.4.0 package supports matching field names and one unique nonempty key; the extended workflow below is available in the v0.5 development checkout.

Schema discovery runs in the background. Review the mapping before starting comparison: use **Map Key Pair**, **Map Value Pair**, **Ignore Before** and **Ignore After** to account for every field. Exact-name defaults can be changed to map renamed fields. Remove a mapping to make its fields available again; **Move Up/Down** changes the order of keys or values. A field cannot be bound twice. Ignored values may differ without producing a difference.

Each field/mapping list has its own **Find** box and pages of up to 100 items. Search and paging change which items you see; every field still needs a mapping or an explicit ignore assignment before comparison can start.

Choose one to sixteen key fields. Every complete tuple must be unique within each file, while individual components may repeat. For example, `(country, account_id)` can identify a record even when many records share `country`. NULL or empty key components are errors. Keys and compared values use exact raw text: `01` differs from `1`, case and Unicode normalization are preserved, and NULL differs from empty text and the literal text `NULL`. Display formats and validation types do not change equality.

The read-only result shows complete Added, Removed and Changed counts, key components and paired before/after fields. Changed cells are marked. **Previous/Next Page** and **Previous/Next Difference** navigate every difference, including rows beyond the initial preview, in componentwise raw key order. Added/Removed status distinguishes an absent record from a present record containing NULL. The result represents saved snapshots; it does not apply or merge differences into the document.

**Export All Differences…** writes every prepared difference, including unloaded pages, using the chosen delimiter, encoding, quote and header setting. Export reads the prepared snapshot, so later input changes do not change it. Sources, their aliases and private result storage cannot be overwritten. Cancellation or an error preserves an existing destination and removes partial output. Comparison, page reads and export run in the background; **Cancel Operation** or closing the viewer releases owned work and temporary storage after active readers finish. Source changes during preparation reject the result and require a fresh comparison.

<a id="изменение-файла-другой-программой"></a>

## Changes made by another program

If another program changes the CSV or the file disappears, the tab shows a notification. **File → Reload from Disk** or the notification button rereads it in the background with the previous format, filters, sorting, and column settings. With unsaved edits, **Cancel** is selected by default; **Discard** removes edits and Undo history only after a successful read. Errors, cancellation, and another file change preserve the previous document. Incompatible columns produce a clear error instead of resetting settings. Edits are not automatically transferred to the new version; saving to a changed source is blocked. An already-open editor can be committed, keeping its text as an edit to the old version; finish or cancel editing before Reload. Reloading from Unique returns to the main CSV view; separate SQL results are preserved.

<a id="восстановление-после-сбоя"></a>

## Crash recovery

After a crash, the application offers to recover unsaved edits separately for each file: **Yes** restores them, **No** deletes the checkpoint, and **Cancel** keeps it for the next launch. Recovery includes cell and row edits, Undo/Redo, format, and view settings. The source CSV stays unchanged until an explicit **Save**. If the source file changed or is missing, the checkpoint is retained but not applied automatically.

New checkpoints also preserve document-column changes and their history. A legacy checkpoint for a single-column headerless file beginning with a blank NULL record can have ambiguous row numbers; recovery reports the incompatibility and keeps that checkpoint rather than applying edits to a different row.

The journal is in the `recovery` subdirectory of the application's system local-data directory. It is written in the background after committed edits; a crash before writing finishes may lose the latest changes. Ordinary edits do not copy the CSV. Structural history after Save may retain an additional baseline copy. A successful Save, Undo to a clean state, or closing with confirmed discard removes the checkpoint. Journal-write errors are shown explicitly; current edits remain in memory.

<a id="большие-файлы-фоновые-операции-и-временный-диск"></a>

## Large files, background operations, and temporary disk

Heavy operations from different tabs run one at a time. The bottom status line shows queued work, and **Cancel** stops active and queued operations for the current tab. You can switch tabs and read prepared pages during processing.

Large-file measurements: [benchmark report](../BENCHMARK.md).

Edits and Undo/Redo history values are stored in SQLite on temporary disk; replacement is read in batches, and Undo/Redo switch snapshots. Queries use a bounded Parquet cache and a 512 MiB DuckDB budget (this is not a limit on the process's total RAM). Temporary disk usage grows with history and is released after the document is closed and its background tasks finish. The first Save keeps a separate copy of the original CSV for Undo after saving.

For CSV files with mixed CR/LF/CRLF, the first operation creates a validated temporary copy; line breaks within fields and the NULL/empty-string distinction are preserved. Later operations in the same process reuse it until the source or format changes. The cache keeps up to eight copies totaling 4 GiB and is cleared on exit. Copies used by active operations may consume additional temporary disk space. Initial preparation and waiting can be cancelled; the source CSV is unchanged.

The table loads a bounded row buffer. Full sorting, unique-value queries, SQL, bulk edits, and history may use temporary disk and extra memory. Neither the engine budget nor the buffer row count caps the whole process's RAM: usage depends on row width, operation types, and the number of open documents. Leave free space for results and history, and compare your workload with the [published benchmarks](../BENCHMARK.md).

<a id="дополнительная-документация"></a>

## Further documentation

- [Installation and downloads](../README.md)
- [Troubleshooting and macOS diagnostics](TROUBLESHOOTING.md)
- [Development, testing, and builds](DEVELOPMENT.md)
- [Roadmap](../ROADMAP.md)

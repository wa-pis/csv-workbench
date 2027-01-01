# csv-preview Specification

## Purpose
Open local CSV files and browse them with loading on scroll, without changing the source files.

## Requirements

<a id="requirement-открытие-локального-csv"></a>

### Requirement: Open a local CSV
The application SHALL open a user-selected local CSV with automatically detected encoding and the delimiter and header mode selected when opening, without writing to the source file.

<a id="scenario-открытие-корректного-файла"></a>

#### Scenario: Open a valid file
- **WHEN** the user selects a CSV with headers, an escaped comma inside a field and the value `00123`
- **THEN** the application displays the headers and first batch, preserving the comma inside the field and the leading zeros

<a id="scenario-csv-только-с-заголовком"></a>

#### Scenario: Header-only CSV
- **WHEN** a file contains a header row without records
- **THEN** the table displays columns without rows and loads no additional rows

<a id="scenario-csv-в-другой-кодировке"></a>

#### Scenario: CSV in another encoding
- **WHEN** the user opens a UTF-16 CSV with a BOM or a recognizable single-byte encoding
- **THEN** browsing, sorting, frequencies and export use decoded text, while the source remains unchanged

<a id="scenario-настройка-формата"></a>

#### Scenario: Configure the format
- **WHEN** the user selects a file with commas, semicolons or tabs
- **THEN** the application suggests a delimiter from a sample and displays a preview
- **AND** the user can change the delimiter and disable the header before opening

<a id="scenario-файл-без-заголовка"></a>

#### Scenario: File without a header
- **WHEN** the user disables the header
- **THEN** the first record remains data and the columns receive stable names
- **AND** Save preserves the delimiter and absence of a header, and the session remembers these settings

<a id="scenario-свой-разделитель"></a>

#### Scenario: Custom delimiter
- **WHEN** the user enters one printable ASCII character other than a double quote in Custom mode
- **THEN** the preview and file operations use that delimiter
- **AND** Save and Save As preserve the delimiter, and the session remembers it

<a id="scenario-недопустимый-разделитель"></a>

#### Scenario: Invalid delimiter
- **WHEN** the custom delimiter is empty or unsupported
- **THEN** the dialog displays an error and blocks opening until it is corrected

<a id="scenario-ручная-кодировка-и-кавычки"></a>

#### Scenario: Manual encoding and quote character
- **WHEN** the user selects an encoding or changes the quote character
- **THEN** the application immediately refreshes the preview and applies the settings when reading the entire file
- **AND** a decoding error or invalid quote character produces an error in the dialog and allows the settings to be changed

<a id="scenario-сохранение-ручного-формата"></a>

#### Scenario: Save a manual format
- **WHEN** the user saves a CSV through Save or Save As
- **THEN** the application writes the file with the selected quote character and manual encoding, or UTF-8 when encoding is automatic
- **AND** if an edit cannot be encoded, the source file and any existing destination file remain unchanged

<a id="scenario-повторное-открытие-сессии"></a>

#### Scenario: Reopen a session
- **WHEN** the user opens a saved session with a manual format
- **THEN** the application restores the encoding and quote character, using Auto and a double quote for older sessions without these settings

<a id="scenario-открытие-перетаскиванием"></a>

#### Scenario: Open by dragging and dropping
- **WHEN** the user drags one local CSV or TSV file into the application window
- **THEN** the application displays the same format dialog with a preview as Open CSV
- **AND** cancelling the dialog leaves the current table unchanged

<a id="scenario-неподдерживаемое-перетаскивание"></a>

#### Scenario: Unsupported drop
- **WHEN** the user drags multiple files, a directory, a remote URL or another file type
- **THEN** the application ignores the drop

<a id="requirement-видимые-ошибки-чтения"></a>

### Requirement: Visible read errors
The application SHALL report errors when opening a file or loading more rows and preserve the last successfully displayed table and position.

<a id="scenario-неудачная-замена-открытого-файла"></a>

#### Scenario: Failure to replace an open file
- **WHEN** the user selects an unavailable file while a table is already open
- **THEN** the application displays an error and preserves the current table and scroll position

<a id="requirement-выборка-по-всему-csv"></a>

### Requirement: Query the entire CSV
The application SHALL apply multiple text conditions to selected columns, text sorting by one column and visible-column selection before dividing the result into pages. Substring filters are case-insensitive; filter and sort settings can be reset.

<a id="scenario-строки-за-пределами-первой-страницы"></a>

#### Scenario: Rows beyond the first page
- **WHEN** the user applies a filter and sorting, with matches also occurring after source row 200
- **THEN** the result starts at the first page of filtered, sorted rows, including matches beyond the original page

<a id="scenario-видимые-столбцы"></a>

#### Scenario: Visible columns
- **WHEN** the user keeps at least one column and hides the others
- **THEN** the table displays only the selected columns in source order; filtering and sorting continue to operate on source columns

<a id="scenario-фильтр-без-совпадений"></a>

#### Scenario: Filter without matches
- **WHEN** the filter matches no rows
- **THEN** the table displays the selected headers without rows and loads no additional rows

<a id="scenario-несколько-условий"></a>

#### Scenario: Multiple conditions
- **WHEN** the user specifies multiple literal substrings and selects AND or OR
- **THEN** a row is included when all or at least one of the conditions match, respectively; browsing, sorting, unique values and export use the same selection regardless of loaded rows

<a id="scenario-условия-удалены"></a>

#### Scenario: Conditions removed
- **WHEN** the user removes all conditions or leaves the substrings empty
- **THEN** filtering excludes no rows

<a id="requirement-подгрузка-при-прокрутке"></a>

### Requirement: Load on scroll
The application SHALL display the first batch of rows and append subsequent batches at the bottom of the table when scrolling to the lower boundary, without replacing previously loaded rows.

<a id="scenario-последняя-запись"></a>

#### Scenario: Last record
- **WHEN** the user scrolls a table of 201 records to the end of the first 200 rows
- **THEN** row 201 is appended, while rows 1–200 remain accessible by scrolling

<a id="requirement-статистика-файла"></a>

### Requirement: File statistics
The application SHALL display the source file size, the source record count and the number of rows already loaded into the current table.

<a id="scenario-подсчёт-и-догрузка"></a>

#### Scenario: Counting and loading more rows
- **WHEN** a CSV of 201 records is open and the last row has loaded
- **THEN** once counting finishes, the statistics display 201 source rows and 201 loaded rows

<a id="requirement-экспорт-текущей-выборки-в-csv"></a>

### Requirement: Export the current selection to CSV
The application SHALL export all rows of the current selection, respecting filters, sorting and visible columns, to a separate CSV or TSV. Before selecting a path, the application SHALL allow a delimiter, encoding, quote character and header setting to be specified independently of the open file's format. Defaults are UTF-8 without a BOM, a comma, double quotes and a header.

<a id="scenario-часть-строк-ещё-не-подгружена"></a>

#### Scenario: Some rows have not loaded yet
- **WHEN** the user exports a selection with more rows than are loaded into the table
- **THEN** the CSV contains all matches in selection order and only the visible columns

<a id="scenario-нет-совпадений"></a>

#### Scenario: No matches
- **WHEN** the selection is empty
- **THEN** the CSV contains only visible-column headers if enabled; otherwise the file is empty

<a id="scenario-защита-исходника-и-назначения"></a>

#### Scenario: Protect the source and destination
- **WHEN** the source file or an alias of it is selected, or writing fails
- **THEN** the application reports an error without changing the source or any existing destination

<a id="scenario-свой-формат-экспорта"></a>

#### Scenario: Custom export format
- **WHEN** the user selects a tab or custom delimiter, an encoding and a quote character, and disables the header
- **THEN** export uses these settings for every record in the current selection, including unsaved edits
- **AND** for a tab delimiter the application suggests a filename with the .tsv extension

<a id="scenario-символ-недоступен-в-кодировке"></a>

#### Scenario: Character unavailable in the encoding
- **WHEN** the selected encoding cannot represent the exported text
- **THEN** the application reports an error and leaves the existing destination file unchanged

<a id="requirement-фоновые-операции-и-отмена"></a>

### Requirement: Background operations and cancellation
The application SHALL open CSV files, change selections, load more rows, count and export outside the UI thread, and provide cancellation of active operations.

<a id="scenario-отмена-смены-выборки"></a>

#### Scenario: Cancel a selection change
- **WHEN** the user cancels a selection that is being computed
- **THEN** the previous table and its settings remain available and the cancelled result is not applied

<a id="scenario-отмена-экспорта"></a>

#### Scenario: Cancel export
- **WHEN** the user cancels export before atomic publication of the result
- **THEN** the source and any existing destination remain unchanged

<a id="scenario-тяжёлые-операции-в-нескольких-вкладках"></a>

#### Scenario: Heavy operations in multiple tabs
- **WHEN** tabs request operations on source files simultaneously
- **THEN** the window runs at most one heavy operation at a time and displays queued tasks
- **AND** tabs remain available for switching and reading pages of completed results

<a id="scenario-отмена-активной-или-ожидающей-операции"></a>

#### Scenario: Cancel an active or queued operation
- **WHEN** the user presses Cancel in the selected tab
- **THEN** that tab's queued operations are cancelled, while running operations receive a cancellation signal and release temporary files they created
- **AND** operations and results in other tabs are not cancelled

<a id="requirement-ограниченная-память-просмотра"></a>

### Requirement: Bounded browsing memory
The table SHALL keep a bounded number of rows in memory regardless of scroll depth and allow returning to previously viewed rows.

<a id="scenario-длительная-прокрутка"></a>

#### Scenario: Extended scrolling
- **WHEN** the user scrolls beyond the buffer size and returns
- **THEN** the application displays the relevant rows again while the buffer size remains bounded

<a id="requirement-уникальные-значения-столбца"></a>

### Requirement: Unique column values
The application SHALL display distinct values in a selected column and their frequencies across the entire current selection. The user can restrict the list to values with a frequency of one.

<a id="scenario-повторы-за-пределами-видимой-таблицы"></a>

#### Scenario: Repeats beyond the visible table
- **WHEN** a value occurs in both loaded and not-yet-loaded rows of the selection
- **THEN** the list displays it once with its full frequency, and the singleton mode excludes it

<a id="requirement-предпросмотр-sql-выборки"></a>

### Requirement: SQL preview of the selection
The application SHALL display copyable SQL for the current visual selection and the order of its parameters without executing the query or rereading the file.

<a id="scenario-активные-фильтры-сортировка-и-видимые-столбцы"></a>

#### Scenario: Active filters, sorting and visible columns
- **WHEN** the user opens the SQL preview for the current selection
- **THEN** the SQL describes selected columns, AND/OR conditions and sorting across the entire CSV without buffer limits
- **AND** parameters are displayed separately from SQL text, including the designation of the UTF-8 input CSV

<a id="requirement-редактор-sql-для-открытого-csv"></a>

### Requirement: SQL editor for the open CSV
The application SHALL execute one SELECT query against the csv_data table containing every row of the open CSV in the background, with cancellation available. User queries must not access external files.

<a id="scenario-фоновая-агрегация"></a>

#### Scenario: Background aggregation
- **WHEN** the user runs a grouping query
- **THEN** the application displays the first 200 result rows and indicates additional rows
- **AND** the current visual selection remains unchanged

<a id="scenario-доступ-за-пределами-открытого-csv"></a>

#### Scenario: Access outside the open CSV
- **WHEN** a query tries to read another file or contains multiple statements
- **THEN** the application reports an error and does not perform the prohibited action

<a id="requirement-сохранение-визуальной-сессии"></a>

### Requirement: Save the visual session
The application SHALL save a reference to the source CSV and visual-selection settings in a separate file and restore the selection when that file is opened.

<a id="scenario-восстановление-выборки"></a>

#### Scenario: Restore the selection
- **WHEN** the user opens a saved session
- **THEN** the CSV opens with the saved AND/OR filters, sorting and visible columns

<a id="scenario-ошибка-открытия"></a>

#### Scenario: Opening fails
- **WHEN** the session file is corrupt or the source CSV is unavailable
- **THEN** the application reports an error and preserves the current view

<a id="requirement-повторно-используемые-цепочки-преобразований"></a>

### Requirement: Reusable transformation pipelines
The editor SHALL save and open UTF-8 SQL files containing a transformation pipeline for the csv_data table.

<a id="scenario-повторное-применение"></a>

#### Scenario: Reapply a pipeline
- **WHEN** the user opens a saved pipeline with multiple WITH stages
- **THEN** its text loads without execution
- **AND** pressing Run applies the stages to the current CSV

<a id="requirement-компактное-представление-таблицы"></a>

### Requirement: Compact table layout
The application SHALL place commands in a compact top toolbar, the table in the remaining window area and file statistics at the bottom.

<a id="scenario-действия-со-столбцом"></a>

#### Scenario: Column actions
- **WHEN** the user presses the sort or filter button in a CSV column header
- **THEN** the relevant action applies to the entire file
- **AND** headers display active filters and sort direction

<a id="requirement-редактирование-ячеек-исходного-csv"></a>

### Requirement: Edit source CSV cells
The application SHALL allow editing values in the source view and exporting a corrected copy without changing the original.

<a id="scenario-экспорт-после-прокрутки"></a>

#### Scenario: Export after scrolling
- **WHEN** the user edits a cell, scrolls the table and exports CSV
- **THEN** the copy includes the changed value and every row, including rows not yet loaded into the table

<a id="requirement-редактирование-текущей-выборки-csv"></a>

### Requirement: Edit the current CSV selection
The application SHALL allow editing cells in a filtered, sorted table and apply edits before filtering, sorting and export, retaining their association with the source record.

<a id="scenario-изменение-ключа-сортировки-или-фильтра"></a>

#### Scenario: Change a sort or filter key
- **WHEN** the user changes a value in the current selection
- **THEN** the row moves to its new position or disappears according to the current conditions
- **AND** changing conditions keeps previous edits available without reopening the file

<a id="requirement-сохранение-всего-csv-и-история-правок"></a>

### Requirement: Save the entire CSV and edit history
The application SHALL save all rows and columns in source order through Save and Save As, regardless of the active selection. Export SHALL use the current selection and remain a separate operation.

<a id="scenario-сохранение-при-активном-фильтре"></a>

#### Scenario: Save with an active filter
- **WHEN** the user saves an edited CSV with an active filter and sorting
- **THEN** the file contains all rows and columns with edits in source order

<a id="scenario-отмена-и-повтор"></a>

#### Scenario: Undo and redo
- **WHEN** the user undoes or redoes a cell edit
- **THEN** the relevant source-record value and current selection update
- **AND** history remains available after saving

<a id="requirement-операции-с-диапазонами-и-строками"></a>

### Requirement: Range and row operations
The table SHALL support copying and pasting ranges, clearing selected cells, and adding, duplicating and deleting rows.

<a id="scenario-пакетная-правка"></a>

#### Scenario: Batch edit
- **WHEN** the user pastes a block or changes selected cells or rows
- **THEN** the current selection is recomputed and the entire operation can be undone or redone in one step
- **AND** Save saves the entire changed CSV, while export is limited to the selection

<a id="requirement-отдельные-действия-сортировки-и-фильтра-в-заголовке"></a>

### Requirement: Separate sort and filter actions in headers
The application SHALL display separate sort and filter controls for each CSV column.

<a id="scenario-цикл-сортировки"></a>

#### Scenario: Sort cycle
- **WHEN** the user presses the sort arrow
- **THEN** its state cycles through ascending, descending and unsorted
- **AND** a normal click removes other keys, while Alt preserves them and adds or updates the clicked column's key

<a id="scenario-кнопка-фильтра"></a>

#### Scenario: Filter button
- **WHEN** the user presses the filter button
- **THEN** the column conditions open without changing sort keys

<a id="requirement-пресеты-формата-csv-и-tsv"></a>

### Requirement: CSV and TSV format presets
The application SHALL save named sets of delimiter, encoding, quote character and header setting. Opening and export lists SHALL be stored separately and remain available after restarting.

<a id="scenario-повторное-открытие-с-пресетом"></a>

#### Scenario: Reopen with a preset
- **WHEN** the user selects a saved preset in the opening dialog
- **THEN** the application restores all four fields and immediately refreshes the preview with the selected format

<a id="scenario-повторный-экспорт-с-пресетом"></a>

#### Scenario: Export again with a preset
- **WHEN** the user selects a saved preset in the export dialog
- **THEN** the application restores all four fields and uses them to export the current selection

<a id="scenario-повторное-имя"></a>

#### Scenario: Duplicate name
- **WHEN** the user saves a preset under a name already in the current list
- **THEN** the application replaces the preset only after confirmation

<a id="scenario-переименование"></a>

#### Scenario: Rename
- **WHEN** the user gives a preset a new, unused name
- **THEN** the application saves its format under the new name and retains its default assignment if present
- **AND** another preset's name is not overwritten

<a id="scenario-удаление"></a>

#### Scenario: Delete
- **WHEN** the user confirms preset deletion
- **THEN** the application removes the preset and clears its default assignment if it pointed to that preset

<a id="scenario-отдельные-значения-по-умолчанию"></a>

#### Scenario: Separate defaults
- **WHEN** the user assigns a default preset for opening or export
- **THEN** it applies automatically the next time the relevant dialog opens, refreshing the opening preview
- **AND** the other dialog's assignment does not change

<a id="scenario-сброс-назначения"></a>

#### Scenario: Clear an assignment
- **WHEN** the user clears the default assignment
- **THEN** the dialog uses its normal initial format the next time it opens and the preset stays in the list

<a id="scenario-перенос-между-компьютерами"></a>

#### Scenario: Transfer between computers
- **WHEN** the user exports presets and imports the file on another computer
- **THEN** the JSON transfers both lists and both default assignments, including an unassigned default
- **AND** local presets without name matches stay in the lists

<a id="scenario-совпадение-при-импорте"></a>

#### Scenario: Import conflict
- **WHEN** the JSON and local settings contain a same-name preset in one list
- **THEN** the application displays conflicts and replaces entries only after confirmation
- **AND** declining leaves both lists and assignments unchanged

<a id="scenario-ошибка-в-json"></a>

#### Scenario: Invalid JSON
- **WHEN** the JSON cannot be read or contains an unsupported version, an invalid preset or an assignment to a missing preset
- **THEN** the application reports an error and changes neither list

<a id="requirement-недавние-файлы-csv-и-tsv"></a>

### Requirement: Recent CSV and TSV files
The application SHALL store up to ten unpinned recent CSV/TSV files, all pinned entries and their opening formats locally between runs.

<a id="scenario-повторное-открытие"></a>

#### Scenario: Reopen
- **WHEN** the user selects a file from File → Open Recent
- **THEN** the file opens with its last delimiter, encoding, quote character and header setting
- **AND** successful opening moves an unpinned entry to the top of ordinary history without duplication, while a pinned entry retains its position

<a id="scenario-сохранение-под-новым-именем"></a>

#### Scenario: Save under a new name
- **WHEN** Save As successfully saves a document to a new path
- **THEN** the new path appears in ordinary history with the saved file's format, or updates an existing entry

<a id="scenario-ошибка-повторного-открытия"></a>

#### Scenario: Reopening fails
- **WHEN** a recent file is deleted, moved or unreadable
- **THEN** the application reports an error, preserves the current table and does not reorder history

<a id="scenario-закрепление-и-открепление"></a>

#### Scenario: Pin and unpin
- **WHEN** the user pins a recent file
- **THEN** the entry appears above ordinary history, persists between runs and is not displaced by new files
- **AND** unpinning returns it to the top of ordinary history

<a id="scenario-удаление-отдельной-записи"></a>

#### Scenario: Remove one entry
- **WHEN** the user removes a pinned or ordinary entry
- **THEN** the entry disappears from history while the source file remains on disk

<a id="scenario-очистка-истории"></a>

#### Scenario: Clear history
- **WHEN** the user clears unpinned history
- **THEN** the application removes only unpinned entries and preserves pinned entries with their formats

<a id="requirement-вкладки-csv-и-tsv"></a>

### Requirement: CSV and TSV tabs
The application SHALL support multiple CSV/TSV files in one window with independent format settings, selections and unsaved edits.

<a id="scenario-открытие-и-переключение"></a>

#### Scenario: Open and switch
- **WHEN** the user opens another file through the dialog, history, a session or drag and drop, then returns to the previous tab
- **THEN** both tables remain open and retain their filters, sorting, unsaved edits and undo history separately

<a id="scenario-повторное-открытие-1"></a>

#### Scenario: Open again
- **WHEN** the user opens an already-open document
- **THEN** the application selects its tab and preserves its state

<a id="scenario-закрытие-с-правками"></a>

#### Scenario: Close with edits
- **WHEN** the user closes a changed tab or a window with changed documents
- **THEN** the application requires confirmation before discarding edits
- **AND** declining preserves the tabs and their edits

<a id="scenario-путь-назначения-открыт"></a>

#### Scenario: Destination path is open
- **WHEN** the user tries to save or export data to a file open or being written in another tab
- **THEN** the application reports this and leaves the file unchanged

<a id="requirement-сессия-вкладок-окна"></a>

### Requirement: Window tab session
The application SHALL save the order of open tabs, active tab, path, format, filters, sorting and visible columns of each file in one session file. The session SHALL reference source files and not write unsaved cell edits.

<a id="scenario-восстановление-окна"></a>

#### Scenario: Restore the window
- **WHEN** the user restores a saved session
- **THEN** files open in their saved order with their formats and selections
- **AND** the application selects the saved active tab

<a id="scenario-защита-старого-окна"></a>

#### Scenario: Protect the old window
- **WHEN** restoration is cancelled, any session file cannot be opened, or the user declines to discard unsaved edits
- **THEN** current tabs and their edits remain in place

<a id="scenario-одиночная-сессия"></a>

#### Scenario: Single-file session
- **WHEN** the user restores a single-file session in the previous format
- **THEN** the application restores it as a window with one tab

<a id="requirement-навигация-по-csv-и-вкладкам-с-клавиатуры"></a>

### Requirement: Keyboard navigation of CSV and tabs
The application SHALL support standard shortcuts for opening files, managing tabs and navigating to the edges of the current selection.

<a id="scenario-постраничная-прокрутка-с-подгрузкой"></a>

#### Scenario: Page scrolling with loading
- **WHEN** the user presses Page Down and the table loads rows or removes rows from the beginning of the buffer
- **THEN** the visible position and current cell are preserved while the relevant row remains in the buffer
- **AND** the next press continues scrolling down

<a id="scenario-переход-к-краям-выборки"></a>

#### Scenario: Navigate to selection edges
- **WHEN** Home or End, or the platform shortcut for beginning or end, is pressed in the table
- **THEN** the application navigates to the first or last row of the entire current selection, loading it in the background if necessary
- **AND** the number of buffered rows remains bounded

<a id="scenario-управление-вкладками"></a>

#### Scenario: Manage tabs
- **WHEN** the user invokes a standard open, new, close or switch-tab command
- **THEN** a CSV/TSV file dialog opens or the relevant tab action runs
- **AND** closing accounts for unsaved edits and leaves focus in the current tab

<a id="requirement-выравнивание-вкладок-csv-и-tsv"></a>

### Requirement: CSV and TSV tab alignment
The application SHALL place CSV and TSV tabs against the window's left edge.

<a id="scenario-открытие-второй-вкладки"></a>

#### Scenario: Open a second tab
- **WHEN** the user opens a second CSV or TSV file in the same window
- **THEN** the second tab appears to the right of the first
- **AND** the left edge of the first tab stays in place

<a id="requirement-переход-к-строке-csv-по-номеру"></a>

### Requirement: Go to a CSV row by number
The application SHALL allow navigating to a 1-based row number in the current selection of the active tab.

<a id="scenario-строка-вне-буфера"></a>

#### Scenario: Row outside the buffer
- **WHEN** the user enters an existing row number that has not loaded yet
- **THEN** the application loads the required page through a cancellable background operation and selects the row
- **AND** numbering follows the filter and sort order while the buffer remains bounded

<a id="scenario-неверный-номер"></a>

#### Scenario: Invalid number
- **WHEN** the user enters an invalid number or a number outside the selection
- **THEN** the application reports an error and preserves the current table and selection

<a id="requirement-поиск-по-текущей-выборке-csv"></a>

### Requirement: Search the current CSV selection
The application SHALL open the Find bar with the platform shortcut Ctrl/⌘+F, search visible columns for text without case sensitivity and highlight matching cells.

<a id="scenario-совпадение-вне-буфера"></a>

#### Scenario: Match outside the buffer
- **WHEN** the user searches for the next or previous match
- **THEN** the application finds the cell across the entire current selection, respecting filters, sorting and unsaved edits
- **AND** loads the row if necessary and selects the cell while maintaining a bounded buffer

<a id="scenario-отмена-и-смена-данных"></a>

#### Scenario: Cancellation and data changes
- **WHEN** the user cancels search, changes the text, edits data or changes the selection during search
- **THEN** a stale result does not change the selected cell or table

<a id="requirement-многострочный-редактор-ячейки-csv"></a>

### Requirement: Multiline CSV cell editor
The application SHALL open a separate multiline editor for the current editable cell with Shift+Enter.

<a id="scenario-подтверждение-значения"></a>

#### Scenario: Confirm a value
- **WHEN** the user confirms text containing a newline
- **THEN** the application changes only the selected cell in one Undo operation
- **AND** Save and Export preserve the newline inside the CSV field

<a id="scenario-отмена-диалога"></a>

#### Scenario: Cancel the dialog
- **WHEN** the user presses Escape or Cancel
- **THEN** the value and edit history remain unchanged

<a id="requirement-управление-столбцами-csv"></a>

### Requirement: Manage CSV columns
The application SHALL allow hiding columns from the header, finding columns by name and returning them to the view. At least one visible column SHALL remain in the view.

<a id="scenario-изменение-и-восстановление-раскладки"></a>

#### Scenario: Change and restore a layout
- **WHEN** the user drags a column, then saves and opens a session
- **THEN** the selection preserves column visibility and order
- **AND** export follows that order, while Save preserves the file's source order and applies edits to the correct cells

<a id="requirement-быстрый-фильтр-из-ячейки-csv"></a>

### Requirement: Quick filter from a CSV cell
The application SHALL offer an exact "equals" or "does not equal" filter for a cell's current value in its context menu, including unsaved edits.

<a id="scenario-единая-выборка"></a>

#### Scenario: Consistent selection
- **WHEN** the user applies a quick filter
- **THEN** the condition applies to the entire CSV and is included in unique values and export
- **AND** the condition appears separately in Selection, where it can be removed, and is saved in the session

<a id="scenario-пустое-значение"></a>

#### Scenario: Empty value
- **WHEN** the user filters by an empty cell
- **THEN** comparison distinguishes empty cells from the literal text NULL
- **AND** "does not equal" returns rows for which the exact "equals" comparison is false

### Requirement: Pin CSV columns

The application SHALL let users pin or unpin a visible CSV column from its header menu. Pinning SHALL display that column on the left without changing the order of saved or exported columns.

#### Scenario: Scroll with pinned columns

- **WHEN** the user pins a column and scrolls the table horizontally
- **THEN** the pinned area remains at the left and the other columns scroll
- **AND** vertical scrolling keeps both areas on the same rows

#### Scenario: Restore pinned column settings

- **WHEN** the user saves and restores a document or workspace session
- **THEN** each tab restores its pins by column name
- **AND** an older session without pin settings opens with no pins

### Requirement: Inspect a CSV record

The application SHALL provide a read-only view of the current CSV row as field and value pairs.

#### Scenario: Inspect the current selection

- **WHEN** the user opens Record View with a current row in the CSV table
- **THEN** the dialog shows the row number in the current selection and each visible field in table order
- **AND** it shows current cell values including unsaved edits and multiline text
- **AND** opening it does not load other rows or alter the table

### Requirement: Transpose a selected CSV range

The application SHALL provide a read-only transposed view of a selected rectangular range with at most 10,000 cells, without reading further CSV rows.

#### Scenario: Inspect a range

- **WHEN** the user opens Transpose Selection for a contiguous range
- **THEN** the dialog shows fields vertically in current header order and records horizontally with selection-relative row labels
- **AND** values include unsaved edits
- **AND** the original selection, data and export are unchanged

#### Scenario: Reject an excessive or disjoint selection

- **WHEN** the selection contains more than 10,000 cells or multiple rectangles
- **THEN** the application explains the limit and does not create a transposed table

### Requirement: Preview saved CSV text

The application SHALL let users switch between the table and a read-only preview of the saved source text using the file format encoding.

#### Scenario: Inspect source text

- **WHEN** the user selects Text
- **THEN** at most 128 Ki characters are read in the background
- **AND** the view identifies the saved source and discloses truncation
- **AND** it explains that filters and unsaved table edits are not represented

#### Scenario: Return to the table

- **WHEN** the user selects Table
- **THEN** the existing table state and unsaved edits remain intact
- **AND** pending text reads cannot replace the table

### Requirement: Copy ranges in selectable formats

The application SHALL provide Copy As TSV, CSV, JSON and Markdown for selected buffered cells, using visible column order and current edits. Standard Copy SHALL remain TSV.

#### Scenario: Copy structured values

- **WHEN** the user chooses a Copy As format
- **THEN** CSV/TSV quote delimiters and newlines, JSON retains null values, and Markdown escapes cell content
- **AND** only the selected range is copied without reading more rows

#### Scenario: Clipboard copy is too large

- **WHEN** the range exceeds 10,000 cells or the output exceeds 4 Mi UTF-8 bytes
- **THEN** the application warns and leaves the clipboard unchanged

### Requirement: Export the selection as JSON or Markdown

The application SHALL stream the full current CSV selection to a UTF-8 JSON or Markdown file, including filters, sorting, visible column order and unsaved edits.

#### Scenario: Export unloaded rows

- **WHEN** the user exports a selection larger than the preview buffer
- **THEN** all matching rows are written in selection order using bounded output batches
- **AND** JSON preserves nulls and Markdown escapes cell content

#### Scenario: Cancel or fail an export

- **WHEN** the export is cancelled, fails, or the source revision changes
- **THEN** the previous destination remains intact and temporary output is removed
- **AND** the source CSV and its aliases cannot be overwritten

### Requirement: Compare saved CSV files by key

The application SHALL compare all rows of two saved CSV/TSV snapshots using one to sixteen explicitly mapped key fields and show added, removed and changed records. Each complete key tuple SHALL be unique per file and each component SHALL be non-NULL and nonempty. Repeated individual components SHALL be allowed. Filters and unsaved table edits SHALL not affect this operation. Key and mapped-value equality SHALL use exact raw Unicode text without normalization or type coercion, preserving NULL versus empty text. Legacy single-key comparison SHALL remain supported.

#### Scenario: Compare compatible files

- **WHEN** saved files have a valid explicit key/value mapping, including differently named fields
- **THEN** exact tuple identities and null-safe mapped-value comparisons identify every differing record
- **AND** the read-only result shows counts, keys and before/after values in bounded asynchronously loaded pages ordered componentwise by raw key text

#### Scenario: Reject ambiguous keys or incompatible schemas

- **WHEN** either file contains duplicate complete keys, NULL/empty key components, unknown or reused bindings, or unaccounted source fields
- **THEN** comparison reports the problem instead of producing ambiguous or silently partial matches
- **AND** explicit ignored fields may differ without creating a difference

#### Scenario: Cancel comparison

- **WHEN** the user cancels preparation or closes a result with pending work
- **THEN** owned work is cancelled without modifying either source or publishing partial results
- **AND** temporary resources are released after active workers finish, including late retained Futures

### Requirement: Recover unsaved CSV edits

The application SHALL checkpoint committed unsaved edits separately from the source CSV and offer restoration at startup.

#### Scenario: Restore a crashed document

- **WHEN** a valid checkpoint matches the saved source revision and the user chooses Restore
- **THEN** the document restores edits, added and deleted rows, format, view settings and Undo/Redo history
- **AND** the source remains unchanged until explicit Save

#### Scenario: Protect incompatible or active recovery data

- **WHEN** a checkpoint is corrupt, its source is missing or changed, or another live application holds its lock
- **THEN** the application SHALL NOT apply or silently delete that checkpoint

#### Scenario: Save or discard changes

- **WHEN** the user saves the document, returns to the clean state, or explicitly discards edits
- **THEN** the obsolete checkpoint is removed
- **AND** choosing Later at startup keeps recovery data for a later launch

#### Scenario: Recovery storage fails

- **WHEN** a checkpoint cannot be written
- **THEN** the application reports that recovery is unavailable while keeping current in-memory edits

### Requirement: Replace text across the current CSV view

The application SHALL preview and apply literal case-insensitive replacement across all rows and visible columns of the current selection, including unloaded rows and unsaved edits. Preview readiness SHALL depend on completion of the current background task; cancellation, invalidation and a handled backend error SHALL preserve document edits and history.

#### Scenario: Preview and replace

- **WHEN** the user previews replacement of the first occurrence or all occurrences
- **THEN** the preview shows before/after values and counts without changing the document
- **AND** confirmation applies only the prepared snapshot, using the existing filter and sort order
- **AND** Undo reverts the complete replacement as one operation and Redo reapplies it

#### Scenario: Cancel or invalidate a preview

- **WHEN** preparation is cancelled, the replacement options change, or the source or document no longer matches the preview
- **THEN** stale changes SHALL NOT be applied and the original edits remain intact

#### Scenario: Literal replacement semantics

- **WHEN** text contains Unicode, multiple matches, newlines, or an empty replacement
- **THEN** matches use the existing search case rules, inserted text is not searched again, and unrelated or hidden cells remain unchanged

#### Scenario: Pending background preview

- **WHEN** the preview worker has started but has not completed
- **THEN** the application continues processing UI events, cancellation remains available and replacement confirmation stays disabled
- **AND** the document and history remain unchanged

#### Scenario: Late result after cancellation or invalidation

- **WHEN** the user stops a pending preview or changes replacement options before its worker finishes
- **THEN** a late result from that task SHALL NOT populate the active preview or enable confirmation for stale options
- **AND** a subsequent preview can complete and be used normally

#### Scenario: Preview backend error

- **WHEN** the current preview task returns a handled backend error
- **THEN** the dialog exposes an error state, keeps replacement confirmation disabled and preserves document edits and history
- **AND** the user can request another preview without reopening the document

### Requirement: Disk backed edit history

The application SHALL store cell patches and Undo/Redo values on disk, with memory usage independent of the number of cells changed by a bulk replacement.

#### Scenario: Replace millions of cells

- **WHEN** a prepared replacement is applied to a large current selection
- **THEN** the plan SHALL be consumed in bounded batches and published atomically
- **AND** one Undo or Redo SHALL switch the complete operation without loading its cells into RAM
- **AND** filters, sorting, unique, search, Save and export SHALL include the disk backed patches

#### Scenario: Cancel or fail preparation

- **WHEN** preparation is cancelled or disk writing fails
- **THEN** the prior document and its history SHALL remain intact

#### Scenario: Recover disk backed edits

- **WHEN** a recovery checkpoint is written and reopened
- **THEN** patches and history SHALL be saved and restored without materializing all cell values in RAM
- **AND** legacy version 1 checkpoints SHALL remain readable when their row mapping is unambiguous
- **AND** an ambiguous legacy row mapping SHALL fail clearly while retaining the checkpoint, never redirecting edits

### Requirement: Keyboard navigation across buffered CSV rows

Arrow, Tab, reverse Tab and page movement SHALL work across buffer boundaries without loading the whole selection; Go to Row SHALL accept a visible column and row.

#### Scenario: Use the grid action

- **WHEN** the user invokes the documented action on the current CSV view
- **THEN** it SHALL follow the contract in GRID_POLISH.md without altering unrelated cells
- **AND** disabled or invalid actions SHALL leave the document unchanged

### Requirement: Explicit bounded CSV selection

The application SHALL provide row, column, extend and shrink selection actions, scoped explicitly to buffered rows; selection SHALL remain bounded and report its size.

#### Scenario: Use the grid action

- **WHEN** the user invokes the documented action on the current CSV view
- **THEN** it SHALL follow the contract in GRID_POLISH.md without altering unrelated cells
- **AND** disabled or invalid actions SHALL leave the document unchanged

### Requirement: Explicit cell editing keyboard contract

Enter, F2 and double click SHALL start editing an editable cell; Enter SHALL confirm one Undo operation and Escape SHALL cancel without changing the document.

#### Scenario: Use the grid action

- **WHEN** the user invokes the documented action on the current CSV view
- **THEN** it SHALL follow the contract in GRID_POLISH.md without altering unrelated cells
- **AND** disabled or invalid actions SHALL leave the document unchanged

### Requirement: Consistent CSV cell context actions

Cell context menus SHALL reuse existing editing actions, preserve a selected range when invoked inside it, select an outside target, and support keyboard invocation.

#### Scenario: Use the grid action

- **WHEN** the user invokes the documented action on the current CSV view
- **THEN** it SHALL follow the contract in GRID_POLISH.md without altering unrelated cells
- **AND** disabled or invalid actions SHALL leave the document unchanged

### Requirement: Cell context shortcut with child editor focus

Shift+F10 and Menu SHALL open the cell actions menu exactly once when focus is in the CSV table or its inline cell editor, including a pinned column. These shortcuts SHALL NOT open the cell menu from unrelated input fields.

#### Scenario: Invoke from an inline editor

- **WHEN** an editable ordinary or pinned cell has an active inline editor and the user invokes Shift+F10 or Menu
- **THEN** the current input SHALL be committed before the cell actions menu opens
- **AND** the committed edit SHALL be reversible with one Undo

#### Scenario: Invoke outside the table

- **WHEN** focus is in the Find input and the user presses Shift+F10
- **THEN** the cell actions menu SHALL NOT open and the CSV SHALL remain unchanged

### Requirement: Opt-in keyboard routing diagnostics

The application SHALL support an opt-in JSONL trace of keyboard codes, native codes, modifiers, focus classes, shortcut ambiguity and cell menu stages. Diagnostics SHALL NOT consume events or record event text, document values or file names. Storage SHALL be bounded to a 1 MiB log and one backup. An unavailable output path SHALL NOT prevent application startup.

#### Scenario: Trace keyboard menu routing

- **WHEN** CSV_WORKBENCH_KEY_LOG names a writable file and the user sends Shift+F10
- **THEN** delivered Qt events and any shortcut/menu invocation SHALL be logged with focus and receiver classes
- **AND** absence of a delivered key event SHALL NOT be reported as a proven QAction failure

#### Scenario: Diagnostics disabled

- **WHEN** CSV_WORKBENCH_KEY_LOG is unset
- **THEN** the application SHALL NOT install a keyboard trace or create a trace file

### Requirement: Verify the actual cell actions popup

Keyboard menu regression tests SHALL verify the real active and visible QMenu, including pinned cells and inline editors. A main-window screenshot without the popup SHALL NOT by itself establish a keyboard routing failure.

#### Scenario: Open the real popup

- **WHEN** Shift+F10 is delivered to an ordinary or pinned cell or its inline editor
- **THEN** a visible QMenu SHALL become the active popup exactly once
- **AND** the trace SHALL record request, valid target, opening and closing in order

### Requirement: Complete cell values across the current view
The application SHALL offer Complete Value and Ctrl+Space in ordinary and pinned cell editors. Suggestions SHALL be distinct non-NULL values from the same column of the full current selection, including unloaded rows and committed unsaved edits. Prefix matching SHALL be literal and case sensitive, including an empty prefix. At most 100 values SHALL be returned in Unicode code point order and truncation SHALL be indicated.

#### Scenario: Complete an edited filtered column
- **WHEN** the user requests completion in a filtered or sorted view with unsaved edits
- **THEN** matching values SHALL include edited and unloaded rows that satisfy the current filters and SHALL exclude deleted or filtered-out rows

### Requirement: Cancellable bounded completion
Completion SHALL run in the background with bounded candidate storage and use the existing operation cancellation mechanism. Closing the editor or changing the prefix or document selection SHALL invalidate its request. Results SHALL NOT be applied to another editor, column, or tab.

#### Scenario: Cancel or supersede a request
- **WHEN** a request is cancelled or its editor, prefix or document changes before completion
- **THEN** the worker SHALL stop cooperatively and its result SHALL NOT open or alter a popup

### Requirement: Completion preserves cell editing history
Accepting a suggestion SHALL only replace editor text. Confirming the cell SHALL create one normal Undo operation; dismissing suggestions SHALL NOT commit a cell edit.

#### Scenario: Accept and undo a suggestion
- **WHEN** a user accepts a suggestion and confirms the cell
- **THEN** one Undo SHALL restore the previous value and Redo SHALL restore the accepted value

### Requirement: Native macOS table accessibility remains valid

The application SHALL retain a valid accessibility interface for ordinary and pinned tables when reading selected cells and changing columns. Accessibility MUST remain enabled.

#### Scenario: Native client reads selected cells after model changes

- **WHEN** a native client reads rows, selects rows and requests selected cells while the column count changes
- **THEN** the table interface remains valid, selected cells remain accessible and the process does not terminate

#### Scenario: Standalone macOS build is verified

- **WHEN** the standalone macOS application is built
- **THEN** the native regression check runs against the packaged Qt, and failure blocks the build

### Requirement: Column validation rules

The application SHALL allow text/integer/number/date/boolean and NULL allowance to be specified for each column without converting values. Settings SHALL be saved separately for each tab in the session.

#### Scenario: Invalid buffered value

- **WHEN** a cell value violates a rule
- **THEN** the table highlights it and explains the error, while still allowing CSV editing and saving

#### Scenario: Session round trip

- **WHEN** a session is saved and restored
- **THEN** rules and NULL allowance are restored for each tab, while older sessions open without rules

### Requirement: Full selection validation is cancellable

The application SHALL validate all rows of the current selection in the background, including edits, additions, deletions and configured hidden columns; cancellation SHALL preserve the table and edits.

#### Scenario: Invalid unloaded edited row

- **WHEN** an invalid value is outside the buffer or introduced by an edit
- **THEN** the total error count includes it without loading the entire selection into UI memory

#### Scenario: Cancel or change during validation

- **WHEN** the user cancels validation or changes the selection, rules or edits
- **THEN** the request stops and its late result is not displayed as current

### Requirement: NULL differs from empty text

The application SHALL distinguish NULL from an empty string when reading, displaying, editing, using Undo/Redo, saving and exporting.

#### Scenario: Empty value round trip

- **WHEN** NULL and an empty string are saved and reopened
- **THEN** an unquoted empty field reads as NULL and a quoted empty field as an empty string, including a single-column CSV

### Requirement: Format preview preserves missing and empty values

The format preview SHALL display an unquoted empty field as NULL and a quoted empty field as `""`, using the selected delimiter, encoding, quote character and header setting. Changing settings SHALL update this distinction without changing the source file.

#### Scenario: Missing and empty fields

- **WHEN** the user opens a sample with an empty field and a quoted empty field
- **THEN** the preview displays NULL and `""` separately, including a single-column file

#### Scenario: Quoted multiline and truncated input

- **WHEN** fields contain delimiters, doubled quotes or newlines, or the sample's last record is truncated
- **THEN** complete records are parsed without losing NULL/empty semantics, and the incomplete last record is not displayed

### Requirement: Cancellable buffered selection aggregates

The application SHALL calculate counts of all selected cells, NULLs, empty strings, numbers and skipped other values, along with numeric sum, average and min/max for the current buffer selection, including edits. Numeric arithmetic SHALL use 38 significant decimal digits; an absence of numbers SHALL differ from numeric zero.

#### Scenario: Mixed edited cells

- **WHEN** the selection contains numbers, text, NULL, empty strings and unsaved edits
- **THEN** each selected cell is counted once, categories are counted separately, numeric aggregates include only numbers and edits, and the source and Undo remain unchanged

#### Scenario: Cancel or supersede calculation

- **WHEN** the user cancels background calculation or changes the cell selection, data or view selection
- **THEN** the old request is cancelled and its late result is not displayed as current

#### Scenario: Shared pinned selection

- **WHEN** the user selects ordinary and pinned columns in a filtered, sorted table
- **THEN** aggregates use the actual selected values and current edits, regardless of source row and column positions

### Requirement: Bounded macOS accessible CSV viewport

On macOS the application SHALL expose visible CSV cells, their values, coordinates, selection and focus through a bounded accessible viewport, retaining keyboard navigation and native editor access without enumerating all buffered cells or disabling Accessibility.

#### Scenario: Wide selected buffer
- **WHEN** an accessibility client traverses a 200-row, 2000-column CSV buffer with all cells selected
- **THEN** the hierarchy and retained cell cache are bounded by the viewport and the application remains responsive to operation cancellation

#### Scenario: Changed viewport and pinned edits
- **WHEN** the user scrolls, changes columns, resets the model or edits a pinned cell
- **THEN** accessible cells represent valid current indices and values, native editors remain reachable and stale cells do not accumulate

<a id="requirement-потоковый-предпросмотр-широкого-csv"></a>

### Requirement: Streaming wide CSV preview

The application SHALL open and read pages of CSV files wider than 2048 columns for the original `Selection()` through the standard CSV parser and existing blocks targeting 8 MiB, using the canonical DuckDB `LIMIT 0` schema and retaining the 512 MiB DuckDB budget. The application SHALL close the schema-discovery connection before accumulating a page. Pages SHALL preserve row and column order, format, Unicode and the NULL/empty-string distinction without requiring a complete Parquet preparation or introducing the standard 131 072-character field limit. This path does not apply to sorting, filtering, queries with edits, Save, export, SQL or prepared results; their wide variants are not considered fixed by this requirement.

<a id="scenario-открытие-и-страницы-широкого-источника"></a>

#### Scenario: Open and page through a wide source
- **WHEN** the user opens the reference CSV of 600 rows and 4000 columns, sized 242 422 890 bytes, without selection transformations
- **THEN** the application displays canonical headers and the first page without a wide DuckDB row query or raising its budget
- **AND** subsequent pages and the last page preserve order, data and a correct continuation flag

<a id="scenario-формат-и-значения-на-границах-блоков"></a>

#### Scenario: Format and values across block boundaries
- **WHEN** a wide CSV uses the selected delimiter, quote character, encoding or headerless mode and contains Unicode, NULL, empty strings and multiline fields
- **THEN** streaming preview preserves the same column names and values across block and page boundaries

<a id="scenario-отмена-потокового-предпросмотра"></a>

#### Scenario: Cancel streaming preview
- **WHEN** the user cancels a wide page read
- **THEN** the application stops processing, checking cancellation at block boundaries, returns no partial page and releases reading and temporary-decoding resources
- **AND** the source CSV remains unchanged

<a id="scenario-граница-применения"></a>

#### Scenario: Scope boundary
- **WHEN** a source has at most 2048 columns or a query uses a transformed `Selection()` or a separate edit path
- **THEN** the existing execution path applies without raising the DuckDB budget
- **AND** successfully opening a wide source is not presented as a guarantee that its sorting, editing or Save will succeed

<a id="requirement-операции-всей-широкой-выборки-через-дисковое-хранение"></a>

### Requirement: Disk-backed operations on the entire wide selection

The application SHALL filter, sort and read pages of sources wider than 2048 columns without a full wide DuckDB projection, retaining the production DuckDB budget of 512 MiB. Complete rows SHALL be stored on disk, while sorting SHALL use the necessary keys and a stable row identifier. The result SHALL account for all rows, including unloaded rows, edits and structural changes, preserving existing AND/OR logic, exact filter conditions, multiple keys, NULL last and Unicode handling.

<a id="scenario-сортировка-полного-результата-и-равные-ключи"></a>

#### Scenario: Sort the full result with equal keys
- **WHEN** the user sorts a wide CSV by multiple columns
- **THEN** pages display complete row values in key order across the entire CSV
- **AND** NULL comes last and equal keys retain source row order

<a id="scenario-правка-неподгруженной-строки-меняет-выборку"></a>

#### Scenario: Editing an unloaded row changes the selection
- **WHEN** an edit snapshot changes a filter or sort value in a row outside the loaded buffer
- **THEN** the query uses the effective value and returns the stable source row identifier
- **AND** added rows participate, deleted rows are excluded, and Undo/Redo restores the relevant version

<a id="requirement-сохранение-и-экспорт-широкого-документа"></a>

### Requirement: Save and export a wide document

The application SHALL save all effective rows and source columns of a wide CSV regardless of the current filter, sorting and visible columns. Export SHALL apply the current selection and chosen column order to every matching row. Both paths SHALL preserve format settings, Unicode and the NULL/empty-string distinction; cancellation, a revision change or a write error SHALL preserve the previous destination file and release operation resources. Save SHALL preserve existing destination permissions.

<a id="scenario-save-при-активном-фильтре"></a>

#### Scenario: Save with an active filter
- **WHEN** the user saves a wide document with edits hidden by the current filter or column selection
- **THEN** the saved CSV contains all effective rows and source columns in source order
- **AND** a separate export contains only the current selection with its sorting and selected columns

<a id="scenario-отмена-или-изменение-источника-перед-публикацией"></a>

#### Scenario: Cancellation or source change before publication
- **WHEN** a wide CSV write is cancelled or the source revision changes before the final check
- **THEN** the application does not replace the existing destination file
- **AND** incomplete temporary data is released

<a id="requirement-потребители-эффективной-широкой-выборки"></a>

### Requirement: Consumers of the effective wide selection

Unique values, search, completion, replacement and value validation SHALL use the effective wide selection with edits and filters without a hidden full DuckDB projection. Unique SHALL calculate frequencies across the entire selection and preserve the NULL/empty-string distinction. These operations SHALL retain existing output limits, background execution and cancellation. The independent file-comparison and SQL-editor backends are outside this requirement.

<a id="scenario-unique-и-поиск-после-правок"></a>

#### Scenario: Unique values and search after edits
- **WHEN** the user runs unique values or search on a wide document with filters and unsaved edits
- **THEN** the operation includes unloaded, added and changed rows and excludes deleted rows
- **AND** frequencies and match positions correspond to the current selection

<a id="scenario-отмена-тяжёлой-операции"></a>

#### Scenario: Cancel a heavy operation
- **WHEN** the user cancels a wide-selection operation
- **THEN** the operation stops through the existing cancellation token and publishes no partial result
- **AND** the source CSV remains unchanged

<a id="requirement-изоляция-отображения-производных-результатов-от-правок-csv"></a>

### Requirement: Isolate derived-result display from CSV edits

The application SHALL display derived unique, SQL and file-comparison results without reapplying source CSV edits using result coordinates. The source table SHALL continue to display its edits correctly while editing is temporarily blocked. Switching views SHALL preserve document history and Undo/Redo.

<a id="scenario-unique-после-правки-и-сохранения"></a>

#### Scenario: Unique values after editing and saving
- **WHEN** the user has edited a cell, saved the document through Save As and opened unique values
- **THEN** each unique-result cell displays the grouping result value
- **AND** matching a previous edit's row or column number does not change the result

<a id="scenario-возврат-к-исходной-таблице"></a>

#### Scenario: Return to the source table
- **WHEN** the user returns from a derived result to CSV
- **THEN** the source table displays effective values using stable source cell addresses
- **AND** edit history, Undo/Redo and saved state are retained

<a id="scenario-фоновая-операция-временно-запрещает-редактирование"></a>

#### Scenario: Background operation temporarily disables editing
- **WHEN** the source table temporarily blocks editing during a background operation
- **THEN** its visible cells continue to include document edits

<a id="requirement-ограниченная-подготовка-схемы-широкого-csv"></a>

### Requirement: Bounded wide CSV schema preparation

Schema and statistics discovery for wide CSV files SHALL retain bounded memory before choosing the streaming backend. Increasing the row count SHALL NOT cause full wide materialization just to obtain headers. Canonical column names, selected format, cancellation and source-file immutability SHALL be preserved.

<a id="scenario-открытие-более-длинного-широкого-файла"></a>

#### Scenario: Open a longer wide file
- **WHEN** the user opens the reference 6000 × 4000 CSV sized 2 469 773 890 bytes
- **THEN** schema discovery, page display and counting 6000 rows finish with a 512 MiB DuckDB budget
- **AND** the application uses the streaming wide backend and does not change the source file

<a id="scenario-отмена-подготовки"></a>

#### Scenario: Cancel preparation
- **WHEN** the user cancels metadata discovery or row counting
- **THEN** the operation stops through the existing cancellation token
- **AND** incomplete data is not published and resources are released

<a id="requirement-отзывчивость-accessibility-при-фоновом-разборе-широкого-csv"></a>

### Requirement: Responsive Accessibility during background wide CSV parsing

The application SHALL allow Cocoa Accessibility to read the visible table and focus during background streaming operations on wide CSV files. Background parsing SHALL NOT prevent access to Python UI callbacks until the entire file is finished. Active cancellation SHALL preserve the previous view and exclude publication of a late result.

<a id="scenario-native-ax-во-время-обработки"></a>

#### Scenario: Native AX during processing
- **WHEN** a real worker is processing a wide CSV and Cocoa reads the hierarchy, focus and visible-cell values
- **THEN** the request finishes while the operation is still running
- **AND** the accessible hierarchy remains bounded by the viewport

<a id="scenario-отмена-и-продолжение-работы"></a>

#### Scenario: Cancel and continue working
- **WHEN** the user cancels an observed active heavy operation
- **THEN** the cancel button returns to its inactive state and the previous table remains
- **AND** subsequent navigation works without late application of the cancelled result

<a id="scenario-локальный-поиск-фокуса"></a>

#### Scenario: Local focus lookup
- **WHEN** the current visible cell, its editor or a scrollbar has focus
- **THEN** Accessibility returns that element without reading unrelated cell states
- **AND** the pinned pane uses shared keyboard focus, while focus leaving the table does not return the old cell

<a id="requirement-диагностируемая-нативная-проверка-macos-intel"></a>

### Requirement: Diagnosable native macOS Intel check

The native Accessibility check SHALL report starting and completed phases with immediately flushed output, so an external timeout of the source or frozen process identifies the last phase reached. A macOS Intel timeout fix SHALL address the confirmed cause while retaining real Cocoa, QTBUG-149612 checks, the bounded viewport hierarchy, focus and the ordinary/pinned cell editor, a real active CSV worker and its cancellation. Skipping the check, using offscreen, retrying or merely increasing the timeout SHALL NOT count as a fix.

<a id="scenario-подпроцесс-прерван-внешним-таймаутом"></a>

#### Scenario: Subprocess interrupted by an external timeout
- **WHEN** a source or frozen process does not complete the next native-check phase before an external timeout
- **THEN** the log contains flushed messages for the start of that phase and earlier completed phases
- **AND** the timeout remains a check failure rather than a successful result

<a id="scenario-source-и-автономная-сборка-intel-проверены"></a>

#### Scenario: Source and standalone Intel build verified
- **WHEN** a macOS Intel timeout fix is accepted
- **THEN** the source check and `--accessibility-smoke-test` invocation of the packaged executable pass with the native checks retained
- **AND** standalone builds of the same final commit pass on Windows, Linux, macOS Intel and Apple Silicon
- **AND** both macOS architectures run frozen Cocoa smoke, whose failure blocks the build

<a id="requirement-ограниченная-обработка-смены-выделения-macos"></a>

### Requirement: Bounded macOS selection-change handling

On macOS, the main and pinned CSV tables SHALL handle range-selection changes without expanding all selected or deselected cells just to obtain the first index. Base repainting, actual selection, focus and bounded Accessibility notifications SHALL be preserved. Other operating systems SHALL retain the normal Qt handler.

<a id="scenario-полное-выделение-заменяется-одной-ячейкой"></a>

#### Scenario: Full selection replaced by one cell
- **WHEN** the user selects the entire 200 × 2000 buffer, then leaves one cell selected with a shared selection model for the main and pinned tables
- **THEN** the transition does not call `flags` for all 400 000 cells by expanding Qt ranges
- **AND** the selection and its display match the new cell, and native Accessibility remains functional

<a id="requirement-операции-sql-и-сравнения-широких-сохранённых-csv"></a>

### Requirement: SQL and comparison operations on wide saved CSV files

SQL and comparison SHALL process reference CSV files 4000 columns wide without fully materializing the wide file in Python memory or increasing the 512 MiB DuckDB budget. SQL SHALL retain one DuckDB-dialect SELECT over the entire saved source, repeated reads of csv_data and the prohibition on arbitrary external access. Comparison SHALL retain unique nonempty keys, exact NULL-safe values, key sorting, difference categories and bounded result pages.

<a id="scenario-sql-обрабатывает-строки-за-пределами-предпросмотра"></a>

#### Scenario: SQL processes rows beyond the preview
- **WHEN** the user runs a reference aggregation, narrow-projection sort, CTE or SELECT * on a wide saved CSV
- **THEN** the query includes the entire file and displays at most 200 rows with a continuation flag
- **AND** canonical columns, text values, Unicode, NULL and empty strings are preserved
- **AND** reads outside the exact list of prepared internal chunks and modifying queries remain prohibited

<a id="scenario-сортировка-тысяч-выходных-столбцов"></a>

#### Scenario: Sort thousands of output columns
- **WHEN** the user runs SELECT * with ORDER BY on a key column against the reference 600 × 4000 and 6000 × 4000 sources
- **THEN** the preview contains the first 200 rows of the complete sorted source with a 512 MiB DuckDB budget
- **AND** data beyond the preview affects the result, while the continuation flag is determined from row 201
- **AND** time, whole-process peak RSS and observed temporary disk are measured separately

<a id="scenario-ограничение-предпросмотра-сохраняет-семантику-sql"></a>

#### Scenario: Preview limit preserves SQL semantics
- **WHEN** a query contains CTEs, expressions or multiple ORDER BY keys, NULLS FIRST/LAST, and its own LIMIT and OFFSET
- **THEN** the preview matches the first 200 rows of the complete user-query result
- **AND** the preview limit does not replace the user's LIMIT or lose OFFSET, and preserves output column types and order

<a id="scenario-ленивый-источник-сохраняет-границы-sql-sandbox"></a>

#### Scenario: Lazy source preserves SQL sandbox boundaries
- **WHEN** csv_data is represented by internal Parquet chunks of the current CSV
- **THEN** only their exact absolute paths are allowed, with external access disabled and configuration locked
- **AND** user SQL cannot read the source CSV, unrelated Parquet files or globs
- **AND** the view remains lazy and does not materialize the entire source on creation

<a id="scenario-произвольный-sql-достигает-лимита-ресурсов"></a>

#### Scenario: Arbitrary SQL reaches a resource limit
- **WHEN** intermediate data of an arbitrary SELECT exceeds the engine budget
- **THEN** the operation may fail with a resource error without publishing a partial result
- **AND** temporary files are removed and the source CSV remains unchanged

<a id="scenario-широкое-сравнение-и-повторное-чтение-результата"></a>

#### Scenario: Wide comparison and rereading the result
- **WHEN** two wide CSV files with matching column names and a unique nonempty key are compared
- **THEN** Added, Removed and Changed are computed exactly regardless of column and row order
- **AND** the result is sorted by key and read in pages, including unloaded rows
- **AND** result width is considered when selecting a safe backend

<a id="requirement-отмена-и-ресурсы-широких-sql-и-сравнения"></a>

### Requirement: Cancellation and resources for wide SQL and comparison

Operations SHALL remain cancellable during reading and execution, release temporary resources on cancellation/error and preserve source CSV files. Result dialogs SHALL use a viewport-bounded Accessibility hierarchy. Acceptance SHALL include reproducible time, peak RSS and observed temporary disk on two wide CSV sizes.

<a id="scenario-отмена-начавшейся-операции"></a>

#### Scenario: Cancel an operation that has started
- **WHEN** cancellation is requested after reading or querying/merging has actually started
- **THEN** the operation ends with CancelledError without a partial result or remaining temporary payloads
- **AND** sources remain unchanged and a late result does not replace the current table

<a id="scenario-широкий-результат-доступен-без-полной-ax-таблицы"></a>

#### Scenario: Wide result accessible without a complete AX table
- **WHEN** an SQL or comparison dialog with thousands of columns opens
- **THEN** Accessibility uses the existing bounded visible-cell hierarchy
- **AND** the result remains read-only and comparison pages retain their behavior

### Requirement: Browse immutable full SQL results

The application SHALL execute one read-only SELECT over the saved CSV and retain its complete ordered result on disk, preserving SQL types, NULL, empty text, Unicode, user LIMIT and OFFSET. A separate result tab SHALL load bounded pages smoothly without repeating the source query or modifying the CSV. Closing a tab SHALL cancel its jobs, reject late results and release temporary storage after active readers finish. Existing CSV sessions SHALL preserve their file-only semantics.

#### Scenario: Browse beyond the preview cap

- **WHEN** a query returns more than 200 rows and the user scrolls past the initially loaded rows
- **THEN** the tab loads further rows of the same immutable result with a bounded GUI buffer

### Requirement: Search and export the complete SQL result

The application SHALL provide cancellable background literal case-insensitive search and CSV, JSON and Markdown export over all SQL result rows, including unloaded rows. Export SHALL preserve row/column order, reject the source CSV as a destination and publish atomically; cancellation SHALL preserve an existing destination. The source sandbox, DuckDB budget and bounded wide-sort path SHALL remain enforced.

#### Scenario: Cancel export or search

- **WHEN** the user cancels an active search or full-result export
- **THEN** the tab remains usable, no stale match is applied and an existing destination is unchanged

<a id="requirement-виртуальный-диапазон-всей-текущей-выборки"></a>

### Requirement: Virtual range across the entire current selection

The application SHALL represent a selected range using global positions in the current effective selection and visible column names, preserving it when the buffer changes. Counting, aggregates, export and bulk fill/clear SHALL include every row in the range, including unloaded rows and unsaved edits, without storing all selected cells in RAM.

<a id="scenario-диапазон-за-пределами-буфера"></a>

#### Scenario: Range beyond the buffer
- **WHEN** the user selects a range spanning multiple batches of the current selection and scrolls the table
- **THEN** global boundaries and selected fields are preserved regardless of buffered-row eviction
- **AND** aggregates and export use the entire range in current selection order

<a id="scenario-вся-выборка-с-правками"></a>

#### Scenario: Entire selection with edits
- **WHEN** the user selects all rows or an entire visible column of a filtered CSV
- **THEN** the row count is determined by the entire effective selection with edits, inserted rows and deleted rows
- **AND** the selected range is not limited by the loaded row count or the source CSV size before filtering

<a id="scenario-точные-значения-и-формат-экспорта"></a>

#### Scenario: Exact values and export format
- **WHEN** a range contains NULL, empty text, Unicode or values with delimiters and quotes
- **THEN** aggregates distinguish NULL/empty and use shared numeric semantics
- **AND** export preserves the selected column order and format settings with exact values

<a id="scenario-одна-массовая-правка"></a>

#### Scenario: One bulk edit
- **WHEN** the user fills or clears a range after filtering and sorting
- **THEN** the application changes the corresponding source cells using stable row identifiers
- **AND** the entire confirmed batch forms one Undo/Redo operation and is stored on disk
- **AND** clearing to NULL differs from filling with an empty string

<a id="scenario-отмена-и-ошибка"></a>

#### Scenario: Cancellation and error
- **WHEN** the user cancels an operation during reading or writing, or an error occurs
- **THEN** the unconfirmed batch is not applied, the edit transaction rolls back, and temporary readers and owned results are released
- **AND** cancelled or failed export does not replace the previous destination file or change the source CSV

<a id="scenario-устаревший-диапазон-или-результат"></a>

#### Scenario: Stale range or result
- **WHEN** the source, filter, sorting, layout, edit history or document changes during work
- **THEN** the application invalidates the previous range and does not publish its result into the new context
- **AND** boundaries outside the current selection are rejected as a whole

### Requirement: Review unsaved CSV changes against the saved document
The application SHALL display changes throughout the document relative to the last saved state, including unloaded rows and edits outside the current filter. The saved snapshot MUST remain available after Undo and a new history branch, and be restored with unsaved edits after a crash.

#### Scenario: Effective values and row presence
- **WHEN** the user opens a review of a changed document
- **THEN** the review shows changed cells' before and after values, distinguishes NULL from an empty string and displays added and deleted rows
- **AND** an edit equal to the saved effective value creates no entry
- **AND** two absent rows create no hidden cell-change entries

#### Scenario: Bounded cancellable review
- **WHEN** a document contains bulk unsaved edits
- **THEN** preparation runs in the background with cancellation, the full review is stored on disk, and the dialog shows at most 100 records and 1000 characters of each value
- **AND** cancellation and errors close streams and remove temporary storage without changing the document

### Requirement: Revert reviewed CSV changes as one Undo operation
The application SHALL allow reverting selected review entries or all entries in one Undo operation. Reverting MUST preserve all unrelated edits and full values, even if their display was truncated.

#### Scenario: Selective cell and row revert
- **WHEN** the user reverts selected cells
- **THEN** only those cells receive their saved values and other edits remain
- **WHEN** the user reverts a row deletion
- **THEN** the row is restored while preserving existing edits to its cells
- **WHEN** the user reverts the addition of a new row
- **THEN** the new row disappears without changing other rows

#### Scenario: Stale or cancelled revert
- **WHEN** current edits or the source CSV revision change after preparation, or the user cancels the operation
- **THEN** the application publishes no stale result and adds no partial Undo operation

#### Scenario: Go to the original cell
- **WHEN** the user chooses to navigate to a changed cell or an added row
- **THEN** the application uses the stable source row identifier and source column to find its position in the current selection
- **AND** navigation is unavailable for a deleted row

<a id="requirement-редактируемая-панель-текущей-записи"></a>

### Requirement: Editable current-record panel

The application SHALL display the current record in a nonmodal panel with field and value search, virtual display of wide rows and a viewport-bounded Accessibility hierarchy on macOS. The panel SHALL use current document values, distinguish NULL from an empty string and submit edits through the shared cell-editing and Undo/Redo path.

<a id="scenario-просмотр-и-поиск-поля-широкой-записи"></a>

#### Scenario: Browse and search a wide record's fields
- **WHEN** the user opens the current-record panel for a 4000-column CSV and enters part of a field name or value
- **THEN** the panel displays matching fields in the current record, preserving exact values and correspondence to source columns
- **AND** the panel stores only the current record and does not create a separate QWidget editor for each field
- **AND** the main table remains available

<a id="scenario-правка-после-фильтра-и-сортировки"></a>

#### Scenario: Edit after filtering and sorting
- **WHEN** the user changes a field value in the current filtered, sorted record
- **THEN** the application changes the corresponding source cell through the normal document mechanism
- **AND** the table and panel display the accepted value, and shared Undo/Redo undoes and redoes the edit
- **AND** an edit-application error leaves no unconfirmed value in the panel

<a id="scenario-null-и-пустая-строка"></a>

#### Scenario: NULL and empty string
- **WHEN** a field contains NULL or an empty string, or the user chooses Set NULL / Set Empty
- **THEN** the panel distinguishes a missing value from empty text and submits None or an empty string without conflating them

<a id="scenario-переход-между-записями"></a>

#### Scenario: Navigate between records
- **WHEN** the user chooses Previous or Next
- **THEN** the application navigates to the adjacent row of the current selection, loading it outside the current buffer if necessary
- **AND** the panel updates with current model values without changing filters or sorting

<a id="scenario-старый-редактор-при-смене-контекста"></a>

#### Scenario: Old editor during a context change
- **WHEN** the record, page, tab or model changes during an unfinished field edit
- **THEN** the old editor closes without applying text to the new context
- **AND** a late commit from the old editor does not change another record

<a id="scenario-результат-только-для-чтения"></a>

#### Scenario: Read-only result
- **WHEN** the panel displays unique values or a document temporarily unavailable for editing
- **THEN** values are available for browsing and search, while editing and NULL/empty modification actions are disabled

### Requirement: Structured CSV cell value editor
The Shift+Enter value editor SHALL offer Text, JSON and XML modes with syntax highlighting and explicit validation and formatting commands. Choosing a mode, opening, Save and Export MUST NOT automatically format text or reject an ordinary value because of a JSON/XML syntax error.

#### Scenario: Explicit validation and formatting
- **WHEN** the user validates invalid JSON or XML
- **THEN** the editor displays an error with its position, leaves the text unchanged and allows it to be saved as an ordinary value
- **WHEN** the user explicitly formats a valid value
- **THEN** JSON preserves numbers, duplicate keys and string tokens, while XML preserves textual whitespace, attributes, comments, CDATA and `xml:space`

#### Scenario: Confirming or cancelling a structured edit
- **WHEN** the user confirms a changed value in an editable cell
- **THEN** the application applies one edit through existing Undo/Redo
- **WHEN** the user presses Escape or Cancel, or the source cell has become stale
- **THEN** the model and edit history remain unchanged

#### Scenario: NULL and empty text
- **WHEN** the source cell contains NULL or an empty string
- **THEN** the editor distinguishes those states and preserves them when confirmed unchanged
- **AND** the NULL toggle allows explicitly choosing a missing value or ordinary text

#### Scenario: Bounded local XML processing
- **WHEN** the user validates or formats XML with a DTD, external entities or declared entities
- **THEN** the editor rejects structured processing without reading files or the network
- **WHEN** a value exceeds the size or depth limit
- **THEN** the editor explains the limit and preserves the ability to edit the source text without structured processing

### Requirement: Close disk result statements before releasing storage

The application SHALL explicitly close unfinished SQLite cursors and nested generators on normal completion, early closure, cancellation or disk-result read errors. Statement closure SHALL precede connection closure, reader-lease release and deletion of an owned temporary result, even if the exception and its traceback remain alive. Deletion errors SHALL NOT be suppressed instead of properly closing resources.

#### Scenario: Cancel a wide selection operation with retained traceback

- **WHEN** aggregates, fill or export of a virtual selection are cancelled after actual reading of a wide SQLite result starts
- **AND** a future or diagnostic code retains the exception, traceback and cursor
- **THEN** the cursor closes before its owned result is removed
- **AND** cancellation returns as cancellation without a Windows open-file error
- **AND** the source CSV, active edits and previous export file remain unchanged

#### Scenario: Cancel a direct wide reader

- **WHEN** reading a page, row stream or values from WideResult is interrupted by cancellation or generator closure
- **THEN** its SQLite cursor closes regardless of the Python frame's lifetime
- **AND** the owner can clean up the temporary result after the reader finishes

#### Scenario: Release a cancelled SQL snapshot reader

- **WHEN** a cancelled or early-closed full-SQL-result reader finishes its reader lease
- **THEN** the SQLite cursor is already closed
- **AND** requested snapshot closure removes scratch after the last active reader without a retained file descriptor

#### Scenario: Cancel preparing a selected revert

- **WHEN** selected-Revert preparation is cancelled after reading the disk change plan starts
- **THEN** the plan cursor and change generator close before the exception returns
- **AND** the new-edit transaction rolls back, the active snapshot remains unchanged and the plan can close without an open-file error

### Requirement: Reveal the SQL navigation target

After Go to Row or a successful search, the application SHALL display the selected SQL-result cell within the table viewport, including navigation into unloaded pages and from the result's end to its beginning. Scrollbar updates SHALL preserve Qt's internal scroll synchronization and SHALL NOT trigger recursive page loading while applying a page.

#### Scenario: Navigate to the last row in an unloaded page

- **WHEN** the user navigates to the last SQL-result row outside the current buffer
- **THEN** the required page loads with the existing buffer limit
- **AND** the selected cell is visible without an extra arrow press or scroll

#### Scenario: Find a match in the first page from the last page

- **WHEN** search from the last buffer finds a cell on the first result page
- **THEN** the application displays the matched cell within the viewport
- **AND** Match found corresponds to the visible selected cell

### Requirement: Read CSV records with mixed line endings consistently

The application SHALL open valid CSV files with CR, LF and CRLF record endings, including combinations in one file and headerless mode. Preview, schema, page reading, counting and whole-selection operations SHALL determine records and columns consistently. Newlines inside quoted fields SHALL remain part of the value. Reading SHALL preserve Unicode, the NULL/empty-string distinction, custom delimiter and quote character, bounded memory and cancellation without changing the source file.

#### Scenario: Open a headerless CSV containing different record terminators

- **WHEN** a headerless CSV contains records ending in CR, LF and CRLF and quoted fields with newlines
- **THEN** the preview and main table display the same records without losing the first row
- **AND** schema, counting and selection use the same values and canonical column names

#### Scenario: Preserve custom format and nullable values

- **WHEN** mixed line endings occur in a CSV with a custom delimiter and quote character, Unicode, NULL and empty text
- **THEN** all reading paths preserve those values and newlines inside fields
- **AND** the source file is not changed

#### Scenario: Mixed record endings appear beyond schema sampling

- **WHEN** mixed endings appear after the bounded schema sample
- **THEN** complete reading, sorting and unique values preserve all records and their values
- **AND** ordinary UTF-8 files do not require a full preliminary scan for the first page

#### Scenario: Keep strict validation and cancellation

- **WHEN** a valid mixed ending requires temporary normalization or a malformed record occurs
- **THEN** the application retains strict quote and record-width validation
- **AND** cancellation and errors remove temporary files and preserve the previous destination file

### Requirement: Show complete SQL result row numbers

The application SHALL allocate enough width to the SQL-result vertical header for the complete maximum row number, accounting for the current standard font and Qt padding. Long numbers SHALL remain fully visible during distant navigation and bounded-buffer changes. Calculating width SHALL NOT require reading or materializing every SQL-result row.

#### Scenario: Show the last row number in a large SQL result

- **WHEN** the user navigates to the last row of a result with 5 or 20 million rows
- **THEN** the header displays the complete target row number
- **AND** the selected cell remains visible with the existing buffer limit

#### Scenario: Keep sufficient width while replacing the buffer

- **WHEN** the user returns from the SQL result's end to its beginning or crosses a loaded-page boundary
- **THEN** header width remains sufficient for the maximum result row number
- **AND** the application does not read the entire result to size the header

### Requirement: Preserve cancellation across DuckDB query startup

The application SHALL retain cancellation of a heavy operation received after the last token check and before the DuckDB query actually starts. A cancelled operation SHALL finish as cancelled, publishing no late result or partial file. The supporting mechanism SHALL exist only for a cancelled active connection and finish before it closes, without waiting for the worker in the UI.

#### Scenario: Cancel between the last check and native execute

- **WHEN** the token is cancelled after a successful check while the next native query has not started yet
- **THEN** cancellation is not lost when the query starts
- **AND** the worker finishes the operation as cancelled

#### Scenario: Finish cancellation before closing the connection

- **WHEN** the cancelled context finishes or cancel is called multiple times
- **THEN** the supporting notifier is not duplicated and finishes before the connection closes
- **AND** interrupt is not called on an already-closed connection

#### Scenario: Keep ordinary operations unchanged

- **WHEN** an operation is not cancelled or its token is cancelled before opening the connection
- **THEN** no repeated-interrupt thread is created for it
- **AND** existing engine budgets and atomic publication are retained

<a id="requirement-фильтр-столбца-по-нескольким-точным-значениям"></a>

### Requirement: Filter a column by multiple exact values

The application SHALL store at most one group of selected exact values per column. Values within a group SHALL combine through OR with NULL-safe comparison; groups of different columns SHALL combine through AND with the existing group of text and exact conditions. The `match_any` mode SHALL act only within the existing group.

<a id="scenario-несколько-значений-и-независимые-условия"></a>

#### Scenario: Multiple values and independent conditions

- **WHEN** the user checks `new` and `ready` in the status column and keeps an active filter on another column
- **THEN** the selection contains only rows with one of those two exact values that also satisfy the other filter
- **AND** legacy OR conditions remain one group within the overall AND
- **AND** the table, unique values and export apply the same predicate to every row, including unloaded rows and unsaved edits

<a id="scenario-null-пустая-строка-и-пустой-набор"></a>

#### Scenario: NULL, empty string and empty set

- **WHEN** the user selects NULL, an empty string or the literal text `NULL`
- **THEN** those values SHALL remain distinguishable when calculating and applying the filter
- **AND** applying an empty set of selected values yields zero rows
- **AND** absence of that column's group imposes no such restriction

<a id="requirement-полный-список-значений-столбца-с-частотами"></a>

### Requirement: Complete column value list with frequencies

The application SHALL obtain values and their frequencies across all effective rows of the current selection with edits. This calculation SHALL exclude only the selected column's own `value_filters` group; all other conditions SHALL remain. The result SHALL be read in deterministic pages of at most 200 values with a bounded UI buffer.

<a id="scenario-действующий-фильтр-того-же-столбца"></a>

#### Scenario: Active filter on the same column

- **WHEN** the user opens a column's value list with its own selected-value group and a text or quick exact condition on that same column
- **THEN** its own group temporarily does not restrict the available choices
- **AND** the text or quick exact condition and filters on other columns continue to restrict calculation rows
- **AND** frequencies include row changes and additions and exclude deleted rows

<a id="scenario-поиск-и-страницы"></a>

#### Scenario: Search and pages

- **WHEN** the user searches values or navigates to another list page
- **THEN** search restricts list choices while retaining their frequencies across the complete calculation selection
- **AND** previously selected values stay selected regardless of the visible page and search text
- **AND** NULL and an empty string have different labels and different underlying values

<a id="requirement-отменяемый-popup-фильтра-значений"></a>

### Requirement: Cancellable value-filter popup

The application SHALL calculate choices in the background with cancellation and rejection of stale responses. The popup SHALL offer separate Apply and Clear actions. Closing without applying SHALL preserve the previous selection.

<a id="scenario-применение-и-очистка"></a>

#### Scenario: Apply and clear

- **WHEN** the user presses Apply
- **THEN** the current column's group is replaced by all checked values, including values outside the current page
- **WHEN** the user presses Clear
- **THEN** only that column's `value_filters` group is removed, preserving other conditions

<a id="scenario-отмена-и-устаревший-результат"></a>

#### Scenario: Cancellation and stale result

- **WHEN** the user cancels the request or closes the popup during calculation, or the document, selection or edit snapshot changes
- **THEN** the UI remains responsive and the previous response does not replace current choices
- **AND** temporary resources of cancelled, failed or superseded results are released
- **AND** cancelling calculation does not change the current selection or source CSV

<a id="requirement-сохранение-групп-значений"></a>

### Requirement: Persist value groups

The application SHALL save value groups separately for each tab in sessions and recovery storage. Loading SHALL validate shape and types, reject duplicate column groups and values, and preserve the NULL/empty-string distinction.

<a id="scenario-совместимость-и-восстановление"></a>

#### Scenario: Compatibility and restoration

- **WHEN** a single-file session v1, workspace session v2 or recovery v1/v2 with value groups is loaded
- **THEN** groups, value order and an empty selected set are restored without loss
- **AND** an absent field in an older file means no value restrictions
- **AND** invalid shapes, bool or numeric values instead of strings, duplicate groups or duplicate values are rejected without changing the source or corrupt checkpoint

<a id="requirement-автодополнение-текста-sql-по-схеме-csv"></a>

### Requirement: Complete SQL text from the CSV schema

The SQL editor SHALL offer at most 100 choices on explicit Ctrl+Space or Complete SQL invocation, using only SQL text and known column names. Suggestions SHALL include `csv_data`, keywords and safely escaped column names, account for the prefix and token range, and neither read CSV rows nor execute a query.

<a id="scenario-принятие-подсказки-и-undo"></a>

#### Scenario: Accept a suggestion and Undo

- **WHEN** the user invokes completion at a column name, including a qualifier, space, quote or non-BMP character
- **THEN** accepting replaces only the relevant token, preserves the qualifier and escapes the column name
- **AND** Enter/Tab accepts a choice, while Escape closes the list without insertion
- **AND** one editor Undo reverses the insertion without changing the CSV or its edit history

<a id="scenario-комментарий-или-литерал"></a>

#### Scenario: Comment or literal

- **WHEN** the cursor is inside a string literal or SQL comment
- **THEN** completion inserts no text and offers no column names
- **AND** suggestions outside a literal/comment use a case-insensitive literal prefix

<a id="requirement-ограниченная-локальная-история-sql"></a>

### Requirement: Bounded local SQL history

The application SHALL save the exact text of Run attempts locally between runs and across tabs. History SHALL contain at most 50 distinct queries, each up to 65 536 characters, and at most 1 048 576 JSON characters; rerunning the same text SHALL move it to the top. SQL beyond the history limit SHALL remain executable.

<a id="scenario-повторное-использование-и-управление"></a>

#### Scenario: Reuse and management

- **WHEN** the user loads a history entry into the SQL editor
- **THEN** text is restored exactly, including Unicode, quotes and newlines, without automatic execution
- **AND** Remove and Clear History change only local history
- **AND** corrupt settings do not prevent the editor from opening and history-write errors do not prevent Run

<a id="scenario-прежние-ограничения-выполнения"></a>

#### Scenario: Existing execution restrictions

- **WHEN** the user runs a new or loaded query
- **THEN** the existing background cancellable SQL backend over `csv_data` is used
- **AND** the single-SELECT restriction and prohibition on direct access to unrelated files remain
- **AND** attempts followed by errors or cancellation are available in history within its limits

<a id="requirement-ограниченный-кеш-нормализации-csv"></a>

### Requirement: Bounded CSV normalization cache

The application SHALL reuse completed strict normalization of mixed CR/LF/CRLF within the process, keyed by path, revision and CsvFormat. The cache SHALL retain at most eight copies with a total size of 4 GiB, exclude incomplete results and not delete a copy during active reading. Oversized copies SHALL be released when the operation finishes, and the cache SHALL be cleared when the process exits.

<a id="scenario-повторные-операции-и-изменение-источника"></a>

#### Scenario: Repeated operations and source changes

- **WHEN** page reading, count, sort, unique or another tab reads the same unchanged CSV in the same format
- **THEN** one completed normalized copy is used without another full pass
- **AND** changing the format or revision prevents reuse of an old copy
- **AND** a revision change during the operation causes an error rather than publication of a stale result

<a id="scenario-параллельное-чтение-и-отмена"></a>

#### Scenario: Concurrent reading and cancellation

- **WHEN** multiple operations request the same missing copy
- **THEN** one builder performs normalization and waiting can be cancelled independently
- **AND** cancellation/error of the builder leaves no partial reusable result and does not block the next request
- **AND** LRU and cleanup do not delete the file until its last active lease is released

<a id="requirement-нормализация-без-изменения-токенов-csv"></a>

### Requirement: Normalize without changing CSV tokens

The normalizer SHALL strictly validate CSV grammar and width and change only record endings. Quoted/unquoted empty fields, Unicode, escaped quotes and all CR/LF/CRLF inside fields SHALL preserve their original values; the source CSV SHALL remain unchanged.

<a id="scenario-смешанные-окончания-и-поля"></a>

#### Scenario: Mixed endings and fields

- **WHEN** a CSV contains different record endings and newlines inside quotes
- **THEN** all backend paths return identical exact values, including NULL and an empty string
- **AND** malformed grammar/width and cancellation publish no partial cache or export

<a id="requirement-дисковые-фазы-unique-с-ограниченным-бюджетом"></a>

### Requirement: Disk-backed unique phases with a bounded budget

The application SHALL calculate exact distinct values/frequencies of the current selection through narrow disk staging and separate hash partitions, without recomputing the source CSV with edits for every partition. Group and final sort SHALL use separate connections with a 128 MiB DuckDB budget, preserving Unicode, NULL/empty, singletons and deterministic Value NULLS LAST. Overall RSS SHALL be measured separately from the engine budget.

<a id="scenario-общая-семантика-разных-backend-путей"></a>

#### Scenario: Shared semantics across backend paths

- **WHEN** unique values or a filter-value list is requested for an ordinary, edited or wide table
- **THEN** all effective conditions and edits apply before counting, while a filter list excludes only its own value group
- **AND** equal values are grouped entirely in one partition without merging different Unicode strings or NULL with an empty string
- **AND** completed-result pages do not repeat a full sort

<a id="scenario-отмена-и-ошибка-диска"></a>

#### Scenario: Cancellation and disk error

- **WHEN** ingestion, grouping or final sorting is cancelled or fails
- **THEN** no incomplete result is published, the previous output is preserved and partial staging is removed after connections close
- **AND** the next request can run without hanging or leftover files/threads

<a id="requirement-sql-доступен-при-несохранённых-правках-csv"></a>

### Requirement: SQL available with unsaved CSV edits

The application SHALL allow the SQL editor to open with unsaved table edits. A query SHALL read the saved source CSV without visual filters or unsaved edits, preserving the table's current selection and Undo/Redo history. During table preparation, file saving or an already-running SQL query, the button SHALL remain unavailable.

<a id="scenario-sql-из-изменённой-отфильтрованной-таблицы"></a>

#### Scenario: SQL from an edited filtered table

- **WHEN** the user has edited a cell in a filtered table and runs SELECT through the SQL editor
- **THEN** the query sees all matching rows of the saved CSV and original cell values
- **AND** current table filters, unsaved edits and Undo/Redo history are preserved
- **AND** the source CSV does not change

<a id="scenario-активная-операция-сохраняет-блокировку-запуска"></a>

#### Scenario: Active operation retains the launch lock

- **WHEN** table preparation, CSV saving or SQL execution is in progress
- **THEN** the SQL editor button remains disabled until the relevant operation finishes

<a id="requirement-порядок-фокуса-и-редактора-в-cocoa-smoke"></a>

### Requirement: Focus and editor ordering in Cocoa smoke

The isolated native check SHALL passively log its own window activation, focus changes and safe discovery, closure and destruction of the standard ordinary and pinned cell editor. Observation SHALL NOT consume events or record cell data, paths, window titles or properties of other applications. Phases before and after edit/dispatch and its own cleanup SHALL distinguish an editor absent after edit from early closure of a discovered editor during the first dispatch. Discovery records SHALL NOT be presented as precise constructor timestamps. All assertions, real Cocoa, native traversals, an active CSV worker, cancellation and the external 60-second limit SHALL remain.

<a id="scenario-редактор-закрылся-при-доставке-событий"></a>

#### Scenario: Editor closed during event delivery
- **WHEN** the standard editor is discovered immediately after edit but closes before the first dispatch finishes
- **THEN** the log shows discovery and closure in order and the missing-visible-editor check remains a failure
- **AND** closure during its own cleanup has a separate marker

<a id="scenario-редактор-не-создан"></a>

#### Scenario: Editor not created
- **WHEN** edit does not create an editor
- **THEN** the log shows state before/after edit and dispatch without a false creation event
- **AND** the original assertion does not become a success or retry

<a id="scenario-исключение-и-позднее-уничтожение"></a>

#### Scenario: Exception and late destruction
- **WHEN** activation or the editor check raises an exception
- **THEN** the observer and signals are disconnected, and late destruction neither accesses a deleted Qt object nor writes to a closed observation log

<a id="scenario-историческая-причина-не-воспроизведена"></a>

#### Scenario: Historical cause not reproduced
- **WHEN** controlled regressions and source/frozen Cocoa pass without reproducing the original error
- **THEN** the report records the result and diagnostic limits without claiming to have fixed the unknown cause

<a id="requirement-обнаружение-внешнего-изменения-источника"></a>

### Requirement: Detect external source changes
The application SHALL detect modification, replacement or disappearance of an open CSV/TSV tab's source and display that state without automatically discarding edits, reloading or writing to the file.

<a id="scenario-источник-изменён-внешним-редактором"></a>

#### Scenario: Source changed by an external editor
- **WHEN** the revision metadata of an open source differs from the document's accepted revision
- **THEN** the application displays the external-change state and provides explicit reload
- **AND** the current table, filters, sorting, unsaved edits and Undo/Redo history remain in place

<a id="scenario-атомарная-замена-или-удаление"></a>

#### Scenario: Atomic replacement or deletion
- **WHEN** an external process replaces the file at the same path or deletes it
- **THEN** the application detects the changed or missing source without closing the tab
- **AND** an unavailable file does not cause loss of current edits

<a id="scenario-собственное-сохранение"></a>

#### Scenario: Own save
- **WHEN** the application successfully saves the document and accepts the written source's revision
- **THEN** its own accepted revision does not remain marked as an external change

<a id="requirement-явная-безопасная-перезагрузка-csv"></a>

### Requirement: Explicit safe CSV reload
The application SHALL reload the source through an explicit cancellable background operation that preserves the previous format, filters, sorting and compatible view settings. The new result MUST replace the document only after successful preparation and verification of revision stability.

<a id="scenario-перезагрузка-выборки-за-пределами-буфера"></a>

#### Scenario: Reload a selection beyond the buffer
- **WHEN** the user reloads a changed CSV whose matching rows also occur beyond the first batch
- **THEN** the application applies the previous filters and all sort keys to the entire new file and displays the first bounded batch of the result
- **AND** the previous format, visible columns, order and pinning of compatible columns are preserved
- **AND** the source remains unchanged and other tabs retain their state

<a id="scenario-незавершённое-редактирование-ячейки"></a>

#### Scenario: Unfinished cell edit
- **WHEN** the user invokes Reload with a cell editor open
- **THEN** the application asks the user to finish or cancel editing first
- **AND** does not discard editor text or start reloading

<a id="scenario-внешнее-изменение-во-время-редактирования"></a>

#### Scenario: External change during editing
- **WHEN** the source changes while a cell editor is already open and the user accepts the entered text
- **THEN** the application retains it as a local edit to the previous revision with Undo and recovery, without rereading the source or transferring it to new rows
- **AND** new editing actions remain unavailable until a new revision is accepted

<a id="scenario-конфликтующая-фоновая-операция"></a>

#### Scenario: Conflicting background operation
- **WHEN** a write, SQL query, change review or another operation requiring the old document is running
- **THEN** Reload is unavailable until that operation finishes or is cancelled
- **AND** no conflicting reload starts

<a id="scenario-перезагрузка-из-unique"></a>

#### Scenario: Reload from Unique
- **WHEN** the user successfully reloads the source from Unique mode
- **THEN** the application displays the main CSV selection with the previous filters and sorting
- **AND** separate SQL results remain unchanged

<a id="scenario-отказ-от-потери-несохранённых-правок"></a>

#### Scenario: Decline loss of unsaved edits
- **WHEN** the user invokes Reload with unsaved edits and does not confirm discarding them
- **THEN** the application leaves the previous data, edits and Undo/Redo history unchanged
- **AND** does not overwrite the external source

<a id="scenario-подтверждённое-отбрасывание-после-успеха"></a>

#### Scenario: Confirmed discard after success
- **WHEN** the user explicitly confirms discarding unsaved edits and the new revision is successfully prepared
- **THEN** the application accepts the new data and revision, retains selection settings and starts a clean document history
- **AND** Undo does not transfer edits from the previous source to new rows

<a id="scenario-ошибка-или-отмена-подготовки"></a>

#### Scenario: Preparation error or cancellation
- **WHEN** reload is cancelled or reading fails, including a missing file
- **THEN** the previous table, unsaved edits and Undo/Redo history remain even after discard was confirmed
- **AND** prepared temporary data is released and a late response from the cancelled operation is not applied

<a id="scenario-источник-меняется-во-время-перезагрузки"></a>

#### Scenario: Source changes during reload
- **WHEN** the source revision after preparation differs from its revision before reading
- **THEN** the application reports another change and does not accept a result from the changing source
- **AND** the previous document and its edits are preserved

<a id="scenario-несовместимая-схема"></a>

#### Scenario: Incompatible schema
- **WHEN** saved filter conditions, including empty ones, sorting, types or view settings, including pinning, refer to columns missing in the new revision
- **THEN** the application reports incompatibility while preserving previous data and settings
- **AND** does not silently reset selection conditions

### Requirement: Explicit value types for whole-view sorting
The application SHALL allow each column to use text, integer, number, date or boolean sorting independently of validation rules. Text SHALL remain the default. The chosen types SHALL affect every active sort key over the entire current filtered view, including unloaded rows, effective unsaved edits, appended rows and deleted-row exclusion. Sorting SHALL preserve raw cell values and use stable source-row identity as the final tie-breaker.

#### Scenario: Sort edited values outside the loaded buffer
- **WHEN** a numeric key is changed in an unloaded row, a new matching row is appended and another row is deleted while a filter is active
- **THEN** numeric sorting of the full view includes the effective edit and appended row, excludes the deleted/nonmatching rows and returns correctly ordered pages and complete export
- **AND** Save continues to write all effective rows in source order without converting raw strings or leading zeros

#### Scenario: Precision and equal values
- **WHEN** integer values exceed floating-point precision or 38 digits, or number values have differing exact decimal/exponent magnitudes
- **THEN** sorting compares their exact numeric values without rounding distinct values into ties
- **AND** equivalent numeric representations retain source identity order unless a subsequent sort key distinguishes them

#### Scenario: Typed groups and strict syntax
- **WHEN** a non-text key contains valid values, invalid nonempty text, empty strings and NULL
- **THEN** valid values come first in the requested direction, followed by invalid raw text in ascending Unicode order, empty strings and NULL in both directions
- **AND** integer/number syntax is strict, date values are real YYYY-MM-DD dates in years 0001–9999, booleans are case-insensitive true/false and whitespace is not implicitly trimmed

#### Scenario: Multiple keys and backend agreement
- **WHEN** a view uses several typed/text keys, including hidden or pinned columns, on a narrow or very wide CSV
- **THEN** every key uses the same ordering/group semantics and source identity resolves final ties in both backends
- **AND** changing validation metadata alone does not reinterpret or invalidate the query

### Requirement: Typed sorting controls and durable settings
The application SHALL expose an exclusive Sort Values As choice in the column header context menu and a primary sorting-type choice in Selection. Active type changes SHALL rebuild the view in the background using effective edits; inactive choices SHALL be remembered without starting sorting. Existing arrow cycles and Alt/Option multi-key sorting SHALL remain available. Sorting types SHALL participate in query/cache identity and persist in sessions, workspaces and crash recovery separately from validation metadata.

#### Scenario: Choose a type before sorting
- **WHEN** the user chooses Integer on an unsorted column and then clicks its sort arrow
- **THEN** the preference is retained without an initial data operation and the arrow starts ascending integer sorting across the full view
- **AND** changing the active type cancels/replaces stale work through the existing background view mechanism

#### Scenario: Restore compatible and legacy documents
- **WHEN** a session, workspace or recovery entry is restored
- **THEN** explicit per-column sort types round-trip and missing type settings in older documents default to text
- **AND** malformed settings or references to removed columns fail clearly without losing accepted data or edits

### Requirement: Bounded cancellable typed sorting
Typed sorting SHALL retain bounded table paging, disk-backed result preparation and the existing DuckDB memory budget. Active work SHALL be cancellable without changing source files or accepting stale results, and rejected temporary results SHALL be cleaned. Verification SHALL report operation time, process peak RSS and observed temporary disk independently on narrow and wide 5- and 20-million-row inputs with edits and filtering.

#### Scenario: Cancel active typed preparation
- **WHEN** typed result preparation or sorting is cancelled while work is active
- **THEN** the previous accepted view and edits remain usable, the source is unchanged and operation-owned temporary results are cleaned
- **AND** another operation can complete afterwards

#### Scenario: Reproduce resource measurements
- **WHEN** the large-file benchmark is run
- **THEN** it records input schemas, engine versions, the temporary-disk sampling interval, isolated-process time/RSS/disk results and the phase of cancellation
- **AND** complete sorted output is independently checked rather than validating only the loaded page

### Requirement: Explicit whole-view filter operators
The application SHALL support explicit Text, Integer, Number, Date and Boolean condition types independently of validation and sorting metadata. Text SHALL support contains, not-contains, starts-with, ends-with, equality and inequality. Integer, Number and Date SHALL additionally support ordered comparisons and inclusive ranges. Boolean SHALL support equality and inequality. Every type SHALL support NULL, not-NULL, empty and not-empty predicates. Conditions SHALL evaluate all effective rows, including unloaded rows and unsaved cell/row edits, before sorting and projection, without changing raw values.

#### Scenario: Exact typed comparisons
- **WHEN** a user applies a valid typed condition to values beyond floating-point precision, adjacent decimals, finite underflow exponents or valid calendar dates
- **THEN** the application compares their exact represented values consistently in narrow and wide paths, excludes invalid/empty values from ordinary typed comparisons, and retains the original strings

#### Scenario: Distinct NULL and empty predicates
- **WHEN** a column contains NULL, an empty string and the literal text NULL
- **THEN** is-NULL matches only NULL, is-empty matches only the empty string, is-not-empty excludes NULL and the empty string, and ordinary comparisons including inequality exclude NULL

#### Scenario: Literal Unicode text conditions
- **WHEN** contains, not-contains, starts-with or ends-with conditions contain Unicode, percent, underscore, quotes or backslashes
- **THEN** both backends use the existing simple Unicode lowercase behavior and literal matching, while text equality remains case sensitive and whitespace is preserved

### Requirement: Operator composition and current-view agreement
Operator conditions SHALL join legacy substring and exact conditions in the existing AND/OR group. Value-list constraints SHALL remain independent AND groups. Table pages, unique/frequencies, value choices, find, validation, aggregates and export SHALL use the same effective rows. Hidden predicate columns SHALL remain available to query staging. Save SHALL continue writing the whole effective document in source order independently of its filters.

#### Scenario: Combined conditions and values
- **WHEN** a user combines typed operator conditions with legacy conditions in OR mode and a selected-value list
- **THEN** the application evaluates the OR group before ANDing the value-list constraint, and table, unique and exported results agree over the entire edited selection

#### Scenario: Choices retain typed predicates
- **WHEN** a user opens value choices for a column that has both a value-list constraint and an operator condition
- **THEN** the choices ignore only that column's value list and retain all operator conditions, including the condition on that column

#### Scenario: Legacy inequality remains compatible
- **WHEN** an older session contains an existing NULL-safe exact inequality and no operator metadata
- **THEN** the application preserves its established NULL-safe behavior and does not reinterpret it as a new typed inequality

### Requirement: Safe operator controls and durable settings
The column header menu and Selection dialog SHALL provide operator conditions with a type and appropriate zero, one or two operands. Invalid typed operands, reversed ranges and malformed metadata SHALL be rejected before accepting a new view. Sessions, workspace tabs and recovery SHALL preserve validated conditions; older documents without them SHALL default to none. Reload SHALL validate referenced columns before replacing the accepted snapshot. Clearing a column SHALL remove only that column's conditions, and reset SHALL retain existing pin/type preferences.

#### Scenario: Invalid range leaves accepted state intact
- **WHEN** a user submits invalid numeric/date input or a range whose lower bound exceeds its upper bound
- **THEN** the dialog remains open with an explanation and the accepted table, unsaved edits and Undo history remain unchanged

#### Scenario: Restore or reload operator conditions
- **WHEN** a session or recovery snapshot is restored, or its source is safely reloaded
- **THEN** the conditions retain their explicit types and operands, and incompatible or corrupt settings fail clearly without replacing the accepted document

### Requirement: Bounded cancellable operator preparation
Operator preparation SHALL retain the bounded table buffer, background queue, engine memory budget, active cancellation and stale-result rejection. A cancelled or failed preparation SHALL retain the accepted view and edits and clean rejected temporary data. Verification SHALL include independent full-result checks and elapsed time, total-process peak RSS and sampled temporary-disk measurements on edited narrow and wide CSVs of 5 and 20 million rows.

#### Scenario: Cancel filtering and sorting
- **WHEN** a user cancels a running filtered sort or frequency operation
- **THEN** no late result replaces the accepted view, temporary files are removed, and the document remains usable for navigation, retry and edits

### Requirement: Shared configurable whole-view search
Find, cell highlighting and replacement SHALL share immutable search options for literal or RE2 matching, case sensitivity, whole words and a nonempty subset of visible columns. Case-insensitive literal matching SHALL remain the default with the established simple Unicode lowercase behavior. Whole words SHALL use Unicode letter/mark/number and underscore neighbours. NULL SHALL never match. Navigation SHALL cover effective unloaded/edited rows and cached SQL display values in current view order, returning real model column indices.

#### Scenario: Scoped search across edited rows
- **WHEN** a user selects visible search columns and enables case or whole-word matching
- **THEN** navigation, highlights and replacement agree across every effective matching cell, including unloaded edits, and preserve unrelated filters, sorting and raw values

#### Scenario: Reject unavailable columns
- **WHEN** an explicit search scope is empty or references hidden or missing columns
- **THEN** the operation reports a clear error before scanning or changing data

#### Scenario: Ambiguous SQL column names
- **WHEN** an explicit search scope names a duplicated SQL-result header
- **THEN** the operation rejects the ambiguous scope with unique-alias guidance while default all-visible search still visits every real column

### Requirement: Bounded isolated RE2 execution
The application SHALL declare RE2 syntax and capture replacement rules, preserve macOS 14 compatibility and confine regex compilation/matching to a Qt-free spawned service with bounded memory, IPC, inputs, matches and output. Startup, compilation and batches SHALL have external watchdogs and cancellation polling. Cancellation, timeout or invalid input SHALL terminate and reap owned workers without publishing partial results. Regex SHALL never execute in GUI model data callbacks.

#### Scenario: Unsupported or pathological expression
- **WHEN** compilation fails, an engine/resource limit is exceeded or a deadline expires
- **THEN** the accepted document and history remain intact, owned processes/scratch are cleaned and retry remains available

#### Scenario: Zero-width matching remains finite
- **WHEN** RE2 produces a zero-width match
- **THEN** the shared iterator advances one Unicode code point, emits the final boundary at most once, highlights the matching cell and never visits NULL as a match

### Requirement: Capture replacement with atomic history
Regex replacement SHALL support validated numbered/named capture references and literal backslashes while literal replacement SHALL preserve replacement text verbatim. Preview SHALL retain at most 100 changed cells while counting the whole effective view. Replace One SHALL change the first occurrence in the first matching cell; Replace All SHALL freeze original source/view/edit/options identity and publish one complete disk-backed Undo/Redo operation. Cancellation, errors or stale state SHALL leave data unchanged.

#### Scenario: Replacement changes its own filter membership
- **WHEN** a replacement changes a predicate column or sorting key
- **THEN** every target comes from the original frozen view, and one Undo restores all affected cells with Save retaining whole-document semantics

#### Scenario: Invalid capture or late result
- **WHEN** a capture reference is invalid or a prepared result no longer matches the document revision and search options
- **THEN** no partial replacement or stale preview is accepted

### Requirement: Background bounded search highlighting
Each document SHALL retain transient search options independently of other tabs. Highlight preparation SHALL use bounded viewport/pinned-cell snapshots in background work, and option, source, view, edit, scroll or Find-close changes SHALL cancel or invalidate prior requests. Older session/recovery formats SHALL remain compatible.

#### Scenario: Scroll or switch options during highlighting
- **WHEN** a highlight request completes after its snapshot is invalidated
- **THEN** its flags are discarded and model callbacks only read the current accepted cache without running regex

#### Scenario: Cancel automatic highlighting
- **WHEN** highlighting is the only pending or active search work
- **THEN** Stop and the applicable global Cancel action remain available and cancel that work without automatically restarting it

#### Scenario: Obsolete navigation error
- **WHEN** a Find request fails after its search options or generation have changed
- **THEN** its error does not overwrite the current search status or navigate the table

### Requirement: Bounded typed clipboard parsing
The application SHALL parse the complete clipboard rectangle with explicit delimiter, quote and optional header settings, enforcing a 4 MiB input limit and 10,000 decoded cells. It SHALL preserve Unicode, quoted multiline values, NULL, empty strings and literal NULL text through quote-aware parsing and versioned typed internal MIME. Invalid, ragged, empty, unsupported-version or oversized input SHALL fail without publishing partial changes or silently dropping invalid tail records.

#### Scenario: Invalid tail outside preview
- **WHEN** a clipboard has valid initial records but malformed quoting or inconsistent width after the preview limit
- **THEN** the entire paste is rejected and the accepted document/history remain unchanged

#### Scenario: Lossless internal copy
- **WHEN** a copied rectangular range contains NULL, an empty string and the text NULL
- **THEN** versioned MIME retains each value distinctly, with interoperable text alongside it and no silent fallback from malformed internal data

### Requirement: Previewed stable whole-view paste
Paste SHALL preview target columns, changed cells and complete overwrite/append counts before applying. It SHALL map global current-view positions to stable source identities across unloaded, filtered, sorted and edited rows, using explicit actual visual column order including pinned columns. All original targets SHALL be frozen before any update, and overflow columns SHALL be rejected.

#### Scenario: Paste changes filtering and sorting keys
- **WHEN** a pasted block crosses the loaded buffer and changes its own filter or sort columns
- **THEN** every cell is applied to the original mapped identities and filtered-out source rows are not implicitly overwritten

#### Scenario: Layout changes after preview
- **WHEN** target column order, visibility, pinning, source or edit state changes while a preview is pending
- **THEN** the obsolete plan is discarded and cannot redirect patches to the new layout

### Requirement: Explicit sparse paste appends
Paste beyond the remaining current-view rows SHALL require explicit append approval before publishing any changes. New rows SHALL use safe monotonic stable identities at whole-document end, with unmapped columns defaulting to NULL through sparse storage. The proposed allocator SHALL advance only when the full batch is successfully accepted and SHALL not rewind after Undo.

#### Scenario: Decline missing rows
- **WHEN** a rectangle requires additional rows and append is not approved
- **THEN** no prefix is applied, no row identity is consumed and the source/history remain unchanged

#### Scenario: Append to an empty filtered view
- **WHEN** the current view is empty and the user approves appending a bounded rectangle
- **THEN** the rows are appended without overwriting filtered-out rows, all-NULL rows still exist and wide hidden schemas do not require a dense NULL patch matrix

### Requirement: Cancellable atomic paste history
Paste preview and disk-backed application SHALL run through cancellable background work with bounded preview data and source/snapshot checks. A successful paste SHALL create one Undo/Redo operation compatible with whole-document Save, current-view export, existing sessions and recovery. Cancellation, invalid input, stale work or failed publication SHALL preserve accepted data/history/allocator and clean owned temporary results.

#### Scenario: Cancel actual disk preparation
- **WHEN** paste is cancelled during target preparation or actual edit-database writes
- **THEN** no partial batch is accepted, owned scratch is released, borrowed view data remains valid and retry succeeds

#### Scenario: Undo and Save under a filter
- **WHEN** a paste changes existing and appended rows while a filter is active
- **THEN** one Undo/Redo restores/reapplies the complete batch and Save persists the entire edited document independently of that filter

#### Scenario: Byte-wide edited view exceeds narrow preparation memory
- **WHEN** ordered materialization of an edited CSV exceeds the existing 512 MiB DuckDB budget
- **THEN** failed owned data is cleaned and a disk-payload/key-only-sort fallback preserves stable target identities, typed ordering, cancellation and complete Save/export without increasing the budget or publishing a partial file

### Requirement: Exact whole-view column profile
The application SHALL profile the complete effective current CSV selection, including unloaded rows, unsaved cell and structural edits, all active predicates and filters on the profiled column. It SHALL report exact total, NULL, empty, non-NULL raw-distinct and validation-error counts using the column's explicit validation type/nullable setting. Raw equality SHALL preserve Unicode, NULL, empty and literal NULL distinctions, with overlapping validation-error counts explained.

#### Scenario: Profile keeps its own value filter and unloaded edits
- **WHEN** a filtered column has edits beyond the table buffer, inserted rows and deleted rows
- **THEN** its profile counts exactly the effective selected rows without removing that column's filter or changing the document

#### Scenario: Nonnullable typed empty and NULL values
- **WHEN** a nonnullable numeric column contains NULL, an empty string, literal NULL and valid numbers
- **THEN** NULL and empty counts remain distinct, validation errors include the corresponding invalid values, and numeric statistics include only valid non-NULL values

### Requirement: Bounded exact profile distributions
Profile frequency state SHALL remain disk-backed and SHALL NOT allocate Python or Qt objects proportional to all distinct values. Completed summaries SHALL contain at most 20 frequent raw values and 64 numeric/date histogram bins, with explicitly truncated bounded labels. Frequencies SHALL use deterministic raw ordering for ties. Typed equal-frequency bins SHALL merge equivalent values and never split a repeated value between bins.

#### Scenario: Many unique values with equivalent numeric spellings
- **WHEN** a complete high-cardinality column includes raw spellings 1, +01 and 1.0
- **THEN** raw distinct/frequency statistics preserve their differences, the valid numeric histogram groups equal values together, and the returned profile remains bounded

#### Scenario: Long values in a completed profile
- **WHEN** frequent values or exact extrema have representations exceeding the display-label bound
- **THEN** full values still determine equality and ordering while labels explicitly report truncation and original character length

### Requirement: Explicit column profile precision
Numeric profile comparisons and extrema SHALL preserve exact valid decimal/integer values, including nonzero underflow values and arbitrary-length integer or exponent spellings. Exact sum SHALL have a documented order-independent 16,384-digit span/carry budget; exceeding it SHALL yield an unavailable metric with a reason while other statistics continue. Average SHALL declare exact, rounded, unavailable or empty status, with rounded values limited to 38 significant digits using half-even rounding. Empty populations SHALL differ from a zero sum.

#### Scenario: Tiny nonzero values and a repeating average
- **WHEN** valid numbers include values below binary floating-point range and an average requiring rounding
- **THEN** extrema and sums do not silently turn those values into zero and the average explicitly identifies its rounding

#### Scenario: Input span exceeds exact arithmetic budget
- **WHEN** the exact coefficient span/carry budget is exceeded, regardless of row order or cancelling terms
- **THEN** sum and average are unavailable with an explicit reason while exact counts, raw frequencies, extrema and bounded bins still complete

### Requirement: Cancellable revision-safe desktop profiles
Column profiles SHALL open from ordinary/pinned CSV headers or the current-column action and run through shared cancellable background work. Completed-summary caches SHALL be bounded by entries and text size and include source, predicate, immutable edit-store/version, column and validation-rule provenance. Source changes, edits, filters, rule changes and document lifecycle SHALL reject obsolete successes and errors. Cancellation SHALL clean owned temporary state, preserve the document/history and allow continued navigation/retry; profiles SHALL NOT require session/recovery schema changes.

#### Scenario: Stop an active profile and continue working
- **WHEN** the user stops a profile during real scanning or grouping
- **THEN** no partial profile is accepted, temporary data is cleaned, other tabs/navigation continue and an explicit retry succeeds

#### Scenario: Divergent edits or a late error
- **WHEN** Undo followed by a new edit, a filter/type change or closing the profile makes an earlier request obsolete
- **THEN** neither its cached result nor its late error can replace the current profile, even if history positions coincide

### Requirement: Explicit Unicode and nullable cell transformations
The application SHALL provide Unicode whitespace trim, upper/lower case, case-sensitive literal prefix/suffix insertion or single removal, and separate empty-string-to-NULL and NULL-to-empty-string operations. Text operations SHALL preserve NULL and use the same Unicode semantics in every processing route without normalization or regex interpretation. Literal operations SHALL require nonempty valid UTF-8 text limited to 65,536 encoded bytes. Unchanged values SHALL remain unchanged and SHALL NOT create a history operation by themselves.

#### Scenario: Unicode case expansion and literal removal
- **WHEN** selected values contain Unicode whitespace, case-expanding characters and repeated literal prefixes
- **THEN** the chosen operation follows its declared Unicode behavior, removes at most one requested literal occurrence and preserves unrelated text and NULL values

#### Scenario: Convert empty separately from NULL
- **WHEN** a user selects empty-to-NULL or NULL-to-empty on cells containing NULL, empty and literal NULL text
- **THEN** only the explicitly requested category changes and an entirely unchanged result adds no Undo entry

### Requirement: Complete frozen transformation targets and preview
Transformation preview SHALL process chosen visible columns across the complete current effective CSV view or an explicit inclusive full-view range, including unloaded rows, filters, typed sorting and unsaved cell/structural edits. It SHALL freeze original source identities and source/document/edit revisions outside parser retries. It SHALL report the complete changed-cell count while displaying at most 100 changed cells with explicitly truncated bounded labels and original character lengths. Buffered selection SHALL NOT silently restrict or widen the declared target scope.

#### Scenario: Transform a filtered sort key beyond the buffer
- **WHEN** a transformation changes an edited/filter/sort column across a current view containing unloaded, inserted and deleted rows
- **THEN** exactly the original selected identities and requested columns are processed once, even if changed values would move or leave the view

#### Scenario: Preview a full virtual range with long values
- **WHEN** an explicit full-view range reaches unloaded rows and contains long Unicode values
- **THEN** preview reports every changed cell but retains at most 100 explicitly bounded records, and full values still determine staged changes

### Requirement: Atomic disk-backed transformation history
Prepared transformations SHALL stage changes on disk without Python state proportional to all target rows or changed cells. Applying a valid plan SHALL publish one transactional disk-backed Undo/Redo operation using its original immutable snapshot. Source/document or edit changes SHALL reject stale plans. Error/cancellation before publication SHALL preserve accepted data and history and clean owned temporary state, including when failed futures are retained. Save SHALL continue to write the whole document independently of the active filter; session/recovery schemas SHALL remain compatible.

#### Scenario: Apply and undo a complete transformation
- **WHEN** a reviewed transformation changes unloaded cells while a filter is active
- **THEN** one Undo restores all original values, one Redo restores all changes, and Save writes the whole CSV including filtered-out rows

#### Scenario: Cancel preparation or reject a stale plan
- **WHEN** actual staging/application is cancelled or the source/edit snapshot changes after preview
- **THEN** no partial history or data is accepted, owned scratch is removed and navigation or an explicit fresh retry remains possible

### Requirement: Revision-safe cancellable desktop transformation review
The desktop SHALL expose transformation review from Edit and ordinary/pinned CSV headers with explicit all-view column or full-range targets. Preview and application SHALL use shared background work with queued/active Stop, global cancellation, close and shutdown handling. Generation, option, source, edit, view/layout and target checks SHALL reject obsolete successes and errors. In-flight plan storage SHALL remain owned until its worker stops, and late results SHALL be disposed without affecting current documents or other tabs.

#### Scenario: Change targets while an older request finishes
- **WHEN** the user changes columns, scope, operation or view before an earlier preview or preparation completes
- **THEN** neither its result nor its late error replaces the current review or publishes edits

#### Scenario: Close during preparation and continue in another tab
- **WHEN** a transformation is queued/running and its dialog or tab closes
- **THEN** cancellation and deferred disposal clean owned state safely while other tabs and subsequent explicit transformations continue working

### Requirement: Searchable desktop command discovery
The desktop application SHALL provide Find Action through a visible control and Ctrl+Shift+A on Windows/Linux or Command+Shift+A on macOS. It SHALL search command names and menu paths using case-insensitive Unicode matching and show native shortcut text, CSV/Unique/SQL context and an explanation for unavailable commands. Lookup SHALL use metadata only and SHALL NOT read CSV data, enumerate rows/values or start workers.

#### Scenario: Find a command without scanning a large CSV
- **WHEN** the user searches a command name or menu path in a tab with unloaded rows
- **THEN** matching commands and platform shortcuts appear without submitting a data operation

#### Scenario: Discover a disabled command
- **WHEN** a command is unavailable in an empty, read-only or busy tab
- **THEN** it remains discoverable with an explanation and cannot execute

### Requirement: Context-safe existing-command execution
The palette SHALL reuse existing menu actions and toolbar controls with live availability and ancestor-menu gates. Enter or double-click SHALL execute an available selection exactly once after restoring focus. Dispatch SHALL verify the originating tab still exists and is active and SHALL recheck availability immediately before invocation. Switching, closing or replacing that tab SHALL NOT redirect a command. SQL results SHALL expose their own read-only operations instead of CSV editing operations.

#### Scenario: Switch tabs before executing
- **WHEN** the originating tab is no longer current or has closed
- **THEN** its selected command cannot execute against that or another tab

#### Scenario: Availability changes after lookup
- **WHEN** an operation or edit disables a command before Enter
- **THEN** the command is not invoked and its current unavailable state is shown

### Requirement: Predictable command-palette keyboard lifecycle
The palette SHALL focus its query on opening, support keyboard result navigation and dismiss with Escape. Dismissal SHALL restore the prior live widget or originating table. Opening from an ordinary or pinned editor SHALL follow the existing delegate focus-out commit policy; Escape in the palette SHALL NOT undo a committed edit. Command query typing SHALL NOT edit CSV cells.

#### Scenario: Dismiss while editing
- **WHEN** the user opens Find Action from a cell editor, searches and presses Escape
- **THEN** normal delegate commit behavior is preserved, focus returns to the originating context, and query text is not written into the cell

### Requirement: Searchable column layout metadata
Manage Columns SHALL present all known source column names, including hidden fields, with visibility, configured validation type/NULL policy, independent sort interpretation and pin state. Unicode case-insensitive lookup SHALL use header/view metadata only and SHALL NOT read CSV values, submit data work or create a widget for each field. The list SHALL retain the existing macOS viewport accessibility bound rather than exposing every metadata row. Existing type rules SHALL remain unchanged.

#### Scenario: Inspect thousands of hidden and visible fields
- **WHEN** a wide file has Unicode names, configured types and hidden pinned columns
- **THEN** filtering the virtual list shows accurate metadata without scanning the CSV or fetching rows

### Requirement: Staged keyboard column layout changes
The manager SHALL stage visibility, pinning and order until Apply or Go; Cancel SHALL discard staging. Alt+Up/Down and move controls SHALL swap the current field with its neighboring search match while preserving unmatched positions. Bulk show/hide SHALL affect only matching fields and reject hiding the final visible field atomically with an explanation. Hidden pins SHALL remain remembered. Layout SHALL use existing session/recovery fields and SHALL NOT modify saved CSV schema or raw values.

#### Scenario: Reorder search matches and cancel
- **WHEN** the user moves matches and changes pins/visibility, then cancels
- **THEN** the accepted document layout, edits and history remain unchanged

#### Scenario: Hide every visible match
- **WHEN** a bulk or single visibility change would leave no visible field
- **THEN** the entire attempted change is rejected with an explanation

### Requirement: Context-safe column navigation and application
Enter or Go SHALL navigate to the selected matching column, with explicit Show and Go for hidden targets. Accepted layout SHALL preserve filters, sorting, effective edits and current result row, keeping the current column when possible or choosing a nearby visible field. Ordinary/pinned targets SHALL scroll into view and receive table focus. Projection refresh SHALL be asynchronous/cancellable with bounded target pages; lookup/pin-only navigation SHALL NOT rebuild queries. A stale owner/source/Selection or failed/cancelled refresh SHALL NOT overwrite accepted layout or edits.

#### Scenario: Reveal a hidden field deep in a sorted result
- **WHEN** the user activates Show and Go for a hidden field with unsaved edits beyond the first buffer
- **THEN** it becomes visible at the same effective row position, the target cell is shown and edits remain bound to original source identities

#### Scenario: Context changes or refresh fails
- **WHEN** the originating view is replaced or layout refresh is cancelled or fails
- **THEN** staged/partial results cannot overwrite accepted view, layout or history

### Requirement: Stable editable document columns
The application SHALL add, rename, duplicate and delete actual document columns using immutable schema revisions and stable identities. Existing patches SHALL remain bound to the same field across all schema/history operations. New fields SHALL default to NULL. Invalid or case-insensitively duplicate names and deletion of the final field SHALL be rejected. Physical source schema mismatch SHALL fail without redirecting edits.

#### Scenario: Edit after removing an earlier field
- **WHEN** a field before an edited field is deleted, then the remaining field is edited
- **THEN** both patches remain bound to the intended stable field and Undo restores the removed field

### Requirement: Whole-document schema duplication and persistence
Duplication SHALL freeze current effective values for every document row, including unloaded and inserted rows, independently of filtering and visibility. Subsequent original-field edits SHALL NOT change the duplicate. Save / Save As SHALL write all effective document rows and columns; export SHALL remain view-specific. NULL and empty strings SHALL remain distinct. Headerless files SHALL remain headerless, with explicit disclosure that logical aliases are not persisted as headers.

#### Scenario: Duplicate and save a filtered file
- **WHEN** a field is duplicated with unloaded effective edits while a filter hides rows
- **THEN** Save writes the complete changed schema and document, and later original edits leave duplicated values unchanged

### Requirement: Schema dependency and history safety
Rename SHALL retain all named filters, sort keys, types and layouts by identity. Delete SHALL preview affected bindings and require explicit confirmation to remove them. SQL text SHALL remain unchanged. Each schema command SHALL be one Undo/Redo operation with atomic schema, patch and binding restoration.

#### Scenario: Delete a field used by filters
- **WHEN** the user cancels the dependency confirmation
- **THEN** schema, filters, edits and history remain unchanged

### Requirement: Recoverable cancellable column operations
Schema work and view preparation SHALL run in the background with cancellation and bounded batches. Only complete validated candidates SHALL publish; cancellation, failure or stale source/context SHALL retain accepted state. Recovery SHALL preserve current/saved/history schemas and read older schema-free checkpoints when row and column identities are unambiguous. An ambiguous legacy row mapping SHALL fail clearly while retaining the checkpoint, never redirecting edits. Sessions SHALL not silently bind unsaved or externally incompatible schemas to saved files.

#### Scenario: Cancel a schema refresh
- **WHEN** an in-progress schema operation or its resulting view refresh is cancelled
- **THEN** the accepted schema, cells and history remain usable and unpublished work is cleaned up

#### Scenario: Recover schema history after Save
- **WHEN** a schema edit is saved and another edit is checkpointed before a crash
- **THEN** recovery restores the complete effective document and Undo across the Save boundary retains original field identities

#### Scenario: Preserve an ambiguous legacy checkpoint
- **WHEN** an older checkpoint cannot distinguish whether a leading blank record in a single-column headerless file was counted as a NULL row
- **THEN** recovery explains the incompatible row mapping and retains the checkpoint without applying its patches

### Requirement: Non-coercing column display formats
The desktop SHALL offer explicit Raw, Integer, Number and Date presentation per column. Number presentation SHALL support 0–12 decimal places with exact round-half-even and optional comma grouping with a dot decimal separator. Dates SHALL accept strict ISO source values and four declared portable output patterns. NULL and empty strings SHALL remain distinct; invalid values SHALL retain raw text with a formatting explanation. Display settings SHALL NOT change stored values, raw editing, copy, search, filters, sorting, Save or export.

#### Scenario: Display a rounded numeric string
- **WHEN** a column containing `00012.345` is displayed with two decimal places
- **THEN** it displays `12.34`, while editing, copying and saving retain `00012.345`

#### Scenario: Display an invalid date
- **WHEN** Date presentation is selected for an invalid ISO date
- **THEN** the raw value remains visible with an explanation and is not converted to NULL

### Requirement: Staged column display configuration
Edit and column-header commands SHALL stage per-column formats with a preview of at most 256 characters from one already loaded effective cell. Apply SHALL publish validated settings atomically without a data query, model reset, dirty-state change or data Undo command. Cancel or stale document/source/Selection/edit/tab context SHALL leave accepted settings unchanged. Metadata-only changes SHALL repaint ordinary and pinned views even when their row height does not change.

#### Scenario: Cancel a staged format
- **WHEN** the user changes precision and wrapping in the dialog and chooses Cancel
- **THEN** the table, accepted preferences, patches and data history remain unchanged

#### Scenario: Reject a stale dialog
- **WHEN** the originating Selection object or document revision changes before Apply
- **THEN** the dialog cannot overwrite the accepted preferences of the changed context

### Requirement: Bounded wrapped cell presentation
Painted text SHALL be capped at 2,048 characters plus an ellipsis while raw data remains available to editing and data operations. A visible wrapped column SHALL use fixed uniform three-line row heights in ordinary and pinned views; compact single-line height SHALL apply otherwise. Geometry work SHALL inspect metadata and at most the 600 buffered row geometries, without scanning cell data or the CSV. Height changes SHALL preserve the viewport anchor, current-cell identity, selection, horizontal position and pin synchronization subject to scrollbar limits, and SHALL NOT trigger edge fetching. User row resizing SHALL be disabled to preserve uniform buffer navigation.

#### Scenario: Page through wrapped rows
- **WHEN** the user crosses a buffer boundary with a wrapped pinned column
- **THEN** the buffer remains bounded, paging uses the uniform row height and pinned rows stay vertically aligned

### Requirement: Identity-safe display preferences
Presentation rules SHALL remain metadata outside query identity. Schema rename SHALL retain them, duplication SHALL inherit an independent preference, and delete SHALL preview/remove the dependency. A new or same-name recreated field SHALL NOT inherit deleted preferences; schema Undo/Redo SHALL restore its Selection snapshots. Sessions SHALL bind nonempty preferences to the saved ordered schema, and recovery/current/history/reload bindings SHALL validate the corresponding logical column identities. Legacy documents without preferences SHALL use raw display. Format-only changes SHALL NOT create unsaved data or a separate automatic recovery journal.

#### Scenario: Rename and recover a formatted column
- **WHEN** a formatted column is renamed with unsaved edits and its checkpoint is restored
- **THEN** the preference follows the same stable field and schema Undo restores the previous name and preference

#### Scenario: Recreate a deleted field name
- **WHEN** a formatted field is deleted and a new field receives its old name
- **THEN** the new field has no inherited preference and reload cannot redirect that preference to the saved field

### Requirement: Bounded full-view CSV charts
The desktop SHALL offer bar, line and typed histogram charts beside the table. Preparation SHALL include every effective row of the current filtered CSV view, including unloaded rows and unsaved cell/row/schema changes, independent of visible columns and table buffer. Charting SHALL NOT modify source values or data history. Axis/group/aggregate choices and NULL, empty and invalid exclusions SHALL be explicit. Exact calculation and approximate plotting/reduced output SHALL be distinguished.

#### Scenario: Chart an edited unloaded row
- **WHEN** a filtered view includes an edited row outside the table buffer
- **THEN** the complete chart calculation includes the effective edited values and excludes filtered-out rows

### Requirement: Explicit chart output bounds
Chart output SHALL contain at most 1,000 groups and at most 64 histogram bins, with bounded rendered labels and no graphical object per CSV row. Excessive cardinality SHALL require an explicit coarser choice or labeled top-group reduction; an incomplete result SHALL NOT be described as a complete distribution. Numeric/date histograms SHALL preserve full valid-row counts and identify excluded values.

#### Scenario: Reject implicit category truncation
- **WHEN** a complete group chart exceeds supported cardinality and reduction was not selected
- **THEN** preparation reports an actionable error and publishes no silently truncated chart

### Requirement: Cancellable revision-safe chart preparation
Chart preparation SHALL run in the shared background scheduler with a frozen document/source/format/filter/edit/settings context. Stop, close, global cancellation and shutdown SHALL cancel or detach work and clean unpublished temporary resources. Changed or obsolete contexts SHALL NOT publish or export results. Other document tabs SHALL remain usable.

#### Scenario: Edit while chart work finishes
- **WHEN** a pending chart's document edits or filter settings change before completion
- **THEN** its late result is discarded and the chart requests a refresh

### Requirement: Persistent chart settings and PNG export
Validated chart settings SHALL persist with sessions and recovery, map through existing stable column identities and default safely for legacy documents. Rename SHALL retain bindings; deletion SHALL preview/remove dependencies, and same-name recreation SHALL NOT inherit them. PNG export SHALL write only an accepted current bounded chart, including scope, exclusions and reduction/precision notes, without changing CSV data. A failed export SHALL preserve an existing destination.

#### Scenario: Restore a chart configuration
- **WHEN** a compatible saved workspace is restored
- **THEN** each document retains its own chart choices without an unsolicited scan

#### Scenario: Export a reduced chart
- **WHEN** a user explicitly exports an accepted top-group chart
- **THEN** the PNG identifies the reduction and full-view exclusions as well as chart values

### Requirement: Materialized whole-document derived columns
The desktop SHALL offer literal splitting, ordered field combination and bounded exact-decimal calculation into new document columns. Derivation SHALL process all effective rows, including filtered-out and unloaded rows and unsaved cell/row/schema edits, independently of view filters, sorting and projection. The preview SHALL state this scope. Outputs SHALL be materialized values; later input changes SHALL NOT silently recalculate them. Inputs and outputs SHALL retain stable schema identities within the frozen document revision.

#### Scenario: Derive from a hidden edited input
- **WHEN** an input is hidden and a matching edited row is outside the filtered table buffer
- **THEN** the complete document derivation includes that effective input and row and preserves the existing view bindings

### Requirement: Explicit recipe and error semantics
Split SHALL use a nonempty literal separator, retain the remainder in its last output, preserve empty parts and fill missing parts with NULL. Combine SHALL preserve source order and empty strings and propagate any NULL. Calculate SHALL accept only documented decimal references/literals/operators, perform bounded exact arithmetic and round division ties-to-even to the chosen scale. NULL references SHALL propagate NULL; invalid/empty numbers, division by zero and exceeded limits SHALL be counted as row errors. Any row error SHALL prevent the entire candidate from being applied. Actual output SHALL NOT be silently truncated.

#### Scenario: Reject an invalid unloaded calculation
- **WHEN** a numeric input beyond the preview window is empty or invalid
- **THEN** preview reports the complete error count and Apply remains unavailable without changing accepted schema or history

### Requirement: Bounded cancellable derivation preview
Preparation SHALL run through the shared background queue and scan the complete frozen effective document. Preview SHALL retain at most 100 displayed rows and clip displayed cell text with its full length marked while reporting complete row/output/error/NULL counts. Stop, global cancel, dialog close and shutdown SHALL cancel queued/active work and clean unpublished storage, including completed late Future results. Changed source/edit/schema/format/view contexts SHALL reject publication. Other tabs SHALL remain usable.

#### Scenario: Cancel after actual materialization begins
- **WHEN** preparation is cancelled after output work has started
- **THEN** the owned candidate is discarded, the accepted document remains unchanged and a fresh retry can complete

### Requirement: Atomic disk-backed derivation history
A successful Apply SHALL publish all new columns and values atomically as one disk-backed Undo/Redo operation after source/context validation and successful schema-view preparation. Cancellation, stale inputs or failed publication SHALL preserve the previous accepted document. Existing saved/history snapshots SHALL remain valid, and derived values/schema SHALL participate in whole-document Save, view export and crash recovery. Undo/Redo SHALL switch disk snapshots without loading all output cells into memory.

#### Scenario: Save with an active filter and undo the derivation
- **WHEN** a derivation is accepted while a filter is active and the document is saved and later undone
- **THEN** Save writes every effective document row and column, the one Undo step restores the prior schema/values, and Redo restores the materialized outputs

### Requirement: Configure and inspect mapped saved CSV differences

The desktop application SHALL discover saved schemas in the background and require an explicit one-to-one role for every field: ordered key mapping, ordered value mapping or ignore. The configuration SHALL state saved-only scope and raw equality. The result SHALL distinguish changed cells, expose complete difference counts and support previous/next navigation through unloaded differences without exposing an unbounded table or Accessibility tree. A stale or inactive configuration/result SHALL not replace a newer document context.

#### Scenario: Rename and ignore fields

- **WHEN** a user maps two differently named key fields and a renamed value field and explicitly ignores other fields
- **THEN** all saved records are compared using those bindings and only mapped values determine Changed status
- **AND** filters, validation/display types and unsaved edits do not change the result

#### Scenario: Navigate a result beyond the first page

- **WHEN** differences exceed the displayed page
- **THEN** previous/next navigation loads bounded pages and reaches the last difference with correct counts and before/after values

### Requirement: Export the complete prepared CSV difference snapshot

The application SHALL export every row of a prepared comparison in accepted key order, including unloaded rows, using configurable CSV/TSV output settings. Export SHALL read the prepared snapshot rather than rereading source files. It SHALL preserve NULL versus empty text, protect source files and their aliases and private result storage, and publish atomically only after successful cancellable writing. Errors or cancellation SHALL leave an existing destination unchanged. Viewer shutdown SHALL not delete storage that an active export still reads.

#### Scenario: Export unloaded differences

- **WHEN** a user exports a prepared result larger than the visible page using a chosen delimiter, encoding, quote and header setting
- **THEN** every difference is exported with its status, keys and paired values in the accepted order
- **AND** later input-file changes do not change the prepared snapshot

#### Scenario: Cancel or reject an export

- **WHEN** export is cancelled, fails or targets a source alias or private prepared storage
- **THEN** sources and any existing destination remain intact and owned partial output is removed

### Requirement: Navigate the complete CSV view transposed

The application SHALL provide a separate read-only Transpose View command for the entire current filtered/sorted CSV view, including unloaded rows and effective unsaved cell, row and schema edits. Fields SHALL appear vertically in visible display order and records horizontally with one-based current-view positions. The ordinary table's position, selection, query, edits and export settings SHALL remain unchanged. The existing bounded Transpose Selection command SHALL remain available.

#### Scenario: Inspect effective unloaded records

- **WHEN** a user opens Transpose View on a filtered, sorted and edited CSV
- **THEN** the complete effective selection is prepared in cancellable background work
- **AND** navigation reaches unloaded and last records with correct values, visible field order and current-view numbers
- **AND** NULL, empty text and truncated previews are distinguishable without changing source values

#### Scenario: Cross both window boundaries

- **WHEN** keyboard navigation or direct record/field navigation targets an unloaded transposed cell
- **THEN** a bounded window around the logical target is read asynchronously from the prepared snapshot
- **AND** repeated navigation does not reread the source CSV or create a model column for every logical record

### Requirement: Bound and refresh transposed view resources

The transposed viewer SHALL expose at most 32 records by 64 fields per window, cap retained cell previews at 4,096 Unicode characters and bound rendered labels, tooltips and Accessibility exposure. It SHALL own independent prepared storage and reject stale worker results. Effective document/view changes SHALL invalidate and refresh the viewer; external source changes SHALL require safe document reload. Closing or cancellation SHALL preserve the source and ordinary table and release owned resources after active workers finish.

#### Scenario: Inspect a very large or wide selection

- **WHEN** the logical view has millions of records or thousands of fields
- **THEN** only the requested field projection and bounded record window are retained for rendering
- **AND** record/field counts and Go to Row represent the complete logical view without 32-bit control truncation

#### Scenario: Refresh edits and reject late work

- **WHEN** edits, schema, filters, sorting or visible layout change while a viewer job is pending
- **THEN** the old request cannot publish into the new view and the accepted document revision is refreshed
- **AND** closing the viewer or cancelling a job does not delete storage an active reader still needs or affect unrelated tab operations

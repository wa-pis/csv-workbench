<a id="полировка-таблицы-исходная-сверка-с-jetbrains"></a>

# Grid polish: original comparison with JetBrains

Comparison dated November 20, 2026: public DataGrip/IntelliJ IDEA 2026.3 documentation and CSV Workbench source code. This reviews documented workflows; the two applications were not compared side by side manually. IDE text-editor shortcuts are not automatically treated as grid shortcuts.

**This is a historical baseline, not the current list of limitations or unfinished work.** The table and stage order below retain their November 20, 2026 context. Current commands and limits are described in the [user guide](docs/USAGE.md), and approved stages are tracked in the [roadmap](ROADMAP.md).

In particular, [virtual selection across the entire view](openspec/changes/archive/2026-12-05-virtual-csv-selection/proposal.md) was implemented in the December 5, 2026 stage. Commands that include unloaded rows, and how they differ from ordinary buffer selection, are described in the [selection section](docs/USAGE.md#selection-and-context-menu).

| Workflow | JetBrains reference | Original CSV Workbench behavior | Acceptance criteria for polish |
| --- | --- | --- | --- |
| Keyboard navigation | Data editor, go to row; Go To Row accepts `column:row` | Home/End and Go to Row already cover the entire view; other navigation is delegated to Qt without an explicit contract at buffer boundaries | Arrow keys, Tab/Shift+Tab and Page Up/Down cross the buffer while preserving the column. Go to Row also accepts the visible column number |
| Selection | Extend/Shrink Selection: cell → column → row → table; select a column through its header | Standard Qt ranges; no explicit extension actions or selection boundaries | Explicit Select Row/Column and Extend/Shrink actions; safely limited to loaded rows, with clear statistics |
| Editing | Enter starts and commits editing; Escape cancels; double-click; Shift+Enter opens Value Editor | Double-click and Value Editor exist; Enter and F2 have no explicit tested contract | Enter/F2 and double-click open the editor; Escape creates no edit/Undo entry; committing creates one Undo entry; editing is blocked for read-only or busy tables |
| Context menu | Main cell actions available in the menu: Edit, Copy/Paste, Value Editor, row operations and Filter by | The cell menu contains only Filter by; other commands are in Edit | The menu and shortcuts share QActions; right-clicking inside a range preserves it, while clicking outside selects the target cell; keyboard invocation through Menu/Shift+F10 |

<a id="исходный-порядок-работ"></a>

## Original implementation order

1. `polish-csv-keyboard-navigation`: addressing and buffer boundaries.
2. `polish-csv-selection`: explicit actions and selection limits.
3. `polish-csv-cell-editing`: editor, commit and cancellation contracts.
4. `polish-csv-context-menus`: shared actions, correct targets and availability.

The plan called for a separate OpenSpec change and offscreen Qt unit tests for each stage: filtered/sorted views, reordered and pinned columns, and empty or busy tables. Manual checks of JetBrains and standalone builds are separate and cannot be replaced by offscreen tests.

<a id="намеренные-отличия-в-исходной-сверке"></a>

## Intentional differences in the original comparison

- Home/End continue to move to the beginning/end of the entire view: this is already agreed CSV Workbench behavior. Tab at the end of the file does not add a row.
- At the baseline date, selection covered the loaded buffer, up to 600 rows; virtual selection was planned separately. That stage was [implemented on December 5](openspec/changes/archive/2026-12-05-virtual-csv-selection/proposal.md): full ranges also include unloaded rows. Copying, pasting and row-operation limits are described separately in the [current guide](docs/USAGE.md#selection-and-context-menu).
- Extend/Shrink shortcuts: Option+↑/↓ on macOS; Ctrl+Alt+↑/↓ on Windows/Linux to avoid conflicting with closing a tab. All actions are available in Edit.
- Reapplying a filter after an edit may remove the row from the grid. Saving and Undo retain their previous semantics and disk-backed history.

<a id="источники"></a>

## Sources

- [Edit DSV files as tables — IntelliJ IDEA](https://www.jetbrains.com/help/idea/editing-csv-and-tsv-files.html)
- [Cells — DataGrip](https://www.jetbrains.com/help/datagrip/cells.html)
- [Explore data: Extend selection — DataGrip](https://www.jetbrains.com/help/datagrip/explore-data-in-data-editor.html#extend-selection)
- [Data editor and viewer — DataGrip](https://www.jetbrains.com/help/datagrip/data-editor-and-viewer.html)
- [macOS keymap — DataGrip](https://www.jetbrains.com/help/datagrip/reference-keymap-mac-default.html)

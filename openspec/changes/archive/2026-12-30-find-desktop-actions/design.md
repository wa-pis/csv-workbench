## Context

MainWindow owns CSV/Unique commands and worker state; WorkspaceWindow owns tabs. SQLResultTab has an immutable-result toolbar. Menus use QActions and toolbars use buttons. A separate set of availability rules would drift from the UI.

## Goals / Non-Goals

Provide keyboard lookup, native shortcuts, live availability and exactly-once dispatch. Do not search CSV content, customize keymaps or implement new data operations. Dynamic recent-file entries and ephemeral header/cell actions are outside the initial catalog; their existing parent workflows remain available.

## Decisions

### Existing controls own dispatch and availability

An entry references an existing QAction or button. Recursive menu collection retains ancestor availability and menu paths. Workspace tab shortcuts become shared QActions; SQL commands reuse their buttons and find action. Hidden/separator/menu-container actions and Find Action itself are excluded. Shortcuts use Qt NativeText. Disabled explanations describe file, read-only, selection/history/rule or current operation/menu prerequisites without authorizing dispatch.

### Freeze and verify the originating tab

The palette captures its originating tab. Before dispatch it verifies the tab still exists and remains current, refreshes only existing action-state methods, and rechecks live control/ancestor availability. Tab switching/closure dismisses the palette; workspace replacement cannot redirect a command. Close and restore focus before invoking once so existing confirmations, cancellation and Save protections still run.

### Keyboard and focus

Find Action uses Ctrl+Shift+A (Qt maps Control to Command on macOS) and has a visible control. Query receives focus; Up/Down selects, Enter or double-click runs, Escape dismisses. Disabled results remain selectable with explanations. Dismissal returns to the previous live widget or originating table. Opening moves focus normally: cell editors follow existing delegate focus-out commit behavior. Escape closes the palette and does not undo an already committed edit; existing cell cancellation remains Escape before opening the palette.

### Metadata-only search

The catalog scales with application commands, not CSV rows/columns. Unicode casefolded tokens match names and paths, ignoring mnemonic ampersands and ellipses. Search must not call tab activation, read data or submit workers. A lightweight state refresh preserves query and selected command. CSV action-state refresh uses the same existing availability logic with data-panel/profile synchronization disabled, so an open record panel does not read every column during lookup.

## Risks / Trade-offs

- QObject references may outlive their C++ objects; guard deleted controls and focus widgets.
- Native shortcut text differs by platform; tests derive expected values from Qt.
- Focus-out may commit a cell and start a view refresh; recheck availability rather than bypass controls or commit twice.
- Initial lookup excludes ephemeral header/cell commands and individual recent paths, with their parent workflows retained.

## Validation

Unit tests cover Unicode/path matching, shortcuts, menu gates, deleted controls and live state. Qt tests cover keyboard/menu entry, CSV/Unique/SQL routing, empty tabs, tab switching/closure, exactly-once Enter, disabled explanations, metadata-only lookup and ordinary/pinned editor focus/Undo. Run relevant/full tests, Ruff and strict OpenSpec. Keep source/offscreen distinct from frozen/native acceptance. Commit/push, verify exact-SHA four-platform CI, then record evidence and archive.

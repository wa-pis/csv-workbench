## ADDED Requirements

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

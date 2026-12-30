## Why

Desktop commands are spread across menus, toolbars and tab shortcuts. A searchable command palette makes them discoverable without remembering their location, including their shortcuts and current availability.

## What Changes

- Add Find Action with Ctrl+Shift+A on Windows/Linux and Command+Shift+A on macOS, plus a visible control available in CSV, Unique and SQL tabs.
- Search command names and menu paths using case-insensitive Unicode matching; show native shortcut text and the current tab context.
- Reuse existing QAction objects and toolbar controls, including live enabled states and unavailable explanations.
- Execute once against the originating active tab. Reject stale contexts, restore focus on dismissal and retain normal cell-editor focus-out commit behavior.
- Keep lookup independent of CSV scanning, worker jobs and session formats.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `csv-preview`: searchable context-safe desktop command discovery.

## Impact

Desktop UI integration, a Qt command-palette module, unit/Qt regressions, English guide and roadmap. No new dependency, backend, file write or session migration. Public v0.3.0 packages remain unchanged.

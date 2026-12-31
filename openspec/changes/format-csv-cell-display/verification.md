# Cell display format verification

## Accepted behavior

Edit/header controls stage per-column Raw text, Integer, Number and Date presentation, 0–12 decimal places, comma grouping, four portable date patterns and capped wrapping. Numbers round exact decimals half to even and dates reuse strict ISO input validity. Invalid/excessive typed values stay raw with an explanation. NULL and empty retain separate labels. Raw editing, clipboard, filters/sorting/search, aggregates, Save and export retain original complete values, including leading zeros and effective edits.

Preferences are validated immutable Selection metadata with compare=False, independent of query identity, raw data history and dirty state. Applying them repaints the existing model without a scan/reset or an additional data Undo step. The staged loaded-cell preview is capped at 256 characters and source/tab/Selection/schema/edit guards reject obsolete Apply results. Existing inline-editor availability rules remain in force.

Painting is capped at 2,048 characters and at most three wrapped lines. A visible wrapped field selects uniform three-line heights for the bounded buffer; ordinary and pinned rows agree. Fixed vertical sections preserve the uniform-height paging invariant. Coalesced layout preserves the first visible ordinal/pixel, current selection and horizontal position subject to normal scrollbar limits, without reading cell values for row sizing. Closed/deleted-widget guards stop deferred layout callbacks.

Preference name bindings use the existing stable schema layer. Rename retains, duplicate inherits an independent rule, delete previews/removes and same-name recreation starts clean; schema Undo/Redo restores its existing complete Selection snapshots. Sessions with formats require validated ordered saved headers; legacy absence means raw display. Recovery and explicit reload preserve compatible logical/stable bindings, including unsaved aliases and current/history selections. Format changes alone do not introduce a separate recovery journal.

## Local checks

Python 3.12.13, PySide6 6.12.1, macOS Apple Silicon. Qt unit/integration checks use the offscreen platform. **182 new cases passed:** 112 pure formatting cases, 38 session/recovery/schema/reload cases and 32 model/Qt/integration cases. The focused UI run passed 32 cases in 2.46 seconds; pure formatting passed 112 in 0.07 seconds. A combined old/new persistence run passed 113 in 0.92 seconds.

The full final local run completed with **2460 passed / 1 failed in 82.02 seconds**. The sole failure is the existing native Cocoa Accessibility subprocess: SIGABRT (-6), `Cannot create window: no screens available`, pasteboard and XPC-service errors. This is a local native-environment failure, not native acceptance; required source/frozen/native CI gates remain unchanged.

Source `--smoke-test` passed with a new presentation/raw-role check for exact decimals, dates, NULL/empty and unchanged source values. The same smoke is required in frozen packages. Ruff, whitespace checks and strict OpenSpec validation passed (3 items, 0 failures; existing long-requirement informational notices remain).

Tests cover precise rounding/grouping, signed zero, arbitrary integer digits, hostile exponents, invalid/leap/early-year dates, Unicode, NULL/empty, metadata rejection and independent Decimal context. Persistence covers legacy defaults, malformed settings/bindings, workspace/recovery histories, deleted/recreated identities and saved reload mapping. Qt coverage includes raw ordinary/pinned editors, clipboard, quick filtering, complete filtered Save/view export, Undo/Redo, tab isolation, staged/reset/cancel/stale dialogs and header actions, unchanged-height repaint, deep row-400 pixel −7 anchors and buffer eviction/prepend/keyboard boundaries.

## Bounded-layout evidence and limits

A regression presents 10,000 column names × 600 buffered rows with cell-value reads and resizeRowsToContents forbidden during display layout. It verifies capped heights and pinned synchronization using metadata only. Painting/delegate tests cap layout text while EditRole/cell_value remain complete. These are bounded-operation correctness checks, not a time/RAM/disk benchmark or a whole-process resource cap.

No 5/20-million-row scans were repeated: the roadmap assigns raw-versus-display and bounded-navigation regressions to this metadata-only stage. Formatting does not prepare a new result or change parsing, query semantics, source data or existing resource budgets. No manual GUI/VoiceOver acceptance or public release is claimed.

## Delivery

Implementation commit/push and exact-SHA Windows, Linux, macOS Intel and Apple Silicon CI are pending. Archive only after required pytest, standalone/source/frozen/native gates and all four original artifact checks pass. Charts and the v0.4 release remain proposed; no automation or next-stage implementation was started.

## Context and goals

Find navigates matching cells across effective CSV views and cached SQL results. Replacement already prepares disk-backed edits atomically. Literal highlighting currently matches synchronously inside model callbacks. Extend these workflows through one shared specification while preserving raw values, source identities, whole-view behavior, old positional APIs, bounded buffers and one-step history.

## Shared contract

Add immutable `SearchSpec(text, match_case=False, whole_word=False, regex=False, columns=None)` in `search.py`. Text is nonempty. `columns=None` means the current visible projection; an explicit nonempty unique tuple selects a subset of visible columns. Reject unknown/hidden names before scanning; users can show a hidden column first. Return full model column indices for sparse scopes. Search state is transient per document and survives tab switches, without changing Selection identity or old session/recovery formats. SQL results use their displayed string representation; NULL never matches.

Literal mode remains the default. Case-insensitive literals use the existing simple Unicode lowercase helper, preserving code-point offsets. Case-sensitive literals compare raw text. Whole word checks both outer neighbours of each candidate span: a word character is Unicode category L, M or N, or underscore. This helper is shared across all paths and modes.

Regex uses UTF-8 RE2 with `google-re2==1.1.20251105`, verified binary wheels for CPython 3.12 on Windows/Linux and both Macs at macOS 14 or earlier. Newer releases raising the Mac wheel minimum are intentionally excluded. The supported syntax is [RE2](https://github.com/google/re2/wiki/Syntax): captures are supported; pattern backreferences, lookaround and recursion are rejected. RE2's own `\b` is ASCII; the Whole word checkbox uses the Unicode rule above. Match case configures the default engine option; RE2 inline flags retain their documented behavior. Use `log_errors=False`, an 8 MiB engine budget, a 4096-byte UTF-8 pattern cap and at most 64 captures.

Use one finite leftmost-first, non-overlapping iterator. After an empty match, advance one Unicode code point; emit the final boundary at most once. Do not additionally emit a nonempty match at that same position. Zero-width matches highlight the cell and count as an occurrence; an empty string can match, while NULL cannot. For example replacing `.*?` in `a` with `x` gives `xax` under this explicitly defined advancement rule. Find still visits each matching cell once per navigation step.

Regex replacement recognizes `\g<0>`, numbered/named `\g<...>` captures and `\\` for a literal backslash. Reject other escapes and unknown references before scanning. An unmatched optional capture expands to empty text. Preserve Unicode and actual newline/tab characters. Literal replacement interprets no escapes. Replace One changes the first occurrence in the first matching cell in view order; Replace All uses the original frozen view.

## Bounded execution and APIs

Confine RE2 compilation and matching to a spawned Qt-free service process owned by a search operation, compiling once and processing bounded batches. Never send compiled objects to the parent. Parent polling checks Cancellation at most every 20–50 ms; separate watchdogs bound startup to 15 s, compilation to 2 s and each batch to 2 s. On timeout/cancel terminate, kill if necessary, join and close pipes before returning an explicit error. Never fork initialized Qt. Call early `multiprocessing.freeze_support()` before GUI/lifecycle setup, and verify source/frozen child dispatch. These deadlines supplement RE2 algorithm/memory guarantees.

Regex input is limited to 1 MiB UTF-8 per cell, 100,000 candidate matches per cell and 8 MiB output per cell. Regex replacement templates are limited to 1 MiB UTF-8, checked in the parent before spawning or scanning; the compile request contains at most this template, the 4096-byte pattern and bounded metadata. Literal replacement retains its existing behavior. Limit IPC batches by both item count and bytes (at most 4096 cells / 1 MiB input, with a single admitted larger cell bounded by its cell limit); keep each response bounded to 16 MiB. Limit failures abort the operation, never silently skip/truncate. Literal defaults retain their established semantics and efficient candidate path. Do not spawn per cell.

Public integration: optional `search=SearchSpec(...)` keywords on existing Find and replacement APIs retain positional literal callers. Provide `match_cells(values, spec, *, cancel)` returning bounded boolean flags for UI jobs, with NULL false and no regex execution in its caller's GUI thread. Internal matcher/context and batched replacement APIs may be designed by the backend owner; keep their lifetime explicit and close on every error. UI and backend must coordinate the final names before integration.

## UI, history and stale work

Share Match case, Whole word, Regex and visible-column controls between Find and Replace. Keep separate search/highlight generations. Background highlighting snapshots only the bounded viewport plus pinned cells; model data callbacks read cached membership only. Scroll, option, source/view/edit changes and closing Find cancel/invalidate old requests; late flags never appear on a new buffer or tab. Sparse scopes retain real model indices.

Replacement compiles/validates before scanning, previews at most 100 changed cells but counts the full effective selection, and writes a complete disk plan before publication. Freeze source revision, Selection, edit snapshot, search options and replacement text. Membership-changing edits must not change later targets. Cancellation, timeout and errors discard scratch and preserve the accepted view/history. Apply once through existing disk history; Undo/Redo and whole-document Save retain their established behavior.

## Validation and delivery

Test one semantic matrix over direct/cached/forced-wide, edited/unloaded/structural rows and typed SQL display values. Include Unicode/combining marks, NULL/empty, literal metacharacters, captures, zero-width cases, malformed patterns/references, process startup/compile/batch deadlines, active cancellation, stale highlights and one-step history with changing filter membership. Measure 5/20-million-row narrow/wide operations with full independent oracles and total worker/service RSS, not parent RSS alone. Record time and sampled logical/allocated scratch separately. Verify the extension and spawned service in all four frozen packages, including source/frozen Cocoa, before exact-SHA closure.

Primary research and compatibility evidence: [RE2 design](https://github.com/google/re2#readme), [wrapper](https://github.com/google/re2/blob/main/python/re2.py), [wheel files](https://pypi.org/project/google-re2/1.1.20251105/#files), [PyInstaller multiprocessing](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html#multi-processing).

## macOS wheel selection

The pinned RE2 version offers both macOS 14 and 15 wheels. Version pinning alone does not select the older deployment target on newer build hosts. CI installs locked dependencies with `MACOSX_DEPLOYMENT_TARGET=14.0` and `uv sync --python-platform aarch64-apple-darwin` or `x86_64-apple-darwin`, then uses `uv run --no-sync` for tests and packaging. Verify installed and bundled RE2 architecture/deployment metadata and exercise the actual frozen child service. This avoids silently raising the standalone package minimum while retaining native source/frozen Cocoa checks on both Macs.

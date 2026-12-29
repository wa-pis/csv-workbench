## 1. Whole-view typed ordering

- [x] 1.1 Add validated, query-affecting per-column sorting types independent from validation rules.
- [x] 1.2 Implement shared exact typed ordering for narrow and wide backends, preserving raw values and stable identities with filters and edits.
- [x] 1.3 Add unit regressions for all modes/directions, precision, invalid/empty/NULL, Unicode, multi-key/hidden columns, unloaded rows, cancellation and unchanged source.

## 2. Controls and persistence

- [x] 2.1 Add header sorting-type choices and a Selection primary-type control, retaining existing sort cycles and background cancellation behavior.
- [x] 2.2 Persist types in sessions, workspaces and recovery; validate old/invalid formats and missing columns on reload.
- [x] 2.3 Add Qt and persistence tests for active/inactive choices, edits, pinned/hidden keys, tabs, cache changes and background view replacement.

## 3. Resource measurements and documentation

- [x] 3.1 Add a reproducible isolated-process benchmark and independently verify full sorted results.
- [x] 3.2 Measure time, peak RSS and observed temporary disk on narrow/wide 5/20-million-row CSVs, including filtering, edits, high/low cardinality and active cancellation.
- [x] 3.3 Record inputs, versions, methods, results and limitations; update the English guide, benchmark index and roadmap.

## 4. Verification and delivery

- [x] 4.1 Run focused tests, the full test suite, Ruff and strict OpenSpec validation; record the local native Cocoa environment failure and require native CI acceptance.
- [x] 4.2 Commit and push implementation and evidence to main.
- [x] 4.3 Confirm standalone CI for the exact implementation SHA on Windows, Linux, macOS Intel and Apple Silicon; record results, apply the specification delta, archive the completed change and push closure documentation.

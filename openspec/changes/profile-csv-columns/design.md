# Whole-view column profile design

## Query and value contract

`profile_csv_column(path, selection, edits, column, *, kind, nullable, fmt, cancel, document)` is a Qt-free operation returning an immutable summary. It scans the complete effective selection, retaining every filter, AND/OR operator predicate and value list, including a filter on the target column. Projection, sorting and viewport offsets do not change distributions. Structural edits and patches use an immutable disk-edit snapshot. No source values or edit history are changed.

The profile follows the column's validation rule, defaulting to Text/nullable. It does not infer query sort types or reinterpret filters. Existing strict `cell_error` semantics define validation errors: nonnullable NULL is an error; empty strings are valid text but invalid numeric/date/boolean values. Validation errors can overlap NULL/empty counts; explain this and separate nonempty-invalid values. Distinct counts exclude NULL and include empty strings. Raw top frequencies include NULL as a separate group, ordered by frequency descending then raw binary/code-point ascending with NULL last. Never case-fold Unicode or merge different raw spellings.

Numeric/date ranges and histograms use valid non-NULL values. Equivalent numeric spellings and signed zero compare equal for typed bins but remain distinct raw values. Dates follow strict YYYY-MM-DD validation. Text/boolean profiles explicitly omit numeric/date histograms. Identify completed results as an exact full scan; there is no sampling mode.

## Bounded storage and result

Retain only the target value after predicate evaluation. Frequencies live in owned temporary disk storage with row/byte-bounded batches, a bounded SQLite page cache, file temporary storage and mmap disabled. No Python dictionary or Qt model grows with cardinality. Narrow projected extraction may reuse bounded engine/Parquet primitives; genuine allocation failure must close the owned attempt before a shared-semantic streamed fallback. Existing parser limits still apply to one source record, so no absolute RSS ceiling independent of field width is promised.

Completed summaries have no open reader, edit store, prepared view or scratch references. Keep at most 20 frequent-value records and 64 aggregated bins. Each displayed raw label retains at most 1,024 characters, its original character count and an explicit truncation flag. This affects display, not equality, frequencies, exact extrema selection or membership. Numeric metrics have the separate digit budget below. A very large field can still determine transient parsing/comparison cost.

Externally order disk frequency records using shared exact numeric/date ordering. Merge equivalent adjacent values before binning. For N valid rows use rank cuts ceil(j*N/64), j=1..63. Close a bin only after a complete equivalent-value group crosses a cut, skipping every cut crossed by that group. This yields at most 64 bins without splitting repeated values. Label these equal-frequency bins with duplicate groups kept together; widths need not be equal.

## Numeric precision and availability

Compare canonical sign, adjusted decimal exponent and significant digits without binary-float or fixed-precision conversion. Validity still matches validation: Number rejects nonfinite overflow but accepts binary-float underflow, which analysis retains as nonzero. Integer accepts arbitrary ASCII digits. Exponents may exceed decimal-context ranges. Do not change Python's global integer-string limit.

Exact sum uses an integer coefficient/shared scale with a **16,384-digit** whole-input-span plus carry allowance. Check exponent differences before powers of ten. Track monotonic full input span and weighted nonzero term count so availability is order-independent, including cancelling terms. Beyond that budget sum and average become **unavailable** with a reason; exact counts, frequencies, extrema and bins continue. Empty populations differ from a zero sum.

Average is exact when representable without rounding within **38 significant digits**, otherwise half-even rounded to 38 digits with an explicit approximation indicator. Metrics declare `exact`, `rounded`, `unavailable` or `empty` and precision/reason. Use bounded scientific notation rather than expanding enormous exponents. Select extrema exactly; long representations follow the label-preview rule. Test with independent integer/Fraction/high-precision Decimal oracles and symbolic extreme-exponent expectations.

## Desktop lifecycle and cache

Add the action to the shared ordinary/pinned header menu and for the current column. Use a per-document modeless right dock with type/rule information, summary labels, bounded read-only top/bin tables and Refresh, Stop, Close. Navigation does not launch repeated scans. SQL and Unique results do not offer source-document profiles.

Use the workspace shared heavy executor and cancellation/status collection. Freeze worker inputs on the GUI thread. Other tabs/navigation remain usable. Stop cancels queued/active work without restarting it; closing a dock/tab or shutdown cancels and cleans work. Check source/document revisions before and after analysis.

Cache completed summaries only, with entry-count and text-size bounds. Keys include physical/public source identities/revisions, format, predicates, edit-store identity plus immutable versions, column and validation rule. Selection equality excludes validation rules and edit descriptors exclude store identity, so neither suffices alone. Layout/sort/scroll do not affect distributions. Edits, Undo/Redo, divergent history, filters, rules, reload and Save invalidate affected work. Generation and current-key checks guard both results and errors. Do not retain stores or prepared results in cache keys.

## Verification and delivery

Unit/Qt tests cover edited/unloaded/structural membership, exact counts, typed equivalence/bins, source changes, input immutability, pinned targets, cache eviction/reuse, divergent histories, real queued/active cancellation, late success/error and close/shutdown. Retain failed futures while asserting owned scratch is already removed.

Freeze runtime/harness hashes before sequential 5/20-million-row narrow/byte-wide high/low-cardinality runs, full independent oracles and cancellation after real scan/group work. Report time, process-tree RSS and temp disk, fixtures/versions and sampling/precision limits. The unchanged 512 MiB DuckDB connection budget is not a process-RSS ceiling. Exact-SHA Windows/Linux/Intel/ARM standalone CI, including source/frozen Cocoa, must pass before archive. Automated native checks are not manual GUI or VoiceOver acceptance.

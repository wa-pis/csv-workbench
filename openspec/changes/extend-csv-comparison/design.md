## Context

The existing backend stages narrow CSVs as Parquet for a DuckDB full outer join and wide CSVs as SQLite keyed JSON payloads for a streaming merge. Results own temporary storage and expose bounded pages. The existing modal result dialog lacks complete export and explicit ownership on close. The application already provides shared cancellable scheduling, output format controls and bounded Accessibility tables.

## Goals / Non-Goals

Goals: compare every row in two saved-file snapshots; support ordered composite identities and different field names; explicitly account for ignored fields; inspect/export complete read-only differences; retain bounded buffers, cancellation and source revision guards.

Non-goals: compare unsaved edits, coerce types, fuzzy matching, duplicate-key pairing, merge differences, persist a comparison session or start subsequent roadmap stages.

## Decisions

### Explicit identity and field semantics

An immutable comparison specification contains ordered key pairs, ordered value pairs and per-side ignored names. Each source field must be accounted for exactly once. Bindings must exist and cannot be reused. One to sixteen key pairs identify a record. Every component must be non-NULL and nonempty; duplicate complete tuples on either side reject preparation. Repeated individual components are valid. Tuple identities must be collision-free and sorting must use componentwise binary Unicode order across engines. Legacy single-key calls retain their behavior and result headers.

All comparisons use exact raw Unicode text, without normalization, locale rules or validation/display type coercion. NULL differs from empty text and literal `NULL`; numeric spellings such as `01` and `1` differ. Both source formats are independent. Keys are shown once and mapped non-key values have Before/After fields; Added/Removed status disambiguates an absent side from a present NULL value. No generated result field is editable.

### Preparation and output ownership

Capture saved source revisions, normalize each source through existing cancellable format helpers, validate mappings/keys, prepare the complete result on owned disk, recheck both revisions and return only a bounded first page. Failed, cancelled or stale work must release private staging/result storage, including when a failed or late Future retains its traceback. Genuine native memory exhaustion may use the existing disk-backed wide path without raising the engine budget; unrelated errors remain errors. Project ignored fields out of query staging where possible. Retain the output-width wide route and bounded Accessibility exposure.

Result pages and complete export read the prepared snapshot, without rereading changed source files or the table's filters/edits. Export uses all prepared rows in accepted key order and preserves NULL/empty values with the selected format. Write to an owned temporary sibling, recheck cancellation, then atomically replace the destination. Protect both source files, their filesystem aliases and internal prepared storage. An error/cancellation leaves any existing destination unchanged. Closing a viewer cancels owned jobs and delays storage cleanup until active readers/writers finish; closing or changing tabs cannot publish an obsolete result into another document.

### Desktop workflow

Use a bounded mapping list with explicit Key/Compare/Ignore roles and independent right-side bindings. Default exact-name bindings are reviewable; renamed/unmatched fields require explicit mapping or ignoring. State saved-only and raw equality semantics in the dialog. Load schemas in the background. Show complete Added/Removed/Changed counts, changed before/after cells, page position and previous/next difference navigation. The full-export command uses existing output-format controls and a cancellable background job. Preserve cleanup and correct source context through close, cancellation and late completion.

## Risks / Trade-offs

Composite-key uniqueness checks and joins spill to temporary disk. Byte-heavy payloads can exceed the query budget even with few columns; resource tests must exercise the actual fallback. A 512 MiB connection budget is not a process RAM cap. Explicitly ignoring fields changes comparison scope and must never happen silently. Before/After field names and key headers must remain unambiguous. Resource evidence must distinguish backend work, offscreen Qt tests and native/frozen CI.

## Validation Strategy

Backend tests cover duplicate tuples versus repeated components, NULL/empty keys, delimiter/escaping collisions, mappings and ignored fields, raw Unicode/type spellings, independent formats, routes, zero differences, complete beyond-page export, destination protection, atomic failure, active cancellation and source mutation. Qt tests cover mapping validation, changed cells, bounded navigation, export, cancel/close, inactive contexts and late result ownership. Source/frozen smoke exercises mapped composite keys and complete export.

Measure 5/20-million-row narrow and byte-wide saved pairs with low/high individual key cardinality and a separate thousands-column fixture. Verify complete actual differences and exported rows independently, include meaningful active cancellation/retry, freeze source/harness hashes and preserve raw timings/process-tree RSS/observed logical and allocated temporary disk. Generate one partner at a time; delete successful generated inputs and outputs after independent verification. Preserve canonical reusable fixtures and diagnostic reports. Commit/push the frozen implementation, verify four-platform exact-source CI, then archive accepted requirements and push closure.

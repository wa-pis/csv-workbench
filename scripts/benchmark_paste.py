"""Bounded clipboard paste measurements against complete large CSV views.

PYTHONPATH=src .venv/bin/python scripts/benchmark_paste.py --cancel

Fresh operation workers reuse immutable typed-sort fixtures. Separate verifiers
check every prepared row, every bounded target/patch/history entry and, for
append cases, every saved document row. Fixtures and verification are excluded
from operation RSS/disk sampling. No Qt or system clipboard is used.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from itertools import islice
from pathlib import Path
from tempfile import mkdtemp
from time import perf_counter, sleep

from benchmark_search import TreeSampler, independent_history
from benchmark_typed_sort import (
    HEADERS,
    edited_row,
    file_hash,
    fixture_path,
    generate,
    patches,
    rss_bytes,
)

NEW_ROW = 1 << 62
EXISTING_NEW = NEW_ROW + 5
ALLOCATOR = NEW_ROW + 100
CASES = {
    "narrow-boundary": {"profile": "narrow", "cache": "borrowed", "height": 2000,
                        "columns": ("bucket", "id", "integer", "number", "date"),
                        "input": "tsv", "append": False},
    "wide-boundary": {"profile": "wide", "cache": "owned", "height": 2500,
                      "columns": ("payload", "bucket", "integer", "date"),
                      "input": "internal-mime", "append": False},
    "narrow-final-append": {"profile": "narrow", "cache": "owned", "height": 1999,
                            "columns": ("bucket", "id", "integer", "number", "date"),
                            "input": "custom-with-header", "append": True},
    "wide-final-append": {"profile": "wide", "cache": "borrowed", "height": 2500,
                          "columns": ("payload", "bucket", "integer", "date"),
                          "input": "tsv", "append": True},
}
CANCELLATIONS = ("cancel-owned-mapping", "cancel-sqlite-write")
RUNTIME_FILES = ("paste.py", "core.py", "selection_range.py", "edits.py", "wide.py", "sort_types.py",
                 "csv_cache.py", "csv_lines.py", "text_formats.py", "filter_ops.py")


def initial_patches(count, wide):
    result = patches(count)
    result[count - 4, -1] = None
    inserted = ("999999999999", "-0009", "+1.25", "2004-02-29", "keep")
    if wide:
        inserted += ("existing inserted ёж\nrow",)
    result.update({(EXISTING_NEW, index): value for index, value in enumerate(inserted)})
    return result


def headers(wide):
    return HEADERS + (("payload",) if wide else ())


def original_row(identity, count, wide, values):
    if identity >= NEW_ROW:
        return tuple(values.get((identity, index)) for index in range(len(headers(wide))))
    return edited_row(identity, count, wide, values)


def selected_ids(count, values):
    # Every original id retains its decimal source index; the one prior inserted
    # row has a larger numeric id. Independent typed-sort/membership oracle.
    yield EXISTING_NEW
    for identity in range(count - 1, -1, -1):
        if (identity, -1) in values:
            continue
        bucket = values.get((identity, 4), "keep" if identity % 2 == 0 else "drop")
        if bucket is not None and "keep" in bucket.lower():
            yield identity


def view_count(count):
    assert count >= 10_000 and count % 2 == 0
    # Even fixtures: -id2 +id1 +id3 +last -deleted-even +inserted.
    return count // 2 + 2


def make_selection(case):
    from csv_workbench.core import Selection

    return Selection(filters=(("bucket", "keep"),), sort_column="id", descending=True,
                     sort_types=(("id", "integer"),), visible_columns=case["columns"],
                     column_order=case["columns"])


def clipboard_rows(case):
    vocabulary = (None, "", "NULL", "ёж", "two\nlines", 'comma,quote"',
                  "tab\tvalue", "CR\rvalue", "semi;pipe|quote'", "+00017", "drop")
    width = len(case["columns"])
    return tuple(tuple(None if row == 3 else vocabulary[(row * width + col) % len(vocabulary)]
                       for col in range(width)) for row in range(case["height"]))


def clipboard_input(case):
    from csv_workbench.core import CsvFormat

    rows = clipboard_rows(case)
    if case["input"] == "internal-mime":
        payload = json.dumps({"version": 1, "rows": rows}, ensure_ascii=False,
                             separators=(",", ":")).encode("utf-8")
        return "unused external text", payload, CsvFormat(header=False)
    custom = case["input"] == "custom-with-header"
    fmt = CsvFormat(";" if custom else "\t", header=custom, quote="'" if custom else '"')
    output = []
    records = (tuple("Header " + name for name in case["columns"]), *rows) if custom else rows
    for index, row in enumerate(records):
        stream = io.StringIO(newline="")
        # Python 3.12 writer QUOTE_NOTNULL is reliable; the independent expected
        # rectangle comes from clipboard_rows, never from a CSV reader.
        csv.writer(stream, delimiter=fmt.delimiter, quotechar=fmt.quote,
                   quoting=csv.QUOTE_NOTNULL, lineterminator="\r\n").writerow(row)
        output.append(stream.getvalue()[:-2] + ("\r", "\n", "\r\n")[index % 3])
    return "".join(output), None, fmt


def input_metadata(case, text, mime, fmt):
    raw = mime if mime is not None else text.encode("utf-8")
    return {"source": case["input"], "utf8_bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
            "delimiter": fmt.delimiter, "quote": fmt.quote, "header": fmt.header,
            "data_rows": case["height"], "columns": list(case["columns"]),
            "decoded_data_cells": case["height"] * len(case["columns"]),
            "decoded_header_cells": len(case["columns"]) if fmt.header else 0,
            "external_record_endings": None if mime is not None else ["CR", "LF", "CRLF"],
            "all_null_data_row_zero_based": 3,
            "vocabulary": [None, "", "NULL", "ёж", "two\\nlines", 'comma,quote"',
                           "tab\\tvalue", "CR\\rvalue", "semi;pipe|quote'", "+00017", "drop"]}


def tree_disk(root, *, owned_retainer=None):
    """Full footprint and an owned-verifier-retention-adjusted disk proxy.

    While source and retainer links coexist, count their inode once. Once the
    production-owned link is removed, subtract the retained-only inode from the
    proxy, while preserving the complete observed footprint independently.
    """
    logical = allocated = 0
    seen = set()
    for parent, _, names in os.walk(root):
        for name in names:
            path = Path(parent) / name
            try:
                info = path.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            key = info.st_dev, info.st_ino
            if path.is_symlink() or key in seen:
                continue
            seen.add(key)
            logical += info.st_size
            allocated += info.st_blocks * 512
    excluded_logical = excluded_allocated = 0
    retainers = (owned_retainer,) if isinstance(owned_retainer, Path) else owned_retainer or ()
    for retainer in retainers:
        try:
            retained = retainer.stat()
            if retained.st_nlink == 1 and (retained.st_dev, retained.st_ino) in seen:
                excluded_logical += retained.st_size
                excluded_allocated += retained.st_blocks * 512
        except FileNotFoundError:
            pass
    return (logical, allocated, max(0, logical - excluded_logical), max(0, allocated - excluded_allocated),
            excluded_logical, excluded_allocated)


def preserve_history(edits, output):
    edits.store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    edits.store.db.close()
    shutil.move(edits.store.path, output / "history.sqlite")


def storage_info(result):
    from csv_workbench.wide import WideResult

    if isinstance(result, WideResult):
        # WideResult closes its writer before publication and currently uses
        # rollback journals. Retaining only a main file while a live WAL existed
        # would produce an invalid independent artifact, so never silently do it.
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = Path(str(result.path) + suffix)
            assert not sidecar.exists() or sidecar.stat().st_size == 0, f"Live SQLite sidecar: {sidecar}"
        return {"kind": "native-wide-sqlite", "filename": "view.sqlite", "headers": result.headers,
                "identified": result.identified, "rowidname": result.rowidname,
                "sqlite_sidecar_check": "no nonempty WAL/SHM/rollback journal at retention"}
    return {"kind": "parquet", "filename": "view.parquet"}


def plan_metadata(plan):
    return {"top": plan.top, "columns": list(plan.columns), "target_ids": list(plan.target_ids),
            "preview": [list(item) for item in plan.preview], "overwritten_rows": plan.overwritten_rows,
            "appended_rows": plan.appended_rows, "changed_cells": plan.changed_cells,
            "next_row_id": plan.next_row_id,
            "changes": [[identity, column, value] for (identity, column), value in plan._changes]}


def ordinary_worker(args):
    from csv_workbench import paste, wide
    from csv_workbench.core import Cancellation, file_revision, save_csv
    from csv_workbench.edits import DiskEdits

    case = CASES[args.case]
    values = initial_patches(args.rows, case["profile"] == "wide")
    token, selection = Cancellation(), make_selection(case)
    stages, owned_paths, fallback_attempts = [], [], []
    preparation, storage = {}, {}
    args.output.mkdir()
    edits = DiskEdits().updated(values.items(), cancel=token)
    result = plan = None
    original_prepare = paste.prepare_editable_result
    original_wide_prepare = wide.prepare_wide_result
    started = perf_counter()

    def phase(name, action, *, included_in=None):
        begin = perf_counter()
        answer = action()
        stages.append({"phase": name, "seconds": perf_counter() - begin,
                       "included_in": included_in, "worker_lifetime_hwm_rss_bytes": rss_bytes()})
        return answer

    def materialize(*values, **options):
        preparation["started"] = perf_counter()
        try:
            return original_prepare(*values, **options)
        finally:
            preparation.pop("started", None)

    def observe_native_wide(*values, **options):
        if "started" not in preparation:
            return original_wide_prepare(*values, **options)
        entered = perf_counter()
        result = original_wide_prepare(*values, **options)
        fallback_attempts.append({"elapsed_before_native_wide_entry_seconds": entered - preparation["started"],
                                  "native_wide_materialization_seconds": perf_counter() - entered,
                                  "interpretation": "elapsed before entry includes source/setup and any failed DuckDB attempt; not an isolated DuckDB timer",
                                  "forced_schema_route_for_smoke": bool(args.force_wide)})
        return result

    def observe_prepare(*values, **options):
        prepared = phase("prepare-owned-current-view", lambda: materialize(*values, **options),
                         included_in="preview-with-owned-mapping")
        owned_paths.append(Path(prepared.scratch.name))
        # Same-inode retention permits full independent verification after the
        # API correctly removes the owned scratch. The disk sampler deduplicates
        # these two links by (device,inode), rather than counting twice.
        storage.update(storage_info(prepared))
        os.link(prepared.path, args.output / storage["filename"])
        return prepared

    try:
        wide.prepare_wide_result = observe_native_wide
        text, mime, fmt = clipboard_input(case)
        data = phase("parse-complete-bounded-clipboard", lambda: paste.parse_clipboard(text, mime=mime, fmt=fmt, cancel=token))
        assert data.rows == clipboard_rows(case)
        top = view_count(args.rows) - 3 if case["append"] else 197
        if case["cache"] == "borrowed":
            result = phase("prepare-borrowed-current-view", lambda: materialize(args.source, selection, edits, cancel=token))
            storage.update(storage_info(result))
        else:
            paste.prepare_editable_result = observe_prepare
        plan = phase("preview-with-owned-mapping" if result is None else "preview-with-borrowed-cache",
                     lambda: paste.preview_paste(args.source, selection, edits, top, case["columns"], data,
                                                next_row_id=ALLOCATOR, cancel=token, result=result))
        paste.prepare_editable_result = original_prepare
        assert plan.before == edits and plan.overwritten_rows + plan.appended_rows == case["height"]
        snapshots = {"before": edits.descriptor()}
        refusal = None
        if plan.appended_rows:
            initial_counts = edits.store.db.execute("SELECT (SELECT count(*) FROM versions),count(*) FROM patches").fetchone()
            refused = perf_counter()
            try:
                plan.prepare(edits, cancel=token)
            except ValueError as error:
                assert "approv" in str(error).lower(), "Append refusal failed for an unrelated reason"
                refusal = {"message": str(error), "seconds": perf_counter() - refused,
                           "caller_snapshot_unchanged": edits.descriptor() == snapshots["before"],
                           "allocator_unchanged": ALLOCATOR,
                           "sqlite_counts_unchanged": initial_counts == edits.store.db.execute(
                               "SELECT (SELECT count(*) FROM versions),count(*) FROM patches").fetchone()}
                assert refusal["caller_snapshot_unchanged"] and refusal["sqlite_counts_unchanged"]
            else:
                raise AssertionError("Append refusal unexpectedly returned a batch")
        batch, accepted_allocator = phase("prepare-one-sqlite-history-batch", lambda: plan.prepare(
            edits, allow_append=bool(plan.appended_rows), cancel=token))
        current = phase("publish-after", batch.after.copy)
        snapshots["after"] = current.descriptor()
        current = phase("undo-one-batch", batch.before.copy)
        snapshots["undo"] = current.descriptor()
        allocator_after_undo = accepted_allocator
        current = phase("redo-one-batch", batch.after.copy)
        snapshots["redo"] = current.descriptor()
        assert snapshots["before"] == snapshots["undo"] and snapshots["after"] == snapshots["redo"]
        assert dict(edits.items()) == values
        if case["append"]:
            phase("save-entire-document-source-order", lambda: save_csv(
                args.source, args.output / "saved.csv", current, file_revision(args.source), cancel=token))
        report = {"stages": stages, "operation_pipeline_seconds": perf_counter() - started,
                  "clipboard": input_metadata(case, text, mime, fmt), "cache_policy": case["cache"],
                  "prepared_storage": storage, "native_wide_preparation": fallback_attempts,
                  "forced_wide_for_smoke": bool(args.force_wide),
                  "snapshots": snapshots, "history_batches": 1, "append_refusal": refusal,
                  "accepted_next_row_id": accepted_allocator, "allocator_after_undo": allocator_after_undo,
                  "overwritten_rows": plan.overwritten_rows, "appended_rows": plan.appended_rows,
                  "changed_cells": plan.changed_cells, "target_count": len(plan.target_ids),
                  "source_revision_unchanged": file_revision(args.source) == plan._sources[0][1],
                  "worker_peak_process_rss_bytes": rss_bytes(),
                  "owned_scratch_cleanup_verified": all(not path.exists() for path in owned_paths) if result is None else None,
                  "temporary_disk_retention_caveat": "owned Parquet/SQLite main inode stays allocated for independent verification after production cleanup; raw peaks can exceed application-only lifetime peaks; see adjusted proxy" if result is None else None,
                  "retained_view_method": "same-inode hard link before owned cleanup" if result is None else "rename borrowed result after operation"}
        assert report["source_revision_unchanged"]
        assert result is not None or report["owned_scratch_cleanup_verified"]
        if result is not None:
            shutil.move(result.path, args.output / storage["filename"])
        artifact = {**report, "plan": plan_metadata(plan)}
        preserve_history(edits, args.output)
        (args.output / "operation.json").write_text(json.dumps(artifact, indent=2) + "\n")
    finally:
        paste.prepare_editable_result = original_prepare
        wide.prepare_wide_result = original_wide_prepare
        if plan is not None:
            plan.close()
        if result is not None:
            result.scratch.cleanup()
        edits.store._finalizer()
    print(json.dumps(report), flush=True)


def expected_plan(case, count, values):
    wide = case["profile"] == "wide"
    columns = case["columns"]
    indices = [headers(wide).index(name) for name in columns]
    top = view_count(count) - 3 if case["append"] else 197
    overwritten = min(case["height"], view_count(count) - top)
    targets = list(islice(selected_ids(count, values), top, top + overwritten))
    assert len(targets) == overwritten
    targets.extend(range(ALLOCATOR, ALLOCATOR + case["height"] - overwritten))
    changes, preview, changed = [], [], 0
    for offset, (identity, incoming) in enumerate(zip(targets, clipboard_rows(case), strict=True)):
        if offset < overwritten:
            row = original_row(identity, count, wide, values)
            for name, column, new in zip(columns, indices, incoming, strict=True):
                old = row[column]
                if old != new:
                    changes.append([identity, column, new])
                    changed += 1
                    if len(preview) < 100:
                        preview.append([top + offset + 1, name, old, new])
        else:
            nonnull = [[identity, column, value] for column, value in zip(indices, incoming, strict=True)
                       if value is not None]
            changes.extend(nonnull or [[identity, indices[0], None]])
            changed += len(columns)
            for name, value in zip(columns, incoming, strict=True):
                if len(preview) < 100:
                    preview.append([top + offset + 1, name, None, value])
    return {"top": top, "columns": list(columns), "target_ids": targets, "preview": preview,
            "overwritten_rows": overwritten, "appended_rows": case["height"] - overwritten,
            "changed_cells": changed, "next_row_id": ALLOCATOR + case["height"] - overwritten,
            "changes": changes}


def actual_prepared_rows(output, storage, expected_columns, expected_count):
    """Read the actual retained format directly, without application readers."""
    if storage["kind"] == "native-wide-sqlite":
        assert storage["headers"] == list(expected_columns) and storage["identified"]
        assert storage["rowidname"] == "__csv_source_row"
        address = (output / storage["filename"]).as_uri() + "?mode=ro"
        with sqlite3.connect(address, uri=True) as connection:
            connection.execute("PRAGMA cache_size=-8192")
            connection.execute("PRAGMA mmap_size=0")
            connection.execute("PRAGMA temp_store=FILE")
            assert connection.execute("SELECT count(*) FROM positions").fetchone()[0] == expected_count
            assert connection.execute("SELECT count(*) FROM rows").fetchone()[0] == expected_count
            cursor = connection.execute("SELECT p.pos,p.rid,r.cells FROM positions p JOIN rows r USING(rid) ORDER BY p.pos")
            position = 0
            while batch := cursor.fetchmany(8192):
                for actual_position, identity, encoded in batch:
                    assert actual_position == position, ("SQLite missing/duplicate view position", position, actual_position)
                    values = json.loads(encoded)
                    assert isinstance(values, list) and len(values) == len(expected_columns)
                    assert all(value is None or isinstance(value, str) for value in values)
                    yield identity, *values
                    position += 1
            assert position == expected_count
        return
    assert storage["kind"] == "parquet"
    import duckdb

    with duckdb.connect(config={"memory_limit": "512MiB", "threads": 2}) as connection:
        cursor = connection.execute("SELECT * FROM read_parquet(?)", [str(output / storage["filename"])])
        assert [item[0] for item in cursor.description][1:] == list(expected_columns)
        while batch := cursor.fetchmany(8192):
            yield from batch


def verify(args):
    import duckdb

    case = CASES[args.case]
    wide = case["profile"] == "wide"
    values = initial_patches(args.rows, wide)
    operation = json.loads((args.output / "operation.json").read_text())
    started = perf_counter()
    expected = expected_plan(case, args.rows, values)
    assert operation["plan"] == expected, "Complete paste plan/target/preview mismatch"
    assert operation["accepted_next_row_id"] == expected["next_row_id"]
    assert operation["allocator_after_undo"] == expected["next_row_id"]
    for field in ("overwritten_rows", "appended_rows", "changed_cells"):
        assert operation[field] == expected[field]
    projection = [headers(wide).index(name) for name in case["columns"]]
    complete = iter(selected_ids(args.rows, values))
    actual_rows = 0
    for row in actual_prepared_rows(args.output, operation["prepared_storage"], case["columns"], view_count(args.rows)):
        identity = next(complete, None)
        assert identity is not None, "Unexpected prepared row"
        raw = original_row(identity, args.rows, wide, values)
        expected_row = (identity, *(raw[index] for index in projection))
        assert row == expected_row, ("Prepared raw cells/source ID/order", actual_rows, row[:2], expected_row[:2])
        actual_rows += 1
    assert next(complete, None) is None and actual_rows == view_count(args.rows)
    initial = sorted((identity, column, value) for (identity, column), value in values.items())
    snapshots = operation["snapshots"]
    assert snapshots["before"] == snapshots["undo"] and snapshots["after"] == snapshots["redo"]
    for label in ("before", "undo"):
        assert list(independent_history(args.output / "history.sqlite", snapshots[label])) == initial
    after = values | {(identity, column): value for identity, column, value in expected["changes"]}
    expected_history = sorted((identity, column, value) for (identity, column), value in after.items())
    for label in ("after", "redo"):
        assert list(independent_history(args.output / "history.sqlite", snapshots[label])) == expected_history
    assert snapshots["after"]["count"] == len(after)
    saved_rows = 0
    if case["append"]:
        assert all(operation["append_refusal"][key] for key in ("caller_snapshot_unchanged", "sqlite_counts_unchanged"))

        def saved_expected():
            for identity in range(args.rows):
                if (identity, -1) not in after:
                    yield original_row(identity, args.rows, wide, after)
            for identity in (EXISTING_NEW, *range(ALLOCATOR, expected["next_row_id"])):
                yield original_row(identity, args.rows, wide, after)

        rows = saved_expected()
        with duckdb.connect(config={"memory_limit": "512MiB", "threads": 2}) as connection:
            # Independent expected values, with explicit parsing for quoted
            # empty/bare NULL and multiline text; no application CSV parser.
            cursor = connection.execute("""SELECT * FROM read_csv(?, header=true, delim=',',
                quote='"', escape='"', all_varchar=true, allow_quoted_nulls=false,
                hive_partitioning=false)""", [str(args.output / "saved.csv")])
            assert tuple(item[0] for item in cursor.description) == headers(wide)
            while batch := cursor.fetchmany(8192):
                for row in batch:
                    expected_row = next(rows, None)
                    assert row == expected_row, ("Saved complete source-order raw row", saved_rows, row[:2], expected_row[:2] if expected_row else None)
                    saved_rows += 1
        assert next(rows, None) is None
        assert saved_rows == args.rows + expected["appended_rows"]
        assert original_row(ALLOCATOR, args.rows, wide, after) == (None,) * len(headers(wide))
    print(json.dumps({"verified_actual_prepared_view_rows": actual_rows,
                      "verified_target_rows": len(expected["target_ids"]),
                      "verified_plan_patch_entries": len(expected["changes"]),
                      "verified_active_history_entries": len(after), "verified_saved_document_rows": saved_rows,
                      "full_prepared_raw_rows_source_ids_order_verified": True,
                      "full_target_plan_preview_and_history_verified": True,
                      "full_source_order_save_verified": bool(case["append"]),
                      "null_empty_text_null_and_hidden_sparse_columns_verified": True,
                      "verification_seconds": perf_counter() - started,
                      "verifier_peak_process_rss_bytes": rss_bytes(),
                      "oracle": "independent deterministic fixture/clipboard generator; complete actual Parquet rows or native SQLite positions/source IDs/raw JSON cells; every plan target/patch/preview; independent SQLite history snapshots; complete saved raw CSV rows in source identity order"}), flush=True)


def cancellation_worker(args):
    from csv_workbench import paste
    from csv_workbench.core import (
        Cancellation,
        CancelledError,
        Selection,
        prepare_editable_result,
        read_editable_page,
    )
    from csv_workbench.edits import DiskEdits

    mapping = args.case == "cancel-owned-mapping"
    case = CASES["wide-boundary" if mapping else "narrow-boundary"]
    values = initial_patches(args.rows, case["profile"] == "wide")
    selection = make_selection(case)
    edits = DiskEdits().updated(values.items(), cancel=Cancellation())
    baseline = edits.descriptor()
    baseline_counts = edits.store.db.execute("SELECT (SELECT count(*) FROM versions),count(*) FROM patches").fetchone()
    text, mime, fmt = clipboard_input(case)
    data = paste.parse_clipboard(text, mime=mime, fmt=fmt)
    result = plan = None
    token, proof = Cancellation(), {}
    started = perf_counter()
    original_rows, original_updated = paste._selected_rows, DiskEdits.updated
    original_connection = edits.store.connection
    active_writer = []
    try:
        if mapping:
            def observed_rows(*values, **options):
                proof["prepared_storage_kind"] = storage_info(values[0])["kind"]
                for index, item in enumerate(original_rows(*values, **options), 1):
                    yield item
                    if index == 200:
                        proof.update(phase="owned mapping after 200 actual prepared target rows",
                                     actual_selected_rows_consumed=index, cancel_started=perf_counter())
                        token.cancel()
            paste._selected_rows = observed_rows
        else:
            result = prepare_editable_result(args.source, selection, edits, cancel=token)
            plan = paste.preview_paste(args.source, selection, edits, 197, case["columns"], data,
                                       next_row_id=ALLOCATOR, cancel=token, result=result)

            @contextmanager
            def observed_connection(cancel=None):
                with original_connection(cancel) as connection:
                    active_writer.append(connection)
                    try:
                        yield connection
                    finally:
                        active_writer.pop()

            edits.store.connection = observed_connection

            def observed_updated(current, changes, *, cancel=None):
                def observed_changes():
                    for index, item in enumerate(changes, 1):
                        yield item
                        if index == 2048:
                            # The main store connection cannot see this separate
                            # writer's uncommitted INSERT. Inspect that actual
                            # live writer only after its first batch executed.
                            counts = active_writer[-1].execute("SELECT count(*) FROM patches").fetchone()[0]
                            assert counts - baseline_counts[1] >= 2048
                            proof.update(phase="SQLite apply after actual first 2048-row INSERT",
                                         actual_inserted_patch_rows=counts - baseline_counts[1],
                                         cancel_started=perf_counter())
                            token.cancel()
                return original_updated(current, observed_changes(), cancel=cancel)
            DiskEdits.updated = observed_updated
        try:
            if mapping:
                paste.preview_paste(args.source, selection, edits, 197, case["columns"], data,
                                    next_row_id=ALLOCATOR, cancel=token)
            else:
                plan.prepare(edits, cancel=token)
        except CancelledError:
            pass
        else:
            raise AssertionError("Cancellation returned a paste plan/batch")
        assert proof, "Cancellation was not triggered after actual requested work"
        latency = perf_counter() - proof["cancel_started"]
        paste._selected_rows, DiskEdits.updated = original_rows, original_updated
        edits.store.connection = original_connection
        assert edits.descriptor() == baseline and dict(edits.items()) == values
        assert baseline_counts == edits.store.db.execute(
            "SELECT (SELECT count(*) FROM versions),count(*) FROM patches").fetchone()
        temporary = Path(os.environ["TMPDIR"])
        allowed = {Path(edits.store.scratch.name)}
        if result is not None:
            allowed.add(Path(result.scratch.name))
            _, rows, _ = result.page(197, limit=2)
            expected_ids = list(islice(selected_ids(args.rows, values), 197, 199))
            assert [row[0] for row in rows] == expected_ids
        assert not [path for path in temporary.iterdir() if path not in allowed], "Cancelled owned operation leaked scratch"
        followup = perf_counter()
        navigation = Selection(visible_columns=("id", "bucket"))
        _, rows, _ = read_editable_page(args.source, 0, navigation, edits, cancel=Cancellation(), limit=2)
        assert rows == [(identity, str(identity), values.get((identity, 4), "keep" if identity % 2 == 0 else "drop"))
                        for identity in (0, 1)]
        if plan is None:
            plan = paste.preview_paste(args.source, selection, edits, 197, case["columns"], data,
                                       next_row_id=ALLOCATOR, cancel=Cancellation())
        batch, allocator = plan.prepare(edits, cancel=Cancellation())
        expected = expected_plan(case, args.rows, values)
        assert plan_metadata(plan) == expected
        wanted = values | {(identity, column): value for identity, column, value in expected["changes"]}
        assert dict(batch.after.items()) == wanted and allocator == ALLOCATOR
        assert dict(batch.before.items()) == values and edits.descriptor() == baseline
        report = {"seconds_until_cancel": proof.pop("cancel_started") - started,
                  "cancel_seconds": latency, "proof": proof, "cache_policy": "owned" if mapping else "borrowed",
                  "caller_snapshot_unchanged": True, "sqlite_transaction_rollback_verified": True,
                  "allocator_unchanged": ALLOCATOR, "scratch_cleanup_verified": True,
                  "borrowed_cache_navigation_verified": not mapping,
                  "navigation_and_actual_paste_retry_verified": True,
                  "forced_wide_for_smoke": bool(args.force_wide),
                  "borrowed_storage_kind": storage_info(result)["kind"] if result is not None else None,
                  "retry_target_count": len(plan.target_ids), "retry_changed_cells": plan.changed_cells,
                  "followup_seconds": perf_counter() - followup, "worker_peak_process_rss_bytes": rss_bytes()}
    finally:
        paste._selected_rows, DiskEdits.updated = original_rows, original_updated
        edits.store.connection = original_connection
        if plan is not None:
            plan.close()
        if result is not None:
            result.scratch.cleanup()
        edits.store._finalizer()
    print(json.dumps(report), flush=True)


def run_child(command, temporary, sample, *, owned_retention=False):
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               env={**os.environ, "TMPDIR": str(temporary)})
    sampler = TreeSampler(process.pid)
    logical_peak = allocated_peak = 0
    adjusted_logical_peak = adjusted_allocated_peak = 0
    excluded_logical_peak = excluded_allocated_peak = 0
    while process.poll() is None:
        if sample:
            retainers = tuple(temporary / "retained" / name for name in ("view.parquet", "view.sqlite"))
            logical, allocated, adjusted_logical, adjusted_allocated, excluded_logical, excluded_allocated = tree_disk(
                temporary, owned_retainer=retainers if owned_retention else None)
            logical_peak, allocated_peak = max(logical_peak, logical), max(allocated_peak, allocated)
            adjusted_logical_peak = max(adjusted_logical_peak, adjusted_logical)
            adjusted_allocated_peak = max(adjusted_allocated_peak, adjusted_allocated)
            excluded_logical_peak = max(excluded_logical_peak, excluded_logical)
            excluded_allocated_peak = max(excluded_allocated_peak, excluded_allocated)
            sampler.sample()
        sleep(0.02)
    stdout, stderr = process.communicate()
    metrics = {"sampled_peak_temporary_logical_bytes": logical_peak,
               "sampled_peak_temporary_allocated_bytes": allocated_peak,
               "sampled_peak_retention_adjusted_temporary_logical_bytes": adjusted_logical_peak,
               "sampled_peak_retention_adjusted_temporary_allocated_bytes": adjusted_allocated_peak,
               "largest_excluded_retained_only_logical_bytes": excluded_logical_peak,
               "largest_excluded_retained_only_allocated_bytes": excluded_allocated_peak,
               "retention_adjustment": "application disk proxy: exclude owned view.parquet/view.sqlite main inode only once st_nlink==1 after production cleanup; preserve full raw footprint separately" if owned_retention else "no retained-only owned result subtraction; proxy equals full footprint",
               "nominal_sampling_interval_ms": 20, **sampler.report()} if sample else {}
    if process.returncode:
        (temporary / "failed-worker-stdout.txt").write_text(stdout)
        (temporary / "failed-worker-stderr.txt").write_text(stderr)
        (temporary / "failed-worker-metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
        raise RuntimeError(f"Worker failed ({process.returncode}); evidence retained in {temporary}:\n{stderr}")
    return json.loads(stdout), metrics


def measure(root, fixture, count, case, *, force_wide=False):
    temporary = Path(mkdtemp(prefix=f"{count}-{case}-", dir=root))
    output = temporary / "retained"
    common = [sys.executable, str(Path(__file__).resolve()), "--rows", str(count), "--case", case,
              "--source", fixture["source"], "--output", str(output)]
    if force_wide:
        common.append("--force-wide")
    try:
        owned_retention = case in CASES and CASES[case]["cache"] == "owned"
        report, metrics = run_child([*common, "--worker", "operation"], temporary, True,
                                    owned_retention=owned_retention)
        result = {"rows": count, "case": case, "profile": fixture["profile"], **report, **metrics}
        if case in CASES:
            verification, _ = run_child([*common, "--worker", "verify"], temporary, False)
            result.update(verification)
            shutil.copy2(output / "operation.json", root / f"{count}-{case}-operation.json")
        shutil.rmtree(temporary)
        return result
    except BaseException:
        print(f"Failed case artifacts retained: {temporary}", file=sys.stderr, flush=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("build/paste"))
    parser.add_argument("--fixture-root", type=Path, default=Path("build/typed-sort"))
    parser.add_argument("--sizes", nargs="+", type=int, default=[5_000_000, 20_000_000])
    parser.add_argument("--cases", nargs="+", choices=CASES, default=tuple(CASES))
    parser.add_argument("--cancel", action="store_true")
    parser.add_argument("--force-wide", action="store_true", help="exercise native SQLite routing on <=10k smoke fixtures only")
    parser.add_argument("--generate-only", action="store_true")
    parser.add_argument("--worker", choices=("operation", "verify"))
    parser.add_argument("--rows", type=int)
    parser.add_argument("--case", choices=(*CASES, *CANCELLATIONS))
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.worker:
        if args.worker == "verify":
            return verify(args)
        if args.force_wide:
            from csv_workbench import core

            assert args.rows <= 10_000, "Forced wide routing is limited to smoke inputs"
            core.WIDE_CSV_COLUMNS = 0
        return ordinary_worker(args) if args.case in CASES else cancellation_worker(args)
    assert not args.force_wide or max(args.sizes) <= 10_000, "Forced routing is only for small smoke checks"
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    fixtures = []
    for count in args.sizes:
        candidates = [fixture_path(args.fixture_root, count, profile) for profile in ("narrow", "wide")]
        if all(path.is_file() and path.with_suffix(".json").is_file() for path in candidates):
            for path in candidates:
                item = json.loads(path.with_suffix(".json").read_text())
                item["source"] = str(path.resolve())
                assert path.stat().st_size == item["bytes"]
                fixtures.append(item)
        else:
            if count > 10_000:
                raise ValueError("Large fixtures must already exist; only <=10k smoke inputs are generated here")
            fixtures.extend(generate(root / "fixtures", count))
    if args.generate_only:
        print(json.dumps({"fixtures": fixtures}), flush=True)
        return
    import duckdb
    import polars

    from csv_workbench import paste

    repository = Path(__file__).resolve().parents[1]
    required = max(item["bytes"] for item in fixtures) * 3 + 2**30
    free = shutil.disk_usage(root).free
    assert free >= required, f"Insufficient scratch disk: {free} bytes free; require {required}"
    provenance = {"script_sha256": file_hash(Path(__file__).resolve()),
                  "fixture_generator_sha256": file_hash(Path(__file__).with_name("benchmark_typed_sort.py")),
                  "rss_harness_sha256": file_hash(Path(__file__).with_name("benchmark_search.py")),
                  "runtime_source_sha256": {name: file_hash(repository / "src/csv_workbench" / name) for name in RUNTIME_FILES},
                  "git_head": subprocess.run(["git", "rev-parse", "HEAD"], cwd=repository,
                                             check=True, capture_output=True, text=True).stdout.strip(),
                  "git_head_scope": "checkout base commit; exact runtime hashes identify any uncommitted stage files"}
    report = {"started_utc": datetime.now(UTC).isoformat(), "command": sys.argv,
              "platform": platform.platform(), "python": sys.version, "duckdb": duckdb.__version__,
              "forced_wide_for_smoke": bool(args.force_wide),
              "polars": polars.__version__, "fixtures": fixtures, "cases": CASES, "provenance": provenance,
              "overlays_by_rows_and_profile": {f"{size}-{profile}": [[identity, col, value] for (identity, col), value in sorted(initial_patches(size, profile == "wide").items())]
                                               for size in args.sizes for profile in ("narrow", "wide")},
              "initial_next_row_id": ALLOCATOR,
              "limits": {"clipboard_bytes": paste.MAX_BYTES, "clipboard_cells": paste.MAX_CELLS,
                         "duckdb_memory_bytes": 512 * 2**20},
              "disk_preflight": {"free_bytes": free, "minimum_required_bytes": required},
              "method": "fresh non-Qt worker per workload; phase wall times and total pipeline; lifetime worker HWM and separately sampled simultaneous process-tree RSS; separate verifier excluded",
              "nested_phase_rule": "prepare-owned-current-view is included in preview-with-owned-mapping; do not sum nested phase twice",
              "disk_scope": "observed benchmark footprint: SQLite/WAL/cache, full prepared view retained for independent verification, bounded plan and complete Save As output; source excluded; hard links counted once; cancellation includes retry/navigation",
              "owned_result_retention_caveat": "same-inode verifier retention keeps owned Parquet/SQLite result allocated after production cleanup through subsequent history/Save phases; raw footprint can overstate application-only disk peak",
              "retention_adjusted_disk_proxy": "each disk sample additionally subtracts the owned retained Parquet/SQLite main inode after cleanup leaves st_nlink==1; both original links count once; borrowed cases use no subtraction; retained SQLite has no nonempty WAL/journal sidecars; sampling and metadata remain limitations",
              "oracle": "all actual prepared raw rows/source IDs/order, complete independent bounded target/plan/preview/history and all saved source-order document rows in append cases",
              "limitations": ["six-column wide profile measures byte width (256-byte payload), not thousands of columns", "clipboard contains at most 10,000 cells, not millions of cells", "programmatic core operations, no native GUI/system clipboard check", "sampling can miss process RSS/disk peaks between observations; retained verifier artifacts can overstate application-only disk use", "Undo/Redo timings are immutable snapshot changes without GUI requery", "saved CSV parsed with explicit DuckDB rules against an independent generator"],
              "results": []}
    report_path = root / "results.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    for count in args.sizes:
        by_profile = {item["profile"]: item for item in fixtures if item["rows"] == count}
        for case in (*args.cases, *(CANCELLATIONS if args.cancel else ())):
            profile = CASES[case]["profile"] if case in CASES else "wide" if case == "cancel-owned-mapping" else "narrow"
            result = measure(root, by_profile[profile], count, case, force_wide=args.force_wide)
            report["results"].append(result)
            report_path.write_text(json.dumps(report, indent=2) + "\n")
            print(json.dumps(result), flush=True)
    for item in fixtures:
        assert file_hash(Path(item["source"])) == item["sha256"], f"Changed source {item['source']}"
    report["all_source_sha256_unchanged"] = True
    provenance["script_sha256_at_end"] = file_hash(Path(__file__).resolve())
    provenance["runtime_source_sha256_at_end"] = {name: file_hash(repository / "src/csv_workbench" / name) for name in RUNTIME_FILES}
    provenance["code_unchanged_during_run"] = provenance["script_sha256"] == provenance["script_sha256_at_end"] and provenance["runtime_source_sha256"] == provenance["runtime_source_sha256_at_end"]
    report["finished_utc"] = datetime.now(UTC).isoformat()
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    assert provenance["code_unchanged_during_run"], "Benchmark/runtime code changed during measurement"


if __name__ == "__main__":
    main()

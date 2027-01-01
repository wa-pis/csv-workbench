"""Whole-document derivation measurements with independently verified disk results.

PYTHONPATH=src .venv/bin/python scripts/benchmark_derive.py --cancel

The existing immutable typed-sort 5/20M fixtures are required. Only <=10k
fixtures and the separate 4,096-column/32-row fixture may be generated here.
Workers run sequentially; full-result verifiers run in separate processes.
"""

from __future__ import annotations

import argparse
import heapq
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import mkdtemp
from threading import Event
from time import perf_counter

from benchmark_search import independent_history
from benchmark_transforms import Phases, compare_streams, independent_csv_rows, run_child
from benchmark_typed_sort import csv_line, file_hash, fixture_path, generate, rss_bytes

BASE_HEADERS = ("id", "integer", "number", "date", "bucket")
NEW_ROW = (1 << 62) + 5
RECIPES = {
    "split": {"operation": "split", "columns": ("date",), "names": ("year", "rest"), "separator": "-"},
    "combine": {"operation": "combine", "columns": ("bucket", "date"), "names": ("joined",), "separator": " Ω "},
    "calculate": {"operation": "calculate", "columns": (), "names": ("calculated",),
                  "expression": 'col("id") * 0.125 + 7'},
}
SUPPORT_FILES = ("benchmark_search.py", "benchmark_transforms.py", "benchmark_typed_sort.py", "benchmark_paste.py")
_DAYS = tuple((date(2000, 1, 1) + timedelta(days=index)).isoformat() for index in range(8000))
_END = object()


def headers(profile):
    if profile == "columns4096":
        return (*BASE_HEADERS, *(f"field_{index}" for index in range(5, 4096)))
    return BASE_HEADERS + (("payload",) if profile == "wide" else ())


def original(rid, count, profile):
    """Independent fixture specification; no production parser/evaluator calls."""
    integer_number = ((count - rid) * 37) % 1_000_003 - 500_001
    integer = str(integer_number)
    if not rid % 3:
        integer = ("-" if integer_number < 0 else "+") + "00" + str(abs(integer_number))
    if rid % 10007 < 3:
        integer = (None, "", "bad-ёж")[rid % 10007]
    cents = (rid * 7919) % 1_000_003 - 500_001
    fixed = f"{abs(cents) // 100}.{abs(cents) % 100:02d}"
    number = (str(cents) + "e-2" if not rid % 4 else
              ("-" if cents < 0 else "+") + fixed if rid % 4 == 1 else
              ("-" if cents < 0 else "") + "0" + fixed if rid % 4 == 2 else
              ("-" if cents < 0 else "") + fixed)
    if rid % 10009 < 4:
        number = (None, "", "NaN", "bad-ёж")[rid % 10009]
    day = ((None, "", "2023-02-29", "not-a-date")[rid % 10037]
           if rid % 10037 < 4 else _DAYS[(rid * 31) % 8000])
    result = (str(rid), integer, number, day, "keep" if rid % 2 == 0 else "drop")
    if profile == "wide":
        result += ((f"{rid * 2654435761:016x}"[-16:]) * 16,)
    elif profile == "columns4096":
        result += tuple(f"ёж-東京-{rid}-{column}" for column in range(5, 4096))
    return result


def history_size(count, requested):
    return min(requested, count // 4)


def sparse_overlay(count, profile):
    values = {(0, 3): None, (1, 3): "", (2, 3): "ёж-東京-tail", (3, 4): "", (4, 4): None,
              (count // 2, 3): "2033-12-31", (count - 1, 3): "0001-01-01",
              (count - 2, 0): "9007199254740993", (count - 4, -1): None}
    inserted = ("999999999999", "+7", "+1.25", "inserted-Ω-end", "keep")
    if profile == "wide":
        inserted += ("inserted payload",)
    elif profile == "columns4096":
        inserted += tuple(f"inserted-Ω-{column}" for column in range(5, 4096))
    values.update({(NEW_ROW, column): value for column, value in enumerate(inserted)})
    return values


def initial_generations(count, profile, requested):
    population = history_size(count, requested)
    # Separate physical history generation, then overwritten values. Iterators
    # keep the fixture's old population out of a Python dictionary.
    yield (((rid, 1), f"history-ρ-{rid}") for rid in range(population))
    yield (((rid, 1), f"history-rewrite-Ω-{rid}") for rid in range(min(1024, population)))
    yield iter(sparse_overlay(count, profile).items())


def expected_origin_history(count, profile, requested):
    sparse = sparse_overlay(count, profile)
    grouped = {}
    for (rid, col), value in sparse.items():
        grouped.setdefault(rid, {})[col] = value
    population = history_size(count, requested)
    for rid in sorted(set(range(population)) | set(grouped)):
        active = grouped.get(rid, {}).copy()
        if rid < population and 1 not in active:
            active[1] = f"history-rewrite-Ω-{rid}" if rid < min(1024, population) else f"history-ρ-{rid}"
        for col, value in sorted(active.items()):
            yield rid, col, value


def effective_inputs(count, profile):
    sparse = sparse_overlay(count, profile)
    names = headers(profile)
    for rid in range(count + 1):
        rid = NEW_ROW if rid == count else rid
        if (rid, -1) in sparse:
            continue
        # All three recipes use only id/date/bucket. Build one bounded tuple;
        # the 256B/4,096-column source still goes through the actual backend.
        if rid == NEW_ROW:
            row = tuple(sparse[rid, col] for col in range(len(names)))
        else:
            row = original(rid, count, profile)
            row = tuple(sparse.get((rid, col), value) for col, value in enumerate(row))
        yield rid, row


def generated(row, operation):
    if operation == "split":
        if row[3] is None:
            return None, None
        pieces = row[3].split("-", 1)
        return tuple(pieces + [None] * (2 - len(pieces)))
    if operation == "combine":
        return (None if row[4] is None or row[3] is None else row[4] + " Ω " + row[3],)
    # Independent integer arithmetic for id * 1/8 + 7, avoiding Decimal or the
    # production expression parser. Denominator 8 has an exact decimal image.
    scaled = int(row[0]) * 125 + 7000
    sign, magnitude = ("-", -scaled) if scaled < 0 else ("", scaled)
    quotient, fraction = divmod(magnitude, 1000)
    return (sign + str(quotient) + (("." + f"{fraction:03d}".rstrip("0")) if fraction else ""),)


def preview_value(value):
    return {"text": value[:1024] if value is not None else None,
            "length": len(value) if value is not None else 0,
            "truncated": value is not None and len(value) > 1024}


def selection_metadata():
    return {"filters": [["bucket", "keep"]], "sort_column": "id", "descending": True,
            "visible_columns": ["integer"],
            "scope": "active desktop view metadata; derivation intentionally scans the whole document"}


def refresh_first_page(args, current, phases, prefix):
    """Measure the desktop worker's requery/page path, without claiming Qt time."""
    from csv_workbench.core import Cancellation, Selection, prepare_editable_result

    available = shutil.disk_usage(args.output).free
    required = args.rows * 220 + 2**30
    assert available >= required, f"Post-derivation refresh preflight: {available} free, {required} required"
    visible = ("id", "bucket", *RECIPES[args.case]["names"])
    selection = Selection(filters=(("bucket", "keep"),), sort_column="id", descending=True,
                          sort_types=(("id", "integer"),), visible_columns=visible, column_order=visible)
    owned_before = set(Path(current.store.scratch.name).iterdir())
    result = None
    try:
        result = phases.run(prefix + "prepare-filtered-sorted-projected-after-schema-refresh", lambda: prepare_editable_result(
            args.source, selection, current, cancel=Cancellation()))
        page = phases.run(prefix + "read-first-600-refreshed-rows", lambda: result.page(0, cancel=Cancellation(), limit=600))
        report = {"selection": asdict(selection), "first_page": page,
                  "prepared_result_type": type(result).__name__,
                  "prepared_result_logical_bytes": result.path.stat().st_size,
                  "prepared_result_allocated_bytes": result.path.stat().st_blocks * 512,
                  "scope": "actual prepare_editable_result plus first 600-row page, filtered+integer-sorted+projected including derived columns; Qt painting/event dispatch excluded",
                  "disk_preflight": {"free_bytes": available, "required_bytes": required}}
    finally:
        if result is not None:
            result_root = Path(result.scratch.name)
            phases.run(prefix + "dispose-refreshed-result", result.scratch.cleanup)
            assert not result_root.exists()
        # EditStore.load caches are private to the candidate. Keep the actual
        # SQLite history for the verifier, but release this operation's newly
        # generated Parquet caches before the isolated verifier starts.
        caches = [path for path in Path(current.store.scratch.name).iterdir()
                  if path not in owned_before and path.is_dir()]
        with phases.scope(prefix + "dispose-owned-refreshed-history-caches"):
            for path in caches:
                shutil.rmtree(path)
            assert all(not path.exists() for path in caches)
    report["prepared_result_and_owned_cache_cleanup_verified"] = True
    return report


def close_store(store, destination=None):
    """Retain one actual database inode after checkpoint; never copy live WAL."""
    store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    for suffix in ("-wal", "-journal"):
        path = Path(str(store.path) + suffix)
        assert not path.exists() or path.stat().st_size == 0, f"Live SQLite sidecar: {path}"
    if destination is not None:
        assert not destination.exists()
        os.link(store.path, destination)
    store._finalizer()


@contextmanager
def observed_rows(event=None, proof=None, threshold=10_000, *, origin_store=None, first_new_column=None):
    """Notify the controller after real rows; do not pause or inject data."""
    from csv_workbench import derive
    from csv_workbench.edits import EditStore

    original_reader = derive.effective_rows
    original_connection = EditStore.connection
    proof = proof if proof is not None else {}
    connections = []

    @contextmanager
    def connection(store, cancel=None):
        with original_connection(store, cancel) as db:
            connections.append((store, db))
            try:
                yield db
            finally:
                connections.pop()

    def reader(*args, **kwargs):
        with closing(original_reader(*args, **kwargs)) as source:
            for index, row in enumerate(source, 1):
                yield row
                proof["actual_consumed_rows"] = index
                if index == threshold and event is not None:
                    # This executes on the genuine writer thread, through its
                    # live transaction, after preceding INSERT batches. Merely
                    # enumerating a source would not satisfy this witness.
                    writer_store, writer = next((store, db) for store, db in reversed(connections)
                                                if store is not origin_store and db.in_transaction)
                    actual = writer.execute("SELECT count(*) FROM patches WHERE col>=?",
                                            (first_new_column,)).fetchone()[0]
                    assert actual >= 2048, "No actual candidate SQLite batch preceded cancellation"
                    proof.update({"actual_uncommitted_new_column_patches": actual,
                                  "writer_uses_private_clone": writer_store is not origin_store,
                                  "writer_transaction_active": writer.in_transaction})
                    proof["observed_active_boundary_seconds"] = perf_counter()
                    event.set()
    derive.effective_rows = reader
    if event is not None:
        EditStore.connection = connection
    try:
        yield proof
    finally:
        derive.effective_rows = original_reader
        EditStore.connection = original_connection


def materialize(args, edits, phases, *, prefix=""):
    from csv_workbench.core import Cancellation, file_revision, save_csv
    from csv_workbench.derive import DeriveRecipe, prepare_derivation

    recipe = DeriveRecipe(**RECIPES[args.case])
    token, batch, plan = Cancellation(), None, None
    try:
        with observed_rows() as observed:
            plan = phases.run(prefix + "preview-and-materialize-entire-document", lambda: prepare_derivation(
                args.source, edits, recipe, cancel=token, document=args.source))
        assert plan.errors == 0 and plan.scanned_rows == args.rows
        assert observed["actual_consumed_rows"] == args.rows
        assert plan.before == edits
        info = {"recipe": asdict(recipe), "columns": list(plan.columns), "names": list(plan.names),
                "scanned_rows": plan.scanned_rows, "cells": plan.cells, "errors": plan.errors,
                "nulls": plan.nulls, "preview": [asdict(item) for item in plan.preview]}
        snapshots = {"before": edits.descriptor()}
        batch = phases.run(prefix + "prepare-already-materialized-batch", lambda: plan.prepare(edits, cancel=token))
        assert batch.matches_before(edits)
        current = phases.run(prefix + "publish-after-snapshot", batch.after.copy)
        snapshots["after"] = current.descriptor()
        remapped = phases.run(prefix + "remap-existing-history-snapshot", lambda: batch.remap(edits))
        assert remapped.store is batch.before.store and remapped.descriptor() == snapshots["before"]
        current = phases.run(prefix + "undo-snapshot", batch.before.copy)
        snapshots["undo"] = current.descriptor()
        current = phases.run(prefix + "redo-snapshot", batch.after.copy)
        snapshots["redo"] = current.descriptor()
        assert snapshots["before"] == snapshots["undo"] and snapshots["after"] == snapshots["redo"]
        phases.run(prefix + "accept-history-ownership", batch.accept)
        phases.run(prefix + "dispose-applied-preview", plan.close)
        refreshed = refresh_first_page(args, current, phases, prefix) if args.refresh_case else None
        saved = args.rows <= 10_000 or args.save_large
        if saved:
            available = shutil.disk_usage(args.output).free
            required = args.source.stat().st_size * 3 + 2**30
            assert available >= required, f"Whole Save preflight: {available} free, {required} required"
            phases.run(prefix + "save-entire-document", lambda: save_csv(
                args.source, args.output / "saved.csv", current, file_revision(args.source), cancel=token))
        history = {"before": edits.descriptor(), "after": batch.after.descriptor()}
        physical = {"before": edits.store.db.execute(
            "SELECT (SELECT count(*) FROM versions),count(*) FROM patches").fetchone(),
                    "after": batch.after.store.db.execute(
            "SELECT (SELECT count(*) FROM versions),count(*) FROM patches").fetchone()}
        phases.run(prefix + "retain-closed-candidate-history-inode", lambda: close_store(
            batch.after.store, args.output / "after.sqlite"), diagnostic=True)
        return {"plan": info, "snapshots": snapshots, "history": history, "physical_history": physical,
                "actual_consumed_source_rows": observed["actual_consumed_rows"], "saved_entire_document": saved,
                "history_batches": 1, "history_store_relationship": "private clone with origin preserved",
                "active_view_metadata": selection_metadata(),
                "large_result_verification": "complete materialized derived patches and preserved history; whole CSV Save only when explicitly reported",
                "retention": "checkpointed closed actual SQLite main file hard link, inode counted once",
                **({"post_apply_first_page_refresh": refreshed} if refreshed is not None else {})}
    finally:
        if plan is not None:
            plan.close()
        if batch is not None:
            batch.close()


def cancellation(args, edits, phases):
    from csv_workbench.core import Cancellation, CancelledError
    from csv_workbench.derive import DeriveRecipe, prepare_derivation

    token, event, proof = Cancellation(), Event(), {}
    baseline = edits.descriptor()
    counts = edits.store.db.execute("SELECT (SELECT count(*) FROM versions),count(*) FROM patches").fetchone()
    existing = {path for path in args.output.parent.iterdir()}
    threshold = min(10_000, args.rows // 2)
    started = perf_counter()
    with ThreadPoolExecutor(max_workers=1) as pool, observed_rows(
        event, proof, threshold, origin_store=edits.store, first_new_column=len(headers(args.profile))
    ), phases.scope("cancel-active-materialization"):
        failed = pool.submit(prepare_derivation, args.source, edits, DeriveRecipe(**RECIPES[args.case]), cancel=token)
        assert event.wait(1800), "No genuine source-work boundary observed"
        assert not failed.done(), "Operation completed before cancellation could be requested"
        assert proof["actual_consumed_rows"] >= threshold
        pending_checked = perf_counter()
        token.cancel()
        requested = perf_counter()
        try:
            unexpected = failed.result(timeout=1800)
        except CancelledError:
            resolved = perf_counter()
        else:
            unexpected.close()
            raise AssertionError("Cancellation returned a publishable plan")
    assert failed.done() and isinstance(failed.exception(), CancelledError)
    assert edits.descriptor() == baseline
    assert counts == edits.store.db.execute("SELECT (SELECT count(*) FROM versions),count(*) FROM patches").fetchone()
    additions = {path for path in args.output.parent.iterdir()} - existing
    assert not additions, f"Cancellation leaked owned scratch: {additions}"
    proof.update({"threshold_actual_rows": threshold, "pending_rechecked_before_cancel": True,
                  "pending_check_to_cancel_seconds": requested - pending_checked,
                  "observed_boundary_to_request_seconds": requested - proof.pop("observed_active_boundary_seconds")})
    report = {"seconds_until_request": requested - started, "request_to_future_resolution_seconds": resolved - requested,
              "proof": proof, "caller_snapshot_and_physical_history_unchanged": True,
              "owned_scratch_cleanup_verified_before_retry": True,
              "failed_future_retained_through_cleanup_and_complete_retry": True,
              "interpretation": "main-thread cancellation of an unpaused background row/SQLite materialization after actual source rows; no artificial pause"}
    return failed, report


def operation_worker(args):
    from csv_workbench.core import Cancellation, file_revision
    from csv_workbench.edits import DiskEdits

    args.output.mkdir()
    phases, edits = Phases(args.output), DiskEdits()
    source_revision = file_revision(args.source)
    failed = None
    try:
        for index, changes in enumerate(initial_generations(args.rows, args.profile, args.history_patches), 1):
            edits = phases.run(f"initialize-prior-history-generation-{index}", lambda changes=changes, edits=edits: edits.updated(
                changes, cancel=Cancellation()))
        origin_counts = edits.store.db.execute("SELECT (SELECT count(*) FROM versions),count(*) FROM patches").fetchone()
        origin_descriptor = edits.descriptor()
        prior_disk = {"logical_bytes": edits.store.path.stat().st_size,
                      "allocated_bytes": edits.store.path.stat().st_blocks * 512,
                      "wal_logical_bytes": Path(str(edits.store.path) + "-wal").stat().st_size}
        report = {"prior_history": {"requested_initial_patches": args.history_patches,
                                   "actual_initial_patches": history_size(args.rows, args.history_patches),
                                   "rewrite_patches": min(1024, history_size(args.rows, args.history_patches)),
                                   "sparse_patches": len(sparse_overlay(args.rows, args.profile)),
                                   "physical_generations": origin_counts[0], "physical_patch_entries": origin_counts[1],
                                   "active_patch_entries": origin_descriptor["count"], "disk_before_clone": prior_disk}}
        if args.cancel_case:
            failed, report["cancellation"] = cancellation(args, edits, phases)
        report.update(materialize(args, edits, phases, prefix="retry-" if args.cancel_case else ""))
        assert edits.descriptor() == origin_descriptor
        assert origin_counts == edits.store.db.execute(
            "SELECT (SELECT count(*) FROM versions),count(*) FROM patches").fetchone()
        phases.run("retain-closed-origin-history-inode", lambda: close_store(
            edits.store, args.output / "before.sqlite"), diagnostic=True)
        assert file_revision(args.source) == source_revision
        if failed is not None:
            assert isinstance(failed.exception(), __import__("csv_workbench.core", fromlist=["CancelledError"]).CancelledError)
            report["cancellation"]["complete_successful_retry_included_in_resources"] = True
        report.update({"stages": phases.stages, "worker_pipeline_seconds": perf_counter() - phases.started,
                       "worker_lifetime_hwm_rss_bytes": rss_bytes(), "source_stat_revision_unchanged": True,
                       "caller_history_unmodified": True,
                       "resource_scope": "fresh non-Qt worker: prior history, full private clone, materialized preview, publication/Undo/Redo snapshots, optional whole Save, and cancellation/full retry"})
        (args.output / "operation.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
        print(json.dumps(report, ensure_ascii=False), flush=True)
    finally:
        edits.store._finalizer()


def connect_readonly(path):
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    connection.execute("PRAGMA cache_size=-8192")
    connection.execute("PRAGMA mmap_size=0")
    connection.execute("PRAGMA temp_store=FILE")
    return connection


def verify_worker(args):
    """Read actual SQLite artifacts without importing the application backend."""
    started = perf_counter()
    report = json.loads((args.output / "operation.json").read_text())
    snapshots, plan = report["snapshots"], report["plan"]
    assert snapshots["before"] == snapshots["undo"] and snapshots["after"] == snapshots["redo"]
    expected_before = expected_origin_history(args.rows, args.profile, args.history_patches)
    before_count = compare_streams(independent_history(args.output / "before.sqlite", snapshots["before"]),
                                   expected_before, "complete actual before/Undo active history")
    assert before_count == snapshots["before"]["count"]
    source_headers = headers(args.profile)
    with closing(connect_readonly(args.output / "before.sqlite")) as before, \
            closing(connect_readonly(args.output / "after.sqlite")) as after:
        versions_before = list(before.execute("SELECT id,count,columns,structural FROM versions ORDER BY id"))
        versions_after = list(after.execute("SELECT id,count,columns,structural FROM versions ORDER BY id"))
        assert versions_after[:-1] == versions_before and len(versions_after) == len(versions_before) + 1
        generation = versions_after[-1][0]
        assert snapshots["after"]["versions"] == snapshots["before"]["versions"] + [generation]
        preserved = compare_streams(
            after.execute("SELECT version,rid,col,val,missing FROM patches WHERE version<>? ORDER BY version,rid,col", (generation,)),
            before.execute("SELECT version,rid,col,val,missing FROM patches ORDER BY version,rid,col"),
            "all preserved physical history, including overwritten patches")
        schema = snapshots["after"]["schema"]
        assert tuple(schema["base_headers"]) == source_headers
        assert schema["columns"][:len(source_headers)] == [
            {"id": index, "name": name, "source_index": index, "default": None}
            for index, name in enumerate(source_headers)
        ], "A preserved source column changed its stable identity or source binding"
        assert [col["name"] for col in schema["columns"]] == [*source_headers, *RECIPES[args.case]["names"]]
        added_columns = schema["columns"][len(source_headers):]
        assert all(column["source_index"] is None and column["default"] is None for column in added_columns)
        assert len({column["id"] for column in schema["columns"]}) == len(schema["columns"])
        column_ids = [column["id"] for column in added_columns]
        actual = after.execute("SELECT rid,col,val,missing FROM patches WHERE version=? ORDER BY rid,col", (generation,))
        rows = cells = nulls = patches = matching_refresh_rows = 0
        expected_preview = []
        refresh_heap = []
        for rid, row in effective_inputs(args.rows, args.profile):
            rows += 1
            values = generated(row, args.case)
            cells += len(values)
            nulls += values.count(None)
            if args.refresh_case and row[4] is not None and "keep" in row[4].lower():
                matching_refresh_rows += 1
                item = (int(row[0]), rid, (rid, row[0], row[4], *values))
                if len(refresh_heap) < 600:
                    heapq.heappush(refresh_heap, item)
                else:
                    heapq.heappushpop(refresh_heap, item)
            for column, value in zip(column_ids, values, strict=True):
                if value is None:
                    continue
                item = next(actual, _END)
                assert item == (rid, column, value, 0), ("derived patch", rows, item, (rid, column, value))
                patches += 1
            if len(expected_preview) < 100:
                inputs = (row[3],) if args.case == "split" else (row[4], row[3]) if args.case == "combine" else (row[0],)
                expected_preview.append({"row": rows, "rid": rid, "inputs": [preview_value(value) for value in inputs],
                                         "outputs": [preview_value(value) for value in values], "error": None})
        assert next(actual, _END) is _END, "Unexpected trailing generated patch"
        assert rows == args.rows == plan["scanned_rows"] == report["actual_consumed_source_rows"]
        assert cells == plan["cells"] and nulls == plan["nulls"] and plan["errors"] == 0
        assert expected_preview == plan["preview"], "Bounded preview differs from whole-result oracle"
        assert snapshots["after"]["count"] == snapshots["before"]["count"] + patches
        assert versions_after[-1][1] == snapshots["after"]["count"]
        assert report["physical_history"]["before"][1] == preserved
        assert report["physical_history"]["after"][1] == preserved + patches
    if args.refresh_case:
        refreshed = report["post_apply_first_page_refresh"]
        actual_headers, actual_rows, has_more = refreshed["first_page"]
        assert actual_headers[1:] == ["id", "bucket", *RECIPES[args.case]["names"]]
        expected_page = [list(item[2]) for item in sorted(refresh_heap, reverse=True)]
        assert actual_rows == expected_page, ("independent complete-ranked first page", actual_rows[:2], expected_page[:2])
        assert has_more == (matching_refresh_rows > 600)
    saved_rows = 0
    if report["saved_entire_document"]:
        def expected_save():
            for rid, row in effective_inputs(args.rows, args.profile):
                if rid < history_size(args.rows, args.history_patches):
                    row = (*row[:1], f"history-rewrite-Ω-{rid}" if rid < min(1024, history_size(args.rows, args.history_patches))
                           else f"history-ρ-{rid}", *row[2:])
                yield (*row, *generated(row, args.case))
        with closing(independent_csv_rows(args.output / "saved.csv")) as saved:
            assert next(saved) == (*source_headers, *RECIPES[args.case]["names"])
            saved_rows = compare_streams(saved, expected_save(), "whole saved CSV source-order NULL/empty/Unicode")
        assert saved_rows == args.rows
    print(json.dumps({"verified_effective_document_rows": rows, "verified_new_derived_cells_including_NULL_defaults": cells,
                      "verified_actual_new_generation_patches": patches, "verified_null_output_cells": nulls,
                      "verified_preserved_physical_history_entries": preserved, "verified_before_active_history_entries": before_count,
                      "verified_whole_saved_document_rows": saved_rows,
                      "verified_post_apply_first_page_rows": len(refresh_heap),
                      "independent_first_page_full_scan_membership_and_integer_order_verified": bool(args.refresh_case),
                      "full_materialized_SQLite_result_independent_oracle": True,
                      "full_before_history_and_preserved_generations_verified": True,
                      "snapshot_Undo_Redo_descriptors_and_candidate_values_verified": True,
                      "preview_exact_NULL_empty_Unicode_values_verified": True,
                      "verification_seconds_excluded_from_operation_metrics": perf_counter() - started,
                      "verifier_lifetime_hwm_rss_bytes_excluded_from_operation_metrics": rss_bytes(),
                      "oracle": "independent deterministic source formula, sparse overlay, exact integer arithmetic for id/8+7; every actual new physical patch plus NULL schema defaults and every preserved historical patch; independent quote-aware complete Save when reported"}), flush=True)


def freeze_code(repository):
    script = Path(__file__).resolve()
    # The operation/verifier never imports Qt or application startup. Freeze
    # all remaining source modules, conservatively including unused backend
    # helpers; desktop UI development may continue independently.
    backend = [path for path in (repository / "src/csv_workbench").rglob("*.py")
               if path.name not in ("ui.py", "main.py") and not path.name.endswith("_ui.py")]
    paths = [script, *(script.with_name(name) for name in SUPPORT_FILES), *sorted(backend)]
    return {str(path.relative_to(repository)): file_hash(path) for path in paths}


def load_fixtures(args, root):
    fixtures = []
    for count in args.sizes:
        assert count >= 10_000 and count % 2 == 0, "Use even fixtures >=10,000 rows"
        for profile in args.profiles:
            source = fixture_path(args.fixture_root, count, profile)
            if not source.is_file() or not source.with_suffix(".json").is_file():
                if count > 10_000:
                    raise ValueError(f"Large immutable fixture must exist: {source}")
                generated_fixtures = generate(root / "fixtures", count)
                source = Path(next(item["source"] for item in generated_fixtures if item["profile"] == profile))
            metadata = json.loads(source.with_suffix(".json").read_text())
            assert metadata["rows"] == count and metadata["profile"] == profile
            assert metadata["bytes"] == source.stat().st_size
            fixtures.append({**metadata, "source": str(source.resolve()),
                             "manifest_path": str(source.with_suffix(".json").resolve()),
                             "manifest_sha256_before": file_hash(source.with_suffix(".json"))})
    if not args.skip_width and not args.cancel_only and not args.refresh_only:
        source = root / "columns4096-32.csv"
        assert not source.exists(), f"Refusing to overwrite fixture: {source}"
        with source.open("wb") as stream:
            stream.write(csv_line(headers("columns4096")))
            for rid in range(32):
                stream.write(csv_line(original(rid, 32, "columns4096")))
        fixtures.append({"rows": 32, "profile": "columns4096", "source": str(source),
                         "bytes": source.stat().st_size, "sha256": file_hash(source), "columns": 4096})
    return fixtures


def measure(args, root, fixture, operation, *, cancel=False, refresh=False):
    temporary = Path(mkdtemp(prefix=f"{fixture['rows']}-{fixture['profile']}-{operation}-{'cancel-' if cancel else ''}{'refresh-' if refresh else ''}", dir=root))
    output = temporary / "retained"
    common = [sys.executable, str(Path(__file__).resolve()), "--rows", str(fixture["rows"]),
              "--profile", fixture["profile"], "--case", operation, "--source", fixture["source"],
              "--output", str(output), "--history-patches", str(args.history_patches)]
    if cancel:
        common.append("--cancel-case")
    if args.save_large:
        common.append("--save-large")
    if refresh:
        common.append("--refresh-case")
    try:
        operation_report, resources = run_child([*common, "--worker", "operation"], temporary, sample=True)
        verification, _ = run_child([*common, "--worker", "verify"], temporary, sample=False)
        result = {"rows": fixture["rows"], "profile": fixture["profile"], "operation": operation,
                  "cancel_case": cancel, "post_apply_refresh_case": refresh,
                  **operation_report, **resources, **verification}
        # The imported generic sampler's raw logical/allocated totals apply;
        # its transform-specific adjusted proxy is inapplicable here.
        result.pop("disk_adjustment", None)
        for key in list(result):
            if "diagnostic_adjusted" in key or "excluded_diagnostic" in key:
                result.pop(key)
        for phase in result["sampled_resources_by_observed_phase"].values():
            for key in list(phase):
                if "diagnostic_adjusted" in key or "excluded_diagnostic" in key:
                    phase.pop(key)
        result["disk_interpretation"] = "raw visible inode-deduplicated logical and allocated temporary files; before/after SQLite hard links, WAL, caches, optional Save and harness logs included; immutable sources excluded"
        if args.keep_artifacts:
            result["retained_case_artifacts"] = str(temporary)
        else:
            shutil.rmtree(temporary)
            assert not temporary.exists()
            result["owned_case_artifacts_removed_after_full_verification"] = True
        return result
    except BaseException:
        print(f"Failed case artifacts retained: {temporary}", file=sys.stderr, flush=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("build/derive"))
    parser.add_argument("--fixture-root", type=Path, default=Path("build/typed-sort"))
    parser.add_argument("--sizes", nargs="+", type=int, default=[5_000_000, 20_000_000])
    parser.add_argument("--profiles", nargs="+", choices=("narrow", "wide"), default=("narrow", "wide"))
    parser.add_argument("--cases", nargs="+", choices=tuple(RECIPES), default=tuple(RECIPES))
    parser.add_argument("--cancel", action="store_true", help="add observed-active cancellation and complete retry for each regular case")
    parser.add_argument("--refresh", action="store_true", help="add calculate+actual filtered/sorted/projected first-page refresh on the largest size for each profile")
    only = parser.add_mutually_exclusive_group()
    only.add_argument("--cancel-only", action="store_true", help="only observed-active cancellation/full-retry cases, no ordinary/width/refresh cases")
    only.add_argument("--refresh-only", action="store_true", help="only calculate+actual first-page refresh cases on the largest size")
    parser.add_argument("--skip-width", action="store_true")
    parser.add_argument("--history-patches", type=int, default=100_000)
    parser.add_argument("--keep-artifacts", action="store_true")
    parser.add_argument("--save-large", action="store_true", help="also whole Save on large cases, requiring extra disk")
    parser.add_argument("--worker", choices=("operation", "verify"))
    parser.add_argument("--rows", type=int)
    parser.add_argument("--profile", choices=("narrow", "wide", "columns4096"))
    parser.add_argument("--case", choices=tuple(RECIPES))
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--cancel-case", action="store_true")
    parser.add_argument("--refresh-case", action="store_true")
    args = parser.parse_args()
    assert 0 < args.history_patches <= 10_000_000
    if args.worker:
        return verify_worker(args) if args.worker == "verify" else operation_worker(args)
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    report_path = root / "results.json"
    assert not report_path.exists(), f"Refusing to overwrite evidence: {report_path}"
    fixtures = load_fixtures(args, root)
    for fixture in fixtures:
        actual = file_hash(Path(fixture["source"]))
        assert actual == fixture["sha256"], f"Immutable source checksum mismatch: {fixture['source']}"
        fixture["full_source_sha256_before"] = actual
    repository = Path(__file__).resolve().parents[1]
    frozen = freeze_code(repository)
    import duckdb
    import polars

    # Derived SQLite stores are output-sized. This allowance is conservative for
    # this recipe matrix; free space is rechecked before every sequential case.
    required = max(fixture["rows"] for fixture in fixtures) * 360 + 2**30
    free = shutil.disk_usage(root).free
    assert free >= required, f"Insufficient scratch: {free} bytes free, {required} required"
    report = {"started_utc": datetime.now(UTC).isoformat(), "command": sys.argv,
              "platform": platform.platform(), "python": sys.version, "duckdb": duckdb.__version__, "polars": polars.__version__,
              "fixtures": fixtures, "recipes": RECIPES, "history_requested_initial_patches": args.history_patches,
              "provenance": {"git_head": subprocess.run(["git", "rev-parse", "HEAD"], cwd=repository,
                     check=True, capture_output=True, text=True).stdout.strip(),
                     "git_head_scope": "checkout base; frozen file hashes identify uncommitted implementation",
                     "code_scope": "all Python backend modules except ui.py, main.py and *_ui.py; all harness/transitively imported benchmark support; Qt/startup not imported by workers",
                     "code_sha256_before": frozen},
              "disk_preflight": {"free_bytes": free, "required_bytes": required,
                                  "method": "360 bytes per largest effective row plus 1 GiB for these bounded derived recipes; output estimate, not memory/disk ceiling"},
              "method": "sequential fresh operation workers; separate independent full verifiers excluded from operation metrics; 20ms requested process-tree RSS/visible temp sampling plus worker lifetime HWM",
              "phase_rule": "nested stages included in named parent; no summing twice; failed operation and complete retry remain in cancellation totals",
              "source_scope": "whole effective document, including sparse edits and inserted row, excluding deleted row; active view filter/sort/hidden-column metadata does not restrict derivation",
              "cache_conditions": "full immutable source hashing before matrix may warm filesystem cache; no cold-cache claim",
              "limitations": ["wide 5/20M fixture has six columns with a 256-byte payload; separate 4,096-column fixture has only 32 source rows",
                              "output materialization and clone/history size grow with row/output population; bounded buffering does not imply constant disk",
                              "prior history has explicitly reported actual physical patches; it is not millions of prior edits by default",
                              "large verification streams actual complete derived SQLite patches, schema NULL defaults and preserved history; full CSV Save is verified only where reported",
                              "Undo/Redo measures actual batch snapshot switches/remapping without Qt refresh or GUI interaction",
                              "separate explicitly labelled post-apply refresh cases measure backend prepare_editable_result and first 600 rows; they exclude Qt rendering/event dispatch",
                              "sampled process-tree RSS counts shared pages per process; missed brief peaks/open-unlinked files and actual maximum sampling gaps are reported",
                              "worker ru_maxrss is a lifetime high water mark and cannot isolate a phase's allocation peak",
                              "phase file/RSS/disk reads are not atomic; short phases may have no samples",
                              "cancellation occurs during unpaused observed Python-row/SQLite materialization, not native engine query/COPY",
                              "one logical CSV record and individual field/expression limits still contribute to transient memory"],
              "results": []}
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    for fixture in (() if args.refresh_only else fixtures):
        for operation in args.cases:
            cancellation_modes = ((True,) if args.cancel_only else (False, True)
                                  if args.cancel and fixture["rows"] >= 10_000 else (False,))
            for cancel in cancellation_modes:
                assert freeze_code(repository) == frozen, "Runtime/harness changed before case; freeze and restart evidence"
                assert shutil.disk_usage(root).free >= required
                result = measure(args, root, fixture, operation, cancel=cancel)
                assert freeze_code(repository) == frozen, "Runtime/harness changed during case"
                report["results"].append(result)
                report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
                print(json.dumps({"rows": fixture["rows"], "profile": fixture["profile"], "operation": operation,
                                  "cancel": cancel, "seconds": result["worker_pipeline_seconds"]}), flush=True)
    if args.refresh or args.refresh_only:
        for fixture in (item for item in fixtures if item["rows"] == max(args.sizes)):
            assert freeze_code(repository) == frozen, "Runtime/harness changed before refresh case"
            assert shutil.disk_usage(root).free >= required
            result = measure(args, root, fixture, "calculate", refresh=True)
            assert freeze_code(repository) == frozen, "Runtime/harness changed during refresh case"
            report["results"].append(result)
            report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
            print(json.dumps({"rows": fixture["rows"], "profile": fixture["profile"], "operation": "calculate",
                              "refresh": True, "seconds": result["worker_pipeline_seconds"]}), flush=True)
    for fixture in fixtures:
        fixture["full_source_sha256_after"] = file_hash(Path(fixture["source"]))
        assert fixture["full_source_sha256_after"] == fixture["full_source_sha256_before"]
        if "manifest_path" in fixture:
            fixture["manifest_sha256_after"] = file_hash(Path(fixture["manifest_path"]))
            assert fixture["manifest_sha256_after"] == fixture["manifest_sha256_before"]
    report["provenance"]["code_sha256_after"] = freeze_code(repository)
    report["provenance"]["code_unchanged_during_run"] = report["provenance"]["code_sha256_after"] == frozen
    report["all_full_source_and_manifest_sha256_unchanged"] = True
    report["finished_utc"] = datetime.now(UTC).isoformat()
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    assert report["provenance"]["code_unchanged_during_run"]


if __name__ == "__main__":
    main()

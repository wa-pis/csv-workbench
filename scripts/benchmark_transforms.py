"""Instrumented complete-view transforms in fresh non-Qt workers.

PYTHONPATH=src .venv/bin/python scripts/benchmark_transforms.py --cancel

Default: eight ordinary plus four cooperative cancellation cases, immutable
5/20M-row typed-sort fixtures, full independent verification in another process.
Every successful case previews, prepares one actual DiskBatch, switches Undo/Redo
and saves the entire document under a filter. Target logging, artifact retention
and history backup are measured diagnostic overhead, not pure GUI latency.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from tempfile import mkdtemp
from time import perf_counter, sleep

from benchmark_paste import (
    EXISTING_NEW,
    NEW_ROW,
    actual_prepared_rows,
    headers,
    initial_patches,
    original_row,
    selected_ids,
    storage_info,
    view_count,
)
from benchmark_search import TreeSampler, independent_history
from benchmark_typed_sort import file_hash, fixture_path, generate, rss_bytes

CASES = {
    "narrow-upper-bucket": {"profile": "narrow", "operation": "upper", "columns": ("bucket",),
                            "literal": "", "range": False},
    "narrow-null-to-empty": {"profile": "narrow", "operation": "null-to-empty", "columns": ("number", "date"),
                             "literal": "", "range": False},
    "wide-literal-suffix": {"profile": "wide", "operation": "add-suffix", "columns": ("payload",),
                            "literal": '\tΩ,\n"suffix', "range": False},
    "wide-range-strip": {"profile": "wide", "operation": "strip", "columns": ("payload", "bucket"),
                         "literal": "", "range": True},
}
CANCELLATIONS = {"cancel-target-scan": "wide-literal-suffix", "cancel-history-apply": "narrow-upper-bucket"}
SUPPORT_FILES = ("benchmark_typed_sort.py", "benchmark_search.py", "benchmark_paste.py")
RETAINED_OWNED_NAMES = tuple(prefix + name for prefix in ("", "cancel-")
                             for name in ("view.parquet", "view.sqlite", "plan-changes.jsonl"))
DIAGNOSTIC_NAMES = ("targets.jsonl", "cancel-targets.jsonl", "origin-history.sqlite", "before-history.sqlite", "after-history.sqlite", "operation.json")
_QUOTED_FIELD = re.compile(r'"((?:[^"]|"")*)"')
_END = object()


def overlay(count, wide):
    values = initial_patches(count, wide)
    values.update({(1200, 4): " keep Straße İΣ ", (1202, 4): "keep straße ςσ",
                   (1204, 4): "\u2003keep École\u00a0", (1206, 4): "keep e\u0301",
                   (1208, 2): None, (1210, 2): "", (1212, 2): "NULL",
                   (1214, 3): None, (1216, 3): "", (1218, 3): "NULL"})
    if wide:
        values.update({(1200, 5): None, (1202, 5): "", (1204, 5): '\u2003' + 'ёж,"\n' * 300 + '\u00a0',
                       (1206, 5): "\t  payload Ω \r\n", (1208, 5): "NULL"})
    return values


def make_selection(case):
    from csv_workbench.core import Selection

    visible = ("bucket", "date", "number", "id", "integer")
    if case["profile"] == "wide":
        visible = ("payload", *visible)
    return Selection(filters=(("bucket", "keep"),), sort_column="id", descending=True,
                     sort_types=(("id", "integer"),), visible_columns=visible, column_order=visible)


def bounds(case, count):
    total = view_count(count)
    return (197, total - 198) if case["range"] else (0, total - 1)


def make_span(case, count):
    from csv_workbench.selection_range import VirtualRange

    return VirtualRange(*bounds(case, count), case["columns"]) if case["range"] else None


def oracle_transform(value, case):
    operation = case["operation"]
    if operation == "null-to-empty":
        return "" if value is None else value
    if value is None:
        return None
    if operation == "upper":
        return value.upper()
    if operation == "strip":
        return value.strip()
    if operation == "add-suffix":
        return value + case["literal"]
    raise AssertionError(f"Missing independent oracle for {operation}")


def expected_targets(case, count, values):
    top, bottom = bounds(case, count)
    for position, identity in enumerate(selected_ids(count, values)):
        if position > bottom:
            break
        if position >= top:
            yield position, identity


def row_is_original_target(identity, case, count, values, row):
    if (identity, -1) in values or row[4] is None or "keep" not in row[4].lower():
        return False
    if not case["range"]:
        return True
    greater = (count - 1) // 2 - identity // 2
    for changed_id in {rid for rid, col in values if col in (-1, 4) and rid < NEW_ROW}:
        if changed_id <= identity:
            continue
        raw_member = changed_id % 2 == 0
        bucket = values.get((changed_id, 4), "keep" if raw_member else "drop")
        actual_member = ((changed_id, -1) not in values and bucket is not None and "keep" in bucket.lower())
        greater += int(actual_member) - int(raw_member)
    greater = greater + 1 if identity < NEW_ROW else 0
    top, bottom = bounds(case, count)
    return top <= greater <= bottom


def expected_changes(case, count, values):
    physical = [headers(case["profile"] == "wide").index(name) for name in case["columns"]]
    for position, identity in expected_targets(case, count, values):
        raw = original_row(identity, count, case["profile"] == "wide", values)
        for name, column in zip(case["columns"], physical, strict=True):
            old, new = raw[column], oracle_transform(raw[column], case)
            if old != new:
                yield position, identity, column, name, old, new


def expected_active_history(case, count, values, *, after):
    """Group only the constant-size initial overlay, never the population."""
    if not after:
        yield from sorted((rid, col, value) for (rid, col), value in values.items())
        return
    grouped = {}
    for (rid, col), value in values.items():
        grouped.setdefault(rid, {})[col] = value
    physical = tuple(headers(case["profile"] == "wide").index(name) for name in case["columns"])
    for source_position in range(count + 1):
        identity = EXISTING_NEW if source_position == count else source_position
        row = original_row(identity, count, case["profile"] == "wide", values)
        active = grouped.get(identity, {}).copy()
        if row_is_original_target(identity, case, count, values, row):
            for col in physical:
                new = oracle_transform(row[col], case)
                if new != row[col]:
                    active[col] = new
        for col, value in sorted(active.items()):
            yield identity, col, value


def expected_saved_rows(case, count, values):
    physical = tuple(headers(case["profile"] == "wide").index(name) for name in case["columns"])
    for source_position in range(count + 1):
        identity = EXISTING_NEW if source_position == count else source_position
        if (identity, -1) in values:
            continue
        row = original_row(identity, count, case["profile"] == "wide", values)
        if row_is_original_target(identity, case, count, values, row):
            row = tuple(oracle_transform(value, case) if col in physical else value
                        for col, value in enumerate(row))
        yield row


def independent_csv_rows(path):
    """Quote-aware reader preserving quoted-empty versus bare NULL.

    Quote parity finds complete records across CR/LF/CRLF and escaped quotes.
    A field scanner accepts doubled quotes only inside quoted fields. It retains
    one logical record, independent of application and engine CSV parsers.
    """
    pending, quoted = [], False
    with path.open(encoding="utf-8", newline="") as source:
        for line in source:
            pending.append(line)
            quoted ^= bool(line.count('"') % 2)
            if quoted:
                continue
            record = "".join(pending)
            pending.clear()
            if record.endswith("\r\n"):
                record = record[:-2]
            elif record.endswith(("\r", "\n")):
                record = record[:-1]
            fields, position = [], 0
            while True:
                if position < len(record) and record[position] == '"':
                    match = _QUOTED_FIELD.match(record, position)
                    assert match is not None, "Malformed quoted saved CSV field"
                    fields.append(match.group(1).replace('""', '"'))
                    position = match.end()
                else:
                    end = record.find(",", position)
                    end = len(record) if end < 0 else end
                    text = record[position:end]
                    assert not any(char in text for char in ('"', "\r", "\n")), "Malformed bare CSV field"
                    fields.append(text if text else None)
                    position = end
                if position == len(record):
                    break
                assert record[position] == ",", "Unexpected text after quoted CSV field"
                position += 1
            yield tuple(fields)
    assert not pending and not quoted, "Incomplete saved CSV logical record"


def json_lines(path):
    with path.open(encoding="utf-8") as source:
        for line in source:
            yield json.loads(line)


def compare_streams(actual, expected, label):
    count = 0
    with closing(iter(actual)) as actual_rows, closing(iter(expected)) as expected_rows:
        while True:
            left, right = next(actual_rows, _END), next(expected_rows, _END)
            if left is _END or right is _END:
                assert left is right, (label, "missing or extra row", count)
                return count
            assert left == right, (label, count, str(left)[:250], str(right)[:250])
            count += 1


class Phases:
    def __init__(self, output):
        self.output, self.stages, self.stack = output, [], []
        self.started = perf_counter()
        self._mark()

    def _mark(self):
        destination = self.output.parent / "phase.json"
        temporary = destination.with_suffix(".new")
        temporary.write_text(json.dumps({"phase": self.stack[-1] if self.stack else "between-phases",
                                         "stack": self.stack, "worker_elapsed_seconds": perf_counter() - self.started}))
        temporary.replace(destination)

    @contextmanager
    def scope(self, name, *, diagnostic=False):
        parent = self.stack[-1] if self.stack else None
        self.stack.append(name)
        self._mark()
        start, outcome = perf_counter(), "completed"
        try:
            yield
        except BaseException:
            outcome = "raised"
            raise
        finally:
            self.stages.append({"phase": name, "seconds": perf_counter() - start,
                                "included_in": parent, "outcome": outcome, "diagnostic": diagnostic,
                                "worker_lifetime_hwm_rss_bytes": rss_bytes()})
            self.stack.pop()
            self._mark()

    def run(self, name, action, *, diagnostic=False):
        with self.scope(name, diagnostic=diagnostic):
            return action()


def retain_main(path, destination):
    """Link a closed owned artifact, never an incomplete live-WAL main file."""
    path = Path(path)
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(str(path) + suffix)
        assert not sidecar.exists() or sidecar.stat().st_size == 0, f"Live artifact sidecar: {sidecar}"
    if destination.exists():
        destination.unlink()
    os.link(path, destination)


class ObservedTargets:
    """Observe production readers; never supply target identities to the app."""
    def __init__(self, args, phases, *, prefix="", cancel_after=None, proof=None):
        self.args, self.phases, self.prefix = args, phases, prefix
        self.cancel_after, self.proof = cancel_after, proof
        self.storage, self.owned_roots, self.native = {}, [], []
        self.target_count, self.prepare_started = 0, None

    def __enter__(self):
        from csv_workbench import transforms, wide

        self.module, self.wide = transforms, wide
        self.original_prepare = transforms.prepare_editable_result
        self.original_rows = transforms._selected_rows
        self.original_wide = wide.prepare_wide_result

        def prepare(*values, **options):
            self.prepare_started = perf_counter()
            try:
                result = self.phases.run(self.prefix + "prepare-owned-complete-current-view",
                                         lambda: self.original_prepare(*values, **options))
            finally:
                self.prepare_started = None
            self.owned_roots.append(Path(result.scratch.name))
            self.storage.update(storage_info(result))
            self.phases.run(self.prefix + "retain-prepared-main-inode",
                            lambda: retain_main(result.path, self.args.output / (self.prefix + self.storage["filename"])),
                            diagnostic=True)
            return result

        def native(*values, **options):
            entered = perf_counter()
            result = self.original_wide(*values, **options)
            self.native.append({"elapsed_before_native_entry_seconds": entered - self.prepare_started if self.prepare_started else None,
                                "native_wide_materialization_seconds": perf_counter() - entered,
                                "interpretation": "pre-entry elapsed includes setup and any failed DuckDB attempt; not an isolated failed-engine timer"})
            return result

        def rows(result, visible, span, cancel):
            with (self.args.output / (self.prefix + "targets.jsonl")).open("w", encoding="utf-8") as output, \
                    closing(self.original_rows(result, visible, span, cancel)) as actual, \
                    self.phases.scope(self.prefix + "scan-transform-and-log-actual-targets"):
                for position, item in enumerate(actual, span.top):
                    output.write(json.dumps([position, item[0]], separators=(",", ":")) + "\n")
                    self.target_count += 1
                    yield item
                    if self.cancel_after is not None and self.target_count == self.cancel_after:
                        self.proof.update({"phase": "target scan after actual transformed rows",
                                           "actual_consumed_target_rows": self.target_count,
                                           "cancel_started": perf_counter()})
                        cancel.cancel()

        transforms.prepare_editable_result, transforms._selected_rows = prepare, rows
        wide.prepare_wide_result = native
        return self

    def __exit__(self, *_):
        self.module.prepare_editable_result, self.module._selected_rows = self.original_prepare, self.original_rows
        self.wide.prepare_wide_result = self.original_wide


def preview(args, case, edits, token):
    from csv_workbench.transforms import TransformSpec, preview_transform

    return preview_transform(args.source, make_selection(case), edits, case["columns"],
                             TransformSpec(case["operation"], case["literal"]),
                             span=make_span(case, args.rows), cancel=token)


def plan_info(plan):
    return {"cells": plan.cells, "scanned_rows": plan.scanned_rows, "scanned_cells": plan.scanned_cells,
            "columns": list(plan.columns), "spec": asdict(plan.spec), "preview": [asdict(item) for item in plan.preview]}


def retain_plan(args, plan, phases, *, prefix=""):
    phases.run(prefix + "retain-closed-disk-plan-inode",
               lambda: retain_main(Path(plan.scratch.name) / "changes.jsonl",
                                   args.output / (prefix + "plan-changes.jsonl")), diagnostic=True)


def complete_operation(args, case, edits, phases, *, prefix=""):
    from csv_workbench.core import Cancellation, file_revision, save_csv
    from csv_workbench.edits import DiskBatch

    token, plan, batch = Cancellation(), None, None
    source_revision = file_revision(args.source)
    origin_counts = edits.store.db.execute(
        "SELECT (SELECT count(*) FROM versions),count(*) FROM patches").fetchone()
    try:
        with ObservedTargets(args, phases) as observed:
            plan = phases.run(prefix + "preview-complete-original-targets", lambda: preview(args, case, edits, token))
        assert plan.before == edits
        retain_plan(args, plan, phases)
        before_plan = plan_info(plan)
        snapshots = {"before": edits.descriptor()}
        batch = phases.run(prefix + "prepare-one-sqlite-DiskBatch", lambda: plan.prepare(edits, cancel=token))
        assert isinstance(batch, DiskBatch) and len(batch) == plan.cells
        if hasattr(batch, "matches_before"):
            assert batch.matches_before(edits)
            remapped = phases.run(prefix + "remap-origin-history-wrapper", lambda: batch.remap(edits))
            assert remapped.descriptor() == edits.descriptor() and remapped.store is batch.before.store
        current = phases.run(prefix + "publish-batch-after-snapshot", batch.after.copy)
        snapshots["after"] = current.descriptor()
        current = phases.run(prefix + "undo-actual-batch", batch.before.copy)
        snapshots["undo"] = current.descriptor()
        current = phases.run(prefix + "redo-actual-batch", batch.after.copy)
        snapshots["redo"] = current.descriptor()
        assert snapshots["before"] == snapshots["undo"] and snapshots["after"] == snapshots["redo"]
        assert batch.before.descriptor() == edits.descriptor() == snapshots["before"]
        if hasattr(batch, "accept"):
            phases.run(prefix + "accept-published-clone", batch.accept)
        # Accepted GUI publication disposes its plan; verifier links remain and
        # have their own explicit retained-only disk adjustment.
        phases.run(prefix + "close-applied-plan", plan.close)
        phases.run(prefix + "save-whole-document-under-active-filter", lambda: save_csv(
            args.source, args.output / "saved.csv", current, source_revision, cancel=token))
        for label, snapshot in (("origin", edits), ("before", batch.before), ("after", batch.after)):
            phases.run(prefix + "backup-actual-" + label + "-DiskEdits-history",
                       lambda label=label, snapshot=snapshot: snapshot.store.backup(args.output / (label + "-history.sqlite")),
                       diagnostic=True)
        assert file_revision(args.source) == source_revision
        assert all(not path.exists() for path in observed.owned_roots)
        assert not Path(plan.scratch.name).exists()
        assert dict(edits.items()) == overlay(args.rows, case["profile"] == "wide")
        assert edits.store.db.execute(
            "SELECT (SELECT count(*) FROM versions),count(*) FROM patches").fetchone() == origin_counts
        return {"plan": before_plan, "snapshots": snapshots, "history_batches": 1,
                "caller_physical_generation_and_patch_counts_unchanged": True,
                "history_store_relationship": "same" if batch.before.store is batch.after.store else "different",
                "origin_store_is_batch_store": edits.store is batch.before.store,
                "prepared_storage": observed.storage, "native_wide_preparation": observed.native,
                "observed_target_count": observed.target_count, "source_stat_revision_unchanged": True,
                "owned_preparation_and_plan_cleanup_verified": True,
                "retained_preparation_method": "same-inode link before owned result cleanup; no nonempty SQLite sidecars",
                "retained_plan_method": "same-inode link of actual closed changes.jsonl",
                "history_retention_method": "SQLite online backups of actual before/after stores with closed destinations"}
    finally:
        if plan is not None:
            plan.close()
        # A standalone owned batch may require disposal at worker shutdown. Do
        # not do this before Save/backup has finished reading its snapshots.
        if batch is not None and hasattr(batch, "close"):
            batch.close()
        if batch is not None and batch.after.store is not edits.store:
            batch.after.store._finalizer()


@contextmanager
def cancel_actual_history_insert(edits, token, proof):
    """Observe the real writer, including a possible fresh staging store."""
    from csv_workbench.edits import DiskEdits, EditStore

    original_updated, original_connection = DiskEdits.updated, EditStore.connection
    writers = []

    @contextmanager
    def connection(store, cancel=None):
        with original_connection(store, cancel) as db:
            writers.append((store, db))
            try:
                yield db
            finally:
                writers.pop()

    def updated(current, changes, *, cancel):
        baseline = current.store.db.execute("SELECT count(*) FROM patches").fetchone()[0]
        def observed():
            with closing(iter(changes)) as source:
                for index, item in enumerate(source, 1):
                    yield item
                    if index == 2048:
                        writer = next(db for store, db in reversed(writers) if store is current.store)
                        actual = writer.execute("SELECT count(*) FROM patches").fetchone()[0] - baseline
                        assert actual == 2048, "No actual full SQLite INSERT batch preceded cancellation"
                        proof.update({"phase": "SQLite application after real first 2048-input INSERT batch",
                                      "actual_uncommitted_patch_population_increase": actual,
                                      "actual_consumed_change_inputs": index,
                                      "writer_uses_caller_store": current.store is edits.store,
                                      "cancel_started": perf_counter()})
                        token.cancel()
        return original_updated(current, observed(), cancel=cancel)

    EditStore.connection, DiskEdits.updated = connection, updated
    try:
        yield
    finally:
        DiskEdits.updated, EditStore.connection = original_updated, original_connection


def operation_worker(args):
    from csv_workbench.core import (
        Cancellation,
        CancelledError,
        Selection,
        file_revision,
        read_editable_page,
    )
    from csv_workbench.edits import DiskEdits

    args.output.mkdir()
    phases = Phases(args.output)
    case = CASES[CANCELLATIONS.get(args.case, args.case)]
    values = overlay(args.rows, case["profile"] == "wide")
    edits = phases.run("initialize-disk-edit-overlay", lambda: DiskEdits().updated(values.items(), cancel=Cancellation()))
    report = {"case_definition": CANCELLATIONS.get(args.case, args.case), "forced_wide_for_smoke": bool(args.force_wide)}
    source_before, failed_future, plan = file_revision(args.source), None, None
    try:
        if args.case in CANCELLATIONS:
            baseline = edits.descriptor()
            baseline_counts = edits.store.db.execute("SELECT (SELECT count(*) FROM versions),count(*) FROM patches").fetchone()
            token, proof = Cancellation(), {}
            start = perf_counter()
            with ThreadPoolExecutor(max_workers=1) as pool:
                if args.case == "cancel-target-scan":
                    with ObservedTargets(args, phases, prefix="cancel-", cancel_after=200, proof=proof) as observed, \
                            phases.scope("cancel-preview-real-target-scan"):
                        failed_future = pool.submit(preview, args, case, edits, token)
                        try:
                            unexpected = failed_future.result(timeout=1800)
                        except CancelledError:
                            resolved = perf_counter()
                        else:
                            unexpected.close()
                            raise AssertionError("Cancelled scan returned a plan")
                else:
                    with ObservedTargets(args, phases, prefix="cancel-") as observed:
                        plan = phases.run("cancel-prepare-preview", lambda: preview(args, case, edits, token))
                    retain_plan(args, plan, phases, prefix="cancel-")
                    with cancel_actual_history_insert(edits, token, proof), phases.scope("cancel-real-history-application"):
                        failed_future = pool.submit(plan.prepare, edits, cancel=token)
                        try:
                            failed_future.result(timeout=1800)
                        except CancelledError:
                            resolved = perf_counter()
                        else:
                            raise AssertionError("Cancelled application returned a batch")
                    plan.close()
                    assert not Path(plan.scratch.name).exists()
                    plan = None
            assert proof and "cancel_started" in proof, "No actual work preceded cancellation"
            latency = resolved - proof["cancel_started"]
            assert failed_future.done() and isinstance(failed_future.exception(), CancelledError)
            assert all(not path.exists() for path in observed.owned_roots)
            assert edits.descriptor() == baseline and dict(edits.items()) == values
            assert baseline_counts == edits.store.db.execute("SELECT (SELECT count(*) FROM versions),count(*) FROM patches").fetchone()
            allowed = {args.output, Path(edits.store.scratch.name), args.output.parent / "phase.json",
                       args.output.parent / "worker.stdout", args.output.parent / "worker.stderr"}
            assert not [path for path in args.output.parent.iterdir() if path not in allowed], "Cancelled operation leaked owned scratch"
            assert file_revision(args.source) == source_before

            def navigate():
                _, rows, _ = read_editable_page(args.source, 0, Selection(visible_columns=("id", "bucket")),
                                                edits, cancel=Cancellation(), limit=2)
                assert rows == [(identity, str(identity), values.get((identity, 4), "keep" if identity % 2 == 0 else "drop"))
                                for identity in (0, 1)]
            phases.run("navigation-with-retained-failed-future", navigate)
            cancelled_at = proof.pop("cancel_started")
            report["cancellation"] = {
                "seconds_until_cancel_request": cancelled_at - start,
                "coordinated_boundary_to_future_resolution_seconds": latency,
                "latency_interpretation": "cooperative request at observed real-work boundary; not unpaused native query/COPY cancellation latency",
                "proof": proof, "retained_failed_future_during_cleanup_navigation_and_retry": True,
                "caller_snapshot_unchanged": True, "actual_SQLite_transaction_rollback_verified": True,
                "owned_scratch_cleanup_verified_before_retry": True,
                "source_stat_revision_unchanged_before_retry": True, "navigation_verified": True,
            }
            report.update(complete_operation(args, case, edits, phases, prefix="retry-"))
            assert failed_future.done() and isinstance(failed_future.exception(), CancelledError)
            report["cancellation"]["complete_real_retry_included_in_sampled_resources"] = True
        else:
            report.update(complete_operation(args, case, edits, phases))
        assert file_revision(args.source) == source_before
        report.update({"stages": phases.stages,
                       "instrumented_worker_pipeline_seconds": perf_counter() - phases.started,
                       "worker_peak_process_rss_bytes": rss_bytes(),
                       "resource_scope": "fresh worker including initialization, preparation, target logging, full history clone/backup, Save and cancellation/navigation/full retry"})
        (args.output / "operation.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
        print(json.dumps(report, ensure_ascii=False), flush=True)
    finally:
        if plan is not None:
            plan.close()
        edits.store._finalizer()


def verify_worker(args):
    case = CASES[CANCELLATIONS.get(args.case, args.case)]
    wide, started = case["profile"] == "wide", perf_counter()
    values = overlay(args.rows, wide)
    report = json.loads((args.output / "operation.json").read_text())
    physical = tuple(headers(wide).index(name) for name in case["columns"])

    def expected_prepared():
        for identity in selected_ids(args.rows, values):
            raw = original_row(identity, args.rows, wide, values)
            yield identity, *(raw[index] for index in physical)

    prepared_count = compare_streams(
        actual_prepared_rows(args.output, report["prepared_storage"], case["columns"], view_count(args.rows)),
        expected_prepared(), "complete actual prepared source IDs/order/raw values")
    assert prepared_count == view_count(args.rows)
    target_count = compare_streams(json_lines(args.output / "targets.jsonl"),
                                   (list(item) for item in expected_targets(case, args.rows, values)),
                                   "complete actual consumed target identities/order")
    assert target_count == report["observed_target_count"] == report["plan"]["scanned_rows"]
    assert report["plan"]["scanned_cells"] == target_count * len(case["columns"])
    preview, changed = [], 0
    with closing(json_lines(args.output / "plan-changes.jsonl")) as actual:
        for position, identity, column, name, old, new in expected_changes(case, args.rows, values):
            item = next(actual, _END)
            assert item == [identity, column, new], ("complete actual staged plan", changed, str(item)[:200], identity, column)
            if len(preview) < 100:
                def preview_value(value):
                    length = len(value) if value is not None else 0
                    return {"text": value[:1024] if value is not None else None,
                            "length": length, "truncated": length > 1024}
                preview.append({"row": position + 1, "column": preview_value(name),
                                "before": preview_value(old), "after": preview_value(new)})
            changed += 1
        assert next(actual, _END) is _END, "Unexpected trailing staged plan changes"
    assert changed == report["plan"]["cells"] and preview == report["plan"]["preview"]
    assert report["plan"]["columns"] == list(case["columns"])
    assert report["plan"]["spec"] == {"operation": case["operation"], "literal": case["literal"]}
    snapshots, verified_history = report["snapshots"], {}
    assert snapshots["before"] == snapshots["undo"] and snapshots["after"] == snapshots["redo"]
    for label in ("before", "undo", "after", "redo"):
        store_label = "after" if label in ("after", "redo") else "before"
        verified_history[label] = compare_streams(
            independent_history(args.output / (store_label + "-history.sqlite"), snapshots[label]),
            expected_active_history(case, args.rows, values, after=store_label == "after"),
            "actual complete " + label + " DiskEdits history")
        assert verified_history[label] == snapshots[label]["count"]
    with sqlite3.connect((args.output / "origin-history.sqlite").as_uri() + "?mode=ro", uri=True) as origin, \
            sqlite3.connect((args.output / "after-history.sqlite").as_uri() + "?mode=ro", uri=True) as after:
        for db in (origin, after):
            db.execute("PRAGMA cache_size=-8192")
            db.execute("PRAGMA temp_store=FILE")
            db.execute("PRAGMA mmap_size=0")
        original_versions = list(origin.execute("SELECT id,count,columns,structural FROM versions ORDER BY id"))
        actual_versions = list(after.execute("SELECT id,count,columns,structural FROM versions ORDER BY id"))
        assert actual_versions[:-1] == original_versions, "Clone did not preserve every original generation and metadata"
        assert len(actual_versions) == len(original_versions) + 1
        new_version = actual_versions[-1][0]
        assert snapshots["after"]["versions"] == snapshots["before"]["versions"] + [new_version]
        assert actual_versions[-1][1] == snapshots["after"]["count"]
        preserved = compare_streams(
            after.execute("SELECT version,rid,col,val,missing FROM patches WHERE version<>? ORDER BY version,rid,col", [new_version]),
            origin.execute("SELECT version,rid,col,val,missing FROM patches ORDER BY version,rid,col"),
            "every actual preserved original physical history patch")

        def expected_generation():
            for source_position in range(args.rows + 1):
                identity = EXISTING_NEW if source_position == args.rows else source_position
                raw = original_row(identity, args.rows, wide, values)
                if not row_is_original_target(identity, case, args.rows, values, raw):
                    continue
                for column in sorted(physical):
                    new = oracle_transform(raw[column], case)
                    if raw[column] != new:
                        yield identity, column, new, 0
        generation_count = compare_streams(
            after.execute("SELECT rid,col,val,missing FROM patches WHERE version=? ORDER BY rid,col", [new_version]),
            expected_generation(), "every physical patch of actual new history generation")
        assert generation_count == changed
    with closing(independent_csv_rows(args.output / "saved.csv")) as actual_saved:
        assert next(actual_saved, None) == headers(wide)
        saved_count = compare_streams(actual_saved, expected_saved_rows(case, args.rows, values),
                                      "complete source-order saved CSV with NULL/empty/Unicode parity")
    assert saved_count == args.rows  # One deleted original, one existing inserted row.
    print(json.dumps({
        "verified_actual_prepared_view_rows": prepared_count,
        "verified_complete_actual_target_ids_and_order": target_count,
        "verified_complete_actual_staged_changes": changed,
        "verified_history_snapshot_entries": verified_history,
        "verified_preserved_original_physical_history_entries": preserved,
        "verified_actual_new_generation_patch_entries": generation_count,
        "verified_whole_saved_document_rows": saved_count,
        "full_prepared_original_identity_raw_value_order_verified": True,
        "full_original_target_and_actual_disk_plan_verified": True,
        "full_actual_DiskEdits_generations_undo_redo_verified": True,
        "full_source_order_saved_csv_NULL_empty_Unicode_verified": True,
        "cancellation_retry_full_oracle_verified": args.case in CANCELLATIONS,
        "verification_seconds_excluded_from_operation_metrics": perf_counter() - started,
        "verifier_peak_process_rss_bytes_excluded_from_operation_metrics": rss_bytes(),
        "oracle": "independent deterministic fixture formula and constant-size overlay; every actual prepared ID/raw projected row, observed target, closed staged plan, preserved and new physical SQLite generations, four active history snapshots and independently quote-aware saved CSV rows; no population-sized Python map/list",
    }), flush=True)


def disk_sample(root):
    """Count hard-linked inodes once; separately label the diagnostic proxy."""
    raw_logical = raw_allocated = excluded_logical = excluded_allocated = 0
    inodes = {}
    for parent, _, names in os.walk(root):
        for name in names:
            path = Path(parent) / name
            try:
                info = path.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            key = info.st_dev, info.st_ino
            if path.is_symlink() or key in inodes:
                continue
            inodes[key] = info
            raw_logical += info.st_size
            raw_allocated += info.st_blocks * 512
    excluded, retained = set(), root / "retained"
    candidates = [*((retained / name, True) for name in RETAINED_OWNED_NAMES),
                  *((retained / name, False) for name in DIAGNOSTIC_NAMES),
                  *((root / name, False) for name in ("phase.json", "phase.new", "worker.stdout", "worker.stderr"))]
    for path, owned in candidates:
        try:
            info = path.stat()
        except FileNotFoundError:
            continue
        key = info.st_dev, info.st_ino
        if key not in inodes or key in excluded or (owned and info.st_nlink != 1):
            continue
        excluded.add(key)
        excluded_logical += info.st_size
        excluded_allocated += info.st_blocks * 512
    return {"logical_bytes": raw_logical, "allocated_bytes": raw_allocated,
            "diagnostic_adjusted_logical_proxy_bytes": max(0, raw_logical - excluded_logical),
            "diagnostic_adjusted_allocated_proxy_bytes": max(0, raw_allocated - excluded_allocated),
            "excluded_diagnostic_logical_bytes": excluded_logical,
            "excluded_diagnostic_allocated_bytes": excluded_allocated}


def run_child(command, temporary, *, sample):
    stdout_path = temporary / ("worker.stdout" if sample else "verifier.stdout")
    stderr_path = temporary / ("worker.stderr" if sample else "verifier.stderr")
    environment = {**os.environ, "TMPDIR": str(temporary), "SQLITE_TMPDIR": str(temporary),
                   "POLARS_TEMP_DIR": str(temporary)}
    with stdout_path.open("w") as stdout, stderr_path.open("w") as stderr:
        process = subprocess.Popen(command, stdout=stdout, stderr=stderr, text=True, env=environment)
        sampler, peaks, phase_peaks = TreeSampler(process.pid), {}, {}
        while process.poll() is None:
            if sample:
                sampler.sample()
                disk = disk_sample(temporary)
                try:
                    phase = json.loads((temporary / "phase.json").read_text())["phase"]
                except (FileNotFoundError, json.JSONDecodeError):
                    phase = "worker-startup-or-completion"
                phase_metrics = phase_peaks.setdefault(phase, {"sample_count": 0})
                phase_metrics["sample_count"] += 1
                # TreeSampler provides lifetime inventory/maxima. A second
                # current read attributes sampled RSS to the observed phase.
                current = ((sampler.inspector.read(pid), birth) for pid, birth in sampler.known.items())
                tree_rss = sum(item["rss"] for item, birth in current
                               if item is not None and (birth is None or item["birth"] == birth))
                phase_metrics["sampled_peak_tree_rss_bytes"] = max(phase_metrics.get("sampled_peak_tree_rss_bytes", 0), tree_rss)
                for key, value in disk.items():
                    peaks[key] = max(peaks.get(key, 0), value)
                    phase_metrics["sampled_peak_" + key] = max(phase_metrics.get("sampled_peak_" + key, 0), value)
            sleep(0.02)
    metrics = {"nominal_sampling_interval_ms": 20, **sampler.report(),
               **{"sampled_peak_visible_temporary_" + key: value for key, value in peaks.items()},
               "sampled_resources_by_observed_phase": phase_peaks,
               "disk_adjustment": "raw counts each device/inode once; proxy subtracts target logs/history backups/metadata and owned view/plan inode only after st_nlink==1; Save remains included; open-unlinked files and between-sample peaks are not observable",
               "phase_sampling_limit": "phase file is read separately from RSS/disk; boundaries can race; short phases can have no samples"} if sample else {}
    if process.returncode:
        (temporary / "failed-worker-metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
        raise RuntimeError(f"Worker failed ({process.returncode}); artifacts retained in {temporary}:\n{stderr_path.read_text()[-12000:]}")
    return json.loads(stdout_path.read_text()), metrics


def measure(root, fixture, count, case, *, force_wide=False, keep_artifacts=False):
    temporary = Path(mkdtemp(prefix=f"{count}-{case}-", dir=root))
    output = temporary / "retained"
    common = [sys.executable, str(Path(__file__).resolve()), "--rows", str(count), "--case", case,
              "--source", fixture["source"], "--output", str(output)]
    if force_wide:
        common.append("--force-wide")
    try:
        report, metrics = run_child([*common, "--worker", "operation"], temporary, sample=True)
        verification, _ = run_child([*common, "--worker", "verify"], temporary, sample=False)
        result = {"rows": count, "case": case, "profile": fixture["profile"], **report, **metrics, **verification}
        shutil.copy2(output / "operation.json", root / f"{count}-{case}-operation.json")
        if keep_artifacts:
            result["retained_case_artifacts"] = str(temporary)
        else:
            shutil.rmtree(temporary)
        return result
    except BaseException:
        print(f"Failed case artifacts retained: {temporary}", file=sys.stderr, flush=True)
        raise


def freeze_code(repository):
    script = Path(__file__).resolve()
    paths = [script, *(script.with_name(name) for name in SUPPORT_FILES),
             *sorted((repository / "src/csv_workbench").rglob("*.py"))]
    return {str(path.relative_to(repository)): file_hash(path) for path in paths}


def load_fixtures(args, root):
    fixtures = []
    for count in args.sizes:
        assert count >= 10_000 and count % 2 == 0, "Use even fixture sizes >=10,000"
        paths = [fixture_path(args.fixture_root, count, profile) for profile in ("narrow", "wide")]
        if not all(path.is_file() and path.with_suffix(".json").is_file() for path in paths):
            if count > 10_000:
                raise ValueError("Large fixtures must already exist in --fixture-root; only <=10k smoke inputs are generated here")
            fixtures.extend(generate(root / "fixtures", count))
            continue
        for profile, path in zip(("narrow", "wide"), paths, strict=True):
            metadata = json.loads(path.with_suffix(".json").read_text())
            assert metadata["rows"] == count and metadata["profile"] == profile
            assert metadata["bytes"] == path.stat().st_size
            fixtures.append({**metadata, "source": str(path.resolve())})
    for fixture in fixtures:
        fixture["manifest_path"] = str(Path(fixture["source"]).with_suffix(".json"))
        fixture["manifest_sha256"] = file_hash(Path(fixture["manifest_path"]))
    return fixtures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("build/transforms"))
    parser.add_argument("--fixture-root", type=Path, default=Path("build/typed-sort"))
    parser.add_argument("--sizes", nargs="+", type=int, default=[5_000_000, 20_000_000])
    parser.add_argument("--cases", nargs="+", choices=CASES, default=tuple(CASES))
    parser.add_argument("--cancel", action="store_true", help="add both observed-real-work cooperative cancellation cases")
    parser.add_argument("--force-wide", action="store_true", help="force native wide routing on <=10k smoke fixtures only")
    parser.add_argument("--keep-artifacts", action="store_true", help="retain every verified case artifact; needs substantial disk")
    parser.add_argument("--generate-only", action="store_true")
    parser.add_argument("--worker", choices=("operation", "verify"))
    parser.add_argument("--rows", type=int)
    parser.add_argument("--case", choices=(*CASES, *CANCELLATIONS))
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.worker:
        if args.worker == "verify":
            return verify_worker(args)
        if args.force_wide:
            from csv_workbench import core
            assert args.rows <= 10_000, "Forced native routing is restricted to smoke fixtures"
            core.WIDE_CSV_COLUMNS = 0
        return operation_worker(args)
    assert not args.force_wide or max(args.sizes) <= 10_000, "Forced routing is for small smoke checks only"
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    fixtures = load_fixtures(args, root)
    if args.generate_only:
        print(json.dumps({"fixtures": fixtures}), flush=True)
        return
    import duckdb
    import polars

    repository = Path(__file__).resolve().parents[1]
    frozen = freeze_code(repository)
    for fixture in fixtures:
        actual = file_hash(Path(fixture["source"]))
        assert actual == fixture["sha256"], f"Fixture checksum mismatch: {fixture['source']}"
        fixture["full_source_sha256_before"] = actual
    required = max(item["bytes"] for item in fixtures) * 7 + 2**30
    free = shutil.disk_usage(root).free
    assert free >= required, f"Insufficient scratch disk: {free} bytes free; require {required}"
    provenance = {"code_sha256_before": frozen,
                  "git_head": subprocess.run(["git", "rev-parse", "HEAD"], cwd=repository,
                                             check=True, capture_output=True, text=True).stdout.strip(),
                  "git_head_scope": "checkout base commit; frozen runtime/harness/support hashes identify uncommitted implementation"}
    report = {
        "started_utc": datetime.now(UTC).isoformat(), "command": sys.argv,
        "platform": platform.platform(), "python": sys.version,
        "duckdb": duckdb.__version__, "polars": polars.__version__,
        "fixtures": fixtures, "cases": CASES, "cancellations": CANCELLATIONS,
        "provenance": provenance, "forced_wide_for_smoke": bool(args.force_wide),
        "overlays_by_rows_and_profile": {
            f"{size}-{profile}": [[rid, col, value] for (rid, col), value in sorted(overlay(size, profile == "wide").items())]
            for size in args.sizes for profile in ("narrow", "wide")},
        "disk_preflight": {"free_bytes": free, "minimum_required_bytes": required,
                           "method": "7 times largest source plus 1 GiB; conservative coexistence allowance, not a peak prediction"},
        "duckdb_connection_memory_limit_bytes": 512 * 2**20,
        "method": "sequential fresh non-Qt worker per case; separate full verifier excluded; lifetime process HWM and 20ms sampled process tree/temp footprint",
        "phase_rule": "nested stages are included in their named parent; do not sum twice; retry remains in cancellation totals",
        "instrumentation_scope": "all actual targets logged to JSONL; prepared result and closed plan hard-linked; actual origin/before/after history backed up; all add measured work and diagnostic disk; no estimated latency subtraction",
        "disk_scope": "visible isolated TMPDIR/SQLITE_TMPDIR/POLARS_TEMP_DIR files including SQLite/WAL/cache, target logs, retained prepared/plan inodes, history backups and whole Save output; sources excluded; hard links counted once; cancellation includes navigation/full retry",
        "cache_conditions": "full source SHA-256 scans before matrix can warm filesystem cache; no cache flush/cold-cache claim; per-case stat revisions and full end hashes enforce unchanged sources",
        "history_cost": "full origin EditStore cloning, including every historical generation and unreferenced physical patch, stays inside prepare timing/RSS/disk; this fixture's prior history is the explicit constant-size overlay",
        "limitations": [
            "wide fixture has six columns and a 256-byte payload; byte width, not thousands of columns",
            "512 MiB is each DuckDB connection budget, not a process RSS ceiling",
            "sampling can miss short-lived RSS/disk peaks, open-unlinked files and sub-20ms processes; actual gaps are reported",
            "sampled simultaneous tree RSS counts shared pages per process and is a lower bound; component lifetime HWM upper bound unavailable",
            "retained verification files extend owned data lifetime; adjusted disk is a diagnostic/retained-only proxy",
            "Undo/Redo are actual DiskBatch snapshot switches without GUI refresh/requery",
            "cancellation is coordinated at observed target/SQLite boundaries; no unpaused native COPY/query latency claimed",
            "one logical record/field and literal still contribute transient memory; no absolute bound independent of field width",
            "programmatic core coverage does not prove native GUI interaction, accessibility or packaging",
        ],
        "results": [],
    }
    report_path = root / "results.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    for count in args.sizes:
        by_profile = {item["profile"]: item for item in fixtures if item["rows"] == count}
        for case_name in (*args.cases, *(CANCELLATIONS if args.cancel else ())):
            definition = CASES[CANCELLATIONS.get(case_name, case_name)]
            result = measure(root, by_profile[definition["profile"]], count, case_name,
                             force_wide=args.force_wide, keep_artifacts=args.keep_artifacts)
            report["results"].append(result)
            report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
            print(json.dumps(result, ensure_ascii=False), flush=True)
    for fixture in fixtures:
        fixture["full_source_sha256_after"] = file_hash(Path(fixture["source"]))
        assert fixture["full_source_sha256_after"] == fixture["full_source_sha256_before"]
        fixture["manifest_sha256_after"] = file_hash(Path(fixture["manifest_path"]))
        assert fixture["manifest_sha256_after"] == fixture["manifest_sha256"]
    provenance["code_sha256_after"] = freeze_code(repository)
    provenance["code_unchanged_during_run"] = provenance["code_sha256_after"] == frozen
    report["all_full_source_and_manifest_sha256_unchanged"] = True
    report["finished_utc"] = datetime.now(UTC).isoformat()
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    assert provenance["code_unchanged_during_run"], "Runtime/harness/support code changed during measurement"


if __name__ == "__main__":
    main()

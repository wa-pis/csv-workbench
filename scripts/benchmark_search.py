"""Whole-view search/replacement measurements with complete independent oracles.

PYTHONPATH=src .venv/bin/python scripts/benchmark_search.py --cancel

Fresh workers reuse typed-sort CSVs read-only. Operation workers retain complete
disk plans/history for separate verification. Native macOS/Linux introspection
samples simultaneous worker-plus-descendant RSS; parent ru_maxrss alone is never
called total regex memory. Source fixtures and verification are excluded from
operation disk/RSS sampling. All timings are single observations, not averages.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import pickle
import platform
import shutil
import sqlite3
import subprocess
import sys
import unicodedata
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

from benchmark_typed_sort import (
    HEADERS,
    disk_usage,
    edited_row,
    file_hash,
    fixture_path,
    generate,
    patches,
    rss_bytes,
)

CASES = {
    "narrow-case-literal": {"profile": "narrow", "text": "keep", "match_case": True,
                            "whole_word": False, "regex": False, "column": "bucket",
                            "replacement": "changed", "history": True},
    "narrow-whole-word": {"profile": "narrow", "text": "keep", "match_case": False,
                          "whole_word": True, "regex": False, "column": "bucket",
                          "replacement": "found", "history": False},
    "wide-capture-date": {"profile": "wide", "text": r"^([0-9]{4})-([0-9]{2})-([0-9]{2})$",
                          "match_case": True, "whole_word": False, "regex": True,
                          "column": "date", "replacement": r"\g<3>/\g<2>/\g<1>", "history": True},
    "wide-scoped-integer": {"profile": "wide", "text": r"^([+-]?)([0-9]+)$",
                            "match_case": True, "whole_word": False, "regex": True,
                            "column": "integer", "replacement": r"\g<1>n\g<2>", "history": False},
}
CANCELLATIONS = ("cancel-regex-compile", "cancel-regex-batch", "cancel-history")


class TaskInfo(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64) for name in (
        "virtual", "resident", "user", "system", "threads_user", "threads_system",
    )] + [(f"counter{index}", ctypes.c_int32) for index in range(12)]


class BsdInfo(ctypes.Structure):
    _fields_ = [(f"field{index}", ctypes.c_uint32) for index in range(12)] + [
        ("comm", ctypes.c_char * 16), ("name", ctypes.c_char * 32),
    ] + [(f"extra{index}", ctypes.c_uint32) for index in range(6)] + [
        ("start_seconds", ctypes.c_uint64), ("start_microseconds", ctypes.c_uint64),
    ]


class ProcessInspector:
    """Current RSS/CPU and birth identity, without shelling out every sample."""

    def __init__(self):
        self.method = "unavailable"
        if sys.platform == "darwin":
            self.library = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
            self.library.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64,
                                                  ctypes.c_void_p, ctypes.c_int]
            self.library.proc_pidinfo.restype = ctypes.c_int
            self.library.proc_listpids.argtypes = [ctypes.c_uint32, ctypes.c_uint32,
                                                   ctypes.c_void_p, ctypes.c_int]
            self.library.proc_listpids.restype = ctypes.c_int
            self.method = "macOS libproc proc_pidinfo/proc_listpids"
        elif sys.platform.startswith("linux"):
            self.method = "Linux /proc stat/statm/task/children"
            self.page = os.sysconf("SC_PAGE_SIZE")
            self.ticks = os.sysconf("SC_CLK_TCK")

    def read(self, pid):
        try:
            if sys.platform == "darwin":
                task, bsd = TaskInfo(), BsdInfo()
                if self.library.proc_pidinfo(pid, 4, 0, ctypes.byref(task), ctypes.sizeof(task)) != ctypes.sizeof(task):
                    return None
                if self.library.proc_pidinfo(pid, 3, 0, ctypes.byref(bsd), ctypes.sizeof(bsd)) != ctypes.sizeof(bsd):
                    return None
                return {"pid": pid, "parent": bsd.field4,
                        "birth": f"{bsd.start_seconds}.{bsd.start_microseconds:06d}",
                        "rss": task.resident, "cpu_counter": task.user + task.system}
            if sys.platform.startswith("linux"):
                root = Path(f"/proc/{pid}")
                fields = (root / "stat").read_text().rsplit(")", 1)[1].split()
                return {"pid": pid, "parent": int(fields[1]), "birth": fields[19],
                        "rss": int((root / "statm").read_text().split()[1]) * self.page,
                        "cpu_counter": int((root / "schedstat").read_text().split()[0])}
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            pass
        return None

    def children(self, pid):
        try:
            if sys.platform == "darwin":
                required = self.library.proc_listpids(6, pid, None, 0)
                buffer = (ctypes.c_int * max(32, required // 4 + 16))()
                used = self.library.proc_listpids(6, pid, buffer, ctypes.sizeof(buffer))
                return [value for value in buffer[:max(0, used // 4)] if value > 0]
            if sys.platform.startswith("linux"):
                children = set()
                for task in Path(f"/proc/{pid}/task").iterdir():
                    try:
                        children.update(int(value) for value in (task / "children").read_text().split())
                    except (FileNotFoundError, ProcessLookupError, PermissionError):
                        pass
                return sorted(children)
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            pass
        return []


class TreeSampler:
    def __init__(self, pid):
        self.inspector, self.root = ProcessInspector(), pid
        self.known, self.inventory = {pid: None}, {}
        self.peak, self.samples, self.maximum_gap = 0, 0, 0.0
        self.last = None
        self.available = False

    def sample(self):
        now, todo, current = perf_counter(), list(self.known), {}
        if self.last is not None:
            self.maximum_gap = max(self.maximum_gap, now - self.last)
        self.last = now
        while todo:
            pid = todo.pop()
            if pid in current:
                continue
            info = self.inspector.read(pid)
            if info is None:
                continue
            birth = self.known.get(pid)
            if birth is not None and info["birth"] != birth:
                continue
            current[pid] = info
            todo.extend(self.inspector.children(pid))
        total = 0
        for pid, info in current.items():
            self.available = True
            self.known[pid] = info["birth"]
            key = f"{pid}:{info['birth']}"
            item = self.inventory.setdefault(key, {
                "pid": pid, "birth": info["birth"], "parent_pid": info["parent"],
                "role": "measurement-worker" if pid == self.root else "descendant",
                "sampled_peak_current_rss_bytes": 0, "first_seen_seconds": now,
            })
            item["last_seen_seconds"] = now
            item["sampled_peak_current_rss_bytes"] = max(item["sampled_peak_current_rss_bytes"], info["rss"])
            total += info["rss"]
        self.peak, self.samples = max(self.peak, total), self.samples + 1

    def report(self):
        return {"rss_sampling_method": self.inspector.method,
                "sampled_peak_worker_and_descendant_rss_bytes": self.peak if self.available else None,
                "rss_sample_count": self.samples, "maximum_sampling_gap_ms": self.maximum_gap * 1000,
                "process_inventory": list(self.inventory.values()),
                "component_hwm_upper_bound_bytes": None,
                "component_hwm_upper_bound_unavailable_reason":
                "service lifetime HWMs are not exposed, especially for terminated workers; sampled component maxima are not HWM upper bounds",
                "rss_interpretation": "sampled simultaneous process-tree RSS lower bound; shared pages counted in each process; harness and verifier excluded"}


def search_patches(count):
    result = patches(count)
    result.update({(0, 4): "KEEP", (1, 4): "keeper", (3, 4): "keep.keep",
                   (1200, 4): "keep keeper", (1201, 4): "keep_1", (1202, 4): "keep_keep",
                   (1203, 4): "xkeep", (1204, 4): "KEEP", (1210, 4): "ΟΣ İt keep",
                   (1211, 4): "e\u0301keep", (1212, 4): "keepёж", (1213, 4): "keep—keep",
                   (count // 2, 4): "pre keep post", (count // 2 + 1, 4): "KEEP keep"})
    return result


def visible_columns(case):
    headers = HEADERS + (("payload",) if case["profile"] == "wide" else ())
    return ("bucket", "date", "integer", "id", "number", "payload") if case.get("column") == "integer" else headers


def make_selection(case):
    from csv_workbench.core import Selection

    return Selection(filters=(("bucket", "keep"),), sort_column="id", descending=True,
                     sort_types=(("id", "integer"),), column_order=visible_columns(case))


def make_spec(case):
    from csv_workbench.search import SearchSpec

    return SearchSpec(case["text"], match_case=case["match_case"], whole_word=case["whole_word"],
                      regex=case["regex"], columns=(case["column"],))


def lower_simple(value):
    return "".join(character.lower()[0] for character in value)


def oracle_replace(value, case):
    if value is None:
        return None, 0
    if case["regex"]:
        if case["column"] == "date":
            digits = value[:4] + value[5:7] + value[8:]
            matches = len(value) == 10 and value[4] == value[7] == "-" and all(c in "0123456789" for c in digits)
            return (value[8:] + "/" + value[5:7] + "/" + value[:4], 1) if matches else (value, 0)
        digits = value[1:] if value[:1] in ("+", "-") else value
        matches = bool(digits) and all(c in "0123456789" for c in digits)
        prefix = value[:1] if value[:1] in ("+", "-") else ""
        return (prefix + "n" + digits, 1) if matches else (value, 0)
    text = value if case["match_case"] else lower_simple(value)
    needle, start, previous, count, parts = case["text"], 0, 0, 0, []
    while (position := text.find(needle, start)) >= 0:
        end = position + len(needle)
        def word(character):
            return character == "_" or unicodedata.category(character)[0] in "LMN"
        bounded = (position == 0 or not word(value[position - 1])) and (end == len(value) or not word(value[end]))
        if not case["whole_word"] or bounded:
            parts.extend((value[previous:position], case["replacement"]))
            previous, start, count = end, end, count + 1
        else:
            start = position + 1
    parts.append(value[previous:])
    return "".join(parts), count


@contextmanager
def service_diagnostics(state):
    """Observe real service calls; do not replace the engine or transport."""
    from csv_workbench.search import RegexService

    original = RegexService._request
    inspector = ProcessInspector()

    def request(service, command, timeout, phase):
        pid = service.process.pid
        state["service_pids"].add(pid)
        active = {"phase": phase, "pid": pid, "sent": False, "cpu_counter_after_send": None}
        state["active"] = active
        if not getattr(service, "_benchmark_send_wrapped", False):
            original_send = service.connection.send

            def send(command):
                original_send(command)
                current = state.get("active")
                if current and current["pid"] == pid:
                    info = inspector.read(pid)
                    current["cpu_counter_after_send"] = info["cpu_counter"] if info else None
                    current["sent"] = True

            service.connection.send = send
            service._benchmark_send_wrapped = True
        if command is not None:
            state["largest_request_pickle_bytes"] = max(state["largest_request_pickle_bytes"], len(pickle.dumps(command)))
            if phase == "batch":
                values = command[1]
                state["largest_input_batch_cells"] = max(state["largest_input_batch_cells"], len(values))
                state["largest_input_batch_utf8_bytes"] = max(state["largest_input_batch_utf8_bytes"],
                    sum(len(value.encode("utf-8")) for value in values if value is not None))
        try:
            result = original(service, command, timeout, phase)
            state["largest_response_pickle_bytes"] = max(state["largest_response_pickle_bytes"], len(pickle.dumps((True, result), protocol=5)))
            state["completed_requests"] += 1
            return result
        finally:
            if state.get("active") is active:
                state["active"] = None

    RegexService._request = request
    try:
        yield
    finally:
        RegexService._request = original


def diagnostic_state():
    return {"service_pids": set(), "active": None, "completed_requests": 0,
            "largest_request_pickle_bytes": 0, "largest_response_pickle_bytes": 0,
            "largest_input_batch_cells": 0, "largest_input_batch_utf8_bytes": 0}


def serializable_diagnostics(state):
    result = {key: value for key, value in state.items() if key != "active"}
    result["service_pids"] = sorted(state["service_pids"])
    result["request_size_method"] = "pickle.dumps(command), default protocol, equivalent Python envelope diagnostic"
    result["response_size_method"] = "pickle.dumps((True,result), protocol=5), matching service response encoding"
    return result


def ordinary_worker(args):
    from csv_workbench.core import Cancellation, find_csv_cell, prepare_editable_result
    from csv_workbench.edits import DiskEdits
    from csv_workbench.replace import preview_replacement

    case, values = CASES[args.case], search_patches(args.rows)
    selection, spec, token = make_selection(case), make_spec(case), Cancellation()
    edits = DiskEdits().updated(values.items(), cancel=token)
    state, stages, navigation = diagnostic_state(), [], []
    args.output.mkdir()

    def phase(name, action):
        started = perf_counter()
        answer = action()
        stages.append({"phase": name, "seconds": perf_counter() - started,
                       "worker_lifetime_hwm_rss_bytes": rss_bytes()})
        return answer

    result = plan = None
    try:
        with service_diagnostics(state):
            result = phase("prepare-current-view", lambda: prepare_editable_result(args.source, selection, edits, cancel=token))
            columns = visible_columns(case)
            probes = (("first", (-1, -1), True), ("unloaded-middle", (args.rows // 4, -1), True),
                      ("last", (args.rows, len(columns)), False))
            for label, anchor, forward in probes:
                found = phase("find-" + label, lambda anchor=anchor, forward=forward: find_csv_cell(
                    args.source, selection, edits, columns, spec.text, anchor, forward,
                    cancel=token, result=result, search=spec,
                ))
                navigation.append({"label": label, "anchor": anchor, "forward": forward, "found": found})
            plan = phase("preview-full-view", lambda: preview_replacement(
                args.source, selection, edits, spec.text, case["replacement"], cancel=token, search=spec,
            ))
            snapshots = {"before": edits.descriptor()}
            if case["history"]:
                batch = phase("prepare-one-history-batch", lambda: plan.prepare(edits, cancel=token))
                current = phase("publish-after", batch.after.copy)
                snapshots["after"] = current.descriptor()
                current = phase("undo-one-batch", batch.before.copy)
                snapshots["undo"] = current.descriptor()
                current = phase("redo-one-batch", batch.after.copy)
                snapshots["redo"] = current.descriptor()
                assert snapshots["undo"] == snapshots["before"]
                assert snapshots["redo"] == snapshots["after"]
        report = {"stages": stages, "navigation": navigation, "preview": plan.preview,
                  "changed_cells": plan.cells, "occurrences": plan.occurrences,
                  "snapshots": snapshots, "history_batches": int(case["history"]),
                  "worker_peak_process_rss_bytes": rss_bytes(),
                  "service": serializable_diagnostics(state)}
        # Retain the actual prepared view by same-filesystem rename. The verifier
        # compares every raw row/identity/order independently, outside timing.
        shutil.move(result.path, args.output / "view.parquet")
        shutil.move(Path(plan.scratch.name) / "changes.jsonl", args.output / "changes.jsonl")
        # Preserve one SQLite file, not copies of millions of before/after cells.
        edits.store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        edits.store.db.close()
        shutil.move(edits.store.path, args.output / "history.sqlite")
        (args.output / "operation.json").write_text(json.dumps(report, indent=2) + "\n")
    finally:
        if plan is not None:
            plan.scratch.cleanup()
        if result is not None:
            result.scratch.cleanup()
        edits.store._finalizer()
    print(json.dumps(report), flush=True)


def cancellation_worker(args):
    from concurrent.futures import ThreadPoolExecutor

    from csv_workbench.core import Cancellation, CancelledError, Selection, read_editable_page
    from csv_workbench.edits import DiskEdits
    from csv_workbench.replace import preview_replacement
    from csv_workbench.search import SearchSpec, match_cells

    history = args.case == "cancel-history"
    case = CASES["narrow-case-literal" if history else "wide-capture-date"].copy()
    values, token, state = search_patches(args.rows), Cancellation(), diagnostic_state()
    if args.case == "cancel-regex-batch":
        values[args.rows - 1, 5] = "a" * 2**20
        case.update(text=r"(.{16})", column="payload", replacement=r"\g<1>x")
    elif args.case == "cancel-regex-compile":
        case.update(text="([a-z]{1000})" * 64, column="payload", replacement="x")
    edits = DiskEdits().updated(values.items(), cancel=Cancellation())
    baseline, plan, proof = edits.descriptor(), None, {}
    started = perf_counter()
    temporary, inspector = Path(os.environ["TMPDIR"]), ProcessInspector()
    try:
        with service_diagnostics(state), ThreadPoolExecutor(max_workers=1) as pool:
            if history:
                plan = preview_replacement(args.source, make_selection(case), edits, case["text"],
                                           case["replacement"], cancel=token, search=make_spec(case))
                original_changes = plan.iter_changes

                def changes(*, cancel):
                    for index, item in enumerate(original_changes(cancel=cancel), 1):
                        yield item
                        if index == 2048:
                            proof.update(phase="SQLite apply after first 2048-row INSERT batch", changed_rows_consumed=index)
                            proof["cancel_started"] = perf_counter()
                            token.cancel()

                plan.iter_changes = changes
                future = pool.submit(plan.prepare, edits, cancel=token)
            else:
                future = pool.submit(preview_replacement, args.source, make_selection(case), edits,
                                     case["text"], case["replacement"], cancel=token, search=make_spec(case))
                wanted = "compilation" if args.case == "cancel-regex-compile" else "batch"
                while not future.done() and perf_counter() - started < 300:
                    active = state.get("active")
                    if active and active["phase"] == wanted and active["sent"] and active["cpu_counter_after_send"] is not None:
                        info = inspector.read(active["pid"])
                        if info and info["cpu_counter"] > active["cpu_counter_after_send"] and state.get("active") is active:
                            proof.update(phase="active regex service " + wanted + " request", service_pid=active["pid"],
                                         request_send_completed=True,
                                         service_cpu_native_counter_progress=info["cpu_counter"] - active["cpu_counter_after_send"],
                                         cpu_counter_units="macOS libproc native total_user+total_system counters; Linux schedstat nanoseconds",
                                         evidence="request send completed; service process CPU progressed while request remained pending; no native instruction-level marker")
                            proof["cancel_started"] = perf_counter()
                            token.cancel()
                            break
                    sleep(0.0002)
            while history and not proof and not future.done() and perf_counter() - started < 300:
                sleep(0.001)
            if not proof:
                if not future.done():
                    token.cancel()
                else:
                    outcome = future.result()
                    if hasattr(outcome, "scratch"):
                        outcome.scratch.cleanup()
                raise AssertionError("No actual work was observed in the requested cancellation phase")
            try:
                outcome = future.result(timeout=30)
            except CancelledError:
                pass
            else:
                if hasattr(outcome, "scratch"):
                    outcome.scratch.cleanup()
                raise AssertionError("Cancelled operation published a plan/batch")
            cancel_seconds = perf_counter() - proof["cancel_started"]
        if plan is not None:
            plan.scratch.cleanup()
            plan = None
        assert edits.descriptor() == baseline and dict(edits.items()) == values
        # Known service PIDs must be gone; resource tracker remains worker-owned.
        assert all(inspector.read(pid) is None for pid in state["service_pids"])
        allowed = {Path(edits.store.scratch.name)}
        assert not [path for path in temporary.iterdir() if path not in allowed]
        retry_started = perf_counter()
        navigation = Selection(visible_columns=("id", "bucket"))
        for offset in (0, args.rows - 2):
            _, rows, _ = read_editable_page(args.source, offset, navigation, edits,
                                           cancel=Cancellation(), limit=2)
            assert rows == [(rid, str(rid), edited_row(rid, args.rows, False, values)[4])
                            for rid in range(offset, offset + 2)]
        assert match_cells(["keep", "drop", None, ""], SearchSpec("^keep$", regex=True),
                           cancel=Cancellation()) == [True, False, False, False]
        assert edits.descriptor() == baseline and dict(edits.items()) == values
        report = {"seconds_until_cancel": proof.pop("cancel_started") - started,
                  "cancel_seconds": cancel_seconds, "proof": proof,
                  "search_options": case,
                  "extra_overlay": {"row": args.rows - 1, "column": "payload", "value": "a repeated 1048576 times", "utf8_bytes": 2**20}
                  if args.case == "cancel-regex-batch" else None,
                  "caller_snapshot_unchanged": True, "scratch_cleanup_verified": True,
                  "regex_services_reaped": True, "navigation_and_service_retry_verified": True,
                  "followup_seconds": perf_counter() - retry_started,
                  "worker_peak_process_rss_bytes": rss_bytes(), "service": serializable_diagnostics(state)}
    finally:
        if plan is not None:
            plan.scratch.cleanup()
        edits.store._finalizer()
    print(json.dumps(report), flush=True)


def independent_history(path, descriptor):
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as connection:
        cursor = connection.execute("""
            SELECT rid,col,val FROM patches p WHERE version IN (SELECT value FROM json_each(?))
            AND NOT missing AND version=(SELECT max(version) FROM patches q
              WHERE q.rid=p.rid AND q.col=p.col AND q.version IN (SELECT value FROM json_each(?)))
            ORDER BY rid,col
        """, (json.dumps(descriptor["versions"]),) * 2)
        while batch := cursor.fetchmany(8192):
            yield from batch


def verify(args):
    import duckdb

    case, values = CASES[args.case], search_patches(args.rows)
    operation = json.loads((args.output / "operation.json").read_text())
    column = HEADERS.index(case["column"])
    model_column = visible_columns(case).index(case["column"])
    seen = bytearray((args.rows + 7) // 8)
    preview, cells, occurrences, position = [], 0, 0, 0
    expected_navigation = [None] * len(operation["navigation"])
    started = perf_counter()
    headers = HEADERS + (("payload",) if case["profile"] == "wide" else ())
    projection = tuple(headers.index(name) for name in visible_columns(case))

    def expected_view():
        for rid in range(args.rows - 1, -1, -1):
            row = edited_row(rid, args.rows, case["profile"] == "wide", values)
            if "keep" in lower_simple(row[4]):
                yield rid, *(row[column] for column in projection)

    complete_expected = expected_view()
    prepared_rows = 0
    with duckdb.connect(config={"memory_limit": "512MiB", "threads": 2}) as connection:
        cursor = connection.execute("SELECT * FROM read_parquet(?)", [str(args.output / "view.parquet")])
        assert [item[0] for item in cursor.description][1:] == list(visible_columns(case))
        while batch := cursor.fetchmany(8192):
            for actual in batch:
                expected = next(complete_expected, None)
                assert actual == expected, ("Prepared view raw-row/identity/order mismatch", prepared_rows,
                                             actual[:2], expected[:2] if expected else None)
                prepared_rows += 1
    assert next(complete_expected, None) is None, "Prepared view omitted effective source rows"
    with (args.output / "changes.jsonl").open() as stream:
        changes = (json.loads(line) for line in stream)
        current = next(changes, None)
        for rid in range(args.rows - 1, -1, -1):
            row = edited_row(rid, args.rows, False, values)
            if "keep" not in lower_simple(row[4]):
                continue
            after, count = oracle_replace(row[column], case)
            if count:
                cell_position = (position, model_column)
                for index, probe in enumerate(operation["navigation"]):
                    anchor = tuple(probe["anchor"])
                    if probe["forward"]:
                        if expected_navigation[index] is None and cell_position > anchor:
                            expected_navigation[index] = list(cell_position)
                    elif cell_position < anchor:
                        expected_navigation[index] = list(cell_position)
                occurrences += count
            if count and after != row[column]:
                expected = [rid, column, row[column], after]
                assert current == expected, ("Missing/incorrect/out-of-order change", expected, current)
                assert not seen[rid // 8] & (1 << (rid % 8))
                seen[rid // 8] |= 1 << (rid % 8)
                if len(preview) < 100:
                    preview.append([position + 1, case["column"], row[column], after])
                cells += 1
                current = next(changes, None)
            position += 1
        assert current is None, "Unexpected trailing changes"
    assert cells == operation["changed_cells"] and occurrences == operation["occurrences"]
    assert position == prepared_rows
    assert preview == operation["preview"] and len(preview) <= 100
    for expected, actual in zip(expected_navigation, operation["navigation"], strict=True):
        assert expected == actual["found"], (expected, actual)
    initial = sorted((rid, col, value) for (rid, col), value in values.items())
    assert list(independent_history(args.output / "history.sqlite", operation["snapshots"]["before"])) == initial
    if case["history"]:
        snapshots = operation["snapshots"]
        assert snapshots["undo"] == snapshots["before"] and snapshots["redo"] == snapshots["after"]
        actual = iter(independent_history(args.output / "history.sqlite", snapshots["after"]))
        patch_rows = {}
        for (rid, col), value in values.items():
            patch_rows.setdefault(rid, {})[col] = value
        count_after = 0
        for rid in range(args.rows):
            row = edited_row(rid, args.rows, False, values)
            expected = patch_rows.get(rid, {}).copy()
            if "keep" in lower_simple(row[4]):
                after, matches = oracle_replace(row[column], case)
                if matches and after != row[column]:
                    expected[column] = after
            for col, value in sorted(expected.items()):
                assert next(actual, None) == (rid, col, value), (rid, col)
                count_after += 1
        assert next(actual, None) is None
        assert count_after == snapshots["after"]["count"]
    print(json.dumps({"verified_changed_cells": cells, "verified_occurrences": occurrences,
                      "verified_actual_prepared_view_rows": prepared_rows,
                      "all_prepared_raw_cells_source_ids_and_order_verified": True,
                      "verified_full_view_rows": position, "all_navigation_probes_verified": True,
                      "full_disk_history_verified": case["history"],
                      "verification_seconds": perf_counter() - started,
                      "verifier_peak_process_rss_bytes": rss_bytes(),
                      "oracle": "complete actual prepared raw-row/source-ID/order stream versus independent generator; raw string/Unicode-category/date-spelling changes; complete ordered plan and source-ID bitmap; independent SQLite snapshots"}), flush=True)


def run_child(command, temporary, sample):
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               env={**os.environ, "TMPDIR": str(temporary)})
    sampler = TreeSampler(process.pid)
    logical_peak, allocated_peak = 0, 0
    while process.poll() is None:
        if sample:
            logical, allocated = disk_usage(temporary)
            logical_peak, allocated_peak = max(logical_peak, logical), max(allocated_peak, allocated)
            sampler.sample()
        sleep(0.02)
    stdout, stderr = process.communicate()
    if process.returncode:
        raise RuntimeError(f"Worker failed ({process.returncode}):\n{stdout}\n{stderr}")
    metrics = {"sampled_peak_temporary_logical_bytes": logical_peak,
               "sampled_peak_temporary_allocated_bytes": allocated_peak,
               "nominal_sampling_interval_ms": 20, **sampler.report()} if sample else {}
    return json.loads(stdout), metrics


def measure(root, fixture, count, case):
    with TemporaryDirectory(prefix="measure-", dir=root) as scratch:
        temporary = Path(scratch)
        output = temporary / "retained"
        common = [sys.executable, str(Path(__file__).resolve()), "--rows", str(count), "--case", case,
                  "--source", fixture["source"], "--output", str(output)]
        report, metrics = run_child([*common, "--worker", "operation"], temporary, True)
        result = {"rows": count, "case": case, "profile": fixture["profile"], **report, **metrics}
        for item in result.get("process_inventory", ()):
            if item["pid"] in report.get("service", {}).get("service_pids", ()):
                item["role"] = "regex-service (measured operation)"
        if case in CASES:
            verification, _ = run_child([*common, "--worker", "verify"], temporary, False)
            result.update(verification)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("build/search"))
    parser.add_argument("--fixture-root", type=Path, default=Path("build/typed-sort"))
    parser.add_argument("--sizes", nargs="+", type=int, default=[5_000_000, 20_000_000])
    parser.add_argument("--cases", nargs="+", choices=CASES, default=tuple(CASES))
    parser.add_argument("--cancel", action="store_true")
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
        return ordinary_worker(args) if args.case in CASES else cancellation_worker(args)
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
            fixtures.extend(generate(root / "fixtures", count))
    if args.generate_only:
        print(json.dumps({"fixtures": fixtures}), flush=True)
        return
    import importlib.metadata

    import duckdb
    import polars

    from csv_workbench import search

    repository = Path(__file__).resolve().parents[1]
    provenance = {
        "script_sha256": file_hash(Path(__file__).resolve()),
        "fixture_generator_sha256": file_hash(Path(__file__).with_name("benchmark_typed_sort.py")),
        "runtime_source_sha256": {name: file_hash(repository / "src/csv_workbench" / name)
                                  for name in ("core.py", "replace.py", "search.py", "search_worker.py", "edits.py")},
        "git_head": subprocess.run(["git", "rev-parse", "HEAD"], cwd=repository,
                                   check=True, capture_output=True, text=True).stdout.strip(),
        "git_head_scope": "checkout base commit; runtime files may be uncommitted and are identified by exact source hashes",
    }
    report = {"started_utc": datetime.now(UTC).isoformat(),
              "platform": platform.platform(), "python": sys.version, "duckdb": duckdb.__version__,
              "polars": polars.__version__, "google_re2": importlib.metadata.version("google-re2"),
              "fixtures": fixtures, "cases": CASES,
              "provenance": provenance,
              "overlays_by_rows": {str(size): [[rid, col, value] for (rid, col), value in sorted(search_patches(size).items())]
                                   for size in args.sizes},
              "limits": {name: getattr(search, name) for name in (
                  "STARTUP_TIMEOUT", "COMPILE_TIMEOUT", "BATCH_TIMEOUT", "POLL_SECONDS", "ENGINE_BYTES",
                  "PATTERN_BYTES", "TEMPLATE_BYTES", "CAPTURE_LIMIT", "CELL_BYTES", "MATCH_LIMIT", "OUTPUT_BYTES",
                  "RESPONSE_BYTES", "BATCH_CELLS", "BATCH_BYTES")},
              "method": "fresh non-Qt worker per workload; phase wall times; worker lifetime HWM plus separately sampled simultaneous descendant RSS; verifier excluded",
              "disk_scope": "edit SQLite/WAL/cache, prepared view, complete plan and retained history; source excluded; cancellation totals include follow-up navigation/retry",
              "oracle": "complete actual prepared raw-row/source-ID/order stream and independent full ordered change stream, not only bounded preview; disk history independently read with SQLite",
              "results": []}
    report_path = root / "results.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    for count in args.sizes:
        by_profile = {item["profile"]: item for item in fixtures if item["rows"] == count}
        for case in (*args.cases, *(CANCELLATIONS if args.cancel else ())):
            profile = CASES[case]["profile"] if case in CASES else "narrow" if case == "cancel-history" else "wide"
            result = measure(root, by_profile[profile], count, case)
            report["results"].append(result)
            report_path.write_text(json.dumps(report, indent=2) + "\n")
            print(json.dumps(result), flush=True)
    for item in fixtures:
        assert file_hash(Path(item["source"])) == item["sha256"], f"Changed source {item['source']}"
    report["all_source_sha256_unchanged"] = True
    provenance["script_sha256_at_end"] = file_hash(Path(__file__).resolve())
    provenance["runtime_source_sha256_at_end"] = {
        name: file_hash(repository / "src/csv_workbench" / name)
        for name in provenance["runtime_source_sha256"]
    }
    provenance["code_unchanged_during_run"] = (
        provenance["script_sha256"] == provenance["script_sha256_at_end"]
        and provenance["runtime_source_sha256"] == provenance["runtime_source_sha256_at_end"]
    )
    report["finished_utc"] = datetime.now(UTC).isoformat()
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    assert provenance["code_unchanged_during_run"], "Benchmark/runtime code changed during measurement"


if __name__ == "__main__":
    main()

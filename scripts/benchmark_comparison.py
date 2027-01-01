"""Saved-snapshot comparison measurements with complete independent oracles.

PYTHONPATH=src .venv/bin/python scripts/benchmark_comparison.py --cancel

Canonical 5/20M typed-sort sources are immutable. One mapped partner is generated
at a time, independently checked, reused for two composite-key orders and then
deleted. Fresh operation workers and separate full verifiers run sequentially.
"""

from __future__ import annotations

import argparse
import heapq
import json
import platform
import re
import resource
import shutil
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import mkdtemp
from threading import Event, Lock
from time import perf_counter, sleep

from benchmark_transforms import Phases, compare_streams, retain_main, run_child
from benchmark_typed_sort import csv_line, file_hash, fixture_path, rss_bytes

BASE = ("id", "integer", "number", "date", "bucket")
RENAMED = {"id": "record id", "integer": "counter", "number": 'measure "Ω"',
           "date": "when", "bucket": "group", "payload": "blob"}
CASES = ("low-leading-all", "high-leading-ignore")
SUPPORT = ("benchmark_transforms.py", "benchmark_search.py", "benchmark_typed_sort.py", "benchmark_paste.py")
DAYS = tuple((date(2000, 1, 1) + timedelta(days=index)).isoformat() for index in range(8000))
END = object()
COLLISION_KEYS = (("a", "b|c"), ("a|b", "c"), ("a", 'b"c'), ("A", "bc"),
                  ("é", "e\u0301"), ("e\u0301", "é"), ("Ω", "東京"), ("a\n", "b"))


def headers(profile):
    if profile == "columns4096":
        return (*BASE, *(f"field_{index}" for index in range(5, 4096)))
    return BASE + (("payload",) if profile == "wide" else ())


def renamed(name):
    return RENAMED.get(name, "mapped Ω " + name)


def right_headers(profile):
    names = headers(profile)
    return tuple(renamed(name) for name in (names[0], names[4], names[3], names[2], names[1], *names[5:])) + ("ignored note",)


def original(rid, count, profile):
    """Independent canonical source specification; no production reader calls."""
    if profile == "collision":
        bucket, identity = COLLISION_KEYS[rid]
        return identity, str(rid), (None, "", "Ω,\n'\"東京")[rid % 3], "e\u0301" if rid % 2 else "é", bucket
    integer_value = (count - rid) * 37 % 1_000_003 - 500_001
    integer = str(integer_value)
    if rid % 3 == 0:
        integer = ("-" if integer_value < 0 else "+") + "00" + str(abs(integer_value))
    if rid % 10007 < 3:
        integer = (None, "", "bad-ёж")[rid % 10007]
    cents = rid * 7919 % 1_000_003 - 500_001
    fraction = f"{abs(cents) // 100}.{abs(cents) % 100:02d}"
    number = (f"{cents}e-2" if rid % 4 == 0 else
              ("-" if cents < 0 else "+") + fraction if rid % 4 == 1 else
              ("-" if cents < 0 else "") + "0" + fraction if rid % 4 == 2 else
              ("-" if cents < 0 else "") + fraction)
    if rid % 10009 < 4:
        number = (None, "", "NaN", "bad-ёж")[rid % 10009]
    day = ((None, "", "2023-02-29", "not-a-date")[rid % 10037]
           if rid % 10037 < 4 else DAYS[rid * 31 % 8000])
    row = (str(rid), integer, number, day, "keep" if rid % 2 == 0 else "drop")
    if profile == "wide":
        row += (f"{rid * 2654435761:016x}"[-16:] * 16,)
    elif profile == "columns4096":
        row += tuple(f"ёж-東京-{rid}-{column}" for column in range(5, 4096))
    return row


def removed(rid):
    return rid % 1009 == 17


def partner_values(rid, count, profile):
    row = list(original(rid, count, profile))
    if removed(rid):
        row[0] = f"add-{rid:09d}"
        row[1:4] = ["added-Ω", None if rid % 2 else "", "東京-added"]
    else:
        if rid % 101 == 3:
            row[1] = "ignored-Ω-" + str(rid)
        if rid % 97 == 5:
            row[2] = (None, "", "changed-ёж")[rid // 97 % 3]
        if rid % 983 == 7:
            row[3] = "東京-Ω"
        if rid == 0:
            row[2] = ""
        elif rid == 1:
            row[2] = None
        elif rid == 2:
            row[3] = "ёж-東京"
        elif rid == 4:
            row[3] = None
    return tuple(row)


def partner_row(rid, count, profile):
    row = partner_values(rid, count, profile)
    return (row[0], row[4], row[3], row[2], row[1], *row[5:], f"note-{rid % 17}")


def selected_values(profile, case):
    return tuple(name for name in headers(profile) if name not in ("id", "bucket")
                 and not (case == "high-leading-ignore" and name == "integer"))


def key_names(case):
    return ("bucket", "id") if case == "low-leading-all" else ("id", "bucket")


def spec_for(profile, case):
    from csv_workbench.compare import ColumnPair, ComparisonSpec

    keys, values = key_names(case), selected_values(profile, case)
    ignored = ("integer",) if case == "high-leading-ignore" else ()
    return ComparisonSpec(keys=tuple(ColumnPair(name, renamed(name)) for name in keys),
                          columns=tuple(ColumnPair(name, renamed(name)) for name in values),
                          ignored_left=ignored, ignored_right=tuple(renamed(name) for name in ignored) + ("ignored note",))


def output_format(case):
    from csv_workbench.core import CsvFormat

    return (CsvFormat(delimiter="\t", encoding="utf-16", quote="'", header=False)
            if case == "high-leading-ignore" else CsvFormat())


def independent_csv_rows(path, *, delimiter=",", encoding="utf-8", quote='"'):
    """Independent bounded quote-aware scanner, preserving NULL versus empty."""
    quoted_field = re.compile(re.escape(quote) + "((?:[^" + re.escape(quote) + "]|" + re.escape(quote * 2) + ")*)" + re.escape(quote))
    pending, quoted = [], False
    with path.open(encoding=encoding, newline="") as stream:
        for line in stream:
            pending.append(line)
            quoted ^= bool(line.count(quote) % 2)
            if quoted:
                continue
            record = "".join(pending)
            pending.clear()
            record = record[:-2] if record.endswith("\r\n") else record[:-1] if record.endswith(("\r", "\n")) else record
            fields, position = [], 0
            while True:
                if position < len(record) and record[position] == quote:
                    match = quoted_field.match(record, position)
                    assert match is not None, "Malformed quoted oracle CSV"
                    fields.append(match.group(1).replace(quote * 2, quote))
                    position = match.end()
                else:
                    end = record.find(delimiter, position)
                    end = len(record) if end < 0 else end
                    value = record[position:end]
                    assert not any(char in value for char in (quote, "\r", "\n")), "Malformed bare oracle CSV"
                    fields.append(value or None)
                    position = end
                if position == len(record):
                    break
                assert record[position] == delimiter
                position += 1
            yield tuple(fields)
    assert not pending and not quoted, "Unfinished oracle CSV record"


def preparation_worker(args):
    started = perf_counter()
    assert not args.right.exists(), f"Refusing to overwrite {args.right}"
    with args.right.open("wb") as stream:
        stream.write(csv_line(right_headers(args.profile)))
        for rid in range(args.rows):
            stream.write(csv_line(partner_row(rid, args.rows, args.profile)))
    generated_seconds = perf_counter() - started
    verified = {}
    for label, path, names, expected in (
        ("source", args.source, headers(args.profile), (original(rid, args.rows, args.profile) for rid in range(args.rows))),
        ("partner", args.right, right_headers(args.profile), (partner_row(rid, args.rows, args.profile) for rid in range(args.rows))),
    ):
        with closing(independent_csv_rows(path)) as actual:
            assert next(actual) == tuple(names)
            verified[label] = compare_streams(actual, expected, label + " complete fixture")
        assert verified[label] == args.rows
    print(json.dumps({"generation_seconds_excluded_from_comparison": generated_seconds,
                      "generation_and_complete_input_oracle_seconds": perf_counter() - started,
                      "full_input_rows_independently_verified": verified,
                      "source_sha256": file_hash(args.source), "partner_sha256": file_hash(args.right),
                      "partner_bytes": args.right.stat().st_size,
                      "preparation_worker_hwm_rss_bytes_excluded_from_operations": rss_bytes()}), flush=True)


class Activity:
    """Observe an unpaused real engine call or consumed export records."""
    def __init__(self, target):
        self.target, self.started, self.lock = target, Event(), Lock()
        self.running, self.details, self.cpu, self.connection = False, {}, 0.0, None

    @contextmanager
    def during(self, phase, *, connection=None, **details):
        if self.target != phase:
            yield
            return
        with self.lock:
            self.running, self.details = True, {"phase": phase, **details}
            self.connection = connection
            usage = resource.getrusage(resource.RUSAGE_SELF)
            self.cpu = usage.ru_utime + usage.ru_stime
            self.started.set()
        try:
            yield
        finally:
            with self.lock:
                self.running = False
                self.connection = None


def observed_token(activity):
    from csv_workbench.core import Cancellation

    class ObservedCancellation(Cancellation):
        @contextmanager
        def connection(self, *args, **kwargs):
            with super().connection(*args, **kwargs) as connection:
                # Expose native progress without printing a terminal progress
                # bar. These observer-only settings apply to cancelled calls.
                connection.execute("SET enable_progress_bar=true")
                connection.execute("SET enable_progress_bar_print=false")
                connection.execute("SET progress_bar_time=0")
                class Proxy:
                    def execute(self, statement, *values, **options):
                        upper = statement.upper()
                        phase = ("native-join" if "FULL OUTER JOIN" in upper else
                                 "native-stage" if upper.startswith("COPY (") and "READ_CSV" in upper else "other-native-call")
                        parameters = values[0] if values else ()
                        destination = parameters[0] if phase.startswith("native-") and parameters else None
                        with activity.during(phase, connection=connection,
                                             sql_prefix=statement[:400], output_path=destination):
                            result = connection.execute(statement, *values, **options)
                        return self if result is connection else result

                    def __getattr__(self, name):
                        return getattr(connection, name)

                yield Proxy()

    return ObservedCancellation()


@contextmanager
def observed_export(result, activity):
    original_rows = result.iter_rows

    def rows(*args, **kwargs):
        with closing(original_rows(*args, **kwargs)) as source:
            for index, item in enumerate(source, 1):
                yield item
                if index == 128:
                    with activity.during("export", actual_consumed_diff_rows=index):
                        yield from source
                    return

    result.iter_rows = rows
    try:
        yield
    finally:
        result.iter_rows = original_rows


def cancel_active(action, token, activity, phases, name):
    from csv_workbench.core import CancelledError

    proof, started = {}, perf_counter()
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(action)
        while not activity.started.wait(0.01):
            if future.done():
                outcome = future.result()
                if isinstance(outcome, tuple) and outcome and hasattr(outcome[0], "close"):
                    outcome[0].close()
                raise AssertionError(f"Completed without entering requested {activity.target} phase; inspect actual routing")
            assert perf_counter() - started < 1200, f"Did not enter actual {activity.target} work"
        deadline = perf_counter() + 120
        while True:
            with activity.lock:
                usage = resource.getrusage(resource.RUSAGE_SELF)
                delta = usage.ru_utime + usage.ru_stime - activity.cpu
                pending = not future.done()
                running = activity.running
                progress = None
                if running and activity.connection is not None:
                    progress = activity.connection.query_progress()
                path = activity.details.get("output_path")
                try:
                    partial_bytes = Path(path).stat().st_size if path else 0
                except FileNotFoundError:
                    partial_bytes = 0
                actual_work = (activity.target == "export" or partial_bytes >= 65536
                               or progress is not None and progress > 0)
                if pending and running and actual_work:
                    proof.update(activity.details, observed_process_cpu_advance_seconds=delta,
                                 native_query_progress_percent=progress,
                                 observed_partial_copy_bytes=partial_bytes,
                                 actual_work_witness=("128 diff records consumed by real CSV writer" if activity.target == "export" else
                                                      "native query_progress > 0" if progress is not None and progress > 0 else
                                                      "actual COPY output >= 65536 bytes"),
                                 future_pending_immediately_before_cancel=True,
                                 worker_unpaused=True, cancel_requested_after_seconds=perf_counter() - started)
                    requested = perf_counter()
                    token.cancel()
                    break
            assert pending and perf_counter() < deadline, f"{activity.target} completed before actual-work cancellation witness"
            sleep(0.002)
        with phases.scope(name):
            try:
                future.result(timeout=120)
            except CancelledError:
                pass
            else:
                raise AssertionError("Cancellation did not raise CancelledError")
        proof["cancel_to_failed_future_seconds"] = perf_counter() - requested
    assert future.done() and isinstance(future.exception(), CancelledError)
    return future, proof


def operation_worker(args):
    from csv_workbench.compare import compare_csv, export_comparison
    from csv_workbench.core import Cancellation, file_revision

    args.output.mkdir(parents=True)
    # A shorter normal interpreter timeslice lets the observer inspect cheap
    # pilots too. The worker never waits for the observer or pauses its work.
    sys.setswitchinterval(0.001)
    phases, started = Phases(args.output), perf_counter()
    revisions = file_revision(args.source), file_revision(args.right)
    spec, failed, proof, result = spec_for(args.profile, args.case), None, None, None
    scratch_root = args.output.parent
    initial = set(scratch_root.iterdir())
    try:
        if args.cancel_phase in ("native-stage", "native-join"):
            activity = Activity(args.cancel_phase)
            token = observed_token(activity)
            with phases.scope("cancelled-comparison-attempt"):
                failed, proof = cancel_active(lambda: compare_csv(args.source, args.right, spec=spec, cancel=token),
                                              token, activity, phases, "wait-for-cancelled-comparison-future")
            leaked = [str(path) for path in scratch_root.iterdir()
                      if path not in initial and path.name.startswith(("csv-", "duckdb-"))]
            assert not leaked, f"Owned comparison scratch leaked with failed Future retained: {leaked}"
        result, counts, page = phases.run("complete-comparison-retry" if failed else "complete-comparison", lambda: compare_csv(
            args.source, args.right, spec=spec, cancel=Cancellation()))
        destination = args.output / "complete-diff.csv"
        if args.cancel_phase == "export":
            activity, token = Activity("export"), Cancellation()
            sentinel = b"PREEXISTING DESTINATION MUST SURVIVE CANCEL\n"
            destination.write_bytes(sentinel)
            result_hash = file_hash(result.path)
            before_export = set(args.output.iterdir())
            with observed_export(result, activity), phases.scope("cancelled-complete-export-attempt"):
                failed, proof = cancel_active(lambda: export_comparison(result, destination, output_format=output_format(args.case), cancel=token),
                                              token, activity, phases, "wait-for-cancelled-export-future")
            assert destination.read_bytes() == sentinel
            assert file_hash(result.path) == result_hash
            proof["preexisting_destination_and_immutable_result_preserved"] = True
            proof["partial_export_removed"] = not any(path not in before_export and path.name.startswith("csv-comparison-export-")
                                                       for path in args.output.iterdir())
            assert proof["partial_export_removed"]
        exported = phases.run("complete-export-retry" if args.cancel_phase == "export" else "complete-export", lambda: export_comparison(
            result, destination, output_format=output_format(args.case), cancel=Cancellation()))
        assert exported == result.total_rows
        retained = args.output / ("actual-result" + result.path.suffix)
        phases.run("retain-actual-result-inode", lambda: retain_main(result.path, retained), diagnostic=True)
        result_root = Path(result.scratch.name) if hasattr(result, "scratch") else result.path.parent
        report = {"counts": counts, "total_diff_rows": result.total_rows, "page": page,
                  "headers": list(result.headers), "key_count": result.key_count,
                  "result_sources": [str(path) for path in result.sources],
                  "result_source_revisions": result.revisions,
                  "actual_result_storage": result.path.suffix, "actual_result_bytes": result.path.stat().st_size,
                  "actual_result_sha256": file_hash(result.path), "actual_result_retained_name": retained.name,
                  "complete_export_rows": exported, "complete_export_bytes": destination.stat().st_size,
                  "complete_export_sha256": file_hash(destination), "spec": {
                      "keys": [[pair.left, pair.right] for pair in spec.keys],
                      "columns": [[pair.left, pair.right] for pair in spec.columns],
                      "ignored_left": spec.ignored_left, "ignored_right": spec.ignored_right},
                  "input_key_component_cardinalities": ([len({key[0] for key in COLLISION_KEYS}), len({key[1] for key in COLLISION_KEYS})]
                      if args.profile == "collision" and args.case == "low-leading-all" else
                      [len({key[1] for key in COLLISION_KEYS}), len({key[0] for key in COLLISION_KEYS})]
                      if args.profile == "collision" else [2, args.rows] if args.case == "low-leading-all" else [args.rows, 2]),
                  "complete_key_cardinality_each_side": args.rows,
                  "cancellation": proof, "failed_future_retained_through_successful_retry": failed is not None,
                  "python_thread_switch_interval_seconds": sys.getswitchinterval(),
                  "export_format": {"delimiter": output_format(args.case).delimiter,
                                    "encoding": output_format(args.case).encoding or "utf-8",
                                    "quote": output_format(args.case).quote,
                                    "header": output_format(args.case).header}}
        phases.run("dispose-owned-comparison-result", result.close)
        result = None
        assert not result_root.exists()
        assert revisions == (file_revision(args.source), file_revision(args.right))
        if failed is not None:
            assert failed.done() and failed.exception() is not None
        report.update({"stages": phases.stages, "worker_pipeline_seconds": perf_counter() - started,
                       "worker_lifetime_hwm_rss_bytes": rss_bytes(), "result_scratch_cleanup_verified": True})
        (args.output / "operation.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False), flush=True)
    finally:
        if result is not None:
            result.close()


def candidate_ids(count):
    previous = None
    for rid in heapq.merge(range(min(8, count)), range(3, count, 101), range(5, count, 97),
                          range(7, count, 983), range(17, count, 1009)):
        if rid != previous:
            yield rid
        previous = rid


def expected_differences(count, profile, case):
    indices = {name: index for index, name in enumerate(headers(profile))}
    values, keys = selected_values(profile, case), key_names(case)
    for rid in candidate_ids(count):
        before, after = original(rid, count, profile), partner_values(rid, count, profile)
        pairs = (("Removed", before, None), ("Added", None, after)) if removed(rid) else (("Changed", before, after),)
        for status, left, right in pairs:
            if status == "Changed" and all(left[indices[name]] == right[indices[name]] for name in values):
                continue
            key = tuple((left if left is not None else right)[indices[name]] for name in keys)
            cells = (status, *key, *(value for name in values for value in (
                left[indices[name]] if left is not None else None, right[indices[name]] if right is not None else None)))
            yield key, cells


def expected_database(args):
    destination = args.output / "independent-expected.sqlite"
    counts = {}
    with sqlite3.connect(destination) as db:
        db.execute("PRAGMA journal_mode=OFF")
        db.execute("PRAGMA cache_size=-8192")
        db.execute("CREATE TABLE expected(k0 TEXT,k1 TEXT,cells TEXT,PRIMARY KEY(k0,k1)) WITHOUT ROWID")
        batch = []
        for key, cells in expected_differences(args.rows, args.profile, args.case):
            batch.append((*key, json.dumps(cells, ensure_ascii=False, separators=(",", ":"))))
            counts[cells[0]] = counts.get(cells[0], 0) + 1
            if len(batch) == 2048:
                db.executemany("INSERT INTO expected VALUES (?,?,?)", batch)
                batch.clear()
        if batch:
            db.executemany("INSERT INTO expected VALUES (?,?,?)", batch)
    return destination, counts


def expected_rows(path):
    with closing(sqlite3.connect(path)) as db, closing(db.execute("SELECT cells FROM expected ORDER BY k0,k1")) as rows:
        for row in rows:
            yield tuple(json.loads(row[0]))


def actual_rows(path):
    if path.suffix == ".sqlite":
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db, closing(db.execute(
            "SELECT r.cells FROM positions p JOIN rows r USING(rid) ORDER BY p.pos")) as rows:
            for row in rows:
                yield tuple(json.loads(row[0]))
    else:
        import duckdb

        with duckdb.connect(config={"memory_limit": "256MiB", "threads": 1}) as db:
            cursor = db.execute("SELECT * FROM read_parquet(?)", [str(path)])
            while batch := cursor.fetchmany(2048):
                yield from batch


def verification_worker(args):
    started = perf_counter()
    report = json.loads((args.output / "operation.json").read_text(encoding="utf-8"))
    database, counts = expected_database(args)
    assert counts == report["counts"], (counts, report["counts"])
    actual = args.output / report["actual_result_retained_name"]
    verified = compare_streams(actual_rows(actual), expected_rows(database), "complete actual differences")
    assert verified == report["total_diff_rows"] == report["complete_export_rows"]
    with closing(expected_rows(database)) as rows:
        first = [next(rows) for _ in range(min(200, verified))]
    page_headers, page_rows, more = report["page"]
    assert [list(row) for row in first] == page_rows
    assert more == (verified > 200) and page_headers == report["headers"]
    expected_names = ["Status", *("Key: " + name for name in key_names(args.case)),
                      *(label + ": " + field for name in selected_values(args.profile, args.case)
                        for label, field in (("Before", name), ("After", renamed(name))))]
    assert report["headers"] == expected_names, (report["headers"], expected_names)
    fmt = output_format(args.case)
    with closing(independent_csv_rows(args.output / "complete-diff.csv", delimiter=fmt.delimiter,
                                     encoding=fmt.encoding or "utf-8", quote=fmt.quote)) as exported:
        if fmt.header:
            assert next(exported) == tuple(expected_names)
        exported_count = compare_streams(exported, expected_rows(database), "complete independent exported cells")
    assert exported_count == verified
    assert file_hash(actual) == report["actual_result_sha256"]
    assert file_hash(args.output / "complete-diff.csv") == report["complete_export_sha256"]
    print(json.dumps({"independent_complete_diff_rows_verified": verified,
                      "independent_complete_export_rows_and_cells_verified": exported_count,
                      "unloaded_diff_rows_exported": max(0, verified - 200),
                      "independent_counts": counts,
                      "verification_seconds_excluded_from_operation_metrics": perf_counter() - started,
                      "verifier_lifetime_hwm_rss_bytes_excluded_from_operations": rss_bytes(),
                      "oracle": "complete independently checked canonical/partner input streams; independent mutation/key/mapping formula and SQLite componentwise-key ordering; every actual diff and exported field, preserving raw NULL/empty/Unicode"}), flush=True)


def freeze_code(repository):
    script = Path(__file__).resolve()
    backend = [path for path in (repository / "src/csv_workbench").rglob("*.py")
               if path.name not in ("ui.py", "main.py") and not path.name.endswith("_ui.py")]
    return {str(path.relative_to(repository)): file_hash(path)
            for path in [script, *(script.with_name(name) for name in SUPPORT), *sorted(backend)]}


def measure(root, fixture, right, case, cancel_phase=None):
    temporary = Path(mkdtemp(prefix=f"{fixture['rows']}-{fixture['profile']}-{case}-{cancel_phase or 'normal'}-", dir=root))
    common = [sys.executable, str(Path(__file__).resolve()), "--rows", str(fixture["rows"]),
              "--profile", fixture["profile"], "--case", case, "--source", fixture["source"],
              "--right", str(right), "--output", str(temporary / "retained")]
    if cancel_phase:
        common.extend(("--cancel-phase", cancel_phase))
    try:
        operation, resources = run_child([*common, "--worker", "operation"], temporary, sample=True)
        verification, _ = run_child([*common, "--worker", "verify"], temporary, sample=False)
        result = {"rows": fixture["rows"], "profile": fixture["profile"], "case": case,
                  "cancel_phase": cancel_phase, **operation, **resources, **verification}
        result.pop("disk_adjustment", None)
        for mapping in (result, *result["sampled_resources_by_observed_phase"].values()):
            for key in list(mapping):
                if "diagnostic_adjusted" in key or "excluded_diagnostic" in key:
                    mapping.pop(key)
        result["disk_interpretation"] = "visible inode-deduplicated logical/allocated temporary files including all engine TMPDIR spill, result, complete export and harness logs; immutable source and generated immutable partner outside operation root excluded; open-unlinked files and brief between-sample peaks unobservable"
        shutil.rmtree(temporary)
        assert not temporary.exists()
        result["owned_case_artifacts_removed_after_full_verification"] = True
        return result
    except BaseException:
        print(f"Failed comparison artifacts retained: {temporary}", file=sys.stderr, flush=True)
        raise


def write_report(path, report):
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("build/comparison"))
    parser.add_argument("--fixture-root", type=Path, default=Path("build/typed-sort"))
    parser.add_argument("--sizes", nargs="+", type=int, default=[5_000_000, 20_000_000])
    parser.add_argument("--profiles", nargs="+", choices=("narrow", "wide"), default=("narrow", "wide"))
    parser.add_argument("--cases", nargs="+", choices=CASES, default=CASES)
    parser.add_argument("--cancel", action="store_true")
    parser.add_argument("--cancel-only", action="store_true")
    parser.add_argument("--skip-width", action="store_true")
    parser.add_argument("--worker", choices=("prepare", "operation", "verify"))
    parser.add_argument("--rows", type=int)
    parser.add_argument("--profile", choices=("narrow", "wide", "columns4096", "collision"))
    parser.add_argument("--case", choices=CASES)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--right", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--cancel-phase", choices=("native-stage", "native-join", "export"))
    args = parser.parse_args()
    if args.worker:
        return {"prepare": preparation_worker, "operation": operation_worker, "verify": verification_worker}[args.worker](args)
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    report_path = root / "results.json"
    assert not report_path.exists(), f"Refusing to overwrite {report_path}"
    fixtures = []
    for count in args.sizes:
        assert count >= 10_000 and count % 2 == 0
        for profile in args.profiles:
            source = fixture_path(args.fixture_root, count, profile).resolve()
            if source.is_file():
                manifest = source.with_suffix(".json")
                metadata = json.loads(manifest.read_text(encoding="utf-8"))
                assert metadata["rows"] == count and metadata["profile"] == profile
                assert metadata["bytes"] == source.stat().st_size
                assert file_hash(source) == metadata["sha256"]
                fixtures.append({**metadata, "source": str(source), "manifest_path": str(manifest),
                                 "manifest_sha256_before": file_hash(manifest)})
            else:
                assert count <= 100_000, f"Missing immutable canonical input: {source}"
                source = root / f"owned-{profile}-{count}.csv"
                with source.open("wb") as stream:
                    stream.write(csv_line(headers(profile)))
                    for rid in range(count):
                        stream.write(csv_line(original(rid, count, profile)))
                fixtures.append({"source": str(source), "profile": profile, "rows": count,
                                 "bytes": source.stat().st_size, "sha256": file_hash(source), "owned_source": True})
    if not args.skip_width and not args.cancel_only:
        for profile, count in (("columns4096", 32), ("collision", len(COLLISION_KEYS))):
            source = root / f"owned-{profile}-{count}.csv"
            assert not source.exists(), f"Refusing to overwrite {source}"
            with source.open("wb") as stream:
                stream.write(csv_line(headers(profile)))
                for rid in range(count):
                    stream.write(csv_line(original(rid, count, profile)))
            fixtures.append({"source": str(source), "profile": profile, "rows": count,
                             "bytes": source.stat().st_size, "sha256": file_hash(source), "owned_source": True})
    repository = Path(__file__).resolve().parents[1]
    frozen = freeze_code(repository)
    import duckdb
    import polars

    report = {"started_utc": datetime.now(UTC).isoformat(), "command": sys.argv,
              "platform": platform.platform(), "python": sys.version, "duckdb": duckdb.__version__, "polars": polars.__version__,
              "provenance": {"git_head": subprocess.run(["git", "rev-parse", "HEAD"], cwd=repository, check=True, capture_output=True, text=True).stdout.strip(),
                             "code_sha256_before": frozen, "code_scope": "all non-UI Python backend and transitively imported harness support"},
              "fixtures": fixtures, "results": [], "preparations": [],
              "scope": "two immutable saved snapshots; unsaved edits/history and Qt rendering excluded",
              "method": "fresh sequential operation worker, separate complete independent verifier; requested 20ms process-tree RSS/visible logical and allocated scratch sampling; worker lifetime HWM separate",
              "cache_conditions": "full input hashes and independent input verification warm filesystem cache; no cold-cache claim",
              "limitations": ["byte-wide fixtures have six columns with 256-byte payload; 4096 columns fixture has 32 rows",
                              "key leading-component cardinality is (2,N) or (N,2), while full composite tuples are unique",
                              "512MiB DuckDB setting is not a process RSS ceiling; engine, Python, Unicode, parsing and export buffers contribute",
                              "resource samples can miss brief peaks and open-unlinked files; phase/RSS/disk observations are not atomic",
                              "worker ru_maxrss is lifetime HWM, not isolated phase allocation; component maxima are never summed as a simultaneous peak",
                              "full-result independent SQLite oracle and full input verification run outside operation metrics",
                              "native cancellation observer enables DuckDB progress reporting without printing; positive query_progress or actual COPY bytes witnesses work; no worker pause or artificial workload",
                              "pipeline includes result/export hashing and inode retention; compare and export stage times are reported separately"],
              "phase_rule": "nested stages belong to parent; cancellation attempts and complete retry remain in total pipeline costs"}
    write_report(report_path, report)
    for fixture in fixtures:
        required = fixture["bytes"] * 5 + fixture["rows"] * 512 + 2**30
        free = shutil.disk_usage(root).free
        assert free >= required, f"Comparison disk preflight: {free} free, {required} required"
        right = root / f"owned-partner-{fixture['profile']}-{fixture['rows']}.csv"
        prepare_root = Path(mkdtemp(prefix="prepare-", dir=root))
        command = [sys.executable, str(Path(__file__).resolve()), "--worker", "prepare", "--rows", str(fixture["rows"]),
                   "--profile", fixture["profile"], "--source", fixture["source"], "--right", str(right)]
        preparation, _ = run_child(command, prepare_root, sample=False)
        assert preparation["source_sha256"] == fixture["sha256"]
        preparation.update({"profile": fixture["profile"], "rows": fixture["rows"],
                            "disk_preflight": {"free_bytes": free, "required_bytes": required,
                                               "allowance": "5x source bytes + 512B/row + 1GiB; conservative fixture-specific coexistence estimate, not hard disk limit"}})
        report["preparations"].append(preparation)
        shutil.rmtree(prepare_root)
        write_report(report_path, report)
        for case in (() if args.cancel_only else args.cases):
            assert freeze_code(repository) == frozen, "Backend/harness changed; freeze before timing"
            measured = measure(root, fixture, right, case)
            assert freeze_code(repository) == frozen
            report["results"].append(measured)
            write_report(report_path, report)
            print(json.dumps({"rows": fixture["rows"], "profile": fixture["profile"], "case": case,
                              "seconds": measured["worker_pipeline_seconds"]}), flush=True)
        if (args.cancel or args.cancel_only) and fixture["profile"] == "narrow" and fixture["rows"] == min(args.sizes):
            for phase in ("native-stage", "native-join", "export"):
                assert freeze_code(repository) == frozen
                measured = measure(root, fixture, right, CASES[0], phase)
                report["results"].append(measured)
                write_report(report_path, report)
                print(json.dumps({"rows": fixture["rows"], "profile": fixture["profile"], "cancel_phase": phase,
                                  "seconds": measured["worker_pipeline_seconds"]}), flush=True)
        preparation["partner_sha256_after"] = file_hash(right)
        assert preparation["partner_sha256_after"] == preparation["partner_sha256"]
        fixture["source_sha256_after"] = file_hash(Path(fixture["source"]))
        assert fixture["source_sha256_after"] == fixture["sha256"]
        if "manifest_path" in fixture:
            fixture["manifest_sha256_after"] = file_hash(Path(fixture["manifest_path"]))
            assert fixture["manifest_sha256_after"] == fixture["manifest_sha256_before"]
        right.unlink()
        preparation["owned_partner_deleted_after_full_verification"] = not right.exists()
        if fixture.get("owned_source"):
            Path(fixture["source"]).unlink()
            fixture["owned_source_deleted_after_full_verification"] = True
        write_report(report_path, report)
    report["provenance"]["code_sha256_after"] = freeze_code(repository)
    assert frozen == report["provenance"]["code_sha256_after"]
    report["provenance"]["code_unchanged_during_run"] = True
    report["finished_utc"] = datetime.now(UTC).isoformat()
    report["all_full_input_and_manifest_hashes_unchanged"] = True
    write_report(report_path, report)


if __name__ == "__main__":
    main()

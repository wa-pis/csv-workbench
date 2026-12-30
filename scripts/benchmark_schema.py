"""Measure copy-on-write document columns and complete Save in fresh workers.

PYTHONPATH=src .venv/bin/python scripts/benchmark_schema.py --cancel

Reuse immutable 5/20M typed-sort fixtures and a separate 4,096-column/32-row
fixture. Schema operations share source bindings and copy only sparse edits;
Save physically writes every effective row/column despite an active filter.
Independent verification reads every source/output record without application
parsers. Operation sampling excludes fixture generation, harness and verifier.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
from concurrent.futures import CancelledError, ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

from benchmark_search import TreeSampler
from benchmark_typed_sort import disk_usage, file_hash, fixture_path, generate, rss_bytes

NEW_ROW = 1 << 62


def quote(value):
    return b"" if value is None else b'"' + value.encode("utf-8").replace(b'"', b'""') + b'"'


def initial_patches(count):
    return {(0, 1): "patched Ω", (count // 2, 1): "", (count - 1, 1): None,
            (count - 2, -1): None, (NEW_ROW, 0): "appended", (NEW_ROW, 1): "inserted",
            (NEW_ROW, 4): "keep"}


def output_headers(headers):
    return [headers[0], "amount", *headers[3:], "snapshot", "new"]


def run_operation(args):
    from csv_workbench.core import (
        Cancellation,
        Selection,
        export_edited_csv,
        file_revision,
        read_columns,
    )
    from csv_workbench.edits import DiskEdits

    args.work.mkdir(parents=True, exist_ok=True)
    phases = []

    def measure(name, action):
        (args.work / "stage.json").write_text(json.dumps({"stage": name}))
        started = perf_counter()
        value = action()
        phases.append({"stage": name, "seconds": perf_counter() - started,
                       "worker_lifetime_rss_high_water_bytes": rss_bytes()})
        return value

    token = Cancellation()
    headers = measure("headers", lambda: read_columns(args.source, cancel=token))
    edits = DiskEdits().updated(initial_patches(args.rows).items(), cancel=token)
    before = edits.copy()
    duplicate = measure("duplicate", lambda: edits.schema_change(
        "duplicate", headers=headers, column=1, name="snapshot", cancel=token,
    ))
    edits = duplicate.after

    def reshape():
        result = edits.schema_change("rename", column=1, name="amount", cancel=token).after
        result = result.schema_change("add", name="new", default="", cancel=token).after
        return result.schema_change("delete", column=2, cancel=token).after

    edits = measure("rename-add-delete", reshape)
    edits = measure("later-original-edits", lambda: edits.updated(
        [((0, 1), "later"), ((args.rows - 1, 1), "last-changed"),
         ((NEW_ROW, 1), "later inserted")], cancel=token,
    ))
    assert edits[(0, len(headers) - 1)] == "patched Ω"
    assert edits[(args.rows - 1, len(headers) - 1)] is None
    assert edits[(NEW_ROW, len(headers) - 1)] == "inserted"
    assert edits.schema.headers == output_headers(headers)
    after = edits.copy()
    restored = measure("undo", before.copy)
    assert restored.schema is None and restored[(0, 1)] == "patched Ω"
    restored = measure("redo", after.copy)
    assert restored.schema == after.schema and restored[(0, 1)] == "later"
    history_disk, _ = disk_usage(edits.store.path.parent)
    destination = args.work / "saved.csv"
    # This explicit filtered/projection input must be ignored by Save.
    selection = Selection(filters=((headers[4], "keep"),), visible_columns=("snapshot",),
                          sort_column="amount", descending=True)
    written = measure("save-complete-document", lambda: export_edited_csv(
        args.source, destination, edits, file_revision(args.source), selection,
        save=True, cancel=token,
    ))
    assert written == args.rows
    edits.store.backup(args.work / "history.sqlite")
    report = {"phases": phases, "headers_before": headers, "headers_after": edits.schema.headers,
              "document_rows_written": written, "saved_bytes": destination.stat().st_size,
              "sparse_patch_count": len(edits), "edit_store_bytes_after_schema": history_disk,
              "snapshots": {"before": before.descriptor(), "after": after.descriptor(),
                            "undo": before.descriptor(), "redo": after.descriptor()},
              "worker_lifetime_rss_high_water_bytes": rss_bytes()}
    if args.cancel:
        report["cancellation"] = measure("cancel-active-save", lambda: cancel_save(args, edits, selection))
    report["worker_lifetime_rss_high_water_bytes"] = rss_bytes()
    (args.work / "operation.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report), flush=True)


def cancel_save(args, edits, selection):
    from csv_workbench.core import Cancellation, export_edited_csv, file_revision

    destination = args.work / "cancel.csv"
    destination.write_bytes(b"existing destination\n")
    token = Cancellation()
    started = perf_counter()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(export_edited_csv, args.source, destination, edits,
                             file_revision(args.source), selection, save=True, cancel=token)
        observed = 0
        trigger = None
        while not future.done() and perf_counter() - started < 180:
            for path in args.work.rglob("*"):
                try:
                    if path.is_file() and (path.name == "edited.csv" or path.suffix == ".tmp"):
                        size = path.stat().st_size
                        if size >= 2**20:
                            observed, trigger = size, path.name
                            break
                except FileNotFoundError:
                    pass
            if trigger is not None:
                break
            sleep(0.01)
        assert trigger is not None and not future.done(), "Save finished before an active-work cancellation"
        cancelled_at = perf_counter()
        token.cancel()
        try:
            future.result(timeout=60)
        except CancelledError:
            pass
        else:
            raise AssertionError("An actively cancelled Save published a result")
    assert destination.read_bytes() == b"existing destination\n"
    remaining = [str(path.relative_to(args.work)) for path in args.work.rglob("*")
                 if path.is_file() and (path.name == "edited.csv" or path.suffix == ".tmp")]
    assert not remaining, remaining
    return {"elapsed_until_cancel_seconds": cancelled_at - started,
            "cancel_to_completion_seconds": perf_counter() - cancelled_at,
            "observed_active_file": trigger, "observed_active_file_bytes": observed,
            "destination_unchanged": True, "unpublished_output_and_spill_removed": True}


def verify(args):
    """Independent byte-level oracle for fixtures with quoted, single-line fields."""
    started = perf_counter()
    report = json.loads((args.work / "operation.json").read_text())
    count = 0
    expected_hash = hashlib.sha256()
    patches = initial_patches(args.rows)
    with args.source.open("rb") as source, (args.work / "saved.csv").open("rb") as output:
        source_headers = next(source).rstrip(b"\r\n").split(b",")
        assert [field[1:-1].decode() for field in source_headers] == report["headers_before"]
        header = b",".join(quote(name) for name in output_headers(report["headers_before"])) + b"\r\n"
        assert next(output) == header
        expected_hash.update(header)
        physical = len(source_headers)
        for rid, raw in enumerate(source):
            assert rid < args.rows
            fields = raw.rstrip(b"\r\n").split(b",")
            assert len(fields) == physical and fields[0] == quote(str(rid))
            if rid == args.rows - 2:
                continue
            snapshot = quote(patches[rid, 1]) if (rid, 1) in patches else fields[1]
            amount = quote("later") if rid == 0 else quote("last-changed") if rid == args.rows - 1 else snapshot
            expected = b",".join([fields[0], amount, *fields[3:], snapshot, b'""']) + b"\r\n"
            actual = next(output, None)
            assert actual == expected, ("Full document mismatch", rid, expected[:100], actual)
            expected_hash.update(expected)
            count += 1
        assert rid + 1 == args.rows
        inserted = [quote("appended"), quote("later inserted"),
                    *[quote("keep") if i == 4 else b"" for i in range(3, physical)],
                    quote("inserted"), b'""']
        expected = b",".join(inserted) + b"\r\n"
        assert next(output) == expected and next(output, None) is None
        expected_hash.update(expected)
        count += 1
    assert count == args.rows == report["document_rows_written"]
    assert report["snapshots"]["before"] == report["snapshots"]["undo"]
    assert report["snapshots"]["after"] == report["snapshots"]["redo"]
    after = report["snapshots"]["after"]
    expected_patches = patches.copy()
    duplicate_id = next(column["id"] for column in after["schema"]["columns"] if column["name"] == "snapshot")
    expected_patches.update({(rid, duplicate_id): value for (rid, col), value in patches.items() if col == 1})
    expected_patches.update({(0, 1): "later", (args.rows - 1, 1): "last-changed", (NEW_ROW, 1): "later inserted"})
    with sqlite3.connect(args.work / "history.sqlite") as db:
        for descriptor, expected in ((report["snapshots"]["before"], patches), (after, expected_patches)):
            versions = json.dumps(descriptor["versions"])
            actual = {(rid, col): value for rid, col, value in db.execute('''
                SELECT rid,col,val FROM patches p JOIN (
                    SELECT rid,col,max(version) AS version FROM patches
                    WHERE version IN (SELECT value FROM json_each(?)) GROUP BY rid,col
                ) latest USING(version,rid,col) WHERE NOT missing
            ''', (versions,))}
            assert actual == expected
    print(json.dumps({"all_output_rows_verified": count, "all_output_cells_and_order_verified": True,
                      "independent_disk_history_verified": True,
                      "saved_sha256": expected_hash.hexdigest(),
                      "verification_seconds": perf_counter() - started,
                      "verifier_lifetime_rss_high_water_bytes": rss_bytes(),
                      "oracle": "complete source/output byte streams, independent sparse patches and SQLite generations; no application parser/query/value functions"}), flush=True)


def run_child(command, work, sample):
    log = work / ("operation.stdout" if sample else "verification.stdout")
    error = work / ("operation.stderr" if sample else "verification.stderr")
    with log.open("w") as stdout, error.open("w") as stderr:
        process = subprocess.Popen(command, stdout=stdout, stderr=stderr,
                                   env={**os.environ, "TMPDIR": str(work)})
        sampler = TreeSampler(process.pid)
        logical_peak = allocated_peak = scratch_peak = 0
        previous_stage = None
        while process.poll() is None:
            if sample:
                sampler.sample()
                logical, allocated = disk_usage(work)
                logical_peak, allocated_peak = max(logical_peak, logical), max(allocated_peak, allocated)
                destination = work / "saved.csv"
                try:
                    published = destination.stat().st_size
                except FileNotFoundError:
                    published = 0
                scratch_peak = max(scratch_peak, logical - published)
                try:
                    stage = json.loads((work / "stage.json").read_text())["stage"]
                    if stage != previous_stage:
                        print(json.dumps({"worker": work.name, "stage": stage}), flush=True)
                        previous_stage = stage
                except (FileNotFoundError, json.JSONDecodeError):
                    pass
            sleep(0.02)
    if process.returncode:
        raise RuntimeError(f"Worker failed ({process.returncode}):\n{log.read_text()}\n{error.read_text()}")
    metrics = {"sampled_peak_operation_working_logical_bytes": logical_peak,
               "sampled_peak_operation_working_allocated_bytes": allocated_peak,
               "sampled_peak_scratch_excluding_published_output_bytes": scratch_peak,
               "nominal_sampling_interval_ms": 20, **sampler.report()} if sample else {}
    return json.loads(log.read_text()), metrics


def wide_fixture(root):
    root.mkdir(parents=True, exist_ok=True)
    source = root / "schema-4096-columns.csv"
    headers = ["id", "integer", *[f"field{i}" for i in range(4094)]]
    with source.open("wb") as handle:
        handle.write(b",".join(quote(name) for name in headers) + b"\n")
        for rid in range(32):
            row = [str(rid), str(rid * 11), *[f"c{i}-{rid}" for i in range(4094)]]
            handle.write(b",".join(quote(value) for value in row) + b"\n")
    return {"profile": "4096-columns", "rows": 32, "source": str(source.resolve()),
            "bytes": source.stat().st_size, "sha256": file_hash(source)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-root", type=Path, default=Path("build/typed-sort"))
    parser.add_argument("--root", type=Path, default=Path("build/schema-bench"))
    parser.add_argument("--sizes", nargs="+", type=int, default=[5_000_000, 20_000_000])
    parser.add_argument("--profiles", nargs="+", choices=("narrow", "wide"), default=["narrow", "wide"])
    parser.add_argument("--cancel", action="store_true")
    parser.add_argument("--worker", choices=("operation", "verify"))
    parser.add_argument("--source", type=Path)
    parser.add_argument("--rows", type=int)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--output", type=Path, default=Path("openspec/changes/edit-csv-columns/schema-results.json"))
    args = parser.parse_args()
    if args.worker:
        return run_operation(args) if args.worker == "operation" else verify(args)
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    fixtures = []
    for count in args.sizes:
        if not all(fixture_path(args.fixture_root, count, profile).is_file() for profile in args.profiles):
            generate(args.fixture_root, count)
        for profile in args.profiles:
            path = fixture_path(args.fixture_root, count, profile).resolve()
            manifest = json.loads(path.with_suffix(".json").read_text())
            assert path.stat().st_size == manifest["bytes"] and file_hash(path) == manifest["sha256"]
            fixtures.append({**manifest, "source": str(path)})
    fixtures.append(wide_fixture(root))
    repository = Path(__file__).resolve().parents[1]
    report = {"created_utc": datetime.now(UTC).isoformat(), "platform": platform.platform(),
              "python": sys.version, "fixtures": fixtures, "free_disk_bytes_before": shutil.disk_usage(root).free,
              "packages": {name: importlib.metadata.version(name) for name in ("duckdb", "polars")},
              "provenance": {"script_sha256": file_hash(Path(__file__)),
                             "support_sha256": {name: file_hash(Path(__file__).with_name(name))
                                                for name in ("benchmark_search.py", "benchmark_typed_sort.py")},
                             "runtime_sha256": {name: file_hash(repository / "src/csv_workbench" / name)
                                                for name in ("schema.py", "edits.py", "core.py", "wide.py", "csv_lines.py")}},
              "method": "fresh sequential workers; 20ms process-tree and disk samples, worker lifetime ru_maxrss; fixture/harness/verifier excluded; single observations, no whole-process cap claim",
              "results": []}
    for fixture in fixtures:
        # Full output and DuckDB spill are temporary; never overwrite source fixtures.
        assert shutil.disk_usage(root).free > fixture["bytes"] * 3 + 2**30
        with TemporaryDirectory(prefix=f"{fixture['profile']}-{fixture['rows']}-", dir=root) as temporary:
            work = Path(temporary)
            command = [sys.executable, str(Path(__file__).resolve()), "--source", fixture["source"],
                       "--rows", str(fixture["rows"]), "--work", str(work)]
            cancel = args.cancel and fixture["rows"] >= 5_000_000
            operation, metrics = run_child([*command, "--worker", "operation", *(["--cancel"] if cancel else [])], work, True)
            verification, _ = run_child([*command, "--worker", "verify"], work, False)
            assert file_hash(Path(fixture["source"])) == fixture["sha256"]
            assert all(file_hash(repository / "src/csv_workbench" / name) == digest
                       for name, digest in report["provenance"]["runtime_sha256"].items()), "Runtime changed during measurements"
            result = {"profile": fixture["profile"], "rows": fixture["rows"], **operation, **metrics,
                      **verification, "source_sha256_unchanged": True}
            report["results"].append(result)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, indent=2) + "\n")
            print(json.dumps({"completed": fixture["profile"], "rows": fixture["rows"],
                              "save_seconds": next(item["seconds"] for item in result["phases"]
                                                   if item["stage"] == "save-complete-document"),
                              "verified_rows": verification["all_output_rows_verified"]}), flush=True)
    report["completed_utc"] = datetime.now(UTC).isoformat()
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()

"""Measure whole-view selection operations in a fresh macOS/Linux child per size."""

import argparse
import hashlib
import json
import os
import platform
import resource
import shutil
import subprocess
import sys
from concurrent.futures import CancelledError, ThreadPoolExecutor
from contextlib import closing
from dataclasses import asdict
from decimal import Decimal, localcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import perf_counter, sleep

from csv_workbench import selection_range
from csv_workbench.core import Cancellation, Selection, prepare_editable_result
from csv_workbench.edits import DiskEdits
from csv_workbench.selection_range import (
    VirtualRange,
    aggregate_range,
    count_view,
    export_range,
    fill_range,
)

FILL = "filled-ёж"
PREVIOUS = b"previous destination\n"


def sha256(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def generate(path, count):
    with path.open("wb") as handle:
        handle.write(b'"id","group","number","state"\r\n')
        for start in range(0, count, 10000):
            handle.writelines(
                f'"{i:010}","{"keep" if i % 2 == 0 else "gone"}","{i % 100}",'.encode()
                + (b"", b'""', '"ёж"'.encode())[i % 3] + b"\r\n"
                for i in range(start, min(start + 10000, count))
            )


def expected_export(count):
    """Independent byte oracle: selected state/number, effective descending ID order."""
    digest = hashlib.sha256(b'"state","number"\r\n')
    state = (b"", b'""', '"ёж"'.encode())[(count - 2) % 3]
    digest.update(state + b',"1000"\r\n')
    for end in range(count - 4, 0, -20000):
        digest.update(b"".join(
            (b"", b'""', '"ёж"'.encode())[rid % 3]
            + f',"{rid % 100}"\r\n'.encode()
            for rid in range(end, max(0, end - 20000), -2)
        ))
    digest.update(b'"","7"\r\n')
    return digest.hexdigest()


def worker(source, root, count):
    started, stages = perf_counter(), []
    source, root = Path(source), Path(root)
    status_path = root / "status.json"

    def phase(name):
        status_path.write_text(json.dumps({"phase": name, "elapsed": perf_counter() - started}))

    def measure(name, operation):
        phase(name)
        begin = perf_counter()
        value = operation()
        stages.append({"stage": name, "seconds": perf_counter() - begin,
                       "rss_high_water_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                       * (1 if sys.platform == "darwin" else 1024)})
        return value

    selected = count // 2
    selection = Selection(
        exact_filters=(("group", "equals", "keep"),), sort_column="id", descending=True,
        visible_columns=("id", "number", "state"), column_order=("number", "state", "id"),
    )
    edits = DiskEdits().updated([
        ((0, 1), "gone"), ((1, 1), "keep"), ((1, 2), "7"),
        ((count - 2, 0), "9999999999"), ((count - 2, 2), "1000"),
    ], cancel=Cancellation())
    snapshot, prepared = edits.copy(), None
    edit_root = Path(edits.store.scratch.name)
    all_cells = VirtualRange(0, selected - 1, ("number", "state"))
    column = VirtualRange(0, selected - 1, ("state",))
    try:
        prepared = measure("prepare_filtered_sorted_edited_view", lambda: prepare_editable_result(
            source, selection, snapshot, cancel=Cancellation(),
        ))
        count_result = measure("count_cached_view", lambda: count_view(
            source, selection, snapshot, result=prepared,
        ))
        assert count_result == selected
        headers, first, _ = prepared.page(0, limit=1)
        assert headers[1:] == ["number", "state", "id"]
        assert first == [(count - 2, "1000", (None, "", "ёж")[(count - 2) % 3], "9999999999")]
        assert prepared.page(selected - 1, limit=1)[1] == [(1, "7", "", "0000000001")]
        aggregate = measure("aggregate_entire_selected_view", lambda: aggregate_range(
            source, selection, snapshot, all_cells, result=prepared,
        ))
        nulls = (selected + 2) // 3 - 1
        empty = selected // 3 + 1
        total = Decimal(selected * 49 + 909)
        with localcontext() as context:
            context.prec = 38
            average = total / selected
        assert (aggregate.count, aggregate.numeric, aggregate.nulls, aggregate.empty, aggregate.skipped) == (
            selected * 2, selected, nulls, empty, selected - nulls - empty,
        )
        assert (aggregate.total, aggregate.average, aggregate.minimum, aggregate.maximum) == (total, average, 0, 1000)
        output = root / "output"
        output.mkdir()
        destination = output / "selected.csv"
        export_span = VirtualRange(0, selected - 1, ("state", "number"))
        assert measure("export_entire_selected_view", lambda: export_range(
            source, destination, selection, snapshot, export_span, result=prepared,
        )) == selected
        exported_hash = sha256(destination)
        assert exported_hash == expected_export(count), "The full export differs from the independent byte oracle"
        exported_bytes = destination.stat().st_size
        destination.unlink()

        batch = measure("fill_entire_selected_column", lambda: fill_range(
            source, selection, snapshot, column, FILL, result=prepared,
        ))
        assert len(batch) == selected and len(batch.after) == selected + 5
        assert batch.before == snapshot and snapshot == edits and len(edits) == 5
        # Check every written address without loading the millions of patches into Python.
        with edits.store.connection() as db:
            row = db.execute("""SELECT count(*),sum(col=3 AND val=? AND NOT missing),
                sum(rid=1 OR (rid>=2 AND rid<? AND rid%2=0)) FROM patches WHERE version=?""",
                (FILL, count, batch.after.versions[-1])).fetchone()
        assert row == (selected, selected, selected)
        undo = measure("undo_snapshot", batch.before.copy)
        redo = measure("redo_snapshot", batch.after.copy)
        assert undo == snapshot and len(undo) == 5 and len(redo) == selected + 5
        for rid in (1, 2, count // 2 // 2 * 2, count - 2):
            assert (rid, 3) not in undo and redo[(rid, 3)] == FILL
        assert (0, 3) not in redo

        phase("cancel_active_fill")
        token, active = Cancellation(), Event()
        real_rows, progress = selection_range._selected_rows, [0]

        def observed_rows(*args):
            with closing(real_rows(*args)) as rows:
                for index, row in enumerate(rows, 1):
                    progress[0] = index
                    if index >= 4096:
                        active.set()
                    yield row

        with edits.store.connection() as db:
            generations = db.execute("SELECT count(*) FROM versions").fetchone()[0]
        selection_range._selected_rows = observed_rows
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(fill_range, source, selection, snapshot, column,
                                     "cancelled-value", result=prepared, cancel=token)
                assert active.wait(30), "Fill did not consume its first committed-size input batch"
                sleep(0.05 if selected >= 100000 else 0.005)
                assert not future.done(), "Fill completed before active cancellation"
                cancelled_at, cancelled_after = perf_counter(), progress[0]
                token.cancel()
                try:
                    future.result(timeout=30)
                except CancelledError:
                    fill_cancel_seconds = perf_counter() - cancelled_at
                else:
                    raise AssertionError("Active fill was not cancelled")
        finally:
            selection_range._selected_rows = real_rows
        assert snapshot == edits and len(edits) == 5 and token.active is None
        with edits.store.connection() as db:
            assert db.execute("SELECT count(*) FROM versions").fetchone()[0] == generations
        assert redo[(count - 2, 3)] == FILL

        phase("cancel_active_export")
        destination.write_bytes(PREVIOUS)
        token = Cancellation()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(export_range, source, destination, selection, snapshot,
                                 export_span, result=prepared, cancel=token)
            deadline = perf_counter() + 30
            staging_bytes = 0
            while not future.done():
                for part in output.glob("csv-range-export-*/selection.csv"):
                    try:
                        staging_bytes = max(staging_bytes, part.stat().st_size)
                    except FileNotFoundError:
                        pass
                if staging_bytes >= 65536:
                    break
                assert perf_counter() < deadline, "Export did not write its first 64 KiB"
                sleep(0.005)
            assert not future.done(), "Export completed before active cancellation"
            cancelled_at = perf_counter()
            token.cancel()
            try:
                future.result(timeout=30)
            except CancelledError:
                export_cancel_seconds = perf_counter() - cancelled_at
            else:
                raise AssertionError("Active export was not cancelled")
        assert destination.read_bytes() == PREVIOUS and token.active is None
        assert list(output.iterdir()) == [destination]
        assert prepared.page(selected - 1, limit=1)[1] == [(1, "7", "", "0000000001")]
        report = {
            "status": "passed", "source_rows": count, "selected_rows": selected,
            "source_columns": 4, "aggregate_columns": ["number", "state"],
            "aggregate": asdict(aggregate), "stages": stages,
            "export_rows": selected, "export_bytes": exported_bytes, "export_sha256": exported_hash,
            "changed_cells": len(batch), "undo_cells": len(undo), "redo_cells": len(redo),
            "active_fill_cancel_seconds": fill_cancel_seconds,
            "fill_cancel_observed_selected_rows": cancelled_after,
            "fill_cancel_phase": "after >=4096 real selection rows; >=2048 patches inserted in the uncommitted transaction",
            "active_export_cancel_seconds": export_cancel_seconds,
            "export_cancel_observed_staging_bytes": staging_bytes,
            "existing_destination_unchanged": True, "cancelled_fill_snapshot_unchanged": True,
            "view_cache_still_usable": True,
            "rss_high_water_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            * (1 if sys.platform == "darwin" else 1024),
            "worker_total_seconds": perf_counter() - started,
        }
    finally:
        if prepared is not None:
            prepared.scratch.cleanup()
        edits.store._finalizer()
    report["cleanup_complete"] = not edit_root.exists() and not prepared.path.parent.exists()
    assert report["cleanup_complete"]
    print(json.dumps(report, default=str), flush=True)


def temporary_bytes(scratch, output):
    size = 0
    for base in (scratch, *(output.glob("csv-range-export-*") if output.exists() else ())):
        for directory, _, names in os.walk(base):
            for name in names:
                try:
                    size += (Path(directory) / name).stat().st_size
                except FileNotFoundError:
                    pass
    return size


def run(count, report_dir):
    if count < 50000 or count % 100:
        raise ValueError("Use a multiple of 100, at least 50000 rows, for the deterministic oracle.")
    if shutil.disk_usage(report_dir.parent).free < 8 * 2**30:
        raise OSError("At least 8 GiB of free disk is required for input, cache and edit snapshots.")
    with TemporaryDirectory(prefix=f"csv-virtual-benchmark-{count}-") as temporary:
        root = Path(temporary)
        source, scratch = root / "input.csv", root / "scratch"
        scratch.mkdir()
        print(f"Generating {count:,} source rows", flush=True)
        generate(source, count)
        source_hash = sha256(source)
        paths = ("core.py", "selection_range.py", "aggregate.py", "edits.py", "wide.py")
        runtime = {name: sha256(Path(__file__).resolve().parents[1] / "src/csv_workbench" / name)
                   for name in paths}
        benchmark_hash = sha256(Path(__file__))
        process = subprocess.Popen(
            [sys.executable, __file__, "--worker", str(source), str(root), str(count)],
            env={**os.environ, "TMPDIR": str(scratch)}, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True,
        )
        peak, started, previous_phase, heartbeat = 0, perf_counter(), "", 0.0
        while process.poll() is None:
            scan = perf_counter()
            peak = max(peak, temporary_bytes(scratch, root / "output"))
            scan_seconds = perf_counter() - scan
            try:
                phase = json.loads((root / "status.json").read_text())["phase"]
            except (FileNotFoundError, json.JSONDecodeError):
                phase = "starting"
            if phase != previous_phase or perf_counter() - heartbeat >= 30:
                print(f"{count:,}: {phase}, elapsed {perf_counter() - started:.1f}s, "
                      f"sampled temporary peak {peak / 2**20:.1f} MiB", flush=True)
                previous_phase, heartbeat = phase, perf_counter()
            if perf_counter() - started > 1800:
                process.terminate()
                break
            sleep(max(0.1, scan_seconds * 9))
        stdout, stderr = process.communicate(timeout=30)
        unchanged = sha256(source) == source_hash
        report = json.loads(stdout) if process.returncode == 0 else {
            "status": "failed", "source_rows": count, "returncode": process.returncode,
            "stderr": stderr[-8000:], "stdout": stdout[-8000:],
        }
        runtime_unchanged = all(
            sha256(Path(__file__).resolve().parents[1] / "src/csv_workbench" / name) == digest
            for name, digest in runtime.items()
        )
        report.update(
            source_bytes=source.stat().st_size, source_sha256=source_hash, source_unchanged=unchanged,
            sampled_temporary_peak_bytes=peak,
            temporary_scope="worker TMPDIR + atomic export staging; excludes input and final export destinations",
            temporary_sampling="observed peak; adaptive interval max(0.1s, previous_scan_seconds*9)",
            temporary_cleanup_complete=not any(scratch.iterdir()),
            python=platform.python_version(), platform=platform.platform(),
            rss_method="resource.ru_maxrss: bytes on macOS, KiB*1024 elsewhere; stage values are cumulative high-water marks",
            fresh_process_per_size=True, duckdb_memory_limit="512MiB (not a process RSS limit)",
            runtime_sha256=runtime, runtime_unchanged_during_measurement=runtime_unchanged,
            benchmark_sha256=benchmark_hash,
        )
        if not unchanged or not report["temporary_cleanup_complete"] or not runtime_unchanged:
            report["original_status"] = report["status"]
            report["status"] = "failed"
        report_dir.mkdir(parents=True, exist_ok=True)
        target = report_dir / f"{count}.json"
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        print(f"Report: {target} ({report['status']})", flush=True)
        assert report["status"] == "passed", report


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        worker(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("report", type=Path)
        parser.add_argument("--rows", type=int, nargs="+", default=[5_000_000, 20_000_000])
        arguments = parser.parse_args()
        arguments.report.mkdir(parents=True, exist_ok=True)
        for row_count in arguments.rows:
            run(row_count, arguments.report)

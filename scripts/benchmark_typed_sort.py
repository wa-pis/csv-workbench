"""Reproducible, non-Qt typed-sort measurements in fresh macOS/Linux processes.

Run with PYTHONPATH=src .venv/bin/python scripts/benchmark_typed_sort.py.
Fixtures/results live under ignored build/typed-sort. Every operation uses disk
edits, filters the entire input, retains raw strings, and uses the application's
512 MiB DuckDB budget. Whole-process RSS is deliberately not called engine RAM.
Verification runs in another process and visits every output row: independent
Python Decimal/date ordering, exact raw cells, filter membership, unique source
IDs and a complete selected-row count. A compact bitmap bounds verifier memory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import resource
import shutil
import subprocess
import sys
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

HEADERS = ("id", "integer", "number", "date", "bucket")
DATES = tuple((date(2000, 1, 1) + timedelta(days=i)).isoformat() for i in range(8000))
CASES = {
    "narrow-text": ("narrow", (("integer", False),), ()),
    "narrow-integer": ("narrow", (("integer", True),), (("integer", "integer"),)),
    "narrow-number": ("narrow", (("number", False),), (("number", "number"),)),
    "wide-text": ("wide", (("date", False),), ()),
    "wide-date": ("wide", (("date", True),), (("date", "date"),)),
    "wide-multikey": (
        "wide", (("integer", False), ("number", True), ("date", False)),
        (("integer", "integer"), ("number", "number"), ("date", "date")),
    ),
}


def raw_row(rid: int, count: int, wide: bool) -> tuple:
    integer_value = (count - rid) * 37 % 1_000_003 - 500_001
    integer = str(integer_value)
    if rid % 3 == 0:
        integer = ("-" if integer_value < 0 else "+") + "00" + str(abs(integer_value))
    integer = {0: None, 1: "", 2: "bad-ёж"}.get(rid % 10007, integer)
    cents = rid * 7919 % 1_000_003 - 500_001
    absolute = abs(cents)
    fraction = f"{absolute // 100}.{absolute % 100:02d}"
    number = (
        f"{cents}e-2" if rid % 4 == 0 else
        ("-" if cents < 0 else "+") + fraction if rid % 4 == 1 else
        ("-" if cents < 0 else "") + "0" + fraction if rid % 4 == 2 else
        ("-" if cents < 0 else "") + fraction
    )
    number = {0: None, 1: "", 2: "NaN", 3: "bad-ёж"}.get(rid % 10009, number)
    day = {0: None, 1: "", 2: "2023-02-29", 3: "not-a-date"}.get(
        rid % 10037, DATES[rid * 31 % 8000],
    )
    row = (str(rid), integer, number, day, "keep" if rid % 2 == 0 else "drop")
    if wide:
        # 256 bytes per row with 16-byte distinct prefixes (not one constant blob).
        row += (f"{rid * 2654435761:016x}"[-16:] * 16,)
    return row


def patches(count: int) -> dict:
    return {
        (0, 1): "10000000", (1, 4): "keep", (1, 1): "-20000000",
        (2, 4): "drop", (3, 4): "keep", (3, 1): "0007",
        (3, 2): "+7.000", (3, 3): "2001-01-01",
        (4, 1): "invalid-edited", (4, 2): None, (4, 3): "",
        (count - 1, 4): "keep", (count - 1, 1): "-30000000",
        (count - 1, 2): "1e10", (count - 1, 3): "1990-01-01",
        (count - 2, 2): "-9.5e9", (count - 2, 3): "2050-12-31",
    }


def edited_row(rid: int, count: int, wide: bool, edits: dict) -> tuple:
    row = list(raw_row(rid, count, wide))
    for column in range(len(row)):
        if (rid, column) in edits:
            row[column] = edits[rid, column]
    return tuple(row)


def csv_line(row: tuple) -> bytes:
    return (",".join("" if value is None else '"' + value.replace('"', '""') + '"'
                     for value in row) + "\n").encode("utf-8")


def file_hash(source: Path) -> str:
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        while chunk := stream.read(8 * 2**20):
            digest.update(chunk)
    return digest.hexdigest()


def fixture_path(root: Path, count: int, profile: str) -> Path:
    return root / f"typed-sort-{profile}-{count}.csv"


def generate(root: Path, count: int) -> list[dict]:
    sources = [fixture_path(root, count, profile) for profile in ("narrow", "wide")]
    manifests = [source.with_suffix(".json") for source in sources]
    if all(source.exists() and manifest.exists() for source, manifest in zip(sources, manifests)):
        return [json.loads(manifest.read_text()) for manifest in manifests]
    started = perf_counter()
    root.mkdir(parents=True, exist_ok=True)
    digests = [hashlib.sha256(), hashlib.sha256()]
    with sources[0].open("wb") as narrow, sources[1].open("wb") as wide:
        for index, (stream, header) in enumerate(((narrow, HEADERS), (wide, HEADERS + ("payload",)))):
            block = csv_line(header)
            stream.write(block)
            digests[index].update(block)
        for start in range(0, count, 10_000):
            narrow_rows, wide_rows = [], []
            for rid in range(start, min(start + 10_000, count)):
                row = raw_row(rid, count, True)
                narrow_rows.append(csv_line(row[:-1]))
                wide_rows.append(csv_line(row))
            for index, (stream, rows) in enumerate(((narrow, narrow_rows), (wide, wide_rows))):
                block = b"".join(rows)
                stream.write(block)
                digests[index].update(block)
    results = []
    for profile, source, digest, manifest in zip(("narrow", "wide"), sources, digests, manifests):
        result = {"profile": profile, "rows": count, "source": str(source.resolve()),
                  "bytes": source.stat().st_size, "sha256": digest.hexdigest(),
                  "generation_seconds_for_both_profiles": perf_counter() - started,
                  "payload_bytes": 256 if profile == "wide" else 0}
        manifest.write_text(json.dumps(result, indent=2) + "\n")
        results.append(result)
    return results


def rss_bytes() -> int:
    maximum = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return maximum if sys.platform == "darwin" else maximum * 1024


def disk_usage(root: Path) -> tuple[int, int]:
    logical, allocated = 0, 0
    def scan(directory):
        nonlocal logical, allocated
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            scan(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            info = entry.stat(follow_symlinks=False)
                            logical += info.st_size
                            allocated += getattr(info, "st_blocks", 0) * 512
                    except FileNotFoundError:
                        pass
        except FileNotFoundError:
            pass
    scan(root)
    return logical, allocated


def active_spill(root: Path) -> Path | None:
    for candidate in root.rglob("duckdb_temp_storage*"):
        try:
            if candidate.is_file() and candidate.stat().st_size:
                return candidate
        except FileNotFoundError:
            pass
    return None


def make_selection(case: str):
    from csv_workbench.core import Selection
    _, keys, types = CASES[case]
    return Selection(exact_filters=(("bucket", "equals", "keep"),),
                     sort_column=keys[0][0], descending=keys[0][1],
                     extra_sort=keys[1:], sort_types=types)


def worker(args):
    from concurrent.futures import ThreadPoolExecutor

    from csv_workbench.core import (
        Cancellation,
        CancelledError,
        Selection,
        prepare_editable_result,
        read_editable_page,
    )
    from csv_workbench.edits import DiskEdits
    edits = DiskEdits().updated(patches(args.rows).items(), cancel=Cancellation())
    token = Cancellation()
    selection = make_selection(args.case)
    started = perf_counter()
    try:
        if args.worker == "sort":
            result = prepare_editable_result(args.source, selection, edits, cancel=token)
            elapsed, maximum_rss = perf_counter() - started, rss_bytes()
            result_bytes = result.path.stat().st_size
            shutil.move(result.path, args.output)
            result.scratch.cleanup()
            report = {"seconds": elapsed, "peak_process_rss_bytes": maximum_rss,
                      "result_bytes": result_bytes, "duckdb_memory_limit": "512MiB"}
        else:
            temporary = Path(os.environ["TMPDIR"])
            edit_root = Path(edits.store.scratch.name)
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(prepare_editable_result, args.source, selection, edits, cancel=token)
                spill = None
                while not future.done() and perf_counter() - started < 180:
                    spill = active_spill(temporary)
                    if spill is not None and token.active is not None:
                        break
                    sleep(0.01)
                if spill is None or future.done():
                    if not future.done():
                        token.cancel()
                    else:
                        result = future.result()
                        result.scratch.cleanup()
                    raise AssertionError("Cancellation was not exercised during actual sort spill")
                spill_bytes = spill.stat().st_size
                cancel_started = perf_counter()
                token.cancel()
                try:
                    result = future.result(timeout=30)
                except CancelledError:
                    pass
                else:
                    result.scratch.cleanup()
                    raise AssertionError("Cancelled sort published a result")
                cancelled_seconds = perf_counter() - cancel_started
            leftovers = [str(p.relative_to(temporary)) for p in temporary.iterdir() if p != edit_root]
            if leftovers:
                raise AssertionError(f"Cancelled sort left temporary files: {leftovers}")
            assert dict(edits.items()) == patches(args.rows)
            _, retry, _ = read_editable_page(
                args.source, 0, Selection(), edits, cancel=Cancellation(), limit=2,
            )
            assert retry == [(rid, *edited_row(rid, args.rows, True, patches(args.rows)))
                             for rid in range(2)]
            report = {"seconds_until_actual_sort_spill": cancel_started - started,
                      "cancel_seconds": cancelled_seconds, "spill_bytes_at_cancel": spill_bytes,
                      "peak_process_rss_bytes": rss_bytes(), "cleanup_verified": True,
                      "edit_snapshot_unchanged": True, "navigation_after_cancel_verified": True,
                      "cancellation_phase": "active DuckDB ORDER BY with nonempty spill file",
                      "duckdb_memory_limit": "512MiB"}
    finally:
        edits.store._finalizer()
    print(json.dumps(report), flush=True)


def parsed_key(value, kind):
    if kind == "text":
        return (1, "") if value is None else (0, value)
    if value is None:
        return 3, ""
    if value == "":
        return 2, ""
    try:
        if kind == "integer":
            # int() accepts whitespace and Unicode digits: constrain the oracle grammar.
            stripped = value[1:] if value[:1] in ("+", "-") else value
            if not stripped or any(c not in "0123456789" for c in stripped):
                raise ValueError()
            parsed = int(value)
        elif kind == "number":
            if not re.fullmatch(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?", value):
                raise ValueError()
            parsed = Decimal(value)
            if not parsed.is_finite() or not math.isfinite(float(value)):
                raise ValueError()
        else:
            if len(value) != 10 or value[4] != "-" or value[7] != "-":
                raise ValueError()
            parsed = date.fromisoformat(value)
        return 0, parsed
    except (ValueError, InvalidOperation):
        return 1, value


def compare_keys(previous, current, specifications):
    for left, right, (_, descending, kind) in zip(previous, current, specifications):
        if left[0] != right[0]:
            return -1 if left[0] < right[0] else 1
        if left[1] != right[1]:
            comparison = -1 if left[1] < right[1] else 1
            return -comparison if descending and (kind == "text" or left[0] == 0) else comparison
    return 0


def verify(args):
    import duckdb
    started = perf_counter()
    profile, keys, types = CASES[args.case]
    headers = HEADERS + (("payload",) if profile == "wide" else ())
    kinds = dict(types)
    specifications = [(headers.index(column), descending, kinds.get(column, "text"))
                      for column, descending in keys]
    edits = patches(args.rows)
    seen = bytearray((args.rows + 7) // 8)
    previous, previous_rid, count = None, None, 0
    first, last = None, None
    with duckdb.connect(config={"memory_limit": "512MiB", "threads": 2}) as connection:
        cursor = connection.execute("SELECT * FROM read_parquet(?)", [str(args.output)])
        assert [item[0] for item in cursor.description][1:] == list(headers)
        while batch := cursor.fetchmany(8192):
            for record in batch:
                rid, row = record[0], record[1:]
                if not 0 <= rid < args.rows:
                    raise AssertionError(f"Invalid source row {rid}")
                mask, index = 1 << (rid % 8), rid // 8
                if seen[index] & mask:
                    raise AssertionError(f"Duplicate source row {rid}")
                seen[index] |= mask
                expected = edited_row(rid, args.rows, profile == "wide", edits)
                if row != expected or row[4] != "keep":
                    raise AssertionError(f"Incorrect raw cells/filter membership at row {rid}")
                current = tuple(parsed_key(row[column], kind) for column, _, kind in specifications)
                if previous is not None:
                    comparison = compare_keys(previous, current, specifications)
                    if comparison > 0 or (comparison == 0 and previous_rid >= rid):
                        raise AssertionError(f"Out of order: source rows {previous_rid}, {rid}")
                previous, previous_rid = current, rid
                first = rid if first is None else first
                last, count = rid, count + 1
    # Membership + unique IDs + exact expected cardinality imply a full permutation.
    if count != args.rows // 2 + 2:
        raise AssertionError(f"Missing selected rows: {count} != {args.rows // 2 + 2}")
    print(json.dumps({"verified_all_rows": count, "first_source_row": first,
                      "last_source_row": last, "verification_seconds": perf_counter() - started,
                      "verifier_peak_process_rss_bytes": rss_bytes(),
                      "oracle": "independent Python Decimal/date + exact raw cells + source-ID bitmap"}), flush=True)


def run_child(command, temporary: Path, sample: bool) -> tuple[dict, dict]:
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, env={**os.environ, "TMPDIR": str(temporary)})
    peak_logical, peak_allocated, samples = 0, 0, 0
    while process.poll() is None:
        if sample:
            logical, allocated = disk_usage(temporary)
            peak_logical, peak_allocated = max(peak_logical, logical), max(peak_allocated, allocated)
            samples += 1
        sleep(0.02)
    stdout, stderr = process.communicate()
    if sample:
        logical, allocated = disk_usage(temporary)
        peak_logical, peak_allocated = max(peak_logical, logical), max(peak_allocated, allocated)
    if process.returncode:
        raise RuntimeError(f"Worker failed ({process.returncode}):\n{stdout}\n{stderr}")
    return json.loads(stdout), {"peak_temporary_logical_bytes": peak_logical,
                               "peak_temporary_allocated_bytes": peak_allocated,
                               "disk_sampling_interval_ms": 20, "disk_samples": samples}


def measure(root: Path, count: int, case: str, cancellation=False) -> dict:
    profile = CASES[case][0]
    source = fixture_path(root, count, profile).resolve(strict=True)
    with TemporaryDirectory(prefix="measure-", dir=root) as scratch:
        temporary = Path(scratch)
        output = temporary / "retained-result.parquet"
        common = [sys.executable, str(Path(__file__).resolve()), "--rows", str(count),
                  "--case", case, "--source", str(source), "--output", str(output)]
        operation, sampled = run_child([*common, "--worker", "cancel" if cancellation else "sort"],
                                       temporary, True)
        result = {"rows": count, "profile": profile, "case": case,
                  "operation": "active-cancellation" if cancellation else "sort", **operation, **sampled}
        if not cancellation:
            verification, _ = run_child([*common, "--worker", "verify"], temporary, False)
            result.update(verification)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("build/typed-sort"))
    parser.add_argument("--sizes", nargs="+", type=int, default=[5_000_000, 20_000_000])
    parser.add_argument("--cases", nargs="+", choices=CASES, default=list(CASES))
    parser.add_argument("--generate-only", action="store_true")
    parser.add_argument("--cancel", action="store_true", help="Also cancel a wide multikey sort per size")
    parser.add_argument("--worker", choices=("sort", "cancel", "verify"))
    parser.add_argument("--rows", type=int)
    parser.add_argument("--case", choices=CASES)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.worker:
        return verify(args) if args.worker == "verify" else worker(args)
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    manifest = [item for size in args.sizes for item in generate(root, size)]
    print(json.dumps({"fixtures": manifest}), flush=True)
    if args.generate_only:
        return
    report_path = root / "results.json"
    import duckdb
    import polars

    report = {"platform": platform.platform(), "python": sys.version,
              "duckdb": duckdb.__version__, "polars": polars.__version__, "fixtures": manifest,
              "schemas": {"narrow": list(HEADERS), "wide": list(HEADERS) + ["payload"]},
              "filter": "bucket equals keep, applied after unsaved edits; approximately 50%",
              "unsaved_edit_cells": len(patches(args.sizes[0])),
              "temporary_disk_scope": "all operation-owned edit/staging/spill/result files; source excluded",
              "measurement": "fresh non-Qt process per operation; verification excluded from sort timing/RSS",
              "results": []}
    for size in args.sizes:
        for case in args.cases:
            result = measure(root, size, case)
            report["results"].append(result)
            report_path.write_text(json.dumps(report, indent=2) + "\n")
            print(json.dumps(result), flush=True)
        if args.cancel:
            result = measure(root, size, "wide-multikey", cancellation=True)
            report["results"].append(result)
            report_path.write_text(json.dumps(report, indent=2) + "\n")
            print(json.dumps(result), flush=True)
    for fixture in manifest:
        if file_hash(Path(fixture["source"])) != fixture["sha256"]:
            raise AssertionError(f"Source changed: {fixture['source']}")
    report["all_source_sha256_unchanged"] = True
    report_path.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()

"""Measure whole-file operator filters in fresh, non-Qt worker processes.

PYTHONPATH=src .venv/bin/python scripts/benchmark_filter_ops.py --cancel

Existing build/typed-sort inputs are read-only. Missing inputs are generated in
this benchmark's own ignored directory. Verification is separate from operation
timing/RSS and visits every result row, then every expected source ID. Numeric
predicates/order use independent Python int/Decimal/date rules. A source-ID
bitmap bounds verifier memory; date-frequency oracles have only ~8,000 keys.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

from benchmark_typed_sort import (
    HEADERS,
    active_spill,
    compare_keys,
    disk_usage,
    edited_row,
    file_hash,
    fixture_path,
    generate,
    parsed_key,
    patches,
    rss_bytes,
)

# (column, operator, independent value type, lower/single operand, upper operand)
CASES = {
    "narrow-number-and-sort": {
        "profile": "narrow", "operation": "sort", "match_any": False,
        "filters": (("bucket", "EE"),),
        "rules": (("number", "between", "number", "-2500", "2500"),
                  ("integer", "gte", "integer", "-500000", None),
                  ("bucket", "starts_with", "text", "k", None)),
        "sort": (("number", False, "number"), ("integer", True, "integer")),
    },
    "wide-date-or-sort": {
        "profile": "wide", "operation": "sort", "match_any": True,
        "value_filters": (("bucket", ("keep",)),),
        "rules": (("date", "between", "date", "2005-01-01", "2015-12-31"),
                  ("integer", "lt", "integer", "-450000", None),
                  ("integer", "is_null", "integer", None, None)),
        "sort": (("integer", False, "integer"), ("number", True, "number")),
    },
    "narrow-unique-date": {
        "profile": "narrow", "operation": "unique", "match_any": True,
        "rules": (("number", "gte", "number", "0", None),
                  ("number", "is_empty", "number", None, None),
                  ("integer", "is_null", "integer", None, None)),
        "sort": (), "distinct": "date",
    },
    "wide-export": {
        "profile": "wide", "operation": "export", "match_any": False,
        "rules": (("integer", "between", "integer", "-500000", "500000"),
                  ("bucket", "ends_with", "text", "eep", None)),
        "sort": (("integer", False, "integer"), ("date", True, "date")),
    },
    "wide-active-cancel": {
        "profile": "wide", "operation": "cancel", "match_any": False,
        "rules": (("id", "gte", "integer", "0", None),),
        "sort": (("number", False, "number"), ("integer", True, "integer")),
    },
}
REGULAR_CASES = tuple(name for name, case in CASES.items() if case["operation"] != "cancel")


def make_selection(case_name):
    from csv_workbench.core import Selection

    case = CASES[case_name]
    keys = tuple((column, descending) for column, descending, _ in case["sort"])
    return Selection(
        filters=case.get("filters", ()), value_filters=case.get("value_filters", ()),
        match_any=case["match_any"], operator_filters=case["rules"],
        sort_column=keys[0][0] if keys else None,
        descending=keys[0][1] if keys else False, extra_sort=keys[1:],
        sort_types=tuple((column, kind) for column, _, kind in case["sort"]),
    )


def independent_predicate(case):
    """Compile only the Python oracle; do not import application filter logic."""
    prepared = []
    for column, operator, kind, operand, upper in case["rules"]:
        left = None if operand is None else parsed_key(operand, kind)[1]
        right = None if upper is None else parsed_key(upper, kind)[1]
        prepared.append((HEADERS.index(column), operator, kind, left, right))
    legacy = tuple((HEADERS.index(column), needle.lower())
                   for column, needle in case.get("filters", ()))
    value_lists = tuple((HEADERS.index(column), set(values))
                        for column, values in case.get("value_filters", ()))

    def predicate(row):
        matches = [row[column] is not None and needle in row[column].lower()
                   for column, needle in legacy]
        for column, operator, kind, left, right in prepared:
            raw = row[column]
            if operator == "is_null":
                match = raw is None
            elif operator == "is_not_null":
                match = raw is not None
            elif operator == "is_empty":
                match = raw == ""
            elif operator == "is_not_empty":
                match = raw is not None and raw != ""
            elif raw is None:
                match = False
            elif kind == "text":
                if operator == "contains":
                    match = left.lower() in raw.lower()
                elif operator == "not_contains":
                    match = left.lower() not in raw.lower()
                elif operator == "starts_with":
                    match = raw.lower().startswith(left.lower())
                elif operator == "ends_with":
                    match = raw.lower().endswith(left.lower())
                else:
                    match = raw == left if operator == "equals" else raw != left
            else:
                group, value = parsed_key(raw, kind)
                if group != 0:
                    match = False
                elif operator == "between":
                    match = left <= value <= right
                elif operator == "gt":
                    match = value > left
                elif operator == "gte":
                    match = value >= left
                elif operator == "lt":
                    match = value < left
                elif operator == "lte":
                    match = value <= left
                else:
                    match = value == left if operator == "equals" else value != left
            matches.append(match)
        joined = any(matches) if case["match_any"] else all(matches)
        return joined and all(row[column] in values for column, values in value_lists)

    return predicate


def worker(args):
    from concurrent.futures import ThreadPoolExecutor

    from csv_workbench.core import (
        Cancellation,
        CancelledError,
        Selection,
        export_edited_csv,
        file_revision,
        prepare_editable_result,
        read_editable_page,
    )
    from csv_workbench.edits import DiskEdits

    case = CASES[args.case]
    edit_values = patches(args.rows)
    edits = DiskEdits().updated(edit_values.items(), cancel=Cancellation())
    token, selection = Cancellation(), make_selection(args.case)
    started = perf_counter()
    try:
        if case["operation"] == "cancel":
            temporary = Path(os.environ["TMPDIR"])
            edit_root = Path(edits.store.scratch.name)
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(prepare_editable_result, args.source, selection, edits, cancel=token)
                spill = None
                while not future.done() and perf_counter() - started < 240:
                    spill = active_spill(temporary)
                    if spill is not None and token.active is not None:
                        break
                    sleep(0.01)
                if spill is None or future.done():
                    if not future.done():
                        token.cancel()
                    else:
                        future.result().scratch.cleanup()
                    raise AssertionError("Cancellation did not reach active DuckDB sort spill")
                observed_spill_bytes = spill.stat().st_size
                cancel_started = perf_counter()
                token.cancel()
                try:
                    result = future.result(timeout=30)
                except CancelledError:
                    pass
                else:
                    result.scratch.cleanup()
                    raise AssertionError("Cancelled operation published a result")
                cancel_seconds = perf_counter() - cancel_started
            cancellation_rss = rss_bytes()
            leftovers = [str(path.relative_to(temporary)) for path in temporary.iterdir()
                         if path != edit_root]
            if leftovers:
                raise AssertionError(f"Cancellation left scratch files: {leftovers}")
            assert dict(edits.items()) == edit_values
            navigation_started = perf_counter()
            _, retry, _ = read_editable_page(
                args.source, 0, Selection(), edits, cancel=Cancellation(), limit=2,
            )
            assert retry == [(rid, *edited_row(rid, args.rows, True, edit_values))
                             for rid in range(2)]
            # Retry a query after interruption with a fresh token, beyond the first page.
            _, tail, _ = read_editable_page(
                args.source, args.rows - 2, Selection(), edits,
                cancel=Cancellation(), limit=2,
            )
            assert tail == [(rid, *edited_row(rid, args.rows, True, edit_values))
                            for rid in range(args.rows - 2, args.rows)]
            assert dict(edits.items()) == edit_values
            assert not [path for path in temporary.iterdir() if path != edit_root]
            report = {"seconds_until_actual_sort_spill": cancel_started - started,
                      "cancel_seconds": cancel_seconds,
                      "spill_bytes_observed_at_cancel": observed_spill_bytes,
                      "peak_process_rss_at_cancel_bytes": cancellation_rss,
                      "peak_process_rss_bytes": rss_bytes(),
                      "followup_navigation_seconds": perf_counter() - navigation_started,
                      "cleanup_verified": True, "edit_snapshot_unchanged": True,
                      "navigation_and_tail_retry_after_cancel_verified": True,
                      "cancellation_phase": "active DuckDB ORDER BY with nonempty spill file"}
        elif case["operation"] == "export":
            exported = export_edited_csv(
                args.source, args.output, edits, file_revision(args.source), selection,
                cancel=token,
            )
            report = {"seconds": perf_counter() - started,
                      "peak_process_rss_bytes": rss_bytes(),
                      "exported_rows": exported, "result_bytes": args.output.stat().st_size}
        else:
            result = prepare_editable_result(
                args.source, selection, edits, cancel=token, distinct=case.get("distinct"),
            )
            elapsed, maximum_rss = perf_counter() - started, rss_bytes()
            result_bytes = result.path.stat().st_size
            shutil.move(result.path, args.output)
            result.scratch.cleanup()
            report = {"seconds": elapsed, "peak_process_rss_bytes": maximum_rss,
                      "result_bytes": result_bytes}
        report.update({"duckdb_memory_limit": "512MiB", "duckdb_threads": 2,
                       "unique_grouping_and_final_sort_memory_limit":
                       "128MiB per phase" if case["operation"] == "unique" else None})
    finally:
        edits.store._finalizer()
    print(json.dumps(report), flush=True)


def csv_records(path):
    """Independent decoder for our generated plain, single-line CSV values.

    These fixtures/patches have no embedded delimiter, quote, CR, or LF. Check
    that invariant before decoding, retaining bare NULL versus quoted empty.
    Python 3.12's csv.reader does not yet decode QUOTE_NOTNULL on input.
    """
    with path.open(encoding="utf-8", newline="") as stream:
        for line in stream:
            fields = line.rstrip("\r\n").split(",")
            row = []
            for field in fields:
                if not field:
                    row.append(None)
                elif field.startswith('"') and field.endswith('"'):
                    value = field[1:-1]
                    assert '"' not in value, "Fixture needs a general nullable CSV decoder"
                    row.append(value)
                else:
                    assert all(char not in field for char in '\r\n"')
                    row.append(field)
            yield tuple(row)


def verify(args):
    import duckdb

    case, edits = CASES[args.case], patches(args.rows)
    wide = case["profile"] == "wide"
    headers = HEADERS + (("payload",) if wide else ())
    predicate = independent_predicate(case)
    specifications = tuple((headers.index(column), descending, kind)
                           for column, descending, kind in case["sort"])
    started = perf_counter()
    expected_count = 0
    if case["operation"] == "unique":
        expected = Counter()
        column = headers.index(case["distinct"])
        for rid in range(args.rows):
            row = edited_row(rid, args.rows, False, edits)
            if predicate(row):
                expected[row[column]] += 1
                expected_count += 1
        previous, groups = None, 0
        with duckdb.connect(config={"memory_limit": "512MiB", "threads": 2}) as connection:
            cursor = connection.execute("SELECT * FROM read_parquet(?)", [str(args.output)])
            assert [item[0] for item in cursor.description] == ["Value", "Frequency"]
            while batch := cursor.fetchmany(8192):
                for value, frequency in batch:
                    assert frequency == expected.pop(value), (value, frequency)
                    current = parsed_key(value, "text")
                    assert previous is None or previous < current
                    previous, groups = current, groups + 1
        assert not expected, "Missing unique values"
        report = {"verified_unique_groups": groups, "verified_frequency_sum": expected_count,
                  "oracle": "independent Python predicate + complete raw-date Counter"}
    else:
        seen = bytearray((args.rows + 7) // 8)
        previous, previous_rid, count = None, None, 0
        first, last = None, None
        connection = None
        if case["operation"] == "export":
            iterator = csv_records(args.output)
            assert next(iterator) == headers
        else:
            connection = duckdb.connect(config={"memory_limit": "512MiB", "threads": 2})
            cursor = connection.execute("SELECT * FROM read_parquet(?)", [str(args.output)])
            assert [item[0] for item in cursor.description][1:] == list(headers)

            def records():
                while batch := cursor.fetchmany(8192):
                    yield from batch

            iterator = records()
        try:
            for record in iterator:
                if case["operation"] == "export":
                    row, rid = record, int(record[0])
                else:
                    rid, row = record[0], record[1:]
                assert 0 <= rid < args.rows, f"Invalid source row {rid}"
                mask, index = 1 << (rid % 8), rid // 8
                assert not seen[index] & mask, f"Duplicate source row {rid}"
                seen[index] |= mask
                expected = edited_row(rid, args.rows, wide, edits)
                assert row == expected, f"Incorrect raw cells at source row {rid}"
                assert predicate(row), f"Unexpected filter member {rid}"
                current = tuple(parsed_key(row[column], kind)
                                for column, _, kind in specifications)
                if previous is not None:
                    comparison = compare_keys(previous, current, specifications)
                    assert comparison < 0 or comparison == 0 and previous_rid < rid, (
                        "Incorrect result order", previous_rid, rid,
                    )
                previous, previous_rid = current, rid
                first = rid if first is None else first
                last, count = rid, count + 1
        finally:
            if connection:
                connection.close()
        # Every source ID independently evaluated: proves completeness beyond
        # the preview/page, rather than trusting a count from the SQL under test.
        for rid in range(args.rows):
            member = predicate(edited_row(rid, args.rows, False, edits))
            assert bool(seen[rid // 8] & (1 << (rid % 8))) == member, f"Missing source row {rid}"
            expected_count += member
        assert count == expected_count
        report = {"verified_all_rows": count, "first_source_row": first,
                  "last_source_row": last,
                  "oracle": "independent Python Decimal/date + exact raw cells + full source-ID bitmap"}
    report.update({"selected_input_rows": expected_count,
                   "selected_fraction": expected_count / args.rows,
                   "verification_seconds": perf_counter() - started,
                   "verifier_peak_process_rss_bytes": rss_bytes()})
    print(json.dumps(report), flush=True)


def run_child(command, temporary, sample):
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


def measure(root, fixture, count, case_name):
    case = CASES[case_name]
    with TemporaryDirectory(prefix="measure-", dir=root) as scratch:
        temporary = Path(scratch)
        suffix = ".csv" if case["operation"] == "export" else ".parquet"
        output = temporary / ("retained-result" + suffix)
        common = [sys.executable, str(Path(__file__).resolve()), "--rows", str(count),
                  "--case", case_name, "--source", fixture["source"], "--output", str(output)]
        operation, sampled = run_child([*common, "--worker", "operation"], temporary, True)
        report = {"rows": count, "profile": case["profile"], "case": case_name,
                  "operation": case["operation"], **operation, **sampled}
        if case["operation"] != "cancel":
            verification, _ = run_child([*common, "--worker", "verify"], temporary, False)
            report.update(verification)
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("build/filter-ops"))
    parser.add_argument("--fixture-root", type=Path, default=Path("build/typed-sort"))
    parser.add_argument("--sizes", nargs="+", type=int, default=[5_000_000, 20_000_000])
    parser.add_argument("--cases", nargs="+", choices=REGULAR_CASES, default=REGULAR_CASES)
    parser.add_argument("--generate-only", action="store_true")
    parser.add_argument("--cancel", action="store_true")
    parser.add_argument("--worker", choices=("operation", "verify"))
    parser.add_argument("--rows", type=int)
    parser.add_argument("--case", choices=CASES)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.worker:
        return verify(args) if args.worker == "verify" else worker(args)
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    manifest = []
    for size in args.sizes:
        candidates = [fixture_path(args.fixture_root, size, profile)
                      for profile in ("narrow", "wide")]
        if all(path.is_file() and path.with_suffix(".json").is_file() for path in candidates):
            for path in candidates:
                item = json.loads(path.with_suffix(".json").read_text())
                item["source"] = str(path.resolve())
                assert item["bytes"] == path.stat().st_size, "Fixture size changed"
                manifest.append(item)
        else:
            manifest.extend(generate(root / "fixtures", size))
    print(json.dumps({"fixtures": manifest}), flush=True)
    if args.generate_only:
        return
    import duckdb
    import polars

    report_path = root / "results.json"
    report = {"platform": platform.platform(), "python": sys.version,
              "duckdb": duckdb.__version__, "polars": polars.__version__, "fixtures": manifest,
              "schemas": {"narrow": list(HEADERS), "wide": list(HEADERS) + ["payload"]},
              "cases": CASES, "unsaved_edit_cells": len(patches(args.sizes[0])),
              "wide_definition": "6 columns including a 256-byte distinct payload per row; byte-wide",
              "temporary_disk_scope": "operation-owned edits, staging, spill, and retained result; source excluded",
              "disk_sampling": "nominal 20ms recursive logical bytes and st_blocks*512 allocated bytes",
              "measurement": "fresh non-Qt worker per operation; wall time excludes startup/fixture/edit construction; process ru_maxrss includes them; verification separate",
              "rss_units": "ru_maxrss bytes on macOS; KiB multiplied by 1024 on Linux",
              "cancellation": "wait for nonempty active DuckDB sort spill; interrupt; cleanup; edit snapshot; first and tail navigation with new token",
              "source_validation": "SHA256 of each full immutable input after all operations",
              "results": []}
    for size in args.sizes:
        fixtures = {item["profile"]: item for item in manifest if item["rows"] == size}
        for case_name in (*args.cases, *(("wide-active-cancel",) if args.cancel else ())):
            result = measure(root, fixtures[CASES[case_name]["profile"]], size, case_name)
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

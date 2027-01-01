"""Probe bounded navigation on generated Parquet, without creating any CSVs.

Each query runs in a fresh interpreter. The application window reader is compared
with OFFSET and field-decoding controls; initial CSV preparation and Qt rendering
are intentionally outside this probe. All generated files are temporary.
"""

import argparse
import hashlib
import json
import platform
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import duckdb

from csv_workbench.core import Cancellation, DiskResult
from csv_workbench.transpose import MAX_CELL_CHARS, MAX_RECORDS, TransposeResult

SQL_FROM = (
    "FROM read_parquet(?, hive_partitioning=false, file_row_number=true) "
)
SQL_PROJECTION = (
    f"SELECT __csv_source_row,substr(field0,1,{MAX_CELL_CHARS + 1}),"
    f"substr(field2,1,{MAX_CELL_CHARS + 1}) "
)


class BorrowedScratch:
    """The parent process owns the generated file through its temporary directory."""

    def cleanup(self):
        pass


def scan_operators(profile):
    found = []
    if "PARQUET" in profile.get("operator_name", ""):
        found.append({key: profile.get(key) for key in (
            "operator_name", "operator_cardinality", "operator_rows_scanned",
            "operator_timing", "extra_info",
        )})
    for child in profile.get("children", ()):
        found.extend(scan_operators(child))
    return found


def read_worker(args):
    token = Cancellation()
    connect = token.connection

    @contextmanager
    def profiled_connection():
        with connect() as connection:
            connection.execute("PRAGMA enable_profiling='json'")
            output = str(args.profile).replace("'", "''")
            connection.execute(f"PRAGMA profiling_output='{output}'")
            yield connection

    token.connection = profiled_connection
    start = perf_counter()
    if args.kind == "window":
        prepared = DiskResult(BorrowedScratch(), args.parquet)
        result = TransposeResult(
            prepared, ("field0", "field2", "unused_payload"), args.row_count,
            identity="__csv_source_row",
        )
        try:
            window = result.window(args.offset, 0, field_limit=2, cancel=token)
            rows = list(zip(window.row_ids, window.rows, strict=True))
            assert window.fields == ("field0", "field2")
            assert not window.truncated
        finally:
            result.close()
        method = "Actual TransposeResult.window on a preconstructed generated-Parquet result"
    else:
        if args.kind == "offset-control":
            sql = SQL_PROJECTION + SQL_FROM + "LIMIT ? OFFSET ?"
            parameters = [str(args.parquet), MAX_RECORDS, args.offset]
        else:
            sql = (
                SQL_PROJECTION + SQL_FROM
                + "WHERE CAST(substr(field0,7) AS BIGINT)>=? "
                "AND CAST(substr(field0,7) AS BIGINT)<? ORDER BY file_row_number"
            )
            parameters = [str(args.parquet), args.offset, args.offset + MAX_RECORDS]
        with token.connection() as connection:
            rows = [(rid, (value, label)) for rid, value, label
                    in connection.execute(sql, parameters).fetchall()]
        method = sql
    elapsed = perf_counter() - start
    expected = [(rid, (f"value-{rid}", "Ω東京"))
                for rid in range(args.offset, args.offset + MAX_RECORDS)]
    assert rows == expected
    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    return {
        "query_kind": args.kind,
        "offset": args.offset,
        "seconds_query_and_window_only": elapsed,
        "returned_rows": len(rows),
        "every_value_verified": True,
        "method": method,
        "engine_total_bytes_read_counter": profile.get("total_bytes_read"),
        "engine_cumulative_rows_scanned_counter": profile.get("cumulative_rows_scanned"),
        "scan_operators": scan_operators(profile),
    }


def frozen_sources():
    repository = Path(__file__).resolve().parents[1]
    paths = ("scripts/verify_transpose_navigation.py", "src/csv_workbench/transpose.py",
             "src/csv_workbench/core.py", "src/csv_workbench/wide.py")
    return {path: hashlib.sha256((repository / path).read_bytes()).hexdigest()
            for path in paths}


def measure_fixture(root, count):
    path = root / f"view-{count}.parquet"
    started = perf_counter()
    with Cancellation().connection() as connection:
        # DuckDB binds COPY's destination before its SELECT parameters.
        connection.execute(
            "COPY (SELECT i AS __csv_source_row, 'value-' || i::VARCHAR AS field0, "
            "'Ω東京' AS field2, md5(i::VARCHAR) AS unused_payload "
            "FROM range(?) records(i)) TO ? (FORMAT PARQUET, ROW_GROUP_SIZE 122880)",
            [str(path), count],
        )
        generation_seconds = perf_counter() - started
        row_groups = connection.execute(
            "SELECT count(*) FROM parquet_metadata(?) WHERE column_id=0", [str(path)],
        ).fetchone()[0]
    report = {
        "rows": count,
        "generated_parquet_bytes": path.stat().st_size,
        "row_groups": row_groups,
        "generation_seconds_excluded": generation_seconds,
        "queries": [],
    }
    positions = (("window", 0), ("window", count // 2), ("window", count - MAX_RECORDS),
                 ("offset-control", count - MAX_RECORDS),
                 ("decode-control", count - MAX_RECORDS))
    for kind, offset in positions:
        profile = root / f"{count}-{kind}-{offset}.json"
        command = [sys.executable, str(Path(__file__).resolve()), "--worker",
                   "--parquet", str(path), "--row-count", str(count),
                   "--offset", str(offset), "--kind", kind, "--profile", str(profile)]
        child = subprocess.run(command, capture_output=True, text=True, check=True)
        report["queries"].append(json.loads(child.stdout))
    path.unlink()
    report["generated_parquet_removed_after_verification"] = not path.exists()
    return report


def run_probe(args):
    frozen = frozen_sources()
    report = {
        "started_utc": datetime.now(UTC).isoformat(),
        "command": sys.argv,
        "platform": platform.platform(),
        "python": sys.version,
        "duckdb": duckdb.__version__,
        "method": (
            "Generated Parquet only; fresh interpreter and application Cancellation connection "
            "for every query, two threads/512 MiB. Window cases call actual TransposeResult.window "
            "against a preconstructed generated result, not initial CSV preparation."
        ),
        "scope": (
            "First/middle/last bounded native windows and two tail controls. No CSV, source edits, "
            "Qt rendering, complete startup time or whole-process RAM/disk benchmark."
        ),
        "limitations": [
            "Query/window timings exclude interpreter startup, fixture generation and profiling-file reading.",
            "Warm OS cache; no cold-cache or isolated-machine claim.",
            "DuckDB operator_rows_scanned reports nominal counters, not actual decoded row counts.",
            "Engine total_bytes_read is not interpreted as physical disk I/O or exact row-group reads.",
            ("Projected range pushdown, verified values and slower controls support efficient navigation; "
             "these are workload observations, not a universal latency guarantee."),
        ],
        "runtime_and_helper_sha256_before": frozen,
        "cases": [],
    }
    root = None
    try:
        with TemporaryDirectory(prefix="csv-transpose-navigation-") as temporary:
            root = Path(temporary)
            for count in args.rows:
                report["cases"].append(measure_fixture(root, count))
            assert not list(root.glob("*.parquet"))
        report["all_queries_and_values_verified"] = True
    finally:
        report["owned_generated_fixture_and_profile_directory_removed"] = (
            root is not None and not root.exists()
        )
        report["runtime_and_helper_sha256_after"] = frozen_sources()
        report["runtime_and_helper_unchanged"] = (
            frozen == report["runtime_and_helper_sha256_after"]
        )
        report["finished_utc"] = datetime.now(UTC).isoformat()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    assert report["runtime_and_helper_unchanged"]
    assert report["owned_generated_fixture_and_profile_directory_removed"]
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Retained JSON report destination")
    parser.add_argument("--rows", nargs="+", type=int, default=[5_000_000, 20_000_000])
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--parquet", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--row-count", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--offset", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--kind", choices=("window", "offset-control", "decode-control"), help=argparse.SUPPRESS)
    parser.add_argument("--profile", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        # Pipes may use a legacy Windows locale even when the report is UTF-8.
        print(json.dumps(read_worker(args), ensure_ascii=True))
        return
    if args.output is None:
        parser.error("--output is required")
    if any(count < MAX_RECORDS for count in args.rows) or len(set(args.rows)) != len(args.rows):
        parser.error(f"--rows must contain distinct row counts of at least {MAX_RECORDS}")
    report = run_probe(args)
    print(json.dumps({"output": str(args.output), "fixtures": len(report["cases"]),
                      "verified_queries": sum(len(case["queries"]) for case in report["cases"])}))


if __name__ == "__main__":
    main()

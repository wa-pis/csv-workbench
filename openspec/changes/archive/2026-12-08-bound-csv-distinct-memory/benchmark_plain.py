"""Fresh sequential plain unique measurements on the existing eight-column fixtures."""

import argparse
import hashlib
import json
import os
import platform
import resource
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

from csv_workbench import column_values, core, wide
from csv_workbench.core import Cancellation, CsvFormat, Selection, file_revision, prepare_result

SOURCE5 = Path("/private/tmp/csv-workbench-manual-d958039/fixtures/manual-5000000.csv")
SOURCE20 = Path("/private/tmp/csv-filter-column-values-20261208/input-20000000.csv")


def api_fingerprints():
    return {
        module.__name__: hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()
        for module in (core, wide, column_values)
    }


def rss_bytes():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (
        1 if sys.platform == "darwin" else 1024
    )


def temporary_bytes(root):
    total = 0
    for directory, _, names in os.walk(root):
        for name in names:
            try:
                total += (Path(directory) / name).stat().st_size
            except FileNotFoundError:
                pass
    return total


def worker(source, rows, column):
    import duckdb
    import polars

    scratch = Path(os.environ["TMPDIR"])
    revision = file_revision(source)
    selection = Selection(
        filters=(("json", "ёж"),),
        sort_column="id",
        descending=True,
        value_filters=(("group", ("keep",)),),
    )
    report = {
        "rows": rows,
        "column": column,
        "scenario": "plain-unique",
        "source": str(source),
        "source_bytes": source.stat().st_size,
        "effective_rows": rows // 2,
        "duckdb": duckdb.__version__,
        "polars": polars.__version__,
        "python": platform.python_version(),
        "api_fingerprints": api_fingerprints(),
        "rss_before_operation_bytes": rss_bytes(),
    }
    began = perf_counter()
    result = prepare_result(
        source, selection, distinct=column, cancel=Cancellation(), fmt=CsvFormat()
    )
    try:
        report["prepare_seconds"] = perf_counter() - began
        watermarks = report["rss_watermarks_bytes"] = {"after_prepare": rss_bytes()}

        def page(name, offset):
            start = perf_counter()
            answer = result.page(offset)
            report[name + "_seconds"] = perf_counter() - start
            watermarks["after_" + name] = rss_bytes()
            assert len(answer[1]) <= 200
            return answer

        first = page("first_page", 0)
        count = rows // 2
        if column == "state":
            expected = {None: (count + 2) // 3, "ёж": (count + 1) // 3, "": count // 3}
            assert (
                first[0] == ["Value", "Frequency"] and dict(first[1]) == expected and not first[2]
            )
            assert page("last_page", 0) == first
            distinct = 3
        else:
            assert first == (
                ["Value", "Frequency"],
                [(f"{2 * i + 1:010}", 1) for i in range(200)],
                True,
            )
            second = page("second_page", 200)
            assert second == (
                ["Value", "Frequency"],
                [(f"{2 * i + 1:010}", 1) for i in range(200, 400)],
                True,
            )
            last = page("last_page", count - 200)
            assert last == (
                ["Value", "Frequency"],
                [(f"{2 * i + 1:010}", 1) for i in range(count - 200, count)],
                False,
            )
            distinct = count
        verification = perf_counter()
        with Cancellation().connection() as connection:
            totals = connection.execute(
                'SELECT count(*),sum("Frequency"),min("Frequency"),max("Frequency") FROM read_parquet(?)',
                [str(result.path)],
            ).fetchone()
        assert totals[:2] == (distinct, count)
        assert totals[2:] == (
            (1, 1) if column == "id" else (min(expected.values()), max(expected.values()))
        )
        watermarks["after_verification"] = rss_bytes()
        report.update(
            distinct_values=totals[0],
            frequency_sum=totals[1],
            min_frequency=totals[2],
            max_frequency=totals[3],
            first_page_rows=len(first[1]),
            validation_seconds=perf_counter() - verification,
            result_bytes=result.path.stat().st_size,
            bounded_page_verified=True,
        )
    finally:
        cleanup = perf_counter()
        result.scratch.cleanup()
        report["cleanup_seconds"] = perf_counter() - cleanup
    report.update(
        operation_seconds=perf_counter() - began,
        rss_high_water_bytes=rss_bytes(),
        source_revision_unchanged=file_revision(source) == revision,
        temporary_files_after_cleanup=[
            str(path.relative_to(scratch)) for path in scratch.rglob("*") if path.is_file()
        ],
    )
    assert report["source_revision_unchanged"] and not report["temporary_files_after_cleanup"]
    print(json.dumps(report, ensure_ascii=False), flush=True)


def run_worker(root, source, rows, column):
    stem = f"{rows}-{column}"
    with TemporaryDirectory(prefix=stem + "-", dir=root) as temporary:
        scratch = Path(temporary)
        with (root / f"{stem}.stderr").open("w", encoding="utf-8") as error:
            process = subprocess.Popen(
                [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    "--worker",
                    str(source),
                    str(rows),
                    column,
                ],
                env={**os.environ, "TMPDIR": str(scratch)},
                stdout=subprocess.PIPE,
                stderr=error,
                text=True,
            )
            peak = 0
            began = perf_counter()
            while process.poll() is None:
                peak = max(peak, temporary_bytes(scratch))
                if perf_counter() - began > 900:
                    process.kill()
                    process.communicate()
                    raise TimeoutError(stem)
                sleep(0.02)
            output = process.communicate()[0]
            (root / f"{stem}.stdout").write_text(output, encoding="utf-8")
            if process.returncode:
                raise RuntimeError(f"{stem} failed; see {root / (stem + '.stderr')}")
        report = json.loads(output)
        report.update(
            sampled_temporary_peak_bytes=peak,
            temporary_sample_interval_seconds=0.02,
            worker_wall_seconds=perf_counter() - began,
        )
        print(json.dumps(report, ensure_ascii=False), flush=True)
        return report


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        worker(Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4])
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--source5", type=Path, default=SOURCE5)
    parser.add_argument("--source20", type=Path, default=SOURCE20)
    args = parser.parse_args()
    if not args.source5.is_file() or not args.source20.is_file():
        parser.error("Both existing fixture sources are required; this harness generates no CSV.")
    args.root.mkdir(parents=True, exist_ok=True)
    reports = []
    metadata = {
        "platform": platform.platform(),
        "format": CsvFormat().__dict__,
        "harness_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "api_fingerprints": api_fingerprints(),
        "measurements": reports,
    }
    for rows, source in ((5_000_000, args.source5), (20_000_000, args.source20)):
        for column in ("state", "id"):
            if api_fingerprints() != metadata["api_fingerprints"]:
                raise RuntimeError(
                    "Source API changed during the benchmark; restart with stable sources."
                )
            report = run_worker(args.root, source, rows, column)
            assert report["api_fingerprints"] == metadata["api_fingerprints"]
            reports.append(report)
            (args.root / "benchmarks.json").write_text(
                json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )


if __name__ == "__main__":
    main()

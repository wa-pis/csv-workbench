"""Measure complete SQL snapshots, pages, search, export and active export cancellation."""

import argparse
import hashlib
import json
import os
import platform
import resource
import subprocess
import sys
from concurrent.futures import CancelledError, ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

from csv_workbench.core import Cancellation
from csv_workbench.sql_results import prepare_sql_result


def generate(path, count, wide):
    with path.open("wb") as output:
        width = 4000 if wide else 4
        output.write((",".join(f'"n{i}"' for i in range(width)) + "\r\n").encode())
        tail = b"," + b",".join([b'"' + b"1234567890" * 10 + b'"'] * 3996) if wide else b""
        for i in range(count):
            state = (b"", b'""', '"ёж"'.encode())[i % 3]
            output.write(f'"{i:010}","group{i % 10}","{i % 600}"'.encode()
                         + b"," + state + tail + b"\r\n")


def worker(source, count, wide):
    source = Path(source)
    started = perf_counter()
    result = prepare_sql_result(source, "SELECT * FROM csv_data ORDER BY n0 DESC")
    prepared = perf_counter()
    try:
        assert result.count == count
        for offset in (0, count // 2, max(0, count - 200)):
            _, rows, more = result.page(offset)
            assert len(rows) == min(200, count - offset)
            assert more == (offset + len(rows) < count)
            for position, row in enumerate(rows, offset):
                original = count - 1 - position
                expected = (f"{original:010}", f"group{original % 10}", str(original % 600),
                            (None, "", "ёж")[original % 3])
                assert row[:4] == expected
                assert len(row) == (4000 if wide else 4)
                if wide:
                    assert row[4:] == ("1234567890" * 10,) * 3996
        pages_done = perf_counter()
        assert result.find("0000000000") == (count - 1, 0)
        search_done = perf_counter()
        destination = source.parent / "output" / "all.csv"
        destination.parent.mkdir(exist_ok=True)
        assert result.export(destination) == count
        export_done = perf_counter()
        with destination.open("rb") as handle:
            exported_digest = hashlib.file_digest(handle, "sha256").hexdigest()
        destination.unlink()
        destination.write_bytes(b"previous destination")
        token = Cancellation()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(result.export, destination, cancel=token)
            deadline = perf_counter() + 30
            while not future.done():
                active = [p for p in destination.parent.glob("*/export")
                          if p.exists() and p.stat().st_size >= 65536]
                if active:
                    break
                if perf_counter() > deadline:
                    raise AssertionError("Export write did not start in time")
                sleep(0.005)
            assert not future.done(), "Export completed before cancellation"
            cancelled_at = perf_counter()
            token.cancel()
            try:
                future.result(timeout=30)
            except CancelledError:
                pass
            else:
                raise AssertionError("Active export was not cancelled")
            cancellation_seconds = perf_counter() - cancelled_at
        assert destination.read_bytes() == b"previous destination"
        assert result.page(0)[1][0][0] == f"{count - 1:010}"
        report = {"rows": count, "columns": len(result.headers),
                  "prepare_seconds": prepared - started,
                  "three_pages_seconds": pages_done - prepared,
                  "search_last_row_seconds": search_done - pages_done,
                  "full_csv_export_seconds": export_done - search_done,
                  "export_sha256": exported_digest,
                  "active_export_cancel_seconds": cancellation_seconds,
                  "rss_high_water_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                  * (1 if sys.platform == "darwin" else 1024),
                  "python": platform.python_version(), "platform": platform.platform()}
    finally:
        result.close()
    report["cleanup_complete"] = not result.path.parent.exists()
    assert report["cleanup_complete"]
    print(json.dumps(report), flush=True)


def run(count, wide, report_dir):
    with TemporaryDirectory(prefix="csv-sql-benchmark-") as temporary:
        root = Path(temporary)
        source = root / "input.csv"
        generate(source, count, wide)
        with source.open("rb") as handle:
            before = hashlib.file_digest(handle, "sha256").hexdigest()
        scratch = root / "scratch"
        scratch.mkdir()
        process = subprocess.Popen(
            [sys.executable, __file__, "--worker", str(source), str(count), str(int(wide))],
            env={**os.environ, "TMPDIR": str(scratch)}, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True,
        )
        peak = 0
        started = perf_counter()
        while process.poll() is None:
            size = 0
            for directory, _, names in os.walk(scratch):
                for name in names:
                    try:
                        size += (Path(directory) / name).stat().st_size
                    except FileNotFoundError:
                        pass
            peak = max(peak, size)
            if perf_counter() - started > 1800:
                process.terminate()
                raise TimeoutError("SQL result benchmark exceeded 30 minutes")
            sleep(0.1)
        stdout, stderr = process.communicate()
        if process.returncode:
            raise RuntimeError(stderr[-8000:] or stdout[-8000:])
        report = json.loads(stdout)
        report.update(source_bytes=source.stat().st_size, source_sha256=before,
                      sampled_temporary_peak_bytes=peak,
                      temporary_sample_interval_seconds=0.1,
                      temporary_scope="worker TMPDIR only; excludes source and export output",
                      source_unchanged=False)
        with source.open("rb") as handle:
            report["source_unchanged"] = hashlib.file_digest(handle, "sha256").hexdigest() == before
        assert report["source_unchanged"]
        report_dir.mkdir(parents=True, exist_ok=True)
        output = report_dir / f"{'wide-' if wide else ''}{count}.json"
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps(report), flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        worker(sys.argv[2], int(sys.argv[3]), bool(int(sys.argv[4])))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("report", type=Path)
        parser.add_argument("--rows", type=int, nargs="*", default=[5_000_000, 20_000_000])
        parser.add_argument("--wide-rows", type=int, nargs="*", default=[600, 6000])
        arguments = parser.parse_args()
        for count in arguments.rows:
            run(count, False, arguments.report)
        for count in arguments.wide_rows:
            run(count, True, arguments.report)

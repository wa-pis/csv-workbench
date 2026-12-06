"""Narrow four-column mixed-ending CSV benchmark; one fresh worker per row count."""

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

from csv_workbench.core import CsvFormat, Selection, count_rows, prepare_result, read_page

PAYLOAD = 'ёж,"quote"\rinside\nnext\r\nlast'
FORMAT = CsvFormat(header=False, encoding="utf-8-sig")
HEADERS = [f"column{i}" for i in range(4)]


def sha256(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def expected(i, regular=False):
    payload = PAYLOAD.replace("\r", " ").replace("\n", " ") if regular else PAYLOAD
    return f"{i:010}", f"g{i % 10}", (None, "", "ёж")[i % 3], payload


def generate(mixed, regular, count):
    def quoted(value):
        return b"" if value is None else b'"' + value.encode().replace(b'"', b'""') + b'"'

    tails = [b"," + b",".join(quoted(v) for v in expected(i)[1:]) for i in range(30)]
    flat_tails = [tail.replace(b"\r", b" ").replace(b"\n", b" ") for tail in tails]
    with mixed.open("wb") as mixed_out, regular.open("wb") as regular_out:
        for start in range(0, count, 10_000):
            bodies = [(i, f'"{i:010}"'.encode() + tails[i % 30])
                      for i in range(start, min(start + 10_000, count))]
            mixed_out.write(b"".join(body + (b"\r", b"\r\n", b"\n")[i % 3] for i, body in bodies))
            regular_out.write(b"".join(f'"{i:010}"'.encode() + flat_tails[i % 30] + b"\n"
                                     for i, _ in bodies))


def worker(mixed, regular, count, status):
    started, phases = perf_counter(), []

    def measured(name, action):
        status.write_text(name)
        begin = perf_counter()
        value = action()
        phases.append({"phase": name, "seconds": perf_counter() - begin,
                       "rss_high_water_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                       * (1 if sys.platform == "darwin" else 1024)})
        return value

    for label, source in (("regular_lf_first_page", regular), ("mixed_first_page", mixed)):
        headers, rows, more = measured(label, lambda source=source: read_page(source, 0, fmt=FORMAT))
        assert headers == HEADERS and rows == [expected(i, source == regular) for i in range(200)] and more
        if source == regular:
            assert read_page.__wrapped__(regular, 0, fmt=FORMAT) == (headers, rows, more)
    assert measured("mixed_count", lambda: count_rows(mixed, fmt=FORMAT)) == count
    source_checks, cleaned = [], []
    for label, selection, distinct in (
        ("mixed_sort_id_desc", Selection(sort_column="column0", descending=True), None),
        ("mixed_unique_low_cardinality", Selection(), "column1"),
        ("mixed_unique_nullable", Selection(), "column2"),
    ):
        result = measured(label, lambda selection=selection, distinct=distinct: prepare_result(
            mixed, selection, distinct=distinct, fmt=FORMAT,
        ))
        result_root = result.path.parent
        try:
            original = getattr(result, "source", None)
            if original is not None:
                assert Path(original).resolve() == mixed.resolve()
            source_checks.append({"phase": label, "source_attribute": str(original) if original else None,
                                  "applicable": original is not None})
            if distinct is None:
                for offset in (0, min(count // 2, count - 200), count - 200):
                    headers, rows, more = result.page(offset)
                    assert headers == HEADERS and len(rows) == 200
                    assert rows == [expected(count - 1 - i) for i in range(offset, offset + 200)]
                    assert more == (offset + 200 < count)
            else:
                headers, rows, more = result.page(0)
                frequencies = ({f"g{i}": (count + 9 - i) // 10 for i in range(10)}
                               if distinct == "column1" else
                               {None: (count + 2) // 3, "": (count + 1) // 3, "ёж": count // 3})
                assert headers == ["Value", "Frequency"] and dict(rows) == frequencies and not more
                assert sum(frequency for _, frequency in rows) == count
        finally:
            result.scratch.cleanup()
        assert not result_root.exists()
        cleaned.append(label)
    return {"status": "passed", "rows": count, "columns": 4, "header": False,
            "phases": phases, "cached_source_checks": source_checks, "cleaned_results": cleaned,
            "baseline_native_read_verified_without_retry": True,
            "worker_total_seconds": perf_counter() - started}


def temporary_bytes(root):
    total = 0
    for directory, _, names in os.walk(root):
        for name in names:
            try:
                total += (Path(directory) / name).stat().st_size
            except FileNotFoundError:
                pass
    return total


def run(count, reports):
    assert count > 200, "Use at least 201 rows so the first page has unloaded records"
    with TemporaryDirectory(prefix="csv-mixed-benchmark-") as temporary:
        root = Path(temporary)
        mixed, regular, scratch, status = (root / name for name in ("mixed.csv", "regular.csv", "scratch", "phase"))
        generate(mixed, regular, count)
        sources = {p.name: {"bytes": p.stat().st_size, "sha256_before": sha256(p)} for p in (mixed, regular)}
        scratch.mkdir()
        process = subprocess.Popen(
            [sys.executable, __file__, "--worker", str(mixed), str(regular), str(count), str(status)],
            env={**os.environ, "TMPDIR": str(scratch)}, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True,
        )
        peak, phase_peaks, started = 0, {}, perf_counter()
        while process.poll() is None:
            used = temporary_bytes(scratch)
            phase = status.read_text() if status.exists() else "startup"
            peak = max(peak, used)
            phase_peaks[phase] = max(phase_peaks.get(phase, 0), used)
            if perf_counter() - started > 1800:
                process.terminate()
                process.communicate(timeout=10)
                raise TimeoutError("Mixed-ending benchmark exceeded 30 minutes")
            sleep(0.1)
        stdout, stderr = process.communicate()
        if process.returncode:
            raise RuntimeError(stderr[-8000:] or stdout[-8000:])
        report = json.loads(stdout)
        for path in (mixed, regular):
            sources[path.name]["sha256_after"] = sha256(path)
            assert sources[path.name]["sha256_before"] == sources[path.name]["sha256_after"]
        assert not any(scratch.iterdir()), f"Unreleased scratch: {list(scratch.iterdir())}"
        report.update(sources=sources, sampled_temporary_peak_bytes=peak,
                      sampled_temporary_peak_by_phase=phase_peaks,
                      temporary_scope="worker TMPDIR only; excludes both input fixtures and report/status files",
                      temporary_sample_interval_seconds=0.1, cleanup_complete=True,
                      source_unchanged=True, fresh_process_per_size=True,
                      rss_method="resource.ru_maxrss: bytes on macOS, KiB*1024 elsewhere; phase marks cumulative",
                      scope="Narrow four-column UTF-8 no-header CSV; mixed CR/LF/CRLF records with quoted CR/LF payload; regular baseline uses uniform LF and replaces payload CR/LF with equal-width spaces",
                      first_page_comparison="regular LF first, mixed second; OS-cache warmth is uncontrolled; mixed includes full normalization if fallback is needed",
                      python=platform.python_version(), platform=platform.platform(), benchmark_sha256=sha256(Path(__file__)))
        reports.mkdir(parents=True, exist_ok=True)
        target = reports / f"mixed-{count}.json"
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        print(f"Report: {target}", flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        print(json.dumps(worker(Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4]), Path(sys.argv[5]))))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("report", type=Path)
        parser.add_argument("--rows", type=int, nargs="+", default=[5_000_000, 20_000_000])
        args = parser.parse_args()
        for rows in args.rows:
            run(rows, args.report)

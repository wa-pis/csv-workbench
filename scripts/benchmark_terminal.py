"""Exercise the real headless TUI and sample its process tree (macOS/Linux).

Run with ``uv run --extra tui python scripts/benchmark_terminal.py 5000000 20000000
--output /private/tmp/terminal-benchmarks.json``.  Source files are
generated outside the repository.  Timings include the actual Textual widgets,
not only calls to the CSV backend; no real terminal or SSH session is claimed.
"""

import argparse
import asyncio
import hashlib
import json
import os
import platform
import resource
import subprocess
import sys
from contextlib import suppress
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import perf_counter, sleep

SAMPLE_SECONDS = 0.05
DISK_SAMPLE_SECONDS = 0.005


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def directory_bytes(root):
    size = 0
    for path in root.rglob("*"):
        with suppress(FileNotFoundError):
            if path.is_file():
                size += path.stat().st_size
    return size


def tree_rss(pid):
    """Sum resident pages of the worker and its descendants, in bytes.

    ps reports KiB on both supported measurement hosts.  A child exiting between
    snapshots can be missed; the worker's own ru_maxrss complements this sample.
    """
    output = subprocess.run(
        ["ps", "-axo", "pid=,ppid=,rss="],
        check=True,
        text=True,
        capture_output=True,
    ).stdout
    processes = {}
    for line in output.splitlines():
        process, parent, rss = map(int, line.split())
        processes[process] = (parent, rss * 1024)
    descendants = {pid}
    while True:
        expanded = descendants | {
            process for process, (parent, _) in processes.items() if parent in descendants
        }
        if expanded == descendants:
            return sum(processes.get(process, (0, 0))[1] for process in descendants)
        descendants = expanded


def generate_source(path, rows):
    with path.open("w", encoding="utf-8", newline="") as output:
        output.write("id,category,payload,nullable\n")
        for start in range(0, rows, 10000):
            output.writelines(
                f"{index:010},группа{index % 10},{'x' * 32}," + ('""' if index % 2 else "") + "\n"
                for index in range(start, min(start + 10000, rows))
            )


def generate_wide(path, rows=800, columns=2055):
    with path.open("w", encoding="utf-8", newline="") as output:
        output.write(",".join(f"c{column}" for column in range(columns)) + "\n")
        for row in range(rows):
            fields = [f"{row:010}", "x" * 2048, '""', "", "[bold]literal[/bold]"]
            fields.extend(f"r{row}c{column}" for column in range(5, columns))
            output.write(",".join(fields) + "\n")


def host_details():
    if sys.platform != "darwin":
        return {"processor": platform.processor()}
    try:
        values = subprocess.run(
            [
                "sysctl",
                "-n",
                "machdep.cpu.brand_string",
                "hw.memsize",
                "hw.physicalcpu",
                "hw.logicalcpu",
            ],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        return {"processor": platform.processor()}
    return {
        "processor": values[0],
        "ram_bytes": int(values[1]),
        "physical_cpu_cores": int(values[2]),
        "logical_cpu_cores": int(values[3]),
    }


async def until(predicate, timeout=300):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.005)


def rendered_bounds(app):
    table = app.query_one("#csv-grid")
    assert table.row_count <= 600 and len(table.columns) <= 64
    maximum = max(
        (len(str(cell)) for row in range(table.row_count) for cell in table.get_row_at(row)),
        default=0,
    )
    assert maximum <= 256
    return table, maximum


async def cancel_running_backend(app):
    await until(lambda: not app.busy or app.job.token.active is not None, timeout=10)
    job = app.job
    assert job is not None and job.token.active is not None, (
        "Operation completed before active backend cancellation could be observed"
    )
    # Avoid measuring only cancellation of the short schema query: the full
    # count / deep-page scan must remain in progress after100ms of real work.
    await asyncio.sleep(0.1)
    assert app.job is job and job.token.active is not None, (
        "Operation completed before the active-work observation interval"
    )
    start = perf_counter()
    await app.cancel_operation()
    await app.wait_idle()
    return perf_counter() - start


async def exercise(source, rows, wide):
    # Imports belong to the measured subprocess, including all Textual/backend
    # allocations.  No desktop module is involved.
    from csv_workbench.terminal_ui import CsvTerminalApp

    app = CsvTerminalApp()
    timings = {}
    ticks = []
    ticking = True

    async def heartbeat():
        while ticking:
            ticks.append(perf_counter())
            await asyncio.sleep(0.02)

    heartbeat_task = asyncio.create_task(heartbeat())
    try:
        async with app.run_test(size=(120, 40)) as pilot:
            start = perf_counter()
            await app.open_file(source)
            await app.wait_idle()
            await pilot.pause()
            preview_table = app.screen.query_one("#format-preview")
            assert preview_table.row_count == min(10, len(app.preview.rows)) > 0
            assert len(preview_table.columns) <= 64
            timings["format_preview_seconds"] = perf_counter() - start
            timings["initial_format_preview_rendered"] = True
            preview_format = app.preview.fmt
            start = perf_counter()
            await app.confirm_format(preview_format)
            await until(lambda: app.document is not None and app.page is not None)
            timings["first_page_after_confirm_seconds"] = perf_counter() - start
            timings["open_to_first_page_seconds"] = (
                timings["format_preview_seconds"] + timings["first_page_after_confirm_seconds"]
            )
            assert app.page.rows[0][0] == "0000000000"
            assert len(app.page.rows) <= 200 and len(app.page.columns) <= 64
            start = perf_counter()
            await app.wait_idle()
            timings["automatic_count_after_first_page_seconds"] = perf_counter() - start
            _, initial_rendered_max = rendered_bounds(app)
            if wide:
                assert initial_rendered_max == 256

            start = perf_counter()
            await app.count_all(force=True)
            await app.wait_idle()
            timings["exact_count_seconds"] = perf_counter() - start
            assert app.total == rows

            start = perf_counter()
            await app.goto_end()
            await app.wait_idle()
            timings["last_record_seconds"] = perf_counter() - start
            assert app.cursor_row == rows - 1
            local = app.cursor_row - app.page.offset
            assert app.page.rows[local][0] == f"{rows - 1:010}"

            # Start another full scan, observe the backend running, then use the
            # application's cancellation action.  A cancelled queued task is not
            # counted as successful cancellation of active backend work.
            if not wide and rows >= 100000:
                app.total = None
                await app.count_all(force=True)
                timings["active_cancel_seconds"] = await cancel_running_backend(app)
                assert app.total is None
                timings["active_backend_cancel_checked"] = True
            start = perf_counter()
            await app.navigate_to(0, 0)
            await app.wait_idle()
            timings[
                "navigation_after_cancel_seconds"
                if timings.get("active_backend_cancel_checked")
                else "navigation_to_first_seconds"
            ] = perf_counter() - start
            assert app.cursor_row == 0 and app.page.rows[0][0] == "0000000000"

            if timings.get("active_backend_cancel_checked"):
                previous_page = app.page
                await app.navigate_to(rows - 1, 0)
                timings["active_load_cancel_seconds"] = await cancel_running_backend(app)
                assert app.page is previous_page and app.cursor_row == 0
                start = perf_counter()
                await app.navigate_to(200, 0)
                await app.wait_idle()
                timings["read_after_load_cancel_seconds"] = perf_counter() - start
                assert app.cursor_row == 200 and app.page.rows[0][0] == "0000000200"
                timings["active_load_cancel_checked"] = True

            if wide:
                await app.navigate_to(400, 2054)
                await app.wait_idle()
                local_row = app.cursor_row - app.page.offset
                local_column = app.cursor_column - app.page.column_offset
                assert app.page.rows[local_row][local_column] == "r400c2054"
                assert len(app.page.columns) <= 64 and len(app.page.rows) <= 200
                await pilot.resize_terminal(72, 24)
                await pilot.pause()
                timings["wide_column_navigation_checked"] = True
            table, rendered_max = rendered_bounds(app)
            timings["widget_rows"] = table.row_count
            timings["widget_columns"] = len(table.columns)
            timings["display_cell_character_limit"] = 256
            timings["max_rendered_cell_characters"] = max(initial_rendered_max, rendered_max)
            await pilot.press("down", "up")
            await app.wait_idle()
            timings["navigation_checked"] = True
            if timings.get("active_backend_cancel_checked"):
                timings["navigation_after_cancel_checked"] = True
    finally:
        ticking = False
        await heartbeat_task
    timings["max_event_loop_tick_gap_seconds"] = max(
        (right - left for left, right in pairwise(ticks)),
        default=0,
    )
    return timings


def worker(source, rows, wide):
    import duckdb
    import textual

    result = asyncio.run(exercise(source, rows, wide))
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result.update(
        process_rss_high_water_bytes=rss * (1 if sys.platform == "darwin" else 1024),
        python=platform.python_version(),
        duckdb=duckdb.__version__,
        textual=textual.__version__,
        qt_imported=any(name == "PySide6" or name.startswith("PySide6.") for name in sys.modules),
    )
    assert not result["qt_imported"]
    print(json.dumps(result), flush=True)


def measure(source, rows, root, wide=False):
    scratch = root / ("wide-temp" if wide else f"temp-{rows}")
    scratch.mkdir()
    before = sha256(source)
    process = subprocess.Popen(
        [
            sys.executable,
            __file__,
            "--worker",
            str(source),
            str(rows),
            *(["--wide"] if wide else []),
        ],
        env={**os.environ, "TMPDIR": str(scratch), "TEMP": str(scratch), "TMP": str(scratch)},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    temporary_peak = rss_peak = samples = disk_samples = 0
    stopped = Event()
    rss_errors = []

    def sample_rss():
        nonlocal rss_peak, samples
        try:
            while not stopped.is_set() and process.poll() is None:
                rss_peak = max(rss_peak, tree_rss(process.pid))
                samples += 1
                stopped.wait(SAMPLE_SECONDS)
        except Exception as error:  # noqa: BLE001 - return monitor failure to the main thread
            rss_errors.append(error)
            stopped.set()

    rss_thread = Thread(target=sample_rss, daemon=True)
    rss_thread.start()
    try:
        while process.poll() is None:
            if rss_errors:
                raise rss_errors[0]
            temporary_peak = max(temporary_peak, directory_bytes(scratch))
            disk_samples += 1
            sleep(DISK_SAMPLE_SECONDS)
    except BaseException:
        process.terminate()
        try:
            process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
        raise
    finally:
        stopped.set()
        rss_thread.join()
    stdout, stderr = process.communicate()
    if process.returncode:
        raise RuntimeError(f"TUI benchmark failed: {stderr}\n{stdout}")
    result = json.loads(stdout)
    assert sha256(source) == before
    result.update(
        rows=rows,
        source_bytes=source.stat().st_size,
        source_sha256=before,
        scenario="wide" if wide else "narrow",
        source_unchanged=True,
        sampled_process_tree_rss_peak_bytes=rss_peak,
        temporary_disk_peak_bytes=temporary_peak,
        temporary_disk_after_exit_bytes=directory_bytes(scratch),
        rss_sample_interval_seconds=SAMPLE_SECONDS,
        rss_samples=samples,
        temporary_disk_sample_interval_seconds=DISK_SAMPLE_SECONDS,
        disk_samples=disk_samples,
        active_work_observation_seconds=0.1 if not wide and rows >= 100000 else None,
    )
    print(json.dumps(result), flush=True)
    return result


def main():
    if sys.argv[1:2] == ["--worker"]:
        worker(Path(sys.argv[2]), int(sys.argv[3]), "--wide" in sys.argv[4:])
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rows", type=int, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--skip-wide", action="store_true")
    args = parser.parse_args()
    base = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    report = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "host": host_details(),
        "source_base_commit": base,
        "source_state": "working tree including the terminal-client implementation",
        "terminal": "Textual headless run_test, 120x40; wide resize to 72x24",
        "measurements": [],
    }
    with TemporaryDirectory(
        prefix="csv-terminal-benchmark-", dir="/private/tmp" if sys.platform == "darwin" else None
    ) as scratch:
        root = Path(scratch)
        for rows in args.rows:
            source = root / f"input-{rows}.csv"
            generate_source(source, rows)
            report["measurements"].append(measure(source, rows, root))
            args.output.write_text(json.dumps(report, indent=2) + "\n")
            source.unlink()
        if not args.skip_wide:
            source = root / "wide.csv"
            generate_wide(source)
            report["measurements"].append(measure(source, 800, root, wide=True))
            args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()

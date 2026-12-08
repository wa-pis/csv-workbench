"""Sequential facet preparation/search benchmarks; worker TMPDIR excludes inputs."""

import argparse
import json
import linecache
import os
import platform
import resource
import subprocess
import sys
from concurrent.futures import CancelledError, ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, get_ident
from time import perf_counter, sleep

from csv_workbench.column_values import column_values_page, prepare_column_values
from csv_workbench.core import Cancellation, CsvFormat, Selection, file_revision
from csv_workbench.edits import DiskEdits


def quote(value):
    return '' if value is None else '"' + str(value).replace('"', '""') + '"'


def generate(path, rows):
    """The eight-column manual fixture schema, with 1-based zero-padded IDs."""
    if path.exists():
        raise FileExistsError(path)
    tails = []
    for i in range(300):
        values = ['keep' if i % 2 == 0 else 'hide', i % 100, (None, '', 'ёж')[i % 3],
                  '{"n":1.2300,"label":"ёж"}', '<r>lead<n a="x">1</n>tail</r>', 'row', None]
        tails.append(',' + ','.join(map(quote, values)))
    with path.open('w', encoding='utf-8', newline='') as output:
        output.write(','.join(map(quote, ('id', 'group', 'number', 'state', 'json', 'xml', 'note', 'marker'))) + '\r\n')
        for start in range(0, rows, 10000):
            batch = []
            for i in range(start, min(start + 10000, rows)):
                tail = tails[i % 300]
                if i < 3:
                    note = ('first line\\nsecond line', 'quote "inside"', 'comma, inside')[i]
                    tail = tail[:-len('"row",')] + quote(note) + ','
                if i == rows - 1:
                    tail += quote('find-target-last')
                batch.append(f'"{i + 1:010}"{tail}\r\n')
            output.writelines(batch)


def temporary_bytes(root):
    total = 0
    for directory, _, names in os.walk(root):
        for name in names:
            try:
                total += (Path(directory) / name).stat().st_size
            except FileNotFoundError:
                pass
    return total


def active_copy_frame(thread_id):
    frame = sys._current_frames().get(thread_id)
    while frame is not None:
        if frame.f_code.co_name == 'prepare_narrow_editable_result':
            line = linecache.getline(frame.f_code.co_filename, frame.f_lineno).strip()
            if 'connection.execute' in line and 'COPY' in line:
                return {'function': frame.f_code.co_name, 'line': line, 'lineno': frame.f_lineno}
        frame = frame.f_back
    return None


def worker(source, rows, column, scenario):
    import duckdb
    import polars

    scratch = Path(os.environ['TMPDIR'])
    revision = file_revision(source)
    edits = DiskEdits()
    # Last odd ID belongs to group=keep, so both edits must affect the facet.
    edits[(rows - 2, 0)] = 'id%_edited'
    edits[(rows - 2, 3)] = 'state%_edited'
    selection = Selection(
        filters=(('json', 'ёж'),), sort_column='id', descending=True,
        value_filters=(('group', ('keep',)), (column, ('never-selected',))),
    )
    token = Cancellation()
    start = perf_counter()
    report = {'rows': rows, 'column': column, 'scenario': scenario, 'source_bytes': source.stat().st_size,
              'effective_rows': rows // 2, 'duckdb': duckdb.__version__, 'polars': polars.__version__,
              'python': platform.python_version()}
    result = None
    try:
        if scenario == 'cancel':
            entered = Event()
            identity = []

            def work():
                identity.append(get_ident())
                entered.set()
                return prepare_column_values(source, selection, edits.copy(), column, cancel=token)

            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(work)
                assert entered.wait(5)
                observed_at = None
                while True:
                    if future.done():
                        completed = future.result()
                        completed.scratch.cleanup()
                        raise AssertionError('preparation completed before active cancellation')
                    frame = active_copy_frame(identity[0])
                    if frame is not None and token.active is not None:
                        observed_at = observed_at or perf_counter()
                        if perf_counter() - observed_at >= 0.2:
                            break
                    else:
                        observed_at = None
                    if perf_counter() - start > 120:
                        raise TimeoutError('no active COPY observed within 120 seconds')
                    sleep(0.005)
                report.update(active_native_copy_frame=frame, active_connection=True,
                              seconds_before_cancel=perf_counter() - start,
                              scratch_bytes_before_cancel=temporary_bytes(scratch))
                cancelled_at = perf_counter()
                token.cancel()
                try:
                    completed = future.result(timeout=30)
                except CancelledError:
                    pass
                else:
                    completed.scratch.cleanup()
                    raise AssertionError('active cancellation did not raise CancelledError')
                report['cancel_seconds'] = perf_counter() - cancelled_at
            report['active_cancel_confirmed'] = True
        else:
            result = prepare_column_values(source, selection, edits.copy(), column, cancel=token)
            report['prepare_seconds'] = perf_counter() - start

            def page(name, search, offset):
                began = perf_counter()
                answer = column_values_page(result, search, offset, cancel=Cancellation())
                report[name + '_seconds'] = perf_counter() - began
                assert len(answer[0]) <= 200
                return answer

            first, more = page('first_page', '', 0)
            if column == 'state':
                count = rows // 2
                expected = {None: (count + 2) // 3, 'ёж': (count + 1) // 3, '': count // 3}
                old = (None, '', 'ёж')[(rows - 2) % 3]
                expected[old] -= 1
                expected['state%_edited'] = 1
                assert dict(first) == expected and not more
                unicode, unicode_more = page('unicode_search', 'ЁЖ', 0)
                assert unicode == [('ёж', expected['ёж'])] and not unicode_more
                expected_literal = [('state%_edited', 1)]
                distinct = 4
            else:
                assert first == [(f'{2 * i + 1:010}', 1) for i in range(200)] and more
                second, more = page('second_page', '', 200)
                assert second == [(f'{2 * i + 1:010}', 1) for i in range(200, 400)] and more
                count = rows // 2
                last, more = page('last_page', '', count - 200)
                assert last == [*( (f'{2 * i + 1:010}', 1) for i in range(count - 200, count - 1)),
                                ('id%_edited', 1)] and not more
                expected_literal = [('id%_edited', 1)]
                distinct = count
            literal, more = page('literal_search', '%_', 0)
            assert literal == expected_literal and not more
            report['measured_rss_high_water_bytes'] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (
                1 if sys.platform == 'darwin' else 1024)
            verification = perf_counter()
            with Cancellation().connection() as connection:
                actual = connection.execute(
                    'SELECT count(*), sum("Frequency"), min("Frequency"), max("Frequency") FROM read_parquet(?)',
                    [str(result.path)],
                ).fetchone()
            assert actual[0] == distinct and actual[1] == rows // 2
            if column == 'id':
                assert actual[2:] == (1, 1)
            report.update(distinct_values=actual[0], frequency_sum=actual[1], min_frequency=actual[2],
                          max_frequency=actual[3], first_page_rows=len(first),
                          literal_rows=literal, validation_seconds=perf_counter() - verification,
                          result_bytes=result.path.stat().st_size, bounded_page_verified=True)
        report['operation_seconds'] = perf_counter() - start
    finally:
        cleanup = perf_counter()
        if result is not None:
            result.scratch.cleanup()
        edits.store._finalizer()
        report['cleanup_seconds'] = perf_counter() - cleanup
    report.update(rss_high_water_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (
        1 if sys.platform == 'darwin' else 1024),
        source_revision_unchanged=file_revision(source) == revision,
        temporary_files_after_cleanup=[str(p.relative_to(scratch)) for p in scratch.rglob('*') if p.is_file()])
    assert report['source_revision_unchanged'] and not report['temporary_files_after_cleanup']
    print(json.dumps(report, ensure_ascii=False), flush=True)


def run_worker(root, source, rows, column, scenario):
    with TemporaryDirectory(prefix=f'facet-{rows}-{column}-{scenario}-', dir=root) as temporary:
        scratch = Path(temporary)
        stem = f'{rows}-{column}-{scenario}'
        with (root / f'{stem}.stderr').open('w') as error:
            process = subprocess.Popen(
                [sys.executable, __file__, '--worker', str(source), str(rows), column, scenario],
                env={**os.environ, 'TMPDIR': str(scratch)}, stdout=subprocess.PIPE, stderr=error, text=True,
            )
            peak = 0
            began = perf_counter()
            while process.poll() is None:
                peak = max(peak, temporary_bytes(scratch))
                if perf_counter() - began > 900:
                    process.kill()
                    raise TimeoutError(stem)
                sleep(0.02)
            output = process.communicate()[0]
            (root / f'{stem}.stdout').write_text(output, encoding='utf-8')
            if process.returncode:
                raise RuntimeError(f'{stem} failed; see {root / (stem + ".stderr")}')
        report = json.loads(output)
        report.update(sampled_temporary_peak_bytes=peak, temporary_sample_interval_seconds=0.02,
                      worker_wall_seconds=perf_counter() - began)
        print(json.dumps(report, ensure_ascii=False), flush=True)
        return report


def main():
    if len(sys.argv) > 1 and sys.argv[1] == '--worker':
        worker(Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4], sys.argv[5])
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--source5', type=Path, required=True)
    parser.add_argument('--rows', type=int, nargs='+', default=[5_000_000, 20_000_000])
    parser.add_argument('--skip-cancel', action='store_true')
    args = parser.parse_args()
    args.root.mkdir(parents=True, exist_ok=True)
    reports = []
    metadata = {'platform': platform.platform(), 'format': CsvFormat().__dict__, 'measurements': reports}
    for rows in args.rows:
        assert rows >= 1000 and rows % 2 == 0
        source = args.source5 if rows == 5_000_000 else args.root / f'input-{rows}.csv'
        if not source.exists():
            began = perf_counter()
            generate(source, rows)
            print(json.dumps({'generated_rows': rows, 'source_bytes': source.stat().st_size,
                              'generation_seconds': perf_counter() - began}), flush=True)
        cases = [('state', 'measure'), ('id', 'measure')]
        if not args.skip_cancel:
            cases.append(('id', 'cancel'))
        for column, scenario in cases:
            reports.append(run_worker(args.root, source, rows, column, scenario))
            (args.root / 'benchmarks.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + '\n',
                                                       encoding='utf-8')


if __name__ == '__main__':
    main()

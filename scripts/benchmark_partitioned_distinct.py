"""Sequential distinct/facet resource checks, including active cancellation of each disk phase."""

import argparse
import hashlib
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

from csv_workbench import column_values, core, wide
from csv_workbench.column_values import column_values_page, prepare_column_values
from csv_workbench.core import Cancellation, CsvFormat, Selection, file_revision
from csv_workbench.edits import DiskEdits

DEFAULT_SOURCE5 = Path('/private/tmp/csv-workbench-manual-d958039/fixtures/manual-5000000.csv')
DEFAULT_SOURCE20 = Path('/private/tmp/csv-filter-column-values-20261208/input-20000000.csv')
ACTIVE_SECONDS = 0.005


def api_fingerprints():
    return {module.__name__: hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()
            for module in (core, wide, column_values)}


def rss_bytes():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == 'darwin' else 1024)


def quote(value):
    return '' if value is None else '"' + str(value).replace('"', '""') + '"'


def generate(path, rows):
    """Reproduce the existing eight-column fixture only when no reusable source exists."""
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


def active_copy_frame(thread_id, phase, token):
    """Observe a native COPY call, distinguishing the helper's group and sort locals."""
    frame = sys._current_frames().get(thread_id)
    while frame is not None:
        function = frame.f_code.co_name
        candidate = None
        if function == 'prepare_narrow_editable_result':
            candidate = 'ingest'
        elif function == 'write_distinct_result':
            candidate = 'sort' if 'ordered' in frame.f_locals else 'group'
        if candidate == phase:
            line = linecache.getline(frame.f_code.co_filename, frame.f_lineno).strip()
            call = ''.join(linecache.getline(frame.f_code.co_filename, frame.f_lineno + i)
                           for i in range(3))
            connection = frame.f_locals.get('connection')
            if (
                'connection.execute' in line and 'SET ' not in line and 'COPY' in call
                and connection is not None and token.active is connection
            ):
                return {
                    'phase': phase, 'function': function, 'line': line, 'lineno': frame.f_lineno,
                    'connection_id': id(connection),
                    'bucket': frame.f_locals.get('bucket') if phase == 'group' else None,
                }
        frame = frame.f_back
    return None


def cancel_phase(source, selection, edits, column, phase, token, scratch, report):
    entered = Event()
    identity = []

    def work():
        identity.append(get_ident())
        entered.set()
        return prepare_column_values(source, selection, edits.copy(), column, cancel=token)

    began = perf_counter()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(work)
        assert entered.wait(5)
        observed_at = None
        signature = None
        while True:
            if future.done():
                completed = future.result()
                completed.scratch.cleanup()
                raise AssertionError(f'preparation completed before active {phase} cancellation')
            frame = active_copy_frame(identity[0], phase, token)
            if frame is not None:
                current = frame['connection_id'], frame['lineno'], frame['bucket']
                if current != signature:
                    signature, observed_at = current, perf_counter()
                # Reject a phase that finished while the observer was waking up.
                if (
                    perf_counter() - observed_at >= ACTIVE_SECONDS and not future.done()
                    and active_copy_frame(identity[0], phase, token) == frame
                ):
                    break
            else:
                signature = observed_at = None
            if perf_counter() - began > 120:
                token.cancel()
                raise TimeoutError(f'no continuous native {phase} COPY observed within 120 seconds')
            sleep(0.001)
        report.update(
            active_native_copy_frame=frame, active_connection=True, future_alive_before_cancel=True,
            observed_native_seconds=perf_counter() - observed_at,
            seconds_before_cancel=perf_counter() - began,
            scratch_bytes_before_cancel=temporary_bytes(scratch),
        )
        cancelled_at = perf_counter()
        token.cancel()
        try:
            completed = future.result(timeout=30)
        except CancelledError:
            pass
        else:
            completed.scratch.cleanup()
            raise AssertionError(f'active {phase} cancellation did not raise CancelledError')
        report['cancel_seconds'] = perf_counter() - cancelled_at
    report['active_cancel_confirmed'] = True


def measure(source, rows, column, selection, edits, token, report):
    start = perf_counter()
    result = prepare_column_values(source, selection, edits.copy(), column, cancel=token)
    try:
        report['prepare_seconds'] = perf_counter() - start
        watermarks = report['rss_watermarks_bytes'] = {'after_prepare': rss_bytes()}

        def page(name, search, offset):
            began = perf_counter()
            answer = column_values_page(result, search, offset, cancel=Cancellation())
            report[name + '_seconds'] = perf_counter() - began
            watermarks['after_' + name] = rss_bytes()
            assert len(answer[0]) <= 200
            return answer

        first, more = page('first_page', '', 0)
        count = rows // 2
        if column == 'state':
            expected = {None: (count + 2) // 3, 'ёж': (count + 1) // 3, '': count // 3}
            old = (None, '', 'ёж')[(rows - 2) % 3]
            expected[old] -= 1
            expected['state%_edited'] = 1
            assert dict(first) == expected and not more
            assert page('last_page', '', 0) == (first, False)
            unicode, unicode_more = page('unicode_search', 'ЁЖ', 0)
            assert unicode == [('ёж', expected['ёж'])] and not unicode_more
            expected_literal = [('state%_edited', 1)]
            distinct = 4
        else:
            assert first == [(f'{2 * i + 1:010}', 1) for i in range(200)] and more
            second, more = page('second_page', '', 200)
            assert second == [(f'{2 * i + 1:010}', 1) for i in range(200, 400)] and more
            last, more = page('last_page', '', count - 200)
            assert last == [*((f'{2 * i + 1:010}', 1) for i in range(count - 200, count - 1)),
                            ('id%_edited', 1)] and not more
            assert page('unicode_search', 'ЁЖ', 0) == ([], False)
            expected_literal = [('id%_edited', 1)]
            distinct = count
        literal, more = page('literal_search', '%_', 0)
        assert literal == expected_literal and not more
        verification = perf_counter()
        with Cancellation().connection() as connection:
            actual = connection.execute(
                'SELECT count(*),sum("Frequency"),min("Frequency"),max("Frequency") FROM read_parquet(?)',
                [str(result.path)],
            ).fetchone()
        assert actual[0] == distinct and actual[1] == count
        if column == 'id':
            assert actual[2:] == (1, 1)
        else:
            assert actual[2:] == (min(expected.values()), max(expected.values()))
        watermarks['after_verification'] = rss_bytes()
        report.update(
            distinct_values=actual[0], frequency_sum=actual[1], min_frequency=actual[2],
            max_frequency=actual[3], first_page_rows=len(first), literal_rows=literal,
            validation_seconds=perf_counter() - verification,
            result_bytes=result.path.stat().st_size, bounded_page_verified=True,
        )
    finally:
        cleanup = perf_counter()
        result.scratch.cleanup()
        report['result_cleanup_seconds'] = perf_counter() - cleanup


def worker(source, rows, column, scenario):
    import duckdb
    import polars

    scratch = Path(os.environ['TMPDIR'])
    revision = file_revision(source)
    edits = DiskEdits()
    edits[(rows - 2, 0)] = 'id%_edited'
    edits[(rows - 2, 3)] = 'state%_edited'
    selection = Selection(
        filters=(('json', 'ёж'),), sort_column='id', descending=True,
        value_filters=(('group', ('keep',)), (column, ('never-selected',))),
    )
    token = Cancellation()
    report = {
        'rows': rows, 'column': column, 'scenario': scenario, 'source': str(source),
        'source_bytes': source.stat().st_size, 'effective_rows': rows // 2,
        'duckdb': duckdb.__version__, 'polars': polars.__version__, 'python': platform.python_version(),
        'api_fingerprints': api_fingerprints(), 'rss_before_operation_bytes': rss_bytes(),
    }
    began = perf_counter()
    try:
        if scenario.startswith('cancel-'):
            cancel_phase(source, selection, edits, column, scenario.removeprefix('cancel-'),
                         token, scratch, report)
        else:
            measure(source, rows, column, selection, edits, token, report)
        report['operation_seconds'] = perf_counter() - began
    finally:
        cleanup = perf_counter()
        edits.store._finalizer()
        report['cleanup_seconds'] = perf_counter() - cleanup
    report.update(
        rss_high_water_bytes=rss_bytes(), source_revision_unchanged=file_revision(source) == revision,
        temporary_files_after_cleanup=[str(path.relative_to(scratch))
                                       for path in scratch.rglob('*') if path.is_file()],
    )
    assert report['source_revision_unchanged'] and not report['temporary_files_after_cleanup']
    print(json.dumps(report, ensure_ascii=False), flush=True)


def run_worker(root, source, rows, column, scenario):
    stem = f'{rows}-{column}-{scenario}'
    with TemporaryDirectory(prefix=stem + '-', dir=root) as temporary:
        scratch = Path(temporary)
        with (root / f'{stem}.stderr').open('w', encoding='utf-8') as error:
            process = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), '--worker', str(source), str(rows), column, scenario],
                env={**os.environ, 'TMPDIR': str(scratch)}, stdout=subprocess.PIPE, stderr=error, text=True,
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
    parser.add_argument('--source5', type=Path, default=DEFAULT_SOURCE5)
    parser.add_argument('--source20', type=Path)
    parser.add_argument('--rows', type=int, nargs='+', default=[5_000_000, 20_000_000])
    parser.add_argument('--skip-cancel', action='store_true')
    args = parser.parse_args()
    if any(rows < 1000 or rows % 2 for rows in args.rows):
        parser.error('Choose even row counts of at least 1000.')
    if args.source20 is not None and not args.source20.is_file():
        parser.error('--source20 must refer to an existing fixture.')
    args.root.mkdir(parents=True, exist_ok=True)
    reports = []
    metadata = {
        'platform': platform.platform(), 'format': CsvFormat().__dict__,
        'harness_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'api_fingerprints': api_fingerprints(), 'active_observation_seconds': ACTIVE_SECONDS,
        'measurements': reports,
    }
    for rows in args.rows:
        source = args.root / f'input-{rows}.csv'
        if rows == 5_000_000 and args.source5.exists():
            source = args.source5
        elif rows == 20_000_000:
            source = args.source20 or (DEFAULT_SOURCE20 if DEFAULT_SOURCE20.exists() else source)
        if not source.exists():
            began = perf_counter()
            generate(source, rows)
            print(json.dumps({'generated_rows': rows, 'source_bytes': source.stat().st_size,
                              'generation_seconds': perf_counter() - began}), flush=True)
        cases = [('state', 'measure'), ('id', 'measure')]
        if not args.skip_cancel:
            cases.extend(('id', f'cancel-{phase}') for phase in ('ingest', 'group', 'sort'))
        for column, scenario in cases:
            if api_fingerprints() != metadata['api_fingerprints']:
                raise RuntimeError('Source API changed during the benchmark; restart with stable sources.')
            report = run_worker(args.root, source, rows, column, scenario)
            assert report['api_fingerprints'] == metadata['api_fingerprints']
            reports.append(report)
            (args.root / 'benchmarks.json').write_text(
                json.dumps(metadata, ensure_ascii=False, indent=2) + '\n', encoding='utf-8',
            )


if __name__ == '__main__':
    main()

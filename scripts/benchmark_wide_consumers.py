"""Measure SQL/comparison on generated wide CSVs: SOURCE RIGHT REPORT.json.

RIGHT changes n2 of the first record and may remove the second record and add
one at the end; n0 must be unique. Generate this pair with --prepare-fixtures
SOURCE DIRECTORY. Each operation runs in a fresh process; inputs are read-only.
"""

import argparse
import csv
import hashlib
import heapq
import json
import os
import platform
import resource
import subprocess
import sys
import traceback
from collections import Counter
from concurrent.futures import CancelledError, ThreadPoolExecutor
from contextlib import closing, contextmanager
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
from time import perf_counter, sleep

import duckdb

from csv_workbench import compare as comparison
from csv_workbench import core
from csv_workbench.compare import compare_csv

sql_source = import_module('csv_workbench.sql_source') if find_spec('csv_workbench.sql_source') else None

OPERATIONS = ('sql-group', 'sql-narrow', 'sql-preview', 'compare', 'cancel-sql',
              'cancel-compare', 'cancel-sql-query', 'cancel-compare-merge')
QUERIES = {
    'sql-group': 'SELECT n1, count(*) AS n FROM csv_data GROUP BY n1 ORDER BY n1',
    'sql-narrow': 'SELECT n0, n2 FROM csv_data ORDER BY n0 DESC',
    'sql-preview': 'SELECT * FROM csv_data',
    'cancel-sql-query': ('SELECT sum(length(a.n2 || b.n2 || CAST(r.i AS VARCHAR))) AS n '
                         'FROM csv_data a CROSS JOIN csv_data b CROSS JOIN range(1000) r(i)'),
}


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def update_row_hash(hasher, row):
    hasher.update(json.dumps(row, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
    hasher.update(b'\n')


def persist_report(report, path):
    compact = {**report}
    for name in ('source', 'right'):
        source = report[name]
        compact[name] = {key: value for key, value in source.items()
                         if key not in ('first', 'second', 'last', 'keys', 'narrow')}
        for sample in ('first', 'second', 'last'):
            if sample in source and source[sample] is not None:
                row = source[sample]
                compact[name][f'{sample}_row_sample'] = [*row[:4], row[-1]]
                compact[name][f'{sample}_row_sha256'] = hashlib.sha256(
                    json.dumps(row, ensure_ascii=False, separators=(',', ':')).encode()
                ).hexdigest()
    path.write_text(json.dumps(compact, ensure_ascii=False, indent=2) + '\n')


def describe(path):
    with path.open(encoding='utf-8', newline='') as stream:
        headers = next(csv.reader(stream))
    # Python 3.12's QUOTE_NOTNULL reader merges NULL/empty; use the app's parser.
    with closing(core.iter_csv_rows(path, headers, core.Cancellation(), core.CsvFormat())) as records:
        count = 0
        first = second = last = None
        narrow = []
        preview_sample = []
        preview_hash = hashlib.sha256()
        keys, groups = set(), Counter()
        for count, row in enumerate(records, 1):
            assert len(row) == len(headers), 'inconsistent fixture width'
            assert row[0] and row[0] not in keys, 'fixture n0 must be unique'
            keys.add(row[0])
            groups[row[1]] += 1
            if first is None:
                first = row
            elif second is None:
                second = row
            if len(preview_sample) < 3:
                preview_sample.append(row[:4])
            if count <= core.PAGE_SIZE:
                update_row_hash(preview_hash, row)
            last = row
            heapq.heappush(narrow, (row[0], row[2]))
            if len(narrow) > core.PAGE_SIZE:
                heapq.heappop(narrow)
    assert count >= 2 and len(headers) >= 4000
    assert headers == [f'n{i}' for i in range(len(headers))]
    return {'path': str(path), 'bytes': path.stat().st_size, 'sha256': digest(path),
            'rows': count, 'columns': len(headers), 'first': first, 'second': second,
            'last': last, 'keys': sorted(keys), 'narrow': sorted(narrow, reverse=True),
            'preview_sample': preview_sample, 'preview_rows_hashed': min(count, core.PAGE_SIZE),
            'preview_rows_sha256': preview_hash.hexdigest(), 'groups': sorted(groups.items())}


def prepare_fixtures(source, directory):
    directory.mkdir(parents=True, exist_ok=True)
    left, right = directory / 'left.csv', directory / 'right.csv'
    assert source.resolve() not in (left.resolve(), right.resolve())
    assert not left.exists() and not right.exists(), 'fixture outputs already exist'
    before = digest(source)
    with source.open(encoding='utf-8', newline='') as input_file:
        headers = next(csv.reader(input_file))
    with (closing(core.iter_csv_rows(source, headers, core.Cancellation(), core.CsvFormat())) as records,
          left.open('w', encoding='utf-8', newline='') as left_file,
          right.open('w', encoding='utf-8', newline='') as right_file):
        writers = [csv.writer(stream, quoting=csv.QUOTE_NOTNULL)
                   for stream in (left_file, right_file)]
        for writer in writers:
            writer.writerow(headers)
        count = 0
        for count, row in enumerate(records, 1):
            row = list(row)
            row[0] = f'{count:06}'
            writers[0].writerow(row)
            if count == 1:
                changed = row.copy()
                changed[2] = 'changed-ёж'
                writers[1].writerow(changed)
            elif count != 2:
                writers[1].writerow(row)
        assert count >= 2
        added = row.copy()
        added[0], added[2] = f'{count + 1:06}', 'added-ёж'
        writers[1].writerow(added)
    assert digest(source) == before
    manifest = {'original': str(source), 'original_sha256': before,
                'original_unchanged': True, 'rows': count, 'columns': len(headers),
                'left': str(left), 'right': str(right),
                'changes': {'Changed': 1, 'Removed': 1, 'Added': 1}}
    (directory / 'fixture.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps(manifest), flush=True)


class Activity:
    def __init__(self, targets):
        self.targets = targets
        self.started = Event()
        self.lock = Lock()
        self.running = False
        self.phase = None

    @contextmanager
    def during(self, phase):
        if phase not in self.targets:
            yield
            return
        with self.lock:
            self.phase, self.running = phase, True
            self.started.set()
        try:
            yield
        finally:
            with self.lock:
                self.running = False


def worker(operation, source, right, metadata):
    description = json.loads(metadata.read_text())
    targets = ({'duckdb-query'} if operation == 'cancel-sql-query' else
               {'comparison-merge'} if operation == 'cancel-compare-merge' else
               {'duckdb-source-scan', 'streaming-source-ingestion'})
    activity = Activity(targets)

    class ObservedRelation:
        def __init__(self, relation):
            self.relation = relation

        def limit(self, *args, **kwargs):
            return ObservedRelation(self.relation.limit(*args, **kwargs))

        def fetchall(self):
            with activity.during('duckdb-query'):
                return self.relation.fetchall()

        def fetchmany(self, *args, **kwargs):
            with activity.during('duckdb-query'):
                return self.relation.fetchmany(*args, **kwargs)

        def __getattr__(self, name):
            return getattr(self.relation, name)

    class ObservedCancellation(core.Cancellation):
        @contextmanager
        def connection(self, *args, **kwargs):
            with super().connection(*args, **kwargs) as connection:
                class ObservedConnection:
                    def execute(self, statement, *args, **kwargs):
                        heavy = statement.startswith(('CREATE TABLE csv_data AS',
                                                      'COPY (SELECT * FROM read_csv'))
                        if heavy:
                            with activity.during('duckdb-source-scan'):
                                result = connection.execute(statement, *args, **kwargs)
                        else:
                            result = connection.execute(statement, *args, **kwargs)
                        return self if result is connection else result

                    def sql(self, *args, **kwargs):
                        return ObservedRelation(connection.sql(*args, **kwargs))

                    def __getattr__(self, name):
                        return getattr(connection, name)

                yield ObservedConnection()

    token = ObservedCancellation()
    original_rows = core.iter_csv_rows
    original_compare_rows = getattr(comparison, 'iter_csv_rows', None)
    original_sql_rows = getattr(sql_source, 'iter_csv_rows', None)
    original_merge = getattr(comparison, 'merge_wide_rows', None)

    def observed_rows(*args, **kwargs):
        with closing(original_rows(*args, **kwargs)) as rows:
            first = next(rows, None)
            if first is not None:
                with activity.during('streaming-source-ingestion'):
                    yield first
                    yield from rows

    def observed_merge(*args, **kwargs):
        with closing(original_merge(*args, **kwargs)) as rows:
            first = next(rows, None)
            if first is not None:
                with activity.during('comparison-merge'):
                    yield first
                    yield from rows

    def run():
        if operation.startswith('sql-') or operation in ('cancel-sql', 'cancel-sql-query'):
            query = QUERIES['sql-group'] if operation == 'cancel-sql' else QUERIES[operation]
            headers, rows, more = core.query_csv(source, query, cancel=token)
            if operation in ('sql-group', 'cancel-sql'):
                assert headers == ['n1', 'n'] and not more
                assert rows == [tuple(group) for group in description['source']['groups']]
            elif operation == 'sql-narrow':
                assert headers == ['n0', 'n2'] and more
                assert rows == [tuple(row) for row in description['source']['narrow']]
            elif operation == 'sql-preview':
                assert headers == [f'n{i}' for i in range(description['source']['columns'])]
                assert len(rows) == core.PAGE_SIZE and more
                assert rows[0] == tuple(description['source']['first'])
                assert [row[:4] for row in rows[:3]] == [
                    tuple(row) for row in description['source']['preview_sample']]
                actual_hash = hashlib.sha256()
                for row in rows:
                    update_row_hash(actual_hash, row)
                assert actual_hash.hexdigest() == description['source']['preview_rows_sha256']
            verification = {'verified_result_rows': len(rows), 'verified_result_columns': len(headers)}
            if operation == 'sql-preview':
                verification['verified_preview_rows_sha256'] = actual_hash.hexdigest()
            return verification
        result, counts, (headers, rows, more) = compare_csv(source, right, 'n0', cancel=token)
        try:
            expected = [('Changed', description['source']['first'], description['right']['first'])]
            removed = set(description['source']['keys']) - set(description['right']['keys'])
            added = set(description['right']['keys']) - set(description['source']['keys'])
            if removed:
                assert removed == {description['source']['second'][0]}
                expected.append(('Removed', description['source']['second'], None))
            if added:
                assert added == {description['right']['last'][0]}
                expected.append(('Added', None, description['right']['last']))
            expected.sort(key=lambda item: (item[1] or item[2])[0])
            assert counts == dict(Counter(item[0] for item in expected))
            assert not more and len(rows) == len(expected)
            assert len(headers) == description['source']['columns'] * 2
            for index in range(1, description['source']['columns']):
                assert headers[2 * index:2 * index + 2] == [f'Before: n{index}', f'After: n{index}']
            for row, (status, before, after) in zip(rows, expected, strict=True):
                assert row[:2] == (status, (before or after)[0])
                values = [value for index in range(1, description['source']['columns'])
                          for value in (before[index] if before else None,
                                        after[index] if after else None)]
                assert list(row[2:]) == values
            return {'verified_counts': counts, 'verified_result_columns': len(headers)}
        finally:
            result.scratch.cleanup()

    start = perf_counter()
    details = ({'requested_cancel_phases': sorted(targets), 'active_cancellation': False}
               if operation.startswith('cancel-') else {})
    core.iter_csv_rows = observed_rows
    if original_compare_rows is original_rows:
        comparison.iter_csv_rows = observed_rows
    if original_sql_rows is original_rows:
        sql_source.iter_csv_rows = observed_rows
    if original_merge is not None:
        comparison.merge_wide_rows = observed_merge
    try:
        if operation.startswith('cancel-'):
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(run)
                deadline = perf_counter() + max(1, description['operation_timeout_seconds'] - 10)
                while not activity.started.wait(0.01) and not future.done():
                    if perf_counter() >= deadline:
                        token.cancel()
                        raise AssertionError('Requested active phase did not start within time budget')
                if not activity.started.is_set():
                    if future.done():
                        future.result()
                    raise AssertionError('Operation completed without reaching requested phase')
                sleep(0.05)
                with activity.lock:
                    active = activity.running and not future.done()
                    phase = activity.phase
                if not active:
                    future.result()
                    details.update(status='completed-before-cancel', active_cancellation=False)
                else:
                    cancelled = perf_counter()
                    token.cancel()
                    try:
                        future.result(timeout=30)
                    except CancelledError:
                        details.update(status='cancelled', active_cancellation=True,
                                       active_phase=phase,
                                       cancellation_seconds=perf_counter() - cancelled)
                    else:
                        raise AssertionError('Active operation did not acknowledge cancellation')
        else:
            details.update(status='success', **run())
    except Exception as error:  # noqa: BLE001 - retain failed operations as benchmark evidence
        details.update(status='failed', error_type=type(error).__name__, error=str(error),
                       traceback=traceback.format_exc(limit=8))
    finally:
        core.iter_csv_rows = original_rows
        if original_compare_rows is not None:
            comparison.iter_csv_rows = original_compare_rows
        if original_sql_rows is not None:
            sql_source.iter_csv_rows = original_sql_rows
        if original_merge is not None:
            comparison.merge_wide_rows = original_merge
        if operation.startswith('cancel-'):
            details['cancel_phase_reached'] = activity.started.is_set()
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    details.update(seconds=perf_counter() - start,
                   peak_rss_bytes=rss * (1 if sys.platform == 'darwin' else 1024),
                   retained_temporary_files=[str(path.relative_to(Path(os.environ['TMPDIR'])))
                                             for path in Path(os.environ['TMPDIR']).rglob('*')
                                             if path.is_file()])
    details['temporary_cleanup_complete'] = not details['retained_temporary_files']
    if not details['temporary_cleanup_complete']:
        details.update(operation_status_before_verification=details['status'],
                       status='failed-verification',
                       verification_error='Temporary files remained after operation cleanup')
    print(json.dumps(details), flush=True)


def measure(operation, source, right, metadata, timeout):
    with TemporaryDirectory(prefix='csv-wide-consumer-') as directory:
        root = Path(directory)
        process = subprocess.Popen(
            [sys.executable, __file__, '--worker', operation, str(source), str(right), str(metadata)],
            env={**os.environ, 'TMPDIR': directory}, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True,
        )
        started, peak = perf_counter(), 0
        scans = 0
        scan_total = sleep_total = longest_scan = 0.0
        timed_out = False
        while process.poll() is None:
            scan_started = perf_counter()
            size = 0
            for path in root.rglob('*'):
                try:
                    if path.is_file():
                        size += path.stat().st_size
                except FileNotFoundError:
                    pass
            scan_seconds = perf_counter() - scan_started
            scans += 1
            scan_total += scan_seconds
            longest_scan = max(longest_scan, scan_seconds)
            peak = max(peak, size)
            if perf_counter() - started > timeout:
                timed_out = True
                process.kill()
                break
            delay = max(0.01, scan_seconds * 9)
            sleep_total += delay
            sleep(delay)
        stdout, stderr = process.communicate()
        result = {'operation': operation, 'parent_seconds': perf_counter() - started,
                  'observed_peak_temporary_file_bytes': peak,
                  'temporary_poll_samples': scans,
                  'temporary_poll_scan_seconds': scan_total,
                  'temporary_poll_sleep_seconds': sleep_total,
                  'temporary_poll_max_scan_seconds': longest_scan}
        if timed_out or process.returncode:
            result.update(status='timeout' if timed_out else 'worker-failed',
                          returncode=process.returncode, peak_rss_bytes=None)
        else:
            result.update(json.loads(stdout))
        if stderr:
            result['stderr'] = stderr
        return result


def main():
    if len(sys.argv) > 1 and sys.argv[1] == '--worker':
        worker(sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4]), Path(sys.argv[5]))
        return
    if len(sys.argv) == 4 and sys.argv[1] == '--prepare-fixtures':
        prepare_fixtures(Path(sys.argv[2]).resolve(strict=True), Path(sys.argv[3]))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('right', type=Path)
    parser.add_argument('report', type=Path)
    parser.add_argument('--operations', nargs='+', choices=OPERATIONS, default=OPERATIONS)
    parser.add_argument('--timeout', type=float, default=120)
    parser.add_argument('--reuse-metadata', type=Path,
                        help='Reuse full private fixture descriptions; final source hashes are checked.')
    parser.add_argument('--resume-report', action='store_true',
                        help='Append new operations when source hashes and runtime fingerprints match.')
    args = parser.parse_args()
    source, right = args.source.resolve(strict=True), args.right.resolve(strict=True)
    descriptions = json.loads(args.reuse_metadata.read_text()) if args.reuse_metadata else None
    if descriptions:
        for name, path in (('source', source), ('right', right)):
            assert descriptions[name]['path'] == str(path), 'metadata source path differs'
            assert descriptions[name]['bytes'] == path.stat().st_size, 'metadata source size differs'
            assert descriptions[name]['sha256'] == digest(path), 'metadata source hash differs'
            assert all(key in descriptions[name] for key in
                       ('first', 'second', 'last', 'keys', 'narrow', 'preview_rows_sha256'))
    report = {'platform': platform.platform(), 'python': platform.python_version(),
              'duckdb': duckdb.__version__, 'duckdb_memory_limit': '512MiB',
              'runtime': {'core': core.__file__, 'core_sha256': digest(Path(core.__file__)),
                          'compare': comparison.__file__,
                          'compare_sha256': digest(Path(comparison.__file__)),
                          'sql_source': sql_source.__file__ if sql_source else None,
                          'sql_source_sha256': digest(Path(sql_source.__file__)) if sql_source else None},
              'source': descriptions['source'] if descriptions else describe(source),
              'right': descriptions['right'] if descriptions else describe(right),
              'reused_metadata': str(args.reuse_metadata.resolve()) if args.reuse_metadata else None,
              'queries': QUERIES,
              'operation_timeout_seconds': args.timeout,
              'temporary_disk_poll_minimum_sleep_seconds': 0.01,
              'temporary_disk_poll_scan_sleep_multiplier': 9,
              'method': {'process': 'Fresh child per operation; imports before operation timer.',
                         'operation_scope': 'Public API, result verification and scratch cleanup; '
                                            'input metadata/hash prepasses are outside the timer.',
                         'filesystem_cache': 'Not reset; OS-managed warm cache, not cold I/O. '
                                             + ('Saved fixture descriptions reused without fresh '
                                                'parsing prepasses; source hashes checked before '
                                                'workers and again after operations.'
                                                if descriptions else
                                                'Input-verification prepasses read both files '
                                                'before timing; final hashes checked afterwards.'),
                         'rss': 'resource.ru_maxrss process-lifetime peak, macOS bytes/Linux KiB.',
                         'temporary_disk': 'Visible file-size scan followed by sleep(max(0.01s, '
                                           '9*scan_wall_seconds)), targeting <=10% monitoring wall time; '
                                           'variable interval and observed peak only. Allocated blocks '
                                           'and open-unlinked files unmeasured; inputs excluded.',
                         'preview_hash': 'First200 rows, ordered compact JSON arrays, UTF-8 without '
                                         'ASCII escapes, one LF after each row; strings and NULL distinct.',
                         'cancel': 'Actual delegated DuckDB read or real streaming row observed; '
                                   '50ms later require active call and unfinished future before cancel.'},
              'results': []}
    assert report['source']['rows'] == report['right']['rows']
    assert report['source']['columns'] == report['right']['columns']
    if args.resume_report:
        previous = json.loads(args.report.read_text())
        assert previous['runtime'] == report['runtime'], 'runtime changed between report runs'
        assert previous['queries'] == report['queries'], 'queries changed between report runs'
        assert previous['method'] == report['method'], 'measurement method changed between runs'
        assert previous['operation_timeout_seconds'] == report['operation_timeout_seconds']
        for name in ('platform', 'python', 'duckdb', 'temporary_disk_poll_minimum_sleep_seconds',
                     'temporary_disk_poll_scan_sleep_multiplier'):
            assert previous[name] == report[name], f'{name} changed between runs'
        for name in ('source', 'right'):
            assert previous[name]['sha256'] == report[name]['sha256'], 'source changed between runs'
        assert not set(args.operations) & {item['operation'] for item in previous['results']}
        report['results'] = previous['results']
    with TemporaryDirectory(prefix='csv-wide-consumer-control-') as directory:
        metadata = Path(directory) / 'metadata.json'
        metadata.write_text(json.dumps(report))
        for operation in args.operations:
            result = measure(operation, source, right, metadata, args.timeout)
            report['results'].append(result)
            persist_report(report, args.report)
            summary = {key: value for key, value in result.items() if key not in ('traceback', 'stderr', 'error')}
            if 'error' in result:
                summary['error'] = result['error'].splitlines()[0]
            print(json.dumps(summary), flush=True)
    report['sources_unchanged'] = (digest(source) == report['source']['sha256']
                                   and digest(right) == report['right']['sha256'])
    persist_report(report, args.report)
    assert report['sources_unchanged']


if __name__ == '__main__':
    main()

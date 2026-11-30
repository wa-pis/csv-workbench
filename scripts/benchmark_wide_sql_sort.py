"""Measure full-width SQL sorting: SOURCE REPORT.json [--metadata CACHE.json].

Use the unchanged left.csv fixtures prepared by benchmark_wide_consumers.py.
Each operation runs in a fresh child. Expected rows are streamed and hashed
before timing; the cached oracle contains at most 210 keys and complete-row hashes.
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
from concurrent.futures import CancelledError, ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

import duckdb
from benchmark_wide_consumers import Activity, digest, update_row_hash

from csv_workbench import core, sql_sort, sql_source

QUERIES = {
    'sort': 'SELECT * FROM csv_data ORDER BY n0 DESC',
    'sort-limit-offset': 'SELECT * FROM csv_data ORDER BY n0 DESC LIMIT 201 OFFSET 10',
}
OPERATIONS = (*QUERIES, 'cancel-query')


def row_digest(row):
    value = hashlib.sha256()
    update_row_hash(value, row)
    return value.hexdigest()


def signature(rows):
    return hashlib.sha256(json.dumps(rows, separators=(',', ':')).encode()).hexdigest()


def describe(source):
    before = digest(source)
    with source.open(encoding='utf-8', newline='') as stream:
        headers = next(csv.reader(stream))
    assert headers == [f'n{i}' for i in range(len(headers))] and len(headers) >= 4000
    largest, keys = [], set()
    with closing(core.iter_csv_rows(source, headers, core.Cancellation(), core.CsvFormat())) as records:
        count = 0
        for count, row in enumerate(records, 1):
            assert len(row) == len(headers)
            assert row[0] and row[0] not in keys, 'fixture n0 must be unique'
            keys.add(row[0])
            heapq.heappush(largest, (row[0], row_digest(row)))
            if len(largest) > core.PAGE_SIZE + 10:
                heapq.heappop(largest)
    assert count > core.PAGE_SIZE + 10 and digest(source) == before
    return {'path': str(source), 'bytes': source.stat().st_size, 'sha256': before,
            'rows': count, 'columns': len(headers),
            'ordered_row_hashes': sorted(largest, reverse=True)}


def expected_rows(description, operation):
    offset = 10 if operation == 'sort-limit-offset' else 0
    return description['ordered_row_hashes'][offset:offset + core.PAGE_SIZE]


def worker(operation, source, metadata):
    description = json.loads(metadata.read_text())
    activity = Activity({'duckdb-query'})
    active_fetch = {}

    @contextmanager
    def fetching(statement, method):
        with activity.during('duckdb-query'):
            with activity.lock:
                active_fetch.update(fetch_method=method, statement_prefix=statement[:200],
                                    statement_sha256=hashlib.sha256(statement.encode()).hexdigest())
            yield

    class Relation:
        def __init__(self, relation, statement):
            self.relation, self.statement = relation, statement

        def fetchmany(self, *args, **kwargs):
            with fetching(self.statement, 'fetchmany'):
                return self.relation.fetchmany(*args, **kwargs)

        def fetchall(self):
            with fetching(self.statement, 'fetchall'):
                return self.relation.fetchall()

        def limit(self, *args, **kwargs):
            return Relation(self.relation.limit(*args, **kwargs), self.statement)

        def __getattr__(self, name):
            return getattr(self.relation, name)

    class ObservedCancellation(core.Cancellation):
        @contextmanager
        def connection(self, *args, **kwargs):
            with super().connection(*args, **kwargs) as connection:
                class Connection:
                    statement = ''

                    def sql(self, statement, *args, **kwargs):
                        return Relation(connection.sql(statement, *args, **kwargs), statement)

                    def execute(self, statement, *args, **kwargs):
                        self.statement = statement
                        result = connection.execute(statement, *args, **kwargs)
                        return self if result is connection else result

                    def fetchmany(self, *args, **kwargs):
                        with fetching(self.statement, 'connection.fetchmany'):
                            return connection.fetchmany(*args, **kwargs)

                    def fetchall(self):
                        with fetching(self.statement, 'connection.fetchall'):
                            return connection.fetchall()

                    def __getattr__(self, name):
                        return getattr(connection, name)

                yield Connection()

    token = ObservedCancellation()

    def run():
        headers, rows, more = core.query_csv(source, description['queries'][operation], cancel=token)
        assert headers == [f'n{i}' for i in range(description['source']['columns'])]
        assert len(rows) == core.PAGE_SIZE and more
        if operation == 'cancel-query':
            return {'completed_result_rows': len(rows)}
        actual = [[row[0], row_digest(row)] for row in rows]
        assert actual == expected_rows(description['source'], operation), 'complete row/order mismatch'
        return {'verified_rows': len(rows), 'verified_columns': len(headers),
                'verified_cells': len(rows) * len(headers),
                'verified_page_signature_sha256': signature(actual)}

    started = perf_counter()
    details = {}
    try:
        if operation == 'cancel-query':
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(run)
                deadline = started + max(1, description['operation_timeout_seconds'] - 10)
                while not activity.started.wait(0.01) and not future.done():
                    if perf_counter() >= deadline:
                        token.cancel()
                        raise AssertionError('Query phase did not start within time budget')
                if not activity.started.is_set():
                    future.result()
                    raise AssertionError('Query phase was not observed')
                sleep(0.05)
                with activity.lock:
                    active = activity.running and not future.done()
                    details.update(active_fetch)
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
                                       cancellation_seconds=perf_counter() - cancelled)
                    else:
                        raise AssertionError('Active query did not acknowledge cancellation')
        else:
            details.update(status='success', **run())
    except Exception as error:  # noqa: BLE001 - preserve failures as benchmark evidence
        details.update(status='failed', error_type=type(error).__name__, error=str(error),
                       traceback=traceback.format_exc(limit=8))
    details['seconds'] = perf_counter() - started
    details['peak_rss_bytes'] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (
        1 if sys.platform == 'darwin' else 1024)
    retained = [path for path in Path(os.environ['TMPDIR']).rglob('*') if path.is_file()]
    details['retained_temporary_file_count'] = len(retained)
    details['temporary_cleanup_complete'] = not retained
    if retained:
        details.update(operation_status_before_verification=details['status'],
                       status='failed-verification', verification_error='Temporary files remained')
    if operation == 'cancel-query':
        details['query_phase_reached'] = activity.started.is_set()
    print(json.dumps(details), flush=True)


def measure(operation, source, metadata, timeout):
    with TemporaryDirectory(prefix='csv-wide-sql-sort-') as directory:
        root = Path(directory)
        process = subprocess.Popen(
            [sys.executable, __file__, '--worker', operation, str(source), str(metadata)],
            env={**os.environ, 'TMPDIR': directory}, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True)
        print(json.dumps({'operation': operation, 'worker_pid': process.pid}), flush=True)
        started, peak, scans, scan_total = perf_counter(), 0, 0, 0.0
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
            peak = max(peak, size)
            if perf_counter() - started > timeout:
                timed_out = True
                process.kill()
                break
            sleep(max(0.01, scan_seconds * 9))
        stdout, stderr = process.communicate()
        result = {'operation': operation, 'worker_pid': process.pid,
                  'parent_seconds': perf_counter() - started,
                  'observed_peak_temporary_file_bytes': peak,
                  'temporary_poll_samples': scans, 'temporary_poll_scan_seconds': scan_total}
        if timed_out or process.returncode:
            result.update(status='timeout' if timed_out else 'worker-failed',
                          returncode=process.returncode, peak_rss_bytes=None)
        else:
            result.update(json.loads(stdout))
        if stderr:
            result['stderr'] = stderr
    result['parent_temporary_cleanup_complete'] = not root.exists()
    return result


def main():
    if len(sys.argv) > 1 and sys.argv[1] == '--worker':
        worker(sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4]))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('report', type=Path)
    parser.add_argument('--metadata', type=Path, help='Cache expected row hashes, verified by source SHA.')
    parser.add_argument('--operations', nargs='+', choices=OPERATIONS, default=OPERATIONS)
    parser.add_argument('--cancel-query', default=QUERIES['sort'])
    parser.add_argument('--timeout', type=float, default=180)
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    assert args.report.resolve() != source, 'Report must not overwrite the source CSV'
    args.report.parent.mkdir(parents=True, exist_ok=True)
    if args.metadata:
        assert args.metadata.resolve() not in (source, args.report.resolve())
        args.metadata.parent.mkdir(parents=True, exist_ok=True)
    if args.metadata and args.metadata.exists():
        description = json.loads(args.metadata.read_text())
        assert description['path'] == str(source) and description['bytes'] == source.stat().st_size
        assert description['sha256'] == digest(source), 'Cached expected rows refer to another input'
    else:
        description = describe(source)
        if args.metadata:
            args.metadata.write_text(json.dumps(description, ensure_ascii=False, indent=2) + '\n')
    queries = {**QUERIES, 'cancel-query': args.cancel_query}
    report = {'platform': platform.platform(), 'python': platform.python_version(),
              'duckdb': duckdb.__version__, 'duckdb_memory_limit': '512MiB',
              'effective_wide_query_config': {'threads': 1,
                                               'disabled_optimizers': 'late_materialization'},
              'runtime': {name: {'path': module.__file__, 'sha256': digest(Path(module.__file__))}
                          for name, module in (('core', core), ('sql_source', sql_source),
                                               ('sql_sort', sql_sort))},
              'source': {key: value for key, value in description.items() if key != 'ordered_row_hashes'},
              'queries': queries, 'operation_timeout_seconds': args.timeout,
              'expected_page_signatures_sha256': {
                  name: signature(expected_rows(description, name)) for name in QUERIES},
              'method': {
                  'scope': 'Fresh child; imports before timer; public query_csv, verification and cleanup timed.',
                  'correctness': 'Each complete nullable row is compact UTF-8 JSON followed by LF, SHA256; '
                                 'all200(key,rowhash) pairs must equal the independently streamed DESC oracle.',
                  'cache': 'OS cache not reset; metadata/hash prepasses outside operation timer.',
                  'rss': 'resource.ru_maxrss process-lifetime peak; macOS bytes/Linux KiB. '
                         '512MiB is the DuckDB budget, not a process RSS bound.',
                  'temporary_disk': 'Visible file bytes; scan then sleep(max(10ms,9*scan_wall_seconds)); '
                                    'observed peak only; inputs, allocated blocks and open-unlinked files excluded.',
                  'cancel': 'Actual delegated query fetch starts;50ms later require call still active '
                            'and future unfinished. Completed-before-cancel is not a successful cancellation.'},
              'results': []}

    def persist():
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')

    with TemporaryDirectory(prefix='csv-wide-sql-sort-control-') as directory:
        metadata = Path(directory) / 'metadata.json'
        metadata.write_text(json.dumps({'source': description, 'queries': queries,
                                        'operation_timeout_seconds': args.timeout}))
        for operation in args.operations:
            result = measure(operation, source, metadata, args.timeout)
            report['results'].append(result)
            persist()
            print(json.dumps({key: value for key, value in result.items()
                              if key not in ('traceback', 'stderr', 'error')}), flush=True)
            if result['status'] in ('timeout', 'worker-failed', 'failed-verification', 'failed'):
                break
    report['source_unchanged'] = digest(source) == description['sha256']
    persist()
    assert report['source_unchanged']


if __name__ == '__main__':
    main()

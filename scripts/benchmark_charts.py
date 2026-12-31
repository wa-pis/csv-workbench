"""Full-view chart measurements in fresh workers with independent full oracles.

PYTHONPATH=src .venv/bin/python scripts/benchmark_charts.py --cancel

The default result destination is ignored build/charts/results.json. Immutable
5/20M fixtures are prerequisites. Small pilot fixtures may be generated. Source,
harness and verifier resources are excluded from operation measurements.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import resource
import shutil
import subprocess
import sys
from concurrent.futures import CancelledError, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import perf_counter, sleep

from benchmark_paste import initial_patches
from benchmark_search import TreeSampler
from benchmark_typed_sort import disk_usage, file_hash, fixture_path, generate, rss_bytes

NEW_ROW = 1 << 62
CASES = ('bar-count', 'line-average', 'histogram-number', 'id-top')
CANCELLATIONS = ('cancel-projection', 'cancel-grouping', 'cancel-histogram')
RUNTIME = ('charts.py', 'chart_settings.py', 'column_profile.py', 'profile_numbers.py',
           'core.py', 'edits.py', 'wide.py', 'filter_ops.py', 'sort_types.py',
           'validation.py', 'csv_lines.py', 'csv_cache.py', 'text_formats.py', 'schema.py')
SUPPORT = ('benchmark_typed_sort.py', 'benchmark_search.py', 'benchmark_paste.py')


def settings_for(name):
    from csv_workbench.chart_settings import ChartSettings

    if name == 'bar-count':
        return ChartSettings(x='bucket')
    if name == 'line-average':
        return ChartSettings(kind='line', x='date', x_type='date', y='number',
                             aggregate='average', reduction='top')
    if name in ('histogram-number', 'cancel-histogram'):
        return ChartSettings(kind='histogram', x='number', x_type='number')
    return ChartSettings(x='id', x_type='integer', reduction='top')


def selection():
    from csv_workbench.core import Selection

    return Selection(filters=(('bucket', 'keep'),), visible_columns=('integer',),
                     sort_column='id', descending=True, sort_types=(('id', 'integer'),),
                     pinned_columns=('integer',),
                     display_formats=(('number', 'number', 0, True, 'YYYY-MM-DD', True),))


def independent_overlay(count):
    # Deliberately independent of the operation's initial_patches helper.
    edits = {(0, 1): '10000000', (1, 4): 'keep', (1, 1): '-20000000',
             (2, 4): 'drop', (3, 4): 'keep', (3, 1): '0007',
             (3, 2): '+7.000', (3, 3): '2001-01-01',
             (4, 1): 'invalid-edited', (4, 2): None, (4, 3): '',
             (count - 1, 4): 'keep', (count - 1, 1): '-30000000',
             (count - 1, 2): '1e10', (count - 1, 3): '1990-01-01',
             (count - 2, 2): '-9.5e9', (count - 2, 3): '2050-12-31',
             (count - 4, -1): None}
    for index, value in enumerate(('999999999999', '-0009', '+1.25', '2004-02-29', 'keep')):
        edits[NEW_ROW + 5, index] = value
    return edits


def expected_stream(count, columns=False):
    """Independent immutable fixture formula, sparse overlay and row membership."""
    edits = independent_overlay(count)
    dates = tuple((date(2000, 1, 1) + timedelta(days=index)).isoformat() for index in range(8000))
    for rid in range(count):
        if (rid, -1) in edits:
            continue
        bucket = edits.get((rid, 4), 'keep' if rid % 2 == 0 else 'drop')
        if bucket is None or 'keep' not in bucket.lower():
            continue
        if columns:
            yield rid, {'id': str(rid), 'number': str(rid * 11), 'date': str(rid * 11), 'bucket': bucket}
            continue
        cents = rid * 7919 % 1_000_003 - 500_001
        magnitude = abs(cents)
        fraction = f'{magnitude // 100}.{magnitude % 100:02d}'
        raw = (f'{cents}e-2' if rid % 4 == 0 else
               ('-' if cents < 0 else '+') + fraction if rid % 4 == 1 else
               ('-' if cents < 0 else '') + '0' + fraction if rid % 4 == 2 else
               ('-' if cents < 0 else '') + fraction)
        raw = {0: None, 1: '', 2: 'NaN', 3: 'bad-ёж'}.get(rid % 10009, raw)
        day = {0: None, 1: '', 2: '2023-02-29', 3: 'not-a-date'}.get(rid % 10037, dates[rid * 31 % 8000])
        yield rid, {'id': edits.get((rid, 0), str(rid)), 'number': edits.get((rid, 2), raw),
                    'date': edits.get((rid, 3), day), 'bucket': bucket}
    if not columns:
        yield NEW_ROW + 5, {'id': '999999999999', 'number': '+1.25', 'date': '2004-02-29', 'bucket': 'keep'}


def reason(value, kind):
    if value is None:
        return 1
    if value == '':
        return 2
    if kind == 'text':
        return 0
    if kind == 'date':
        if len(value) != 10 or value[4] != '-' or value[7] != '-' or not (value[:4] + value[5:7] + value[8:]).isdigit():
            return 3
        try:
            date.fromisoformat(value)
        except ValueError:
            return 3
        return 0
    # These SHA-anchored fixture values use integral cents and the declared
    # explicit invalid tokens. Decimal/Fraction, not production casts, is oracle.
    try:
        parsed = Decimal(value)
    except InvalidOperation:
        return 3
    return 0 if parsed.is_finite() and abs(parsed) <= Decimal('1.7976931348623157e308') else 3


def expected_all(count, *, columns=False):
    import heapq

    counters = {name: {'rows': 0, 'included': 0, 'nulls': 0, 'empty': 0, 'invalid': 0,
                       'y_nulls': 0, 'y_empty': 0, 'y_invalid': 0} for name in CASES}
    buckets, dates, numeric = {}, {}, {}
    smallest_ids = []
    identity = hashlib.sha256()
    exclusions = ('included', 'nulls', 'empty', 'invalid')
    for rid, row in expected_stream(count, columns=columns):
        identity.update((json.dumps([rid, row], sort_keys=True, ensure_ascii=False, separators=(',', ':')) + '\n').encode())
        for name in CASES:
            counters[name]['rows'] += 1
        bucket = row['bucket']
        counters['bar-count']['included'] += 1
        buckets[bucket] = buckets.get(bucket, 0) + 1
        counters['id-top']['included'] += 1
        # Keep the lexicographically smallest1000 raw ID groups. All IDs in
        # this independent fixture contract are unique, including the append.
        text = row['id']
        # A max heap expressed by a descending-byte tuple, bounded to1000.
        key = tuple(-ord(char) for char in text) + (1,)
        if len(smallest_ids) < 1000:
            heapq.heappush(smallest_ids, (key, text))
        elif key > smallest_ids[0][0]:
            heapq.heapreplace(smallest_ids, (key, text))
        number = row['number']
        nr = reason(number, 'number')
        counters['histogram-number'][exclusions[nr]] += 1
        if nr == 0:
            cents = int(Decimal(number) * 100)
            item = numeric.setdefault(cents, [0, number])
            item[0] += 1
            item[1] = min(item[1], number)
        day = row['date']
        dr = reason(day, 'date')
        if dr:
            counters['line-average'][exclusions[dr]] += 1
        elif nr:
            counters['line-average'][('included', 'y_nulls', 'y_empty', 'y_invalid')[nr]] += 1
        else:
            counters['line-average']['included'] += 1
            item = dates.setdefault(day, [0, 0])
            item[0] += 1
            item[1] += int(Decimal(number) * 100)
    count = counters['histogram-number']['included']
    cuts = [(index * count + 63) // 64 for index in range(1, 64)]
    hist, first, last, pending, cumulative, cut = [], None, None, 0, 0, 0
    for _, (weight, raw) in sorted(numeric.items()):
        first = first if first is not None else raw
        last, pending, cumulative = raw, pending + weight, cumulative + weight
        if cut < len(cuts) and cumulative >= cuts[cut]:
            hist.append((first if first == last else f'{first} → {last}', pending))
            first = last = None
            pending = 0
            while cut < len(cuts) and cumulative >= cuts[cut]:
                cut += 1
    if pending:
        hist.append((first if first == last else f'{first} → {last}', pending))
    assert sum(weight for _, weight in hist) == count
    top_dates = sorted(dates.items(), key=lambda item: (-item[1][0], item[0]))[:1000]
    return {'counters': counters, 'buckets': buckets, 'dates': dates, 'top_dates': top_dates,
            'histogram': hist, 'numeric_groups': len(numeric),
            'id_top': sorted((text for _, text in smallest_ids), key=int),
            'expected_selected_stream_sha256': identity.hexdigest()}


def verify_summary(name, summary, expected):
    from fractions import Fraction

    for key, value in expected['counters'][name].items():
        assert summary[key] == value, (name, key, summary[key], value)
    points = summary['points']
    assert len(points) <= 1000
    if name == 'bar-count':
        assert [(point['label'], point['rows'], point['value_text']) for point in points] == [
            (key, count, str(count)) for key, count in sorted(expected['buckets'].items())]
        groups, omitted = len(expected['buckets']), 0
    elif name == 'line-average':
        wanted = sorted(expected['top_dates'])
        assert len(points) == len(wanted)
        for point, (label, (count, cents)) in zip(points, wanted, strict=True):
            assert (point['label'], point['rows']) == (label, count)
            exact = Fraction(cents, count * 100)
            assert math.isclose(point['value'], float(exact), rel_tol=1e-10, abs_tol=1e-6)
            assert math.isclose(float(point['value_text']), float(exact), rel_tol=1e-10, abs_tol=1e-6)
        groups = len(expected['dates'])
        omitted = expected['counters'][name]['included'] - sum(count for _, (count, _) in wanted)
    elif name == 'id-top':
        assert [(point['label'], point['rows'], point['value_text']) for point in points] == [
            (label, 1, '1') for label in expected['id_top']]
        groups = expected['counters'][name]['included']
        omitted = groups - len(points)
    else:
        assert [(point['label'], point['rows'], point['value_text']) for point in points] == [
            (label, count, str(count)) for label, count in expected['histogram']]
        groups, omitted = len(points), 0
        assert len(points) <= 64
    assert summary['groups'] == groups
    assert summary['omitted_groups'] == groups - len(points)
    assert summary['omitted_rows'] == omitted
    assert summary['exact'] == (name != 'line-average')
    assert all(point['value'] is not None and math.isfinite(point['value']) for point in points)


def cancellation(args, edits, settings):
    from csv_workbench import column_profile
    from csv_workbench.charts import chart_csv_view
    from csv_workbench.core import Cancellation

    token, ready, release = Cancellation(), Event(), Event()
    state = {'phase': None, 'completed_projection_rows': None, 'actual_histogram_inputs': 0}
    original_connection = token.connection
    original_add = column_profile._Histogram.add
    original_summary = column_profile._summarize

    def cpu_seconds():
        usage = resource.getrusage(resource.RUSAGE_SELF)
        return usage.ru_utime + usage.ru_stime

    def summarize(database, *values, **options):
        state['completed_frequency_rows'], state['completed_frequency_groups'] = database.execute(
            'SELECT coalesce(sum(n),0),count(*) FROM frequencies').fetchone()
        return original_summary(database, *values, **options)

    class Proxy:
        def __init__(self, real):
            self.real = real
        def execute(self, query, *values, **kwargs):
            phase = ('projection' if 'CREATE TEMP TABLE chart_values' in query else
                     'grouping' if 'CREATE TEMP TABLE chart_groups' in query else None)
            state['phase'], state['real'] = phase, self.real
            state['phase_started'], state['phase_cpu_at_start'] = perf_counter(), cpu_seconds()
            try:
                value = self.real.execute(query, *values, **kwargs)
                if phase == 'projection':
                    state['completed_projection_rows'] = value.fetchone()[0]
                return value
            finally:
                state['phase'] = None
        def __getattr__(self, key):
            return getattr(self.real, key)

    @contextmanager
    def connection():
        with original_connection() as real:
            # Diagnostic tracking for cancellation only; retry uses defaults.
            real.execute('SET enable_progress_bar=true')
            real.execute('SET enable_progress_bar_print=false')
            real.execute('SET progress_bar_time=0')
            yield Proxy(real)

    def add(histogram, raw, count):
        original_add(histogram, raw, count)
        state['actual_histogram_inputs'] += 1
        if state['actual_histogram_inputs'] == 200:
            ready.set()
            assert release.wait(30), 'Histogram cancellation boundary not released'
            token.check()

    token.connection = connection
    if args.case == 'cancel-histogram':
        column_profile._Histogram.add = add
        column_profile._summarize = summarize
    started = perf_counter()
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(chart_csv_view, args.source, selection(), edits, settings, cancel=token)
            proof = None
            group_checkpoint = None
            while not future.done() and perf_counter() - started < 300:
                if args.case == 'cancel-histogram' and ready.is_set():
                    proof = {'actual_histogram_inputs': state['actual_histogram_inputs'],
                             'completed_frequency_rows': state['completed_frequency_rows'],
                             'completed_frequency_groups': state['completed_frequency_groups'],
                             'observed_temporary_logical_bytes': disk_usage(args.temp)[0],
                             'worker_paused_at_observed_boundary': True,
                             'phase': 'typed histogram input after complete extraction/frequency/typed ordering'}
                    break
                phase = args.case.removeprefix('cancel-')
                if state['phase'] == phase and token.active is not None:
                    progress = state['real'].query_progress()
                    active_seconds = perf_counter() - state['phase_started']
                    cpu_delta = cpu_seconds() - state['phase_cpu_at_start']
                    ordinary_progress = 1 <= progress < 100 and active_seconds >= 0.1 and cpu_delta >= 0.02
                    if phase == 'grouping':
                        # At5M this phase can finish within100ms; actual
                        # partial native progress proves work, not a row count.
                        ordinary_progress = (25 <= progress < 100 and active_seconds >= 0.02
                                             and cpu_delta >= 0.02
                                             and state['completed_projection_rows'] is not None)
                    sustained_group_work = False
                    if phase == 'grouping' and progress >= 100:
                        if group_checkpoint is None:
                            group_checkpoint = (perf_counter(), cpu_seconds(), state['real'])
                        checkpoint_time, checkpoint_cpu, checkpoint_connection = group_checkpoint
                        sustained_group_work = (state['real'] is checkpoint_connection
                                                and perf_counter() - checkpoint_time >= 0.05
                                                and cpu_seconds() - checkpoint_cpu >= 0.02)
                    if ordinary_progress or sustained_group_work:
                        proof = {'active_sql_phase': phase, 'native_query_progress_percent': progress,
                                 'observed_phase_active_seconds': active_seconds,
                                 'observed_process_cpu_delta_seconds': cpu_delta,
                                 'observed_temporary_logical_bytes': disk_usage(args.temp)[0],
                                 'completed_projection_rows': state['completed_projection_rows'],
                                 'worker_paused_at_observed_boundary': False,
                                 'phase': 'unpaused native DuckDB query with positive actual progress'}
                        if sustained_group_work:
                            proof.update(input_scan_progress_percent=progress,
                                         sustained_same_execute_after_input_scan_seconds=perf_counter() - checkpoint_time,
                                         process_cpu_advance_after_input_scan_seconds=cpu_seconds() - checkpoint_cpu,
                                         progress_interpretation='100% marks completed input scan, not native GROUP BY/query completion; same unpaused execute/active connection/future remains running with additional measured CPU work')
                        break
                sleep(0.005)
            if proof is None or future.done():
                token.cancel()
                release.set()
                try:
                    future.result(timeout=60)
                except CancelledError:
                    pass
                raise AssertionError(f'No active-work cancellation proof for {args.case}: {state}')
            if args.case != 'cancel-histogram':
                phase = args.case.removeprefix('cancel-')
                assert state['phase'] == phase and token.active is not None and not future.done(), 'Native query ended before request observation'
                progress_now = state['real'].query_progress()
                assert ((25 if phase == 'grouping' else 1) <= progress_now < 100 or phase == 'grouping' and proof.get('sustained_same_execute_after_input_scan_seconds', 0) >= 0.05) and state['phase'] == phase and not future.done(), 'Native progress/phase was no longer observable'
                proof.update(phase_at_request_observation=state['phase'],
                             progress_at_request_observation=progress_now,
                             active_connection_at_request_observation=True,
                             future_done_at_request_observation=False)
            at_cancel = perf_counter()
            token.cancel()
            release.set()
            try:
                future.result(timeout=60)
            except CancelledError:
                pass
            else:
                raise AssertionError('Cancelled chart published a result')
            proof.update(future_running_at_request=True, cancel_to_failed_future_seconds=perf_counter() - at_cancel,
                         seconds_before_cancel=at_cancel - started)
        # Retain future while checking production resources have already gone.
        owner = Path(edits.store.scratch.name)
        leftovers = [str(path.relative_to(args.temp)) for path in args.temp.iterdir() if path != owner]
        assert not leftovers, leftovers
        proof['scratch_cleanup_while_failed_future_retained'] = True
        proof['partial_result_published'] = False
    finally:
        release.set()
        column_profile._Histogram.add = original_add
        column_profile._summarize = original_summary
    retry_started = perf_counter()
    result = chart_csv_view(args.source, selection(), edits, settings)
    proof['same_context_complete_retry_seconds'] = perf_counter() - retry_started
    proof['same_context_complete_retry'] = True
    return result, proof


def operation(args):
    from csv_workbench.charts import chart_csv_view
    from csv_workbench.core import Cancellation
    from csv_workbench.edits import DiskEdits

    edits = DiskEdits().updated(initial_patches(args.rows, args.profile == 'wide').items(), cancel=Cancellation())
    snapshot, mapping = edits.descriptor(), dict(edits)
    settings = settings_for(args.case)
    started = perf_counter()
    try:
        if args.case in CANCELLATIONS:
            result, proof = cancellation(args, edits, settings)
        else:
            result, proof = chart_csv_view(args.source, selection(), edits, settings), None
        elapsed = perf_counter() - started
        assert edits.descriptor() == snapshot and dict(edits) == mapping
        report = {'case': args.case, 'operation_seconds': elapsed,
                  'worker_lifetime_rss_high_water_bytes': rss_bytes(),
                  'summary': asdict(result), 'cancellation': proof,
                  'edits_and_history_unchanged': True}
    finally:
        edits.store._finalizer()
    assert not list(args.temp.iterdir()), f'Worker temporary files left: {list(args.temp.iterdir())}'
    report['complete_temporary_cleanup'] = True
    args.artifact.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'operation_seconds': elapsed, 'worker_lifetime_rss_high_water_bytes': rss_bytes()}), flush=True)


def verifier(args):
    started = perf_counter()
    expected = expected_all(args.rows)
    verified = []
    for path in sorted(args.artifact.glob('*-operation.json')):
        observed = json.loads(path.read_text())
        name = observed['case']
        actual_case = 'histogram-number' if name == 'cancel-histogram' else 'id-top' if name in CANCELLATIONS else name
        verify_summary(actual_case, observed['summary'], expected)
        assert observed['edits_and_history_unchanged'] and observed['complete_temporary_cleanup']
        verified.append(name)
    print(json.dumps({'verified_cases': verified, 'all_returned_points_counts_exclusions_and_omissions_verified': True,
                      'expected_selected_rows': expected['counters']['bar-count']['rows'],
                      'expected_selected_stream_sha256': expected['expected_selected_stream_sha256'],
                      'histogram_exact_typed_groups': expected['numeric_groups'],
                      'independent_complete_verification_seconds': perf_counter() - started,
                      'verifier_lifetime_rss_high_water_bytes': rss_bytes(),
                      'oracle': 'complete SHA-anchored source formula and independently constructed sparse edit/filter overlay; exact integer-cent/date arithmetic and weighted typed-group quantiles; every returned group/bin and disjoint exclusion/omission checked; no production parser/query/group/histogram expected-result helper'}), flush=True)


def run_child(command, temp, log, *, sample):
    environment = {**os.environ, **{key: str(temp) for key in ('TMPDIR', 'SQLITE_TMPDIR', 'POLARS_TEMP_DIR')}}
    started = perf_counter()
    with log.open('w') as stdout, log.with_suffix('.stderr').open('w') as stderr:
        child = subprocess.Popen(command, stdout=stdout, stderr=stderr, env=environment)
        sampler, logical_peak, allocated_peak = TreeSampler(child.pid), 0, 0
        while child.poll() is None:
            if sample:
                sampler.sample()
                logical, allocated = disk_usage(temp)
                logical_peak, allocated_peak = max(logical_peak, logical), max(allocated_peak, allocated)
            sleep(0.02)
    if child.returncode:
        raise RuntimeError(f'Worker failed {child.returncode}: {log}\n{log.with_suffix(".stderr").read_text()}')
    return json.loads(log.read_text()), ({'sampled_peak_temp_logical_bytes': logical_peak,
                                        'sampled_peak_temp_allocated_bytes': allocated_peak,
                                        'nominal_sampling_interval_ms': 20,
                                        'fresh_worker_wall_seconds_including_imports': perf_counter() - started,
                                        **sampler.report()} if sample else {})


def provenance():
    repository = Path(__file__).resolve().parents[1]
    return {'script_sha256': file_hash(Path(__file__)),
            'support_sha256': {name: file_hash(Path(__file__).with_name(name)) for name in SUPPORT},
            'runtime_sha256': {name: file_hash(repository / 'src/csv_workbench' / name) for name in RUNTIME}}


def width_fixture(root):
    path = root / 'charts-4096-columns.csv'
    with path.open('w', encoding='utf-8', newline='') as stream:
        stream.write(','.join(['id', 'integer', *[f'field{i}' for i in range(4094)]]) + '\n')
        for rid in range(32):
            stream.write(','.join([str(rid), str(rid * 11), *[f'c{i}-{rid}' for i in range(4094)]]) + '\n')
    return {'profile': '4096-columns', 'rows': 32, 'source': str(path.resolve()),
            'bytes': path.stat().st_size, 'sha256': file_hash(path)}


def width_operation(args):
    from csv_workbench.chart_settings import ChartSettings
    from csv_workbench.charts import chart_csv_view
    from csv_workbench.core import Cancellation, Selection
    from csv_workbench.edits import DiskEdits

    edits = DiskEdits().updated([((31, 1), '999'), ((1, -1), None), ((NEW_ROW, 0), 'new'),
                                 ((NEW_ROW, 1), '12')], cancel=Cancellation())
    started = perf_counter()
    try:
        result = chart_csv_view(args.source, Selection(visible_columns=('field0',), sort_column='id', descending=True),
                                edits, ChartSettings(x='id', y='integer', aggregate='sum'))
        assert {point.label: point.value for point in result.points} == {
            **{str(i): float(999 if i == 31 else i * 11) for i in range(32) if i != 1}, 'new': 12.0}
        report = {'operation_seconds': perf_counter() - started,
                  'worker_lifetime_rss_high_water_bytes': rss_bytes(),
                  'points': len(result.points), 'rows': result.rows,
                  'all_32_effective_row_groups_independently_verified': True}
    finally:
        edits.store._finalizer()
    assert not list(args.temp.iterdir())
    print(json.dumps(report), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('build/charts'))
    parser.add_argument('--fixture-root', type=Path, default=Path('build/typed-sort'))
    parser.add_argument('--sizes', nargs='+', type=int, default=[5_000_000, 20_000_000])
    parser.add_argument('--profiles', nargs='+', choices=('narrow', 'wide'), default=['narrow', 'wide'])
    parser.add_argument('--cases', nargs='+', choices=CASES, default=CASES)
    parser.add_argument('--cancel', action='store_true')
    parser.add_argument('--skip-width', action='store_true')
    parser.add_argument('--output', type=Path, default=Path('build/charts/results.json'))
    parser.add_argument('--worker', choices=('operation', 'verify', 'width'))
    parser.add_argument('--rows', type=int)
    parser.add_argument('--profile')
    parser.add_argument('--case', choices=(*CASES, *CANCELLATIONS))
    parser.add_argument('--source', type=Path)
    parser.add_argument('--temp', type=Path)
    parser.add_argument('--artifact', type=Path)
    args = parser.parse_args()
    if args.worker:
        return {'operation': operation, 'verify': verifier, 'width': width_operation}[args.worker](args)
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    assert not args.output.exists(), 'Choose a new output file; never overwrite earlier results'
    assert all(count >= 10_000 and count % 2 == 0 for count in args.sizes)
    fixtures = []
    for count in args.sizes:
        if not all(fixture_path(args.fixture_root, count, profile).is_file() for profile in args.profiles):
            assert count <= 10_000, 'Large immutable prerequisites are missing'
            generate(args.fixture_root, count)
        for profile in args.profiles:
            path = fixture_path(args.fixture_root, count, profile).resolve()
            fixture = json.loads(path.with_suffix('.json').read_text())
            assert fixture['bytes'] == path.stat().st_size and fixture['sha256'] == file_hash(path)
            fixtures.append({**fixture, 'source': str(path)})
    report = {'started_utc': datetime.now(UTC).isoformat(), 'command': sys.argv,
              'platform': platform.platform(), 'python': sys.version,
              'packages': {name: importlib.metadata.version(name) for name in ('duckdb', 'polars')},
              'provenance': provenance(), 'fixtures': fixtures,
              'cases': list(args.cases), 'cancellation_cases': list(CANCELLATIONS) if args.cancel else [],
              'free_disk_bytes_at_start': shutil.disk_usage(root).free,
              'view': 'bucket contains keep; only integer visible; id integer DESC; number displayformat precision0/wrap; all raw filtered rows incl sparse NULL/empty/invalid edits/deleted row/inserted row enter aggregation',
              'method': 'fresh sequential non-Qt worker per operation;20ms simultaneous process-treeRSS and visible temporary-file disk samples; worker lifetime ru_maxrss; separate fresh complete verifier excluded; single observations, no cold-cache or whole-process512MiB guarantee',
              'limits': {'duckdb_connection_memory_bytes': 512 * 2**20, 'rendered_groups': 1000, 'histogram_bins': 64},
              'numeric_oracle_tolerance': {'relative': 1e-10, 'absolute': 1e-6, 'basis': 'exact integer-cent/Fraction mean versus explicitly approximateDOUBLE chart output'},
              'results': []}

    def checkpoint():
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + '\n')

    checkpoint()
    for fixture in fixtures:
        assert shutil.disk_usage(root).free > fixture['bytes'] * 3 + 2**30
        artifacts = root / f"{fixture['profile']}-{fixture['rows']}"
        artifacts.mkdir(exist_ok=False)
        common = [sys.executable, str(Path(__file__).resolve()), '--rows', str(fixture['rows']),
                  '--profile', fixture['profile'], '--source', fixture['source']]
        cases = (*args.cases, *(CANCELLATIONS if args.cancel and fixture['profile'] == 'wide' else ()))
        for case in cases:
            with TemporaryDirectory(prefix='operation-', dir=artifacts) as temporary:
                temp = Path(temporary)
                log = artifacts / f'{case}.stdout'
                _, metrics = run_child([*common, '--worker', 'operation', '--case', case,
                                        '--temp', str(temp), '--artifact', str(artifacts / f'{case}-operation.json')],
                                       temp, log, sample=True)
            operation_report = json.loads((artifacts / f'{case}-operation.json').read_text())
            result = {'profile': fixture['profile'], 'source_rows': fixture['rows'], **operation_report, **metrics}
            report['results'].append(result)
            checkpoint()
            print(json.dumps({'completed': case, 'profile': fixture['profile'], 'rows': fixture['rows'],
                              'seconds': result['operation_seconds'],
                              'worker_hwm_bytes': result['worker_lifetime_rss_high_water_bytes']}), flush=True)
            assert report['provenance'] == provenance(), 'Runtime/harness changed during measurement'
        with TemporaryDirectory(prefix='verifier-', dir=artifacts) as temporary:
            temp = Path(temporary)
            verification, _ = run_child([*common, '--worker', 'verify', '--temp', str(temp), '--artifact', str(artifacts)],
                                        temp, artifacts / 'verification.stdout', sample=False)
        assert set(verification['verified_cases']) == set(cases)
        report.setdefault('complete_verifications', []).append({'profile': fixture['profile'], 'source_rows': fixture['rows'], **verification})
        assert file_hash(Path(fixture['source'])) == fixture['sha256']
        fixture['source_sha256_at_end'] = fixture['sha256']
        checkpoint()
        print(json.dumps({'verified_fixture': fixture['profile'], 'rows': fixture['rows'],
                          'cases': verification['verified_cases']}), flush=True)
    if not args.skip_width:
        fixture = width_fixture(root)
        with TemporaryDirectory(prefix='width-operation-', dir=root) as temporary:
            temp = Path(temporary)
            width, metrics = run_child([sys.executable, str(Path(__file__).resolve()), '--worker', 'width',
                                        '--rows', '32', '--source', fixture['source'], '--temp', str(temp)],
                                       temp, root / 'width.stdout', sample=True)
        assert file_hash(Path(fixture['source'])) == fixture['sha256']
        report['thousands_column_fixture'] = {'fixture': fixture, **width, **metrics, 'source_sha256_unchanged': True}
    assert report['provenance'] == provenance(), 'Runtime/harness changed during measurement'
    report['all_runtime_and_support_hashes_unchanged'] = True
    report['all_source_sha256_unchanged'] = True
    report['completed_utc'] = datetime.now(UTC).isoformat()
    checkpoint()


if __name__ == '__main__':
    main()

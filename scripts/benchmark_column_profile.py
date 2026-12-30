"""Exact whole-view column profiles in isolated fresh workers and verifiers.

PYTHONPATH=src .venv/bin/python scripts/benchmark_column_profile.py --cancel

Large typed-sort fixtures are immutable. No Qt/GUI acceptance is claimed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, Inexact, localcontext
from fractions import Fraction
from pathlib import Path
from tempfile import mkdtemp
from threading import Event
from time import perf_counter, sleep

from benchmark_paste import initial_patches, tree_disk
from benchmark_search import TreeSampler
from benchmark_typed_sort import file_hash, fixture_path, generate, rss_bytes

NEW_ROW = 1 << 62
CASES = {
    'narrow-bucket': {'profile': 'narrow', 'column': 'bucket', 'kind': 'text', 'nullable': True},
    'narrow-number': {'profile': 'narrow', 'column': 'number', 'kind': 'number', 'nullable': False},
    'wide-id': {'profile': 'wide', 'column': 'id', 'kind': 'integer', 'nullable': False},
    'wide-date': {'profile': 'wide', 'column': 'date', 'kind': 'date', 'nullable': False},
}
CANCELLATIONS = ('cancel-value-scan', 'cancel-typed-grouping', 'cancel-extract-native')
RUNTIME = ('column_profile.py', 'profile_numbers.py', 'core.py', 'edits.py', 'wide.py',
           'filter_ops.py', 'sort_types.py', 'validation.py', 'csv_lines.py', 'csv_cache.py', 'text_formats.py')
MODULUS = 1 << 256
NATIVE_OUTPUT_BYTES = 64 * 1024
HEADERS = ('id', 'integer', 'number', 'date', 'bucket', 'payload')


class MultisetDigest:
    def __init__(self):
        self.count = self.total = self.parity = 0

    def add(self, value, count=1):
        raw = b'N' if value is None else b'S' + value.encode('utf-8')
        number = int.from_bytes(hashlib.sha256(raw).digest(), 'big')
        self.count += count
        self.total = (self.total + number * count) % MODULUS
        if count % 2:
            self.parity ^= number

    def result(self):
        return {'count': self.count, 'sha256_sum_mod_2_256': f'{self.total:064x}',
                'sha256_xor': f'{self.parity:064x}',
                'method': 'SHA256(type-tagged full UTF-8 raw value), weighted modular sum and XOR; order-independent diagnostic, not an actual source-ID trace'}


def selection():
    from csv_workbench.core import Selection

    return Selection(filters=(('bucket', 'keep'),), visible_columns=('id',),
                     sort_column='id', descending=True, sort_types=(('id', 'integer'),))


def preview(value):
    return {'text': value[:1024] if value is not None else None,
            'length': len(value) if value is not None else 0,
            'truncated': value is not None and len(value) > 1024}


def independent_overlay(count, wide):
    # Intentionally independent of benchmark_paste.initial_patches used by the
    # operation worker. No production edit/query helper supplies this oracle.
    result = {(0, 1): '10000000', (1, 4): 'keep', (1, 1): '-20000000',
              (2, 4): 'drop', (3, 4): 'keep', (3, 1): '0007', (3, 2): '+7.000',
              (3, 3): '2001-01-01', (4, 1): 'invalid-edited', (4, 2): None, (4, 3): '',
              (count - 1, 4): 'keep', (count - 1, 1): '-30000000',
              (count - 1, 2): '1e10', (count - 1, 3): '1990-01-01',
              (count - 2, 2): '-9.5e9', (count - 2, 3): '2050-12-31',
              (count - 4, -1): None}
    row = ('999999999999', '-0009', '+1.25', '2004-02-29', 'keep')
    if wide:
        row += ('existing inserted ёж\nrow',)
    result.update({(NEW_ROW + 5, index): value for index, value in enumerate(row)})
    return result


def oracle_cell(identity, count, column, edits):
    index = HEADERS.index(column)
    if (identity, index) in edits:
        return edits[identity, index]
    if identity >= NEW_ROW:
        return None
    if column == 'id':
        return str(identity)
    if column == 'bucket':
        return 'keep' if identity % 2 == 0 else 'drop'
    if column == 'date':
        overrides = {0: None, 1: '', 2: '2023-02-29', 3: 'not-a-date'}
        return overrides.get(identity % 10037, (date(2000, 1, 1) + timedelta(days=identity * 31 % 8000)).isoformat())
    assert column == 'number'
    cents = identity * 7919 % 1_000_003 - 500_001
    absolute = abs(cents)
    fraction = f'{absolute // 100}.{absolute % 100:02d}'
    value = (f'{cents}e-2' if identity % 4 == 0 else
             ('-' if cents < 0 else '+') + fraction if identity % 4 == 1 else
             ('-' if cents < 0 else '') + '0' + fraction if identity % 4 == 2 else
             ('-' if cents < 0 else '') + fraction)
    return {0: None, 1: '', 2: 'NaN', 3: 'bad-ёж'}.get(identity % 10009, value)


def expected_values(count, case):
    edits = independent_overlay(count, case['profile'] == 'wide')
    for identity in range(count):
        if (identity, -1) in edits:
            continue
        bucket = oracle_cell(identity, count, 'bucket', edits)
        if bucket is not None and 'keep' in bucket.lower():
            yield identity, oracle_cell(identity, count, case['column'], edits)
    yield NEW_ROW + 5, oracle_cell(NEW_ROW + 5, count, case['column'], edits)


def oracle_typed(raw, kind):
    if kind == 'text':
        return True, None
    if raw == '':
        return False, None
    if kind == 'integer':
        valid = re.fullmatch(r'[+-]?[0-9]+', raw) is not None
        return valid, int(raw) if valid else None
    if kind == 'number':
        valid = re.fullmatch(r'[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?', raw) is not None
        if not valid:
            return False, None
        value = Decimal(raw)
        if not value.is_finite() or abs(value) > Decimal('1.7976931348623157e308'):
            return False, None
        # The immutable fixture's exact values are all integral cents, including
        # edits. No binary float or production numeric key enters the oracle.
        cents = value * 100
        assert cents == cents.to_integral_value()
        return True, int(cents)
    if re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', raw) is None:
        return False, None
    try:
        return True, date.fromisoformat(raw).toordinal()
    except ValueError:
        return False, None


@contextmanager
def diagnostics(output, state, token):
    from csv_workbench import column_profile as profiles

    names = ('_copy_values', '_extract', '_summarize', '_sort_typed', '_histogram')
    originals = {name: getattr(profiles, name) for name in names}
    original_database = profiles._database
    original_add = profiles._FrequencyWriter.add
    original_flush = profiles._FrequencyWriter.flush
    original_typed_flush = profiles._TypedStage.flush
    original_hist_add = profiles._Histogram.add

    def timed(name, action):
        started = perf_counter()
        try:
            return action()
        finally:
            item = state['phase_totals'].setdefault(name, {'calls': 0, 'seconds': 0.0, 'maximum_seconds': 0.0})
            elapsed = perf_counter() - started
            item['calls'] += 1
            item['seconds'] += elapsed
            item['maximum_seconds'] = max(item['maximum_seconds'], elapsed)

    def boundary(phase, count):
        if state.get('cancel_phase') != phase or count != 200:
            return
        state['proof'] = {'phase': phase, 'actual_items_processed': count,
                          'frequency_sql_flushes_completed': state['sql_flushes'],
                          'complete_frequency_rows_before_grouping': state.get('frequency_rows_before_grouping'),
                          'observed_before_cancel': perf_counter()}
        state['ready'].set()
        if not state['release'].wait(30):
            raise AssertionError('Cancellation coordinator did not release the observed boundary')
        token.check()

    def add(writer, raw):
        original_add(writer, raw)
        state['digest'].add(raw)
        boundary('value-scan', state['digest'].count)

    def flush(writer):
        pending_rows = sum(writer.pending.values())
        answer = timed('frequency_sql_flush', lambda: original_flush(writer))
        if pending_rows:
            state['sql_flushes'] += 1
        return answer

    def typed_flush(stage):
        return timed('typed_stage_flush', lambda: original_typed_flush(stage))

    def histogram_add(histogram, raw, count):
        original_hist_add(histogram, raw, count)
        valid, key = oracle_typed(raw, state['kind'])
        assert valid and key is not None, 'Invalid value reached actual typed histogram input'
        previous = state['last_typed_key']
        assert previous is None or key >= previous, 'Actual typed histogram input is not independently ordered'
        state['typed_groups'] += int(previous is None or previous != key)
        state['last_typed_key'] = key
        state['typed_digest'].add(str(key), count)
        state['histogram_inputs'] += 1
        boundary('typed-grouping', state['histogram_inputs'])

    @contextmanager
    def database(path, cancel):
        with original_database(path, cancel) as connection:
            yield connection
        # The production writer has committed AND closed before retention.
        # No backup/read of an uncommitted writer or missing WAL is accepted.
        if state['retain']:
            for suffix in ('-wal', '-shm', '-journal'):
                sidecar = Path(str(path) + suffix)
                assert not sidecar.exists() or sidecar.stat().st_size == 0
            os.link(path, output / 'frequencies.sqlite')
            state['retained_database'] = True

    def wrapper(name):
        def call(*values, **options):
            if name == '_summarize' and state.get('cancel_phase') == 'typed-grouping':
                state['frequency_rows_before_grouping'] = values[0].execute('SELECT sum(n) FROM frequencies').fetchone()[0]
            if name == '_copy_values':
                state['copy_active'] = True
                state['copy_output'] = Path(values[5])
            try:
                return timed(name, lambda: originals[name](*values, **options))
            finally:
                if name == '_copy_values':
                    state['copy_active'] = False
        return call

    for name in names:
        setattr(profiles, name, wrapper(name))
    profiles._database = database
    profiles._FrequencyWriter.add = add
    profiles._FrequencyWriter.flush = flush
    profiles._TypedStage.flush = typed_flush
    profiles._Histogram.add = histogram_add
    try:
        yield
    finally:
        for name, original in originals.items():
            setattr(profiles, name, original)
        profiles._database = original_database
        profiles._FrequencyWriter.add = original_add
        profiles._FrequencyWriter.flush = original_flush
        profiles._TypedStage.flush = original_typed_flush
        profiles._Histogram.add = original_hist_add


def diagnostic_state():
    return {'phase_totals': {}, 'digest': MultisetDigest(), 'sql_flushes': 0,
            'histogram_inputs': 0, 'retain': True, 'retained_database': False,
            'copy_active': False, 'typed_digest': MultisetDigest(),
            'typed_groups': 0, 'last_typed_key': None}


def ordinary_worker(args):
    from csv_workbench.column_profile import profile_csv_column
    from csv_workbench.core import Cancellation, file_revision
    from csv_workbench.edits import DiskEdits

    case, token = CASES[args.case], Cancellation()
    values = initial_patches(args.rows, case['profile'] == 'wide')
    edits = DiskEdits().updated(values.items(), cancel=token)
    before, revision = edits.descriptor(), file_revision(args.source)
    args.output.mkdir()
    state = diagnostic_state()
    state['kind'] = case['kind']
    try:
        with diagnostics(args.output, state, token):
            started = perf_counter()
            summary = profile_csv_column(args.source, selection(), edits, case['column'],
                                         kind=case['kind'], nullable=case['nullable'], cancel=token)
            elapsed = perf_counter() - started
        assert state['retained_database']
        assert file_revision(args.source) == revision
        assert edits.descriptor() == before and dict(edits.items()) == values
        report = {'operation_seconds': elapsed, 'phase_totals': state['phase_totals'],
                  'observed_value_digest': state['digest'].result(), 'actual_sql_flushes': state['sql_flushes'],
                  'actual_histogram_input_records': state['histogram_inputs'],
                  'observed_histogram_typed_key_digest': state['typed_digest'].result(),
                  'actual_ordered_typed_groups': state['typed_groups'],
                  'source_revision_unchanged': True, 'caller_edits_unchanged': True,
                  'forced_wide_for_smoke': bool(args.force_wide),
                  'frequency_retention': 'committed connection closed, no nonempty WAL/SHM/journal; same-inode hard link retained before owned directory cleanup',
                  'worker_peak_process_rss_bytes': rss_bytes()}
        (args.output / 'operation.json').write_text(json.dumps({**report, 'summary': asdict(summary)}, indent=2) + '\n')
    finally:
        edits.store._finalizer()
    print(json.dumps(report), flush=True)


def cancellation_worker(args):
    from csv_workbench.column_profile import profile_csv_column
    from csv_workbench.core import (
        Cancellation,
        CancelledError,
        Selection,
        file_revision,
        read_editable_page,
    )
    from csv_workbench.edits import DiskEdits

    native = args.case == 'cancel-extract-native'
    case, token = CASES['narrow-number' if native else 'wide-id'], Cancellation()
    values = initial_patches(args.rows, case['profile'] == 'wide')
    edits = DiskEdits().updated(values.items(), cancel=Cancellation())
    before, revision = edits.descriptor(), file_revision(args.source)
    args.output.mkdir()
    state = diagnostic_state()
    state['kind'] = case['kind']
    state.update(cancel_phase='extract-native' if native else 'value-scan' if args.case == 'cancel-value-scan' else 'typed-grouping',
                 retain=False, ready=Event(), release=Event())
    started = perf_counter()
    try:
        with diagnostics(args.output, state, token), ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(profile_csv_column, args.source, selection(), edits, case['column'],
                                 kind=case['kind'], nullable=case['nullable'], cancel=token)
            deadline = perf_counter() + 1800
            if native:
                # No worker pause: observe nonempty actual COPY output while
                # its native connection and future remain active.
                while True:
                    if future.done():
                        future.result()
                        raise AssertionError('Native extraction finished before in-flight output proof; cancellation not measured')
                    path = state.get('copy_output')
                    try:
                        size = path.stat().st_size if path is not None else 0
                    except FileNotFoundError:
                        size = 0
                    with token.lock:
                        active = token.active is not None
                    if state['copy_active'] and active and size >= NATIVE_OUTPUT_BYTES and state['digest'].count == 0:
                        state['proof'] = {'phase': 'extract-native', 'nonempty_values_parquet_bytes': size,
                                          'copy_wrapper_active': True, 'native_connection_active': True,
                                          'actual_python_values_scanned': 0,
                                          'required_actual_output_bytes': NATIVE_OUTPUT_BYTES,
                                          'worker_paused_for_cancellation': False,
                                          'observed_before_cancel': perf_counter()}
                        break
                    if perf_counter() >= deadline:
                        token.cancel()
                        raise AssertionError('No actual nonempty active native extraction evidence before deadline')
                    state['release'].wait(0.001)
            else:
                while not state['ready'].wait(1):
                    if future.done():
                        future.result()
                        raise AssertionError('Profile finished before cancellation boundary')
                    if perf_counter() >= deadline:
                        token.cancel()
                        state['release'].set()
                        raise AssertionError('No actual requested work boundary was observed')
            future_running = not future.done()
            assert future_running
            proof = state['proof']
            if native:
                with token.lock:
                    active = token.active is not None
                size = state['copy_output'].stat().st_size
                future_running = not future.done()
                assert future_running and state['copy_active'] and active and size >= NATIVE_OUTPUT_BYTES and state['digest'].count == 0, 'Native COPY ended before cancellation request; native cancellation not measured'
                proof.update(native_connection_active_at_request_observation=active,
                             copy_active_at_request_observation=state['copy_active'],
                             values_parquet_bytes_at_request_observation=size,
                             required_actual_output_bytes_at_request=NATIVE_OUTPUT_BYTES,
                             python_values_at_request_observation=state['digest'].count,
                             future_done_at_request_observation=not future_running)
            cancellation_started = perf_counter()
            token.cancel()
            state['release'].set()
            try:
                future.result(timeout=30)
            except CancelledError:
                pass
            else:
                raise AssertionError('Cancelled profile published a summary')
            latency = perf_counter() - cancellation_started
            assert edits.descriptor() == before and dict(edits.items()) == values
            assert file_revision(args.source) == revision
            allowed = {Path(edits.store.scratch.name), args.output}
            assert not [p for p in Path(os.environ['TMPDIR']).iterdir() if p not in allowed]
            assert not list(args.output.iterdir())
            followup = perf_counter()
            _, rows, _ = read_editable_page(args.source, 0, Selection(visible_columns=('id', 'bucket')),
                                           edits, cancel=Cancellation(), limit=2)
            assert rows == [(0, '0', 'keep'), (1, '1', 'keep')]
        retry_token = Cancellation()
        retry_state = diagnostic_state()
        retry_state['kind'] = case['kind']
        with diagnostics(args.output, retry_state, retry_token):
            retry = profile_csv_column(args.source, selection(), edits, case['column'],
                                       kind=case['kind'], nullable=case['nullable'], cancel=retry_token)
        assert edits.descriptor() == before and dict(edits.items()) == values
        assert file_revision(args.source) == revision
        report = {'seconds_until_cancel': cancellation_started - started, 'cancel_seconds': latency,
                  'followup_navigation_and_full_retry_seconds': perf_counter() - followup,
                  'proof': {key: value for key, value in proof.items() if key != 'observed_before_cancel'},
                  'future_running_at_cancel': future_running, 'cancelled_future_retained_during_cleanup_check': True,
                  'scratch_cleanup_verified': True, 'caller_edits_unchanged': True,
                  'source_revision_unchanged': True,
                  'forced_wide_for_smoke': bool(args.force_wide),
                  'navigation_and_full_retry_succeeded': True,
                  'cancellation_latency_scope': 'unpaused in-flight native COPY cancellation request through failed future completion' if native else 'boundary-coordinated controller cancellation, release and cooperative check through failed future completion; not free-running/native interruption latency',
                  'rss_and_disk_scope': 'combined canceled operation, post-cancel navigation and complete retry lifecycle; not canceled phase alone',
                  'cancelled_value_digest': state['digest'].result(),
                  'observed_value_digest': retry_state['digest'].result(),
                  'observed_histogram_typed_key_digest': retry_state['typed_digest'].result(),
                  'actual_ordered_typed_groups': retry_state['typed_groups'],
                  'phase_totals_cancelled_operation': state['phase_totals'],
                  'phase_totals_retry': retry_state['phase_totals'],
                  'worker_peak_process_rss_bytes': rss_bytes()}
        (args.output / 'operation.json').write_text(json.dumps({**report, 'summary': asdict(retry)}, indent=2) + '\n')
    finally:
        state['release'].set()
        edits.store._finalizer()
    print(json.dumps(report), flush=True)


def metric_oracle(summary, total_units, population, kind):
    if kind not in {'integer', 'number'}:
        assert summary['total'] is None and summary['average'] is None
        return None
    scale = 100 if kind == 'number' else 1
    wanted_total = Fraction(total_units, scale)
    total, average = summary['total'], summary['average']
    assert total['precision'] is None and total['reason'] is None
    assert average['precision'] == 38 and average['reason'] is None
    if not population:
        assert total['status'] == average['status'] == 'empty'
        assert total['value'] is None and average['value'] is None
        return {'total': None, 'average': None, 'average_status': 'empty'}
    assert total['status'] == 'exact'
    assert Fraction(Decimal(total['value'])) == wanted_total
    wanted_average = wanted_total / population
    with localcontext() as context:
        context.prec, context.rounding = 38, ROUND_HALF_EVEN
        context.clear_flags()
        decimal_average = Decimal(wanted_average.numerator) / Decimal(wanted_average.denominator)
        status = 'rounded' if context.flags[Inexact] else 'exact'
    assert average['status'] == status
    assert Fraction(Decimal(average['value'])) == Fraction(decimal_average)
    return {'total_fraction': [wanted_total.numerator, wanted_total.denominator],
            'average_fraction': [wanted_average.numerator, wanted_average.denominator],
            'average_decimal38': str(decimal_average), 'average_status': status}


def oracle_histogram(database, population):
    """Independent weighted quantile partition; indivisible typed groups.

    Build the cut ranks independently, then consume every complete sorted typed
    group. Multiple cuts falling in one group are consumed without splitting it.
    """
    cuts = [(index * population + 63) // 64 for index in range(1, 64)]
    bins, lower, upper, weight, cumulative, cut_index = [], None, None, 0, 0, 0
    groups = 0
    for _, raw, count in database.execute('SELECT k,raw,n FROM typed ORDER BY k'):
        groups += 1
        lower = raw if lower is None else lower
        upper, weight, cumulative = raw, weight + count, cumulative + count
        if cut_index < len(cuts) and cumulative >= cuts[cut_index]:
            bins.append({'lower': preview(lower), 'upper': preview(upper), 'count': weight})
            lower = upper = None
            weight = 0
            while cut_index < len(cuts) and cumulative >= cuts[cut_index]:
                cut_index += 1
    if weight:
        bins.append({'lower': preview(lower), 'upper': preview(upper), 'count': weight})
    assert cumulative == population and len(bins) <= 64
    return bins, groups


def verify(args):
    from itertools import zip_longest

    started = perf_counter()
    case = CASES[args.case] if args.case in CASES else CASES['narrow-number' if args.case == 'cancel-extract-native' else 'wide-id']
    artifact = json.loads((args.output / 'operation.json').read_text())
    summary, digest, identity_digest = artifact['summary'], MultisetDigest(), hashlib.sha256()
    expected_count = args.rows // 2 + 2
    oracle_path = args.output / 'oracle.sqlite'
    with sqlite3.connect(oracle_path) as oracle:
        oracle.execute('PRAGMA cache_size=-8192')
        oracle.execute('PRAGMA mmap_size=0')
        oracle.execute('PRAGMA temp_store=FILE')
        oracle.execute('CREATE TABLE frequencies(is_null INTEGER,value TEXT COLLATE BINARY,n INTEGER,PRIMARY KEY(is_null,value)) WITHOUT ROWID')
        oracle.execute('CREATE TABLE typed(k INTEGER PRIMARY KEY,raw TEXT COLLATE BINARY,n INTEGER) WITHOUT ROWID')
        pending = {}

        def flush():
            oracle.executemany('INSERT INTO frequencies VALUES (?,?,?) ON CONFLICT(is_null,value) DO UPDATE SET n=n+excluded.n',
                               ((flag, value, count) for (flag, value), count in pending.items()))
            pending.clear()

        for identity, value in expected_values(args.rows, case):
            digest.add(value)
            identity_digest.update((json.dumps([identity, value], ensure_ascii=False, separators=(',', ':')) + '\n').encode())
            key = (int(value is None), '' if value is None else value)
            pending[key] = pending.get(key, 0) + 1
            if len(pending) >= 4096:
                flush()
        flush()
        oracle.commit()
        assert digest.count == expected_count
        assert artifact['observed_value_digest'] == digest.result()
        with sqlite3.connect(f'file:{args.output / "frequencies.sqlite"}?mode=ro', uri=True) as actual:
            query = 'SELECT is_null,value,n FROM frequencies ORDER BY is_null,value COLLATE BINARY'
            sentinel = object()
            actual_groups = 0
            for wanted, observed in zip_longest(oracle.execute(query), actual.execute(query), fillvalue=sentinel):
                assert wanted == observed, f'Complete frequency mismatch: {wanted!r} versus {observed!r}'
                actual_groups += 1
        counts = {'rows': expected_count, 'nulls': 0, 'empty': 0, 'raw_distinct': 0,
                  'invalid': 0, 'nonempty_invalid': 0, 'valid': 0}
        total_units = 0
        for flag, raw, count in oracle.execute('SELECT is_null,value,n FROM frequencies ORDER BY is_null,value'):
            if flag:
                counts['nulls'] = count
                counts['invalid'] += 0 if case['nullable'] else count
                continue
            counts['raw_distinct'] += 1
            if not raw:
                counts['empty'] = count
                counts['invalid'] += count if case['kind'] != 'text' else 0
                continue
            valid, key = oracle_typed(raw, case['kind'])
            if not valid:
                counts['invalid'] += count
                counts['nonempty_invalid'] += count
                continue
            counts['valid'] += count
            if key is not None:
                oracle.execute('INSERT INTO typed VALUES (?,?,?) ON CONFLICT(k) DO UPDATE SET n=n+excluded.n,raw=min(raw,excluded.raw)',
                               (key, raw, count))
                if case['kind'] in {'integer', 'number'}:
                    total_units += key * count
        oracle.commit()
        for key, value in counts.items():
            assert summary[key] == value, f'{key}: actual {summary[key]!r} expected {value!r}'
        assert summary['column'] == case['column'] and summary['kind'] == case['kind']
        assert summary['nullable'] == case['nullable']
        top = [{'value': preview(None if flag else raw), 'frequency': count}
               for flag, raw, count in oracle.execute('SELECT is_null,value,n FROM frequencies ORDER BY n DESC,is_null ASC,value COLLATE BINARY ASC LIMIT 20')]
        assert summary['top'] == top
        if case['kind'] == 'text':
            bins, typed_groups = [], 0
            assert summary['minimum'] is None and summary['maximum'] is None
            assert summary['histogram_status'] == 'not_applicable'
        else:
            bins, typed_groups = oracle_histogram(oracle, counts['valid'])
            assert summary['histogram_status'] == ('complete' if counts['valid'] else 'empty')
            for label, ordering in (('minimum', 'ASC'), ('maximum', 'DESC')):
                boundary = oracle.execute(f'SELECT k FROM typed ORDER BY k {ordering} LIMIT 1').fetchone()
                if boundary is None:
                    assert summary[label] is None
                    continue
                value = summary[label]['text']
                assert summary[label] == preview(value)
                valid, key = oracle_typed(value, case['kind'])
                assert valid and key == boundary[0]
                assert oracle.execute('SELECT n FROM frequencies WHERE is_null=0 AND value=?', (value,)).fetchone()
        assert summary['histogram'] == bins
        typed_digest = MultisetDigest()
        for key, count in oracle.execute('SELECT k,n FROM typed ORDER BY k'):
            typed_digest.add(str(key), count)
        assert artifact['observed_histogram_typed_key_digest'] == typed_digest.result()
        assert artifact['actual_ordered_typed_groups'] == typed_groups
        metric = metric_oracle(summary, total_units, counts['valid'], case['kind'])
    result = {'verified_complete_raw_frequency_groups': actual_groups,
              'verified_complete_selected_value_count': expected_count,
              'complete_observed_value_multiset_digest_verified': True,
              'complete_sqlite_frequencies_and_weights_verified': True,
              'complete_counts_top20_extrema_numeric_metrics_bins_verified': True,
              'complete_actual_typed_input_multiset_order_group_count_verified': True,
              'expected_source_id_and_raw_value_stream_sha256': identity_digest.hexdigest(),
              'identity_scope': 'independent expected source-ID/raw-value stream; actual API exposes values only, verified by complete multiset and SQLite frequencies, not an actual source-ID trace',
              'oracle_counts': counts, 'oracle_typed_group_count': typed_groups,
              'oracle_histogram_bins': len(bins), 'oracle_numeric_metrics': metric,
              'oracle_seconds': perf_counter() - started, 'oracle_peak_process_rss_bytes': rss_bytes()}
    print(json.dumps(result), flush=True)


def run_child(command, temporary, *, sample):
    environment = {**os.environ, **{name: str(temporary) for name in ('TMPDIR', 'SQLITE_TMPDIR', 'POLARS_TEMP_DIR')}}
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=environment)
    sampler, peaks = TreeSampler(process.pid), [0] * 6
    started = perf_counter()
    while process.poll() is None:
        if sample:
            disk = tree_disk(temporary, owned_retainer=temporary / 'retained' / 'frequencies.sqlite')
            peaks = [max(old, new) for old, new in zip(peaks, disk)]
            sampler.sample()
        sleep(0.02)
    stdout, stderr = process.communicate()
    metrics = {'sampled_peak_temporary_logical_bytes': peaks[0],
               'sampled_peak_temporary_allocated_bytes': peaks[1],
               'sampled_peak_retention_adjusted_temporary_logical_bytes': peaks[2],
               'sampled_peak_retention_adjusted_temporary_allocated_bytes': peaks[3],
               'largest_excluded_retained_only_logical_bytes': peaks[4],
               'largest_excluded_retained_only_allocated_bytes': peaks[5],
               'retention_adjustment': 'exclude committed, closed verifier frequency main inode only after original production link is deleted (st_nlink==1); raw footprint separately retained; while both links exist count inode once',
               'nominal_sampling_interval_ms': 20,
               'isolated_temp_environment': {name: str(temporary) for name in ('TMPDIR', 'SQLITE_TMPDIR', 'POLARS_TEMP_DIR')},
               'operation_worker_wall_seconds_including_imports': perf_counter() - started,
               **sampler.report()} if sample else {}
    if process.returncode:
        (temporary / 'failed-worker-stdout.txt').write_text(stdout)
        (temporary / 'failed-worker-stderr.txt').write_text(stderr)
        (temporary / 'failed-worker-metrics.json').write_text(json.dumps(metrics, indent=2) + '\n')
        raise RuntimeError(f'Worker failed ({process.returncode}); evidence retained in {temporary}:\n{stderr}')
    if stderr:
        (temporary / ('operation-stderr.txt' if sample else 'verifier-stderr.txt')).write_text(stderr)
    return json.loads(stdout), metrics


def case_config(name):
    return CASES[name] if name in CASES else CASES['narrow-number' if name == 'cancel-extract-native' else 'wide-id']


def measure(root, fixture, count, case, *, force_wide=False):
    temporary = Path(mkdtemp(prefix=f'{count}-{case}-', dir=root))
    output = temporary / 'retained'
    common = [sys.executable, str(Path(__file__).resolve()), '--rows', str(count), '--case', case,
              '--source', fixture['source'], '--output', str(output)]
    if force_wide:
        common.append('--force-wide')
    try:
        report, metrics = run_child([*common, '--worker', 'operation'], temporary, sample=True)
        artifact = json.loads((output / 'operation.json').read_text())
        assert all(artifact[key] == value for key, value in report.items())
        verification, _ = run_child([*common, '--worker', 'verify'], temporary, sample=False)
        result = {'rows': count, 'case': case, **case_config(case), **artifact, **metrics, **verification}
        shutil.copy2(output / 'operation.json', root / f'{count}-{case}-operation.json')
        shutil.rmtree(temporary)
        return result
    except BaseException:
        print(f'Failed case artifacts retained: {temporary}', file=sys.stderr, flush=True)
        raise


def code_provenance():
    repository = Path(__file__).resolve().parents[1]
    return {'script_sha256': file_hash(Path(__file__).resolve()),
            'supporting_harness_sha256': {name: file_hash(Path(__file__).with_name(name)) for name in
                                         ('benchmark_typed_sort.py', 'benchmark_search.py', 'benchmark_paste.py')},
            'runtime_source_sha256': {name: file_hash(repository / 'src/csv_workbench' / name) for name in RUNTIME}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('build/column-profile'))
    parser.add_argument('--fixture-root', type=Path, default=Path('build/typed-sort'))
    parser.add_argument('--sizes', nargs='+', type=int, default=[5_000_000, 20_000_000])
    parser.add_argument('--cases', nargs='*', choices=CASES, default=tuple(CASES))
    parser.add_argument('--cancel', action='store_true')
    parser.add_argument('--force-wide', action='store_true', help='Force native streaming route for <=10k smoke inputs only')
    parser.add_argument('--cancel-cases', nargs='+', choices=CANCELLATIONS,
                        help='Explicit cancellation subset for a smoke; default with --cancel is every phase')
    parser.add_argument('--worker', choices=('operation', 'verify'))
    parser.add_argument('--rows', type=int)
    parser.add_argument('--case', choices=(*CASES, *CANCELLATIONS))
    parser.add_argument('--source', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.worker:
        if args.worker == 'verify':
            return verify(args)
        if args.force_wide:
            from csv_workbench import core

            assert args.rows <= 10_000 and args.case != 'cancel-extract-native'
            core.WIDE_CSV_COLUMNS = 0
        return ordinary_worker(args) if args.case in CASES else cancellation_worker(args)
    assert all(size >= 10_000 and size % 2 == 0 for size in args.sizes), 'Fixtures must have an even size >=10k'
    assert not args.cancel_cases or args.cancel, '--cancel-cases requires --cancel'
    assert not args.force_wide or max(args.sizes) <= 10_000, 'Forced streaming routing is limited to <=10k smoke inputs'
    cancellations = tuple(args.cancel_cases or CANCELLATIONS) if args.cancel else ()
    assert not args.force_wide or 'cancel-extract-native' not in cancellations, 'Native COPY cancellation cannot be forced to a streaming route'
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    assert not (root / 'results.json').exists(), 'Use a fresh output directory; earlier measurements must be preserved'
    started_utc = datetime.now(UTC).isoformat()
    fixtures = []
    for count in args.sizes:
        paths = [fixture_path(args.fixture_root, count, profile) for profile in ('narrow', 'wide')]
        if all(path.is_file() and path.with_suffix('.json').is_file() for path in paths):
            for path in paths:
                item = json.loads(path.with_suffix('.json').read_text())
                item['source'] = str(path.resolve())
                assert item['bytes'] == path.stat().st_size
                fixtures.append(item)
        else:
            if count > 10_000:
                raise ValueError('Large fixtures are immutable prerequisites; only <=10k smoke inputs may be generated by this harness')
            fixtures.extend(generate(root / 'fixtures', count))
    for item in fixtures:
        item['sha256_at_start'] = file_hash(Path(item['source']))
        assert item['sha256_at_start'] == item['sha256'], f'Fixture differs from generation manifest: {item["source"]}'
    import duckdb
    import polars

    from csv_workbench import column_profile, profile_numbers

    required = max(item['bytes'] for item in fixtures) * 3 + 2**30
    free = shutil.disk_usage(root).free
    assert free >= required, f'Insufficient scratch disk: {free} bytes free; require {required}'
    repository = Path(__file__).resolve().parents[1]
    provenance = code_provenance()
    provenance.update(git_head=subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=repository,
                                              check=True, capture_output=True, text=True).stdout.strip(),
                      git_head_scope='checkout base commit; exact runtime/harness hashes identify stage files')
    report = {'started_utc': started_utc, 'command': sys.argv,
              'forced_wide_for_smoke': bool(args.force_wide),
              'platform': platform.platform(), 'python': sys.version, 'duckdb': duckdb.__version__,
              'polars': polars.__version__, 'sqlite': sqlite3.sqlite_version,
              'fixtures': fixtures, 'cases': CASES, 'cancellation_cases_measured': cancellations,
              'cancellation_cases_not_requested': [name for name in CANCELLATIONS if name not in cancellations],
              'provenance': provenance,
              'overlays_by_rows_and_profile': {f'{size}-{profile}': [[identity, col, value] for (identity, col), value in sorted(initial_patches(size, profile == 'wide').items())]
                                              for size in args.sizes for profile in ('narrow', 'wide')},
              'view': {'filter': 'bucket contains keep, including when profiling bucket itself',
                       'visible_columns': ['id'], 'sort': 'id integer DESC',
                       'profile_scope': 'every effective filtered row including unsaved edits, deleted original and inserted row; sort/layout ignored'},
              'limits': {'duckdb_connection_memory_bytes': 512 * 2**20,
                         'frequency_batch_rows': column_profile.BATCH_ROWS,
                         'frequency_batch_bytes': column_profile.BATCH_BYTES,
                         'scan_batch_rows': column_profile.SCAN_ROWS,
                         'preview_characters': column_profile.PREVIEW_CHARS, 'top_values': 20, 'histogram_bins': 64,
                         'numeric_sum_digit_budget': profile_numbers.MAX_DIGITS,
                         'numeric_average_significant_digits': profile_numbers.AVERAGE_PRECISION},
              'disk_preflight': {'free_bytes': free, 'minimum_required_bytes': required},
              'method': 'fresh non-Qt operation worker per workload; separate fresh independent oracle worker excluded from operation RSS/disk; nominal20ms process-tree RSS and visible file disk sampling plus worker lifetime process HWM',
              'phase_rule': 'nested phase wall times (COPY within extraction; frequency flush within scan; histogram/sort within summary) overlap and must not be added; operation time includes diagnostic raw-value/typed-key hashing, independent typed input parse/order checks and wrappers',
              'disk_scope': 'worker isolated TMPDIR, SQLITE_TMPDIR and POLARS_TEMP_DIR; visible SQLite/journal/Parquet/native spill files and initial edits; source/verifier excluded; same-inode hardlinks counted once',
              'retention': 'actual committed/closed raw frequency SQLite retained for complete independent comparison; raw disk and retained-only adjusted application proxy both reported',
              'oracle': 'independent overlay and SHA-anchored fixture formula; complete expected source-ID/raw-value stream digest, complete actual versus independently rebuilt disk SQLite frequencies and weighted raw multiset, all counts/top/extrema/exact sum/Decimal38 average/typed group weights/histogram; actual API values-only so no actual source-ID trace claim',
              'cancellation_method': 'scan/group cases coordinate cancellation after200actual callbacks using Events and measure release/check latency, not native throughput; native case observes active future/native connection/nonempty actual values.parquet while Python scan has not started, without pausing worker; every case checks cleanup/edits/source/navigation then fully verifies actual retry',
              'limitations': ['six-column byte-wide input with256-byte payload is not a thousand-column schema',
                              'programmatic backend; no GUI/native accessibility acceptance',
                              '512MiB is a per-DuckDB-connection budget, not total process RSS',
                              'sampled RSS and visible file disk are lower bounds; shared process pages count per process; unlinked/hidden native temporary files and between-sample peaks may be missed',
                              'retained-only frequency main inode is subtracted only after production cleanup; metadata and wrapper/hash overhead remain',
                              'Linux process-tree introspection is implemented in reused harness but untested by a macOS-only run',
                              'numeric oracle uses exact integer cents for these fixture numbers and integer IDs; general arbitrary exponent/precision edge cases are covered by unit tests'],
              'results': []}
    report_path = root / 'results.json'

    def checkpoint():
        report_path.write_text(json.dumps(report, indent=2) + '\n')

    checkpoint()
    for count in args.sizes:
        by_profile = {item['profile']: item for item in fixtures if item['rows'] == count}
        for case in (*args.cases, *cancellations):
            result = measure(root, by_profile[case_config(case)['profile']], count, case, force_wide=args.force_wide)
            report['results'].append(result)
            checkpoint()
            print(json.dumps({'completed': len(report['results']), 'rows': count, 'case': case,
                              'seconds': result.get('operation_seconds', result.get('seconds_until_cancel')),
                              'verified_values': result['verified_complete_selected_value_count'],
                              'sampled_rss_bytes': result['sampled_peak_worker_and_descendant_rss_bytes']}), flush=True)
    for item in fixtures:
        item['sha256_at_end'] = file_hash(Path(item['source']))
        assert item['sha256_at_end'] == item['sha256_at_start'] == item['sha256'], f'Changed source {item["source"]}'
    report['all_source_sha256_unchanged'] = True
    provenance['at_end'] = code_provenance()
    provenance['code_unchanged_during_run'] = all(provenance[key] == value for key, value in provenance['at_end'].items())
    report['finished_utc'] = datetime.now(UTC).isoformat()
    checkpoint()
    assert provenance['code_unchanged_during_run'], 'Benchmark/runtime/supporting harness changed during measurement'


if __name__ == '__main__':
    main()

"""Generate and independently stream-verify the 20m-row cancellation-only fixture.

Run with Python 3.12, without Workbench or third-party imports:
    python fixture-20m.py generate
    python fixture-20m.py verify --manifest /private/tmp/filter-sql-20m-reverified.json

CSV and generated manifests default to /private/tmp; existing files are preserved.
The original 5m generator and its acceptance manifest stay unchanged.
"""

import argparse
import csv
import hashlib
import importlib.util
import json
import shutil
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

DEFAULT_SOURCE = Path(
    '/private/tmp/csv-workbench-manual-36c93f8/fixtures/filter-sql-20000000.csv',
)
DEFAULT_MANIFEST = DEFAULT_SOURCE.with_suffix('.manifest.json')
GENERATOR = Path(__file__).with_name('fixture.py').resolve()
ROWS = 20_000_000
COLUMNS = ('id', 'bucket', 'value', 'note', '😀name', 'a"b')
VALUES = (None, '', 'NULL', 'ёж', 'ЁЖ', 'ΟΣ', 'Ος', 'οσ', 'İt', 'it', 'x%_[]', "O'Brien")
SAMPLES = frozenset((*range(1, 18), ROWS // 2, ROWS // 2 + 1, ROWS - 1, ROWS))


def generate(source):
    """Use the neighbouring 5m generator with only its row count overridden."""
    if source.exists():
        raise FileExistsError(f'Refusing to overwrite existing CSV: {source}')
    source.parent.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(source.parent).free
    assert free >= 8 * 1024**3, 'Need at least 8 GiB free before generation.'
    started = time.monotonic()
    print(json.dumps({'phase': 'generate-start', 'rows': ROWS, 'free_bytes': free}), flush=True)
    spec = importlib.util.spec_from_file_location('manual_filter_sql_generator', GENERATOR)
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    assert generator.COLUMNS == COLUMNS and generator.VALUES == VALUES
    generator.ROWS = ROWS  # Change only the row count in this separate process.
    generated = generator.generate(source)
    generation_seconds = time.monotonic() - started
    print(json.dumps({'phase': 'generate-complete', 'seconds': generation_seconds, **generated}), flush=True)

    return generated


def verify(source, manifest):
    """Independently verify every record, raw nullable token and cycle frequency."""
    if manifest.exists():
        raise FileExistsError(f'Refusing to overwrite existing manifest: {manifest}')
    before = source.stat()
    revision = before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns
    digest = hashlib.sha256()
    state = {'raw': b'', 'physical_lines': 0, 'bytes': 0}
    value_counts, bucket_counts, pair_counts = Counter(), Counter(), Counter()
    samples = {}
    verify_started = time.monotonic()
    count = 0
    with source.open('rb') as binary:
        def lines():
            while raw := binary.readline(4097):
                assert len(raw) <= 4096 and raw.endswith(b'\r\n')
                assert b'\r' not in raw[:-2] and b'\n' not in raw[:-2]
                digest.update(raw)
                state['raw'] = raw
                state['physical_lines'] += 1
                state['bytes'] += len(raw)
                yield raw.decode('utf-8', errors='strict')

        reader = csv.reader(lines(), quoting=csv.QUOTE_NOTNULL, strict=True)
        assert next(reader) == list(COLUMNS)
        assert state['raw'] == '"id","bucket","value","note","😀name","a""b"\r\n'.encode()
        for count, fields in enumerate(reader, 1):
            assert count <= ROWS and len(fields) == 6 and reader.line_num == count + 1
            tokens = state['raw'][:-2].split(b',')
            assert len(tokens) == 6
            identifier, bucket, parsed_value, note, emoji, quoted = fields
            expected_id = f'{count:010d}'
            expected_bucket = f'g{((count - 1) % 48) // 12}'
            value = None if tokens[2] == b'' else parsed_value
            assert [identifier, bucket, value, note, emoji, quoted] == [
                expected_id, expected_bucket, VALUES[(count - 1) % 12],
                f'row-{expected_id}', f'emoji-{(count - 1) % 3}', f'quoted-{(count - 1) % 2}',
            ], f'Wrong values at row {count}'
            assert tokens[0] == f'"{expected_id}"'.encode() and tokens[1] == f'"{expected_bucket}"'.encode()
            if value is None:
                assert parsed_value == '' and tokens[2] == b''
            elif value == '':
                assert tokens[2] == b'""'
            else:
                assert tokens[2] == ('"' + value + '"').encode()
            assert all(tokens[i].startswith(b'"') and tokens[i].endswith(b'"') for i in (3, 4, 5))
            value_counts[value] += 1
            bucket_counts[bucket] += 1
            pair_counts[bucket, value] += 1
            if count in SAMPLES:
                samples[identifier] = [identifier, bucket, value, note, emoji, quoted]
            if count % 1_000_000 == 0:
                print(json.dumps({'phase': 'verify-progress', 'rows': count,
                                  'bytes': state['bytes'], 'seconds': time.monotonic() - verify_started}), flush=True)

    after = source.stat()
    assert revision == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
    assert count == ROWS and state['physical_lines'] == ROWS + 1 and state['bytes'] == before.st_size
    cycles, remainder = divmod(ROWS, 48)
    expected_pairs = {(f'g{b}', value): cycles + (12 * b + i < remainder)
                      for b in range(4) for i, value in enumerate(VALUES)}
    assert dict(pair_counts) == expected_pairs
    expected_values, expected_buckets = Counter(), Counter()
    for (bucket, value), frequency in expected_pairs.items():
        expected_values[value] += frequency
        expected_buckets[bucket] += frequency
    assert value_counts == expected_values and bucket_counts == expected_buckets
    selected = pair_counts['g1', 'NULL'] + pair_counts['g1', 'ЁЖ']
    assert selected == 833_334
    result = {
        'status': 'independently stream-verified; GUI not performed',
        'purpose': 'Extended control load for active cancellation only; existing 5m functional fixture unchanged.',
        'source': str(source), 'script': str(Path(__file__)), 'generator': str(GENERATOR),
        'generator_sha256': hashlib.sha256(GENERATOR.read_bytes()).hexdigest(),
        'generation_method': 'Import original generator in a separate process and override only ROWS=20000000.',
        'rows': count, 'columns': list(COLUMNS), 'size_bytes': state['bytes'],
        'sha256': digest.hexdigest(), 'format': {'encoding': 'UTF-8 without BOM', 'header': True,
                                              'delimiter': ',', 'quotechar': '"',
                                              'quoting': 'csv.QUOTE_NOTNULL', 'record_terminator': 'CRLF'},
        'verification_seconds': time.monotonic() - verify_started,
        'verified_at_utc': datetime.now(UTC).isoformat(),
        'verification': 'Full bounded streaming stdlib csv.reader pass, all six fields, raw NULL/empty/quoting, UTF-8/CRLF, sequential IDs, SHA all bytes, unchanged source revision, analytical 48-position frequency oracle.',
        'first_row': samples['0000000001'], 'last_row': samples[f'{ROWS:010d}'],
        'oracle': {'value_counts': [{'value': v, 'count': value_counts[v]} for v in VALUES],
                   'bucket_counts': dict(bucket_counts),
                   'bucket_value_counts': [{'bucket': b, 'value': v, 'count': frequency}
                                           for (b, v), frequency in pair_counts.items()],
                   'g1_and_value_NULL_text_or_ЁЖ': selected, 'sample_rows': samples},
    }
    manifest.parent.mkdir(parents=True, exist_ok=True)
    with manifest.open('x', encoding='utf-8') as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
        output.write('\n')
    return {'manifest': str(manifest), **{key: result[key] for key in (
        'rows', 'size_bytes', 'sha256', 'first_row', 'last_row', 'verification_seconds',
    )}}


def main():
    if sys.version_info[:2] != (3, 12) or not __debug__:
        raise RuntimeError('Run with Python 3.12 without -O so all fixture checks remain enabled.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('generate', 'verify'))
    parser.add_argument('--source', type=Path, default=DEFAULT_SOURCE)
    parser.add_argument('--manifest', type=Path, default=DEFAULT_MANIFEST,
                        help='Destination JSON for verify; an existing manifest is never overwritten.')
    arguments = parser.parse_args()
    source = arguments.source.resolve()
    result = generate(source) if arguments.action == 'generate' else verify(
        source, arguments.manifest.resolve(),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

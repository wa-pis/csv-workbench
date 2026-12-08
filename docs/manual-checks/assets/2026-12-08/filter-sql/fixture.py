"""Generate and independently stream-verify the 5m-row manual acceptance fixture.

Run with Python 3.12, without Workbench or third-party imports:
    python fixture.py generate
    python fixture.py verify

The CSV stays in /private/tmp. Only the script and JSON manifest belong in git.
"""

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROWS = 5_000_000
COLUMNS = ('id', 'bucket', 'value', 'note', '😀name', 'a"b')
VALUES = (None, '', 'NULL', 'ёж', 'ЁЖ', 'ΟΣ', 'Ος', 'οσ', 'İt', 'it', 'x%_[]', "O'Brien")
DEFAULT_CSV = Path(
    '/private/tmp/csv-workbench-manual-156a161/fixtures/filter-sql-5000000.csv',
)
DEFAULT_MANIFEST = Path(__file__).with_name('fixture-manifest.json')
SAMPLE_IDS = frozenset((*range(1, 18), 2_500_000, 2_500_001, 4_999_999, ROWS))
MAX_RECORD_BYTES = 4096


def require(condition, message):
    if not condition:
        raise ValueError(message)


def require_python():
    require(sys.version_info[:2] == (3, 12), 'Run this fixture script with Python 3.12.')


def generate(source):
    """Use the real Python 3.12 writer; never overwrite an existing source."""
    source.parent.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        with source.open('x', encoding='utf-8', newline='') as stream:
            created = True
            writer = csv.writer(stream, quoting=csv.QUOTE_NOTNULL, lineterminator='\r\n')
            writer.writerow(COLUMNS)
            for index in range(ROWS):
                writer.writerow((
                    f'{index + 1:010d}',
                    f'g{(index // 12) % 4}',
                    VALUES[index % 12],
                    f'row-{index + 1:010d}',
                    f'emoji-{index % 3}',
                    f'quoted-{index % 2}',
                ))
    except BaseException:
        if created:
            source.unlink(missing_ok=True)
        raise
    return {'generated': str(source), 'size_bytes': source.stat().st_size}


def revision(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def verify(source, manifest):
    """Parse the entire CSV, with a bounded raw-record side channel for NULL.

    Python 3.12 QUOTE_NOTNULL readers return '' for both unquoted NULL and quoted
    empty. This fixture has no embedded newlines or commas in its first three
    fields: raw third tokens distinguish them without a Workbench dependency.
    """
    before = revision(source)
    digest = hashlib.sha256()
    state = {'raw': b'', 'physical_lines': 0, 'size_bytes': 0}
    value_counts, bucket_counts, pair_counts = Counter(), Counter(), Counter()
    samples = {}
    count = 0

    with source.open('rb') as binary:
        def decoded_records():
            while raw := binary.readline(MAX_RECORD_BYTES + 1):
                require(len(raw) <= MAX_RECORD_BYTES, 'A physical record exceeds the byte bound.')
                require(raw.endswith(b'\r\n'), 'Every physical record must end with CRLF.')
                require(b'\r' not in raw[:-2] and b'\n' not in raw[:-2], 'Embedded newline.')
                digest.update(raw)
                state['raw'] = raw
                state['physical_lines'] += 1
                state['size_bytes'] += len(raw)
                yield raw.decode('utf-8', errors='strict')

        reader = csv.reader(decoded_records(), quoting=csv.QUOTE_NOTNULL, strict=True)
        require(next(reader, None) == list(COLUMNS), 'CSV header does not match all six names.')
        require(
            state['raw'] == '"id","bucket","value","note","😀name","a""b"\r\n'.encode(),
            'Header quoting or UTF-8 bytes differ.',
        )
        for count, fields in enumerate(reader, 1):
            require(count <= ROWS, 'CSV contains extra records.')
            require(len(fields) == 6, f'Record {count} has {len(fields)} fields, expected six.')
            require(reader.line_num == count + 1, f'Record {count} spans physical lines.')
            raw_tokens = state['raw'].split(b',', 3)
            require(len(raw_tokens) == 4, f'Record {count} lacks the first three raw tokens.')
            identifier, bucket, parsed_value, note, emoji, quoted = fields
            require(identifier == f'{count:010d}', f'ID sequence differs at record {count}.')
            require(bucket == f'g{((count - 1) % 48) // 12}', f'Wrong bucket at {count}.')
            require(note == f'row-{identifier}', f'Wrong note at {count}.')
            require(emoji == f'emoji-{(count - 1) % 3}', f'Wrong emoji column at {count}.')
            require(quoted == f'quoted-{(count - 1) % 2}', f'Wrong quoted column at {count}.')
            require(raw_tokens[0] == f'"{identifier}"'.encode('ascii'), f'Unquoted ID at {count}.')
            require(raw_tokens[1] == f'"{bucket}"'.encode('ascii'), f'Unquoted bucket at {count}.')
            raw_value = raw_tokens[2]
            if raw_value == b'':
                require(parsed_value == '', f'Unexpected parser NULL at {count}.')
                value = None
            elif raw_value == b'""':
                require(parsed_value == '', f'Unexpected parser empty value at {count}.')
                value = ''
            else:
                value = parsed_value
                require(
                    raw_value == ('"' + value + '"').encode('utf-8'),
                    f'Unexpected non-null value quoting at {count}.',
                )
            require(value == VALUES[(count - 1) % 12], f'Wrong value at {count}.')
            value_counts[value] += 1
            bucket_counts[bucket] += 1
            pair_counts[bucket, value] += 1
            if count in SAMPLE_IDS:
                samples[identifier] = {
                    'row': [identifier, bucket, value, note, emoji, quoted],
                    'raw_value_token_utf8': raw_value.decode('utf-8'),
                }

    require(revision(source) == before, 'CSV changed during verification.')
    require(count == ROWS, f'CSV contains {count} rows, expected {ROWS}.')
    require(state['physical_lines'] == ROWS + 1, 'Unexpected number of physical lines.')
    require(state['size_bytes'] == before[2], 'The parsed byte count differs from source size.')

    # Independent analytical oracle: all 48 positions in the combined bucket/value cycle.
    cycles, remainder = divmod(ROWS, 48)
    expected_pairs = {
        (f'g{bucket}', value): cycles + (bucket * 12 + value_index < remainder)
        for bucket in range(4)
        for value_index, value in enumerate(VALUES)
    }
    expected_values, expected_buckets = Counter(), Counter()
    for (bucket, value), frequency in expected_pairs.items():
        expected_values[value] += frequency
        expected_buckets[bucket] += frequency
    require(pair_counts == expected_pairs, 'Observed pair counts differ from the 48-position oracle.')
    require(value_counts == expected_values, 'Observed value counts differ from the oracle.')
    require(bucket_counts == expected_buckets, 'Observed bucket counts differ from the oracle.')
    selected_count = pair_counts['g1', 'NULL'] + pair_counts['g1', 'ЁЖ']
    require(selected_count == 208_334, 'The control g1 AND (NULL text OR ЁЖ) count differs.')

    result = {
        'status': 'fixture generated and independently verified; GUI acceptance not performed',
        'source': str(source),
        'script': str(Path(__file__).resolve()),
        'python': sys.version,
        'verified_at_utc': datetime.now(UTC).isoformat(),
        'rows': count,
        'columns': list(COLUMNS),
        'size_bytes': state['size_bytes'],
        'sha256': digest.hexdigest(),
        'format': {
            'encoding': 'UTF-8 without BOM', 'delimiter': ',', 'quotechar': '"',
            'quoting': 'csv.QUOTE_NOTNULL', 'doublequote': True, 'escapechar': None,
            'header': True, 'record_terminator': 'CRLF',
            'null': 'unquoted empty field', 'empty_string': 'quoted empty field ("")',
        },
        'generation': {
            'index': 'i = 0 .. 4_999_999',
            'id': "f'{i + 1:010d}'", 'bucket': "f'g{(i // 12) % 4}'",
            'value_cycle': list(VALUES), 'note': "f'row-{i + 1:010d}'",
            '😀name': "f'emoji-{i % 3}'", 'a"b': "f'quoted-{i % 2}'",
        },
        'verification': {
            'parser': 'stdlib csv.reader(quoting=csv.QUOTE_NOTNULL, strict=True), Python 3.12',
            'null_recovery': "line.split(b',', 3)[2]: b'' => None, b'\"\"' => ''; else parsed text",
            'row_checks': 'six fields, sequential IDs, all six values, UTF-8, raw quoting, CRLF',
            'count_checks': 'observed counters compared with independent analytical 48-position cycle',
            'sha256': 'all source bytes hashed during the independent parser pass',
            'memory_bound': 'one physical record <=4096 bytes; 12 values, 4 buckets, 48 pairs, 21 samples',
            'source_revision_unchanged_during_pass': True,
        },
        'oracle': {
            'value_counts': [{'value': value, 'count': value_counts[value]} for value in VALUES],
            'bucket_counts': dict(sorted(bucket_counts.items())),
            'bucket_value_counts': [
                {'bucket': f'g{bucket}', 'value': value, 'count': pair_counts[f'g{bucket}', value]}
                for bucket in range(4) for value in VALUES
            ],
            'g1_and_value_NULL_text_or_ЁЖ': selected_count,
            'control_rows': samples,
        },
    }
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return {
        'manifest': str(manifest), 'rows': count, 'size_bytes': state['size_bytes'],
        'sha256': digest.hexdigest(), 'g1_and_value_NULL_text_or_ЁЖ': selected_count,
    }


def main():
    require_python()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('generate', 'verify'))
    parser.add_argument('--csv', type=Path, default=DEFAULT_CSV)
    parser.add_argument('--manifest', type=Path, default=DEFAULT_MANIFEST)
    arguments = parser.parse_args()
    source = arguments.csv.resolve()
    result = generate(source) if arguments.action == 'generate' else verify(
        source, arguments.manifest.resolve(),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

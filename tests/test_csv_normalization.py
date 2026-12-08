"""Strict normalization changes record endings without rewriting any CSV fields."""

import csv
import io
from concurrent.futures import CancelledError
from functools import partial
from pathlib import Path

import pytest

from csv_workbench import core, csv_lines
from csv_workbench.core import Cancellation, CsvFormat

FORMATS = [
    CsvFormat(',', True, 'utf-8-sig', '"'),
    CsvFormat(';', False, 'utf-16', "'"),
    CsvFormat('\t', True, None, '"'),
    CsvFormat('|', False, 'cp1251', '^'),
]


def encoded_record(row, fmt):
    stream = io.StringIO(newline='')
    csv.writer(stream, delimiter=fmt.delimiter, quotechar=fmt.quote,
               quoting=csv.QUOTE_NOTNULL, lineterminator='\r\n').writerow(row)
    return stream.getvalue()[:-2]


def normalize(tmp_path, text, fmt=None, cancel=None):
    fmt = fmt or CsvFormat()
    source, output = tmp_path / 'input.csv', tmp_path / 'normalized.csv'
    original = text.encode(fmt.encoding or 'utf-8')
    source.write_bytes(original)
    mixed = csv_lines.normalize_source(source, output, cancel or Cancellation(), fmt)
    assert source.read_bytes() == original
    return mixed, output.read_bytes()


@pytest.mark.parametrize('fmt', FORMATS)
@pytest.mark.parametrize('block_bytes', [1, 2, 3, 7, 31, core.CSV_BLOCK_BYTES])
def test_normalization_preserves_raw_null_empty_unicode_multiline_and_custom_format(
        tmp_path, monkeypatch, fmt, block_bytes):
    monkeypatch.setattr(core, 'csv_blocks', partial(core.csv_blocks, block_bytes=block_bytes))
    unicode_text = 'ёж' if fmt.encoding == 'cp1251' else 'ёж😀👩\u200d💻\u2028\u0085'
    rows = [('0001', None, '', (f'{unicode_text}{fmt.delimiter}{fmt.quote}quoted{fmt.quote}'
                              '\rinside\nnext\r\nlast')),
            ('0002', '', None, 'NULL'), ('0003', 'tail', '', '\r\n\n\r')]
    records = [encoded_record(row, fmt) for row in rows]
    if fmt.header:
        records.insert(0, encoded_record(['id', 'missing', 'empty', 'text'], fmt))
    endings = ['\n'] * (len(records) - 3) + ['\r', '\r\n', '']
    original = ''.join(record + ending for record, ending in zip(records, endings, strict=True))
    mixed, normalized = normalize(tmp_path, original, fmt)
    assert mixed
    assert normalized == ''.join(record + '\n' for record in records).encode('utf-8')
    assert core.preview_format((normalized.decode('utf-8'), False), fmt)[1] == [
        list(row) for row in rows
    ]


@pytest.mark.parametrize(('text', 'expected', 'mixed'), [
    ('', '', False),
    ('\ufeff', '', False),
    ('a,b', 'a,b\n', False),
    ('\r\n', '\n', False),
    ('\r\n\n\r', '\n\n\n', True),
    ('\r\n""\rNULL\n', '\n""\nNULL\n', True),
    ('a,b\r\n\r\n1,2\r\n\r\n', 'a,b\n\n1,2\n\n', False),
    ('a,b\r\n1,2\n', 'a,b\n1,2\n', True),
    ('a,b\n"line\rfield",z\n', 'a,b\n"line\rfield",z\n', True),
    ('a,b\r\n"line\r\nfield",z\r\n', 'a,b\n"line\r\nfield",z\n', False),
    ('a,b\nx"y,z\n', 'a,b\nx"y,z\n', False),
    ('"x""y",z', '"x""y",z\n', False),
])
def test_blank_eof_and_physical_line_ending_semantics(tmp_path, text, expected, mixed):
    actual_mixed, normalized = normalize(tmp_path, text)
    assert actual_mixed is mixed
    assert normalized == expected.encode('utf-8')


def test_only_the_initial_utf8_bom_is_removed_across_blocks(tmp_path, monkeypatch):
    monkeypatch.setattr(core, 'csv_blocks', partial(core.csv_blocks, block_bytes=3))
    mixed, normalized = normalize(tmp_path, 'id\n\ufeffvalue\r\n',
                                  CsvFormat(encoding='utf-8-sig'))
    assert mixed
    assert normalized == 'id\n\ufeffvalue\n'.encode()


@pytest.mark.parametrize('fmt', FORMATS)
@pytest.mark.parametrize('malformation', ['wide', 'narrow', 'trailing', 'unterminated'])
def test_normalization_rejects_malformed_width_and_csv_grammar(tmp_path, fmt, malformation):
    first = encoded_record(['id', 'text'], fmt) + '\r'
    if malformation == 'wide':
        second = encoded_record(['1', 'text', 'extra'], fmt) + '\n'
    elif malformation == 'narrow':
        second = '\r\n' + encoded_record(['1'], fmt) + '\n'
    elif malformation == 'trailing':
        second = f'1{fmt.delimiter}{fmt.quote}quoted{fmt.quote}trailing\n'
    else:
        second = f'1{fmt.delimiter}{fmt.quote}unterminated\nlast'
    source, output = tmp_path / 'input.csv', tmp_path / 'normalized.csv'
    original = (first + second).encode(fmt.encoding or 'utf-8')
    source.write_bytes(original)
    expected_error = ValueError if malformation in {'wide', 'narrow'} else csv.Error
    with pytest.raises(expected_error):
        csv_lines.normalize_source(source, output, Cancellation(), fmt)
    assert source.read_bytes() == original


def test_normalization_validates_and_preserves_a_wide_record(tmp_path):
    records = [','.join(f'"{prefix}{index}"' for index in range(4097)) for prefix in ['c', 'v']]
    mixed, normalized = normalize(tmp_path, records[0] + '\r' + records[1])
    assert not mixed
    assert normalized == (records[0] + '\n' + records[1] + '\n').encode()


def test_pre_cancelled_normalization_does_not_open_output(tmp_path):
    source, output = tmp_path / 'input.csv', tmp_path / 'normalized.csv'
    source.write_bytes(b'id,text\n1,value\r')
    cancel = Cancellation()
    cancel.cancel()
    with pytest.raises(CancelledError):
        csv_lines.normalize_source(source, output, cancel, CsvFormat())
    assert not output.exists()


def test_cancellation_inside_a_multiline_record_closes_blocks_without_partial_record(
        tmp_path, monkeypatch):
    source, output = tmp_path / 'input.csv', tmp_path / 'normalized.csv'
    original = b'id,text\r1,"first\ninside\nlast"\n2,tail\r\n'
    source.write_bytes(original)
    cancel, closed, observed = Cancellation(), [], []
    csv_reader, csv_blocks = csv.reader, core.csv_blocks

    def interrupt(lines, **kwargs):
        def checked():
            for line in lines:
                observed.append(line)
                if line == 'inside\n':
                    cancel.cancel()
                yield line
        return csv_reader(checked(), **kwargs)

    def blocks(*args, **kwargs):
        try:
            yield from csv_blocks(*args, **kwargs)
        finally:
            closed.append(True)

    monkeypatch.setattr(csv_lines.csv, 'reader', interrupt)
    monkeypatch.setattr(core, 'csv_blocks', blocks)
    with pytest.raises(CancelledError):
        csv_lines.normalize_source(source, output, cancel, CsvFormat())
    assert observed[-1] == 'inside\n' and closed == [True]
    assert output.read_bytes() == b'id,text\n'
    assert source.read_bytes() == original


@pytest.mark.parametrize('when', ['parsed', 'written', 'eof'])
def test_cancellation_before_and_after_record_publication(tmp_path, monkeypatch, when):
    source, output = tmp_path / 'input.csv', tmp_path / 'normalized.csv'
    original = b'id,text\r1,value\n2,tail\r\n'
    source.write_bytes(original)
    cancel = Cancellation()
    if when == 'parsed':
        csv_reader = csv.reader

        def interrupt(*args, **kwargs):
            reader = csv_reader(*args, **kwargs)

            class Reader:
                @property
                def line_num(self):
                    return reader.line_num

                def __next__(self):
                    record = next(reader)
                    if record == ['1', 'value']:
                        cancel.cancel()
                    return record

            return Reader()

        monkeypatch.setattr(csv_lines.csv, 'reader', interrupt)
    elif when == 'written':
        path_open = Path.open

        def interrupt(path, *args, **kwargs):
            handle = path_open(path, *args, **kwargs)
            if path != output or not args or args[0] != 'w':
                return handle

            class Writer:
                def __enter__(self):
                    handle.__enter__()
                    return self

                def __exit__(self, *exc):
                    return handle.__exit__(*exc)

                def write(self, text):
                    size = handle.write(text)
                    if text.startswith('1,'):
                        cancel.cancel()
                    return size

            return Writer()

        monkeypatch.setattr(Path, 'open', interrupt)
    else:
        csv_blocks = core.csv_blocks

        def interrupt(*args, **kwargs):
            yield from csv_blocks(*args, **kwargs)
            cancel.cancel()

        monkeypatch.setattr(core, 'csv_blocks', interrupt)
    with pytest.raises(CancelledError):
        csv_lines.normalize_source(source, output, cancel, CsvFormat())
    assert source.read_bytes() == original
    expected = b'id,text\n' + (b'1,value\n' if when != 'parsed' else b'')
    if when == 'eof':
        expected += b'2,tail\n'
    assert output.read_bytes() == expected

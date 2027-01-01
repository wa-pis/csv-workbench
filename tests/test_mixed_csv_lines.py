"""Mixed record endings use a strict, scoped fallback, including late records."""

from concurrent.futures import CancelledError
from functools import partial

import duckdb
import pytest

from csv_workbench import core, csv_cache, csv_lines
from csv_workbench.core import Cancellation, CsvFormat, Selection
from csv_workbench.sql_results import prepare_sql_result


def mixed_file(path):
    path.write_bytes(b'"0001",,"","first\rinside\nnext\r\nlast"\r'
                     b'"0002","",,"tail"\r\n"0003","plain","","last"\n')
    return [('0001', None, '', 'first\rinside\nnext\r\nlast'),
            ('0002', '', None, 'tail'), ('0003', 'plain', '', 'last')]


def test_uniform_utf8_stays_on_direct_path(tmp_path, monkeypatch):
    path = tmp_path / 'normal.csv'
    path.write_bytes(b'id,text\r\n001,"first\r\nnext"\r\n002,last\r\n')

    def unexpected(*args):
        pytest.fail('normal UTF-8 input was scanned for normalization')

    monkeypatch.setattr(csv_lines, 'normalize_source', unexpected)
    assert core.read_page(path, 0) == (['id', 'text'], [('001', 'first\r\nnext'),
                                                         ('002', 'last')], False)


def record_error(size=2_400_006):
    return duckdb.InvalidInputException(
        f'CSV Error on Line: 1\nMaximum line size of 2000000 bytes exceeded. Actual Size:{size} bytes.')


@pytest.mark.parametrize('failure', ['native', 'native-unicode'])
@pytest.mark.parametrize('size,limit', [(2_400_006, 4_194_304),
                                      (csv_lines.MAX_RECORD_BUFFER - 1, csv_lines.MAX_RECORD_BUFFER)])
def test_oversized_record_retry_changes_only_scoped_buffer_options(tmp_path, failure, size, limit):
    path = tmp_path / 'source.csv'
    path.write_text('a\n1\n')
    calls = []

    @csv_lines.retry_csv_read
    def operation():
        with csv_lines.source_read(path, Cancellation(), CsvFormat()):
            calls.append(CsvFormat().source)
            if len(calls) == 1:
                error = record_error(size)
                if failure == 'native-unicode':
                    message = str(error).encode('utf-8') + b'\xff'
                    raise UnicodeDecodeError('utf-8', message, len(message) - 1, len(message), 'invalid')
                raise error
            return CsvFormat().source

    result = operation()
    assert len(calls) == 2 and 'buffer_size' not in calls[0]
    assert f'max_line_size = {limit}, buffer_size = {limit}' in result
    assert csv_lines._read.get() is None and 'buffer_size' not in CsvFormat().source


@pytest.mark.parametrize('change', ['cancel', 'source', 'limit'])
def test_oversized_retry_rechecks_cancellation_revision_and_hard_cap(tmp_path, change):
    path = tmp_path / 'source.csv'
    path.write_text('a\n1\n')
    cancel = Cancellation()
    calls = []

    @csv_lines.retry_csv_read
    def operation():
        with csv_lines.source_read(path, cancel, CsvFormat()):
            calls.append(True)
            if change == 'cancel':
                cancel.cancel()
            elif change == 'source':
                path.write_text('a\nchanged\n')
            raise record_error(csv_lines.MAX_RECORD_BUFFER if change == 'limit' else 2_400_006)

    expected = CancelledError if change == 'cancel' else ValueError
    with pytest.raises(expected) as info:
        operation()
    assert len(calls) == 1 and csv_lines._read.get() is None
    if change == 'source':
        assert 'source CSV changed' in str(info.value)
    elif change == 'limit':
        assert str(info.value) == 'CSV record read buffers are limited to 67,108,864 bytes (64 MiB).'


@pytest.mark.parametrize('error', [
    duckdb.InvalidInputException('Unrelated database error'),
    UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'invalid byte'),
])
def test_unrelated_native_or_decoding_errors_are_not_retried(error):
    calls = []

    @csv_lines.retry_csv_read
    def operation():
        calls.append(True)
        raise error

    with pytest.raises(type(error)) as info:
        operation()
    assert info.value is error and calls == [True] and csv_lines._read.get() is None


@pytest.mark.parametrize('ending', [b'\r', b'\r\n'])
def test_late_mixed_records_cover_schema_pages_count_sql_sort_and_unique(
    tmp_path, monkeypatch, ending,
):
    path = tmp_path / 'late.csv'
    prefix = b''.join(f'{index:05},plain\n'.encode() for index in range(450))
    path.write_bytes(prefix + b'00450,"late\rquoted\ntext\r\nlast"' + ending
                     + b'00451,""\n00452,' + ending)
    original = path.read_bytes()
    rows = [(f'{index:05}', 'plain') for index in range(450)] + [
        ('00450', 'late\rquoted\ntext\r\nlast'), ('00451', ''), ('00452', None),
    ]
    fmt = CsvFormat(header=False)
    # Metadata and staging see only a uniform prefix in their first complete block.
    monkeypatch.setattr(core, 'CSV_SCHEMA_BYTES', 64)
    monkeypatch.setattr(core, 'csv_blocks', partial(core.csv_blocks, block_bytes=128))

    assert core.read_columns(path, fmt=fmt) == ['column0', 'column1']
    assert core.read_page(path, 449, fmt=fmt, limit=10)[1] == rows[449:]
    assert core.count_rows(path, fmt=fmt) == len(rows)
    assert core.query_csv(path, "SELECT * FROM csv_data WHERE column0 >= '00449'", fmt=fmt)[1] == rows[449:]
    result = core.prepare_result(path, Selection(sort_column='column0', descending=True), fmt=fmt)
    with result.scratch:
        assert result.page(0)[1] == rows[::-1][:200]
    unique = core.prepare_result(path, Selection(), distinct='column1', fmt=fmt)
    with unique.scratch:
        assert dict(unique.page(0)[1]) == {'plain': 450, 'late\rquoted\ntext\r\nlast': 1,
                                          '': 1, None: 1}
    assert path.read_bytes() == original


@pytest.mark.parametrize('header', [False, True])
def test_single_column_fallback_preserves_null_and_empty(tmp_path, header):
    path = tmp_path / 'single.csv'
    path.write_bytes((b'value\n' if header else b'') + b'\r""\r\n"line\rnext\nlast"\n')
    fmt = CsvFormat(header=header)
    assert core.read_page(path, 0, fmt=fmt)[1] == [(None,), ('',), ('line\rnext\nlast',)]
    assert core.count_rows(path, fmt=fmt) == 3


@pytest.mark.parametrize('malformed', [
    b'1,a\r2,b,EXTRA\n3,c\r\n',
    b'1,a\r2,"unterminated\n3,c\r\n',
    b'1,a\r2,"quoted"trailing\n3,c\r\n',
])
def test_fallback_rejects_malformed_without_publishing_export(tmp_path, malformed):
    path, destination = tmp_path / 'bad.csv', tmp_path / 'export.csv'
    path.write_bytes(malformed)
    destination.write_bytes(b'previous export')
    with pytest.raises((ValueError, duckdb.InvalidInputException)):
        core.export_csv(path, destination, Selection(), fmt=CsvFormat(header=False))
    assert path.read_bytes() == malformed
    assert destination.read_bytes() == b'previous export'


@pytest.mark.parametrize('distinct', [None, 'text'], ids=['sort', 'unique'])
def test_late_malformed_polars_record_raises_a_handled_error(tmp_path, monkeypatch, distinct):
    path = tmp_path / 'late-malformed.csv'
    path.write_bytes(b'id,text\n' + b''.join(f'{index:05},plain\n'.encode() for index in range(450))
                     + b'00450,"quoted"trailing\r00451,last\n')
    original = path.read_bytes()
    monkeypatch.setattr(core, 'CSV_SCHEMA_BYTES', 64)
    monkeypatch.setattr(core, 'csv_blocks', partial(core.csv_blocks, block_bytes=128))
    assert core.read_columns(path) == ['id', 'text']
    with pytest.raises(ValueError, match='Invalid CSV:'):
        core.prepare_result(path, Selection(sort_column='id'), distinct=distinct)
    assert path.read_bytes() == original
    assert csv_lines._read.get() is None


def test_fallback_cancellation_cleans_resources_and_resets_context(tmp_path, monkeypatch):
    path = tmp_path / 'mixed.csv'
    mixed_file(path)
    temporary_directory = csv_cache.TemporaryDirectory
    monkeypatch.setattr(csv_cache, 'TemporaryDirectory',
                        lambda **kwargs: temporary_directory(dir=tmp_path, **kwargs))
    cancel = Cancellation()
    normalize = csv_lines.normalize_source

    def interrupted(*args, **kwargs):
        result = normalize(*args, **kwargs)
        cancel.cancel()
        return result

    monkeypatch.setattr(csv_lines, 'normalize_source', interrupted)
    with pytest.raises(CancelledError):
        core.read_page(path, 0, fmt=CsvFormat(header=False), cancel=cancel)
    assert set(tmp_path.iterdir()) == {path}
    assert csv_lines._read.get() is None


def test_sql_result_retains_original_source_after_fallback(tmp_path):
    path = tmp_path / 'mixed.csv'
    rows = mixed_file(path)
    result = prepare_sql_result(path, 'SELECT * FROM csv_data ORDER BY column0 DESC',
                                fmt=CsvFormat(header=False))
    try:
        assert result.source == path.resolve()
        assert result.source.exists()
        assert result.page(0)[1] == rows[::-1]
        assert csv_lines._read.get() is None
    finally:
        result.close()


def test_fallback_save_uses_original_revision_and_preserves_values(tmp_path):
    path = tmp_path / 'mixed.csv'
    rows = mixed_file(path)
    fmt = CsvFormat(header=False)
    revision = core.file_revision(path)
    destination, saved_revision = core.save_csv(path, path, {(1, 3): 'edited'}, revision, fmt=fmt)
    assert destination == path.resolve()
    assert saved_revision == core.file_revision(path) != revision
    assert core.read_page(path, 0, fmt=fmt)[1] == [rows[0], (*rows[1][:3], 'edited'), rows[2]]


@pytest.mark.parametrize('right_format', [CsvFormat(), CsvFormat(';', True, 'cp1251', "'")])
def test_comparison_retries_both_mixed_and_uniform_sources(tmp_path, right_format):
    from csv_workbench.compare import compare_csv

    left, right = tmp_path / 'left.csv', tmp_path / 'right.csv'
    left.write_bytes(b'id,text\n1,"mixed\rtext"\r2,normal\r\n')
    right.write_bytes('id,text\r\n1,changed\r\n2,normal\r\n'.replace(',', right_format.delimiter)
                      .encode(right_format.encoding or 'utf-8'))
    originals = left.read_bytes(), right.read_bytes()
    result, counts, (_, rows, more) = compare_csv(left, right, 'id', right_format=right_format)
    with result.scratch:
        assert counts == {'Changed': 1}
        assert rows == [('Changed', '1', 'mixed\rtext', 'changed')]
        assert not more
    assert (left.read_bytes(), right.read_bytes()) == originals


@pytest.mark.parametrize('block_bytes', [1, 7, 128])
def test_normalization_keeps_values_across_small_input_blocks(tmp_path, monkeypatch, block_bytes):
    path = tmp_path / 'mixed.csv'
    rows = mixed_file(path)
    monkeypatch.setattr(core, 'csv_blocks', partial(core.csv_blocks, block_bytes=block_bytes))
    assert core.read_page(path, 0, fmt=CsvFormat(header=False))[1] == rows


def test_wide_backend_uses_the_same_mixed_csv_values(tmp_path, monkeypatch):
    path = tmp_path / 'mixed.csv'
    rows = mixed_file(path)
    fmt = CsvFormat(header=False)
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 3)
    assert core.read_page(path, 0, fmt=fmt)[1] == rows
    assert core.count_rows(path, fmt=fmt) == len(rows)
    assert core.query_csv(path, 'SELECT * FROM csv_data ORDER BY column0 DESC', fmt=fmt)[1] == rows[::-1]
    result = core.prepare_editable_result(path, Selection(), {(1, 3): 'edited'},
                                          cancel=Cancellation(), fmt=fmt)
    with result.scratch:
        assert result.page(0)[1] == [(0, *rows[0]), (1, *rows[1][:3], 'edited'), (2, *rows[2])]


@pytest.mark.parametrize('when', ['normalize', 'read'])
def test_fallback_rejects_original_source_changes(tmp_path, monkeypatch, when):
    path = tmp_path / 'mixed.csv'
    mixed_file(path)
    if when == 'normalize':
        normalize = csv_lines.normalize_source

        def changed(*args):
            mixed = normalize(*args)
            path.write_bytes(b'new,source\n')
            return mixed

        monkeypatch.setattr(csv_lines, 'normalize_source', changed)
    else:
        columns = core.source_columns

        def changed(source, *args):
            result = columns(source, *args)
            if source != path.resolve():
                path.write_bytes(b'new,source\n')
            return result

        monkeypatch.setattr(core, 'source_columns', changed)
    with pytest.raises(ValueError, match='source CSV changed'):
        core.read_page(path, 0, fmt=CsvFormat(header=False))

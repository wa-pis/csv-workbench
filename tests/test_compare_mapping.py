"""Explicit saved-file mappings, component keys and complete immutable exports."""

import csv
import os
from concurrent.futures import CancelledError, ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import FrozenInstanceError
from pathlib import Path

import duckdb
import pytest

from csv_workbench import compare, core
from csv_workbench.compare import ColumnPair, ComparisonSpec, compare_csv, export_comparison
from csv_workbench.core import Cancellation, CsvFormat
from csv_workbench.wide import WideResult


@pytest.fixture(params=['narrow', 'wide'])
def backend(request, monkeypatch):
    if request.param == 'wide':
        monkeypatch.setattr(compare, 'WIDE_CSV_COLUMNS', 0)
    return request.param


def write(path, headers, rows, fmt=None):
    core.write_csv_records(headers, rows, path, fmt or CsvFormat(), Cancellation())
    return path


def spec():
    return ComparisonSpec((ColumnPair('region', 'area'), ColumnPair('id', 'identifier')),
                          (ColumnPair('value', 'amount'), ColumnPair('note', 'memo')),
                          ('ignored',), ('extra',))


def inputs(tmp_path):
    left = write(tmp_path / 'left.csv', ['id', 'region', 'value', 'note', 'ignored'], [
        ('01', 'a', '1', 'same', 'old'), ('2', 'a', None, '', 'ignored'),
        ('3', 'a', '', None, 'left'), ('1', 'b', 'gone', None, 'x'),
    ])
    right = write(tmp_path / 'right.csv', ['memo', 'area', 'amount', 'identifier', 'extra'], [
        ('same', 'a', '1', '01', 'new'), ('', 'a', '', '2', 'different ignored'),
        ('', 'a', None, '3', 'right'), (None, 'c', None, '1', 'new'),
    ])
    return left, right


def symlink(link, target):
    try:
        link.symlink_to(target)
    except NotImplementedError:
        pytest.skip('This filesystem does not support symbolic links.')
    except OSError as exc:
        if os.name == 'nt' and getattr(exc, 'winerror', None) == 1314:
            pytest.skip('Windows did not grant the symbolic-link privilege.')
        raise


def test_composite_different_names_ignored_fields_highlights_and_complete_order(tmp_path, backend):
    left, right = inputs(tmp_path)
    originals = left.read_bytes(), right.read_bytes()
    result, counts, page = compare_csv(left, right, spec=spec())
    root = Path(result.scratch.name)
    try:
        assert counts == result.counts == {'Changed': 2, 'Removed': 1, 'Added': 1}
        assert result.headers == page[0] == [
            'Status', 'Key: region', 'Key: id', 'Before: value', 'After: amount', 'Before: note', 'After: memo',
        ]
        assert page[1] == [
            ('Changed', 'a', '2', None, '', '', ''),
            ('Changed', 'a', '3', '', None, None, ''),
            ('Removed', 'b', '1', 'gone', None, None, None),
            ('Added', 'c', '1', None, None, None, None),
        ]
        assert [result.changed_columns(row) for row in page[1]] == [(3, 4), (3, 4, 5, 6), (3, 5), (4, 6)]
        assert result.total_rows == 4 and result.key_count == 2 and result.spec == spec()
        assert result.sources == (left.resolve(), right.resolve())
        assert result.revisions == (core.file_revision(left), core.file_revision(right))
        with closing(result.iter_rows()) as rows:
            assert list(rows) == [(i, i, row) for i, row in enumerate(page[1])]
        assert list(root.iterdir()) == [result.path]
        assert (left.read_bytes(), right.read_bytes()) == originals
    finally:
        result.close()
        result.close()
    assert not root.exists()
    with pytest.raises(ValueError, match='closed'):
        result.page(0)


@pytest.mark.parametrize('bad', [
    {'keys': ()}, {'keys': None}, {'keys': (('a', 'b'),)},
    {'keys': tuple(ColumnPair(str(i), str(i)) for i in range(17))},
    {'columns': (ColumnPair('a', 'other'),)}, {'columns': (ColumnPair('other', 'b'),)},
    {'ignored_left': ('a',)}, {'ignored_right': ('b',)}, {'ignored_left': ('x', 'x')},
    {'ignored_right': (None,)}, {'columns': None},
])
def test_invalid_or_reused_mapping_is_rejected(bad):
    values = {'keys': (ColumnPair('a', 'b'),), 'columns': ()}
    with pytest.raises(ValueError):
        ComparisonSpec(**(values | bad))


@pytest.mark.parametrize('names', [('', 'a'), ('a', ''), (None, 'a'), ('a', 1)])
def test_pair_names_are_valid_and_recipes_frozen(names):
    with pytest.raises(ValueError):
        ColumnPair(*names)
    value = ComparisonSpec([ColumnPair('left', 'right')], [])
    assert value.keys == (ColumnPair('left', 'right'),)
    with pytest.raises(FrozenInstanceError):
        value.keys = ()


@pytest.mark.parametrize('change', ['missing', 'unknown', 'key-and-spec'])
def test_every_field_must_have_one_explicit_assignment(tmp_path, backend, change):
    left, right = inputs(tmp_path)
    mapping = spec()
    if change == 'missing':
        mapping = ComparisonSpec(mapping.keys, mapping.columns, (), ('extra',))
    elif change == 'unknown':
        mapping = ComparisonSpec(mapping.keys, mapping.columns, ('does-not-exist',), ('extra',))
    with pytest.raises(ValueError):
        compare_csv(left, right, 'id' if change == 'key-and-spec' else None, spec=mapping)


@pytest.mark.parametrize('bad', [(None, 'id'), ('region', None), ('', 'id'), ('region', '')])
def test_any_null_or_empty_key_component_is_rejected(tmp_path, backend, bad):
    left = write(tmp_path / 'left.csv', ['region', 'id'], [bad])
    right = write(tmp_path / 'right.csv', ['r', 'i'], [('region', 'id')])
    mapping = ComparisonSpec((ColumnPair('region', 'r'), ColumnPair('id', 'i')), ())
    with pytest.raises(ValueError, match='Duplicate or empty'):
        compare_csv(left, right, spec=mapping)


def test_duplicates_are_whole_tuples_and_component_separator_collisions_are_impossible(tmp_path, backend):
    keys = [('a|b', 'c'), ('a', 'b|c'), ('a', 'c'), ('a|b', 'b|c'),
            ('é', 'x'), ('e\u0301', 'x'), ('😀', 'x'), ('Ё', 'x'), ('ё', 'x')]
    left = write(tmp_path / 'left.csv', ['a', 'b', 'value'], [(*key, 'before') for key in reversed(keys)])
    right = write(tmp_path / 'right.csv', ['b', 'a', 'value'], [(key[1], key[0], 'after') for key in keys])
    mapping = ComparisonSpec((ColumnPair('a', 'a'), ColumnPair('b', 'b')), (ColumnPair('value', 'value'),))
    result, counts, (_, rows, _) = compare_csv(left, right, spec=mapping)
    try:
        assert counts == {'Changed': len(keys)}
        assert [row[1:3] for row in rows] == sorted(keys)
    finally:
        result.close()
    with left.open('a', encoding='utf-8', newline='') as target:
        csv.writer(target).writerow((*keys[0], 'duplicate'))
    with pytest.raises(ValueError, match='Duplicate or empty'):
        compare_csv(left, right, spec=mapping)


def test_full_diff_export_includes_unloaded_rows_and_frozen_source_snapshot(tmp_path, backend):
    left = write(tmp_path / 'left.csv', ['id', 'value'], [(str(i).zfill(4), 'before') for i in range(405)])
    right = write(tmp_path / 'right.csv', ['key', 'amount'], [(str(i).zfill(4), 'after') for i in range(405)])
    mapping = ComparisonSpec((ColumnPair('id', 'key'),), (ColumnPair('value', 'amount'),))
    result, _, (_, first, more) = compare_csv(left, right, spec=mapping)
    try:
        assert len(first) == 200 and more and result.total_rows == 405
        assert result.page(400)[1] == [('Changed', f'{i:04}', 'before', 'after') for i in range(400, 405)]
        left.write_text('a\nchanged\n', encoding='utf-8')
        right.unlink()
        output = tmp_path / 'all.tsv'
        fmt = CsvFormat('\t', True, 'utf-16', "'")
        assert export_comparison(result, output, output_format=fmt) == 405
        assert core.read_page(output, 0, fmt=fmt, limit=500)[1] == [
            ('Changed', f'{i:04}', 'before', 'after') for i in range(405)
        ]
        no_header = tmp_path / 'all-no-header.csv'
        assert export_comparison(result, no_header, output_format=CsvFormat(header=False)) == 405
        assert core.count_rows(no_header, fmt=CsvFormat(header=False)) == 405
    finally:
        result.close()


@pytest.mark.parametrize('alias', ['left', 'right', 'symlink', 'hardlink', 'result', 'result-hardlink', 'new-scratch'])
def test_export_protects_sources_original_inodes_and_owned_storage(tmp_path, backend, alias):
    left, right = inputs(tmp_path)
    result, _, _ = compare_csv(left, right, spec=spec())
    try:
        if alias in ('left', 'right'):
            destination = left if alias == 'left' else right
        elif alias == 'symlink':
            destination = tmp_path / 'alias.csv'
            symlink(destination, left)
        elif alias in ('hardlink', 'result-hardlink'):
            destination = tmp_path / 'hard.csv'
            os.link(left if alias == 'hardlink' else result.path, destination)
        elif alias == 'result':
            destination = result.path
        else:
            destination = Path(result.scratch.name) / 'new.csv'
        with pytest.raises(ValueError, match='destination'):
            export_comparison(result, destination)
        assert not (Path(result.scratch.name) / 'new.csv').exists()
    finally:
        result.close()


def test_export_protects_replaced_source_current_inode_and_retargeted_requested_symlink(tmp_path, backend):
    left, right = inputs(tmp_path)
    requested = tmp_path / 'requested.csv'
    symlink(requested, left)
    result, _, _ = compare_csv(requested, right, spec=spec())
    try:
        replacement = tmp_path / 'replacement.csv'
        replacement.write_text('replacement\n', encoding='utf-8')
        replacement.replace(left)
        alias = tmp_path / 'current-hardlink.csv'
        os.link(left, alias)
        with pytest.raises(ValueError, match='source CSV'):
            export_comparison(result, alias)
        retarget = tmp_path / 'retarget.csv'
        retarget.write_text('retargeted\n', encoding='utf-8')
        requested.unlink()
        symlink(requested, retarget)
        with pytest.raises(ValueError, match='source CSV'):
            export_comparison(result, retarget)
        assert export_comparison(result, tmp_path / 'safe.csv') == 4
    finally:
        result.close()


def test_export_protects_hardlink_to_replaced_source_without_symlink_privilege(tmp_path, backend):
    left, right = inputs(tmp_path)
    result, _, _ = compare_csv(left, right, spec=spec())
    try:
        replacement = tmp_path / 'replacement.csv'
        replacement.write_text('replacement\n', encoding='utf-8')
        replacement.replace(left)
        alias = tmp_path / 'current-hardlink.csv'
        os.link(left, alias)
        with pytest.raises(ValueError, match='source CSV'):
            export_comparison(result, alias)
    finally:
        result.close()


def test_export_cancellation_and_encoding_error_leave_destination_atomic(tmp_path, backend, monkeypatch):
    left, right = inputs(tmp_path)
    result, _, _ = compare_csv(left, right, spec=spec())
    destination = tmp_path / 'existing.csv'
    destination.write_bytes(b'previous')
    token = Cancellation()
    original = result.iter_rows

    def cancelled(*args, **kwargs):
        with closing(original(*args, **kwargs)) as rows:
            for row in rows:
                yield row
                token.cancel()

    try:
        monkeypatch.setattr(result, 'iter_rows', cancelled)
        with ThreadPoolExecutor(max_workers=1) as pool:
            failed = pool.submit(export_comparison, result, destination, cancel=token)
            with pytest.raises(CancelledError):
                failed.result(timeout=10)
            assert destination.read_bytes() == b'previous'
            assert not list(tmp_path.glob('csv-comparison-export-*'))
            monkeypatch.setattr(result, 'iter_rows', original)
            assert export_comparison(result, destination) == 4
            assert isinstance(failed.exception(), CancelledError)
        def non_ascii(*args, **kwargs):
            yield 0, 0, ('Changed', 'Ω', 'x', 'é', 'Ω', 'Ω', 'Ω')
        monkeypatch.setattr(result, 'iter_rows', non_ascii)
        previous = destination.read_bytes()
        with pytest.raises(UnicodeEncodeError):
            export_comparison(result, destination, output_format=CsvFormat(encoding='cp1251'))
        assert destination.read_bytes() == previous
    finally:
        result.close()


def test_oom_exception_type_discards_partial_parquet_and_retries_streaming(tmp_path, monkeypatch):
    left, right = inputs(tmp_path)

    def exhausted(scratch, *args, **kwargs):
        (Path(scratch.name) / '0.parquet').write_bytes(b'partial')
        raise duckdb.OutOfMemoryException('native memory budget exhausted')

    monkeypatch.setattr(compare, 'compare_narrow_csv', exhausted)
    result, counts, page = compare_csv(left, right, spec=spec())
    try:
        assert isinstance(result, WideResult) and counts == {'Changed': 2, 'Added': 1, 'Removed': 1}
        assert len(page[1]) == 4 and list(Path(result.scratch.name).iterdir()) == [result.path]
    finally:
        result.close()


def test_unrelated_failure_does_not_retry_wide(tmp_path, monkeypatch):
    left, right = inputs(tmp_path)
    def failed(*args, **kwargs):
        raise OSError('disk unavailable')
    monkeypatch.setattr(compare, 'compare_narrow_csv', failed)
    monkeypatch.setattr(compare, 'compare_wide_csv', lambda *args, **kwargs: pytest.fail('wrong fallback'))
    with pytest.raises(OSError, match='disk unavailable'):
        compare_csv(left, right, spec=spec())


def test_source_change_after_first_page_is_rejected(tmp_path, backend, monkeypatch):
    left, right = inputs(tmp_path)
    cls = compare.WideComparisonResult if backend == 'wide' else compare.NarrowComparisonResult
    original = cls.page
    def changed(*args, **kwargs):
        page = original(*args, **kwargs)
        right.write_text('changed\n', encoding='utf-8')
        return page
    monkeypatch.setattr(cls, 'page', changed)
    with pytest.raises(ValueError, match='changed during'):
        compare_csv(left, right, spec=spec())


def test_thousands_of_differently_named_fields_preserve_mapping_and_ignored_columns(tmp_path):
    size = 2100
    left_headers = ['id', *(f'left{i}' for i in range(size)), 'ignored-left']
    right_headers = ['ignored-right', *(f'right{i}' for i in reversed(range(size))), 'key']
    left = write(tmp_path / 'left.csv', left_headers, [('1', *['same'] * size, 'ignored')])
    values = ['same'] * size
    values[-1] = 'changed'
    right = write(tmp_path / 'right.csv', right_headers, [('other ignored', *values[::-1], '1')])
    mapping = ComparisonSpec((ColumnPair('id', 'key'),),
                              tuple(ColumnPair(f'left{i}', f'right{i}') for i in range(size)),
                              ('ignored-left',), ('ignored-right',))
    result, counts, (_, rows, more) = compare_csv(left, right, spec=mapping)
    try:
        assert isinstance(result, WideResult) and counts == {'Changed': 1} and not more
        assert rows[0][-2:] == ('same', 'changed')
        assert result.changed_columns(rows[0]) == (4200, 4201)
        assert len(rows[0]) == len(result.headers) == 4202
    finally:
        result.close()


@pytest.mark.parametrize('phase', ['ingestion', 'merge'])
def test_actual_wide_preparation_cancel_retains_failed_future_through_cleanup_and_retry(
        tmp_path, monkeypatch, phase):
    left = write(tmp_path / 'left.csv', ['id', 'value'], [(f'{i:04}', 'before-Ω') for i in range(500)])
    right = write(tmp_path / 'right.csv', ['key', 'amount'], [(f'{i:04}', 'after-Ё') for i in range(500)])
    mapping = ComparisonSpec((ColumnPair('id', 'key'),), (ColumnPair('value', 'amount'),))
    originals = left.read_bytes(), right.read_bytes()
    token = Cancellation()
    directories, consumed = [], []
    temporary_directory = compare.TemporaryDirectory

    def temporary(*args, **kwargs):
        value = temporary_directory(*args, dir=tmp_path, **kwargs)
        directories.append(Path(value.name))
        return value

    name = 'iter_csv_rows' if phase == 'ingestion' else 'merge_wide_rows'
    original = getattr(compare, name)

    def observed(*args, **kwargs):
        with closing(original(*args, **kwargs)) as rows:
            for row in rows:
                yield row
                consumed.append(True)
                token.cancel()

    monkeypatch.setattr(compare, 'WIDE_CSV_COLUMNS', 0)
    monkeypatch.setattr(compare, 'TemporaryDirectory', temporary)
    monkeypatch.setattr(compare, name, observed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        failed = pool.submit(compare_csv, left, right, spec=mapping, cancel=token)
        with pytest.raises(CancelledError):
            failed.result(timeout=10)
        assert consumed and token.cancelled
        assert directories and all(not path.exists() for path in directories)
        assert (left.read_bytes(), right.read_bytes()) == originals
        monkeypatch.setattr(compare, name, original)
        result, counts, _ = compare_csv(left, right, spec=mapping)
        try:
            assert counts == {'Changed': 500}
            with closing(result.iter_rows()) as rows:
                assert [cells for _, _, cells in rows] == [
                    ('Changed', f'{i:04}', 'before-Ω', 'after-Ё') for i in range(500)
                ]
            assert isinstance(failed.exception(), CancelledError)
            assert (left.read_bytes(), right.read_bytes()) == originals
        finally:
            result.close()
        assert all(not path.exists() for path in directories)
        assert isinstance(failed.exception(), CancelledError)


def test_actual_native_oom_releases_narrow_connection_and_falls_back_atomically(tmp_path, monkeypatch):
    left = write(tmp_path / 'left.csv', ['id', 'value'], [(f'{i:04}', 'before') for i in range(500)])
    right = write(tmp_path / 'right.csv', ['key', 'amount'], [(f'{i:04}', 'after') for i in range(500)])
    mapping = ComparisonSpec((ColumnPair('id', 'key'),), (ColumnPair('value', 'amount'),))
    original = compare.compare_narrow_csv
    native_errors = []

    def constrained(*args, cancel, **kwargs):
        class Limited:
            def __getattr__(self, name):
                return getattr(cancel, name)

            @contextmanager
            def connection(self):
                with cancel.connection() as connection:
                    connection.execute("SET memory_limit='1MiB'")
                    yield connection

        try:
            return original(*args, cancel=Limited(), **kwargs)
        except duckdb.OutOfMemoryException as error:
            native_errors.append(error)
            raise

    monkeypatch.setattr(compare, 'compare_narrow_csv', constrained)
    result, counts, _ = compare_csv(left, right, spec=mapping)
    root = Path(result.scratch.name)
    try:
        assert len(native_errors) == 1 and 'Out of Memory' in str(native_errors[0])
        assert isinstance(result, WideResult) and counts == {'Changed': 500}
        with closing(result.iter_rows()) as rows:
            assert [cells for _, _, cells in rows] == [
                ('Changed', f'{i:04}', 'before', 'after') for i in range(500)
            ]
        assert list(root.iterdir()) == [result.path]
    finally:
        result.close()
    assert not root.exists() and isinstance(native_errors[0], duckdb.OutOfMemoryException)

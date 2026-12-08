from concurrent.futures import CancelledError, ThreadPoolExecutor
from threading import Barrier, Event

import pytest

from csv_workbench import core, csv_cache, csv_lines
from csv_workbench.core import Cancellation, CsvFormat, Selection
from csv_workbench.csv_cache import NormalizedSources

FMT = CsvFormat(header=False)


@pytest.fixture
def cache(monkeypatch, tmp_path):
    value = NormalizedSources()
    directory = tmp_path / 'copies'
    directory.mkdir()
    temporary = csv_cache.TemporaryDirectory
    monkeypatch.setattr(csv_cache, 'TemporaryDirectory',
                        lambda **kw: temporary(dir=directory, **kw))
    monkeypatch.setattr(csv_lines, 'normalized_sources', value)
    yield value
    value.clear()
    assert not list(directory.iterdir())


def source(tmp_path, name='mixed.csv'):
    path = tmp_path / name
    path.write_bytes(b'001,,""\r002,"","line\rinside\nnext"\r\n003,plain,last\n')
    return path.resolve()


def acquire(cache, path, cancel=None, fmt=FMT):
    return cache.lease(path, fmt, core.file_revision(path), cancel or Cancellation(), create=True)


def test_operations_reuse_one_validated_copy(cache, tmp_path, monkeypatch):
    path = source(tmp_path)
    original = path.read_bytes()
    normalize, calls = csv_lines.normalize_source, []

    def counted(*args):
        calls.append(args[0])
        return normalize(*args)

    monkeypatch.setattr(csv_lines, 'normalize_source', counted)
    expected = core.read_page(path, 0, fmt=FMT)
    assert expected[1][0] == ('001', None, '')
    assert core.count_rows(path, fmt=FMT) == 3
    assert core.query_csv(path, 'SELECT * FROM csv_data', fmt=FMT) == expected
    for distinct in (None, 'column1'):
        result = core.prepare_result(path, Selection(sort_column='column0'), distinct=distinct, fmt=FMT)
        try:
            assert len(result.page(0)[1]) == 3
        finally:
            result.scratch.cleanup()
    assert calls == [path]
    assert path.read_bytes() == original


def test_revision_change_rebuilds_and_removes_old_copy(cache, tmp_path):
    path = source(tmp_path)
    core.read_page(path, 0, fmt=FMT)
    with acquire(cache, path) as (old, _):
        pass
    path.write_bytes(path.read_bytes().replace(b'plain', b'changed'))
    assert core.read_page(path, 0, fmt=FMT)[1][-1] == ('003', 'changed', 'last')
    assert not old.exists()


def test_format_participates_in_cache_key(cache, tmp_path, monkeypatch):
    path = source(tmp_path)
    normalize, calls = csv_lines.normalize_source, []

    def counted(*args):
        calls.append(args[3])
        return normalize(*args)

    monkeypatch.setattr(csv_lines, 'normalize_source', counted)
    core.read_page(path, 0, fmt=FMT)
    other = CsvFormat(header=False, encoding='utf-8-sig')
    assert core.read_page(path, 0, fmt=other)[1][0] == ('001', None, '')
    assert calls == [FMT, other]


@pytest.mark.parametrize('ending', ['\r', '\r\n', '\n'])
@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('mixed_format', [CsvFormat(), CsvFormat(';', True, 'cp1251', "'")])
def test_warm_comparison_does_not_change_options_of_an_open_original_source(
    cache, tmp_path, ending, reverse, mixed_format,
):
    from csv_workbench.compare import compare_csv

    ordinary, mixed = tmp_path / 'ordinary.csv', tmp_path / 'mixed.csv'
    ordinary.write_bytes(ending.join(['id,text', '1,changed', '2,normal', '']).encode())
    mixed.write_bytes('id,text\n1,"mixed\rtext"\r2,normal\r\n'
                      .replace(',', mixed_format.delimiter).replace('"', mixed_format.quote)
                      .encode(mixed_format.encoding or 'utf-8'))
    core.read_page(mixed, 0, fmt=mixed_format)
    left, right = (mixed, ordinary) if reverse else (ordinary, mixed)
    left_fmt, right_fmt = (mixed_format, CsvFormat()) if reverse else (CsvFormat(), mixed_format)
    result, counts, (_, rows, more) = compare_csv(
        left, right, 'id', left_format=left_fmt, right_format=right_fmt,
    )
    try:
        assert counts == {'Changed': 1} and not more
        values = ('mixed\rtext', 'changed') if reverse else ('changed', 'mixed\rtext')
        assert rows == [('Changed', '1', *values)]
    finally:
        result.scratch.cleanup()


def test_lru_evicts_only_unused_copies(cache, tmp_path):
    cache.max_entries = 2
    paths = [source(tmp_path, f'{i}.csv') for i in range(3)]
    with acquire(cache, paths[0]) as (first, _):
        pass
    with acquire(cache, paths[1]) as (second, _):
        pass
    with acquire(cache, paths[0]):
        pass
    with acquire(cache, paths[2]):
        pass
    assert first.exists() and not second.exists()


@pytest.mark.parametrize('budget', [1, 0])
def test_oversized_copy_is_scoped_and_does_not_evict_useful_cache(cache, tmp_path, budget):
    path = source(tmp_path)
    with acquire(cache, path) as (retained, _):
        pass
    cache.max_bytes = budget
    with acquire(cache, source(tmp_path, 'other.csv')) as (temporary, _):
        assert temporary.exists() and retained.exists()
    assert not temporary.exists() and retained.exists()


def test_busy_copy_is_not_evicted_and_new_copy_is_scoped(cache, tmp_path):
    cache.max_entries = 1
    with acquire(cache, source(tmp_path)) as (busy, _):
        with acquire(cache, source(tmp_path, 'other.csv')) as (temporary, _):
            assert busy.exists() and temporary.exists()
        assert busy.exists() and not temporary.exists()
    assert busy.exists()


def test_clear_waits_for_last_reader(cache, tmp_path):
    path = source(tmp_path)
    with acquire(cache, path) as (copy, _), acquire(cache, path):
        cache.clear()
        assert copy.exists()
    assert not copy.exists()


def test_uniform_copy_is_not_retained(cache, tmp_path):
    path = tmp_path / 'uniform.csv'
    path.write_bytes(b'1,a\n2,b\n')
    with acquire(cache, path) as (copy, mixed):
        assert not mixed and copy.exists()
    assert not copy.exists()


def test_concurrent_build_is_shared_and_waiter_cancel_is_independent(cache, tmp_path, monkeypatch):
    path = source(tmp_path)
    started, release = Event(), Event()
    normalize, calls = csv_lines.normalize_source, []

    def blocked(*args):
        calls.append(args[0])
        started.set()
        assert release.wait(5)
        return normalize(*args)

    def read(cancel):
        with acquire(cache, path, cancel) as (copy, _):
            return copy.read_bytes()

    monkeypatch.setattr(csv_lines, 'normalize_source', blocked)
    waiter_cancel = Cancellation()
    with ThreadPoolExecutor(3) as pool:
        owner = pool.submit(read, Cancellation())
        assert started.wait(5)
        cancelled = pool.submit(read, waiter_cancel)
        waiter = pool.submit(read, Cancellation())
        try:
            waiter_cancel.cancel()
            with pytest.raises(CancelledError):
                cancelled.result(timeout=5)
            assert not owner.done()
        finally:
            release.set()
        assert waiter.result(timeout=5) == owner.result(timeout=5)
    assert calls == [path]


def test_failed_builder_unblocks_waiter_and_cleans_partial_file(cache, tmp_path, monkeypatch):
    path = source(tmp_path)
    started, release = Event(), Event()
    normalize, calls = csv_lines.normalize_source, []

    def first_fails(*args):
        calls.append(args[1])
        if len(calls) == 1:
            args[1].write_bytes(b'partial')
            started.set()
            assert release.wait(5)
            raise OSError('disk write failed')
        return normalize(*args)

    def read():
        with acquire(cache, path) as (copy, _):
            return copy.read_bytes()

    monkeypatch.setattr(csv_lines, 'normalize_source', first_fails)
    with ThreadPoolExecutor(2) as pool:
        owner = pool.submit(read)
        assert started.wait(5)
        waiter = pool.submit(read)
        release.set()
        with pytest.raises(OSError, match='disk write failed'):
            owner.result(timeout=5)
        assert waiter.result(timeout=5).startswith(b'001,,""\n')
    assert len(calls) == 2 and not calls[0].exists()


def test_different_sources_build_without_global_serialization(cache, tmp_path, monkeypatch):
    paths = [source(tmp_path, f'{i}.csv') for i in range(2)]
    barrier = Barrier(2)
    normalize = csv_lines.normalize_source

    def simultaneous(*args):
        barrier.wait(timeout=5)
        return normalize(*args)

    def read(path):
        with acquire(cache, path) as (copy, _):
            return copy.read_bytes()

    monkeypatch.setattr(csv_lines, 'normalize_source', simultaneous)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(read, paths))
        assert results[0] == results[1]


def test_clear_during_build_does_not_retain_late_result(cache, tmp_path, monkeypatch):
    path = source(tmp_path)
    normalize = csv_lines.normalize_source

    def clear_during_build(*args):
        cache.clear()
        return normalize(*args)

    monkeypatch.setattr(csv_lines, 'normalize_source', clear_during_build)
    with acquire(cache, path) as (copy, _):
        assert copy.exists()
    assert not copy.exists()


def test_temp_creation_failure_does_not_poison_next_build(cache, tmp_path, monkeypatch):
    path = source(tmp_path)
    temporary = csv_cache.TemporaryDirectory

    def fail(**kw):
        raise OSError('no temporary disk')

    with monkeypatch.context() as patch:
        patch.setattr(csv_cache, 'TemporaryDirectory', fail)
        with pytest.raises(OSError, match='no temporary disk'), acquire(cache, path):
            pass
    assert not cache.pending
    assert csv_cache.TemporaryDirectory is temporary
    with acquire(cache, path) as (copy, _):
        assert copy.exists()

"""Immutable saved-file comparisons with explicit, collision-free column mapping."""

import json
import sqlite3
from contextlib import ExitStack, closing
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from csv_workbench.core import (
    WIDE_CSV_COLUMNS,
    Cancellation,
    CsvFormat,
    DiskResult,
    csv_columns,
    csv_pattern,
    file_revision,
    iter_csv_rows,
    quote_identifier,
    retry_csv_read,
    utf8_source,
    write_csv_records,
)
from csv_workbench.wide import WideResult, _connection


@dataclass(frozen=True)
class ColumnPair:
    left: str
    right: str

    def __post_init__(self):
        if any(not isinstance(value, str) or not value for value in (self.left, self.right)):
            raise ValueError('Mapped column names must be nonempty text.')


@dataclass(frozen=True)
class ComparisonSpec:
    keys: tuple[ColumnPair, ...]
    columns: tuple[ColumnPair, ...]
    ignored_left: tuple[str, ...] = ()
    ignored_right: tuple[str, ...] = ()

    def __post_init__(self):
        for field in ('keys', 'columns', 'ignored_left', 'ignored_right'):
            values = getattr(self, field)
            if not isinstance(values, (tuple, list)):
                raise ValueError('Choose ordered key/value mappings and explicit ignored fields.')  # noqa: TRY004
            object.__setattr__(self, field, tuple(values))
        if not 1 <= len(self.keys) <= 16:
            raise ValueError('Choose between one and sixteen key pairs.')
        if any(not isinstance(pair, ColumnPair) for pair in (*self.keys, *self.columns)):
            raise ValueError('Choose valid before/after column pairs.')
        for side in ('left', 'right'):
            ignored = getattr(self, 'ignored_' + side)
            if any(not isinstance(value, str) or not value for value in ignored):
                raise ValueError('Ignored column names must be nonempty text.')
            fields = (*[getattr(pair, side) for pair in (*self.keys, *self.columns)], *ignored)
            if len(fields) != len(set(fields)):
                raise ValueError('Each source field may be mapped or ignored only once per side.')

    def validate(self, left, right):
        for side, headers in (('left', left), ('right', right)):
            fields = {getattr(pair, side) for pair in (*self.keys, *self.columns)}
            fields.update(getattr(self, 'ignored_' + side))
            if fields != set(headers):
                missing, unknown = set(headers) - fields, fields - set(headers)
                detail = (f' Unassigned: {sorted(missing)[:3]!r}.' if missing else '')
                detail += f' Unknown: {sorted(unknown)[:3]!r}.' if unknown else ''
                raise ValueError(f'Every {side} field must be mapped or explicitly ignored.' + detail)

    @property
    def headers(self):
        keys = ['Key'] if len(self.keys) == 1 else ['Key: ' + pair.left for pair in self.keys]
        return ['Status', *keys, *(label + ': ' + name for pair in self.columns
                                  for label, name in (('Before', pair.left), ('After', pair.right)))]


class _Comparison:
    def configure(self, spec, counts, paths, revisions, requested=None):
        self.spec, self.counts = spec, dict(counts)
        self.headers, self.key_count = spec.headers, len(spec.keys)
        self.total_rows = sum(counts.values())
        self.sources, self.revisions = tuple(paths), tuple(revisions)
        self.requested_sources = tuple(requested or paths)
        self.closed = False
        return self

    def close(self):
        if not self.closed:
            self.closed = True
            self.scratch.cleanup()

    def page(self, offset, *, cancel=None, limit=200):
        if self.closed:
            raise ValueError('This comparison result is closed.')
        if (offset is not None and (type(offset) is not int or offset < 0)
                or type(limit) is not int or limit < 0):
            raise ValueError('Page offset and limit must be nonnegative integers.')
        return super().page(offset, cancel=cancel, limit=limit)

    def changed_columns(self, row):
        if len(row) != len(self.headers) or row[0] not in ('Added', 'Removed', 'Changed'):
            raise ValueError('Use one complete comparison row.')
        offset = 1 + self.key_count
        indices = []
        for index in range(len(self.spec.columns)):
            before, after = offset + 2 * index, offset + 2 * index + 1
            if row[0] == 'Added':
                indices.append(after)
            elif row[0] == 'Removed':
                indices.append(before)
            elif row[before] != row[after]:
                indices.extend((before, after))
        return tuple(indices)

    def iter_rows(self, *, cancel=None):
        cancel = cancel or Cancellation()
        if self.closed:
            raise ValueError('This comparison result is closed.')
        if isinstance(self, WideResult):
            yield from WideResult.iter_rows(self, cancel=cancel)
        else:
            with cancel.connection() as connection:
                connection.execute('SELECT * FROM read_parquet(?)', [str(self.path)])
                position = 0
                while (row := connection.fetchone()) is not None:
                    cancel.check()
                    yield position, position, row
                    position += 1
        cancel.check()


class NarrowComparisonResult(_Comparison, DiskResult):
    pass


class WideComparisonResult(_Comparison, WideResult):
    pass


def stage_wide_csv(db, table, source, columns, key, values, *, cancel, fmt, name):
    indices = {column: index for index, column in enumerate(columns)}
    keys = (key,) if isinstance(key, str) else tuple(key)
    key_indices = [indices[column] for column in keys]
    projected = [indices[column] for column in values]
    names = ','.join(f'k{index}' for index in range(len(keys)))
    fields = ','.join(f'k{index} TEXT NOT NULL' for index in range(len(keys)))
    db.execute(f'CREATE TABLE {table}({fields},cells TEXT NOT NULL,PRIMARY KEY({names})) WITHOUT ROWID')
    placeholders = ','.join('?' for _ in range(len(keys) + 1))
    with closing(iter_csv_rows(source, columns, cancel, fmt)) as rows:
        for row in rows:
            cancel.check()
            value = tuple(row[index] for index in key_indices)
            display = value[0] if len(value) == 1 else value
            if any(component is None or component == '' for component in value):
                raise ValueError(f'Duplicate or empty key {display!r} in {name}.')
            cells = json.dumps([row[index] for index in projected], ensure_ascii=False, separators=(',', ':'))
            try:
                db.execute(f'INSERT INTO {table} VALUES ({placeholders})', (*value, cells))
            except sqlite3.IntegrityError as exc:
                raise ValueError(f'Duplicate or empty key {display!r} in {name}.') from exc
    cancel.check()


def merge_wide_rows(db, *, cancel, key_count=1):
    """Merge ordered component tuples while retaining one payload per source."""
    keys = ','.join(f'k{index}' for index in range(key_count))
    with closing(db.execute(f'SELECT {keys},cells FROM before ORDER BY {keys}')) as before, closing(
        db.execute(f'SELECT {keys},cells FROM after ORDER BY {keys}')
    ) as after:
        left, right = before.fetchone(), after.fetchone()
        while left is not None or right is not None:
            cancel.check()
            lk, rk = left[:-1] if left else None, right[:-1] if right else None
            if right is None or (left is not None and lk < rk):
                yield 'Removed', lk, left[-1], None
                left = before.fetchone()
            elif left is None or rk < lk:
                yield 'Added', rk, None, right[-1]
                right = after.fetchone()
            else:
                if left[-1] != right[-1]:
                    yield 'Changed', lk, left[-1], right[-1]
                left, right = before.fetchone(), after.fetchone()
    cancel.check()


def compare_wide_csv(scratch, sources, schemas, paths, formats, key, *, cancel):
    spec = key
    root = Path(scratch.name)
    stage, output = root / 'stage.sqlite', root / 'result.sqlite'
    counts = {}
    with _connection(stage, cancel) as db, db, _connection(output, cancel) as result, result:
        for table, side, source, columns, path, fmt in zip(
            ('before', 'after'), ('left', 'right'), sources, schemas, paths, formats, strict=True,
        ):
            stage_wide_csv(db, table, source, columns,
                           tuple(getattr(pair, side) for pair in spec.keys),
                           tuple(getattr(pair, side) for pair in spec.columns),
                           cancel=cancel, fmt=fmt, name=path.name)
        result.executescript(
            'CREATE TABLE rows(rid INTEGER PRIMARY KEY,cells TEXT NOT NULL);'
            'CREATE TABLE positions(pos INTEGER PRIMARY KEY,rid INTEGER NOT NULL);'
        )
        with closing(merge_wide_rows(db, cancel=cancel, key_count=len(spec.keys))) as differences:
            for rid, (status, keys, before, after) in enumerate(differences):
                cancel.check()
                left = json.loads(before) if before is not None else [None] * len(spec.columns)
                right = json.loads(after) if after is not None else [None] * len(spec.columns)
                cells = [status, *keys, *(value for pair in zip(left, right, strict=True) for value in pair)]
                result.execute('INSERT INTO rows VALUES (?,?)', (
                    rid, json.dumps(cells, ensure_ascii=False, separators=(',', ':')),
                ))
                result.execute('INSERT INTO positions VALUES (?,?)', (rid, rid))
                counts[status] = counts.get(status, 0) + 1
    cancel.check()
    stage.unlink()
    return WideComparisonResult(scratch, output, spec.headers, False, ''), counts


def compare_narrow_csv(scratch, sources, columns, formats, key, *, cancel, paths):
    spec = key
    root = Path(scratch.name)
    keys = [f'k{index}' for index in range(len(spec.keys))]
    with cancel.connection() as connection:
        for index, (side, source, fmt, path) in enumerate(zip(
            ('left', 'right'), sources, formats, paths, strict=True,
        )):
            projection = ','.join(f'{quote_identifier(getattr(pair, side))} AS {alias}'
                                  for pair, alias in zip((*spec.keys, *spec.columns),
                                                        (*keys, *(f'v{i}' for i in range(len(spec.columns)))),
                                                        strict=True))
            stage = root / f'{index}.parquet'
            connection.execute(f'COPY (SELECT {projection} FROM {fmt.source}) TO ? (FORMAT PARQUET)',
                               [str(stage), csv_pattern(source)])
            invalid = connection.execute(
                f"SELECT {','.join(keys)} FROM read_parquet(?) GROUP BY {','.join(keys)} HAVING "
                + ' OR '.join(f"{name} IS NULL OR {name}=''" for name in keys)
                + ' OR count(*)>1 LIMIT 1', [str(stage)],
            ).fetchone()
            if invalid is not None:
                display = invalid[0] if len(invalid) == 1 else invalid
                raise ValueError(f'Duplicate or empty key {display!r} in {path.name}.')
        differences = [f'l.v{i} IS DISTINCT FROM r.v{i}' for i in range(len(spec.columns))]
        projection = ["CASE WHEN l.k0 IS NULL THEN 'Added' WHEN r.k0 IS NULL THEN 'Removed' ELSE 'Changed' END AS Status"]
        projection.extend(f'coalesce(l.{name},r.{name}) AS {quote_identifier(label)}'
                          for name, label in zip(keys, spec.headers[1:1 + len(keys)], strict=True))
        for index, pair in enumerate(spec.columns):
            projection.extend(f'{alias}.v{index} AS {quote_identifier(label + ": " + name)}'
                              for alias, label, name in (('l', 'Before', pair.left), ('r', 'After', pair.right)))
        sql = (f'SELECT {",".join(projection)} FROM read_parquet(?) l FULL OUTER JOIN read_parquet(?) r ON '
               + ' AND '.join(f'l.{name}=r.{name}' for name in keys)
               + ' WHERE l.k0 IS NULL OR r.k0 IS NULL'
               + (' OR ' + ' OR '.join(differences) if differences else '')
               + ' ORDER BY ' + ','.join(str(index + 2) for index in range(len(keys))))
        output = root / 'result.parquet'
        connection.execute(f'COPY ({sql}) TO ? (FORMAT PARQUET)',
                           [str(output), str(root / '0.parquet'), str(root / '1.parquet')])
        counts = dict(connection.execute('SELECT Status,count(*) FROM read_parquet(?) GROUP BY Status',
                                         [str(output)]).fetchall())
    (root / '0.parquet').unlink()
    (root / '1.parquet').unlink()
    return NarrowComparisonResult(scratch, output), counts


@retry_csv_read
def compare_csv(left, right, key=None, *, spec=None, left_format=None, right_format=None, cancel=None):
    cancel = cancel or Cancellation()
    cancel.check()
    requested = (Path(left).absolute(), Path(right).absolute())
    paths = tuple(path.resolve(strict=True) for path in requested)
    formats = (left_format or CsvFormat(), right_format or CsvFormat())
    revisions = tuple(map(file_revision, paths))
    if spec is not None and (key is not None or not isinstance(spec, ComparisonSpec)):
        raise ValueError('Choose either a legacy key or an explicit comparison mapping.')
    scratch = TemporaryDirectory(prefix='csv-compare-')
    try:
        with ExitStack() as stack:
            sources = [stack.enter_context(utf8_source(path, cancel, fmt))
                       for path, fmt in zip(paths, formats, strict=True)]
            with cancel.connection() as connection:
                schemas = [csv_columns(connection, source, fmt, cancel=cancel)
                           for source, fmt in zip(sources, formats, strict=True)]
            if spec is None:
                for path, columns in zip(paths, schemas, strict=True):
                    if key not in columns:
                        raise ValueError(f'Key column {key!r} is missing in {path.name}.')
                if set(schemas[0]) != set(schemas[1]):
                    raise ValueError('CSV column names must match; column order may differ.')
                spec = ComparisonSpec((ColumnPair(key, key),),
                                      tuple(ColumnPair(name, name) for name in schemas[0] if name != key))
            spec.validate(*schemas)
            if max(len(spec.headers), *map(len, schemas)) > WIDE_CSV_COLUMNS:
                result, counts = compare_wide_csv(scratch, sources, schemas, paths, formats, spec, cancel=cancel)
            else:
                try:
                    result, counts = compare_narrow_csv(scratch, sources, schemas[0], formats, spec,
                                                         cancel=cancel, paths=paths)
                except duckdb.OutOfMemoryException:
                    cancel.check()
                    for partial in Path(scratch.name).iterdir():
                        partial.unlink()
                    result, counts = compare_wide_csv(scratch, sources, schemas, paths, formats, spec, cancel=cancel)
        cancel.check()
        if revisions != tuple(map(file_revision, paths)):
            raise ValueError('A source CSV changed during comparison. Try again.')
        result.configure(spec, counts, paths, revisions, requested)
        page = result.page(0, cancel=cancel)
        cancel.check()
        if revisions != tuple(map(file_revision, paths)):
            raise ValueError('A source CSV changed during comparison. Try again.')
        return result, counts, page
    except BaseException:
        scratch.cleanup()
        raise


def _export_destination(result, destination):
    path = Path(destination).absolute()
    resolved = path.resolve()
    if resolved.is_relative_to(Path(result.scratch.name).resolve()):
        raise ValueError('Choose a destination outside the comparison result storage.')
    protected = (*result.sources, *result.requested_sources)
    current_sources = set()
    for source in protected:
        try:
            current_sources.add(source.resolve())
        except (OSError, RuntimeError):
            current_sources.add(source)
    if resolved in current_sources:
        raise ValueError('Choose a destination other than either source CSV.')
    if path.exists():
        identity = file_revision(path)[:2]
        if identity in {revision[:2] for revision in result.revisions}:
            raise ValueError('Choose a destination other than either source CSV or its aliases.')
        for source in protected:
            try:
                same_source = path.samefile(source)
            except OSError:
                same_source = False
            if same_source:
                raise ValueError('Choose a destination other than either source CSV or its aliases.')
        if path.samefile(result.path):
            raise ValueError('Choose a destination other than comparison result storage.')
    return path


def export_comparison(result, destination, *, output_format=None, cancel=None):
    """Export every immutable diff row, even after either source has changed."""
    cancel = cancel or Cancellation()
    cancel.check()
    if not isinstance(result, _Comparison) or result.closed:
        raise ValueError('Use an open saved-file comparison result.')
    destination = _export_destination(result, destination)
    fmt = output_format or CsvFormat()
    with TemporaryDirectory(prefix='csv-comparison-export-', dir=destination.parent) as scratch:
        output = Path(scratch) / 'comparison.csv'
        with closing(result.iter_rows(cancel=cancel)) as rows:
            count = write_csv_records(result.headers, (cells for _, _, cells in rows), output, fmt, cancel)
        _export_destination(result, destination)
        cancel.publish(output, destination)
    return count

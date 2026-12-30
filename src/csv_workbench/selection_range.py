"""Stream a rectangular selection of the whole effective CSV view."""

from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from itertools import chain
from pathlib import Path
from tempfile import TemporaryDirectory

from csv_workbench.aggregate import aggregate_selection
from csv_workbench.core import (
    PAGE_SIZE,
    Cancellation,
    CsvFormat,
    effective_columns,
    file_revision,
    prepare_editable_result,
    quote_identifier,
    read_columns,
    write_csv_records,
)
from csv_workbench.edits import DiskBatch, DiskEdits
from csv_workbench.wide import WideResult, _connection

_DEFAULT_FORMAT = CsvFormat()


@dataclass(frozen=True)
class VirtualRange:
    top: int
    bottom: int
    columns: tuple[str, ...]

    def __post_init__(self):
        object.__setattr__(self, 'columns', tuple(self.columns))
        if type(self.top) is not int or type(self.bottom) is not int or not 0 <= self.top <= self.bottom:
            raise ValueError('Selection rows must be nonnegative inclusive view positions.')
        if (not self.columns or any(not isinstance(name, str) for name in self.columns)
                or len(set(self.columns)) != len(self.columns)):
            raise ValueError('Select at least one column, without duplicates.')


def _snapshot(edits, cancel):
    if isinstance(edits, DiskEdits):
        return edits.copy()
    return DiskEdits().updated(edits.items(), cancel=cancel)


def _visible_columns(columns, selection):
    if selection.visible_columns is not None:
        if not selection.visible_columns:
            raise ValueError('Select at least one visible column.')
        if missing := set(selection.visible_columns).difference(columns):
            raise ValueError(f'Unknown CSV column: {min(missing)}')
    return tuple(name for name in selection.ordered_columns(columns)
                 if selection.visible_columns is None or name in selection.visible_columns)


def _result_info(result, columns, visible, cancel):
    if isinstance(result, WideResult):
        if not result.identified or tuple(result.headers) != visible:
            raise ValueError('Use an identified result matching the current CSV view.')
        with _connection(result.path, cancel, readonly=True) as db:
            return db.execute('SELECT count(*) FROM positions').fetchone()[0]
    rowid = '__csv_source_row'
    while rowid.casefold() in {name.casefold() for name in columns}:
        rowid += '_'
    with cancel.connection() as connection:
        relation = connection.read_parquet(str(result.path), hive_partitioning=False)
        if relation.columns != [rowid, *visible]:
            raise ValueError('Use an identified result matching the current CSV view.')
        return relation.aggregate('count(*)').fetchone()[0]


@contextmanager
def _view(path, selection, edits, span, fmt, cancel, result):
    cancel.check()
    path = Path(path).resolve(strict=True)
    revision = file_revision(path)

    def check_source():
        cancel.check()
        if file_revision(path) != revision:
            raise ValueError('The source CSV changed. Reopen it before using the selection.')

    columns = effective_columns(read_columns(path, fmt=fmt, cancel=cancel), edits)
    visible = _visible_columns(columns, selection)
    requested = span.columns if span is not None else visible[:1]
    if missing := set(requested).difference(visible):
        raise ValueError(f'Column is not visible in the current CSV view: {min(missing)}')
    snapshot = _snapshot(edits, cancel)
    owned = result is None
    if owned:
        projected = replace(selection, visible_columns=requested, column_order=requested)
        result = prepare_editable_result(path, projected, snapshot, fmt=fmt, cancel=cancel)
        visible = requested
    try:
        count = _result_info(result, columns, visible, cancel)
        if span is not None and span.bottom >= count:
            raise ValueError('Selection extends beyond the current CSV view.')
        yield result, columns, visible, count, snapshot, check_source
        check_source()
    finally:
        if owned:
            result.scratch.cleanup()


def _selected_rows(result, visible, span, cancel):
    """Yield source identities and selected values; keep readers open only while consumed."""
    if isinstance(result, WideResult):
        indices = [visible.index(name) for name in span.columns]
        with closing(result.iter_rows(cancel=cancel, start=span.top)) as rows:
            for position, rowid, values in rows:
                cancel.check()
                if position > span.bottom:
                    break
                yield rowid, tuple(values[index] for index in indices)
    else:
        with cancel.connection() as connection:
            relation = connection.read_parquet(str(result.path), hive_partitioning=False)
            fields = [relation.columns[0], *span.columns]
            cursor = relation.project(', '.join(map(quote_identifier, fields))).limit(
                span.bottom - span.top + 1, span.top,
            )
            try:
                while batch := cursor.fetchmany(PAGE_SIZE):
                    cancel.check()
                    for rowid, *values in batch:
                        cancel.check()
                        yield rowid, tuple(values)
            finally:
                cursor.close()
    cancel.check()


def count_view(path, selection, edits, *, fmt=_DEFAULT_FORMAT, cancel=None, result=None):
    """Count the filtered, edited view, including inserted and deleted rows."""
    cancel = cancel or Cancellation()
    with _view(path, selection, edits, None, fmt, cancel, result) as view:
        return view[3]


def locate_row(path, selection, edits, row_id, *, fmt=_DEFAULT_FORMAT, cancel=None, result=None):
    """Find a stable source identity in the current effective order, without reading payloads."""
    if type(row_id) is not int or row_id < 0:
        raise ValueError('A source row identity must be a nonnegative integer.')
    cancel = cancel or Cancellation()
    with _view(path, selection, edits, None, fmt, cancel, result) as view:
        prepared = view[0]
        if isinstance(prepared, WideResult):
            with _connection(prepared.path, cancel, readonly=True) as db:
                row = db.execute('SELECT pos FROM positions WHERE rid=?', (row_id,)).fetchone()
                return row[0] if row is not None else None
        with cancel.connection() as connection:
            relation = connection.read_parquet(str(prepared.path), hive_partitioning=False)
            cursor = relation.project(quote_identifier(relation.columns[0]))
            try:
                position = 0
                while batch := cursor.fetchmany(PAGE_SIZE):
                    cancel.check()
                    for (identity,) in batch:
                        cancel.check()
                        if identity == row_id:
                            return position
                        position += 1
            finally:
                cursor.close()
    return None


def aggregate_range(path, selection, edits, span, *, fmt=_DEFAULT_FORMAT, cancel=None, result=None):
    cancel = cancel or Cancellation()
    with _view(path, selection, edits, span, fmt, cancel, result) as view:
        prepared, _, visible, _, _, _ = view
        with closing(_selected_rows(prepared, visible, span, cancel)) as rows:
            return aggregate_selection(
                (values for _, values in rows),
                [(0, 0, span.bottom - span.top, len(span.columns) - 1)], {}, cancel=cancel,
            )


def export_range(
    path, destination, selection, edits, span, *, fmt=_DEFAULT_FORMAT, output_format=_DEFAULT_FORMAT,
    document=None, cancel=None, result=None,
):
    cancel = cancel or Cancellation()
    cancel.check()
    source = Path(path).resolve(strict=True)
    document = Path(document or source).resolve(strict=True)
    revision = file_revision(document)
    destination = Path(destination).absolute()
    if any(destination.resolve() == original or (
        destination.exists() and destination.samefile(original)
    ) for original in (source, document)):
        raise ValueError('Choose a destination other than the source CSV.')
    with TemporaryDirectory(dir=destination.parent, prefix='csv-range-export-') as scratch:
        output = Path(scratch) / 'selection.csv'
        with _view(source, selection, edits, span, fmt, cancel, result) as view:
            prepared, _, visible, _, _, _ = view
            with closing(_selected_rows(prepared, visible, span, cancel)) as rows:
                count = write_csv_records(
                    span.columns, (values for _, values in rows), output, output_format, cancel,
                )
        if file_revision(document) != revision:
            raise ValueError('The source CSV changed. Reopen it before exporting the selection.')
        cancel.publish(output, destination)
    return count


def fill_range(path, selection, edits, span, value, *, fmt=_DEFAULT_FORMAT, cancel=None, result=None):
    if value is not None and not isinstance(value, str):
        raise ValueError('A CSV value must be text or NULL.')
    cancel = cancel or Cancellation()
    with _view(path, selection, edits, span, fmt, cancel, result) as view:
        prepared, columns, visible, _, before, check_source = view
        indices = [columns.index(name) for name in span.columns]
        cells = 0

        def changes():
            nonlocal cells
            with closing(_selected_rows(prepared, visible, span, cancel)) as rows:
                for rowid, values in rows:
                    for column, current in zip(indices, values, strict=True):
                        cancel.check()
                        if current != value:
                            cells += 1
                            yield (rowid, column), value
            check_source()

        with closing(changes()) as updates:
            first = next(updates, None)
            after = before if first is None else before.updated(chain((first,), updates), cancel=cancel)
        batch = DiskBatch(before, after, cells)
    return batch


def clear_range(path, selection, edits, span, *, fmt=_DEFAULT_FORMAT, cancel=None, result=None):
    return fill_range(path, selection, edits, span, None, fmt=fmt, cancel=cancel, result=result)

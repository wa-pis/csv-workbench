"""Read pages from a local CSV without modifying the source."""

import codecs
import csv
import io
import re
from concurrent.futures import CancelledError
from contextlib import closing, contextmanager
from dataclasses import dataclass, field, replace
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread

import duckdb

from csv_workbench.csv_lines import retry_csv_read, source_options, source_read
from csv_workbench.edits import DiskEdits
from csv_workbench.text_formats import formatted_chunks

# The streaming preview also accepts fields beyond the CSV module's default size limit.
csv.field_size_limit(2**31 - 1)

PAGE_SIZE = 200
WIDE_CSV_COLUMNS = 2048
CSV_SCHEMA_BYTES = 8 * 2**20
NEW_ROW = 1 << 62
DELETED_COLUMN = -1
CSV_ENCODINGS = {
    "Auto": None,
    "UTF-8": "utf-8-sig",
    "UTF-16 with BOM": "utf-16",
    "UTF-16 LE (no BOM)": "utf-16-le",
    "UTF-16 BE (no BOM)": "utf-16-be",
    "UTF-32 with BOM": "utf-32",
    "Windows-1251": "cp1251",
    "Windows-1252": "cp1252",
    "KOI8-R": "koi8-r",
    "CP866": "cp866",
}


@dataclass(frozen=True)
class CsvFormat:
    delimiter: str = ","
    header: bool = True
    encoding: str | None = None
    quote: str = '"'

    def __post_init__(self):
        if (
            not isinstance(self.delimiter, str)
            or len(self.delimiter) != 1
            or (self.delimiter != "\t" and not (" " <= self.delimiter <= "~"))
            or self.delimiter == '"'
        ):
            raise ValueError("Enter one ASCII delimiter character other than a double quote.")
        if not isinstance(self.header, bool):
            raise ValueError("Invalid CSV header setting.")  # noqa: TRY004

        if self.encoding not in CSV_ENCODINGS.values():
            raise ValueError("Unsupported CSV encoding.")
        if (
            not isinstance(self.quote, str)
            or len(self.quote) != 1
            or not (" " <= self.quote <= "~")
            or self.quote == self.delimiter
        ):
            raise ValueError("Enter one printable ASCII quote character distinct from the delimiter.")

    @property
    def source(self):
        delimiter = self.delimiter.replace("'", "''")
        quote = self.quote.replace("'", "''")
        return (
            f"read_csv(?, header = {str(self.header).lower()}, delim = '{delimiter}', "
            f"quote = '{quote}', escape = '{quote}', all_varchar = true, allow_quoted_nulls = false, "
            f"hive_partitioning = false{source_options(self)})"
        )


CSV_SOURCE = CsvFormat().source


def read_format_sample(path, encoding=None):
    if not path.is_file():
        raise ValueError(f"Not a regular file: {path}")
    with path.open(encoding=encoding or detect_encoding(path), newline="") as handle:
        sample = handle.read(128 * 1024 + 1)
    return sample[: 128 * 1024], len(sample) > 128 * 1024


def preview_nulls(row, raw, delimiter, quote):
    # Python 3.12's CSV reader collapses quoted and unquoted empty fields.
    separator, quoted = re.escape(delimiter), re.escape(quote)
    fields = re.finditer(
        rf'(?:\A|{separator})({quoted}(?:[^{quoted}]++|{quoted}{quoted})*+{quoted}|[^{separator}]*)(?={separator}|\Z)',
        raw,
    )
    for column, match in enumerate(fields):
        if match.start(1) == match.end(1):
            row[column] = None
    return row


def format_records(sample, delimiter, limit=11, *, quote='"', nullable=False, endings=None):
    text, truncated = sample
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, quotechar=quote, strict=True)
    rows = []
    lines = list(io.StringIO(text, newline="")) if nullable else []
    if endings is not None:
        endings.update("\r\n" if line.endswith("\r\n") else line[-1]
                       for line in lines if line.endswith(("\r", "\n")))
    previous_line = 0
    try:
        for row in reader:
            if nullable:
                raw = "".join(lines[previous_line:reader.line_num])
                raw = raw.rstrip("\r\n")
                previous_line = reader.line_num
                if row:
                    row = preview_nulls(row, raw, delimiter, quote)
            if row or nullable:
                rows.append(row)
            if len(rows) == limit:
                break
        else:
            if truncated and rows and not text.endswith(("\n", "\r")):
                rows.pop()
    except csv.Error:
        if not truncated or reader.line_num < len(text.splitlines()):
            raise
    return rows


def detect_delimiter(sample, fallback=",", *, quote='"'):
    best, score = (fallback if fallback != quote else ";"), 1
    for delimiter in dict.fromkeys((fallback, ",", ";", "\t")):
        if delimiter == quote:
            continue
        try:
            rows = format_records(sample, delimiter, quote=quote)
        except csv.Error:
            continue
        if rows and len(rows[0]) > score and all(len(row) == len(rows[0]) for row in rows):
            best, score = delimiter, len(rows[0])
    return best


def preview_format(sample, fmt):
    rows = format_records(sample, fmt.delimiter, limit=10 + fmt.header,
                          quote=fmt.quote, nullable=True)
    if not rows:
        return [], []
    width = max(map(len, rows))
    if width > 1:
        rows = [row for row in rows if row]
    else:
        rows = [row or [None] for row in rows]
    if fmt.header:
        return [value if value is not None else "" for value in rows[0]], rows[1:]
    width = max(map(len, rows))
    digits = len(str(width - 1))
    return [f"column{i:0{digits}d}" for i in range(width)], rows


@dataclass(frozen=True)
class Selection:
    filters: tuple[tuple[str, str], ...] = ()
    sort_column: str | None = None
    descending: bool = False
    visible_columns: tuple[str, ...] | None = None
    match_any: bool = False
    extra_sort: tuple[tuple[str, bool], ...] = ()
    column_order: tuple[str, ...] = ()
    exact_filters: tuple[tuple[str, str, str | None], ...] = ()

    # View metadata must not switch the CSV query or paging path.
    pinned_columns: tuple[str, ...] = field(default=(), compare=False)

    column_types: tuple[tuple[str, str, bool], ...] = field(default=(), compare=False)

    value_filters: tuple[tuple[str, tuple[str | None, ...]], ...] = ()

    sort_types: tuple[tuple[str, str], ...] = ()

    operator_filters: tuple[tuple[str, str, str, str | None, str | None], ...] = ()

    display_formats: tuple[tuple[str, str, int, bool, str, bool], ...] = field(
        default=(), compare=False,
    )

    chart_settings: tuple = field(default=(), compare=False)

    def __post_init__(self):
        from csv_workbench.chart_settings import parse_chart_settings
        from csv_workbench.display_formats import parse_display_formats
        from csv_workbench.filter_ops import parse_operator_filters
        from csv_workbench.sort_types import parse_sort_types
        from csv_workbench.validation import parse_rules

        object.__setattr__(self, "sort_types", parse_sort_types(self.sort_types))
        object.__setattr__(self, "operator_filters", parse_operator_filters(self.operator_filters))
        object.__setattr__(self, "display_formats", parse_display_formats(self.display_formats))
        object.__setattr__(self, "chart_settings", parse_chart_settings(self.chart_settings))
        parse_rules(self.column_types)
        if (
            not isinstance(self.value_filters, tuple)
            or any(
                not isinstance(group, tuple)
                or len(group) != 2
                or not isinstance(group[0], str)
                or not isinstance(group[1], tuple)
                or any(value is not None and not isinstance(value, str) for value in group[1])
                for group in self.value_filters
            )
            or len({column for column, _ in self.value_filters}) != len(self.value_filters)
            or any(len(set(values)) != len(values) for _, values in self.value_filters)
        ):
            raise ValueError("Invalid column value filters.")

    def validate_display_columns(self, columns):
        if missing := {name for name, *_ in self.display_formats}.difference(columns):
            raise ValueError(f"Unknown display column: {min(missing)}")

    def validate_chart_columns(self, columns):
        from csv_workbench.chart_settings import chart_columns

        if missing := chart_columns(self.chart_settings).difference(columns):
            raise ValueError(f"Unknown chart column: {min(missing)}")

    def ordered_columns(self, columns):
        if len(set(self.column_order)) != len(self.column_order):
            raise ValueError("Duplicate column in layout.")
        if missing := set(self.column_order).difference(columns):
            raise ValueError(f"Unknown CSV column: {min(missing)}")
        return list(dict.fromkeys((*self.column_order, *columns)))

    @property
    def sort_keys(self):
        return (
            ((self.sort_column, self.descending), *self.extra_sort)
            if self.sort_column is not None
            else ()
        )

    def cycle_sort(self, column, *, append=False):
        keys = dict(self.sort_keys)
        previous = keys.get(column)
        if not append:
            keys.clear()
        if previous is True:
            keys.pop(column, None)
        else:
            keys[column] = previous is False
        (first, descending), *extra = list(keys.items()) or [(None, False)]
        return replace(self, sort_column=first, descending=descending, extra_sort=tuple(extra))

    @property
    def conditions(self):
        return tuple((column, value) for column, value in self.filters if value)

    @property
    def filter_columns(self):
        return {column for column, _ in self.conditions} | {
            column for column, _, _ in self.exact_filters
        } | {column for column, _ in self.value_filters} | {
            column for column, _, _, _, _ in self.operator_filters
        }


class Cancellation:
    def __init__(self):
        self.lock = Lock()
        self.cancelled = False
        self.active = None
        self._connection_finished = Event()
        self._interrupter = None

    def cancel(self):
        with self.lock:
            self.cancelled = True
            if self.active is not None:
                self.active.interrupt()
                if self._interrupter is None:
                    self._interrupter = Thread(target=self._interrupt_cancelled, daemon=True)
                    self._interrupter.start()

    def _interrupt_cancelled(self):
        # DuckDB clears an idle interrupt when a query starts after the last Python check.
        while not self._connection_finished.wait(0.01):
            with self.lock:
                if self.active is None:
                    return
                self.active.interrupt()

    def check(self):
        if self.cancelled:
            raise CancelledError()

    @contextmanager
    def connection(self):
        self.check()
        with (
            TemporaryDirectory(prefix="csv-workbench-") as scratch,
            duckdb.connect(
                config={
                    "preserve_insertion_order": True,
                    "memory_limit": "512MiB",
                    "threads": 2,
                    "temp_directory": scratch,
                }
            ) as connection,
        ):
            with self.lock:
                self.check()
                self._connection_finished.clear()
                self.active = connection
            try:
                yield connection
                self.check()
            except duckdb.Error:
                self.check()
                raise
            finally:
                with self.lock:
                    self.active = None
                    self._connection_finished.set()
                    interrupter = self._interrupter
                if interrupter is not None:
                    interrupter.join()

    def publish(self, output: Path, destination: Path):
        with self.lock:
            self.check()
            output.replace(destination)


def detect_encoding(path: Path) -> str:
    with path.open("rb") as source:
        sample = source.read(128 * 1024)
        complete = not source.read(1)
    for bom, codec in (
        (codecs.BOM_UTF32_LE, "utf-32"),
        (codecs.BOM_UTF32_BE, "utf-32"),
        (codecs.BOM_UTF16_LE, "utf-16"),
        (codecs.BOM_UTF16_BE, "utf-16"),
        (codecs.BOM_UTF8, "utf-8-sig"),
    ):
        if sample.startswith(bom):
            return codec
    if b"\x00" in sample:
        raise ValueError("Unknown CSV encoding; save the file as UTF-8 or UTF-16 with BOM.")
    try:
        codecs.getincrementaldecoder("utf-8")().decode(sample, final=complete)
    except UnicodeDecodeError:
        from charset_normalizer import from_bytes

        match = from_bytes(sample, cp_isolation=["cp1251", "cp1252", "koi8_r", "cp866"]).best()
        if match is None:
            raise ValueError("Could not detect the CSV encoding; save the file as UTF-8.") from None
        return match.encoding
    return "utf-8"


@contextmanager
def utf8_source(path: Path, cancel: Cancellation, fmt=CsvFormat()):
    cancel.check()
    path = path.resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"Not a regular file: {path}")
    with source_read(path, cancel, fmt) as normalized:
        if normalized is not None:
            yield normalized
            return
        with decoded_source(path, cancel, fmt) as source:
            yield source


@contextmanager
def decoded_source(path, cancel, fmt):
    encoding = fmt.encoding or detect_encoding(path)
    if encoding in {"utf-8", "utf-8-sig"}:
        yield path
        return

    # shortcut: legacy encodings use a temporary copy; cache it if repeated scans become costly.
    with TemporaryDirectory(prefix="csv-encoding-") as scratch:
        converted = Path(scratch) / "source.csv"
        with (
            path.open(encoding=encoding, newline="") as source,
            converted.open("w", encoding="utf-8", newline="") as output,
        ):
            while chunk := source.read(1024 * 1024):
                cancel.check()
                output.write(chunk)
        cancel.check()
        yield converted


def csv_pattern(path: Path) -> str:
    path = path.resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"Not a regular file: {path}")

    # DuckDB treats path arguments as globs, including in bound parameters.
    return re.sub(r"[*?\[]", lambda match: f"[{match[0]}]", path.as_posix())


@retry_csv_read
def count_rows(path: Path, *, fmt=CsvFormat(), cancel: Cancellation | None = None) -> int:
    cancel = cancel or Cancellation()
    with utf8_source(path, cancel, fmt) as source:
        columns = source_columns(source, cancel, fmt)
        return count_source_rows(source, columns, cancel, fmt)


def count_source_rows(source, columns, cancel, fmt):
    if len(columns) > WIDE_CSV_COLUMNS:
        with closing(iter_csv_rows(source, columns, cancel, fmt)) as rows:
            count = sum(1 for _ in rows)
        cancel.check()
        return count
    with cancel.connection() as connection:
        return connection.execute(
            f"SELECT count(*) FROM {fmt.source}", [csv_pattern(source)]
        ).fetchone()[0]


def quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def filter_clause(selection, identifier):
    from csv_workbench.filter_ops import operator_sql

    predicates = [
        f"contains(lower({identifier(column)}), lower(?))" for column, _ in selection.conditions
    ]
    values = [value for _, value in selection.conditions]
    operators = {"equals": "IS NOT DISTINCT FROM", "not_equals": "IS DISTINCT FROM"}
    for column, operator, value in selection.exact_filters:
        if operator not in operators:
            raise ValueError(f"Unknown filter operation: {operator}")
        predicates.append(f"{identifier(column)} {operators[operator]} ?")
        values.append(value)
    for rule in selection.operator_filters:
        predicate, params = operator_sql(rule, identifier(rule[0]))
        predicates.append(predicate)
        values.extend(params)
    joiner = " OR " if selection.match_any else " AND "
    groups = [f"({joiner.join(predicates)})"] if predicates else []
    for column, alternatives in selection.value_filters:
        name = identifier(column)
        selected = [value for value in alternatives if value is not None]
        choices = []
        if selected:
            choices.append(f"{name} IN ({', '.join('?' for _ in selected)})")
            values.extend(selected)
        if None in alternatives:
            choices.append(f"{name} IS NULL")
        groups.append(f"({' OR '.join(choices)})" if choices else "FALSE")
    return (
        " WHERE " + " AND ".join(groups) if groups else "",
        values,
    )


def csv_columns(connection, source, fmt, *, cancel=None):
    cancel = cancel or Cancellation()
    cancel.check()

    def columns(path):
        # A parameterized relation may materialize the full CSV just to get its schema.
        cursor = connection.execute(f"SELECT * FROM {fmt.source} LIMIT 0", [csv_pattern(path)])
        cancel.check()
        return [column[0] for column in cursor.description]

    if source.stat().st_size <= CSV_SCHEMA_BYTES:
        return columns(source)
    # DuckDB's sniffer can retain thousands of very wide records even with sample_size=1.
    with TemporaryDirectory(prefix="csv-schema-") as scratch:
        sample = Path(scratch) / "sample.csv"
        with source.open("rb") as handle, closing(csv_blocks(
            handle, cancel, block_bytes=CSV_SCHEMA_BYTES,
            quote=fmt.quote.encode("ascii"), delimiter=fmt.delimiter.encode("ascii"),
        )) as blocks:
            block = next(blocks, b"")
            leading = b""
            while block and not block.removeprefix(codecs.BOM_UTF8).strip(b"\r\n"):
                if not leading:
                    end = block.find(b"\n")
                    if end < 0:
                        end = block.find(b"\r")
                    leading = block[:end + 1] if end >= 0 else block
                block = next(blocks, b"")
        cancel.check()
        sample.write_bytes(leading + block)
        return columns(sample)


def source_columns(source, cancel, fmt):
    with cancel.connection() as connection:
        return csv_columns(connection, source, fmt, cancel=cancel)


def effective_columns(columns, edits):
    """Resolve a document schema against its unchanged physical CSV baseline."""
    schema = getattr(edits, "schema", None)
    if schema is None:
        return list(columns)
    if tuple(columns) != tuple(schema.base_headers):
        raise ValueError("The source CSV schema changed. Reload it before applying column edits.")
    return list(schema.headers)


@retry_csv_read
def read_columns(path, *, cancel=None, fmt=CsvFormat()):
    cancel = cancel or Cancellation()
    with utf8_source(path, cancel, fmt) as source:
        return source_columns(source, cancel, fmt)


def selection_query(
    connection, path: Path, selection: Selection, fmt=CsvFormat(), *, columns=None
) -> tuple[str, list[str | None]]:
    pattern = csv_pattern(path)
    if columns is None:
        columns = csv_columns(connection, path, fmt) if selection != Selection() else []
    sql, values = selection_sql(columns, selection, source=fmt.source)
    return sql, [pattern, *values]


def sort_clause(selection, identifier, tie_breaker="row_number() OVER ()"):
    from csv_workbench.sort_types import sort_terms

    types = dict(selection.sort_types)
    for column in types:
        identifier(column)
    keys = [term for column, descending in selection.sort_keys
            for term in sort_terms(identifier(column), types.get(column, "text"), descending)]
    return " ORDER BY " + ", ".join([*keys, tie_breaker]) if keys else ""


def selection_sql(
    columns: list[str], selection: Selection, *, source=CSV_SOURCE, row_id=None
) -> tuple[str, list[str | None]]:
    projection, where, order = "*", "", ""
    values = []
    if selection != Selection():

        def identifier(name: str) -> str:
            if name not in columns:
                raise ValueError(f"Unknown CSV column: {name}")
            return quote_identifier(name)

        if selection.visible_columns is not None:
            if not selection.visible_columns:
                raise ValueError("Select at least one visible column.")
            for name in selection.visible_columns:
                identifier(name)
        if selection.visible_columns is not None or selection.column_order:
            projection = ", ".join(
                identifier(name) for name in selection.ordered_columns(columns)
                if selection.visible_columns is None or name in selection.visible_columns
            )
        where, values = filter_clause(selection, identifier)
        order = sort_clause(selection, identifier, row_id or "row_number() OVER ()")
    if row_id is not None:
        projection = f"{row_id}, {projection if projection != '*' else ', '.join(map(quote_identifier, columns))}"
    return f"SELECT {projection} FROM {source}{where}{order}", values


def editable_query(connection, source, selection, edits, fmt=CsvFormat(), *, cancel=None, ordered=True, columns=None):
    pattern = csv_pattern(source)
    if columns is None:
        columns = csv_columns(connection, source, fmt, cancel=cancel)
    physical_columns = columns
    columns = effective_columns(physical_columns, edits)
    schema = getattr(edits, "schema", None)
    name = "__csv_source_row"
    folded = {column.casefold() for column in columns}
    while name.casefold() in folded:
        name += "_"
    row_id = quote_identifier(name)
    edited_columns = edits.columns if isinstance(edits, DiskEdits) else {col for _, col in edits}
    source_fields, defaults, row_defaults = "*", [], []
    if schema is not None:
        fields = []
        for column in schema.columns:
            if column.source_index is None:
                value = "?::VARCHAR"
                defaults.append(column.default)
            else:
                value = quote_identifier(physical_columns[column.source_index])
            fields.append(f"{value} AS {quote_identifier(column.name)}")
        source_fields = ", ".join(fields)
    scan = f"(SELECT row_number() OVER () - 1 AS {row_id}, {source_fields} FROM {fmt.source})"
    if edits:
        if isinstance(edits, DiskEdits):
            edits.load(connection, cancel=cancel or Cancellation())
        else:
            connection.execute("CREATE TEMP TABLE cell_edits (rid BIGINT, col INTEGER, val VARCHAR)")
            connection.executemany(
                "INSERT INTO cell_edits VALUES (?, ?, ?)",
                [(row, col, value) for (row, col), value in edits.items()],
            )
        if isinstance(edits, DiskEdits):
            active = sorted(edited_columns - {DELETED_COLUMN})
            fields = [f"max(val) FILTER (WHERE col={index}) AS v{index}, bool_or(col={index}) AS h{index}"
                      for index in active]
            fields.append("bool_or(col=-1) AS deleted")
            connection.execute("CREATE TEMP TABLE wide_edits AS SELECT rid," + ",".join(fields)
                               + " FROM cell_edits GROUP BY rid")
            projection = ", ".join(
                f"CASE WHEN p.h{index} THEN p.v{index} ELSE s.{quoted} END AS {quoted}"
                if index in edited_columns else f"s.{quoted}"
                for index, quoted in enumerate(map(quote_identifier, columns))
            )
            patches = "wide_edits"
            deleted = "p.deleted"
        else:
            projection = ", ".join(
                f"CASE WHEN map_contains(p.cells, {index}) THEN map_extract_value(p.cells, {index}) ELSE s.{quoted} END AS {quoted}"
                if index in edited_columns else f"s.{quoted}"
                for index, quoted in enumerate(map(quote_identifier, columns))
            )
            patches = "(SELECT rid, map(list(col), list(val)) AS cells FROM cell_edits GROUP BY rid)"
            deleted = f"map_contains(p.cells, {DELETED_COLUMN})"
        if (edits.structural if isinstance(edits, DiskEdits) else any(row >= NEW_ROW for row, _ in edits)):
            fields = []
            for index, col in enumerate(columns):
                value = "NULL::VARCHAR"
                if schema is not None and schema.columns[index].source_index is None:
                    value = "?::VARCHAR"
                    row_defaults.append(schema.columns[index].default)
                fields.append(f"{value} AS {quote_identifier(col)}")
            blanks = ", ".join(fields)
            scan = f"({scan} UNION ALL SELECT rid, {blanks} FROM {patches} WHERE rid >= {NEW_ROW})"
        scan = (
            f"(SELECT s.{row_id}, {projection} FROM {scan} s LEFT JOIN "
            f"{patches} p ON s.{row_id} = p.rid "
            f"WHERE NOT coalesce({deleted}, false))"
        )
    sql, values = selection_sql(columns, selection, source=scan, row_id=row_id)
    if ordered and edits and selection.sort_column is None:
        sql += f" ORDER BY {row_id}"
    return sql, [*defaults, pattern, *row_defaults, *values]


@retry_csv_read
def read_editable_page(path, offset, selection, edits, *, cancel, fmt=CsvFormat(), limit=PAGE_SIZE):
    with utf8_source(path, cancel, fmt) as source:
        columns = source_columns(source, cancel, fmt)
        if max(len(columns), len(effective_columns(columns, edits))) > WIDE_CSV_COLUMNS:
            from csv_workbench.wide import prepare_wide_result

            result = prepare_wide_result(
                source, columns, selection, edits, cancel=cancel, fmt=fmt, identified=True,
            )
            try:
                return result.page(offset, cancel=cancel, limit=limit)
            finally:
                result.scratch.cleanup()
        try:
            with cancel.connection() as connection:
                sql, params = editable_query(
                    connection, source, selection, edits, fmt, cancel=cancel, columns=columns,
                )
                return query_page(connection, sql, params, offset, limit)
        except duckdb.OutOfMemoryException:
            cancel.check()
            from csv_workbench.wide import prepare_wide_result

            result = prepare_wide_result(
                source, columns, selection, edits, cancel=cancel, fmt=fmt, identified=True,
            )
            try:
                return result.page(offset, cancel=cancel, limit=limit)
            finally:
                result.scratch.cleanup()


@retry_csv_read
def prepare_editable_result(
    path, selection, edits, *, cancel, distinct=None, singletons=False, fmt=CsvFormat()
):
    with utf8_source(path, cancel, fmt) as source:
        columns = source_columns(source, cancel, fmt)
        if max(len(columns), len(effective_columns(columns, edits))) > WIDE_CSV_COLUMNS:
            from csv_workbench.wide import prepare_wide_result

            return prepare_wide_result(
                source, columns, selection, edits, cancel=cancel, fmt=fmt,
                identified=True, distinct=distinct, singletons=singletons,
            )
        try:
            return prepare_narrow_editable_result(
                source, selection, edits, columns, cancel=cancel,
                distinct=distinct, singletons=singletons, fmt=fmt,
            )
        except duckdb.OutOfMemoryException:
            if distinct is not None:
                raise
            # Byte-wide columns can exhaust the budget even with a narrow schema.
            # The failed attempt has already released its connection and scratch.
            cancel.check()
            from csv_workbench.wide import prepare_wide_result

            return prepare_wide_result(
                source, columns, selection, edits, cancel=cancel, fmt=fmt,
                identified=True,
            )


def write_distinct_result(files, column, output, *, cancel, singletons=False):
    """Count narrow Parquet values in bounded hash partitions, then order on disk."""
    identifier = quote_identifier(column)
    having = " HAVING count(*) = 1" if singletons else ""
    with TemporaryDirectory(prefix="csv-distinct-", dir=output.parent) as scratch:
        scratch = Path(scratch)
        parts = []
        for bucket in range(8):
            cancel.check()
            part = scratch / f"group-{bucket}.parquet"
            sql = (
                f'SELECT {identifier} AS "Value", count(*) AS "Frequency" '
                f"FROM read_parquet(?) WHERE coalesce(hash({identifier}), 0) % 8 = ? "
                f"GROUP BY 1{having}"
            )
            with cancel.connection() as connection:
                connection.execute("SET memory_limit = '128MiB'")
                connection.execute("SET threads = 2")
                connection.execute(f"COPY ({sql}) TO ? (FORMAT PARQUET)",
                                   [str(part), files, bucket])
            parts.append(str(part))
        ordered = scratch / "ordered.parquet"
        with cancel.connection() as connection:
            connection.execute("SET memory_limit = '128MiB'")
            connection.execute("SET threads = 2")
            connection.execute(
                'COPY (SELECT * FROM read_parquet(?) ORDER BY "Value" NULLS LAST) '
                'TO ? (FORMAT PARQUET)', [str(ordered), parts],
            )
        cancel.publish(ordered, output)


def prepare_narrow_editable_result(
    source, selection, edits, columns, *, cancel, distinct, singletons, fmt,
):
    if distinct is not None:
        selection = replace(
            selection, visible_columns=(distinct,), sort_column=None, descending=False, extra_sort=(),
        )
    scratch = TemporaryDirectory(prefix="csv-result-")
    output = Path(scratch.name) / "result.parquet"
    values = Path(scratch.name) / "values.parquet" if distinct is not None else output
    try:
        with cancel.connection() as connection:
            sql, params = editable_query(
                connection, source, selection, edits, fmt, cancel=cancel, columns=columns,
                ordered=distinct is None,
            )
            if distinct is not None:
                sql = f"SELECT {quote_identifier(distinct)} FROM ({sql})"
            connection.execute(f"COPY ({sql}) TO ? (FORMAT PARQUET)", [str(values), *params])
        if distinct is not None:
            write_distinct_result([str(values)], distinct, output,
                                  cancel=cancel, singletons=singletons)
            values.unlink()
            cancel.check()
    except BaseException:
        scratch.cleanup()
        raise
    return DiskResult(scratch, output)


@retry_csv_read
def read_page(
    path: Path,
    offset: int | None,
    selection: Selection = Selection(),
    *,
    cancel: Cancellation | None = None,
    fmt=CsvFormat(),
    limit=PAGE_SIZE,
) -> tuple[list[str], list[tuple], bool]:
    cancel = cancel or Cancellation()
    with utf8_source(path, cancel, fmt) as source:
        columns = source_columns(source, cancel, fmt)
        if len(columns) <= WIDE_CSV_COLUMNS:
            with cancel.connection() as connection:
                sql, params = selection_query(connection, source, selection, fmt, columns=columns)
                cancel.check()
                return query_page(connection, sql, params, offset, limit)
        if selection != Selection():
            from csv_workbench.wide import prepare_wide_result

            result = prepare_wide_result(
                source, columns, selection, {}, cancel=cancel, fmt=fmt,
            )
            try:
                return result.page(offset, cancel=cancel, limit=limit)
            finally:
                result.scratch.cleanup()
        tail = offset is None
        if tail:
            count = count_source_rows(source, columns, cancel, fmt)
            limit = 2 * PAGE_SIZE
            offset = max(0, ((count - 1) // PAGE_SIZE - 1) * PAGE_SIZE)
        # Release the schema scanner's buffers before allocating the page.
        page = read_wide_page(source, offset, columns, limit, cancel, fmt)
        return (*page, offset) if tail else page


@retry_csv_read
def query_csv(path: Path, sql: str, *, fmt=CsvFormat(), cancel: Cancellation | None = None):
    cancel = cancel or Cancellation()
    with utf8_source(path, cancel, fmt) as source:
        columns = source_columns(source, cancel, fmt)
        if len(columns) > WIDE_CSV_COLUMNS:
            from csv_workbench.sql_source import query_wide_csv

            return query_wide_csv(source, columns, sql, cancel, fmt)
        with cancel.connection() as connection:
            connection.execute(
                f"CREATE TABLE csv_data AS SELECT * FROM {fmt.source}", [csv_pattern(source)]
            )
            cancel.check()
            connection.execute("SET enable_external_access = false")
            connection.execute("SET lock_configuration = true")
            statements = connection.extract_statements(sql)
            if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
                raise ValueError("Enter one SELECT statement.")
            cursor = connection.sql(statements[0].query).limit(PAGE_SIZE + 1)
            return page_result(cursor)


def write_csv_rows(cursor, output, fmt, cancel, *, skip=0):
    def records():
        while batch := cursor.fetchmany(1024):
            cancel.check()
            yield from (row[skip:] for row in batch)

    return write_csv_records(
        [column[0] for column in cursor.description[skip:]], records(), output, fmt, cancel,
    )


def write_csv_records(headers, rows, output, fmt, cancel):
    count = 0
    with output.open("w", encoding=fmt.encoding or "utf-8", newline="") as handle:
        writer = csv.writer(
            handle,
            delimiter=fmt.delimiter,
            quotechar=fmt.quote,
            quoting=csv.QUOTE_NOTNULL,
            lineterminator="\r\n",
        )
        if fmt.header:
            writer.writerow(headers)
        for row in rows:
            cancel.check()
            values = tuple(row)
            if values == (None,):
                handle.write("\r\n")
            else:
                writer.writerow(values)
            count += 1
        cancel.check()
    return count


def write_wide_view(source, columns, selection, edits, output, fmt, output_format, cancel):
    from csv_workbench.wide import effective_rows, prepare_wide_result

    if selection == Selection():
        with closing(effective_rows(source, columns, edits, cancel=cancel, fmt=fmt)) as rows:
            return write_csv_records(
                effective_columns(columns, edits), (row for _, row in rows),
                output, output_format, cancel,
            )
    result = prepare_wide_result(
        source, columns, selection, edits, cancel=cancel, fmt=fmt,
    )
    try:
        with closing(result.iter_rows(cancel=cancel)) as rows:
            return write_csv_records(
                result.headers, (row for _, _, row in rows), output, output_format, cancel,
            )
    finally:
        result.scratch.cleanup()


@retry_csv_read
def export_csv(
    path: Path,
    destination: Path,
    selection: Selection,
    *,
    fmt=CsvFormat(),
    output_format=CsvFormat(),
    cancel: Cancellation | None = None,
) -> int:
    cancel = cancel or Cancellation()
    cancel.check()
    source = path.resolve(strict=True)
    destination = destination.absolute()
    if destination.resolve() == source or (destination.exists() and destination.samefile(source)):
        raise ValueError("Choose a destination other than the source CSV.")
    revision = file_revision(source)

    with TemporaryDirectory(dir=destination.parent) as scratch:
        output = Path(scratch) / "export.csv"
        with utf8_source(source, cancel, fmt) as decoded:
            columns = source_columns(decoded, cancel, fmt)
            if len(columns) > WIDE_CSV_COLUMNS:
                count = write_wide_view(
                    decoded, columns, selection, {}, output, fmt, output_format, cancel,
                )
            else:
                with cancel.connection() as connection:
                    sql, params = selection_query(
                        connection, decoded, selection, fmt, columns=columns,
                    )
                    cancel.check()
                    if output_format == CsvFormat():
                        # Keep the native streaming writer for the default format.
                        count = connection.execute(
                            f"COPY ({sql}) TO ? (FORMAT CSV, HEADER true, COMPRESSION none)",
                            [str(output), *params],
                        ).fetchone()[0]
                    else:
                        count = write_csv_rows(
                            connection.execute(sql, params), output, output_format, cancel,
                        )
        if file_revision(source) != revision:
            raise ValueError("The source CSV changed. Reopen it before exporting.")
        cancel.publish(output, destination)
    return count


@retry_csv_read
def export_text(
    path, destination, selection, text_format, *, edits=None, document=None,
    revision=None, fmt=CsvFormat(), cancel=None,
):
    cancel = cancel or Cancellation()
    cancel.check()
    if text_format not in ("JSON", "Markdown"):
        raise ValueError("Choose JSON or Markdown.")
    source = path.resolve(strict=True)
    document = document or source
    revision = revision or file_revision(document)
    destination = destination.absolute()
    if destination.resolve() == document.resolve() or (
        destination.exists() and destination.samefile(document)
    ):
        raise ValueError("Choose a destination other than the source CSV.")

    def check_source():
        if file_revision(document) != revision:
            raise ValueError("The source CSV changed. Reopen it before exporting.")

    check_source()
    with TemporaryDirectory(dir=destination.parent) as scratch:
        output = Path(scratch) / "export"
        with utf8_source(source, cancel, fmt) as decoded:
            columns = source_columns(decoded, cancel, fmt)
            if max(len(columns), len(effective_columns(columns, edits))) > WIDE_CSV_COLUMNS:
                from csv_workbench.wide import prepare_wide_result

                result = prepare_wide_result(
                    decoded, columns, selection, edits or {}, cancel=cancel, fmt=fmt,
                )
                try:
                    with closing(result.iter_rows(cancel=cancel)) as rows:
                        count = write_text_records(
                            result.headers, (row for _, _, row in rows),
                            output, text_format, cancel,
                        )
                finally:
                    result.scratch.cleanup()
            else:
                with cancel.connection() as connection:
                    if edits or source != document.resolve():
                        sql, params = editable_query(
                            connection, decoded, selection, edits or {}, fmt,
                            cancel=cancel, columns=columns,
                        )
                        skip = 1
                    else:
                        sql, params = selection_query(
                            connection, decoded, selection, fmt, columns=columns,
                        )
                        skip = 0
                    cursor = connection.execute(sql, params)
                    headers = [column[0] for column in cursor.description[skip:]]

                    def rows():
                        while batch := cursor.fetchmany(1024):
                            cancel.check()
                            yield from (row[skip:] for row in batch)

                    count = write_text_records(headers, rows(), output, text_format, cancel)
        check_source()
        cancel.publish(output, destination)
    return count


def write_text_records(headers, rows, output, text_format, cancel):
    count = 0

    def counted():
        nonlocal count
        for row in rows:
            cancel.check()
            count += 1
            yield row

    with output.open("w", encoding="utf-8", newline="") as handle:
        for chunk in formatted_chunks(headers, counted(), text_format):
            cancel.check()
            handle.write(chunk)
    cancel.check()
    return count


def file_revision(path: Path) -> tuple[int, int, int, int, int]:
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@retry_csv_read
def export_edited_csv(
    path,
    destination,
    edits,
    revision,
    selection=Selection(),
    *,
    cancel=None,
    save=False,
    document=None,
    fmt=CsvFormat(),
    output_format=CsvFormat(),
):
    cancel = cancel or Cancellation()
    source = path.resolve(strict=True)
    destination = destination.absolute()
    document = document or source
    if save:
        destination = destination.resolve()
        selection = Selection()
    elif destination.resolve() == document.resolve() or (
        destination.exists() and destination.samefile(document)
    ):
        raise ValueError("Choose a destination other than the source CSV.")

    def check_source():
        if file_revision(document) != revision:
            raise ValueError("The source CSV changed. Reopen it before editing.")

    check_source()
    with TemporaryDirectory(dir=destination.parent) as scratch:
        output = Path(scratch) / "edited.csv"
        with utf8_source(source, cancel, fmt) as decoded:
            columns = source_columns(decoded, cancel, fmt)
            if (save and getattr(edits, "schema", None) is not None
                    or max(len(columns), len(effective_columns(columns, edits))) > WIDE_CSV_COLUMNS):
                # Schema Save has source order, not a result order. Stream the
                # physical baseline and sparse patches instead of collecting or
                # sorting the entire expanded payload inside DuckDB.
                count = write_wide_view(
                    decoded, columns, selection, edits,
                    output, fmt, fmt if save else output_format, cancel,
                )
            else:
                try:
                    with cancel.connection() as connection:
                        sql, params = editable_query(
                            connection, decoded, selection, edits, fmt,
                            cancel=cancel, columns=columns,
                        )
                        count = write_csv_rows(
                            connection.execute(sql, params), output,
                            fmt if save else output_format, cancel, skip=1,
                        )
                except duckdb.OutOfMemoryException:
                    cancel.check()
                    # Delete only this operation's unpublished partial output.
                    output.unlink(missing_ok=True)
                    count = write_wide_view(
                        decoded, columns, selection, edits,
                        output, fmt, fmt if save else output_format, cancel,
                    )
        if save and destination.exists():
            output.chmod(destination.stat().st_mode & 0o777)
        check_source()
        cancel.publish(output, destination)
    return count


def save_csv(path, destination, edits, revision, *, cancel=None, source=None, fmt=CsvFormat()):
    destination = destination.resolve()
    export_edited_csv(
        source or path,
        destination,
        edits,
        revision,
        cancel=cancel,
        save=True,
        document=path,
        fmt=fmt,
    )
    return destination, file_revision(destination)


class DiskResult:
    """A reusable query result; active readers keep its temporary directory alive."""

    def __init__(self, scratch: TemporaryDirectory, path: Path):
        self.scratch = scratch
        self.path = path

    def page(self, offset: int | None, *, cancel: Cancellation | None = None, limit=PAGE_SIZE):
        with (cancel or Cancellation()).connection() as connection:
            return query_page(
                connection, "SELECT * FROM read_parquet(?)", [str(self.path)], offset, limit
            )


def search_lower(value):
    # Match DuckDB's simple Unicode lowercase mapping, including Greek sigma.
    return value.lower() if value.isascii() else "".join(c.lower()[0] for c in value)


@retry_csv_read
def find_csv_cell(
    path, selection, edits, columns, needle, anchor, forward, *,
    cancel, fmt=CsvFormat(), result=None, search=None,
):
    """Return a zero-based (row, column) in the existing view, without storing matches."""
    from csv_workbench.search import SearchSpec, scope_indices
    from csv_workbench.wide import WideResult, prepare_wide_result

    if search is None and not needle:
        return None
    search = search or SearchSpec(needle)
    scope_indices(columns, search)

    if isinstance(result, WideResult):
        return find_cell_in_wide_result(result, columns, needle, anchor, forward, cancel, search=search)
    if result is not None:
        with cancel.connection() as connection:
            return find_cell_in_query(
                connection, "SELECT * FROM read_parquet(?)", [str(result.path)],
                columns, needle, anchor, forward, search=search, cancel=cancel,
            )
    with utf8_source(path, cancel, fmt) as source:
        source_headers = source_columns(source, cancel, fmt)
        if max(len(source_headers), len(effective_columns(source_headers, edits))) > WIDE_CSV_COLUMNS:
            prepared = prepare_wide_result(
                source, source_headers, selection, edits, cancel=cancel, fmt=fmt,
            )
            try:
                return find_cell_in_wide_result(
                    prepared, columns, needle, anchor, forward, cancel, search=search,
                )
            finally:
                prepared.scratch.cleanup()
        with cancel.connection() as connection:
            if edits or selection != Selection():
                sql, params = editable_query(
                    connection, source, selection, edits, fmt,
                    cancel=cancel, columns=source_headers,
                )
            else:
                sql, params = selection_query(
                    connection, source, selection, fmt, columns=source_headers,
                )
            cancel.check()
            return find_cell_in_query(connection, sql, params, columns, needle, anchor, forward,
                                      search=search, cancel=cancel)


def find_cell_in_wide_result(result, columns, needle, anchor, forward, cancel, *, search=None):
    from csv_workbench.search import SearchSpec, find_cells, scope_indices

    if (search is None and not needle) or not columns:
        return None
    search = search or SearchSpec(needle)
    indices = [result.headers.index(column) for column in columns]
    scope = scope_indices(columns, search)
    anchor_row, anchor_column = anchor
    order = scope if forward else scope[::-1]
    with closing(result.iter_rows(
        cancel=cancel, start=max(0, anchor_row) if forward else anchor_row,
        reverse=not forward,
    )) as rows:
        def cells():
            for position, _, values in rows:
                for column in order:
                    cancel.check()
                    if position != anchor_row or (
                        column > anchor_column if forward else column < anchor_column
                    ):
                        yield position, column, values[indices[column]]

        return find_cells(cells(), search, cancel=cancel)


def find_cell_in_query(connection, sql, params, columns, needle, anchor, forward, *,
                       search=None, cancel=None):
    from csv_workbench.search import SearchSpec, find_cells, scope_indices

    cancel = cancel or Cancellation()
    if search is None and not needle:
        return None
    search = search or SearchSpec(needle)
    scope = scope_indices(columns, search)
    aliases = [f"c{i}" for i in range(len(columns))]
    if not aliases:
        return None
    comparison, direction = (">", "ASC") if forward else ("<", "DESC")
    indices = scope if forward else scope[::-1]
    projected = ", ".join(map(quote_identifier, columns))
    description = connection.execute(f"SELECT {projected} FROM ({sql}) LIMIT 0", params).description
    all_text = all(str(field[1]) == "VARCHAR" for field in description)
    if search.regex or search.whole_word or not all_text:
        row, column = anchor
        where = f"rn {comparison}= ?"
        arguments = [*params, row]
        if not search.regex and all_text:
            expression = (lambda name: name) if search.match_case else (lambda name: f"lower({name})")
            where += " AND (" + " OR ".join(
                f"contains({expression(f'c{index}')}, {expression('?')})" for index in indices
            ) + ")"
            arguments.extend([search.text] * len(indices))
        cursor = connection.execute(
            f'WITH numbered(rn, {", ".join(aliases)}) AS ('
            f'SELECT row_number() OVER () - 1, {projected} FROM ({sql})) '
            f'SELECT * FROM numbered WHERE {where} ORDER BY rn {direction}',
            arguments,
        )

        def cells():
            while batch := cursor.fetchmany(1024):
                cancel.check()
                for position, *values in batch:
                    for index in indices:
                        if position != row or (index > column if forward else index < column):
                            yield position, index, values[index]

        with closing(cells()) as records:
            return find_cells(records, search, cancel=cancel)
    expression = (lambda name: name) if search.match_case else (lambda name: f"lower({name})")
    checks = ", ".join(
        f"(rn <> anchor_row OR {i} {comparison} anchor_col) "
        f"AND contains({expression(f'CAST(c{i} AS VARCHAR)')}, needle)"
        for i in indices
    )
    row, column = anchor
    found = connection.execute(
        f"""
        WITH numbered(rn, {", ".join(aliases)}) AS (
            SELECT row_number() OVER () - 1, {projected} FROM ({sql})
        ), options AS (
            SELECT {expression('?')} AS needle, ?::BIGINT AS anchor_row, ?::INTEGER AS anchor_col
        )
        SELECT rn, list_position([{checks}], true) AS pos
        FROM numbered, options
        WHERE rn {comparison}= anchor_row AND pos IS NOT NULL
        ORDER BY rn {direction}
        LIMIT 1
        """,
        [*params, search.text, row, column],
    ).fetchone()
    if found is None:
        return None
    row, pos = found
    return row, indices[pos - 1]


def query_page(connection, sql, params, offset, limit):
    tail = offset is None
    if tail:
        count = connection.execute(f"SELECT count(*) FROM ({sql})", params).fetchone()[0]
        # Include the preceding page so the user can scroll up even with a short final page.
        limit = 2 * PAGE_SIZE
        offset = max(0, ((count - 1) // PAGE_SIZE - 1) * PAGE_SIZE)
    cursor = connection.execute(sql + " LIMIT ? OFFSET ?", [*params, limit + 1, offset])
    page = page_result(cursor, limit)
    return (*page, offset) if tail else page


def page_result(cursor, limit=PAGE_SIZE):
    headers = [column[0] for column in cursor.description]
    rows = cursor.fetchall()
    return headers, rows[:limit], len(rows) > limit


CSV_BLOCK_BYTES = 8 * 2**20


def read_wide_page(path, offset, columns, limit, cancel, fmt):
    """Avoid DuckDB's full-width vectors when only a preview page is needed."""
    with closing(iter_csv_rows(path, columns, cancel, fmt)) as records:
        rows = list(islice(records, offset, offset + limit + 1))
    cancel.check()
    return columns, rows[:limit], len(rows) > limit


def iter_csv_rows(path, columns, cancel, fmt):
    """Yield canonical CSV values while retaining only the current input block."""
    header = fmt.header
    with path.open("rb") as source:
        for index, block in enumerate(csv_blocks(
            source, cancel, quote=fmt.quote.encode("ascii"),
            delimiter=fmt.delimiter.encode("ascii"),
        )):
            records = format_records(
                (block.decode("utf-8-sig" if index == 0 else "utf-8"), False),
                fmt.delimiter, limit=None, quote=fmt.quote, nullable=True,
            )
            cancel.check()
            for record in records:
                cancel.check()
                if not record:
                    if len(columns) != 1 or header:
                        continue
                    # A blank record in a unary document is one unquoted NULL,
                    # distinct from the explicitly quoted empty string. Preserve
                    # it after a header and in headerless data too.
                    record = [None]
                if len(record) != len(columns):
                    if header:
                        raise ValueError("Wide CSV preview does not support a nonempty preamble.")
                    raise ValueError("CSV row does not match the number of columns.")
                if header:
                    header = False
                    continue
                yield tuple(record)
    cancel.check()


def last_line_end(data, start=0, end=None):
    return max(data.rfind(b"\n", start, end), data.rfind(b"\r", start, end)) + 1


def custom_quote_boundary(data, opening, closing):
    end = pos = 0
    while match := opening.search(data, pos):
        end = max(end, last_line_end(data, pos, match.end() - 1))
        match = closing.match(data, match.end())
        if match is None:
            return end
        pos = match.end()
    return max(end, last_line_end(data, pos))


def csv_blocks(source, cancel, block_bytes=CSV_BLOCK_BYTES, *, quote=b'"', delimiter=b","):
    """Split on record boundaries, including CSV fields containing newlines."""
    opening = closing = None
    if quote != b'"':
        escaped = re.escape(quote)
        opening = re.compile(rb"(?:\A|[" + re.escape(delimiter) + rb"\r\n])" + escaped)
        closing = re.compile(rb"(?:[^" + escaped + rb"]++|" + escaped * 2 + rb")*+" + escaped)
    pending = b""
    while chunk := source.read(block_bytes):
        cancel.check()
        pending += chunk
        end = last_line_end(pending)
        if not end:
            continue
        if opening is not None:
            end = custom_quote_boundary(pending, opening, closing)
        elif pending.count(quote, 0, end) % 2:
            # An escaped quote contributes two quotes, so it cannot change parity.
            while end:
                previous = last_line_end(pending, 0, end - 1)
                if pending.count(quote, previous, end) % 2:
                    end = previous
                    break
                end = previous
        if end == len(pending) and pending.endswith(b"\r"):
            # Keep a CRLF pair together without waiting for another complete block.
            following = source.read(1)
            pending += following
            if following == b"\n":
                end += 1
        if end:
            yield pending[:end]
            pending = pending[end:]
    if pending:
        yield pending


def stage_selection(path, selection, distinct, directory, cancel, fmt=CsvFormat(), *, columns=None):
    """Stream just the required columns into Parquet batches."""
    import polars as pl

    visible = (distinct,) if distinct is not None else selection.visible_columns
    if visible is not None and not visible:
        raise ValueError("Select at least one visible column.")
    # Keep one canonical schema across the first and all subsequent CSV blocks.
    names = list(columns) if columns is not None else source_columns(path, cancel, fmt)
    if missing := {column for column, _ in selection.sort_types}.difference(names):
        raise ValueError(f"Unknown CSV column: {min(missing)}")
    sort = [column for column, _ in selection.sort_keys] if distinct is None else []
    files = []
    with path.open("rb") as source, cancel.connection() as connection:
        blocks = csv_blocks(
            source, cancel, quote=fmt.quote.encode("ascii"), delimiter=fmt.delimiter.encode("ascii")
        )
        first = next(blocks, None)
        if first is None:
            raise ValueError("CSV has no header.")
        first_frame = pl.read_csv(
            polars_csv_block(first, fmt),
            has_header=fmt.header,
            separator=fmt.delimiter,
            quote_char=fmt.quote,
            infer_schema=False,
            n_threads=2,
        )
        # Column names belong to the canonical CSV schema, not Polars' header
        # decoding/deduplication (which can retain doubled quotes in a header).
        first_frame.columns = names
        required = set(names if visible is None else visible)
        required.update(selection.filter_columns)
        required.update(sort)
        if missing := required.difference(names):
            raise ValueError(f"Unknown CSV column: {min(missing)}")
        ordered = selection.ordered_columns(names) if distinct is None else names
        output_columns = [name for name in ordered if visible is None or name in visible]
        staged_columns = [name for name in names if name in required]

        result_columns = list(dict.fromkeys(output_columns + sort))
        projection = ", ".join(map(quote_identifier, result_columns))
        where, values = filter_clause(selection, quote_identifier)
        raw = directory / "input-block.parquet"

        def write_batch(frame, index):
            cancel.check()
            if not frame.height:
                return
            file = directory / f"batch-{index:08}.parquet"
            if where:
                frame.select(staged_columns).write_parquet(raw)
                cancel.check()
                count = connection.execute(
                    f"COPY (SELECT {projection} FROM read_parquet(?){where}) TO ? (FORMAT PARQUET)",
                    [str(file), str(raw), *values],
                ).fetchone()[0]
                raw.unlink()
                if not count:
                    file.unlink()
                    return
            else:
                frame.select(result_columns).write_parquet(file)
            files.append(str(file))

        write_batch(first_frame, 0)
        for index, block in enumerate(blocks, 1):
            write_batch(
                pl.read_csv(
                    polars_csv_block(block, fmt),
                    has_header=False,
                    separator=fmt.delimiter,
                    quote_char=fmt.quote,
                    infer_schema=False,
                    n_threads=2,
                    new_columns=names,
                    raise_if_empty=False,
                ),
                index,
            )
    if not files:
        empty = directory / "empty.parquet"
        pl.DataFrame(schema={name: pl.String for name in result_columns}).write_parquet(empty)
        files.append(str(empty))
    return output_columns, files


def polars_csv_block(block, fmt):
    # Polars accepts LF/CRLF records, but a bare CR can silently join distinct rows.
    if b"\r" not in block.replace(b"\r\n", b""):
        return block
    output = io.StringIO(newline="")
    try:
        records = format_records((block.decode("utf-8-sig"), False), fmt.delimiter,
                                 limit=None, quote=fmt.quote, nullable=True)
    except csv.Error as malformed:
        raise ValueError(f"Invalid CSV: {malformed}") from malformed
    csv.writer(output, delimiter=fmt.delimiter, quotechar=fmt.quote,
               quoting=csv.QUOTE_NOTNULL, lineterminator="\n").writerows(records)
    return output.getvalue().encode("utf-8")


@retry_csv_read
def prepare_result(
    path: Path,
    selection: Selection,
    *,
    distinct: str | None = None,
    singletons: bool = False,
    cancel: Cancellation | None = None,
    fmt=CsvFormat(),
):
    cancel = cancel or Cancellation()
    with utf8_source(path, cancel, fmt) as source:
        columns = source_columns(source, cancel, fmt)
        if len(columns) > WIDE_CSV_COLUMNS:
            from csv_workbench.wide import prepare_wide_result

            return prepare_wide_result(
                source, columns, selection, {}, cancel=cancel, fmt=fmt,
                distinct=distinct, singletons=singletons,
            )
        if distinct is not None:
            return prepare_narrow_editable_result(
                source, selection, {}, columns, distinct=distinct, singletons=singletons,
                cancel=cancel, fmt=fmt,
            )
        return prepare_narrow_result(
            source, selection,
            cancel=cancel, fmt=fmt, columns=columns,
        )


def prepare_narrow_result(source, selection, *, cancel, fmt, columns=None):
    import polars as pl

    scratch = TemporaryDirectory(prefix="csv-result-")
    output = Path(scratch.name) / "result.parquet"
    try:
        with TemporaryDirectory(prefix="csv-stage-") as staging:
            columns, files = stage_selection(
                source, selection, None, Path(staging), cancel, fmt, columns=columns,
            )

            projection = ", ".join(map(quote_identifier, columns))
            order = sort_clause(selection, quote_identifier)
            sql = f"SELECT {projection} FROM read_parquet(?){order}"
            with cancel.connection() as connection:
                connection.execute(f"COPY ({sql}) TO ? (FORMAT PARQUET)", [str(output), files])
    except pl.exceptions.PolarsError as exc:
        scratch.cleanup()
        cancel.check()
        raise ValueError(str(exc)) from exc
    except BaseException:
        scratch.cleanup()
        raise
    return DiskResult(scratch, output)

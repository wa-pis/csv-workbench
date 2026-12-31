"""Bounded full-view chart preparation; source values remain untouched.

Counts are exact. Numeric aggregates deliberately use finite DOUBLE arithmetic,
with an explicit approximation label; the renderer never receives source rows.
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, replace
from glob import escape
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import polars as pl

from csv_workbench import core
from csv_workbench.chart_settings import ChartSettings, chart_settings
from csv_workbench.column_profile import _snapshot, profile_csv_column
from csv_workbench.core import Cancellation, CsvFormat, file_revision, quote_identifier
from csv_workbench.csv_lines import retry_csv_read
from csv_workbench.sort_types import sort_terms
from csv_workbench.validation import invalid_sql

MAX_POINTS = 1000
LABEL_CHARS = 256
BATCH_ROWS = 8192
BATCH_BYTES = 8 * 2**20


@dataclass(frozen=True)
class ChartPoint:
    label: str
    value: float | None
    value_text: str
    rows: int


@dataclass(frozen=True)
class ChartResult:
    settings: ChartSettings
    points: tuple[ChartPoint, ...]
    rows: int
    included: int
    nulls: int
    empty: int
    invalid: int
    y_nulls: int
    y_empty: int
    y_invalid: int
    groups: int
    omitted_groups: int
    omitted_rows: int
    exact: bool
    note: str


class ChartCardinalityError(ValueError):
    """The user must explicitly authorize top-group reduction."""


def _label(raw, length=None):
    length = len(raw) if length is None else length
    return raw[:LABEL_CHARS] + (f" … [{length:,} chars]" if length > LABEL_CHARS else "")


def _reason(name, kind):
    return (f"CASE WHEN {name} IS NULL THEN 1 WHEN {name} = '' THEN 2 "
            f"WHEN {invalid_sql(name, kind, True)} THEN 3 ELSE 0 END")


def _stage_wide(source, physical, selection, edits, settings, root, fmt, cancel):
    """Project before query vectors; bounded row/byte batches enter scratch."""
    from csv_workbench.wide import effective_rows, selection_matcher

    logical = core.effective_columns(physical, edits)
    matches = selection_matcher(logical, selection)
    xi = logical.index(settings.x)
    yi = logical.index(settings.y) if settings.y is not None else None
    pending, size, number = [], 0, 0

    def flush():
        nonlocal pending, size, number
        cancel.check()
        if pending:
            pl.DataFrame(pending, orient="row", schema={"chart_x": pl.String, "chart_y": pl.String}).write_parquet(
                root / f"values-{number:08}.parquet",
            )
            number += 1
            pending, size = [], 0
        cancel.check()

    with closing(effective_rows(source, physical, edits, cancel=cancel, fmt=fmt)) as rows:
        for _, row in rows:
            cancel.check()
            if not matches(row):
                continue
            x, y = row[xi], row[yi] if yi is not None else None
            length = sum(len(value.encode("utf-8")) if value is not None else 8 for value in (x, y))
            if pending and (len(pending) >= BATCH_ROWS or size + length > BATCH_BYTES):
                flush()
            pending.append((x, y))
            size += length
    flush()
    if not number:
        pl.DataFrame(schema={"chart_x": pl.String, "chart_y": pl.String}).write_parquet(root / "values-00000000.parquet")
    cancel.check()
    return escape(root.as_posix()) + "/values-*.parquet"


def _query(source, physical, selection, edits, settings, fmt, cancel, connection):
    fields = tuple(dict.fromkeys((settings.x, *((settings.y,) if settings.y is not None else ()))))
    projected = replace(selection, visible_columns=fields, column_order=(), pinned_columns=(),
                        sort_column=None, descending=False, extra_sort=())
    query, params = core.editable_query(connection, source, projected, edits, fmt,
                                        cancel=cancel, ordered=False, columns=physical)
    y = quote_identifier(settings.y) if settings.y is not None else "NULL::VARCHAR"
    return f"SELECT {quote_identifier(settings.x)} AS chart_x,{y} AS chart_y FROM ({query})", params


def _aggregate(connection, query, params, settings, cancel):
    cancel.check()
    yr = _reason("chart_y", "number") if settings.aggregate != "count" else "0"
    connection.execute(
        f"CREATE TEMP TABLE chart_values AS SELECT chart_x,chart_y,"
        f"{_reason('chart_x', settings.x_type)} AS xr,{yr} AS yr FROM ({query})", params,
    )
    cancel.check()
    rows, included, nulls, empty, invalid, yn, ye, yi = connection.execute(
        "SELECT count(*), count(*) FILTER (WHERE xr=0 AND yr=0),"
        "count(*) FILTER (WHERE xr=1), count(*) FILTER (WHERE xr=2), count(*) FILTER (WHERE xr=3),"
        "count(*) FILTER (WHERE xr=0 AND yr=1), count(*) FILTER (WHERE xr=0 AND yr=2),"
        "count(*) FILTER (WHERE xr=0 AND yr=3) FROM chart_values"
    ).fetchone()
    cancel.check()
    aggregate = ("count(*)" if settings.aggregate == "count" else
                 f"{ {'average': 'avg'}.get(settings.aggregate, settings.aggregate) }(try_cast(chart_y AS DOUBLE))")
    connection.execute(
        "CREATE TEMP TABLE chart_groups AS SELECT chart_x,count(*) AS n,"
        f"{aggregate} AS v FROM chart_values WHERE xr=0 AND yr=0 GROUP BY chart_x"
    )
    cancel.check()
    groups, nonfinite = connection.execute(
        "SELECT count(*),count(*) FILTER (WHERE v IS NULL OR NOT isfinite(v)) FROM chart_groups"
    ).fetchone()
    cancel.check()
    if nonfinite:
        raise ValueError("A numeric chart aggregate exceeds the finite DOUBLE range. "
                         "Filter the view or choose a different aggregate; no chart was published.")
    if groups > MAX_POINTS and settings.reduction == "error":
        raise ChartCardinalityError(
            f"The view has {groups:,} groups; charts allow at most {MAX_POINTS:,}. "
            "Choose fewer groups with a filter, a histogram, or explicitly enable Top groups."
        )
    group_query = "SELECT * FROM chart_groups"
    if groups > MAX_POINTS:
        group_query += f" ORDER BY n DESC, chart_x ASC LIMIT {MAX_POINTS}"
    order = ",".join([*sort_terms("chart_x", settings.x_type), "chart_x ASC"])
    values = connection.execute(
        f"SELECT substring(chart_x,1,{LABEL_CHARS}),length(chart_x),n,v "
        f"FROM ({group_query}) ORDER BY {order} LIMIT {MAX_POINTS}",
    ).fetchall()
    cancel.check()
    points = []
    for raw, length, count, value in values:
        cancel.check()
        text = str(value) if settings.aggregate == "count" else format(value, ".17g")
        points.append(ChartPoint(_label(raw, length), float(value), text, count))
    omitted = groups - len(points)
    omitted_rows = included - sum(point.rows for point in points)
    exact = settings.aggregate == "count"
    note = ("Exact full-view counts; chart coordinates are floating-point renderings." if exact else
            "Full-view numeric aggregates use approximate DOUBLE arithmetic; raw values are unchanged.")
    note += " Distinct raw X strings remain separate groups; X type controls validation and ordering."
    if omitted:
        note += (f" Explicit reduction: top {MAX_POINTS:,} groups by included-row frequency; "
                 f"{omitted:,} groups / {omitted_rows:,} included rows omitted.")
    return ChartResult(settings, tuple(points), rows, included, nulls, empty, invalid,
                       yn, ye, yi, groups, omitted, omitted_rows, exact, note)


def _histogram(path, selection, edits, settings, fmt, cancel, document):
    profile = profile_csv_column(path, selection, edits, settings.x, kind=settings.x_type,
                                 fmt=fmt, cancel=cancel, document=document)
    points = []
    for bin in profile.histogram:
        cancel.check()
        raw = bin.lower.text if bin.lower.text == bin.upper.text else f"{bin.lower.text} → {bin.upper.text}"
        label = _label(raw)
        # Profile previews themselves can already be shortened before this layer.
        if (bin.lower.truncated or bin.upper.truncated) and "chars]" not in label:
            label += " … [bounded interval preview]"
        points.append(ChartPoint(label, float(bin.count), str(bin.count), bin.count))
    return ChartResult(
        settings, tuple(points), profile.rows, profile.valid, profile.nulls, profile.empty,
        profile.nonempty_invalid, 0, 0, 0, len(points), 0, 0, True,
        "Exact full-view counts in at most 64 equal-frequency bins; duplicate typed values stay together. "
        "NULL, empty and invalid values are excluded. Bin labels are bounded raw-value previews; "
        "chart coordinates are floating-point renderings.",
    )


def chart_csv_view(path, selection, edits, settings, *, fmt=None, cancel=None, document=None):
    """Prepare a bounded immutable chart over all effective rows in the view.

    Ordering/visibility/display formats do not change aggregation. X NULL/empty/
    invalid counters are disjoint. Y counters apply only to valid X rows, so
    rows = included + all exclusion counters. Numeric aggregates are explicitly
    approximate; source data and edit/history state are never modified.
    """
    cancel = cancel or Cancellation()
    cancel.check()
    settings = chart_settings(settings)
    if settings is None:
        raise ValueError("Choose a chart X column.")
    fmt = fmt or CsvFormat()
    path = Path(path).resolve(strict=True)
    document = Path(document or path).resolve(strict=True)
    revisions = tuple((source, file_revision(source)) for source in dict.fromkeys((path, document)))

    def check_sources():
        cancel.check()
        if any(file_revision(source) != revision for source, revision in revisions):
            raise ValueError("The source CSV changed during chart calculation. Reload before calculating.")

    try:
        with _snapshot(edits, cancel) as snapshot:
            if settings.kind == "histogram":
                check_sources()
                result = _histogram(path, selection, snapshot, settings, fmt, cancel, document)
                check_sources()
                return result
            return _chart_csv_view(path, selection, snapshot, settings, fmt, cancel, check_sources)
    except pl.exceptions.PolarsError as error:
        cancel.check()
        raise ValueError(f"Cannot prepare chart data: {error}") from error


@retry_csv_read
def _chart_csv_view(path, selection, edits, settings, fmt, cancel, check_sources):
    check_sources()
    with TemporaryDirectory(prefix="csv-chart-") as scratch:
        root = Path(scratch)
        with core.utf8_source(path, cancel, fmt) as source:
            physical = core.source_columns(source, cancel, fmt)
            logical = core.effective_columns(physical, edits)
            missing = {settings.x, *((settings.y,) if settings.y is not None else ())}.difference(logical)
            if missing:
                raise ValueError(f"Unknown chart column: {min(missing)}")
            check_sources()
            wide = max(len(physical), len(logical)) > core.WIDE_CSV_COLUMNS
            if not wide:
                try:
                    with cancel.connection() as connection:
                        query, params = _query(source, physical, selection, edits, settings, fmt, cancel, connection)
                        result = _aggregate(connection, query, params, settings, cancel)
                except duckdb.OutOfMemoryException:
                    cancel.check()
                    wide = True
            if wide:
                pattern = _stage_wide(source, physical, selection, edits, settings, root, fmt, cancel)
                with cancel.connection() as connection:
                    result = _aggregate(connection, "SELECT * FROM read_parquet(?)", [pattern], settings, cancel)
            check_sources()
        check_sources()
    cancel.check()
    return result

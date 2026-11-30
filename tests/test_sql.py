from concurrent.futures import CancelledError
from contextlib import closing, contextmanager
from datetime import date
from decimal import Decimal
from threading import Timer

import duckdb
import pytest

from csv_workbench import core, sql_source
from csv_workbench.core import PAGE_SIZE, Cancellation, query_csv


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "source.csv"
    path.write_text(
        "id,label\n" + "".join(f"{i:04},Привет\n" for i in range(301)), encoding="utf-16"
    )
    return path


def test_sql_queries_entire_csv_and_limits_display(source):
    assert query_csv(source, "SELECT label, count(*) AS n FROM csv_data GROUP BY label") == (
        ["label", "n"],
        [("Привет", 301)],
        False,
    )
    headers, rows, more = query_csv(source, "SELECT id FROM csv_data ORDER BY id DESC;")
    assert headers == ["id"]
    assert rows == [(f"{i:04}",) for i in range(300, 300 - PAGE_SIZE, -1)]
    assert more


def test_sql_rejects_statements_with_side_effects(source):
    with pytest.raises(ValueError, match="one SELECT"):
        query_csv(source, "SELECT * FROM csv_data; DROP TABLE csv_data")


def test_sql_cannot_read_any_file_directly(source):
    with pytest.raises(duckdb.PermissionException):
        query_csv(source, f"SELECT * FROM read_csv('{source.as_posix()}')")


def test_cancelled_query_does_not_open_source(tmp_path):
    token = Cancellation()
    token.cancel()
    with pytest.raises(CancelledError):
        query_csv(tmp_path / "missing.csv", "SELECT * FROM csv_data", cancel=token)


def test_sql_chain_feeds_rows_from_one_step_into_the_next(source):
    assert query_csv(
        source,
        """
        WITH typed AS (
            SELECT CAST(id AS INTEGER) AS id, label FROM csv_data
        ), filtered AS (
            SELECT label FROM typed WHERE id >= 299
        )
        SELECT label, count(*) AS n FROM filtered GROUP BY label
        """,
    ) == (["label", "n"], [("Привет", 2)], False)


@pytest.fixture
def wide_source(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 3)
    path = tmp_path / "wide.csv"
    path.write_text(
        "id,label,missing,empty\n"
        + "".join(f'{index:04},ёж,,""\n' for index in range(205)),
        encoding="utf-8",
    )
    return path


def test_wide_sql_keeps_whole_source_types_cte_and_self_join(wide_source):
    original = wide_source.read_bytes()
    assert query_csv(
        wide_source,
        """WITH tail AS (SELECT * FROM csv_data WHERE CAST(id AS INTEGER) >= 203)
        SELECT a.label, count(*) AS n, sum(CAST(a.id AS INTEGER)) AS total,
               CAST('1.25' AS DECIMAL(4,2)) AS amount, DATE '2026-01-02' AS day
        FROM tail a JOIN csv_data b ON a.id = b.id GROUP BY a.label""",
    ) == (["label", "n", "total", "amount", "day"],
          [("ёж", 2, 407, Decimal("1.25"), date(2026, 1, 2))], False)
    headers, rows, more = query_csv(wide_source, "SELECT * FROM csv_data ORDER BY id DESC")
    assert headers == ["id", "label", "missing", "empty"]
    assert rows == [(f"{index:04}", "ёж", None, "") for index in range(204, 4, -1)]
    assert more
    assert wide_source.read_bytes() == original


def test_wide_sql_respects_format_nulls_empty_strings_and_no_header(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 3)
    path = tmp_path / "source.tsv"
    path.write_text("001|^ёж|строка^||^^\n002|^цитата^^^|x|y\n", encoding="cp1251")
    fmt = core.CsvFormat(delimiter="|", quote="^", header=False, encoding="cp1251")
    assert query_csv(path, "SELECT * FROM csv_data LIMIT 1", fmt=fmt) == (
        ["column0", "column1", "column2", "column3"],
        [("001", "ёж|строка", None, "")], False,
    )


@pytest.fixture(params=["narrow", "wide"])
def ordered_source(tmp_path, monkeypatch, request):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 3 if request.param == "wide" else 2048)
    path = tmp_path / "ordered.csv"
    rows = [
        (f"{index:04}", ("z", "Ёж", "ёж", None, "")[index % 5],
         str(index % 25 - 12), None, "")
        for index in range(405)
    ]
    core.write_csv_records(
        ["id", "bucket", "amount", "missing", "empty"], rows, path,
        core.CsvFormat(), Cancellation(),
    )
    return path, rows


@pytest.mark.parametrize(("clause", "first", "count", "more"), [
    ("", 404, PAGE_SIZE, True),
    ("LIMIT 200 OFFSET 201", 203, PAGE_SIZE, False),
    ("LIMIT 202 OFFSET 201", 203, PAGE_SIZE, True),
    ("LIMIT 7 OFFSET 399", 5, 6, False),
    ("LIMIT 0", 0, 0, False),
    ("OFFSET 201", 203, PAGE_SIZE, True),
])
def test_sql_preview_cap_applies_after_user_limit_and_offset(ordered_source, clause, first, count, more):
    path, _ = ordered_source
    assert query_csv(path, f"SELECT id FROM csv_data ORDER BY id DESC {clause}") == (
        ["id"], [(f"{index:04}",) for index in range(first, first - count, -1)], more,
    )


def test_sql_cte_keeps_nested_order_limit_and_offset(ordered_source):
    path, _ = ordered_source
    assert query_csv(path, """
        WITH tail AS (
            SELECT * FROM csv_data ORDER BY id DESC LIMIT 9 OFFSET 201
        )
        SELECT id FROM tail ORDER BY id ASC LIMIT 3 OFFSET 2
    """) == (["id"], [("0197",), ("0198",), ("0199",)], False)


def test_sql_multikey_sort_preserves_unicode_null_and_empty_values(ordered_source):
    path, source_rows = ordered_source
    assert query_csv(path, "SELECT DISTINCT bucket FROM csv_data ORDER BY bucket ASC NULLS LAST") == (
        ["bucket"], [("",), ("z",), ("Ёж",), ("ёж",), (None,)], False,
    )
    expected = sorted(source_rows, key=lambda row: (
        row[1] is None, row[1] or "", -int(row[2]), -int(row[0]),
    ))[203:403]
    assert query_csv(path, """
        SELECT * FROM csv_data
        ORDER BY bucket ASC NULLS LAST, CAST(amount AS INTEGER) DESC, id DESC
        LIMIT 201 OFFSET 203
    """) == (["id", "bucket", "amount", "missing", "empty"], expected, True)


def test_sql_sort_keeps_expression_alias_ordinal_and_result_types(ordered_source):
    path, source_rows = ordered_source
    expected = [
        (int(row[0]), Decimal(row[2]), date(2026, 11, 30), row[1], row[3], row[4],
         abs(int(row[0])) % 7, row[3] is None)
        for row in sorted(source_rows, key=lambda row: (
            int(row[2]), -(abs(int(row[0])) % 7), -int(row[0]),
        ))[7:207]
    ]
    headers, rows, more = query_csv(path, """
        SELECT CAST(id AS INTEGER) AS row_number, CAST(amount AS DECIMAL(6,2)) AS amount,
               DATE '2026-11-30' AS day, bucket, missing, empty,
               abs(CAST(id AS INTEGER)) % 7 AS magnitude, missing IS NULL AS absent
        FROM csv_data ORDER BY amount ASC, 7 DESC, 1 DESC LIMIT 203 OFFSET 7
    """)
    assert headers == ["row_number", "amount", "day", "bucket", "missing", "empty", "magnitude", "absent"]
    assert rows == expected and more
    assert type(rows[0][0]) is int
    assert type(rows[0][1]) is Decimal
    assert type(rows[0][2]) is date
    assert type(rows[0][7]) is bool


@pytest.mark.parametrize("sql", ["SELECT * FROM csv_data", "SELECT * FROM csv_data LIMIT 201"])
def test_real_4000_column_sql_preview_retains_fixed_memory_budget(tmp_path, monkeypatch, sql):
    path = tmp_path / "wide.csv"
    columns = [f"n{index}" for index in range(4000)]
    row = ["ёж"] * 3998 + [None, ""]
    core.write_csv_records(columns, (row for _ in range(205)), path, core.CsvFormat(), Cancellation())
    connect = core.duckdb.connect

    def checked_connect(*args, **kwargs):
        assert kwargs["config"]["memory_limit"] == "512MiB"
        return connect(*args, **kwargs)

    monkeypatch.setattr(core.duckdb, "connect", checked_connect)
    assert query_csv(path, sql) == (columns, [tuple(row)] * PAGE_SIZE, True)


def test_real_4000_column_sql_sort_reads_unloaded_rows_with_fixed_memory_budget(tmp_path, monkeypatch):
    path = tmp_path / "wide-sorted.csv"
    columns = [f"n{index}" for index in range(4000)]
    payload = ["x" * 100] * 3997 + [None, ""]
    core.write_csv_records(
        columns, ([f"{index:06}", *payload] for index in range(600)), path,
        core.CsvFormat(), Cancellation(),
    )
    connect = core.duckdb.connect

    def checked_connect(*args, **kwargs):
        assert kwargs["config"]["memory_limit"] == "512MiB"
        return connect(*args, **kwargs)

    monkeypatch.setattr(core.duckdb, "connect", checked_connect)
    assert query_csv(path, "SELECT * FROM csv_data ORDER BY n0 DESC") == (
        columns, [(f"{index:06}", *payload) for index in range(599, 399, -1)], True,
    )


def test_wide_sql_hydrates_only_selected_immutable_parts(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 3)
    source = tmp_path / "snapshot.csv"
    source.write_text("id,label,missing,empty\n" + "".join(
        f'{index:04},ёж,,""\n' for index in range(6000)
    ), encoding="utf-8")
    token, manifest, reads = Cancellation(), [], []
    load, hydrate, read = sql_source.load_csv_view, sql_source.read_selected_rows, sql_source.pl.read_parquet

    def staging(*args):
        slices = load(*args)
        manifest.extend(slices)
        return slices

    def selected(slices, wanted, cancel):
        assert token.active is None, "Release the engine before loading wide values."
        # An external edit must not mix the staged order with new source values.
        source.write_text("id,label,missing,empty\nchanged,new,,\"\"\n")
        return hydrate(slices, wanted, cancel)

    def observed_read(path, *args, **kwargs):
        reads.append(path)
        return read(path, *args, **kwargs)

    monkeypatch.setattr(sql_source, "load_csv_view", staging)
    monkeypatch.setattr(sql_source, "read_selected_rows", selected)
    monkeypatch.setattr(sql_source.pl, "read_parquet", observed_read)
    assert query_csv(source, "SELECT * FROM csv_data ORDER BY id DESC", cancel=token) == (
        ["id", "label", "missing", "empty"],
        [(f"{index:04}", "ёж", None, "") for index in range(5999, 5799, -1)], True,
    )
    assert len(manifest) == 6
    assert reads == [manifest[-1][0]]
    assert not any(path.exists() for path, _, _ in manifest)


@pytest.mark.parametrize("failure", ["cancel", "read-error"])
def test_wide_sql_hydration_failure_cleans_snapshot(wide_source, monkeypatch, failure):
    original = wide_source.read_bytes()
    token = Cancellation()
    scratch = sql_source.TemporaryDirectory()
    path = core.Path(scratch.name)
    monkeypatch.setattr(sql_source, "TemporaryDirectory", lambda **_: scratch)
    read = sql_source.pl.read_parquet

    def failing_read(*args, **kwargs):
        assert token.active is None
        if failure == "read-error":
            raise OSError("Cannot read snapshot")
        frame = read(*args, **kwargs)
        token.cancel()
        return frame

    monkeypatch.setattr(sql_source.pl, "read_parquet", failing_read)
    with pytest.raises(CancelledError if failure == "cancel" else OSError):
        query_csv(wide_source, "SELECT * FROM csv_data ORDER BY id DESC", cancel=token)
    assert token.active is None
    assert not path.exists()
    assert wide_source.read_bytes() == original


@pytest.mark.parametrize("sql", ["DROP TABLE csv_data", "SELECT 1; SELECT 2"])
def test_wide_sql_rejects_side_effects_before_staging(wide_source, monkeypatch, sql):
    def unexpected(*_):
        pytest.fail("Invalid SQL must not stage a CSV.")

    monkeypatch.setattr(sql_source, "load_csv_view", unexpected)
    with pytest.raises(ValueError, match="one SELECT"):
        query_csv(wide_source, sql)


@pytest.mark.parametrize("external", ["source", "other", "glob"])
def test_wide_sql_disables_external_access_and_cleans_error_scratch(
    wide_source, tmp_path, monkeypatch, external,
):
    scratch = sql_source.TemporaryDirectory()
    path = core.Path(scratch.name)
    monkeypatch.setattr(sql_source, "TemporaryDirectory", lambda **_: scratch)
    other = tmp_path / "other.parquet"
    sql_source.pl.DataFrame({"secret": ["unrelated"]}).write_parquet(other)
    sql = {
        "source": f"SELECT * FROM read_csv('{wide_source.as_posix()}')",
        "other": f"SELECT * FROM read_parquet('{other.as_posix()}')",
        "glob": f"SELECT * FROM read_parquet('{path.as_posix()}/*.parquet')",
    }[external]
    with pytest.raises(duckdb.PermissionException):
        query_csv(wide_source, sql)
    assert not path.exists()


@pytest.mark.parametrize("count", [False, True])
def test_wide_sql_header_only_file_has_typed_empty_relation(tmp_path, monkeypatch, count):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 3)
    source = tmp_path / "empty.csv"
    source.write_text("id,label,missing,empty\n")
    sql = "SELECT count(*) AS n FROM csv_data" if count else "SELECT * FROM csv_data"
    expected = (["n"], [(0,)], False) if count else (["id", "label", "missing", "empty"], [], False)
    assert query_csv(source, sql) == expected


@pytest.mark.parametrize("cancel_after_slices", [False, True])
def test_wide_sql_multiple_slices_keep_all_rows_and_cleanup(tmp_path, monkeypatch, cancel_after_slices):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 3)
    source = tmp_path / "wide.csv"
    source.write_text(
        "id,label,missing,empty\n" + "".join(f'{index:04},ёж,,""\n' for index in range(6000)),
        encoding="utf-8",
    )
    original_bytes = source.read_bytes()
    scratch = sql_source.TemporaryDirectory()
    scratch_path = core.Path(scratch.name)
    monkeypatch.setattr(sql_source, "TemporaryDirectory", lambda **_: scratch)
    token, written = Cancellation(), []
    write = sql_source.pl.DataFrame.write_parquet

    def track_slices(frame, path, *args, **kwargs):
        write(frame, path, *args, **kwargs)
        written.append(path)
        if cancel_after_slices and len(written) == 5:
            token.cancel()

    monkeypatch.setattr(sql_source.pl.DataFrame, "write_parquet", track_slices)
    sql = (
        "SELECT count(*), max(id), count(missing), count(empty), min(label), "
        "sum(CAST(id AS BIGINT)) FROM csv_data"
    )
    if cancel_after_slices:
        with pytest.raises(CancelledError):
            query_csv(source, sql, cancel=token)
    else:
        assert query_csv(source, sql, cancel=token)[1:] == (
            [(6000, "5999", 0, 6000, "ёж", 17997000)], False,
        )
    assert len(written) >= 5
    assert token.active is None
    assert not scratch_path.exists()
    assert source.read_bytes() == original_bytes


@pytest.mark.parametrize("phase", ["staging", "query"])
def test_wide_sql_cancellation_interrupts_work_and_cleans_scratch(wide_source, monkeypatch, phase):
    original_bytes = wide_source.read_bytes()
    token = Cancellation()
    scratch = sql_source.TemporaryDirectory()
    path = core.Path(scratch.name)
    monkeypatch.setattr(sql_source, "TemporaryDirectory", lambda **_: scratch)
    observed = []
    if phase == "staging":
        original_rows = sql_source.iter_csv_rows

        def cancelling_rows(*args):
            with closing(original_rows(*args)) as rows:
                for row in rows:
                    observed.append(True)
                    yield row
                    token.cancel()

        monkeypatch.setattr(sql_source, "iter_csv_rows", cancelling_rows)
    else:
        original_connection = token.connection

        class Query:
            def __init__(self, query):
                self.query = query

            def __getattr__(self, name):
                return getattr(self.query, name)

            def fetchmany(self, count):
                observed.append(True)
                timer = Timer(0.02, token.cancel)
                timer.start()
                try:
                    return self.query.fetchmany(count)
                finally:
                    timer.join()

        class Connection:
            def __init__(self, connection):
                self.connection = connection

            def __getattr__(self, name):
                return getattr(self.connection, name)

            def sql(self, sql):
                return Query(self.connection.sql(sql))

        @contextmanager
        def monitored_connection(*args):
            with original_connection(*args) as connection:
                yield Connection(connection)

        monkeypatch.setattr(token, "connection", monitored_connection)
    with pytest.raises(CancelledError):
        query_csv(
            wide_source,
            "SELECT sum(length(a.label || b.label || CAST(r.i AS VARCHAR))) "
            "FROM csv_data a CROSS JOIN csv_data b CROSS JOIN range(1000000) r(i)",
            cancel=token,
        )
    assert observed and token.cancelled
    assert token.active is None
    assert not path.exists()
    assert wide_source.read_bytes() == original_bytes

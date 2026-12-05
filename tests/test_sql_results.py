import json
from concurrent.futures import CancelledError
from contextlib import closing, contextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from threading import Timer

import duckdb
import pytest

from csv_workbench import core, sql_results, sql_source
from csv_workbench.core import Cancellation, CsvFormat
from csv_workbench.sql_results import prepare_sql_result


@pytest.fixture(params=[False, True], ids=["narrow", "wide"])
def source(tmp_path, monkeypatch, request):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 3 if request.param else 2048)
    path = tmp_path / "source.csv"
    rows = [(f"{index:04}", "Ёж" if index == 404 else "строка", str(index % 7), None, "")
            for index in range(405)]
    core.write_csv_records(["id", "label", "amount", "missing", "empty"], rows, path,
                           CsvFormat(), Cancellation())
    return path, rows


def test_full_snapshot_pages_preserve_exact_user_limit_and_offset(source):
    path, rows = source
    expected = list(reversed(rows))[201:404]
    with closing(prepare_sql_result(path, "SELECT * FROM csv_data ORDER BY id DESC LIMIT 203 OFFSET 201")) as result:
        assert result.count == 203
        assert result.page(0) == (["id", "label", "amount", "missing", "empty"], expected[:200], True)
        assert result.page(200) == (result.headers, expected[200:], False)
        assert result.page(203) == (result.headers, [], False)
        assert result.page(0, limit=0) == (result.headers, [], True)
        with pytest.raises(ValueError, match="nonnegative"):
            result.page(-1)


def test_typed_duplicate_columns_survive_snapshot_and_explicit_json_policy(source, tmp_path):
    path, _ = source
    sql = """WITH chosen AS (SELECT * FROM csv_data WHERE id = '0404')
        SELECT CAST(id AS INTEGER) AS duplicate, label AS duplicate,
        CAST('12345678901234567890.12' AS DECIMAL(30,2)) AS amount,
        DATE '2026-12-05' AS day, missing, empty FROM chosen"""
    with closing(prepare_sql_result(path, sql)) as result:
        expected = (404, "Ёж", Decimal("12345678901234567890.12"), date(2026, 12, 5), None, "")
        assert result.page(0) == (["duplicate", "duplicate", "amount", "day", "missing", "empty"], [expected], False)
        assert result.types == ["INTEGER", "VARCHAR", "DECIMAL(30,2)", "DATE", "VARCHAR", "VARCHAR"]
        destination = tmp_path / "duplicate.json"
        destination.write_text("previous")
        with pytest.raises(ValueError, match="unique column names"):
            result.export(destination, "JSON")
        assert destination.read_text() == "previous"
        assert result.export(tmp_path / "duplicate.csv") == 1


def test_exports_include_unloaded_typed_rows_after_source_changes(source, tmp_path, monkeypatch):
    path, _ = source
    sql = """SELECT CAST(id AS INTEGER) AS id, label,
        CAST(amount AS DECIMAL(6,2)) AS amount, DATE '2026-12-05' AS day,
        missing, empty FROM csv_data ORDER BY id DESC LIMIT 302 OFFSET 2"""
    with closing(prepare_sql_result(path, sql)) as result:
        path.write_text("changed\nsource\n")
        monkeypatch.setattr(sql_source, "load_csv_view", lambda *_: pytest.fail("Do not rerun SQL"))
        assert result.count == 302 and result.page(300)[1][0][0] == 102
        destination = tmp_path / "result.json"
        assert result.export(destination, "JSON") == 302
        rows = json.loads(destination.read_text(encoding="utf-8"))
        assert len(rows) == 302 and rows[0] == {
            "id": 402, "label": "строка", "amount": "3.00", "day": "2026-12-05",
            "missing": None, "empty": "",
        }
        assert rows[-1]["id"] == 101
        assert result.export(tmp_path / "result.md", "Markdown") == 302
        fmt = CsvFormat(delimiter="|", quote="^", header=False, encoding="cp1251")
        assert result.export(tmp_path / "result.csv", output_format=fmt) == 302
        csv_text = (tmp_path / "result.csv").read_text(encoding="cp1251")
        assert csv_text.startswith("^402^|^строка^|^3.00^|^2026-12-05^||^^\n")
        assert path.read_text() == "changed\nsource\n"


def test_find_searches_all_snapshot_cells_and_obeys_anchor_and_unicode(source):
    path, _ = source
    with closing(prepare_sql_result(path, "SELECT * FROM csv_data ORDER BY id")) as result:
        assert result.find("ёж") == (404, 1)
        assert result.find("ЁЖ", (404, 1)) is None
        assert result.find("ёж", (405, 5), False) == (404, 1)
        assert result.find("NULL") is None
        assert result.find("") is None
        token = Cancellation()
        token.cancel()
        with pytest.raises(CancelledError):
            result.find("ёж", cancel=token)


def test_close_defers_cleanup_until_active_reader_finishes(source):
    path, _ = source
    result = prepare_sql_result(path, "SELECT * FROM csv_data")
    directory = Path(result.scratch.name)
    rows = result.iter_rows()
    assert next(rows)[0] == 0
    result.close()
    assert directory.exists()
    assert next(rows)[0] == 1
    rows.close()
    assert not directory.exists()
    with pytest.raises(ValueError, match="closed"):
        result.page(0)
    result.close()


def test_export_cancellation_is_atomic_and_does_not_destroy_result(source, tmp_path, monkeypatch):
    path, _ = source
    with closing(prepare_sql_result(path, "SELECT * FROM csv_data ORDER BY id")) as result:
        destination = tmp_path / "existing.csv"
        destination.write_text("keep")
        token = Cancellation()
        original = core.write_csv_records

        def cancel_after_write(*args):
            count = original(*args)
            token.cancel()
            return count

        monkeypatch.setattr(core, "write_csv_records", cancel_after_write)
        with pytest.raises(CancelledError):
            result.export(destination, cancel=token)
        assert destination.read_text() == "keep"
        assert result.page(404)[1] == [("0404", "Ёж", "5", None, "")]
        assert sorted(p.name for p in tmp_path.iterdir()) == ["existing.csv", "source.csv"]
        with pytest.raises(ValueError, match="source CSV"):
            result.export(path)


@pytest.mark.parametrize("sql", ["DROP TABLE csv_data", "SELECT 1; SELECT 2"])
def test_invalid_sql_does_not_stage_csv(source, monkeypatch, sql):
    path, _ = source
    monkeypatch.setattr(sql_source, "load_csv_view", lambda *_: pytest.fail("Invalid SQL staged CSV"))
    with pytest.raises(ValueError, match="one SELECT"):
        prepare_sql_result(path, sql)


def test_external_read_is_still_forbidden(source):
    path, _ = source
    with pytest.raises(duckdb.PermissionException):
        prepare_sql_result(path, f"SELECT * FROM read_csv('{path.as_posix()}')")


def test_prepare_cancelled_before_source_is_opened(tmp_path):
    token = Cancellation()
    token.cancel()
    with pytest.raises(CancelledError):
        prepare_sql_result(tmp_path / "missing.csv", "SELECT 1", cancel=token)


@pytest.mark.parametrize("sql,count,rows", [
    ("SELECT * FROM csv_data LIMIT 0", 0, []),
    ("SELECT count(*) AS n FROM csv_data WHERE false", 1, [(0,)]),
])
def test_empty_results_keep_metadata_and_can_be_exported(source, tmp_path, sql, count, rows):
    path, _ = source
    with closing(prepare_sql_result(path, sql)) as result:
        assert result.count == count
        assert result.page(0) == (result.headers, rows, False)
        assert result.export(tmp_path / "empty.json", "JSON") == count
        assert json.loads((tmp_path / "empty.json").read_text()) == ([] if not count else [{"n": 0}])


@pytest.mark.parametrize("expression", ["CAST('Infinity' AS DOUBLE)", "CAST('abc' AS BLOB)"])
def test_json_unsupported_values_fail_atomically_as_user_errors(source, tmp_path, expression):
    path, _ = source
    with closing(prepare_sql_result(path, f"SELECT {expression} AS value")) as result:
        destination = tmp_path / "existing.json"
        destination.write_text("previous")
        with pytest.raises(ValueError, match="CAST"):
            result.export(destination, "JSON")
        assert destination.read_text() == "previous"
        assert result.count == 1


def test_partial_disk_spool_failure_removes_result_and_releases_native_connection(source, monkeypatch):
    path, _ = source
    original_directory, original_dump = sql_results.TemporaryDirectory, sql_results.pickle.dumps
    scratch_paths = []

    def tracked_directory(**kwargs):
        scratch = original_directory(**kwargs)
        scratch_paths.append(Path(scratch.name))
        return scratch

    def disk_error(*_args, **_kwargs):
        raise OSError("temporary disk full")

    monkeypatch.setattr(sql_results, "TemporaryDirectory", tracked_directory)
    monkeypatch.setattr(sql_results.pickle, "dumps", disk_error)
    with pytest.raises(OSError, match="temporary disk full"):
        prepare_sql_result(path, "SELECT id FROM csv_data")
    assert scratch_paths and all(not directory.exists() for directory in scratch_paths)
    monkeypatch.setattr(sql_results.pickle, "dumps", original_dump)
    with closing(prepare_sql_result(path, "SELECT count(*) FROM csv_data")) as result:
        assert result.page(0)[1] == [(405,)]


def test_cancel_after_native_fetch_started_removes_incomplete_snapshot(source, monkeypatch):
    path, _ = source
    token, scratch_paths = Cancellation(), []
    original_directory, original_connection = sql_results.TemporaryDirectory, token.connection

    def tracked_directory(**kwargs):
        scratch = original_directory(**kwargs)
        scratch_paths.append(Path(scratch.name))
        return scratch

    class Query:
        def __init__(self, query):
            self.query = query

        def __getattr__(self, name):
            return getattr(self.query, name)

        def fetchmany(self, size):
            timer = Timer(0.02, token.cancel)
            timer.start()
            try:
                return self.query.fetchmany(size)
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
    def monitored_connection():
        with original_connection() as connection:
            yield Connection(connection)

    monkeypatch.setattr(sql_results, "TemporaryDirectory", tracked_directory)
    monkeypatch.setattr(token, "connection", monitored_connection)
    with pytest.raises(CancelledError):
        prepare_sql_result(path, """SELECT sum(length(a.label || b.label || CAST(r.i AS VARCHAR)))
            FROM csv_data a CROSS JOIN csv_data b CROSS JOIN range(1000000) r(i)""", cancel=token)
    assert token.active is None and scratch_paths
    assert all(not directory.exists() for directory in scratch_paths)


def test_real_4000_column_full_sort_uses_ids_and_immutable_selected_parts(tmp_path, monkeypatch):
    source = tmp_path / "wide.csv"
    headers = [f"n{index}" for index in range(4000)]
    payload = ["x" * 100] * 3997 + [None, ""]
    core.write_csv_records(headers, ([f"{index:06}", *payload] for index in range(205)),
                           source, CsvFormat(), Cancellation())
    connect, hydrate = core.duckdb.connect, sql_source.read_selected_rows
    hydrated = []

    def checked_connect(*args, **kwargs):
        assert kwargs["config"]["memory_limit"] == "512MiB"
        return connect(*args, **kwargs)

    def checked_hydrate(slices, wanted, token):
        assert token.active is None
        hydrated.append(wanted)
        return hydrate(slices, wanted, token)

    monkeypatch.setattr(core.duckdb, "connect", checked_connect)
    monkeypatch.setattr(sql_source, "read_selected_rows", checked_hydrate)
    with closing(prepare_sql_result(source, "SELECT * FROM csv_data ORDER BY n0 DESC")) as result:
        assert result.count == 205 and result.slices
        assert not hydrated, "Preparing an identity order must not hydrate full payloads."
        source.unlink()
        assert result.page(200)[1] == [(f"{index:06}", *payload) for index in range(4, -1, -1)]
        assert hydrated == [[4, 3, 2, 1, 0]]


def test_cancelled_reader_finalizes_cursor_before_connection_and_lease_cleanup(source, monkeypatch):
    path, _ = source
    result = prepare_sql_result(path, "SELECT * FROM csv_data")
    original = sql_results._connection
    cursors = []

    class Cursor:
        closed = False

        def __init__(self, value):
            self.value = value

        def fetchmany(self, size):
            return self.value.fetchmany(size)

        def close(self):
            self.closed = True
            self.value.close()

    class Connection:
        def __init__(self, value):
            self.value = value

        def execute(self, *args):
            cursor = Cursor(self.value.execute(*args))
            cursors.append(cursor)
            return cursor

    @contextmanager
    def tracked_connection(*args, **kwargs):
        with original(*args, **kwargs) as db:
            try:
                yield Connection(db)
            finally:
                assert cursors and all(cursor.closed for cursor in cursors)

    monkeypatch.setattr(sql_results, '_connection', tracked_connection)
    token = Cancellation()
    reader = result.iter_rows(cancel=token)
    assert next(reader)[0] == 0
    directory = result.path.parent
    result.close()
    token.cancel()
    with pytest.raises(CancelledError) as retained:
        next(reader)
    assert retained.value.__traceback__ is not None
    assert not directory.exists()

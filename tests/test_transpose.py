"""Whole-view transpose windows preserve effective rows with bounded readers."""

import sqlite3
from concurrent.futures import CancelledError, ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import FrozenInstanceError
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

import pytest

from csv_workbench import core, transpose, wide
from csv_workbench.core import Cancellation, CsvFormat, Selection
from csv_workbench.edits import NEW_ROW, DiskEdits
from csv_workbench.transpose import MAX_CELL_CHARS, MAX_FIELDS, MAX_RECORDS, prepare_transpose

DEFAULT_FORMAT = CsvFormat()


@pytest.fixture(params=[False, True], ids=["native", "wide"])
def backend(request, monkeypatch):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 0 if request.param else 2048)
    return request.param


def source(tmp_path, headers=("id", "value", "group"), rows=None, *, fmt=DEFAULT_FORMAT):
    path = tmp_path / "source.csv"
    if rows is None:
        rows = [(f"{index:04}", str(index), "keep" if index % 2 == 0 else "gone")
                for index in range(205)]
    core.write_csv_records(headers, rows, path, fmt, Cancellation())
    return path


def test_complete_filtered_sorted_view_includes_unloaded_and_structural_edits(tmp_path, backend):
    path = source(tmp_path)
    original = path.read_bytes()
    edits = DiskEdits().updated([
        ((0, -1), None), ((201, 2), "keep"), ((202, 1), "Ω\x00東京"),
        ((NEW_ROW, 0), "9999"), ((NEW_ROW, 1), "inserted"), ((NEW_ROW, 2), "keep"),
    ], cancel=Cancellation())
    selection = Selection(filters=(("group", "keep"),), sort_column="id", descending=True,
                          visible_columns=("id", "value"), column_order=("value", "id"))
    before = edits.copy()
    prepared = prepare_transpose(path, selection, edits)
    try:
        expected = [(NEW_ROW, "inserted", "9999")]
        expected.extend((i, "Ω\x00東京" if i == 202 else str(i), f"{i:04}")
                        for i in range(204, 0, -1) if i % 2 == 0 or i == 201)
        assert prepared.headers == ("value", "id")
        assert prepared.total_rows == len(expected) == 104
        seen = []
        for offset in range(0, prepared.total_rows, MAX_RECORDS):
            window = prepared.window(offset, 0)
            assert window.fields == ("value", "id")
            assert len(window.rows) <= MAX_RECORDS
            seen.extend((rid, *values) for rid, values in zip(window.row_ids, window.rows, strict=True))
        assert seen == expected
        assert prepared.window(103, 1, record_limit=1, field_limit=1).rows == (("0002",),)
        assert edits == before and path.read_bytes() == original
    finally:
        root = prepared._prepared.path.parent
        prepared.close()
    assert not root.exists()


def test_effective_schema_and_visible_order_are_frozen_until_refresh(tmp_path, backend):
    path = source(tmp_path, rows=[("1", "2", "keep"), ("2", "10", "keep")])
    edits = DiskEdits()
    edits[(1, 1)] = "9"
    changed = edits.schema_change(
        "rename", headers=("id", "value", "group"), column=1, name="Amount — сумма",
        cancel=Cancellation(),
    ).after
    changed = changed.schema_change("add", name="new", default="Ω", cancel=Cancellation()).after
    selection = Selection(sort_column="Amount — сумма", descending=True,
                          sort_types=(("Amount — сумма", "number"),),
                          visible_columns=("new", "Amount — сумма"),
                          column_order=("new", "Amount — сумма"))
    old = prepare_transpose(path, selection, changed)
    try:
        changed[(0, 1)] = "30"
        assert old.window(0, 0).rows == (("Ω", "9"), ("Ω", "2"))
        fresh = prepare_transpose(path, selection, changed)
        try:
            assert fresh.window(0, 0).rows == (("Ω", "30"), ("Ω", "9"))
        finally:
            fresh.close()
    finally:
        old.close()


def test_navigation_projects_both_axes_without_source_reads_or_full_width_page(tmp_path, backend, monkeypatch):
    headers = [f'field "{index}" — Ω' for index in range(193)]
    rows = [tuple(f"{row}:{col}" for col in range(len(headers))) for row in range(97)]
    path = source(tmp_path, headers, rows)
    prepared = prepare_transpose(path, Selection(), {})
    try:
        assert prepared.total_fields == 193
        assert prepared.total_rows == 97
        path.unlink()
        monkeypatch.setattr(transpose, "prepare_editable_result", lambda *_a, **_k: pytest.fail("reprepared view"))
        monkeypatch.setattr(prepared._prepared, "page", lambda *_a, **_k: pytest.fail("read full width"))
        for record_offset, field_offset in ((0, 0), (31, 63), (32, 64), (64, 128), (96, 192), (0, 0)):
            window = prepared.window(record_offset, field_offset)
            expected = tuple(tuple(row[field_offset:field_offset + MAX_FIELDS])
                             for row in rows[record_offset:record_offset + MAX_RECORDS])
            assert window.rows == expected
            assert window.fields == tuple(headers[field_offset:field_offset + MAX_FIELDS])
            assert window.row_ids == tuple(range(record_offset, min(record_offset + MAX_RECORDS, 97)))
            assert len(window.rows) * len(window.fields) <= 2048
        with pytest.raises(FrozenInstanceError):
            window.total_rows = 5
        with pytest.raises(AttributeError):
            prepared.total_rows = 5
    finally:
        prepared.close()


def test_native_address_is_a_projected_file_position_range_not_offset(tmp_path):
    path = source(tmp_path)
    prepared = prepare_transpose(path, Selection(), {})
    calls = []
    token = Cancellation()

    class ObservedConnection:
        def __init__(self, connection):
            self.connection = connection

        def execute(self, sql, parameters):
            calls.append((sql, parameters))
            return self.connection.execute(sql, parameters)

    connect = token.connection

    @contextmanager
    def observe():
        with connect() as connection:
            yield ObservedConnection(connection)

    token.connection = observe
    try:
        assert prepared.window(180, 1, record_limit=2, field_limit=1, cancel=token).rows == (("180",), ("181",))
        sql, params = calls[0]
        assert "file_row_number=true" in sql and "WHERE file_row_number>=? AND file_row_number<?" in sql
        assert "OFFSET" not in sql.upper()
        assert "substr(\"value\"" in sql and "substr(\"group\"" not in sql
        assert params[1:] == [180, 182]
    finally:
        prepared.close()


def test_reserved_virtual_ordinal_column_is_renamed_only_inside_private_snapshot(tmp_path):
    columns = ("id", "file_row_number", "__transpose_field", 'quote "Ω"')
    path = source(tmp_path, columns, [("0", "z", "safe", "α"), ("1", "a", "other", "β")])
    original = path.read_bytes()
    edits = DiskEdits().updated([((1, 1), "Ω")], cancel=Cancellation())
    selection = Selection(sort_column="file_row_number", descending=True,
                          column_order=('quote "Ω"', "file_row_number", "__transpose_field", "id"))
    prepared = prepare_transpose(path, selection, edits)
    try:
        assert prepared.headers == ('quote "Ω"', "file_row_number", "__transpose_field", "id")
        assert prepared.window(0, 0).rows == (("β", "Ω", "other", "1"), ("α", "z", "safe", "0"))
        assert prepared._stored_headers[1] == "__transpose_field_"
        assert path.read_bytes() == original
        assert list(prepared._prepared.path.parent.iterdir()) == [prepared._prepared.path]
    finally:
        prepared.close()


def test_nullable_empty_multibyte_nul_and_long_values_are_bounded_without_normalizing(tmp_path, backend):
    values = (None, "", "NULL", "é", "e\u0301", "a\x00b", "🦊" * MAX_CELL_CHARS,
              "🦊" * (MAX_CELL_CHARS + 1), "\x00" + "Ω" * (MAX_CELL_CHARS + 3))
    path = source(tmp_path, ("value",), [(value,) for value in values])
    prepared = prepare_transpose(path, Selection(), {}, fmt=CsvFormat(encoding="utf-8-sig"))
    try:
        window = prepared.window(0, 0)
        assert window.rows == tuple((value[:MAX_CELL_CHARS] if value is not None else None,) for value in values)
        assert window.truncated == frozenset({(7, 0), (8, 0)})
    finally:
        prepared.close()


def test_empty_view_and_independent_input_format(tmp_path, backend):
    fmt = CsvFormat("|", quote="^", header=False, encoding="utf-16")
    path = source(tmp_path, rows=[("Ω", "", None)], fmt=fmt)
    selection = Selection(filters=(("column0", "missing"),))
    prepared = prepare_transpose(path, selection, {}, fmt=fmt)
    try:
        window = prepared.window(0, 0)
        assert prepared.total_rows == 0 and prepared.headers == ("column0", "column1", "column2")
        assert window.rows == () and window.row_ids == () and not window.truncated
    finally:
        prepared.close()


@pytest.mark.parametrize("kwargs", [
    {"record_offset": -1}, {"record_offset": True}, {"record_offset": 205},
    {"field_offset": -1}, {"field_offset": 3}, {"field_offset": 1.5},
    {"record_limit": 0}, {"record_limit": 33}, {"field_limit": 0}, {"field_limit": 65},
])
def test_invalid_window_bounds_rejected_before_io(tmp_path, monkeypatch, kwargs):
    prepared = prepare_transpose(source(tmp_path), Selection(), {})
    try:
        monkeypatch.setattr(prepared, "_narrow_window", lambda *_a, **_k: pytest.fail("invalid I/O"))
        with pytest.raises(ValueError):
            prepared.window(**({"record_offset": 0, "field_offset": 0} | kwargs))
    finally:
        prepared.close()


def test_close_defers_cleanup_until_active_reader_finishes(tmp_path):
    prepared = prepare_transpose(source(tmp_path), Selection(), {})
    root = prepared._prepared.path.parent
    entered, release = Event(), Event()
    reader = prepared._narrow_window

    def paused(*args):
        entered.set()
        assert release.wait(5)
        return reader(*args)

    prepared._narrow_window = paused
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(prepared.window, 0, 0)
        try:
            assert entered.wait(5)
            prepared.close()
            prepared.close()
            assert prepared.closed and root.exists()
            with pytest.raises(ValueError, match="closed"):
                prepared.window(0, 0)
        finally:
            release.set()
        assert len(pending.result(timeout=5).rows) == MAX_RECORDS
        assert not root.exists()


def test_preparation_source_change_cleans_unpublished_result_with_future_retained(tmp_path, monkeypatch, backend):
    path = source(tmp_path)
    prepared_roots = []
    prepare = transpose.prepare_editable_result

    def changed(*args, **kwargs):
        result = prepare(*args, **kwargs)
        prepared_roots.append(result.path.parent)
        path.write_bytes(path.read_bytes() + b"\n")
        return result

    monkeypatch.setattr(transpose, "prepare_editable_result", changed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        failed = pool.submit(prepare_transpose, path, Selection(), {})
        with pytest.raises(ValueError, match="changed"):
            failed.result(timeout=5)
        assert prepared_roots and all(not root.exists() for root in prepared_roots)
        assert isinstance(failed.exception(), ValueError)


def test_source_alias_retarget_rejects_unpublished_snapshot_and_cleans_storage(tmp_path, monkeypatch):
    path = source(tmp_path, ("value",), [("original",)])
    alternate = tmp_path / "alternate.csv"
    core.write_csv_records(("value",), [("new target",)], alternate, DEFAULT_FORMAT, Cancellation())
    alias = tmp_path / "alias.csv"
    try:
        alias.symlink_to(path)
    except NotImplementedError:
        pytest.skip("Symlinks are not supported.")
    except OSError as error:
        if getattr(error, "winerror", None) == 1314:
            pytest.skip("The Windows runner has no symlink privilege.")
        raise
    prepared_roots = []
    prepare = transpose.prepare_editable_result

    def retargeted(*args, **kwargs):
        result = prepare(*args, **kwargs)
        prepared_roots.append(result.path.parent)
        alias.unlink()
        alias.symlink_to(alternate)
        return result

    monkeypatch.setattr(transpose, "prepare_editable_result", retargeted)
    with ThreadPoolExecutor(max_workers=1) as pool:
        failed = pool.submit(prepare_transpose, alias, Selection(), {})
        with pytest.raises(ValueError, match="changed"):
            failed.result(timeout=5)
        assert prepared_roots and all(not root.exists() for root in prepared_roots)
        monkeypatch.setattr(transpose, "prepare_editable_result", prepare)
        result = prepare_transpose(alias, Selection(), {})
        try:
            assert result.window(0, 0).rows == (("new target",),)
            assert isinstance(failed.exception(), ValueError)
        finally:
            result.close()


def test_cancel_after_real_preparation_cleans_result_before_retry_with_future_retained(tmp_path, monkeypatch, backend):
    path = source(tmp_path)
    original = path.read_bytes()
    token = Cancellation()
    roots = []
    prepare = transpose.prepare_editable_result

    def observed(*args, **kwargs):
        result = prepare(*args, **kwargs)
        roots.append(result.path.parent)
        assert result.path.stat().st_size
        token.cancel()
        return result

    monkeypatch.setattr(transpose, "prepare_editable_result", observed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        failed = pool.submit(prepare_transpose, path, Selection(), {}, cancel=token)
        with pytest.raises(CancelledError):
            failed.result(timeout=5)
        assert token.active is None and all(not root.exists() for root in roots)
        monkeypatch.setattr(transpose, "prepare_editable_result", prepare)
        result = prepare_transpose(path, Selection(), {})
        try:
            assert result.window(200, 1).rows == tuple((str(i), "keep" if i % 2 == 0 else "gone") for i in range(200, 205))
            assert path.read_bytes() == original and isinstance(failed.exception(), CancelledError)
        finally:
            result.close()


def test_cancel_during_real_window_read_preserves_snapshot_and_closes_cursor(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1)
    path = source(tmp_path)
    result = prepare_transpose(path, Selection(), {})
    root = result._prepared.path.parent
    token = Cancellation()
    connect = transpose._connection
    cursors = []

    class ObservedCursor:
        def __init__(self, cursor):
            self.cursor = cursor

        def fetchall(self):
            rows = self.cursor.fetchall()
            assert len(rows) == MAX_RECORDS
            token.cancel()
            return rows

        def close(self):
            self.cursor.close()

    class ObservedDatabase:
        def __init__(self, database):
            self.database = database

        def execute(self, sql, parameters):
            cursor = self.database.execute(sql, parameters)
            cursors.append(cursor)
            return ObservedCursor(cursor)

    @contextmanager
    def observed(*args, **kwargs):
        with connect(*args, **kwargs) as database:
            yield ObservedDatabase(database)

    monkeypatch.setattr(transpose, "_connection", observed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        failed = pool.submit(result.window, 0, 0, cancel=token)
        with pytest.raises(CancelledError):
            failed.result(timeout=5)
        assert root.exists() and not result.closed
        for cursor in cursors:
            with pytest.raises(sqlite3.ProgrammingError, match="closed cursor"):
                cursor.execute("SELECT 1")
        monkeypatch.setattr(transpose, "_connection", connect)
        assert result.window(204, 0).rows == (("0204", "204", "keep"),)
        result.close()
        assert not root.exists() and isinstance(failed.exception(), CancelledError)


def test_pre_cancelled_preparation_never_opens_missing_source(tmp_path):
    token = Cancellation()
    token.cancel()
    with pytest.raises(CancelledError):
        prepare_transpose(tmp_path / "missing.csv", Selection(), {}, cancel=token)


def test_actual_ingestion_cancel_cleans_store_with_failed_future_retained(tmp_path, monkeypatch):
    path = source(tmp_path)
    original_bytes = path.read_bytes()
    token = Cancellation()
    roots, consumed = [], []
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 0)
    temporary, effective = wide.TemporaryDirectory, wide.effective_rows

    def temporary_directory(*args, **kwargs):
        scratch = temporary(*args, dir=tmp_path, **kwargs)
        roots.append(Path(scratch.name))
        return scratch

    def observed(*args, **kwargs):
        with closing(effective(*args, **kwargs)) as rows:
            for row in rows:
                yield row
                consumed.append(True)
                token.cancel()

    monkeypatch.setattr(wide, "TemporaryDirectory", temporary_directory)
    monkeypatch.setattr(wide, "effective_rows", observed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        failed = pool.submit(prepare_transpose, path, Selection(), {}, cancel=token)
        with pytest.raises(CancelledError):
            failed.result(timeout=5)
        assert consumed and roots and all(not root.exists() for root in roots)
        monkeypatch.setattr(wide, "effective_rows", effective)
        result = prepare_transpose(path, Selection(), {})
        try:
            assert result.total_rows == 205 and result.window(204, 0).row_ids == (204,)
            assert isinstance(failed.exception(), CancelledError) and path.read_bytes() == original_bytes
        finally:
            result.close()
        assert all(not root.exists() for root in roots)


def test_failed_reserved_name_copy_cleans_all_storage_with_future_retained(tmp_path, monkeypatch):
    path = source(tmp_path, ("file_row_number", "value"), [("0", "Ω"), ("1", "東京")])
    original_bytes = path.read_bytes()
    token = Cancellation()
    roots, copies = [], []
    prepare = transpose.prepare_editable_result
    connect = token.connection

    def observed_prepare(*args, **kwargs):
        prepared = prepare(*args, **kwargs)
        roots.append(prepared.path.parent)
        return prepared

    class ObservedConnection:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, sql, parameters):
            value = self.connection.execute(sql, parameters)
            if sql.startswith("COPY") and "__transpose_field" in sql:
                copies.append(Path(parameters[0]))
                assert copies[-1].stat().st_size
                raise OSError("simulated publication failure after real private copy")
            return value

    @contextmanager
    def observed_connection():
        with connect() as connection:
            yield ObservedConnection(connection)

    token.connection = observed_connection
    monkeypatch.setattr(transpose, "prepare_editable_result", observed_prepare)
    with ThreadPoolExecutor(max_workers=1) as pool:
        failed = pool.submit(prepare_transpose, path, Selection(), {}, cancel=token)
        with pytest.raises(OSError, match="publication failure"):
            failed.result(timeout=5)
        assert copies and all(not root.exists() for root in roots)
        result = prepare_transpose(path, Selection(), {})
        try:
            assert result.window(0, 0).rows == (("0", "Ω"), ("1", "東京"))
            assert isinstance(failed.exception(), OSError) and path.read_bytes() == original_bytes
        finally:
            result.close()
        assert all(not root.exists() for root in roots)


def test_large_logical_window_uses_indexed_range_and_bounded_sql_projection(tmp_path, monkeypatch):
    """Sparse synthetic storage exercises huge view ordinals without large CSVs."""
    import json

    scratch = TemporaryDirectory(prefix="logical-transpose-", dir=tmp_path)
    path = Path(scratch.name) / "result.sqlite"
    columns = tuple(f"column_{index}" for index in range(4096))
    total = 20_000_000
    with closing(sqlite3.connect(path)) as database, database:
        database.executescript("CREATE TABLE positions(pos INTEGER PRIMARY KEY,rid INTEGER);"
                               "CREATE TABLE rows(rid INTEGER PRIMARY KEY,cells TEXT);")
        for position in (0, total - 32, total - 1):
            database.execute("INSERT INTO positions VALUES(?,?)", (position, position + 5))
            database.execute("INSERT INTO rows VALUES(?,?)", (position + 5, json.dumps(
                [f"{position}:{column}" for column in range(4096)],
            )))
    raw = wide.WideResult(scratch, path, columns, True, "__source_id")
    result = transpose.TransposeResult(raw, columns, total)
    queries = []
    connect = transpose._connection

    @contextmanager
    def observed(*args, **kwargs):
        with connect(*args, **kwargs) as database:
            database.set_trace_callback(queries.append)
            yield database

    monkeypatch.setattr(transpose, "_connection", observed)
    monkeypatch.setattr(raw, "page", lambda *_a, **_k: pytest.fail("whole-width page"))
    try:
        window = result.window(total - 1, 4095)
        assert window.rows == (("19999999:4095",),) and window.row_ids == (20_000_004,)
        assert window.total_rows == total and window.total_fields == 4096
        query = next(sql for sql in queries if sql.startswith("SELECT p.rid"))
        assert "p.pos>=19999999" in query and "LIMIT 32" in query
        assert query.count("json_extract") == query.count("$[4095]") > 0
        assert "r.cells FROM" not in query
        with (
            closing(sqlite3.connect(path)) as database,
            closing(database.execute("EXPLAIN QUERY PLAN " + query)) as cursor,
        ):
            plan = " ".join(str(row) for row in cursor)
        assert "SEARCH p USING INTEGER PRIMARY KEY (rowid>?)" in plan
    finally:
        result.close()
    assert not path.parent.exists()

"""Payload-heavy narrow views retry only genuine allocation failures on disk."""

import csv
import os
from concurrent.futures import CancelledError
from contextlib import contextmanager
from pathlib import Path

import duckdb
import pytest

from csv_workbench import core, wide
from csv_workbench.core import Cancellation, CsvFormat, Selection
from csv_workbench.edits import NEW_ROW, DiskEdits


class InjectFailure(Cancellation):
    def __init__(self, error, *, cancel_first=False):
        super().__init__()
        self.error, self.cancel_first, self.failed = error, cancel_first, False

    @contextmanager
    def connection(self):
        with super().connection() as connection:
            token = self

            class Proxy:
                def execute(self, sql, params=None):
                    if not token.failed and "row_number() OVER () - 1" in sql:
                        token.failed = True
                        if token.cancel_first:
                            token.cancel()
                        raise token.error
                    return connection.execute(sql, params) if params is not None else connection.execute(sql)

                def __getattr__(self, name):
                    return getattr(connection, name)

            yield Proxy()


def track_directories(monkeypatch, module, tmp_path):
    directory, paths = module.TemporaryDirectory, []

    def create(*args, **kwargs):
        kwargs.setdefault("dir", tmp_path)
        scratch = directory(*args, **kwargs)
        paths.append(Path(scratch.name))
        return scratch

    monkeypatch.setattr(module, "TemporaryDirectory", create)
    return paths


def write_source(path, rows, fmt=None):
    core.write_csv_records(
        ["id", "key", "bucket", "payload", "hidden"], rows,
        path, fmt or CsvFormat(), Cancellation(),
    )


@pytest.mark.parametrize("kind,keys", [
    ("integer", ["9007199254740993", "9007199254740992", "-12", "bad"]),
    ("number", ["1.00000000000000000000000000001", "1", "1e-320", "bad"]),
    ("date", ["2025-12-31", "2025-01-01", "2024-02-29", "2024-02-30"]),
    ("boolean", ["true", "false", "TRUE", "bad"]),
    ("text", ["İßΣς𐐀", "NULL", "ёж", "z"]),
])
def test_oom_releases_narrow_resources_before_native_wide_retry(tmp_path, monkeypatch, kind, keys):
    source, fmt = tmp_path / "source.csv", CsvFormat(";", quote="^")
    write_source(source, [(str(i), value, "keep ЁЖ", f"line;^\r\n{i}", "hidden")
                          for i, value in enumerate([*keys, None, ""])], fmt)
    original = source.read_bytes()
    edits = DiskEdits().updated([
        ((0, -1), None), ((1, 1), keys[0]), ((NEW_ROW, 0), "100"),
        ((NEW_ROW, 1), keys[1]), ((NEW_ROW, 2), "keep ёж"),
    ], cancel=Cancellation())
    before = edits.copy()
    selection = Selection(
        filters=(("bucket", "ЁЖ"),), value_filters=(("bucket", ("keep ёж", "keep ЁЖ")),),
        sort_column="key", descending=True, extra_sort=(("id", False),),
        sort_types=(("key", kind),), visible_columns=("payload", "id"),
        column_order=("payload", "id"), pinned_columns=("id",),
    )
    expected = core.prepare_editable_result(source, selection, edits, cancel=Cancellation(), fmt=fmt)
    try:
        page = expected.page(0, limit=100)
    finally:
        expected.scratch.cleanup()
    paths = track_directories(monkeypatch, core, tmp_path)
    token = InjectFailure(duckdb.OutOfMemoryException("forced allocation failure"))
    prepare, calls = wide.prepare_wide_result, []

    def retry(*args, **kwargs):
        assert token.active is None
        assert paths and all(not path.exists() for path in paths)
        assert kwargs["cancel"] is token and kwargs["fmt"] == fmt
        assert kwargs["identified"] is True
        calls.append(True)
        return prepare(*args, **kwargs)

    monkeypatch.setattr(wide, "prepare_wide_result", retry)
    result = core.prepare_editable_result(source, selection, edits, cancel=token, fmt=fmt)
    try:
        assert isinstance(result, wide.WideResult)
        assert result.page(0, limit=100) == page
        assert calls == [True]
        assert edits.versions == before.versions and dict(edits) == dict(before)
        assert source.read_bytes() == original
    finally:
        result.scratch.cleanup()


@pytest.mark.parametrize("error,cancel_first", [
    (duckdb.ParserException("invalid syntax"), False),
    (ValueError("invalid metadata"), False),
    (OSError("disk full"), False),
    (CancelledError(), False),
    (duckdb.OutOfMemoryException("allocation failure"), True),
])
@pytest.mark.parametrize("operation", ["prepare", "page", "export", "save"])
def test_nonallocation_errors_and_cancellation_are_not_retried(
    tmp_path, monkeypatch, error, cancel_first, operation,
):
    source = tmp_path / "source.csv"
    write_source(source, [("0", "a", "keep", "x", "y")])
    paths = track_directories(monkeypatch, core, tmp_path)
    monkeypatch.setattr(wide, "prepare_wide_result", lambda *_a, **_k: pytest.fail("unexpected retry"))
    monkeypatch.setattr(core, "write_wide_view", lambda *_a, **_k: pytest.fail("unexpected retry"))
    token = InjectFailure(error, cancel_first=cancel_first)
    with pytest.raises(CancelledError if cancel_first else type(error)):
        if operation == "prepare":
            core.prepare_editable_result(source, Selection(), {}, cancel=token)
        elif operation == "page":
            core.read_editable_page(source, 0, Selection(), {}, cancel=token)
        else:
            core.export_edited_csv(source, tmp_path / "target.csv", {}, core.file_revision(source),
                                   cancel=token, save=operation == "save")
    assert paths and all(not path.exists() for path in paths)
    assert token.active is None


def test_distinct_allocation_failure_is_not_retried_as_an_ordered_view(tmp_path, monkeypatch):
    source = tmp_path / "source.csv"
    write_source(source, [("0", "a", "keep", "x", "y")])
    monkeypatch.setattr(wide, "prepare_wide_result", lambda *_a, **_k: pytest.fail("unexpected retry"))
    with pytest.raises(duckdb.OutOfMemoryException):
        core.prepare_editable_result(
            source, Selection(), {}, distinct="key",
            cancel=InjectFailure(duckdb.OutOfMemoryException("allocation failure")),
        )


def test_cancel_during_disk_retry_cleans_both_attempts_and_allows_retry(tmp_path, monkeypatch):
    source = tmp_path / "source.csv"
    write_source(source, [(str(i), str(i), "keep", "x", "y") for i in range(10)])
    original, rows = source.read_bytes(), wide.effective_rows
    narrow_paths = track_directories(monkeypatch, core, tmp_path)
    wide_paths = track_directories(monkeypatch, wide, tmp_path)
    token = InjectFailure(duckdb.OutOfMemoryException("allocation failure"))
    completed = []

    def interrupt(*args, **kwargs):
        for item in rows(*args, **kwargs):
            completed.append(item)
            token.cancel()
            yield item

    monkeypatch.setattr(wide, "effective_rows", interrupt)
    with pytest.raises(CancelledError):
        core.prepare_editable_result(source, Selection(sort_column="id"), {}, cancel=token)
    assert len(completed) == 1
    assert narrow_paths and wide_paths
    assert all(not path.exists() for path in narrow_paths + wide_paths)
    assert source.read_bytes() == original and token.active is None
    monkeypatch.setattr(wide, "effective_rows", rows)
    result = core.prepare_editable_result(source, Selection(), {}, cancel=Cancellation())
    try:
        assert len(result.page(0)[1]) == 10
    finally:
        result.scratch.cleanup()


def test_real_64mib_payload_allocation_failure_keeps_budget_and_uses_disk(tmp_path):
    source = tmp_path / "payload.csv"
    payload = "x" * 1024
    with source.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["id", "bucket", "payload"])
        writer.writerows((str(i), "keep" if i % 2 == 0 else "drop", payload)
                         for i in range(60_000))
    edits = DiskEdits().updated([
        ((4, -1), None), ((NEW_ROW, 0), "999999"), ((NEW_ROW, 1), "keep"),
    ], cancel=Cancellation())
    selection = Selection(filters=(("bucket", "keep"),), sort_column="id",
                          descending=True, sort_types=(("id", "integer"),))

    class LowMemory(Cancellation):
        failures = 0

        @contextmanager
        def connection(self):
            try:
                with super().connection() as connection:
                    connection.execute("SET memory_limit='64MiB'")
                    yield connection
            except duckdb.OutOfMemoryException:
                self.failures += 1
                raise

    token = LowMemory()
    result = core.prepare_editable_result(source, selection, edits, cancel=token)
    try:
        assert token.failures == 1 and isinstance(result, wide.WideResult)
        expected = [NEW_ROW, *(i for i in range(59_998, -1, -2) if i != 4)]
        count = 0
        for count, (position, rid, values) in enumerate(result.iter_rows(cancel=token), 1):
            assert position == count - 1 and rid == expected[count - 1]
            assert values == (("999999", "keep", None) if rid == NEW_ROW
                              else (str(rid), "keep", payload))
        assert count == len(expected)
    finally:
        result.scratch.cleanup()


def test_read_editable_page_retries_and_cleans_owned_wide_view(tmp_path, monkeypatch):
    source = tmp_path / "source.csv"
    write_source(source, [(str(i), str(i), "keep", "x", "y") for i in range(10)])
    edits = {(4, -1): None, (NEW_ROW, 0): "100"}
    expected = core.read_editable_page(source, 2, Selection(), edits, cancel=Cancellation(), limit=20)
    paths = track_directories(monkeypatch, wide, tmp_path)
    token = InjectFailure(duckdb.OutOfMemoryException("allocation failure"))
    actual = core.read_editable_page(source, 2, Selection(), edits, cancel=token, limit=20)
    assert actual == expected
    assert paths and all(not path.exists() for path in paths)
    assert token.active is None


@pytest.mark.parametrize("save", [False, True], ids=["filtered-export", "whole-save-as"])
def test_atomic_csv_oom_retry_replaces_only_partial_output(tmp_path, monkeypatch, save):
    source, destination = tmp_path / "source.csv", tmp_path / "target.csv"
    fmt = CsvFormat(";", quote="^")
    write_source(source, [("0", None, "keep", "ёж\nline", "hidden"),
                          ("1", "", "drop", "second", "hidden"),
                          ("2", "NULL", "keep", "last", "hidden")], fmt)
    original = source.read_bytes()
    destination.write_bytes(b"old destination")
    destination.chmod(0o640)
    original_mode = destination.stat().st_mode & 0o777
    if os.name == "posix":
        assert original_mode == 0o640
    edits = {(0, 3): "edited;^", (2, -1): None, (NEW_ROW, 0): "100", (NEW_ROW, 2): "keep"}
    selection = Selection(filters=(("bucket", "keep"),), sort_column="id", descending=True,
                          visible_columns=("payload", "id"), column_order=("payload", "id"))
    outfmt = CsvFormat("\t", header=False, encoding="utf-16", quote="'")
    expected = tmp_path / "expected.csv"
    kwargs = {"selection": selection, "fmt": fmt, "output_format": outfmt, "save": save}
    count = core.export_edited_csv(source, expected, edits, core.file_revision(source), **kwargs)
    token, prepare, attempts = Cancellation(), core.write_wide_view, []

    def fail_after_partial(_cursor, output, *_args, **_kwargs):
        output.write_bytes(b"partial failed output")
        raise duckdb.OutOfMemoryException("allocation failure during fetch")

    def retry(*args):
        output = args[4]
        assert token.active is None and not output.exists()
        assert destination.read_bytes() == b"old destination"
        attempts.append(True)
        return prepare(*args)

    monkeypatch.setattr(core, "write_csv_rows", fail_after_partial)
    monkeypatch.setattr(core, "write_wide_view", retry)
    assert core.export_edited_csv(source, destination, edits, core.file_revision(source),
                                 cancel=token, **kwargs) == count
    assert attempts == [True] and destination.read_bytes() == expected.read_bytes()
    assert source.read_bytes() == original
    if save:
        assert destination.stat().st_mode & 0o777 == original_mode


@pytest.mark.parametrize("failure", ["cancel", "disk", "source"])
@pytest.mark.parametrize("save", [False, True])
def test_failed_csv_disk_retry_never_publishes_over_old_destination(tmp_path, monkeypatch, failure, save):
    source, destination = tmp_path / "source.csv", tmp_path / "target.csv"
    write_source(source, [("0", "a", "keep", "x", "y")])
    original, revision = source.read_bytes(), core.file_revision(source)
    destination.write_bytes(b"old destination")
    paths = track_directories(monkeypatch, core, tmp_path)
    token = InjectFailure(duckdb.OutOfMemoryException("allocation failure"))
    write = core.write_wide_view

    def interrupt(*args):
        count = write(*args)
        assert args[4].exists()
        if failure == "cancel":
            token.cancel()
        elif failure == "disk":
            raise OSError("disk full")
        else:
            source.write_bytes(original + b"\r\n")
        return count

    monkeypatch.setattr(core, "write_wide_view", interrupt)
    error = {"cancel": CancelledError, "disk": OSError, "source": ValueError}[failure]
    with pytest.raises(error):
        core.export_edited_csv(source, destination, {(0, 1): "edit"}, revision,
                               save=save, cancel=token)
    assert destination.read_bytes() == b"old destination"
    assert paths and all(not path.exists() for path in paths)
    if failure != "source":
        assert source.read_bytes() == original

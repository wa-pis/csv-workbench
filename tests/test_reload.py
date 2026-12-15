import csv
from concurrent.futures import CancelledError
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from csv_workbench import reload
from csv_workbench.core import Cancellation, CsvFormat, Selection, file_revision


def write_source(path, headers, rows, fmt=None):
    fmt = fmt or CsvFormat()
    with path.open("w", encoding=fmt.encoding or "utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=fmt.delimiter, quotechar=fmt.quote,
                            quoting=csv.QUOTE_NOTNULL)
        if fmt.header:
            writer.writerow(headers)
        writer.writerows(rows)


@pytest.mark.parametrize("header", [True, False])
def test_reload_keeps_explicit_format_unicode_null_empty_and_source(tmp_path, header):
    path = tmp_path / "source.csv"
    fmt = CsvFormat(delimiter=";", header=header, encoding="cp1251", quote="'")
    rows = [("001", "ёж;\nстрока"), ("002", None), ("003", ""), ("004", "NULL")]
    write_source(path, ["id", "value"], rows, fmt)
    before = path.read_bytes()
    revision, page, result, headers = reload.prepare_reload(
        path, Selection(), fmt, cancel=Cancellation(),
    )
    assert revision == file_revision(path)
    assert headers == (["id", "value"] if header else ["column0", "column1"])
    assert page == (headers, rows, False)
    assert result is None
    assert path.read_bytes() == before


def test_reload_sorts_entire_filtered_view_and_retains_source_identities(tmp_path):
    path = tmp_path / "source.csv"
    rows = [(f"{index:04}", "keep" if index % 2 else "other", f"note-{index}")
            for index in range(603)]
    write_source(path, ["id", "bucket", "note"], rows)
    selection = Selection(filters=(("bucket", "keep"),), sort_column="id", descending=True,
                          visible_columns=("id", "note"), column_order=("note",))
    revision, page, result, headers = reload.prepare_reload(
        path, selection, CsvFormat(), cancel=Cancellation(),
    )
    assert revision == file_revision(path)
    assert headers == ["id", "bucket", "note"]
    assert result is not None
    with result.scratch:
        assert page[0][1:] == ["note", "id"]
        assert page[1] == [(index, f"note-{index}", f"{index:04}")
                           for index in range(601, 201, -2)]
        assert page[2]
        assert result.page(200)[1] == [(index, f"note-{index}", f"{index:04}")
                                       for index in range(201, 0, -2)]
        assert not result.page(200)[2]


def test_reload_filtered_unsorted_view_keeps_ids_without_preparing_full_result(tmp_path):
    path = tmp_path / "source.csv"
    write_source(path, ["id", "value"], [("0", "hide"), ("1", "KEEP"), ("2", "keep")])
    _, page, result, _ = reload.prepare_reload(
        path, Selection(filters=(("value", "keep"),)), CsvFormat(), cancel=Cancellation(),
    )
    assert result is None
    assert page[0][1:] == ["id", "value"]
    assert page[1] == [(1, "1", "KEEP"), (2, "2", "keep")]


@pytest.mark.parametrize("selection", [
    Selection(filters=(("missing", ""),)),
    Selection(filters=(("missing", "needle"),)),
    Selection(exact_filters=(("missing", "equals", None),)),
    Selection(value_filters=(("missing", (None, "")),)),
    Selection(sort_column="missing"),
    Selection(sort_column="id", extra_sort=(("missing", False),)),
    Selection(extra_sort=(("missing", False),)),
    Selection(visible_columns=("missing",)),
    Selection(column_order=("missing",)),
    Selection(pinned_columns=("missing",)),
    Selection(column_types=(("missing", "integer", True),)),
])
def test_reload_rejects_missing_referenced_columns_including_metadata(tmp_path, selection):
    path = tmp_path / "source.csv"
    write_source(path, ["id"], [("001",)])
    with pytest.raises(ValueError, match="current view are missing: missing"):
        reload.prepare_reload(path, selection, CsvFormat(), cancel=Cancellation())
    assert path.read_text().splitlines() == ['"id"', '"001"']


@pytest.mark.parametrize("wide", [False, True])
def test_metadata_only_reload_has_no_extra_identity_column(tmp_path, wide):
    path = tmp_path / "source.csv"
    columns = ["id", "value"] + ([f"extra{index}" for index in range(2047)] if wide else [])
    rows = [("1", "42", *[f"v{index}" for index in range(len(columns) - 2)])]
    write_source(path, columns, rows)
    selection = Selection(pinned_columns=("id",), column_types=(("value", "integer", True),))
    _, page, result, headers = reload.prepare_reload(
        path, selection, CsvFormat(), cancel=Cancellation(),
    )
    try:
        assert headers == columns
        assert page == (headers, rows, False)
        assert (result is not None) is wide
    finally:
        if result is not None:
            result.scratch.cleanup()


def test_reload_rejects_missing_file_and_cancelled_request(tmp_path):
    path = tmp_path / "missing.csv"
    with pytest.raises(FileNotFoundError):
        reload.prepare_reload(path, Selection(), CsvFormat(), cancel=Cancellation())
    token = Cancellation()
    token.cancel()
    with pytest.raises(CancelledError):
        reload.prepare_reload(path, Selection(), CsvFormat(), cancel=token)


@pytest.mark.parametrize("failure", ["page", "revision", "missing", "cancel"])
def test_reload_cleans_prepared_result_on_page_error_revision_race_and_cancel(
    tmp_path, monkeypatch, failure,
):
    path = tmp_path / "source.csv"
    write_source(path, ["id"], [("1",)])
    token = Cancellation()

    class PreparedResult:
        def __init__(self):
            self.scratch = TemporaryDirectory(dir=tmp_path)
            (Path(self.scratch.name) / "result").write_text("prepared")

        def page(self, offset, *, cancel):
            if failure == "page":
                raise ValueError("broken prepared page")
            if failure == "revision":
                write_source(path, ["id"], [("external replacement",)])
            elif failure == "missing":
                path.unlink()
            else:
                token.cancel()
            return ["internal", "id"], [(0, "1")], False

    prepared = PreparedResult()
    directory = Path(prepared.scratch.name)
    monkeypatch.setattr(reload, "prepare_editable_result", lambda *a, **k: prepared)
    error = (CancelledError if failure == "cancel" else
             FileNotFoundError if failure == "missing" else ValueError)
    with pytest.raises(error):
        reload.prepare_reload(path, Selection(sort_column="id"), CsvFormat(), cancel=token)
    assert not directory.exists()


def test_reload_detects_replacement_during_streaming_page_read(tmp_path, monkeypatch):
    path = tmp_path / "source.csv"
    write_source(path, ["id"], [("original",)])
    read = reload.read_page

    def replace_after_read(*args, **kwargs):
        page = read(*args, **kwargs)
        replacement = tmp_path / "replacement.csv"
        write_source(replacement, ["id"], [("other",)])
        replacement.replace(path)
        return page

    monkeypatch.setattr(reload, "read_page", replace_after_read)
    with pytest.raises(ValueError, match="changed during reload"):
        reload.prepare_reload(path, Selection(), CsvFormat(), cancel=Cancellation())

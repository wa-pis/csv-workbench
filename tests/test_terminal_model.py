"""Read-only terminal document contracts, without importing Textual or Qt."""

import hashlib
import sys
from concurrent.futures import CancelledError
from dataclasses import replace

import pytest

from csv_workbench.core import Cancellation, CsvFormat
from csv_workbench.terminal_model import (
    MAX_COLUMNS,
    Document,
    Page,
    SourceChangedError,
    TableState,
    document_count,
    inspect_format,
    load_page,
    open_document,
    safe_text,
)


@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
def test_auto_format_and_source_values_are_shared(tmp_path, delimiter):
    path = tmp_path / ("values.tsv" if delimiter == "\t" else "values.csv")
    data = (
        delimiter.join(["id", "missing", "empty", "text"])
        + "\r\n"
        + delimiter.join(["0001", "", '""', '"ёж\n[red]NULL"'])
        + "\r\n"
        + delimiter.join(["0002", '""', "", "NULL"])
        + "\r\n"
    ).encode("utf-8")
    path.write_bytes(data)
    before = hashlib.sha256(path.read_bytes()).digest()
    preview = inspect_format(path)
    assert preview.path == path.resolve()
    assert preview.fmt.delimiter == delimiter
    document, page = open_document(path, preview.fmt)
    assert document.path.is_absolute()
    assert document.size_bytes == len(data)
    assert document.column_count == 4
    assert page.rows == (("0001", None, "", "ёж\n[red]NULL"), ("0002", "", None, "NULL"))
    assert preview.rows == page.rows
    assert document_count(document) == 2
    assert hashlib.sha256(path.read_bytes()).digest() == before


def test_manual_custom_delimiter_encoding_quote_and_headerless(tmp_path):
    path = tmp_path / "manual.csv"
    path.write_bytes("0001|^чай|кофе^\r0002|^две\nстроки^\r\n".encode("cp1251"))
    fmt = CsvFormat("|", False, "cp1251", "^")
    preview = inspect_format(path, fmt=fmt)
    assert preview.fmt == fmt
    document, page = open_document(path, fmt)
    assert page.columns == ("column0", "column1")
    assert page.rows == (("0001", "чай|кофе"), ("0002", "две\nстроки"))
    assert preview.rows == page.rows
    assert document_count(document) == 2


def test_page_boundaries_and_absolute_state_do_not_accumulate(tmp_path):
    path = tmp_path / "numbered.csv"
    path.write_text("id,v\n" + "".join(f"{i:08},v{i}\n" for i in range(1001)))
    document, page = open_document(path, CsvFormat())
    state = TableState(document, page)
    assert state.total is None
    assert len(page.rows) == 200 and page.has_more
    assert state.contains(199, 1) and not state.contains(200, 1)
    previous = page
    for row in [200, 400, 600, 800, 1000, 0, 999]:
        page = load_page(document, state.page_offset(row))
        state.set_page(page, row=row, column=1)
        assert state.contains(row, 1)
        assert page.rows[row - page.offset] == (f"{row:08}", f"v{row}")
        assert len(state.page.rows) <= 200
    assert state.total == 1001
    assert state.row == 999 and state.column == 1
    assert len(previous.rows) == 200
    assert state.clamp(-100, -1) == (0, 0)
    assert state.clamp(1_000_000, 99) == (1000, 1)


@pytest.mark.parametrize("width", [70, 2050])
def test_projection_crosses_column_window_without_full_result(tmp_path, width, monkeypatch):
    from csv_workbench import core

    path = tmp_path / "wide.csv"
    headers = [f"col{i:04}" for i in range(width)]
    path.write_text(
        ",".join(headers)
        + "\n"
        + "\n".join(",".join(f"r{row}c{column}" for column in range(width)) for row in range(3))
        + "\n"
    )

    def no_materialization(*args, **kwargs):
        raise AssertionError("viewing a projected page must not prepare a full result")

    monkeypatch.setattr(core, "prepare_result", no_materialization)
    monkeypatch.setattr(core, "prepare_editable_result", no_materialization)
    document, initial = open_document(path, CsvFormat())
    assert initial.columns == tuple(headers[:MAX_COLUMNS])
    assert all(len(row) == MAX_COLUMNS for row in initial.rows)
    assert initial.rows[2][63] == "r2c63"
    middle = load_page(document, 1, 64)
    assert middle.rows[0][0] == "r1c64"
    assert middle.column_offset == 64
    last_column = width - 1
    page = load_page(document, 0, TableState.column_offset(last_column))
    assert page.rows[-1][-1] == f"r2c{last_column}"
    assert len(page.columns) <= MAX_COLUMNS
    assert document_count(document) == 3


def test_pattern_filename_and_header_only(tmp_path):
    name = "literal[1].csv" if sys.platform == "win32" else "literal[1]*?.csv"
    path = tmp_path / name
    path.write_text("id,value\n")
    document, page = open_document(path, CsvFormat())
    assert document.path == path.resolve()
    assert page.columns == ("id", "value")
    assert page.rows == () and not page.has_more
    assert document_count(document) == 0
    state = TableState(document, page)
    assert state.total == 0 and state.clamp(9, 9) == (0, 1)


@pytest.mark.parametrize("width", [70, 2050])
def test_format_preview_retains_only_projected_cells(tmp_path, width):
    path = tmp_path / "wide-preview.csv"
    long_value = "я" * 10_000
    header = [f"col{i:04}" for i in range(width)]
    values = [long_value, *(f"v{i}" for i in range(1, width))]
    path.write_text(",".join(header) + "\n" + ",".join(values) + "\n", encoding="utf-8")
    before = path.read_bytes()
    preview = inspect_format(path)
    assert preview.columns == tuple(header)
    assert len(preview.rows) == 1
    assert len(preview.rows[0]) == MAX_COLUMNS
    assert preview.rows[0] == tuple(values[:MAX_COLUMNS])
    # Values remain exact data; the separately bounded render text is the only
    # place where long values are shortened.
    assert preview.rows[0][0] == long_value
    assert len(safe_text(preview.rows[0][0])) == 256
    assert path.read_bytes() == before


def test_format_preview_rejects_source_change_during_sampling(tmp_path, monkeypatch):
    import csv_workbench.terminal_model as model

    path = tmp_path / "preview.csv"
    path.write_text("id\n1\n")
    sample = model.read_format_sample

    def changing(*args, **kwargs):
        result = sample(*args, **kwargs)
        path.write_text("id\na different source revision\n")
        return result

    monkeypatch.setattr(model, "read_format_sample", changing)
    with pytest.raises(SourceChangedError, match="changed"):
        inspect_format(path)


def test_source_change_and_disappearance_never_publish_new_rows(tmp_path):
    path = tmp_path / "source.csv"
    path.write_text("id\n1\n2\n")
    document, page = open_document(path, CsvFormat())
    path.write_text("id\nchanged\n")
    with pytest.raises(SourceChangedError, match="changed"):
        load_page(document, 0)
    with pytest.raises(SourceChangedError, match="changed"):
        document_count(document)
    assert page.rows == (("1",), ("2",))
    path.unlink()
    with pytest.raises(SourceChangedError, match="unavailable"):
        load_page(document, 0)


def test_source_change_while_reading_is_rejected(tmp_path, monkeypatch):
    import csv_workbench.terminal_model as model

    path = tmp_path / "source.csv"
    path.write_text("id\n1\n")
    document, original = open_document(path, CsvFormat())
    read = model.read_page

    def changing(*args, **kwargs):
        result = read(*args, **kwargs)
        path.write_text("id\na different revision\n")
        return result

    monkeypatch.setattr(model, "read_page", changing)
    with pytest.raises(SourceChangedError, match="changed"):
        load_page(document, 0)
    assert original.rows == (("1",),)


@pytest.mark.parametrize("operation", ["inspect", "open", "page", "count"])
def test_already_cancelled_operations_do_not_start_read(tmp_path, monkeypatch, operation):
    import csv_workbench.terminal_model as model

    path = tmp_path / "source.csv"
    path.write_text("id\n1\n")
    document, _ = open_document(path, CsvFormat())
    token = Cancellation()
    token.cancel()

    def forbidden(*args, **kwargs):
        raise AssertionError("cancelled operation started backend I/O")

    monkeypatch.setattr(model, "read_format_sample", forbidden)
    monkeypatch.setattr(model, "read_columns", forbidden)
    monkeypatch.setattr(model, "read_page", forbidden)
    monkeypatch.setattr(model, "count_rows", forbidden)
    with pytest.raises(CancelledError):
        if operation == "inspect":
            inspect_format(path, token)
        elif operation == "open":
            open_document(path, CsvFormat(), token)
        elif operation == "page":
            load_page(document, 0, cancel=token)
        else:
            document_count(document, token)


def test_cancel_after_backend_result_is_not_published(tmp_path, monkeypatch):
    import csv_workbench.terminal_model as model

    path = tmp_path / "source.csv"
    path.write_text("id\n1\n")
    document, _ = open_document(path, CsvFormat())
    token = Cancellation()

    def late_result(*args, **kwargs):
        token.cancel()
        return ["id"], [("late",)], False

    monkeypatch.setattr(model, "read_page", late_result)
    with pytest.raises(CancelledError):
        load_page(document, 0, cancel=token)


def test_safe_rendering_is_literal_bounded_and_distinguishes_null():
    assert [safe_text(value) for value in [None, "", "NULL"]] == ["<NULL>", '""', "NULL"]
    assert safe_text("[red]ёж[/red]\n\t\r\x1b]0;title\x07\x9b\u202e") == (
        "[red]ёж[/red]\\n\\t\\r\\x1b]0;title\\x07\\x9b\\u202e"
    )
    value = "я" * 10_000_000
    assert safe_text(value) == "я" * 255 + "…"
    assert len(safe_text("\x00" * 1000)) == 256
    assert safe_text("x", 1) == "x"
    assert safe_text("xx", 1) == "…"
    with pytest.raises(ValueError):
        safe_text("text", 0)


@pytest.mark.parametrize("offset", [-1, None, True, 1.5])
def test_invalid_row_offsets_are_rejected(tmp_path, offset):
    path = tmp_path / "source.csv"
    path.write_text("id\n1\n")
    document, _ = open_document(path, CsvFormat())
    with pytest.raises(ValueError, match="row offset"):
        load_page(document, offset)


def test_state_rejects_unbounded_or_inconsistent_pages(tmp_path):
    document = Document(tmp_path, CsvFormat(), (0, 0, 0, 0, 0), ("id",), 0)
    state = TableState(document, Page(0, 0, ("id",), (("1",),), False))
    for invalid in [
        replace(state.page, rows=(("1",),) * 201),
        replace(state.page, columns=("id",) * 65),
        replace(state.page, rows=(("1", "extra"),)),
    ]:
        with pytest.raises(ValueError):
            state.set_page(invalid)

"""Read-only terminal document contracts, without importing Textual or Qt."""

import hashlib
import sys
from concurrent.futures import CancelledError
from csv import QUOTE_NOTNULL, writer
from dataclasses import replace

import pytest

from csv_workbench.core import Cancellation, CsvFormat, Selection
from csv_workbench.terminal_model import (
    MAX_COLUMNS,
    Document,
    Page,
    SourceChangedError,
    TableState,
    document_count,
    inspect_format,
    load_page,
    load_view_page,
    open_document,
    prepare_view,
    safe_text,
    view_count,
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


def test_full_csv_query_has_exact_total_and_pages_sorted_beyond_original_buffer(tmp_path):
    path = tmp_path / "query.csv"
    path.write_text(
        "id,tag\n" + "".join(f"{i:04},{'keep' if i >= 201 else 'skip'}\n" for i in range(703)),
        encoding="utf-8",
    )
    original = path.read_bytes()
    document, initial = open_document(path, CsvFormat())
    assert all(row[1] == "skip" for row in initial.rows)
    selection = Selection(filters=(("tag", "KEEP"),), sort_column="id", descending=True)
    view, first = prepare_view(document, selection)
    directory = view.result.path.parent
    try:
        assert view.document is document and view.selection == selection
        assert view.total == view_count(view) == 502
        assert first.rows[0] == ("0702", "keep")
        assert len(first.rows) == 200 and first.has_more
        middle = load_view_page(view, 200)
        last = load_view_page(view, 400)
        assert middle.rows[0] == ("0502", "keep")
        assert last.rows[-1] == ("0201", "keep")
        assert len(last.rows) == 102 and not last.has_more
        assert path.read_bytes() == original
    finally:
        view.close()
    assert not directory.exists()
    view.close()
    with pytest.raises(ValueError, match="closed"):
        load_view_page(view, 0)
    with pytest.raises(ValueError, match="closed"):
        view_count(view)


@pytest.mark.parametrize(
    "match_any, expected", [(False, ["0202"]), (True, ["0201", "0202", "0203"])]
)
def test_terminal_query_combines_unicode_literal_contains_conditions(tmp_path, match_any, expected):
    path = tmp_path / "unicode.csv"
    path.write_text(
        "id,text,tag\n"
        + "".join(f"{i:04},other,skip\n" for i in range(201))
        + "0201,ΟΣ,other\n0202,οσ,100%_\n0203,other,100%_\n0204,other,100xx\n",
        encoding="utf-8",
    )
    document, _ = open_document(path, CsvFormat())
    view, page = prepare_view(
        document,
        Selection(filters=(("text", "οσ"), ("tag", "%_")), match_any=match_any, sort_column="id"),
    )
    try:
        assert [row[0] for row in page.rows] == expected
        assert view_count(view) == len(expected)
    finally:
        view.close()


@pytest.mark.parametrize(
    "operator,value,expected",
    [
        ("equals", None, ["0201"]),
        ("equals", "", ["0202"]),
        ("equals", "NULL", ["0203"]),
        ("not_equals", None, ["0202", "0203", "0204"]),
        ("not_equals", "", ["0201", "0203", "0204"]),
    ],
)
def test_terminal_query_distinguishes_null_empty_and_literal_null(
    tmp_path, operator, value, expected
):
    path = tmp_path / "null.csv"
    path.write_text(
        "id,text,tag\n"
        + "".join(f"{i:04},prefix,skip\n" for i in range(201))
        + '0201,,keep\n0202,"",keep\n0203,NULL,keep\n0204,a,keep\n',
        encoding="utf-8",
    )
    document, _ = open_document(path, CsvFormat())
    view, page = prepare_view(
        document,
        Selection(
            filters=(("tag", "keep"),),
            exact_filters=(("text", operator, value),),
            sort_column="id",
        ),
    )
    try:
        assert [row[0] for row in page.rows] == expected
        assert view.total == len(expected)
    finally:
        view.close()


def test_terminal_query_multisort_stable_ties_and_string_order(tmp_path):
    path = tmp_path / "sorting.csv"
    path.write_text(
        'id,group,rank\n0001,b,3\n0002,a,2\n0003,a,10\n0004,a,2\n0005,a,\n0006,a,""\n',
        encoding="utf-8",
    )
    document, _ = open_document(path, CsvFormat())
    view, page = prepare_view(
        document,
        Selection(sort_column="group", extra_sort=(("rank", True),)),
    )
    try:
        assert [row[0] for row in page.rows] == ["0002", "0004", "0003", "0006", "0005", "0001"]
        assert page.rows[-3][2] == "" and page.rows[-2][2] is None
    finally:
        view.close()


def test_terminal_query_no_matches_and_reset_selection(tmp_path):
    path = tmp_path / "source.csv"
    path.write_text("id,label\n001,first\n002,last\n", encoding="utf-8")
    document, original = open_document(path, CsvFormat())
    empty, page = prepare_view(document, Selection(filters=(("label", "absent"),)))
    try:
        assert empty.total == 0 and page.rows == () and not page.has_more
        assert page.columns == document.columns
    finally:
        empty.close()
    reset, page = prepare_view(document, Selection())
    try:
        assert page == original and reset.total == 2
    finally:
        reset.close()


@pytest.mark.parametrize(
    "selection", [Selection(), Selection(sort_column="id"), Selection(filters=(("id", "x"),))]
)
def test_terminal_query_header_only_preserves_schema_and_zero_count(tmp_path, selection):
    path = tmp_path / "header-only.csv"
    path.write_text("id,label\n", encoding="utf-8")
    document, _ = open_document(path, CsvFormat())
    view, page = prepare_view(document, selection)
    try:
        assert view.total == view_count(view) == 0
        assert page.columns == ("id", "label") and page.rows == () and not page.has_more
        assert load_view_page(view, 1000).rows == ()
    finally:
        view.close()


def test_terminal_query_combines_contains_and_exact_under_or(tmp_path):
    path = tmp_path / "mixed.csv"
    path.write_text(
        'id,text,tag\n001,word,skip\n002,,skip\n003,"",skip\n004,other,KEEP\n', encoding="utf-8"
    )
    document, _ = open_document(path, CsvFormat())
    view, page = prepare_view(
        document,
        Selection(
            filters=(("tag", "keep"),), exact_filters=(("text", "equals", None),), match_any=True
        ),
    )
    try:
        assert [row[0] for row in page.rows] == ["002", "004"]
        assert view.total == 2
    finally:
        view.close()


def test_terminal_query_treats_quoted_unicode_identifiers_and_values_as_data(tmp_path):
    path = tmp_path / "quoted.csv"
    column = 'Поле"; SELECT 1 --'
    value = "'; DROP TABLE csv_data; --[red]%_"
    with path.open("w", encoding="utf-8", newline="") as handle:
        output = writer(handle, quoting=QUOTE_NOTNULL)
        output.writerows([("id", column), ("001", "other"), ("002", value), ("003", value)])
    document, _ = open_document(path, CsvFormat())
    view, page = prepare_view(
        document, Selection(exact_filters=((column, "equals", value),), sort_column=column)
    )
    try:
        assert page.columns == ("id", column)
        assert page.rows == (("002", value), ("003", value))
        assert view.total == 2
    finally:
        view.close()


@pytest.mark.parametrize(
    "descending, expected", [(False, ["003", "002", "001"]), (True, ["002", "003", "001"])]
)
def test_terminal_query_nulls_are_last_in_both_sort_directions(tmp_path, descending, expected):
    path = tmp_path / "null-sort.csv"
    path.write_text('id,text\n001,\n002,a\n003,""\n', encoding="utf-8")
    document, _ = open_document(path, CsvFormat())
    view, page = prepare_view(document, Selection(sort_column="text", descending=descending))
    try:
        assert [row[0] for row in page.rows] == expected
        assert page.rows[-1][1] is None
    finally:
        view.close()


def test_terminal_query_uses_custom_format_and_preserves_input(tmp_path):
    path = tmp_path / "custom.tsv"
    path.write_bytes("0001|^чай|кофе^\r0002|^две\nстроки^\r\n".encode("cp1251"))
    original = path.read_bytes()
    document, _ = open_document(path, CsvFormat("|", False, "cp1251", "^"))
    view, page = prepare_view(
        document,
        Selection(filters=(("column1", "СТРОКИ"),), sort_column="column0", descending=True),
    )
    try:
        assert page.rows == (("0002", "две\nстроки"),) and view.total == 1
        assert path.read_bytes() == original
    finally:
        view.close()


@pytest.mark.parametrize("width", [130, 2050])
def test_terminal_query_projects_column_windows_on_disk(tmp_path, width, monkeypatch):
    path = tmp_path / "wide-query.csv"
    columns = [f"col{i:04}" for i in range(width)]
    path.write_text(
        ",".join(columns)
        + "\n"
        + "\n".join(
            ",".join(f"{row:04}-{column:04}" for column in range(width)) for row in range(5)
        )
        + "\n",
        encoding="utf-8",
    )
    document, _ = open_document(path, CsvFormat())
    view, first = prepare_view(document, Selection(sort_column=columns[-1], descending=True))
    try:

        def no_full_page(*args, **kwargs):
            raise AssertionError("terminal query must project before retaining a page")

        monkeypatch.setattr(view.result, "page", no_full_page)
        assert view_count(view) == 5
        assert len(first.columns) == MAX_COLUMNS and first.rows[0][0] == "0004-0000"
        page = load_view_page(view, 2, TableState.column_offset(width - 1))
        assert len(page.columns) <= MAX_COLUMNS
        assert all(len(row) == len(page.columns) for row in page.rows)
        assert page.rows[0][-1] == f"0002-{width - 1:04}"
        assert page.rows[-1][-1] == f"0000-{width - 1:04}"
    finally:
        view.close()


@pytest.mark.parametrize(
    "selection",
    [
        Selection(filters=(("missing", "x"),)),
        Selection(exact_filters=(("missing", "equals", None),)),
        Selection(exact_filters=(("id", "like", "x"),)),
        Selection(exact_filters=(("id", ["equals"], "x"),)),
        Selection(sort_column="missing"),
        Selection(sort_column="id", extra_sort=(("id", True),)),
        Selection(extra_sort=(("id", True),)),
        Selection(sort_column="id", descending=1),
        Selection(match_any=1),
        Selection(filters=(("id", None),)),
        Selection(exact_filters=(("id", "equals", 1),)),
        Selection(visible_columns=("id",)),
        Selection(column_order=("id",)),
    ],
)
def test_terminal_query_rejects_invalid_state_before_preparing(tmp_path, monkeypatch, selection):
    import csv_workbench.terminal_model as model

    path = tmp_path / "source.csv"
    path.write_text("id\n1\n")
    document, _ = open_document(path, CsvFormat())

    def forbidden(*args, **kwargs):
        raise AssertionError("invalid selection scanned the source")

    monkeypatch.setattr(model, "prepare_result", forbidden)
    with pytest.raises(ValueError):
        prepare_view(document, selection)


@pytest.mark.parametrize("outcome", ["cancel", "revision", "page-error"])
def test_terminal_query_cleans_up_if_completed_result_cannot_be_published(
    tmp_path, monkeypatch, outcome
):
    import csv_workbench.terminal_model as model

    path = tmp_path / "source.csv"
    path.write_text("id\n1\n2\n", encoding="utf-8")
    document, _ = open_document(path, CsvFormat())
    token = Cancellation()
    prepare = model.prepare_result
    directories = []

    def finished(*args, **kwargs):
        result = prepare(*args, **kwargs)
        directories.append(result.path.parent)
        if outcome == "cancel":
            token.cancel()
        elif outcome == "revision":
            path.write_text("id\nnew revision\n", encoding="utf-8")
        return result

    def broken_page(*args, **kwargs):
        raise OSError("page failed")

    monkeypatch.setattr(model, "prepare_result", finished)
    if outcome == "page-error":
        monkeypatch.setattr(model, "load_view_page", broken_page)
    error = {"cancel": CancelledError, "revision": SourceChangedError, "page-error": OSError}[
        outcome
    ]
    with pytest.raises(error):
        prepare_view(document, Selection(sort_column="id"), token)
    assert directories and all(not directory.exists() for directory in directories)


def test_terminal_query_cancelled_before_preparation_does_no_backend_work(tmp_path, monkeypatch):
    import csv_workbench.terminal_model as model

    path = tmp_path / "source.csv"
    path.write_text("id\n1\n")
    document, _ = open_document(path, CsvFormat())
    token = Cancellation()
    token.cancel()

    def forbidden(*args, **kwargs):
        raise AssertionError("cancelled query started backend work")

    monkeypatch.setattr(model, "prepare_result", forbidden)
    with pytest.raises(CancelledError):
        prepare_view(document, Selection(), token)


def test_terminal_query_rejects_reads_after_source_change(tmp_path):
    path = tmp_path / "source.csv"
    path.write_text("id\n1\n2\n")
    document, _ = open_document(path, CsvFormat())
    view, page = prepare_view(document, Selection(sort_column="id", descending=True))
    try:
        path.write_text("id\nnew revision\n")
        with pytest.raises(SourceChangedError, match="changed"):
            load_view_page(view, 0)
        with pytest.raises(SourceChangedError, match="changed"):
            view_count(view)
        assert page.rows == (("2",), ("1",))
    finally:
        view.close()

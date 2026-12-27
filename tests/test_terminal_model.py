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
    find_in_document,
    inspect_format,
    load_distinct_page,
    load_page,
    load_view_page,
    open_document,
    prepare_distinct,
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
        Selection(visible_columns=()),
        Selection(visible_columns=("id", "id")),
        Selection(visible_columns=("missing",)),
        Selection(column_order=("id", "id")),
        Selection(column_order=("missing",)),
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


def test_visible_columns_keep_hidden_filters_sort_keys_and_full_csv_navigation(tmp_path):
    path = tmp_path / "projected.csv"
    path.write_text(
        "id,tag,text,rank\n"
        + "".join(f"{i:04},{'keep' if i >= 201 else 'skip'},value{i},{i:04}\n" for i in range(803)),
        encoding="utf-8",
    )
    document, _ = open_document(path, CsvFormat())
    selection = Selection(
        filters=(("tag", "keep"),),
        sort_column="rank",
        descending=True,
        visible_columns=("text", "id"),
        column_order=("text", "id"),
    )
    view, page = prepare_view(document, selection)
    try:
        assert view.columns == ("text", "id") and view.total == 602
        assert page.columns == view.columns and page.rows[0] == ("value802", "0802")
        state = TableState(document, page, total=view.total, view_columns=view.columns)
        assert state.columns == view.columns and state.clamp(9999, 9999) == (601, 1)
        last = load_view_page(view, 600)
        assert last.rows == (("value202", "0202"), ("value201", "0201"))
        assert view.selection == selection and document.columns == ("id", "tag", "text", "rank")
    finally:
        view.close()


@pytest.mark.parametrize("width", [130, 2050])
def test_projected_windows_use_visible_coordinates_for_narrow_and_wide(tmp_path, width):
    path = tmp_path / "columns.csv"
    names = tuple(f"c{i:04}" for i in range(width))
    path.write_text(
        ",".join(names)
        + "\n"
        + "\n".join(
            ",".join(f"{row:04}-{column:04}" for column in range(width)) for row in range(4)
        )
        + "\n",
        encoding="utf-8",
    )
    document, _ = open_document(path, CsvFormat())
    selection = Selection(
        sort_column=names[-1],
        descending=True,
        visible_columns=names[60:130],
        column_order=(names[129], names[64]),
    )
    view, first = prepare_view(document, selection)
    try:
        expected = (
            names[129],
            names[64],
            *(n for n in names[60:130] if n not in {names[129], names[64]}),
        )
        assert view.columns == expected and len(first.columns) == 64
        assert first.rows[0][0] == "0003-0129" and first.rows[0][1] == "0003-0064"
        page = load_view_page(view, 1, 64)
        assert page.columns == expected[64:] and len(page.columns) == 6
        assert page.rows[0] == tuple(f"0002-{int(name[1:]):04}" for name in expected[64:])
        state = TableState(document, page, total=4, row=1, column=69, view_columns=view.columns)
        assert state.clamp(1, width) == (1, 69) and state.contains(1, 69)
        assert find_in_document(document, selection, "0002-0129", (-1, -1), view=view) == (1, 0)
        assert find_in_document(document, selection, "0002-0129", (4, 70), False, view=view) == (
            1,
            0,
        )
        with pytest.raises(ValueError, match="column offset"):
            load_view_page(view, 0, 70)
    finally:
        view.close()


def test_find_covers_projected_full_view_in_both_directions_and_literal_unicode(tmp_path):
    path = tmp_path / "search.csv"
    path.write_text(
        "id,tag,text\n"
        + "".join(
            f"{i:04},{'keep' if i >= 201 else 'skip'},{'ΟΣ %_' if i in {205, 608} else 'other'}\n"
            for i in range(703)
        ),
        encoding="utf-8",
    )
    before = path.read_bytes()
    document, _ = open_document(path, CsvFormat())
    selection = Selection(
        filters=(("tag", "keep"),),
        sort_column="id",
        descending=True,
        visible_columns=("id", "text"),
        column_order=("text", "id"),
    )
    view, _ = prepare_view(document, selection)
    try:
        assert find_in_document(document, selection, "οσ", (-1, -1), view=view) == (94, 0)
        assert find_in_document(document, selection, "%_", (94, 0), view=view) == (497, 0)
        assert find_in_document(document, selection, "%_", (497, 0), view=view) is None
        assert find_in_document(document, selection, "%_", (view.total, 2), False, view=view) == (
            497,
            0,
        )
        assert find_in_document(document, selection, "οσ", (497, 0), False, view=view) == (94, 0)
        assert find_in_document(document, selection, "absent", (-1, -1), view=view) is None
        assert path.read_bytes() == before
    finally:
        view.close()
    # No prepared view still uses all source records, including unbuffered rows.
    assert find_in_document(document, Selection(), "%_", (-1, -1)) == (205, 2)


def test_find_ignores_hidden_columns_and_uses_column_window_beyond_64(tmp_path):
    path = tmp_path / "search-columns.csv"
    names = tuple(f"c{i}" for i in range(70))
    rows = [["other"] * 70 for _ in range(3)]
    rows[2][69] = "target"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer(handle).writerows([names, *rows])
    document, _ = open_document(path, CsvFormat())
    view, _ = prepare_view(document, Selection())
    try:
        assert find_in_document(document, Selection(), "target", (-1, -1), view=view) == (2, 69)
    finally:
        view.close()
    hidden = Selection(visible_columns=names[:2])
    view, _ = prepare_view(document, hidden)
    try:
        assert find_in_document(document, hidden, "target", (-1, -1), view=view) is None
    finally:
        view.close()


@pytest.mark.parametrize("width", [3, 2050])
def test_unique_counts_full_filtered_snapshot_and_keeps_null_empty_distinct(
    tmp_path, width, monkeypatch
):
    import csv_workbench.terminal_model as model

    path = tmp_path / "frequencies.csv"
    names = ["id", "tag", "value", *(f"extra{i}" for i in range(width - 3))]
    values = [None, "", "NULL", "ΟΣ", "οσ"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        output = writer(handle, quoting=QUOTE_NOTNULL)
        output.writerow(names)
        for i in range(211):
            output.writerow(
                [f"{i:04}", "keep" if i >= 201 else "skip", values[i % 5], *(["x"] * (width - 3))]
            )
    original = path.read_bytes()
    document, _ = open_document(path, CsvFormat())
    selection = Selection(
        filters=(("tag", "keep"),),
        sort_column="id",
        descending=True,
        visible_columns=("value", "id"),
        column_order=("value", "id"),
    )
    view, _ = prepare_view(document, selection)

    def no_rescan(*args, **kwargs):
        raise AssertionError("unique must reuse the accepted snapshot")

    monkeypatch.setattr(model, "prepare_result", no_rescan)
    distinct, page = prepare_distinct(document, selection, "value", view=view)
    directory = distinct.result.path.parent
    try:
        assert distinct.source_column == "value" and distinct.total == 5
        assert page.columns == ("Value", "Frequency")
        assert page.rows == (("", 2), ("NULL", 2), ("ΟΣ", 2), ("οσ", 2), (None, 2))
        assert all(isinstance(row[1], int) for row in page.rows)
        assert sum(row[1] for row in page.rows) == view.total == 10
        assert load_distinct_page(distinct, 0) == page
        assert path.read_bytes() == original
    finally:
        distinct.close()
        view.close()
    assert not directory.exists()
    distinct.close()
    with pytest.raises(ValueError, match="closed"):
        load_distinct_page(distinct, 0)


def test_unique_without_prepared_view_pages_all_values_beyond_buffer(tmp_path):
    path = tmp_path / "many-values.csv"
    path.write_text(
        "value\n" + "".join(f"v{i:04}\nv{i:04}\n" for i in range(503)), encoding="utf-8"
    )
    document, _ = open_document(path, CsvFormat())
    distinct, first = prepare_distinct(document, Selection(), "value")
    try:
        assert distinct.total == 503 and len(first.rows) == 200 and first.has_more
        assert first.rows[0] == ("v0000", 2)
        last = load_distinct_page(distinct, 400)
        assert len(last.rows) == 103 and not last.has_more
        assert last.rows[-1] == ("v0502", 2)
    finally:
        distinct.close()


def test_unique_empty_selection_preserves_result_schema(tmp_path):
    path = tmp_path / "empty.csv"
    path.write_text("id,value\n001,first\n")
    document, _ = open_document(path, CsvFormat())
    selection = Selection(filters=(("id", "absent"),), visible_columns=("value",))
    view, _ = prepare_view(document, selection)
    try:
        distinct, page = prepare_distinct(document, selection, "value", view=view)
        try:
            assert distinct.total == 0 and page.rows == () and not page.has_more
            assert page.columns == ("Value", "Frequency")
        finally:
            distinct.close()
    finally:
        view.close()


@pytest.mark.parametrize("operation", ["search", "unique"])
def test_search_and_unique_reject_changed_source_and_cancelled_requests(tmp_path, operation):
    path = tmp_path / "changed.csv"
    path.write_text("id,value\n001,text\n")
    document, _ = open_document(path, CsvFormat())
    selection = Selection(visible_columns=("value",))
    view, _ = prepare_view(document, selection)
    token = Cancellation()
    token.cancel()
    call = lambda: (
        find_in_document(document, selection, "text", (-1, -1), cancel=token, view=view)
        if operation == "search"
        else prepare_distinct(document, selection, "value", cancel=token, view=view)
    )
    try:
        with pytest.raises(CancelledError):
            call()
        path.write_text("id,value\n002,new revision\n")
        with pytest.raises(SourceChangedError):
            if operation == "search":
                find_in_document(document, selection, "text", (-1, -1), view=view)
            else:
                prepare_distinct(document, selection, "value", view=view)
    finally:
        view.close()


@pytest.mark.parametrize("outcome", ["cancel", "revision", "page-error"])
def test_unique_cleans_finished_result_if_initial_publication_fails(tmp_path, monkeypatch, outcome):
    import csv_workbench.terminal_model as model

    path = tmp_path / "late-distinct.csv"
    path.write_text("id\n1\n2\n")
    document, _ = open_document(path, CsvFormat())
    token = Cancellation()
    original = model.prepare_result
    directories = []

    def finished(*args, **kwargs):
        result = original(*args, **kwargs)
        directories.append(result.path.parent)
        if outcome == "cancel":
            token.cancel()
        elif outcome == "revision":
            path.write_text("id\nnew revision\n")
        return result

    monkeypatch.setattr(model, "prepare_result", finished)
    if outcome == "page-error":

        def broken(*args, **kwargs):
            raise OSError("frequency page failed")

        monkeypatch.setattr(model, "load_distinct_page", broken)
    error = {"cancel": CancelledError, "revision": SourceChangedError, "page-error": OSError}[
        outcome
    ]
    with pytest.raises(error):
        prepare_distinct(document, Selection(), "id", token)
    assert directories and all(not directory.exists() for directory in directories)


def test_search_and_unique_reject_mismatched_closed_or_hidden_views(tmp_path):
    path = tmp_path / "views.csv"
    path.write_text("id,value\n001,text\n")
    document, _ = open_document(path, CsvFormat())
    selection = Selection(visible_columns=("value",))
    view, _ = prepare_view(document, selection)
    try:
        with pytest.raises(ValueError, match="match"):
            find_in_document(document, Selection(), "text", (-1, -1), view=view)
        with pytest.raises(ValueError, match="visible"):
            prepare_distinct(document, selection, "id", view=view)
        with pytest.raises(ValueError, match="Enter text"):
            find_in_document(document, selection, "", (-1, -1), view=view)
        with pytest.raises(ValueError, match="anchor"):
            find_in_document(document, selection, "x", (0, 99), view=view)
    finally:
        view.close()
    with pytest.raises(ValueError, match="closed"):
        find_in_document(document, selection, "x", (-1, -1), view=view)


@pytest.mark.parametrize("outcome", ["cancel", "failure"])
def test_snapshot_unique_cleans_only_unpublished_result_after_grouping(
    tmp_path, monkeypatch, outcome
):
    import csv_workbench.terminal_model as model

    path = tmp_path / "snapshot.csv"
    path.write_text("id,value\n001,a\n002,a\n003,b\n")
    document, _ = open_document(path, CsvFormat())
    selection = Selection(visible_columns=("value",))
    view, _ = prepare_view(document, selection)
    original = model.write_distinct_result
    directories = []
    token = Cancellation()

    def finished(files, column, output, **kwargs):
        directories.append(output.parent)
        original(files, column, output, **kwargs)
        if outcome == "cancel":
            token.cancel()
        else:
            raise OSError("grouping completed but the caller failed")

    monkeypatch.setattr(model, "write_distinct_result", finished)
    try:
        with pytest.raises(CancelledError if outcome == "cancel" else OSError):
            prepare_distinct(document, selection, "value", token, view=view)
        assert directories and all(not directory.exists() for directory in directories)
        assert view.result.path.exists()
        assert load_view_page(view, 0).rows == (("a",), ("a",), ("b",))
    finally:
        view.close()

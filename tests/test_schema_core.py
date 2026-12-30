"""Logical columns keep whole-document data and patch identities across paths."""

from concurrent.futures import CancelledError

import pytest

from csv_workbench import core
from csv_workbench.change_review import review_changes
from csv_workbench.column_profile import profile_csv_column
from csv_workbench.column_values import column_values_page, prepare_column_values
from csv_workbench.completion import complete_values
from csv_workbench.core import Cancellation, CsvFormat, Selection, file_revision
from csv_workbench.edits import NEW_ROW, DiskEdits
from csv_workbench.paste import PasteData, preview_paste
from csv_workbench.replace import preview_replacement
from csv_workbench.search import SearchSpec
from csv_workbench.selection_range import VirtualRange, fill_range
from csv_workbench.transforms import TransformSpec, preview_transform
from csv_workbench.validation import validate_csv_values

DEFAULT_FORMAT = CsvFormat()
DEFAULT_SELECTION = Selection()


@pytest.fixture(params=[False, True], ids=["narrow", "wide"])
def forced_wide(request, monkeypatch):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if request.param else 2048)
    return request.param


def source(tmp_path, rows=None, *, fmt=DEFAULT_FORMAT):
    path = tmp_path / "source.csv"
    core.write_csv_records(
        ["id", "value", "note"], rows or [
            ("0", "2", None), ("1", "10", ""), ("2", "-1", "Å"), ("3", "2", "Ж"),
        ], path, fmt, Cancellation(),
    )
    return path


def change(edits, operation, **kwargs):
    return edits.schema_change(operation, headers=("id", "value", "note"),
                               cancel=Cancellation(), **kwargs).after


def read(path, edits, selection=DEFAULT_SELECTION, *, fmt=DEFAULT_FORMAT):
    headers, rows, more = core.read_editable_page(
        path, 0, selection, edits, fmt=fmt, cancel=Cancellation(), limit=2000,
    )
    assert not more
    return headers[1:], rows


def csv_records(path, *, fmt=DEFAULT_FORMAT):
    with path.open(encoding=fmt.encoding or "utf-8", newline="") as handle:
        return core.format_records((handle.read(), False), fmt.delimiter,
                                   quote=fmt.quote, nullable=True, limit=None)


def document(edits=None):
    edits = edits or DiskEdits()
    edits[(0, 1)] = "3"
    renamed = change(edits, "rename", column=1, name="Amount — сумма")
    duplicated = change(renamed, "duplicate", column=1, name="Copy")
    return change(duplicated, "delete", column=0)


def test_columns_preserve_unloaded_rows_edits_order_and_complete_save(tmp_path, forced_wide):
    original_rows = [(str(i), str(i), None if i % 2 else "") for i in range(801)]
    path = source(tmp_path, original_rows)
    original = path.read_bytes()
    edits = DiskEdits()
    edits[(700, 1)] = "900"
    edits[(501, -1)] = None
    edits[(NEW_ROW, 0)] = "inserted"
    edits[(NEW_ROW, 1)] = "850"
    baseline = edits.copy()
    renamed = change(edits, "rename", column=1, name="amount")
    duplicated = change(renamed, "duplicate", column=1, name="snapshot")
    added = change(duplicated, "add", name="new", default="Ω'\\\x00")
    current = change(added, "delete", column=0)
    current[(700, 0)] = "901"
    expected = [(i, "901" if i == 700 else str(i), None if i % 2 else "",
                 "900" if i == 700 else str(i), "Ω'\\\x00")
                for i in range(801) if i != 501]
    expected.append((NEW_ROW, "850", None, "850", "Ω'\\\x00"))
    headers, rows = read(path, current)
    assert headers == ["amount", "note", "snapshot", "new"]
    assert rows == expected

    selection = Selection(operator_filters=(("amount", "gt", "number", "795", None),),
                          sort_column="amount", descending=True,
                          sort_types=(("amount", "number"),), visible_columns=("snapshot",))
    # A completely projected/filtered view still refers to all original source IDs.
    _, projected = read(path, current, selection)
    oracle = sorted((row for row in expected if int(row[1]) > 795),
                    key=lambda row: (-int(row[1]), row[0]))
    assert projected == [(row[0], row[3]) for row in oracle]
    exported = tmp_path / "view.csv"
    core.export_edited_csv(path, exported, current, file_revision(path), selection)
    assert csv_records(exported) == [["snapshot"], *[[row[3]] for row in oracle]]

    saved = tmp_path / "saved.csv"
    destination, revision = core.save_csv(path, saved, current, file_revision(path))
    assert csv_records(destination) == [headers, *[list(row[1:]) for row in expected]]
    assert path.read_bytes() == original
    # A Save establishes a new on-disk revision but does not rebase old history.
    core.save_csv(destination, destination, baseline, revision, source=path)
    restored = csv_records(destination)
    assert restored[0] == ["id", "value", "note"]
    assert next(row for row in restored[1:] if row[0] == "700") == ["700", "900", ""]
    assert restored[-1] == ["inserted", "850", None]
    core.save_csv(destination, destination, current, file_revision(destination), source=path)
    assert csv_records(destination) == [headers, *[list(row[1:]) for row in expected]]


def test_schema_only_operations_use_effective_headers_without_cell_patches(tmp_path, forced_wide):
    path = source(tmp_path)
    edits = change(DiskEdits(), "rename", column=1, name="renamed")
    assert len(edits) == 0 and edits
    edits = change(edits, "add", name="empty", default="")
    headers, rows = read(path, edits)
    assert headers == ["id", "renamed", "note", "empty"]
    assert rows[0] == (0, "0", "2", None, "")
    result = core.prepare_editable_result(
        path, Selection(visible_columns=("empty",)), edits,
        distinct="empty", cancel=Cancellation(),
    )
    try:
        assert result.page(0)[1] == [("", 4)]
    finally:
        result.scratch.cleanup()


def test_whole_view_tools_resolve_renamed_duplicate_and_removed_columns(tmp_path, forced_wide):
    path = source(tmp_path)
    edits = document()
    amount = "Amount — сумма"
    selection = Selection(sort_column=amount, sort_types=((amount, "number"),),
                          column_types=((amount, "number", False),))
    values = prepare_column_values(path, selection, edits, "Copy", cancel=Cancellation())
    try:
        assert column_values_page(values, "", 0, cancel=Cancellation())[0] == [
            ("-1", 1), ("10", 1), ("2", 1), ("3", 1),
        ]
    finally:
        values.scratch.cleanup()
    assert complete_values(path, selection, edits, "Copy", "1", cancel=Cancellation()) == (["10"], False)
    validation = validate_csv_values(path, selection, edits, cancel=Cancellation())
    assert validation.rows == 4
    assert validation.errors == ((amount, 0),)
    profile = profile_csv_column(path, selection, edits, "Copy", kind="number")
    assert profile.rows == 4 and profile.total.value == "14"
    assert core.find_csv_cell(
        path, selection, edits, [amount, "note", "Copy"], "Ж", (0, 0), True,
        cancel=Cancellation(),
    ) == (1, 1)
    output = tmp_path / "document.json"
    assert core.export_text(path, output, selection, "JSON", edits=edits) == 4
    assert amount in output.read_text(encoding="utf-8")


def test_replace_fill_paste_and_transform_keep_positional_facade(tmp_path, forced_wide):
    path = source(tmp_path)
    edits = document()
    amount = "Amount — сумма"
    selection = Selection(sort_column=amount, sort_types=((amount, "number"),))
    plan = preview_replacement(
        path, selection, edits, "2", "22", search=SearchSpec("2", columns=("Copy",)),
        cancel=Cancellation(),
    )
    try:
        batch = plan.prepare(edits, cancel=Cancellation())
        assert batch.after.schema == edits.schema
        assert batch.after[(3, 2)] == "22"
        assert (3, 0) not in batch.after
    finally:
        plan.scratch.cleanup()
    filled = fill_range(path, selection, edits, VirtualRange(0, 1, ("Copy",)), "filled")
    assert filled.after[(2, 2)] == "filled"
    assert filled.after[(3, 2)] == "filled"
    data = PasteData((("pasted",),))
    paste = preview_paste(path, selection, edits, 0, ("Copy",), data, next_row_id=NEW_ROW)
    try:
        pasted, _ = paste.prepare(edits)
        assert pasted.after[(2, 2)] == "pasted"
    finally:
        paste.close()
    transform = preview_transform(path, selection, edits, ("Copy",), TransformSpec("add-prefix", "x"))
    try:
        transformed = transform.prepare(edits)
        try:
            assert transformed.after.schema == edits.schema
            assert transformed.after[(0, 2)] == "x3"
            assert transformed.after[(2, 2)] == "x-1"
            remapped = transformed.remap(edits)
            assert remapped.schema == edits.schema
        finally:
            transformed.close()
    finally:
        transform.close()


def test_new_column_default_on_inserted_rows_is_consistent(tmp_path, forced_wide):
    path = source(tmp_path)
    edits = DiskEdits()
    edits[(NEW_ROW, 0)] = "inserted"
    edits = change(edits, "add", name="default", default="default")
    assert read(path, edits)[1][-1] == (NEW_ROW, "inserted", None, None, "default")
    duplicated = change(edits, "duplicate", column=3, name="copy")
    duplicated[(NEW_ROW, 3)] = "changed"
    assert read(path, duplicated)[1][-1][-2:] == ("changed", "default")


def test_source_schema_mismatch_and_cancel_cannot_publish_output(tmp_path, forced_wide):
    path = source(tmp_path)
    edits = document()
    path.write_text("value,id,note\n2,0,x\n", encoding="utf-8")
    destination = tmp_path / "saved.csv"
    destination.write_text("keep this destination", encoding="utf-8")
    with pytest.raises(ValueError, match="schema changed"):
        core.export_edited_csv(path, destination, edits, file_revision(path))
    assert destination.read_text(encoding="utf-8") == "keep this destination"
    path = source(tmp_path)
    cancel = Cancellation()
    cancel.cancel()
    with pytest.raises(CancelledError):
        core.export_edited_csv(path, destination, edits, file_revision(path), cancel=cancel)
    assert destination.read_text(encoding="utf-8") == "keep this destination"


def test_cell_review_explicitly_rejects_schema_changes(tmp_path):
    path = source(tmp_path)
    before = DiskEdits()
    after = document()
    with pytest.raises(ValueError, match="Cell changes review is unavailable"):
        review_changes(path, after.schema.headers, before, after)
    # Saving does not make old physical cell addresses valid for the new schema.
    with pytest.raises(ValueError, match="Cell changes review is unavailable"):
        review_changes(path, after.schema.headers, after, after)


def test_empty_document_schema_changes_do_not_invent_data_rows(tmp_path, forced_wide):
    path = tmp_path / "empty.csv"
    core.write_csv_records(["id", "value", "note"], [], path, CsvFormat(), Cancellation())
    edits = change(DiskEdits(), "rename", column=1, name='SELECT "значение"')
    edits = change(edits, "duplicate", column=1, name="copy")
    edits = change(edits, "add", name="new", default="constant")
    edits = change(edits, "delete", column=0)
    assert read(path, edits) == (['SELECT "значение"', "note", "copy", "new"], [])
    destination = tmp_path / "saved.csv"
    core.save_csv(path, destination, edits, file_revision(path))
    assert csv_records(destination) == [['SELECT "значение"', "note", "copy", "new"]]
    assert complete_values(path, Selection(), edits, "new", "", cancel=Cancellation()) == ([], False)


def test_schema_save_avoids_full_payload_query_collection(tmp_path, monkeypatch):
    path = source(tmp_path)
    edits = document()

    def forbidden(*args, **kwargs):
        raise AssertionError("Schema Save must stream document order without a full-payload query")

    monkeypatch.setattr(core, "editable_query", forbidden)
    destination = tmp_path / "saved.csv"
    core.save_csv(path, destination, edits, file_revision(path))
    assert csv_records(destination)[1] == ["3", None, "3"]


@pytest.mark.parametrize("header", [True, False], ids=["header", "headerless"])
def test_unary_schema_save_retains_null_blank_record_and_quoted_empty(
    tmp_path, monkeypatch, forced_wide, header,
):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 0 if forced_wide else 2048)
    fmt = CsvFormat(header=header)
    path = tmp_path / "unary.csv"
    path.write_bytes((b'"a"\r\n' if header else b"") + b'\r\n""\r\n"x"\r\n')
    headers = core.read_columns(path, fmt=fmt)
    edits = DiskEdits().schema_change("rename", headers=headers, column=0,
                                    name="renamed", cancel=Cancellation()).after
    assert read(path, edits, fmt=fmt)[1] == [(0, None), (1, ""), (2, "x")]
    destination = tmp_path / "saved.csv"
    core.save_csv(path, destination, edits, file_revision(path), fmt=fmt)
    assert destination.read_bytes() == ((b'"renamed"\r\n' if header else b"")
                                        + b'\r\n""\r\n"x"\r\n')
    _, rows, more = core.read_page(destination, 0, fmt=fmt)
    assert rows == [(None,), ("",), ("x",)] and not more


@pytest.mark.parametrize("header", [True, False], ids=["header", "headerless"])
def test_delete_to_one_column_save_keeps_null_empty_and_all_rows(tmp_path, forced_wide, header):
    fmt = CsvFormat(header=header)
    path = tmp_path / "two.csv"
    core.write_csv_records(["a", "b"], [(None, "one"), ("", "two"), ("x", "three")],
                           path, fmt, Cancellation())
    headers = core.read_columns(path, fmt=fmt)
    edits = DiskEdits().schema_change("delete", headers=headers, column=1,
                                    cancel=Cancellation()).after
    destination = tmp_path / "saved.csv"
    core.save_csv(path, destination, edits, file_revision(path), fmt=fmt)
    assert destination.read_bytes() == ((b'"a"\r\n' if header else b"")
                                        + b'\r\n""\r\n"x"\r\n')
    _, rows, more = core.read_page(destination, 0, fmt=fmt)
    assert rows == [(None,), ("",), ("x",)] and not more


@pytest.mark.parametrize("fmt", [CsvFormat(delimiter=";"), CsvFormat(delimiter="\t", quote="'")])
def test_schema_save_preserves_format_and_null_empty(tmp_path, forced_wide, fmt):
    path = source(tmp_path, fmt=fmt)
    edits = change(DiskEdits(), "rename", column=2, name="Примечание")
    edits = change(edits, "duplicate", column=2, name="copy")
    destination = tmp_path / "saved.csv"
    core.save_csv(path, destination, edits, file_revision(path), fmt=fmt)
    records = csv_records(destination, fmt=fmt)
    assert records[0] == ["id", "value", "Примечание", "copy"]
    assert records[1][-2:] == [None, None]
    assert records[2][-2:] == ["", ""]

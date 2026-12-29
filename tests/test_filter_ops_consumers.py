import csv
from concurrent.futures import CancelledError
from dataclasses import replace

import pytest

from csv_workbench import core, wide
from csv_workbench.column_values import column_values_page, prepare_column_values
from csv_workbench.core import (
    Cancellation,
    Selection,
    export_csv,
    export_edited_csv,
    file_revision,
    find_csv_cell,
    format_records,
    prepare_editable_result,
    prepare_result,
    read_editable_page,
    read_page,
    save_csv,
)
from csv_workbench.edits import NEW_ROW, DiskEdits


def source_csv(tmp_path, rows, headers=("id", "key", "bucket", "note")):
    source = tmp_path / "source.csv"
    with source.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, quoting=csv.QUOTE_NOTNULL)
        writer.writerow(headers)
        writer.writerows(rows)
    return source


def read_records(source):
    return format_records((source.read_text(encoding="utf-8"), False), ",", limit=None, nullable=True)


@pytest.mark.parametrize("forced_wide", [False, True])
def test_validation_aggregate_and_replacement_share_edited_operator_view(
    tmp_path, monkeypatch, forced_wide,
):
    from csv_workbench.replace import preview_replacement
    from csv_workbench.selection_range import VirtualRange, aggregate_range
    from csv_workbench.validation import validate_csv_values

    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if forced_wide else 1000)
    source = source_csv(tmp_path, [
        *((str(i), str(i), "hit", "7") for i in range(1201)),
        ("excluded", "1300", "hide", "invalid"),
    ])
    before = source.read_bytes()
    edits = {(0, 1): "1205", (1200, 3): None}
    selection = Selection(
        filters=(("bucket", "hit"),), sort_column="key", descending=True,
        sort_types=(("key", "integer"),), visible_columns=("id", "note"),
        column_types=(("note", "integer", False),),
        operator_filters=(("key", "between", "integer", "1200", "1300"),),
    )
    validation = validate_csv_values(source, selection, edits, cancel=Cancellation())
    assert validation.rows == 2 and validation.errors == (("note", 1),)
    aggregates = aggregate_range(source, selection, edits, VirtualRange(0, 1, ("note",)))
    assert (aggregates.count, aggregates.nulls, aggregates.numeric, aggregates.total) == (2, 1, 1, 7)
    plan = preview_replacement(source, selection, edits, "7", "replacement")
    try:
        assert plan.cells == plan.occurrences == 1
        assert list(plan.iter_changes(cancel=Cancellation())) == [((0, 3), "7", "replacement")]
    finally:
        plan.scratch.cleanup()
    assert edits == {(0, 1): "1205", (1200, 3): None}
    assert source.read_bytes() == before


@pytest.mark.parametrize("forced_wide", [False, True])
@pytest.mark.parametrize("match_any,expected", [(False, []), (True, ["0", "1", "3"])])
def test_mixed_legacy_new_rules_share_group_and_value_lists_remain_and(
    tmp_path, monkeypatch, forced_wide, match_any, expected,
):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if forced_wide else 1000)
    rows = [("0", "1", "keep", "Alpha"), ("1", "2", "keep", "Beta"),
            ("2", "3", "drop", "Alpha"), ("3", "invalid", "keep", None),
            ("4", None, "keep", "NULL"), ("5", "", "keep", "")]
    source = source_csv(tmp_path, rows)
    before = source.read_bytes()
    selection = Selection(
        filters=(("note", "alpha"),), exact_filters=(("id", "equals", "3"),),
        operator_filters=(("key", "gt", "integer", "1", None),), match_any=match_any,
        value_filters=(("bucket", ("keep",)),), visible_columns=("id",),
        # Explicit filter kind remains independent of both metadata types.
        sort_types=(("key", "date"),), column_types=(("key", "boolean", False),),
    )
    assert selection.filter_columns == {"id", "note", "key", "bucket"}
    assert read_page(source, 0, selection)[1] == [(identifier,) for identifier in expected]
    staged = prepare_result(source, selection)
    with staged.scratch:
        assert staged.page(0) == (["id"], [(identifier,) for identifier in expected], False)
    edited = prepare_editable_result(source, selection, {}, cancel=Cancellation())
    with edited.scratch:
        assert [row[1] for row in edited.page(0)[1]] == expected
    destination = tmp_path / "view.csv"
    assert export_csv(source, destination, selection) == len(expected)
    assert read_records(destination) == [["id"], *([identifier] for identifier in expected)]
    assert source.read_bytes() == before


@pytest.mark.parametrize("forced_wide", [False, True])
def test_legacy_null_safe_not_equals_is_preserved_alongside_new_comparisons(
    tmp_path, monkeypatch, forced_wide,
):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if forced_wide else 1000)
    source = source_csv(tmp_path, [(str(i), value, "keep", "") for i, value in enumerate(
        [None, "", "NULL", "other"])])
    legacy = Selection(exact_filters=(("key", "not_equals", "NULL"),))
    modern = Selection(operator_filters=(("key", "not_equals", "text", "NULL", None),))
    assert [row[0] for row in read_page(source, 0, legacy)[1]] == ["0", "1", "3"]
    assert [row[0] for row in read_page(source, 0, modern)[1]] == ["1", "3"]
    combined = replace(modern, exact_filters=legacy.exact_filters, match_any=True)
    assert [row[0] for row in read_page(source, 0, combined)[1]] == ["0", "1", "3"]


@pytest.mark.parametrize("forced_wide", [False, True])
@pytest.mark.parametrize("disk", [False, True])
def test_effective_unloaded_inserted_deleted_rows_hidden_sort_export_save_and_undo(
    tmp_path, monkeypatch, forced_wide, disk,
):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if forced_wide else 1000)
    rows = [(str(i), str(1001 - i), "keep", f"row {i}") for i in range(1001)]
    source = source_csv(tmp_path, rows)
    before = source.read_bytes()
    changes = {(0, 1): "500", (999, 1): "150", (998, 1): "200", (998, 2): "drop",
               (500, -1): None, (NEW_ROW, 0): "new", (NEW_ROW, 1): "150",
               (NEW_ROW, 2): "keep", (NEW_ROW, 3): "new note"}
    edits = DiskEdits().updated(changes.items(), cancel=Cancellation()) if disk else changes
    selection = Selection(
        filters=(("bucket", "keep"),),
        operator_filters=(("key", "between", "integer", "100", "900"),),
        sort_column="key", sort_types=(("key", "integer"),), extra_sort=(("id", True),),
        visible_columns=("id",), pinned_columns=("id",),
    )
    effective = []
    for rid, original in enumerate(rows):
        if rid == 500:
            continue
        row = [changes.get((rid, column), cell) for column, cell in enumerate(original)]
        effective.append((rid, row))
    effective.append((NEW_ROW, ["new", "150", "keep", "new note"]))
    expected = [(rid, row) for rid, row in effective if row[2] == "keep" and 100 <= int(row[1]) <= 900]
    expected.sort(key=lambda item: item[1][0], reverse=True)
    expected.sort(key=lambda item: int(item[1][1]))
    expected_ids = [row[0] for _, row in expected]
    result = prepare_editable_result(source, selection, edits, cancel=Cancellation())
    scratch = result.path.parent
    with result.scratch:
        assert [row[1] for row in result.page(0)[1]] == expected_ids[:200]
        assert [row[1] for row in result.page(600)[1]] == expected_ids[600:800]
        assert [row[1] for row in result.page(800)[1]] == expected_ids[800:]
    assert not scratch.exists()
    assert [row[1] for row in read_editable_page(source, 600, selection, edits,
                                               cancel=Cancellation())[1]] == expected_ids[600:800]
    exported = tmp_path / "view.csv"
    assert export_edited_csv(source, exported, edits, file_revision(source), selection) == len(expected)
    assert read_records(exported) == [["id"], *([identifier] for identifier in expected_ids)]
    saved = tmp_path / "saved.csv"
    save_csv(source, saved, edits, file_revision(source))
    assert read_records(saved) == [["id", "key", "bucket", "note"], *[row for _, row in effective]]
    original = prepare_editable_result(source, selection, {}, cancel=Cancellation())
    with original.scratch:
        assert original.page(0)[1][0][1] == "901"
        assert all(row[1] != "new" for row in original.page(0)[1])
    assert source.read_bytes() == before


@pytest.mark.parametrize("forced_wide", [False, True])
def test_distinct_value_choices_and_find_use_current_effective_filtered_selection(
    tmp_path, monkeypatch, forced_wide,
):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if forced_wide else 1000)
    source = source_csv(tmp_path, [
        ("0", "1", "keep", "hidden hit"), ("1", "1.0", "keep", "plain"),
        ("2", "2", "keep", "deleted hit"), ("3", "2", "keep", "hit"),
        ("4", "2", "drop", "excluded hit"), ("5", None, "keep", "null hit"),
        ("6", "", "keep", "empty hit"), ("7", "invalid", "keep", "invalid hit"),
    ])
    before = source.read_bytes()
    edits = DiskEdits().updated({
        (0, 1): "3", (1, 3): "edited HIT", (2, -1): None,
        (NEW_ROW, 0): "new", (NEW_ROW, 1): "2", (NEW_ROW, 2): "keep", (NEW_ROW, 3): "new hit",
    }.items(), cancel=Cancellation())
    selection = Selection(
        filters=(("bucket", "keep"),),
        operator_filters=(("key", "between", "number", "1", "2"),),
        visible_columns=("id", "note"), sort_column="id", descending=True,
    )
    distinct = prepare_editable_result(source, selection, edits, distinct="key", cancel=Cancellation())
    with distinct.scratch:
        assert distinct.page(0) == (["Value", "Frequency"], [("1.0", 1), ("2", 2)], False)
    choices_selection = replace(selection, value_filters=(("key", ("1.0",)),))
    choices = prepare_column_values(source, choices_selection, edits, "key", cancel=Cancellation())
    with choices.scratch:
        assert column_values_page(choices, "", 0, cancel=Cancellation()) == ([("1.0", 1), ("2", 2)], False)
    for cached in (False, True):
        result = prepare_editable_result(source, selection, edits, cancel=Cancellation()) if cached else None
        try:
            arguments = source, selection, edits, ("id", "note"), "hit"
            assert find_csv_cell(*arguments, (-1, -1), True, cancel=Cancellation(), result=result) == (0, 1)
            assert find_csv_cell(*arguments, (0, 1), True, cancel=Cancellation(), result=result) == (1, 1)
            assert find_csv_cell(*arguments, (1, 1), True, cancel=Cancellation(), result=result) == (2, 1)
            assert find_csv_cell(*arguments, (2, 1), True, cancel=Cancellation(), result=result) is None
        finally:
            if result is not None:
                result.scratch.cleanup()
    assert source.read_bytes() == before


@pytest.mark.parametrize("forced_wide", [False, True])
@pytest.mark.parametrize("kind,operator,value,upper,expected", [
    ("number", "between", "1.0000000000000000000000000001", "1.0000000000000000000000000002", ["0", "1"]),
    ("text", "contains", "οσ it", None, ["2", "4"]),
    ("text", "not_contains", "οσ it", None, ["0", "1", "3", "6"]),
    ("number", "is_null", None, None, ["5"]), ("date", "is_empty", None, None, ["6"]),
])
def test_staged_direct_and_wide_unicode_null_and_exact_decimal_parity(
    tmp_path, monkeypatch, forced_wide, kind, operator, value, upper, expected,
):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if forced_wide else 1000)
    values = ["1.0000000000000000000000000001", "1.0000000000000000000000000002", "ΟΣ İt",
              "Ος it", "οσ IT", None, ""]
    source = source_csv(tmp_path, [(str(i), cell, "keep", "") for i, cell in enumerate(values)])
    selection = Selection(operator_filters=(("key", operator, kind, value, upper),), visible_columns=("id",))
    assert read_page(source, 0, selection)[1] == [(identifier,) for identifier in expected]
    result = prepare_result(source, selection)
    with result.scratch:
        assert result.page(0)[1] == [(identifier,) for identifier in expected]


@pytest.mark.parametrize("forced_wide", [False, True])
def test_unknown_operator_column_fails_without_overwriting_output_or_source(
    tmp_path, monkeypatch, forced_wide,
):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if forced_wide else 1000)
    source = source_csv(tmp_path, [("0", "2", "keep", "")])
    before = source.read_bytes()
    output = tmp_path / "output.csv"
    output.write_text("existing destination")
    selection = Selection(operator_filters=(("missing", "is_null", "text", None, None),))
    operations = [lambda: read_page(source, 0, selection), lambda: prepare_result(source, selection),
                  lambda: prepare_editable_result(source, selection, {}, cancel=Cancellation()),
                  lambda: prepare_result(source, selection, distinct="key"),
                  lambda: export_csv(source, output, selection)]
    for operation in operations:
        with pytest.raises(ValueError, match="Unknown CSV column: missing"):
            operation()
    assert source.read_bytes() == before
    assert output.read_text() == "existing destination"


@pytest.mark.parametrize("forced_wide", [False, True])
@pytest.mark.parametrize("operation", ["prepare", "choices", "export"])
def test_cancellation_cleans_scratch_preserves_source_and_allows_retry(
    tmp_path, monkeypatch, forced_wide, operation,
):
    import tempfile

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if forced_wide else 1000)
    source = source_csv(tmp_path, [(str(i), str(i), "keep", "") for i in range(500)])
    before = source.read_bytes()
    output = tmp_path / "output.csv"
    output.write_text("previous output")
    selection = Selection(operator_filters=(("key", "gte", "integer", "100", None),))
    token = Cancellation()
    with monkeypatch.context() as patch:
        if forced_wide:
            original = wide.effective_rows

            def cancel_after_two(*args, **kwargs):
                for index, record in enumerate(original(*args, **kwargs)):
                    if index == 2:
                        token.cancel()
                    yield record

            patch.setattr(wide, "effective_rows", cancel_after_two)
        else:
            original = core.filter_clause

            def cancel_after_predicate(*args, **kwargs):
                result = original(*args, **kwargs)
                token.cancel()
                return result

            patch.setattr(core, "filter_clause", cancel_after_predicate)
        with pytest.raises(CancelledError):
            if operation == "prepare":
                prepare_result(source, selection, cancel=token)
            elif operation == "choices":
                prepare_column_values(source, selection, {}, "key", cancel=token)
            else:
                export_edited_csv(source, output, {}, file_revision(source), selection, cancel=token)
    assert token.cancelled and not list(scratch.iterdir())
    assert output.read_text() == "previous output"
    assert source.read_bytes() == before
    result = prepare_result(source, selection)
    with result.scratch:
        assert result.page(0)[1][0] == ("100", "100", "keep", "")

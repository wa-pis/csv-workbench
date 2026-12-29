import csv
from concurrent.futures import CancelledError
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from csv_workbench import core, wide
from csv_workbench.core import (
    Cancellation,
    Selection,
    export_csv,
    export_edited_csv,
    file_revision,
    format_records,
    prepare_editable_result,
    prepare_result,
    read_editable_page,
    read_page,
    save_csv,
)
from csv_workbench.edits import NEW_ROW, DiskEdits
from csv_workbench.sort_types import SORT_TYPES, parse_sort_types


def source_csv(tmp_path, rows, headers=("id", "key", "bucket")):
    source = tmp_path / "source.csv"
    with source.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, quoting=csv.QUOTE_NOTNULL)
        writer.writerow(headers)
        writer.writerows(rows)
    return source


def read_records(source):
    return format_records((source.read_text(encoding="utf-8"), False), ",", limit=None, nullable=True)


VALUES = {
    "integer": ["10", "2", "002", "-3", "+0", "0", "9007199254740993",
                "9007199254740992", "9" * 60, "-" + "9" * 60, "1.5", " NaN",
                "ёж", "Ω", "", None],
    "number": ["10", "2", "002.00", "-3.5e1", "+0", "-0.0", "9.1E-3",
               "9007199254740993", "9007199254740992", "1.0000000000000000000000000002",
               "1.0000000000000000000000000001", ".1", "1.", "1e-999999999999999",
               "NaN", "Infinity", "1e309", " 2", "ёж", "Ω", "", None],
    "date": ["2024-02-29", "2023-12-31", "0001-01-01", "9999-12-31", "2024-02-29",
             "2023-02-29", "0000-01-01", "2024-2-01", "2024-01-01T00:00:00", "ёж", "Ω",
             "", None],
    "boolean": ["TRUE", "false", "True", "FALSE", "true", "False", "1", "0", " true",
                "ёж", "Ω", "", None],
}


def expected_values(kind, values, descending):
    # Deliberately independent of sort_types SQL and validation helpers.
    if kind == "integer":
        valid = [value for value in values if value is not None
                 and value.lstrip("+-").isascii() and value.lstrip("+-").isdigit()]
        key = int
    elif kind == "number":
        invalid = {"NaN", "Infinity", "1e309", " 2", "ёж", "Ω", "", None}
        valid = [value for value in values if value not in invalid]
        key = Decimal
    elif kind == "date":
        valid = [value for value in values if value in {
            "2024-02-29", "2023-12-31", "0001-01-01", "9999-12-31"}]
        key = str
    else:
        valid = [value for value in values if value is not None
                 and value.lower() in ("true", "false")]
        key = lambda value: value.lower() == "true"
    invalid = [value for value in values if value is not None and value != "" and value not in valid]
    return sorted(valid, key=key, reverse=descending) + sorted(invalid) + ["", None]


@pytest.mark.parametrize("kind", VALUES)
@pytest.mark.parametrize("descending", [False, True])
@pytest.mark.parametrize("forced_wide", [False, True])
def test_modes_directions_groups_raw_values_and_full_export(
    tmp_path, monkeypatch, kind, descending, forced_wide,
):
    if forced_wide:
        monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1)
    values = VALUES[kind]
    source = source_csv(tmp_path, [(str(i), value, "keep") for i, value in enumerate(values)]
                        + [("excluded", "-999", "drop")])
    before = source.read_bytes()
    selection = Selection(filters=(("bucket", "keep"),), sort_column="key",
                          descending=descending, visible_columns=("id", "key"),
                          sort_types=(("key", kind),))
    ordered = expected_values(kind, values, descending)
    # Duplicate equal strings and equal typed values must retain original identity.
    positions = {}
    for i, value in enumerate(values):
        positions.setdefault(value, []).append(str(i))
    expected = [(positions[value].pop(0), value) for value in ordered]
    assert read_page(source, 0, selection)[1] == expected
    result = prepare_result(source, selection)
    with result.scratch:
        assert result.page(0) == (["id", "key"], expected, False)
    output = tmp_path / "export.csv"
    assert export_csv(source, output, selection) == len(values)
    assert read_records(output) == [["id", "key"], *map(list, expected)]
    assert source.read_bytes() == before


@pytest.mark.parametrize("forced_wide", [False, True])
def test_text_default_retains_raw_lexical_order_and_ignores_validation(tmp_path, monkeypatch, forced_wide):
    if forced_wide:
        monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1)
    source = source_csv(tmp_path, [(str(i), value, "keep") for i, value in enumerate(
        ["10", "2", "002", "", None, "Ω", "ёж"])])
    selection = Selection(sort_column="key", visible_columns=("key",),
                          column_types=(("key", "integer", False),))
    assert selection == replace(selection, column_types=())
    assert read_page(source, 0, selection)[1] == [(v,) for v in ["", "002", "10", "2", "Ω", "ёж", None]]
    typed = replace(selection, sort_types=(("key", "integer"),))
    assert typed != selection
    assert read_page(source, 0, typed)[1] == [(v,) for v in ["2", "002", "10", "Ω", "ёж", "", None]]


@pytest.mark.parametrize("forced_wide", [False, True])
@pytest.mark.parametrize("disk", [False, True])
def test_whole_filtered_edited_view_hidden_multikey_source_order_save_and_undo(
    tmp_path, monkeypatch, forced_wide, disk,
):
    if forced_wide:
        monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1)
    rows = [(str(i), str(1001 - i), "keep") for i in range(1001)]
    rows[1] = ("1", "0002", "keep")
    rows[2] = ("2", "2", "keep")
    source = source_csv(tmp_path, rows)
    before = source.read_bytes()
    changes = {(0, 1): "3", (999, 1): "-1", (998, 2): "drop", (997, -1): None,
               (NEW_ROW, 0): "new", (NEW_ROW, 1): "002", (NEW_ROW, 2): "keep"}
    edits = DiskEdits().updated(changes.items(), cancel=Cancellation()) if disk else changes
    selection = Selection(filters=(("bucket", "keep"),), sort_column="key",
                          extra_sort=(("id", True),), visible_columns=("id",),
                          sort_types=(("key", "integer"), ("id", "text")),
                          pinned_columns=("id",))
    effective = [(rid, list(row)) for rid, row in enumerate(rows) if rid not in (997, 998)]
    for rid, row in effective:
        row[1] = changes.get((rid, 1), row[1])
    effective.append((NEW_ROW, ["new", "002", "keep"]))
    expected = sorted(effective, key=lambda item: item[0])
    expected.sort(key=lambda item: item[1][0], reverse=True)
    expected.sort(key=lambda item: int(item[1][1]))
    expected_ids = [row[0] for _, row in expected]
    result = prepare_editable_result(source, selection, edits, cancel=Cancellation())
    with result.scratch:
        assert [row[1] for row in result.page(0)[1]] == expected_ids[:200]
        assert [row[1] for row in result.page(800)[1]] == expected_ids[800:1000]
        assert result.page(1000)[1] == []
    assert [row[1] for row in read_editable_page(source, 800, selection, edits,
                                               cancel=Cancellation())[1]] == expected_ids[800:1000]
    exported = tmp_path / "view.csv"
    assert export_edited_csv(source, exported, edits, file_revision(source), selection) == len(expected)
    assert read_records(exported) == [["id"], *([identifier] for identifier in expected_ids)]
    saved = tmp_path / "saved.csv"
    save_csv(source, saved, edits, file_revision(source))
    saved_rows = [row for _, row in sorted(effective, key=lambda item: item[0])]
    # Save includes rows excluded by the current filter, unlike view export.
    saved_rows.insert(998 - 1, ["998", str(1001 - 998), "drop"])
    assert read_records(saved) == [["id", "key", "bucket"], *saved_rows]
    assert source.read_bytes() == before
    # An immutable old snapshot (Undo) reorders from original keys without rewriting source.
    original = prepare_editable_result(source, selection, {}, cancel=Cancellation())
    with original.scratch:
        assert original.page(0)[1][0][1] == "1000"


def test_exact_number_extreme_exponents_and_equivalent_ties(tmp_path):
    values = ["0e9999999999999999999999999999", "1e-99999999999999999999999999",
              "-1e-999999999999999999999999999", "1.0000000000000000000000000001",
              "1.0000000000000000000000000002", "1", "01.0", "-1.01", "-1.001",
              "-1.0001", "-0", "+0.000e-9", "1.2", "1.201", "1.1999"]
    source = source_csv(tmp_path, [(str(i), value, "keep") for i, value in enumerate(values)])
    ascending = [7, 8, 9, 2, 0, 10, 11, 1, 5, 6, 3, 4, 14, 12, 13]
    descending = [13, 12, 14, 4, 3, 5, 6, 1, 0, 10, 11, 2, 9, 8, 7]
    for reverse, expected in ((False, ascending), (True, descending)):
        selection = Selection(sort_column="key", descending=reverse, sort_types=(("key", "number"),))
        assert [int(row[0]) for row in read_page(source, 0, selection)[1]] == expected


@pytest.mark.parametrize("forced_wide", [False, True])
@pytest.mark.parametrize("descending", [False, True])
@pytest.mark.parametrize("kind,values,changed", [
    ("number", ["10", "2", "100", "invalid", None, ""], ["-1.01e3", "+12.5", "3.125"]),
    ("date", ["2024-01-01", "2023-01-01", "2025-01-01", "2023-02-29", None, ""],
     ["2020-02-29", "2030-01-01", "2022-12-31"]),
])
def test_number_and_date_edits_change_full_order_with_null_empty_and_filter(
    tmp_path, monkeypatch, forced_wide, descending, kind, values, changed,
):
    if forced_wide:
        monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1)
    source = source_csv(tmp_path, [(str(i), value, "keep") for i, value in enumerate(values)])
    edits = DiskEdits().updated({
        (0, 1): changed[0], (1, 1): changed[1], (2, 2): "drop",
        (NEW_ROW, 0): "new", (NEW_ROW, 1): changed[2], (NEW_ROW, 2): "keep",
    }.items(), cancel=Cancellation())
    selection = Selection(sort_column="key", descending=descending,
                          filters=(("bucket", "keep"),), sort_types=(("key", kind),))
    expected_ids = (["1", "new", "0"] if descending else ["0", "new", "1"]) + ["3", "5", "4"]
    result = prepare_editable_result(source, selection, edits, cancel=Cancellation())
    with result.scratch:
        page = result.page(0)[1]
        assert [row[1] for row in page] == expected_ids
        assert page[-2][2] == "" and page[-1][2] is None
    assert [row[1] for row in read_editable_page(source, 0, selection, edits,
                                               cancel=Cancellation())[1]] == expected_ids


@pytest.mark.parametrize("descending", [False, True])
def test_exact_decimal_order_matches_independent_decimal_oracle(tmp_path, descending):
    # Permute signs/exponents and significant-digit prefixes deterministically;
    # no binary floating-point or implementation-generated keys in this oracle.
    import random

    values = []
    for mantissa in ("0", "000", "1", "12", "120", "1201", "11999999999999999999999",
                     "1.00000000000000000000001", ".120000000000000000001"):
        for sign in ("", "-", "+"):
            for exponent in (-300, -2, 0, 2, 200):
                values.append(f"{sign}{mantissa}e{exponent:+}")
    random.Random(4817).shuffle(values)
    source = source_csv(tmp_path, [(str(i), value, "keep") for i, value in enumerate(values)])
    expected = sorted(enumerate(values), key=lambda item: Decimal(item[1]), reverse=descending)
    selection = Selection(sort_column="key", descending=descending, sort_types=(("key", "number"),))
    result = prepare_result(source, selection)
    with result.scratch:
        actual = [row for offset in range(0, len(values), 200) for row in result.page(offset)[1]]
        assert [(int(row[0]), row[1]) for row in actual] == expected


@pytest.mark.parametrize("rules", [None, "integer", {"key": "integer"}, [("key",)],
                                   [(1, "integer")], [("", "integer")], [("key", None)],
                                   [("key", "float")], [("key", "integer"), ("key", "date")]])
def test_sort_type_metadata_rejects_invalid_input(rules):
    with pytest.raises(ValueError, match="sort type"):
        Selection(sort_types=rules)


def test_sort_type_metadata_normalizes_containers_and_affects_identity():
    assert SORT_TYPES == ("text", "integer", "number", "date", "boolean")
    assert parse_sort_types([["key", "integer"]]) == (("key", "integer"),)
    selected = Selection(sort_types=[["key", "integer"]])
    assert hash(selected) == hash(Selection(sort_types=(("key", "integer"),)))
    assert selected != Selection()


@pytest.mark.parametrize("forced_wide", [False, True])
def test_inactive_sort_type_unknown_column_is_rejected_everywhere(tmp_path, monkeypatch, forced_wide):
    if forced_wide:
        monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1)
    source = source_csv(tmp_path, [("0", "2", "keep")])
    selection = Selection(sort_types=(("missing", "integer"),))
    operations = [lambda: read_page(source, 0, selection), lambda: prepare_result(source, selection),
                  lambda: prepare_editable_result(source, selection, {}, cancel=Cancellation()),
                  lambda: prepare_result(source, selection, distinct="key"),
                  lambda: export_csv(source, tmp_path / "export.csv", selection)]
    for operation in operations:
        with pytest.raises(ValueError, match="Unknown CSV column: missing"):
            operation()


@pytest.mark.parametrize("forced_wide", [False, True])
def test_active_preparation_cancellation_cleans_scratch_and_can_retry(tmp_path, monkeypatch, forced_wide):
    if forced_wide:
        monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1)
    source = source_csv(tmp_path, [(str(i), str(300 - i), "keep") for i in range(300)])
    before = source.read_bytes()
    selection = Selection(sort_column="key", sort_types=(("key", "integer"),))
    token = Cancellation()
    original_directory, original_terms = core.TemporaryDirectory, core.sort_clause
    directories = []

    def directory(*args, **kwargs):
        scratch = original_directory(*args, dir=tmp_path, **kwargs)
        directories.append(Path(scratch.name))
        return scratch

    def cancel_sort(*args, **kwargs):
        # Reach query ordering after schema/staging is actually prepared.
        answer = original_terms(*args, **kwargs)
        token.cancel()
        return answer

    with monkeypatch.context() as patch:
        patch.setattr(core, "TemporaryDirectory", directory)
        if forced_wide:
            patch.setattr(wide, "TemporaryDirectory", directory)
            from csv_workbench import sort_types
            original_terms_helper = sort_types.sort_terms

            def cancel_terms(*args, **kwargs):
                answer = original_terms_helper(*args, **kwargs)
                token.cancel()
                return answer

            patch.setattr(sort_types, "sort_terms", cancel_terms)
        else:
            patch.setattr(core, "sort_clause", cancel_sort)
        with pytest.raises(CancelledError):
            prepare_result(source, selection, cancel=token)
    assert directories and not any(directory.exists() for directory in directories)
    assert source.read_bytes() == before
    result = prepare_result(source, selection)
    with result.scratch:
        assert result.page(0)[1][0] == ("299", "1", "keep")

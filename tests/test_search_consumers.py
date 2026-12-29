import csv
from concurrent.futures import CancelledError
from dataclasses import replace
from decimal import Decimal

import duckdb
import pytest

from csv_workbench import core
from csv_workbench.core import (
    Cancellation,
    Selection,
    file_revision,
    find_cell_in_query,
    find_csv_cell,
)
from csv_workbench.edits import NEW_ROW, DiskEdits
from csv_workbench.replace import preview_replacement
from csv_workbench.search import SearchMatcher, SearchSpec


def source_csv(tmp_path, rows, headers=("id", "note", "group", "secret")):
    source = tmp_path / "source.csv"
    with source.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, quoting=csv.QUOTE_NOTNULL)
        writer.writerow(headers)
        writer.writerows(rows)
    return source


def records(source):
    return core.format_records((source.read_text(), False), ",", limit=None, nullable=True)


@pytest.mark.parametrize("forced_wide", [False, True])
@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("regex", [False, True])
def test_find_whole_view_effective_unloaded_rows_scope_real_indices_and_backwards(
    tmp_path, monkeypatch, forced_wide, cached, regex,
):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if forced_wide else 1000)
    rows = [(str(i), "hit" if i in (1, 500, 998, 999, 1000) else "plain", "keep", "hit")
            for i in range(1001)]
    rows[1000] = ("1000", "hit", "drop", "hit")
    source = source_csv(tmp_path, rows)
    before = source.read_bytes()
    edits = DiskEdits().updated({
        (500, 1): "edited HIT", (999, 1): "hit99", (998, -1): None,
        (NEW_ROW, 0): "1002", (NEW_ROW, 1): "hit", (NEW_ROW, 2): "keep", (NEW_ROW, 3): "hit",
    }.items(), cancel=Cancellation())
    selection = Selection(filters=(("group", "keep"),), sort_column="id", descending=True,
                          sort_types=(("id", "integer"),), visible_columns=("id", "note", "secret"),
                          pinned_columns=("note",))
    spec = SearchSpec("hit", whole_word=True, regex=regex, columns=("note",))
    result = core.prepare_editable_result(source, selection, edits, cancel=Cancellation()) if cached else None
    effective = [("1002", "hit"), *[(row[0], "edited HIT" if i == 500 else "hit99" if i == 999 else row[1])
                                   for i, row in reversed(list(enumerate(rows))) if i not in (998, 1000)]]
    expected = [(position, 1) for position, row in enumerate(effective) if row[0] in {"1002", "500", "1"}]
    arguments = source, selection, edits, ("id", "note", "secret"), spec.text
    try:
        anchor = (-1, -1)
        actual = []
        while (found := find_csv_cell(*arguments, anchor, True, cancel=Cancellation(),
                                      result=result, search=spec)) is not None:
            actual.append(found)
            anchor = found
        assert actual == expected
        assert find_csv_cell(*arguments, (2**63 - 1, -1), False, cancel=Cancellation(),
                             result=result, search=spec) == expected[-1]
        assert find_csv_cell(*arguments, expected[-1], False, cancel=Cancellation(),
                             result=result, search=spec) == expected[-2]
        exact = replace(spec, match_case=True)
        assert find_csv_cell(*arguments, expected[0], True, cancel=Cancellation(),
                             result=result, search=exact) == expected[-1]
    finally:
        if result is not None:
            result.scratch.cleanup()
    assert source.read_bytes() == before


@pytest.mark.parametrize("forced_wide", [False, True])
def test_regex_replacement_freezes_membership_and_is_one_disk_generation_for_save_and_undo(
    tmp_path, monkeypatch, forced_wide,
):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if forced_wide else 1000)
    rows = [(str(i), f"hit{i}", "keep", "hit1") for i in range(1001)]
    source = source_csv(tmp_path, rows)
    before = source.read_bytes()
    edits = DiskEdits().updated({
        (500, 1): "edited HIT500", (999, 2): "drop", (998, -1): None,
        (NEW_ROW, 0): "1002", (NEW_ROW, 1): "hit1002", (NEW_ROW, 2): "keep", (NEW_ROW, 3): "hit1",
    }.items(), cancel=Cancellation())
    selection = Selection(filters=(("note", "hit"), ("group", "keep")), sort_column="id",
                          descending=True, sort_types=(("id", "integer"),),
                          visible_columns=("note", "id"), column_order=("note", "id"),
                          pinned_columns=("note",))
    spec = SearchSpec(r"hit(?P<id>[0-9]+)", regex=True, columns=("note",))
    plan = preview_replacement(source, selection, edits, spec.text, r"done\g<id>", search=spec)
    scratch = plan.scratch.name
    try:
        assert plan.cells == plan.occurrences == 1000
        assert len(plan.preview) == 100 and plan.preview[0] == (1, "note", "hit1002", "done1002")
        batch = plan.prepare(edits, cancel=Cancellation())
        assert batch.before == edits and len(batch) == 1000
        filtered = core.prepare_editable_result(source, selection, batch.after, cancel=Cancellation())
        with filtered.scratch:
            assert filtered.page(0)[1] == []
        original = core.prepare_editable_result(source, selection, batch.before, cancel=Cancellation())
        with original.scratch:
            assert original.page(0)[1][0][1:] == ("hit1002", "1002")
        exported = tmp_path / "export.csv"
        assert core.export_edited_csv(source, exported, batch.after, file_revision(source), selection) == 0
        saved = tmp_path / "saved.csv"
        core.save_csv(source, saved, batch.after, file_revision(source))
        values = records(saved)
        assert len(values) == 1002
        assert values[1] == ["0", "done0", "keep", "hit1"]
        assert values[501] == ["500", "edited done500", "keep", "hit1"]
        assert ["999", "hit999", "drop", "hit1"] in values
        assert values[-1] == ["1002", "done1002", "keep", "hit1"]
    finally:
        plan.scratch.cleanup()
    from pathlib import Path

    assert not Path(scratch).exists()
    assert source.read_bytes() == before


@pytest.mark.parametrize("forced_wide", [False, True])
def test_zero_width_empty_null_first_noop_and_column_order(tmp_path, monkeypatch, forced_wide):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if forced_wide else 1000)
    source = source_csv(tmp_path, [("0", None, "keep", ""), ("1", "", "keep", None),
                                  ("2", "a", "keep", "a")])
    selection = Selection(visible_columns=("note", "secret"), column_order=("secret", "note"))
    spec = SearchSpec(".*?", regex=True)
    plan = preview_replacement(source, selection, {}, spec.text, "x", search=spec)
    try:
        assert plan.occurrences == 6 and plan.cells == 4
        assert [change for change in plan.iter_changes(cancel=Cancellation())] == [
            ((0, 3), "", "x"), ((1, 1), "", "x"), ((2, 3), "a", "xax"), ((2, 1), "a", "xax"),
        ]
    finally:
        plan.scratch.cleanup()
    first = preview_replacement(source, selection, {}, "a", "a", first=True,
                                search=SearchSpec("a", regex=True))
    try:
        assert first.cells == 0 and first.occurrences == 1
    finally:
        first.scratch.cleanup()


@pytest.mark.parametrize("value,needle", [(True, "True"), (Decimal("1.20"), "1.20"),
                                          (b"\xff", "b'\\xff'")])
@pytest.mark.parametrize("regex", [False, True])
def test_sql_search_matches_displayed_python_text_for_typed_values(value, needle, regex):
    import re

    with duckdb.connect() as connection:
        spec = SearchSpec(re.escape(needle) if regex else needle, match_case=True,
                          regex=regex, columns=("value",))
        assert find_cell_in_query(connection, 'SELECT ? AS value, NULL AS empty', [value],
                                  ("value", "empty"), spec.text, (-1, -1), True,
                                  search=spec, cancel=Cancellation()) == (0, 0)


@pytest.mark.parametrize("regex", [False, True])
def test_sql_result_explicit_spec_is_authoritative_over_empty_legacy_needle(tmp_path, regex):
    from csv_workbench.sql_results import prepare_sql_result

    source = source_csv(tmp_path, [("1", "xa a a", "keep", "plain")])
    result = prepare_sql_result(source, "SELECT note FROM csv_data")
    try:
        assert result.find("", search=SearchSpec("a a", whole_word=True, regex=regex)) == (0, 0)
        assert result.find("") is None
    finally:
        result.close()


@pytest.mark.parametrize("forced_wide", [False, True])
def test_scope_and_invalid_pattern_fail_without_plans_or_source_changes(tmp_path, monkeypatch, forced_wide):
    import tempfile

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if forced_wide else 1000)
    source = source_csv(tmp_path, [("0", "hit", "keep", "hit")])
    before = source.read_bytes()
    selection = Selection(visible_columns=("note",))
    for spec in [SearchSpec("hit", columns=("secret",)), SearchSpec("[", regex=True),
                 SearchSpec("hit", columns=("missing",))]:
        with pytest.raises(ValueError):
            preview_replacement(source, selection, {}, spec.text, "x", search=spec)
        with pytest.raises(ValueError):
            find_csv_cell(source, selection, {}, ("note",), spec.text, (-1, -1), True,
                          search=spec, cancel=Cancellation())
    assert not list(scratch.iterdir())
    assert source.read_bytes() == before


@pytest.mark.parametrize("forced_wide", [False, True])
def test_cancel_after_actual_regex_batch_preserves_original_edits_and_cleans_plan(
    tmp_path, monkeypatch, forced_wide,
):
    import tempfile

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if forced_wide else 1000)
    source = source_csv(tmp_path, [(str(i), "hit42", "keep", "secret") for i in range(1001)])
    before = source.read_bytes()
    edits = DiskEdits().updated([((999, 1), "hit99")], cancel=Cancellation())
    token = Cancellation()
    original = SearchMatcher.replacements

    def cancel_batch(self, *args, **kwargs):
        values = original(self, *args, **kwargs)
        token.cancel()
        return values

    with monkeypatch.context() as patch:
        patch.setattr(SearchMatcher, "replacements", cancel_batch)
        with pytest.raises(CancelledError):
            preview_replacement(source, Selection(), edits, "hit", "new", cancel=token,
                                search=SearchSpec("hit", regex=True))
    assert edits[(999, 1)] == "hit99" and len(edits) == 1
    assert source.read_bytes() == before
    # The disk edit store is intentionally alive; replacement/query scratch is gone.
    assert all(path.name.startswith("csv-edits-") for path in scratch.iterdir())
    plan = preview_replacement(source, Selection(), edits, "hit", "new",
                               search=SearchSpec("hit", regex=True))
    try:
        assert plan.cells == 1001
    finally:
        plan.scratch.cleanup()

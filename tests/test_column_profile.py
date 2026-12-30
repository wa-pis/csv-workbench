"""Full-view column profiles are exact, bounded, cancellable and read-only."""

from bisect import bisect_left
from collections import Counter
from concurrent.futures import CancelledError, Future
from dataclasses import FrozenInstanceError, replace
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

import duckdb
import pytest

from csv_workbench import column_profile as profiles
from csv_workbench import core, wide
from csv_workbench.column_profile import profile_csv_column
from csv_workbench.core import Cancellation, CsvFormat, Selection
from csv_workbench.edits import NEW_ROW, DiskEdits


def write_source(tmp_path, values, *, fmt=None, rows=None):
    source = tmp_path / "source.csv"
    core.write_csv_records(
        ["id", "value", "bucket", "hidden"],
        rows if rows is not None else [(str(i), value, "keep", "ΟΣ") for i, value in enumerate(values)],
        source, fmt or CsvFormat(), Cancellation(),
    )
    return source


def top_oracle(values):
    return sorted(Counter(values).items(), key=lambda item: (-item[1], item[0] is None, item[0] or ""))[:20]


@pytest.mark.parametrize("forced_wide", [False, True])
@pytest.mark.parametrize("kind,values,valid,nonempty_invalid,total,minimum,maximum", [
    ("integer", ["+01", "1", "-2", "0", "1.0", "bad", "", None], 4, 2, "0", "-2", "1"),
    ("number", ["0.1", "+0.2", ".3", "1e2", "1e309", "NaN", "", None], 4, 2, "100.6", "0.1", "1e2"),
    ("date", ["2024-02-29", "0001-01-01", "9999-12-31", "2023-02-29", "0000-01-01",
              "2024-1-01", "NULL", "", None], 3, 4, None, "0001-01-01", "9999-12-31"),
    ("boolean", ["true", "false", "TRUE", "False", "1", " true", "NULL", "", None],
     4, 3, None, None, None),
    ("text", ["NULL", "ß", "İ", "Σς", "𐐀", "é\u0301", "", None], 6, 0, None, None, None),
])
def test_strict_counts_extrema_top_and_type_applicability(
    tmp_path, monkeypatch, forced_wide, kind, values, valid, nonempty_invalid, total, minimum, maximum,
):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if forced_wide else 2048)
    source = write_source(tmp_path, values)
    original = source.read_bytes()
    result = profile_csv_column(source, Selection(), {}, "value", kind=kind, nullable=False)
    assert (result.rows, result.nulls, result.empty) == (len(values), 1, 1)
    assert result.raw_distinct == len(set(values) - {None})
    assert (result.valid, result.nonempty_invalid) == (valid, nonempty_invalid)
    assert result.invalid == nonempty_invalid + 1 + (kind != "text")
    assert [(item.value.text, item.frequency) for item in result.top] == top_oracle(values)
    assert (result.minimum.text if result.minimum else None) == minimum
    assert (result.maximum.text if result.maximum else None) == maximum
    assert (result.total.value if result.total else None) == total
    assert result.total is None or result.total.status == "exact"
    assert result.histogram_status == ("complete" if kind in {"integer", "number", "date"} else "not_applicable")
    assert sum(bin.count for bin in result.histogram) == (valid if result.histogram else 0)
    assert source.read_bytes() == original


@pytest.mark.parametrize("kind", ["number", "date"])
@pytest.mark.parametrize("sort_oom", [False, True])
def test_high_cardinality_exact_top_and_quantile_bins_merge_equal_values(tmp_path, monkeypatch, kind, sort_oom):
    if kind == "number":
        values = [str(i) for i in range(5000)] + ["0"] * 1500 + ["+01", "001.0", "1e0", "-0"]
        parse = Decimal
    else:
        values = [(date(2024, 1, 1) + timedelta(days=i)).isoformat() for i in range(5000)]
        values += ["2024-01-01"] * 1500
        parse = date.fromisoformat
    source = write_source(tmp_path, values)
    monkeypatch.setattr(profiles, "BATCH_ROWS", 97)
    if sort_oom:
        def fail(stage, *_args):
            (stage.root / "typed-ordered.parquet").write_bytes(b"partial")
            raise duckdb.OutOfMemoryException("forced key sort allocation failure")
        monkeypatch.setattr(profiles, "_sort_typed", fail)
    result = profile_csv_column(source, Selection(), {}, "value", kind=kind)
    assert result.rows == result.valid == len(values)
    assert result.raw_distinct == len(set(values))
    assert [(item.value.text, item.frequency) for item in result.top] == top_oracle(values)
    weights = Counter(map(parse, values))
    ordered = sorted(weights)
    cumulative, count = [], 0
    for value in ordered:
        count += weights[value]
        cumulative.append(count)
    cut_indices = sorted({*(bisect_left(cumulative, (rank * len(values) + 63) // 64)
                            for rank in range(1, 64)), len(ordered) - 1})
    expected, begin = [], 0
    for end in cut_indices:
        expected.append((ordered[begin], ordered[end], sum(weights[value] for value in ordered[begin:end + 1])))
        begin = end + 1
    actual = [(parse(bin.lower.text), parse(bin.upper.text), bin.count) for bin in result.histogram]
    assert actual == expected
    assert len(actual) <= 64 and sum(bin.count for bin in result.histogram) == len(values)
    assert all(left[1] < right[0] for left, right in pairwise(actual))
    with pytest.raises(FrozenInstanceError):
        result.rows = 0


@pytest.mark.parametrize("forced_wide", [False, True])
@pytest.mark.parametrize("match_any", [False, True])
def test_all_filters_hidden_columns_unloaded_and_structural_edits(tmp_path, monkeypatch, forced_wide, match_any):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if forced_wide else 2048)
    rows = [(str(i), str(i % 7), "keep" if i % 3 else "drop", "ΟΣ" if i % 2 else "Ος")
            for i in range(1205)]
    fmt = CsvFormat(";", encoding="utf-16", quote="^")
    source = write_source(tmp_path, [], fmt=fmt, rows=rows)
    changes = [((1, -1), None), ((1204, 1), "5"), ((1204, 2), "keep"), ((1204, 3), "ΟΣ"),
               ((NEW_ROW, 0), "new-null"), ((NEW_ROW, 2), "keep"), ((NEW_ROW, 3), "ΟΣ"),
               ((NEW_ROW + 1, 0), "new-number"), ((NEW_ROW + 1, 1), "4"),
               ((NEW_ROW + 1, 2), "keep"), ((NEW_ROW + 1, 3), "ΟΣ")]
    edits = DiskEdits().updated(changes, cancel=Cancellation())
    versions, original = edits.versions, source.read_bytes()
    alternatives = ("2", "3", "4", "5", None)
    selection = Selection(
        filters=(("hidden", "οσ"),), exact_filters=(("bucket", "equals", "keep"),),
        operator_filters=(("value", "gte", "integer", "2", None),),
        match_any=match_any, value_filters=(("value", alternatives),),
        visible_columns=("id",), sort_column="id", descending=True,
        extra_sort=(("value", False),), sort_types=(("value", "integer"),),
        column_order=("hidden", "id", "value", "bucket"), pinned_columns=("id",),
    )
    effective = {i: list(row) for i, row in enumerate(rows)}
    for (rid, column), value in changes:
        if column == -1:
            effective.pop(rid)
        else:
            effective.setdefault(rid, [None] * 4)[column] = value
    expected = []
    for _, value, bucket, hidden in effective.values():
        checks = [hidden == "ΟΣ", bucket == "keep", value is not None and int(value) >= 2]
        if (any(checks) if match_any else all(checks)) and value in alternatives:
            expected.append(value)
    result = profile_csv_column(source, selection, edits, "value", kind="integer", fmt=fmt)
    assert result.rows == len(expected) and result.rows > 200
    assert [(item.value.text, item.frequency) for item in result.top] == top_oracle(expected)
    assert result.nulls == expected.count(None)
    assert result.valid == len(expected) - expected.count(None)
    assert Decimal(result.total.value) == sum(Decimal(value) for value in expected if value is not None)
    reordered = replace(selection, sort_column="value", descending=False, extra_sort=(),
                        visible_columns=("bucket", "value"), pinned_columns=())
    assert profile_csv_column(source, reordered, edits, "value", kind="integer", fmt=fmt) == result
    assert edits.versions == versions and dict(edits) == dict(changes)
    assert source.read_bytes() == original


@pytest.mark.parametrize("forced_wide", [False, True])
def test_bounded_raw_previews_preserve_unicode_nul_empty_and_null(tmp_path, monkeypatch, forced_wide):
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1 if forced_wide else 2048)
    long = "𐐀é\u0301" * 1100
    values = [long] * 4 + ["a\0b", "a\0b", None, "", "NULL", "ß", "İ", "Σ", "ς"]
    fmt = CsvFormat(encoding="utf-8-sig")
    source = write_source(tmp_path, values, fmt=fmt)
    result = profile_csv_column(source, Selection(), {}, "value", fmt=fmt)
    expected = top_oracle(values)
    assert [(item.value.text, item.frequency) for item in result.top] == [
        (value[:1024] if value is not None else None, count) for value, count in expected
    ]
    assert [(item.value.length, item.value.truncated) for item in result.top] == [
        (len(value) if value is not None else 0, value is not None and len(value) > 1024)
        for value, _ in expected
    ]
    assert result.raw_distinct == len(set(values) - {None})


def track_scratch(monkeypatch, module, tmp_path):
    original, paths = module.TemporaryDirectory, []

    def create(*args, **kwargs):
        kwargs.setdefault("dir", tmp_path)
        scratch = original(*args, **kwargs)
        paths.append(Path(scratch.name))
        return scratch

    monkeypatch.setattr(module, "TemporaryDirectory", create)
    return paths


@pytest.mark.parametrize("phase", ["extract", "frequencies", "validation", "stage", "sort", "bins", "sqlite-bins"])
def test_cancel_after_actual_work_cleans_resources_even_in_retained_failed_future(tmp_path, monkeypatch, phase):
    from csv_workbench import edits as edit_module

    source = write_source(tmp_path, [str(i) for i in range(32)])
    original, token, worked = source.read_bytes(), Cancellation(), []
    paths = track_scratch(monkeypatch, profiles, tmp_path)
    edit_paths = track_scratch(monkeypatch, edit_module, tmp_path)
    owner, name = {
        "extract": (profiles, "_copy_values"),
        "frequencies": (profiles._FrequencyWriter, "flush"),
        "validation": (profiles, "cell_error"),
        "stage": (profiles._TypedStage, "flush"),
        "sort": (profiles, "_sort_typed"),
        "bins": (profiles._Histogram, "add"),
        "sqlite-bins": (profiles._Histogram, "add"),
    }[phase]
    work = getattr(owner, name)

    def interrupt(*args, **kwargs):
        result = work(*args, **kwargs)
        worked.append(True)
        token.cancel()
        return result

    monkeypatch.setattr(owner, name, interrupt)
    if phase == "sqlite-bins":
        monkeypatch.setattr(profiles, "SQL_KEY_CHARS", 1)
    failed = Future()
    try:
        profile_csv_column(source, Selection(), {}, "value", kind="integer", cancel=token)
    except CancelledError as error:
        failed.set_exception(error)
    assert isinstance(failed.exception(timeout=0), CancelledError) and worked
    assert paths and edit_paths
    assert all(not path.exists() for path in [*paths, *edit_paths])
    assert source.read_bytes() == original and token.active is None
    monkeypatch.setattr(owner, name, work)
    assert profile_csv_column(source, Selection(), {}, "value", kind="integer").valid == 32


@pytest.mark.parametrize("changed", ["source", "document"])
def test_source_and_document_revisions_checked_after_complete_encoded_profile(tmp_path, monkeypatch, changed):
    fmt = CsvFormat(";", encoding="utf-16", quote="^")
    source = write_source(tmp_path, ["1", "2", "3"], fmt=fmt)
    document = tmp_path / "document.csv"
    document.write_bytes(source.read_bytes())
    original, summarize = source.read_bytes(), profiles._summarize
    paths = track_scratch(monkeypatch, profiles, tmp_path)
    worked = []

    def mutate(*args, **kwargs):
        result = summarize(*args, **kwargs)
        worked.append(result.valid)
        target = source if changed == "source" else document
        target.write_bytes(target.read_bytes() + b"\x00\x00")
        return result

    monkeypatch.setattr(profiles, "_summarize", mutate)
    failed = Future()
    try:
        profile_csv_column(source, Selection(), {}, "value", kind="number", fmt=fmt, document=document)
    except ValueError as error:
        failed.set_exception(error)
    assert "source CSV changed" in str(failed.exception(timeout=0))
    assert worked == [3] and paths and all(not path.exists() for path in paths)
    if changed == "document":
        assert source.read_bytes() == original


@pytest.mark.parametrize("kind", ["integer", "number", "date", "text", "boolean"])
def test_empty_view_has_distinct_empty_numeric_metrics(tmp_path, kind):
    source = write_source(tmp_path, ["1", None, ""])
    result = profile_csv_column(source, Selection(value_filters=(("value", ()),)), {}, "value", kind=kind)
    assert (result.rows, result.valid, result.nulls, result.empty, result.raw_distinct, result.invalid) == (0,) * 6
    assert result.top == result.histogram == () and result.minimum is result.maximum is None
    if kind in {"integer", "number"}:
        assert result.total.status == result.average.status == "empty"
        assert result.total.value is result.average.value is None
    else:
        assert result.total is result.average is None


@pytest.mark.parametrize("kwargs", [{"kind": "float"}, {"nullable": 1}, {"column": ""}, {"column": "missing"}])
def test_invalid_metadata_does_not_modify_source_or_edits(tmp_path, kwargs):
    source = write_source(tmp_path, ["1"])
    original, edits = source.read_bytes(), {(0, 1): "2"}
    options = {"column": "value", **kwargs}
    with pytest.raises(ValueError):
        profile_csv_column(source, Selection(), edits, **options)
    assert source.read_bytes() == original and edits == {(0, 1): "2"}


def test_pre_cancelled_profile_does_not_allocate_scratch(tmp_path, monkeypatch):
    source, token = write_source(tmp_path, ["1"]), Cancellation()
    token.cancel()
    monkeypatch.setattr(profiles, "TemporaryDirectory", lambda *_a, **_k: pytest.fail("allocated scratch"))
    with pytest.raises(CancelledError):
        profile_csv_column(source, Selection(), {}, "value", cancel=token)


@pytest.mark.parametrize("kind", ["integer", "number"])
def test_long_valid_keys_bypass_native_cast_limits_and_preserve_exact_order(tmp_path, monkeypatch, kind):
    if kind == "integer":
        values = ["9" * 4500, "1" + "0" * 4500, "-" + "1" + "0" * 4500, "0", "1", "00001"]
        ordered = [values[2], "0", "00001", values[0], values[1]]
        counts = [1, 1, 2, 1, 1]
    else:
        tiny = "1e-" + "9" * 4500
        smaller = "1e-1" + "0" * 4500
        values = [tiny, smaller, "-" + tiny, "0", "-0", "+0.0"]
        ordered = ["-" + tiny, "+0.0", smaller, tiny]
        counts = [1, 3, 1, 1]
    source = write_source(tmp_path, values)
    monkeypatch.setattr(profiles, "_sort_typed", lambda *_a: pytest.fail("native cast used for an unbounded key"))
    result = profile_csv_column(source, Selection(), {}, "value", kind=kind)
    assert result.valid == len(values) and result.nonempty_invalid == 0
    assert [(bin.lower.text, bin.lower.length, bin.count) for bin in result.histogram] == [
        (raw[:1024], len(raw), count) for raw, count in zip(ordered, counts, strict=True)
    ]
    assert result.minimum.text == ordered[0][:256]
    assert result.maximum.text == ordered[-1][:256]
    if kind == "number":
        assert result.total.status == "exact" and result.total.value == "1e-1" + "0" * 4500


def test_unavailable_sum_keeps_exact_underflow_counts_ranges_and_bins(tmp_path):
    tiny = "1e-" + "9" * 4500
    source = write_source(tmp_path, ["1", tiny, "0", "1e309", None, ""])
    result = profile_csv_column(source, Selection(), {}, "value", kind="number")
    assert (result.rows, result.valid, result.nonempty_invalid, result.nulls, result.empty) == (6, 3, 1, 1, 1)
    assert result.total.status == result.average.status == "unavailable"
    assert result.total.value is result.average.value is None
    assert result.minimum.text == "0" and result.maximum.text == "1"
    assert [bin.lower.text for bin in result.histogram] == ["0", tiny[:1024], "1"]
    assert [bin.count for bin in result.histogram] == [1, 1, 1]


def test_document_revision_is_frozen_across_actual_parser_retry(tmp_path, monkeypatch):
    from csv_workbench import csv_lines

    source = write_source(tmp_path, ["1", "2"])
    document = tmp_path / "document.csv"
    document.write_bytes(source.read_bytes())
    paths = track_scratch(monkeypatch, profiles, tmp_path)
    copy, canonical = profiles._copy_values, csv_lines.canonical_source
    worked = []

    def first_attempt(*args, **kwargs):
        copy(*args, **kwargs)
        worked.append("copy")
        raise duckdb.InvalidInputException("CSV parser needs canonical input")

    def normalize(state, key):
        canonical(state, key)
        worked.append("normalize")
        document.write_bytes(document.read_bytes() + b"changed")
        return True

    monkeypatch.setattr(profiles, "_copy_values", first_attempt)
    monkeypatch.setattr(csv_lines, "canonical_source", normalize)
    with pytest.raises(ValueError, match="source CSV changed"):
        profile_csv_column(source, Selection(), {}, "value", kind="integer", document=document)
    assert worked == ["copy", "normalize"]
    assert paths and all(not path.exists() for path in paths)


def test_genuine_extraction_oom_closes_attempt_and_retries_shared_stream(tmp_path, monkeypatch):
    source = write_source(tmp_path, ["2", "bad", "", None, "1"])
    edits = {(0, 1): "3", (1, -1): None, (NEW_ROW, 1): "4"}
    expected = profile_csv_column(source, Selection(), edits, "value", kind="number")
    token, copy, rows = Cancellation(), profiles._copy_values, wide.effective_rows
    output, worked = [], []

    def fail(*args, **kwargs):
        copy(*args, **kwargs)
        output.append(args[5])
        raise duckdb.OutOfMemoryException("forced extraction allocation failure")

    def retry(*args, **kwargs):
        assert token.active is None and output and not output[0].exists()
        for row in rows(*args, **kwargs):
            worked.append(row[0])
            yield row

    monkeypatch.setattr(profiles, "_copy_values", fail)
    monkeypatch.setattr(wide, "effective_rows", retry)
    assert profile_csv_column(source, Selection(), edits, "value", kind="number", cancel=token) == expected
    assert worked == [0, 2, 3, 4, NEW_ROW]


@pytest.mark.parametrize("error", [duckdb.ParserException("syntax"), OSError("disk full"), ValueError("bad input"), CancelledError()])
def test_nonallocation_extraction_errors_never_retry_or_leak(tmp_path, monkeypatch, error):
    source = write_source(tmp_path, ["1"])
    paths = track_scratch(monkeypatch, profiles, tmp_path)

    def fail(*_args):
        raise error

    monkeypatch.setattr(profiles, "_copy_values", fail)
    monkeypatch.setattr(wide, "effective_rows", lambda *_a, **_k: pytest.fail("unexpected retry"))
    with pytest.raises(type(error)):
        profile_csv_column(source, Selection(), {}, "value")
    assert paths and all(not path.exists() for path in paths)


def test_database_error_after_real_writes_cleans_owned_files_and_retry_works(tmp_path, monkeypatch):
    source = write_source(tmp_path, ["1", "2"])
    original, flush, worked = source.read_bytes(), profiles._FrequencyWriter.flush, []
    paths = track_scratch(monkeypatch, profiles, tmp_path)

    def fail(writer):
        flush(writer)
        worked.append(writer.db.execute("SELECT sum(n) FROM frequencies").fetchone()[0])
        writer.db.execute("INSERT INTO nonexistent_table VALUES (1)")

    monkeypatch.setattr(profiles._FrequencyWriter, "flush", fail)
    with pytest.raises(OSError, match="profile database"):
        profile_csv_column(source, Selection(), {}, "value")
    assert worked == [2] and paths and all(not path.exists() for path in paths)
    assert source.read_bytes() == original
    monkeypatch.setattr(profiles._FrequencyWriter, "flush", flush)
    assert profile_csv_column(source, Selection(), {}, "value").rows == 2


def test_batches_obey_utf8_bytes_and_rows_without_retaining_stage_file_list(tmp_path, monkeypatch):
    source = write_source(tmp_path, [f"{i:020}" for i in range(101)])
    unusual = tmp_path / "temporary [literal]"
    unusual.mkdir()
    paths = track_scratch(monkeypatch, profiles, unusual)
    monkeypatch.setattr(profiles, "BATCH_ROWS", 3)
    monkeypatch.setattr(profiles, "BATCH_BYTES", 48)
    frequency, stage = profiles._FrequencyWriter.flush, profiles._TypedStage.flush
    observed = []

    def frequencies(writer):
        assert writer.cells <= 3 and writer.size <= 48
        observed.append(("frequencies", writer.cells))
        return frequency(writer)

    def stages(writer):
        assert len(writer.pending) <= 3 and writer.size <= 48
        assert isinstance(writer.count, int) and not hasattr(writer, "files")
        observed.append(("stage", len(writer.pending)))
        return stage(writer)

    monkeypatch.setattr(profiles._FrequencyWriter, "flush", frequencies)
    monkeypatch.setattr(profiles._TypedStage, "flush", stages)
    result = profile_csv_column(source, Selection(), {}, "value", kind="integer")
    assert result.rows == result.valid == result.raw_distinct == 101
    assert len(result.histogram) == 64
    assert sum(kind == "stage" for kind, _ in observed) > 50
    assert all(not path.exists() for path in paths)


def test_manual_tsv_without_header_and_quoted_multiline_cells(tmp_path):
    fmt = CsvFormat("\t", header=False, encoding="utf-16", quote="'")
    values = ["ёж\t'quoted'\r\nsecond", "", None, "NULL"]
    source = write_source(tmp_path, values, fmt=fmt)
    result = profile_csv_column(source, Selection(), {}, "column1", fmt=fmt)
    assert (result.rows, result.nulls, result.empty, result.raw_distinct, result.valid) == (4, 1, 1, 3, 2)
    assert [(item.value.text, item.frequency) for item in result.top] == top_oracle(values)


def test_wide_read_cancellation_closes_actual_source_iterator(tmp_path, monkeypatch):
    from contextlib import closing

    source = write_source(tmp_path, [str(i) for i in range(20)])
    monkeypatch.setattr(core, "WIDE_CSV_COLUMNS", 1)
    paths = track_scratch(monkeypatch, profiles, tmp_path)
    token, stream, worked, closed = Cancellation(), wide.effective_rows, [], []

    def interrupt(*args, **kwargs):
        try:
            with closing(stream(*args, **kwargs)) as rows:
                for item in rows:
                    worked.append(item)
                    yield item
                    token.cancel()
        finally:
            closed.append(True)

    monkeypatch.setattr(wide, "effective_rows", interrupt)
    with pytest.raises(CancelledError):
        profile_csv_column(source, Selection(), {}, "value", cancel=token)
    assert len(worked) == 1 and closed == [True]
    assert paths and all(not path.exists() for path in paths)


def test_header_only_source_is_a_complete_empty_profile(tmp_path):
    source = write_source(tmp_path, [])
    result = profile_csv_column(source, Selection(), {}, "value", kind="integer")
    assert result.rows == result.raw_distinct == 0
    assert result.total.status == result.average.status == result.histogram_status == "empty"

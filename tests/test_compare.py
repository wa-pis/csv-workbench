import csv
from concurrent.futures import CancelledError
from contextlib import closing

import pytest

from csv_workbench.compare import compare_csv
from csv_workbench.core import Cancellation, CsvFormat


@pytest.fixture(params=["narrow", "wide"])
def compare_backend(request, monkeypatch):
    if request.param == "wide":
        monkeypatch.setattr("csv_workbench.compare.WIDE_CSV_COLUMNS", 0)


def write_csv(path, columns, rows, fmt=None):
    fmt = fmt or CsvFormat()
    with path.open("w", encoding=fmt.encoding or "utf-8", newline="") as output:
        writer = csv.writer(output, delimiter=fmt.delimiter, quotechar=fmt.quote,
                            quoting=csv.QUOTE_NOTNULL)
        if fmt.header:
            writer.writerow(columns)
        writer.writerows(rows)


def test_compare_handles_differences_nulls_unicode_and_column_order(tmp_path, compare_backend):
    left, right = tmp_path / "before.csv", tmp_path / "after.csv"
    left.write_text('id,note\n001,same\n002,before\n003,gone\n004,\n005,NULL\n')
    right.write_bytes('note;id\nsame;001\nПривет;002\nnew;006\nNULL;004\n;005\n'.encode("cp1251"))
    result, counts, (headers, rows, more) = compare_csv(
        left, right, "id", right_format=CsvFormat(";", encoding="cp1251")
    )
    try:
        assert counts == {"Added": 1, "Removed": 1, "Changed": 3}
        assert headers == ["Status", "Key", "Before: note", "After: note"]
        assert rows == [
            ("Changed", "002", "before", "Привет"),
            ("Removed", "003", "gone", None),
            ("Changed", "004", None, "NULL"),
            ("Changed", "005", "NULL", None),
            ("Added", "006", None, "new"),
        ]
        assert not more
        assert sorted(p.name for p in result.path.parent.iterdir()) == [result.path.name]
    finally:
        result.scratch.cleanup()


@pytest.mark.parametrize("right,match", [
    ("id,note\n1,a\n1,b\n", "Duplicate or empty"),
    ("id,note\n,a\n", "Duplicate or empty"),
    ('id,note\n"",a\n', "Duplicate or empty"),
    ("other,note\n1,a\n", "missing"),
    ("id,different\n1,a\n", "must match"),
])
def test_compare_rejects_ambiguous_keys_and_schemas(tmp_path, right, match, compare_backend):
    left_path, right_path = tmp_path / "a.csv", tmp_path / "b.csv"
    left_path.write_text("id,note\n1,a\n")
    right_path.write_text(right)
    with pytest.raises(ValueError, match=match):
        compare_csv(left_path, right_path, "id")


def test_compare_result_pages_beyond_preview_and_key_only_files(tmp_path, compare_backend):
    left, right = tmp_path / "a.csv", tmp_path / "b.csv"
    left.write_text("id\n" + "".join(f"{i:04}\n" for i in range(201)))
    right.write_text("id\n" + "".join(f"{i:04}\n" for i in range(201, 402)))
    result, counts, (_, rows, more) = compare_csv(left, right, "id")
    try:
        assert counts == {"Added": 201, "Removed": 201}
        assert len(rows) == 200 and more
        _, tail, more = result.page(400)
        assert tail == [("Added", "0400"), ("Added", "0401")]
        assert not more
    finally:
        result.scratch.cleanup()


def test_identical_files_have_empty_result(tmp_path, compare_backend):
    path = tmp_path / "a.csv"
    path.write_text("id,note\n1,a\n")
    result, counts, (headers, rows, more) = compare_csv(path, path, "id")
    try:
        assert counts == {}
        assert headers == ["Status", "Key", "Before: note", "After: note"]
        assert rows == [] and not more
    finally:
        result.scratch.cleanup()


def test_compare_cancellation_cleans_scratch(tmp_path, monkeypatch, compare_backend):
    import csv_workbench.compare as module

    path = tmp_path / "a.csv"
    path.write_text("id\n1\n")
    token = Cancellation()
    scratch = module.TemporaryDirectory(dir=tmp_path)
    monkeypatch.setattr(module, "TemporaryDirectory", lambda **_: scratch)
    real_check = token.check
    checks = 0

    def check():
        nonlocal checks
        checks += 1
        if checks >= 4:
            token.cancel()
        real_check()

    monkeypatch.setattr(token, "check", check)
    with pytest.raises(CancelledError):
        compare_csv(path, path, "id", cancel=token)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.csv"]


def test_compare_rejects_changes_during_read(tmp_path, monkeypatch, compare_backend):
    import csv_workbench.compare as module

    left, right = tmp_path / "a.csv", tmp_path / "b.csv"
    left.write_text("id\n1\n")
    right.write_text("id\n2\n")
    real_revision = module.file_revision
    calls = 0

    def revision(path):
        nonlocal calls
        calls += 1
        value = real_revision(path)
        return (*value[:-1], value[-1] + 1) if calls > 2 else value

    monkeypatch.setattr(module, "file_revision", revision)
    with pytest.raises(ValueError, match="changed during"):
        compare_csv(left, right, "id")


@pytest.mark.parametrize("header", [True, False])
def test_wide_matches_narrow_unicode_order_null_empty_and_formats(tmp_path, monkeypatch, header):
    keys = ["ё", "е", "Σ", "σ", "ς", "ß", "SS", "İ", "I", "i", "é", "e\u0301", "😀"]
    columns = ["id", "note", "empty", "null"]
    formats = CsvFormat(header=header), CsvFormat("|", header, "utf-16", "'")
    left, right = tmp_path / "left.csv", tmp_path / "right.csv"
    literal = "literal NULL | \"quoted\" 'quoted'" + ("\nsecond line" if header else "")
    before = {key: ("", None) if index % 2 == 0 else (None, "")
              for index, key in enumerate(keys)}
    write_csv(left, columns, [(key, literal, *before[key]) for key in reversed(keys)], formats[0])
    write_csv(right, columns, [(key, literal, *before[key][::-1]) for key in keys], formats[1])
    source_bytes = left.read_bytes(), right.read_bytes()
    key = "id" if header else "column0"
    narrow, expected_counts, expected_page = compare_csv(
        left, right, key, left_format=formats[0], right_format=formats[1],
    )
    try:
        monkeypatch.setattr("csv_workbench.compare.WIDE_CSV_COLUMNS", 0)
        wide, counts, page = compare_csv(
            left, right, key, left_format=formats[0], right_format=formats[1],
        )
        try:
            assert counts == expected_counts == {"Changed": len(keys)}
            assert page == expected_page
            assert [row[1] for row in page[1]] == sorted(keys)
            assert page[1][0][2:] == (literal, literal, "", None, None, "")
            assert list(wide.path.parent.iterdir()) == [wide.path]
            assert (left.read_bytes(), right.read_bytes()) == source_bytes
        finally:
            wide.scratch.cleanup()
    finally:
        narrow.scratch.cleanup()


def test_four_thousand_columns_use_wide_result_and_canonical_order(tmp_path):
    from csv_workbench.wide import WideResult

    columns = ["id", *(f"n{index}" for index in range(1, 4000))]
    before = ["001", None, "", *("same" for _ in range(3, 4000))]
    after = [*before[:-1], "changed"]
    left, right = tmp_path / "left.csv", tmp_path / "right.csv"
    write_csv(left, columns, [before])
    write_csv(right, columns[::-1], [after[::-1]])
    result, counts, (headers, rows, more) = compare_csv(left, right, "id")
    try:
        assert isinstance(result, WideResult)
        assert counts == {"Changed": 1}
        assert len(headers) == len(rows[0]) == 8000
        assert headers[:6] == ["Status", "Key", "Before: n1", "After: n1", "Before: n2", "After: n2"]
        assert rows[0][:6] == ("Changed", "001", None, None, "", "")
        assert rows[0][-2:] == ("same", "changed")
        assert not more
        assert list(result.path.parent.iterdir()) == [result.path]
    finally:
        result.scratch.cleanup()


def test_comparison_routes_on_result_width(tmp_path, monkeypatch):
    from csv_workbench.wide import WideResult

    monkeypatch.setattr("csv_workbench.compare.WIDE_CSV_COLUMNS", 4)
    path = tmp_path / "source.csv"
    path.write_text("id,a,b\n1,same,same\n")
    result, counts, page = compare_csv(path, path, "id")
    try:
        assert isinstance(result, WideResult)
        assert counts == {} and page[1] == [] and len(page[0]) == 6
    finally:
        result.scratch.cleanup()


@pytest.mark.parametrize("phase", ["ingestion", "merge"])
def test_wide_active_cancellation_cleans_partial_staging_and_result(tmp_path, monkeypatch, phase):
    import csv_workbench.compare as module

    monkeypatch.setattr(module, "WIDE_CSV_COLUMNS", 0)
    left, right = tmp_path / "before.csv", tmp_path / "after.csv"
    write_csv(left, ["id", "note"], [(str(index), "before") for index in range(20)])
    write_csv(right, ["id", "note"], [(str(index), "after") for index in range(20)])
    originals = left.read_bytes(), right.read_bytes()
    scratch = module.TemporaryDirectory(dir=tmp_path)
    scratch_path = module.Path(scratch.name)
    monkeypatch.setattr(module, "TemporaryDirectory", lambda **_: scratch)
    token, observed = Cancellation(), []
    operation = "iter_csv_rows" if phase == "ingestion" else "merge_wide_rows"
    original = getattr(module, operation)

    def cancelling(*args, **kwargs):
        with closing(original(*args, **kwargs)) as rows:
            for row in rows:
                yield row
                observed.append(True)
                token.cancel()

    monkeypatch.setattr(module, operation, cancelling)
    with pytest.raises(CancelledError):
        compare_csv(left, right, "id", cancel=token)
    assert observed and token.cancelled
    assert not scratch_path.exists()
    assert (left.read_bytes(), right.read_bytes()) == originals


def test_wide_duplicate_key_error_cleans_database(tmp_path, monkeypatch):
    import csv_workbench.compare as module

    monkeypatch.setattr(module, "WIDE_CSV_COLUMNS", 0)
    path = tmp_path / "source.csv"
    path.write_text("id,note\n1,a\n1,b\n")
    scratch = module.TemporaryDirectory(dir=tmp_path)
    scratch_path = module.Path(scratch.name)
    monkeypatch.setattr(module, "TemporaryDirectory", lambda **_: scratch)
    with pytest.raises(ValueError, match="Duplicate or empty key '1'"):
        compare_csv(path, path, "id")
    assert not scratch_path.exists()

"""Whole-selection streaming export and publication guards, without Qt."""

import csv
import errno
import os
import sys
from concurrent.futures import CancelledError
from pathlib import Path

import pytest

from csv_workbench import terminal_export, terminal_model
from csv_workbench.core import Cancellation, CsvFormat, Selection
from csv_workbench.terminal_model import SourceChangedError, export_selection, open_document


def source_document(tmp_path):
    source = tmp_path / "source.csv"
    with source.open("w", encoding="utf-8", newline="") as handle:
        output = csv.writer(handle, quoting=csv.QUOTE_NOTNULL)
        output.writerow(("id", "tag", "value", "rank"))
        for i in range(903):
            output.writerow(
                (
                    f"{i:04}",
                    "keep" if i >= 201 and i % 2 == 0 else "skip",
                    f"ёж{i}",
                    f"{1000 - i:04}",
                )
            )
    document, _ = open_document(source, CsvFormat())
    return source, document


def test_export_streams_all_filtered_sorted_rows_and_projected_order(tmp_path, monkeypatch):
    source, document = source_document(tmp_path)
    original = source.read_bytes()
    selection = Selection(
        filters=(("tag", "KEEP"),),
        sort_column="rank",
        visible_columns=("id", "value"),
        column_order=("value", "id"),
    )
    view, page = terminal_model.prepare_view(document, selection)
    assert len(page.rows) == 200 and view.total == 351
    directory = view.result.path.parent

    def forbidden(*args, **kwargs):
        raise AssertionError("export must reuse accepted result and stream all rows")

    monkeypatch.setattr(terminal_model, "prepare_view", forbidden)
    monkeypatch.setattr(view.result, "page", forbidden)
    output = tmp_path / "all.csv"
    try:
        assert export_selection(document, selection, output, view=view) == 351
        with output.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.reader(handle))
        assert rows == [["value", "id"], *[[f"ёж{i}", f"{i:04}"] for i in range(902, 201, -2)]]
        assert directory.exists() and terminal_model.view_count(view) == 351
        assert source.read_bytes() == original
    finally:
        view.close()
    assert not directory.exists()
    assert not any(name == "PySide6" or name.startswith("PySide6.") for name in sys.modules)


@pytest.mark.parametrize(
    "fmt",
    [
        CsvFormat(),
        CsvFormat("\t", False, None, '"'),
        CsvFormat(";", True, "cp1251", "^"),
    ],
)
def test_export_format_null_empty_unicode_and_headerless_tsv(tmp_path, fmt):
    source = tmp_path / "source.csv"
    source.write_text(
        'id,value\n0001,\n0002,""\n0003,"ёж;\t^строка"\n0004,NULL\n', encoding="utf-8"
    )
    document, _ = open_document(source, CsvFormat())
    output = tmp_path / "formatted.tsv"
    assert export_selection(document, Selection(), output, fmt) == 4
    exported, page = open_document(output, fmt)
    assert page.rows == (("0001", None), ("0002", ""), ("0003", "ёж;\t^строка"), ("0004", "NULL"))
    assert exported.columns == (("id", "value") if fmt.header else ("column0", "column1"))
    assert not list(tmp_path.glob("csv-terminal-export-*"))


def test_export_without_view_owns_and_cleans_prepared_result(tmp_path, monkeypatch):
    _, document = source_document(tmp_path)
    directories = []
    prepare = terminal_model.prepare_view

    def tracked(*args, **kwargs):
        result = prepare(*args, **kwargs)
        directories.append(result[0].result.path.parent)
        return result

    monkeypatch.setattr(terminal_model, "prepare_view", tracked)
    assert export_selection(document, Selection(), tmp_path / "output.csv") == 903
    assert directories and all(not directory.exists() for directory in directories)


@pytest.mark.parametrize("alias", ["source", "symlink", "hardlink"])
def test_export_never_overwrites_source_or_its_aliases(tmp_path, alias):
    source, document = source_document(tmp_path)
    original = source.read_bytes()
    destination = source if alias == "source" else tmp_path / f"{alias}.csv"
    if alias != "source":
        try:
            if alias == "symlink":
                destination.symlink_to(source)
            else:
                destination.hardlink_to(source)
        except OSError as error:
            pytest.skip(f"Filesystem cannot create {alias}: {error}")
        # A new hard link updates source ctime; accept that metadata revision
        # before testing the separate destination-alias guard.
        document, _ = open_document(source, CsvFormat())
    for overwrite in (False, True):
        with pytest.raises(ValueError, match="other than the source"):
            export_selection(document, Selection(), destination, overwrite=overwrite)
    assert source.read_bytes() == original
    assert not list(tmp_path.glob("csv-terminal-export-*"))


def test_existing_destination_requires_confirmation_and_preserves_old_content(
    tmp_path, monkeypatch
):
    _, document = source_document(tmp_path)
    destination = tmp_path / "existing.csv"
    destination.write_bytes(b"previous destination")

    def forbidden(*args, **kwargs):
        raise AssertionError("unconfirmed overwrite must stop before scanning")

    original = terminal_model.prepare_view
    monkeypatch.setattr(terminal_model, "prepare_view", forbidden)
    with pytest.raises(FileExistsError, match="Confirm overwrite"):
        export_selection(document, Selection(), destination)
    assert destination.read_bytes() == b"previous destination"
    monkeypatch.setattr(terminal_model, "prepare_view", original)
    assert export_selection(document, Selection(), destination, overwrite=True) == 903
    assert destination.read_bytes().startswith(b'"id","tag","value","rank"')


@pytest.mark.parametrize("outcome", ["cancel", "revision", "io-error"])
@pytest.mark.parametrize("existing", [False, True])
def test_export_failure_before_publication_preserves_output_and_cleans_resources(
    tmp_path, monkeypatch, outcome, existing
):
    source, document = source_document(tmp_path)
    destination = tmp_path / "output.csv"
    if existing:
        destination.write_bytes(b"keep old destination")
    token = Cancellation()
    directories = []
    prepare = terminal_model.prepare_view
    write = terminal_export.write_csv_records

    def tracked(*args, **kwargs):
        result = prepare(*args, **kwargs)
        directories.append(result[0].result.path.parent)
        return result

    def interrupted(headers, rows, output, fmt, cancel):
        if outcome == "io-error":
            output.write_text("partial output")
            assert next(rows)
            raise OSError("disk write failed")
        count = write(headers, rows, output, fmt, cancel)
        if outcome == "cancel":
            token.cancel()
        else:
            source.write_text("id\nchanged source\n", encoding="utf-8")
        return count

    monkeypatch.setattr(terminal_model, "prepare_view", tracked)
    monkeypatch.setattr(terminal_export, "write_csv_records", interrupted)
    expected_error = {
        "cancel": CancelledError,
        "revision": SourceChangedError,
        "io-error": OSError,
    }[outcome]
    with pytest.raises(expected_error):
        export_selection(document, Selection(), destination, cancel=token, overwrite=existing)
    assert (
        destination.read_bytes() == b"keep old destination"
        if existing
        else not destination.exists()
    )
    assert directories and all(not directory.exists() for directory in directories)
    assert not list(tmp_path.glob("csv-terminal-export-*"))
    assert token.active is None


@pytest.mark.parametrize("existing", [False, True])
def test_destination_changed_during_export_is_never_clobbered(tmp_path, monkeypatch, existing):
    _, document = source_document(tmp_path)
    destination = tmp_path / "output.csv"
    if existing:
        destination.write_text("old destination")
    write = terminal_export.write_csv_records

    def changed(*args, **kwargs):
        count = write(*args, **kwargs)
        destination.write_text("external change during export")
        return count

    monkeypatch.setattr(terminal_export, "write_csv_records", changed)
    error = ValueError if existing else FileExistsError
    with pytest.raises(error, match="destination (changed|appeared)"):
        export_selection(document, Selection(), destination, overwrite=existing)
    assert destination.read_text() == "external change during export"
    assert not list(tmp_path.glob("csv-terminal-export-*"))


def test_new_destination_publication_uses_atomic_no_overwrite(tmp_path, monkeypatch):
    _, document = source_document(tmp_path)
    destination = tmp_path / "output.csv"
    link = os.link

    def racing_link(source, target, *args, **kwargs):
        Path(target).write_text("writer won after last metadata check")
        return link(source, target, *args, **kwargs)

    monkeypatch.setattr(terminal_export.os, "link", racing_link)
    with pytest.raises(FileExistsError):
        export_selection(document, Selection(), destination)
    assert destination.read_text() == "writer won after last metadata check"
    assert not list(tmp_path.glob("csv-terminal-export-*"))


def test_export_rejects_mismatched_closed_view_and_changed_source(tmp_path):
    source, document = source_document(tmp_path)
    selection = Selection(sort_column="id", descending=True)
    view, _ = terminal_model.prepare_view(document, selection)
    destination = tmp_path / "output.csv"
    try:
        with pytest.raises(ValueError, match="does not match"):
            export_selection(document, Selection(), destination, view=view)
        source.write_text("id\nchanged\n")
        with pytest.raises(SourceChangedError):
            export_selection(document, selection, destination, view=view)
    finally:
        view.close()
    assert not destination.exists()


def test_export_rejects_closed_view_without_creating_output(tmp_path):
    _, document = source_document(tmp_path)
    view, _ = terminal_model.prepare_view(document, Selection())
    view.close()
    destination = tmp_path / "output.csv"
    with pytest.raises(ValueError, match="closed"):
        export_selection(document, Selection(), destination, view=view)
    assert not destination.exists()


@pytest.mark.parametrize("alias", ["symlink", "hardlink"])
def test_source_alias_introduced_before_publication_is_rejected(tmp_path, monkeypatch, alias):
    source, document = source_document(tmp_path)
    original = source.read_bytes()
    destination = tmp_path / "output.csv"
    destination.write_text("previous output")
    write = terminal_export.write_csv_records

    def swapped(*args, **kwargs):
        count = write(*args, **kwargs)
        destination.unlink()
        try:
            if alias == "symlink":
                destination.symlink_to(source)
            else:
                destination.hardlink_to(source)
        except OSError as error:
            pytest.skip(f"Filesystem cannot create {alias}: {error}")
        return count

    monkeypatch.setattr(terminal_export, "write_csv_records", swapped)
    # Hard-link creation also changes source ctime, so the accepted-revision
    # guard may reject first. Either rejection must leave the source untouched.
    with pytest.raises((ValueError, SourceChangedError)):
        export_selection(document, Selection(), destination, overwrite=True)
    assert source.read_bytes() == original and destination.samefile(source)
    assert not list(tmp_path.glob("csv-terminal-export-*"))


def test_confirmed_symlink_output_replaces_link_and_preserves_its_old_target(tmp_path):
    _, document = source_document(tmp_path)
    target = tmp_path / "other.csv"
    target.write_text("old target stays untouched")
    destination = tmp_path / "output.csv"
    try:
        destination.symlink_to(target)
    except OSError as error:
        pytest.skip(f"Filesystem cannot create symlink: {error}")
    with pytest.raises(FileExistsError):
        export_selection(document, Selection(), destination)
    assert export_selection(document, Selection(), destination, overwrite=True) == 903
    assert not destination.is_symlink() and destination.is_file()
    assert target.read_text() == "old target stays untouched"


def test_new_destination_on_filesystem_without_links_reports_error_and_cleans_output(
    tmp_path, monkeypatch
):
    _, document = source_document(tmp_path)
    destination = tmp_path / "output.csv"

    def unsupported(*args, **kwargs):
        raise OSError(errno.ENOTSUP, "Operation not supported")

    monkeypatch.setattr(terminal_export.os, "link", unsupported)
    with pytest.raises(OSError, match="Choose another destination folder"):
        export_selection(document, Selection(), destination)
    assert not destination.exists()
    assert not list(tmp_path.glob("csv-terminal-export-*"))


def test_unencodable_export_preserves_existing_destination_and_borrowed_view(tmp_path):
    source = tmp_path / "emoji.csv"
    source.write_text("value\n😸\n", encoding="utf-8")
    document, _ = open_document(source, CsvFormat())
    view, _ = terminal_model.prepare_view(document, Selection())
    destination = tmp_path / "output.csv"
    destination.write_bytes(b"previous destination")
    try:
        with pytest.raises(UnicodeEncodeError):
            export_selection(
                document,
                Selection(),
                destination,
                CsvFormat(encoding="cp1251"),
                view=view,
                overwrite=True,
            )
        assert destination.read_bytes() == b"previous destination"
        assert view.result.path.exists() and terminal_model.view_count(view) == 1
        assert not list(tmp_path.glob("csv-terminal-export-*"))
    finally:
        view.close()


@pytest.mark.parametrize("header", [True, False])
def test_empty_selection_export_preserves_header_setting(tmp_path, header):
    _, document = source_document(tmp_path)
    destination = tmp_path / "empty.csv"
    selection = Selection(filters=(("tag", "no such tag"),), visible_columns=("value",))
    assert export_selection(document, selection, destination, CsvFormat(header=header)) == 0
    assert destination.read_text() == ('"value"\n' if header else "")


def test_export_wide_result_streams_projected_values_in_selected_order(tmp_path):
    source = tmp_path / "wide.csv"
    columns = [f"c{i:04}" for i in range(2050)]
    source.write_text(
        ",".join(columns)
        + "\n"
        + "\n".join(",".join(f"{row:04}-{column:04}" for column in range(2050)) for row in range(5))
        + "\n"
    )
    document, _ = open_document(source, CsvFormat())
    selection = Selection(
        sort_column=columns[1000],
        descending=True,
        visible_columns=(columns[1], columns[-1]),
        column_order=(columns[-1], columns[1]),
    )
    view, page = terminal_model.prepare_view(document, selection)
    try:
        assert page.columns == (columns[-1], columns[1])
        output = tmp_path / "selected.csv"
        assert export_selection(document, selection, output, view=view) == 5
        with output.open(newline="") as handle:
            assert list(csv.reader(handle)) == [
                [columns[-1], columns[1]],
                *[[f"{row:04}-2049", f"{row:04}-0001"] for row in range(4, -1, -1)],
            ]
    finally:
        view.close()

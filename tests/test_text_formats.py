import csv
import io
import json

import pytest

from csv_workbench.text_formats import clipboard_text


@pytest.mark.parametrize("fmt,delimiter", [("CSV", ","), ("TSV", "\t")])
def test_delimited_copy_round_trip(fmt, delimiter):
    text = clipboard_text(["a", "b"], [('a,\t"\n', None)], fmt)
    assert list(csv.reader(io.StringIO(text), delimiter=delimiter)) == [['a,\t"\n', ""]]


def test_json_copy_preserves_unicode_and_null():
    assert json.loads(clipboard_text(["id", "note"], [("Привет", None)], "JSON")) == [
        {"id": "Привет", "note": None}
    ]


@pytest.mark.parametrize("fmt,delimiter", [("CSV", ","), ("TSV", "\t")])
def test_delimited_copy_quotes_empty_strings_and_keeps_null_bare(fmt, delimiter):
    from csv_workbench.core import format_records

    rows = [(None, '', 'NULL', f'ёж{delimiter}"\r\nnext')]
    text = clipboard_text(['a', 'b', 'c', 'd'], rows, fmt)
    assert text.startswith(delimiter + '""' + delimiter + 'NULL' + delimiter)
    assert format_records((text, False), delimiter, nullable=True) == [list(rows[0])]


def test_markdown_escapes_structure_and_raw_html():
    text = clipboard_text(["a|b"], [("x\\y|z\r\n<script>",), (None,)], "Markdown")
    assert text == "| a\\|b |\n| --- |\n| x\\\\y\\|z<br>&lt;script&gt; |\n|  |\n"


def test_clipboard_limit_counts_utf8_bytes_and_stops_consuming():
    def rows():
        yield ("я" * 5,)
        raise AssertionError("Should stop before reading the next row")

    with pytest.raises(ValueError, match="4 MiB"):
        clipboard_text(["a"], rows(), "TSV", limit=9)

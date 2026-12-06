import pytest

from csv_workbench.core import (
    Cancellation,
    CsvFormat,
    Selection,
    count_rows,
    detect_delimiter,
    export_csv,
    file_revision,
    prepare_editable_result,
    prepare_result,
    preview_format,
    query_csv,
    read_columns,
    read_format_sample,
    read_page,
    save_csv,
)
from csv_workbench.session import load_session, save_session


@pytest.mark.parametrize(("delimiter", "header"), [(";", True), ("\t", False), (",", False), ("|", True), ("'", False)])
def test_format_is_shared_by_preview_sort_unique_export_and_save(tmp_path, delimiter, header):
    path = tmp_path / "input.csv"
    prefix = f"id{delimiter}label\r\n" if header else ""
    path.write_bytes((prefix + f'2{delimiter}"чай, кофе"\r\n1{delimiter}чaj\r\n').encode("utf-16"))
    fmt = CsvFormat(delimiter, header)
    sample = read_format_sample(path)
    if delimiter in ",;\t":
        assert detect_delimiter(sample) == delimiter
    columns = ["id", "label"] if header else ["column0", "column1"]
    assert preview_format(sample, fmt) == (columns, [["2", "чай, кофе"], ["1", "чaj"]])
    assert count_rows(path, fmt=fmt) == 2
    assert read_page(path, 0, fmt=fmt)[0] == columns
    selection = Selection(sort_column=columns[0], visible_columns=(columns[1],))
    assert read_page(path, 0, selection, fmt=fmt)[1] == [("чaj",), ("чай, кофе",)]
    result = prepare_editable_result(path, selection, {(0, 0): "0"}, cancel=Cancellation(), fmt=fmt)
    with result.scratch:
        assert result.page(0)[1] == [(0, "чай, кофе"), (1, "чaj")]
    unique = prepare_result(path, Selection(), distinct=columns[1], fmt=fmt)
    with unique.scratch:
        assert dict(unique.page(0)[1]) == {"чай, кофе": 1, "чaj": 1}
    assert query_csv(path, "SELECT count(*) FROM csv_data", fmt=fmt)[1] == [(2,)]

    output = tmp_path / "export.csv"
    export_csv(path, output, selection, fmt=fmt)
    assert read_page(output, 0) == ([columns[1]], [("чaj",), ("чай, кофе",)], False)
    save_csv(path, path, {(0, 1): "new"}, file_revision(path), fmt=fmt)
    assert read_page(path, 0, fmt=fmt) == (columns, [("2", "new"), ("1", "чaj")], False)
    session = tmp_path / "saved.csvsession"
    save_session(session, path, selection, fmt)
    assert load_session(session) == (path.resolve(), selection, fmt)


def test_manual_format_and_bounded_preview():
    sample = ('1;"line\ncontinued"\n2;next\n3;"partial\n', True)
    assert detect_delimiter(sample) == ";"
    assert preview_format(sample, CsvFormat(";", False))[1] == [
        ["1", "line\ncontinued"],
        ["2", "next"],
    ]
    assert preview_format(sample, CsvFormat(";", True))[0] == ["1", "line\ncontinued"]
    assert len(preview_format(("a,b\n" * 40, False), CsvFormat())[1]) == 10


def test_old_session_defaults_to_comma_and_header(tmp_path):
    import json

    session = tmp_path / "old.csvsession"
    source = tmp_path / "source.csv"
    save_session(session, source, Selection())
    data = json.loads(session.read_text(encoding="utf-8"))
    del data["format"]
    session.write_text(json.dumps(data), encoding="utf-8")
    assert load_session(session) == (source.resolve(), Selection(), CsvFormat())


@pytest.mark.parametrize("delimiter", ["", "||", '"', "\n", "\x00", "§", None])
def test_invalid_custom_delimiter(delimiter):
    with pytest.raises(ValueError, match="delimiter"):
        CsvFormat(delimiter)


def test_manual_encoding_and_quote_apply_to_full_file(tmp_path):
    path = tmp_path / "input.csv"
    fmt = CsvFormat(";", True, "cp1251", "'")
    text = "id;label\n2;'чай; кофе\nи ''сахар'''\n1;молоко\n"
    path.write_bytes(text.encode("cp1251"))
    rows = [("2", "чай; кофе\nи 'сахар'"), ("1", "молоко")]
    assert preview_format(read_format_sample(path, fmt.encoding), fmt) == (
        ["id", "label"],
        [list(row) for row in rows],
    )
    assert read_page(path, 0, fmt=fmt)[1] == rows
    assert count_rows(path, fmt=fmt) == 2
    assert query_csv(path, "SELECT label FROM csv_data ORDER BY id", fmt=fmt)[1] == [
        (row[1],) for row in reversed(rows)
    ]
    selection = Selection(sort_column="id")
    result = prepare_result(path, selection, fmt=fmt)
    with result.scratch:
        assert result.page(0)[1] == rows[::-1]
    result = prepare_result(path, Selection(), distinct="label", fmt=fmt)
    with result.scratch:
        assert dict(result.page(0)[1]) == {row[1]: 1 for row in rows}
    output = tmp_path / "export.csv"
    export_csv(path, output, selection, fmt=fmt)
    assert read_page(output, 0)[1] == rows[::-1]

    revision = file_revision(path)
    with pytest.raises(UnicodeEncodeError):
        save_csv(path, path, {(0, 1): "🙂"}, revision, fmt=fmt)
    assert path.read_bytes() == text.encode("cp1251")
    save_csv(path, path, {(0, 1): "новый; чай"}, revision, fmt=fmt)
    assert "'новый; чай'".encode("cp1251") in path.read_bytes()
    assert read_page(path, 0, fmt=fmt)[1][0] == ("2", "новый; чай")

    session = tmp_path / "saved.csvsession"
    save_session(session, path, selection, fmt)
    assert load_session(session) == (path.resolve(), selection, fmt)


@pytest.mark.parametrize("quote", ["", "''", ",", "\n", "«"])
def test_invalid_quote(quote):
    with pytest.raises(ValueError, match="quote"):
        CsvFormat(quote=quote)


@pytest.mark.parametrize('delimiter,quote', [(',', '"'), (';', "'"), ('\t', '"'), ('|', '"')])
@pytest.mark.parametrize('header', [False, True])
def test_preview_distinguishes_null_empty_and_quoted_syntax(tmp_path, delimiter, quote, header):
    import csv
    import io

    output = io.StringIO(newline='')
    writer = csv.writer(output, delimiter=delimiter, quotechar=quote, quoting=csv.QUOTE_NOTNULL)
    if header:
        writer.writerow(['id', 'missing', 'empty', 'text'])
    writer.writerows([('0', None, '', f'a{delimiter}b\r\n{quote}quoted{quote}'),
                      ('1', '', None, 'NULL')])
    path = tmp_path / 'sample.csv'
    path.write_bytes(output.getvalue().encode('utf-16'))
    fmt = CsvFormat(delimiter, header, 'utf-16', quote)
    before = path.read_bytes()
    columns, rows = preview_format(read_format_sample(path, fmt.encoding), fmt)
    assert columns == (['id', 'missing', 'empty', 'text'] if header else
                       ['column0', 'column1', 'column2', 'column3'])
    assert rows == [['0', None, '', f'a{delimiter}b\r\n{quote}quoted{quote}'],
                    ['1', '', None, 'NULL']]
    assert rows == [list(row) for row in read_page(path, 0, fmt=fmt)[1]]
    assert path.read_bytes() == before


@pytest.mark.parametrize('header', [False, True])
def test_single_column_preview_keeps_null_physical_record(header):
    sample = (('v\n' if header else '') + '\n""\nNULL\n', False)
    assert preview_format(sample, CsvFormat(header=header)) == (
        ['v'] if header else ['column0'], [[None], [''], ['NULL']])


def test_nullable_preview_truncated_multiline_and_literal_quotes():
    sample = ('a,b,c\r\n,"","line\r\nwith ""quote"""\r\nx"y,,\r\n9,"unfinished', True)
    assert preview_format(sample, CsvFormat()) == (
        ['a', 'b', 'c'], [[None, '', 'line\r\nwith "quote"'], ['x"y', None, None]])
    assert preview_format(('a,b\n\n1,\n', False), CsvFormat())[1] == [['1', None]]


@pytest.mark.parametrize('header', [False, True])
@pytest.mark.parametrize('delimiter,quote,encoding', [
    (',', '"', 'utf-8-sig'), (';', "'", 'utf-16'), ('|', '^', 'cp1251'),
])
def test_mixed_record_endings_preserve_quoted_newlines_and_nullable_values(
    tmp_path, header, delimiter, quote, encoding,
):
    import csv
    import io

    path = tmp_path / 'mixed.csv'
    fmt = CsvFormat(delimiter, header, encoding, quote)
    columns = ['id', 'missing', 'empty', 'text'] if header else [f'column{i}' for i in range(4)]
    rows = [('0001', None, '', f'ёж{delimiter}{quote}quote{quote}\rinside\nnext\r\nlast'),
            ('0002', '', None, 'NULL'), ('0003', 'tail', '', '\r\n\n\r')]
    records = []
    if header:
        records.append(delimiter.join(columns) + '\n')
    for row, ending in zip(rows, ['\r', '\r\n', '\n'], strict=True):
        stream = io.StringIO(newline='')
        csv.writer(stream, delimiter=delimiter, quotechar=quote, quoting=csv.QUOTE_NOTNULL,
                   lineterminator='\r\n').writerow(row)
        records.append(stream.getvalue()[:-2] + ending)
    original = ''.join(records).encode(encoding)
    path.write_bytes(original)

    assert preview_format(read_format_sample(path, encoding), fmt) == (
        columns, [list(row) for row in rows],
    )
    assert read_columns(path, fmt=fmt) == columns
    assert read_page(path, 0, fmt=fmt, limit=2) == (columns, rows[:2], True)
    assert read_page(path, 2, fmt=fmt, limit=2) == (columns, rows[2:], False)
    assert count_rows(path, fmt=fmt) == len(rows)
    assert query_csv(path, f'SELECT * FROM csv_data ORDER BY "{columns[0]}" DESC', fmt=fmt) == (
        columns, rows[::-1], False,
    )
    assert path.read_bytes() == original

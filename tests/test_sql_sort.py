import duckdb
import pytest

from csv_workbench.sql_sort import thin_sorted_query


@pytest.fixture
def source():
    with duckdb.connect() as connection:
        connection.execute('''
            CREATE TABLE csv_data (
                id VARCHAR, label VARCHAR, amount VARCHAR, missing VARCHAR, empty VARCHAR,
                "odd name" VARCHAR, source_name VARCHAR
            )
        ''')
        connection.executemany("INSERT INTO csv_data VALUES (?, ?, ?, ?, ?, ?, ?)", [
            ("10", "ёж", "2", None, "", "space", "source-10"),
            ("2", "z", "-10", None, "", "quote'", "source-2"),
            ("1", "Ёж", "11", None, "", "semicolon;", "source-1"),
            ("3", None, "-2", None, "", "Привет", "source-3"),
            ("0", "", "0", None, "", "newline\ntext", "source-0"),
            ("2", "z", "-10", None, "", "quote'", "source-2"),
        ])
        columns = connection.table("csv_data").columns
        rowid_name = 'hidden "row;id"'
        source_query = 'SELECT row_number() OVER () - 1 AS "hidden ""row;id""", * FROM csv_data'
        yield connection, columns, source_query, rowid_name


@pytest.mark.parametrize("sql", [
    "SELECT * FROM csv_data ORDER BY id DESC",
    "SELECT * FROM csv_data ORDER BY CAST(amount AS INTEGER), label DESC NULLS FIRST, id",
    "SELECT * FROM csv_data WHERE label IS NOT NULL AND CAST(amount AS INTEGER) >= 0 ORDER BY id",
    ("SELECT data.* FROM csv_data AS data WHERE data.empty = '' "
     "ORDER BY CAST(data.amount AS INTEGER) DESC, data.id"),
    'SELECT * FROM csv_data AS "quoted alias" ORDER BY "quoted alias"."odd name" DESC, 1',
    "SELECT csv_data.* FROM csv_data ORDER BY csv_data.id DESC",
    'SELECT * FROM "CSV_DATA" ORDER BY id DESC',
    "SELECT * FROM main.csv_data ORDER BY id DESC",
    "SELECT * FROM csv_data ORDER BY 2 DESC NULLS FIRST, 1",
    "SELECT * FROM csv_data ORDER BY #2 DESC NULLS FIRST, id",
    "SELECT * FROM csv_data ORDER BY ALL DESC NULLS FIRST",
    "SELECT * FROM csv_data ORDER BY COLUMNS(*) DESC NULLS FIRST",
    "SELECT * FROM csv_data ORDER BY label COLLATE NOCASE, id",
    "SELECT * FROM csv_data ORDER BY id DESC LIMIT 3 OFFSET 2",
    "SELECT * FROM csv_data ORDER BY id DESC LIMIT 0",
    "SELECT * FROM csv_data ORDER BY id DESC OFFSET 3",
    "SELECT * FROM csv_data ORDER BY id DESC OFFSET 1000000000",
    ("-- leading comment\nSELECT /* projection */ * FROM csv_data "
     "ORDER BY 1 DESC, 2; -- trailing comment\n"),
])
def test_thin_sort_selects_only_identities_and_retains_duckdb_semantics(source, sql):
    connection, columns, source_query, rowid_name = source
    expected = connection.sql(sql).fetchall()
    narrow = thin_sorted_query(
        connection, sql, columns, source_query=source_query, rowid_name=rowid_name,
    )
    assert narrow is not None
    selection = connection.sql(narrow)
    assert selection.columns == [rowid_name]
    selected = selection.fetchall()
    rows_by_id = {row[0]: row[1:] for row in connection.sql(source_query).fetchall()}
    actual = [rows_by_id[row[0]] for row in selected]
    assert actual == expected
    assert [[type(value) for value in row] for row in actual] == [
        [type(value) for value in row] for row in expected
    ]


@pytest.mark.parametrize("sql", [
    "SELECT * FROM csv_data",
    "SELECT label, id FROM csv_data ORDER BY id DESC",
    "SELECT *, CAST(amount AS INTEGER) AS number FROM csv_data ORDER BY number",
    "SELECT DISTINCT * FROM csv_data ORDER BY id",
    "SELECT * FROM csv_data GROUP BY ALL ORDER BY id",
    "SELECT * FROM csv_data GROUP BY ALL HAVING count(*) > 0 ORDER BY id",
    "SELECT * FROM csv_data QUALIFY row_number() OVER (ORDER BY id) < 3 ORDER BY id",
    "SELECT a.* FROM csv_data a JOIN csv_data b ON a.id = b.id ORDER BY a.id",
    "SELECT * FROM (SELECT * FROM csv_data) data ORDER BY id",
    "WITH data AS (SELECT * FROM csv_data) SELECT * FROM data ORDER BY id",
    "WITH unused AS (SELECT 1) SELECT * FROM csv_data ORDER BY id",
    "SELECT * EXCLUDE (missing, empty) FROM csv_data ORDER BY id",
    "SELECT * RENAME (id AS row_id) FROM csv_data ORDER BY row_id",
    "SELECT * REPLACE (upper(label) AS label) FROM csv_data ORDER BY label",
    "SELECT COLUMNS(*) FROM csv_data ORDER BY id",
    "SELECT * FROM csv_data USING SAMPLE 20 PERCENT ORDER BY id",
    "SELECT * FROM csv_data TABLESAMPLE 20 PERCENT ORDER BY id",
    "SELECT * FROM csv_data ORDER BY COLUMNS('id')",
    "SELECT * FROM csv_data ORDER BY lower(COLUMNS(*))",
    "SELECT * FROM csv_data WHERE COLUMNS('id') IS NOT NULL ORDER BY id",
    "SELECT * FROM csv_data WHERE #1 = '10' ORDER BY id",
    "SELECT * FROM csv_data ORDER BY CAST(#1 AS INTEGER) DESC",
    "SELECT * FROM csv_data ORDER BY hash(csv_data)",
    "SELECT * FROM csv_data AS data ORDER BY hash(DATA)",
    "SELECT * FROM csv_data WHERE length(to_json(csv_data)) > 0 ORDER BY id",
    "SELECT * FROM csv_data WHERE length(current_query()) > 0 ORDER BY id",
    "SELECT * FROM csv_data ORDER BY current_query(), id",
    "SELECT * FROM csv_data ORDER BY (SELECT max(amount) FROM csv_data), id",
    "SELECT * FROM csv_data ORDER BY list_transform([CAST(amount AS INTEGER)], x -> x + 1), id",
    "SELECT * FROM csv_data WHERE EXISTS (SELECT 1) ORDER BY id",
    "SELECT * FROM csv_data ORDER BY row_number() OVER (ORDER BY id)",
    "SELECT * FROM csv_data ORDER BY id LIMIT 50 PERCENT",
    "SELECT * FROM csv_data UNION ALL SELECT * FROM csv_data ORDER BY id",
    "SELECT * FROM csv_data ORDER BY main.csv_data.id",
    "SELECT * FROM csv_data ORDER BY id; SELECT 1",
])
def test_unsupported_sort_keeps_the_native_query_path(source, sql):
    connection, columns, source_query, rowid_name = source
    # These are valid DuckDB SELECTs: rejection belongs to the optimization,
    # leaving the caller's original SQL and its native behavior intact.
    connection.extract_statements(sql)
    assert thin_sorted_query(
        connection, sql, columns, source_query=source_query, rowid_name=rowid_name,
    ) is None


def test_thin_sort_does_not_create_catalog_objects_or_change_user_sql(source):
    connection, columns, source_query, rowid_name = source
    before = connection.execute("SELECT * FROM duckdb_views()").fetchall()
    sql = 'SELECT * FROM csv_data WHERE "odd name" <> \'semicolon;\' ORDER BY id'
    assert thin_sorted_query(
        connection, sql, columns, source_query=source_query, rowid_name=rowid_name,
    ) is not None
    assert connection.execute("SELECT * FROM duckdb_views()").fetchall() == before
    assert connection.sql(sql).columns == columns

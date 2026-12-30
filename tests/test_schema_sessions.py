"""Sessions bind layouts to the saved schema without storing unsaved data."""

import json

import pytest

from csv_workbench.core import CsvFormat, Selection
from csv_workbench.session import (
    load_session,
    load_workspace_session,
    save_session,
    save_workspace_session,
)


def test_bound_session_roundtrip_contains_layout_but_no_unsaved_values(tmp_path):
    source = tmp_path / 'input.csv'
    source.write_text('id,значение\n1,original\n', encoding='utf-8')
    session = tmp_path / 'layout.csvsession'
    selection = Selection(visible_columns=('значение',), pinned_columns=('значение',))
    save_session(session, source, selection, schema_headers=('id', 'значение'),
                 saved_headers=('id', 'значение'))
    data = json.loads(session.read_text(encoding='utf-8'))
    assert data['schema_headers'] == ['id', 'значение']
    assert 'edits' not in data and 'history' not in data
    assert load_session(session) == (source.resolve(), selection, CsvFormat())
    source.write_text('id,значение\n2,changed\n', encoding='utf-8')
    assert load_session(session)[1] == selection


@pytest.mark.parametrize('saved', [('id', 'old'), ('id',), ('old', 'id')])
def test_unsaved_schema_cannot_replace_existing_session(tmp_path, saved):
    source = tmp_path / 'input.csv'
    source.write_text('id,new\n1,x\n', encoding='utf-8')
    session = tmp_path / 'layout.csvsession'
    save_session(session, source, Selection())
    original = session.read_bytes()
    with pytest.raises(ValueError, match='Save schema changes'):
        save_session(session, source, Selection(), schema_headers=('id', 'new'), saved_headers=saved)
    assert session.read_bytes() == original


@pytest.mark.parametrize('changed', ['id,new\n1,x\n', 'value,id\nx,1\n', 'id\n1\n'])
def test_bound_session_rejects_replaced_or_reordered_schema(tmp_path, changed):
    source = tmp_path / 'input.csv'
    source.write_text('id,value\n1,x\n', encoding='utf-8')
    session = tmp_path / 'layout.csvsession'
    save_session(session, source, Selection(sort_column='value'), schema_headers=('id', 'value'))
    original = session.read_bytes()
    source.write_text(changed, encoding='utf-8')
    with pytest.raises(ValueError, match='column schema does not match'):
        load_session(session)
    assert session.read_bytes() == original


@pytest.mark.parametrize('invalid', [None, [], ['id', 'id'], ['id', ''], [True, 'value'], 'id'])
def test_invalid_schema_binding_is_rejected_without_removing_session(tmp_path, invalid):
    source = tmp_path / 'input.csv'
    source.write_text('id,value\n1,x\n', encoding='utf-8')
    session = tmp_path / 'layout.csvsession'
    save_session(session, source, Selection())
    data = json.loads(session.read_text(encoding='utf-8'))
    data['schema_headers'] = invalid
    session.write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError, match='Invalid session schema binding'):
        load_session(session)
    assert session.exists()


def test_bound_workspace_mixes_legacy_and_bound_tabs(tmp_path):
    first, second = tmp_path / 'first.csv', tmp_path / 'second.tsv'
    first.write_text('id,value\n1,x\n', encoding='utf-8')
    second.write_text('1\tx\n2\ty\n', encoding='utf-8')
    path = tmp_path / 'workspace.csvsession'
    fmt = CsvFormat('\t', False)
    selection = Selection(pinned_columns=('column1',))
    tabs = [
        (first, Selection(), CsvFormat()),
        (second, selection, fmt, ('column0', 'column1'), ('column0', 'column1')),
    ]
    save_workspace_session(path, tabs, 1)
    restored, active = load_workspace_session(path)
    assert active == 1
    assert restored == [(first.resolve(), Selection(), CsvFormat()), (second.resolve(), selection, fmt)]
    second.write_text('1\tx\tnew\n', encoding='utf-8')
    with pytest.raises(ValueError, match='column schema does not match'):
        load_workspace_session(path)


def test_bound_session_checks_disk_schema_before_writing(tmp_path):
    source = tmp_path / 'input.csv'
    source.write_text('value,id\nx,1\n', encoding='utf-8')
    path = tmp_path / 'layout.csvsession'
    with pytest.raises(ValueError, match='column schema does not match'):
        save_session(path, source, Selection(), schema_headers=('id', 'value'))
    assert not path.exists()


def test_legacy_sessions_still_load_without_opening_source(tmp_path):
    source = tmp_path / 'missing.csv'
    path = tmp_path / 'legacy.csvsession'
    save_session(path, source, Selection(visible_columns=('legacy-name',)))
    assert load_session(path)[1].visible_columns == ('legacy-name',)


def test_headerless_alias_session_fails_with_explicit_preservation_guidance(tmp_path):
    source = tmp_path / 'headerless.csv'
    source.write_text('1,value\n', encoding='utf-8')
    path = tmp_path / 'aliases.csvsession'
    with pytest.raises(ValueError, match='Headerless column aliases require a CSV header'):
        save_session(path, source, Selection(), CsvFormat(header=False),
                     schema_headers=('column0', 'alias'), saved_headers=('column0', 'alias'))
    assert not path.exists()

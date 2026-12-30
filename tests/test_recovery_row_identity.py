"""Never retarget old headerless patches after preserving leading NULL rows."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from csv_workbench.core import (
    NEW_ROW,
    Cancellation,
    CsvFormat,
    Selection,
    file_revision,
    read_editable_page,
)
from csv_workbench.edits import DiskBatch, DiskEdits
from csv_workbench.recovery import RecoveryJournal, checkpoint_data, disk_recovery, read_checkpoint
from csv_workbench.schema import DocumentSchema


@pytest.fixture
def journal(tmp_path):
    value = RecoveryJournal(tmp_path / 'recovery')
    yield value
    value.close(discard=True).result(timeout=5)


def checkpoint(source, storage='dict', *, fmt=None, headers=('column0',)):
    fmt = fmt or CsvFormat(header=False)
    if storage == 'dict':
        edits, history, saved = {(1, 0): 'edited'}, [[((1, 0), '', 'edited')]], None
    else:
        before = DiskEdits()
        edits = before.updated([((1, 0), 'edited')], cancel=Cancellation())
        if storage == 'schema':
            edits = edits.with_schema(DocumentSchema.initial(headers).rename(0, 'alias'))
            headers = ('alias',)
        batch = DiskBatch(before, edits, 1)
        if storage == 'schema':
            batch.before_selection = batch.after_selection = Selection()
        history, saved = [batch], before
    return checkpoint_data(source, Selection(), fmt, file_revision(source), list(headers),
                           edits, history, 1, 0, NEW_ROW, saved=saved)


def remove_marker(journal):
    path = journal.directory / 'state.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    data.pop('row_identity_version')
    path.write_text(json.dumps(data), encoding='utf-8')
    return path, path.read_bytes()


@pytest.mark.parametrize('storage', ['dict', 'disk', 'schema'])
@pytest.mark.parametrize('ending', ['\n', '\r', '\r\n'], ids=['LF', 'CR', 'CRLF'])
def test_new_checkpoint_restores_headerless_leading_null_without_row_shift(
    tmp_path, journal, storage, ending,
):
    source = tmp_path / 'input.csv'
    source.write_bytes((ending + '""' + ending + 'tail' + ending).encode('utf-8'))
    data = checkpoint(source, storage)
    assert data['row_identity_version'] == 2
    assert data['version'] == {'dict': 1, 'disk': 2, 'schema': 3}[storage]
    journal.write(data).result(timeout=5)
    state = read_checkpoint(journal.directory)
    disk_recovery(state, Cancellation())
    _, rows, more = read_editable_page(source, 0, state.selection, state.edits,
                                       fmt=state.fmt, cancel=Cancellation())
    assert rows == [(0, None), (1, 'edited'), (2, 'tail')] and not more


@pytest.mark.parametrize('storage', ['dict', 'disk', 'schema'])
@pytest.mark.parametrize('ending', ['\n', '\r', '\r\n'], ids=['LF', 'CR', 'CRLF'])
def test_markerless_checkpoint_with_ambiguous_leading_null_is_kept_unapplied(
    tmp_path, journal, storage, ending,
):
    source = tmp_path / 'input.csv'
    original = (ending + 'original' + ending + 'tail' + ending).encode('utf-8')
    source.write_bytes(original)
    journal.write(checkpoint(source, storage)).result(timeout=5)
    path, previous = remove_marker(journal)
    files = sorted(item.name for item in journal.directory.iterdir())
    with pytest.raises(ValueError, match='Cannot safely restore this legacy recovery'):
        read_checkpoint(journal.directory)
    assert path.read_bytes() == previous and source.read_bytes() == original
    assert sorted(item.name for item in journal.directory.iterdir()) == files


@pytest.mark.parametrize('encoding,explicit', [
    ('utf-8-sig', None), ('utf-16', None), ('utf-16-le', 'utf-16-le'), ('cp1251', 'cp1251'),
])
def test_legacy_guard_checks_decoded_record_start_including_bom(tmp_path, journal, encoding, explicit):
    source = tmp_path / 'input.csv'
    text = '\nёж\n'
    if encoding == 'utf-16-le':
        text = '\ufeff' + text
    source.write_bytes(text.encode(encoding))
    journal.write(checkpoint(source, fmt=CsvFormat(header=False, encoding=explicit))).result(timeout=5)
    path, previous = remove_marker(journal)
    with pytest.raises(ValueError, match='bare blank record'):
        read_checkpoint(journal.directory)
    assert path.read_bytes() == previous


@pytest.mark.parametrize('storage', ['dict', 'disk'])
@pytest.mark.parametrize('first', ['first', '""', '"\nquoted"', ' '])
def test_legacy_ordinary_quoted_empty_and_quoted_newline_are_not_rejected(
    tmp_path, journal, storage, first,
):
    source = tmp_path / 'input.csv'
    source.write_text(first + '\nsecond\n', encoding='utf-8', newline='')
    journal.write(checkpoint(source, storage)).result(timeout=5)
    remove_marker(journal)
    state = read_checkpoint(journal.directory)
    assert state.edits[(1, 0)] == 'edited'


@pytest.mark.parametrize('ambiguous_base', [False, True])
def test_legacy_guard_uses_original_base_instead_of_current_saved_file(
    tmp_path, journal, ambiguous_base,
):
    source = tmp_path / 'saved.csv'
    source.write_text('saved\ntail\n' if ambiguous_base else '\ntail\n', encoding='utf-8', newline='')
    with TemporaryDirectory() as directory:
        original = Path(directory) / 'source.csv'
        original.write_text('\ntail\n' if ambiguous_base else 'original\ntail\n',
                            encoding='utf-8', newline='')
        snapshot = type('Snapshot', (), {'name': directory})()
        journal.write(checkpoint(source, 'disk'), snapshot).result(timeout=5)
    path, previous = remove_marker(journal)
    if ambiguous_base:
        with pytest.raises(ValueError, match='bare blank record'):
            read_checkpoint(journal.directory)
    else:
        assert read_checkpoint(journal.directory).edits[(1, 0)] == 'edited'
    assert path.read_bytes() == previous


@pytest.mark.parametrize('invalid', [None, True, 1, 3, '2', 2.0])
def test_unknown_row_identity_marker_is_rejected_without_removing_checkpoint(tmp_path, journal, invalid):
    source = tmp_path / 'input.csv'
    source.write_text('first\nsecond\n', encoding='utf-8')
    data = checkpoint(source)
    data['row_identity_version'] = invalid
    journal.write(data).result(timeout=5)
    path = journal.directory / 'state.json'
    previous = path.read_bytes()
    with pytest.raises(ValueError, match='Unsupported recovery row identity version'):
        read_checkpoint(journal.directory)
    assert path.read_bytes() == previous

from concurrent.futures import CancelledError
from dataclasses import replace
from pathlib import Path

import duckdb
import pytest

from csv_workbench.core import Cancellation
from csv_workbench.edits import NEW_ROW, DiskEdits
from csv_workbench.schema import Column, DocumentSchema


def change(edits, operation, **kwargs):
    return edits.schema_change(operation, headers=['id', 'value', 'note'],
                               cancel=Cancellation(), **kwargs)


def test_schema_identity_survives_rename_delete_and_new_names():
    schema = DocumentSchema.initial(['id', 'value', 'note'])
    renamed = schema.rename(1, 'Значение')
    deleted = renamed.delete(0)
    added = deleted.add('id', '')
    assert schema.headers == ['id', 'value', 'note']
    assert renamed.columns[1].id == deleted.columns[0].id == 1
    assert added.headers == ['Значение', 'note', 'id']
    assert added.columns[-1] == Column(3, 'id', None, '')
    assert schema.revision == 0 and added.revision == 3
    assert not schema.changed and added.changed
    assert DocumentSchema.from_dict(added.to_dict()) == added


@pytest.mark.parametrize('name', ['', '  ', 'a\x00b', 'a\nb', 'a\rb', 'a\tb', 'a\x7fb', 'a\x85b', 'ID'])
def test_invalid_or_conflicting_new_names_are_rejected(name):
    schema = DocumentSchema.initial(['id', 'value'])
    with pytest.raises(ValueError):
        schema.add(name)
    with pytest.raises(ValueError):
        schema.rename(1, name)


def test_null_empty_defaults_headerless_and_last_column():
    schema = DocumentSchema.initial(['column0'])
    assert schema.add('empty', '').columns[-1].default == ''
    assert schema.add('missing').columns[-1].default is None
    with pytest.raises(ValueError, match='at least one'):
        schema.delete(0)
    assert schema.rename(0, 'column0') is schema


@pytest.mark.parametrize('mutation', [
    {'version': True}, {'next_id': True}, {'revision': -1}, {'columns': []},
    {'columns': [{'id': 0, 'name': 'x', 'source_index': 100, 'default': None}]},
    {'columns': [{'id': 0, 'name': 'x', 'source_index': 1, 'default': None}]},
    {'columns': [{'id': True, 'name': 'x', 'source_index': 0, 'default': None}]},
    {'columns': [{'id': 0, 'name': 'x', 'source_index': 0, 'default': []}]},
    {'columns': [{'id': 3, 'name': 'x', 'source_index': 0, 'default': None}]},
    {'columns': [{'id': 0, 'name': 'x', 'source_index': 0, 'default': None, 'bad': 1}]},
])
def test_schema_descriptors_reject_corruption(mutation):
    data = DocumentSchema.initial(['id', 'value', 'note']).to_dict()
    with pytest.raises(ValueError):
        DocumentSchema.from_dict({**data, **mutation})


@pytest.mark.parametrize('operation,name', [
    ('add', 'ID'), ('add', 'bad\tname'), ('rename', 'bad\x7fname'), ('rename', 'VALUE'),
])
def test_schema_deserialization_rejects_changed_or_added_invalid_names(operation, name):
    original = DocumentSchema.initial(['id', 'value'])
    schema = original.add('extra') if operation == 'add' else original.rename(0, 'renamed')
    data = schema.to_dict()
    data['columns'][-1 if operation == 'add' else 0]['name'] = name
    with pytest.raises(ValueError):
        DocumentSchema.from_dict(data)


def test_schema_deserialization_retains_unchanged_legacy_names():
    original = DocumentSchema.initial(['Straße', 'STRASSE', 'legacy\tname'])
    assert DocumentSchema.from_dict(original.to_dict()) == original
    extended = original.add('new column').rename(2, 'clean name')
    assert DocumentSchema.from_dict(extended.to_dict()) == extended


def test_positional_facade_retains_deleted_raw_patches_and_old_history():
    original = DiskEdits().updated([((0, 0), 'ID'), ((0, 1), 'VALUE'), ((0, 2), 'NOTE')],
                                   cancel=Cancellation())
    batch = change(original, 'delete', column=0)
    assert batch.before.schema is None
    assert dict(batch.before.items()) == {(0, 0): 'ID', (0, 1): 'VALUE', (0, 2): 'NOTE'}
    after = batch.after
    assert after.schema.headers == ['value', 'note']
    assert after.count == 3 and len(after) == 2
    assert dict(after.items()) == {(0, 0): 'VALUE', (0, 1): 'NOTE'}
    assert list(after.iter_rows(cancel=Cancellation())) == [(0, {0: 'VALUE', 1: 'NOTE'})]
    assert after.columns == {0, 1}
    updated = after.updated([((0, 0), 'new value')], cancel=Cancellation())
    assert updated[(0, 0)] == 'new value' and updated[(0, 1)] == 'NOTE'
    assert original[(0, 0)] == 'ID' and original[(0, 1)] == 'VALUE'
    updated[(0, 1)] = 'new note'
    del updated[(0, 0)]
    assert dict(updated.items()) == {(0, 1): 'new note'}
    assert len(updated) == 1 and updated.count == 2
    assert updated.descriptor()['count'] == 2


def test_schema_only_snapshots_are_truthy_structural_and_distinct():
    original = DiskEdits()
    renamed = change(original, 'rename', column=1, name='renamed').after
    assert renamed and renamed.structural and not original
    assert len(renamed) == len(original) == 0
    assert renamed != original and renamed.copy() == renamed
    restored = DiskEdits(renamed.store, renamed.versions, renamed.count,
                         schema=DocumentSchema.from_dict(renamed.descriptor()['schema']))
    assert restored == renamed and restored.schema.headers == ['id', 'renamed', 'note']
    assert change(original, 'rename', column=1, name='value').count == 0


def test_new_identity_and_revision_are_not_reused_after_undo_branch():
    original = DiskEdits()
    first = change(original, 'add', name='first').after
    branch = change(original, 'add', name='second').after
    assert first.schema.columns[-1].id != branch.schema.columns[-1].id
    assert first.schema.revision < branch.schema.revision
    assert original.schema is None and not original
    assert branch.schema.next_id == branch.schema.columns[-1].id + 1


def test_duplicate_freezes_effective_source_patches_without_materializing_items(monkeypatch):
    original = DiskEdits().updated([
        ((0, 1), 'changed'), ((1, 1), None), ((2, 1), ''),
        ((3, -1), None), ((NEW_ROW, 1), 'inserted'),
    ], cancel=Cancellation())
    monkeypatch.setattr(DiskEdits, 'items', lambda self: pytest.fail('materialized edits'))
    batch = change(original, 'duplicate', column=1, name='copy')
    after = batch.after
    assert after.schema.columns[-1].source_index == 1
    assert after.schema.columns[-1].id != 1
    assert [after[(row, 3)] for row in (0, 1, 2, NEW_ROW)] == ['changed', None, '', 'inserted']
    assert after[(3, -1)] is None
    after[(0, 1)] = 'later source edit'
    assert after[(0, 3)] == 'changed'
    assert original[(0, 1)] == 'changed'
    copied_again = after.schema_change('duplicate', column=3, name='second copy', cancel=Cancellation()).after
    assert copied_again.schema.columns[-1].source_index == 1
    assert copied_again[(0, 4)] == 'changed'


def test_delete_preserves_inserted_rows_whose_only_patch_was_removed():
    original = DiskEdits().updated([
        ((NEW_ROW, 0), 'only deleted cell'), ((NEW_ROW + 1, 0), 'deleted row'),
        ((NEW_ROW + 1, -1), None),
    ], cancel=Cancellation())
    after = change(original, 'delete', column=0).after
    assert after[(NEW_ROW, 0)] is None
    assert list(after.iter_rows(cancel=Cancellation())) == [
        (NEW_ROW, {0: None}), (NEW_ROW + 1, {-1: None}),
    ]
    assert original[(NEW_ROW, 0)] == 'only deleted cell'


def test_disk_bridge_maps_logical_positions_and_hides_inactive_ids():
    original = DiskEdits().updated([
        ((0, 0), 'removed'), ((0, 1), 'source'), ((1, 2), None), ((2, -1), None),
    ], cancel=Cancellation())
    after = change(original, 'duplicate', column=1, name='copy').after
    after = after.schema_change('delete', column=0, cancel=Cancellation()).after
    after[(0, 1)] = 'note override'
    with duckdb.connect() as connection:
        after.load(connection, Cancellation())
        rows = connection.execute('SELECT rid,col,val FROM cell_edits ORDER BY rid,col').fetchall()
    assert rows == [(0, 0, 'source'), (0, 1, 'note override'), (0, 2, 'source'),
                    (1, 1, None), (2, -1, None)]


@pytest.mark.parametrize('failure', ['cancel', 'io'])
def test_duplicate_failure_rolls_back_generation_and_never_mutates_schema(monkeypatch, failure):
    original = DiskEdits().updated((((row, 1), str(row)) for row in range(5000)),
                                   cancel=Cancellation())
    token = Cancellation()
    rows = original.store.rows

    def failing_rows(*args, **kwargs):
        for index, row in enumerate(rows(*args, **kwargs)):
            if index == 3000:
                if failure == 'io':
                    raise OSError('disk full')
                token.cancel()
            yield row

    monkeypatch.setattr(original.store, 'rows', failing_rows)
    with pytest.raises(CancelledError if failure == 'cancel' else OSError):
        original.schema_change('duplicate', headers=['id', 'value', 'note'], column=1,
                               name='copy', cancel=token)
    assert original.schema is None and original.count == len(original) == 5000
    assert original.store.db.execute('SELECT count(*) FROM versions').fetchone()[0] == 1
    assert original.store.db.execute('SELECT count(*) FROM patches').fetchone()[0] == 5000


def test_large_identity_gaps_do_not_allocate_a_range_per_identity():
    schema = DocumentSchema.initial(['a', 'b'])
    schema = replace(schema, next_id=2**30)
    edits = DiskEdits(schema=schema)
    assert not edits and len(edits) == 0


def test_existing_identity_cannot_be_rebound_to_a_different_default():
    original = change(DiskEdits(), 'add', name='constant', default='first').after
    columns = (*original.schema.columns[:-1], replace(original.schema.columns[-1], default='second'))
    corrupt = replace(original.schema, columns=columns)
    with pytest.raises(ValueError, match='source binding'):
        original.with_schema(corrupt)


@pytest.mark.parametrize('key,limit', [('column', 2**31 - 1), ('revision', 2**63 - 1)])
def test_exhausted_allocator_rejects_without_publishing_changes(key, limit):
    original = DiskEdits()
    original.store.allocate(key, limit - 1)
    with pytest.raises(ValueError, match='exhausted'):
        change(original, 'add', name='new')
    assert original.schema is None and not original
    assert original.store.db.execute('SELECT count(*) FROM patches').fetchone()[0] == 0


def test_cancel_after_reserving_id_keeps_snapshot_and_does_not_reuse_identity(monkeypatch):
    original = DiskEdits()
    token = Cancellation()
    allocate = original.store.allocate
    reserved = []

    def cancel_after_reservation(key, minimum):
        identity = allocate(key, minimum)
        if key == 'column':
            reserved.append(identity)
            token.cancel()
        return identity

    monkeypatch.setattr(original.store, 'allocate', cancel_after_reservation)
    with pytest.raises(CancelledError):
        original.schema_change('add', headers=['id', 'value', 'note'], name='aborted', cancel=token)
    assert original.schema is None and not original
    monkeypatch.setattr(original.store, 'allocate', allocate)
    result = change(original, 'add', name='accepted').after
    assert result.schema.columns[-1].id > reserved[0]


def test_unpublished_generation_cleanup_preserves_history_and_removes_cache():
    original = DiskEdits().updated([((0, 1), 'original'), ((NEW_ROW, 1), 'inserted')],
                                   cancel=Cancellation())
    history = original.copy()
    candidate = change(original, 'duplicate', column=1, name='copy').after
    new_versions = set(candidate.versions).difference(original.versions)
    assert new_versions
    with duckdb.connect() as connection:
        candidate.load(connection, Cancellation())
        assert connection.execute('SELECT count(*) FROM cell_edits').fetchone()[0] == 4
    cache_dirs = [original.store.path.parent / f'{version}.parquet' for version in new_versions]
    assert all(directory.is_dir() for directory in cache_dirs)
    candidate.discard_unpublished(original)
    candidate.discard_unpublished(original)
    assert original == history and original[(0, 1)] == 'original'
    assert original.store.db.execute('SELECT count(*) FROM versions').fetchone()[0] == 1
    assert original.store.db.execute('SELECT count(*) FROM patches').fetchone()[0] == 2
    assert not any(directory.exists() for directory in cache_dirs)
    accepted = change(original, 'duplicate', column=1, name='new copy').after
    assert accepted[(NEW_ROW, 3)] == 'inserted'
    assert accepted.schema.columns[-1].id > candidate.schema.columns[-1].id
    candidate.discard_unpublished(original)
    assert accepted[(NEW_ROW, 3)] == 'inserted'
    assert accepted.store.db.execute('SELECT count(*) FROM versions').fetchone()[0] == 2


def test_unpublished_cleanup_rejects_another_document():
    with pytest.raises(ValueError, match='another document'):
        DiskEdits().discard_unpublished(DiskEdits())


def test_cache_delete_failure_keeps_generation_reserved_until_cleanup_retry(monkeypatch):
    original = DiskEdits().updated([((0, 1), 'original')], cancel=Cancellation())
    candidate = change(original, 'duplicate', column=1, name='copy').after
    new_versions = set(candidate.versions).difference(original.versions)
    with duckdb.connect() as connection:
        candidate.load(connection, Cancellation())
    import csv_workbench.edits as edit_module

    remove = edit_module.shutil.rmtree
    cache_dirs = {original.store.path.parent / f'{version}.parquet' for version in new_versions}

    def fail_cache_removal(path, *args, **kwargs):
        if Path(path) in cache_dirs:
            raise OSError('cache deletion failed')
        return remove(path, *args, **kwargs)

    monkeypatch.setattr(edit_module.shutil, 'rmtree', fail_cache_removal)
    with pytest.raises(OSError, match='cache deletion failed'):
        candidate.discard_unpublished(original)
    assert candidate[(0, 3)] == 'original'
    assert original.store.db.execute('SELECT count(*) FROM versions').fetchone()[0] == 2
    retry = change(original, 'duplicate', column=1, name='retry').after
    assert not set(retry.versions).difference(original.versions).intersection(new_versions)
    monkeypatch.setattr(edit_module.shutil, 'rmtree', remove)
    candidate.discard_unpublished(original)
    assert retry[(0, 3)] == 'original' and original[(0, 1)] == 'original'
    assert original.store.db.execute('SELECT count(*) FROM versions').fetchone()[0] == 2

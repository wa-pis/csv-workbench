import gc
import json
import weakref
from concurrent.futures import CancelledError, ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import FrozenInstanceError
from pathlib import Path

import duckdb
import pytest

from csv_workbench import core, csv_lines, transforms
from csv_workbench.core import Cancellation, CsvFormat, Selection, file_revision
from csv_workbench.edits import MISSING, NEW_ROW, DiskEdits, EditStore
from csv_workbench.selection_range import VirtualRange, export_range
from csv_workbench.transforms import (
    MAX_LITERAL_BYTES,
    PreviewValue,
    TransformBatch,
    TransformPreview,
    TransformSpec,
    preview_transform,
)


def source(tmp_path, rows, headers=('id', 'bucket', 'note', 'hidden', 'other'), fmt=None):
    path = tmp_path / 'source.csv'
    core.write_csv_records(headers, rows, path, fmt or CsvFormat(), Cancellation())
    return path


def values(path, edits, selection=None):
    result = core.prepare_editable_result(path, selection or Selection(), edits, cancel=Cancellation())
    try:
        if hasattr(result, 'iter_rows'):
            with closing(result.iter_rows(cancel=Cancellation())) as rows:
                return [(identity, *cells) for _, identity, cells in rows]
        return result.page(0, limit=20_000)[1]
    finally:
        result.scratch.cleanup()


@pytest.mark.parametrize('operation,literal,before,after', [
    ('strip', '', '\u2003\t Ёж\r\n\u00a0', 'Ёж'),
    ('strip', '', '\u200bx\u200b', '\u200bx\u200b'),
    ('upper', '', 'Straße ﬃ ı i 𐐨 σς', 'STRASSE FFI I I 𐐀 ΣΣ'),
    ('lower', '', 'İ Σ 𐐀', 'i\u0307 σ 𐐨'),
    ('add-prefix', '$\\1.*', 'e\u0301', '$\\1.*e\u0301'),
    ('add-suffix', 'é', 'e\u0301', 'e\u0301é'),
    ('remove-prefix', 'ab', 'ababAB', 'abAB'),
    ('remove-suffix', 'ab', 'ABabab', 'ABab'),
    ('remove-prefix', 'ab', 'ABab', 'ABab'),
    ('remove-suffix', 'ab', 'abAB', 'abAB'),
    ('empty-to-null', '', '', None),
    ('empty-to-null', '', 'NULL', 'NULL'),
    ('null-to-empty', '', None, ''),
    ('null-to-empty', '', '', ''),
])
def test_explicit_unicode_literal_and_nullable_semantics(operation, literal, before, after):
    spec = TransformSpec(operation, literal)
    assert spec.transform(before) == after
    if operation != 'null-to-empty':
        assert spec.transform(None) is None
    with pytest.raises(FrozenInstanceError):
        spec.literal = 'changed'


@pytest.mark.parametrize('operation,literal', [
    ('unknown', ''), (None, ''), ('upper', None), ('upper', 'unused'),
    ('add-prefix', ''), ('add-suffix', ''), ('remove-prefix', ''), ('remove-suffix', ''),
    ('add-prefix', '\ud800'), ('add-prefix', 'x' * (MAX_LITERAL_BYTES + 1)),
    ('add-prefix', 'é' * (MAX_LITERAL_BYTES // 2 + 1)),
])
def test_invalid_specs_and_utf8_literal_budget(operation, literal):
    with pytest.raises(ValueError):
        TransformSpec(operation, literal)


def test_literal_budget_includes_exact_encoded_boundary_and_checks_length_before_encode():
    assert len(TransformSpec('add-prefix', 'é' * (MAX_LITERAL_BYTES // 2)).literal.encode()) == MAX_LITERAL_BYTES

    class HugeLiteral(str):
        def encode(self, *args, **kwargs):
            pytest.fail('oversized strings must be rejected before allocating encoded bytes')

    with pytest.raises(ValueError, match='65,536'):
        TransformSpec('add-prefix', HugeLiteral('x' * (MAX_LITERAL_BYTES + 1)))


@pytest.fixture(params=['narrow', 'wide'])
def view(tmp_path, monkeypatch, request):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 3 if request.param == 'wide' else 2048)
    rows = [(str(i), 'keep' if i % 2 == 0 else 'drop', f' note-{i} ', f'hidden-{i}', '')
            for i in range(1205)]
    path = source(tmp_path, rows)
    edits = DiskEdits().updated([
        ((0, -1), None), ((1204, 1), 'drop'), ((1203, 1), 'keep'),
        ((1203, 2), ' edited ß '), ((NEW_ROW, 0), '9000'),
        ((NEW_ROW, 1), 'keep'), ((NEW_ROW, 2), ' inserted '),
    ], cancel=Cancellation())
    selection = Selection(
        operator_filters=(('bucket', 'equals', 'text', 'keep', None),),
        sort_column='id', descending=True, sort_types=(('id', 'integer'),),
        visible_columns=('id', 'bucket', 'note'), column_order=('note', 'id', 'bucket'),
        pinned_columns=('id',),
    )
    identities = [NEW_ROW, 1203, *range(1202, 0, -2)]
    return path, selection, edits, identities


def test_complete_original_identities_edits_projection_and_atomic_disk_history(view):
    path, selection, edits, identities = view
    original, before = path.read_bytes(), edits.copy()
    plan = preview_transform(path, selection, edits, ('bucket', 'note'), TransformSpec('upper'))
    try:
        assert plan.scanned_rows == len(identities) and plan.scanned_cells == len(identities) * 2
        assert plan.cells == plan.scanned_cells and len(plan.preview) == 100
        assert plan.preview[0] == TransformPreview(1, PreviewValue('bucket', 6, False),
                                                PreviewValue('keep', 4, False), PreviewValue('KEEP', 4, False))
        actual = list(plan.iter_changes())
        expected = []
        for rid in identities:
            note = ' inserted ' if rid == NEW_ROW else (' edited ß ' if rid == 1203 else f' note-{rid} ')
            expected.extend([((rid, 1), 'KEEP'), ((rid, 2), note.upper())])
        assert actual == expected
        assert plan.before == before and edits == before
        batch = plan.prepare(edits)
        assert dict(batch.before.items()) == dict(before.items()) and len(batch) == len(expected)
        assert dict(batch.after.items()) == dict(before.items()) | dict(expected)
        assert dict(batch.before.copy().items()) == dict(before.items())
        assert batch.after.copy() == batch.after
        assert path.read_bytes() == original and edits == before
        assert not values(path, batch.after, selection)  # All original filter targets leave the view.
        assert len(values(path, batch.before, selection)) == len(identities)
    finally:
        scratch = Path(plan.scratch.name)
        plan.close()
        plan.close()
        assert not scratch.exists()


def test_inclusive_unloaded_range_and_filtered_save_export_preserve_complete_document(view, tmp_path):
    path, selection, edits, identities = view
    span = VirtualRange(201, 402, ('id', 'note'))
    plan = preview_transform(path, selection, edits, span.columns,
                             TransformSpec('add-prefix', 'Z'), span=span)
    try:
        expected_ids = identities[201:403]
        assert plan.scanned_rows == 202 and plan.cells == 404
        assert plan.preview[0].row == 202
        assert {rid for (rid, _), _ in plan.iter_changes()} == set(expected_ids)
        batch = plan.prepare(edits)
        exported = tmp_path / 'range.csv'
        assert export_range(path, exported, Selection(), batch.after,
                            VirtualRange(0, 1, ('note',))) == 2
        saved = tmp_path / 'saved.csv'
        core.save_csv(path, saved, batch.after, file_revision(path))
        all_saved = core.read_page(saved, 0, limit=2000)[1]
        assert len(all_saved) == 1205  # One deletion and one insertion, independent of filtering.
        for index, row in enumerate(all_saved):
            identity = index + 1 if index < 1204 else NEW_ROW
            if identity in expected_ids:
                assert row[0] == 'Z' + str(identity) and row[2] == f'Z note-{identity} '
            elif identity != NEW_ROW:
                assert row[0] == str(identity)
        assert all_saved[0][0] == '1'  # A filtered-out row survives the full Save unchanged.
        assert batch.before[(1203, 2)] == ' edited ß '
    finally:
        plan.close()


@pytest.mark.parametrize('operation,literal', [
    ('strip', ''), ('upper', ''), ('lower', ''), ('add-prefix', '^$\\1.'),
    ('add-suffix', '^$\\1.'), ('remove-prefix', 'ab'), ('remove-suffix', 'ab'),
    ('empty-to-null', ''), ('null-to-empty', ''),
])
@pytest.mark.parametrize('wide', [False, True])
def test_full_value_semantics_match_independent_oracle_on_every_read_path(tmp_path, monkeypatch, operation, literal, wide):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 3 if wide else 2048)
    cases = [None, '', 'NULL', '\u2003 Straße İ 𐐨 \t', 'abab', 'ABab', 'e\u0301', 'é',
             '\u200bno trim\u200b', 'a\r\nb\nc\rd', 'x' * 140_000 + 'ß']
    path = source(tmp_path, [(str(i), 'keep', value, 'hidden', '') for i, value in enumerate(cases)])

    def oracle(value):
        if operation == 'null-to-empty':
            return '' if value is None else value
        if value is None:
            return None
        if operation == 'empty-to-null':
            return None if value == '' else value
        if operation == 'strip':
            return value.strip()
        if operation == 'upper':
            return value.upper()
        if operation == 'lower':
            return value.lower()
        if operation == 'add-prefix':
            return literal + value
        if operation == 'add-suffix':
            return value + literal
        if operation == 'remove-prefix':
            return value[len(literal):] if value.startswith(literal) else value  # noqa: FURB188
        return value[:-len(literal)] if value.endswith(literal) else value  # noqa: FURB188

    edits = DiskEdits()
    plan = preview_transform(path, Selection(), edits, ('note',), TransformSpec(operation, literal))
    try:
        expected = [((i, 2), oracle(value)) for i, value in enumerate(cases) if oracle(value) != value]
        assert list(plan.iter_changes()) == expected and plan.cells == len(expected)
        batch = plan.prepare(edits)
        assert [row[3] for row in values(path, batch.after)] == list(map(oracle, cases))
    finally:
        plan.close()


def test_preview_bounds_full_counts_and_null_empty_distinctions(tmp_path):
    header, old = 'h' * 20_000, 'ß' * 20_000
    path = source(tmp_path, [(old,)] * 105, headers=(header,))
    plan = preview_transform(path, Selection(), {}, (header,), TransformSpec('upper'))
    try:
        assert plan.cells == 105 and len(plan.preview) == 100
        item = plan.preview[0]
        assert item.column == PreviewValue('h' * 1024, 20_000, True)
        assert item.before == PreviewValue('ß' * 1024, 20_000, True)
        assert item.after == PreviewValue('S' * 1024, 40_000, True)
        assert next(plan.iter_changes()) == ((0, 0), 'SS' * 20_000)
        with (Path(plan.scratch.name) / 'changes.jsonl').open() as disk:
            assert json.loads(next(disk)) == [0, 0, 'SS' * 20_000]
        assert PreviewValue.from_value(None) == PreviewValue(None, 0, False)
        assert PreviewValue.from_value('') == PreviewValue('', 0, False)
        assert PreviewValue.from_value('NULL') == PreviewValue('NULL', 4, False)
        with pytest.raises(FrozenInstanceError):
            item.row = 3
    finally:
        store = Path(plan.before.store.scratch.name)
        plan.close()
        assert not store.exists()


def test_noop_and_empty_full_view_keep_snapshot_and_emit_no_changes(tmp_path):
    path = source(tmp_path, [('1', 'keep', 'UPPER', '', '')])
    edits = DiskEdits()
    for selection, scanned in [(Selection(), 1), (Selection(filters=(('bucket', 'missing'),)), 0)]:
        plan = preview_transform(path, selection, edits, ('note',), TransformSpec('upper'))
        try:
            assert plan.cells == 0 and plan.preview == () and plan.scanned_rows == scanned
            assert list(plan.iter_changes()) == []
            batch = plan.prepare(edits)
            assert len(batch) == 0 and batch.before == batch.after == edits
        finally:
            plan.close()


@pytest.mark.parametrize('columns,span', [
    ((), None), (('note', 'note'), None), (('hidden',), None), (('unknown',), None),
    (('note',), VirtualRange(0, 0, ('id',))),
    (('note',), VirtualRange(0, 1, ('note',))),
])
def test_invalid_target_scope_is_rejected_without_changing_document(tmp_path, columns, span):
    path = source(tmp_path, [('1', 'keep', 'old', 'secret', '')])
    original = path.read_bytes()
    with pytest.raises(ValueError):
        preview_transform(path, Selection(visible_columns=('id', 'note')), {}, columns,
                          TransformSpec('upper'), span=span)
    assert path.read_bytes() == original


def track_resources(monkeypatch):
    from csv_workbench import edits as edits_module

    stores, scratches, results = [], [], []
    edit_store, temporary = edits_module.EditStore, transforms.TemporaryDirectory
    prepare = transforms.prepare_editable_result

    def store():
        item = edit_store()
        stores.append(Path(item.scratch.name))
        return item

    def scratch(*args, **kwargs):
        item = temporary(*args, **kwargs)
        scratches.append(Path(item.name))
        return item

    def prepared(*args, **kwargs):
        item = prepare(*args, **kwargs)
        results.append(item.path.parent)
        return item

    monkeypatch.setattr(edits_module, 'EditStore', store)
    monkeypatch.setattr(transforms, 'TemporaryDirectory', scratch)
    monkeypatch.setattr(transforms, 'prepare_editable_result', prepared)
    return stores, scratches, results


def test_owned_mapping_store_transfers_to_batch_and_caller_store_never_closes(tmp_path):
    path = source(tmp_path, [('1', 'keep', 'old', '', '')])
    plan = preview_transform(path, Selection(), {(0, 2): 'edited'}, ('note',), TransformSpec('upper'))
    store = Path(plan.before.store.scratch.name)
    batch = plan.prepare({(0, 2): 'edited'})
    clone = Path(batch.after.store.scratch.name)
    plan.close()
    assert not store.exists() and clone.exists() and batch.after[(0, 2)] == 'EDITED'
    assert batch.before[(0, 2)] == 'edited'
    batch.close()
    batch.close()
    assert not clone.exists()
    edits = DiskEdits()
    store = Path(edits.store.scratch.name)
    plan = preview_transform(path, Selection(), edits, ('note',), TransformSpec('upper'))
    plan.close()
    assert store.exists()
    edits[(0, 2)] = 'still usable'


@pytest.mark.parametrize('which', ['source', 'document', 'edits', 'mapping', 'provenance'])
def test_stale_plan_rejects_changes_without_publishing_and_cleans_owned_scratch(tmp_path, which):
    path = source(tmp_path, [('1', 'keep', 'old', '', '')])
    document = tmp_path / 'document.csv'
    document.write_bytes(path.read_bytes())
    edits = {(0, 2): 'edited'} if which == 'mapping' else DiskEdits()
    caller_edits = edits
    plan = preview_transform(path, Selection(), edits, ('note',), TransformSpec('upper'), document=document)
    store, scratch = Path(plan.before.store.scratch.name), Path(plan.scratch.name)
    if which in ('source', 'document'):
        target = path if which == 'source' else document
        target.write_bytes(target.read_bytes() + b'changed')
    elif which in ('edits', 'mapping'):
        edits[(0, 2)] = 'later'
    else:
        edits = DiskEdits()
    with pytest.raises(ValueError, match='changed'):
        plan.prepare(edits)
    assert not scratch.exists()
    assert store.exists() is (which != 'mapping')
    if which != 'mapping':
        assert caller_edits.store.path.exists()
    with pytest.raises(ValueError, match='closed'):
        list(plan.iter_changes())


def test_mapping_stale_check_streams_instead_of_mapping_equality(tmp_path, monkeypatch):
    path = source(tmp_path, [('1', 'keep', 'old', '', '')])
    edits = {(0, 2): 'edited'}
    plan = preview_transform(path, Selection(), edits, ('note',), TransformSpec('upper'))
    monkeypatch.setattr(DiskEdits, '__eq__', lambda *_: pytest.fail('materializing equality'))
    try:
        assert plan.prepare(edits).after[(0, 2)] == 'EDITED'
    finally:
        plan.close()


@pytest.mark.parametrize('phase', ['preview', 'snapshot', 'invalid-column'])
def test_failed_preview_cleans_resources_even_when_future_retains_traceback(tmp_path, monkeypatch, phase):
    path = source(tmp_path, [(str(i), 'keep', ' old ', '', '') for i in range(3000)])
    original = path.read_bytes()
    stores, scratches, results = track_resources(monkeypatch)
    token, observed = Cancellation(), []
    if phase == 'preview':
        selected = transforms._selected_rows

        def rows(*args, **kwargs):
            with closing(selected(*args, **kwargs)) as stream:
                for row in stream:
                    observed.append(row[0])
                    yield row
                    if len(observed) == 3:
                        token.cancel()

        monkeypatch.setattr(transforms, '_selected_rows', rows)
        edits = {}
    elif phase == 'snapshot':
        class CancelMapping(dict):
            def items(self):
                for item in super().items():
                    observed.append(item)
                    yield item
                    token.cancel()
        edits = CancelMapping({(0, 2): 'changed'})
    else:
        edits = {}
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(preview_transform, path, Selection(), edits,
                                 ('unknown',) if phase == 'invalid-column' else ('note',),
                                 TransformSpec('strip'), cancel=token)
        with pytest.raises(ValueError if phase == 'invalid-column' else CancelledError):
            future.result()
        assert future.exception() is not None  # Retain the exception and its frames.
        assert stores and all(not item.exists() for item in [*stores, *scratches, *results])
        assert path.read_bytes() == original
        if phase != 'invalid-column':
            assert observed


@pytest.mark.parametrize('mutate', ['edits', 'document'])
def test_original_inputs_are_frozen_outside_actual_parser_retry(tmp_path, monkeypatch, mutate):
    path = source(tmp_path, [('1', 'keep', 'old', '', '')])
    document = tmp_path / 'document.csv'
    document.write_bytes(path.read_bytes())
    edits = DiskEdits().updated([((0, 2), 'frozen')], cancel=Cancellation())
    attempt, canonical = core.prepare_narrow_editable_result, csv_lines.canonical_source
    snapshots, worked = [], []

    def first(*args, **kwargs):
        result = attempt(*args, **kwargs)
        snapshots.append(tuple(args[2].versions))
        if len(snapshots) == 1:
            result.scratch.cleanup()
            raise duckdb.InvalidInputException('CSV parser needs canonical input')
        return result

    def normalize(state, key):
        canonical(state, key)
        worked.append(True)
        if mutate == 'edits':
            edits[(0, 2)] = 'later'
        else:
            document.write_bytes(document.read_bytes() + b'changed')
        return True

    monkeypatch.setattr(core, 'prepare_narrow_editable_result', first)
    monkeypatch.setattr(csv_lines, 'canonical_source', normalize)
    if mutate == 'document':
        stores, scratches, results = track_resources(monkeypatch)
        with pytest.raises(ValueError, match='source CSV changed'):
            preview_transform(path, Selection(), {}, ('note',), TransformSpec('upper'), document=document)
        assert stores and all(not item.exists() for item in [*stores, *scratches, *results])
    else:
        plan = preview_transform(path, Selection(), edits, ('note',), TransformSpec('upper'), document=document)
        try:
            assert list(plan.iter_changes()) == [((0, 2), 'FROZEN')]
            assert plan.before[(0, 2)] == 'frozen' and edits[(0, 2)] == 'later'
            with pytest.raises(ValueError, match='edit snapshot changed'):
                plan.prepare(edits)
        finally:
            plan.close()
    assert worked == [True] and len(snapshots) == 2 and snapshots[0] == snapshots[1]


@pytest.mark.parametrize('mapping', [False, True])
def test_failed_result_cleanup_does_not_transfer_plan_or_keep_owned_mapping_store(tmp_path, monkeypatch, mapping):
    path = source(tmp_path, [('1', 'keep', 'old', '', '')])
    edits = {} if mapping else DiskEdits()
    caller = None if mapping else Path(edits.store.scratch.name)
    stores, scratches, results = track_resources(monkeypatch)
    prepare = transforms.prepare_editable_result
    calls = []

    def prepared(*args, **kwargs):
        result = prepare(*args, **kwargs)
        cleanup = result.scratch.cleanup

        def failed_cleanup():
            cleanup()
            calls.append(True)
            if len(calls) == 1:
                raise OSError('forced prepared-result cleanup failure')
        result.scratch.cleanup = failed_cleanup
        return result

    monkeypatch.setattr(transforms, 'prepare_editable_result', prepared)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(preview_transform, path, Selection(), edits, ('note',), TransformSpec('upper'))
        with pytest.raises(OSError, match='cleanup failure'):
            future.result()
        assert future.exception() is not None and calls
        assert bool(stores) is mapping and scratches and results
        assert all(not item.exists() for item in [*stores, *scratches, *results])
        if caller is not None:
            assert caller.exists()


@pytest.mark.parametrize('failure', ['cancel', 'database'])
def test_actual_application_write_rolls_back_and_does_not_close_caller_store(tmp_path, monkeypatch, failure):
    path = source(tmp_path, [(str(i), 'keep', 'old', '', '') for i in range(3000)])
    edits, token = DiskEdits(), Cancellation()
    plan = preview_transform(path, Selection(), edits, ('note',), TransformSpec('upper'))
    scratch, connection, writes = Path(plan.scratch.name), EditStore.connection, []
    stores = []

    @contextmanager
    def observed(store, cancel=None):
        with connection(store, cancel) as db:
            if cancel is token:
                stores.append(Path(store.scratch.name))
                def written():
                    writes.append(True)
                    if failure == 'database':
                        raise RuntimeError('actual write failed')
                    token.cancel()
                    return 0
                db.create_function('transform_written', 0, written)
                db.execute('CREATE TEMP TRIGGER transform_write AFTER INSERT ON patches '
                           'BEGIN SELECT transform_written(); END')
            yield db

    monkeypatch.setattr(EditStore, 'connection', observed)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(plan.prepare, edits, cancel=token)
        with pytest.raises(CancelledError if failure == 'cancel' else OSError):
            future.result()
        assert future.exception() is not None and writes and not scratch.exists() and not edits
        assert stores and all(not store.exists() for store in stores)
        with connection(edits.store) as db:
            assert db.execute('SELECT count(*) FROM patches').fetchone()[0] == 0
    fresh = preview_transform(path, Selection(), edits, ('note',), TransformSpec('upper'))
    try:
        assert fresh.prepare(edits).after[(2999, 2)] == 'OLD'
    finally:
        fresh.close()


def test_successful_and_noop_plans_are_single_use(tmp_path):
    path = source(tmp_path, [('1', 'keep', 'old', '', '')])
    for operation in ('upper', 'strip'):
        plan = preview_transform(path, Selection(), {}, ('note',), TransformSpec(operation))
        try:
            batch = plan.prepare({})
            assert batch.after.get((0, 2)) == ('OLD' if operation == 'upper' else None)
            with pytest.raises(ValueError, match='already prepared'):
                plan.prepare({})
            batch.close()
        finally:
            plan.close()


def test_shared_genuine_allocation_fallback_retains_exact_transform_semantics(tmp_path, monkeypatch):
    from csv_workbench import wide

    path = source(tmp_path, [('1', 'keep', 'ß', '', ''), ('2', 'drop', 'İ', '', '')])
    edits = DiskEdits().updated([((1, 1), 'keep')], cancel=Cancellation())
    observed, prepare = [], wide.prepare_wide_result

    def oom(*_args, **_kwargs):
        raise duckdb.OutOfMemoryException('forced actual extraction allocation failure')

    def streamed(*args, **kwargs):
        observed.append(True)
        return prepare(*args, **kwargs)

    monkeypatch.setattr(core, 'prepare_narrow_editable_result', oom)
    monkeypatch.setattr(wide, 'prepare_wide_result', streamed)
    plan = preview_transform(path, Selection(filters=(('bucket', 'keep'),)), edits,
                             ('note',), TransformSpec('upper'))
    try:
        assert observed == [True] and list(plan.iter_changes()) == [((0, 2), 'SS')]
        assert plan.scanned_rows == 2 and plan.cells == 1
    finally:
        plan.close()


def test_nonallocation_errors_do_not_start_a_different_processing_route(tmp_path, monkeypatch):
    from csv_workbench import wide

    path = source(tmp_path, [('1', 'keep', 'old', '', '')])
    stores, scratches, results = track_resources(monkeypatch)

    def invalid(*_args, **_kwargs):
        raise ValueError('unrelated extraction error')

    monkeypatch.setattr(core, 'prepare_narrow_editable_result', invalid)
    monkeypatch.setattr(wide, 'prepare_wide_result', lambda *_a, **_k: pytest.fail('unexpected fallback'))
    with pytest.raises(ValueError, match='unrelated'):
        preview_transform(path, Selection(), {}, ('note',), TransformSpec('upper'))
    assert stores and all(not item.exists() for item in [*stores, *scratches, *results])


def test_complete_history_clone_preserves_all_versions_values_and_remapping(tmp_path):
    path = source(tmp_path, [('1', 'keep', 'old', 'secret', ''), ('2', 'drop', 'skip', '', None)])
    saved = DiskEdits()
    first = saved.updated([
        ((0, 2), 'edited'), ((0, 3), 'nul\x00unicode Ёж'), ((0, 4), ''), ((1, 3), None),
        ((1, -1), None), ((NEW_ROW, 0), '3'), ((NEW_ROW, 1), 'keep'),
        ((NEW_ROW, 2), 'added'), ((NEW_ROW, 3), 'NULL'),
    ], cancel=Cancellation())
    second = first.updated([((0, 1), 'reverted')], cancel=Cancellation())
    edits = second.updated([((0, 1), MISSING)], cancel=Cancellation())
    branch = first.updated([((0, 4), 'redo branch absent from current')], cancel=Cancellation())
    original = dict(edits.items())
    with edits.store.connection() as db:
        generations = db.execute('SELECT * FROM versions ORDER BY id').fetchall()
        patches = db.execute('SELECT * FROM patches ORDER BY version,rid,col').fetchall()
    plan = preview_transform(path, Selection(filters=(('bucket', 'keep'),)), edits,
                             ('note',), TransformSpec('upper'))
    batch = plan.prepare(edits)
    try:
        assert isinstance(batch, TransformBatch) and batch.matches_before(edits)
        assert batch.before.store is batch.after.store and batch.before.store is not edits.store
        assert batch.before.versions == edits.versions
        assert dict(batch.before.items()) == original
        assert dict(batch.after.items()) == original | {(0, 2): 'EDITED', (NEW_ROW, 2): 'ADDED'}
        assert (0, 1) not in batch.after
        with batch.after.store.connection() as db:
            assert db.execute('SELECT * FROM versions WHERE id<=? ORDER BY id', (generations[-1][0],)).fetchall() == generations
            assert db.execute('SELECT * FROM patches WHERE version<=? ORDER BY version,rid,col', (generations[-1][0],)).fetchall() == patches
        for snapshot in (saved, first, second, edits, branch, batch.after):
            remapped = batch.remap(snapshot)
            assert remapped.store is batch.after.store and remapped.versions == snapshot.versions
            assert dict(remapped.items()) == dict(snapshot.items())
        assert batch.remap(branch)[(0, 4)] == 'redo branch absent from current'
        with pytest.raises(ValueError, match='another document'):
            batch.remap(DiskEdits())
        with edits.store.connection() as db:
            assert db.execute('SELECT * FROM versions ORDER BY id').fetchall() == generations
            assert db.execute('SELECT * FROM patches ORDER BY version,rid,col').fetchall() == patches
        after_path, caller_path = Path(batch.after.store.scratch.name), Path(edits.store.scratch.name)
        plan.close()
        assert after_path.exists() and caller_path.exists()
        batch.close()
        batch.close()
        assert not after_path.exists() and caller_path.exists()
        assert dict(edits.items()) == original
    finally:
        plan.close()
        batch.close()


def test_accept_releases_origin_and_keeps_published_history_open(tmp_path):
    path = source(tmp_path, [('1', 'keep', 'old', '', '')])
    edits = DiskEdits()
    plan = preview_transform(path, Selection(), edits, ('note',), TransformSpec('upper'))
    batch = plan.prepare(edits)
    clone = batch.after.store
    plan.close()
    batch.accept()
    batch.close()
    assert batch._origin_store is None and batch._origin_versions is None
    assert clone.path.exists() and batch.after[(0, 2)] == 'OLD'
    assert batch.before.store is batch.after.store
    clone._finalizer()


@pytest.mark.parametrize('phase', ['backup', 'updated'])
@pytest.mark.parametrize('mutation', ['source', 'cancel', 'edits'])
def test_failure_after_worker_disk_work_cleans_clone_and_preserves_caller_generations(tmp_path, monkeypatch, phase, mutation):
    path = source(tmp_path, [('1', 'keep', 'old', '', '')])
    edits = DiskEdits().updated([((0, 3), 'saved')], cancel=Cancellation())
    token = Cancellation()
    plan = preview_transform(path, Selection(), edits, ('note',), TransformSpec('upper'))
    backup, updated, owned = EditStore.backup, DiskEdits.updated, []

    def mutate():
        if mutation == 'source':
            path.write_bytes(path.read_bytes() + b'changed')
        elif mutation == 'cancel':
            token.cancel()
        else:
            edits[(0, 3)] = 'later'

    def copied(store, destination, check=lambda: None):
        backup(store, destination, check)
        owned.append(Path(destination).parent)
        if phase == 'backup':
            mutate()
        check()

    def complete(snapshot, changes, *, cancel):
        result = updated(snapshot, changes, cancel=cancel)
        if phase == 'updated':
            mutate()
        return result

    monkeypatch.setattr(EditStore, 'backup', copied)
    monkeypatch.setattr(DiskEdits, 'updated', complete)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(plan.prepare, edits, cancel=token)
        with pytest.raises(CancelledError if mutation == 'cancel' else ValueError):
            future.result()
        assert future.exception() is not None and owned and all(not item.exists() for item in owned)
        with edits.store.connection() as db:
            assert db.execute('SELECT count(*) FROM versions').fetchone()[0] == (2 if mutation == 'edits' else 1)
            assert db.execute('SELECT count(*) FROM patches').fetchone()[0] == (2 if mutation == 'edits' else 1)
        assert (0, 2) not in edits


def test_noop_prepare_allocates_no_additional_store(tmp_path, monkeypatch):
    from csv_workbench import edits as edits_module

    path = source(tmp_path, [('1', 'keep', 'UPPER', '', '')])
    edits = DiskEdits()
    plan = preview_transform(path, Selection(), edits, ('note',), TransformSpec('upper'))
    monkeypatch.setattr(edits_module, 'EditStore', lambda *_: pytest.fail('no-op allocated a store'))
    try:
        batch = plan.prepare(edits)
        assert len(batch) == 0 and batch.after == edits and batch._owned_store is None
        batch.close()
        assert edits.store.path.exists()
    finally:
        plan.close()


def test_cancel_inside_actual_multi_page_backup_cleans_clone_with_retained_future(tmp_path, monkeypatch):
    path = source(tmp_path, [('1', 'keep', 'old', '', '')])
    edits = DiskEdits()
    branch = edits.updated((((i, 3), 'historical ' + 'x' * 300) for i in range(15_000)),
                           cancel=Cancellation())
    plan = preview_transform(path, Selection(), edits, ('note',), TransformSpec('upper'))
    token, progress, copies = Cancellation(), [], []
    backup = EditStore.backup

    def copied(store, destination, check=lambda: None):
        copies.append(Path(destination).parent)

        def observed():
            progress.append(True)
            if len(progress) == 2:
                token.cancel()
            check()
        return backup(store, destination, observed)

    monkeypatch.setattr(EditStore, 'backup', copied)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(plan.prepare, edits, cancel=token)
        with pytest.raises(CancelledError):
            future.result()
        assert future.exception() is not None and len(progress) == 2
        assert copies and all(not item.exists() for item in copies)
        assert branch[(14_999, 3)] == 'historical ' + 'x' * 300 and not edits


def test_closed_plan_and_accepted_batch_release_old_database_references(tmp_path):
    path = source(tmp_path, [('1', 'keep', 'old', '', '')])
    edits = DiskEdits()
    origin, origin_path = weakref.ref(edits.store), Path(edits.store.scratch.name)
    plan = preview_transform(path, Selection(), edits, ('note',), TransformSpec('upper'))
    batch = plan.prepare(edits)
    plan.close()
    batch.accept()
    assert plan.before is None
    del edits
    gc.collect()
    assert origin() is None and not origin_path.exists()
    assert batch.after[(0, 2)] == 'OLD'
    batch.after.store._finalizer()


@pytest.mark.parametrize('wide', [False, True])
@pytest.mark.parametrize('match_any', [False, True])
def test_combined_operator_legacy_and_value_filters_freeze_edited_nullable_unicode_targets(tmp_path, monkeypatch, wide, match_any):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 3 if wide else 2048)
    path = source(tmp_path, [
        ('0', 'KEEP', 'ёж', None, 'secret-0'),
        ('1', 'keep', 'plain', '', 'secret-1'),
        ('2', 'drop', 'ёж', None, 'secret-2'),
        ('3', 'keep', 'ЁЖ', 'NULL', 'secret-3'),
        ('4', 'drop', None, '', 'secret-4'),
        ('5', 'keep', 'ёж', '', 'secret-5'),
        ('6', 'keep', 'ёж', None, 'secret-6'),
        ('7', 'drop', 'plain', '', 'secret-7'),
        ('8', 'keep', '', None, 'secret-8'),
        ('9', 'keep', 'ёж', '', 'secret-9'),
    ], headers=('id', 'bucket', 'note', 'status', 'hidden'))
    edits = DiskEdits().updated([
        ((4, 1), 'keep'), ((4, 2), 'ёж редакция'), ((5, 2), None), ((6, 1), 'drop'),
        ((9, -1), None), ((NEW_ROW, 0), '1000'), ((NEW_ROW, 1), 'keep'),
        ((NEW_ROW, 2), 'ёж вставка'), ((NEW_ROW, 3), ''),
    ], cancel=Cancellation())
    original, snapshot = path.read_bytes(), dict(edits.items())
    selection = Selection(
        filters=(('note', 'ЁЖ'),),
        operator_filters=(('bucket', 'starts_with', 'text', 'KE', None),),
        match_any=match_any, value_filters=(('status', (None, '')),),
        sort_column='id', descending=True, sort_types=(('id', 'integer'),),
        visible_columns=('id', 'bucket', 'note'), column_order=('note', 'id', 'bucket'),
    )
    expected_ids = ([NEW_ROW, 8, 6, 5, 4, 2, 1, 0] if match_any else [NEW_ROW, 4, 0])
    changes_by_id = {
        NEW_ROW: [((NEW_ROW, 1), 'KEEP'), ((NEW_ROW, 2), 'ЁЖ ВСТАВКА')],
        8: [((8, 1), 'KEEP')],
        6: [((6, 1), 'DROP'), ((6, 2), 'ЁЖ')],
        5: [((5, 1), 'KEEP')],
        4: [((4, 1), 'KEEP'), ((4, 2), 'ЁЖ РЕДАКЦИЯ')],
        2: [((2, 1), 'DROP'), ((2, 2), 'ЁЖ')],
        1: [((1, 1), 'KEEP'), ((1, 2), 'PLAIN')],
        0: [((0, 2), 'ЁЖ')],
    }
    expected = [change for identity in expected_ids for change in changes_by_id[identity]]
    plan = preview_transform(path, selection, edits, ('bucket', 'note'), TransformSpec('upper'))
    batch = None
    try:
        assert plan.scanned_rows == len(expected_ids) and plan.scanned_cells == len(expected_ids) * 2
        assert list(plan.iter_changes()) == expected and plan.cells == len(expected)
        assert list(dict.fromkeys(identity for (identity, _), _ in plan.iter_changes())) == expected_ids
        batch = plan.prepare(edits)
        assert dict(batch.after.items()) == snapshot | dict(expected)
        actual = {row[0]: row[1:] for row in values(path, batch.after)}
        assert actual[3] == ('3', 'keep', 'ЁЖ', 'NULL', 'secret-3')
        assert actual[5][2] is None and actual[8][2] == ''
        assert dict(edits.items()) == snapshot and path.read_bytes() == original
    finally:
        plan.close()
        if batch is not None:
            batch.close()


@pytest.mark.parametrize('wide', [False, True])
def test_headerless_non_utf8_custom_format_nullable_transforms_and_whole_save(tmp_path, monkeypatch, wide):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 2 if wide else 2048)
    fmt = CsvFormat('|', header=False, encoding='cp1251', quote='^')
    path = tmp_path / 'custom.csv'
    original = ('^0^||^Привет|^^ёж\nстрока^\r\n^1^|^^|^NULL^\r\n'
                '^2^|^ NULL ^|^^\r\n^3^|^Привет^^|ёж^|\r\n').encode('cp1251')
    path.write_bytes(original)
    assert core.read_columns(path, fmt=fmt) == ['column0', 'column1', 'column2']
    assert core.read_page(path, 0, fmt=fmt)[1] == [
        ('0', None, 'Привет|^ёж\nстрока'), ('1', '', 'NULL'),
        ('2', ' NULL ', ''), ('3', 'Привет^|ёж', None),
    ]
    edits = DiskEdits()
    first = preview_transform(path, Selection(), edits, ('column1',),
                              TransformSpec('empty-to-null'), fmt=fmt)
    first_batch = second = second_batch = None
    try:
        assert first.scanned_rows == 4 and list(first.iter_changes()) == [((1, 1), None)]
        assert first.preview[0].before == PreviewValue('', 0, False)
        assert first.preview[0].after == PreviewValue(None, 0, False)
        first_batch = first.prepare(edits)
        first.close()
        second = preview_transform(path, Selection(), first_batch.after, ('column2',),
                                   TransformSpec('null-to-empty'), fmt=fmt)
        assert second.scanned_rows == 4 and list(second.iter_changes()) == [((3, 2), '')]
        second_batch = second.prepare(first_batch.after)
        saved = tmp_path / 'saved-custom.csv'
        core.save_csv(path, saved, second_batch.after, file_revision(path), fmt=fmt)
        expected = ('^0^||^Привет|^^ёж\nстрока^\r\n^1^||^NULL^\r\n'
                    '^2^|^ NULL ^|^^\r\n^3^|^Привет^^|ёж^|^^\r\n').encode('cp1251')
        assert saved.read_bytes() == expected
        assert core.read_page(saved, 0, fmt=fmt)[1] == [
            ('0', None, 'Привет|^ёж\nстрока'), ('1', None, 'NULL'),
            ('2', ' NULL ', ''), ('3', 'Привет^|ёж', ''),
        ]
        assert path.read_bytes() == original and not edits
    finally:
        first.close()
        if second is not None:
            second.close()
        if second_batch is not None:
            second_batch.close()
        if first_batch is not None:
            first_batch.close()

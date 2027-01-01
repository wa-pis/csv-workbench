"""Whole-document materialization, exact decimal recipes and disk ownership."""

from concurrent.futures import CancelledError, ThreadPoolExecutor
from contextlib import closing
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from csv_workbench import core, derive
from csv_workbench import edits as edits_module
from csv_workbench.core import Cancellation, CsvFormat, Selection, file_revision
from csv_workbench.derive import MAX_OUTPUT_BYTES, DeriveRecipe, prepare_derivation
from csv_workbench.edits import MISSING, NEW_ROW, DiskBatch, DiskEdits, EditStore
from csv_workbench.recovery import RecoveryJournal, checkpoint_data, read_checkpoint
from csv_workbench.schema import DocumentSchema
from csv_workbench.wide import effective_rows

DEFAULT_FORMAT = CsvFormat()


def source(tmp_path, rows, headers=('id', 'value', 'note'), *, fmt=DEFAULT_FORMAT):
    path = tmp_path / 'source.csv'
    core.write_csv_records(headers, rows, path, fmt, Cancellation())
    return path


def records(path, edits, *, fmt=DEFAULT_FORMAT):
    cancel = Cancellation()
    physical = core.read_columns(path, fmt=fmt)
    with core.utf8_source(path, cancel, fmt) as decoded, closing(
        effective_rows(decoded, physical, edits, cancel=cancel, fmt=fmt)
    ) as rows:
        return [(rid, *values) for rid, values in rows]


def recipe(expression='col("value") * 0.125 + 7', name='result', *, scale=6):
    return DeriveRecipe('calculate', (), (name,), expression=expression, scale=scale)


@pytest.mark.parametrize('bad', [
    {'operation': 'eval'}, {'columns': None}, {'columns': ('value', 'value')},
    {'names': ()}, {'names': ('a', 'A')}, {'names': ('bad\nname',)},
    {'names': ('\ud800',)}, {'names': (' ',)}, {'scale': True}, {'scale': 13},
    {'separator': ':'}, {'expression': '__import__("os")'},
    {'expression': 'col("value").real'}, {'expression': 'col("value")[0]'},
    {'expression': 'abs(col("value"))'}, {'expression': '2 ** 1000'},
    {'expression': '1 if True else 2'}, {'expression': 'True'},
    {'expression': '0x10'}, {'expression': '1_000'}, {'expression': '"text"'},
    {'expression': 'col(name="value")'}, {'expression': 'col("")'},
    {'expression': '1e1000000'}, {'expression': '9' * 1025},
    {'expression': 'col("value")+' * 150 + '1'},
    {'expression': '-' * 30 + '1'}, {'expression': '1' * 4097},
    {'columns': ('id',)}, {'columns': tuple(str(i) for i in range(17))},
])
def test_recipe_rejects_unsupported_or_unbounded_expressions(bad):
    values = {'operation': 'calculate', 'columns': (), 'names': ('result',),
              'expression': 'col("value")+1'}
    with pytest.raises(ValueError):
        DeriveRecipe(**(values | bad))


def test_literal_budgets_are_utf8_and_frozen():
    value = DeriveRecipe('split', ['note'], ['left', 'right'], separator='Ω')
    assert value.columns == ('note',) and value.names == ('left', 'right')
    with pytest.raises(FrozenInstanceError):
        value.separator = '-'
    for separator in ('', 'é' * 32_769, '\ud800'):
        with pytest.raises(ValueError):
            DeriveRecipe('split', ('note',), ('left',), separator=separator)
    with pytest.raises(ValueError):
        DeriveRecipe('combine', ('note',), ('joined',))


def test_split_preserves_literal_unicode_remainder_null_and_empty(tmp_path):
    rows = [('0', '0', 'aΩbΩc'), ('1', '1', 'aΩ'), ('2', '2', ''),
            ('3', '3', None), ('4', '4', 'a.*b')]
    path = source(tmp_path, rows)
    before = DiskEdits()
    plan = prepare_derivation(path, before,
                              DeriveRecipe('split', ('note',), ('left', 'rest'), separator='Ω'))
    batch = plan.prepare(before)
    try:
        assert plan.scanned_rows == 5 and plan.cells == 10 and plan.errors == 0 and plan.nulls == 4
        assert [row[-2:] for row in records(path, batch.after)] == [
            ('a', 'bΩc'), ('a', ''), ('', None), (None, None), ('a.*b', None),
        ]
        assert batch.after.schema.columns[-2].source_index is None
        assert batch.after.schema.columns[-1].default is None
        assert batch.before.schema is None and not batch.before
        assert before.schema is None and not before
    finally:
        batch.close()
        plan.close()


def test_combine_order_null_empty_literal_separators_and_materialized_values(tmp_path):
    path = source(tmp_path, [('0', '1', 'Ω'), ('1', '', ''), ('2', None, 'n')])
    before = DiskEdits()
    plan = prepare_derivation(path, before,
                              DeriveRecipe('combine', ('note', 'value'), ('joined',), separator='.*'))
    batch = plan.prepare(before)
    try:
        assert [row[-1] for row in records(path, batch.after)] == ['Ω.*1', '.*', None]
        assert plan.nulls == 1
        later = batch.after.updated([((0, 1), 'later')], cancel=Cancellation())
        assert records(path, later)[0][-1] == 'Ω.*1'  # A snapshot, never a live formula.
    finally:
        batch.close()
        plan.close()


@pytest.mark.parametrize('expression,scale,expected', [
    ('0.1+0.2', 6, '0.3'), ('9007199254740993+1', 6, '9007199254740994'),
    ('-(+col("value")) * 0.125 + (7-1)', 6, '5.625'),
    ('1/8', 2, '0.12'), ('3/8', 2, '0.38'), ('-1/8', 2, '-0.12'),
    ('-3/8', 2, '-0.38'), ('2/3', 6, '0.666667'), ('1/2', 0, '0'),
    ('3/2', 0, '2'), ('2.000*3.00', 6, '6'), ('-0.00', 6, '0'),
    ('1e-3+0.009', 6, '0.01'),
])
def test_decimal_calculation_is_exact_with_explicit_half_even_division(tmp_path, expression, scale, expected):
    path = source(tmp_path, [('0', '3', 'n')])
    before = DiskEdits()
    plan = prepare_derivation(path, before, recipe(expression, scale=scale))
    try:
        assert plan.errors == 0 and plan.batch.after[(0, 3)] == expected
        assert plan.preview[0].outputs[0].text == expected
    finally:
        plan.close()


def test_numeric_errors_count_every_row_and_late_error_is_in_bounded_preview(tmp_path):
    rows = [(str(i), '1', 'n') for i in range(110)]
    rows += [('110', '', 'n'), ('111', 'NaN', 'n'), ('112', '1e1025', 'n'),
             ('113', '1' * 1025, 'n'), ('114', '1e1024', 'n'), ('115', None, 'n')]
    path = source(tmp_path, rows)
    before = DiskEdits()
    plan = prepare_derivation(path, before, recipe('col("value") * 10'))
    assert plan.scanned_rows == 116 and plan.errors == 5 and plan.nulls == 1
    assert len(plan.preview) == 100 and plan.preview[-1].row == 111 and plan.preview[-1].error
    assert plan.batch is None and not before
    with pytest.raises(ValueError, match='5 invalid rows'):
        plan.prepare(before)
    plan.close()


@pytest.mark.parametrize('expression', ['1/0', '1e1024*10', '1e-1024*0.1', '1e1024+1'])
def test_arithmetic_limits_are_row_errors_blocking_apply(tmp_path, expression):
    path = source(tmp_path, [('0', '2', 'n'), ('1', '3', 'n')])
    plan = prepare_derivation(path, DiskEdits(), recipe(expression))
    try:
        assert plan.errors == 2 and plan.batch is None
        assert all(row.error and row.outputs[0].text is None for row in plan.preview)
    finally:
        plan.close()


def test_null_propagation_is_distinct_from_empty_and_precedes_invalid_coercion(tmp_path):
    path = source(tmp_path, [('0', None, 'invalid'), ('1', '', '1'), ('2', '1', None)])
    plan = prepare_derivation(path, DiskEdits(), recipe('col("value")+col("note")'))
    try:
        assert plan.nulls == 2 and plan.errors == 1
        assert plan.preview[0].error is None and plan.preview[0].outputs[0].text is None
        assert plan.preview[1].error and plan.preview[1].inputs[0].text == ''
    finally:
        plan.close()


@pytest.mark.parametrize('operation', ['split', 'combine'])
def test_generated_output_size_is_a_complete_preview_error(tmp_path, operation):
    huge = 'é' * (MAX_OUTPUT_BYTES // 2 + 1)
    path = source(tmp_path, [('0', huge, ''), ('1', 'small', '')])
    spec = (DeriveRecipe('split', ('value',), ('derived',), separator=':') if operation == 'split' else
            DeriveRecipe('combine', ('value', 'note'), ('derived',), separator=''))
    plan = prepare_derivation(path, DiskEdits(), spec)
    try:
        assert plan.scanned_rows == 2 and plan.errors == 1 and plan.batch is None
        assert plan.preview[0].inputs[0].length == len(huge)
        assert len(plan.preview[0].inputs[0].text) == 1024 and plan.preview[0].inputs[0].truncated
        assert plan.preview[0].error
    finally:
        plan.close()


@pytest.mark.parametrize('token', ['a', 'é'])
def test_split_accepts_each_exact_utf8_cell_budget_plus_removed_literal_separator(tmp_path, token):
    value = token * (MAX_OUTPUT_BYTES // len(token.encode('utf-8')))
    path = source(tmp_path, [('0', '1', 'baseline')])
    edits = DiskEdits().updated([((0, 2), value + 'Ω|Ω' + value)], cancel=Cancellation())
    plan = prepare_derivation(path, edits,
                              DeriveRecipe('split', ('note',), ('left', 'right'), separator='Ω|Ω'))
    try:
        assert plan.errors == 0 and plan.cells == 2
        assert plan.batch.after[(0, 3)] == plan.batch.after[(0, 4)] == value
    finally:
        plan.close()


@pytest.mark.parametrize('token', ['a', 'é'])
def test_split_save_reopens_complete_record_above_duckdb_default_line_limit(tmp_path, token):
    part = token * (600_000 // len(token.encode('utf-8')))
    original = part + '|' + part
    path = source(tmp_path, [('0', '1', original)])
    before = DiskEdits()
    plan = prepare_derivation(path, before,
                              DeriveRecipe('split', ('note',), ('left', 'right'), separator='|'))
    try:
        assert plan.errors == 0
        saved = tmp_path / 'saved.csv'
        core.save_csv(path, saved, plan.batch.after, file_revision(path))
        assert saved.stat().st_size > 2_000_000
        assert core.read_page(saved, 0) == (
            ['id', 'value', 'note', 'left', 'right'], [('0', '1', original, part, part)], False,
        )
        assert core.read_columns(saved) == ['id', 'value', 'note', 'left', 'right']
    finally:
        plan.close()


@pytest.mark.parametrize('wide', [False, True])
def test_whole_document_edits_deleted_inserted_unloaded_save_export_history_and_recovery(tmp_path, monkeypatch, wide):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 1 if wide else 2048)
    path = source(tmp_path, [(str(i), str(i), 'a-b-c') for i in range(1205)])
    original = path.read_bytes()
    edits = DiskEdits().updated([((0, -1), None), ((1204, 1), '8000'),
                                 ((NEW_ROW, 0), '9000'), ((NEW_ROW, 1), '16')], cancel=Cancellation())
    prior = DiskBatch(DiskEdits(edits.store), edits, 4)
    plan = prepare_derivation(path, edits, recipe())
    batch = plan.prepare(edits)
    candidate_root = Path(batch.after.store.scratch.name)
    try:
        assert plan.scanned_rows == 1205 and plan.cells == 1205 and len(plan.preview) == 100
        assert records(path, batch.after)[-2:] == [
            (1204, '1204', '8000', 'a-b-c', '1007'), (NEW_ROW, '9000', '16', None, '9'),
        ]
        # A filter/projection never changes the derivation or full Save scope.
        selection = Selection(operator_filters=(('id', 'gt', 'number', '1200', None),),
                              sort_column='id', descending=True, sort_types=(('id', 'integer'),),
                              visible_columns=('result',))
        exported = tmp_path / 'view.csv'
        assert core.export_edited_csv(path, exported, batch.after, file_revision(path), selection) == 5
        assert core.read_columns(exported) == ['result']
        saved = tmp_path / 'saved.csv'
        core.save_csv(path, saved, batch.after, file_revision(path))
        saved_rows = core.read_page(saved, 0, limit=2000)[1]
        assert len(saved_rows) == 1205 and saved_rows[0] == ('1', '1', 'a-b-c', '7.125')
        assert path.read_bytes() == original
        # Every older generation survives the clone and remaps for ordinary Undo.
        remapped = DiskBatch(batch.remap(prior.before), batch.remap(prior.after), len(prior))
        assert records(path, remapped.after) == records(path, edits)
        assert records(path, batch.before) == records(path, edits)
        batch.before_selection = Selection()
        batch.after_selection = selection
        remapped.before_selection = remapped.after_selection = Selection()
        journal = RecoveryJournal(tmp_path / 'recovery')
        try:
            data = checkpoint_data(path, selection, CsvFormat(), file_revision(path),
                                   batch.after.schema.headers, batch.after, [remapped, batch],
                                   2, 0, NEW_ROW + 1, saved=remapped.before)
            journal.write(data).result(timeout=10)
            state = read_checkpoint(journal.directory)
            assert state.position == 2 and len(state.history) == 2
            assert records(path, state.edits) == records(path, batch.after)
            assert records(path, state.history[-1].before) == records(path, edits)
            assert state.edits.schema.columns[-1].source_index is None
        finally:
            journal.close(discard=True).result(timeout=10)
        batch.accept()
        plan.close()
        assert candidate_root.exists() and batch.after[(1204, 3)] == '1007'
    finally:
        batch.after.store._finalizer()
        plan.close()
    assert not candidate_root.exists()


def test_legacy_and_deleted_column_schema_keep_source_bindings_and_inactive_patches(tmp_path):
    path = source(tmp_path, [('0', '10', 'a-b'), ('1', '20', 'c-d')])
    original = DiskEdits().updated([((0, 0), 'hidden'), ((1, 1), '24')], cancel=Cancellation())
    edits = original.schema_change('delete', headers=('id', 'value', 'note'), column=0,
                                   cancel=Cancellation()).after
    edits = edits.schema_change('rename', column=0, name='Amount Ω', cancel=Cancellation()).after
    old_schema = edits.schema
    plan = prepare_derivation(path, edits, recipe('col("Amount Ω") / 8'))
    try:
        after = plan.batch.after
        assert after.schema.columns[:2] == old_schema.columns
        assert after.schema.revision > old_schema.revision
        assert after.count == edits.count + 2 and len(after) == len(edits) + 2
        assert records(path, after) == [(0, '10', 'a-b', '1.25'), (1, '24', 'c-d', '3')]
        assert list(after.store.db.execute('SELECT DISTINCT col FROM patches ORDER BY col')) == [(0,), (1,), (3,)]
    finally:
        plan.close()


@pytest.mark.parametrize('empty', [False, True])
def test_schema_only_all_null_or_empty_documents_are_one_undo_operation(tmp_path, empty):
    path = source(tmp_path, [] if empty else [('0', None, None)])
    before = DiskEdits()
    plan = prepare_derivation(path, before, recipe())
    batch = plan.prepare(before)
    try:
        assert len(batch) >= 1 and batch.structural and not batch.before
        assert batch.after.schema.headers == ['id', 'value', 'note', 'result']
        assert batch.after.count == 0
        assert records(path, batch.after) == ([] if empty else [(0, '0', None, None, None)])
    finally:
        batch.close()
        plan.close()


def test_split_outputs_share_one_revision_and_reserved_ids_are_not_reused_after_discard(tmp_path):
    path = source(tmp_path, [('0', '1', 'a-b-c')])
    before = DiskEdits()
    first = prepare_derivation(path, before,
                               DeriveRecipe('split', ('note',), ('a', 'b'), separator='-'))
    ids = tuple(c.id for c in first.batch.after.schema.columns[-2:])
    revision = first.batch.after.schema.revision
    root = Path(first.batch.after.store.scratch.name)
    first.close()
    assert not root.exists()
    second = prepare_derivation(path, before, recipe())
    try:
        assert second.batch.after.schema.columns[-1].id > max(ids)
        assert second.batch.after.schema.revision > revision
    finally:
        second.close()


@pytest.mark.parametrize('change', ['source', 'document', 'edits', 'schema'])
def test_stale_preview_cannot_publish_and_discards_owned_candidate(tmp_path, change):
    path = source(tmp_path, [('0', '1', 'n')])
    document = tmp_path / 'document.csv'
    document.write_bytes(path.read_bytes())
    before = DiskEdits()
    plan = prepare_derivation(path, before, recipe(), document=document)
    root = Path(plan.batch.after.store.scratch.name)
    if change in ('source', 'document'):
        (path if change == 'source' else document).write_text('id,value,note\n0,2,n\n')
        current = before
    elif change == 'edits':
        before[(0, 1)] = 'changed'
        current = before
    else:
        current = before.with_schema(DocumentSchema.initial(('id', 'value', 'note')).rename(1, 'renamed'))
    with pytest.raises(ValueError, match='changed'):
        plan.prepare(current)
    assert not root.exists()
    plan.close()


def test_apply_has_no_rescan_and_transfer_survives_plan_close(tmp_path, monkeypatch):
    path = source(tmp_path, [('0', '8', 'n')])
    edits = {(0, 1): '16'}
    plan = prepare_derivation(path, edits, recipe())
    monkeypatch.setattr(derive, 'effective_rows', lambda *args, **kwargs: pytest.fail('Apply rescanned the CSV'))
    batch = plan.prepare(edits)
    plan.close()
    try:
        assert batch.after[(0, 3)] == '9'
        with pytest.raises(ValueError):
            plan.prepare(edits)
    finally:
        batch.close()


@pytest.mark.parametrize('reason', ['cancel', 'source', 'edits', 'disk'])
def test_active_materialization_failure_cleans_private_store_and_original_is_atomic(tmp_path, monkeypatch, reason):
    path = source(tmp_path, [(str(i), str(i), 'n') for i in range(5000)])
    edits = DiskEdits().updated([((0, 1), '8')], cancel=Cancellation())
    original_versions, original_patches = edits.versions, list(edits.store.db.execute('SELECT * FROM patches'))
    cancel = Cancellation()
    stores = []
    original_init = EditStore.__init__

    def remember(store):
        original_init(store)
        stores.append(Path(store.scratch.name))

    original_rows = derive.effective_rows

    def observed(*args, **kwargs):
        with closing(original_rows(*args, **kwargs)) as rows:
            for index, row in enumerate(rows):
                if index == 3000:
                    if reason == 'cancel':
                        cancel.cancel()
                    elif reason == 'source':
                        path.write_text('id,value,note\nchanged,2,n\n')
                    elif reason == 'edits':
                        edits[(1, 1)] = 'mutated'
                    else:
                        raise OSError('disk full')
                yield row

    monkeypatch.setattr(EditStore, '__init__', remember)
    monkeypatch.setattr(derive, 'effective_rows', observed)
    error = CancelledError if reason == 'cancel' else OSError if reason == 'disk' else ValueError
    # Keep the failed Future and its traceback alive: explicit cleanup must suffice.
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(prepare_derivation, path, edits, recipe(), cancel=cancel)
        with pytest.raises(error):
            future.result(timeout=20)
        assert stores and all(not store.exists() for store in stores)
    assert edits.schema is None
    if reason != 'edits':
        assert edits.versions == original_versions
        assert list(edits.store.db.execute('SELECT * FROM patches')) == original_patches


@pytest.mark.parametrize('fmt', [
    CsvFormat(delimiter=';', quote="'", encoding='utf-16'),
    CsvFormat(delimiter='\t', header=False, encoding='cp1251'),
])
def test_encoding_custom_quote_headerless_and_multiline_format_parity(tmp_path, fmt):
    path = source(tmp_path, [('0', '2', 'Ёж\nа-б'), ('1', '3', ''), ('2', '4', None)], fmt=fmt)
    names = core.read_columns(path, fmt=fmt)
    plan = prepare_derivation(path, DiskEdits(),
                              DeriveRecipe('split', (names[2],), ('left', 'right'), separator='-'), fmt=fmt)
    try:
        assert [row[-2:] for row in records(path, plan.batch.after, fmt=fmt)] == [
            ('Ёж\nа', 'б'), ('', None), (None, None),
        ]
    finally:
        plan.close()


def test_mixed_line_endings_and_wide_schema_have_same_materialization(tmp_path):
    headers = ('id', 'value', *tuple(f'c{i}' for i in range(2050)))
    path = source(tmp_path, [('0', '8', *([''] * 2050)), ('1', '16', *(['Ω'] * 2050))], headers)
    data = path.read_bytes().replace(b'\n', b'\r', 1)
    path.write_bytes(data)
    before = DiskEdits()
    plan = prepare_derivation(path, before, recipe())
    try:
        assert plan.scanned_rows == 2
        assert [row[-1] for row in records(path, plan.batch.after)] == ['8', '9']
        assert len(plan.batch.after.schema.columns) == 2053
    finally:
        plan.close()


def test_fresh_column_fast_path_counts_and_rejects_duplicates_unknowns_and_missing(tmp_path):
    schema = DocumentSchema.initial(('id', 'value')).add('fresh')
    before = DiskEdits().updated([((0, 0), 'old')], cancel=Cancellation()).with_schema(schema)
    after = before.updated([((i, 2), str(i)) for i in range(12_000)],
                           cancel=Cancellation(), appended_columns=(2,))
    assert len(after) == after.count == 12_001 and before.count == 1
    assert after[(11_999, 2)] == '11999'
    with pytest.raises(ValueError, match='already contain'):
        after.updated([((12_001, 2), 'x')], cancel=Cancellation(), appended_columns=(2,))
    with pytest.raises(OSError, match='UNIQUE'):
        before.updated([((0, 2), 'a'), ((0, 2), 'b')], cancel=Cancellation(), appended_columns=(2,))
    for updates, identities in [([((0, 0), 'x')], (2,)), ([((0, 2), MISSING)], (2,)),
                                ([], (999,)), ([], (0,)), ([], (True,))]:
        with pytest.raises(ValueError):
            before.updated(updates, cancel=Cancellation(), appended_columns=identities)
    assert before.count == 1 and (0, 2) not in before


def test_fresh_column_fast_path_cancellation_rolls_back_generation():
    before = DiskEdits().with_schema(DocumentSchema.initial(('id',)).add('fresh'))
    cancel = Cancellation()

    def updates():
        for i in range(5000):
            if i == 3000:
                cancel.cancel()
            yield (i, 1), str(i)

    with pytest.raises(CancelledError):
        before.updated(updates(), cancel=cancel, appended_columns=(1,))
    assert before.store.db.execute('SELECT count(*) FROM patches').fetchone()[0] == 0
    assert before.store.db.execute('SELECT count(*) FROM versions').fetchone()[0] == 0


def test_large_derived_values_keep_sqlite_json_batches_bounded(tmp_path, monkeypatch):
    half = 'a' * (MAX_OUTPUT_BYTES // 2)
    path = source(tmp_path, [(str(i), half, half) for i in range(8)])
    dumps, batches = edits_module.json.dumps, []

    def observe(value, *args, **kwargs):
        text = dumps(value, *args, **kwargs)
        if (isinstance(value, list) and value and isinstance(value[0], tuple)
                and len(value[0]) == 5 and isinstance(value[0][3], str)):
            batches.append((len(value), len(text.encode('utf-8'))))
        return text

    monkeypatch.setattr(edits_module.json, 'dumps', observe)
    plan = prepare_derivation(path, DiskEdits(),
                              DeriveRecipe('combine', ('value', 'note'), ('joined',)))
    try:
        assert plan.errors == 0 and plan.batch.after.count == 8
        assert len(batches) == 8 and all(count == 1 for count, _ in batches)
        assert max(size for _, size in batches) < edits_module.PATCH_BATCH_BYTES
        assert all(plan.batch.after[(i, 3)] == half + half for i in range(8))
    finally:
        plan.close()


def test_history_remap_retains_cached_active_count_without_gui_sql_scan(tmp_path, monkeypatch):
    path = source(tmp_path, [('0', '8', 'n')])
    original = DiskEdits().updated([((0, 0), 'inactive'), ((0, 1), '16')], cancel=Cancellation())
    edits = original.schema_change('delete', headers=('id', 'value', 'note'), column=0,
                                   cancel=Cancellation()).after
    assert edits._active_count == 1 and edits.count == 2
    plan = prepare_derivation(path, edits, recipe())
    try:
        monkeypatch.setattr(DiskEdits, '_count_active',
                            lambda *args, **kwargs: pytest.fail('GUI history remap scanned patches'))
        remapped = plan.batch.remap(edits)
        assert remapped._active_count == len(remapped) == 1
        assert remapped.count == 2 and remapped[(0, 0)] == '16'
    finally:
        plan.close()

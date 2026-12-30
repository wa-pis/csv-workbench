import csv
import io
import json
import random
from concurrent.futures import CancelledError
from contextlib import closing, contextmanager
from dataclasses import FrozenInstanceError

import pytest

from csv_workbench import core, paste
from csv_workbench.core import Cancellation, CsvFormat, Selection, file_revision
from csv_workbench.edits import NEW_ROW, DiskEdits
from csv_workbench.paste import (
    MAX_BYTES,
    MAX_ROW_ID,
    PasteData,
    encode_mime,
    parse_clipboard,
    preview_paste,
    suggest_format,
)


def encoded(rows, fmt=None):
    fmt = fmt or CsvFormat(header=False)
    output = io.StringIO(newline='')
    writer = csv.writer(output, delimiter=fmt.delimiter, quotechar=fmt.quote, quoting=csv.QUOTE_NOTNULL)
    writer.writerows(rows)
    return output.getvalue()


def source(tmp_path, rows, headers=('id', 'bucket', 'note', 'hidden', 'other')):
    path = tmp_path / 'source.csv'
    core.write_csv_records(headers, rows, path, CsvFormat(), Cancellation())
    return path


def all_rows(path):
    return core.read_page(path, 0, limit=20_000)[1]


@pytest.mark.parametrize('fmt', [CsvFormat(header=False), CsvFormat('\t', header=False),
                                CsvFormat(';', header=False, quote='^'), CsvFormat('x', header=False, quote='y')])
def test_parser_matches_shared_reader_for_full_unicode_null_quote_and_multiline_rectangles(fmt):
    randomizer = random.Random(20261114)
    values = [None, '', 'NULL', 'ёж İß Σς 𐐀', 'a\r\nb\nc\rd', '"^^yyxx,;\t', ' spaced ']
    rows = [[randomizer.choice(values) for _ in range(4)] for _ in range(100)]
    text = encoded(rows, fmt)
    expected = core.format_records((text, False), fmt.delimiter, limit=None, quote=fmt.quote, nullable=True)
    assert parse_clipboard(text, fmt=fmt).rows == tuple(map(tuple, expected)) == tuple(map(tuple, rows))


def test_mixed_record_endings_header_and_empty_record_distinctions():
    text = 'a,b\r\n,""\rNULL,"x\r\ny"\n"",tail\r\n'
    assert parse_clipboard(text, fmt=CsvFormat(header=True)).rows == ((None, ''), ('NULL', 'x\r\ny'), ('', 'tail'))
    assert parse_clipboard('""').rows == (('',),)
    assert parse_clipboard(',').rows == ((None, None),)
    for invalid in ('', '\n', '\r\n', 'a\n\nb', 'a\r\r', 'a\r\n\r\nb'):
        with pytest.raises(ValueError, match='empty|Blank'):
            parse_clipboard(invalid)
    with pytest.raises(ValueError, match='nonempty'):
        parse_clipboard('header\n', fmt=CsvFormat(header=True))


@pytest.mark.parametrize('tail', ['extra,ragged,row', '"unclosed', '"closed"junk,x'])
def test_entire_invalid_tail_is_rejected_after_more_than_preview_rows(tail):
    with pytest.raises(ValueError, match='rectangle|quot'):
        parse_clipboard('a,b\n' * 150 + tail)


def test_large_fields_keep_global_csv_limit_and_full_quote_semantics():
    limit = csv.field_size_limit()
    value = 'a,"quoted"\r\n𐐀' * 20_000
    assert len(value.encode()) > 128 * 1024
    text = encoded([(value, ''), (None, value)])
    assert parse_clipboard(text).rows == ((value, ''), (None, value))
    with pytest.raises(ValueError, match='quot'):
        parse_clipboard(text + '"' + 'z' * 140_000)
    assert csv.field_size_limit() == limit


@pytest.mark.parametrize('ending', ['\n', '\r\n', '\r'])
@pytest.mark.parametrize('forced_wide', [False, True])
def test_large_multiline_paste_survives_whole_save_and_reopen(tmp_path, monkeypatch, ending, forced_wide):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 3 if forced_wide else 2048)
    path = source(tmp_path, [('1', 'keep', 'old', 'secret', '')])
    original = path.read_bytes()
    value = 'x' * 140_000 + ending + 'ёж'
    data = parse_clipboard(encoded([[value]]))
    edits = DiskEdits()
    plan = preview_paste(path, Selection(), edits, 0, ('note',), data, next_row_id=NEW_ROW)
    batch, next_id = plan.prepare(edits)
    assert len(batch) == 1 and next_id == NEW_ROW
    saved = tmp_path / 'saved.csv'
    core.save_csv(path, saved, batch.after, file_revision(path))
    reopened = core.prepare_editable_result(
        saved, Selection(sort_column='id'), DiskEdits(), cancel=Cancellation(),
    )
    try:
        assert reopened.page(0)[1] == [(0, '1', 'keep', value, 'secret', '')]
        assert path.read_bytes() == original
    finally:
        reopened.scratch.cleanup()


def test_full_input_byte_cell_limits_and_dense_invalid_tails():
    assert parse_clipboard('a' * MAX_BYTES).rows == (('a' * MAX_BYTES,),)
    with pytest.raises(ValueError, match='4 MiB'):
        parse_clipboard('é' * (MAX_BYTES // 2 + 1))
    data = parse_clipboard('x,' * 9999 + 'x')
    assert data.cells == data.width == 10_000
    for text in (',' * 1_000_000, 'a,b\n' * 5001):
        with pytest.raises(ValueError, match='10,000'):
            parse_clipboard(text)
    with pytest.raises(ValueError, match='10,000'):
        parse_clipboard('head\n' + 'x\n' * 10_000, fmt=CsvFormat(header=True))


def test_parser_and_mime_cancel_before_or_during_actual_scan():
    token = Cancellation()
    token.cancel()
    with pytest.raises(CancelledError):
        parse_clipboard('x', cancel=token)

    class CancelDuringScan(Cancellation):
        calls = 0

        def check(self):
            self.calls += 1
            if self.calls == 5:
                self.cancel()
            super().check()

    for text, mime in [('a' * 40_000, None), ('ignored', encode_mime([['a' * 40_000]]))]:
        with pytest.raises(CancelledError):
            parse_clipboard(text, mime=mime, cancel=CancelDuringScan())


def test_mime_round_trip_is_typed_immutable_and_not_reinterpreted():
    rows = [[None, '', 'NULL', 'é\n𐐀']]
    data = PasteData(rows)
    rows[0][0] = 'changed'
    assert data.rows == ((None, '', 'NULL', 'é\n𐐀'),)
    with pytest.raises(FrozenInstanceError):
        data.rows = ()
    assert data.height == 1 and data.width == data.cells == 4
    assert parse_clipboard('lossy text', mime=encode_mime(data), fmt=CsvFormat(';')).rows == data.rows
    assert json.loads(encode_mime(data)) == {'version': 1, 'rows': [[None, '', 'NULL', 'é\n𐐀']]}


@pytest.mark.parametrize('payload', [b'not json', b'\xff', b'{}', b'[]',
    b'{"version":2,"rows":[["x"]]}', b'{"version":true,"rows":[["x"]]}',
    b'{"version":1,"rows":[[true]]}', b'{"version":1,"rows":[[1]]}',
    b'{"version":1,"rows":[]}', b'{"version":1,"rows":[[]]}',
    b'{"version":1,"rows":[["x"],["x","y"]]}',
    b'{"version":1,"rows":[["x"]],"path":"/tmp/anything"}', b'{"version":1,"rows":[[{"a":"b"}]]}',
])
def test_invalid_mime_never_falls_back_to_valid_plain_text(payload):
    with pytest.raises(ValueError):
        parse_clipboard('valid,text', mime=payload)


def test_mime_byte_cell_and_nesting_limits_are_enforced_before_large_materialization():
    payload = encode_mime([['x']])
    padded = payload + b' ' * (MAX_BYTES - len(payload))
    assert parse_clipboard('', mime=padded).rows == (('x',),)
    with pytest.raises(ValueError, match='4 MiB'):
        parse_clipboard('', mime=padded + b' ')
    for payload in (b'{"version":1,"rows":[[' + b'null,' * 100_000 + b'null]]}', b'[' * 100_000):
        with pytest.raises(ValueError, match='oversized'):
            parse_clipboard('', mime=payload)
    with pytest.raises(ValueError, match='4 MiB'):
        encode_mime([['a' * MAX_BYTES]])


@pytest.mark.parametrize('rows', [[], [[]], [['x'], ['x', 'y']], [[3]], [['x'] * 10001]])
def test_invalid_typed_rectangle_cannot_bypass_parser(rows):
    with pytest.raises(ValueError):
        PasteData(rows)


def test_format_suggestions_are_only_reviewable_suggestions():
    for text, delimiter in [('a,b\n1,2', ','), ('a\tb\r1\t2', '\t'), ('a;b\n1;2', ';')]:
        fmt, ambiguous = suggest_format(text)
        assert fmt == CsvFormat(delimiter, header=False) and not ambiguous
    assert suggest_format('one column')[1]
    assert suggest_format('a,b;c\n1,2;3')[1]


@pytest.fixture(params=[False, True], ids=['narrow', 'wide'])
def view(tmp_path, monkeypatch, request):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 3 if request.param else 2048)
    rows = [(str(i), 'keep' if i % 2 == 0 else 'drop', f'note-{i}', f'hidden-{i}', '') for i in range(1205)]
    path = source(tmp_path, rows)
    edits = DiskEdits().updated([((0, -1), None), ((1204, 1), 'drop'), ((1203, 1), 'keep'),
                                ((NEW_ROW, 0), '9000'), ((NEW_ROW, 1), 'keep'),
                                ((NEW_ROW, 2), 'inserted')], cancel=Cancellation())
    selection = Selection(filters=(('bucket', 'keep'),), sort_column='id', descending=True,
                          sort_types=(('id', 'integer'),), visible_columns=('id', 'bucket', 'note'),
                          column_order=('note', 'id', 'bucket'), pinned_columns=('id',))
    identities = [NEW_ROW, *[i for i in range(1203, 0, -1) if i % 2 == 0 or i == 1203]]
    return path, selection, edits, identities


@pytest.mark.parametrize('cached', [False, True])
def test_full_view_targets_are_frozen_source_ids_across_edits_filters_sorts_and_buffers(view, monkeypatch, cached):
    path, selection, edits, identities = view
    original, snapshot = path.read_bytes(), edits.copy()
    result = core.prepare_editable_result(path, selection, edits, cancel=Cancellation()) if cached else None
    owned_paths, prepare = [], paste.prepare_editable_result

    def prepare_result(*args, **kwargs):
        assert not cached, 'must reuse the borrowed view'
        prepared = prepare(*args, **kwargs)
        owned_paths.append(prepared.path.parent)
        return prepared

    monkeypatch.setattr(paste, 'prepare_editable_result', prepare_result)
    data = PasteData([['drop', str(-i)] for i in range(400)])
    try:
        plan = preview_paste(path, selection, edits, 2, ('bucket', 'id'), data, next_row_id=NEW_ROW + 1, result=result)
        assert plan.target_ids == tuple(identities[2:402])
        assert plan.columns == ('bucket', 'id')
        assert plan.overwritten_rows == 400 and not plan.appended_rows
        assert plan.changed_cells == 800 and len(plan.preview) == 100
        assert plan.preview[0] == (3, 'bucket', 'keep', 'drop')
        assert all(not directory.exists() for directory in owned_paths)
        if result is not None:
            assert result.path.exists()
        batch, next_id = plan.prepare(edits)
        assert next_id == NEW_ROW + 1 and len(batch) == 800
        assert batch.before == edits == snapshot
        for offset, identity in enumerate(identities[2:402]):
            assert batch.after[identity, 1] == 'drop' and batch.after[identity, 0] == str(-offset)
            assert (identity, 3) not in batch.after
        effective = core.prepare_editable_result(path, selection, batch.after, cancel=Cancellation())
        try:
            assert len(effective.page(0, cancel=Cancellation(), limit=2000)[1]) == len(identities) - 400
        finally:
            effective.scratch.cleanup()
        assert path.read_bytes() == original
    finally:
        if result is not None:
            result.scratch.cleanup()


def test_append_requires_explicit_approval_and_forms_one_undo_save_and_export(view, tmp_path):
    path, selection, edits, identities = view
    original = path.read_bytes()
    data = PasteData([['overwritten', 'NULL'], [None, ''], ['new', 'value']])
    plan = preview_paste(path, selection, edits, len(identities) - 1, ('note', 'id'), data, next_row_id=NEW_ROW + 1)
    assert plan.overwritten_rows == 1 and plan.appended_rows == 2
    assert plan.target_ids == (identities[-1], NEW_ROW + 1, NEW_ROW + 2) and plan.next_row_id == NEW_ROW + 3
    with pytest.raises(ValueError, match='Approve appending'):
        plan.prepare(edits)
    assert path.read_bytes() == original
    batch, next_id = plan.prepare(edits, allow_append=True)
    assert next_id == NEW_ROW + 3 and len(batch) == 6
    assert batch.before == edits and batch.after[NEW_ROW + 1, 0] == '' and batch.after[NEW_ROW + 2, 2] == 'new'
    saved = tmp_path / 'saved.csv'
    core.save_csv(path, saved, batch.after, file_revision(path))
    values = all_rows(saved)
    assert len(values) == 1207
    assert values[-2:] == [('', None, None, None, None), ('value', None, 'new', None, None)]
    exported = tmp_path / 'view.csv'
    assert core.export_edited_csv(path, exported, batch.after, file_revision(path), selection) == len(identities)
    undone = tmp_path / 'undo.csv'
    core.save_csv(path, undone, batch.before, file_revision(path))
    assert len(all_rows(undone)) == 1205
    redone = tmp_path / 'redo.csv'
    core.save_csv(path, redone, batch.after, file_revision(path))
    assert all_rows(redone) == values and path.read_bytes() == original


def test_empty_filtered_view_appends_sparse_all_null_rows_without_source_width_allocation(tmp_path, monkeypatch):
    monkeypatch.setattr(core, 'WIDE_CSV_COLUMNS', 3)
    headers = tuple(f'column{i}' for i in range(1000))
    path = source(tmp_path, [['kept'] * len(headers)], headers)
    selection = Selection(filters=(('column0', 'absent'),), visible_columns=('column999',))
    edits = DiskEdits()
    plan = preview_paste(path, selection, edits, 0, ('column999',), PasteData([[None], [None]]), next_row_id=NEW_ROW)
    assert plan.overwritten_rows == 0 and plan.appended_rows == plan.changed_cells == 2
    batch, next_id = plan.prepare(edits, allow_append=True)
    assert next_id == NEW_ROW + 2
    assert dict(batch.after.items()) == {(NEW_ROW, 999): None, (NEW_ROW + 1, 999): None}
    saved = tmp_path / 'saved.csv'
    core.save_csv(path, saved, batch.after, file_revision(path))
    values = all_rows(saved)
    assert len(values) == 3 and values[-2:] == [(None,) * 1000] * 2


@pytest.mark.parametrize('next_id', [True, -1, NEW_ROW - 1, 2**63, 1.5])
def test_invalid_allocator_is_rejected_without_patches_or_source_changes(tmp_path, next_id):
    path = source(tmp_path, [('1', 'keep', 'old', 'hidden', '')])
    original = path.read_bytes()
    with pytest.raises(ValueError, match='identity'):
        preview_paste(path, Selection(), {}, 0, ('note',), PasteData([['new']]), next_row_id=next_id)
    assert path.read_bytes() == original


def test_allocator_collision_exhaustion_and_unpublished_generation_retry(tmp_path):
    path = source(tmp_path, [('1', 'keep', 'old', 'hidden', '')])
    edits = DiskEdits().updated([((NEW_ROW + 10, 0), 'inserted')], cancel=Cancellation())
    for next_id, error in [(NEW_ROW + 10, 'collides'), (MAX_ROW_ID, 'exhaust')]:
        with pytest.raises(ValueError, match=error):
            preview_paste(path, Selection(), edits, 2, ('note',), PasteData([['new']]), next_row_id=next_id)
    plan = preview_paste(path, Selection(), edits, 2, ('note',), PasteData([['new']]), next_row_id=NEW_ROW + 11)
    first, next_id = plan.prepare(edits, allow_append=True)
    second, repeated_id = plan.prepare(edits, allow_append=True)
    assert repeated_id == next_id == NEW_ROW + 12
    assert dict(first.after.items()) == dict(second.after.items())


def test_noop_and_invalid_geometry_scope_snapshot_or_source_never_publish_changes(tmp_path):
    path = source(tmp_path, [('1', 'keep', 'same', 'hidden', '')])
    edits, data = DiskEdits(), PasteData([['same']])
    plan = preview_paste(path, Selection(), edits, 0, ('note',), data, next_row_id=NEW_ROW)
    batch, next_id = plan.prepare(edits)
    assert not len(batch) and batch.before == batch.after == edits and next_id == NEW_ROW
    for top, columns, selection in [(-1, ('note',), Selection()), (2, ('note',), Selection()),
                                    (0, ('note', 'id'), Selection()), (0, ('missing',), Selection()),
                                    (0, ('note',), Selection(visible_columns=('id',)))]:
        with pytest.raises(ValueError):
            preview_paste(path, selection, edits, top, columns, data, next_row_id=NEW_ROW)
    changed = edits.updated([((0, 2), 'other')], cancel=Cancellation())
    with pytest.raises(ValueError, match='snapshot'):
        plan.prepare(changed)
    path.write_text('id,bucket,note,hidden,other\n1,keep,external,hidden,\n')
    with pytest.raises(ValueError, match='source CSV changed'):
        plan.prepare(edits)


def test_actual_mapping_cancellation_cleans_owned_result_and_retries(view, monkeypatch):
    path, selection, edits, _ = view
    original_rows, prepare = paste._selected_rows, paste.prepare_editable_result
    paths, visited, token = [], [], Cancellation()

    def prepare_result(*args, **kwargs):
        result = prepare(*args, **kwargs)
        paths.append(result.path.parent)
        return result

    def rows(*args, **kwargs):
        with closing(original_rows(*args, **kwargs)) as stream:
            for row in stream:
                visited.append(row[0])
                token.cancel()
                yield row

    monkeypatch.setattr(paste, 'prepare_editable_result', prepare_result)
    with monkeypatch.context() as patch:
        patch.setattr(paste, '_selected_rows', rows)
        with pytest.raises(CancelledError):
            preview_paste(path, selection, edits, 200, ('note',), PasteData([['new']] * 10),
                          next_row_id=NEW_ROW + 1, cancel=token)
    assert visited and paths and all(not directory.exists() for directory in paths)
    plan = preview_paste(path, selection, edits, 200, ('note',), PasteData([['new']] * 10), next_row_id=NEW_ROW + 1)
    assert plan.changed_cells == 10


def test_cancellation_after_real_sqlite_patch_write_rolls_back_and_retry_succeeds(tmp_path, monkeypatch):
    path = source(tmp_path, [(str(i), 'keep', 'old', 'hidden', '') for i in range(3000)])
    original = path.read_bytes()
    edits, token = DiskEdits(), Cancellation()
    plan = preview_paste(path, Selection(), edits, 0, ('note',), PasteData([['new']] * 3000), next_row_id=NEW_ROW)
    connection, writes = edits.store.connection, []

    @contextmanager
    def observe(cancel=None):
        with connection(cancel) as db:
            if cancel is token:
                def cancel_written():
                    writes.append(True)
                    token.cancel()
                    return 0

                db.create_function('cancel_written', 0, cancel_written)
                db.execute('CREATE TEMP TRIGGER cancel_paste AFTER INSERT ON patches BEGIN SELECT cancel_written(); END')
            yield db

    with monkeypatch.context() as patch:
        patch.setattr(edits.store, 'connection', observe)
        with pytest.raises(CancelledError):
            plan.prepare(edits, cancel=token)
    assert writes and not edits and path.read_bytes() == original
    with connection() as db:
        assert db.execute('SELECT count(*) FROM patches').fetchone()[0] == 0
    batch, next_id = plan.prepare(edits)
    assert len(batch) == 3000 and next_id == NEW_ROW and batch.after[2999, 2] == 'new'
    assert path.read_bytes() == original


def test_document_and_base_sources_are_both_checked_even_with_saved_history_snapshot(tmp_path):
    path = source(tmp_path, [('1', 'keep', 'old', 'hidden', '')])
    base = tmp_path / 'history.csv'
    base.write_bytes(path.read_bytes())
    edits = DiskEdits()
    plan = preview_paste(base, Selection(), edits, 0, ('note',), PasteData([['new']]), next_row_id=NEW_ROW, document=path)
    path.write_text('id,bucket,note,hidden,other\n1,keep,changed,hidden,\n')
    with pytest.raises(ValueError, match='source CSV changed'):
        plan.prepare(edits)


def test_cancelled_mapping_keeps_borrowed_result_owned_by_caller_and_retry_uses_it(view, monkeypatch):
    path, selection, edits, identities = view
    result = core.prepare_editable_result(path, selection, edits, cancel=Cancellation())
    selected, token, visited = paste._selected_rows, Cancellation(), []

    def rows(*args, **kwargs):
        with closing(selected(*args, **kwargs)) as stream:
            for row in stream:
                visited.append(row[0])
                token.cancel()
                yield row

    try:
        with monkeypatch.context() as patch:
            patch.setattr(paste, '_selected_rows', rows)
            with pytest.raises(CancelledError):
                preview_paste(path, selection, edits, 300, ('note',), PasteData([['new']] * 3),
                              next_row_id=NEW_ROW + 1, result=result, cancel=token)
        assert visited == [identities[300]] and result.path.exists()
        plan = preview_paste(path, selection, edits, 300, ('note',), PasteData([['new']] * 3),
                             next_row_id=NEW_ROW + 1, result=result)
        assert plan.target_ids == tuple(identities[300:303]) and result.path.exists()
    finally:
        result.scratch.cleanup()


def test_source_change_during_real_mapping_discards_plan_and_owned_result(view, monkeypatch):
    path, selection, edits, _ = view
    selected, prepare, paths, visited = paste._selected_rows, paste.prepare_editable_result, [], []

    def prepare_result(*args, **kwargs):
        result = prepare(*args, **kwargs)
        paths.append(result.path.parent)
        return result

    def rows(*args, **kwargs):
        with closing(selected(*args, **kwargs)) as stream:
            for row in stream:
                if not visited:
                    with path.open('ab') as output:
                        output.write(b'99999,keep,external,hidden,\n')
                visited.append(row[0])
                yield row

    monkeypatch.setattr(paste, '_selected_rows', rows)
    monkeypatch.setattr(paste, 'prepare_editable_result', prepare_result)
    with pytest.raises(ValueError, match='source CSV changed'):
        preview_paste(path, selection, edits, 10, ('note',), PasteData([['new']] * 3), next_row_id=NEW_ROW + 1)
    assert visited and paths and all(not directory.exists() for directory in paths)


@pytest.mark.parametrize('change', ['source', 'edits'])
def test_source_and_snapshot_are_rechecked_after_actual_disk_preparation(tmp_path, monkeypatch, change):
    path = source(tmp_path, [('1', 'keep', 'old', 'hidden', '')])
    edits, completed = DiskEdits(), []
    plan = preview_paste(path, Selection(), edits, 0, ('note',), PasteData([['new']]), next_row_id=NEW_ROW)
    original = DiskEdits.updated

    def update(self, *args, **kwargs):
        after = original(self, *args, **kwargs)
        completed.append(after[(0, 2)])
        if change == 'source':
            with path.open('ab') as output:
                output.write(b'2,keep,external,hidden,\n')
        else:
            edits[(0, 3)] = 'external'
        return after

    monkeypatch.setattr(DiskEdits, 'updated', update)
    with pytest.raises(ValueError, match='source CSV changed|snapshot changed'):
        plan.prepare(edits)
    assert completed == ['new'] and (0, 2) not in edits
    assert (0, 3) not in edits if change == 'source' else edits[(0, 3)] == 'external'


def test_error_after_real_sqlite_write_rolls_back_and_allows_retry(tmp_path, monkeypatch):
    path = source(tmp_path, [('1', 'keep', 'old', 'hidden', '')])
    edits, writes = DiskEdits(), []
    plan = preview_paste(path, Selection(), edits, 0, ('note',), PasteData([['new']]), next_row_id=NEW_ROW)
    connection = edits.store.connection

    @contextmanager
    def observe(cancel=None):
        with connection(cancel) as db:
            db.create_function('observed', 0, lambda: writes.append(True) or 0)
            db.execute("CREATE TEMP TRIGGER fail_paste AFTER INSERT ON patches BEGIN SELECT observed(); SELECT RAISE(ABORT,'simulated disk failure'); END")
            yield db

    with monkeypatch.context() as patch:
        patch.setattr(edits.store, 'connection', observe)
        with pytest.raises(OSError, match='simulated disk failure'):
            plan.prepare(edits)
    assert writes and not edits
    with connection() as db:
        assert db.execute('SELECT count(*) FROM patches').fetchone()[0] == 0
    batch, next_id = plan.prepare(edits)
    assert len(batch) == 1 and batch.after[(0, 2)] == 'new' and next_id == NEW_ROW

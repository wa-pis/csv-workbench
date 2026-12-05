import sqlite3
from concurrent.futures import CancelledError
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from csv_workbench import change_review
from csv_workbench.change_review import PAGE_SIZE, PREVIEW_CHARS, review_changes
from csv_workbench.change_review_ui import ChangeReviewDialog, display_value
from csv_workbench.core import Cancellation, CsvFormat
from csv_workbench.edits import MISSING, NEW_ROW, DiskEdits


def patches(values=()):
    return DiskEdits().updated(values, cancel=Cancellation())


@pytest.fixture
def source(tmp_path):
    path = tmp_path / 'input.csv'
    path.write_text('id,note\n1,original\n2,""\n3,\n', encoding='utf-8')
    return path


@pytest.fixture
def plans():
    opened = []

    def create(source, saved=None, current=None, headers=('id', 'note'), **kwargs):
        plan = review_changes(source, headers,
                              patches() if saved is None else saved,
                              patches() if current is None else current, **kwargs)
        opened.append(plan)
        return plan

    yield create
    for plan in opened:
        plan.close()


def test_review_compares_saved_effective_values_and_ignores_source_equal_patches(source, plans):
    saved = patches([((0, 1), 'saved'), ((2, 1), '')])
    current = saved.updated([
        ((0, 1), 'latest'), ((1, 0), '2'), ((1, 1), None), ((2, 1), MISSING),
    ], cancel=Cancellation())
    plan = plans(source, saved, current)
    assert (plan.total, plan.cells, plan.added, plan.deleted) == (3, 3, 0, 0)
    assert [(entry.row_id, entry.column, entry.before, entry.after) for entry in plan.page()] == [
        (0, 1, 'saved', 'latest'), (1, 1, '', None), (2, 1, '', None),
    ]
    assert saved[(0, 1)] == 'saved' and current[(0, 1)] == 'latest'


def test_selective_revert_is_one_snapshot_and_preserves_unrelated_overrides(source, plans):
    saved = patches([((0, 1), 'saved')])
    current = saved.updated([((0, 1), 'changed'), ((1, 1), None)], cancel=Cancellation())
    plan = plans(source, saved, current)
    batch = plan.prepare(current, [plan.page()[0].id])
    assert len(batch) == 1 and batch.before == current
    assert dict(batch.after.items()) == {(0, 1): 'saved', (1, 1): None}
    assert current[(0, 1)] == 'changed' and saved[(0, 1)] == 'saved'
    all_changes = plan.prepare(current)
    assert len(all_changes) == 2 and dict(all_changes.after.items()) == {(0, 1): 'saved'}
    assert dict(all_changes.before.items()) == dict(current.items())


def test_independent_edit_stores_and_missing_patch_restore_original_csv(source, plans):
    saved, current = patches([((0, 1), 'saved')]), patches([((1, 1), 'changed')])
    plan = plans(source, saved, current)
    assert [(entry.before, entry.after) for entry in plan.page()] == [
        ('saved', 'original'), ('', 'changed'),
    ]
    result = plan.prepare(current).after
    assert dict(result.items()) == {(0, 1): 'saved'}


def test_both_patched_values_do_not_scan_original_file(source, plans, monkeypatch):
    saved = patches([((0, 1), 'saved')])
    current = saved.updated([((0, 1), 'changed')], cancel=Cancellation())

    def unexpected(*_, **__):
        pytest.fail('Known patched values must not scan the CSV.')

    monkeypatch.setattr(change_review, 'iter_csv_rows', unexpected)
    assert plans(source, saved, current).page()[0].before == 'saved'


def test_row_events_ignore_both_deleted_rows_and_revert_without_losing_hidden_edits(source, plans):
    saved = patches([
        ((0, 1), 'saved'), ((1, -1), None), ((1, 1), 'hidden saved'),
        ((2, -1), None), ((2, 1), 'both hidden'),
        ((NEW_ROW, 0), 'new saved'), ((NEW_ROW + 2, -1), None),
    ])
    current = saved.updated([
        ((0, -1), None), ((0, 1), 'unsaved hidden'),
        ((1, -1), MISSING), ((1, 1), 'unsaved restored'),
        ((2, 1), 'both changed'), ((NEW_ROW, -1), None),
        ((NEW_ROW + 1, 0), 'added'), ((NEW_ROW + 1, 1), ''),
        ((NEW_ROW + 2, 0), 'still absent'),
    ], cancel=Cancellation())
    plan = plans(source, saved, current)
    assert (plan.total, plan.cells, plan.added, plan.deleted) == (4, 0, 2, 2)
    assert [(entry.row_id, entry.kind) for entry in plan.page()] == [
        (0, 'row-deleted'), (1, 'row-added'),
        (NEW_ROW, 'row-deleted'), (NEW_ROW + 1, 'row-added'),
    ]
    after = plan.prepare(current).after
    assert (0, -1) not in after and after[(0, 1)] == 'unsaved hidden'
    assert after[(1, -1)] is None and after[(1, 1)] == 'unsaved restored'
    assert after[(2, 1)] == 'both changed'
    assert (NEW_ROW, -1) not in after and after[(NEW_ROW, 0)] == 'new saved'
    assert (NEW_ROW + 1, 0) not in after and (NEW_ROW + 1, 1) not in after
    assert after[(NEW_ROW + 2, -1)] is None and after[(NEW_ROW + 2, 0)] == 'still absent'
    refreshed = plans(source, saved, after)
    assert [(entry.row_id, entry.kind) for entry in refreshed.page()] == [(0, 'cell')]


def test_reverting_lost_appended_row_restores_its_creation_patches(source, plans):
    saved = patches([((NEW_ROW, 0), 'saved'), ((NEW_ROW, 1), '')])
    current = saved.updated([((NEW_ROW, 0), MISSING), ((NEW_ROW, 1), MISSING)], cancel=Cancellation())
    plan = plans(source, saved, current)
    assert plan.page()[0].kind == 'row-deleted'
    assert dict(plan.prepare(current).after.items()) == {(NEW_ROW, 0): 'saved', (NEW_ROW, 1): ''}


def test_reverting_appended_cell_to_implicit_null_keeps_row_and_unrelated_edits(source, plans):
    saved = patches([((NEW_ROW, 0), None)])
    current = patches([((NEW_ROW, 1), 'changed')])
    plan = plans(source, saved, current)
    assert [(entry.column, entry.before, entry.after) for entry in plan.page()] == [(1, None, 'changed')]
    after = plan.prepare(current).after
    assert after[(NEW_ROW, 1)] is None and list(after.iter_rows(cancel=Cancellation())) == [(NEW_ROW, {1: None})]


def test_pagination_truncates_only_display_and_reverts_full_values(source, plans):
    source.write_text('id,note\n' + ''.join(f'{row},original\n' for row in range(205)), encoding='utf-8')
    long_value = 'ёж😀' * PREVIEW_CHARS
    saved = patches([((row, 1), long_value) for row in range(205)])
    current = saved.updated([((row, 1), '') for row in range(205)], cancel=Cancellation())
    plan = plans(source, saved, current)
    assert plan.total == 205 and len(plan.page()) == len(plan.page(100)) == PAGE_SIZE
    tail = plan.page(200)
    assert len(tail) == 5 and tail[0].id == 201 and plan.page(205) == []
    assert tail[0].before == long_value[:PREVIEW_CHARS] and tail[0].before_truncated
    assert tail[0].after == '' and not tail[0].after_truncated
    assert plan.prepare(current, [tail[0].id]).after[(200, 1)] == long_value


def test_preview_preserves_embedded_nul_and_does_not_split_unicode(source, plans):
    saved = patches([((0, 1), 'before\0after😀'), ((1, 1), 'x' + '😀' * PREVIEW_CHARS)])
    current = saved.updated([((0, 1), ''), ((1, 1), None)], cancel=Cancellation())
    first, second = plans(source, saved, current).page()
    assert first.before == 'before\0after😀' and not first.before_truncated
    assert second.before == 'x' + '😀' * (PREVIEW_CHARS - 1) and second.before_truncated


@pytest.mark.parametrize('offset', [-1, True, 0.5])
def test_invalid_page_offsets_are_rejected(source, plans, offset):
    with pytest.raises(ValueError, match='nonnegative'):
        plans(source).page(offset)


@pytest.mark.parametrize('ids', [[], [True], [999], list(range(101))])
def test_invalid_review_selection_is_rejected(source, plans, ids):
    current = patches([((0, 1), 'changed')])
    with pytest.raises(ValueError):
        plans(source, current=current).prepare(current, ids)


def test_changed_edit_snapshot_and_source_revision_reject_stale_revert(source, plans):
    current = patches([((0, 1), 'changed')])
    plan = plans(source, current=current)
    current[(1, 1)] = 'new edit'
    with pytest.raises(ValueError, match='edits changed'):
        plan.prepare(current)
    source.write_text('id,note\n1,replaced\n', encoding='utf-8')
    with pytest.raises(ValueError, match='base CSV changed'):
        plan.page()
    with pytest.raises(ValueError, match='base CSV changed'):
        plan.prepare(plan.current)


def test_empty_review_does_not_create_an_undo_generation(source, plans):
    current = patches()
    plan = plans(source, current, current)
    batch = plan.prepare(current)
    assert plan.page() == [] and len(batch) == 0 and batch.before == batch.after == current


def test_review_respects_legacy_encoding_custom_quote_delimiter_and_no_header(tmp_path, plans):
    source = tmp_path / 'legacy.tsv'
    source.write_bytes("'ёж';''\r\n'два';\r\n".encode('cp1251'))
    current = patches([((0, 0), 'новое'), ((0, 1), None), ((1, 1), '')])
    plan = plans(source, current=current,
                 fmt=CsvFormat(delimiter=';', quote="'", header=False, encoding='cp1251'))
    assert [(entry.before, entry.after) for entry in plan.page()] == [
        ('ёж', 'новое'), ('', None), (None, ''),
    ]
    assert not plan.prepare(current).after


@pytest.mark.parametrize('failure', ['cancel', 'io', 'revision'])
def test_failed_build_closes_streams_and_removes_private_spool(source, monkeypatch, failure):
    created, closed = [], []
    temporary_directory, iter_rows = change_review.TemporaryDirectory, change_review.iter_csv_rows
    cancel = Cancellation()

    def temporary(*args, **kwargs):
        directory = temporary_directory(*args, **kwargs)
        created.append(Path(directory.name))
        return directory

    def rows(*args, **kwargs):
        try:
            for row in iter_rows(*args, **kwargs):
                yield row
                if failure == 'cancel':
                    cancel.cancel()
                elif failure == 'io':
                    raise OSError('read failed')
                else:
                    source.write_text('id,note\n1,changed source\n', encoding='utf-8')
        finally:
            closed.append(True)

    monkeypatch.setattr(change_review, 'TemporaryDirectory', temporary)
    monkeypatch.setattr(change_review, 'iter_csv_rows', rows)
    error = {'cancel': CancelledError, 'io': OSError, 'revision': ValueError}[failure]
    with pytest.raises(error):
        review_changes(source, ('id', 'note'), patches(),
                       patches([((0, 1), 'first'), ((1, 1), 'second')]), cancel=cancel)
    assert closed and created and all(not path.exists() for path in created)


def test_cancelled_revert_rolls_back_generation_without_publishing(source, plans, monkeypatch):
    source.write_text('id,note\n' + ''.join(f'{row},original\n' for row in range(3000)), encoding='utf-8')
    saved = patches([((row, 1), 'saved') for row in range(3000)])
    current = saved.updated([((row, 1), 'changed') for row in range(3000)], cancel=Cancellation())
    plan, cancel = plans(source, saved, current), Cancellation()
    updated = DiskEdits.updated
    versions = current.store.db.execute('SELECT count(*) FROM versions').fetchone()[0]

    def cancelling_update(self, changes, *, cancel):
        def observed():
            for index, value in enumerate(changes):
                if index == 2100:
                    cancel.cancel()
                yield value

        return updated(self, observed(), cancel=cancel)

    monkeypatch.setattr(DiskEdits, 'updated', cancelling_update)
    with pytest.raises(CancelledError):
        plan.prepare(current, cancel=cancel)
    assert current == plan.current and current[(2999, 1)] == 'changed'
    assert current.store.db.execute('SELECT count(*) FROM versions').fetchone()[0] == versions


@pytest.mark.parametrize('cancel_at', [0, 2048, 2999])
def test_cancelled_revert_closes_reader_while_exception_traceback_is_retained(
    source, plans, monkeypatch, cancel_at,
):
    source.write_text('id,note\n' + ''.join(f'{row},original\n' for row in range(3000)), encoding='utf-8')
    saved = patches([((row, 1), 'saved') for row in range(3000)])
    current = saved.updated([((row, 1), 'changed') for row in range(3000)], cancel=Cancellation())
    plan, cancel = plans(source, saved, current), Cancellation()
    original_update = DiskEdits.updated
    versions = current.store.db.execute('SELECT count(*) FROM versions').fetchone()[0]

    def cancelling_update(self, changes, *, cancel):
        def observed():
            for index, value in enumerate(changes):
                if index == cancel_at:
                    cancel.cancel()
                yield value

        return original_update(self, observed(), cancel=cancel)

    monkeypatch.setattr(DiskEdits, 'updated', cancelling_update)
    with pytest.raises(CancelledError) as caught:
        plan.prepare(current, cancel=cancel)
    traceback = caught.value.__traceback__
    while traceback is not None:
        if (traceback.tb_frame.f_code.co_filename == change_review.__file__
                and traceback.tb_frame.f_code.co_name == 'prepare'):
            cursor = traceback.tb_frame.f_locals['cursor']
            break
        traceback = traceback.tb_next
    else:
        pytest.fail('The retained exception must include the actual review preparation frame.')
    # A closed connection alone leaves an active statement in the retained cursor on Windows.
    # Prove the cursor itself was finalized before deleting the private review database.
    with pytest.raises(sqlite3.ProgrammingError, match='closed cursor'):
        cursor.fetchone()
    assert caught.value.__traceback__ is not None
    assert current == plan.current and current[(2999, 1)] == 'changed'
    assert current.store.db.execute('SELECT count(*) FROM versions').fetchone()[0] == versions
    directory = plan.path.parent
    plan.close()
    assert not directory.exists()


@pytest.fixture
def dialogs(plans):
    app = QApplication.instance() or QApplication(['review-test', '-platform', 'offscreen'])
    opened = []

    def create(plan):
        dialog = ChangeReviewDialog(plan)
        opened.append(dialog)
        return dialog

    yield create
    for dialog in opened:
        dialog.close()
        dialog.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_dialog_pages_are_bounded_and_target_stable_source_cell(source, plans, dialogs):
    source.write_text('id,note\n' + ''.join(f'{row},original\n' for row in range(205)), encoding='utf-8')
    saved = patches([((row, 1), 'saved') for row in range(205)])
    current = saved.updated([((row, 1), 'changed') for row in range(205)], cancel=Cancellation())
    plan = plans(source, saved, current)
    dialog = dialogs(plan)
    assert dialog.table.rowCount() == 100 and not dialog.previous_button.isEnabled()
    dialog.next_button.click()
    assert dialog.table.rowCount() == 100 and dialog.entries[0].id == 101
    dialog.next_button.click()
    assert dialog.table.rowCount() == 5 and not dialog.next_button.isEnabled()
    dialog.previous_button.click()
    dialog.go_button.click()
    assert dialog.action == 'go' and dialog.target == (100, 1)
    assert dialog.result() == QDialog.DialogCode.Accepted and current[(100, 1)] == 'changed'


def test_dialog_distinguishes_null_empty_and_selective_revert_does_not_apply_itself(source, plans, dialogs):
    current = patches([((0, 1), None), ((1, 1), 'NULL')])
    plan = plans(source, current=current)
    dialog = dialogs(plan)
    assert dialog.table.item(0, 3).text() == '"original"'
    assert dialog.table.item(0, 4).text() == 'NULL'
    assert dialog.table.item(1, 3).text() == '""'
    assert dialog.table.item(1, 4).text() == '"NULL"'
    assert display_value('line\n\t"') == '"line\\n\\t\\\""'
    dialog.table.selectRow(1)
    dialog.revert_button.click()
    assert dialog.action == 'revert' and dialog.selected_ids == [2]
    assert current[(1, 1)] == 'NULL' and plan.prepare(current, dialog.selected_ids).after[(0, 1)] is None


def test_dialog_row_deletion_disables_go_and_revert_all_is_explicit(source, plans, dialogs):
    current = patches([((0, -1), None), ((NEW_ROW, 0), '4')])
    plan = plans(source, current=current)
    dialog = dialogs(plan)
    assert not dialog.go_button.isEnabled() and dialog.revert_button.isEnabled()
    assert dialog.table.item(0, 3).text() == 'Present' and dialog.table.item(0, 4).text() == 'Absent'
    dialog.table.selectRow(1)
    assert dialog.go_button.isEnabled() and dialog.table.item(1, 1).text() == 'New 1'
    dialog.all_button.click()
    assert dialog.action == 'revert-all' and len(current) == 2


def test_dialog_escape_leaves_plan_usable_and_stale_page_clears_actions(source, plans, dialogs):
    current = patches([((0, 1), 'changed')])
    plan = plans(source, current=current)
    dialog = dialogs(plan)
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert dialog.result() == QDialog.DialogCode.Rejected and dialog.action is None
    assert len(plan.page()) == 1 and current[(0, 1)] == 'changed'
    source.write_text('id,note\n1,changed externally\n', encoding='utf-8')
    dialog.load_page(0)
    assert 'base CSV changed' in dialog.status.text() and dialog.table.rowCount() == 0
    assert not any(button.isEnabled() for button in (
        dialog.go_button, dialog.revert_button, dialog.all_button,
        dialog.next_button, dialog.previous_button,
    ))

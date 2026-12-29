from concurrent.futures import CancelledError
from threading import Event

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
)

from csv_workbench.core import CsvFormat, Selection
from csv_workbench.operator_filter_ui import OperatorFilterDialog, OperatorFilterRow
from csv_workbench.ui import MainWindow, WorkspaceWindow


def settle(document):
    for _ in range(20):
        jobs = [job for job in document.jobs() if job]
        if not jobs:
            return
        for _, future in jobs:
            try:
                future.result(timeout=10)
            except CancelledError:
                pass
        document.collect_reads()
    raise AssertionError('Background work did not finish')


@pytest.fixture
def ui_environment(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(['operator-filter-test', '-platform', 'offscreen'])
    monkeypatch.setattr('csv_workbench.ui.QSettings', lambda *_: QSettings(
        str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat))
    monkeypatch.setattr(MainWindow, 'recovery_root', property(lambda _: tmp_path / 'recovery'))
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Yes)

    def unexpected_dialog(*args):
        raise AssertionError(args[-1])

    monkeypatch.setattr(QMessageBox, 'critical', unexpected_dialog)
    monkeypatch.setattr(QMessageBox, 'warning', unexpected_dialog)
    yield app
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def window(ui_environment, tmp_path):
    source = tmp_path / 'input.csv'
    source.write_text('id,amount,day,bucket\n' + ''.join(
        f'{i},{i},2026-01-{i % 28 + 1:02},keep\n' for i in range(1201)
    ) + 'hidden,2000,2026-02-01,hide\n')
    grid = MainWindow()
    grid.load_view(source, Selection(
        filters=(('bucket', 'keep'),), pinned_columns=('id',),
        column_types=(('amount', 'text', True),), sort_types=(('amount', 'number'),),
    ), new_file=True)
    settle(grid)
    grid.show()
    ui_environment.processEvents()
    yield grid
    grid.close()
    grid.executor.shutdown(wait=True)
    grid.deleteLater()


def set_condition(row, column, kind, operator, value='', upper=''):
    row.column.setCurrentText(column)
    row.kind.setCurrentIndex(row.kind.findData(kind))
    row.operator.setCurrentIndex(row.operator.findData(operator))
    row.value.setText(value)
    row.upper.setText(upper)


def choose_header_action(monkeypatch, text):
    class HeaderMenu(QMenu):
        def exec(self, *_):
            return next(action for action in self.actions() if action.text() == text)

    monkeypatch.setattr('csv_workbench.ui.QMenu', HeaderMenu)


def test_header_condition_filters_unloaded_rows_and_unsaved_edits(window, monkeypatch):
    assert len(window.model.rows) < 1201
    assert window.model.setData(window.model.index(0, 1), '1201')
    settle(window)
    position = window.history_pos
    choose_header_action(monkeypatch, 'Add condition…')

    class ConditionDialog(OperatorFilterDialog):
        def exec(self):
            assert self.row.column.currentText() == 'amount'
            set_condition(self.row, 'amount', 'integer', 'gte', '1200')
            self.buttons.button(QDialogButtonBox.StandardButton.Apply).click()
            return self.result()

    monkeypatch.setattr('csv_workbench.ui.OperatorFilterDialog', ConditionDialog)
    window.open_column_menu(1)
    assert window.view_job is not None
    settle(window)
    assert window.model.rows == [('0', '1201', '2026-01-01', 'keep'),
                                 ('1200', '1200', '2026-01-25', 'keep')]
    assert window.selection.operator_filters == (('amount', 'gte', 'integer', '1200', None),)
    assert window.model.headerData(1, Qt.Orientation.Horizontal) == 'amount  •'
    assert window.table.pinned_sections == (0,)
    assert window.selection.column_types == (('amount', 'text', True),)
    assert window.selection.sort_types == (('amount', 'number'),)
    assert window.history_pos == position and window.dirty
    assert window.model.setData(window.model.index(0, 1), '1198')
    settle(window)
    assert [row[0] for row in window.model.rows] == ['1200']
    window.move_history(-1)
    settle(window)
    assert [row[0] for row in window.model.rows] == ['0', '1200']


def test_selection_dialog_edits_conditions_and_combines_legacy_group_with_or(window, monkeypatch):
    window.load_view(window.path, Selection(
        filters=window.selection.filters, pinned_columns=('id',),
        operator_filters=(('amount', 'between', 'integer', '1199', '1200'),),
    ))
    settle(window)
    assert [row[0] for row in window.model.rows] == ['1199', '1200']

    class SelectionDialog(QDialog):
        def exec(self):
            row, = self.findChildren(OperatorFilterRow)
            assert row.condition() == ('amount', 'between', 'integer', '1199', '1200')
            set_condition(row, 'amount', 'number', 'equals', '2000')
            mode = next(combo for combo in self.findChildren(QComboBox)
                        if combo.itemText(0) == 'All conditions (AND)')
            mode.setCurrentIndex(1)
            self.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Apply).click()
            return self.result()

    monkeypatch.setattr('csv_workbench.ui.QDialog', SelectionDialog)
    window.edit_selection()
    settle(window)
    assert window.selection.match_any
    assert window.selection.operator_filters == (('amount', 'equals', 'number', '2000', None),)
    assert window.total_rows == 1202
    window.go_to_edge(True)
    settle(window)
    assert window.model.offset > 0
    assert window.model.rows[-1] == ('hidden', '2000', '2026-02-01', 'hide')


def test_operator_controls_disable_unary_operands_and_restore_between_values(ui_environment):
    row = OperatorFilterRow(['amount'], ('amount', 'between', 'integer', '2', '10'))
    try:
        assert row.value.isEnabled() and row.upper.isEnabled()
        row.operator.setCurrentIndex(row.operator.findData('is_not_null'))
        assert not row.value.isEnabled() and not row.upper.isEnabled()
        assert row.condition() == ('amount', 'is_not_null', 'integer', None, None)
        row.operator.setCurrentIndex(row.operator.findData('between'))
        assert row.condition() == ('amount', 'between', 'integer', '2', '10')
        row.kind.setCurrentIndex(row.kind.findData('text'))
        assert row.operator.findData('between') < 0
        assert row.operator.findData('starts_with') >= 0
        assert not row.upper.isEnabled()
        row.kind.setCurrentIndex(row.kind.findData('boolean'))
        assert row.operator.findData('contains') < 0 and row.operator.findData('equals') >= 0
    finally:
        row.deleteLater()


@pytest.mark.parametrize('kind,lower,upper', [
    ('integer', '12', '1'), ('number', 'no number', '2'),
    ('date', '2026-01-03', '2026-01-01'),
])
def test_invalid_header_condition_keeps_dialog_view_and_dirty_edits(window, kind, lower, upper):
    assert window.model.setData(window.model.index(0, 1), 'local edit')
    settle(window)
    before = window.selection, list(window.model.rows), dict(window.model.edits), window.history_pos
    dialog = OperatorFilterDialog(window, 'amount')
    try:
        dialog.show()
        set_condition(dialog.row, 'amount', kind, 'between', lower, upper)
        dialog.buttons.button(QDialogButtonBox.StandardButton.Apply).click()
        assert dialog.isVisible() and dialog.result() == QDialog.DialogCode.Rejected
        assert dialog.error.text() and dialog.condition is None
        assert window.view_job is None
        assert (window.selection, window.model.rows, dict(window.model.edits), window.history_pos) == before
        assert window.dirty
        set_condition(dialog.row, 'amount', 'integer', 'between', '1', '12')
        dialog.buttons.button(QDialogButtonBox.StandardButton.Apply).click()
        assert dialog.result() == QDialog.DialogCode.Accepted
        assert dialog.condition == ('amount', 'between', 'integer', '1', '12')
    finally:
        dialog.close()
        dialog.deleteLater()


def test_invalid_selection_condition_can_be_fixed_without_losing_other_settings(window, monkeypatch):
    previous = window.selection

    class SelectionDialog(QDialog):
        def exec(self):
            self.findChild(QPushButton, 'add-operator-condition').click()
            row, = self.findChildren(OperatorFilterRow)
            set_condition(row, 'day', 'date', 'between', '2026-02-01', '2026-01-01')
            apply = self.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Apply)
            apply.click()
            assert window.selection == previous and window.view_job is None
            assert self.findChild(QLabel, 'filter-error').text()
            assert self.result() == QDialog.DialogCode.Rejected
            row.upper.setText('2026-02-02')
            apply.click()
            return self.result()

    monkeypatch.setattr('csv_workbench.ui.QDialog', SelectionDialog)
    window.edit_selection()
    settle(window)
    assert window.model.rows == []
    assert window.selection.pinned_columns == ('id',)
    assert window.selection.sort_types == previous.sort_types
    assert window.selection.column_types == previous.column_types


def test_selection_apply_keeps_secondary_sort_column_layout_and_value_groups(window, monkeypatch):
    selection = Selection(
        filters=(('bucket', 'keep'),), exact_filters=(('bucket', 'equals', 'keep'),),
        value_filters=(('bucket', ('keep',)),), sort_column='amount',
        extra_sort=(('id', True),), visible_columns=('amount', 'id'),
        column_order=('amount', 'id', 'bucket', 'day'), pinned_columns=('id',),
        column_types=(('amount', 'text', True),),
        sort_types=(('amount', 'integer'), ('id', 'integer')),
        operator_filters=(('amount', 'gte', 'integer', '1199', None),),
    )
    window.load_view(window.path, selection)
    settle(window)

    class SelectionDialog(QDialog):
        def exec(self):
            row, = self.findChildren(OperatorFilterRow)
            row.value.setText('1200')
            self.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Apply).click()
            return self.result()

    monkeypatch.setattr('csv_workbench.ui.QDialog', SelectionDialog)
    window.edit_selection()
    settle(window)
    assert window.model.headers == ['amount', 'id'] and window.model.rows == [('1200', '1200')]
    assert window.selection.sort_keys == selection.sort_keys
    assert window.selection.visible_columns == selection.visible_columns
    assert window.selection.column_order == selection.column_order
    assert window.selection.exact_filters == selection.exact_filters
    assert window.selection.value_filters == selection.value_filters
    assert window.selection.sort_types == selection.sort_types
    assert window.selection.column_types == selection.column_types
    assert window.selection.pinned_columns == selection.pinned_columns


def test_cancel_header_dialog_does_not_change_view_or_unsaved_edits(window, monkeypatch):
    assert window.model.setData(window.model.index(0, 1), 'local edit')
    settle(window)
    before = window.selection, list(window.model.rows), dict(window.model.edits), window.history_pos
    choose_header_action(monkeypatch, 'Add condition…')

    class ConditionDialog(OperatorFilterDialog):
        def exec(self):
            set_condition(self.row, 'amount', 'integer', 'gte', '1200')
            self.buttons.button(QDialogButtonBox.StandardButton.Cancel).click()
            return self.result()

    monkeypatch.setattr('csv_workbench.ui.OperatorFilterDialog', ConditionDialog)
    window.open_column_menu(1)
    assert window.view_job is None and window.dirty
    assert (window.selection, window.model.rows, dict(window.model.edits), window.history_pos) == before


def test_header_clear_only_removes_conditions_for_the_target_column(window, monkeypatch):
    current = window.selection
    window.load_view(window.path, Selection(
        filters=(('amount', '1200'), ('bucket', 'keep')),
        exact_filters=(('amount', 'equals', '1200'),),
        value_filters=(('amount', ('1200',)), ('bucket', ('keep',))),
        operator_filters=(('amount', 'gte', 'integer', '1199', None),
                          ('day', 'gte', 'date', '2026-01-01', None)),
        pinned_columns=current.pinned_columns, sort_types=current.sort_types,
    ))
    settle(window)
    choose_header_action(monkeypatch, 'Clear filters for this column')
    window.open_column_menu(1)
    settle(window)
    assert window.selection.filters == (('bucket', 'keep'),)
    assert window.selection.exact_filters == ()
    assert window.selection.value_filters == (('bucket', ('keep',)),)
    assert window.selection.operator_filters == (('day', 'gte', 'date', '2026-01-01', None),)
    assert window.model.filtered_columns == {'bucket', 'day'}
    assert window.selection.sort_types == current.sort_types
    assert window.table.pinned_sections == (0,)
    window.go_to_edge(True)
    settle(window)
    assert window.model.offset > 0 and window.model.rows[-1][0] == '1200'


def test_reset_clears_operator_and_legacy_filters_preserving_metadata(window, monkeypatch):
    previous = window.selection
    window.load_view(window.path, Selection(
        filters=previous.filters, sort_column='amount',
        pinned_columns=previous.pinned_columns, column_types=previous.column_types,
        sort_types=previous.sort_types, operator_filters=(('amount', 'gt', 'integer', '1000', None),),
    ))
    settle(window)

    class SelectionDialog(QDialog):
        def exec(self):
            self.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Reset).click()
            return self.result()

    monkeypatch.setattr('csv_workbench.ui.QDialog', SelectionDialog)
    window.edit_selection()
    settle(window)
    assert window.selection.operator_filters == () and not window.selection.filter_columns
    assert window.selection.sort_keys == ()
    assert window.selection.pinned_columns == previous.pinned_columns
    assert window.selection.sort_types == previous.sort_types
    assert window.selection.column_types == previous.column_types
    assert window.total_rows == 1202


def test_cancel_condition_change_keeps_view_edits_and_allows_retry(window, monkeypatch):
    window.cycle_column_sort(0, False)
    settle(window)
    assert window.model.setData(window.model.index(0, 1), '1201')
    settle(window)
    previous = window.selection
    before = list(window.model.rows), dict(window.model.edits), window.history_pos
    entered, release = Event(), Event()
    target = Selection(filters=previous.filters, sort_column='id',
                       operator_filters=(('amount', 'gte', 'integer', '1200', None),))

    def blocked_result(*_args, cancel, **_kwargs):
        entered.set()
        assert release.wait(5)
        cancel.check()
        raise AssertionError('Cancelled work continued')

    with monkeypatch.context() as patch:
        patch.setattr('csv_workbench.ui.prepare_editable_result', blocked_result)
        window.load_view(window.path, target)
        token, future = window.view_job
        assert entered.wait(5)
        try:
            assert not window.columns_action.isEnabled()
            window.open_column_menu(1)
            window.edit_selection()
            window.cancel_button.click()
            assert token.cancelled
        finally:
            release.set()
        with pytest.raises(CancelledError):
            future.result(timeout=5)
        settle(window)
    assert window.selection == previous
    assert (window.model.rows, dict(window.model.edits), window.history_pos) == before
    assert window.dirty and window.columns_action.isEnabled()
    window.load_view(window.path, target)
    settle(window)
    assert [row[0] for row in window.model.rows] == ['0', '1200']


def test_conditions_edits_pinning_and_sort_preferences_are_isolated_per_tab(ui_environment, tmp_path):
    first, second = tmp_path / 'first.csv', tmp_path / 'second.csv'
    first.write_text('id,amount\n0,10\n1,2\n')
    second.write_text('id,amount\n0,3\n1,11\n')
    selection = Selection(
        sort_column='amount', pinned_columns=('id',), sort_types=(('amount', 'integer'),),
        operator_filters=(('amount', 'gte', 'integer', '5', None),),
    )
    workspace = WorkspaceWindow()
    try:
        workspace.open_document(first, selection, CsvFormat())
        a = workspace.tabs.currentWidget()
        settle(a)
        assert a.model.rows == [('0', '10')]
        assert a.model.setData(a.model.index(0, 1), '12')
        settle(a)
        workspace.open_document(second, Selection(), CsvFormat())
        b = workspace.tabs.currentWidget()
        settle(b)
        assert b.selection.operator_filters == () and b.model.rows == [('0', '3'), ('1', '11')]
        workspace.tabs.setCurrentWidget(a)
        assert a.model.rows == [('0', '12')] and a.dirty
        assert a.selection.operator_filters == selection.operator_filters
        assert a.selection.sort_types == selection.sort_types and a.table.pinned_sections == (0,)
    finally:
        documents = workspace.documents()
        workspace.close()
        workspace.heavy_executor.shutdown(wait=True)
        for document in documents:
            document.executor.shutdown(wait=True)
        workspace.deleteLater()

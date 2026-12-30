from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QWidget
from shiboken6 import isValid

from csv_workbench.accessibility import MAX_CELLS, AccessibleTableView, ViewAccessible
from csv_workbench.column_manager_ui import ColumnManagerDialog
from csv_workbench.core import Selection


@pytest.fixture
def manager():
    app = QApplication.instance() or QApplication(["column-manager-test", "-platform", "offscreen"])
    dialogs = []

    def create(headers, selection=None, **kwargs):
        dialog = ColumnManagerDialog(headers, selection or Selection(), **kwargs)
        dialogs.append(dialog)
        dialog.show()
        dialog.activateWindow()
        dialog.search.setFocus()
        app.processEvents()
        return dialog

    yield create
    for dialog in dialogs:
        if isValid(dialog):
            dialog.reject()
            dialog.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def matching_names(dialog):
    return [dialog.proxy.index(row, 0).data() for row in range(dialog.proxy.rowCount())]


def select_name(dialog, name, column=0):
    index = dialog.proxy.mapFromSource(dialog.model.index(dialog.model.names.index(name), column))
    assert index.isValid(), name
    dialog.table.setCurrentIndex(index)
    return index


def current_name(dialog):
    index = dialog.table.currentIndex()
    return index.siblingAtColumn(0).data() if index.isValid() else None


def set_checked(dialog, name, column, checked):
    return dialog.model.setData(
        dialog.model.index(dialog.model.names.index(name), column),
        Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked,
        Qt.ItemDataRole.CheckStateRole,
    )


def test_initial_noop_preserves_partial_order_visibility_and_pin_metadata(manager):
    selection = Selection(
        column_order=("extra",), visible_columns=("id", "note"),
        pinned_columns=("note", "extra"),
    )
    dialog = manager(["id", "note", "extra"], selection, current_column="note")
    assert dialog.model.names == ["extra", "id", "note"]
    assert current_name(dialog) == "note"
    assert dialog.selection_result() is selection
    dialog.apply_button.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.target_column is None
    assert dialog.selection_result() is selection


def test_validation_null_policy_and_sort_interpretation_are_independent(manager):
    selection = Selection(
        visible_columns=("id",), pinned_columns=("amount",),
        column_types=(("amount", "integer", False), ("date", "date", True)),
        sort_types=(("id", "number"), ("amount", "text")),
    )
    dialog = manager(["id", "amount", "date", "raw"], selection)
    model = dialog.model
    amount = model.names.index("amount")
    validation = model.index(amount, 1).data().casefold()
    assert "integer" in validation and "null" in validation
    assert "not allowed" in validation or "disallowed" in validation
    assert model.index(amount, 2).data().casefold() == "text"
    assert model.index(amount, 0).data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Unchecked
    assert model.index(amount, 3).data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
    assert model.index(0, 1).data().casefold().startswith("text")
    assert model.index(0, 2).data().casefold() == "number"
    assert model.index(3, 1).data().casefold().startswith("text")
    assert model.index(3, 2).data().casefold() == "text"
    assert not model.flags(model.index(amount, 1)) & Qt.ItemFlag.ItemIsEditable
    assert not model.flags(model.index(amount, 2)) & Qt.ItemFlag.ItemIsEditable
    assert dialog.selection_result() is selection


def test_unicode_search_matches_names_only_and_keeps_selected_name(manager):
    dialog = manager(
        ["Straße", "STRASSE total", "Имя", "Σύνολο", "amount"],
        Selection(column_types=(("amount", "integer", True),)),
        current_column="STRASSE total",
    )
    dialog.search.setText("strasse")
    assert matching_names(dialog) == ["Straße", "STRASSE total"]
    assert current_name(dialog) == "STRASSE total"
    dialog.search.setText("ИМЯ")
    assert matching_names(dialog) == ["Имя"]
    assert current_name(dialog) == "Имя"
    dialog.search.setText("σύνολο")
    assert matching_names(dialog) == ["Σύνολο"]
    dialog.search.setText("integer")
    assert matching_names(dialog) == []


def test_filtered_keyboard_reorder_swaps_matches_and_preserves_unmatched_positions(manager):
    selection = Selection(column_order=("match_a", "gap_a", "match_b", "gap_b", "match_c"))
    dialog = manager(list(selection.column_order), selection, current_column="match_b")
    dialog.search.setText("match_")
    assert current_name(dialog) == "match_b"
    QTest.keySequence(dialog.search, QKeySequence("Alt+Up"))
    assert dialog.model.names == ["match_b", "gap_a", "match_a", "gap_b", "match_c"]
    assert matching_names(dialog) == ["match_b", "match_a", "match_c"]
    assert current_name(dialog) == "match_b"
    assert not dialog.up_button.isEnabled() and dialog.down_button.isEnabled()
    dialog.table.setFocus()
    QTest.keySequence(dialog.table, QKeySequence("Alt+Down"))
    assert dialog.model.names == list(selection.column_order)
    assert current_name(dialog) == "match_b"
    assert dialog.selection_result() is selection


def test_move_buttons_follow_name_and_cannot_move_past_matching_edges(manager):
    dialog = manager(["first", "second", "third"], current_column="first")
    assert not dialog.up_button.isEnabled()
    dialog.down_button.click()
    assert dialog.model.names == ["second", "first", "third"]
    assert current_name(dialog) == "first"
    dialog.down_button.click()
    assert dialog.model.names == ["second", "third", "first"]
    assert current_name(dialog) == "first" and not dialog.down_button.isEnabled()
    dialog.down_button.click()
    assert dialog.model.names == ["second", "third", "first"]
    dialog.up_button.click()
    assert current_name(dialog) == "first" and dialog.model.names == ["second", "first", "third"]


def test_bulk_visibility_changes_only_matches_and_preserves_hidden_pins(manager):
    selection = Selection(visible_columns=("other",), pinned_columns=("match_b", "hidden"))
    dialog = manager(["match_a", "other", "match_b", "hidden"], selection)
    dialog.search.setText("match_")
    dialog.show_button.click()
    assert dialog.model.visible == {"match_a", "other", "match_b"}
    assert "hidden" not in dialog.model.visible
    assert dialog.selection_result().pinned_columns == selection.pinned_columns
    dialog.hide_button.click()
    assert dialog.model.visible == {"other"}
    assert dialog.selection_result() is selection


def test_bulk_hiding_last_visible_matches_is_rejected_atomically(manager):
    selection = Selection(visible_columns=("match_a", "match_b"))
    dialog = manager(["match_a", "other", "match_b"], selection)
    dialog.search.setText("match_")
    assert dialog.hide_button.isEnabled()
    dialog.hide_button.click()
    assert dialog.model.visible == {"match_a", "match_b"}
    assert dialog.notice.text() and "visible" in dialog.notice.text().casefold()
    assert dialog.selection_result() is selection


def test_single_checkbox_cannot_hide_last_visible_field(manager):
    selection = Selection(visible_columns=("only",))
    dialog = manager(["only", "hidden"], selection)
    assert not set_checked(dialog, "only", 0, False)
    assert dialog.model.visible == {"only"}
    assert dialog.notice.text() and dialog.selection_result() is selection
    assert set_checked(dialog, "hidden", 0, True)
    assert set_checked(dialog, "only", 0, False)
    assert dialog.model.visible == {"hidden"}
    assert dialog.apply_button.isEnabled()


@pytest.mark.parametrize("column", [0, 3])
def test_space_toggles_the_selected_visibility_or_pin_checkbox(manager, column):
    selection = Selection()
    dialog = manager(["id", "note"], selection)
    index = select_name(dialog, "note", column)
    initial = index.data(Qt.ItemDataRole.CheckStateRole)
    dialog.table.setFocus()
    QTest.keyClick(dialog.table, Qt.Key.Key_Space)
    assert index.data(Qt.ItemDataRole.CheckStateRole) != initial
    assert dialog.selection_result() is not selection
    QTest.keyClick(dialog.table, Qt.Key.Key_Space)
    assert index.data(Qt.ItemDataRole.CheckStateRole) == initial
    assert dialog.selection_result() is selection


def test_hiding_a_pin_and_pinning_a_hidden_field_remain_staged(manager):
    selection = Selection(pinned_columns=("note",))
    dialog = manager(["id", "note", "extra"], selection)
    assert set_checked(dialog, "note", 0, False)
    assert set_checked(dialog, "extra", 0, False)
    assert set_checked(dialog, "extra", 3, True)
    staged = dialog.selection_result()
    assert staged.visible_columns == ("id",)
    assert set(staged.pinned_columns) == {"note", "extra"}
    assert selection.visible_columns is None and selection.pinned_columns == ("note",)
    assert staged.column_order == selection.column_order


def test_layout_changes_preserve_filters_sorts_and_type_rules(manager):
    selection = Selection(
        filters=(("amount", "1"),), sort_column="amount", descending=True, match_any=True,
        extra_sort=(("id", False),), exact_filters=(("id", "not_equals", None),),
        column_types=(("amount", "integer", False),), sort_types=(("amount", "number"),),
    )
    dialog = manager(["id", "amount", "note"], selection)
    assert set_checked(dialog, "note", 0, False)
    assert set_checked(dialog, "amount", 3, True)
    select_name(dialog, "amount")
    dialog.up_button.click()
    actual, expected = asdict(dialog.selection_result()), asdict(selection)
    for key in ("visible_columns", "column_order", "pinned_columns"):
        actual.pop(key)
        expected.pop(key)
    assert actual == expected


def test_cancel_discards_all_staged_changes(manager):
    selection = Selection(column_order=("note",), pinned_columns=("id",))
    dialog = manager(["id", "note", "extra"], selection, current_column="id")
    assert set_checked(dialog, "extra", 0, False)
    assert set_checked(dialog, "extra", 3, True)
    dialog.up_button.click()
    assert dialog.selection_result() is not selection
    QTest.keyClick(dialog.search, Qt.Key.Key_Escape)
    assert dialog.result() == QDialog.DialogCode.Rejected and not dialog.isVisible()
    assert dialog.target_column is None and dialog.selection_result() is selection
    assert selection.column_order == ("note",) and selection.pinned_columns == ("id",)


@pytest.mark.parametrize("focus", ["search", "table"])
def test_enter_explicitly_reveals_hidden_target_and_keeps_its_pin(manager, focus):
    selection = Selection(visible_columns=("id",), pinned_columns=("note",))
    dialog = manager(["id", "note"], selection, current_column="note")
    dialog.search.setText("note")
    assert current_name(dialog) == "note"
    assert "show" in dialog.go_button.text().casefold() and "go" in dialog.go_button.text().casefold()
    assert dialog.model.visible == {"id"}
    widget = getattr(dialog, focus)
    widget.setFocus()
    QTest.keyClick(widget, Qt.Key.Key_Return)
    assert dialog.result() == QDialog.DialogCode.Accepted and not dialog.isVisible()
    assert dialog.target_column == "note"
    assert dialog.model.visible == {"id", "note"}
    assert dialog.selection_result().visible_columns is None
    assert dialog.selection_result().pinned_columns == ("note",)


def test_go_to_visible_field_accepts_without_forcing_layout_metadata(manager):
    selection = Selection(column_order=("note",))
    dialog = manager(["id", "note"], selection, current_column="id")
    assert "show" not in dialog.go_button.text().casefold()
    dialog.go_button.click()
    assert dialog.result() == QDialog.DialogCode.Accepted and dialog.target_column == "id"
    assert dialog.selection_result() is selection


def test_no_matches_disables_matching_controls_and_enter_does_not_accept(manager):
    dialog = manager(["id", "note"])
    dialog.search.setText("missing")
    assert dialog.proxy.rowCount() == 0
    for button in (dialog.go_button, dialog.show_button, dialog.hide_button,
                   dialog.up_button, dialog.down_button):
        assert not button.isEnabled()
    assert dialog.apply_button.isEnabled()
    QTest.keyClick(dialog.search, Qt.Key.Key_Return)
    assert dialog.isVisible() and dialog.target_column is None
    dialog.search.setText("note")
    assert current_name(dialog) == "note" and dialog.go_button.isEnabled()


def test_search_arrow_navigation_changes_target_without_leaving_query(manager):
    dialog = manager(["first", "second", "third"], current_column="first")
    assert dialog.search.hasFocus()
    QTest.keyClick(dialog.search, Qt.Key.Key_Down)
    assert current_name(dialog) == "second" and dialog.search.hasFocus()
    QTest.keyClick(dialog.search, Qt.Key.Key_Up)
    assert current_name(dialog) == "first" and dialog.search.hasFocus()


def test_ten_thousand_names_remain_virtual_and_never_schedule_data_work(manager, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Column metadata lookup attempted CSV data work")

    for function in ("read_page", "read_editable_page", "read_columns", "count_rows"):
        monkeypatch.setattr(f"csv_workbench.core.{function}", forbidden)
    monkeypatch.setattr(ThreadPoolExecutor, "submit", forbidden)
    headers = [f"column_{index:05}" for index in range(10_000)]
    dialog = manager(headers, Selection(pinned_columns=("column_09999",)))
    assert dialog.model.rowCount() == 10_000 and dialog.proxy.rowCount() == 10_000
    assert len(dialog.findChildren(QWidget)) < 100
    dialog.search.setText("COLUMN_09999")
    assert matching_names(dialog) == ["column_09999"]
    assert dialog.proxy.index(0, 3).data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
    dialog.search.setText("column_00")
    dialog.hide_button.click()
    assert len(dialog.model.visible) == 9_000
    assert len(dialog.findChildren(QWidget)) < 100


def test_empty_metadata_disables_actions_without_inventing_a_target(manager):
    dialog = manager([])
    assert dialog.model.rowCount() == dialog.proxy.rowCount() == 0
    assert not dialog.apply_button.isEnabled() and not dialog.go_button.isEnabled()
    assert dialog.target_column is None
    QTest.keyClick(dialog.search, Qt.Key.Key_Return)
    assert dialog.isVisible() and dialog.target_column is None


def test_large_metadata_accessibility_is_bounded_and_follows_proxy_identity(manager):
    dialog = manager([f"column_{index:05}" for index in range(10_000)])
    assert isinstance(dialog.table, AccessibleTableView)
    interface = ViewAccessible(dialog.table)
    assert 0 < interface.childCount() <= MAX_CELLS + 2
    assert len(interface.cells) < 10_000
    dialog.table.scrollToBottom()
    QApplication.processEvents()
    assert 0 < interface.childCount() <= MAX_CELLS + 2
    assert all(row > 9_900 for row, _ in interface.cells)
    dialog.search.setText("column_0999")
    dialog.select_name("column_09999")
    dialog.table.setFocus()
    QApplication.processEvents()
    focused = interface.focusChild()
    assert focused is not None
    token = focused.object()
    assert token.index.data() == "column_09999" and token.index.row() == 9
    dialog.move_column(-1)
    QApplication.processEvents()
    focused = interface.focusChild()
    assert focused is not None and focused.object() is not token
    assert focused.object().index.data() == "column_09999"
    assert focused.object().index.row() == 8
    assert interface.childCount() <= MAX_CELLS + 2

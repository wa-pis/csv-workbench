"""Presentation roles must never replace a cell's effective raw value."""

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QStyleOptionViewItem, QTableView

from csv_workbench.display_formats import MAX_LAYOUT_CHARS, MAX_WRAP_LINES, CellFormat
from csv_workbench.display_ui import DisplayDelegate, DisplayFormatDialog
from csv_workbench.ui import CsvTable, PageModel


@pytest.fixture
def app():
    return QApplication.instance() or QApplication(['display-model-test', '-platform', 'offscreen'])


@pytest.fixture
def model(app):
    model = PageModel()
    model.source_columns = ['amount', 'date', 'note']
    model.replace(model.source_columns, [
        ('001234.567', '2024-02-29', 'alpha\nbeta\ngamma\ndelta'),
        ('bad', '2024-02-30', 'text'),
        (None, '', ''),
        ('', None, 'NULL'),
    ], offset=1200, row_ids=(40, 41, 42, 43))
    model.source_view = model.editable = True
    model.display_formats = {
        'amount': CellFormat(kind='number', precision=2, grouping=True),
        'date': CellFormat(kind='date', date_format='DD/MM/YYYY'),
    }
    return model


def test_display_roles_format_numbers_dates_and_preserve_every_raw_value(model):
    original_rows = list(model.rows)
    amount, date = model.index(0, 0), model.index(0, 1)
    assert amount.data() == '1,234.57'
    assert date.data() == '29/02/2024'
    assert amount.data(Qt.ItemDataRole.EditRole) == '001234.567'
    assert date.data(Qt.ItemDataRole.EditRole) == '2024-02-29'
    assert model.cell_value(amount) == '001234.567'
    assert model.cell_value(date) == '2024-02-29'
    assert '001234.567' in amount.data(Qt.ItemDataRole.ToolTipRole)
    assert '2024-02-29' in date.data(Qt.ItemDataRole.ToolTipRole)
    assert model.rows == original_rows and not model.edits


def test_effective_patch_and_commit_keep_original_text_and_source_identity(model):
    target = model.index(0, 0)
    changes = []
    model.cellEdited.connect(lambda *args: changes.append(args))
    model.edits[(40, 0)] = '0009.995'
    assert target.data() == '10.00'
    assert target.data(Qt.ItemDataRole.EditRole) == '0009.995'
    assert model.setData(target, '02345.125')
    assert changes == [((40, 0), '0009.995', '02345.125')]
    assert model.edits[(40, 0)] == '02345.125'
    assert target.data() == '2,345.12'
    assert model.rows[0][0] == '001234.567'


def test_null_empty_and_invalid_text_keep_their_distinct_meaning(model):
    null, empty, invalid = model.index(2, 0), model.index(3, 0), model.index(1, 0)
    assert null.data() == 'NULL' and empty.data() == '""'
    assert null.data(Qt.ItemDataRole.EditRole) == empty.data(Qt.ItemDataRole.EditRole) == ''
    assert model.cell_value(null) is None and model.cell_value(empty) == ''
    assert 'missing' in null.data(Qt.ItemDataRole.ToolTipRole).lower()
    assert 'empty' in empty.data(Qt.ItemDataRole.ToolTipRole).lower()
    assert invalid.data() == 'bad' and model.cell_value(invalid) == 'bad'
    assert 'number' in invalid.data(Qt.ItemDataRole.ToolTipRole).lower()
    assert model.index(1, 1).data() == '2024-02-30'
    assert 'date' in model.index(1, 1).data(Qt.ItemDataRole.ToolTipRole).lower()


def test_validation_error_priority_survives_numeric_presentation(model):
    model.column_types = {'amount': ('integer', False)}
    target = model.index(0, 0)
    assert target.data() == '1,234.57'
    assert 'Expected integer' in target.data(Qt.ItemDataRole.ToolTipRole)
    assert target.data(Qt.ItemDataRole.BackgroundRole).color() == QColor('#ffd7d7')
    assert model.index(2, 0).data(Qt.ItemDataRole.BackgroundRole).color() == QColor('#ffd7d7')
    assert 'NULL is not allowed' in model.index(2, 0).data(Qt.ItemDataRole.ToolTipRole)


def test_clearing_presentation_restores_raw_display_without_touching_edits(model):
    model.edits[(40, 0)] = '0001.20'
    assert model.index(0, 0).data() == '1.20'
    model.display_formats = {}
    assert model.index(0, 0).data() == '0001.20'
    assert model.index(0, 1).data() == '2024-02-29'
    assert model.edits[(40, 0)] == '0001.20'
    assert model.headerData(0, Qt.Orientation.Horizontal) == 'amount'
    assert model.flags(model.index(0, 0)) & Qt.ItemFlag.ItemIsEditable


def test_delegate_caps_painted_text_and_wraps_only_configured_cells(model):
    raw = '<b>literal</b>\n' + 'x' * (MAX_LAYOUT_CHARS * 4)
    model.rows[0] = (*model.rows[0][:2], raw)
    model.display_formats['note'] = CellFormat(wrap=True)
    table = QTableView()
    table.setModel(model)
    delegate = DisplayDelegate(table)
    wrapped = QStyleOptionViewItem()
    delegate.initStyleOption(wrapped, model.index(0, 2))
    assert wrapped.features & QStyleOptionViewItem.ViewItemFeature.WrapText
    assert len(wrapped.text) <= MAX_LAYOUT_CHARS + 1 and wrapped.text.endswith('…')
    ordinary = QStyleOptionViewItem()
    delegate.initStyleOption(ordinary, model.index(0, 0))
    assert not ordinary.features & QStyleOptionViewItem.ViewItemFeature.WrapText
    assert ordinary.text == '1,234.57'
    assert model.index(0, 2).data(Qt.ItemDataRole.EditRole) == raw
    assert model.cell_value(model.index(0, 2)) == raw
    assert len(model.index(0, 2).data(Qt.ItemDataRole.ToolTipRole)) < MAX_LAYOUT_CHARS * 2 + 200
    table.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_dialog_stages_multiple_columns_with_plain_raw_and_formatted_previews(app):
    samples = {'amount': '001234.567', 'date': '2024-02-29', 'note': '<b>literal</b>\nsecond'}
    initial = (('amount', 'number', 2, False, 'YYYY-MM-DD', False),)
    dialog = DisplayFormatDialog(list(samples), initial,
                                 sample=lambda name: (True, samples[name]))
    try:
        assert dialog.raw_preview.text() == '001234.567'
        assert dialog.preview.text() == '1234.57'
        dialog.precision.setValue(3)
        dialog.grouping.setChecked(True)
        assert dialog.preview.text() == '1,234.567'
        dialog.column.setCurrentText('date')
        dialog.kind.setCurrentIndex(dialog.kind.findData('date'))
        dialog.date_format.setCurrentText('DD.MM.YYYY')
        assert dialog.preview.text() == '29.02.2024'
        assert not dialog.precision.isEnabled() and dialog.date_format.isEnabled()
        dialog.column.setCurrentText('note')
        dialog.wrap.setChecked(True)
        assert dialog.preview.text() == samples['note']
        for label in (dialog.raw_preview, dialog.preview, dialog.error):
            assert label.textFormat() == Qt.TextFormat.PlainText
        staged = {row[0]: row[1:] for row in dialog.rules()}
        assert staged['amount'] == ('number', 3, True, 'YYYY-MM-DD', False)
        assert staged['date'] == ('date', 2, False, 'DD.MM.YYYY', False)
        assert staged['note'] == ('raw', 2, False, 'YYYY-MM-DD', True)
        dialog.buttons.button(QDialogButtonBox.StandardButton.Reset).click()
        assert 'note' not in {row[0] for row in dialog.rules()}
        assert initial == (('amount', 'number', 2, False, 'YYYY-MM-DD', False),)
    finally:
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize('value,expected', [(None, 'NULL'), ('', '""'), ('bad', 'bad')])
def test_dialog_null_empty_invalid_preview_never_coerces_source(app, value, expected):
    dialog = DisplayFormatDialog(['value'], sample=lambda _: (True, value))
    try:
        dialog.kind.setCurrentIndex(dialog.kind.findData('number'))
        assert dialog.raw_preview.text() == expected
        assert dialog.preview.text() == expected
        assert bool(dialog.error.text()) is (value == 'bad')
    finally:
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_format_dialog_without_loaded_sample_does_not_invent_a_value(app):
    calls = []

    def unavailable(name):
        calls.append(name)
        return False, None

    dialog = DisplayFormatDialog(['hidden'], sample=unavailable)
    try:
        dialog.kind.setCurrentIndex(dialog.kind.findData('number'))
        assert dialog.raw_preview.text() == 'No loaded sample'
        assert dialog.preview.text() == '—' and not dialog.error.text()
        assert calls and set(calls) == {'hidden'}
    finally:
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_ten_thousand_headers_and_buffered_rows_resize_using_metadata_only(app, monkeypatch):
    model = PageModel()
    headers = [f'column_{index:05}' for index in range(10_000)]
    row = ('unchanged',) * len(headers)
    model.replace(headers, [row] * 600)
    model.display_formats = {headers[-1]: CellFormat(wrap=True)}
    table = CsvTable(model)
    compact = table.verticalHeader().defaultSectionSize()

    def forbidden(*args, **kwargs):
        pytest.fail('A display layout read cell values or expanded every row from contents')

    monkeypatch.setattr(model, 'cell_value', forbidden)
    monkeypatch.setattr(table, 'resizeRowsToContents', forbidden)
    monkeypatch.setattr(table.pinned, 'resizeRowsToContents', forbidden)
    table.more_rows = forbidden
    try:
        table.refresh_display_layout()
        for _ in range(3):
            app.processEvents()
        wrapped = table.verticalHeader().defaultSectionSize()
        assert compact < wrapped <= (table.fontMetrics().lineSpacing() + 2) * MAX_WRAP_LINES + 12
        assert table.pinned.verticalHeader().defaultSectionSize() == wrapped
        assert model.rowCount() == 600 and model.columnCount() == 10_000
        assert all(table.rowHeight(index) == wrapped for index in (0, 300, 599))
        table.setColumnHidden(len(headers) - 1, True)
        table.refresh_display_layout()
        for _ in range(3):
            app.processEvents()
        assert table.verticalHeader().defaultSectionSize() == compact
    finally:
        table.close()
        table.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

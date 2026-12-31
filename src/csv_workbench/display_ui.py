"""Display-only column preferences and bounded table text layout."""

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QSpinBox,
    QStyleOptionViewItem,
    QVBoxLayout,
)
from shiboken6 import isValid

from csv_workbench.completion_ui import CompletionDelegate
from csv_workbench.display_formats import (
    DATE_FORMATS,
    DISPLAY_KINDS,
    MAX_LAYOUT_CHARS,
    MAX_PRECISION,
    MAX_WRAP_LINES,
    CellFormat,
    display_formats,
    format_cell,
    parse_display_formats,
)

MAX_LAYOUT_ROWS = 600
PREVIEW_CHARS = 256


def clipped(text, maximum):
    return text if len(text) <= maximum else text[:maximum] + "…"


class DisplayDelegate(CompletionDelegate):
    """Keep the existing raw-value editor while limiting painted text only."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        model = index.model()
        headers = getattr(model, "headers", ())
        spec = (getattr(model, "display_formats", {}).get(headers[index.column()])
                if index.isValid() and index.column() < len(headers) else None)
        flag = QStyleOptionViewItem.ViewItemFeature.WrapText
        if spec is not None and spec.wrap:
            option.features |= flag
        else:
            option.features &= ~flag
        option.text = clipped(option.text, MAX_LAYOUT_CHARS)


class DisplayLayout(QObject):
    """Use metadata-only fixed-height wrapping, never sizeHint/data scans."""

    def __init__(self, table):
        super().__init__(table)
        self.table = table
        self.height = None
        self.refreshing = False
        self.stopping = False
        self.timer = QTimer(self, interval=0, singleShot=True)
        self.timer.timeout.connect(self.refresh)
        model = table.model()
        model.modelReset.connect(self.schedule)
        model.rowsInserted.connect(self.schedule)
        model.rowsRemoved.connect(self.schedule)
        model.destroyed.connect(self.stop)
        table.destroyed.connect(self.stop)
        if application := QApplication.instance():
            application.aboutToQuit.connect(self.stop)
        for view in (table, table.pinned):
            view.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
            view.installEventFilter(self)
            view.viewport().installEventFilter(self)
            view.horizontalHeader().geometriesChanged.connect(self.schedule)
        self.schedule()

    def schedule(self, *_):
        if (not self.refreshing and not self.stopping and isValid(self.timer)
                and isValid(self.table)):
            self.timer.start()

    def stop(self, *_):
        self.stopping = True
        if isValid(self.timer):
            self.timer.stop()

    def eventFilter(self, watched, event):
        if watched is self.table and event.type() in (QEvent.Type.Close, QEvent.Type.DeferredDelete):
            self.stop()
        elif watched is self.table and event.type() == QEvent.Type.Show:
            self.stopping = False
        if event.type() in (QEvent.Type.Show, QEvent.Type.Resize, QEvent.Type.FontChange):
            self.schedule()
        return super().eventFilter(watched, event)

    def refresh(self):
        if isValid(self.timer):
            self.timer.stop()
        if (self.refreshing or self.stopping or not isValid(self.table)
                or not isValid(self.table.pinned)):
            return
        table, model = self.table, self.table.model()
        if model is None or not isValid(model):
            return
        formats = getattr(model, "display_formats", {})
        wrapped = any(
            spec.wrap and not table.isColumnHidden(column)
            for column, name in enumerate(getattr(model, "headers", ()))
            if (spec := formats.get(name)) is not None
        )
        line = table.fontMetrics().lineSpacing()
        height = max(23, line * (MAX_WRAP_LINES if wrapped else 1) + 6)
        if self.height == height and all(
            view.verticalHeader().defaultSectionSize() == height for view in (table, table.pinned)
        ):
            table.viewport().update()
            table.pinned.viewport().update()
            return
        row = table.rowAt(0)
        row = max(0, row)
        pixel = table.rowViewportPosition(row) if model.rowCount() else 0
        horizontal = table.horizontalScrollBar().value()
        old_active = getattr(table, "format_layout_active", False)
        self.refreshing = table.format_layout_active = True
        try:
            for view in (table, table.pinned):
                view.verticalHeader().setDefaultSectionSize(height)
                for index in range(min(model.rowCount(), MAX_LAYOUT_ROWS)):
                    if view.rowHeight(index) != height:
                        view.setRowHeight(index, height)
                # Default section resizing need not update a hidden header's
                # scroll range synchronously. Restore the anchor only after
                # both views can represent its new pixel position.
                view.updateGeometries()
            self.height = height
            if model.rowCount():
                bar = table.verticalScrollBar()
                bar.setValue(bar.value() + table.rowViewportPosition(row) - pixel)
            table.horizontalScrollBar().setValue(horizontal)
            table.pinned.verticalScrollBar().setValue(table.verticalScrollBar().value())
            table.viewport().update()
            table.pinned.viewport().update()
        finally:
            table.format_layout_active = old_active
            self.refreshing = False


class DisplayFormatDialog(QDialog):
    """Stage per-column preferences; sampling only reads an already loaded cell."""

    def __init__(self, headers, rules=(), *, column=None, sample=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Column Display Format")
        self.setMinimumWidth(440)
        self._rules = display_formats(rules)
        self._sample = sample
        self._current = None
        self.column = QComboBox()
        self.column.setObjectName("displayColumn")
        self.column.addItems(list(headers))
        self.kind = QComboBox()
        self.kind.setObjectName("displayKind")
        for kind, label in zip(DISPLAY_KINDS, ("Raw text", "Integer", "Number", "Date"), strict=True):
            self.kind.addItem(label, kind)
        self.precision = QSpinBox()
        self.precision.setObjectName("displayPrecision")
        self.precision.setRange(0, MAX_PRECISION)
        self.precision.setValue(2)
        self.grouping = QCheckBox("Group thousands with commas")
        self.date_format = QComboBox()
        self.date_format.setObjectName("displayDateFormat")
        self.date_format.addItems(DATE_FORMATS)
        self.wrap = QCheckBox(f"Wrap text (at most {MAX_WRAP_LINES} lines)")
        self.raw_preview, self.preview, self.error = QLabel(), QLabel(), QLabel()
        for widget, name in ((self.raw_preview, "rawPreview"), (self.preview, "formattedPreview"),
                             (self.error, "displayError")):
            widget.setObjectName(name)
            widget.setTextFormat(Qt.TextFormat.PlainText)
            widget.setWordWrap(True)
            widget.setMaximumHeight(widget.fontMetrics().lineSpacing() * 4 + 8)
        self.error.setStyleSheet("color: #b00020")
        help_text = QLabel(
            "Changes presentation only. Editing, copy, filters, sorting, Save and export retain "
            "raw values. Number rounding is half-even with a dot decimal separator; dates "
            "require YYYY-MM-DD source values. Wrapped rows have a fixed three-line height."
        )
        help_text.setTextFormat(Qt.TextFormat.PlainText)
        help_text.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Column", self.column)
        form.addRow("Display as", self.kind)
        form.addRow("Decimal places", self.precision)
        form.addRow(self.grouping)
        form.addRow("Date format", self.date_format)
        form.addRow(self.wrap)
        form.addRow("Raw sample", self.raw_preview)
        form.addRow("Displayed sample", self.preview)
        form.addRow(self.error)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Reset
            | QDialogButtonBox.StandardButton.Cancel,
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.accept)
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).setDefault(True)
        self.buttons.button(QDialogButtonBox.StandardButton.Reset).clicked.connect(self.reset_current)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(help_text)
        layout.addLayout(form)
        layout.addWidget(self.buttons)
        if column in headers:
            self.column.setCurrentText(column)
        self._current = self.column.currentText() or None
        self._load_current()
        self.column.currentIndexChanged.connect(self.change_column)
        self.kind.currentIndexChanged.connect(self.changed)
        self.precision.valueChanged.connect(self.changed)
        self.grouping.toggled.connect(self.changed)
        self.date_format.currentIndexChanged.connect(self.changed)
        self.wrap.toggled.connect(self.changed)
        available = self._current is not None
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).setEnabled(available)
        self.buttons.button(QDialogButtonBox.StandardButton.Reset).setEnabled(available)

    def spec(self):
        return CellFormat(self.kind.currentData(), self.precision.value(), self.grouping.isChecked(),
                          self.date_format.currentText(), self.wrap.isChecked())

    def _store_current(self):
        if self._current is not None:
            value = self.spec()
            if value == CellFormat():
                self._rules.pop(self._current, None)
            else:
                self._rules[self._current] = value

    def _load_current(self):
        spec = self._rules.get(self._current, CellFormat())
        with (QSignalBlocker(self.kind), QSignalBlocker(self.precision), QSignalBlocker(self.grouping),
              QSignalBlocker(self.date_format), QSignalBlocker(self.wrap)):
            self.kind.setCurrentIndex(self.kind.findData(spec.kind))
            self.precision.setValue(spec.precision)
            self.grouping.setChecked(spec.grouping)
            self.date_format.setCurrentText(spec.date_format)
            self.wrap.setChecked(spec.wrap)
        self.changed()

    def change_column(self, *_):
        self._store_current()
        self._current = self.column.currentText() or None
        self._load_current()

    def reset_current(self):
        self._rules.pop(self._current, None)
        self._load_current()

    def rules(self):
        self._store_current()
        return parse_display_formats(tuple(
            (name, spec.kind, spec.precision, spec.grouping, spec.date_format, spec.wrap)
            for name, spec in self._rules.items()
        ))

    def changed(self, *_):
        spec = self.spec()
        self.precision.setEnabled(spec.kind == "number")
        self.grouping.setEnabled(spec.kind in {"integer", "number"})
        self.date_format.setEnabled(spec.kind == "date")
        available, value = ((False, None) if self._sample is None or self._current is None
                            else self._sample(self._current))
        if not available:
            self.raw_preview.setText("No loaded sample")
            self.preview.setText("—")
            self.error.clear()
            return
        raw, rendered = format_cell(value), format_cell(value, spec)
        self.raw_preview.setText(clipped(raw.text, PREVIEW_CHARS))
        self.preview.setText(clipped(rendered.text, PREVIEW_CHARS))
        self.raw_preview.setToolTip("NULL (missing value)" if value is None else (
            'Empty string ("")' if value == "" else "Raw cell value; edits retain the full value."
        ))
        self.error.setText(rendered.error or "")

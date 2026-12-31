"""Bounded full-view chart dock, painter and cancellable background controller.

Charts use Qt's raster painter so standalone builds need no optional Qt Charts
module. The painter consumes a completed bounded summary, never source rows.
"""

from concurrent.futures import CancelledError
from html import escape
from math import isfinite
from pathlib import Path

import duckdb
from PySide6.QtCore import QEvent, QRect, QSaveFile, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDockWidget,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from csv_workbench.core import file_revision
from csv_workbench.profile_ui import filter_state

MAX_POINTS = 1000
MAX_LABEL = 256
MAX_EXPORT_SIDE = 4096


def chart_csv_view(*args, **kwargs):
    from csv_workbench.charts import chart_csv_view as calculate

    return calculate(*args, **kwargs)


def _short(value, limit=MAX_LABEL):
    value = str(value)
    return value if len(value) <= limit else value[:limit] + '…'


def _settings(**kwargs):
    from csv_workbench.chart_settings import ChartSettings

    return ChartSettings(**kwargs)


def _caption(result):
    """Keep the complete scope/reduction warning in both screen and PNG output."""
    precision = 'Exact counts' if result.exact else 'Approximate DOUBLE numeric aggregates'
    reduced = (f' Reduced: top {len(result.points):,} of {result.groups:,} groups by count; '
               f'omitted {result.omitted_groups:,} groups / {result.omitted_rows:,} rows.'
               if result.omitted_groups else f' All {result.groups:,} groups/bins shown.')
    return (f'Entire current CSV view, including unsaved edits. {precision}. '
            f'Rows {result.rows:,}; included {result.included:,}. '
            f'X exclusions: NULL {result.nulls:,}, empty {result.empty:,}, invalid {result.invalid:,}. '
            f'Y exclusions: NULL {result.y_nulls:,}, empty {result.y_empty:,}, invalid {result.y_invalid:,}.'
            + reduced + ' Ordered categorical X positions; spacing does not represent numeric/date intervals. '
            + _short(result.note, 512))


def _caption_height(width, result):
    if result is None:
        return 0
    metrics = QFontMetrics(QFont('Sans Serif', 9))
    return metrics.boundingRect(QRect(0, 0, max(1, width - 32), 10000),
                                int(Qt.TextFlag.TextWordWrap), _caption(result)).height() + 8


class ChartCanvas(QWidget):
    """One widget paints at most 1,000 aggregated points, with at most ten labels."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.result = None
        self.setMinimumSize(320, 240)
        self.setAccessibleName('Current CSV view chart')
        self.setAccessibleDescription('Aggregated chart; the accompanying status describes exclusions and reduction.')

    def set_result(self, result):
        if result is not None:
            if len(result.points) > MAX_POINTS:
                raise ValueError('A chart may display at most 1,000 groups or bins.')
            if any(point.value is not None and not isfinite(point.value) for point in result.points):
                raise ValueError('Chart coordinates must be finite.')
        self.result = result
        self.setMinimumHeight(max(240, 210 + _caption_height(max(320, self.width()), result)))
        self.update()

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            if self.result is not None and self.result.points and self.width() > 102:
                left, right = 78, self.width() - 24
                index = int((event.pos().x() - left) * len(self.result.points) / (right - left))
                bottom = self.height() - _caption_height(self.width(), self.result) - 75
                if 0 <= index < len(self.result.points) and 50 <= event.pos().y() <= bottom:
                    point = self.result.points[index]
                    text = (f'Group: {_short(point.label)}\nValue: {_short(point.value_text)}'
                            f'\nRows in group: {point.rows:,}')
                    QToolTip.showText(event.globalPos(), '<qt>' + escape(text).replace('\n', '<br>') + '</qt>', self)
                    return True
            QToolTip.hideText()
            return True
        return super().event(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.result is not None:
            self.setMinimumHeight(max(240, 210 + _caption_height(max(320, self.width()), self.result)))

    def paintEvent(self, event):
        painter = QPainter(self)
        self.paint_chart(painter, self.width(), self.height(), self.result)

    @staticmethod
    def paint_chart(painter, width, height, result):
        """Draw a complete chart without allocating a graphics object per row."""
        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.fillRect(0, 0, width, height, QColor('#ffffff'))
            painter.setFont(QFont('Sans Serif', 9))
            painter.setPen(QColor('#20252b'))
            if result is None:
                painter.drawText(16, 28, 'Calculate a chart for the entire current CSV view.')
                return
            if len(result.points) > MAX_POINTS:
                raise ValueError('A chart may display at most 1,000 groups or bins.')
            settings = result.settings
            title = f'{settings.kind.title()}: {settings.x}'
            if settings.aggregate != 'count' and settings.y:
                title += f' / {settings.aggregate}({settings.y})'
            else:
                title += ' / count'
            metrics = QFontMetrics(painter.font())
            painter.drawText(16, 24, metrics.elidedText(_short(title), Qt.TextElideMode.ElideRight, max(1, width - 32)))
            caption = _caption(result)
            caption_height = _caption_height(width, result)
            painter.drawText(16, height - caption_height - 8, width - 32, caption_height,
                             int(Qt.TextFlag.TextWordWrap), caption)
            left, right, top, bottom = (78, max(79, width - 24), 50,
                                        max(51, height - caption_height - 75))
            painter.setPen(QColor('#9aa3ae'))
            painter.drawLine(left, top, left, bottom)
            painter.drawLine(left, bottom, right, bottom)
            points = result.points
            if not points:
                painter.setPen(QColor('#20252b'))
                painter.drawText(left + 8, top + 24, 'No plottable values in this view.')
                return
            values = [point.value for point in points]
            finite_values = [value for value in values if value is not None]
            if not finite_values:
                painter.drawText(left + 8, top + 24, 'No valid numeric values to plot.')
                return
            if any(not isfinite(value) for value in finite_values):
                raise ValueError('Chart coordinates must be finite.')
            minimum, maximum = min(0.0, min(finite_values)), max(0.0, max(finite_values))
            if maximum == minimum:
                maximum = minimum + 1.0
            # Normalize each end separately: maximum-minimum can overflow even
            # when all coordinates are finite doubles.
            magnitude = max(abs(minimum), abs(maximum), 1.0)
            low, high = minimum / magnitude, maximum / magnitude
            span = high - low
            def py(value):
                return bottom - (value / magnitude - low) / span * (bottom - top)
            zero = py(0)
            for tick in range(5):
                fraction = tick / 4
                y = bottom - fraction * (bottom - top)
                value = ((1 - fraction) * low + fraction * high) * magnitude
                painter.setPen(QColor('#e5e9ef'))
                painter.drawLine(left, int(y), right, int(y))
                painter.setPen(QColor('#4a5564'))
                painter.drawText(2, int(y) - 7, left - 8, 18,
                                 int(Qt.AlignmentFlag.AlignRight), f'{value:.5g}')
            step = (right - left) / len(points)
            line = settings.kind == 'line'
            painter.setPen(QPen(QColor('#2874b8'), 2))
            previous = None
            for index, value in enumerate(values):
                if value is None:
                    previous = None
                    continue
                x = left + (index + 0.5) * step
                y = py(value)
                if line:
                    if previous is not None:
                        painter.drawLine(previous[0], previous[1], int(x), int(y))
                    if len(points) <= 64:
                        painter.setBrush(QColor('#2874b8'))
                        painter.drawEllipse(int(x) - 2, int(y) - 2, 4, 4)
                    previous = int(x), int(y)
                else:
                    painter.fillRect(int(left + index * step), int(min(y, zero)),
                                     max(1, int(step * 0.84)), max(1, int(abs(y - zero))),
                                     QColor('#2874b8'))
            painter.setPen(QColor('#4a5564'))
            tick_indices = sorted({round(i * (len(points) - 1) / min(9, max(1, len(points) - 1)))
                                   for i in range(min(10, len(points)))})
            for index in tick_indices:
                text = metrics.elidedText(_short(points[index].label, 64), Qt.TextElideMode.ElideRight, 100)
                x = int(left + (index + 0.5) * step)
                painter.save()
                painter.translate(x, bottom + 12)
                painter.rotate(35)
                painter.drawText(0, 0, text)
                painter.restore()
        finally:
            painter.restore()


def export_chart_png(destination, result, *, size=None):
    """Atomically publish a complete bounded chart raster as PNG."""
    size = size or QSize(1600, 1000)
    destination = Path(destination)
    if destination.suffix.lower() != '.png':
        raise ValueError('Choose a .png destination.')
    if (not 320 <= size.width() <= MAX_EXPORT_SIDE
            or not 240 <= size.height() <= MAX_EXPORT_SIDE):
        raise ValueError('Chart PNG dimensions must be between 320×240 and 4096×4096.')
    if result is None:
        raise ValueError('Calculate a current chart before exporting PNG.')
    if len(result.points) > MAX_POINTS or any(point.value is not None and not isfinite(point.value) for point in result.points):
        raise ValueError('A chart requires at most 1,000 finite coordinates.')
    if size.height() < 210 + _caption_height(size.width(), result):
        raise ValueError('Choose a taller chart PNG so the full scope and exclusion caption fits.')
    image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
    if image.isNull():
        raise OSError('Cannot allocate the chart PNG image.')
    painter = QPainter(image)
    try:
        ChartCanvas.paint_chart(painter, size.width(), size.height(), result)
    finally:
        painter.end()
    output = QSaveFile(str(destination))
    if not output.open(QSaveFile.OpenModeFlag.WriteOnly):
        raise OSError(output.errorString())
    try:
        if not image.save(output, 'PNG'):
            raise OSError('Cannot encode the chart PNG.')
        if not output.commit():
            raise OSError(output.errorString())
    finally:
        if output.isOpen():
            output.cancelWriting()


class ChartDock(QDockWidget):
    closed_by_user = Signal()
    configuration_changed = Signal()

    def __init__(self, parent):
        super().__init__('Chart Current CSV View', parent)
        self.setObjectName('csvViewChart')
        body = QWidget(self)
        layout = QVBoxLayout(body)
        form = QFormLayout()
        self.kind, self.x, self.x_type, self.aggregate, self.y = (QComboBox() for _ in range(5))
        for value in ('bar', 'line', 'histogram'):
            self.kind.addItem(value.title(), value)
        for value in ('text', 'integer', 'number', 'date'):
            self.x_type.addItem(value.title(), value)
        for value in ('count', 'sum', 'average', 'min', 'max'):
            self.aggregate.addItem(value.title(), value)
        for label, control in (('Chart', self.kind), ('Group / X column', self.x),
                               ('X interpretation', self.x_type), ('Aggregation', self.aggregate),
                               ('Numeric Y column', self.y)):
            control.setAccessibleName(label)
            control.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            control.setMinimumContentsLength(8)
            form.addRow(label, control)
            control.currentIndexChanged.connect(self._changed)
        self.top = QCheckBox('Explicitly keep only the top 1,000 groups by count')
        self.top.toggled.connect(self._changed)
        form.addRow(self.top)
        layout.addLayout(form)
        controls = QHBoxLayout()
        self.refresh = QPushButton('Calculate')
        self.stop = QPushButton('Cancel calculation')
        self.export = QPushButton('Export PNG…')
        close = QPushButton('Close')
        for button in (self.refresh, self.stop, self.export, close):
            controls.addWidget(button)
        close.clicked.connect(self.close)
        layout.addLayout(controls)
        self.scope = QLabel('Entire current CSV view, including unloaded rows and unsaved edits')
        self.status = QLabel('Choose columns, then Calculate.')
        self.summary = QLabel()
        for label in (self.scope, self.status, self.summary):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(label)
        self.canvas = ChartCanvas()
        layout.addWidget(self.canvas, 1)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        self.setWidget(scroll)
        self.setMinimumWidth(360)
        self.stop.setEnabled(False)
        self.export.setEnabled(False)
        self.update_controls()

    def _changed(self, *_):
        self.update_controls()
        self.configuration_changed.emit()

    def update_controls(self):
        histogram = self.kind.currentData() == 'histogram'
        self.aggregate.setEnabled(not histogram)
        self.y.setEnabled(not histogram and self.aggregate.currentData() != 'count')
        self.top.setEnabled(not histogram)

    def closeEvent(self, event):
        self.closed_by_user.emit()
        super().closeEvent(event)

    def set_columns(self, columns):
        for control in (self.x, self.y):
            current = control.currentData()
            with QSignalBlocker(control):
                control.clear()
                for name in columns:
                    control.addItem(_short(name), name)
                control.setCurrentIndex(max(0, control.findData(current)))

    def settings(self):
        histogram = self.kind.currentData() == 'histogram'
        return _settings(kind=self.kind.currentData(), x=self.x.currentData(),
                         x_type=self.x_type.currentData(),
                         aggregate='count' if histogram else self.aggregate.currentData(),
                         y=None if histogram or self.aggregate.currentData() == 'count' else self.y.currentData(),
                         reduction='error' if histogram or not self.top.isChecked() else 'top')

    def set_settings(self, settings):
        controls = (self.kind, self.x, self.x_type, self.aggregate, self.y, self.top)
        blockers = [QSignalBlocker(control) for control in controls]
        try:
            for control, value in ((self.kind, settings.kind), (self.x, settings.x),
                                   (self.x_type, settings.x_type), (self.aggregate, settings.aggregate),
                                   (self.y, settings.y)):
                index = control.findData(value)
                if index >= 0:
                    control.setCurrentIndex(index)
            self.top.setChecked(settings.reduction == 'top')
        finally:
            del blockers
        self.update_controls()

    def clear(self, message):
        self.status.setText(message)
        self.summary.clear()
        self.canvas.set_result(None)
        self.export.setEnabled(False)

    def display(self, result):
        self.canvas.set_result(result)
        self.status.setText('Complete — entire current view' + ('; reduced groups' if result.omitted_groups else ''))
        self.summary.setText(_caption(result))


class ChartController:
    """Own one document's bounded result and cancellable scheduler request."""

    def __init__(self, document):
        self.document = document
        self.dock = self.result = self.accepted_key = self.request = None
        self.settings = None
        self.generation = 0
        self.closed = False
        self.context = None

    def ready(self):
        doc = self.document
        return (not self.closed and doc.path is not None and doc.distinct is None
                and not doc.source_changed and not any((doc.view_job, doc.save_job, doc.export_job,
                                                       doc.range_job, doc.review_job)))

    def current_key(self, settings):
        doc = self.document
        if self.closed or doc.path is None or doc.distinct is not None:
            raise ValueError('Choose a normal CSV view to chart.')
        from csv_workbench.chart_settings import chart_columns
        if missing := chart_columns(settings).difference(doc.source_headers):
            raise ValueError(f'Unknown chart column: {min(missing)}')
        if doc.source_changed or file_revision(doc.path) != doc.revision:
            raise ValueError('The source CSV changed. Reload before calculating a chart.')
        base = Path(doc.source_snapshot.name) / 'source.csv' if doc.source_snapshot else doc.path
        edits = doc.model.edits
        return (str(doc.path.resolve()), doc.revision, str(base), file_revision(base), doc.csv_format,
                filter_state(doc.selection), str(edits.store.path), tuple(edits.versions), edits.count,
                tuple(doc.source_headers), doc.selection.chart_settings, settings)

    def stored_settings(self):
        from csv_workbench.chart_settings import chart_settings
        return chart_settings(self.document.selection.chart_settings)

    def show(self, column=None):
        if not self.ready():
            return
        if self.dock is None:
            self.dock = ChartDock(self.document)
            self.document.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
            self.dock.refresh.clicked.connect(self.start)
            self.dock.stop.clicked.connect(self.stop)
            self.dock.export.clicked.connect(self.export)
            self.dock.closed_by_user.connect(self.stop)
            self.dock.configuration_changed.connect(self.configuration_changed)
        self.dock.set_columns(self.document.source_headers)
        self.context = (str(self.document.path), tuple(self.document.source_headers))
        stored = self.stored_settings()
        if stored is not None:
            self.dock.set_settings(stored)
        elif column is not None or self.settings is None:
            self.dock.set_settings(_settings(x=column or self.document.source_headers[0]))
        self.dock.show()
        self.dock.raise_()
        self.update_actions()

    def configuration_changed(self):
        self.invalidate('Chart settings changed. Calculate to apply them.')
        self.document.update_status()

    def detach(self):
        self.generation += 1
        job = self.document.chart_job
        if job is not None:
            job[0].cancel()
            job[1].cancel()
            self.document.chart_job = None
        self.request = None

    def invalidate(self, message='View changed. Calculate a current chart.', *, clear_cache=False):
        self.detach()
        self.result = self.accepted_key = None
        if self.dock is not None:
            self.dock.clear(message)
            self.update_actions()

    def stop(self):
        if self.document.chart_job is not None:
            self.detach()
            self.result = self.accepted_key = None
            if self.dock is not None:
                self.dock.clear('Calculation cancelled — Calculate to retry.')
        self.update_actions()
        self.document.update_status()

    def start(self, *_):
        if self.dock is None or not self.ready():
            return
        self.detach()
        self.result = self.accepted_key = None
        self.dock.clear('Preparing a chart over the entire current CSV view…')
        try:
            settings = self.dock.settings()
            key = self.current_key(settings)
        except (OSError, ValueError) as error:
            self.dock.status.setText(str(error))
            self.update_actions()
            return
        self.settings = settings
        doc = self.document
        # Preferences are metadata, not data edits or history commands.
        if not doc.set_chart_settings(settings):
            self.update_actions()
            return
        key = self.current_key(settings)
        path, revision, selection, fmt = doc.path, doc.revision, doc.selection, doc.csv_format
        snapshot, edits = doc.source_snapshot, doc.model.edits.copy()
        def calculate(*, cancel):
            cancel.check()
            if file_revision(path) != revision:
                raise ValueError('The source CSV changed. Reload before charting.')
            base = Path(snapshot.name) / 'source.csv' if snapshot else path
            value = chart_csv_view(base, selection, edits, settings,
                                   fmt=fmt, cancel=cancel, document=path)
            cancel.check()
            if file_revision(path) != revision:
                raise ValueError('The source CSV changed. Reload before charting.')
            return value
        self.request = self.generation, key
        doc.chart_job = doc.submit(calculate)
        doc.poll.start()
        self.update_actions()
        doc.update_status()

    def collect(self, token, future):
        request, self.request = self.request, None
        if self.closed or request is None or request[0] != self.generation:
            return
        generation, key = request
        try:
            if key != self.current_key(self.settings):
                self.invalidate()
                return
            value = future.result()
            token.check()
            if generation != self.generation or key != self.current_key(self.settings):
                return
            self.dock.display(value)
            self.result, self.accepted_key = value, key
        except CancelledError:
            if generation == self.generation and self.dock is not None:
                self.dock.clear('Calculation cancelled — Calculate to retry.')
        except (duckdb.Error, OSError, ValueError, RuntimeError) as error:
            try:
                current = key == self.current_key(self.settings)
            except (OSError, ValueError):
                current = False
            if generation == self.generation and current and self.dock is not None:
                self.dock.clear(_short(error, 2048))
        self.update_actions()

    def sync(self):
        if self.closed or self.dock is None:
            return
        columns = tuple(self.document.source_headers)
        context = (str(self.document.path), columns)
        stored = self.stored_settings()
        if self.context != context:
            self.context = context
            self.dock.set_columns(columns)
            self.dock.set_settings(stored or _settings(x=columns[0] if columns else ''))
        if self.settings is not None and stored != self.settings:
            self.invalidate('Chart preferences changed. Calculate to refresh.')
            self.settings = stored
            if stored is not None:
                self.dock.set_settings(stored)
        if self.settings is not None:
            try:
                key = self.current_key(self.settings)
            except (OSError, ValueError) as error:
                self.invalidate(str(error))
            else:
                old = self.request[1] if self.request is not None else self.accepted_key
                if old is not None and old != key:
                    self.invalidate()
        self.update_actions()

    def update_actions(self):
        if self.dock is None:
            return
        active = self.document.chart_job
        ready = self.ready()
        self.dock.refresh.setEnabled(ready)
        for control in (self.dock.kind, self.dock.x, self.dock.x_type):
            control.setEnabled(ready)
        self.dock.aggregate.setEnabled(ready and self.dock.kind.currentData() != 'histogram')
        self.dock.y.setEnabled(ready and self.dock.kind.currentData() != 'histogram'
                              and self.dock.aggregate.currentData() != 'count')
        self.dock.top.setEnabled(ready and self.dock.kind.currentData() != 'histogram')
        self.dock.stop.setEnabled(active is not None)
        self.dock.export.setEnabled(ready and active is None and self.result is not None)
        if active is not None and not active[1].running() and not active[1].done() and not active[0].cancelled:
            self.dock.status.setText('Queued for a full-view chart…')
        elif (active is not None and active[1].running()
              and self.dock.status.text().startswith('Queued')):
            self.dock.status.setText('Calculating a chart over the entire current CSV view…')

    def export(self, *_):
        if self.result is None or self.accepted_key is None or not self.ready():
            return
        try:
            if self.accepted_key != self.current_key(self.settings):
                self.invalidate()
                return
            name, _ = QFileDialog.getSaveFileName(self.document, 'Export Chart PNG', '', 'PNG image (*.png)')
            if not name:
                return
            # A native file dialog can permit application changes; recheck after.
            if self.result is None or self.accepted_key != self.current_key(self.settings):
                self.invalidate()
                return
            destination = Path(name)
            workspace = self.document.workspace
            if workspace is not None and workspace.destination_busy(destination, except_document=self.document):
                raise ValueError('The destination belongs to another open CSV or active write.')
            documents = [self.document]
            if workspace is not None:
                documents.extend(doc for doc in workspace.documents() if doc is not self.document)
            sources = []
            if workspace is not None:
                sources.extend(target for tab in workspace.tab_widgets()
                               if (target := getattr(tab, 'write_destination', None)) is not None)
            for doc in documents:
                sources.extend(source for source in (doc.path, doc.write_destination) if source is not None)
                if doc.source_snapshot is not None:
                    sources.append(Path(doc.source_snapshot.name) / 'source.csv')
            if any(destination.resolve() == source.resolve()
                   or (destination.exists() and source.exists() and destination.samefile(source)) for source in sources):
                raise ValueError('Choose a destination other than an open source CSV, its saved snapshot or an active write.')
            export_chart_png(destination, self.result)
        except (OSError, ValueError, RuntimeError) as error:
            QMessageBox.warning(self.document, 'Export Chart PNG', str(error))

    def shutdown(self):
        self.closed = True
        self.invalidate()

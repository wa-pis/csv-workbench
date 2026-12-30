"""Read-only, bounded full-column profiles in a modeless document dock."""

from collections import OrderedDict
from concurrent.futures import CancelledError
from dataclasses import fields, is_dataclass
from pathlib import Path
from sys import getsizeof

import duckdb
from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from csv_workbench.core import file_revision

CACHE_ENTRIES = 2
CACHE_BYTES = 512 * 1024
CACHE_DEPTH = 64
CACHE_CHUNK = 1024


def cache_size(value, limit):
    """Bound UTF-8 cache admission without copying whole keys or containers.

    Include conservative container/reference/scalar overhead. The iterator
    stack grows with depth only; unknown objects and excessive depth are
    ineligible, and oversized input stops at limit + 1.
    """
    total = 0
    stack = [iter((value,))]
    while stack:
        try:
            item = next(stack[-1])
        except StopIteration:
            stack.pop()
            continue
        total += 8
        if isinstance(item, str):
            total += 64
            for start in range(0, len(item), CACHE_CHUNK):
                if total > limit:
                    return limit + 1
                total += len(item[start:start + CACHE_CHUNK].encode('utf-8'))
        elif isinstance(item, tuple) or is_dataclass(item) and not isinstance(item, type):
            total += 64 if isinstance(item, tuple) else 256
            if total > limit or len(stack) >= CACHE_DEPTH:
                return limit + 1
            children = (iter(item) if isinstance(item, tuple)
                        else map(lambda field, value=item: getattr(value, field.name), fields(item)))
            stack.append(children)
        elif item is None or type(item) in (bool, int, float):
            total += getsizeof(item)
        else:
            return limit + 1
        if total > limit:
            return limit + 1
    return total


def profile_csv_column(*args, **kwargs):
    from csv_workbench.column_profile import profile_csv_column as calculate

    return calculate(*args, **kwargs)


def filter_state(selection):
    return (selection.filters, selection.match_any, selection.exact_filters,
            selection.value_filters, selection.operator_filters)


def preview_text(value):
    if value is None:
        return '—'
    if value.text is None:
        return 'NULL'
    text = '""' if value.text == '' else ('NULL (text)' if value.text == 'NULL' else value.text)
    if value.truncated:
        text += f' … [truncated; {value.length:,} characters]'
    return text


def metric_text(metric):
    if metric is None:
        return 'not applicable'
    if metric.status == 'empty':
        return '— (no valid values)'
    if metric.status == 'unavailable':
        return 'unavailable' + (f' ({metric.reason})' if metric.reason else '')
    text = str(metric.value)
    if len(text) > 1024:
        text = text[:1024] + f' … [truncated; {len(text):,} characters]'
    if metric.status == 'rounded':
        precision = f'; {metric.precision} significant digits, half-even' if metric.precision else ''
        return f'≈ {text}{precision}'
    return text


class ProfileDock(QDockWidget):
    closed_by_user = Signal()

    def __init__(self, parent):
        super().__init__('Column Profile', parent)
        self.setObjectName('columnProfile')
        body = QWidget(self)
        layout = QVBoxLayout(body)
        controls = QHBoxLayout()
        self.columns = QComboBox()
        self.columns.setMinimumContentsLength(8)
        self.columns.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.columns.setAccessibleName('Profile column')
        controls.addWidget(self.columns, 1)
        self.refresh = QPushButton('Refresh')
        self.stop = QPushButton('Stop')
        close = QPushButton('Close')
        controls.addWidget(self.refresh)
        controls.addWidget(self.stop)
        controls.addWidget(close)
        close.clicked.connect(self.close)
        layout.addLayout(controls)
        self.scope = QLabel('Exact — entire current CSV view, including unsaved edits')
        self.rule = QLabel()
        self.status = QLabel('Choose a column to calculate its profile.')
        self.summary = QLabel()
        self.metrics = QLabel()
        self.explanation = QLabel('Validation errors overlap NULL when NULL is disallowed, and '
                                  'empty strings for non-text types. These counts are not additive.')
        self.histogram_note = QLabel()
        for label in (self.scope, self.rule, self.status, self.summary, self.metrics,
                      self.explanation, self.histogram_note):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
        layout.addWidget(QLabel('Top values (at most 20; long values are explicit previews)'))
        self.top = QTableWidget(0, 2)
        self.top.setHorizontalHeaderLabels(['Value preview', 'Frequency'])
        layout.addWidget(self.top)
        layout.addWidget(QLabel('Valid typed values — equal-frequency histogram (at most 64 bins)'))
        self.histogram = QTableWidget(0, 3)
        self.histogram.setHorizontalHeaderLabels(['Lower', 'Upper', 'Count'])
        layout.addWidget(self.histogram)
        for table in (self.top, self.histogram):
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.horizontalHeader().setStretchLastSection(True)
            table.setWordWrap(False)
            table.setMinimumHeight(100)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        self.setWidget(scroll)
        self.setMinimumWidth(340)
        self.stop.setEnabled(False)

    def closeEvent(self, event):
        self.closed_by_user.emit()
        super().closeEvent(event)

    def set_columns(self, columns, current):
        with QSignalBlocker(self.columns):
            if tuple(self.columns.itemData(i) for i in range(self.columns.count())) != tuple(columns):
                self.columns.clear()
                for name in columns:
                    self.columns.addItem(name, name)
            self.columns.setCurrentIndex(self.columns.findData(current))

    def clear(self, message):
        self.status.setText(message)
        self.summary.clear()
        self.metrics.clear()
        self.histogram_note.clear()
        self.top.setRowCount(0)
        self.histogram.setRowCount(0)

    def display(self, result, *, cached=False):
        self.rule.setText(f'Type: {result.kind}; NULL {"allowed" if result.nullable else "disallowed"}')
        self.status.setText('Complete — exact full scan' + (' (cached)' if cached else ''))
        self.summary.setText(
            f'Rows {result.rows:,} • NULL {result.nulls:,} • Empty {result.empty:,}\n'
            f'Distinct non-NULL {result.raw_distinct:,} • Validation errors {result.invalid:,}\n'
            f'Valid nonempty {result.valid:,} • Nonempty invalid {result.nonempty_invalid:,}'
        )
        self.metrics.setText(f'Minimum: {preview_text(result.minimum)}\n'
                             f'Maximum: {preview_text(result.maximum)}\n'
                             f'Sum: {metric_text(result.total)}\nAverage: {metric_text(result.average)}')
        values = result.top[:20]
        self.top.setRowCount(len(values))
        for row, entry in enumerate(values):
            self.top.setItem(row, 0, QTableWidgetItem(preview_text(entry.value)))
            self.top.setItem(row, 1, QTableWidgetItem(f'{entry.frequency:,}'))
        bins = result.histogram[:64]
        self.histogram.setRowCount(len(bins))
        for row, entry in enumerate(bins):
            for column, value in enumerate((preview_text(entry.lower), preview_text(entry.upper),
                                            f'{entry.count:,}')):
                self.histogram.setItem(row, column, QTableWidgetItem(value))
        self.histogram_note.setText({
            'complete': 'Exact counts; equal-frequency bins keep duplicate groups together.',
            'empty': 'No valid nonempty typed values to bin.',
            'not_applicable': 'A typed histogram is not applicable to this column type.',
        }[result.histogram_status])


class ColumnProfileController:
    def __init__(self, document):
        self.document = document
        self.dock = self.column = self.result = self.accepted_key = self.request = None
        self.generation = 0
        self.closed = False
        self.cache = OrderedDict()
        self.cache_bytes = 0

    def ready(self):
        doc = self.document
        return (not self.closed and doc.path is not None and doc.distinct is None
                and not doc.source_changed and not any((doc.view_job, doc.save_job, doc.export_job,
                                                       doc.range_job, doc.review_job)))

    def current_key(self, column):
        doc = self.document
        if self.closed or doc.path is None or doc.distinct is not None or column not in doc.source_headers:
            raise ValueError('Choose a column from a normal CSV view.')
        if doc.source_changed or file_revision(doc.path) != doc.revision:
            raise ValueError('The source CSV changed. Reload before profiling.')
        base = Path(doc.source_snapshot.name) / 'source.csv' if doc.source_snapshot else doc.path
        kind, nullable = {name: (kind, nullable) for name, kind, nullable
                          in doc.selection.column_types}.get(column, ('text', True))
        edits = doc.model.edits
        return (str(doc.path.resolve()), doc.revision, str(base), file_revision(base), doc.csv_format,
                filter_state(doc.selection), str(edits.store.path), tuple(edits.versions), edits.count,
                column, kind, nullable)

    def show(self, column):
        if not self.ready():
            return
        if self.dock is None:
            self.dock = ProfileDock(self.document)
            self.document.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
            self.dock.refresh.clicked.connect(lambda: self.start(self.column))
            self.dock.stop.clicked.connect(self.stop)
            self.dock.closed_by_user.connect(self.stop)
            self.dock.columns.currentIndexChanged.connect(self.choose_column)
        self.dock.show()
        self.dock.raise_()
        self.start(column)

    def choose_column(self, *_):
        if self.dock is not None and (column := self.dock.columns.currentData()) is not None:
            self.start(column)

    def detach(self):
        self.generation += 1
        job = self.document.profile_job
        if job is not None:
            job[0].cancel()
            job[1].cancel()
            self.document.profile_job = None
        self.request = None

    def invalidate(self, message='View changed. Refresh to calculate a current profile.', *, clear_cache=False):
        self.detach()
        self.result = self.accepted_key = None
        if clear_cache:
            self.cache.clear()
            self.cache_bytes = 0
        if self.dock is not None:
            self.dock.clear(message)
            self.update_actions()

    def stop(self):
        if self.document.profile_job is not None:
            self.detach()
            if self.dock is not None:
                self.dock.status.setText('Cancelled — Refresh to retry.')
        self.update_actions()
        self.document.update_status()

    def start(self, column):
        if self.dock is None or not self.ready() or column is None:
            return
        self.detach()
        self.column, self.result, self.accepted_key = column, None, None
        self.dock.set_columns(tuple(dict.fromkeys((*self.document.model.headers,
                                                  *self.document.source_headers))), column)
        self.dock.clear('Preparing an exact full-column profile…')
        try:
            key = self.current_key(column)
        except (OSError, ValueError) as error:
            self.dock.status.setText(str(error))
            self.update_actions()
            return
        self.dock.rule.setText(f'Type: {key[-2]}; NULL {"allowed" if key[-1] else "disallowed"}')
        if cache_size(key, CACHE_BYTES) <= CACHE_BYTES and key in self.cache:
            value, _ = self.cache[key]
            self.cache.move_to_end(key)
            self.publish(key, value, cached=True)
            self.document.update_status()
            return
        doc = self.document
        path, revision, selection, fmt = doc.path, doc.revision, doc.selection, doc.csv_format
        snapshot, edits = doc.source_snapshot, doc.model.edits.copy()
        kind, nullable = key[-2:]

        def calculate(*, cancel):
            cancel.check()
            if file_revision(path) != revision:
                raise ValueError('The source CSV changed. Reload before profiling.')
            base = Path(snapshot.name) / 'source.csv' if snapshot else path
            value = profile_csv_column(base, selection, edits, column, kind=kind, nullable=nullable,
                                       fmt=fmt, cancel=cancel, document=path)
            cancel.check()
            if file_revision(path) != revision:
                raise ValueError('The source CSV changed. Reload before profiling.')
            return value

        self.request = self.generation, key
        doc.profile_job = doc.submit(calculate)
        doc.poll.start()
        self.update_actions()
        doc.update_status()

    def collect(self, token, future):
        request, self.request = self.request, None
        if self.closed or request is None or request[0] != self.generation:
            return
        generation, key = request
        try:
            if key != self.current_key(self.column):
                self.invalidate()
                return
            value = future.result()
            token.check()
            if generation != self.generation or key != self.current_key(self.column):
                return
            self.publish(key, value)
        except CancelledError:
            if generation == self.generation and self.dock is not None:
                self.dock.status.setText('Cancelled — Refresh to retry.')
        except (duckdb.Error, OSError, ValueError, RuntimeError) as error:
            # Errors from obsolete work have the same generation guard as success.
            try:
                current = key == self.current_key(self.column)
            except (OSError, ValueError):
                current = False
            if generation == self.generation and current and self.dock is not None:
                self.dock.status.setText(str(error))
        self.update_actions()

    def publish(self, key, value, *, cached=False):
        if not cached:
            size = cache_size((key, value), CACHE_BYTES)
            if size <= CACHE_BYTES:
                if key in self.cache:
                    _, old_size = self.cache.pop(key)
                    self.cache_bytes -= old_size
                self.cache[key] = value, size
                self.cache_bytes += size
                while len(self.cache) > CACHE_ENTRIES or self.cache_bytes > CACHE_BYTES:
                    _, (_, evicted) = self.cache.popitem(last=False)
                    self.cache_bytes -= evicted
        self.result, self.accepted_key = value, key
        self.dock.display(value, cached=cached)
        self.update_actions()

    def sync(self):
        if self.closed or self.dock is None:
            return
        if self.column is not None:
            try:
                key = self.current_key(self.column)
            except (OSError, ValueError) as error:
                if (self.request is not None or self.accepted_key is not None
                        or self.dock.status.text() != str(error)):
                    self.invalidate(str(error))
            else:
                old = self.request[1] if self.request is not None else self.accepted_key
                if old is not None and old != key:
                    self.invalidate()
                self.dock.rule.setText(f'Type: {key[-2]}; NULL {"allowed" if key[-1] else "disallowed"}')
        self.update_actions()

    def update_actions(self):
        if self.dock is not None:
            job = self.document.profile_job
            self.dock.refresh.setEnabled(self.ready() and self.column is not None)
            self.dock.columns.setEnabled(self.ready())
            self.dock.stop.setEnabled(job is not None)
            if job is not None and not job[1].running() and not job[1].done() and not job[0].cancelled:
                self.dock.status.setText('Queued for an exact full-column profile…')
            elif (job is not None and job[1].running()
                  and self.dock.status.text().startswith('Queued')):
                self.dock.status.setText('Calculating an exact full-column profile…')

    def shutdown(self):
        self.closed = True
        self.invalidate(clear_cache=True)

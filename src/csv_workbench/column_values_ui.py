"""A bounded, asynchronous value picker for a column filter."""

import json
from concurrent.futures import CancelledError
from pathlib import Path

import duckdb
from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from csv_workbench.column_values import column_values_page, prepare_column_values
from csv_workbench.core import PAGE_SIZE, file_revision


def check_source(path, revision):
    if file_revision(path) != revision:
        raise ValueError('The source CSV changed. Reopen it before filtering values.')


class ColumnValuesDialog(QDialog):
    def __init__(self, document, column):
        super().__init__(document)
        self.document = document
        self.column = column
        self.snapshot = self.current_state()
        self.edits = document.model.edits.copy()
        self.source_snapshot = document.source_snapshot
        self.selected = set(dict(document.selection.value_filters).get(column, ()))
        self.changed = column in dict(document.selection.value_filters)
        self.action = None
        self.result = None
        self.job = None
        self.job_kind = None
        self.pending = ('', 0)
        self.entries = []
        self.offset = 0
        self.page_search = ''
        self.requested_page = None
        self.has_more = False
        self.closed = False
        self.setWindowTitle(f'Filter values — {column}')
        self.resize(540, 460)
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Search values in the entire selection')
        self.search.setAccessibleName('Search column values')
        layout.addWidget(self.search)
        layout.addWidget(QLabel('Check values to keep. NULL and empty text are separate.'))
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(['Value', 'Frequency'])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 340)
        layout.addWidget(self.table)
        tools = QHBoxLayout()
        self.previous_button = QPushButton('Previous')
        self.next_button = QPushButton('Next')
        self.cancel_button = QPushButton('Cancel search')
        self.retry_button = QPushButton('Retry')
        for button in (self.previous_button, self.next_button, self.cancel_button, self.retry_button):
            tools.addWidget(button)
        layout.addLayout(tools)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.summary = QLabel()
        layout.addWidget(self.summary)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel,
        )
        self.clear_button = self.buttons.addButton(
            'Clear value filter', QDialogButtonBox.ButtonRole.ResetRole,
        )
        self.apply_button = self.buttons.button(QDialogButtonBox.StandardButton.Apply)
        layout.addWidget(self.buttons)
        self.poll = QTimer(self, interval=30)
        self.poll.timeout.connect(self.collect)
        self.debounce = QTimer(self, interval=150)
        self.debounce.setSingleShot(True)
        self.debounce.timeout.connect(self.start_pending)
        self.search.textChanged.connect(self.search_changed)
        self.table.itemChanged.connect(self.item_changed)
        self.previous_button.clicked.connect(lambda: self.request_page(max(0, self.offset - PAGE_SIZE)))
        self.next_button.clicked.connect(lambda: self.request_page(self.offset + PAGE_SIZE))
        self.cancel_button.clicked.connect(self.cancel_search)
        self.retry_button.clicked.connect(lambda: self.request_page(0))
        self.apply_button.clicked.connect(self.apply)
        self.clear_button.clicked.connect(self.clear_filter)
        self.buttons.rejected.connect(self.reject)
        self.finished.connect(self.shutdown_document)
        self.update_actions()
        self.start_pending()
        self.poll.start()

    def current_state(self):
        doc = self.document
        return (
            doc.path, doc.revision, doc.selection, doc.history_pos, doc.csv_format,
            doc.source_snapshot, doc.model.edits.store, doc.model.edits.versions,
            bool(doc.view_job or doc.save_job or doc.range_job or doc.review_job),
        )

    def search_changed(self):
        self.pending = self.search.text(), 0
        if self.job is not None:
            self.job[0].cancel()
            self.job[1].cancel()
        self.debounce.start()
        self.update_actions()

    def request_page(self, offset):
        search = self.search.text()
        self.pending = search, offset if search == self.page_search else 0
        if self.job is not None:
            self.job[0].cancel()
            self.job[1].cancel()
        self.debounce.stop()
        self.start_pending()

    def start_pending(self):
        if self.closed or self.job is not None or self.pending is None:
            return
        if self.snapshot != self.current_state():
            self.reject()
            return
        if self.result is None:
            self.job_kind = 'prepare'
            self.status.setText('Counting values in the entire selection…')
        else:
            search, offset = self.pending
            self.pending = None
            self.requested_page = search, offset
            self.job_kind = 'page'
            self.status.setText('Searching values…')
        kind, result = self.job_kind, self.result
        path, revision, selection, _, fmt = self.snapshot[:5]
        source_snapshot, edits, column = self.source_snapshot, self.edits, self.column

        def read(*, cancel):
            check_source(path, revision)
            if kind == 'prepare':
                base = Path(source_snapshot.name) / 'source.csv' if source_snapshot else path
                data = prepare_column_values(base, selection, edits, column, fmt=fmt, cancel=cancel)
            else:
                data = column_values_page(result, search, offset, cancel=cancel)
            try:
                check_source(path, revision)
                cancel.check()
            except BaseException:
                if kind == 'prepare':
                    data.scratch.cleanup()
                raise
            return data

        self.job = self.document.submit(read)
        self.update_actions()

    def collect(self):
        if self.closed:
            return
        if self.snapshot != self.current_state():
            self.reject()
            return
        if self.job is None or not self.job[1].done():
            return
        token, future = self.job
        kind = self.job_kind
        self.job = None
        try:
            data = future.result()
            try:
                token.check()
                check_source(self.snapshot[0], self.snapshot[1])
            except BaseException:
                if kind == 'prepare':
                    data.scratch.cleanup()
                raise
            if kind == 'prepare':
                self.result = data
            else:
                self.entries, self.has_more = data
                self.page_search, self.offset = self.requested_page
                self.show_page()
        except CancelledError:
            self.status.setText('Search cancelled. Change the search or click Retry.')
        except (duckdb.Error, OSError, ValueError) as error:
            self.pending = None
            self.status.setText(str(error))
        if self.pending is not None and not self.debounce.isActive():
            self.start_pending()
        self.update_actions()

    def show_page(self):
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(self.entries))
            for row, (value, count) in enumerate(self.entries):
                label = 'NULL (missing value)' if value is None else json.dumps(value, ensure_ascii=False)
                item = QTableWidgetItem(label)
                item.setCheckState(Qt.CheckState.Checked if value in self.selected else Qt.CheckState.Unchecked)
                self.table.setItem(row, 0, item)
                self.table.setItem(row, 1, QTableWidgetItem(f'{count:,}'))
        self.status.setText(
            f'Values {self.offset + 1:,}–{self.offset + len(self.entries):,}'
            + (' · more values available' if self.has_more else '')
            if self.entries else 'No matching values.',
        )

    def item_changed(self, item):
        if item.column() != 0:
            return
        value = self.entries[item.row()][0]
        if item.checkState() == Qt.CheckState.Checked:
            self.selected.add(value)
        else:
            self.selected.discard(value)
        self.changed = True
        self.update_actions()

    def update_actions(self):
        busy = self.job is not None or self.pending is not None
        self.previous_button.setEnabled(not busy and self.offset > 0)
        self.next_button.setEnabled(not busy and self.has_more)
        self.cancel_button.setEnabled(busy)
        self.retry_button.setEnabled(not busy)
        self.table.setEnabled(not busy)
        self.apply_button.setEnabled(self.changed and not self.closed)
        self.summary.setText(
            f'{len(self.selected):,} values selected'
            + (' · applying selects no rows' if self.changed and not self.selected
               else ' · no value filter' if not self.changed else ''),
        )

    def cancel_search(self):
        self.pending = None
        self.debounce.stop()
        if self.job is not None:
            self.job[0].cancel()
            self.job[1].cancel()
        self.status.setText('Search cancelled. Change the search or click Retry.')
        self.update_actions()

    def apply(self):
        if self.changed:
            self.finish_filter('apply')

    def clear_filter(self):
        self.finish_filter('clear')

    def finish_filter(self, action):
        if self.snapshot != self.current_state():
            self.reject()
            return
        try:
            check_source(self.snapshot[0], self.snapshot[1])
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            return
        self.action = action
        self.accept()

    def shutdown_document(self, *_):
        if self.closed:
            return
        self.closed = True
        self.poll.stop()
        self.debounce.stop()
        result, job, kind = self.result, self.job, self.job_kind
        self.result = self.job = None
        if job is not None:
            job[0].cancel()
            job[1].cancel()

            def cleanup(future):
                if kind == 'prepare' and not future.cancelled() and future.exception() is None:
                    future.result().scratch.cleanup()
                if result is not None:
                    result.scratch.cleanup()

            job[1].add_done_callback(cleanup)
        elif result is not None:
            result.scratch.cleanup()

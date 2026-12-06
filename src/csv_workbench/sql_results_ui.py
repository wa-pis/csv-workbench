"""Bounded, asynchronous viewer for an immutable SQL result."""

from concurrent.futures import CancelledError, ThreadPoolExecutor
from pathlib import Path

import duckdb
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QFontMetrics, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QStyle,
    QStyleOptionHeader,
    QVBoxLayout,
    QWidget,
)

from csv_workbench.core import PAGE_SIZE, Cancellation, search_lower


class SQLResultTab(QWidget):
    def __init__(self, result, *, workspace=None, parent=None):
        super().__init__(parent)
        # Imported lazily: the CSV window also creates this viewer.
        from csv_workbench.ui import BUFFER_ROWS, CsvTable, PageModel

        self.buffer_rows = BUFFER_ROWS
        self.result, self.workspace = result, workspace
        self.source = Path(result.source)
        self.setWindowTitle(f"SQL result — {self.source.name}")
        self.executor = ThreadPoolExecutor(max_workers=2)
        self.tasks = {}
        self.closed = self.adjusting = False
        self.write_destination = None
        self.page_request = None
        self.pending_target = None
        self.more = False
        self.match = None
        self.notice = ""
        self.model = PageModel()
        self.model.setParent(self)
        self.table = CsvTable(self.model)
        self.table.more_rows = lambda: self.more
        self.table.navigationRequested.connect(self.go_to)
        self.table.verticalScrollBar().valueChanged.connect(self.scroll_changed)
        self.table.horizontalHeader().setSectionsMovable(True)
        header = self.table.verticalHeader()
        option = QStyleOptionHeader()
        option.initFrom(header)
        font = header.font()
        font.setBold(True)
        option.fontMetrics = QFontMetrics(font)
        option.text = str(result.count)
        # Reserve the full result's label, not just the current buffer's row count.
        header.setMinimumWidth(header.style().sizeFromContents(
            QStyle.ContentsType.CT_HeaderSection, option, QSize(), header,
        ).width())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 3, 6, 3)
        toolbar = QHBoxLayout()
        layout.addLayout(toolbar)
        go = QPushButton("Go to Row…")
        go.clicked.connect(self.prompt_row)
        toolbar.addWidget(go)
        find = QPushButton("Find…")
        find.clicked.connect(self.open_find)
        toolbar.addWidget(find)
        self.export_format = QComboBox()
        self.export_format.addItems(["CSV", "JSON", "Markdown"])
        toolbar.addWidget(self.export_format)
        self.export_button = QPushButton("Export SQL Result…")
        self.export_button.clicked.connect(self.export_file)
        toolbar.addWidget(self.export_button)
        toolbar.addStretch()
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.cancel_operations)
        toolbar.addWidget(self.cancel_button)
        self.find_bar = QWidget()
        find_layout = QHBoxLayout(self.find_bar)
        find_layout.setContentsMargins(0, 0, 0, 0)
        self.find_text = QLineEdit()
        self.find_text.setPlaceholderText("Find in all SQL result rows")
        self.find_text.textChanged.connect(self.invalidate_find)
        self.find_text.returnPressed.connect(self.find_next)
        find_layout.addWidget(self.find_text)
        for label, callback in (("Previous", lambda: self.find_next(False)),
                                ("Next", lambda: self.find_next(True)),
                                ("Close", self.find_bar.hide)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            find_layout.addWidget(button)
        layout.addWidget(self.find_bar)
        self.find_bar.hide()
        layout.addWidget(self.table)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        shortcut = QShortcut(QKeySequence.StandardKey.Find, self)
        shortcut.activated.connect(self.open_find)
        self.poll = QTimer(self)
        self.poll.setInterval(50)
        self.poll.timeout.connect(self.collect_reads)
        self.load_page(0)

    def submit(self, name, operation, *args, heavy=False, **kwargs):
        if self.closed or name in self.tasks:
            return False
        token = Cancellation()
        executor = self.workspace.heavy_executor if heavy and self.workspace else self.executor
        self.tasks[name] = token, executor.submit(operation, *args, cancel=token, **kwargs)
        self.poll.start()
        self.update_status()
        return True

    def load_page(self, offset, *, append=False, prepend=False, target=None):
        offset = max(0, offset)
        if self.submit("page", self.result.page, offset):
            self.page_request = offset, append, target, prepend

    def scroll_changed(self, value):
        if self.adjusting or "page" in self.tasks or self.closed:
            return
        bar = self.table.verticalScrollBar()
        if value == bar.maximum() and self.more:
            self.load_page(self.model.offset + len(self.model.rows), append=True)
        elif value == 0 and self.model.offset:
            self.load_page(max(0, self.model.offset - PAGE_SIZE), prepend=True)

    def go_to(self, row, column=0):
        if not 0 <= row < self.result.count or not self.result.headers:
            return
        if self.model.offset <= row < self.model.offset + len(self.model.rows):
            index = self.model.index(row - self.model.offset, column)
            self.table.setCurrentIndex(index)
            self.table.scrollTo(index)
        else:
            if "page" in self.tasks:
                self.pending_target = row, column
                return
            self.load_page(row // PAGE_SIZE * PAGE_SIZE, target=(row, column))

    def prompt_row(self):
        if self.result.count:
            text, accepted = QInputDialog.getText(self, "Go to SQL row", "Row number (1-based):")
            if accepted:
                try:
                    row = int(text) - 1
                    if not 0 <= row < self.result.count:
                        raise ValueError()
                except ValueError:
                    QMessageBox.warning(self, "Go to SQL row", "Enter a row within the result.")
                else:
                    self.go_to(row)

    def open_find(self):
        self.find_bar.show()
        self.find_text.setFocus()
        self.find_text.selectAll()

    def invalidate_find(self):
        if job := self.tasks.get("find"):
            job[0].cancel()
        if self.page_request is not None and self.page_request[2] is not None:
            self.tasks["page"][0].cancel()
        self.match = None
        self.pending_target = None
        self.model.find_text = search_lower(self.find_text.text())
        if self.model.rowCount() and self.model.columnCount():
            self.model.dataChanged.emit(self.model.index(0, 0), self.model.index(
                self.model.rowCount() - 1, self.model.columnCount() - 1,
            ))

    def find_next(self, forward=True):
        if not self.find_text.text():
            return
        if "find" in self.tasks:
            self.tasks["find"][0].cancel()
            return
        anchor = self.match or ((-1, -1) if forward else (self.result.count, 0))
        self.find_request = self.find_text.text()
        self.submit("find", self.result.find, self.find_request, anchor, forward, heavy=True)

    def export_file(self):
        if "export" in self.tasks:
            return
        fmt = self.export_format.currentText()
        suffix = {"CSV": ".csv", "JSON": ".json", "Markdown": ".md"}[fmt]
        name, _ = QFileDialog.getSaveFileName(
            self, "Export complete SQL result", str(self.source.with_name(
                self.source.stem + "-sql-result" + suffix,
            )), f"{fmt} (*{suffix})",
        )
        if name:
            destination = Path(name)
            if not destination.suffix:
                destination = destination.with_suffix(suffix)
            if self.workspace and self.workspace.destination_busy(destination, except_document=self):
                QMessageBox.warning(self, "Export SQL result", "The destination is open or busy.")
                return
            self.write_destination = destination
            self.submit("export", self.result.export, destination, fmt, heavy=True)

    def apply_page(self, page):
        headers, rows, _more = page
        offset, append, target, prepend = self.page_request
        self.page_request = None
        bar = self.table.verticalScrollBar()
        self.adjusting = True
        try:
            # Keep Qt's internal scroll signals; adjusting guards our pagination callback.
            if append and self.model.rows and offset == self.model.offset + len(self.model.rows):
                old_value = bar.value()
                if rows:
                    self.model.insert_buffer_rows(len(self.model.rows), rows, (), self.model.offset)
                overflow = max(0, len(self.model.rows) - self.buffer_rows)
                if overflow:
                    self.model.remove_buffer_rows(0, overflow, self.model.offset + overflow)
                bar.setValue(max(0, old_value - overflow * self.table.rowHeight(0)))
            elif prepend and offset + len(rows) == self.model.offset:
                old_value = bar.value()
                self.model.insert_buffer_rows(0, rows, (), offset)
                overflow = max(0, len(self.model.rows) - self.buffer_rows)
                if overflow:
                    self.model.remove_buffer_rows(
                        len(self.model.rows) - overflow, overflow, offset,
                    )
                bar.setValue(old_value + len(rows) * self.table.rowHeight(0))
            else:
                self.model.replace(headers, rows, offset)
                bar.setValue(0)
            self.more = self.model.offset + len(self.model.rows) < self.result.count
            if target is not None:
                self.go_to(*target)
        finally:
            self.adjusting = False

    def collect_reads(self):
        if self.closed:
            return
        for name, (token, future) in list(self.tasks.items()):
            if not future.done():
                continue
            del self.tasks[name]
            if name == "export":
                self.write_destination = None
            try:
                value = future.result()
                if name != "export":
                    token.check()
                if name == "page":
                    self.apply_page(value)
                elif name == "find" and self.find_request == self.find_text.text():
                    self.match = value
                    self.notice = "No more matches" if value is None else "Match found"
                    if value is not None:
                        self.go_to(*value)
                elif name == "export":
                    self.notice = f"Exported {value:,} SQL result rows"
            except CancelledError:
                self.notice = f"{name.capitalize()} cancelled"
                if name == "page":
                    self.page_request = None
            except (duckdb.Error, OSError, ValueError) as exc:
                self.notice = str(exc)
                if name == "page":
                    self.page_request = None
                QMessageBox.warning(self, "SQL result", str(exc))
        if self.pending_target is not None and "page" not in self.tasks:
            target, self.pending_target = self.pending_target, None
            self.go_to(*target)
        self.update_status()
        if not self.tasks:
            self.poll.stop()

    def update_status(self):
        busy = ", ".join(self.tasks)
        self.status.setText(
            f"SQL result: {self.result.count:,} rows • Buffered: {len(self.model.rows):,}"
            + (f" • {busy}…" if busy else (f" • {self.notice}" if self.notice else ""))
        )
        self.cancel_button.setEnabled(bool(self.tasks))
        self.export_button.setEnabled("export" not in self.tasks)

    def cancel_operations(self):
        self.pending_target = None
        for token, future in self.tasks.values():
            token.cancel()
            future.cancel()
        self.update_status()

    def confirm_discard_edits(self):
        return True

    def shutdown_document(self):
        if self.closed:
            return
        self.closed = True
        self.cancel_operations()
        self.poll.stop()
        self.result.close()
        self.executor.shutdown(wait=False, cancel_futures=True)

    def closeEvent(self, event):
        self.shutdown_document()
        super().closeEvent(event)

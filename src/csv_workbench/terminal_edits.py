"""Transactional edits and source-stable Undo/Save for the Qt-free terminal client.

Every operation returns a candidate; callers publish history and its owned view
together. DiskEdits generations and original-source snapshots are reference
owned, so retired views remain valid until their readers finish.
"""

import errno
import os
import shutil
from contextlib import closing
from dataclasses import dataclass, field, replace
from itertools import chain
from pathlib import Path
from tempfile import TemporaryDirectory
from weakref import finalize

from csv_workbench.core import Cancellation, file_revision, save_csv
from csv_workbench.edits import DiskBatch, DiskEdits
from csv_workbench.selection_range import VirtualRange, _selected_rows, _view
from csv_workbench.terminal_export import _destination_state, _validate_destination
from csv_workbench.terminal_model import (
    Document,
    Page,
    PreparedView,
    _check_matching_view,
    _check_revision,
    prepare_view,
    selection_columns,
    validate_selection,
)


class _Generation:
    """Retain parents and remove only this operation's disk versions on release."""

    def __init__(self, before, after, parent):
        self.parent = parent
        versions = tuple(set(after.versions).difference(before.versions))
        self._finalizer = finalize(self, self._cleanup, after.store, versions)

    @staticmethod
    def _cleanup(store, versions):
        if not versions:
            return
        with store.lock, store.db:
            for version in versions:
                store.db.execute("DELETE FROM patches WHERE version=?", (version,))
                store.db.execute("DELETE FROM versions WHERE id=?", (version,))
        with store.cache_lock:
            for version in versions:
                shutil.rmtree(Path(store.scratch.name) / f"{version}.parquet", ignore_errors=True)

    def discard(self):
        self._finalizer()


@dataclass(frozen=True)
class EditHistory:
    document: Document
    snapshots: tuple[DiskEdits | None, ...] = ()
    position: int = 0
    clean_position: int = 0
    generations: tuple[object | None, ...] = ()

    def __post_init__(self):
        if not self.snapshots:
            object.__setattr__(self, "snapshots", (self.document.edits,))
        if not self.generations:
            object.__setattr__(self, "generations", (self.document.generation,))

    @property
    def dirty(self):
        return self.position != self.clean_position

    @property
    def can_undo(self):
        return self.position > 0

    @property
    def can_redo(self):
        return self.position + 1 < len(self.snapshots)


@dataclass
class PreparedChange:
    history: EditHistory
    view: PreparedView
    page: Page
    changed: int = 0
    committed: bool = False
    warning: str = ""
    _generation: object | None = field(default=None, repr=False)
    _accepted: bool = field(default=False, repr=False)

    def close(self):
        self.view.close()

    def accept(self):
        self._accepted = True

    def discard(self):
        self.close()
        if not self._accepted and not self.committed and self._generation is not None:
            self._generation.discard()


def _check(history, selection, view, cancel):
    document = history.document
    _check_revision(document.path, document.revision, cancel)
    validate_selection(document, selection)
    _check_matching_view(document, selection, view, cancel)


def _span(document, selection, start, end):
    for coordinates in (start, end):
        if (
            not isinstance(coordinates, tuple)
            or len(coordinates) != 2
            or any(type(value) is not int or value < 0 for value in coordinates)
        ):
            raise ValueError("Enter nonnegative CSV row and column coordinates.")
    top, left = start
    bottom, right = end
    columns = selection_columns(document, selection)
    if bottom < top or right < left or right >= len(columns):
        raise ValueError("The edit range extends beyond the visible CSV columns.")
    return VirtualRange(top, bottom, columns[left : right + 1])


def _prepared(history, selection, cancel, changed=0):
    view, page = prepare_view(history.document, selection, cancel)
    try:
        _check_revision(history.document.path, history.document.revision, cancel)
        return PreparedChange(history, view, page, changed)
    except BaseException:
        view.close()
        raise


def _after_batch(history, selection, batch, cancel, generation):
    document = history.document
    _check_revision(document.path, document.revision, cancel)
    if not len(batch):
        return _prepared(history, selection, cancel)
    clean = history.clean_position
    if clean > history.position:
        clean = -1
    after = batch.after.copy()
    candidate = EditHistory(
        replace(document, edits=after, generation=generation),
        (*history.snapshots[: history.position + 1], after),
        history.position + 1,
        clean,
        (*history.generations[: history.position + 1], generation),
    )
    try:
        prepared = _prepared(candidate, selection, cancel, len(batch))
        prepared._generation = generation
        return prepared
    except BaseException:
        generation.discard()
        raise


def prepare_edit(history, selection, start, values, cancel=None, *, view=None):
    """Apply one rectangle in the old view's order, committing one Undo step."""
    cancel = cancel or Cancellation()
    _check(history, selection, view, cancel)
    document = history.document
    rows = tuple(tuple(row) for row in values)
    if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
        raise ValueError("Paste a nonempty rectangular range of CSV values.")
    if any(value is not None and not isinstance(value, str) for row in rows for value in row):
        raise ValueError("A CSV value must be text or NULL.")
    # Validate start before arithmetic so malformed input never opens a backend.
    _span(document, selection, start, start)
    end = start[0] + len(rows) - 1, start[1] + len(rows[0]) - 1
    span = _span(document, selection, start, end)
    return _apply(history, selection, span, lambda index: rows[index], cancel, view)


def _apply(history, selection, span, replacements_for_row, cancel, view):
    document = history.document
    snapshot = document.edits if document.edits is not None else DiskEdits()
    result = view.result if view is not None and view.identified else None
    generation = None
    try:
        with _view(
            document.source, selection, snapshot, span, document.fmt, cancel, result
        ) as prepared:
            identified, columns, visible, _, before, check_source = prepared
            indices = [columns.index(name) for name in span.columns]
            count = 0

            def changes():
                nonlocal count
                with closing(_selected_rows(identified, visible, span, cancel)) as current_rows:
                    for index, (rowid, current) in enumerate(current_rows):
                        replacements = replacements_for_row(index)
                        for column, old, value in zip(indices, current, replacements, strict=True):
                            cancel.check()
                            if old != value:
                                count += 1
                                yield (rowid, column), value
                check_source()

            with closing(changes()) as updates:
                first = next(updates, None)
                after = (
                    before
                    if first is None
                    else before.updated(chain((first,), updates), cancel=cancel)
                )
            if count:
                generation = _Generation(before, after, document.generation)
            batch = DiskBatch(before, after, count)
        return _after_batch(history, selection, batch, cancel, generation)
    except BaseException:
        if generation is not None:
            generation.discard()
        raise


def prepare_fill(history, selection, start, end, value, cancel=None, *, view=None):
    """Fill any inclusive virtual rectangle without materializing its row IDs."""
    cancel = cancel or Cancellation()
    _check(history, selection, view, cancel)
    if value is not None and not isinstance(value, str):
        raise ValueError("A CSV value must be text or NULL.")
    span = _span(history.document, selection, start, end)
    replacement = (value,) * len(span.columns)
    return _apply(history, selection, span, lambda _: replacement, cancel, view)


def prepare_clear(history, selection, start, end, cancel=None, *, view=None):
    """Clear means NULL; filling with empty text is a separate explicit edit."""
    return prepare_fill(history, selection, start, end, None, cancel, view=view)


def prepare_history(history, selection, step, cancel=None):
    cancel = cancel or Cancellation()
    _check(history, selection, None, cancel)
    if type(step) is not int or step not in {-1, 1}:
        raise ValueError("Choose one Undo or Redo step.")
    position = history.position + step
    if not 0 <= position < len(history.snapshots):
        raise ValueError("There is no edit to undo or redo.")
    candidate = replace(
        history,
        document=replace(
            history.document,
            edits=history.snapshots[position],
            generation=history.generations[position],
        ),
        position=position,
    )
    return _prepared(candidate, selection, cancel)


def _source_snapshot(document, cancel):
    if document.base is not None:
        return document.base
    scratch = TemporaryDirectory(prefix="csv-terminal-history-")
    try:
        output = Path(scratch.name) / "source.csv"
        with document.source.open("rb") as source, output.open("wb") as destination:
            while chunk := source.read(1024 * 1024):
                cancel.check()
                destination.write(chunk)
        _check_revision(document.path, document.revision, cancel)
        return scratch
    except BaseException:
        scratch.cleanup()
        raise


def save_document(history, selection, destination=None, cancel=None, *, overwrite=False):
    """Save all source rows/columns, retaining the original bytes for later Undo.

    The edited view is prepared before publication. A successful return is a
    committed operation: cancellation arriving after publication cannot discard
    the returned new document/revision. Existing Save As targets require an
    explicit overwrite and unchanged metadata; aliases of source/base are denied.
    """
    cancel = cancel or Cancellation()
    _check(history, selection, None, cancel)
    document = history.document
    if not isinstance(overwrite, bool):
        raise ValueError("Invalid save overwrite setting.")  # noqa: TRY004
    in_place = destination is None
    target = document.path if in_place else Path(destination).expanduser().absolute()
    target = target.parent.resolve(strict=True) / target.name
    if not in_place:
        _validate_destination(document, target)
    initial = _destination_state(target)
    if not in_place and initial is not None and not overwrite:
        raise FileExistsError("The Save As destination exists. Confirm overwrite first.")

    base = _source_snapshot(document, cancel)
    candidate_document = replace(document, base=base)
    prepared = None
    published = False
    warning = ""
    before_publication = None
    try:
        with TemporaryDirectory(prefix="csv-terminal-save-", dir=target.parent) as scratch:
            output = Path(scratch) / "saved.csv"
            save_csv(
                document.path,
                output,
                document.edits if document.edits is not None else {},
                document.revision,
                source=candidate_document.source,
                fmt=document.fmt,
                cancel=cancel,
            )
            candidate_history = replace(history, document=candidate_document)
            prepared = _prepared(candidate_history, selection, cancel)
            if initial is not None:
                output.chmod(target.stat().st_mode & 0o777)
            info = output.stat()
            before_publication = (
                info.st_dev,
                info.st_ino,
                info.st_size,
                info.st_mtime_ns,
                info.st_ctime_ns,
            )
            with cancel.lock:
                cancel.check()
                _check_revision(document.path, document.revision, cancel)
                if not in_place:
                    _validate_destination(document, target)
                if _destination_state(target) != initial:
                    raise ValueError("The save destination changed. Confirm it and try again.")
                if initial is None:
                    try:
                        os.link(output, target)
                    except OSError as error:
                        if error.errno in {errno.EPERM, errno.ENOTSUP, errno.EXDEV}:
                            raise OSError(
                                error.errno,
                                "Cannot publish a new save safely in this folder. "
                                "Choose another destination folder.",
                                str(target),
                            ) from error
                        raise
                else:
                    output.replace(target)
                published = True
        # All staging links are gone before ctime is captured. Cancellation
        # after publication cannot turn a completed save into a discarded job.
    except BaseException as error:
        if not published:
            if prepared is not None:
                prepared.close()
            if document.base is None:
                base.cleanup()
            raise
        if not isinstance(error, OSError):
            raise
        warning = "Saved; staging cleanup could not finish immediately."
    try:
        revision = file_revision(target)
    except OSError:
        try:
            info = target.stat()
            revision = (
                info.st_dev,
                info.st_ino,
                info.st_size,
                info.st_mtime_ns,
                info.st_ctime_ns,
            )
            warning = "Saved; file metadata required a second check."
        except OSError:
            revision = before_publication
            warning = "Saved, but the destination is unavailable. Reopen it before further work."
    accepted = replace(candidate_document, path=target, revision=revision, size_bytes=revision[2])
    accepted_history = replace(
        candidate_history, document=accepted, clean_position=history.position
    )
    prepared.history = accepted_history
    prepared.view.document = accepted
    prepared.committed = True
    prepared.warning = warning
    return prepared

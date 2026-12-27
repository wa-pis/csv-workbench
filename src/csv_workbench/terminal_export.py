"""Streaming, atomic CSV/TSV export for the Qt-free terminal client."""

import errno
import os
import stat
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from csv_workbench.core import Cancellation, CsvFormat, quote_identifier, write_csv_records

DEFAULT_FORMAT = CsvFormat()


def _stamp(info):
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _destination_state(path):
    """Include a symlink's entry and target, so neither can change unnoticed."""
    try:
        entry = path.lstat()
    except FileNotFoundError:
        return None
    target = None
    if stat.S_ISLNK(entry.st_mode):
        try:
            target = _stamp(path.stat())
        except FileNotFoundError:
            pass
    return _stamp(entry), target


def _validate_destination(document, destination):
    originals = {document.path, getattr(document, "source", document.path)}
    for original in originals:
        if destination.resolve() == original.resolve() or (
            destination.exists() and destination.samefile(original)
        ):
            raise ValueError("Choose a destination other than the source CSV.")
    try:
        entry = destination.lstat()
    except FileNotFoundError:
        return
    if not (stat.S_ISREG(entry.st_mode) or stat.S_ISLNK(entry.st_mode)):
        raise ValueError("Choose a file as the export destination.")
    if destination.is_dir():
        raise ValueError("Choose a file as the export destination.")


def _iter_view_rows(view, cancel):
    """Yield the complete accepted result without fetching a full table/page."""
    from csv_workbench.wide import WideResult

    if isinstance(view.result, WideResult):
        with closing(view.result.iter_rows(cancel=cancel)) as rows:
            for _, _, values in rows:
                cancel.check()
                yield values
        return
    projection = ", ".join(map(quote_identifier, view.columns))
    with cancel.connection() as connection:
        cursor = connection.execute(
            f"SELECT {projection} FROM read_parquet(?)", [str(view.result.path)]
        )
        while rows := cursor.fetchmany(1024):
            cancel.check()
            yield from rows


def export_selection(
    document,
    selection,
    destination,
    output_format=DEFAULT_FORMAT,
    cancel=None,
    *,
    view=None,
    overwrite=False,
) -> int:
    """Export all selected rows and columns, publishing only a complete output.

    A supplied view remains owned by its caller. Without one, this operation owns
    and closes a prepared view. Existing destinations require explicit overwrite;
    their metadata must also remain unchanged throughout the export. New outputs
    are published with a same-filesystem hard link, which atomically refuses a
    destination created after the preflight check instead of clobbering it.
    """
    from csv_workbench.terminal_model import (
        _check_matching_view,
        _check_revision,
        _check_view,
        prepare_view,
        validate_selection,
    )

    cancel = cancel or Cancellation()
    cancel.check()
    if not isinstance(output_format, CsvFormat):
        raise ValueError("Invalid CSV export format.")  # noqa: TRY004
    if not isinstance(overwrite, bool):
        raise ValueError("Invalid export overwrite setting.")  # noqa: TRY004
    _check_revision(document.path, document.revision, cancel)
    validate_selection(document, selection)
    destination = Path(destination).expanduser().absolute()
    # Resolve the parent once; a symlink in the final component is deliberately
    # retained and checked against both its own entry and the accepted source.
    destination = destination.parent.resolve(strict=True) / destination.name
    _validate_destination(document, destination)
    initial = _destination_state(destination)
    if initial is not None and not overwrite:
        raise FileExistsError("The export destination exists. Confirm overwrite first.")

    owned = None
    try:
        if view is None:
            owned, _ = prepare_view(document, selection, cancel)
            view = owned
        else:
            _check_matching_view(document, selection, view, cancel)
        with TemporaryDirectory(prefix="csv-terminal-export-", dir=destination.parent) as scratch:
            output = Path(scratch) / "export.csv"
            with closing(_iter_view_rows(view, cancel)) as rows:
                count = write_csv_records(view.columns, rows, output, output_format, cancel)
            # Publication is the commit point. Source/destination checks happen
            # before it, under the same token lock as Cancellation.publish uses.
            with cancel.lock:
                cancel.check()
                _check_revision(document.path, document.revision, cancel)
                _check_view(view, cancel)
                _validate_destination(document, destination)
                current = _destination_state(destination)
                if current != initial:
                    if initial is None and current is not None:
                        raise FileExistsError(
                            "The export destination appeared. Confirm overwrite and try again."
                        )
                    raise ValueError("The export destination changed. Confirm it and try again.")
                if initial is None:
                    # The target may still appear after the metadata check; link
                    # creation is an atomic no-overwrite operation on all hosts.
                    try:
                        os.link(output, destination)
                    except OSError as error:
                        if error.errno in {errno.EPERM, errno.ENOTSUP, errno.EXDEV}:
                            raise OSError(
                                error.errno,
                                "Cannot publish a new export safely in this folder. "
                                "Choose another destination folder.",
                                str(destination),
                            ) from error
                        raise
                else:
                    output.replace(destination)
            return count
    finally:
        if owned is not None:
            owned.close()

"""Retry CSV reads with canonical record endings without relaxing CSV validation."""

import csv
from contextlib import ExitStack, closing, contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

_read = ContextVar("csv_line_endings_read", default=None)


def source_options(fmt):
    state = _read.get()
    if state is None or not state["canonical"]:
        return ""
    # A headerless leading blank record is a NULL cell, not a preamble to sniff away.
    return ", new_line = '\\n'" + (", skip = 0" if not fmt.header else "")


@contextmanager
def source_read(path, cancel, fmt):
    from csv_workbench.core import file_revision

    state = _read.get()
    if state is None:
        yield None
        return
    key = path, fmt
    state["sources"].setdefault(key, (cancel, file_revision(path)))
    if state["canonical"] and key not in state["normalized"]:
        canonical_source(state, key)
    normalized = state["normalized"].get(key)
    if normalized is None:
        yield None
        return

    def check():
        cancel.check()
        if file_revision(path) != state["sources"][key][1]:
            raise ValueError("The source CSV changed. Reopen it before reading.")

    check()
    yield normalized
    check()


def normalize_source(path, output, cancel, fmt):
    from csv_workbench.core import csv_blocks, decoded_source, format_records

    endings = set()
    width = None
    with decoded_source(path, cancel, fmt) as decoded, decoded.open("rb") as source, (
        output.open("w", encoding="utf-8", newline="")
    ) as target, closing(csv_blocks(source, cancel, quote=fmt.quote.encode("ascii"),
                                    delimiter=fmt.delimiter.encode("ascii"))) as blocks:
        writer = csv.writer(target, delimiter=fmt.delimiter, quotechar=fmt.quote,
                            quoting=csv.QUOTE_NOTNULL, lineterminator="\n")
        for index, block in enumerate(blocks):
            records = format_records((block.decode("utf-8-sig" if index == 0 else "utf-8"), False),
                                     fmt.delimiter, limit=None, quote=fmt.quote,
                                     nullable=True, endings=endings)
            for record in records:
                cancel.check()
                if record:
                    if width is None:
                        width = len(record)
                    elif len(record) != width:
                        raise ValueError("CSV row does not match the number of columns.")
                writer.writerow(record)
    cancel.check()
    return len(endings) > 1


def canonical_source(state, key):
    from csv_workbench.core import file_revision

    path, fmt = key
    cancel, revision = state["sources"][key]
    cancel.check()
    if file_revision(path) != revision:
        raise ValueError("The source CSV changed. Reopen it before reading.")
    scratch = state["cleanup"].enter_context(TemporaryDirectory(prefix="csv-lines-"))
    output = Path(scratch) / "source.csv"
    try:
        mixed = normalize_source(path, output, cancel, fmt)
    except csv.Error as malformed:
        raise ValueError(f"Invalid CSV: {malformed}") from malformed
    if file_revision(path) != revision:
        raise ValueError("The source CSV changed. Reopen it before reading.")
    state["normalized"][key] = output
    return mixed


def retry_csv_read(operation):
    @wraps(operation)
    def read(*args, **kwargs):
        if _read.get() is not None:
            return operation(*args, **kwargs)
        with ExitStack() as cleanup:
            state = {"sources": {}, "normalized": {}, "cleanup": cleanup, "canonical": False}
            token = _read.set(state)
            try:
                while True:
                    try:
                        return operation(*args, **kwargs)
                    except duckdb.InvalidInputException as error:
                        if "csv" not in str(error).lower():
                            raise
                        converted = False
                        for key in list(state["sources"]):
                            if key in state["normalized"]:
                                continue
                            converted = canonical_source(state, key) or converted
                        if not converted:
                            raise
                        state["canonical"] = True
            finally:
                _read.reset(token)
    return read

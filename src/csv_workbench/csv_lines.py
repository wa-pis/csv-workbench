"""Retry CSV reads with canonical record endings without relaxing CSV validation."""

import csv
import io
import re
from contextlib import ExitStack, closing, contextmanager
from contextvars import ContextVar
from functools import wraps

import duckdb

from csv_workbench.csv_cache import normalized_sources

_read = ContextVar("csv_line_endings_read", default=None)
MAX_RECORD_BUFFER = 64 * 2**20
_RECORD_SIZE = re.compile(rb'\nMaximum line size of [0-9]+ bytes exceeded\. Actual Size:([0-9]+) bytes\.')


def source_options(fmt):
    state = _read.get()
    # Headerless leading blank records are NULL cells, never a preamble to
    # discard during automatic CSV sniffing, with any accepted line ending.
    skip = ", skip = 0" if not fmt.header else ""
    if state is not None and (limit := state.get('record_limit')):
        skip += f", max_line_size = {limit}, buffer_size = {limit}"
    if state is None or not state["canonical"]:
        return skip
    return ", new_line = '\\n'" + skip


def grow_record_buffer(state, error):
    """Retry only DuckDB's native oversized-record diagnostic, within a hard cap."""
    from csv_workbench.core import file_revision

    # DuckDB can truncate a quoted Unicode row in the middle of a UTF-8 code
    # point while constructing its diagnostic. The native error is still in
    # UnicodeDecodeError.object; unrelated decoding errors must propagate.
    message = error.object if isinstance(error, UnicodeDecodeError) else str(error).encode('utf-8')
    match = _RECORD_SIZE.search(message)
    if match is None or b'CSV Error on Line:' not in message:
        return False
    for (path, _fmt), (cancel, revision) in state['sources'].items():
        cancel.check()
        try:
            unchanged = file_revision(path) == revision
        except OSError as exc:
            raise ValueError('The source CSV changed before retrying its record size.') from exc
        if not unchanged:
            raise ValueError('The source CSV changed before retrying its record size.')
    size = int(match[1])
    limit = 1 << size.bit_length()  # Round size + one terminator byte up to a power of two.
    if limit > MAX_RECORD_BUFFER:
        raise ValueError('CSV record read buffers are limited to 67,108,864 bytes (64 MiB).')
    if limit <= state.get('record_limit', 0):
        return False
    state['record_limit'] = limit
    return True


@contextmanager
def source_read(path, cancel, fmt):
    from csv_workbench.core import file_revision

    state = _read.get()
    if state is None:
        yield None
        return
    key = path, fmt
    state["sources"].setdefault(key, (cancel, file_revision(path)))
    # Do not change global source_options after another source has yielded its original path.
    if key not in state["normalized"] and not state["canonical"] and len(state["sources"]) == 1:
        cached = state["cleanup"].enter_context(normalized_sources.lease(
            path, fmt, state["sources"][key][1], cancel,
        ))
        if cached is not None:
            state["normalized"][key] = cached[0]
            state["canonical"] = True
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
    from csv_workbench.core import csv_blocks, decoded_source

    cancel.check()
    endings = set()
    width = None
    with decoded_source(path, cancel, fmt) as decoded, decoded.open("rb") as source, (
        output.open("w", encoding="utf-8", newline="")
    ) as target, closing(csv_blocks(source, cancel, quote=fmt.quote.encode("ascii"),
                                    delimiter=fmt.delimiter.encode("ascii"))) as blocks:
        for index, block in enumerate(blocks):
            lines = list(io.StringIO(block.decode("utf-8-sig" if index == 0 else "utf-8"), newline=""))

            def physical_lines(lines=lines):
                for line in lines:
                    cancel.check()
                    if line.endswith(("\r", "\n")):
                        endings.add("\r\n" if line.endswith("\r\n") else line[-1])
                    yield line

            reader = csv.reader(physical_lines(), delimiter=fmt.delimiter,
                                quotechar=fmt.quote, strict=True)
            previous_line = 0
            while True:
                cancel.check()
                try:
                    record = next(reader)
                except StopIteration:
                    break
                cancel.check()
                if record:
                    if width is None:
                        width = len(record)
                    elif len(record) != width:
                        raise ValueError("CSV row does not match the number of columns.")
                raw = "".join(lines[previous_line:reader.line_num])
                previous_line = reader.line_num
                # Preserve quoting and embedded newlines; canonicalize only the record ending.
                if raw.endswith("\r\n"):
                    raw = raw[:-2]
                elif raw.endswith(("\r", "\n")):
                    raw = raw[:-1]
                target.write(raw + "\n")
                cancel.check()
    cancel.check()
    return len(endings) > 1


def canonical_source(state, key):
    from csv_workbench.core import file_revision

    path, fmt = key
    cancel, revision = state["sources"][key]
    cancel.check()
    if file_revision(path) != revision:
        raise ValueError("The source CSV changed. Reopen it before reading.")
    try:
        output, mixed = state["cleanup"].enter_context(normalized_sources.lease(
            path, fmt, revision, cancel, create=True,
        ))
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
                    except (duckdb.InvalidInputException, UnicodeDecodeError) as error:
                        if grow_record_buffer(state, error):
                            continue
                        if isinstance(error, UnicodeDecodeError):
                            raise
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

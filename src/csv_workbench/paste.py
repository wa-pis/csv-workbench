"""Bounded, typed clipboard parsing and atomic whole-view paste plans."""

import json
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path

from csv_workbench.core import (
    Cancellation,
    CsvFormat,
    file_revision,
    format_records,
    prepare_editable_result,
    read_columns,
    retry_csv_read,
)
from csv_workbench.edits import NEW_ROW, DiskBatch, DiskEdits
from csv_workbench.selection_range import (
    VirtualRange,
    _selected_rows,
    _snapshot,
    _view,
    _visible_columns,
)

MIME_TYPE = 'application/x-csv-workbench-cells+json'
MAX_BYTES = 4 * 2**20
MAX_CELLS = 10_000
MAX_ROW_ID = 2**63 - 1
_SOURCE_FORMAT = CsvFormat()
_CLIPBOARD_FORMAT = CsvFormat(header=False)


def _check(cancel):
    if cancel is not None:
        cancel.check()


@dataclass(frozen=True)
class PasteData:
    rows: tuple[tuple[str | None, ...], ...]

    def __post_init__(self):
        if not isinstance(self.rows, (list, tuple)) or not self.rows:
            raise ValueError('The clipboard must contain a nonempty rectangle.')
        rows, width, cells, size = [], None, 0, 0
        for raw in self.rows:
            if not isinstance(raw, (tuple, list)) or not raw:
                raise ValueError('Blank clipboard records are not allowed.')
            width = len(raw) if width is None else width
            if len(raw) != width:
                raise ValueError('Clipboard rows must form a rectangle with equal widths.')
            cells += len(raw)
            if cells > MAX_CELLS:
                raise ValueError('Paste is limited to 10,000 decoded cells.')
            row = []
            for value in raw:
                if value is not None and not isinstance(value, str):
                    raise ValueError('Clipboard cells must be strings or NULL.')
                if value is not None and len(value) > MAX_BYTES:
                    raise ValueError('Paste is limited to 4 MiB of UTF-8 input.')
                size += len(value.encode('utf-8')) if value is not None else 0
                if size > MAX_BYTES:
                    raise ValueError('Paste is limited to 4 MiB of UTF-8 input.')
                row.append(value)
            rows.append(tuple(row))
        object.__setattr__(self, 'rows', tuple(rows))

    @property
    def height(self):
        return len(self.rows)

    @property
    def width(self):
        return len(self.rows[0])

    @property
    def cells(self):
        return self.height * self.width


def _text(text):
    if not isinstance(text, str):
        raise ValueError('Clipboard text must be Unicode text.')  # noqa: TRY004
    if not text:
        raise ValueError('The clipboard is empty.')
    if len(text) > MAX_BYTES or len(text.encode('utf-8')) > MAX_BYTES:
        raise ValueError('Paste is limited to 4 MiB of UTF-8 input.')
    return text


def _records(text, fmt, cancel):
    """Tokenize bounded fields, using the shared quote-aware NULL parser on shadows.

    Shadow fields avoid the process-global csv.field_size_limit, which is only
    128 KiB on Python 3.12. The scanner follows csv.reader's strict quote grammar;
    the shared parser determines quoted versus unquoted empty values.
    """
    rows, fields, shadows = [], [], []
    marker = next(character for character in 'xyz0' if character not in (fmt.delimiter, fmt.quote))
    start = position = cells = next_check = 0
    state, quoted, closed = 'start', False, None

    def field(end):
        nonlocal cells
        cells += 1
        if cells > MAX_CELLS:
            raise ValueError('Paste is limited to 10,000 decoded cells, including its header.')
        if quoted:
            value = text[start + 1:closed].replace(fmt.quote * 2, fmt.quote)
            shadow = fmt.quote + (marker if value else '') + fmt.quote
        else:
            value = text[start:end]
            shadow = marker if value else ''
        fields.append(value)
        shadows.append(shadow)

    def record():
        shadow = fmt.delimiter.join(shadows) + '\n'
        parsed, = format_records((shadow, False), fmt.delimiter, limit=None,
                                 quote=fmt.quote, nullable=True)
        row = tuple(None if value is None else raw for raw, value in zip(fields, parsed, strict=True))
        if rows and len(row) != len(rows[0]):
            raise ValueError('Clipboard rows must form a rectangle with equal widths.')
        rows.append(row)
        fields.clear()
        shadows.clear()

    while position < len(text):
        if position >= next_check:
            _check(cancel)
            next_check = position + 4096
        character = text[position]
        if state == 'quoted':
            if character == fmt.quote:
                if position + 1 < len(text) and text[position + 1] == fmt.quote:
                    position += 2
                    continue
                closed, state = position, 'after'
            position += 1
            continue
        if state == 'after' and character not in (fmt.delimiter, '\r', '\n'):
            raise ValueError('Malformed clipboard quoting: expected a delimiter after a closing quote.')
        if state == 'start' and character == fmt.quote:
            quoted, state = True, 'quoted'
            position += 1
            continue
        if character == fmt.delimiter:
            field(position)
            position += 1
            start, state, quoted, closed = position, 'start', False, None
        elif character in '\r\n':
            if not fields and start == position:
                raise ValueError('Blank clipboard records are not allowed.')
            field(position)
            record()
            position += 2 if text[position:position + 2] == '\r\n' else 1
            start, state, quoted, closed = position, 'start', False, None
        else:
            state = 'unquoted'
            position += 1
    if state == 'quoted':
        raise ValueError('Malformed clipboard quoting: an opening quote was not closed.')
    if fields or start < len(text):
        field(len(text))
        record()
    _check(cancel)
    return rows


def _mime_rows(payload, cancel):
    if not isinstance(payload, (bytes, bytearray)) or len(payload) > MAX_BYTES:
        raise ValueError('Internal clipboard MIME must contain at most 4 MiB of bytes.')
    try:
        text = payload.decode('utf-8')
        # Reject delimiter-dense or deeply nested JSON before materializing it.
        depth = strings = nulls = containers = commas = 0
        quoted = escaped = False
        for index, character in enumerate(text):
            if index % 4096 == 0:
                _check(cancel)
            if quoted:
                if escaped:
                    escaped = False
                elif character == '\\':
                    escaped = True
                elif character == '"':
                    quoted = False
            elif character == '"':
                quoted, strings = True, strings + 1
            elif character in '[{':
                depth, containers = depth + 1, containers + 1
            elif character in ']}':
                depth -= 1
            elif character == 'n':
                nulls += 1
            elif character == ',':
                commas += 1
            if (depth > 3 or containers > MAX_CELLS + 2
                    or strings + nulls > MAX_CELLS + 2 or commas > MAX_CELLS):
                raise ValueError('Invalid or oversized internal clipboard rectangle.')
        value = json.loads(text)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError('Malformed internal clipboard MIME.') from exc
    if (not isinstance(value, dict) or set(value) != {'version', 'rows'}
            or type(value['version']) is not int or value['version'] != 1):
        raise ValueError('Unsupported internal clipboard MIME version or shape.')
    return PasteData(value['rows'])


def parse_clipboard(text, *, mime=None, fmt=_CLIPBOARD_FORMAT, cancel=None):
    _check(cancel)
    if mime is not None:
        return _mime_rows(mime, cancel)
    if not isinstance(fmt, CsvFormat):
        raise ValueError('Invalid clipboard CSV format.')  # noqa: TRY004
    rows = _records(_text(text), fmt, cancel)
    if fmt.header:
        rows = rows[1:]
    return PasteData(rows)


def encode_mime(data):
    data = data if isinstance(data, PasteData) else PasteData(data)
    payload = json.dumps({'version': 1, 'rows': data.rows}, ensure_ascii=False,
                         separators=(',', ':')).encode('utf-8')
    if len(payload) > MAX_BYTES:
        raise ValueError('Internal clipboard MIME is limited to 4 MiB.')
    return payload


def suggest_format(text):
    text = _text(text)
    candidates = []
    # Suggestions never accept data: the dialog parses the complete reviewed input.
    for delimiter in ('\t', ',', ';', '|'):
        fmt = CsvFormat(delimiter, header=False)
        try:
            rows = _records(text[:32768], fmt, None)
        except ValueError:
            continue
        if rows and len(rows[0]) > 1:
            candidates.append((len(rows[0]), fmt))
    if not candidates:
        return CsvFormat('\t', header=False), True
    return max(candidates, key=lambda item: item[0])[1], len(candidates) != 1


def _allocator(next_row_id, appended, before, cancel):
    if type(next_row_id) is not int or not NEW_ROW <= next_row_id <= MAX_ROW_ID:
        raise ValueError('Invalid next row identity.')
    proposed = next_row_id + appended
    if proposed > MAX_ROW_ID:
        raise ValueError('Paste would exhaust the row identity allocator.')
    if appended and before.versions:
        with before.store.connection(cancel) as db:
            maximum = db.execute(
                'SELECT max(rid) FROM patches WHERE version IN (SELECT value FROM json_each(?)) AND rid>=?',
                (json.dumps(before.versions), NEW_ROW),
            ).fetchone()[0]
        if maximum is not None and next_row_id <= maximum:
            raise ValueError('The next row identity collides with existing inserted rows.')
    cancel.check()
    return proposed


@dataclass(frozen=True)
class PastePlan:
    data: PasteData
    top: int
    columns: tuple[str, ...]
    target_ids: tuple[int, ...]
    preview: tuple[tuple, ...]
    overwritten_rows: int
    appended_rows: int
    changed_cells: int
    next_row_id: int
    before: DiskEdits
    _initial_row_id: int
    _changes: tuple[tuple[tuple[int, int], str | None], ...]
    _sources: tuple[tuple[Path, tuple], ...]

    def _check_sources(self, cancel):
        cancel.check()
        if any(file_revision(path) != revision for path, revision in self._sources):
            raise ValueError('The source CSV changed. Prepare a new paste preview.')

    def prepare(self, edits, *, allow_append=False, cancel=None):
        cancel = cancel or Cancellation()
        self._check_sources(cancel)
        if type(allow_append) is not bool:
            raise ValueError('Invalid append approval.')
        if self.before != edits:
            raise ValueError('The edit snapshot changed. Prepare a new paste preview.')
        if self.appended_rows and not allow_append:
            raise ValueError('Approve appending the additional rows before applying the paste.')
        proposed = _allocator(self._initial_row_id, self.appended_rows, self.before, cancel)

        def changes():
            for patch in self._changes:
                cancel.check()
                yield patch
            self._check_sources(cancel)

        after = self.before if not self._changes else self.before.updated(changes(), cancel=cancel)
        self._check_sources(cancel)
        if self.before != edits:
            raise ValueError('The edit snapshot changed. Prepare a new paste preview.')
        return DiskBatch(self.before, after, self.changed_cells), proposed

    def close(self):
        """Plans own no temporary result resources after preview has returned."""


@retry_csv_read
def preview_paste(path, selection, edits, top, columns, data, *, next_row_id, fmt=_SOURCE_FORMAT,
                  cancel=None, result=None, document=None):
    cancel = cancel or Cancellation()
    cancel.check()
    if not isinstance(data, PasteData):
        raise ValueError('Parse and validate the clipboard before preparing a paste.')  # noqa: TRY004
    if type(top) is not int or top < 0:
        raise ValueError('Paste starts at a nonnegative current-view row.')
    if (not isinstance(columns, (tuple, list)) or len(columns) != data.width
            or any(not isinstance(name, str) or not name for name in columns)
            or len(set(columns)) != len(columns)):
        raise ValueError('Clipboard columns must fit a unique visible target column rectangle.')
    columns = tuple(columns)
    path = Path(path).resolve(strict=True)
    document = Path(document or path).resolve(strict=True)
    sources = tuple((source, file_revision(source)) for source in dict.fromkeys((path, document)))
    before = _snapshot(edits, cancel)
    _allocator(next_row_id, 0, before, cancel)
    from csv_workbench.core import effective_columns

    source_columns = effective_columns(read_columns(path, fmt=fmt, cancel=cancel), before)
    if missing := set(columns).difference(_visible_columns(source_columns, selection)):
        raise ValueError(f'Column is not visible in the current CSV view: {min(missing)}')
    indices = tuple(source_columns.index(name) for name in columns)
    owned = result is None
    view_selection = selection
    try:
        if owned:
            view_selection = replace(selection, visible_columns=columns, column_order=columns)
            result = prepare_editable_result(path, view_selection, before, cancel=cancel, fmt=fmt)
        with _view(path, view_selection, before, None, fmt, cancel, result) as view:
            prepared, _, visible, count, _, check_source = view
            if top > count:
                raise ValueError('Paste starts beyond the end of the current CSV view.')
            overwritten = min(data.height, count - top)
            appended = data.height - overwritten
            proposed = _allocator(next_row_id, appended, before, cancel)
            targets, changes, preview = [], [], []
            changed = 0
            if overwritten:
                span = VirtualRange(top, top + overwritten - 1, columns)
                with closing(_selected_rows(prepared, visible, span, cancel)) as rows:
                    for offset, (identity, values) in enumerate(rows):
                        cancel.check()
                        targets.append(identity)
                        for name, column, old, new in zip(columns, indices, values, data.rows[offset], strict=True):
                            if old != new:
                                changes.append(((identity, column), new))
                                changed += 1
                                if len(preview) < 100:
                                    preview.append((top + offset + 1, name, old, new))
                if len(targets) != overwritten:
                    raise ValueError('The paste target view changed during preparation.')
            for offset in range(overwritten, data.height):
                cancel.check()
                identity = next_row_id + offset - overwritten
                targets.append(identity)
                patches = [((identity, column), value) for column, value in zip(indices, data.rows[offset], strict=True)
                           if value is not None]
                changes.extend(patches or [((identity, indices[0]), None)])
                changed += data.width
                for name, value in zip(columns, data.rows[offset], strict=True):
                    if len(preview) < 100:
                        preview.append((top + offset + 1, name, None, value))
            check_source()
        plan = PastePlan(data, top, columns, tuple(targets), tuple(preview), overwritten, appended,
                         changed, proposed, before, next_row_id, tuple(changes), sources)
        plan._check_sources(cancel)
        return plan
    finally:
        if owned and result is not None:
            result.scratch.cleanup()

"""Review complete CSV-view transformations without changing the document."""

import json
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from csv_workbench.core import (
    Cancellation,
    CsvFormat,
    effective_columns,
    file_revision,
    prepare_editable_result,
    read_columns,
)
from csv_workbench.edits import MISSING, DiskBatch, DiskEdits
from csv_workbench.selection_range import (
    VirtualRange,
    _result_info,
    _selected_rows,
    _visible_columns,
)

MAX_LITERAL_BYTES = 65_536
PREVIEW_LIMIT = 100
PREVIEW_CHARACTERS = 1024
_OPERATIONS = frozenset((
    'strip', 'upper', 'lower', 'add-prefix', 'add-suffix', 'remove-prefix', 'remove-suffix',
    'empty-to-null', 'null-to-empty',
))
_LITERAL_OPERATIONS = frozenset(('add-prefix', 'add-suffix', 'remove-prefix', 'remove-suffix'))


@dataclass(frozen=True)
class TransformSpec:
    operation: str
    literal: str = ''

    def __post_init__(self):
        if not isinstance(self.operation, str) or self.operation not in _OPERATIONS:
            raise ValueError('Choose a supported cell transformation.')
        if not isinstance(self.literal, str):
            raise ValueError('A transformation literal must be text.')  # noqa: TRY004
        if self.operation not in _LITERAL_OPERATIONS:
            if self.literal:
                raise ValueError('This transformation does not use a literal.')
            return
        if not self.literal:
            raise ValueError('Enter a nonempty literal prefix or suffix.')
        if len(self.literal) > MAX_LITERAL_BYTES:
            raise ValueError('Transformation literals are limited to 65,536 UTF-8 bytes.')
        try:
            size = len(self.literal.encode('utf-8'))
        except UnicodeEncodeError as exc:
            raise ValueError('A transformation literal must be valid UTF-8 text.') from exc
        if size > MAX_LITERAL_BYTES:
            raise ValueError('Transformation literals are limited to 65,536 UTF-8 bytes.')

    def transform(self, value):
        """Apply explicit Python Unicode semantics to one nullable CSV value."""
        if self.operation == 'null-to-empty':
            return '' if value is None else value
        if value is None:
            return None
        if self.operation == 'empty-to-null':
            return None if value == '' else value
        if self.operation == 'strip':
            return value.strip()
        if self.operation == 'upper':
            return value.upper()
        if self.operation == 'lower':
            return value.lower()
        if self.operation == 'add-prefix':
            return self.literal + value
        if self.operation == 'add-suffix':
            return value + self.literal
        if self.operation == 'remove-prefix':
            return value.removeprefix(self.literal)
        return value.removesuffix(self.literal)


@dataclass(frozen=True)
class PreviewValue:
    text: str | None
    length: int
    truncated: bool

    @classmethod
    def from_value(cls, value):
        length = len(value) if value is not None else 0
        return cls(value[:PREVIEW_CHARACTERS] if value is not None else None,
                   length, length > PREVIEW_CHARACTERS)


@dataclass(frozen=True)
class TransformPreview:
    row: int
    column: PreviewValue
    before: PreviewValue
    after: PreviewValue


def _same_edits(before, edits, cancel):
    if isinstance(edits, DiskEdits):
        return (before.store is edits.store and before.versions == edits.versions
                and before.schema == edits.schema)
    if not isinstance(edits, Mapping) or len(before) != len(edits):
        return False
    # Mapping equality can materialize every disk patch in a Python dictionary.
    # Stream instead, retaining only one address and value at a time.
    for key, value in before.items():
        cancel.check()
        if edits.get(key, MISSING) != value:
            return False
    cancel.check()
    return True


def _sources_unchanged(sources, cancel):
    cancel.check()
    try:
        changed = any(file_revision(path) != revision for path, revision in sources)
    except OSError as exc:
        raise ValueError('The source CSV changed. Prepare a new transformation preview.') from exc
    if changed:
        raise ValueError('The source CSV changed. Prepare a new transformation preview.')


class TransformBatch(DiskBatch):
    """A normal history batch with explicit disposal for unpublished results.

    Accepted history owns its snapshots normally. Call close only when rejecting
    a standalone result or rolling back its attempted publication.
    """

    def __init__(self, before, after, count, origin, owned_store=None):
        super().__init__(before, after, count)
        self._origin_store = origin.store
        self._origin_versions = origin.versions
        self._origin_schema = origin.schema
        self._owned_store = owned_store
        self._accepted = self._closed = False

    def matches_before(self, edits):
        return (not self._closed and isinstance(edits, DiskEdits)
                and edits.store is self._origin_store and edits.versions == self._origin_versions
                and edits.schema == self._origin_schema)

    def remap(self, snapshot):
        """Rebind one document snapshot after the complete store was cloned."""
        if self._closed or not isinstance(snapshot, DiskEdits):
            raise ValueError('Use an open transformation batch and a disk edit snapshot.')
        if snapshot.store is not self.before.store and snapshot.store is not self._origin_store:
            raise ValueError('This edit snapshot belongs to another document.')
        return DiskEdits(self.before.store, snapshot.versions, snapshot.count, schema=snapshot.schema,
                         active_count=snapshot._active_count)

    def accept(self):
        """Transfer the cloned store to accepted history and release the origin."""
        if self._closed:
            raise ValueError('This transformation batch was already discarded.')
        self._accepted = True
        self._origin_store = self._origin_versions = self._origin_schema = None

    def close(self):
        if self._closed or self._accepted:
            return
        self._closed = True
        self._origin_store = self._origin_versions = self._origin_schema = None
        store, self._owned_store = self._owned_store, None
        if store is not None:
            store._finalizer()


class TransformPlan:
    """Own disk changes until close; keep the plan alive while prepare is running."""

    def __init__(self, scratch, preview, cells, scanned_rows, columns, spec, before, sources,
                 *, owns_store):
        self.scratch = scratch
        self.preview = tuple(preview)
        self.cells = cells
        self.scanned_rows = scanned_rows
        self.scanned_cells = scanned_rows * len(columns)
        self.columns = columns
        self.spec = spec
        self.before = before
        self._sources = sources
        self._owns_store = owns_store
        self._closed = False
        self._prepared = False

    def _check_open(self):
        if self._closed:
            raise ValueError('This transformation plan is closed. Prepare a new preview.')

    def iter_changes(self, *, cancel=None):
        """Stream exact changed identities and values for application or verification."""
        cancel = cancel or Cancellation()
        self._check_open()
        with (Path(self.scratch.name) / 'changes.jsonl').open(encoding='utf-8') as source:
            for line in source:
                cancel.check()
                row, column, value = json.loads(line)
                yield (row, column), value
        cancel.check()

    def prepare(self, edits, *, cancel=None):
        cancel = cancel or Cancellation()
        self._check_open()
        if self._prepared:
            raise ValueError('This transformation plan was already prepared. Create a new preview.')
        owned_after = None
        try:
            _sources_unchanged(self._sources, cancel)
            if not _same_edits(self.before, edits, cancel):
                raise ValueError('The edit snapshot changed. Prepare a new transformation preview.')

            def changes():
                yield from self.iter_changes(cancel=cancel)
                _sources_unchanged(self._sources, cancel)
                if not _same_edits(self.before, edits, cancel):
                    raise ValueError('The edit snapshot changed. Prepare a new transformation preview.')

            with closing(changes()) as updates:
                batch_before = after = self.before
                if self.cells:
                    owned_after = DiskEdits()
                    # Recovery v2 stores every history descriptor in one database.
                    # Preserve all original generation IDs, including branches
                    # absent from the current snapshot, in an unpublished clone.
                    self.before.store.backup(
                        owned_after.store.path,
                        lambda: _sources_unchanged(self._sources, cancel),
                    )
                    batch_before = DiskEdits(owned_after.store, self.before.versions, self.before.count,
                                             schema=self.before.schema)
                    after = batch_before.updated(updates, cancel=cancel)
            _sources_unchanged(self._sources, cancel)
            if not _same_edits(self.before, edits, cancel):
                raise ValueError('The edit snapshot changed. Prepare a new transformation preview.')
            owned_store = owned_after.store if owned_after is not None else (
                self.before.store if self._owns_store else None
            )
            batch = TransformBatch(batch_before, after, self.cells, self.before, owned_store)
            owned_after = None
            self._prepared = True
            if not self.cells:
                self._owns_store = False  # No-op batches can own the existing mapping snapshot.
            return batch
        except BaseException:
            try:
                if owned_after is not None:
                    owned_after.store._finalizer()
            finally:
                self.close()
            raise

    def close(self):
        if self._closed:
            return
        self._closed = True
        before = self.before
        try:
            self.scratch.cleanup()
        finally:
            try:
                if self._owns_store:
                    self._owns_store = False
                    before.store._finalizer()
            finally:
                self.before = None


def preview_transform(path, selection, edits, columns, spec, *, span=None, fmt=None,
                      cancel=None, document=None):
    """Freeze and scan selected visible columns over the complete effective view."""
    cancel = cancel or Cancellation()
    cancel.check()
    if not isinstance(spec, TransformSpec):
        raise ValueError('Choose a validated transformation before preparing a preview.')  # noqa: TRY004
    if (not isinstance(columns, (tuple, list)) or not columns
            or any(not isinstance(name, str) for name in columns)
            or len(set(columns)) != len(columns)):
        raise ValueError('Select unique visible columns for the transformation.')
    columns = tuple(columns)
    if span is not None and (not isinstance(span, VirtualRange) or span.columns != columns):
        raise ValueError('The transformation range must use the selected visible columns.')
    if not isinstance(edits, Mapping):
        raise ValueError('Use a CSV edit snapshot for the transformation.')  # noqa: TRY004
    fmt = fmt or CsvFormat()
    path = Path(path).resolve(strict=True)
    document = Path(document or path).resolve(strict=True)
    # These inputs deliberately precede every shared parser-retrying helper.
    sources = tuple((source, file_revision(source)) for source in dict.fromkeys((path, document)))
    owns_store = not isinstance(edits, DiskEdits)
    before = edits.copy() if not owns_store else DiskEdits()
    scratch = result = None
    try:
        if owns_store and edits:
            before = before.updated(edits.items(), cancel=cancel)
        _sources_unchanged(sources, cancel)
        source_columns = effective_columns(read_columns(path, fmt=fmt, cancel=cancel), before)
        _sources_unchanged(sources, cancel)
        if missing := set(columns).difference(_visible_columns(source_columns, selection)):
            raise ValueError(f'Column is not visible in the current CSV view: {min(missing)}')
        indices = tuple(source_columns.index(name) for name in columns)
        projected = replace(selection, visible_columns=columns, column_order=columns)
        result = prepare_editable_result(path, projected, before, cancel=cancel, fmt=fmt)
        _sources_unchanged(sources, cancel)
        count = _result_info(result, source_columns, columns, cancel)
        if span is not None and span.bottom >= count:
            raise ValueError('Transformation range extends beyond the current CSV view.')
        scratch = TemporaryDirectory(prefix='csv-transform-')
        preview = []
        cells = scanned_rows = 0
        if count:
            target = span or VirtualRange(0, count - 1, columns)
            with (Path(scratch.name) / 'changes.jsonl').open('w', encoding='utf-8') as output, \
                    closing(_selected_rows(result, columns, target, cancel)) as rows:
                for position, (identity, values) in enumerate(rows, target.top + 1):
                    cancel.check()
                    scanned_rows += 1
                    for name, column, old in zip(columns, indices, values, strict=True):
                        cancel.check()
                        new = spec.transform(old)
                        if old == new:
                            continue
                        output.write(json.dumps([identity, column, new], ensure_ascii=False) + '\n')
                        cells += 1
                        if len(preview) < PREVIEW_LIMIT:
                            preview.append(TransformPreview(
                                position, PreviewValue.from_value(name),
                                PreviewValue.from_value(old), PreviewValue.from_value(new),
                            ))
            if scanned_rows != target.bottom - target.top + 1:
                raise ValueError('The transformation target view changed during preparation.')
        else:
            (Path(scratch.name) / 'changes.jsonl').touch()
        _sources_unchanged(sources, cancel)
        # Finish result cleanup before transferring any other owned resource to
        # a plan: cleanup can fail, and a failed Future retains this frame.
        result.scratch.cleanup()
        result = None
        plan = TransformPlan(scratch, preview, cells, scanned_rows, columns, spec, before, sources,
                             owns_store=owns_store)
        scratch = None  # Transfer owned disk state to the reviewed plan.
        owns_store = False
        return plan
    except BaseException:
        if scratch is not None:
            scratch.cleanup()
        if owns_store:
            before.store._finalizer()
        raise
    finally:
        if result is not None:
            result.scratch.cleanup()

"""Review immutable edit snapshots on disk, without loading every change into RAM."""

import json
import sqlite3
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from csv_workbench.core import Cancellation, CsvFormat, file_revision, iter_csv_rows, utf8_source
from csv_workbench.edits import MISSING, NEW_ROW, DiskBatch, DiskEdits

PAGE_SIZE = 100
PREVIEW_CHARS = 1000


@dataclass(frozen=True)
class ReviewEntry:
    id: int
    row_id: int
    column: int
    kind: str
    before: str | None
    after: str | None
    before_truncated: bool = False
    after_truncated: bool = False


@dataclass
class ChangeReview:
    scratch: TemporaryDirectory
    source: Path
    headers: tuple
    revision: tuple
    saved: DiskEdits
    current: DiskEdits
    total: int
    cells: int
    added: int
    deleted: int

    @property
    def path(self):
        return Path(self.scratch.name) / 'review.sqlite'

    def close(self):
        self.scratch.cleanup()

    def check(self, cancel):
        cancel.check()
        if file_revision(self.source) != self.revision:
            raise ValueError('The base CSV changed; refresh the changes review.')

    @contextmanager
    def connection(self, cancel):
        try:
            with closing(sqlite3.connect(self.path)) as db:
                db.execute('PRAGMA cache_size=-8192')
                db.execute('PRAGMA temp_store=FILE')
                db.set_progress_handler(lambda: int(cancel.cancelled), 10000)
                yield db
        except sqlite3.Error as error:
            cancel.check()
            raise OSError(f'Changes review: {error}') from error

    def page(self, offset=0, *, cancel=None):
        cancel = cancel or Cancellation()
        if type(offset) is not int or offset < 0:
            raise ValueError('The review page offset must be nonnegative.')
        self.check(cancel)
        with self.connection(cancel) as db:
            rows = db.execute('''
                SELECT seq,rid,col,kind,
                       CASE WHEN before='' THEN X'' ELSE substr(CAST(before AS BLOB),1,?) END,
                       CASE WHEN after='' THEN X'' ELSE substr(CAST(after AS BLOB),1,?) END,
                       coalesce(length(CAST(before AS BLOB))>?,0),
                       coalesce(length(CAST(after AS BLOB))>?,0)
                FROM entries WHERE seq>? ORDER BY seq LIMIT ?
            ''', (4 * PREVIEW_CHARS, 4 * PREVIEW_CHARS, 4 * PREVIEW_CHARS, 4 * PREVIEW_CHARS,
                  offset, PAGE_SIZE)).fetchall()
        self.check(cancel)
        entries = []
        for seq, rid, column, kind, before, after, before_more, after_more in rows:
            # A bounded UTF-8 prefix retains embedded NUL; SQLite's text substr stops there.
            before = None if before is None else before.decode('utf-8', errors='ignore')
            after = None if after is None else after.decode('utf-8', errors='ignore')
            entries.append(ReviewEntry(
                seq, rid, column, kind,
                None if before is None else before[:PREVIEW_CHARS],
                None if after is None else after[:PREVIEW_CHARS],
                bool(before_more or before is not None and len(before) > PREVIEW_CHARS),
                bool(after_more or after is not None and len(after) > PREVIEW_CHARS),
            ))
        return entries

    def prepare(self, current_edits, ids=None, *, cancel=None):
        """Return one Undo batch; never publish it or modify either input snapshot."""
        cancel = cancel or Cancellation()
        self.check(cancel)
        before = current_edits.copy()
        if before != self.current:
            raise ValueError('The document edits changed; refresh the changes review.')
        if ids is not None:
            ids = list(ids)
            if not ids or len(ids) > PAGE_SIZE or any(type(seq) is not int for seq in ids):
                raise ValueError('Select between 1 and 100 changes, or revert all changes.')
            ids = sorted(set(ids))
        with self.connection(cancel) as db:
            where, params = ('', ()) if ids is None else (
                ' WHERE seq IN (SELECT value FROM json_each(?))', (json.dumps(ids),),
            )
            count = db.execute('SELECT count(*) FROM entries' + where, params).fetchone()[0]
            if ids is not None and count != len(ids):
                raise ValueError('The selected review entries no longer exist.')
            if not count:
                return DiskBatch(before, before, 0)
            with closing(db.execute('SELECT rid,col,val,missing FROM reverts' + where +
                                    ' ORDER BY seq,rid,col', params)) as cursor:
                def changes():
                    while batch := cursor.fetchmany(2048):
                        for rid, column, value, missing in batch:
                            cancel.check()
                            yield (rid, column), MISSING if missing else value
                    self.check(cancel)

                with closing(changes()) as rows:
                    after = before.updated(rows, cancel=cancel)
        self.check(cancel)
        return DiskBatch(before, after, count)


def _row_pairs(saved, current, cancel):
    with closing(saved.iter_rows(cancel=cancel)) as old, closing(
        current.iter_rows(cancel=cancel)
    ) as new:
        before, after = next(old, None), next(new, None)
        while before is not None or after is not None:
            cancel.check()
            rid = min(item[0] for item in (before, after) if item is not None)
            old_cells = before[1] if before is not None and before[0] == rid else {}
            new_cells = after[1] if after is not None and after[0] == rid else {}
            yield rid, old_cells, new_cells
            if before is not None and before[0] == rid:
                before = next(old, None)
            if after is not None and after[0] == rid:
                after = next(new, None)


def review_changes(base_path, headers, saved_edits, current_edits, *, fmt=None, cancel=None):
    cancel = cancel or Cancellation()
    cancel.check()
    source = Path(base_path).resolve(strict=True)
    headers = tuple(headers)
    if not headers:
        raise ValueError('Open a CSV before reviewing changes.')
    saved, current = saved_edits.copy(), current_edits.copy()
    if saved.schema is not None or current.schema is not None:
        # A schema-changing history can include deleted/noncontiguous identities.
        # The existing cell-only review assumes one unchanged physical schema.
        # Reject it explicitly rather than attributing an old value to a new field.
        schema = current.schema
        changed_binding = schema is not None and (
            len(schema.columns) != len(schema.base_headers)
            or any(column.id != index or column.source_index != index
                   or column.name != schema.base_headers[index]
                   for index, column in enumerate(schema.columns))
        )
        if saved.schema != current.schema or changed_binding:
            raise ValueError(
                'Cell changes review is unavailable after column schema edits. '
                'Use Undo/Redo for column changes, or reopen the saved CSV to establish a new baseline.'
            )
    revision = file_revision(source)
    scratch = TemporaryDirectory(prefix='csv-change-review-')
    plan = ChangeReview(scratch, source, headers, revision, saved, current, 0, 0, 0, 0)
    try:
        with plan.connection(cancel) as db, db, ExitStack() as stack:
            db.executescript('''
                CREATE TABLE entries(seq INTEGER PRIMARY KEY,rid INTEGER,col INTEGER,
                                     kind TEXT,before TEXT,after TEXT);
                CREATE TABLE reverts(seq INTEGER,rid INTEGER,col INTEGER,val TEXT,missing INTEGER);
                CREATE INDEX revert_entry ON reverts(seq);
            ''')
            base_rows = None
            base_index, base_value = -1, None

            def original_row(rid):
                nonlocal base_rows, base_index, base_value
                if base_rows is None:
                    canonical = stack.enter_context(utf8_source(source, cancel, fmt or CsvFormat()))
                    base_rows = stack.enter_context(closing(
                        iter_csv_rows(canonical, headers, cancel, fmt or CsvFormat()),
                    ))
                while base_index < rid:
                    cancel.check()
                    base_value = next(base_rows, None)
                    base_index += 1
                    if base_value is None:
                        raise ValueError('The original CSV does not contain a reviewed row.')
                return base_value

            def entry(rid, column, kind, before, after, reverts):
                cancel.check()
                plan.total += 1
                db.execute('INSERT INTO entries VALUES (?,?,?,?,?,?)',
                           (plan.total, rid, column, kind, before, after))
                db.executemany('INSERT INTO reverts VALUES (?,?,?,?,?)', (
                    (plan.total, rid, col, None if value is MISSING else value, value is MISSING)
                    for col, value in reverts
                ))

            with closing(_row_pairs(saved, current, cancel)) as rows:
                for rid, before, after in rows:
                    if rid < 0 or any(not -1 <= col < len(headers) for col in before.keys() | after.keys()):
                        raise ValueError('An edit address is outside the CSV columns.')
                    old_present = -1 not in before and (rid < NEW_ROW or any(col >= 0 for col in before))
                    new_present = -1 not in after and (rid < NEW_ROW or any(col >= 0 for col in after))
                    if old_present != new_present:
                        changes = [(-1, before.get(-1, MISSING))]
                        if rid >= NEW_ROW and not old_present and not before:
                            changes = [(col, MISSING) for col in after]
                        elif rid >= NEW_ROW and old_present and not any(col >= 0 for col in after):
                            changes.extend((col, value) for col, value in before.items() if col >= 0)
                        kind = 'row-added' if new_present else 'row-deleted'
                        entry(rid, -1, kind, None, None, changes)
                        if new_present:
                            plan.added += 1
                        else:
                            plan.deleted += 1
                        continue
                    if not old_present:
                        continue
                    for column in sorted(before.keys() | after.keys()):
                        if column < 0:
                            continue
                        old_value, new_value = before.get(column, MISSING), after.get(column, MISSING)
                        if old_value == new_value:
                            continue
                        if rid >= NEW_ROW:
                            old_value = None if old_value is MISSING else old_value
                            new_value = None if new_value is MISSING else new_value
                        elif old_value is MISSING or new_value is MISSING:
                            original = original_row(rid)[column]
                            old_value = original if old_value is MISSING else old_value
                            new_value = original if new_value is MISSING else new_value
                        if old_value != new_value:
                            # A NULL patch also keeps an appended row alive when its last edit is reverted.
                            target = old_value if rid >= NEW_ROW else before.get(column, MISSING)
                            entry(rid, column, 'cell', old_value, new_value, [(column, target)])
                            plan.cells += 1
            plan.check(cancel)
        return plan
    except BaseException:
        scratch.cleanup()
        raise

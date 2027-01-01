"""Disk-backed immutable edit generations and constant-size Undo snapshots."""

import json
import shutil
import sqlite3
from collections.abc import MutableMapping
from contextlib import closing, contextmanager
from itertools import groupby, islice
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from weakref import finalize

from csv_workbench.schema import MAX_COLUMN_ID, MAX_SCHEMA_REVISION, DocumentSchema

MISSING = object()
NEW_ROW = 1 << 62
PATCH_BATCH_BYTES = 4 * 2**20


def bounded_patch_batches(rows, *, maximum_rows, value_index):
    """Bound retained text and its worst-case JSON escaping, allowing one large cell."""
    batch, size = [], 0
    for row in rows:
        value = row[value_index]
        cost = 128 + (6 * len(value) if isinstance(value, str) else 0)
        if batch and (len(batch) >= maximum_rows or size + cost > PATCH_BATCH_BYTES):
            yield batch
            batch, size = [], 0
        batch.append(row)
        size += cost
    if batch:
        yield batch


class EditStore:
    def __init__(self):
        self.scratch = TemporaryDirectory(prefix="csv-edits-")
        self.path = Path(self.scratch.name) / "edits.sqlite"
        self.lock = RLock()
        self.cache_lock = RLock()
        self.db = self.connect()
        self._finalizer = finalize(self, self._cleanup, self.db, self.scratch)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE versions (id INTEGER PRIMARY KEY, count INTEGER NOT NULL, columns TEXT NOT NULL DEFAULT '[]', structural INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE patches (
                version INTEGER, rid INTEGER, col INTEGER, val TEXT, missing INTEGER NOT NULL,
                PRIMARY KEY(version, rid, col)
            ) WITHOUT ROWID;
            CREATE INDEX address ON patches(rid, col, version);
        """)

    def connect(self):
        db = sqlite3.connect(self.path, check_same_thread=False, timeout=60)
        db.execute("PRAGMA cache_size=-8192")
        db.execute("PRAGMA temp_store=FILE")
        return db

    def allocate(self, key, minimum):
        """Reserve identities across Undo branches; old databases migrate lazily."""
        with self.lock, self.db:
            self.db.execute('CREATE TABLE IF NOT EXISTS schema_sequence (key TEXT PRIMARY KEY, next INTEGER NOT NULL)')
            row = self.db.execute('SELECT next FROM schema_sequence WHERE key=?', (key,)).fetchone()
            value = max(minimum, row[0] if row else minimum)
            if key == 'column' and value >= MAX_COLUMN_ID:
                raise ValueError('The document has exhausted its column identities.')
            if key == 'revision' and value >= MAX_SCHEMA_REVISION:
                raise ValueError('The document has exhausted its schema revisions.')
            self.db.execute('INSERT OR REPLACE INTO schema_sequence VALUES (?,?)', (key, value + 1))
            return value

    @contextmanager
    def connection(self, cancel=None):
        try:
            with closing(self.connect()) as db:
                if cancel is not None:
                    db.set_progress_handler(lambda: int(cancel.cancelled), 10000)
                yield db
        except sqlite3.Error as exc:
            if cancel is not None:
                cancel.check()
            raise OSError(f"Edit database: {exc}") from exc

    @staticmethod
    def _cleanup(db, scratch):
        # Windows cannot remove the directory while SQLite still has its files open.
        db.close()
        scratch.cleanup()

    def backup(self, destination, check=lambda: None):
        with self.connection() as source, closing(sqlite3.connect(destination)) as output:
            def progress(*_):
                check()
            source.backup(output, pages=256, progress=progress)
            check()

    def rows(self, versions, *, cancel=None, ordered=False):
        if not versions:
            return
        with self.connection(cancel) as db:
            if len(versions) == 1:
                sql = "SELECT rid,col,val,missing FROM patches WHERE version=?"
                params = versions
            else:
                sql = """
                    SELECT p.rid,p.col,p.val,p.missing FROM patches p
                    JOIN (SELECT rid,col,max(version) AS version FROM patches
                          WHERE version IN (SELECT value FROM json_each(?)) GROUP BY rid,col) latest
                    USING(version,rid,col)
                """
                params = (json.dumps(versions),)
            if ordered:
                sql += " ORDER BY rid,col"
            with closing(db.execute(sql, params)) as cursor:
                for row in cursor:
                    if cancel is not None:
                        cancel.check()
                    yield row


class DiskEdits(MutableMapping):
    def __init__(self, store=None, versions=(), count=0, *, schema=None, active_count=None):
        self.store = store or EditStore()
        self.versions = tuple(versions)
        self.count = count
        self.writable = False
        self.schema = schema
        self._active_count = active_count
        if schema is not None and active_count is None:
            self._active_count = self._count_active()

    def copy(self):
        self.writable = False
        return DiskEdits(self.store, self.versions, self.count, schema=self.schema,
                         active_count=self._active_count)

    def __len__(self):
        return self.count if self._active_count is None else self._active_count

    def __bool__(self):
        return bool(len(self)) or (self.schema is not None and self.schema.changed)

    def _stable_key(self, key):
        row, column = key
        if self.schema is not None and column != -1:
            if type(column) is not int or not 0 <= column < len(self.schema.columns):
                raise KeyError(key)
            column = self.schema.columns[column].id
        return row, column

    def _logical_columns(self):
        return ({column.id: index for index, column in enumerate(self.schema.columns)} | {-1: -1}
                if self.schema is not None else None)

    def _count_active(self, cancel=None):
        if self.schema is None or not self.versions:
            return self.count
        active = {column.id for column in self.schema.columns}
        if len(active) == self.schema.next_id:
            return self.count
        with self.store.connection(cancel) as db:
            row = db.execute('''
                SELECT count(*) FROM patches p JOIN (
                    SELECT rid,col,max(version) AS version FROM patches
                    WHERE version IN (SELECT value FROM json_each(?)) GROUP BY rid,col
                ) latest USING(version,rid,col)
                WHERE NOT p.missing AND (p.col=-1 OR p.col IN (SELECT value FROM json_each(?)))
            ''', (json.dumps(self.versions), json.dumps(sorted(active)))).fetchone()
            return row[0]

    def __getitem__(self, key):
        return self._raw_value(self._stable_key(key))

    def _raw_value(self, key):
        if not self.versions:
            raise KeyError(key)
        with self.store.lock:
            row = self.store.db.execute("""
                SELECT val,missing FROM patches WHERE rid=? AND col=?
                AND version IN (SELECT value FROM json_each(?)) ORDER BY version DESC LIMIT 1
            """, (*key, json.dumps(self.versions))).fetchone()
        if row is None or row[1]:
            raise KeyError(key)
        return row[0]

    def __iter__(self):
        columns = self._logical_columns()
        for row, col, _, missing in self.store.rows(self.versions):
            if not missing and (columns is None or col in columns):
                yield row, columns[col] if columns is not None else col

    def items(self):
        columns = self._logical_columns()
        for row, col, value, missing in self.store.rows(self.versions):
            if not missing and (columns is None or col in columns):
                yield (row, columns[col] if columns is not None else col), value

    def iter_rows(self, *, cancel):
        """Stream a frozen snapshot's active patches in source-row order."""
        snapshot = self.copy()
        columns = snapshot._logical_columns()

        def rows():
            cancel.check()
            with closing(snapshot.store.rows(snapshot.versions, cancel=cancel, ordered=True)) as patches:
                for rid, group in groupby(patches, key=lambda patch: patch[0]):
                    cancel.check()
                    cells = {(columns[col] if columns is not None else col): value
                             for _, col, value, missing in group
                             if not missing and (columns is None or col in columns)}
                    cancel.check()
                    if cells:
                        yield rid, cells

        return rows()

    def __eq__(self, other):
        if isinstance(other, DiskEdits):
            return (self.store is other.store and self.versions == other.versions
                    and self.schema == other.schema)
        return super().__eq__(other)

    def _version(self, db=None):
        db = db or self.store.db
        if not self.writable:
            cursor = db.execute("INSERT INTO versions(count) VALUES (?)", (self.count,))
            self.versions += (cursor.lastrowid,)
            self.writable = True
        return self.versions[-1]

    def _write(self, key, value):
        key = self._stable_key(key)
        original = self.versions, self.count, self.writable, self._active_count
        try:
            with self.store.lock, self.store.db:
                try:
                    self._raw_value(key)
                    exists = True
                except KeyError:
                    exists = False
                if value is MISSING and not exists:
                    raise KeyError(key)
                version = self._version()
                self.store.db.execute("INSERT OR REPLACE INTO patches VALUES (?,?,?,?,?)",
                                      (version, *key, None if value is MISSING else value, value is MISSING))
                self.count += (-1 if value is MISSING else int(not exists))
                if self._active_count is not None:
                    self._active_count += (-1 if value is MISSING else int(not exists))
                columns, structural = self.store.db.execute('SELECT columns,structural FROM versions WHERE id=?', (version,)).fetchone()
                self.store.db.execute("UPDATE versions SET count=?,columns=?,structural=? WHERE id=?",
                                      (self.count, json.dumps(sorted(set(json.loads(columns)) | {key[1]})),
                                       structural or key[0] >= NEW_ROW or key[1] == -1, version))
        except sqlite3.Error as exc:
            self.versions, self.count, self.writable, self._active_count = original
            raise OSError(f"Edit database: {exc}") from exc

    def __setitem__(self, key, value):
        self._write(key, value)

    def __delitem__(self, key):
        self._write(key, MISSING)

    def clear(self):
        self.versions, self.count, self.writable = (), 0, False
        self._active_count = 0 if self.schema is not None else None

    def updated(self, changes, *, cancel, appended_columns=()):
        """Build a new generation transactionally; never modify the caller's snapshot."""
        appended = set(appended_columns)
        if any(type(column) is not int or column < 0 for column in appended):
            raise ValueError('Appended columns need nonnegative stable identities.')
        if appended and (self.schema is None or not appended.issubset(
            column.id for column in self.schema.columns if column.source_index is None
        )):
            raise ValueError('Appended identities must belong to generated columns in this schema.')
        result = self.copy()
        with self.store.connection(cancel) as db, db:
            if appended and db.execute('''
                SELECT 1 FROM versions v,json_each(v.columns) c
                WHERE v.id IN (SELECT value FROM json_each(?))
                AND c.value IN (SELECT value FROM json_each(?)) LIMIT 1
            ''', (json.dumps(self.versions), json.dumps(sorted(appended)))).fetchone():
                raise ValueError('Appended column identities already contain edits.')
            version = result._version(db)
            columns, structural, written = set(), False, 0
            rows = ((version, *self._stable_key(key), None if value is MISSING else value, value is MISSING)
                    for key, value in changes)
            if appended:
                batches = bounded_patch_batches(rows, maximum_rows=2048, value_index=3)
            else:
                batches = iter(lambda: list(islice(rows, 2048)), [])
            for batch in batches:
                cancel.check()
                if appended and any(row[2] not in appended or row[4] for row in batch):
                    raise ValueError('Appended edits must set only fresh column identities.')
                written += len(batch)
                columns.update(row[2] for row in batch)
                structural = structural or any(row[1] >= NEW_ROW or row[2] == -1 for row in batch)
                conflict = '' if appended else 'OR REPLACE'
                db.execute(f"""
                    INSERT {conflict} INTO patches
                    SELECT value->>0,value->>1,value->>2,value->>3,value->>4 FROM json_each(?)
                """, (json.dumps(batch, ensure_ascii=False),))
            cancel.check()
            if appended:
                # Strict INSERT guarantees unique new addresses. No latest-generation
                # regroup of tens of millions of new column cells is necessary.
                count = self.count + written
            elif not self.count and len(result.versions) == 1:
                count = db.execute(
                    "SELECT count(*) FROM patches WHERE version=? AND NOT missing", (version,),
                ).fetchone()[0]
            elif written <= 10000:
                count = self.count + db.execute("""
                    SELECT coalesce(sum((NOT n.missing) - coalesce((
                        SELECT NOT p.missing FROM patches p WHERE p.rid=n.rid AND p.col=n.col
                        AND p.version IN (SELECT value FROM json_each(?))
                        ORDER BY p.version DESC LIMIT 1
                    ),0)),0) FROM patches n WHERE n.version=?
                """, (json.dumps(self.versions), version)).fetchone()[0]
            else:
                count = db.execute("""
                    SELECT count(*) FROM patches p JOIN (
                        SELECT rid,col,max(version) AS version FROM patches
                        WHERE version IN (SELECT value FROM json_each(?)) GROUP BY rid,col
                    ) latest USING(version,rid,col) WHERE NOT p.missing
                """, (json.dumps(result.versions),)).fetchone()[0]
            cancel.check()
            db.execute("UPDATE versions SET count=?,columns=?,structural=? WHERE id=?",
                       (count, json.dumps(sorted(columns)), structural, version))
        result.count, result.writable = count, False
        if self._active_count is not None:
            result._active_count = self._active_count + count - self.count
        return result

    @property
    def columns(self):
        with self.store.lock:
            columns = {col for row in self.store.db.execute(
                "SELECT columns FROM versions WHERE id IN (SELECT value FROM json_each(?))",
                (json.dumps(self.versions),),
            ) for col in json.loads(row[0])}
        logical = self._logical_columns()
        return columns if logical is None else {logical[col] for col in columns if col in logical}

    @property
    def structural(self):
        if self.schema is not None and self.schema.changed:
            return True
        with self.store.lock:
            return self.store.db.execute("""
                SELECT 1 FROM versions WHERE id IN (SELECT value FROM json_each(?))
                AND structural LIMIT 1
            """, (json.dumps(self.versions),)).fetchone() is not None

    def load(self, connection, cancel):
        """Bridge SQLite to DuckDB through bounded Parquet batches."""
        self.writable = False
        import polars as pl

        paths = []
        for version in self.versions:
            cancel.check()
            directory = Path(self.store.scratch.name) / f"{version}.parquet"
            with self.store.cache_lock:
                cancel.check()
                if not directory.exists():
                    with TemporaryDirectory(dir=self.store.scratch.name) as temporary:
                        root = Path(temporary)
                        with self.store.connection(cancel) as db, closing(db.execute(
                            'SELECT rid,col,val,missing FROM patches WHERE version=?', (version,),
                        )) as cursor:
                            batches = bounded_patch_batches(cursor, maximum_rows=32768, value_index=2)
                            for part, batch in enumerate(batches):
                                cancel.check()
                                frame = pl.DataFrame(batch, orient='row', schema={
                                    'rid': pl.Int64, 'col': pl.Int32, 'val': pl.String, 'missing': pl.Int32,
                                }).with_columns(pl.lit(version, dtype=pl.Int64).alias('generation'))
                                frame.write_parquet(root / f'{part}.parquet')
                        cancel.check()
                        root.rename(directory)
            paths.extend(str(path) for path in directory.glob('*.parquet'))
        if not paths:
            connection.execute('CREATE TEMP TABLE cell_edits (rid BIGINT,col INTEGER,val VARCHAR)')
            return
        sql = 'SELECT * FROM read_parquet(?)'
        if len(self.versions) > 1:
            sql += ' QUALIFY row_number() OVER (PARTITION BY rid,col ORDER BY generation DESC)=1'
        cancel.check()
        if self.schema is None:
            connection.execute(f"CREATE TEMP TABLE cell_edits AS SELECT rid,col,val FROM ({sql}) WHERE NOT missing", [paths])
        else:
            mapping = json.dumps(list(self._logical_columns().items()))
            connection.execute(f'''CREATE TEMP TABLE cell_edits AS
                SELECT e.rid,CAST(m.value->>1 AS INTEGER) AS col,e.val FROM ({sql}) e
                JOIN json_each(?) m ON e.col=CAST(m.value->>0 AS INTEGER) WHERE NOT e.missing''',
                               [paths, mapping])

    def descriptor(self):
        return {'versions': list(self.versions), 'count': self.count,
                **({'schema': self.schema.to_dict()} if self.schema is not None else {})}

    def with_schema(self, schema, *, cancel=None):
        if not isinstance(schema, DocumentSchema):
            raise ValueError('Invalid document column schema.')  # noqa: TRY004
        if self.schema is not None and schema.base_headers != self.schema.base_headers:
            raise ValueError('The document schema belongs to another CSV.')
        if self.schema is not None:
            bindings = {column.id: (column.source_index, column.default)
                        for column in self.schema.columns}
            if any(column.id in bindings and bindings[column.id] != (column.source_index, column.default)
                   for column in schema.columns):
                raise ValueError('An existing column identity changed its source binding.')
        result = self.copy()
        result.schema = schema
        result._active_count = result._count_active(cancel)
        return result

    def discard_unpublished(self, before):
        """Discard an exclusively worker-owned candidate before its UI handoff.

        Close candidate query readers first. Existing history is untouched.
        Freed SQLite pages are reusable; the file high-water size need not shrink.
        """
        if self.store is not before.store:
            raise ValueError('The unpublished edits belong to another document.')
        versions = sorted(set(self.versions).difference(before.versions))
        if not versions:
            return
        with self.store.cache_lock:
            if getattr(self, '_discarded_unpublished', False):
                return
            # SQLite may reuse the highest removed generation ID. Never leave
            # its old Parquet cache behind for a later successful retry to read.
            for version in versions:
                directory = Path(self.store.scratch.name) / f'{version}.parquet'
                if directory.exists():
                    shutil.rmtree(directory)
            with self.store.connection() as db, db:
                encoded = json.dumps(versions)
                db.execute('DELETE FROM patches WHERE version IN (SELECT value FROM json_each(?))',
                           (encoded,))
                db.execute('DELETE FROM versions WHERE id IN (SELECT value FROM json_each(?))',
                           (encoded,))
            self._discarded_unpublished = True

    def schema_change(self, operation, *, headers=None, column=None, name=None, default=None, cancel):
        """Prepare one schema/history operation without publishing partial changes."""
        cancel.check()
        schema = self.schema or DocumentSchema.initial(headers or ())
        if headers is not None and tuple(headers) != schema.base_headers:
            raise ValueError('CSV columns do not match the document schema.')
        # Validate before reserving IDs or opening a write transaction.
        if operation == 'add':
            candidate = schema.add(name, default)
        elif operation == 'rename':
            candidate = schema.rename(column, name)
        elif operation == 'duplicate':
            candidate = schema.duplicate(column, name)
        elif operation == 'delete':
            candidate = schema.delete(column)
        else:
            raise ValueError('Unsupported document column operation.')
        if candidate is schema:
            return DiskBatch(self, self, 0)
        revision = self.store.allocate('revision', schema.revision + 1)
        if operation in ('add', 'duplicate'):
            identity = self.store.allocate('column', schema.next_id)
            candidate = (schema.add(name, default, identity=identity, revision=revision)
                         if operation == 'add' else
                         schema.duplicate(column, name, identity=identity, revision=revision))
        else:
            candidate = (schema.rename(column, name, revision=revision) if operation == 'rename'
                         else schema.delete(column, revision=revision))
        after = self.with_schema(candidate, cancel=cancel)
        if operation == 'duplicate':
            source_id = schema.columns[column].id
            target = len(candidate.columns) - 1

            def copied():
                with closing(self.store.rows(self.versions, cancel=cancel)) as rows:
                    for rid, col, value, missing in rows:
                        if col == source_id and not missing:
                            yield (rid, target), value

            after = after.updated(copied(), cancel=cancel)
        elif operation == 'delete' and self.structural:
            active = after._logical_columns()

            def anchors():
                with closing(self.store.rows(self.versions, cancel=cancel, ordered=True)) as rows:
                    for rid, group in groupby(rows, key=lambda row: row[0]):
                        if rid < NEW_ROW:
                            continue
                        existing = any(not missing and col in active for _, col, _, missing in group)
                        if not existing:
                            yield (rid, 0), candidate.columns[0].default

            after = after.updated(anchors(), cancel=cancel)
        try:
            cancel.check()
        except BaseException:
            after.discard_unpublished(self)
            raise
        return DiskBatch(self, after, max(1, abs(len(after) - len(self))))


class DiskBatch:
    def __init__(self, before, after, count):
        self.before, self.after, self.count = before.copy(), after.copy(), count
        self.before_selection = self.after_selection = None

    def __len__(self):
        return self.count

    @property
    def structural(self):
        return self.before.structural or self.after.structural

    def __iter__(self):
        for key, value in self.after.items():
            before = self.before.get(key, MISSING)
            if before != value:
                yield key, before, value
        for key, value in self.before.items():
            if key not in self.after:
                yield key, value, MISSING

    def __getitem__(self, index):
        return next(islice(iter(self), index, index + 1))

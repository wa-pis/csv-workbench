"""Bounded process-local leases for complete, validated canonical CSV copies."""

import atexit
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock


@dataclass
class _Copy:
    scratch: TemporaryDirectory
    path: Path
    size: int
    mixed: bool
    users: int = 1
    stale: bool = False


class NormalizedSources:
    def __init__(self, *, max_bytes=4 * 2**30, max_entries=8):
        self.max_bytes = max_bytes
        self.max_entries = max_entries
        self.entries = OrderedDict()
        self.pending = {}
        self.lock = Lock()
        self.generation = 0

    def _remove(self, key):
        entry = self.entries.pop(key)
        entry.scratch.cleanup()

    def clear(self):
        with self.lock:
            self.generation += 1
            for key, entry in list(self.entries.items()):
                entry.stale = True
                if not entry.users:
                    self._remove(key)

    @contextmanager
    def lease(self, path, fmt, revision, cancel, *, create=False):
        from csv_workbench.core import file_revision
        from csv_workbench.csv_lines import normalize_source

        key = path, fmt, revision
        entry = None
        build = False
        while True:
            cancel.check()
            with self.lock:
                for old_key, old in list(self.entries.items()):
                    if old_key[0] == path and old_key[2] != revision:
                        old.stale = True
                    if old.stale and not old.users:
                        self._remove(old_key)
                entry = self.entries.get(key)
                if entry is not None and not entry.stale and entry.path.is_file():
                    entry.users += 1
                    self.entries.move_to_end(key)
                    break
                if entry is not None:
                    entry.stale = True
                    if not entry.users:
                        self._remove(key)
                entry = None
                if not create:
                    break
                waiting = self.pending.get(key)
                if waiting is None:
                    waiting = self.pending[key] = Event()
                    generation = self.generation
                    build = True
                    break
            # A waiting operation owns its cancellation; it never cancels the builder.
            waiting.wait(0.05)

        if build:
            scratch = None
            try:
                scratch = TemporaryDirectory(prefix="csv-lines-")
                output = Path(scratch.name) / "source.csv"
                mixed = normalize_source(path, output, cancel, fmt)
                cancel.check()
                if file_revision(path) != revision:
                    raise ValueError("The source CSV changed. Reopen it before reading.")
                entry = _Copy(scratch, output, output.stat().st_size, mixed)
                with self.lock:
                    if (mixed and generation == self.generation and entry.size <= self.max_bytes
                            and self.max_entries > 0):
                        used = sum(item.size for item in self.entries.values())
                        for old_key, old in list(self.entries.items()):
                            if used + entry.size <= self.max_bytes and len(self.entries) < self.max_entries:
                                break
                            if not old.users:
                                used -= old.size
                                self._remove(old_key)
                        if used + entry.size <= self.max_bytes and len(self.entries) < self.max_entries:
                            self.entries[key] = entry
            except BaseException:
                if scratch is not None:
                    scratch.cleanup()
                raise
            finally:
                with self.lock:
                    self.pending.pop(key).set()
        try:
            yield (entry.path, entry.mixed) if entry else None
        finally:
            if entry is not None:
                with self.lock:
                    entry.users -= 1
                    retained = self.entries.get(key) is entry
                    if not entry.users:
                        if retained and entry.stale:
                            self._remove(key)
                        elif not retained:
                            entry.scratch.cleanup()


normalized_sources = NormalizedSources()
atexit.register(normalized_sources.clear)

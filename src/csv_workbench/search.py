"""Shared literal matching and externally bounded, isolated RE2 operations."""

import multiprocessing
import pickle
import queue
import threading
import time
import unicodedata
from collections import Counter, deque
from dataclasses import dataclass

STARTUP_TIMEOUT = 15.0
COMPILE_TIMEOUT = 2.0
BATCH_TIMEOUT = 2.0
POLL_SECONDS = 0.02
ENGINE_BYTES = 8 * 2**20
PATTERN_BYTES = 4096
TEMPLATE_BYTES = 2**20
CAPTURE_LIMIT = 64
CELL_BYTES = 2**20
MATCH_LIMIT = 100_000
OUTPUT_BYTES = 8 * 2**20
RESPONSE_BYTES = 16 * 2**20
BATCH_CELLS = 4096
BATCH_BYTES = 2**20


@dataclass(frozen=True)
class SearchSpec:
    text: str
    match_case: bool = False
    whole_word: bool = False
    regex: bool = False
    columns: tuple[str, ...] | None = None

    def __post_init__(self):
        if not isinstance(self.text, str) or not self.text:
            raise ValueError("Enter nonempty search text.")
        if any(type(flag) is not bool for flag in (self.match_case, self.whole_word, self.regex)):
            raise ValueError("Invalid search options.")
        if self.columns is not None:
            if (not isinstance(self.columns, (tuple, list)) or not self.columns
                    or any(not isinstance(name, str) or not name for name in self.columns)
                    or len(set(self.columns)) != len(self.columns)):
                raise ValueError("Choose a nonempty unique subset of visible search columns.")
            object.__setattr__(self, "columns", tuple(self.columns))
        if self.regex and len(self.text.encode("utf-8")) > PATTERN_BYTES:
            raise ValueError(f"Regex patterns are limited to {PATTERN_BYTES:,} UTF-8 bytes.")


def scope_indices(columns, spec):
    """Validate a visible scope and retain real model indices and model ordering."""
    if not isinstance(spec, SearchSpec):
        raise ValueError("Invalid search specification.")  # noqa: TRY004
    if spec.columns is None:
        return tuple(range(len(columns)))
    if missing := set(spec.columns).difference(columns):
        raise ValueError(f"Search column is hidden or unavailable: {min(missing)}")
    counts = Counter(columns)
    if any(counts[name] > 1 for name in spec.columns):
        raise ValueError("Search columns have duplicate names. Give them unique SQL aliases before choosing a scope.")
    return tuple(index for index, name in enumerate(columns) if name in spec.columns)


def display_text(value):
    return None if value is None else str(value)


def whole_word(value, start, end):
    def word(character):
        return character == "_" or unicodedata.category(character)[0] in "LMN"

    return (start == 0 or not word(value[start - 1])) and (end == len(value) or not word(value[end]))


def literal_spans(value, spec, *, cancel=None):
    from csv_workbench.core import search_lower

    needle = spec.text if spec.match_case else search_lower(spec.text)
    text = value if spec.match_case else search_lower(value)
    start = 0
    while (position := text.find(needle, start)) >= 0:
        if cancel is not None:
            cancel.check()
        end = position + len(needle)
        if not spec.whole_word or whole_word(value, position, end):
            yield position, end
            start = end
        else:
            start = position + 1


def cell_batches(values, *, regex=False, cancel=None):
    batch, size = [], 0
    for raw in values:
        if cancel is not None:
            cancel.check()
        value = display_text(raw)
        length = len(value.encode("utf-8")) if value is not None else 0
        if batch and (len(batch) >= BATCH_CELLS or size + length > BATCH_BYTES):
            yield batch
            batch, size = [], 0
        if regex and length > CELL_BYTES:
            raise ValueError(f"Regex input cells are limited to {CELL_BYTES:,} UTF-8 bytes.")
        batch.append(value)
        size += length
    if batch:
        yield batch


class RegexService:
    """One owned child and transport thread; no native regex executes in the parent."""

    def __init__(self, spec, cancel, replacement=None):
        self.spec, self.cancel, self.replacement = spec, cancel, replacement
        self.process = self.connection = self.transport = None
        self.requests = queue.Queue()

    def __enter__(self):
        from csv_workbench.search_worker import serve

        self.cancel.check()
        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe()
        self.connection = parent
        self.process = context.Process(target=serve, args=(child,), daemon=True)
        try:
            self.process.start()
            child.close()
            self.transport = threading.Thread(target=self._transport, daemon=True,
                                              name="csv-regex-transport")
            self.transport.start()
            self._request(None, STARTUP_TIMEOUT, "startup")
            engine_spec = SearchSpec(self.spec.text, self.spec.match_case, self.spec.whole_word, True)
            self._request(("compile", engine_spec, self.replacement), COMPILE_TIMEOUT, "compilation")
            return self
        except BaseException:
            child.close()
            self.close()
            raise

    def _transport(self):
        while True:
            request = self.requests.get()
            if request is None:
                return
            command, ready, answer = request
            try:
                if command is not None:
                    self.connection.send(command)
                answer.append(pickle.loads(self.connection.recv_bytes(RESPONSE_BYTES)))
            except (EOFError, OSError, ValueError, pickle.PickleError) as exc:
                answer.append(exc)
            finally:
                ready.set()

    def _request(self, command, timeout, phase):
        self.cancel.check()
        ready, answer = threading.Event(), []
        self.requests.put((command, ready, answer))
        deadline = time.monotonic() + timeout
        while not ready.wait(POLL_SECONDS):
            self.cancel.check()
            if time.monotonic() >= deadline:
                raise ValueError(f"Regex {phase} exceeded its {timeout:g}-second deadline.")
        self.cancel.check()
        response = answer[0]
        if isinstance(response, BaseException):
            raise ValueError("Regex service stopped or exceeded its response limit.") from response  # noqa: TRY004
        success, result = response
        if not success:
            raise ValueError(result)
        return result

    def run(self, values, *, replacement=False, first=False):
        if len(values) > BATCH_CELLS or sum(
            len(value.encode("utf-8")) for value in values if value is not None
        ) > BATCH_BYTES:
            raise ValueError("Regex batch exceeded its cell or 1 MiB input limit.")
        return self._request(("replace" if replacement else "match", values, first),
                             BATCH_TIMEOUT, "batch")

    def close(self):
        process = self.process
        if process is not None and process.pid is not None:
            if process.is_alive():
                process.terminate()
            process.join(0.2)
            if process.is_alive():
                process.kill()
                process.join()
        if self.connection is not None:
            self.connection.close()
        self.requests.put(None)
        if self.transport is not None:
            self.transport.join(0.5)
        if process is not None and process.pid is not None:
            process.close()
        self.process = self.connection = self.transport = None

    def __exit__(self, *_):
        self.close()


class SearchMatcher:
    """Explicit matching lifetime; bounds are validated before a CSV scan begins."""

    def __init__(self, spec, *, cancel, replacement=None):
        if not isinstance(spec, SearchSpec):
            raise ValueError("Invalid search specification.")  # noqa: TRY004
        if replacement is not None and not isinstance(replacement, str):
            raise ValueError("Replacement must be text.")
        if spec.regex and replacement is not None and len(replacement.encode("utf-8")) > TEMPLATE_BYTES:
            raise ValueError("Regex replacement templates are limited to 1 MiB UTF-8 bytes.")
        self.spec, self.cancel, self.replacement = spec, cancel, replacement
        self.service = None

    def __enter__(self):
        self.cancel.check()
        if self.spec.regex:
            self.service = RegexService(self.spec, self.cancel, self.replacement)
            self.service.__enter__()
        return self

    def __exit__(self, *_):
        if self.service is not None:
            self.service.close()

    def flags(self, values):
        self.cancel.check()
        if self.service is not None:
            return self.service.run(values)
        answer = []
        for value in values:
            self.cancel.check()
            answer.append(value is not None and next(literal_spans(value, self.spec,
                                                                  cancel=self.cancel), None) is not None)
        return answer

    def replacements(self, values, *, first=False):
        self.cancel.check()
        if self.replacement is None:
            raise ValueError("No replacement was prepared.")
        if self.service is not None:
            return self.service.run(values, replacement=True, first=first)
        answer = []
        for value in values:
            self.cancel.check()
            if value is None:
                answer.append((None, 0))
                continue
            parts, previous, count = [], 0, 0
            for start, end in literal_spans(value, self.spec, cancel=self.cancel):
                parts.extend((value[previous:start], self.replacement))
                previous, count = end, count + 1
                if first:
                    break
            parts.append(value[previous:])
            answer.append(("".join(parts), count))
            if first and count:
                break
        return answer


def match_cells(values, spec, *, cancel):
    with SearchMatcher(spec, cancel=cancel) as matcher:
        return [flag for batch in cell_batches(values, regex=spec.regex, cancel=cancel)
                for flag in matcher.flags(batch)]


def find_cells(cells, spec, *, cancel):
    """Find in streamed (view row, real model column, value) records with bounded IPC."""
    if not spec.regex:
        with SearchMatcher(spec, cancel=cancel) as matcher:
            for row, column, value in cells:
                cancel.check()
                if matcher.flags([display_text(value)])[0]:
                    return row, column
        return None
    pending = deque()

    def values():
        for row, column, value in cells:
            cancel.check()
            pending.append((row, column))
            yield value

    with SearchMatcher(spec, cancel=cancel) as matcher:
        for batch in cell_batches(values(), regex=spec.regex, cancel=cancel):
            for flag in matcher.flags(batch):
                target = pending.popleft()
                if flag:
                    return target
    cancel.check()
    return None


def frozen_smoke():
    """Exercise the packaged extension and spawn/cleanup, including in-flight cancellation."""
    from concurrent.futures import CancelledError

    from csv_workbench.core import Cancellation

    token = Cancellation()
    with SearchMatcher(SearchSpec(r"(?P<word>\p{L}+)([0-9]+)", regex=True), cancel=token,
                       replacement=r"\g<2>:\g<word>:\g<0>\\") as matcher:
        if matcher.flags(["Привет42", None, "plain"]) != [True, False, False]:
            raise ValueError("Frozen RE2 Unicode/capture matching failed.")
        if matcher.replacements(["Привет42"]) != [("42:Привет:Привет42\\", 1)]:
            raise ValueError("Frozen RE2 Unicode/capture replacement failed.")
        pid = matcher.service.process.pid
    if any(child.pid == pid for child in multiprocessing.active_children()):
        raise ValueError("Frozen RE2 service was not reaped.")
    token = Cancellation()
    with SearchMatcher(SearchSpec("a", regex=True), cancel=token,
                       replacement="b" * 80) as matcher:
        pid = matcher.service.process.pid
        timer = threading.Timer(0.05, token.cancel)
        timer.start()
        try:
            matcher.replacements(["a" * 90_000])
        except CancelledError:
            pass
        else:
            raise ValueError("Frozen RE2 active cancellation failed.")
        finally:
            timer.join()
    if any(child.pid == pid for child in multiprocessing.active_children()):
        raise ValueError("Cancelled frozen RE2 service was not reaped.")

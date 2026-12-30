import multiprocessing
import threading
import time
from concurrent.futures import CancelledError
from dataclasses import FrozenInstanceError

import pytest

from csv_workbench import search, search_worker
from csv_workbench.core import Cancellation
from csv_workbench.search import SearchMatcher, SearchSpec, cell_batches, match_cells, scope_indices


def _stall_startup(connection):
    time.sleep(30)


def _stall_compile(connection):
    connection.send((True, "ready"))
    connection.recv()
    time.sleep(30)


def _stall_batch(connection):
    connection.send((True, "ready"))
    connection.recv()
    connection.send((True, 0))
    connection.recv()
    time.sleep(30)


def _oversized_response(connection):
    connection.send((True, "ready"))
    connection.recv()
    connection.send((True, 0))
    connection.recv()
    connection.send_bytes(b"x" * (17 * 2**20))


def _serve_with_small_quotas(connection):
    # Spawn imports these modules afresh; only this test child's quotas change.
    search.MATCH_LIMIT = 3
    search.OUTPUT_BYTES = 8
    search_worker.serve(connection)


class _LazyCharacterMatch:
    def __init__(self, position):
        self.position = position

    def span(self):
        return self.position, self.position + 1


class _LazyCharacterPattern:
    """Exercise quota accounting without native per-match conversion overhead."""

    def finditer(self, value, start=0):
        for position in range(start, len(value)):
            yield _LazyCharacterMatch(position)


def child_pids():
    return {child.pid for child in multiprocessing.active_children()}


def replacement(values, text, output, *, first=False, **options):
    spec = SearchSpec(text, **options)
    with SearchMatcher(spec, cancel=Cancellation(), replacement=output) as matcher:
        return matcher.replacements(values, first=first)


@pytest.mark.parametrize("kwargs", [
    {"text": ""}, {"text": None}, {"text": 1}, {"text": "x", "match_case": 1},
    {"text": "x", "whole_word": None}, {"text": "x", "regex": "yes"},
    {"text": "x", "columns": ()}, {"text": "x", "columns": ("a", "a")},
    {"text": "x", "columns": (1,)}, {"text": "x", "columns": ("",)},
    {"text": "é" * 2049, "regex": True},
])
def test_spec_rejects_invalid_metadata(kwargs):
    with pytest.raises(ValueError):
        SearchSpec(**kwargs)


def test_scope_is_immutable_sparse_visible_subset_in_model_order():
    spec = SearchSpec("x", columns=["third", "first"])
    assert scope_indices(["first", "second", "third"], spec) == (0, 2)
    assert hash(spec)
    with pytest.raises(FrozenInstanceError):
        spec.text = "later"
    with pytest.raises(ValueError, match="hidden or unavailable"):
        scope_indices(["first", "second"], spec)
    assert scope_indices(["a", "b"], SearchSpec("x")) == (0, 1)


@pytest.mark.parametrize("text,options,values,expected", [
    ("ΟΣ it", {}, ["ΟΣ İt", "Ος it", "οσ IT", None, ""], [True, False, True, False, False]),
    ("ß", {}, ["ß", "SS", "ẞ"], [True, False, True]),
    ("𐐀", {}, ["𐐀", "𐐨"], [True, True]),
    ("Case", {"match_case": True}, ["Case", "case", "CASE"], [True, False, False]),
    ("%_[]'", {}, ["%_[]'", "anything", None], [True, False, False]),
    ("NULL", {}, [None, "", "NULL", "null"], [False, False, True, True]),
    ("cat", {"whole_word": True}, ["cat", "cat!", "bobcat", "cat_x", "écat", "cat\u0301", "cat²", "cat𐐀"],
     [True, True, False, False, False, False, False, False]),
    ("é", {"whole_word": True}, ["é", "é!", "éa", "é\u0301", " é "], [True, True, False, False, True]),
])
def test_literal_shared_unicode_case_and_word_contract(text, options, values, expected):
    assert match_cells(values, SearchSpec(text, **options), cancel=Cancellation()) == expected


def test_literal_replacement_is_verbatim_nonoverlapping_and_null_safe():
    assert replacement(["Hi HI", "aaa", None, ""], "hi", r"\g<1>\nПривет") == [
        (r"\g<1>\nПривет \g<1>\nПривет", 2), ("aaa", 0), (None, 0), ("", 0),
    ]
    assert replacement(["aaa"], "aa", "b") == [("ba", 1)]
    assert replacement(["cat cat_x cat"], "cat", "dog", whole_word=True) == [("dog cat_x dog", 2)]
    assert replacement(["none", "HIT hit", "hit"], "hit", "new", first=True) == [
        ("none", 0), ("new hit", 1),
    ]


def test_regex_unicode_case_scope_and_zero_width_are_shared_and_finite():
    before = child_pids()
    values = ["Привет42", "ПРИВЕТ42", "other", "", None, "𐐀42"]
    assert match_cells(values, SearchSpec(r"привет[0-9]+", regex=True), cancel=Cancellation()) == [
        True, True, False, False, False, False,
    ]
    assert match_cells(values, SearchSpec(r"Привет[0-9]+", match_case=True, regex=True),
                       cancel=Cancellation()) == [True, False, False, False, False, False]
    assert replacement(["a", "𐐀", "", None], ".*?", "x", regex=True) == [
        ("xax", 2), ("x𐐀x", 2), ("x", 1), (None, 0),
    ]
    assert replacement(["ab"], "$", "x", regex=True) == [("abx", 1)]
    assert replacement(["ab"], "^", "x", regex=True) == [("xab", 1)]
    assert match_cells(["", None, "abc"], SearchSpec("^$", regex=True),
                       cancel=Cancellation()) == [True, False, False]
    assert child_pids() == before


def test_regex_captures_preserve_unicode_and_unmatched_optional_capture():
    assert replacement(["Привет42", "abc", None], r"(?P<word>\p{L}+)([0-9]+)?",
                       "ёж:\\g<2>:\\g<word>:\\g<0>\\\\\n", regex=True) == [
        ("ёж:42:Привет:Привет42\\\n", 1), ("ёж::abc:abc\\\n", 1), (None, 0),
    ]
    assert replacement(["cat cat_x cat\u0301 !cat!"], "cat", "dog", regex=True,
                       whole_word=True) == [("dog cat_x cat\u0301 !dog!", 2)]


@pytest.mark.parametrize("pattern", ["[", "(?=x)", r"(x)\1", "(?R)", "(x)" * 65])
def test_invalid_unsupported_and_too_many_capture_patterns_reap_process(pattern):
    before = child_pids()
    with pytest.raises(ValueError, match="Regex"):
        match_cells(["x"], SearchSpec(pattern, regex=True), cancel=Cancellation())
    assert child_pids() == before


@pytest.mark.parametrize("template", [r"\1", r"\n", r"\q", r"\g<1>", r"\g<missing>", "\\g<", "\\"])
def test_invalid_replacement_is_rejected_before_even_empty_scan(template):
    before = child_pids()
    with pytest.raises(ValueError, match="Regex"), SearchMatcher(
        SearchSpec("x", regex=True), cancel=Cancellation(), replacement=template,
    ):
        pytest.fail("Invalid replacement was accepted")
    assert child_pids() == before


def test_batches_bound_cells_and_utf8_bytes_and_reject_oversized_regex_values():
    batches = list(cell_batches(["é" * 1000] * 1000, regex=True))
    assert all(len(batch) <= 4096 and sum(len(value.encode()) for value in batch) <= 2**20 for batch in batches)
    assert [len(batch) for batch in cell_batches([""] * 4097)] == [4096, 1]
    with pytest.raises(ValueError, match="input cells"):
        match_cells(["é" * (2**19 + 1)], SearchSpec("x", regex=True), cancel=Cancellation())


@pytest.mark.parametrize("phase,target,setting", [
    ("startup", _stall_startup, "STARTUP_TIMEOUT"),
    ("compilation", _stall_compile, "COMPILE_TIMEOUT"),
    ("batch", _stall_batch, "BATCH_TIMEOUT"),
])
def test_external_watchdogs_reap_an_actually_stalled_child(monkeypatch, phase, target, setting):
    before = child_pids()
    monkeypatch.setattr(search_worker, "serve", target)
    monkeypatch.setattr(search, setting, 0.06)
    started = time.monotonic()
    with pytest.raises(ValueError, match=phase):
        match_cells(["x"], SearchSpec("x", regex=True), cancel=Cancellation())
    assert time.monotonic() - started < 3
    assert child_pids() == before


def test_inflight_cancellation_reaps_stalled_batch_and_retry_works(monkeypatch):
    before = child_pids()
    token = Cancellation()
    with monkeypatch.context() as patch:
        patch.setattr(search_worker, "serve", _stall_batch)
        with SearchMatcher(SearchSpec("x", regex=True), cancel=token) as matcher:
            timer = threading.Timer(0.05, token.cancel)
            timer.start()
            try:
                with pytest.raises(CancelledError):
                    matcher.flags(["x"])
            finally:
                timer.join()
    assert child_pids() == before
    assert match_cells(["X"], SearchSpec("x", regex=True), cancel=Cancellation()) == [True]


def test_response_limit_child_crash_and_pre_cancelled_request_cleanup(monkeypatch):
    before = child_pids()
    with monkeypatch.context() as patch:
        patch.setattr(search_worker, "serve", _oversized_response)
        with pytest.raises(ValueError, match="service stopped"):
            match_cells(["x"], SearchSpec("x", regex=True), cancel=Cancellation())
    token = Cancellation()
    token.cancel()
    with pytest.raises(CancelledError):
        match_cells(["x"], SearchSpec("x", regex=True), cancel=token)
    assert child_pids() == before


def test_match_and_output_limits_abort_and_reap(monkeypatch):
    before = child_pids()
    monkeypatch.setattr(search_worker, "serve", _serve_with_small_quotas)
    with (pytest.raises(ValueError, match="3 candidate matches"),
          SearchMatcher(SearchSpec("a", regex=True), cancel=Cancellation(), replacement="") as matcher):
        assert matcher.replacements(["aaa"]) == [("", 3)]
        matcher.replacements(["aaaa"])
    assert child_pids() == before
    with (pytest.raises(ValueError, match="8 UTF-8 bytes"),
          SearchMatcher(SearchSpec("a", regex=True), cancel=Cancellation(), replacement="é" * 4) as matcher):
        assert matcher.replacements(["a"]) == [("é" * 4, 1)]
        matcher.replacements(["aa"])
    assert child_pids() == before
    assert search.MATCH_LIMIT == 100_000 and search.OUTPUT_BYTES == 8 * 2**20


def test_default_candidate_quota_allows_exactly_100000_matches():
    pattern = _LazyCharacterPattern()
    assert search.MATCH_LIMIT == 100_000
    assert sum(1 for _ in search_worker._spans(pattern, "a" * 100_000, False)) == 100_000
    with pytest.raises(ValueError, match="100,000 candidate matches"):
        sum(1 for _ in search_worker._spans(pattern, "a" * 100_001, False))


def test_default_output_quota_counts_exact_utf8_bytes():
    pattern = _LazyCharacterPattern()
    assert search.OUTPUT_BYTES == 8 * 2**20
    exact = "é" * (4 * 2**20)
    output, count = search_worker._replace(pattern, "a", [(False, exact)], False, False)
    assert output == exact and count == 1 and len(output.encode("utf-8")) == 8 * 2**20
    with pytest.raises(ValueError, match="8,388,608 UTF-8 bytes"):
        search_worker._replace(pattern, "a", [(False, exact + "x")], False, False)


def test_frozen_smoke_exercises_native_service_and_active_cancellation():
    search.frozen_smoke()


def test_cell_matching_batches_ipc_instead_of_spawning_per_cell(monkeypatch):
    original = search.RegexService.run
    calls = []

    def run(self, values, **kwargs):
        calls.append((self.process.pid, len(values)))
        return original(self, values, **kwargs)

    monkeypatch.setattr(search.RegexService, "run", run)
    assert match_cells(["x"] * 4097, SearchSpec("x", regex=True), cancel=Cancellation()) == [True] * 4097
    assert [count for _, count in calls] == [4096, 1]
    assert len({pid for pid, _ in calls}) == 1


def test_input_batch_and_aggregate_response_limits_are_enforced():
    with (SearchMatcher(SearchSpec("a", regex=True), cancel=Cancellation()) as matcher,
          pytest.raises(ValueError, match="input limit")):
        matcher.flags(["a" * 2**20, "a"])
    with (SearchMatcher(SearchSpec("a", regex=True), cancel=Cancellation(),
                        replacement="b" * 3000) as matcher,
          pytest.raises(ValueError, match="response")):
        matcher.replacements(["a" * 2000] * 3)


@pytest.mark.parametrize("regex", [False, True])
def test_rejected_word_boundaries_can_overlap_before_the_first_accepted_match(regex):
    spec = SearchSpec("a a", whole_word=True, regex=regex)
    assert match_cells(["xa a a", "xa a ax"], spec, cancel=Cancellation()) == [True, False]
    with SearchMatcher(spec, cancel=Cancellation(), replacement="OK") as matcher:
        assert matcher.replacements(["xa a a"]) == [("xa OK", 1)]
    assert search.find_cells([(7, 3, "xa a a")], spec, cancel=Cancellation()) == (7, 3)


def test_regex_template_limit_is_checked_before_service_or_empty_scan(monkeypatch):
    monkeypatch.setattr(search.RegexService, "__enter__", lambda self: pytest.fail("must not spawn"))
    with (pytest.raises(ValueError, match="templates are limited"),
          SearchMatcher(SearchSpec("x", regex=True), cancel=Cancellation(),
                        replacement="é" * (2**19 + 1))):
        pytest.fail("must not scan")
    assert replacement([], "x", "x" * (2**20 + 1)) == []


def test_regex_compile_envelope_excludes_view_column_metadata(monkeypatch):
    original = search.RegexService._request
    compile_specs = []

    def request(self, command, timeout, phase):
        if phase == "compilation":
            compile_specs.append(command[1])
        return original(self, command, timeout, phase)

    monkeypatch.setattr(search.RegexService, "_request", request)
    spec = SearchSpec("x", regex=True, columns=("column" * 10000,))
    assert match_cells(["x"], spec, cancel=Cancellation()) == [True]
    assert compile_specs == [SearchSpec("x", regex=True)]


def test_explicit_scope_rejects_ambiguous_sql_names_but_defaults_keep_real_indices():
    headers = ("duplicate", "unique", "duplicate")
    assert scope_indices(headers, SearchSpec("x")) == (0, 1, 2)
    assert scope_indices(headers, SearchSpec("x", columns=("unique",))) == (1,)
    with pytest.raises(ValueError, match="unique SQL aliases"):
        scope_indices(headers, SearchSpec("x", columns=("duplicate",)))

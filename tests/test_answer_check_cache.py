"""Tests for the cache inside ``rst_text.unsafe_reading``.

The check remembers its reading of each text, so a caller that validates many times in
one process does not make docutils read the same text again. These tests show that the
cache saves the parse, that it cannot change an answer (the same results with it on and
off), and that it never keeps what must not be kept: a failed reading, a caller's change
to a result, or a text docutils cannot read. The ``test_known_bad_`` tests run the same
checks against a deliberately broken cache, to show each check can fail.
"""

import functools

import docutils.core
import pytest

from ikp_data import rst_text
from ikp_data.rst_text import unsafe_reading
from tests.test_form_answer_check import ACCEPTED, ERRORS, WARNINGS

# The cached function, and the same function without its cache.
_CACHED = rst_text._read_one_line
_UNCACHED = rst_text._read_one_line.__wrapped__


def _count_parses(monkeypatch):
    """Count the calls to docutils' parser, and return the list that records them."""
    calls = []
    real_publish_doctree = docutils.core.publish_doctree

    def counting_publish_doctree(*args, **kwargs):
        calls.append(args)
        return real_publish_doctree(*args, **kwargs)

    monkeypatch.setattr(docutils.core, "publish_doctree", counting_publish_doctree)
    return calls


def _kinds(text, at_block_start=False):
    return [kind for kind, _ in unsafe_reading(text, at_block_start=at_block_start)]


# -- what the cache does ---------------------------------------------------------


def test_a_second_identical_call_parses_nothing(monkeypatch):
    parses = _count_parses(monkeypatch)
    first = unsafe_reading("javascript:alert(1)")
    second = unsafe_reading("javascript:alert(1)")
    assert first == second
    assert len(parses) == 1


def test_a_text_that_differs_only_in_spacing_is_the_same_text(monkeypatch):
    parses = _count_parses(monkeypatch)
    unsafe_reading("javascript:alert(1) soon")
    unsafe_reading("  javascript:alert(1)\n\tsoon ")
    assert len(parses) == 1


def test_a_value_that_is_not_a_string_is_read_as_its_text():
    # Callers pass what is in a record; a list is not hashable but its text is.
    assert unsafe_reading(["javascript:alert(1)"]) == unsafe_reading(str(["javascript:alert(1)"]))


def test_the_cache_is_bounded():
    assert _CACHED.cache_info().maxsize == 1024


def test_each_test_starts_with_an_empty_cache():
    # The conftest fixture clears it; the tests that prove an include or raw answer opens
    # nothing rely on that, because a remembered reading would skip the reading itself.
    assert _CACHED.cache_info().currsize == 0
    unsafe_reading("plain words")
    assert _CACHED.cache_info().currsize == 1


def test_a_change_to_the_returned_list_does_not_change_the_next_result():
    first = unsafe_reading("javascript:alert(1)")
    expected = list(first)
    first.append(("made_up", "made up"))
    first.clear()
    assert unsafe_reading("javascript:alert(1)") == expected


@pytest.mark.parametrize("block_first", [True, False])
def test_at_block_start_is_part_of_the_key(block_first):
    # "- item" is a list at the start of a block and plain text after a label.
    calls = [True, False] if block_first else [False, True]
    results = {at_block_start: _kinds("- item", at_block_start) for at_block_start in calls}
    assert results == {True: [rst_text.BLOCK_SYNTAX], False: []}


def test_an_unreadable_result_is_not_stored(monkeypatch):
    real_publish_doctree = docutils.core.publish_doctree
    failures = []

    def fail_once(*args, **kwargs):
        if not failures:
            failures.append(1)
            raise RecursionError("deep in the stack")
        return real_publish_doctree(*args, **kwargs)

    monkeypatch.setattr(docutils.core, "publish_doctree", fail_once)
    assert _kinds("javascript:alert(1)") == [rst_text.UNREADABLE]
    assert _CACHED.cache_info().currsize == 0
    # The same text, read normally, gives its normal result.
    assert _kinds("javascript:alert(1)") == [rst_text.SCRIPT_TARGET]


def test_text_over_the_limit_is_never_stored_or_parsed(monkeypatch):
    parses = _count_parses(monkeypatch)
    text = "word " * 5_000
    for _ in range(3):
        assert _kinds(text) == [rst_text.TOO_LONG]
    assert parses == []
    assert _CACHED.cache_info().currsize == 0


# -- the cache does not change any answer ----------------------------------------

ALL_CASES = [answer for answer, _ in ERRORS + WARNINGS] + ACCEPTED + ["- item", ".. note:: x", ""]


def _all_readings():
    return [
        unsafe_reading(answer, at_block_start=at_block_start)
        for answer in ALL_CASES
        for at_block_start in (False, True)
    ]


def test_the_results_with_the_cache_on_and_off_are_equal(monkeypatch):
    with_cache = _all_readings()
    # Read everything a second time, from the cache, too.
    assert _all_readings() == with_cache
    monkeypatch.setattr(rst_text, "_read_one_line", _UNCACHED)
    assert _all_readings() == with_cache


# -- known bad: each check above can fail ----------------------------------------


def test_known_bad_without_a_cache_every_call_parses(monkeypatch):
    monkeypatch.setattr(rst_text, "_read_one_line", _UNCACHED)
    parses = _count_parses(monkeypatch)
    unsafe_reading("javascript:alert(1)")
    unsafe_reading("javascript:alert(1)")
    assert len(parses) == 2


def test_known_bad_a_cache_that_hands_out_its_stored_list_leaks_a_callers_change():
    @functools.lru_cache(maxsize=1024)
    def stores_a_list(one_line, at_block_start):
        return list(_UNCACHED(one_line, at_block_start))

    # A broken ``unsafe_reading`` would return the stored list itself, not a copy. The
    # fault would be in ``unsafe_reading`` itself, so this shows the mechanism only.
    first = stores_a_list("javascript:alert(1)", False)
    first.clear()
    assert stores_a_list("javascript:alert(1)", False) == []  # wrong: the change leaked


def test_known_bad_a_cache_keyed_on_the_text_alone_gives_the_wrong_block_result(monkeypatch):
    remembered = {}

    def keyed_on_the_text(one_line, at_block_start):
        if one_line not in remembered:
            remembered[one_line] = _UNCACHED(one_line, at_block_start)
        return remembered[one_line]

    monkeypatch.setattr(rst_text, "_read_one_line", keyed_on_the_text)
    assert _kinds("- item", at_block_start=False) == []
    assert _kinds("- item", at_block_start=True) == []  # wrong: should be block syntax


def test_known_bad_a_cache_that_stores_an_unreadable_result_keeps_it(monkeypatch):
    real_publish_doctree = docutils.core.publish_doctree
    failures = []

    def fail_once(*args, **kwargs):
        if not failures:
            failures.append(1)
            raise RecursionError("deep in the stack")
        return real_publish_doctree(*args, **kwargs)

    @functools.lru_cache(maxsize=1024)
    def stores_the_failure(one_line, at_block_start):
        try:
            return _UNCACHED(one_line, at_block_start)
        except rst_text._CannotReadText:
            return ((rst_text.UNREADABLE, rst_text._SENTENCES[rst_text.UNREADABLE]),)

    monkeypatch.setattr(rst_text, "_read_one_line", stores_the_failure)
    monkeypatch.setattr(docutils.core, "publish_doctree", fail_once)
    assert _kinds("javascript:alert(1)") == [rst_text.UNREADABLE]
    assert _kinds("javascript:alert(1)") == [rst_text.UNREADABLE]  # wrong: it is a good answer

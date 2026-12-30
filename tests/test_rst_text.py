"""Tests for ``ikp_data.rst_text``: a form answer shown literally inside RST.

Each case builds the RST the loaders would write, reads it back with docutils
(the parser Sphinx uses), and checks what a visitor would see: the text, and
every link it holds. A string-only check could not tell "escaped" from "escaped
wrongly", so most cases look at the parsed result.
"""

import time

import docutils.core
import docutils.nodes
import pytest

from ikp_data.rst_text import escape_rst, is_plain_http_url, rst_link, rst_text, rst_value


def _parse(rst_source):
    """Parse ``rst_source`` and return the doctree. Any warning raises."""
    publisher_settings = {"report_level": 2, "halt_level": 2, "warning_stream": False}
    doctree = docutils.core.publish_doctree(rst_source, settings_overrides=publisher_settings)
    return doctree


def _shown_text(answer):
    """The text a reader sees when ``answer`` is written through ``rst_text``."""
    paragraph = _parse(rst_text(answer)).children[0]
    return paragraph.astext()


def _links(answer):
    """Every link (the ``refuri`` attribute) in a paragraph holding ``answer``."""
    doctree = _parse(rst_text(answer))
    return [node["refuri"] for node in doctree.findall(docutils.nodes.reference)]


@pytest.mark.parametrize(
    "answer",
    [
        "plain words",
        "data: 3 TB",
        "**bold** and *italic* and `code` and |substitution|",
        "snake_case_name and trailing_",
        ":class: ikp-card",
        ":link: https-ish",
        "a backslash \\ and \\\\ two and a final one \\",
        "[1]_ and [#]_ look like footnotes",
        "x_ is a reference and `x`_ too",
    ],
)
def test_the_answer_is_shown_exactly_as_written(answer):
    assert _shown_text(answer) == answer
    assert _links(answer) == []


@pytest.mark.parametrize(
    "answer",
    [
        "“smart quotes” and it’s",
        "a dash — and an en dash – and an ellipsis …",
        "50% of 10° × 3",
    ],
)
def test_typographic_characters_are_left_alone(answer):
    assert escape_rst(answer) == answer
    assert rst_text(answer) == answer


def test_only_markup_characters_get_a_backslash():
    assert escape_rst("a\\b`c*d_e|f:g@h") == "a\\\\b\\`c\\*d\\_e\\|f\\:g\\@h"
    assert escape_rst("<>&\"'#-+.,;!?()[]{}") == "<>&\"'#-+.,;!?()[]{}"


@pytest.mark.parametrize(
    "answer, expected_links",
    [
        ("https://example.org/data", ["https://example.org/data"]),
        ("see https://example.org/a_b_c. Thanks", ["https://example.org/a_b_c"]),
        ("(https://example.org/p(1))", ["https://example.org/p(1)"]),
        ("<https://example.org>", ["https://example.org"]),
        ("https://example.org/x?a=1&b=2#frag", ["https://example.org/x?a=1&b=2#frag"]),
        ("one https://a.org, two https://b.org;", ["https://a.org", "https://b.org"]),
        ("contact jane_doe@example.org today", ["mailto:jane_doe@example.org"]),
        ("mail a@b.org, then c@d.org.", ["mailto:a@b.org", "mailto:c@d.org"]),
    ],
)
def test_http_urls_and_emails_become_explicit_links(answer, expected_links):
    assert _links(answer) == expected_links


def test_a_link_keeps_the_text_around_it():
    shown = _shown_text("Use (https://example.org/a), or mail a@b.org.")
    assert shown == "Use (https://example.org/a), or mail a@b.org."


@pytest.mark.parametrize(
    "answer",
    [
        "javascript:alert(1)",
        "JaVaScRiPt:alert(1)",
        "data:text/html,<b>hi</b>",
        "vbscript:run",
        "ftp://example.org/file",
        "file:///etc/passwd",
        "mailto:a@b.org",
        "//example.org/x",
        "`click <javascript:alert(1)>`__",
        "`click <https://example.org>`_",
        "https://example.org/a|b",
        "https://example.org/a`b",
        "https://example.org/a\\b",
        'https://example.org/"><img src=x onerror=1>',
    ],
)
def test_nothing_but_plain_http_urls_and_emails_becomes_a_link(answer):
    links = [link for link in _links(answer) if not link.startswith("mailto:a@b.org")]
    assert links == []
    # And the answer is shown as written.
    assert _shown_text(answer) == answer or answer.startswith("mailto:")


def test_a_mailto_answer_links_only_the_address():
    assert _links("mailto:a@b.org") == ["mailto:a@b.org"]
    assert _shown_text("mailto:a@b.org") == "mailto:a@b.org"


def test_an_attribute_breakout_is_plain_text_in_the_rst():
    answer = '"><img src=x onerror=1>'
    assert rst_text(answer) == answer
    assert _shown_text(answer) == answer


def test_a_title_starting_with_a_directive_option_is_text():
    # Without the escape, a card title ":class: x" is read as a directive option.
    assert rst_text(":class: x") == "\\:class\\: x"
    assert rst_text(":link: https://x.org") == "\\:link\\: `https://x.org <https://x.org>`__"


def test_a_link_label_is_escaped_as_link_text_and_the_url_is_not():
    assert rst_link("a_b *c*", "https://x.org/a_b") == "`a_b *c* <https://x.org/a_b>`__"
    assert rst_link("a`b<c>d\\e", "https://x.org") == "`a\\`b\\<c\\>d\\\\e <https://x.org>`__"


def test_a_url_link_text_equals_its_url_so_the_theme_can_shorten_it():
    doctree = _parse(rst_text("https://github.com/org/repo/tree/main"))
    (reference,) = doctree.findall(docutils.nodes.reference)
    # The theme compares the text node itself with the URL, as this does; astext()
    # would hide an escape marker left in the node.
    assert reference.children[0] == reference["refuri"]


@pytest.mark.parametrize(
    "url, ok",
    [
        ("https://example.org", True),
        ("HTTP://EXAMPLE.ORG/x_y?z=1&q=2#f", True),
        ("https://example.org/a(b)[c]", True),
        ("javascript:alert(1)", False),
        ("https://", False),
        ("https://example.org/a b", False),
        ("https://example.org/<x>", False),
        ("https://example.org/a`b", False),
        ("https://example.org/a|b", False),
        ("https://example.org/a\\b", False),
        ('https://example.org/"', False),
        ("https://example.org\n", False),
        ("ftp://example.org", False),
    ],
)
def test_is_plain_http_url(url, ok):
    assert is_plain_http_url(url) is ok


def test_rst_value_escapes_every_string_and_leaves_other_values_alone():
    value = {"a": "x_y", "b": ["p*q", 3, None, True], "c": {"d": "e:f"}, "n": 4.5}
    assert rst_value(value) == {
        "a": "x\\_y",
        "b": ["p\\*q", 3, None, True],
        "c": {"d": "e\\:f"},
        "n": 4.5,
    }


def test_none_is_an_empty_string():
    assert rst_text(None) == ""


@pytest.mark.parametrize(
    "answer",
    [
        "a@b?cc=evil@x.org&body=hi",
        "x@localhost?subject=hi",
        "a@b.org?body=x",
        "mailto:a@b.org?body=x",
    ],
)
def test_an_address_never_becomes_a_link_that_carries_mail_headers(answer):
    for target in _links(answer):
        assert target in ("mailto:a@b.org", "mailto:evil@x.org")
    assert _shown_text(answer) == answer


def test_an_escaped_at_sign_stops_rst_making_a_mailto_link():
    # Titles and badge values are written with escape_rst only, so this is what keeps
    # a bare address in them from becoming a link with headers.
    for value in ["a@b.org?body=x", "x@localhost?subject=hi"]:
        doctree = _parse(escape_rst(value))
        assert list(doctree.findall(docutils.nodes.reference)) == []
        assert doctree.astext() == value


@pytest.mark.parametrize(
    "answer",
    [
        "https://user:pw@example.org/",
        "https://trusted.org@evil.example/",
        "https://trusted.org@evil.example",
    ],
)
def test_a_url_with_a_user_name_is_shown_as_text(answer):
    assert not is_plain_http_url(answer)
    assert _links(answer) == []
    assert _shown_text(answer) == answer


def test_an_at_sign_in_the_path_or_query_is_part_of_a_plain_url():
    assert is_plain_http_url("https://example.org/@user/repo?x=a@b")


@pytest.mark.parametrize(
    "answer, expected_link",
    [
        ("\u201chttps://example.org/x\u201d", "https://example.org/x"),
        ("https://example.org/x\u2019", "https://example.org/x"),
        ("\u00abhttps://example.org/x\u00bb", "https://example.org/x"),
        ("https://example.org/x\u2026", "https://example.org/x"),
        ("https://example.org/x\u2014then", "https://example.org/x"),
        ("https://example.org/x\u2013then", "https://example.org/x"),
    ],
)
def test_typographic_punctuation_ends_a_url_and_the_ascii_part_links(answer, expected_link):
    assert _links(answer) == [expected_link]
    assert _shown_text(answer) == answer


@pytest.mark.parametrize(
    "answer", ["https://ex\u00e4mple.org/x", "https://example.org/caf\u00e9", "https://\u4f8b.jp/"]
)
def test_a_url_with_non_ascii_letters_is_shown_as_text(answer):
    assert _links(answer) == []
    assert _shown_text(answer) == answer


# Square brackets in the host name part that ``urllib.parse.urlsplit`` refuses.
UNSPLITTABLE_URLS = [
    "https://example.org[1]",
    "http://a.org[",
    "http://a].org",
    "https://[::1",
    "HTTPS://[abc]/x",
]


@pytest.mark.parametrize("url", UNSPLITTABLE_URLS)
def test_a_url_that_cannot_be_split_is_shown_as_text(url):
    assert not is_plain_http_url(url)
    answer = f"See {url} today"
    assert _links(answer) == []
    assert _shown_text(answer) == answer


def test_square_brackets_in_a_path_stay_part_of_a_link():
    url = "https://example.org/x[1]"
    assert _links(url) == [url]


# --- Addresses joined by a comma or semicolon -------------------------------


@pytest.mark.parametrize(
    "answer, expected_links",
    [
        ("https://a.org/x,https://b.org/y", ["https://a.org/x", "https://b.org/y"]),
        ("https://a.org/x;https://b.org/y", ["https://a.org/x", "https://b.org/y"]),
        ("https://a.org/x,;,http://b.org/y", ["https://a.org/x", "http://b.org/y"]),
        ("HTTP://a.org,HTTPS://b.org", ["HTTP://a.org", "HTTPS://b.org"]),
        (
            "(https://a.org/x;https://b.org/y);https://c.org/z.",
            ["https://a.org/x", "https://b.org/y", "https://c.org/z"],
        ),
        ("https://a.org/x,https://", ["https://a.org/x"]),
    ],
)
def test_addresses_joined_by_a_comma_or_semicolon_are_separate_links(answer, expected_links):
    assert _links(answer) == expected_links
    assert _shown_text(answer) == answer


@pytest.mark.parametrize(
    "url",
    [
        "https://a.org/x,y",
        "https://a.org/x;y=1",
        "https://a.org/x,,y",
        "https://a.org/x,http-notes",
        "https://a.org/x;https:y",
        "https://web.example/save/https://a.org",
        "https://a.org/go?u=https://b.org",
        "https://a.org/go?u=1,2&v=https://b.org",
    ],
)
def test_any_other_comma_semicolon_or_inner_address_stays_in_one_link(url):
    assert _links(url) == [url]


@pytest.mark.parametrize(
    "answer, expected_links",
    [
        # What follows the mark has a user name: only what precedes it links.
        ("https://user,https://x@evil.example/", ["https://user"]),
        ("https://a.org;https://trusted.org@evil.example", ["https://a.org"]),
        # What precedes the mark is refused: the address after it links.
        ("https://x@evil.example/,https://a.org", ["https://a.org"]),
        ("http://a.org[,https://b.org", ["https://b.org"]),
        ("https://a.org/`x,https://b.org", ["https://b.org"]),
        ("https://b\u00fccher.example,https://a.org", ["https://a.org"]),
        # No address follows the mark, so nothing is cut off the user name.
        ("https://trusted.org;@evil.example", []),
        ("https://trusted.org,x@evil.example", []),
    ],
)
def test_each_of_two_joined_addresses_is_judged_on_its_own(answer, expected_links):
    assert _links(answer) == expected_links
    assert _shown_text(answer) == answer


@pytest.mark.parametrize(
    "text, link_count",
    [
        ("https://a," * 10_000, 10_000),
        ("," * 100_000, 0),
        ("https://a" + "," * 100_000, 1),
        ("https://a" + "," * 100_000 + "https://b", 2),
    ],
)
def test_long_runs_of_addresses_and_marks_are_read_in_reasonable_time(text, link_count):
    """Each of these takes well under a second. A pattern that looks ahead from every
    mark of a run takes time in proportion to the square of its length, far over
    the limit, which is wide enough for a slow machine."""
    start = time.perf_counter()
    assert rst_text(text).count(">`__") == link_count
    assert time.perf_counter() - start < 10

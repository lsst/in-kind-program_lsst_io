"""Tests for ``check_summary_html``, the light check on an opportunity summary.

Every refused case is a separate test case, and a "naive check" at the bottom shows
why a plain substring search is not enough: it misses several of them.
"""

from pathlib import Path

import pytest
import yaml

from ikp_data.html_check import _SummaryParser, check_summary_html

LIVE_OPPORTUNITIES = (
    Path(__file__).resolve().parent.parent / "docs/contribution-types/_data/opportunities"
)

# (text, a word the sentence must contain). Each of these must be refused.
REFUSED = [
    ("<script>alert(1)</script>", "<script>"),
    ("<SCRIPT>alert(1)</SCRIPT>", "<script>"),
    ("<ScRiPt src=x></ScRiPt>", "<script>"),
    ("<iframe src='https://example.org'></iframe>", "<iframe>"),
    ("<svg onload=alert(1)></svg>", "<svg>"),
    ("<svg onload=alert(1)></svg>", "onload"),
    ("<p onclick='go()'>text</p>", "onclick"),
    ("<p ONCLICK='go()'>text</p>", "onclick"),
    ('<a href="javascript:alert(1)">x</a>', "javascript:"),
    ('<a href="JaVaScRiPt:alert(1)">x</a>', "javascript:"),
    ('<a href="   javascript:alert(1)">x</a>', "javascript:"),
    ('<a href="java\tscript:alert(1)">x</a>', "javascript:"),
    ('<a href="java&#x09;script:alert(1)">x</a>', "javascript:"),
    ('<a href="&#106;avascript:alert(1)">x</a>', "javascript:"),
    ('<a href="vbscript:run">x</a>', "vbscript:"),
    ('<a href="data:text/html,hi">x</a>', "data:"),
    ('<img src="data:image/png;base64,AAAA">', "data:"),
    ("<style>p {color: red}</style>", "<style>"),
    ("<form action='x'><input name='a'></form>", "<form>"),
    ("<math><mi>x</mi></math>", "<math>"),
    ("<portal src='https://example.org'></portal>", "<portal>"),
    # Elements that change how the rest of the page is read, or that belong to the page.
    ("<plaintext>x</plaintext>", "<plaintext>"),
    ("<PLAINTEXT>x</PLAINTEXT>", "<plaintext>"),
    ("<xmp>x</xmp>", "<xmp>"),
    ("<XMP>x</XMP>", "<xmp>"),
    ("<noembed>x</noembed>", "<noembed>"),
    ("<NOEMBED>x</NOEMBED>", "<noembed>"),
    ("<noframes>x</noframes>", "<noframes>"),
    ("<NOFRAMES>x</NOFRAMES>", "<noframes>"),
    ("<title>x</title>", "<title>"),
    ("<TITLE>x</TITLE>", "<title>"),
    ("<body>x</body>", "<body>"),
    ("<BODY>x</BODY>", "<body>"),
    ("<html>x</html>", "<html>"),
    ("<HTML>x</HTML>", "<html>"),
    ("<strong>never closed", "never closed"),
    ("<b><i>text</b></i>", "closes before"),
    ("text</em>", "no matching opening tag"),
    ("before <!-- a comment that never ends <strong>x</strong>", "never closed"),
    # A tag that is never finished: a missing ">" or closing quote.
    ('<a href="https://x.org>link', "never finished"),
    ("<strong", "never finished"),
    ('<a href="https://x.org>link</a> more', "never finished"),
    ("a<b", "never finished"),
    # CDATA, and comments that parsers and browsers read differently.
    ("<![CDATA[ some text ]]>", "CDATA"),
    ("<!-->", "right after '<!--'"),
    ("<!--->", "right after '<!--'"),
    ("text --!> more", "--!>"),
    ("<!-- a comment --!> <strong>x</strong>", "--!>"),
]

ACCEPTED = [
    "",
    "Plain text with no markup.",
    "<strong>New</strong> in 2027A",
    "<em>text</em> and <b>bold</b> and <i>italic</i>",
    "line one<br>line two",
    "line one<br/>line two",
    "line one<br />line two",
    '<a href="https://example.org/page?a=1&amp;b=2">link</a>',
    "R&D and AT&T and 5 < 6",
    "<!-- a closed comment --> text",
    '<a href="/relative/path">x</a> <a href="mailto:a@example.org">y</a>',
    "<p>one</p><p>two</p>",
    "a &lt; b and a &lt;b",
    "5 < 6 and 7 <= 8 and 3 <3",
    "a -- b and a --> b",
]


@pytest.mark.parametrize("text, expected_word", REFUSED)
def test_refused_cases_are_named(text, expected_word):
    sentences = check_summary_html(text)
    assert sentences, f"not refused: {text!r}"
    assert any(expected_word in sentence for sentence in sentences), sentences
    assert all(isinstance(sentence, str) and sentence.endswith(".") for sentence in sentences)


@pytest.mark.parametrize("text", ACCEPTED)
def test_accepted_cases_pass(text):
    assert check_summary_html(text) == []


def test_both_live_summaries_pass():
    files = sorted(LIVE_OPPORTUNITIES.glob("*.yaml"))
    assert len(files) >= 2
    for path in files:
        summary = yaml.safe_load(path.read_text(encoding="utf-8"))["summary"]
        assert check_summary_html(summary) == [], path.name


def test_each_problem_is_reported_once_and_the_rest_still_reported():
    sentences = check_summary_html("<script>a</script><script>b</script><b onclick='x'>y")
    assert sum("<script>" in s for s in sentences) == 1
    assert any("onclick" in s for s in sentences)
    assert any("<b>" in s and "never closed" in s for s in sentences)


def test_a_mistake_in_nesting_is_reported_once():
    assert len(check_summary_html("<b><i>text</b></i>")) == 1


# ---------------------------------------------------------------------------
# The known-bad: naive checks that miss cases the real check refuses.
# ---------------------------------------------------------------------------


def _naive_substring_check(text):
    """A plain, case-sensitive search for '<script>' (what a quick check might do)."""
    return ["script"] if "<script>" in text else []


@pytest.mark.parametrize(
    "text",
    [
        "<SCRIPT>alert(1)</SCRIPT>",
        "<svg onload=alert(1)></svg>",
        '<a href="JaVaScRiPt:alert(1)">x</a>',
        '<a href="java\tscript:alert(1)">x</a>',
        "<strong>never closed",
    ],
)
def test_the_naive_check_misses_what_the_real_check_refuses(text):
    assert _naive_substring_check(text) == []  # the naive check lets it through
    assert check_summary_html(text) != []  # the real check does not


# ---------------------------------------------------------------------------
# The parser's own look at text, and one sentence for an unclosed comment.
# ---------------------------------------------------------------------------


def test_handle_data_refuses_an_unfinished_tag_handed_to_it_as_text():
    # Python releases differ in whether an unfinished tag reaches handle_data, so
    # the branch is tested directly.
    parser = _SummaryParser()
    parser.handle_data("a <b")
    assert len(parser.refused) == 1 and "never finished" in parser.refused[0]


def test_handle_data_adds_nothing_for_a_less_than_sign_that_starts_no_tag():
    parser = _SummaryParser()
    parser.handle_data("5 < 6")
    assert parser.refused == []


def test_an_unclosed_comment_gives_exactly_one_sentence():
    sentences = check_summary_html("before <!-- never ends <strong>x</strong>")
    assert len(sentences) == 1
    assert "never closed" in sentences[0]

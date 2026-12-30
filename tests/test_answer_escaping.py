"""Tests that a hostile form answer or title stays text in the cards' reStructuredText.

Each test renders the page's template block with Jinja alone (as the card-text
tests do), with one hostile value in the fixture record, and reads the card text
(paragraphs, badges, title) back with docutils for the links it makes.

The values are invented. The page text is built by Jinja, then by Sphinx; these
tests stop before Sphinx, so what they prove is "the RST that reaches Sphinx is
escaped", and the built-page comparison covers the rest. The raw-HTML part of the
pages is covered by ``test_raw_html_escaping.py``.
"""

import docutils.core
import docutils.nodes
import pytest

from tests.test_dataset_card_text import render_card_text as render_dataset_page
from tests.test_software_card_text import render_card_text as render_software_page


def _link_targets(rst_source):
    """Every link target docutils reads from ``rst_source``, ignoring unknown directives."""
    doctree = docutils.core.publish_doctree(
        rst_source, settings_overrides={"report_level": 5, "warning_stream": False}
    )
    return [node.get("refuri") for node in doctree.findall(docutils.nodes.reference)]


def _shown_text(rst_source):
    """The text a reader sees in the one paragraph of ``rst_source``."""
    doctree = docutils.core.publish_doctree(
        rst_source, settings_overrides={"report_level": 5, "warning_stream": False}
    )
    return doctree.children[0].astext()


def _paragraph_line(page_text, label):
    """The line of the card text that starts with ``label`` (for example ``**Access:**``)."""
    lines = [line.strip() for line in page_text.splitlines() if line.strip().startswith(label)]
    assert len(lines) == 1, lines
    return lines[0]


# --- Datasets ---------------------------------------------------------------


def test_dataset_answers_reaching_a_paragraph_are_not_live_links(tmp_path):
    page = render_dataset_page(
        tmp_path,
        form_data={
            "access_url": "javascript:alert(1)",
            "tutorials_docs": "`click <javascript:alert(1)>`__",
            "support_channel": "data: 3 TB",
            "citation": "**bold** and |sub| and a_b_",
        },
    )
    assert _paragraph_line(page, "**Access:**") == "**Access:** javascript\\:alert(1)"
    assert _link_targets(_paragraph_line(page, "**Documentation:**")) == []
    assert _paragraph_line(page, "**Support channel:**") == "**Support channel:** data\\: 3 TB"
    assert _paragraph_line(page, "**Citation:**") == "**Citation:** \\*\\*bold\\*\\* and \\|sub\\| and a\\_b\\_"


def test_dataset_a_plain_http_url_answer_is_one_explicit_link(tmp_path):
    page = render_dataset_page(tmp_path, form_data={"access_url": "https://example.org/a_b_c"})
    assert _link_targets(_paragraph_line(page, "**Access:**")) == ["https://example.org/a_b_c"]


def test_dataset_a_title_that_looks_like_a_directive_option_is_escaped(tmp_path):
    page = render_dataset_page(tmp_path, title=":class: x")
    assert ".. grid-item-card:: \\:class\\: x" in page


def test_dataset_badge_values_have_only_the_markup_characters_escaped(tmp_path):
    page = render_dataset_page(
        tmp_path,
        form_data={"data_type": ["Maps `x` | y_z"], "uat_category": ["Stars: *all*"]},
    )
    assert ":bdg-light:`Maps \\`x\\` \\| y\\_z`" in page
    assert ":bdg-primary-line:`Stars\\: \\*all\\*`" in page


def test_dataset_an_address_with_mail_headers_is_not_a_link_with_headers(tmp_path):
    answer = "a@b.org?body=x and x@localhost?subject=hi and mailto:a@b.org?cc=evil@x.org"
    page = render_dataset_page(
        tmp_path,
        form_data={"support_channel": answer, "data_type": ["a@b.org?body=x"]},
        title="x@localhost?subject=hi",
    )
    # Only plain addresses are linked, and never with headers.
    for target in _link_targets(_paragraph_line(page, "**Support channel:**")):
        assert target in ("mailto:a@b.org", "mailto:x@localhost", "mailto:evil@x.org")
    assert "?" not in "".join(_link_targets(_paragraph_line(page, "**Support channel:**")))
    # A badge value and a title go through the escape alone, so the @ is escaped.
    assert ":bdg-light:`a\\@b.org?body=x`" in page
    assert ".. grid-item-card:: x\\@localhost?subject=hi" in page


# --- Software ---------------------------------------------------------------


@pytest.mark.parametrize(
    "field, label",
    [("software_name", "**Software:**"), ("support", "**Support:**")],
)
def test_software_answers_reaching_a_paragraph_are_not_live_links(tmp_path, field, label):
    page = render_software_page(
        tmp_path, form_data={field: "javascript:alert(1) `x <javascript:alert(2)>`__"}
    )
    assert _link_targets(_paragraph_line(page, label)) == []


def test_software_version_from_the_form_is_escaped(tmp_path):
    page = render_software_page(tmp_path, form_data={"version": "v_1 *beta*"})
    assert _paragraph_line(page, "**Version:**") == "**Version:** v\\_1 \\*beta\\*"


def test_software_title_that_looks_like_a_directive_option_is_escaped(tmp_path):
    page = render_software_page(tmp_path, title=":link: https://x.org")
    assert ".. grid-item-card:: \\:link\\: https\\://x.org" in page


def test_software_an_address_with_mail_headers_is_not_a_link_with_headers(tmp_path):
    page = render_software_page(
        tmp_path,
        form_data={"support": "a@b.org?body=x", "uat_category": ["a@b.org?body=x"]},
        title="a@b.org?body=x",
    )
    assert _link_targets(_paragraph_line(page, "**Support:**")) == ["mailto:a@b.org"]
    assert ":bdg-light:`a\\@b.org?body=x`" in page
    assert ".. grid-item-card:: a\\@b.org?body=x" in page


# --- The software card's "Links" and "Documentation" rows --------------------

LINK_ROWS = [("software_url", "**Links:**"), ("documentation", "**Documentation:**")]


@pytest.mark.parametrize("field, label", LINK_ROWS)
@pytest.mark.parametrize(
    "answer",
    [
        "javascript:alert(1)",
        "`click <javascript:alert(1)>`__",
        "`click <https://example.org/x>`_",
        "data:text/html,<script>alert(1)</script>",
        "https://trusted.org@evil.example/x",
        "https://example.org[1]",
        "http://a.org[",
        "**bold** |sub| a_b_ [1]_ :doc:`index`",
        ".. raw:: html",
    ],
)
def test_software_a_hostile_link_answer_stays_text(tmp_path, field, label, answer):
    page = render_software_page(tmp_path, form_data={field: answer})
    line = _paragraph_line(page, label)
    assert _link_targets(line) == []
    assert _shown_text(line) == f"{label.strip('*')} {answer}"

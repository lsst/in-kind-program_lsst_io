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

from ikp_data.loaders.software import _extract_links
from tests.test_dataset_card_text import render_card_text as render_dataset_page
from tests.test_software_card_text import render_card_text as render_software_page


def _link_targets(rst_source):
    """Every link target docutils reads from ``rst_source``, ignoring unknown directives."""
    doctree = docutils.core.publish_doctree(
        rst_source, settings_overrides={"report_level": 5, "warning_stream": False}
    )
    return [node.get("refuri") for node in doctree.findall(docutils.nodes.reference)]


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


# --- The software (label, url) split ----------------------------------------


def test_a_label_and_a_plain_url_become_one_explicit_link():
    assert _extract_links("QhX repository: https://example.org/qhx_repo") == [
        {
            "label": "QhX repository",
            "url": "https://example.org/qhx_repo",
            "rst": "`QhX repository <https://example.org/qhx_repo>`__",
        }
    ]


def test_a_label_is_written_as_link_text_so_underscores_and_colons_are_not_escaped():
    (link,) = _extract_links("my_pkg docs: https://example.org/d")
    assert link["label"] == "my_pkg docs"
    assert link["rst"] == "`my_pkg docs <https://example.org/d>`__"


@pytest.mark.parametrize("bad", ["`", "<", ">", "\\", "*", "|"])
def test_a_label_with_a_refused_character_is_replaced_by_the_url(bad):
    (link,) = _extract_links(f"name{bad}here https://example.org/x")
    assert link["label"] == "https://example.org/x"
    assert link["rst"] == "`https://example.org/x <https://example.org/x>`__"


def test_a_url_with_a_character_that_could_break_the_link_is_shown_as_text():
    (link,) = _extract_links("repo: https://example.org/a`b>c")
    assert link["url"] is None
    assert link["rst"] == "repo\\: https\\://example.org/a\\`b>c"


def test_a_url_with_a_user_name_is_shown_as_text_not_linked():
    (link,) = _extract_links("repo: https://trusted.org@evil.example/x")
    assert link["url"] is None
    assert link["rst"] == "repo\\: https\\://trusted.org\\@evil.example/x"


def test_several_links_in_one_answer_are_each_split():
    links = _extract_links("Repo: https://a.org/x, Docs: https://b.org/y.")
    assert [link["url"] for link in links] == ["https://a.org/x", "https://b.org/y"]


def test_a_segment_without_a_url_is_dropped_and_an_empty_answer_has_no_links():
    assert _extract_links("see the website") == []
    assert _extract_links(None) == []


def test_software_card_writes_the_escaped_link_text(tmp_path):
    page = render_software_page(
        tmp_path, form_data={"software_url": "my_pkg: https://example.org/p, `x <javascript:1>`__"}
    )
    line = _paragraph_line(page, "**Links:**")
    assert line.startswith("**Links:** `my_pkg <https://example.org/p>`__")
    assert _link_targets(line) == ["https://example.org/p"]

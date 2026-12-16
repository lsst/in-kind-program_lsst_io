"""Tests that a hostile value stays text in the raw HTML of the card pages.

Each test renders the page's template block with Jinja alone (as the card-text
tests do), with one hostile value in the fixture record, and reads the raw HTML
back with ``html.parser`` to see which tags and attributes a browser would make.
A value that closes its attribute (``"><img src=x onerror=1>``) or holds a tag
(``<b>``) must come back as the same text, not as markup.

The values are invented. The cards after the ``.. grid::`` directive are
reStructuredText, not HTML, and ``test_answer_escaping.py`` covers them.
"""

from html.parser import HTMLParser

from tests.test_dataset_card_text import render_card_text as render_dataset_page
from tests.test_software_card_text import render_card_text as render_software_page

ATTRIBUTE_BREAKOUT = '"><img src=x onerror=1>'


class _Collector(HTMLParser):
    """Collect each start tag with its attributes, and the text inside <option>/<td>/<title>."""

    def __init__(self):
        super().__init__()
        self.tags = []
        self.texts = []
        self._open_text_tag = None

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag in ("option", "td", "title", "button"):
            self._open_text_tag = tag

    def handle_endtag(self, tag):
        if tag == self._open_text_tag:
            self._open_text_tag = None

    def handle_data(self, data):
        if self._open_text_tag:
            self.texts.append(data)


def _raw_html(page_text):
    """The raw-HTML part of a rendered block: everything before the ``.. grid::`` cards."""
    return page_text.split(".. grid::")[0]


def _read(page_text):
    collector = _Collector()
    collector.feed(_raw_html(page_text))
    return collector


# --- Datasets ---------------------------------------------------------------


def test_dataset_attribute_breakout_in_a_data_type_cannot_add_a_tag(tmp_path):
    page = render_dataset_page(tmp_path, form_data={"data_type": [ATTRIBUTE_BREAKOUT]})
    collector = _read(page)
    assert "img" not in [tag for tag, _ in collector.tags]
    row = [attrs for tag, attrs in collector.tags if tag == "tr" and "data-datatype" in attrs]
    assert row[0]["data-datatype"] == ATTRIBUTE_BREAKOUT


def test_dataset_attribute_breakout_in_the_title_cannot_add_a_tag(tmp_path):
    page = render_dataset_page(tmp_path, title=ATTRIBUTE_BREAKOUT)
    collector = _read(page)
    assert "img" not in [tag for tag, _ in collector.tags]
    row = [attrs for tag, attrs in collector.tags if tag == "tr" and "data-title" in attrs]
    assert row[0]["data-title"] == ATTRIBUTE_BREAKOUT


def test_dataset_filter_option_label_from_a_uat_answer_cannot_add_a_tag(tmp_path):
    page = render_dataset_page(tmp_path, form_data={"uat_category": ["<script>x</script>"]})
    # The page has one legitimate script element: the JSON search index.
    scripts = [attrs for tag, attrs in _read(page).tags if tag == "script"]
    assert scripts == [{"type": "application/json", "data-ikp": "search-index"}]


# --- Software ---------------------------------------------------------------


def test_software_attribute_breakout_in_the_title_and_category_cannot_add_a_tag(tmp_path):
    page = render_software_page(
        tmp_path, form_data={"category": ATTRIBUTE_BREAKOUT}, title=ATTRIBUTE_BREAKOUT
    )
    collector = _read(page)
    assert "img" not in [tag for tag, _ in collector.tags]
    row = [attrs for tag, attrs in collector.tags if tag == "tr" and "data-title" in attrs]
    assert row[0]["data-title"] == ATTRIBUTE_BREAKOUT
    assert row[0]["data-category"] == ATTRIBUTE_BREAKOUT


def test_software_attribute_breakout_in_a_uat_keyword_cannot_add_a_tag(tmp_path):
    page = render_software_page(tmp_path, form_data={"uat_category": [ATTRIBUTE_BREAKOUT]})
    assert "img" not in [tag for tag, _ in _read(page).tags]

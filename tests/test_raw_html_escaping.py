"""Tests that a hostile value stays text in the raw HTML of the card pages.

Each test renders the page's template block with Jinja alone (as the card-text
tests do), with one hostile value in the fixture record, and reads the raw HTML
back with ``html.parser`` to see which tags and attributes a browser would make.
A value that closes its attribute (``"><img src=x onerror=1>``) or holds a tag
(``<b>``) must come back as the same text, not as markup.

The values are invented. The cards after the ``.. grid::`` directive are
reStructuredText, not HTML, and ``test_answer_escaping.py`` covers them.
"""

import datetime
import shutil
from html.parser import HTMLParser

import jinja2
import pytest
import yaml

from ikp_data.loaders import build_contexts
from tests.test_card_page_templates import FIXTURE_DATA_DIR, jinja_block
from tests.test_dataset_card_text import render_card_text as render_dataset_page
from tests.test_software_card_text import render_card_text as render_software_page

TODAY = datetime.date(2027, 3, 15)
ATTRIBUTE_BREAKOUT = '"><img src=x onerror=1>'
BOLD_TAG = "<b>bold</b>"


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


def _render(tmp_path, folder, context_name, page, change):
    """Render ``page``'s ``context_name`` block after ``change(record)`` edits the one fixture record."""
    data_dir = tmp_path / "_data"
    shutil.copytree(FIXTURE_DATA_DIR, data_dir)
    record_path = next((data_dir / folder).glob("*.yaml"))
    record = yaml.safe_load(record_path.read_text(encoding="utf-8"))
    change(record)
    record_path.write_text(yaml.safe_dump(record), encoding="utf-8")
    context = build_contexts(data_dir, today=TODAY)[context_name]
    block = jinja_block(page, context_name)
    return jinja2.Environment().from_string(block).render(**context)


def _render_telescope(tmp_path, change):
    return _render(tmp_path, "telescopes", "contributed_telescopes", "contributed-telescope.rst", change)


def _render_idac(tmp_path, change):
    return _render(tmp_path, "idacs", "contributed_idacs", "contributed-resources.rst", change)


def _assert_no_injected_markup(collector):
    tags = [tag for tag, _ in collector.tags]
    assert "img" not in tags
    assert "b" not in tags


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


# --- Telescope Access -------------------------------------------------------


@pytest.mark.parametrize("hostile", [ATTRIBUTE_BREAKOUT, BOLD_TAG])
def test_telescope_facility_site_and_country_are_text_in_the_row_and_the_map(tmp_path, hostile):
    def change(record):
        record["facility"] = hostile
        record["site"] = hostile
        record["country"] = hostile

    page = _render_telescope(tmp_path, change)
    collector = _read(page)
    _assert_no_injected_markup(collector)
    row = [attrs for tag, attrs in collector.tags if tag == "tr" and "data-facility" in attrs]
    assert row[0]["data-facility"] == hostile
    assert row[0]["data-location"] == f"{hostile}, {hostile}"
    # The visible cells and the map marker's <title> hold the same text.
    assert hostile in collector.texts
    assert any(hostile in text for text in collector.texts if "Available" in text)


@pytest.mark.parametrize("hostile", [ATTRIBUTE_BREAKOUT, BOLD_TAG])
def test_telescope_instrumentation_and_wavelength_are_text_in_the_options_and_cells(
    tmp_path, hostile
):
    def change(record):
        record["instrumentation"] = [hostile]
        record["wavelength_regime"] = [hostile]

    collector = _read(_render_telescope(tmp_path, change))
    _assert_no_injected_markup(collector)
    row = [attrs for tag, attrs in collector.tags if tag == "tr" and "data-instrumentation" in attrs]
    assert row[0]["data-instrumentation"] == hostile
    options = [text for text in collector.texts if text == hostile]
    assert len(options) >= 3  # two filter options and the table cell


# --- Resources (IDACs) ------------------------------------------------------


@pytest.mark.parametrize("hostile", [ATTRIBUTE_BREAKOUT, BOLD_TAG])
def test_idac_country_type_and_city_are_text_in_the_row_and_the_map(tmp_path, hostile):
    def change(record):
        record["country"] = hostile
        record["idac_type"] = hostile
        record["location"]["city"] = hostile

    collector = _read(_render_idac(tmp_path, change))
    _assert_no_injected_markup(collector)
    row = [attrs for tag, attrs in collector.tags if tag == "tr" and "data-country" in attrs]
    assert row[0]["data-country"] == hostile
    assert row[0]["data-type"] == hostile
    assert row[0]["data-location"] == hostile
    # The type's filter option and the table cells hold the text, not markup.
    assert collector.texts.count(hostile) >= 3

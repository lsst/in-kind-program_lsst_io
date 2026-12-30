# Tests

All tests run through one entry point:

    tox run -e test

The suite has eight parts:

* **Snapshot tests** (`test_conf_snapshots.py`): golden-file tests for the
  card loaders in `ikp_data/loaders/`. See below.
* **Schema, check and validator tests** (`test_schemas.py`): the pydantic
  models in `ikp_data/schemas.py`, the cross-record checks, and the
  `python -m ikp_data.validate` command line. They run against the real card
  data and against small made-up records.
* **Check tests** (`test_html_check.py`, `test_record_checks.py`, `test_opportunity_view.py`):
  the light HTML check on an opportunity summary (each refused and accepted case, and why a
  plain substring search is not enough), the checks for summary HTML, `visible_until` (not
  before the last deadline) and telescope aperture, and `opportunity_view` against a
  reference implementation that works in place on a copy.
* **Validator step tests** (`test_validate.py`): `read_data_dir` (files that cannot be read are
  one problem each, and the other files are still checked) and `validate_records` (records
  held in memory, including a swapped-in edited record).
* **Fixture tests** (`test_fixture_data.py`, `test_telescope_loader.py`): the invented data
  tree in `tests/fixtures/` (see its README) that covers every card type and opportunity phase
  on a fixed date, 2027-03-15.
* **Card page tests** (`test_card_page_assets.py`, `test_card_page_templates.py`,
  `test_related_links.py`, `test_telescope_card_text.py`): the three card page templates and
  their script, and the text on a Telescope Access card. They check that
  the pages have no inline style or script, that table rows and map markers name an existing
  card and carry the filter data, that "Also see" links resolve (across pages and within one),
  and what a card says (observing mode, process note, header, contacts).
* **Escaping tests** (`test_rst_text.py`, `test_answer_escaping.py`, `test_raw_html_escaping.py`,
  `test_form_answer_check.py`): a form answer or title stays text. `rst_text` escapes what
  reStructuredText reads as markup and writes plain `http(s)` URLs and emails as links; the card
  templates escape every value they write into raw HTML; the software card's "Links" and
  "Documentation" rows show the answer as typed, with each web address a link; and the validator
  refuses an answer that reads as a bad link. Each test reads the
  result back with docutils or `html.parser` and uses invented hostile values.
  `test_answer_check_cache.py` covers the cache inside the answer check: it saves the parse, changes
  no result, and keeps nothing it must not (a failed reading, a caller's change to a result).
* **Link-check gate tests** (`test_linkcheck_gate.py`): the script that reads
  the link checker's report and decides whether the build passes (working
  links pass, timeouts warn, broken links fail).

## Golden snapshots

`tests/snapshots/<context>.json` holds the output of each loader in
`ikp_data/loaders/` (datasets, telescopes, opportunities, software, IDACs) as
stable JSON, built for the fixed date 2026-09-15. `test_conf_snapshots.py` calls
`build_contexts` and compares each context with its file, so a change to the
loaders that alters any output shows up as a failing test. One more test imports
`conf.py` (with the clock frozen) and checks it produces the same contexts.

Update them **only for an intended, reviewed change** (for example, a data
edit or an approved loader change). Never update them just to make a failing
test pass without understanding the diff:

    tox run -e test -- --update-snapshots

Then review `git diff tests/snapshots/` and commit the files together with
the change that caused them.

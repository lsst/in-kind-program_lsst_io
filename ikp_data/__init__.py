"""The Rubin In-Kind Program site's data model.

This package describes what a valid card record looks like, independent of how
the site renders it:

* ``ikp_data.schemas``  - one pydantic model per record type (telescope,
  opportunity, dataset, software, IDAC).
* ``ikp_data.checks``   - checks that need more than one record (unique IDs,
  cross-references, sibling consistency, milestone ordering, the opportunity
  summary HTML, ``visible_until`` and the telescope aperture).
* ``ikp_data.html_check`` - ``check_summary_html``, the light check on the HTML
  in an opportunity ``summary``.
* ``ikp_data.loaders.opportunities`` - ``opportunity_view(record, today)`` gives
  the phase, each milestone's ``passed`` and the status line of one record.
* ``ikp_data.validate`` - a command-line validator that runs both over the
  YAML files in ``docs/contribution-types/_data/``.
* ``ikp_data.preview``  - the local-only ``IKP_TODAY`` / ``IKP_DATA_DIR`` preview
  switches that ``conf.py`` applies (refused in CI).

Run the validator from the repository root with::

    python -m ikp_data.validate [--data-dir PATH] [--strict]
"""

"""Tests for three cross-record checks: summary HTML, ``visible_until`` and aperture.

Each check has a record that triggers it and a record that passes. The last tests
run the checks through ``validate_records`` and show which severity fails ``--strict``.
"""

import dataclasses
import shutil
from pathlib import Path

from ikp_data import checks, validate

FIXTURE_DATA_DIR = (
    Path(__file__).resolve().parent / "fixtures" / "docs" / "contribution-types" / "_data"
)


def _record(record_type, file, **data):
    return checks.RecordFile(record_type, file, data)


def _opportunity(**changes):
    data = {
        "summary": "<strong>New</strong> call",
        "visible_until": "2027-06-30",
        "milestones": [
            {"label": "Deadline", "date": "2027-03-01", "role": "deadline"},
            {"label": "Results", "date": "2027-05-01", "role": "results"},
        ],
    }
    data.update(changes)
    return _record("opportunities", "opportunities/call.yaml", **data)


# -- summary HTML ------------------------------------------------------------


def test_summary_with_a_script_is_an_error_that_names_it():
    problems = checks.check_opportunity_summary_html([_opportunity(summary="Hi <script>x()</script>")])
    assert [(p.severity, p.file) for p in problems] == [("error", "opportunities/call.yaml")]
    assert problems[0].message.startswith("summary: ")
    assert "<script>" in problems[0].message


def test_summary_with_an_unclosed_tag_is_an_error():
    problems = checks.check_opportunity_summary_html([_opportunity(summary="<strong>New")])
    assert [p.severity for p in problems] == ["error"]


def test_summary_that_passes_gives_no_problem():
    assert checks.check_opportunity_summary_html([_opportunity()]) == []


def test_summary_that_is_not_text_is_left_to_the_schema():
    assert checks.check_opportunity_summary_html([_opportunity(summary=5)]) == []


# -- visible_until -----------------------------------------------------------

LIVE_OPPORTUNITIES = (
    Path(__file__).resolve().parent.parent / "docs/contribution-types/_data/opportunities"
)


def test_visible_until_before_the_last_deadline_is_a_warning():
    problems = checks.check_visible_until_not_before_last_deadline(
        [_opportunity(visible_until="2027-02-01")]
    )
    assert [p.severity for p in problems] == ["warning"]
    assert "2027-02-01" in problems[0].message and "2027-03-01" in problems[0].message


def test_visible_until_on_or_after_the_last_deadline_passes():
    for day in ("2027-03-01", "2027-06-30"):
        assert checks.check_visible_until_not_before_last_deadline([_opportunity(visible_until=day)]) == []


def test_a_later_results_or_next_milestone_does_not_warn():
    milestones = [
        {"label": "Deadline", "date": "2027-03-01", "role": "deadline"},
        {"label": "Results", "date": "2027-05-01", "role": "results"},
        {"label": "Next call", "date": "2027-09-01", "role": "next"},
    ]
    record = _opportunity(visible_until="2027-03-15", milestones=milestones)
    assert checks.check_visible_until_not_before_last_deadline([record]) == []


def test_no_deadline_means_no_warning():
    milestones = [{"label": "Results", "date": "2027-05-01", "role": "results"}]
    record = _opportunity(visible_until="2027-01-01", milestones=milestones)
    assert checks.check_visible_until_not_before_last_deadline([record]) == []


def test_visible_until_check_ignores_undated_and_odd_milestones():
    milestones = [
        "text",
        {"label": "TBD", "role": "deadline"},
        {"label": "x", "date": "soon", "role": "deadline"},
    ]
    record = _opportunity(milestones=milestones)
    assert checks.check_visible_until_not_before_last_deadline([record]) == []


def test_both_live_banners_produce_no_warning():
    records, _, _ = validate.read_data_dir(LIVE_OPPORTUNITIES.parent)
    live = [r for r in records if r.record_type == "opportunities"]
    assert len(live) >= 2
    assert checks.check_visible_until_not_before_last_deadline(live) == []


def _any_dated_milestone_rule(record):
    """A broader rule (any dated milestone counts), to show why only deadlines are compared."""
    dates = [checks._as_date(m["date"]) for m in record.data["milestones"]]
    return checks._as_date(record.data["visible_until"]) < max(dates)


def test_the_broader_rule_would_warn_on_a_next_milestone():
    milestones = [
        {"label": "Deadline", "date": "2027-03-01", "role": "deadline"},
        {"label": "Next call", "date": "2027-09-01", "role": "next"},
    ]
    record = _opportunity(visible_until="2027-03-15", milestones=milestones)
    # The broader rule warns on the later "next" milestone. The real check does not.
    assert _any_dated_milestone_rule(record) is True
    assert checks.check_visible_until_not_before_last_deadline([record]) == []


# -- aperture ----------------------------------------------------------------


def test_aperture_without_a_metre_size_is_a_warning():
    problems = checks.check_telescope_aperture_has_a_size(
        [_record("telescopes", "telescopes/t.yaml", aperture="large")]
    )
    assert [(p.severity, p.file) for p in problems] == [("warning", "telescopes/t.yaml")]
    assert "large" in problems[0].message


def test_aperture_with_a_metre_size_passes():
    for text in ("4.0m", "2 x 8.4m", "1.9m-1.0m"):
        assert checks.check_telescope_aperture_has_a_size(
            [_record("telescopes", "telescopes/t.yaml", aperture=text)]
        ) == []


def test_missing_aperture_is_left_to_the_schema():
    assert checks.check_telescope_aperture_has_a_size([_record("telescopes", "telescopes/t.yaml")]) == []


# -- through validate --------------------------------------------------------


def _fixture_records_with(file, **changes):
    records, _, _ = validate.read_data_dir(FIXTURE_DATA_DIR)
    return [
        dataclasses.replace(r, data=dict(r.data, **changes)) if r.file == file else r
        for r in records
    ]


def test_new_checks_run_in_validate_records_and_only_the_summary_is_an_error():
    records = _fixture_records_with("opportunities/fixture-open-call.yaml", summary="<b>x")
    records = [
        dataclasses.replace(r, data=dict(r.data, aperture="TBD"))
        if r.record_type == "telescopes"
        else r
        for r in records
    ]

    problems = validate.validate_records(records)

    assert sorted((p.severity, p.file) for p in problems) == [
        ("error", "opportunities/fixture-open-call.yaml"),
        ("warning", "telescopes/fixture-telescope.yaml"),
    ]


def test_warnings_alone_do_not_fail_strict(tmp_path, capsys):
    # A fixture copy whose only problem is an aperture warning: --strict still exits 0.
    data_dir = tmp_path / "_data"
    shutil.copytree(FIXTURE_DATA_DIR, data_dir)
    telescope = data_dir / "telescopes" / "fixture-telescope.yaml"
    telescope.write_text(
        telescope.read_text(encoding="utf-8").replace("aperture: 4.0m", "aperture: TBD"),
        encoding="utf-8",
    )

    assert validate.main(["--strict", "--data-dir", str(data_dir)]) == 0
    assert "1 warning(s)" in capsys.readouterr().out

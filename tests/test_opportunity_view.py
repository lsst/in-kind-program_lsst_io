"""Tests for ``opportunity_view``, the per-record lifecycle function.

``opportunity_view`` returns what ``load_opportunities`` works out for one record:
the phase, each milestone's ``passed`` flag and the status line. It must give the
same answers as a reference implementation that works in place on a copy of the
record (``reference_view``, kept here), and the two are compared on every
fixture and live opportunity across dates that include every phase and every
boundary day.
"""

import copy
import datetime
import re
from pathlib import Path

import yaml

from ikp_data.derive import normalize_strings, parse_date
from ikp_data.loaders import opportunities
from ikp_data.loaders.opportunities import (
    milestone_passed,
    opportunity_phase,
    opportunity_view,
    phase_status_line,
)

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_OPPORTUNITIES = ROOT / "tests/fixtures/docs/contribution-types/_data/opportunities"
LIVE_OPPORTUNITIES = ROOT / "docs/contribution-types/_data/opportunities"


def reference_view(record, today):
    """A reference implementation that works in place on a copy of the record.

    It sets the phase, then each milestone's ``passed``, then the status line on
    the copy, the way ``load_opportunities`` fills in a record.
    """
    record = copy.deepcopy(record)
    record["phase"] = opportunity_phase(record, today)
    passed = []
    for milestone in record.get("milestones") or []:
        if isinstance(milestone, dict):
            milestone["passed"] = milestone_passed(milestone, today)
            passed.append(milestone["passed"])
        else:
            passed.append(None)
    record["status_line"] = phase_status_line(record)
    return {
        "phase": record["phase"],
        "milestones_passed": passed,
        "status_line": record["status_line"],
    }


def _load(folder):
    return {
        path.stem: normalize_strings(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
        for path in sorted(folder.glob("*.yaml"))
    }


def _dates_to_try(records):
    """Every day in a wide range, plus each milestone date and the days either side of it."""
    start = datetime.date(2026, 1, 1)
    days = {start + datetime.timedelta(days=n) for n in range(0, 1100, 2)}
    for record in records:
        for key in [record.get("visible_until")] + [m.get("date") for m in record.get("milestones", [])]:
            date = parse_date(key)
            if date:
                days.update(date + datetime.timedelta(days=d) for d in (-1, 0, 1))
    return sorted(days)


def test_view_equals_the_reference_on_fixtures_for_all_five_phases():
    records = _load(FIXTURE_OPPORTUNITIES)
    phases_seen = set()
    for record in records.values():
        for today in _dates_to_try(records.values()):
            view = opportunity_view(record, today)
            assert view == reference_view(record, today), (record["id"], today)
            phases_seen.add(view["phase"])
    assert phases_seen == {"upcoming", "open", "in_review", "closed", "hidden"}


def test_view_equals_the_reference_on_live_records():
    records = _load(LIVE_OPPORTUNITIES)
    for record in records.values():
        for today in _dates_to_try(records.values()):
            assert opportunity_view(record, today) == reference_view(record, today)


def test_status_line_of_a_call_with_two_deadlines_names_the_second_once_the_first_has_passed():
    # The status line needs each milestone's `passed` flag: the first deadline is
    # behind us on 2026-10-01, so the line must name the second.
    record = {
        "visible_until": "2026-12-31",
        "milestones": [
            {"label": "First deadline", "date": "2026-09-01", "role": "deadline"},
            {"label": "Second deadline", "date": "2026-11-01", "role": "deadline"},
        ],
    }
    today = datetime.date(2026, 10, 1)

    view = opportunity_view(record, today)

    assert view["phase"] == "open"
    assert view["milestones_passed"] == [True, False]
    assert view["status_line"] == "Deadline 1 Nov 2026"
    assert view == reference_view(record, today)


def test_view_does_not_change_the_record():
    record = _load(FIXTURE_OPPORTUNITIES)["fixture-open-call"]
    before = copy.deepcopy(record)
    opportunity_view(record, datetime.date(2027, 3, 15))
    assert record == before


def test_view_keeps_the_place_of_a_milestone_that_is_not_a_dictionary():
    record = {"milestones": ["not a milestone", {"date": "2027-01-01", "role": "deadline"}]}
    view = opportunity_view(record, datetime.date(2027, 3, 15))
    assert view["milestones_passed"] == [None, True]


def test_view_of_a_record_with_no_milestones():
    view = opportunity_view({}, datetime.date(2027, 3, 15))
    assert view == {"phase": "open", "milestones_passed": [], "status_line": ""}


def test_view_does_not_read_the_clock():
    # The module must stay free of clock reads: the answer depends only on `today`.
    source = Path(opportunities.__file__).read_text(encoding="utf-8")
    for clock_read in (r"\bdate\.today", r"\bdatetime\.now", r"\btime\.time\b", r"\butcnow"):
        assert not re.search(clock_read, source), clock_read

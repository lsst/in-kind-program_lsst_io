"""Tests for the validator's two steps: reading files, then validating records.

``read_data_dir`` reads the files; ``validate_records`` checks records held in
memory, so a tool can swap in an edited record without touching disk.
"""

import dataclasses
import shutil
from pathlib import Path

import pytest

from ikp_data import validate

FIXTURE_DATA_DIR = (
    Path(__file__).resolve().parent / "fixtures" / "docs" / "contribution-types" / "_data"
)


def _copy_fixture_data(tmp_path: Path) -> Path:
    """Copy the fixture data tree so a test can add or break files."""
    data_dir = tmp_path / "_data"
    shutil.copytree(FIXTURE_DATA_DIR, data_dir)
    return data_dir


def _record_named(records, file):
    return next(r for r in records if r.file == file)


def _swap(records, file, **changes):
    """Return a copy of ``records`` with one record replaced (the originals are untouched)."""
    return [dataclasses.replace(r, **changes) if r.file == file else r for r in records]


def test_validate_records_matches_validate_data_dir():
    records, read_problems, _ = validate.read_data_dir(FIXTURE_DATA_DIR)
    assert read_problems == []
    problems, _ = validate.validate_data_dir(FIXTURE_DATA_DIR)
    assert validate.validate_records(records) == problems == []


def test_swapped_in_record_missing_a_required_field_is_reported():
    records, _, _ = validate.read_data_dir(FIXTURE_DATA_DIR)
    original = _record_named(records, "telescopes/fixture-telescope.yaml")
    broken = {k: v for k, v in original.data.items() if k != "facility"}

    problems = validate.validate_records(
        _swap(records, original.file, data=broken)
    )

    assert [(p.severity, p.file) for p in problems] == [("error", original.file)]
    assert problems[0].message.startswith("facility:")
    # The record that was read is unchanged.
    assert "facility" in original.data


def test_duplicate_id_in_memory_is_a_cross_record_problem():
    records, _, _ = validate.read_data_dir(FIXTURE_DATA_DIR)
    dataset = _record_named(records, "datasets/TST-FIX-S2.yaml")
    # A second dataset record that reuses the first one's contribution_id.
    duplicate = dataclasses.replace(dataset, file="datasets/duplicate.yaml")

    records_in = records + [duplicate]
    before = list(records_in)

    problems = validate.validate_records(records_in)

    assert records_in == before  # the input list is left alone

    assert [p.file for p in problems] == [duplicate.file]  # the later file is reported
    assert problems[0].severity == "error"
    assert "TST-FIX-S2" in problems[0].message
    assert "already used by" in problems[0].message


def test_unreadable_files_are_one_problem_each_and_others_still_validate(tmp_path):
    fixture_records, _, fixture_file_count = validate.read_data_dir(FIXTURE_DATA_DIR)
    data_dir = _copy_fixture_data(tmp_path)
    # An unquoted impossible date makes yaml.safe_load raise ValueError.
    (data_dir / "datasets" / "bad-date.yaml").write_text(
        "date: 2026-13-45\n", encoding="utf-8"
    )
    # Bytes that are not UTF-8 text.
    (data_dir / "software" / "not-utf8.yaml").write_bytes(b"name: \xff\xfe\x00bad\n")
    # A schema error in a readable file is still reported in the same run.
    (data_dir / "idacs" / "schema-error.yaml").write_text(
        "unexpected_key: 1\n", encoding="utf-8"
    )

    records, read_problems, file_count = validate.read_data_dir(data_dir)
    assert file_count == fixture_file_count + 3
    assert {p.file for p in read_problems} == {
        "datasets/bad-date.yaml",
        "software/not-utf8.yaml",
    }
    assert len(read_problems) == 2
    by_file = {p.file: p.message for p in read_problems}
    assert by_file["datasets/bad-date.yaml"].startswith("not valid YAML")
    assert by_file["software/not-utf8.yaml"] == "not UTF-8 text"
    # Unreadable files are left out of the records.
    assert len(records) == len(fixture_records) + 1

    problems, _ = validate.validate_data_dir(data_dir)
    assert len([p for p in problems if p.file in by_file]) == 2
    assert any(p.file == "idacs/schema-error.yaml" for p in problems)


# A value that is not a string where a contribution ID is expected. A mapping is
# not hashable, so looking it up in a set of IDs would crash the run.
MALFORMED_RELATED_IDS = [[{"a": 1}], [None], [5], [["nested"]], [{"a": 1}, "TST-FIX-S2"]]


@pytest.mark.parametrize("bad_related", MALFORMED_RELATED_IDS)
def test_non_string_related_ids_give_the_schema_error_and_do_not_crash(bad_related):
    records, _, _ = validate.read_data_dir(FIXTURE_DATA_DIR)
    dataset = _record_named(records, "datasets/TST-FIX-S2.yaml")
    opportunity = next(r for r in records if r.record_type == "opportunities")
    # Another file with an unrelated schema error, to show the run carries on.
    idac = next(r for r in records if r.record_type == "idacs")
    other = dict(idac.data, unexpected_key=1)

    curated = dict(dataset.data.get("curated") or {}, related_contribution_ids=bad_related)
    swapped = _swap(records, dataset.file, data=dict(dataset.data, curated=curated))
    swapped = _swap(swapped, opportunity.file, data=dict(opportunity.data, related_contribution_ids=bad_related))
    swapped = _swap(swapped, idac.file, data=other)

    problems = validate.validate_records(swapped)

    assert any(p.file == dataset.file and "related_contribution_ids" in p.message for p in problems)
    assert any(p.file == opportunity.file and "related_contribution_ids" in p.message for p in problems)
    assert any(p.file == idac.file for p in problems)


def test_non_hashable_facility_and_milestone_role_do_not_crash():
    records, _, _ = validate.read_data_dir(FIXTURE_DATA_DIR)
    telescope = next(r for r in records if r.record_type == "telescopes")
    opportunity = next(r for r in records if r.record_type == "opportunities")
    twin = dataclasses.replace(telescope, file="telescopes/twin.yaml", data=dict(telescope.data, facility=["x"]))
    milestones = [{"role": {"a": 1}, "date": "2027-01-01", "label": "x"}]
    swapped = _swap(records, opportunity.file, data=dict(opportunity.data, milestones=milestones))

    validate.validate_records(swapped + [twin])  # must not raise


def test_unopenable_files_are_one_problem_each_and_others_still_validate(tmp_path):
    fixture_records, _, fixture_file_count = validate.read_data_dir(FIXTURE_DATA_DIR)
    data_dir = _copy_fixture_data(tmp_path)
    # A symlink whose target does not exist, and a folder that is named like a file.
    (data_dir / "datasets" / "broken-link.yaml").symlink_to(tmp_path / "no-such-file")
    (data_dir / "software" / "folder.yaml").mkdir()
    (data_dir / "idacs" / "schema-error.yaml").write_text("unexpected_key: 1\n", encoding="utf-8")

    records, read_problems, file_count = validate.read_data_dir(data_dir)

    assert file_count == fixture_file_count + 3
    assert {p.file for p in read_problems} == {"datasets/broken-link.yaml", "software/folder.yaml"}
    assert len(read_problems) == 2
    for problem in read_problems:
        assert problem.message.startswith("could not be read: ")
        assert str(tmp_path) not in problem.message  # no absolute path
    assert len(records) == len(fixture_records) + 1

    problems, _ = validate.validate_data_dir(data_dir)
    assert any(p.file == "idacs/schema-error.yaml" for p in problems)


def test_parse_and_read_messages_have_no_absolute_path_and_no_none(tmp_path, monkeypatch):
    data_dir = _copy_fixture_data(tmp_path)
    # A file PyYAML cannot parse: its own message would quote the file's full path.
    (data_dir / "telescopes" / "bad-yaml.yaml").write_text("a: [1, 2\nb: {\n", encoding="utf-8")
    # A read error that carries no operating-system message (strerror is None).
    (data_dir / "software" / "no-reason.yaml").write_text("x: 1\n", encoding="utf-8")
    real_read_text = Path.read_text
    real_open = Path.open

    def failing(real):
        def wrapper(self, *args, **kwargs):
            if self.name == "no-reason.yaml":
                raise OSError("raised by Python, no system message")
            return real(self, *args, **kwargs)

        return wrapper

    # Both are patched so the test does not depend on how the reader opens the file.
    monkeypatch.setattr(Path, "read_text", failing(real_read_text))
    monkeypatch.setattr(Path, "open", failing(real_open))

    _, read_problems, _ = validate.read_data_dir(data_dir)

    messages = {p.file: p.message for p in read_problems}
    assert set(messages) == {"telescopes/bad-yaml.yaml", "software/no-reason.yaml"}
    assert messages["telescopes/bad-yaml.yaml"].startswith("not valid YAML: ")
    assert "line 2, column 2" in messages["telescopes/bad-yaml.yaml"]
    assert messages["software/no-reason.yaml"] == "could not be read: OSError"
    for message in messages.values():
        assert str(tmp_path) not in message  # no absolute path
        assert "/" not in message
        assert "None" not in message


def test_a_deeply_nested_file_is_one_problem_and_others_still_read(tmp_path):
    fixture_records, _, fixture_file_count = validate.read_data_dir(FIXTURE_DATA_DIR)
    data_dir = _copy_fixture_data(tmp_path)
    # A well-formed document with 3000 levels of nesting overflows the YAML
    # parser's recursion limit.
    deep_yaml = "[" * 3000 + "]" * 3000
    (data_dir / "telescopes" / "too-deep.yaml").write_text(deep_yaml, encoding="utf-8")

    records, read_problems, file_count = validate.read_data_dir(data_dir)

    assert file_count == fixture_file_count + 1
    assert len(read_problems) == 1
    problem = read_problems[0]
    assert (problem.severity, problem.file) == ("error", "telescopes/too-deep.yaml")
    assert problem.message == "not valid YAML: nested too deeply"
    assert str(tmp_path) not in problem.message  # no absolute path
    assert "Traceback" not in problem.message
    assert len(records) == len(fixture_records)  # every good file was read

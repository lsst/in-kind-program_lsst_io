"""Tests for the validator's two steps: reading files, then validating records.

``read_data_dir`` reads the files; ``validate_records`` checks records held in
memory, so a tool can swap in an edited record without touching disk.
"""

import dataclasses
import shutil
from pathlib import Path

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

    problems = validate.validate_records(records + [duplicate])

    assert problems, "a duplicate contribution_id should be reported"
    assert all(p.severity == "error" for p in problems)
    assert any("TST-FIX-S2" in p.message for p in problems)


def test_unreadable_files_are_one_problem_each_and_others_still_validate(tmp_path):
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
    assert file_count == 12
    assert {p.file for p in read_problems} == {
        "datasets/bad-date.yaml",
        "software/not-utf8.yaml",
    }
    assert len(read_problems) == 2
    by_file = {p.file: p.message for p in read_problems}
    assert by_file["datasets/bad-date.yaml"].startswith("not valid YAML")
    assert by_file["software/not-utf8.yaml"] == "not UTF-8 text"
    # Unreadable files are left out of the records.
    assert len(records) == 10

    problems, _ = validate.validate_data_dir(data_dir)
    assert len([p for p in problems if p.file in by_file]) == 2
    assert any(p.file == "idacs/schema-error.yaml" for p in problems)

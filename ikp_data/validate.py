"""Command-line validator for the card data under docs/contribution-types/_data/.

Usage (from the repository root)::

    python -m ikp_data.validate [--data-dir PATH] [--strict]

What it does
------------
Two steps, each a function other code can call:

1. ``read_data_dir`` loads every ``*.yaml`` file in the data sub-folders
   (telescopes, opportunities, datasets, software, idacs) with
   ``yaml.safe_load``. It reads the raw file contents, never the enriched
   dictionaries the loaders (``ikp_data.loaders``) build, because the models
   forbid the derived keys. A missing folder is reported as a problem, and so is
   a file that is not valid YAML, is not UTF-8 text, or cannot be opened or read
   (a broken link, a folder named like a file, no permission).
2. ``validate_records`` checks a list of records against their pydantic models
   (``ikp_data.schemas``), then runs the cross-record checks
   (``ikp_data.checks``). It takes records in memory, so another tool, such as a
   local editing app, can swap in an edited record and run exactly the checks
   the command line runs.

``validate_data_dir`` runs both steps, and the command line prints the report
grouped by file.

Exit status
-----------
* Default (warn-only): always 0 when the data folder could be read, even if
  problems were found, so it can be introduced without blocking anyone.
* ``--strict``: 1 if there is any *error* (warnings alone do not fail).
* 2 if the data folder does not exist.
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

import yaml
from pydantic import ValidationError

from ikp_data.checks import Problem, RecordFile, run_all_checks
from ikp_data.schemas import MODEL_FOR_FOLDER

# docs/contribution-types/_data, found relative to the repository root
# (the folder that contains this package).
DEFAULT_DATA_DIR = (
    Path(__file__).resolve().parent.parent / "docs" / "contribution-types" / "_data"
)


def _format_location(location: tuple) -> str:
    """Turn a pydantic error location like ('form_data', 'email') into 'form_data.email'."""
    return ".".join(str(part) for part in location) or "(whole record)"


def _describe_yaml_error(err: yaml.YAMLError) -> str:
    """A PyYAML error as one short message: the problem and its line and column.

    PyYAML's own text can quote the file's full path, so the message is built
    from the error's parts. The file name is already in the report's heading.
    """
    mark = getattr(err, "problem_mark", None)
    problem = getattr(err, "problem", None)
    if mark is None or problem is None:
        return str(err).replace("\n", " ")
    return f"{problem} (line {mark.line + 1}, column {mark.column + 1})"


def read_data_dir(data_dir: Path) -> tuple[list[RecordFile], list[Problem], int]:
    """Read every record file under ``data_dir`` without validating its contents.

    Returns the records that were read, the problems found while reading
    (a missing folder, or a file that is not valid YAML, is not UTF-8 text, or
    cannot be opened or read) and the number of files found. A file with a
    problem is left out of the records, and the other files are still read.
    A file nested too deeply for the parser counts as not valid YAML.
    """
    records: list[RecordFile] = []
    problems: list[Problem] = []
    file_count = 0

    for folder_name in MODEL_FOR_FOLDER:
        folder = data_dir / folder_name
        if not folder.is_dir():
            problems.append(
                Problem("error", f"{folder_name}/", "expected data folder is missing")
            )
            continue
        for path in sorted(folder.glob("*.yaml")):
            file_count += 1
            label = f"{folder_name}/{path.name}"
            try:
                # Parse text, not the open file: PyYAML puts a file's full path
                # in its error messages, and a report must not show absolute paths.
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
            except yaml.YAMLError as err:
                problems.append(
                    Problem("error", label, f"not valid YAML: {_describe_yaml_error(err)}")
                )
                continue
            except UnicodeDecodeError:
                problems.append(Problem("error", label, "not UTF-8 text"))
                continue
            except RecursionError:
                # Several hundred levels of nested "[" or "{" (about 500 with
                # Python's default recursion limit) overflow the parser. Report
                # the file with a plain sentence (the traceback is long and
                # names paths) and go on with the other files.
                problems.append(Problem("error", label, "not valid YAML: nested too deeply"))
                continue
            except ValueError as err:
                # PyYAML raises a plain ValueError for an unquoted value that
                # looks like a date but is not one, for example 2026-13-45.
                # (UnicodeDecodeError is also a ValueError, which is why it is
                # caught first, above.)
                problems.append(Problem("error", label, f"not valid YAML: {err}"))
                continue
            except OSError as err:
                # A broken symlink, a folder named like a file, no permission.
                # Only the system's message is shown, not the file's full path.
                # strerror can be None (for example, an error raised by Python
                # itself rather than the operating system), so fall back to the
                # error's type name instead of printing "None".
                reason = err.strerror or type(err).__name__
                problems.append(Problem("error", label, f"could not be read: {reason}"))
                continue
            records.append(RecordFile(folder_name, label, data))

    return records, problems, file_count


def validate_records(records: list[RecordFile]) -> list[Problem]:
    """Validate records already held in memory.

    Checks each record against its pydantic model, then runs the cross-record
    checks. Works on any list of records, so a tool can swap in an edited record
    and check it without writing a file. Each record's ``record_type`` must be one
    of the data folder names (telescopes, opportunities, datasets, software,
    idacs), as the records from ``read_data_dir`` are.
    """
    problems: list[Problem] = []

    for record in records:
        model = MODEL_FOR_FOLDER[record.record_type]
        try:
            model.model_validate(record.data)
        except ValidationError as err:
            for item in err.errors():
                problems.append(
                    Problem(
                        "error",
                        record.file,
                        f"{_format_location(item['loc'])}: {item['msg']}",
                    )
                )

    problems.extend(run_all_checks(records))
    return problems


def validate_data_dir(data_dir: Path) -> tuple[list[Problem], int]:
    """Validate every record under ``data_dir``.

    Returns the list of problems and the number of files checked.
    """
    records, read_problems, file_count = read_data_dir(data_dir)
    return read_problems + validate_records(records), file_count


def format_report(problems: list[Problem], file_count: int) -> str:
    """Build the human-readable report, grouped by file."""
    by_file: dict[str, list[Problem]] = defaultdict(list)
    for problem in problems:
        by_file[problem.file].append(problem)

    lines: list[str] = []
    for file in sorted(by_file):
        lines.append(file)
        for problem in by_file[file]:
            lines.append(f"  {problem.severity.upper():7} {problem.message}")
        lines.append("")

    errors = sum(1 for p in problems if p.severity == "error")
    warnings = sum(1 for p in problems if p.severity == "warning")
    lines.append(
        f"Checked {file_count} files: {errors} error(s), {warnings} warning(s) "
        f"in {len(by_file)} file(s)."
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point: validate the card data and return the exit code."""
    parser = argparse.ArgumentParser(
        prog="python -m ikp_data.validate",
        description="Validate the Rubin In-Kind Program card data files.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="Folder holding telescopes/, opportunities/, datasets/, software/ and idacs/ "
        f"(default: {DEFAULT_DATA_DIR})",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with status 1 if any error is found (default: report only).",
    )
    args = parser.parse_args(argv)

    if not args.data_dir.is_dir():
        print(f"Data folder not found: {args.data_dir}", file=sys.stderr)
        return 2

    problems, file_count = validate_data_dir(args.data_dir)
    print(format_report(problems, file_count))

    has_errors = any(p.severity == "error" for p in problems)
    return 1 if (args.strict and has_errors) else 0


if __name__ == "__main__":
    sys.exit(main())

"""Pytest configuration for the loader golden-snapshot tests.

Adds the `--update-snapshots` command-line option. Without it the tests only
*compare* against the committed golden files; with it they rewrite those files.
Rewriting is for an intended, reviewed change only (see tests/README.md).

Also clears the answer check's remembered readings before each test.
"""

import pytest


def pytest_addoption(parser):
    parser.addoption(
        "--update-snapshots",
        action="store_true",
        default=False,
        help="Rewrite tests/snapshots/*.json from the current loader output.",
    )


@pytest.fixture(autouse=True)
def start_each_test_with_an_empty_answer_check_cache():
    """Forget every remembered reading of an answer before each test.

    ``unsafe_reading`` remembers its readings. Without this, a test that checks what
    reading a text does (opens no file, makes no connection) could pass only because
    an earlier test had read the same text, and the reading never happened.
    """
    from ikp_data import rst_text

    rst_text._read_one_line.cache_clear()

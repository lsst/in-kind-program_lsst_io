"""Tests for the validator rule on dataset and software form answers.

The rule (``checks.check_form_answers_read_as_text``) reads the title, every form
answer and two curated fields with docutils and reports what RST would make of
them that the page should not make. Each kind of finding has a severity: link
syntax, script-capable targets, mail headers, block syntax and text-direction
controls are errors; a link to another non-web target and a word ending in an
underscore are warnings. Every case here is judged by what the answer becomes, not
by a text pattern. The answers are invented.
"""

import builtins
import shutil
import socket
from pathlib import Path

import pytest

from ikp_data import checks, rst_text, validate
from ikp_data.rst_text import unsafe_reading

FIXTURE_DATA_DIR = (
    Path(__file__).resolve().parent / "fixtures" / "docs" / "contribution-types" / "_data"
)


def _dataset(title="A title", curated=None, **form_data):
    data = {"title": title, "form_data": form_data}
    if curated is not None:
        data["curated"] = curated
    return checks.RecordFile("datasets", "datasets/X.yaml", data)


def _software(**form_data):
    return checks.RecordFile("software", "software/X.yaml", {"title": "A title", "form_data": form_data})


def _kinds(answer, at_block_start=False):
    return [kind for kind, _ in unsafe_reading(answer, at_block_start=at_block_start)]


ERRORS = [
    ("javascript:alert(1)", rst_text.SCRIPT_TARGET),
    ("JaVaScRiPt:alert(1)", rst_text.SCRIPT_TARGET),
    ("data:text/html,hi", rst_text.SCRIPT_TARGET),
    ("`click <javascript:alert(1)>`__", rst_text.LINK_SYNTAX),
    ("`click <https://example.org>`_", rst_text.LINK_SYNTAX_WEB),
    ("`click <mailto:a@b.org>`__", rst_text.LINK_SYNTAX_WEB),
    ("`click <relative/path>`_", rst_text.LINK_SYNTAX),
    ("`named`_", rst_text.LINK_SYNTAX),
    ("a@b.org?body=x", rst_text.MAIL_HEADERS),
    ("x@localhost?subject=hi", rst_text.MAIL_HEADERS),
    ("mailto:a@b.org?body=x", rst_text.MAIL_HEADERS),
    ("mailto:a@b.org?cc=evil@x.org&body=hi", rst_text.MAIL_HEADERS),
]

WARNINGS = [
    ("ftp://example.org/file", rst_text.OTHER_SCHEME),
    ("ssh://host.example", rst_text.OTHER_SCHEME),
    ("tel:+15551234567", rst_text.OTHER_SCHEME),
    ("file:///etc/passwd", rst_text.OTHER_SCHEME),
    ("see photo_z_ here", rst_text.NAMED_REFERENCE),
    ("see [1]_ here", rst_text.NAMED_REFERENCE),
    ("https://example.org/a_", rst_text.NAMED_REFERENCE),
    ("https://trusted.org@evil.example/x", rst_text.USERINFO_URL),
]

ACCEPTED = [
    "data: 3 TB",
    "plain words, with: a colon",
    "https://example.org/a_b_c",
    "mail jane_doe@example.org",
    "mailto:jane_doe@example.org",
    "x@localhost",
    "**bold** and `code` text",
    "|b|< 10 and -90 < l < 90",
    "snake_case_name",
    # docutils does not read these as links, so they are plain text (the loaders
    # also show them as text).
    "vbscript:run",
    "s3://bucket/key",
    "doi:10.1000/182",
    "“quoted” — it’s …",
    "\"><img src=x onerror=1>",
]


@pytest.mark.parametrize("answer, kind", ERRORS + WARNINGS)
def test_unsafe_reading_names_the_kind_of_finding(answer, kind):
    assert kind in _kinds(answer)


@pytest.mark.parametrize("answer", ACCEPTED)
def test_an_answer_that_reads_as_text_passes(answer):
    assert _kinds(answer) == []
    assert checks.check_form_answers_read_as_text([_dataset(access_url=answer)]) == []


@pytest.mark.parametrize("answer, kind", ERRORS)
def test_an_error_kind_is_reported_as_an_error(answer, kind):
    problems = checks.check_form_answers_read_as_text([_dataset(access_url=answer)])
    assert problems and {p.severity for p in problems} == {"error"}
    assert problems[0].file == "datasets/X.yaml"
    assert problems[0].message.startswith("form_data.access_url: ")


@pytest.mark.parametrize("answer, kind", WARNINGS)
def test_a_warning_kind_is_reported_as_a_warning(answer, kind):
    problems = checks.check_form_answers_read_as_text([_dataset(access_url=answer)])
    assert problems and {p.severity for p in problems} == {"warning"}


def test_the_severity_of_each_kind_is_set_in_one_table():
    kinds = {
        rst_text.LINK_SYNTAX, rst_text.LINK_SYNTAX_WEB, rst_text.SCRIPT_TARGET,
        rst_text.MAIL_HEADERS, rst_text.BLOCK_SYNTAX, rst_text.UNREADABLE, rst_text.TOO_LONG,
        rst_text.OTHER_SCHEME, rst_text.NAMED_REFERENCE, rst_text.USERINFO_URL,
        rst_text.UNSPLITTABLE_URL,
    }
    assert set(checks.SEVERITY_BY_KIND) == kinds
    assert {k for k, v in checks.SEVERITY_BY_KIND.items() if v == "warning"} == {
        rst_text.OTHER_SCHEME, rst_text.NAMED_REFERENCE, rst_text.USERINFO_URL,
    }
    assert checks.CURATED_SEVERITY_OVERRIDES == {rst_text.LINK_SYNTAX_WEB: "warning"}


def test_the_underscore_message_tells_an_editor_what_to_change():
    (problem,) = checks.check_form_answers_read_as_text([_dataset(support_channel="photo_z_")])
    assert problem.message == (
        "form_data.support_channel: has a word ending in an underscore, "
        "which reStructuredText reads as a reference"
    )


def test_the_message_names_the_field_and_never_quotes_the_answer():
    secret = "javascript:alert('quoted-answer')"
    (problem,) = checks.check_form_answers_read_as_text([_software(support=secret)])
    assert problem.message.startswith("form_data.support: ")
    assert "quoted-answer" not in problem.message
    assert "alert" not in problem.message


def test_the_path_of_an_answer_in_a_list_has_its_index():
    problems = checks.check_form_answers_read_as_text(
        [_software(uat_category=["Fine", "javascript:alert(1)"])]
    )
    assert [p.message.split(":")[0] for p in problems] == ["form_data.uat_category[1]"]


def test_the_title_is_checked_too():
    (problem,) = checks.check_form_answers_read_as_text([_dataset(title="javascript:alert(1)")])
    assert problem.message.startswith("title: ")


def test_only_dataset_and_software_records_are_checked():
    record = checks.RecordFile("telescopes", "telescopes/X.yaml", {"title": "javascript:alert(1)"})
    assert checks.check_form_answers_read_as_text([record]) == []


def test_a_record_that_is_not_a_mapping_is_skipped():
    record = checks.RecordFile("datasets", "datasets/X.yaml", ["javascript:alert(1)"])
    assert checks.check_form_answers_read_as_text([record]) == []


# -- the curated fields the sync seeds from answers -----------------------------


@pytest.mark.parametrize("field", ["summary", "target_audience", "primary_recipient"])
def test_the_two_seeded_curated_fields_are_checked(field):
    problems = checks.check_form_answers_read_as_text(
        [_dataset(curated={field: "javascript:alert(1)"})]
    )
    assert [p.message.split(":")[0] for p in problems] == [f"curated.{field}"]


def test_each_wavelength_regime_is_checked():
    problems = checks.check_form_answers_read_as_text(
        [_dataset(curated={"wavelength_regime": ["Optical", "javascript:alert(1)"]})]
    )
    assert [p.message.split(":")[0] for p in problems] == ["curated.wavelength_regime[1]"]


def test_a_curated_field_the_card_only_escapes_is_not_checked():
    record = _dataset(curated={"uat_keywords": ["javascript:alert(1)"]})
    assert checks.check_form_answers_read_as_text([record]) == []


@pytest.mark.parametrize(
    "text",
    [
        ".. default-role:: literal",
        ".. role:: x",
        ".. sectnum::",
        ".. contents::",
        ".. title:: x",
        ".. target-notes::",
    ],
)
def test_a_directive_that_leaves_no_node_still_counts_as_block_syntax(text):
    assert rst_text.BLOCK_SYNTAX in _kinds(text, at_block_start=True)
    problems = checks.check_form_answers_read_as_text([_dataset(curated={"summary": text})])
    assert [p.severity for p in problems] == ["error"]


def test_empty_text_is_not_block_syntax():
    assert _kinds("", at_block_start=True) == []
    assert _kinds("   \n ", at_block_start=True) == []


@pytest.mark.parametrize(
    "text",
    [
        "Plain summary text.",
        "a *stray star",
        "unbalanced `tick",
        "Flux * area *x",
        "**bold** and `code` and https://example.org/x",
    ],
)
def test_text_that_only_has_unbalanced_markup_is_not_block_syntax(text):
    assert rst_text.BLOCK_SYNTAX not in _kinds(text, at_block_start=True)
    assert checks.check_form_answers_read_as_text([_dataset(curated={"summary": text})]) == []


@pytest.mark.parametrize("text", [".. include:: /some/file", "- a list", "1. a list", ":field: x"])
def test_a_summary_that_opens_a_block_is_an_error_but_a_target_audience_is_not(text):
    summary = checks.check_form_answers_read_as_text([_dataset(curated={"summary": text})])
    assert [p.severity for p in summary] == ["error"]
    assert "block syntax" in summary[0].message
    audience = checks.check_form_answers_read_as_text([_dataset(curated={"target_audience": text})])
    assert audience == []  # written after a label, so inside a paragraph


# -- curated fields are written as RST on purpose ------------------------------


@pytest.mark.parametrize(
    "markup",
    ["`site <https://example.org/x>`__", "`site <https://example.org/x>`_", "`mail <mailto:a@b.org>`__"],
)
def test_a_curated_link_to_a_web_or_plain_mail_address_is_a_warning(markup):
    problems = checks.check_form_answers_read_as_text([_dataset(curated={"summary": markup})])
    assert [(p.severity, p.message.split(":")[0]) for p in problems] == [("warning", "curated.summary")]
    assert "http(s) or mailto" in problems[0].message
    # The same markup in a form answer stays an error.
    answer = checks.check_form_answers_read_as_text([_dataset(access_url=markup)])
    assert {p.severity for p in answer} == {"error"}


@pytest.mark.parametrize(
    "markup",
    ["`x <javascript:alert(1)>`__", "`x <ftp://example.org/f>`__", "`x <relative/path>`__", "`named`_",
     "`mail <mailto:a@b.org?body=x>`__"],
)
def test_a_curated_link_to_any_other_target_stays_an_error(markup):
    problems = checks.check_form_answers_read_as_text([_dataset(curated={"target_audience": markup})])
    assert problems and "error" in {p.severity for p in problems}


def test_a_curated_userinfo_url_is_a_warning():
    problems = checks.check_form_answers_read_as_text(
        [_dataset(curated={"summary": "see https://trusted.org@evil.example/x"})]
    )
    assert [(p.severity, p.message.split(":")[0]) for p in problems] == [("warning", "curated.summary")]
    assert "user name" in problems[0].message


def test_a_curated_link_warning_alone_passes_strict(tmp_path):
    data_dir = tmp_path / "_data"
    shutil.copytree(FIXTURE_DATA_DIR, data_dir)
    path = next((data_dir / "datasets").glob("*.yaml"))
    text = path.read_text(encoding="utf-8").replace(
        "An invented catalogue used only by the test fixtures; one card is highlighted.",
        "See `the site <https://example.org/catalogue>`__.",
    )
    assert "the site" in text
    path.write_text(text, encoding="utf-8")
    problems, _ = validate.validate_data_dir(data_dir)
    assert [(p.severity, p.message.split(":")[0]) for p in problems] == [("warning", "curated.summary")]
    assert validate.main(["--data-dir", str(data_dir), "--strict"]) == 0


def test_only_the_curated_fields_a_card_writes_as_rst_are_read():
    hostile = "javascript:alert(1)"
    # A dataset card writes summary, target_audience, primary_recipient and
    # wavelength_regime as RST; a software card writes version.
    assert checks.check_form_answers_read_as_text([_dataset(curated={"data_volume_note": hostile})]) == []
    software = checks.RecordFile(
        "software", "software/X.yaml", {"title": "T", "form_data": {}, "curated": {"summary": hostile}}
    )
    assert checks.check_form_answers_read_as_text([software]) == []
    software = checks.RecordFile(
        "software", "software/X.yaml", {"title": "T", "form_data": {}, "curated": {"version": hostile}}
    )
    (problem,) = checks.check_form_answers_read_as_text([software])
    assert problem.message.startswith("curated.version: ")


# -- text-direction controls ---------------------------------------------------


@pytest.mark.parametrize("control", ["‪", "‫", "‬", "‭", "‮", "⁦", "⁧", "⁨", "⁩"])
def test_a_text_direction_control_character_is_an_error(control):
    value = f"before{control}after"
    problems = checks.check_form_answers_read_as_text(
        [_dataset(access_url=value, curated={"summary": value})]
    )
    assert [(p.severity, p.message) for p in problems] == [
        ("error", "form_data.access_url: contains a text-direction control character"),
        ("error", "curated.summary: contains a text-direction control character"),
    ]
    assert "before" not in "".join(p.message for p in problems)


def test_other_invisible_characters_are_not_text_direction_controls():
    assert checks.check_form_answers_read_as_text([_dataset(access_url="a​b c")]) == []


# -- text too long for docutils to read ------------------------------------------

# What the check puts in front of an answer that is not at the start of a block.
ANSWER_LABEL_LENGTH = len("**Answer:** ")
HOSTILE_TAIL = " javascript:alert(1) `a <ftp://x>`_"


def _text_whose_source_has_length(source_length, at_block_start):
    """A one-line text with a hostile tail, that docutils is handed as ``source_length`` characters."""
    label_length = 0 if at_block_start else ANSWER_LABEL_LENGTH
    filler_length = source_length - label_length - len(HOSTILE_TAIL)
    text = "a" * filler_length + HOSTILE_TAIL
    assert len(text) + label_length == source_length
    return text


def test_the_length_limit_is_the_one_docutils_has():
    import docutils.frontend
    import docutils.parsers.rst

    defaults = docutils.frontend.get_default_settings(docutils.parsers.rst.Parser)
    assert rst_text.LINE_LENGTH_LIMIT == defaults.line_length_limit


@pytest.mark.parametrize("at_block_start", [True, False])
def test_text_at_the_limit_is_read_and_its_links_are_found(at_block_start):
    text = _text_whose_source_has_length(rst_text.LINE_LENGTH_LIMIT, at_block_start)
    kinds = _kinds(text, at_block_start=at_block_start)
    assert rst_text.TOO_LONG not in kinds
    assert rst_text.SCRIPT_TARGET in kinds
    assert rst_text.LINK_SYNTAX in kinds


@pytest.mark.parametrize("at_block_start", [True, False])
def test_text_one_character_over_the_limit_is_reported_as_too_long(at_block_start):
    text = _text_whose_source_has_length(rst_text.LINE_LENGTH_LIMIT + 1, at_block_start)
    assert _kinds(text, at_block_start=at_block_start) == [rst_text.TOO_LONG]


def test_the_label_counts_toward_the_limit_only_away_from_a_block_start():
    # The same text is read at a block start and too long after a label.
    text = _text_whose_source_has_length(rst_text.LINE_LENGTH_LIMIT, at_block_start=True)
    assert rst_text.TOO_LONG not in _kinds(text, at_block_start=True)
    assert _kinds(text, at_block_start=False) == [rst_text.TOO_LONG]


def test_the_limit_applies_to_the_text_as_the_page_gets_it_with_its_spaces_collapsed():
    spaced = "a" + " \n\t" * 10_000 + "b javascript:alert(1)"
    assert _kinds(spaced) == [rst_text.SCRIPT_TARGET]


def test_text_over_the_limit_is_not_parsed_and_is_reported_every_time(monkeypatch):
    import docutils.core

    def refuse(*args, **kwargs):
        raise AssertionError("over-limit text must not reach docutils")

    monkeypatch.setattr(docutils.core, "publish_doctree", refuse)
    text = "word " * 5_000
    for _ in range(3):
        assert _kinds(text) == [rst_text.TOO_LONG]
        assert _kinds(text, at_block_start=True) == [rst_text.TOO_LONG]


def test_the_too_long_sentence_says_what_stopped_and_never_quotes_the_text():
    text = "secret-marker " + "x" * rst_text.LINE_LENGTH_LIMIT
    ((kind, sentence),) = unsafe_reading(text)
    assert kind == rst_text.TOO_LONG
    assert "10,000" in sentence
    assert "secret-marker" not in sentence


def test_too_long_is_an_error_in_every_field_including_the_curated_ones():
    assert checks.SEVERITY_BY_KIND[rst_text.TOO_LONG] == "error"
    assert rst_text.TOO_LONG not in checks.CURATED_SEVERITY_OVERRIDES
    text = "word " * 5_000
    problems = checks.check_form_answers_read_as_text(
        [_dataset(access_url=text, curated={"summary": text, "target_audience": text})]
    )
    assert [(p.severity, p.message.split(":")[0]) for p in problems] == [
        ("error", "form_data.access_url"),
        ("error", "curated.summary"),
        ("error", "curated.target_audience"),
    ]
    assert "word word" not in "".join(p.message for p in problems)


def test_known_bad_docutils_reads_nothing_from_a_line_over_its_limit():
    # Why the check above is needed: without it, a long answer holding a hostile link
    # would read as a document with no paragraph in it, and pass.
    import docutils.core
    import docutils.nodes

    source = _text_whose_source_has_length(rst_text.LINE_LENGTH_LIMIT + 1, at_block_start=True)
    doctree = docutils.core.publish_doctree(source, settings_overrides=dict(rst_text._READ_SETTINGS))
    # Only a system message is left: no paragraph, so no link to find.
    assert all(isinstance(node, docutils.nodes.system_message) for node in doctree.children)
    assert list(doctree.findall(docutils.nodes.reference)) == []


# -- reading never touches a file or the network ---------------------------------


def test_reading_an_include_directive_does_not_open_the_file(tmp_path, monkeypatch):
    canary = tmp_path / "canary_include_target.txt"
    canary.write_text("secret", encoding="utf-8")
    opened = []
    real_open = builtins.open

    def recording_open(file, *args, **kwargs):
        opened.append(str(file))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", recording_open)
    kinds = _kinds(f".. include:: {canary}", at_block_start=True)
    assert not [path for path in opened if "canary_include_target" in path]
    assert rst_text.BLOCK_SYNTAX in kinds


def test_reading_a_raw_directive_with_a_url_does_not_connect(monkeypatch):
    attempts = []

    def refuse(*args, **kwargs):
        attempts.append(args)
        raise OSError("no network in this test")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    kinds = _kinds(".. raw:: html\n   :url: http://example.invalid/x", at_block_start=True)
    assert attempts == []
    assert rst_text.BLOCK_SYNTAX in kinds


def _refuse_network(monkeypatch):
    """Patch the socket calls to raise, and return the list of attempts made."""
    attempts = []

    def refuse(*args, **kwargs):
        attempts.append(args)
        raise OSError("no network in this test")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    return attempts


def test_the_read_settings_leave_a_raw_directive_with_a_url_unconnected(monkeypatch):
    # Straight to docutils with the validator's settings, on the multi-line source the
    # validator would otherwise collapse, so the setting itself is what is tested. The
    # network calls are patched to fail, so a failing test cannot reach the network.
    import docutils.core

    attempts = _refuse_network(monkeypatch)
    source = ".. raw:: html\n   :url: http://example.invalid/x\n"
    docutils.core.publish_doctree(source, settings_overrides=dict(rst_text._READ_SETTINGS))
    assert attempts == []


def test_the_read_settings_keep_raw_output_off():
    import docutils.core
    import docutils.nodes

    source = ".. raw:: html\n\n   <b>raw</b>\n"
    doctree = docutils.core.publish_doctree(source, settings_overrides=dict(rst_text._READ_SETTINGS))
    assert list(doctree.findall(docutils.nodes.raw)) == []


def test_the_read_settings_do_not_open_an_included_file(tmp_path, monkeypatch):
    import docutils.core

    canary = tmp_path / "canary_direct_include.txt"
    canary.write_text("secret", encoding="utf-8")
    opened = []
    real_open = builtins.open

    def recording_open(file, *args, **kwargs):
        opened.append(str(file))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", recording_open)
    docutils.core.publish_doctree(f".. include:: {canary}\n", settings_overrides=dict(rst_text._READ_SETTINGS))
    assert not [path for path in opened if "canary_direct_include" in path]


def test_an_answer_is_read_as_the_one_line_the_page_gets():
    # The loaders collapse every string to one line, so a line break inside an answer
    # cannot start a directive of its own.
    # Without the collapse the second block is a list, which counts as block syntax.
    answer = "fine\n\n- a list item after a line break"
    assert _kinds(answer, at_block_start=True) == []


# -- through the whole validator -----------------------------------------------


def _fixture_with_access_url(tmp_path, value):
    data_dir = tmp_path / "_data"
    shutil.copytree(FIXTURE_DATA_DIR, data_dir)
    path = next((data_dir / "datasets").glob("*.yaml"))
    path.write_text(
        path.read_text(encoding="utf-8").replace("https://example.org/fixture-catalogue", value),
        encoding="utf-8",
    )
    return data_dir


def test_an_error_fails_strict(tmp_path):
    data_dir = _fixture_with_access_url(tmp_path, "javascript:alert(1)")
    problems, _ = validate.validate_data_dir(data_dir)
    assert [(p.severity, p.message.split(":")[0]) for p in problems] == [("error", "form_data.access_url")]
    assert validate.main(["--data-dir", str(data_dir), "--strict"]) == 1


def test_a_warning_alone_passes_strict_and_is_shown(tmp_path, capsys):
    data_dir = _fixture_with_access_url(tmp_path, "ftp://example.org/file")
    problems, _ = validate.validate_data_dir(data_dir)
    assert [(p.severity, p.message.split(":")[0]) for p in problems] == [("warning", "form_data.access_url")]
    assert validate.main(["--data-dir", str(data_dir), "--strict"]) == 0
    assert "WARNING" in capsys.readouterr().out


def test_the_fixture_data_passes_the_rule():
    problems, _ = validate.validate_data_dir(FIXTURE_DATA_DIR)
    assert problems == []


# --- An address that cannot be split into its parts -------------------------


@pytest.mark.parametrize(
    "text",
    [
        "See https://example.org[1] for more",
        "https://[::1",
        "https://a]b",
        "`the site <https://example.org[1]>`__",
        "`the site <http://a.org[>`_",
    ],
)
def test_an_address_that_cannot_be_split_is_a_finding_and_not_a_crash(text):
    assert rst_text.UNSPLITTABLE_URL in _kinds(text)


def test_a_bare_address_is_judged_by_the_part_rst_would_link():
    """docutils links only ``http://a`` of ``http://a.org[``, and that part splits."""
    assert _kinds("http://a.org[") == []


def test_an_unsplittable_address_is_an_error_that_names_the_field_and_quotes_nothing():
    text = "https://secret-marker.org[1]"
    problems = checks.check_form_answers_read_as_text(
        [_dataset(access_url=text, curated={"summary": text})]
    )
    assert [(p.severity, p.file, p.message.split(":")[0]) for p in problems] == [
        ("error", "datasets/X.yaml", "form_data.access_url"),
        ("error", "datasets/X.yaml", "curated.summary"),
    ]
    assert all("secret-marker" not in p.message for p in problems)


def test_the_other_records_are_checked_after_an_unsplittable_address():
    problems = checks.check_form_answers_read_as_text(
        [_dataset(access_url="https://[::1"), _dataset(access_url="javascript:alert(1)")]
    )
    assert len(problems) == 2

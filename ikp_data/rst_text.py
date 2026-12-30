"""Make a form answer safe to place inside the page's reStructuredText.

Why this exists
---------------
A team's form answer is free text, and the dataset and software templates write
it into reStructuredText (RST) paragraphs, badge roles and card titles. RST
reads ``*``, backticks, ``_``, ``|`` and ``:`` as markup, and it turns a bare
``javascript:...`` or ``data:...`` into a live link, and a bare address such as
``a@b.org?body=x`` into a ``mailto:`` link that carries mail headers. Jinja's ``| e`` does not help
here: it escapes HTML, and this is RST.

What it does
------------
``rst_text`` returns RST that shows the answer as written, except for links:

* a plain ASCII ``http(s)`` URL becomes an explicit link, so it stays clickable.
  Two addresses joined by a comma or semicolon are two links. A URL with a user
  name in it (``https://user@host/``), with non-ASCII
  letters in it (an internationalised host or path), or that Python cannot
  split into its parts (a stray square bracket), stays text;
* a bare email address becomes an explicit ``mailto:`` link, without any
  ``?subject=...`` headers: the headers stay text after the link;
* every other scheme (``javascript:``, ``data:``, ``ftp:`` ...) stays plain text;
* every other character that RST reads as markup gets a backslash, including
  ``@``, so no address is turned into a link by RST itself.

Only the characters RST reads as markup are escaped. Smart quotes, dashes and
ellipses are left alone, so Sphinx sets them typographically as usual.

``unsafe_reading`` is the reverse check, for the validator: it reads an answer as
RST the way a page would if nobody had escaped it, and reports what it would
become that the page should not make: a link written in RST syntax, a link to a
script-capable or other non-web target, a ``mailto:`` link with headers, a link
to an address Python cannot split into its parts, a word that RST reads as a
reference. It reads with docutils, not with a scheme pattern,
so ``data: 3 TB`` passes. It follows docutils' own list of URL schemes, so a text
such as ``vbscript:run``, ``s3://bucket`` or ``doi:10.1/x`` is not read as a link
(the loader shows it as text), and Sphinx-only roles are not known to plain
docutils (the loader's escape covers them). It is a check, not a complete filter:
the loaders' escape is what keeps the page safe. Text too long for docutils to read
(about 10,000 characters) is reported as ``TOO_LONG``, because docutils parses nothing
from it and an empty reading would look clean. The reading of each text is remembered
(see ``_read_one_line``), so a caller that checks many times does not read a text twice.

``rst_value`` applies ``rst_text`` to every string in a value that may be a list
or mapping, which is how the loaders escape a whole ``form_data`` section. The
originals stay in the record; the loaders add the escaped copy next to them so
raw-HTML blocks (which need ``| e`` instead) read the plain text.
"""

import functools
import re
import unicodedata
from urllib.parse import urlsplit

# Characters RST reads as markup somewhere in a paragraph, a role value or a card
# title. ``@`` is here because RST turns a bare address into a ``mailto:`` link
# (headers included); ``\\@`` stops that.
_RST_SPECIAL_CHARACTERS = set("\\`*_|:@")

# Inside the text of an explicit link (`text <url>`__) RST reads only these four
# characters as syntax: the backslash, the backtick that ends the link, and the
# angle brackets that mark where the URL starts and ends. Every other escaped
# character leaves a marker in the link's text node, and the theme only shortens
# a GitHub link whose text equals its URL, so a link's text is escaped no further
# than this.
_LINK_TEXT_SPECIAL_CHARACTERS = set("\\`<>")

# One character of a URL that is safe to hand to RST. This leaves out whitespace,
# backtick, ``<``, ``>``, ``"``, ``|``, ``^``, ``{``, ``}`` and the backslash:
# the ones RST or HTML would treat as syntax inside ``<...>``.
_URL_CHARACTER = r"[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]"
_PLAIN_HTTP_URL_RE = re.compile(rf"https?://[A-Za-z0-9]{_URL_CHARACTER}*", re.IGNORECASE)
# The part of a URL between "://" and the first "/", "?" or "#".
_AUTHORITY_RE = re.compile(r"https?://([^/?#]*)", re.IGNORECASE)

# A candidate for a link inside running text: a URL is everything up to the next
# whitespace, or up to a run of "," and ";" that is directly followed by "http://"
# or "https://". People join addresses that way, and each one is then a candidate of
# its own. Any other "," or ";" is part of the URL, and so is an address that follows
# some other character (``.../save/https://...``, ``?u=https://...``).
#
# The candidate is cut at typographic punctuation (see
# ``_cut_at_non_ascii_punctuation``), and the part before that point is checked as
# a whole: it links if it is a plain URL and is text if it is not. A candidate that
# is refused is never shortened to make some of it linkable, so half a URL is never
# linked. An email address is the usual local-part@domain shape.
#
# The pattern takes a whole run of "," and ";" at once, and only if neither another
# one nor an address follows it. That keeps the matching time in proportion to the
# length of the text: looking ahead from each mark of a long run would not.
_URL_CANDIDATE_RE = re.compile(
    r"https?://(?:[^\s,;]+|[,;]+(?![,;]|https?://))+", re.IGNORECASE
)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
_LINK_CANDIDATE_RE = re.compile(
    rf"(?P<url>{_URL_CANDIDATE_RE.pattern})|(?P<email>{_EMAIL_RE.pattern})", re.IGNORECASE
)

# Sentence punctuation that is almost never part of a URL when it ends one.
_TRAILING_PUNCTUATION = ".,;:!?'\""
_CLOSING_PAIRS = {")": "(", "]": "["}


def escape_rst(text):
    """Backslash-escape each character RST reads as markup, and nothing else."""
    return "".join(f"\\{c}" if c in _RST_SPECIAL_CHARACTERS else c for c in str(text))


def escape_link_text(text):
    """Backslash-escape the characters RST reads as syntax inside link text."""
    return "".join(f"\\{c}" if c in _LINK_TEXT_SPECIAL_CHARACTERS else c for c in str(text))


def is_plain_http_url(url):
    """True if ``url`` is one whole ASCII ``http(s)`` URL made only of safe characters.

    A URL with a user name or password (``https://user:pw@host/``,
    ``https://trusted.org@evil.example/``) is not plain: the part before the ``@``
    can make the link look as if it leads somewhere else. A URL that Python
    cannot split is not plain either: the page build splits a link whose text is
    its address, and stops on one it cannot split.
    """
    if not _PLAIN_HTTP_URL_RE.fullmatch(url):
        return False
    if not _can_be_split(url):
        return False
    return "@" not in _AUTHORITY_RE.match(url).group(1)


def _can_be_split(url):
    """False if ``urlsplit`` refuses ``url``, as it does for ``http://a.org[``.

    The characters of such a URL are all allowed in one; it is the square
    brackets, in the host name part, that are in the wrong places.
    """
    try:
        urlsplit(url)
    except ValueError:
        return False
    return True


def rst_link(label, url):
    """An explicit anonymous RST link: the label is escaped as link text, the URL is used as is.

    The caller checks ``url`` first (``is_plain_http_url`` or a ``mailto:`` built
    from a matched address). The double underscore makes the link anonymous, so
    two links with the same label never collide.
    """
    return f"`{escape_link_text(label)} <{url}>`__"


def _cut_at_non_ascii_punctuation(candidate):
    """``candidate`` up to its first non-ASCII punctuation or symbol character.

    Typographic punctuation ends a URL in prose: ``\u201chttps://example.org/x\u201d``,
    ``https://example.org/x\u2026`` and ``https://example.org/x\u2014then`` link the
    ASCII part. A non-ASCII letter does not end it, so an internationalised URL
    stays whole, fails the plain-URL test and is shown as text.
    """
    for index, character in enumerate(candidate):
        if ord(character) > 127 and unicodedata.category(character)[0] in "PS":
            return candidate[:index]
    return candidate


def _split_trailing_punctuation(candidate):
    """Split ``candidate`` into (url, tail), where tail is sentence punctuation.

    "see https://example.org/a." should link ``https://example.org/a`` and leave
    the full stop as text. A closing bracket is part of the URL only when the URL
    holds its opening bracket too.
    """
    end = len(candidate)
    while end > 0:
        last = candidate[end - 1]
        if last in _TRAILING_PUNCTUATION:
            end -= 1
        elif last in _CLOSING_PAIRS and candidate[:end].count(last) > candidate[:end].count(
            _CLOSING_PAIRS[last]
        ):
            end -= 1
        elif last == ">":
            # "<https://example.org>" : the angle bracket is the author's, not the URL's.
            end -= 1
        else:
            break
    return candidate[:end], candidate[end:]


def _link_for_match(match):
    """The explicit link for one URL or email candidate, and where the link ends.

    Returns (link, end). ``link`` is None when the candidate is not a plain http(s)
    URL or a plain email address; the caller then writes it as escaped text.
    ``end`` is the index in the answer just after the text the link replaces,
    which stops before any sentence punctuation that followed a URL.
    """
    if match.group("email"):
        address = match.group("email")
        return rst_link(address, f"mailto:{address}"), match.end()
    url = _cut_at_non_ascii_punctuation(match.group("url"))
    url, _ = _split_trailing_punctuation(url)
    if is_plain_http_url(url):
        return rst_link(url, url), match.start("url") + len(url)
    return None, match.end()


def rst_text(text):
    """RST that shows ``text`` literally, with http(s) URLs and emails as links.

    A link written directly against another character needs an escaped space
    (``\\ ``) on that side so RST reads it as a link. RST removes that
    escaped space from the output, so nothing extra is shown.
    """
    text = "" if text is None else str(text)
    pieces = []
    position = 0
    while True:
        match = _LINK_CANDIDATE_RE.search(text, position)
        if not match:
            pieces.append(escape_rst(text[position:]))
            return "".join(pieces)
        link, end = _link_for_match(match)
        if link is None:
            # Not a link we will write: the whole candidate is plain text.
            pieces.append(escape_rst(text[position:end]))
            position = end
            continue
        before = text[position : match.start()]
        pieces.append(escape_rst(before))
        # The character just before the link decides whether it needs the escaped space.
        preceding = text[match.start() - 1 : match.start()] if match.start() else ""
        if preceding and not preceding.isspace():
            pieces.append("\\ ")
        pieces.append(link)
        following = text[end : end + 1]
        if following and not following.isspace():
            pieces.append("\\ ")
        position = end


def rst_value(value):
    """Apply ``rst_text`` to every string in ``value`` (string, list or mapping).

    Numbers, booleans, dates and ``None`` pass through as they are, because the
    templates write them as they are.
    """
    if isinstance(value, str):
        return rst_text(value)
    if isinstance(value, list):
        return [rst_value(item) for item in value]
    if isinstance(value, dict):
        return {key: rst_value(item) for key, item in value.items()}
    return value


# What ``unsafe_reading`` can report. The validator gives each kind a severity.
LINK_SYNTAX = "link_syntax"  # `text <target>`_ to a target that is not a web or mail address
LINK_SYNTAX_WEB = "link_syntax_web"  # `text <target>`_ to an http(s) URL or a plain mailto: address
USERINFO_URL = "userinfo_url"  # an http(s) link with a user name before the host
SCRIPT_TARGET = "script_target"  # a link docutils reads to javascript:, vbscript: or data:
OTHER_SCHEME = "other_scheme"  # a link to some other scheme, such as ftp:, ssh:, tel: or file:
MAIL_HEADERS = "mail_headers"  # a mailto: link that is more than a plain address
NAMED_REFERENCE = "named_reference"  # a word ending in an underscore, read as a reference
BLOCK_SYNTAX = "block_syntax"  # the text starts a directive, list, comment or field
UNREADABLE = "unreadable"  # docutils failed on the text
UNSPLITTABLE_URL = "unsplittable_url"  # a link to an address ``urlsplit`` refuses
TOO_LONG = "too_long"  # the text is longer than docutils will read, so nothing was checked

# docutils refuses a source line longer than its ``line_length_limit`` and then parses
# nothing, without raising: the document comes back empty. An empty reading would pass a
# long answer that holds a ``javascript:`` link, so ``unsafe_reading`` reports such text
# as ``TOO_LONG`` instead. This is docutils' default; a test compares it with the
# installed docutils, so a change there is noticed.
LINE_LENGTH_LIMIT = 10_000

# What ``unsafe_reading`` puts in front of an answer that is not at the start of a block,
# as the templates do after a label. It counts toward the line length limit.
_ANSWER_LABEL = "**Answer:** "

_SCRIPT_SCHEMES = {"javascript", "vbscript", "data"}
# What may follow "mailto:" without being headers: an address and nothing after it.
_PLAIN_MAILTO_ADDRESS_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+")
_SENTENCES = {
    LINK_SYNTAX: "uses reStructuredText link syntax to a target that is not an http(s) URL or a plain mailto address",
    LINK_SYNTAX_WEB: "uses reStructuredText link syntax to an http(s) or mailto address",
    USERINFO_URL: "reads as an http(s) link with a user name before the host name",
    SCRIPT_TARGET: "reads as a link to a script-capable target (javascript:, vbscript: or data:)",
    OTHER_SCHEME: "reads as a link to a target that is not http(s) or mailto (such as ftp: or tel:)",
    MAIL_HEADERS: "reads as a mailto link with more than a plain address (a ? or & adds mail headers)",
    NAMED_REFERENCE: (
        "has a word ending in an underscore, which reStructuredText reads as a reference"
    ),
    BLOCK_SYNTAX: "starts with reStructuredText block syntax (a directive, list, comment or field)",
    UNREADABLE: "cannot be read as text by the page build",
    UNSPLITTABLE_URL: (
        "reads as a link to an address that cannot be split into its parts "
        "(check its square brackets), so the page build cannot make a link to it"
    ),
    # Built from the limit, so the number in the message cannot drift from the check.
    # The page build itself reads long text: a form answer is escaped by the loaders,
    # and a curated field is written as reStructuredText, which is why this is an error
    # and not a warning. It is the check that cannot read it, so the sentence says the
    # check is what stopped. The edge is a little under the limit after a label.
    TOO_LONG: (
        f"is longer than the answer check can read (about {LINE_LENGTH_LIMIT:,} characters), "
        "so it was not checked for links"
    ),
}

# docutils reads the answer with nothing from the outside: no file inserted, no raw
# output, no configuration file, and no warning text. These stop an answer such as
# ".. include:: /some/path" from opening a file while it is only being checked.
_READ_SETTINGS = {
    "file_insertion_enabled": False,
    "raw_enabled": False,
    "_disable_config": True,
    "report_level": 5,
    "halt_level": 5,
    "warning_stream": False,
}


def _starts_a_block(doctree, one_line):
    """True if the text opens something other than one paragraph.

    A disabled directive, a list, a comment or a field leaves something that is not a
    paragraph first. A paragraph may be followed by system messages: unbalanced
    inline markup (``a *stray star``) leaves one, and it is not block syntax.

    Some directives (``.. default-role::``, ``.. role::``, ``.. sectnum::``,
    ``.. contents::``, ``.. title::``, ``.. target-notes::``) leave no node at all.
    Text that is not empty but gives an empty document can only have been consumed
    by markup of that kind, so it counts as block syntax too.
    """
    import docutils.nodes

    if not doctree.children:
        return bool(one_line.strip())
    first, *rest = doctree.children
    if not isinstance(first, docutils.nodes.paragraph):
        return True
    return any(not isinstance(n, docutils.nodes.system_message) for n in rest)


def _has_userinfo(target):
    """True if ``target`` is an http(s) URL with an ``@`` in the part before the first ``/``."""
    match = _AUTHORITY_RE.match(target or "")
    return bool(match) and "@" in match.group(1)


def _is_web_or_plain_mail_target(target):
    """True for an http(s) URL or a ``mailto:`` address with no mail headers."""
    if target is None:
        return False
    scheme = urlsplit(target).scheme.lower()
    if scheme in ("http", "https"):
        return True
    return scheme == "mailto" and bool(_PLAIN_MAILTO_ADDRESS_RE.fullmatch(target[len("mailto:") :]))


class _CannotReadText(Exception):
    """docutils failed on a text. Raised, not returned, so ``lru_cache`` stores nothing."""


def unsafe_reading(text, at_block_start=False):
    """What RST would read in ``text`` that the page should not make, as ``(kind, sentence)`` pairs.

    The result is empty when the answer reads as plain text, plain http(s) or
    plain ``mailto:`` auto-links, and ordinary markup such as bold. The sentences
    never quote the answer. ``kind`` is one of the constants above, so the caller
    can decide how serious each is.

    The reading is docutils', the parser Sphinx uses, so an answer is judged by what
    it becomes: ``data: 3 TB`` is not a link and passes, ``data:text/html,x`` is a
    link and is reported. The text is first collapsed to one line, as the page's
    loaders do. ``at_block_start`` is for a value the template writes at the start
    of a block (a card summary): there, text that opens a directive, list, comment
    or field is reported too, because nothing comes before it on the line. An
    answer after a label such as ``**Access:**`` is always inside a paragraph.

    Text too long for docutils to read (``LINE_LENGTH_LIMIT``, counting the label
    that is put in front of it when ``at_block_start`` is false) is reported as
    ``TOO_LONG`` and not read at all.
    """
    one_line = " ".join(str(text).split())
    source = one_line if at_block_start else _ANSWER_LABEL + one_line
    # docutils would parse nothing from a line this long (see ``LINE_LENGTH_LIMIT``).
    if len(source) > LINE_LENGTH_LIMIT:
        return [(TOO_LONG, _SENTENCES[TOO_LONG])]
    try:
        return list(_read_one_line(one_line, at_block_start))
    except _CannotReadText:
        # Reported, but never stored: see the comment over ``_read_one_line``.
        return [(UNREADABLE, _SENTENCES[UNREADABLE])]


# The reading of one text, remembered. A caller such as an editor checks the same few
# hundred texts many times in one process, and docutils takes tens of milliseconds for
# each, so reading a text once saves most of the time.
#
# * The key is the text alone (collapsed to one line) and ``at_block_start``, which
#   changes what the same text means (``- item`` is a list at a block start and plain
#   text after a label). The result is a tuple of sentences from ``_SENTENCES`` and never
#   quotes the text, so a remembered result carries nothing from one record to another.
# * The bound is 1,024 texts, each at most ``LINE_LENGTH_LIMIT`` characters (longer text
#   never gets here): about 10 MB of ASCII, up to about 50 MB if every character takes
#   four bytes. The least recently used text is dropped first.
# * A failed reading is never stored. ``_CannotReadText`` is raised, and ``lru_cache``
#   stores a return value but not an exception. A failure can depend on more than the
#   text (a ``RecursionError`` when the call comes from deep in the stack), and a stored
#   failure would make a good answer an error until the process ends.
# * The value is a tuple, and ``unsafe_reading`` returns a new list each time, so a
#   caller that changes its list cannot change the next caller's result.
# * ``lru_cache`` is safe to call from several threads. Two threads reading the same new
#   text may both parse it, and both get the same result.
# * A ``.. role::`` line in a text leaves that role in docutils' registry for the rest of
#   the process (``.. default-role::`` is reset by docutils after each parse). No result
#   depends on it: a result comes only from links, references and the shape of the
#   document, and a role that is defined or undefined leaves none of those.
@functools.lru_cache(maxsize=1024)
def _read_one_line(one_line, at_block_start):
    """The ``(kind, sentence)`` pairs for one text, as a tuple. See the comment above."""
    # Imported here so the loaders, which only escape, do not need docutils.
    import docutils.core
    import docutils.nodes

    source = one_line if at_block_start else _ANSWER_LABEL + one_line
    try:
        doctree = docutils.core.publish_doctree(source, settings_overrides=dict(_READ_SETTINGS))
    except Exception as error:  # docutils can fail on hostile nesting; the answer is then not safe text
        raise _CannotReadText from error

    kinds = []
    if at_block_start and _starts_a_block(doctree, one_line):
        kinds.append(BLOCK_SYNTAX)
    for node in doctree.findall(docutils.nodes.reference):
        target = node.get("refuri")
        # First, because nothing below can look into a target that cannot be split.
        if target is not None and not _can_be_split(target):
            kinds.append(UNSPLITTABLE_URL)
            continue
        if node.rawsource.startswith("`"):
            kinds.append(LINK_SYNTAX_WEB if _is_web_or_plain_mail_target(target) else LINK_SYNTAX)
            if _has_userinfo(target):
                kinds.append(USERINFO_URL)
        elif target is None:
            kinds.append(NAMED_REFERENCE)
        else:
            scheme = urlsplit(target).scheme.lower()
            if scheme in ("http", "https"):
                if _has_userinfo(target):
                    kinds.append(USERINFO_URL)
                continue
            if scheme == "mailto":
                if not _PLAIN_MAILTO_ADDRESS_RE.fullmatch(target[len("mailto:") :]):
                    kinds.append(MAIL_HEADERS)
            elif scheme in _SCRIPT_SCHEMES:
                kinds.append(SCRIPT_TARGET)
            else:
                kinds.append(OTHER_SCHEME)
    # A reference to a target that does not exist is left as a "problematic" node
    # whose text ends in the reference marker: `word_`, `word__` or `[1]_`. A
    # problematic node from something else (a "|b|" substitution) is not a link.
    for node in doctree.findall(docutils.nodes.problematic):
        shown = node.astext().rstrip()
        if shown.endswith("_"):
            kinds.append(LINK_SYNTAX if shown.startswith("`") else NAMED_REFERENCE)
    for _ in doctree.findall(docutils.nodes.footnote_reference):
        kinds.append(NAMED_REFERENCE)
    for _ in doctree.findall(docutils.nodes.citation_reference):
        kinds.append(NAMED_REFERENCE)
    return tuple((kind, _SENTENCES[kind]) for kind in dict.fromkeys(kinds))

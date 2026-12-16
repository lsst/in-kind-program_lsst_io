"""A light check for the HTML in an opportunity's ``summary``.

Why this file exists
--------------------
The opportunity banner prints ``summary`` as authored HTML (for example
``<strong>New</strong>``), so the template does not escape it. Authors are
trusted and every change is reviewed, so the check is deliberately light: any
HTML is accepted except the mistakes and risks listed below. It is a deny-list,
not a sanitizer, and a crafted value could get past it. It guards against
accidents, such as a forgotten closing tag that would swallow the rest of the
page, or a pasted ``<script>``.

``check_summary_html`` is the one implementation. ``ikp_data.checks`` uses it
for ``validate``, and other tools (such as an editing app) can call it directly.

What is refused
---------------
* unbalanced tags: a non-void element that is opened and never closed, or
  closed out of order, and a comment that is never closed;
* a tag that is never finished (``<strong`` or ``<a href="x>`` with no closing
  ``>`` or quote), found as a ``<`` followed by a letter or ``/`` in the text
  (write a literal less-than sign as ``&lt;``; ``5 < 6`` is fine);
* a CDATA section (``<![CDATA[``), and comments written in a way that parsers
  and browsers read differently: ``<!-->``, ``<!--->`` and ``--!>``;
* script-capable or page-changing elements (see ``REFUSED_ELEMENTS``);
* any attribute whose name starts with ``on`` (``onclick``, ``onload``, ...);
* a URL attribute (see ``URL_ATTRIBUTES``) whose value starts with
  ``javascript:``, ``vbscript:`` or ``data:``, ignoring case, whitespace and
  control characters (browsers ignore those when they read a URL).

What is accepted: everything else, including ``<br>``, ``<br/>``, ``<b>``,
``<i>``, ``<a href="https://...">`` and a bare ``&`` as in "R&D".
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

# Elements that can run script, load other pages or change the page around the
# banner. Names are compared in lowercase. The last row holds elements whose
# contents browsers read as text, not as tags ("plaintext" and "xmp" turn the
# rest of the banner, or the page, into text), elements that change or hide page
# content ("title", "body", "html", "noembed", "noframes"), and one that loads
# another page ("portal").
REFUSED_ELEMENTS = frozenset(
    {
        "script", "style", "iframe", "frame", "frameset", "object", "embed", "applet",
        "form", "input", "button", "textarea", "select", "link", "meta", "base",
        "template", "svg", "math", "noscript",
        "plaintext", "xmp", "noembed", "noframes", "title", "body", "html", "portal",
    }
)  # fmt: skip

# Attributes that hold a URL, which a browser may run as script.
URL_ATTRIBUTES = frozenset({"href", "src", "action", "formaction", "xlink:href"})

# URL schemes that run or embed code.
REFUSED_URL_SCHEMES = ("javascript:", "vbscript:", "data:")

# Elements that never have a closing tag, so they never need closing.
VOID_ELEMENTS = frozenset(
    {
        "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
        "param", "source", "track", "wbr",
    }
)  # fmt: skip

# Whitespace and control characters. A browser drops these inside a URL, so
# "java<tab>script:" still runs, and the check must drop them too.
_IGNORED_IN_URL = re.compile(r"[\x00-\x20\x7f-\x9f]")


class _SummaryParser(HTMLParser):
    """Walks the tags once and collects a sentence for each thing refused."""

    def __init__(self) -> None:
        # convert_charrefs=False keeps "&lt;a" in the text as written, so only a
        # real "<" is mistaken for the start of a tag. (This setting affects text
        # only: the parser always unescapes attribute values, so
        # "&#106;avascript:" in an attribute is read as "javascript:".)
        super().__init__(convert_charrefs=False)
        self.refused: list[str] = []  # in the order found, without repeats
        self._open: list[str] = []  # the elements opened and not yet closed
        # Elements that were closed out of order and already reported, so their
        # own closing tag later does not produce a second sentence.
        self._already_reported: list[str] = []

    def _refuse(self, sentence: str) -> None:
        if sentence not in self.refused:
            self.refused.append(sentence)

    # -- opening tags -------------------------------------------------------

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in REFUSED_ELEMENTS:
            self._refuse(f"The summary uses a <{tag}> element, which is not allowed.")
        for name, value in attrs:
            self._check_attribute(tag, name, value or "")
        if tag not in VOID_ELEMENTS:
            self._open.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # "<br/>" is fine. A browser ignores the slash on any other element
        # ("<strong/>" still opens one), so treat those as plain opening tags.
        self.handle_starttag(tag, attrs)

    def _check_attribute(self, tag: str, name: str, value: str) -> None:
        if name.startswith("on"):
            self._refuse(
                f"The <{tag}> element has an '{name}' attribute, "
                "and event handler attributes are not allowed."
            )
        if name in URL_ATTRIBUTES:
            url = _IGNORED_IN_URL.sub("", value).lower()
            for scheme in REFUSED_URL_SCHEMES:
                if url.startswith(scheme):
                    self._refuse(
                        f"The '{name}' attribute of <{tag}> starts with '{scheme}', "
                        "which is not allowed."
                    )

    # -- text, declarations ---------------------------------------------------

    def handle_data(self, data: str) -> None:
        # A "<" that starts a tag was consumed by the parser. One left in the
        # text is the start of a tag that never finished. On the Python releases
        # tried so far the check in `check_unfinished` finds every such case first.
        # This one guards against a release that hands an unfinished tag to
        # handle_data as text instead of leaving it in `rawdata`.
        if _TAG_START.search(data):
            self._refuse(_UNFINISHED_TAG)

    def unknown_decl(self, data: str) -> None:
        if data.upper().startswith("CDATA"):
            self._refuse(
                "The summary has a CDATA section ('<![CDATA[ ... ]]>'), which is not allowed."
            )

    # -- closing tags -------------------------------------------------------

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID_ELEMENTS:
            return  # "</br>" and the like: a browser ignores or repairs these
        if self._open and self._open[-1] == tag:
            self._open.pop()
        elif tag in self._open:
            # Closed while an element inside it is still open: "<b><i></b></i>".
            while self._open[-1] != tag:
                inner = self._open.pop()
                self._already_reported.append(inner)
                self._refuse(
                    f"The </{tag}> tag closes before the <{inner}> element inside it is closed."
                )
            self._open.pop()
        elif tag in self._already_reported:
            self._already_reported.remove(tag)  # the second half of a mistake already reported
        else:
            self._refuse(f"The closing tag </{tag}> has no matching opening tag.")

    def check_unfinished(self) -> None:
        """Refuse a tag the parser could not finish. Call after ``feed`` and before ``close``.

        Whatever the parser could not finish is still in `rawdata` at that point.
        Look then: ``close`` hands it to handle_data in pieces ("<" and "strong"),
        and how it does that differs between Python releases.
        """
        if _TAG_START.search(self.rawdata):
            self._refuse(_UNFINISHED_TAG)

    def finish(self) -> None:
        """Report the elements still open at the end of the text."""
        for tag in self._open:
            self._refuse(f"The <{tag}> element is opened but never closed.")


# A "<" followed by a letter or "/" starts a tag.
_TAG_START = re.compile(r"<[A-Za-z/]")
_UNFINISHED_TAG = "The summary has a tag that is never finished (a missing '>' or closing quote)."


def _comment_problems(text: str) -> tuple[list[str], int | None]:
    """Sentences for comments that are never closed or that are written ambiguously.

    Also returns where the first unclosed comment starts (None if there is none),
    because everything after it is comment text to a browser and is not checked.

    ``<!-->`` and ``<!--->`` end the comment at once in a browser but not in
    every parser, and a browser also ends a comment at ``--!>``. Each is refused.
    """
    problems: list[str] = []
    unclosed_at: int | None = None
    position = 0
    while (start := text.find("<!--", position)) != -1:
        body = start + 4
        if text.startswith((">", "->"), body):
            problems.append(
                "The summary has a comment that ends right after '<!--' "
                "('<!-->' or '<!--->'), which is not allowed."
            )
            position = body + 1
            continue
        end = text.find("-->", body)
        if end == -1:
            problems.append("The summary has a comment ('<!--') that is never closed with '-->'.")
            unclosed_at = start
            break
        if "--!>" in text[body:end]:
            problems.append("The summary has a comment containing '--!>', which is not allowed.")
        position = end + 3
    if "--!>" in text and not any("--!>" in sentence for sentence in problems):
        problems.append("The summary contains '--!>', which is not allowed.")
    return problems, unclosed_at


def check_summary_html(text: str) -> list[str]:
    """Check an opportunity ``summary``. Returns one plain sentence per problem.

    ``text`` must be a ``str``; callers handle a missing summary.

    An empty list means the summary passes. The sentences are meant to be shown
    to the person editing the text, so they name the tag or attribute refused.
    """
    comment_problems, unclosed_at = _comment_problems(text)

    # After an unclosed comment everything is comment text, so only the text
    # before it is parsed. Its tags, if any, are then not reported twice over.
    parsed_text = text if unclosed_at is None else text[:unclosed_at]
    parser = _SummaryParser()
    parser.feed(parsed_text)
    parser.check_unfinished()
    parser.close()
    parser.finish()

    refused = list(parser.refused)
    for sentence in comment_problems:
        if sentence not in refused:
            refused.append(sentence)
    return refused

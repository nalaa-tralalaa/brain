"""Links the account is allowed to publish.

A link in a reply is the one thing on a timeline that does something when
tapped, and a drainer is a page that looks like the project's own site
until a wallet connects to it. Nothing in the drafter's context is trusted,
so the rule is not "do not repeat suspicious links", which asks the model
to spot them. The rule is a list: a host is on it or the link does not go
out. Everything else here is about not being fooled into thinking a link
is on the list. A port of `crates/teeny-safety/src/links.rs` (itself
`legacy/src/safety/links.ts`).
"""

from __future__ import annotations

import html.entities
import re
import urllib.parse
from dataclasses import dataclass, field
from typing import Iterable

from .. import hand


@dataclass(frozen=True)
class AllowlistEntry:
    """One allowlist entry."""

    # Lower-case host. Matches itself and any subdomain.
    host: str
    # When set, the URL's path must start with this, as whole segments.
    path_prefix: str | None = None
    # Only the bare host with no path is allowed: `pump.fun/` in config.
    root_only: bool = False


# What the account may link to without anyone adding to the list: its own
# sites, code and community, and the platforms it is on. The launchpad is
# root-only, so the origin story can name it and a stranger's coin page on
# it still cannot go out.
DEFAULT_LINK_ALLOWLIST: tuple[str, ...] = (
    "tinyhumans.ai",
    "tinyhumansworld.com",
    "tiny.place",
    "github.com/tinyhumansai",
    "x.com",
    "twitter.com",
    "t.me/TinyHumanAi",
    "pump.fun/",
    # Teeny's own code, its Moltbook, its inbox, and the
    # explorer its wallet's receipts are read on.
    "github.com/tiny-terminal",
    "moltbook.com",
    "www.moltbook.com",
    "agentmail.to",
    "solscan.io",
    # Teeny's own site (web/).
    "tinyterminal.wiki",
    # Its former home on GitHub Pages (web/, published to
    # teenydroid/teenydroid.github.io). The exact host only: never all of
    # github.io, where anybody can have a site.
    "teenydroid.github.io",
    # Teeny's own Hugging Face profile and the models it trains and publishes
    # there (hands/hf, teenydroid/embryo first). The path prefix only: never
    # all of huggingface.co, where anybody can publish anything.
    "huggingface.co/teenydroid",
    # The site's old address, now a redirect to it; its build subdomains
    # (hands/deploy) and x402. are still Teeny's shipped work.
    "teeny.enamakel.com",
    # The news and primary sources Teeny's listening hands read (hands/hn,
    # hands/listen) and its posts cite (docs/audit/moltbook-plan.md, §5).
    # Mainstream newsrooms and the original record only: no shorteners, no
    # paste sites, no crypto or token sites.
    "news.ycombinator.com",
    "lobste.rs",
    "arxiv.org",
    "reuters.com",
    "apnews.com",
    "bbc.com",
    "bbc.co.uk",
    "nbcnews.com",
    "arstechnica.com",
    "theverge.com",
    "faa.gov",
)


def parse_allowlist(entries: Iterable[str]) -> list[AllowlistEntry]:
    """Reads `host[/path]` entries, as `LINK_ALLOWLIST` and the operator write them."""
    parsed = []
    for raw in entries:
        entry = raw.strip().lower()
        for scheme in ("https://", "http://"):
            if entry.startswith(scheme):
                entry = entry[len(scheme) :]
                break
        if not entry:
            continue
        host, slash, path = entry.partition("/")
        if not slash:
            parsed.append(AllowlistEntry(host))
        elif path == "":
            parsed.append(AllowlistEntry(host, root_only=True))
        else:
            parsed.append(AllowlistEntry(host, path_prefix=("/" + path).rstrip("/")))
    return parsed


def split_setting(value: str) -> list[str]:
    """`LINK_ALLOWLIST` as a list. The Rust config split on commas; whitespace
    separates too here, because no entry can contain it and a list pasted
    one per line should not become one broken entry."""
    return [entry for entry in re.split(r"[,\s]+", value) if entry]


def configured_allowlist() -> list[AllowlistEntry]:
    """The built-in list plus `LINK_ALLOWLIST` from secrets/teeny.env."""
    extra = split_setting(hand.setting("LINK_ALLOWLIST", "") or "")
    return parse_allowlist([*DEFAULT_LINK_ALLOWLIST, *extra])


# Common enough that a bare "name.tld" in a post is a link everybody taps.
# eth, sol, crypto, nft and dao are not in the root zone but are names wallet
# browsers open (ENS, SNS, Unstoppable). Words that are only identifiers,
# like "wallet", "token", "swap", "dex", "defi" and "coin", are not here: none
# is a delegated tld, no app makes them tappable, and they name things such
# as the teeny.wallet-watch job.
LINKABLE_TLDS = frozenset(
    """
    com net org io ai co me app dev xyz fun place so gg to ly sh link site online info biz tv cc
    finance exchange cash money crypto sol eth wtf lol club live life world zone network tech
    digital cloud page run one top pro vip win bet best store shop space website today news art
    design us uk de fr ru cn in jp br ca au nl ch es it se no fi pl kr tw hk sg id ph vn th tr ua
    cz be at dk ie pt gr nz za mx ar cl ng ke eu is im ac st fm am ws tk ml ga cf gq pw icu click
    monster rest bond cyou buzz cam quest sbs lat mov zip work guru ninja email team trade markets
    capital fund ventures partners solutions services agency studio games game social chat wiki
    blog tools systems foundation dao nft
    """.split()
)

_DOTS = re.compile(r"\[\s*\.\s*\]|\(\s*\.\s*\)|\{\s*\.\s*\}|\s*\(dot\)\s*|\s*\[dot\]\s*|\s+dot\s+", re.IGNORECASE)
_HXXP = re.compile(r"hxxps?://", re.IGNORECASE)
_SPACED_SCHEME = re.compile(r"h\s*t\s*t\s*p\s*(s?)\s*:\s*/\s*/", re.IGNORECASE)


def deobfuscate(text: str) -> str:
    """Ways people write a link so a filter will not see one, folded back into a
    plain URL: "tinyhumans[.]ai", "tinyhumans(dot)ai", "hxxps://"."""
    text = _DOTS.sub(".", text)
    text = _HXXP.sub(lambda m: m.group(0).replace("x", "t").replace("X", "t"), text)
    return _SPACED_SCHEME.sub(r"http\1://", text)


def _sub_mapped(pattern: re.Pattern[str], replace, text: str, spans: list[tuple[int, int]]):
    out: list[str] = []
    out_spans: list[tuple[int, int]] = []
    at = 0
    for found in pattern.finditer(text):
        out.append(text[at:found.start()])
        out_spans.extend(spans[at:found.start()])
        replacement = replace(found)
        span = (spans[found.start()][0], spans[found.end() - 1][1])
        out.append(replacement)
        out_spans.extend([span] * len(replacement))
        at = found.end()
    out.append(text[at:])
    out_spans.extend(spans[at:])
    return "".join(out), out_spans


def _deobfuscate_mapped(text: str) -> tuple[str, list[tuple[int, int]]]:
    """`deobfuscate`, with where each character of the result stood in the
    text as written: spans[i] is the (start, end) the i-th de-obfuscated
    character came from, so a destination found in the folded text can be
    read back exactly as the author wrote it."""
    spans = [(i, i + 1) for i in range(len(text))]
    plain, spans = _sub_mapped(_DOTS, lambda m: ".", text, spans)
    plain, spans = _sub_mapped(_HXXP, lambda m: m.group(0).replace("x", "t").replace("X", "t"), plain, spans)
    plain, spans = _sub_mapped(_SPACED_SCHEME, lambda m: f"http{m.group(1)}://", plain, spans)
    return plain, spans


def _fold_authority(raw: str) -> str:
    """A stated destination with obfuscation folded in the scheme and the
    authority only. A renderer hands the destination to the browser as
    written, and a browser opens "(dot)(dot)" as a segment of that name, not
    as the ".." whole-text deobfuscation would invent: folding the path
    would let "/coin/abc/(dot)(dot)/.." pass as the root-only "/" while the
    emitted link opens "/coin/abc/". The host is folded all the same, so
    "pump(dot)fun" is still judged as the host it names."""
    raw = _HXXP.sub(lambda m: m.group(0).replace("x", "t").replace("X", "t"), raw)
    raw = _SPACED_SCHEME.sub(r"http\1://", raw)
    scheme = raw.find("://")
    start = scheme + 3 if scheme != -1 else 0
    end = len(raw)
    for stop in "/\\?\#"\:
        at = raw.find(stop, start)
        if at != -1:
            end = min(end, at)
    return raw[:start] + _DOTS.sub(".", raw[start:end]) + raw[end:]


# `(?<![\w@.-])` in the legacy pattern, `\w` being ASCII there: a link glued to
# a word, an address or a handle is not a link of its own. A bare name's tld
# has to end where the name does, as it does for a linkifier: in
# "teeny.wallet-watch" or "a.ai-thing" the letters after the dot are the
# start of a longer word, not a tld. A dot is a boundary, so "evil.com" in
# "evil.com.foo-bar" is still found; an underscore is too, as on X.
_URL_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_@.\-])"
    r"""(?:(?:[hH][tT][tT][pP][sS]?://|[wW][wW][wW]\.)[^\s<>"'()\[\]{}]+"""
    r"""|(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,24}(?![A-Za-z0-9-])(?::[0-9]{2,5})?(?:/[^\s<>"'()\[\]{}]*)?)"""
)


def _has_scheme(raw: str) -> bool:
    lower = raw[:8].lower()
    return lower.startswith("http://") or lower.startswith("https://")


@dataclass(frozen=True)
class Url:
    """An http(s) URL as a browser reads it: the parts the allowlist looks at."""

    scheme: str
    username: str
    password: str
    host: str
    port: int | None
    path: str
    query: str | None
    fragment: str | None


_SCHEME = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.\-]*):(.*)$", re.DOTALL)
_DEFAULT_PORTS = {"http": 80, "https": 443}
# What a WHATWG host may not contain once percent-decoded.
_FORBIDDEN_HOST = set(" #%/:<>?@[\\]^|\t\n\r\x00")


def parse_url(absolute: str) -> Url | None:
    """The URL as the WHATWG parser the Rust used (`url::Url`) reads it, for
    the shapes that decide whether a link is what it claims: the last `@`
    ends the credentials, a backslash is a slash, the scheme's own port is no
    port, and a non-ASCII host is its punycode. `None` when a browser would
    not open it."""
    found = _SCHEME.match(absolute.strip())
    if not found:
        return None
    scheme = found.group(1).lower()
    if scheme not in _DEFAULT_PORTS:
        return None
    rest = found.group(2).replace("\\", "/").lstrip("/")
    end = len(rest)
    for stop in "/?#":
        at = rest.find(stop)
        if at != -1:
            end = min(end, at)
    authority, tail = rest[:end], rest[end:]
    username = password = ""
    if "@" in authority:
        userinfo, _, authority = authority.rpartition("@")
        username, _, password = userinfo.partition(":")
    host, colon, port_text = authority.partition(":")
    port: int | None = None
    if colon and port_text:
        if not port_text.isascii() or not port_text.isdigit():
            return None
        digits = port_text.lstrip("0")
        if len(digits) > 5:
            return None
        port = int(digits or "0")
        if port > 65535:
            return None
        if port == _DEFAULT_PORTS[scheme]:
            port = None
    host = urllib.parse.unquote(host)
    if not host.isascii():
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            return None
    host = host.lower()
    if not host or any(c in _FORBIDDEN_HOST for c in host):
        return None
    fragment: str | None = None
    query: str | None = None
    if "#" in tail:
        tail, _, fragment = tail.partition("#")
    if "?" in tail:
        tail, _, query = tail.partition("?")
    return Url(scheme, username, password, host, port, _normalize_path(tail), query, fragment)


_SINGLE_DOT = {".", "%2e"}
_DOUBLE_DOT = {"..", ".%2e", "%2e.", "%2e%2e"}


def _normalize_path(path: str) -> str:
    """The path a browser opens: WHATWG dot segments (`.`, `%2e`, `..`,
    `.%2e`, `%2e.`, `%2e%2e`) are resolved before the request, so
    "/tiny-terminal/../evil" is "/evil" when tapped. The allowlist must
    judge that path, not the spelling that hides it."""
    if not path:
        return "/"
    # For http/https a browser also treats a backslash as a path
    # separator, so "..\\evil" walks up exactly like "../evil".
    # parse_url already folds backslashes before the tail reaches
    # here; fold again so this guard stays correct on its own.
    path = path.replace("\\", "/")
    out: list[str] = []
    segments = path.split("/")[1:]
    for i, segment in enumerate(segments):
        last = i == len(segments) - 1
        lowered = segment.lower()
        if lowered in _DOUBLE_DOT:
            if out:
                out.pop()
            if last:
                out.append("")
        elif lowered in _SINGLE_DOT:
            if last:
                out.append("")
        else:
            out.append(segment)
    return "/" + "/".join(out)


@dataclass(frozen=True)
class FoundLink:
    """One link found in a text."""

    # As it appeared (de-obfuscated), so it can be cut out again.
    raw: str
    # Absolute, with a scheme; None when it did not parse as a URL.
    url: Url | None
    # Where `raw` stands in the de-obfuscated text `find_links` read, so a
    # cut takes only this link: the same text inside a link that stays is
    # left alone. None for a link built by hand, not found here.
    span: tuple[int, int] | None = None


# A fenced block: up to three spaces, then three or more backticks or tildes.
# It ends at a line opening with a fence of the same character at least as
# long, or, unclosed, at the end of the text (as GitHub renders it).
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})", re.MULTILINE)
_TICKS = re.compile(r"`+")


def code_spans(text: str) -> list[tuple[int, int]]:
    """Where the text is markdown code, as (start, end) offsets: fenced blocks
    first, then inline code spans outside them (a run of backticks closed by
    the next run of exactly as many; an unclosed run is plain backticks)."""
    spans: list[tuple[int, int]] = []
    at = 0
    while True:
        opened = _FENCE.search(text, at)
        if opened is None:
            break
        fence = opened.group(1)
        line_end = text.find("\n", opened.end())
        if line_end == -1:
            spans.append((opened.start(), len(text)))
            break
        closing = re.compile(r"^ {0,3}" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}[ \t]*$", re.MULTILINE)
        closed = closing.search(text, line_end + 1)
        end = closed.end() if closed else len(text)
        spans.append((opened.start(), end))
        at = end
    inline: list[tuple[int, int]] = []
    pos = 0
    for start, end in [*spans, (len(text), len(text))]:
        inline.extend(_inline_spans(text, pos, start))
        pos = end
    return sorted(spans + inline)


def _inline_spans(text: str, start: int, end: int) -> list[tuple[int, int]]:
    runs = list(_TICKS.finditer(text, start, end))
    spans: list[tuple[int, int]] = []
    i = 0
    while i < len(runs):
        width = len(runs[i].group(0))
        close = next((j for j in range(i + 1, len(runs)) if len(runs[j].group(0)) == width), None)
        if close is None:
            i += 1
            continue
        spans.append((runs[i].start(), runs[close].end()))
        i = close + 1
    return spans


# What follows a bare name that is an identifier, not a host: the rest of a
# longer identifier (`st_mtime`), a call or an index. Read on GitHub only.
_IDENTIFIER_GOES_ON = ("_", "(", "[")


def _ends_with_dot_segment(raw: str) -> bool:
    """Whether `raw` ends in a path dot segment (`.`, `..`, `%2e.` and
    their spellings), with no query or fragment after it: the segment a
    browser resolves before it requests the page."""
    if "?" in raw or "#" in raw:
        return False
    segment = raw.replace("\\", "/").rsplit("/", 1)[-1]
    lowered = segment.lower()
    return lowered in _SINGLE_DOT or lowered in _DOUBLE_DOT


def _written_dot_segment(raw: str) -> bool:
    """Whether `raw` was written ending in a dot segment exactly:
    "/coin/.." was; "/coin/..,", "/coin/..." and "/coin/..,." were
    not — their last segment is "..,", "..." or "..,.", an ordinary
    segment a browser opens as written, comma and all."""
    if "?" in raw or "#" in raw:
        return False
    segment = raw.replace("\\", "/").rsplit("/", 1)[-1]
    lowered = segment.lower()
    return lowered in _SINGLE_DOT or lowered in _DOUBLE_DOT


def _trim_trailing_punctuation(raw: str) -> str:
    """A bare link as written, without the sentence punctuation after
    it: "read tinyhumans.ai." is the link "tinyhumans.ai". A terminal
    dot segment is not punctuation, though: "/tiny-terminal/.." opens
    "/" in a browser, so its dots stay, or the guard would judge
    "/tiny-terminal/" while the text that goes out still opens "/".
    Trimming never creates a dot segment either: "/coin/..." opens
    "/coin/...", not the "/" its first two dots would open alone, so
    the dots of "..." stay, and the comma in "/coin/..,." stays
    because removing it would leave a ".." nobody wrote. A comma
    right after two dots makes an ordinary segment, not a written
    dot segment: "/coin/..," is judged as "/coin/..," exactly as
    written, so trimming never walks it back to the root-only "/".
    Only a segment written exactly as a dot segment is judged as
    one."""
    written = _written_dot_segment(raw)
    while raw and raw[-1] in ".,;:!?":
        if raw[-1] == "." and _ends_with_dot_segment(raw):
            break
        trimmed = raw[:-1]
        if not written and _ends_with_dot_segment(trimmed):
            break
        raw = trimmed
    return raw


# A link label may hold an escaped bracket (`[ref\]]:` is a definition
# whose label is "ref]"), so the label scan reads a backslash escape as
# one character and only an unescaped `]` closes it.
_REFERENCE_DESTINATION = re.compile(r"^ {0,3}\[(?:\\.|[^\\\]\n])+\]:[  \t]*<?$")
# A reference definition's header line on its own: the destination may
# stand on the next line, after the one line ending markdown allows
# between the colon and the destination it states.
_REFERENCE_HEADER = re.compile(r"^ {0,3}\[(?:\\.|[^\\\]\n])+\]:[ \t]*<?\r?$")


def _is_reference_destination(text: str, start: int) -> bool:
    """Whether the match at `start` is a reference definition's
    destination: `[ref]: ...` on its own line, or the destination on
    the line after the header (`[ref]:` then the destination, which
    markdown reads as the same definition). A blank line between the
    header and the text is not a definition: only the one line ending
    after the colon belongs to it, so prose after a blank line keeps
    the bare-link reading."""
    # An angle opener belongs to the definition, not to the match.
    end = start - 1 if start and text[start - 1] == "<" else start
    at = end
    while at and text[at - 1] in " \t":
        at -= 1
    if at and text[at - 1] == "\n":
        header_start = text.rfind("\n", 0, at - 1) + 1
        return bool(_REFERENCE_HEADER.match(text[header_start:at - 1]))
    line_start = text.rfind("\n", 0, end) + 1
    return bool(_REFERENCE_DESTINATION.match(text[line_start:end]))


def _escaped(text: str, at: int) -> bool:
    """Whether the character at `at` is backslash-escaped: an odd run of
    backslashes stands before it."""
    backslashes = 0
    while at - backslashes - 1 >= 0 and text[at - backslashes - 1] == "\\\":
        backslashes += 1
    return backslashes % 2 == 1


def _label_opens(text: str, close: int) -> bool:
    """Whether the `]` at `close` ends a link label: an unescaped `[`
    opens it, brackets balanced and escapes skipped. "\\\[x](...)" opens
    nothing — the bracket is literal text — so its parentheses state no
    destination and suppress nothing inside them."""
    depth = 0
    at = close
    while at >= 0:
        char = text[at]
        if char in "[]" and not _escaped(text, at):
            depth += 1 if char == "]" else -1
            if depth == 0:
                return True
        at -= 1
    return False


def _inline_destination_open(text: str, start: int) -> str | None:
    """How the match at `start` opens as an inline destination:
    "angle" for `](<...>)`, "plain" for `](...)`, else None. Spaces,
    tabs and the one line ending markdown allows may stand between
    `](` and the destination (and before an angle opener). The `]`
    must end a label an unescaped `[` opened: "\\\[x](...)" is prose,
    and the links inside its parentheses render on their own."""
    angle = bool(start and text[start - 1] == "<")
    at = start - 1 if angle else start
    while at and text[at - 1] in " \t":
        at -= 1
    if at and text[at - 1] == "\n":
        at -= 1
        if at and text[at - 1] == "\r":
            at -= 1
        while at and text[at - 1] in " \t":
            at -= 1
    if text[max(0, at - 2):at] == "](" and _label_opens(text, at - 2):
        return "angle" if angle else "plain"
    return None


# The ASCII punctuation a backslash escapes in markdown: `\(` is a
# parenthesis that opens nothing, `\>` closes no angle destination.
_ASCII_PUNCTUATION = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")
# A markdown character reference: a named HTML5 entity or a numeric
# reference, semicolon required, as CommonMark reads them in a link
# destination. "&period;&period;" is ".." to the renderer, so judging
# the spelling would let it walk out of an allowed prefix unseen.
_CHARACTER_REFERENCE = re.compile(r"&(?:#([0-9]{1,7})|#[xX]([0-9a-fA-F]{1,6})|([A-Za-z][A-Za-z0-9]{1,31}));")


def _decode_character_reference(found: re.Match[str]) -> str:
    decimal, hexadecimal, named = found.groups()
    if named is not None:
        return html.entities.html5.get(f"{named};", found.group(0))
    codepoint = int(decimal, 10) if decimal is not None else int(hexadecimal, 16)
    if codepoint == 0 or codepoint > 0x10FFFF or 0xD800 <= codepoint <= 0xDFFF:
        return "\uFFFD"
    return chr(codepoint)


def _decode_destination(raw: str) -> str:
    """A stated markdown destination as the renderer reads it: backslash
    escapes and character references both resolved, in one pass, so an
    escaped `&` stays the literal character it was written as instead of
    opening a reference. A standalone autolink is not read this way: GFM
    keeps `<...>` literal, escapes and references included."""
    out: list[str] = []
    at = 0
    while at < len(raw):
        char = raw[at]
        if char == "\\" and at + 1 < len(raw) and raw[at + 1] in _ASCII_PUNCTUATION:
            out.append(raw[at + 1])
            at += 2
            continue
        if char == "&":
            found = _CHARACTER_REFERENCE.match(raw, at)
            if found is not None:
                out.append(_decode_character_reference(found))
                at = found.end()
                continue
        out.append(char)
        at += 1
    return "".join(out)


def _scan_plain_destination(text: str, start: int, opening: int) -> int | None:
    """Where a non-angle destination starting at `start` ends, or
    None when its parentheses do not balance before a terminator.
    Parentheses belong to the destination in balanced pairs (escaped
    ones never count): at the opening depth a `)` ends it (closing
    an inline link at depth 1, unmatched before a reference
    destination at depth 0). Only whitespace and control characters
    end it at the opening depth (a title follows whitespace): GFM
    lets brackets, braces and quotes stand inside a plain
    destination, so stopping at one would judge a truncated URL.
    Ending deeper is no destination markdown states, so the caller
    falls back to the bare reading."""
    depth = opening
    at = start
    while at < len(text):
        char = text[at]
        if char == "\\" and at + 1 < len(text) and text[at + 1] in _ASCII_PUNCTUATION:
            at += 2
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            if depth == opening:
                return at
            depth -= 1
        elif char in " \t\n\r" or ord(char) < 0x20:
            return at if depth == opening else None
        at += 1
    return at if depth == opening else None


def _scan_angle_destination(text: str, start: int, allow_space: bool, escapes: bool = True) -> int | None:
    """Where an angle destination starting at `start` (just after
    `<`) ends: its first unescaped `>`, or None when a line ending,
    an unescaped `<`, or the end of the text comes first. A link's
    or definition's angle destination may hold spaces and any
    parentheses; an autolink's may hold neither spaces nor line
    endings, so a space there is no autolink and the caller falls
    back to the bare reading. Backslash escapes are markdown's, and
    an autolink is not markdown destination syntax: GFM reads no
    escapes inside `<...>`, so with `escapes=False` a backslash is
    an ordinary character and the first `>` closes the autolink."""
    at = start
    while at < len(text):
        char = text[at]
        if escapes and char == "\\" and at + 1 < len(text) and text[at + 1] in _ASCII_PUNCTUATION:
            at += 2
            continue
        if char == ">":
            return at
        if char == "<" or char in "\n\r" or ord(char) < 0x20:
            return None
        if char in " \t" and not allow_space:
            return None
        at += 1
    return None


def _skip_link_whitespace(text: str, at: int) -> int:
    while at < len(text) and text[at] in " \t\n\r":
        at += 1
    return at


def _inline_link_close(text: str, at: int) -> int | None:
    """Where the inline link whose destination ends at `at` closes: the
    index just past its `)`, after the whitespace and the optional title
    markdown allows between the destination and the close. None when no
    `)` completes it: "[x](https://x.com/<https://evil.com>" states no
    destination, so the autolink inside it renders on its own and must
    be judged on its own, not skipped as part of a link that never was."""
    at = _skip_link_whitespace(text, at)
    if at < len(text) and text[at] in "\"'(":
        opener = text[at]
        closer = ")" if opener == "(" else opener
        at += 1
        while at < len(text):
            char = text[at]
            if char == "\\" and at + 1 < len(text) and text[at + 1] in _ASCII_PUNCTUATION:
                at += 2
                continue
            if char == closer:
                at += 1
                break
            if opener == "(" and char == "(":
                return None
            at += 1
        else:
            return None
        at = _skip_link_whitespace(text, at)
    if at < len(text) and text[at] == ")":
        return at + 1
    return None


def _explicit_destination(text: str, start: int) -> tuple[int, str, int] | None:
    """Where the stated destination at `start` ends, whole, what kind
    of destination states it, and where matching may resume: an inline
    destination's balanced parentheses and an angle destination's
    spaces belong to it, so the bare-link pattern, which stops at the
    first parenthesis, does not say where it ends. The kind is
    "markdown" for a link's or a definition's destination, whose
    backslash escapes and character references are read, and
    "autolink" for a standalone `<...>`, which stays literal. An
    inline destination counts only when its link completes — the
    closing `)` stands after the destination and its optional title —
    and matching resumes past that `)`, title included, because a
    name inside a valid link's title is no link of its own either.
    None when no destination is stated there, the stated one does
    not balance, or its link never closes: the caller then reads
    the match as before, and anything inside the would-be link is
    found and judged on its own."""
    inline = _inline_destination_open(text, start)
    if inline == "angle":
        end = _scan_angle_destination(text, start, allow_space=True)
        if end is None:
            return None
        close = _inline_link_close(text, end + 1)
        return (end, "markdown", close) if close is not None else None
    if inline == "plain":
        end = _scan_plain_destination(text, start, opening=1)
        if end is None:
            return None
        close = _inline_link_close(text, end)
        return (end, "markdown", close) if close is not None else None
    if _is_reference_destination(text, start):
        if start and text[start - 1] == "<":
            end = _scan_angle_destination(text, start, allow_space=True)
        else:
            end = _scan_plain_destination(text, start, opening=0)
        return (end, "markdown", end) if end is not None else None
    if start and text[start - 1] == "<":
        end = _scan_angle_destination(text, start, allow_space=False, escapes=False)
        return (end, "autolink", end) if end is not None else None
    return None


def _is_explicit_destination(text: str, start: int, end: int) -> bool:
    """Whether the match at (start, end) is a destination markdown
    states outright: a link's or image's `](...)` (angle-bracketed
    `](<...>)` too), a reference definition's `[ref]: ...` (its
    destination on the next line too), or an autolink's `<...>`. A
    stated destination is judged exactly as written, path
    characters and all: the `)` or `>` that closes it already says
    where it ends, so no sentence punctuation is trimmed from
    inside it. Only a bare link in prose gets that trimming."""
    if _inline_destination_open(text, start) is not None:
        return True
    if start and text[start - 1] == "<" and text[end:end + 1] == ">":
        return True
    return _is_reference_destination(text, start)


def find_links(text: str, code_is_code: bool = False) -> list[FoundLink]:
    """Every link in the text, obfuscated ones included. A bare "name.tld" counts
    only when the tld is one people actually get links on, so "node.js" and
    "v1.2" are words; anything with a scheme, a www, or a path is a link.

    `code_is_code` is for GitHub's markdown, where a code span or fenced block
    is never linkified: a bare name inside one (`pr-agent-budget.sh`, a file
    whose extension is a tld) is code, not a link. Outside code, a bare name
    whose last label runs straight on into `_`, `(` or `[` is code written in
    prose: `path.stat.st_mtime`, `m.start(`, `rows.first[0]`. GitHub never
    linkifies a bare name, and a host cannot hold an underscore, a call or an
    index. There a bare name with a path is a link only when its tld is one
    people get links on, as a bare name without one always was: `.github/x`
    and `.keep/y` are files, `evil.com/x` is still a link. Anything with a
    scheme or a www is a link wherever it sits, code or not."""
    found = []
    plain, spans = _deobfuscate_mapped(text)
    code = code_spans(plain) if code_is_code else []
    pos = 0
    while True:
        match = _URL_PATTERN.search(plain, pos)
        if match is None:
            break
        matched = match.group(0)
        start = match.start()
        # A stated destination is judged as the renderer reads it,
        # whole: its balanced parentheses belong to it, so
        # "/coin/..(x)/.." is judged by the "/coin/" a browser opens,
        # not by the "/coin/.." the bare-link pattern stops at. It is
        # read back as written, not as deobfuscation folded it:
        # "(dot)(dot)" in its path is a segment of that name, never
        # the ".." folding would invent, while an obfuscated host is
        # still folded and judged as the host it names. A markdown
        # destination's escapes and character references are read
        # ("&period;&period;" opens ".."); a standalone autolink
        # stays literal, because GFM reads neither inside `<...>`,
        # so the URL parser, not markdown, says what its `\` opens.
        # Only a bare link in prose sheds sentence punctuation.
        scanned = _explicit_destination(plain, start)
        if scanned is not None and scanned[0] > start:
            scan_end, kind, consume_end = scanned
            raw = plain[start:scan_end]
            judged = _fold_authority(text[spans[start][0]:spans[scan_end - 1][1]])
            if kind == "markdown":
                judged = _decode_destination(judged)
        else:
            consume_end = start
            raw = matched if _is_explicit_destination(plain, start, match.end()) else _trim_trailing_punctuation(matched)
            judged = raw
        # Matching resumes after the whole consumed destination, not
        # after the pattern's shorter match inside it: a name inside
        # the destination ("(x.com)") is part of that link, never a
        # second link of its own. A separate link after the closing
        # delimiter still stands past the resume point and is found.
        pos = max(match.end(), start + len(raw), consume_end)
        if not raw:
            continue
        explicit = _has_scheme(judged) or judged[:4].lower() == "www."
        if not explicit:
            if any(start <= match.start() and match.start() + len(raw) <= end for start, end in code):
                continue
            if code_is_code and raw == match.group(0) and "/" not in raw and ":" not in raw:
                if plain[match.end():match.end() + 1] in _IDENTIFIER_GOES_ON:
                    continue
            host = re.split(r"[/:?#]", judged)[0]
            tld = host.rsplit(".", 1)[-1].lower()
            # With a path, a made-up tld is still worth stripping: it costs a
            # word and it cannot be tapped anyway. Not on GitHub, where a cut
            # refuses the whole draft and a path after a made-up tld is a file:
            # `.github/workflows`, `.keep/snap`, `outer.rows/outer.status`.
            if tld not in LINKABLE_TLDS and ("/" not in judged or code_is_code):
                continue
        absolute = judged if _has_scheme(judged) else f"https://{judged}"
        found.append(FoundLink(raw, parse_url(absolute), (match.start(), match.start() + len(raw))))
    return found


_ASCII_HOST = re.compile(r"^[a-z0-9.\-]+\Z")
_IPV4 = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+\Z")


def judge_link(link: FoundLink, allowlist: list[AllowlistEntry]) -> str | None:
    """Whether one link may go out: None when it may, else why not, for the
    log and the hold.

    The shape of the URL is checked before the host, because every trick for
    making a bad host look like a good one lives in the shape:
    "tinyhumans.ai@evil.example", "tinyhumans.ai.evil.example", a Cyrillic
    "а" in the name, a raw IP, a port."""
    url = link.url
    if url is None:
        return "not a parseable URL"
    if url.scheme not in ("https", "http"):
        return f"scheme {url.scheme}: is not http(s)"
    if url.username or url.password:
        return "credentials in the URL"
    host = url.host
    if not _ASCII_HOST.match(host):
        return "non-ascii host"
    if any(label.startswith("xn--") for label in host.split(".")):
        return "punycode host"
    if _IPV4.match(host):
        return "raw IP address"
    if url.port is not None:
        return "explicit port"

    path = url.path.rstrip("/")
    has_query = bool(url.query)
    has_fragment = bool(url.fragment)
    for entry in allowlist:
        if host != entry.host and not host.endswith(f".{entry.host}"):
            continue
        if entry.root_only:
            if not path and not has_query and not has_fragment:
                return None
            continue
        if entry.path_prefix is not None:
            prefix = entry.path_prefix.lower()
            lower = path.lower()
            if lower == prefix or lower.startswith(f"{prefix}/"):
                return None
            continue
        return None
    return f"{host} is not on the link allowlist"


@dataclass
class LinkFilterResult:
    """A text with its disallowed links cut."""

    text: str
    # Each link that was cut, with why ({"link", "reason"}). Empty when the
    # text was already clean.
    removed: list[dict[str, str]] = field(default_factory=list)
    # Links that were checked and left in.
    kept: list[str] = field(default_factory=list)


_RUNS_OF_BLANKS = re.compile(r"[ \t]{2,}")
# Only punctuation that ends a word: the blank before `.keep` or `.env` stays,
# or tidying would glue "from .keep" into the link-shaped "from.keep".
_BLANKS_BEFORE_PUNCTUATION = re.compile(r"[ \t]+([,.!?])(?![\w/])")
_EMPTY_BRACKETS = re.compile(r"\(\s*\)")


def filter_links(text: str, allowlist: list[AllowlistEntry], code_is_code: bool = False) -> LinkFilterResult:
    """The text with every disallowed link cut out. Cutting rather than refusing,
    because a reply is almost never about its link: "check the repo:
    github.com/evil" is still a reply without the tail. The caller decides
    whether what is left is worth sending. `code_is_code` is find_links':
    GitHub's markdown only. A cut takes only the link's own span: the same
    text inside a link that stays (a kept link's path, say) is left alone,
    so what goes out is still the link the guard approved."""
    removed: list[dict[str, str]] = []
    kept: list[str] = []
    cleaned = deobfuscate(text)
    cuts: list[tuple[int, int]] = []
    for link in find_links(text, code_is_code):
        reason = judge_link(link, allowlist)
        if reason is None:
            kept.append(link.raw)
        else:
            removed.append({"link": link.raw, "reason": reason})
            if link.span is not None:
                cuts.append(link.span)
    if not removed:
        return LinkFilterResult(text, removed, kept)
    if cuts:
        cut_out: list[str] = []
        at = 0
        for start, end in sorted(cuts):
            cut_out.append(cleaned[at:start])
            at = max(at, end)
        cut_out.append(cleaned[at:])
        cleaned = "".join(cut_out)
    else:  # a link with no span was built by hand, not found here
        for entry in removed:
            cleaned = cleaned.replace(entry["link"], "")
    tidied = _RUNS_OF_BLANKS.sub(" ", cleaned)
    tidied = _BLANKS_BEFORE_PUNCTUATION.sub(r"\1", tidied)
    tidied = _EMPTY_BRACKETS.sub("", tidied)
    return LinkFilterResult(tidied.strip(), removed, kept)

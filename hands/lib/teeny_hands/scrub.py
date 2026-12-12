"""One line of text, safe to keep and to publish: no URL (and so no query
string), no address, nothing that looks like a key, and not too long.
bin/health scrubs the errors it quotes with it; hands/moltbook material
scrubs Teeny's receipts."""

from __future__ import annotations

import re

MAX_CHARS = 300

#: A link, scheme or not: a www. link is an address too. Prose
#: punctuation in front of it ("...www.", "(www.", "see:www.") must
#: not hide it, and a dotted label in front of the www. goes with
#: the host, while an email holding a www. (bob@www.example.com,
#: bobwww.example@host.net, bob.www.example@host.net,
#: www.bob@example.com) is left for EMAIL to take out whole: the
#: lookahead refuses a www. whose host part runs into an @, so the
#: local part cannot leak. Trailing prose punctuation stays.
_URL = re.compile(
    r"\b[a-z][a-z0-9+.-]*://\S*[^\s.,;:!?)\]}'\"]"
    r"|(?<![\w%+@-])(?:[\w-]+\.)*www\.(?![\w.%+-]*@)\S*[^\s.,;:!?)\]}'\"]",
    re.IGNORECASE)
_HOST = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b")
#: An email is an address too, dotted domain or not: a single-label
#: domain (bob@localhost), an IP-literal domain (bob@[127.0.0.1],
#: bob@[::1]) and a bare IP domain (bob@10.0.0.5, bob@::1,
#: bob@2001::1, bob@::) all go whole, local part included. The
#: dotted domain is tried before the bare IPv4 prefix, so a domain
#: that merely starts with four numeric labels
#: (bob@10.0.0.5..example.com) goes whole instead of leaving its
#: suffix behind. A clock time is not an IPv6 domain: the coloned
#: branch refuses a clock-shaped domain (meet@12:34:56), while a
#: compressed IPv6 domain holds "::" (bob@2001::1, bob@::). A
#: package tag is not an address: react@18, react@v18, a
#: prerelease like react@18-beta and
#: pkg@next/beta/rc/canary/alpha/dev/latest stay in any case, as do
#: a clock time (meet@5pm), a digest (nginx@sha256:abcd) and a
#: bracketed non-address like note@[1].
EMAIL = re.compile(
    r"\b[\w.%+-]+@(?:\[[\w:%-]*[.:][\w:.%-]*\]"
    r"|[\w.-]+\.[^\W\d_]{2,}[\w-]*"
    r"|(?:\d{1,3}\.){3}\d{1,3}(?!\.[\w-])"
    r"|::(?:[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4})*(?:(?:\.\d{1,3}){3})?)?"
    r"|[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4})*::(?:[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4})*)?(?:(?:\.\d{1,3}){3})?"
    r"|(?!\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?i:[ap]m)?(?![0-9A-Fa-f:.]))(?:[0-9A-Fa-f]{1,4}:){2,}[0-9A-Fa-f:.]*"
    r"|(?!(?i:\d{1,2}[ap]m|v?\d+(?:\.\d+)*(?:-[\w.-]+)?|sha\d+|latest|next|beta|rc|canary|alpha|dev)(?![\w-]))[\w-]+(?!\.\d)(?!\.[\w-]))"
    r"(?![\w-])")
#: An IPv6 literal: full form is eight hex groups; the compressed form
#: must hold "::" with hex on at least one side, so a clock time
#: (12:34:56) or a scope separator (std::vector) never matches.
_IPV6 = re.compile(r"\b(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}\b"
                   r"|\b(?:[0-9A-Fa-f]{1,4}:)*[0-9A-Fa-f]{1,4}::(?:[0-9A-Fa-f]{1,4}:)*[0-9A-Fa-f]{0,4}(?![0-9A-Za-z])"
                   r"|(?<![0-9A-Za-z_])::[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4})*\b")
#: An IPv6 literal that ends in a dotted quad (::ffff:192.0.2.1,
#: 2001:db8::192.0.2.1, or six groups then the quad). It goes first and
#: whole: left to _IPV6, the hex-looking first octet ("192") is taken as
#: the last group and the rest of the quad (".0.2.1") leaks.
_IPV6_QUAD = re.compile(r"(?<![0-9A-Za-z_:])(?:(?:[0-9A-Fa-f]{1,4}:){6}"
                        r"|(?:[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4})*)?::(?:[0-9A-Fa-f]{1,4}:)*)"
                        r"(?:\d{1,3}\.){3}\d{1,3}(?!\d|\.\d)")
_KEYISH = re.compile(r"\b(?:sk|pk|ghp|gho|github_pat|xox[a-z]?|AKIA)[-_A-Za-z0-9]{6,}|[A-Za-z0-9_-]{32,}")


def scrub(text: str, max_chars: int = MAX_CHARS) -> str:
    line = " ".join(str(text).split())
    line = _URL.sub("[url]", line)
    line = EMAIL.sub("[address]", line)
    line = _IPV6_QUAD.sub("[host]", line)
    line = _IPV6.sub("[host]", line)
    line = _HOST.sub("[host]", line)
    line = _KEYISH.sub("[redacted]", line)
    return line if len(line) <= max_chars else line[:max_chars].rstrip() + "..."

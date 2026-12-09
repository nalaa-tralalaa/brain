"""One line of text, safe to keep and to publish: no URL (and so no query
string), no address, nothing that looks like a key, and not too long.
bin/health scrubs the errors it quotes with it; hands/moltbook material
scrubs Teeny's receipts."""

from __future__ import annotations

import re

MAX_CHARS = 300

_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.IGNORECASE)
#: A URL written without its scheme is still a URL, query string and all:
#: www.example.com/reset?sig=..., //cdn.example.com/x, user:pass@host/path,
#: localhost:8080/admin. A bare host with no path stays (module names and
#: file names are dotted too, and a lone host:port is not a URL); a path,
#: query or fragment makes it a URL. Userinfo alone does not: ada@example.com
#: is an email, for _EMAIL below, unless a port or path after the host makes
#: it a URL. Labels, host length, userinfo and port are bounded, so a long
#: spaceless token cannot make the pattern backtrack over the whole token.
#: The last label must be letters: a numeric one is a dotted number (4.5/5,
#: a version pair, a CIDR range), not a host. A fragment on a file name
#: (README.md#tests) is an anchor in a file, not a URL; a fragment on any
#: other host still is. A www. prefix that is really userinfo
#: (www.sales@example.com/...) must not match as a host: the www branch has
#: to end the authority, so that token reaches the userinfo branch, or
#: _EMAIL when no port or path follows. An IPv4 path is a URL unless it is
#: a CIDR suffix (10.0.0.1/24 stays for _HOST below); telling the two apart
#: directly avoids rescanning the rest of the token for a ? or # at every
#: dotted quad in it. An IPv6 literal ending in a dotted quad, with a path,
#: query or fragment, is taken whole here, before its IPv4 suffix can match
#: on its own and leave the prefix behind.
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_HOSTNAME = rf"(?:localhost|(?:{_LABEL}\.){{1,10}}[a-z]{{2,24}})"
_FILE_EXT = r"(?:md|markdown|txt|rst|py|js|ts|tsx|jsx|json|toml|yaml|yml|html|css|png|jpe?g|gif|svg|pdf)"
_IPV4 = r"\d{1,3}(?:\.\d{1,3}){3}"
_USERINFO = r"[^\s/@:]{1,64}(?::[^\s/@]{0,64})?@"
_IPV6_QUAD_SRC = (r"(?:(?:[0-9A-Fa-f]{1,4}:){6}"
                  r"|(?:[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4}){0,5})?::(?:[0-9A-Fa-f]{1,4}:){0,6})"
                  r"(?:\d{1,3}\.){3}\d{1,3}(?!\d|\.\d)")
_BARE_URL = re.compile(
    rf"(?<![\w@./-])(?:(?:{_USERINFO})?\[?{_IPV6_QUAD_SRC}\]?"
    rf"(?::\d{{1,5}})?(?:[/#]\S*|\?\S+)"
    rf"|www\.(?:{_LABEL}\.){{0,9}}[a-z][\w-]{{1,62}}(?::\d{{1,5}})?(?:[/#]\S*|\?\S+)?"
    rf"(?![@\w-]|:[a-z0-9]|\.[^\s/@]*@)"
    rf"|(?://)?{_USERINFO}{_HOSTNAME}:\d{{1,5}}(?:[/#]\S*|\?\S+)?"
    rf"|(?://)?(?:{_USERINFO})?"
    rf"(?:{_HOSTNAME}(?::\d{{1,5}})?(?:/\S*|\?\S+)"
    rf"|(?:localhost|(?:{_LABEL}\.){{1,10}}(?!{_FILE_EXT}(?::\d{{1,5}})?#)[a-z]{{2,24}})"
    rf"(?::\d{{1,5}})?#\S*)"
    rf"|(?://)?(?:{_USERINFO}{_IPV4}(?::\d{{1,5}})?(?:[/#]\S*|\?\S+)?"
    rf"|{_IPV4}(?::\d{{1,5}}(?:/\S*|\?\S+)|[?#]\S+|/(?!\d{{1,3}}(?:\s|$|[,;:)\]}}>\"']|\.(?![a-z0-9])))\S+)))", re.IGNORECASE)
_HOST = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b")
#: An email is an address too; chan/reads already took these out locally,
#: but every other scrub consumer (moltbook material, bin/health) left
#: them standing.
_EMAIL = re.compile(r"\b[\w.%+-]+@[\w.-]+\.[^\W\d_]{2,}\b")
#: An IPv6 literal: full form is eight hex groups; the compressed form
#: must hold "::" with hex on at least one side, so a clock time
#: (12:34:56) or a scope separator (std::vector) never matches.
_IPV6 = re.compile(r"\b(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}\b"
                   r"|\b(?:[0-9A-Fa-f]{1,4}:){0,6}[0-9A-Fa-f]{1,4}::(?:[0-9A-Fa-f]{1,4}:){0,6}[0-9A-Fa-f]{0,4}(?![0-9A-Za-z])"
                   r"|(?<![0-9A-Za-z_])::[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4}){0,6}\b")
#: An IPv6 literal that ends in a dotted quad (::ffff:192.0.2.1,
#: 2001:db8::192.0.2.1, or six groups then the quad). It goes first and
#: whole: left to _IPV6, the hex-looking first octet ("192") is taken as
#: the last group and the rest of the quad (".0.2.1") leaks.
_IPV6_QUAD = re.compile(rf"(?<![0-9A-Za-z_:]){_IPV6_QUAD_SRC}")
_KEYISH = re.compile(r"\b(?:sk|pk|ghp|gho|github_pat|xox[a-z]?|AKIA)[-_A-Za-z0-9]{6,}|[A-Za-z0-9_-]{32,}")


def scrub(text: str, max_chars: int = MAX_CHARS) -> str:
    line = " ".join(str(text).split())
    line = _URL.sub("[url]", line)
    line = _BARE_URL.sub("[url]", line)
    line = _EMAIL.sub("[address]", line)
    line = _IPV6_QUAD.sub("[host]", line)
    line = _IPV6.sub("[host]", line)
    line = _HOST.sub("[host]", line)
    line = _KEYISH.sub("[redacted]", line)
    return line if len(line) <= max_chars else line[:max_chars].rstrip() + "..."

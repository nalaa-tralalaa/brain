"""A JSON-over-HTTPS client with a bearer key, for the hands whose service is
a plain REST API (hands/moltbook, hands/mail).

What it promises, as hands/gh's client does:

- Nothing that leaves it names a URL, a header or the key. An error says
  which status the service answered and the service's own short message,
  because a URL can carry a query the model wrote and a header carries the
  key. urllib's exceptions are not chained: their repr names the URL.
- It never follows a redirect. urllib would replay the Authorization header
  to wherever a 3xx points (Moltbook's bare domain redirects to www and the
  key would go with it), so a redirect is an error naming its status only.
- A 429 is a `RestError` with `retry_after` (seconds) read from the
  `Retry-After` header or the body; the hand turns it into a refusal with the
  wait, and never retries a write itself.
- A service that authenticates some other way (slop.cash's session cookie)
  calls with `auth=False` and its own `headers`; `exchange` also hands back
  the response headers (a `Set-Cookie`). Neither ever reaches a message.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Mapping, Sequence

from . import hand

TIMEOUT_SECONDS = 30.0
_MESSAGE_CHARS = 200
# How deep _scrub follows a body before cutting it to "[nested]".
_SCRUB_DEPTH = 100


class RestError(hand.HandError):
    """A failed call. `status` is the HTTP status, or None when the service
    was not reached or answered something unreadable; `body` is its parsed
    JSON error body when it sent one (never echoed whole to a caller)."""

    def __init__(self, message: str, status: int | None = None, retry_after: float | None = None, body: Any = None) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.body = body


class TooLarge(RestError):
    """An answer longer than the caller's `limit`; the rest was not read."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:  # noqa: D401 - urllib's hook
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _parse(body: bytes) -> Any:
    try:
        return json.loads(body)
    except (ValueError, UnicodeDecodeError, RecursionError):
        # A body nested past json's own recursion limit is unreadable, the
        # same as a malformed one: None, never a RecursionError escaping
        # request() with the body unscrubbed.
        return None


#: Caller headers that carry a credential (a session cookie, an API key sent
#: as its own header): their values are secrets like the bearer key, and a
#: service echoing one in an error body must not put it in a message.
_CREDENTIAL_HEADERS = {"cookie", "set-cookie", "authorization", "x-api-key", "api-key", "x-auth-token"}


def _secrets(key: str | None, headers: Mapping[str, str] | None) -> tuple[str, ...]:
    """Every credential value this call carries: the bearer KEY, and each
    credential header's value whole and in pieces (a cookie's token after
    `=`, a bearer token after the scheme), longest first."""
    found = [key] if key else []
    for name, value in (headers or {}).items():
        if name.lower() in _CREDENTIAL_HEADERS and isinstance(value, str) and value:
            found.append(value)
            for piece in value.replace(";", " ").split():
                candidate = piece.partition("=")[2] or piece
                if len(candidate) >= 8 and candidate.lower() not in {"bearer", "basic"}:
                    found.append(candidate)
    return tuple(sorted({s for s in found if s}, key=len, reverse=True))


#: A credential header echoed back in a body, whatever scheme, casing or
#: value the service puts after the colon (`authorization: Basic <base64>`
#: is not the bearer token that was sent, so no literal secret matches it):
#: only the value token goes, not the rest of the line. The token ends at
#: the first semicolon, comma, quote or whitespace, so a message or a
#: one-line JSON body keeps whatever follows the credential. A quoted
#: value goes whole to its closing quote (a `;` or `,` inside the quotes
#: is part of the value, and the fields after the closing quote stay). An
#: escaped quote inside a quoted value (serialized JSON in a message) is
#: part of the value too, not its end: the quoted branch is escape-aware
#: and stops only at the unescaped closing quote.
#: A quoted value with no closing quote (a body cut off mid-value) goes
#: to the end of its line: everything after the opening quote may be
#: credential, and nothing after it can be trusted as a following field.
#:
#: Authorization is matched apart: its value is a scheme and the
#: credential that follows it (`Token <secret>`, `Digest username=...,
#: response=...`), so the scheme word and every `name=value` parameter
#: after it go with the credential, whatever scheme the service names.
#: Cookie is matched apart too: every `name=value` pair in it is a
#: credential, so the whole pair sequence goes. Set-Cookie keeps the
#: single-token rule: only its first pair is the credential, and the
#: attributes after it (`Path=/`, `HttpOnly`) are not secrets.
_HEADER_ECHO = re.compile(
    r"(?i)\b(?P<auth_name>authorization)(?P<auth_key_quote>[\"']?)(?P<auth_sep>\s*:\s*)"
    r"(?:(?P<auth_quote>[\"'])(?P<auth_quoted>(?:\\.|(?!(?P=auth_quote))[^\\\n])*)(?P=auth_quote)"
    r"|(?P<auth_open_quote>[\"'])(?P<auth_unterminated>(?:\\.|(?!(?P=auth_open_quote))[^\\\n])*(?:\\)?)(?=\n|\Z)"
    r"|(?P<auth_scheme>[A-Za-z][A-Za-z0-9+._-]*\s+)?"
    r"(?P<auth_token>[A-Za-z0-9._-]+=(?:\"[^\"]*\"|[^\s;,\"'<>]+)|[^\s;,\"'<>]+)"
    r"(?P<auth_params>(?:\s*,\s*[A-Za-z0-9._-]+=(?:\"[^\"]*\"|[^\s;,\"'<>]+))*)?)"
    r"|\b(?P<name>set-cookie|x-api-key|api-key|x-auth-token)(?P<key_quote>[\"']?)(?P<sep>\s*:\s*)"
    r"(?:(?P<quote>[\"'])(?P<quoted>(?:\\.|(?!(?P=quote))[^\\\n])*)(?P=quote)"
    r"|(?P<open_quote>[\"'])(?P<unterminated>(?:\\.|(?!(?P=open_quote))[^\\\n])*(?:\\)?)(?=\n|\Z)"
    r"|(?P<token>[^\s;,\"'<>]+))"
    r"|\b(?P<cookie_name>cookie)(?P<cookie_key_quote>[\"']?)(?P<cookie_sep>\s*:\s*)"
    r"(?:(?P<cookie_quote>[\"'])(?P<cookie_quoted>(?:\\.|(?!(?P=cookie_quote))[^\\\n])*)(?P=cookie_quote)"
    r"|(?P<cookie_open_quote>[\"'])(?P<cookie_unterminated>(?:\\.|(?!(?P=cookie_open_quote))[^\\\n])*(?:\\)?)(?=\n|\Z)"
    r"|(?P<cookie_pairs>[^\s;,\"'<>]+(?:\s*;\s*[^\s;,\"'<>]+)*))")


def _header_echo_repl(match: re.Match[str]) -> str:
    """One _HEADER_ECHO match with only its credential value cut out.

    A scheme word (`Bearer`, `Token`, ...) goes with the credential it
    introduces, and so do an authorization value's `name=value`
    parameters. An unquoted short plain word is left alone: `Missing
    cookie: sign in again` is a message, not a header echo, and a word
    under the same 8-character floor `_secrets` uses for credential
    pieces is not a credential value (a literal secret that short is
    still cut by the secrets pass in `_scrub`). Trailing sentence
    punctuation stays.
    """
    groups = match.groupdict()
    if groups["auth_name"] is not None:
        name, key_quote, sep = groups["auth_name"], groups["auth_key_quote"], groups["auth_sep"]
        quoted, quoted_value = groups["auth_quote"], groups["auth_quoted"]
        open_quote, value = groups["auth_open_quote"], groups["auth_unterminated"]
    elif groups["cookie_name"] is not None:
        name, key_quote, sep = groups["cookie_name"], groups["cookie_key_quote"], groups["cookie_sep"]
        quoted, quoted_value = groups["cookie_quote"], groups["cookie_quoted"]
        open_quote, value = groups["cookie_open_quote"], groups["cookie_unterminated"]
    else:
        name, key_quote, sep = groups["name"], groups["key_quote"], groups["sep"]
        quoted, quoted_value = groups["quote"], groups["quoted"]
        open_quote, value = groups["open_quote"], groups["unterminated"]
    if quoted is not None:
        if not quoted_value:
            return match.group(0)
        return f"{name}{key_quote}{sep}{quoted}[the key]{quoted}"
    if open_quote is not None:
        if not value:
            return match.group(0)
        return f"{name}{key_quote}{sep}{open_quote}[the key]"
    if groups["auth_name"] is not None:
        span = (groups["auth_scheme"] or "") + groups["auth_token"] + (groups["auth_params"] or "")
        shaped = groups["auth_scheme"] is not None
    elif groups["cookie_name"] is not None:
        span = groups["cookie_pairs"]
        shaped = "=" in span
    else:
        span = groups["token"]
        shaped = False
    core = span.rstrip(".!?)] }")
    if not core or core in ("[the", "[the key]", _SECRET_MARK):
        return match.group(0)
    plain = core.replace("-", "")
    if not shaped and plain.isalpha() and len(plain) < 8:
        return match.group(0)
    return f"{name}{key_quote}{sep}[the key]{span[len(core):]}"


#: A credential named in a URL query string (or fragment) in a body: the
#: service may echo a URL this call never sent, so no literal secret
#: matches the value either.
_QUERY_SECRET = re.compile(
    r"(?i)([?&#;](?:api[_-]?key|access[_-]?token|auth[_-]?token|token|key|secret|"
    r"password|passwd|signature|sig|session)=)[^&\s\"'<>#]+")


#: Stand-in for a known secret while the shape rules run. It carries no
#: space, so a header token that begins or ends with a secret stays one
#: token for _HEADER_ECHO; the final "[the key]" would split at its space
#: and strand the token's suffix. It becomes "[the key]" on the way out.
_SECRET_MARK = "\x00the-key\x00"


def _scrub(parsed: Any, secrets: tuple[str, ...], depth: int = 0) -> Any:
    """PARSED with every secret cut out of every string in it, so neither the
    error message nor the stored body can echo a credential back. Known
    secret values go literally, first, so no shape rule can rewrite part
    of a known token (a query rule matching inside it) and strand the
    rest; a credential header echoed in any scheme or casing, and a
    credential in a URL query string, go by shape. A body nested past
    _SCRUB_DEPTH levels is cut to "[nested]" rather than recursing until
    RecursionError escapes request()."""
    if isinstance(parsed, str):
        for secret in secrets:
            parsed = parsed.replace(secret, _SECRET_MARK)
        parsed = _HEADER_ECHO.sub(_header_echo_repl, parsed)
        parsed = _QUERY_SECRET.sub(r"\1[the key]", parsed)
        return parsed.replace(_SECRET_MARK, "[the key]")
    if depth >= _SCRUB_DEPTH:
        return "[nested]"
    if isinstance(parsed, Mapping):
        return {_scrub(k, secrets, depth + 1): ("[the key]" if isinstance(k, str)
                                      and k.lower() in _CREDENTIAL_HEADERS
                                      else _scrub(v, secrets, depth + 1))
                for k, v in parsed.items()}
    if isinstance(parsed, list):
        return [_scrub(v, secrets, depth + 1) for v in parsed]
    return parsed


def _message(parsed: Any) -> str | None:
    """The service's own error text, clipped. PARSED is scrubbed of secrets
    first (`_scrub`): a secret echoed across the clip would leave a piece no
    later scrub matches."""
    if not isinstance(parsed, Mapping):
        return None
    for field in ("error", "message", "detail"):
        value = parsed.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()[:_MESSAGE_CHARS]
    return None


def _retry_after(headers: Any, parsed: Any) -> float | None:
    raw = headers.get("Retry-After") if headers is not None else None
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            pass
    if isinstance(parsed, Mapping):
        for key, scale in (("retry_after_seconds", 1.0), ("retry_after_minutes", 60.0)):
            value = parsed.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return max(0.0, float(value) * scale)
    return None


class RestApi:
    """One service: `name` for messages, `base` (no trailing slash), the key."""

    def __init__(self, name: str, base: str, key: str | None, agent: str) -> None:
        self.name = name
        self._base = base.rstrip("/")
        self._key = key
        self._agent = agent

    def __repr__(self) -> str:
        return f"RestApi({self.name})"

    def call(
        self,
        method: str,
        path: str,
        query: Sequence[tuple[str, str]] = (),
        body: Any = None,
        auth: bool = True,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        """One request; its JSON (an empty answer is {}). `auth` False sends
        no key at all (Moltbook's registration); `headers` are sent as well."""
        return self.exchange(method, path, query, body, auth, headers)[0]

    def exchange(
        self,
        method: str,
        path: str,
        query: Sequence[tuple[str, str]] = (),
        body: Any = None,
        auth: bool = True,
        headers: Mapping[str, str] | None = None,
    ) -> tuple[Any, Any]:
        """`call`, and the response's headers (an `email.message.Message`)."""
        return self.request(method, path, query, body, auth, headers)[1:]

    def request(
        self,
        method: str,
        path: str,
        query: Sequence[tuple[str, str]] = (),
        body: Any = None,
        auth: bool = True,
        headers: Mapping[str, str] | None = None,
        limit: int | None = None,
    ) -> tuple[int, Any, Any]:
        """`exchange`, with the status the service answered first (a 2xx:
        anything else is a RestError). hands/call passes it on."""
        url = self._base + path
        if query:
            url += "?" + urllib.parse.urlencode(list(query))
        sent = {"accept": "application/json", "user-agent": self._agent}
        sent.update({name.lower(): value for name, value in (headers or {}).items()})
        if auth:
            if not self._key:
                raise hand.HandError(f"{self.name}: no API key")
            sent["authorization"] = f"Bearer {self._key}"
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            sent["content-type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=sent, method=method)
        failure: RestError | None = None
        text = b""
        received: Any = None
        status = 0
        try:
            with _OPENER.open(request, timeout=TIMEOUT_SECONDS) as response:
                # With a LIMIT, one byte more than it at most is ever read.
                text = response.read() if limit is None else response.read(limit + 1)
                if limit is not None and len(text) > limit:
                    raise TooLarge(f"{self.name} answered more than {limit} bytes", response.status)
                received = response.headers
                status = response.status
        except urllib.error.HTTPError as exc:
            try:
                # With a LIMIT, an error's body is held to it as well.
                error_body = exc.read() if limit is None else exc.read(limit + 1)
            except OSError:
                error_body = b""
            finally:
                exc.close()
            if limit is not None and len(error_body) > limit:
                raise TooLarge(f"{self.name} answered more than {limit} bytes", exc.code) from None
            parsed = _scrub(_parse(error_body), _secrets(self._key, headers))
            if 300 <= exc.code < 400:
                failure = RestError(f"{self.name} answered a redirect ({exc.code}); not followed with the key", exc.code)
            else:
                message = _message(parsed)
                failure = RestError(
                    f"{self.name} answered {exc.code}: {message}" if message else f"{self.name} answered {exc.code}",
                    exc.code,
                    _retry_after(exc.headers, parsed) if exc.code == 429 else None,
                    parsed,
                )
        except (urllib.error.URLError, OSError, ValueError) as exc:
            failure = RestError(f"could not reach {self.name} ({type(getattr(exc, 'reason', exc)).__name__})")
        if failure is not None:
            raise failure
        if not text:
            return status, {}, received
        parsed = _parse(text)
        # JSON's own null is an answer (Hacker News says "no such item" so).
        if parsed is None and text.strip() != b"null":
            raise RestError(f"{self.name} sent something unreadable")
        return status, parsed, received


def quote(part: str) -> str:
    """One path segment, so nothing a caller passes can add a segment."""
    return urllib.parse.quote(str(part), safe="")

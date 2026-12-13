"""hands/slopcash's sign-in: the identity flow (start, poll no faster than
asked, complete once), joining slop.cash for the session cookie, the session's
headers on every call, the timeout and the 410, and none of the flow's secrets
in anything printed or raised."""

from __future__ import annotations

import contextlib
import io
import time
from unittest import mock

from .support import ASSERTION, AUTHORIZATION_URL, FLOW_ID, POLL_CAPABILITY, SESSION_TOKEN, Scratch
from teeny_hands import hand
from teeny_hands.slopcash import signin


class SignInTest(Scratch):
    def sign_in(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            session = signin.sign_in()
        return session, err.getvalue()

    def failed(self) -> str:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(hand.HandError) as caught:
            signin.sign_in()
        text = str(caught.exception)
        self.assert_no_secret(text, err.getvalue(), repr(caught.exception))
        return text

    def test_start_poll_complete_then_join_for_the_cookie(self):
        self.signin(pending=2)
        session, err = self.sign_in()
        self.assertEqual(session.login, "teenydroid")
        self.assertEqual(self.idp.requests("POST", "/v1/oauth/start")[0].json(), {"audience": "slop-points-web"})
        polls = self.idp.requests("POST", "/v1/oauth/poll")
        self.assertEqual(len(polls), 3)
        self.assertEqual(polls[0].json(), {"flowId": FLOW_ID, "pollCapability": POLL_CAPABILITY, "audience": "slop-points-web"})
        join = self.slop.requests("POST", "/api/v1/points/join")[0]
        self.assertEqual(join.json(), {"assertion": ASSERTION, "public": True})
        self.assertEqual(join.headers["origin"], self.slop.base)
        self.assertEqual(join.headers["content-type"], "application/json")
        self.assertNotIn("cookie", join.headers)

    def test_the_operator_sees_only_the_authorization_url(self):
        self.signin()
        session, err = self.sign_in()
        self.assertIn(AUTHORIZATION_URL, err)
        self.assert_no_secret(err, repr(session), str(session))

    def test_every_session_call_carries_the_cookie_and_the_origin(self):
        self.signin()
        self.slop.route("POST", "/api/v1/project-setup/x/check", {"setup": {}})
        session, _ = self.sign_in()
        session.call("POST", "/api/v1/project-setup/x/check", {})
        sent = self.slop.requests("POST", "/api/v1/project-setup/x/check")[0]
        self.assertEqual(sent.headers["cookie"], f"__Host-slop_points={SESSION_TOKEN}")
        self.assertEqual(sent.headers["origin"], self.slop.base)
        self.assertEqual(sent.headers["content-type"], "application/json")
        self.assertEqual(sent.authorization, "")

    def test_a_session_call_error_echoing_the_cookie_names_no_token(self):
        # The transport promises no header or key in an error; the session
        # cookie is a header, and a service echoing it in its error body
        # (message, or the stored body a caller reads the message from)
        # must not put the token in anything raised.
        self.signin()
        session, _ = self.sign_in()
        self.slop.route("POST", "/api/v1/project-setup/x/check",
                        {"error": "unauthorized", "message": f"bad cookie __Host-slop_points={SESSION_TOKEN}"},
                        status=422)  # fmt: skip
        with self.assertRaises(hand.HandError) as caught:
            session.call("POST", "/api/v1/project-setup/x/check", {})
        self.assert_no_secret(str(caught.exception), str(caught.exception.body))

    def test_an_error_echoing_a_credential_header_or_query_names_no_secret(self):
        # The echo need not be the credential that was sent, in the scheme
        # or casing that was sent: a header-shaped line and a key in a URL
        # query string go by shape, whatever value follows.
        self.signin()
        session, _ = self.sign_in()
        self.slop.route("POST", "/api/v1/project-setup/x/check",
                        {"error": "unauthorized",
                         "message": "bad authorization: Basic dXNlcjpzZWNyZXQ=",
                         "detail": "see https://example.invalid/cb?api_key=querysecret123&ok=1",
                         "headers": {"x-api-key": "headerechosecret"}},
                        status=422)  # fmt: skip
        with self.assertRaises(hand.HandError) as caught:
            session.call("POST", "/api/v1/project-setup/x/check", {})
        for leaked in ("dXNlcjpzZWNyZXQ=", "querysecret123", "headerechosecret"):
            self.assertNotIn(leaked, str(caught.exception))
            self.assertNotIn(leaked, str(caught.exception.body))
        self.assertIn("ok=1", str(caught.exception.body))

    def test_scrub_caps_depth_and_redacts_set_cookie(self):
        # A body nested deeper than _scrub recurses must not raise
        # RecursionError out of request(): past the cap the subtree is
        # cut to a placeholder. A set-cookie key is a credential header
        # like cookie, so its value goes even if it was never sent.
        from teeny_hands import rest

        nested: dict = {}
        cursor = nested
        for _ in range(500):
            cursor["a"] = {}
            cursor = cursor["a"]
        scrubbed = rest._scrub(nested, ())
        depth = 0
        while isinstance(scrubbed, dict):
            depth += 1
            scrubbed = scrubbed["a"]
        self.assertEqual(scrubbed, "[nested]")
        self.assertLessEqual(depth, rest._SCRUB_DEPTH + 1)
        self.assertEqual(
            rest._scrub({"set-cookie": "session=abc"}, ()),
            {"set-cookie": "[the key]"},
        )

    def test_scrub_keeps_the_tail_after_a_credential_word(self):
        # Only the credential value token goes, up to the first
        # semicolon, comma, quote or whitespace (an authorization scheme
        # word goes with its token): the rest of the line is the
        # message and stays. A credential word in a plain message is
        # not a header echo, so the message stays whole.
        from teeny_hands import rest

        self.assertEqual(
            rest._scrub("Missing cookie: sign in again", ()),
            "Missing cookie: sign in again",
        )
        self.assertEqual(
            rest._scrub("set-cookie: session=abc123secret; Path=/, retry later", ()),
            "set-cookie: [the key]; Path=/, retry later",
        )
        self.assertEqual(
            rest._scrub("bad authorization: Basic dXNlcjpzZWNyZXQ=, try again", ()),
            "bad authorization: [the key], try again",
        )

    def test_scrub_keeps_fields_after_a_credential_in_one_line_json(self):
        # A one-line JSON body keeps every field after the credential:
        # the quoted value goes whole to its closing quote (a semicolon
        # inside the quotes is part of the value), and the fields after
        # it stay.
        from teeny_hands import rest

        body = ('{"error": "unauthorized", "cookie": "session=abc123secret", '
                '"detail": "try again", "code": 401}')
        scrubbed = rest._scrub(body, ())
        self.assertNotIn("abc123secret", scrubbed)
        self.assertEqual(
            scrubbed,
            '{"error": "unauthorized", "cookie": "[the key]", '
            '"detail": "try again", "code": 401}',
        )
        self.assertEqual(
            rest._scrub('{"cookie": "a=1; b=2secret", "detail": "try again"}', ()),
            '{"cookie": "[the key]", "detail": "try again"}',
        )

    def test_scrub_quoted_value_with_an_escaped_quote(self):
        # Serialized JSON inside a message: an escaped quote in the
        # credential value is part of the value, not its closing quote.
        # Stopping there would leave the rest of the token in the text;
        # the fields after the real closing quote stay.
        from teeny_hands import rest

        scrubbed = rest._scrub(
            '{"set-cookie": "a\\"serverSECRET", "detail": "retry"}', ())
        self.assertNotIn("serverSECRET", scrubbed)
        self.assertEqual(
            scrubbed,
            '{"set-cookie": "[the key]", "detail": "retry"}',
        )
        self.assertEqual(
            rest._scrub('{"cookie": "a\\\\bSECRET", "detail": "x"}', ()),
            '{"cookie": "[the key]", "detail": "x"}',
        )

    def test_scrub_redacts_every_cookie_pair_but_keeps_set_cookie_attributes(self):
        # Every pair in a Cookie echo is a credential, so the whole
        # pair sequence goes; a Set-Cookie echo's attributes after its
        # first pair are not secrets and stay.
        from teeny_hands import rest

        self.assertEqual(
            rest._scrub("cookie: a=firstSECRET; b=secondSECRET, retry later", ()),
            "cookie: [the key], retry later",
        )
        self.assertEqual(
            rest._scrub("set-cookie: session=abc123secret; Path=/; HttpOnly, retry later", ()),
            "set-cookie: [the key]; Path=/; HttpOnly, retry later",
        )

    def test_scrub_recognizes_any_authorization_scheme(self):
        # The scheme and the credential after it go together, whatever
        # scheme the service names: `Token` like `Bearer`, and a
        # `Digest` value's parameters with it. The tail after the
        # credential stays.
        from teeny_hands import rest

        self.assertEqual(
            rest._scrub("bad authorization: Token serverSECRET, try again", ()),
            "bad authorization: [the key], try again",
        )
        self.assertEqual(
            rest._scrub('authorization: Digest username="u", response="respSECRET", try again', ()),
            "authorization: [the key], try again",
        )

    def test_scrub_redacts_an_unterminated_quoted_credential(self):
        # A body cut off mid-value has no closing quote to stop at:
        # everything after the opening quote on its line may be
        # credential, so it goes; the next line is not part of it.
        from teeny_hands import rest

        self.assertEqual(
            rest._scrub('{"cookie": "session=abc123secret', ()),
            '{"cookie": "[the key]',
        )
        self.assertEqual(
            rest._scrub("authorization: 'Token abc123secret", ()),
            "authorization: '[the key]",
        )
        self.assertEqual(
            rest._scrub('{\"cookie\": \"abc123secret\n\"detail\": \"retry\"}', ()),
            '{\"cookie\": \"[the key]\n\"detail\": \"retry\"}',
        )

    def test_scrub_redacts_unterminated_value_ending_in_backslash(self):
        # A lone trailing backslash before the newline or end of string
        # is part of the cut-off value, not an escape with nothing after
        # it: the unterminated branch must still take the value whole.
        from teeny_hands import rest

        for echoed, expected in (
            ('x-api-key: "abc123secret\\', 'x-api-key: "[the key]'),
            ('x-api-key: "abc123secret\\\n"detail": "retry"',
             'x-api-key: "[the key]\n"detail": "retry"'),
            ("x-api-key: 'abc123secret\\", "x-api-key: '[the key]"),
            ('authorization: "Token abc123secret\\',
             'authorization: "[the key]'),
            ('cookie: "session=abc123secret\\', 'cookie: "[the key]'),
        ):
            self.assertEqual(rest._scrub(echoed, ()), expected)

    def test_scrub_redacts_unsent_credential_starting_with_bracket_the(self):
        # Only the exact "[the key]" marker (or its in-flight stand-in)
        # is already redacted; a credential that merely starts with the
        # letters "[the", like "[theft]...", is still a credential.
        from teeny_hands import rest

        self.assertEqual(
            rest._scrub("x-api-key: [theft]serverSECRET", ()),
            "x-api-key: [the key]",
        )
        self.assertEqual(
            rest._scrub("x-api-key: [the key]", ()),
            "x-api-key: [the key]",
        )

    def test_scrub_known_token_leaks_no_suffix(self):
        # A known token goes whole before any shape rule can rewrite part
        # of it: a query rule matching inside the token would break the
        # literal match and strand the tail, and a header token beginning
        # with the secret would strand what follows it.
        from teeny_hands import rest

        token = "prefix?token=abc123&tailSECRET"
        scrubbed = rest._scrub(f"echo {token} end", (token,))
        self.assertNotIn("tailSECRET", scrubbed)
        self.assertNotIn("abc123", scrubbed)
        self.assertEqual(scrubbed, "echo [the key] end")
        self.assertEqual(
            rest._scrub("authorization: abcdefghIJK", ("abcdefgh",)),
            "authorization: [the key]",
        )
        self.assertEqual(
            rest._scrub("authorization: XYZabcdefghIJK", ("abcdefgh",)),
            "authorization: [the key]",
        )

    def test_parse_and_scrub_survive_a_deeply_nested_body(self):
        # A 600-deep body parses but must not recurse _scrub into a
        # RecursionError; a body past json's own limit is unreadable
        # (None), not an exception escaping request().
        from teeny_hands import rest

        for levels in (600, 5000):
            body = ('{"a":' * levels + "1" + "}" * levels).encode()
            scrubbed = rest._scrub(rest._parse(body), ())
            if scrubbed is None:
                continue
            depth = 0
            while isinstance(scrubbed, dict):
                depth += 1
                scrubbed = scrubbed["a"]
            self.assertEqual(scrubbed, "[nested]")
            self.assertLessEqual(depth, rest._SCRUB_DEPTH + 1)

    def test_polls_no_faster_than_asked(self):
        self.signin(pending=2, poll_after=0.25)
        waits = []
        with mock.patch.object(signin, "_sleep", waits.append):
            self.sign_in()
        self.assertEqual(waits, [0.25, 0.25, 0.25])

    def test_gives_up_after_the_timeout(self):
        self.configure(SLOPCASH_SIGNIN_TIMEOUT_SECONDS="1")
        self.signin(pending=10**6, poll_after=0.2)
        began = time.monotonic()
        text = self.failed()
        self.assertIn("timed out", text)
        self.assertLess(time.monotonic() - began, 5)
        self.assertEqual(self.slop.requests("POST", "/api/v1/points/join"), [])

    def test_an_expired_or_used_flow_is_an_error(self):
        self.signin()
        self.idp.route("POST", "/v1/oauth/poll", {"error": "gone"}, status=410)
        self.assertIn("expired", self.failed())
        self.assertEqual(self.slop.requests("POST", "/api/v1/points/join"), [])

    def test_join_refusals_are_errors(self):
        self.signin()
        self.slop.route("POST", "/api/v1/points/join", {"error": "identity_expired"}, status=401)
        self.assertIn("identity_expired", self.failed())
        self.signin()
        self.slop.route("POST", "/api/v1/points/join", {"error": "account_closed"}, status=409)
        self.assertIn("account_closed", self.failed())

    def test_no_session_cookie_is_an_error(self):
        self.signin(cookie="")
        self.assertIn("session", self.failed())

    def test_an_authorization_url_that_is_not_https_is_never_shown(self):
        self.signin()
        self.idp.route("POST", "/v1/oauth/start", {"flowId": FLOW_ID, "pollCapability": POLL_CAPABILITY,
                       "authorizationUrl": "javascript:alert(1)", "pollAfterSeconds": 0}, status=201)  # fmt: skip
        self.failed()
        self.assertEqual(self.idp.requests("POST", "/v1/oauth/poll"), [])

    def test_base_and_authorization_urls_reject_non_http_empty_host_userinfo_and_del(self):
        from teeny_hands import hand
        from teeny_hands.slopcash import client, signin

        for bad in ("ftp://localhost:8080", "file://localhost/etc/passwd", "https://", "https://user:pass@slop.cash"):
            self.configure(SLOPCASH_API_BASE=bad)
            with self.assertRaises(hand.HandError, msg=bad):
                client.api_base()
        for bad in ("https://", "https://slop.cash@evil.example/oauth", "https://identity.slop.cash/auth\x7f",
                    "https://identity.slop.cash/auth\u202e", "https://identity.slop.cash/auth\u200b"):
            with self.assertRaises(hand.HandError, msg=bad):
                signin._shown(bad)

    def test_nothing_secret_is_written_to_disk(self):
        self.signin()
        self.sign_in()
        self.assertEqual(self.leaked(), [])

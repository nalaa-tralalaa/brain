"""hands/chan's command line: the contract's JSON line and exit code."""

from __future__ import annotations

import io
import json
from contextlib import redirect_stderr, redirect_stdout

from .support import Scratch, op
from teeny_hands import hand
from teeny_hands.chan import cli, client


class CliTest(Scratch):
    def run_cli(self, *argv: str) -> tuple[int, dict]:
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(argv))
        self._last_err = err.getvalue()
        return code, json.loads(out.getvalue().strip().splitlines()[-1])

    def test_sparks_answers_ok_with_its_premises(self):
        self.catalog("x", op(1), op(2, com="pigeons file reports to a bureau under the park"))
        code, got = self.run_cli("sparks", "--boards", "x", "--max", "2", "--seed", "7")
        self.assertEqual(code, 0)
        self.assertTrue(got["ok"])
        self.assertEqual(len(got["sparks"]), 2)

    def test_a_refused_board_is_an_error_line(self):
        code, got = self.run_cli("catalog", "pol")
        self.assertEqual(code, 1)
        self.assertFalse(got["ok"])
        self.assertIn("not a board Teeny reads", got["error"])

    def test_boards_lists_the_fence(self):
        code, got = self.run_cli("boards")
        self.assertEqual(code, 0)
        self.assertNotIn("pol", [b["board"] for b in got["boards"]])
        self.assertIn({"board": "x", "about": "paranormal, conspiracies, the unexplained", "default": True},
                      got["boards"])

    def test_api_base_refuses_non_http_local_schemes_missing_hosts_and_malformed_urls(self):
        for bad in (
            "file://localhost/etc/passwd",
            "ftp://127.0.0.1/catalog.json",
            "javascript://localhost",
            "https:///catalog.json",
            "http://[::1",
            "http://127.0.0.1:notaport",
            "http://a.4cdn.org",
        ):
            self.configure(CHAN_API_BASE=bad)
            with self.subTest(bad=bad), self.assertRaises(hand.HandError):
                client._base()

        self.configure(CHAN_API_BASE="https://a.4cdn.org")
        self.assertEqual(client._base(), "https://a.4cdn.org")

    def test_thread_no_and_bounded_flags_require_ascii_digits(self):
        for bad in ("1_000", "+123", "١٢٣", "１２３", "²", "9" * 5000, 1.5):
            with self.subTest(thread_no=bad), self.assertRaises(hand.HandError):
                client.thread_no(bad)
        self.assertEqual(client.thread_no("123"), 123)
        self.assertEqual(client.thread_no(123), 123)

        for bad in ("1_0", "+5", "١٠", "１０", "²", "9" * 5000, "abc"):
            with self.subTest(max_arg=bad):
                code, got = self.run_cli("catalog", "x", "--max", bad)
                self.assertEqual(code, 1)
                self.assertFalse(got["ok"])
                self.assertEqual(got["error"], "bad arguments to hands/chan")
                self.assertIn("--max is 1..50", self._last_err)

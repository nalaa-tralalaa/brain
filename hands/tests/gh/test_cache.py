"""I keep the gh cache a miss, never a failed read, however deep or odd the value."""

from __future__ import annotations

import contextlib
import io
import sqlite3
from unittest.mock import patch

from .support import T0, Scratch

from teeny_hands.gh import cache


def _deep() -> list:
    value: list = []
    for _ in range(10_000):
        value = [value]
    return value


class CacheTest(Scratch):
    def setUp(self) -> None:
        super().setUp()
        patcher = patch.object(cache, "open_db", side_effect=self._open)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _open(self, schema: str) -> sqlite3.Connection:
        conn = sqlite3.connect(self.root / "gh-cache.db")
        conn.isolation_level = None
        conn.executescript(schema)
        return conn

    def test_a_normal_value_round_trips(self) -> None:
        cache._write("normal", "repo", {"ok": True})
        self.assertEqual(cache._read("normal"), {"ok": True})

    def test_i_warn_instead_of_raising_on_a_too_deep_write(self) -> None:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            cache._write("deep", "repo", _deep())
        self.assertIn("could not cache (RecursionError)", stderr.getvalue())

    def test_i_warn_instead_of_raising_on_an_unserialisable_write(self) -> None:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            cache._write("object", "repo", object())
        self.assertIn("could not cache (TypeError)", stderr.getvalue())

    def test_a_too_deep_stored_row_reads_as_a_miss(self) -> None:
        conn = self._open(cache._SCHEMA)
        try:
            conn.execute(
                "INSERT INTO gh_cache (key, kind, value, expires_at) "
                "VALUES (?, ?, ?, ?)",
                ("deep", "repo", "[" * 10_000 + "]" * 10_000, T0 + 3600),
            )
        finally:
            conn.close()
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertIs(cache._read("deep"), cache._MISS)
        self.assertIn("cache unreadable (RecursionError)", stderr.getvalue())

    def test_cached_returns_a_too_deep_fetched_value(self) -> None:
        value = _deep()
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            result = cache.cached("repo", ("deep-fetch",), lambda: value)
        self.assertTrue(result is value)
        self.assertIn("could not cache (RecursionError)", stderr.getvalue())

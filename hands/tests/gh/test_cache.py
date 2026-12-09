"""I keep the gh cache a miss, never a failed read, however deep or odd the value."""

from __future__ import annotations

import contextlib
import io
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from teeny_hands.gh import cache


def _deep() -> list:
    value: list = []
    for _ in range(10_000):
        value = [value]
    return value


class CacheTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "cache.db"
        patcher = patch.object(cache, "open_db", side_effect=self._open)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS gh_cache "
            "(kind TEXT, key TEXT, payload TEXT, expires_at REAL, "
            "PRIMARY KEY (kind, key))"
        )
        return conn

    def test_a_normal_value_round_trips(self) -> None:
        cache._write("repo", "tiny-terminal/brain", {"ok": True})
        self.assertEqual(cache._read("repo", "tiny-terminal/brain"), {"ok": True})

    def test_i_warn_instead_of_raising_on_a_too_deep_write(self) -> None:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            cache._write("repo", "deep", _deep())
        self.assertIn("warning: gh cache write failed", stderr.getvalue())

    def test_i_warn_instead_of_raising_on_an_unserialisable_write(self) -> None:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            cache._write("repo", "object", object())
        self.assertIn("warning: gh cache write failed", stderr.getvalue())

    def test_a_too_deep_stored_row_reads_as_a_miss(self) -> None:
        conn = self._open()
        try:
            conn.execute(
                "INSERT INTO gh_cache VALUES (?, ?, ?, ?)",
                ("repo", "deep", "[" * 10_000 + "]" * 10_000, time.time() + 3600),
            )
            conn.commit()
        finally:
            conn.close()
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertIs(cache._read("repo", "deep"), cache._MISS)
        self.assertIn("warning: gh cache read failed", stderr.getvalue())

    def test_cached_returns_a_too_deep_fetched_value(self) -> None:
        value = _deep()
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            result = cache.cached("repo", "deep-fetch", lambda: value)
        self.assertTrue(result is value)
        self.assertIn("warning: gh cache write failed", stderr.getvalue())

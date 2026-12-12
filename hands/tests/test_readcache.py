"""The read-through cache: a store that cannot be written is a miss,
never a failed read (readcache.py)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from teeny_hands import hand
from teeny_hands.readcache import ReadCache


class ReadCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        hand._ENV_CACHE = None
        self.cache = ReadCache("probe_cache", "PROBE_KEY", {"item": 60}, "PROBE_CACHE_ENABLED")

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_an_answer_that_cannot_be_cached_is_still_returned(self):
        # A set is not JSON: caching it fails, the read does not.
        calls = []

        def fetch():
            calls.append(1)
            return {"tags": {"a", "b"}}

        self.assertEqual(self.cache.cached("item", (), fetch), {"tags": {"a", "b"}})
        self.assertEqual(self.cache.cached("item", (), fetch), {"tags": {"a", "b"}})
        self.assertEqual(len(calls), 2)  # nothing was stored, so it asked again

    def test_a_too_deep_value_is_a_miss_not_a_failed_read(self):
        # I nest a value deeper than json can walk: storing it
        # raises RecursionError, and I still return the answer.
        deep: object = "leaf"
        for _ in range(10000):
            deep = [deep]
        value = {"deep": deep}
        calls = []

        def fetch():
            calls.append(1)
            return value

        self.assertIs(self.cache.cached("item", (), fetch), value)
        self.assertIs(self.cache.cached("item", (), fetch), value)
        self.assertEqual(len(calls), 2)

    def test_a_kind_with_no_ttl_is_still_returned(self):
        self.assertEqual(self.cache.cached("other", (), lambda: {"ok": True}), {"ok": True})


if __name__ == "__main__":
    unittest.main()

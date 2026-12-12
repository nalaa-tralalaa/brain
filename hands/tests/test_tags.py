"""Lab tags: the format and experiment a write may carry (teeny_hands/tags.py)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from teeny_hands import hand, tags  # noqa: E402


class SplitTest(unittest.TestCase):
    def test_a_plain_experiment_id_passes(self):
        rest, tagged = tags.split({"text": "gm", "experiment": " 7 "})
        self.assertEqual(rest, {"text": "gm"})
        self.assertEqual(tagged, {"format": None, "experiment": 7})

    def test_an_experiment_id_too_big_for_the_ledger_is_refused_cleanly(self):
        # The ledger column is a SQLite INTEGER (COLUMNS in tags.py), so an
        # id past its range used to pass here and crash the insert with an
        # OverflowError; a very long digit string crashed int() itself with
        # a ValueError past Python's digit limit. Both are a bad id.
        for bad in (9223372036854775808, "9223372036854775808", "9" * 5000):
            with self.assertRaises(hand.HandError):
                tags.split({"experiment": bad})

    def test_zero_padding_and_the_ledger_maximum(self):
        # Padding is not size: thirty zeros before a 7 are still id 7,
        # in ASCII or in any other decimal digits int() accepts. Zero
        # itself is not a positive id, however it is padded or written.
        for text in ("0" * 30 + "7", "０" * 30 + "７", "0０7"):
            _, tagged = tags.split({"experiment": text})
            self.assertEqual(tagged["experiment"], 7, text)
        for bad in ("0", "000", "０", "０００"):
            with self.assertRaises(hand.HandError):
                tags.split({"experiment": bad})
        for biggest in (9223372036854775807, "9223372036854775807"):
            _, tagged = tags.split({"experiment": biggest})
            self.assertEqual(tagged["experiment"], 9223372036854775807)


if __name__ == "__main__":
    unittest.main()

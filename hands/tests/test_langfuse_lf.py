"""My Langfuse price fit (scripts/langfuse/lf.py prices): a model with no
tokens of one kind still gets its other prices fitted, not zeroes all round."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("langfuse_lf", REPO / "scripts" / "langfuse" / "lf.py")
lf = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lf)


def fit(rows):
    """cmd_prices' normal equations for (uncached, cached, output, cost) rows."""
    a = [[sum(r[i] * r[j] for r in rows) for j in range(3)] for i in range(3)]
    b = [sum(r[i] * r[3] for r in rows) for i in range(3)]
    return lf.solve(a, b)


class PricesTest(unittest.TestCase):
    def test_a_model_with_no_cached_tokens_still_gets_its_other_prices(self):
        # cost = 2 * uncached + 5 * output, cached always 0
        rows = [(100, 0, 10, 250), (200, 0, 30, 550), (50, 0, 40, 300), (300, 0, 20, 700)]
        for got, want in zip(fit(rows), [2.0, 0.0, 5.0]):
            self.assertAlmostEqual(got, want)

    def test_a_model_with_no_uncached_tokens_still_gets_its_other_prices(self):
        # cost = 3 * cached + 5 * output, uncached always 0
        rows = [(0, 100, 10, 350), (0, 200, 30, 750), (0, 50, 40, 350)]
        for got, want in zip(fit(rows), [0.0, 3.0, 5.0]):
            self.assertAlmostEqual(got, want)

    def test_no_tokens_at_all_is_zero_prices(self):
        self.assertEqual(lf.solve([[0.0] * 3 for _ in range(3)], [0.0, 0.0, 0.0]), [0.0, 0.0, 0.0])


if __name__ == "__main__":
    unittest.main()

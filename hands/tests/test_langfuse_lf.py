"""Tests for scripts/langfuse/lf.py: SQL builder safety and CLI numeric validation."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "langfuse" / "lf.py"

_spec = importlib.util.spec_from_file_location("langfuse_lf", SCRIPT)
lf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lf)


class LangfuseLfTest(unittest.TestCase):
    def test_agent_names_with_braces_do_not_crash_sql_formatting(self) -> None:
        # runs_cte(agent).format(w=...) previously fed user-controlled agent names
        # through str.format(), raising KeyError/IndexError on braces like {bar} or {0}.
        captured: list[str] = []

        def fake_run_sql(sql: str, fmt: str) -> str:
            captured.append(sql)
            return ""

        with mock.patch.object(lf, "run_sql", side_effect=fake_run_sql):
            for cmd in ("prompts", "runs", "tools"):
                for agent in ("bot{bar}", "bot{0}", "bot'quoted{1}"):
                    with self.subTest(cmd=cmd, agent=agent):
                        lf.main([cmd, "--agent", agent])
                        self.assertIn(lf.quote(agent), captured[-1])

    def test_non_finite_or_non_positive_hours_limit_width_are_rejected_cleanly(self) -> None:
        bad_invocations = [
            ["cost", "--hours", "nan"],
            ["cost", "--hours", "inf"],
            ["cost", "--hours", "-inf"],
            ["cost", "--hours", "0"],
            ["cost", "--hours", "-1"],
            ["cost", "--hours", "1e309"],
            ["runs", "--limit", "0"],
            ["runs", "--limit", "-5"],
            ["runs", "--limit", "٥"],
            ["runs", "--limit", "1_0"],
            ["runs", "--limit", "9" * 5000],
            ["prompts", "--width", "0"],
            ["prompts", "--width", "-10"],
            ["prompts", "--width", "٥"],
            ["runs", "--width", "0"],
        ]
        with mock.patch.object(lf, "run_sql", side_effect=AssertionError("run_sql must not be called")):
            for argv in bad_invocations:
                with self.subTest(argv=argv):
                    err = io.StringIO()
                    with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught:
                        lf.main(argv)
                    self.assertEqual(caught.exception.code, 2)
                    self.assertNotIn("Traceback", err.getvalue())

    def test_cmd_prices_skips_blank_lines_in_tsv_output(self) -> None:
        tsv = "\nmodel-a\t1000\t0\t500\t0.015\n\nmodel-a\t2000\t1000\t1000\t0.032\n   \n"
        out = io.StringIO()
        with mock.patch.object(lf, "run_sql", return_value=tsv), contextlib.redirect_stdout(out):
            lf.main(["prices"])
        lines = out.getvalue().strip().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[1].startswith("model-a\t2\t"))


if __name__ == "__main__":
    unittest.main()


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

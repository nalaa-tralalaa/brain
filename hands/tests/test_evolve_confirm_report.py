"""bin/evolve's TargetedEvaluator: a confirmation or compare whose report
cannot be read is a clean EvolveError, never a traceback.

`bin/eval confirm` may exit 0 while its report.json is missing (it wrote
nothing), torn by a partial write, or nested too deeply to parse; the same
holds for `bin/eval compare` in _measure. Both readers used to let the raw
FileNotFoundError / ValueError / RecursionError escape and kill the
generation. Now they fail the same way every other eval failure does: an
EvolveError the generation defers on, so the candidate is retried, not the
run crashed."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import evolve  # noqa: E402


def _ok(*args, **kwargs):
    return subprocess.CompletedProcess(args=list(args), returncode=0, stdout="", stderr="")


class ConfirmReportUnreadable(unittest.TestCase):
    """_confirm: the confirmation's report cannot be read."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._old = {k: os.environ.get(k) for k in ("TEENY_ROOT", "TEENY_STATE", "TEENY_SECRETS")}
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_STATE"] = str(self.root / "state")
        os.environ["TEENY_SECRETS"] = str(self.root / "secrets")
        self.ev = object.__new__(evolve.TargetedEvaluator)
        self.ev.cfg = evolve.Config({"EVOLVE_EVAL_PAIRS": 24, "EVOLVE_EVAL_SAMPLES": 2,
                                     "EVOLVE_JUDGE_MODEL": "", "EVOLVE_CONFIRM_SAMPLES": 6})
        self.ev.src = object()
        self.ev.base_tree = self.root / "base-tree"
        self.ev.gdir = self.root / "g"
        self.compare = self.root / "compare"
        self.compare.mkdir(parents=True)
        self.cand = {"cand": 1, "base": "deadbeef", "worktree": "aa/stamp/cand-1"}

    def tearDown(self):
        for key, value in self._old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _confirm(self):
        folder = self.root / "confirm"
        with unittest.mock.patch.object(evolve, "_eval", side_effect=_ok), \
                unittest.mock.patch.object(evolve, "model_key", return_value="test-key"), \
                unittest.mock.patch.object(evolve, "judge_root", return_value=self.root / "judge-root"), \
                unittest.mock.patch.object(evolve, "say"):
            return self.ev._confirm(self.cand, ["reply-fud"], 2, folder,
                                    "the hard-check regression", self.compare, {}, {}, 1)

    def _write_report(self, text):
        (self.compare / "report.json").write_text(text, encoding="utf-8")

    def test_a_missing_report_is_a_clean_evolve_error(self):
        with self.assertRaises(evolve.EvolveError):
            self._confirm()

    def test_a_torn_report_is_a_clean_evolve_error(self):
        self._write_report("{not json")
        with self.assertRaises(evolve.EvolveError):
            self._confirm()

    def test_a_report_nested_too_deeply_is_a_clean_evolve_error(self):
        self._write_report("[" * 10000 + "]" * 10000)
        with self.assertRaises(evolve.EvolveError):
            self._confirm()

    def test_a_report_that_is_not_an_object_is_a_clean_evolve_error(self):
        self._write_report("[1, 2]")
        with self.assertRaises(evolve.EvolveError):
            self._confirm()

    def test_a_readable_report_still_confirms(self):
        self._write_report(json.dumps({"verdict": "pass"}))
        self.assertEqual(self._confirm(), {"verdict": "pass"})


class MeasureReportUnreadable(unittest.TestCase):
    """_measure: the compare's report cannot be read.

    (No deeply-nested case here: a report nested too deeply is first met
    by _pending, whose RecursionError guard is PR #1138's, still open.
    Once that lands, _pending returns None and the read below is the one
    that must fail cleanly; the torn case already proves that read.)"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._old = {k: os.environ.get(k) for k in ("TEENY_ROOT", "TEENY_STATE", "TEENY_SECRETS")}
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_STATE"] = str(self.root / "state")
        os.environ["TEENY_SECRETS"] = str(self.root / "secrets")
        self.ev = object.__new__(evolve.TargetedEvaluator)
        self.ev.cfg = evolve.Config({"EVOLVE_EVAL_PAIRS": 24, "EVOLVE_EVAL_SAMPLES": 2,
                                     "EVOLVE_JUDGE_MODEL": "", "EVOLVE_CONFIRM_SAMPLES": 6})
        self.ev.src = object()
        self.ev.base_tree = self.root / "base-tree"
        self.ev.gdir = self.root / "g"
        self.compare = self.root / "compare"
        self.compare.mkdir(parents=True)
        self.run = self.root / "run"
        self.run.mkdir(parents=True)
        # A run that already holds every sample, so _measure goes straight
        # to the compare: samples = eval_samples(24, 2, 1) = 8.
        (self.run / evolve.RUN_MARK).write_text(
            json.dumps({"tasks": ["reply-fud"], "samples": 8, "key": "test-key"}), encoding="utf-8")
        self.cand = {"cand": 1, "base": "deadbeef", "worktree": "aa/stamp/cand-1"}

    def tearDown(self):
        for key, value in self._old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _measure(self):
        baseline = types.SimpleNamespace(folder=self.root / "baseline")
        with unittest.mock.patch.object(evolve, "_eval", side_effect=_ok), \
                unittest.mock.patch.object(evolve, "model_key", return_value="test-key"), \
                unittest.mock.patch.object(evolve, "judge_root", return_value=self.root / "judge-root"), \
                unittest.mock.patch.object(evolve, "say"):
            return self.ev._measure(self.cand, ["reply-fud"], self.run, self.compare,
                                    baseline, {}, {}, 1)

    def test_a_torn_compare_report_is_a_clean_evolve_error(self):
        (self.compare / "report.json").write_text("{not json", encoding="utf-8")
        with self.assertRaises(evolve.EvolveError):
            self._measure()

    def test_a_torn_compare_report_keeps_the_compare_output(self):
        # bin/eval compare can exit 0 after printing a traceback and writing
        # half a report: the message keeps the output, or the cause is lost.
        (self.compare / "report.json").write_text("{not json", encoding="utf-8")
        failing = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="Traceback: boom")
        baseline = types.SimpleNamespace(folder=self.root / "baseline")
        with unittest.mock.patch.object(evolve, "_eval", return_value=failing), \
                unittest.mock.patch.object(evolve, "model_key", return_value="test-key"), \
                unittest.mock.patch.object(evolve, "judge_root", return_value=self.root / "judge-root"), \
                unittest.mock.patch.object(evolve, "say"):
            with self.assertRaisesRegex(evolve.EvolveError, "Traceback: boom"):
                self.ev._measure(self.cand, ["reply-fud"], self.run, self.compare,
                                 baseline, {}, {}, 1)

    def test_a_compare_report_that_is_not_an_object_is_a_clean_evolve_error(self):
        (self.compare / "report.json").write_text("[1, 2]", encoding="utf-8")
        with self.assertRaises(evolve.EvolveError):
            self._measure()

    def test_a_readable_compare_report_still_measures(self):
        (self.compare / "report.json").write_text(json.dumps({"verdict": "pass"}), encoding="utf-8")
        self.assertEqual(self._measure(), {"verdict": "pass"})


if __name__ == "__main__":
    unittest.main()

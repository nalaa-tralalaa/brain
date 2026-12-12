"""term_spine (bin/lib/live_checkout.py): the pid in state/spine.pid is the
one process a deploy restarts, never a process group or every process."""

from __future__ import annotations

import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import live_checkout  # noqa: E402


class TermSpineTest(unittest.TestCase):
    def term(self, contents: str):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            (state / "spine.pid").write_text(contents, encoding="utf-8")
            with mock.patch.object(live_checkout.os, "kill") as kill:
                return live_checkout.term_spine(state), kill

    def test_a_pid_that_names_a_group_or_everyone_is_refused(self):
        for contents in ("0\n", "1\n", "-1\n", "-42\n"):
            with self.subTest(contents=contents):
                error, kill = self.term(contents)
                self.assertIsNotNone(error)
                kill.assert_not_called()

    def test_a_pid_too_big_to_be_a_pid_is_a_clean_error(self):
        error, kill = self.term("999999999999999999999999\n")
        self.assertIsNotNone(error)
        kill.assert_not_called()

    def test_a_real_pid_still_gets_term(self):
        for contents, pid in (("4242\n", 4242),):
            with self.subTest(contents=contents):
                error, kill = self.term(contents)
                self.assertIsNone(error)
                kill.assert_called_once_with(pid, signal.SIGTERM)


if __name__ == "__main__":
    unittest.main()

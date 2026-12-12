"""teeny_hands.xpost: a post through hands/x, whose answer is one JSON
object. An answer that is JSON but not an object (a list, a string, a
number) is a HandError here, not an AttributeError in the caller, which
reads `dry_run` and `id` off the answer."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))

from teeny_hands import hand, xpost  # noqa: E402


class XpostAnswer(unittest.TestCase):
    def post_answering(self, stdout, returncode=0):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "hands" / "x"
            exe.parent.mkdir(parents=True)
            exe.write_text("")
            done = subprocess.CompletedProcess([], returncode, stdout=stdout, stderr="")
            with mock.patch.dict(os.environ, {"TEENY_ROOT": tmp}), \
                    mock.patch.object(xpost.subprocess, "run", return_value=done):
                return xpost.post("gm", anchor="test")

    def test_a_non_object_answer_is_a_hand_error_not_a_crash(self):
        for stdout, returncode in (("[]\n", 0), ('"ok"\n', 2), ("42\n", 1)):
            with self.assertRaises(hand.HandError, msg=(stdout, returncode)):
                self.post_answering(stdout, returncode)

    def test_an_object_answer_is_returned_as_it_is(self):
        self.assertEqual(self.post_answering('{"dry_run": true}\n'), {"dry_run": True})


if __name__ == "__main__":
    unittest.main()

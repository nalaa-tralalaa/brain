"""bin/sandbox-runner: a uid or gid setting that is not a whole number is a
clean refusal to start, not a crash.

The runner is a script, not a module: importing it would run its top-level
startup (the argv check, the root check, then sandbox.serve), so this test
loads only its `setting` definition from the real file and calls that.
"""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
RUNNER = REPO / "bin" / "sandbox-runner"


def _load_setting():
    """The runner's `setting` function, read from the real file."""
    src = RUNNER.read_text(encoding="utf-8")
    start = src.index("def setting(")
    end = src.index("\n\n", start)
    namespace: dict = {"os": os, "sys": sys}
    exec(compile(src[start:end], str(RUNNER), "exec"), namespace)
    return namespace["setting"]


class SettingTest(unittest.TestCase):
    def setUp(self):
        self.setting = _load_setting()

    def test_a_superscript_digit_in_a_setting_is_a_clean_refusal_not_a_crash(self):
        # "²".isdigit() is True but int() refuses it, so a uid or gid written
        # with a superscript digit crashed the runner with a ValueError
        # instead of the clean "must be a uid or gid" refusal every other
        # bad value gets.
        for name in ("SANDBOX_UID", "SANDBOX_GID", "SANDBOX_TEST_UID"):
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: "²"}):
                with self.assertRaises(SystemExit) as caught:
                    self.setting(name)
                self.assertIn("must be a uid or gid", str(caught.exception))

    def test_plain_digits_still_parse_and_other_bad_values_still_refuse(self):
        with mock.patch.dict(os.environ, {"SANDBOX_UID": "1000", "SANDBOX_GID": "1000"}):
            self.assertEqual(self.setting("SANDBOX_UID"), 1000)
            self.assertEqual(self.setting("SANDBOX_GID"), 1000)
        with mock.patch.dict(os.environ, {"SANDBOX_TEST_UID": "65534"}):
            self.assertEqual(self.setting("SANDBOX_TEST_UID", "65534"), 65534)
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(SystemExit):
                self.setting("SANDBOX_UID")
        for bad in ("nope", "1.5", "", "-1"):
            with self.subTest(bad=bad), mock.patch.dict(os.environ, {"SANDBOX_UID": bad}):
                with self.assertRaises(SystemExit):
                    self.setting("SANDBOX_UID")
        # PYTHONINTMAXSTRDIGITS=0 disables the integer-string conversion
        # limit, so int() would accept the 5000-digit value below. Pin a
        # known limit for this case only, then restore the saved limit.
        previous_limit = sys.get_int_max_str_digits()
        try:
            sys.set_int_max_str_digits(4300)
            with mock.patch.dict(os.environ, {"SANDBOX_UID": "9" * 5000}):
                with self.assertRaises(SystemExit):
                    self.setting("SANDBOX_UID")
        finally:
            sys.set_int_max_str_digits(previous_limit)


if __name__ == "__main__":
    unittest.main()

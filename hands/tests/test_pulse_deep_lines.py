"""I skip a ledger line nested too deeply instead of crashing the pulse.

A line nested deeper than this interpreter can parse (json recurses per
level) is corrupt data to ignore, the same as a line that is not JSON: the
pulse still counts the good lines instead of crashing with a RecursionError
traceback. The deep line is built as text: json.dumps itself recurses and
would fail before the tool ever saw it.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import pulse  # noqa: E402

T0 = 1_795_996_800.0  # 2026-11-30T00:00:00Z
DEEP = "[" * 20000 + "]" * 20000


class PulseDeepLines(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        env = mock.patch.dict(os.environ, {"TEENY_ROOT": str(self.root), "TEENY_NOW": str(T0)})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.tmp.cleanup)

    def write(self, *parts, text):
        path = self.root.joinpath("state", *parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_a_tick_beat_line_nested_too_deeply_is_skipped_not_a_traceback(self):
        self.write("tick", "runs.jsonl", text=DEEP + "\n" + json.dumps(
            {"at": 1_795_910_400, "kind": "failed", "error": "boom"}) + "\n")
        got = pulse._tick_failures(T0 - 86400)
        self.assertEqual(got, {"failed": 1, "last_error": "boom",
                               "last_failures": [{"at": "2026-11-29T00:00:00Z"}]})

    def test_an_act_run_line_nested_too_deeply_is_skipped_not_a_traceback(self):
        self.write("act", "mybook", "runs.jsonl", text=DEEP + "\n" + json.dumps(
            {"at": 1_795_910_400, "ok": False, "error": "bad"}) + "\n")
        got = pulse._act_failures(T0 - 86400)
        self.assertEqual(got, {"mybook": {"failed": 1, "last_error": "bad",
                                          "last_failures": [{"at": "2026-11-29T00:00:00Z"}]}})

    def test_an_inbox_pass_line_nested_too_deeply_is_skipped_not_a_traceback(self):
        self.write("mind", "inbox-pass.jsonl", text=DEEP + "\n" + json.dumps(
            {"at": "2026-11-29T10:00:00.000Z", "agent": "mind", "block": True, "owed": True}) + "\n")
        got = pulse.inbox_passes(T0 - 86400)
        self.assertEqual(got, {"wakes_given_the_block": 1, "wakes_that_skipped_it": 1,
                               "last_skipped": ["2026-11-29T10:00:00.000Z"]})


if __name__ == "__main__":
    unittest.main()

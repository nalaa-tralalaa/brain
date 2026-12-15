"""hands/reddit's ledger when the desk settles a task: the permalink of what
Teeny wrote, failures freeing the caps, and a settle that fails never
breaking the desk."""

from __future__ import annotations

import json

from teeny_hands.reddit import actions, ledger
from teeny_hands.tasks import queue

from .support import COMMENT, DAY, T0, THREAD, Scratch


class SettleTest(Scratch):
    def setUp(self) -> None:
        super().setUp()
        self.ready()

    def test_an_ok_write_records_its_permalink_as_teenys_own(self):
        out = actions.comment({"thread": THREAD, "body": "a comment"})
        settled = self.finish(out["task_id"], reddit={"permalink": COMMENT})
        self.assertEqual(settled["reddit"], {"rows": 1, "status": "done", "seen": 0,
                                             "permalink": "https://old.reddit.com/r/AI_Agents/comments/abc123/_/def456/"})
        [row] = self.rows()
        self.assertEqual((row["status"], row["own"]), ("done", "t1_def456"))
        self.assertIsNotNone(row["settled_at"])

    def test_a_bad_permalink_is_left_out_not_raised(self):
        out = actions.comment({"thread": THREAD, "body": "a comment"})
        settled = self.finish(out["task_id"], reddit={"permalink": "https://example.com/x"})
        self.assertEqual(settled["reddit"]["permalink_refused"], "https://example.com/x")
        self.assertEqual(self.rows()[0]["status"], "done")

    def test_a_failed_task_marks_its_rows_failed(self):
        self.seen(THREAD)
        self.seen(COMMENT)
        out = actions.upvote({"targets": [THREAD, COMMENT]})
        self.finish(out["task_id"], "needs_human", "reddit said: you are doing that too much")
        self.assertEqual([r["status"] for r in self.rows()], ["failed", "failed"])
        # A failed vote may be tried again.
        actions.upvote({"targets": [THREAD]})

    def test_a_report_object_only_goes_with_a_reddit_task(self):
        from teeny_hands import hand

        tid = queue.add({"goal": "g", "start_url": "https://github.com/x", "done_when": "d"}, source="operator")["task_id"]
        queue.next_task()
        with self.assertRaises(hand.HandError):
            queue.done({"task_id": tid, "outcome": "ok", "notes": "n", "reddit": {"permalink": COMMENT}})

    def test_a_malformed_age_days_is_left_out_not_a_crash(self):
        # The same malformed-number family #951 fixed for karma: float() of
        # a huge int raises OverflowError, and float("inf") would be stored
        # as an age no rule can ever use. Both are left out instead.
        from teeny_hands.reddit import rules

        def row() -> dict:
            conn = rules.db()
            try:
                return dict(conn.execute("SELECT * FROM reddit_account WHERE handle = 'teenydroid'").fetchone())
            finally:
                conn.close()

        def age_days() -> float | None:
            return row()["age_days"]

        def checked_at() -> float:
            return row()["checked_at"]

        self.assertEqual(age_days(), 30)
        # Time moves on so a checked_at the settle rewrites is visible.
        self.at(T0 + 5 * DAY)
        for i, bad in enumerate((10**400, float("inf"), 1e300, -1, "thirty")):
            thread = f"https://www.reddit.com/r/AI_Agents/comments/abc12{i}/how_do_you_retry_tool_calls/"
            out = actions.comment({"thread": thread, "body": "a comment"})
            settled = self.finish(out["task_id"], reddit={"handle": "teenydroid", "age_days": bad})
            self.assertEqual(settled["reddit"]["status"], "done")
            self.assertEqual(self.rows()[-1]["status"], "done")
            # A report whose only account field is a malformed age is a
            # true no-op: the stored age stays, and checked_at stays too,
            # so the extrapolation in rules.account() is not reset.
            self.assertNotIn("account", settled["reddit"])
            self.assertEqual(age_days(), 30)
            self.assertEqual(checked_at(), T0)

    def test_a_malformed_age_for_a_new_handle_inserts_no_row(self):
        from teeny_hands.reddit import rules

        out = actions.comment({"thread": "https://www.reddit.com/r/AI_Agents/comments/abc129/how_do_you_retry_tool_calls/",
                               "body": "a comment"})
        settled = self.finish(out["task_id"], reddit={"handle": "brandnew", "age_days": 10**400})
        self.assertEqual(settled["reddit"]["status"], "done")
        self.assertNotIn("account", settled["reddit"])
        conn = rules.db()
        try:
            self.assertIsNone(conn.execute("SELECT * FROM reddit_account WHERE handle = 'brandnew'").fetchone())
        finally:
            conn.close()

    def test_a_karma_only_report_moves_checked_at_but_not_the_age_timestamp(self):
        # checked_at is when the row was last reported, so a karma-only
        # report moves it (the readers pick the newest row by it); the age
        # keeps its own timestamp, age_checked_at, so rules.account() still
        # extrapolates age_days from when the age was read.
        from teeny_hands.reddit import rules

        conn = rules.db()
        # A stored age older than the signup age, so the extrapolation is
        # the only thing that can tell the two apart.
        conn.execute("UPDATE reddit_account SET age_days = 40 WHERE handle = 'teenydroid'")
        conn.close()
        self.at(T0 + 5 * DAY)
        out = actions.comment({"thread": "https://www.reddit.com/r/AI_Agents/comments/abc129/how_do_you_retry_tool_calls/",
                               "body": "a comment"})
        settled = self.finish(out["task_id"], reddit={"handle": "teenydroid", "karma": {"post": 9, "comment": 130}})
        self.assertTrue(settled["reddit"]["account"])
        conn = rules.db()
        try:
            row = dict(conn.execute("SELECT * FROM reddit_account WHERE handle = 'teenydroid'").fetchone())
        finally:
            conn.close()
        self.assertEqual((row["karma_post"], row["karma_comment"]), (9, 130))
        self.assertEqual(row["age_days"], 40)
        self.assertEqual(row["checked_at"], T0 + 5 * DAY)
        self.assertEqual(row["age_checked_at"], T0)
        self.assertEqual(rules.account()["age_days"], 45.0)

    def test_a_karma_only_report_makes_its_case_variant_the_newest_row(self):
        # handle is a case-sensitive primary key, so teenydroid (age read at
        # T0) and Teenydroid (inserted a day later) can both exist. A
        # karma-only report for teenydroid two days on must make its row the
        # newest again, or both readers keep returning Teenydroid's stale
        # karma; the age still extrapolates from when it was read.
        from teeny_hands.reddit import rules
        from teeny_hands.stats import collect

        conn = rules.db()
        conn.execute("UPDATE reddit_account SET age_days = 40 WHERE handle = 'teenydroid'")
        conn.close()
        self.at(T0 + DAY)
        out = actions.comment({"thread": "https://www.reddit.com/r/AI_Agents/comments/abc128/how_do_you_retry_tool_calls/",
                               "body": "a comment"})
        self.finish(out["task_id"], reddit={"handle": "Teenydroid", "karma": {"post": 1, "comment": 2},
                                            "age_days": 31})
        self.at(T0 + 2 * DAY)
        out = actions.comment({"thread": "https://www.reddit.com/r/AI_Agents/comments/abc129/how_do_you_retry_tool_calls/",
                               "body": "a comment"})
        settled = self.finish(out["task_id"], reddit={"handle": "teenydroid", "karma": {"post": 9, "comment": 130}})
        self.assertTrue(settled["reddit"]["account"])
        found = rules.account()
        self.assertEqual(found["handle"], "teenydroid")
        self.assertEqual((found["karma_post"], found["karma_comment"]), (9, 130))
        self.assertEqual(found["age_days"], 42.0)
        self.assertEqual(collect.reddit_metrics(), {"karma": 139.0, "karma_post": 9.0, "karma_comment": 130.0})

    def test_an_empty_or_unusable_karma_without_an_age_is_a_no_op(self):
        # A karma object with nothing usable in it and no age must not
        # insert an all-NULL row for a new handle, nor touch an existing
        # row's checked_at.
        from teeny_hands.reddit import rules

        self.at(T0 + 5 * DAY)
        for i, karma in enumerate(({}, {"post": "lots"}, {"post": float("inf"), "comment": float("nan")})):
            thread = f"https://www.reddit.com/r/AI_Agents/comments/abc13{i}/how_do_you_retry_tool_calls/"
            out = actions.comment({"thread": thread, "body": "a comment"})
            settled = self.finish(out["task_id"], reddit={"handle": "brandnew", "karma": karma})
            self.assertEqual(settled["reddit"]["status"], "done")
            self.assertNotIn("account", settled["reddit"])
            out = actions.comment({"thread": thread.replace("abc13", "abc14"), "body": "a comment"})
            settled = self.finish(out["task_id"], reddit={"handle": "teenydroid", "karma": karma})
            self.assertNotIn("account", settled["reddit"])
        conn = rules.db()
        try:
            self.assertIsNone(conn.execute("SELECT * FROM reddit_account WHERE handle = 'brandnew'").fetchone())
            row = dict(conn.execute("SELECT * FROM reddit_account WHERE handle = 'teenydroid'").fetchone())
        finally:
            conn.close()
        self.assertEqual((row["karma_post"], row["karma_comment"]), (5, 120))
        self.assertEqual(row["checked_at"], T0)

    def test_a_non_finite_karma_field_is_left_out_not_a_crash(self):
        # _int() of inf/nan raises; a report mixing one with a usable field
        # keeps the usable field instead of breaking the settle.
        from teeny_hands.reddit import rules

        out = actions.comment({"thread": "https://www.reddit.com/r/AI_Agents/comments/abc129/how_do_you_retry_tool_calls/",
                               "body": "a comment"})
        settled = self.finish(out["task_id"], reddit={"handle": "teenydroid",
                                                      "karma": {"post": float("inf"), "comment": 131}})
        self.assertTrue(settled["reddit"]["account"])
        conn = rules.db()
        try:
            row = dict(conn.execute("SELECT * FROM reddit_account WHERE handle = 'teenydroid'").fetchone())
        finally:
            conn.close()
        self.assertEqual((row["karma_post"], row["karma_comment"]), (5, 131))

    def test_a_double_minus_karma_field_is_left_out_not_a_crash(self):
        # "--1" passes lstrip("-").isdigit() but int() rejects it; the gate
        # now converts karma before the missing-handle return, so this used
        # to abort the whole settle (rolling back items/rules) instead of
        # leaving the malformed field out.
        from teeny_hands.reddit import rules

        out = actions.comment({"thread": "https://www.reddit.com/r/AI_Agents/comments/abc128/how_do_you_retry_tool_calls/",
                               "body": "a comment"})
        settled = self.finish(out["task_id"], reddit={"karma": {"post": "--1"},
                                                      "items": [{"permalink": THREAD, "title": "t"}]})
        self.assertEqual(settled["reddit"]["status"], "done")
        self.assertEqual(settled["reddit"]["seen"], 1)
        self.assertNotIn("account", settled["reddit"])
        out = actions.comment({"thread": "https://www.reddit.com/r/AI_Agents/comments/abc127/how_do_you_retry_tool_calls/",
                               "body": "a comment"})
        settled = self.finish(out["task_id"], reddit={"handle": "teenydroid",
                                                      "karma": {"post": "--1", "comment": 131}})
        self.assertTrue(settled["reddit"]["account"])
        conn = rules.db()
        try:
            row = dict(conn.execute("SELECT * FROM reddit_account WHERE handle = 'teenydroid'").fetchone())
        finally:
            conn.close()
        self.assertEqual((row["karma_post"], row["karma_comment"]), (5, 131))

    def test_a_too_big_karma_field_is_left_out_not_a_crash(self):
        # tiny-terminal on #963: _int turned 10**400, 1e300 or a long
        # numeric string into a Python int sqlite cannot bind, so the
        # INSERT raised OverflowError inside the settle transaction and
        # rolled back the rows, the seen items and the usable karma.
        from teeny_hands.reddit import rules

        for i, bad in enumerate((10**400, 1e300, "9" * 25, -(2**63) - 1)):
            thread = f"https://www.reddit.com/r/AI_Agents/comments/abc15{i}/how_do_you_retry_tool_calls/"
            out = actions.comment({"thread": thread, "body": "a comment"})
            settled = self.finish(out["task_id"], reddit={"handle": "teenydroid",
                                                          "karma": {"post": bad, "comment": 131 + i}})
            self.assertEqual(settled["reddit"]["status"], "done")
            self.assertEqual(self.rows()[-1]["status"], "done")
            self.assertTrue(settled["reddit"]["account"])
            conn = rules.db()
            try:
                row = dict(conn.execute("SELECT * FROM reddit_account WHERE handle = 'teenydroid'").fetchone())
            finally:
                conn.close()
            self.assertEqual((row["karma_post"], row["karma_comment"]), (5, 131 + i),
                             "the too-big field is left out, the usable one lands")
        # The sqlite INTEGER bounds themselves still land.
        out = actions.comment({"thread": "https://www.reddit.com/r/AI_Agents/comments/abc159/how_do_you_retry_tool_calls/",
                               "body": "a comment"})
        settled = self.finish(out["task_id"], reddit={"handle": "teenydroid",
                                                      "karma": {"post": 2**63 - 1, "comment": -(2**63)}})
        self.assertTrue(settled["reddit"]["account"])
        conn = rules.db()
        try:
            row = dict(conn.execute("SELECT * FROM reddit_account WHERE handle = 'teenydroid'").fetchone())
        finally:
            conn.close()
        self.assertEqual((row["karma_post"], row["karma_comment"]), (2**63 - 1, -(2**63)))

    def test_a_fractional_karma_field_is_left_out_not_truncated(self):
        # Karma is a count: _int() truncated a fractional float toward
        # zero, so 0.9 fabricated a 0 that passed the gate and overwrote
        # the stored karma through the upsert's coalesce, and -0.5 did
        # the same. A fractional field is malformed, like the text "2.9"
        # the string path already refuses; an integral float is the
        # count it names.
        from teeny_hands.reddit import rules

        self.at(T0 + 5 * DAY)
        out = actions.comment({"thread": "https://www.reddit.com/r/AI_Agents/comments/abc160/how_do_you_retry_tool_calls/",
                               "body": "a comment"})
        settled = self.finish(out["task_id"], reddit={"handle": "teenydroid",
                                                      "karma": {"post": 0.9, "comment": -0.5}})
        self.assertEqual(settled["reddit"]["status"], "done")
        self.assertNotIn("account", settled["reddit"])
        out = actions.comment({"thread": "https://www.reddit.com/r/AI_Agents/comments/abc161/how_do_you_retry_tool_calls/",
                               "body": "a comment"})
        settled = self.finish(out["task_id"], reddit={"handle": "brandnew",
                                                      "karma": {"post": 2.9, "comment": -2.9}})
        self.assertNotIn("account", settled["reddit"])
        out = actions.comment({"thread": "https://www.reddit.com/r/AI_Agents/comments/abc162/how_do_you_retry_tool_calls/",
                               "body": "a comment"})
        settled = self.finish(out["task_id"], reddit={"handle": "teenydroid",
                                                      "karma": {"post": 2.9, "comment": 131.0}})
        self.assertTrue(settled["reddit"]["account"])
        conn = rules.db()
        try:
            self.assertIsNone(conn.execute("SELECT * FROM reddit_account WHERE handle = 'brandnew'").fetchone())
            row = dict(conn.execute("SELECT * FROM reddit_account WHERE handle = 'teenydroid'").fetchone())
        finally:
            conn.close()
        self.assertEqual((row["karma_post"], row["karma_comment"]), (5, 131),
                         "the fractional field is left out, the integral float lands")

    def test_an_old_account_table_gains_age_checked_at_backfilled(self):
        # A database written before age_checked_at existed gains the column
        # on open, backfilled from checked_at, so the stored age keeps
        # extrapolating from when it was read.
        from teeny_hands.reddit import rules

        conn = rules.db()
        conn.execute("DROP TABLE reddit_account")
        conn.execute("CREATE TABLE reddit_account (handle TEXT PRIMARY KEY, karma_post INTEGER,"
                     " karma_comment INTEGER, age_days REAL, checked_at REAL NOT NULL)")
        conn.execute("INSERT INTO reddit_account VALUES ('teenydroid', 5, 120, 40, ?)", (T0,))
        conn.commit()
        conn.close()
        self.at(T0 + 5 * DAY)
        conn = rules.db()
        try:
            row = dict(conn.execute("SELECT * FROM reddit_account WHERE handle = 'teenydroid'").fetchone())
        finally:
            conn.close()
        self.assertEqual(row["age_checked_at"], T0)
        self.assertEqual(rules.account()["age_days"], 45.0)

    def test_a_stored_infinite_age_is_ignored_when_read(self):
        # Rows the old code wrote with age_days inf are never cleared by a
        # later report, so the read has to ignore them: the account falls
        # back to the signup age, and the JSON stays valid.
        from teeny_hands.reddit import rules

        conn = rules.db()
        for bad in (float("inf"), 1e300):
            conn.execute("UPDATE reddit_account SET age_days = ? WHERE handle = 'teenydroid'", (bad,))
            conn.close()
            found = rules.account()
            self.assertEqual(found["age_days"], 30.0)
            self.assertNotIn("Infinity", json.dumps(found))
            conn = rules.db()

    def test_a_settle_that_fails_never_breaks_the_desk(self):
        out = actions.comment({"thread": THREAD, "body": "a comment"})

        def broken(*_a, **_k):
            raise RuntimeError("the ledger is gone")

        real = queue._reddit_settle
        queue._reddit_settle = broken
        self.addCleanup(setattr, queue, "_reddit_settle", real)
        settled = self.finish(out["task_id"], reddit={"permalink": COMMENT})
        self.assertEqual(settled["status"], "ok")
        self.assertNotIn("reddit", settled)
        # The row is closed from the task's own status on the next look.
        conn = __import__("teeny_hands.reddit.rules", fromlist=["db"]).db()
        try:
            self.assertEqual(ledger.sync(conn), 1)
        finally:
            conn.close()
        self.assertEqual(self.rows()[0]["status"], "done")

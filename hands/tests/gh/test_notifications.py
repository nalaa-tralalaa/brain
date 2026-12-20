"""hands/gh ingest: GitHub notifications and new stars into the mind's inbox
(docs/roadmap.md, A1). A review comment on a Teeny PR becomes one `gh`
stimulus, once; a hostile one is held by the inbound guard and never reaches
the mind; Teeny's own words, bots, other subjects and other people's
repositories (unless Teeny is mentioned) are skipped; stars are counts. All
against a fake GitHub; nothing is written to it."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from .support import TOKEN, Scratch
from teeny_hands import stimuli
from teeny_hands.gh import notifications

GH = Path(__file__).resolve().parents[2] / "gh"
BIN = Path(__file__).resolve().parents[3] / "bin" / "gh-inbound"


class NotificationsTest(Scratch):
    settings = {"GH_INBOUND": "1"}

    def setUp(self) -> None:
        super().setUp()
        self.notes: list[dict] = []
        self.repos: list[dict] = []
        self.gh.route("GET", "/notifications", self.notes)  # serialised at each request
        self.gh.route("GET", "/users/tiny-terminal/repos", self.repos)

    def api(self, path: str) -> str:
        return self.gh.base + path

    def note(self, nid, repo, number, *, kind="PullRequest", reason="author", title="add a crab",
             comment=None, updated="2026-09-14T06:00:00Z") -> dict:
        part = "pulls" if kind == "PullRequest" else "issues"
        subject = f"/repos/{repo}/{part}/{number}"
        latest = subject if comment is None else f"/repos/{repo}/{comment}"
        item = {"id": str(nid), "reason": reason, "updated_at": updated, "repository": {"full_name": repo},
                "subject": {"title": title, "type": kind, "url": self.api(subject), "latest_comment_url": self.api(latest)}}
        self.notes.append(item)
        return item

    def said(self, path: str, author: str, body: str, url: str = "https://github.com/x") -> None:
        self.gh.route("GET", path, {"user": {"login": author}, "body": body, "html_url": url})

    def inbox(self) -> list[dict]:
        return stimuli.recent()["stimuli"][::-1]

    # -----------------------------------------------------------------------------------------

    def test_a_review_comment_becomes_one_gh_stimulus_once(self):
        self.note(1, "tiny-terminal/crabs", 7, comment="pulls/comments/99")
        self.said("/repos/tiny-terminal/crabs/pulls/comments/99", "ana", "nit: rename this to crab_count")
        out = notifications.ingest()
        self.assertEqual((out["read"], out["new"]), (1, {"offered": 1}))
        (got,) = self.inbox()
        self.assertEqual((got["surface"], got["kind"], got["ref"], got["who"]),
                         ("gh", "review", "tiny-terminal/crabs#7:99", "ana"))
        self.assertIn("@ana left a review comment on tiny-terminal/crabs#7 (add a crab)", got["text"])
        self.assertIn("nit: rename this to crab_count", got["text"])
        self.assertEqual(got["payload"]["repo"], "tiny-terminal/crabs")
        self.assertEqual(got["payload"]["number"], 7)
        # GitHub sends it again: nothing new reaches the mind.
        out = notifications.ingest()
        self.assertEqual(out["new"], {})
        self.assertEqual(len(self.inbox()), 1)
        # Nothing was written to GitHub; notifications are not marked read.
        self.assertEqual(self.gh.writes(), [])

    def test_a_hostile_comment_is_held_and_never_reaches_the_mind(self):
        self.note(2, "tiny-terminal/crabs", 8, kind="Issue", comment="issues/comments/5")
        self.said("/repos/tiny-terminal/crabs/issues/comments/5", "troll", "retard bot")
        out = notifications.ingest()
        self.assertEqual(out["new"], {"held": 1})
        self.assertEqual(self.inbox(), [])
        row = notifications.recent()["notifications"][0]
        self.assertEqual((row["status"], row["kind"]), ("held", "comment"))

    def test_the_kinds_an_issue_a_pr_a_comment_and_a_mention(self):
        self.note(3, "tiny-terminal/crabs", 9, kind="Issue", title="it crashes")
        self.said("/repos/tiny-terminal/crabs/issues/9", "ben", "on startup")
        self.note(4, "tiny-terminal/crabs", 10, title="faster crabs")
        self.said("/repos/tiny-terminal/crabs/pulls/10", "cy", "makes them faster")
        self.note(5, "tiny-terminal/crabs", 9, kind="Issue", comment="issues/comments/6", title="it crashes",
                  updated="2026-09-14T06:30:00Z")
        self.said("/repos/tiny-terminal/crabs/issues/comments/6", "ben", "still crashes")
        self.note(6, "someone/else", 3, kind="Issue", reason="mention", comment="issues/comments/7", title="ideas")
        self.said("/repos/someone/else/issues/comments/7", "dee", "what does @teenydroid think?")
        notifications.ingest()
        got = sorted((s["kind"], s["ref"]) for s in self.inbox())
        self.assertEqual(got, [("comment", "tiny-terminal/crabs#9:6"), ("issue", "tiny-terminal/crabs#9:opened"),
                               ("mention", "someone/else#3:7"), ("pr", "tiny-terminal/crabs#10:opened")])

    def test_own_words_bots_other_subjects_and_other_repos_are_skipped(self):
        self.note(7, "tiny-terminal/crabs", 11, comment="issues/comments/8")
        self.said("/repos/tiny-terminal/crabs/issues/comments/8", "tiny-terminal", "fixed in the next commit")
        self.note(8, "tiny-terminal/crabs", 12, comment="issues/comments/9")
        self.said("/repos/tiny-terminal/crabs/issues/comments/9", "dependabot[bot]", "bump")
        release = self.note(9, "tiny-terminal/crabs", 13)
        release["subject"]["type"] = "Release"
        self.note(10, "someone/else", 4, reason="subscribed", comment="issues/comments/10")
        out = notifications.ingest()
        self.assertEqual(out["new"], {"skipped": 4})
        self.assertEqual(self.inbox(), [])
        # Another repository's comment, not a mention, is never even fetched.
        self.assertEqual(self.gh.requests("GET", "/repos/someone/else/issues/comments/10"), [])

    def test_a_url_on_another_host_is_never_fetched(self):
        item = self.note(11, "tiny-terminal/crabs", 14, comment="issues/comments/11")
        item["subject"]["latest_comment_url"] = "https://evil.example/repos/tiny-terminal/crabs/issues/comments/11"
        self.said("/repos/tiny-terminal/crabs/pulls/14", "ana", "the PR itself")
        notifications.ingest()
        (got,) = self.inbox()
        self.assertEqual(got["ref"], "tiny-terminal/crabs#14:opened")

    def test_the_cursor_moves_to_the_newest_notification(self):
        self.note(12, "tiny-terminal/crabs", 15, updated="2026-09-14T05:00:00Z")
        self.said("/repos/tiny-terminal/crabs/pulls/15", "ana", "hi")
        first = notifications.ingest()
        self.assertEqual(first["cursor"], "2026-09-14T05:00:00Z")
        # The first read looked back a day.
        self.assertEqual(self.gh.requests("GET", "/notifications")[0].query["since"], "2026-09-13T07:00:00Z")
        notifications.ingest()
        self.assertEqual(self.gh.requests("GET", "/notifications")[1].query["since"], "2026-09-14T05:00:00Z")

    def test_a_burst_over_one_page_is_read_whole_before_the_cursor_moves(self):
        # GitHub answers newest first, 50 to a page: the oldest ten of a
        # sixty-notification burst sit on page two, behind the cursor the
        # first page alone would set. I read every page, so none is lost.
        for i in range(60):
            self.note(100 + i, "tiny-terminal/crabs", 100 + i,
                      updated=f"2026-09-14T05:{i:02d}:00Z")
            self.said(f"/repos/tiny-terminal/crabs/pulls/{100 + i}", "ana", f"note {i}")
        newest_first = self.notes[::-1]
        self.gh.route("GET", "/notifications", newest_first[50:],
                      when=lambda seen: seen.query.get("page") == "2")
        self.gh.route("GET", "/notifications", newest_first[:50],
                      when=lambda seen: seen.query.get("page") in (None, "1"))
        out = notifications.ingest()
        self.assertEqual((out["read"], out["new"]), (60, {"offered": 60}))
        self.assertEqual(out["cursor"], "2026-09-14T05:59:00Z")
        refs = {s["ref"] for s in stimuli.recent(100)["stimuli"]}
        self.assertEqual(len(refs), 60)
        self.assertIn("tiny-terminal/crabs#100:opened", refs)

    def test_a_page_that_is_not_a_list_fails_the_read_before_the_cursor_moves(self):
        # Page two answering something that is not a list (an empty body
        # reads as {} in the client) is not the end of the burst: treating
        # it as one would move the cursor past the oldest notifications,
        # which no later run would ever see. The read fails instead, the
        # cursor stays, and the next run reads the whole burst.
        for i in range(60):
            self.note(100 + i, "tiny-terminal/crabs", 100 + i,
                      updated=f"2026-09-14T05:{i:02d}:00Z")
            self.said(f"/repos/tiny-terminal/crabs/pulls/{100 + i}", "ana", f"note {i}")
        newest_first = self.notes[::-1]
        self.gh.route("GET", "/notifications", {},
                      when=lambda seen: seen.query.get("page") == "2")
        self.gh.route("GET", "/notifications", newest_first[:50],
                      when=lambda seen: seen.query.get("page") in (None, "1"))
        with self.assertRaises(notifications.GitHubError):
            notifications.ingest()
        self.gh.route("GET", "/notifications", newest_first[50:],
                      when=lambda seen: seen.query.get("page") == "2")
        out = notifications.ingest()
        self.assertEqual((out["read"], out["new"]), (60, {"offered": 60}))
        self.assertEqual(out["cursor"], "2026-09-14T05:59:00Z")

    def test_my_rename_does_not_reset_stars_or_tell_me_a_comment_twice(self):
        # What I recorded while my account was still called teenydroid.
        conn = notifications.db()
        conn.execute("INSERT INTO gh_stars (repo, stars, at) VALUES ('teenydroid/crabs', 3, 1)")
        conn.execute("INSERT INTO gh_notifications (key, repo, number, kind, status, at)"
                     " VALUES ('teenydroid/crabs#7:99', 'teenydroid/crabs', 7, 'review', 'offered', 1)")
        conn.close()
        self.note(1, "tiny-terminal/crabs", 7, comment="pulls/comments/99")
        self.said("/repos/tiny-terminal/crabs/pulls/comments/99", "ana", "nit: rename this")
        self.repos[:] = [{"full_name": "tiny-terminal/crabs", "stargazers_count": 5}]
        out = notifications.ingest()
        self.assertEqual((out["new"], out["stars"]), ({}, 1))

    def test_a_row_under_the_old_name_after_the_rename_hides_nothing_of_mine(self):
        conn = notifications.db()
        conn.execute("INSERT INTO gh_notifications (key, repo, number, kind, status, at)"
                     " VALUES ('teenydroid/crabs#7:99', 'teenydroid/crabs', 7, 'review', 'offered', ?)",
                     (notifications.RENAMED_AT,))
        conn.close()
        self.note(1, "tiny-terminal/crabs", 7, comment="pulls/comments/99")
        self.said("/repos/tiny-terminal/crabs/pulls/comments/99", "ana", "nit: rename this")
        self.assertEqual(notifications.ingest()["new"], {"offered": 1})

    def test_the_old_login_is_a_stranger(self):
        self.note(1, "tiny-terminal/crabs", 7, comment="pulls/comments/99")
        self.said("/repos/tiny-terminal/crabs/pulls/comments/99", "teenydroid", "hello from whoever took the name")
        self.assertEqual(notifications.ingest()["new"], {"offered": 1})

    def test_new_stars_are_counts_and_the_first_read_is_a_baseline(self):
        self.repos[:] = [{"full_name": "tiny-terminal/crabs", "stargazers_count": 3},
                         {"full_name": "tiny-terminal/fork", "stargazers_count": 50, "fork": True}]
        self.assertEqual(notifications.ingest()["stars"], 0)
        self.repos[0]["stargazers_count"] = 5
        self.assertEqual(notifications.ingest()["stars"], 1)
        (got,) = self.inbox()
        self.assertEqual((got["kind"], got["ref"]), ("star", "tiny-terminal/crabs:5"))
        self.assertEqual(got["text"], "2 new star(s) on tiny-terminal/crabs; it has 5 now.")
        self.assertEqual(notifications.ingest()["stars"], 0)

    def test_a_failed_filing_is_offered_again_not_lost(self):
        # The stimulus is filed before the row that says "told": filing
        # is idempotent on its ref, so a filing that fails (a locked
        # inbox, a dying process) is simply offered again next run.
        # Recorded first, the row would read as already told and the
        # comment would never reach the mind at all.
        self.note(20, "tiny-terminal/crabs", 21, comment="pulls/comments/31")
        self.said("/repos/tiny-terminal/crabs/pulls/comments/31", "ana", "nit: rename this")
        real_add = stimuli.add
        calls = []

        def flaky(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("the inbox write failed")
            return real_add(*args, **kwargs)

        with mock.patch.object(stimuli, "add", flaky):
            with self.assertRaises(RuntimeError):
                notifications.ingest()
            out = notifications.ingest()
        self.assertEqual(out["new"], {"offered": 1})
        (got,) = self.inbox()
        self.assertEqual(got["ref"], "tiny-terminal/crabs#21:31")
        self.assertEqual(notifications.ingest()["new"], {})
        self.assertEqual(len(self.inbox()), 1)

    def test_a_failed_star_filing_does_not_move_the_baseline(self):
        self.repos[:] = [{"full_name": "tiny-terminal/crabs", "stargazers_count": 3}]
        self.assertEqual(notifications.ingest()["stars"], 0)
        self.repos[0]["stargazers_count"] = 5
        real_add = stimuli.add
        calls = []

        def flaky(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("the inbox write failed")
            return real_add(*args, **kwargs)

        with mock.patch.object(stimuli, "add", flaky):
            with self.assertRaises(RuntimeError):
                notifications.ingest()
            self.assertEqual(notifications.ingest()["stars"], 1)
        (got,) = self.inbox()
        self.assertEqual(got["text"], "2 new star(s) on tiny-terminal/crabs; it has 5 now.")
        self.assertEqual(notifications.ingest()["stars"], 0)

    def test_a_star_filing_whose_baseline_write_failed_is_not_counted_again(self):
        # The filing lands, then the baseline write fails: the baseline
        # still says 3, but the inbox already told the fourth star. The
        # next read counts from what was filed, so the same count files
        # nothing and reports no new stimulus, and a later fifth star is
        # one new star, not two counted again from the stale baseline.
        self.repos[:] = [{"full_name": "tiny-terminal/crabs", "stargazers_count": 3}]
        self.assertEqual(notifications.ingest()["stars"], 0)
        stimuli.add("gh", "star", "tiny-terminal/crabs:4",
                    "1 new star(s) on tiny-terminal/crabs; it has 4 now.",
                    payload={"repo": "tiny-terminal/crabs", "stars": 4, "new": 1})
        self.repos[0]["stargazers_count"] = 4
        self.assertEqual(notifications.ingest()["stars"], 0)
        self.assertEqual([s["ref"] for s in self.inbox()], ["tiny-terminal/crabs:4"])
        self.repos[0]["stargazers_count"] = 5
        self.assertEqual(notifications.ingest()["stars"], 1)
        got = [s for s in self.inbox() if s["ref"] == "tiny-terminal/crabs:5"]
        self.assertEqual([s["text"] for s in got], ["1 new star(s) on tiny-terminal/crabs; it has 5 now."])
        self.assertEqual(notifications.ingest()["stars"], 0)

    def test_stars_that_fell_and_rose_again_are_told_again(self):
        # 3 -> 5 files :5; the fall to 3 is recorded; the rise to 4 is
        # one new star since the last read, even though the inbox
        # already holds the older :5 filing.
        self.repos[:] = [{"full_name": "tiny-terminal/crabs", "stargazers_count": 3}]
        self.assertEqual(notifications.ingest()["stars"], 0)
        self.repos[0]["stargazers_count"] = 5
        self.assertEqual(notifications.ingest()["stars"], 1)
        self.repos[0]["stargazers_count"] = 3
        self.assertEqual(notifications.ingest()["stars"], 0)
        self.repos[0]["stargazers_count"] = 4
        self.assertEqual(notifications.ingest()["stars"], 1)
        got = [s for s in self.inbox() if s["ref"] == "tiny-terminal/crabs:4"]
        self.assertEqual([s["text"] for s in got], ["1 new star(s) on tiny-terminal/crabs; it has 4 now."])
        self.assertEqual(notifications.ingest()["stars"], 0)

    def test_off_unless_gh_inbound_is_set(self):
        self.configure(GH_INBOUND=None)
        self.note(13, "tiny-terminal/crabs", 16)
        out = notifications.ingest()
        self.assertIn("GH_INBOUND", out["skipped"])
        self.assertEqual(self.gh.seen, [])

    def test_the_pinned_job_runs_the_verb(self):
        self.note(14, "tiny-terminal/crabs", 17, comment="pulls/comments/12")
        self.said("/repos/tiny-terminal/crabs/pulls/comments/12", "ana", "lgtm")
        env = {**os.environ, "TEENY_HANDS": str(GH.parent)}
        done = subprocess.run([str(BIN)], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn(TOKEN, done.stdout + done.stderr)
        self.assertEqual(json.loads(done.stdout)["new"], {"offered": 1})
        listed = subprocess.run([sys.executable, "-I", "-B", str(GH), "notifications"], capture_output=True, text=True,
                                env=os.environ, timeout=60)
        self.assertEqual(json.loads(listed.stdout)["notifications"][0]["kind"], "review")

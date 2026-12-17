"""hands/x metrics: the account's own posts and replies measured about 1h,
24h and 72h after they went out, all due in one owned lookup signed as the
account, one row per checkpoint, never fetched again once on record; and
the latest row per post."""

from __future__ import annotations

from .support import HOUR, MINUTE, T0, Scratch
from teeny_hands import hand
from teeny_hands.x import metrics, posting_rules

DAY = 24 * HOUR


def counters(post_id: str, likes: int, impressions: int = 100) -> dict:
    return {"id": post_id, "text": "t", "public_metrics": {
        "like_count": likes, "reply_count": 1, "retweet_count": 2, "quote_count": 0, "impression_count": impressions}}


class MetricsTest(Scratch):
    def own(self, post_id: str, at: float = T0, kind: str = "post", fmt: str | None = None,
            producer: str | None = None) -> None:
        conn = hand.db()
        posting_rules.ensure_schema(conn)
        posting_rules.record_post(conn, post_id, kind, f"text of {post_id}", created_at=at, format=fmt,
                                  producer=producer)

    def x_says(self, *posts: dict) -> None:
        self.x.route("GET", "/2/tweets", {"data": list(posts)})

    def rows(self) -> list[tuple]:
        return [tuple(r) for r in metrics.db().execute(
            "SELECT post_id, checkpoint, likes, replies, reposts, quotes, impressions FROM x_post_metrics ORDER BY id")]

    def test_a_counter_x_did_not_send_is_recorded_unknown_not_zero(self):
        self.own("1")
        self.own("2")
        # Post 1's metrics carry no reply_count; post 2 has no metrics at all.
        self.x_says({"id": "1", "text": "t", "public_metrics": {"like_count": 3, "retweet_count": 1}},
                    {"id": "2", "text": "t"})
        self.at(T0 + 75 * MINUTE)
        metrics.refresh()
        self.assertEqual(sorted(self.rows()), [("1", 1, 3, None, 1, None, None),
                                               ("2", 1, None, None, None, None, None)])

    def test_each_post_is_measured_once_at_each_checkpoint_in_one_owned_lookup(self):
        self.own("1")
        self.own("2", at=T0 + 10 * MINUTE, kind="reply")
        self.x_says(counters("1", 5), counters("2", 1))
        self.at(T0 + 30 * MINUTE)
        self.assertEqual(metrics.refresh()["recorded"], [])
        self.assertEqual(self.x.requests("GET", "/2/tweets"), [])

        self.at(T0 + 75 * MINUTE)
        out = metrics.refresh()
        self.assertEqual(out["recorded"], [{"id": "2", "checkpoint": 1}, {"id": "1", "checkpoint": 1}])
        seen = self.x.requests("GET", "/2/tweets")
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].query["ids"], "2,1")
        self.assertTrue(seen[0].is_oauth(), "an owned read is signed as the account")
        self.assertEqual(self.rows(), [("2", 1, 1, 1, 2, 0, 100), ("1", 1, 5, 1, 2, 0, 100)])

        self.at(T0 + 2 * HOUR)
        metrics.refresh()
        self.assertEqual(len(self.x.requests("GET", "/2/tweets")), 1)

        self.x_says(counters("1", 9, 300), counters("2", 1))
        for hours in (25, 73, 100):
            self.at(T0 + hours * HOUR)
            metrics.refresh()
        self.assertEqual(sorted(r[1] for r in self.rows() if r[0] == "1"), [1, 24, 72])
        self.assertEqual(len(self.x.requests("GET", "/2/tweets")), 3)

    def test_a_late_run_records_only_the_latest_checkpoint_due(self):
        self.own("1")
        self.x_says(counters("1", 3))
        self.at(T0 + 30 * HOUR)
        self.assertEqual(metrics.refresh()["recorded"], [{"id": "1", "checkpoint": 24}])

    def test_a_post_x_no_longer_has_is_missing_and_not_asked_again_at_that_checkpoint(self):
        self.own("1")
        self.x_says()
        self.at(T0 + 2 * HOUR)
        self.assertEqual(metrics.refresh()["missing"], ["1"])
        metrics.refresh()
        self.assertEqual(len(self.x.requests("GET", "/2/tweets")), 1)
        self.assertEqual(self.rows(), [("1", 1, None, None, None, None, None)])

    def test_posts_older_than_the_window_are_left_alone(self):
        self.own("1", at=T0 - 15 * DAY)
        self.at(T0)
        self.assertEqual(metrics.refresh(), {"recorded": [], "missing": [], "left": 0, "rate_limited": False})

    def test_at_most_max_fetches_a_run(self):
        for n in range(metrics.MAX_FETCHES + 3):
            self.own(str(n + 1), at=T0 + n)
        self.x_says()
        self.at(T0 + 2 * HOUR)
        out = metrics.refresh()
        self.assertEqual(out["left"], 3)
        self.assertEqual(len(self.x.requests("GET", "/2/tweets")[0].query["ids"].split(",")), metrics.MAX_FETCHES)

    def test_a_429_records_nothing(self):
        self.own("1")
        self.x.route("GET", "/2/tweets", {"title": "Too Many Requests"}, status=429)
        self.at(T0 + 2 * HOUR)
        self.assertTrue(metrics.refresh()["rate_limited"])
        self.assertEqual(self.rows(), [])

    def test_list_gives_the_latest_row_with_kind_and_format(self):
        self.own("1", fmt="take")
        self.x_says(counters("1", 4))
        self.at(T0 + 2 * HOUR)
        metrics.refresh()
        got = metrics.listing(7)["metrics"]
        self.assertEqual([(m["post_id"], m["kind"], m["format"], m["likes"], m["impressions"]) for m in got],
                         [("1", "post", "take", 4, 100)])

    def test_list_filters_by_kind(self):
        self.own("1")
        self.own("2", at=T0 + 10 * MINUTE, kind="reply")
        self.x_says(counters("1", 4), counters("2", 1))
        self.at(T0 + 2 * HOUR)
        metrics.refresh()
        got = metrics.listing(7, kind="post")
        self.assertEqual(got["kind"], "post")
        self.assertEqual([m["post_id"] for m in got["metrics"]], ["1"])
        got = metrics.listing(7, kind="reply")
        self.assertEqual([m["post_id"] for m in got["metrics"]], ["2"])

    def test_list_kind_post_keeps_a_studio_original(self):
        # A studio slot's original is stored as kind `quote` with producer
        # `studio`, and the post lane counts it as an original
        # (posting_rules.LANE_ROWS): `--kind post` keeps it, `--kind quote`
        # skips it, so the gm's best-original read does not drop it once
        # the studio jobs are back on.
        self.own("1")
        self.own("3", at=T0 + 5 * MINUTE, kind="quote", producer="studio")
        self.own("2", at=T0 + 10 * MINUTE, kind="reply")
        self.x_says(counters("1", 4), counters("2", 1), counters("3", 6))
        self.at(T0 + 2 * HOUR)
        metrics.refresh()
        got = metrics.listing(7, kind="post")
        self.assertEqual([m["post_id"] for m in got["metrics"]], ["3", "1"])
        # The row carries the lane kind, not the stored one: the studio
        # original arrives as kind `post`, so the gm — told the list holds
        # posts only and a quote is not an original — does not drop it.
        self.assertEqual([(m["post_id"], m["kind"]) for m in got["metrics"]],
                         [("3", "post"), ("1", "post")])
        got = metrics.listing(7)
        self.assertEqual([(m["post_id"], m["kind"]) for m in got["metrics"]],
                         [("2", "reply"), ("3", "post"), ("1", "post")])
        got = metrics.listing(7, kind="quote")
        self.assertEqual([m["post_id"] for m in got["metrics"]], [])
        got = metrics.listing(7, kind="reply")
        self.assertEqual([m["post_id"] for m in got["metrics"]], ["2"])

    def test_list_kind_post_skips_a_thread_head(self):
        # A thread head is stored as kind `post`, but it is not a standalone
        # original: the gm's best-original read must not pick it. Its
        # continuations (kind `thread`, `thread_of` the head) are already
        # out of the post lane; the head goes out with them, and a plain
        # original next to it stays in — while the unfiltered list still
        # shows the thread.
        self.own("head")
        conn = hand.db()
        posting_rules.ensure_schema(conn)
        posting_rules.record_post(conn, "cont", "thread", "text of cont",
                                  created_at=T0 + 5 * MINUTE, thread_of="head")
        self.own("solo", at=T0 + 10 * MINUTE)
        self.x_says(counters("head", 9, 900), counters("cont", 1), counters("solo", 4))
        self.at(T0 + 2 * HOUR)
        metrics.refresh()
        got = metrics.listing(7, kind="post")
        self.assertEqual([m["post_id"] for m in got["metrics"]], ["solo"])
        got = metrics.listing(7)
        self.assertEqual([m["post_id"] for m in got["metrics"]], ["solo", "cont", "head"])
        got = metrics.listing(7, kind="thread")
        self.assertEqual([m["post_id"] for m in got["metrics"]], ["cont"])

    def test_thread_head_filter_skips_ledgers_without_the_column(self):
        # A ledger that predates the `thread_of` column has no heads to
        # name: the filter is skipped and the listing still runs, instead
        # of failing on a column that is not there.
        import sqlite3

        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE x_posts (id TEXT)")
        self.assertEqual(metrics._thread_head_sql(conn), "")
        conn.execute("ALTER TABLE x_posts ADD COLUMN thread_of TEXT")
        self.assertIn("NOT EXISTS", metrics._thread_head_sql(conn))
        self.assertIn("thread_of = p.id", metrics._thread_head_sql(conn))
        conn.close()

    def test_list_checkpoint_one_returns_each_posts_1h_row(self):
        # The gm's best-original read compares rows at the same age: a post
        # from the last 24 hours only has its 1h row, so the latest-row read
        # left it out whenever an older candidate already had a 24h row —
        # a post from 20 hours ago that drew 40 replies at 1h lost to one
        # from 30 hours ago that drew 1 reply at 24h. --checkpoint 1
        # returns every post's 1h row instead.
        self.own("old")
        self.own("new", at=T0 + 20 * HOUR)
        self.x_says({"id": "old", "text": "t", "public_metrics": {
            "like_count": 1, "reply_count": 40, "retweet_count": 0,
            "quote_count": 0, "impression_count": 100}})
        self.at(T0 + 2 * HOUR)
        metrics.refresh()
        self.x_says({"id": "new", "text": "t", "public_metrics": {
            "like_count": 1, "reply_count": 1, "retweet_count": 0,
            "quote_count": 0, "impression_count": 100}})
        self.at(T0 + 21 * HOUR)
        metrics.refresh()
        self.x_says({"id": "old", "text": "t", "public_metrics": {
            "like_count": 1, "reply_count": 1, "retweet_count": 0,
            "quote_count": 0, "impression_count": 100}})
        self.at(T0 + 25 * HOUR)
        metrics.refresh()
        got = metrics.listing(7, kind="post")
        self.assertEqual([(m["post_id"], m["checkpoint"], m["replies"]) for m in got["metrics"]],
                         [("new", 1, 1), ("old", 24, 1)])
        got = metrics.listing(7, kind="post", checkpoint=1)
        self.assertEqual(got["checkpoint"], 1)
        self.assertEqual([(m["post_id"], m["checkpoint"], m["replies"]) for m in got["metrics"]],
                         [("new", 1, 1), ("old", 1, 40)])

    def test_list_checkpoint_rejects_an_unknown_checkpoint(self):
        with self.assertRaises(ValueError):
            metrics.listing(7, checkpoint=5)

    def test_checkpoint_flag(self):
        # --checkpoint 1 parses; anything but 1, 24 or 72 is refused, as a
        # typo in --kind is.
        import contextlib
        import io

        from teeny_hands.x import cli
        self.assertEqual(
            cli.parser().parse_args(["metrics", "list", "--checkpoint", "1"]).checkpoint, 1)
        self.assertEqual(
            cli.parser().parse_args(["metrics", "list"]).checkpoint, None)
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                cli.parser().parse_args(["metrics", "list", "--checkpoint", "5"])

    def test_list_carries_created_iso_beside_the_epoch(self):
        # x_posts.created_at is a REAL epoch, so the listing returns it as
        # a float — and `created_iso` beside it, the date the playbook's
        # 36-hour rule reads.
        self.own("1")
        self.x_says(counters("1", 4))
        self.at(T0 + 2 * HOUR)
        metrics.refresh()
        got = metrics.listing(7)["metrics"]
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["created_at"], T0)
        self.assertIsInstance(got[0]["created_at"], float)
        self.assertEqual(got[0]["created_iso"], posting_rules.iso(T0))

    def test_kind_flag_rejects_a_typo(self):
        # `--kind posts` used to return an empty metrics list, which the gm
        # read as "no original drew anyone" with no error.
        import contextlib
        import io

        from teeny_hands.x import cli
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                cli.parser().parse_args(["metrics", "list", "--kind", "posts"])
        self.assertEqual(
            cli.parser().parse_args(["metrics", "list", "--kind", "quote"]).kind, "quote")

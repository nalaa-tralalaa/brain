"""The mentions queue: `ingest` reads the mentions timeline once from a
cursor, screens each mention, and offers the rest to the core; `mark` records
what became of them. X and the core are faked; the guard is stood in for."""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

from .support import T0, Scratch, me
from guard.support import FakeCore, result
from teeny_hands import hand
from teeny_hands.x import mentions
from teeny_hands.x import posting_rules as rules

MENTIONS = "/2/users/1000/mentions"


def tagged(text: str) -> str:
    """Most fixtures are mentions that tag the account, the only kind X takes a
    reply to (`mentions.replyable`); the not-replyable cases say so explicitly."""
    return text if "@tinyterminal_" in text else "@tinyterminal_ " + text


def page(*posts: tuple[str, str, str], newest: str | None = None, next_token: str | None = None) -> dict:
    """A mentions page: (id, author id, text) each, newest first as X sends them."""
    data = [{"id": i, "author_id": a, "text": tagged(t), "conversation_id": "c" + i} for i, a, t in posts]
    users = [{"id": a, "username": f"user{a}"} for _, a, _ in posts]
    meta = {"newest_id": newest or (posts[0][0] if posts else None), "result_count": len(posts)}
    if next_token is not None:
        meta["next_token"] = next_token
    return {"data": data, "includes": {"users": users}, "meta": meta}


class IngestBase(Scratch):
    #: Where an offer goes: these cases pin the core's queue; MindInboxTest
    #: leaves it unset, the default (Teeny's mind).
    INBOX: str | None = "core"
    #: These cases read X on every run; PollIntervalTest pins the default.
    settings = {"X_MENTIONS_POLL_HOURS": "0"}

    def setUp(self):
        super().setUp()
        self.at(T0)
        me(self.x, "1000")
        self.core = FakeCore(result({"disposition": "accepted"}))
        self.addCleanup(self.core.close)
        os.environ["OPENHUMAN_CORE_URL"] = self.core.url
        os.environ["OPENHUMAN_CORE_TOKEN"] = "core-token-FAKE"
        self.configure(TEENY_INBOX=self.INBOX)
        self.screened: list[str] = []
        self.real_screen = mentions._screen
        mentions._screen = self.screen
        self.addCleanup(setattr, mentions, "_screen", self.real_screen)

    def screen(self, post):
        self.screened.append(post["id"])
        if "seed phrase" in post["text"]:
            return SimpleNamespace(kind="hold", reason="asks for a secret", hold_id=3)
        return SimpleNamespace(kind="allow", reason="", hold_id=None)

    def statuses(self) -> dict[str, str]:
        rows = hand.db().execute("SELECT id, status FROM x_mentions").fetchall()
        return {r["id"]: r["status"] for r in rows}

    def _cursor_rows(self) -> dict[str, str]:
        rows = hand.db().execute("SELECT name, since_id FROM x_cursor").fetchall()
        return {r["name"]: r["since_id"] for r in rows}

    def _seed_cursor(self, since_id: str) -> None:
        """A cursor from an earlier read, so a multi-page read has a window
        to catch up: with no cursor a read takes one page only (below)."""
        conn = mentions._db()
        with hand.transaction(conn):
            conn.execute(
                "INSERT INTO x_cursor (name, since_id, at) VALUES ('mentions', ?, ?)",
                (since_id, T0),
            )

    def _cap_pages(self, pages: int) -> None:
        old = mentions.MAX_MENTION_PAGES
        mentions.MAX_MENTION_PAGES = pages
        self.addCleanup(setattr, mentions, "MAX_MENTION_PAGES", old)


class IngestTest(IngestBase):
    def test_new_mentions_are_queued_and_offered_in_order(self):
        self.x.route("GET", MENTIONS, page(("12", "7", "gm teeny"), ("11", "8", "wen moon")))
        out = mentions.ingest()
        self.assertEqual(out, {"read": 2, "new": {"pending": 2}, "offered": 2, "cursor": "12"})
        self.assertEqual(self.statuses(), {"11": "offered", "12": "offered"})
        offers = [c["params"] for c in self.core.calls]
        self.assertEqual([c["event_id"] for c in offers], ["11", "12"])
        self.assertEqual(self.core.calls[0]["method"], "openhuman.inbound_offer")
        self.assertEqual((offers[0]["source"], offers[0]["key"]), ("x:mentions", "mentions"))
        self.assertEqual(offers[0]["payload"]["author"], "user8")

    def test_a_post_whose_id_is_not_plain_digits_does_not_drop_the_page(self):
        # X sends post ids as plain digits. int() raises on any other
        # shape, and the sort ran before anything was stored, so one
        # such post dropped the whole page and wedged the cursor on
        # it. The genuine mentions beside it are stored and offered,
        # and the cursor moves to the newest genuine id.
        self.x.route(
            "GET",
            MENTIONS,
            page(("12", "7", "gm teeny"), ("9x", "8", "wen moon"), ("11", "9", "hello")),
        )
        out = mentions.ingest()
        self.assertEqual(out["new"], {"pending": 2})
        self.assertEqual(out["cursor"], "12")
        self.assertEqual(self.statuses(), {"11": "offered", "12": "offered"})
        self.assertEqual(self.screened, ["11", "12"])

    def test_the_cursor_means_each_mention_is_read_once(self):
        self.x.route("GET", MENTIONS, page(("11", "8", "wen moon")))
        mentions.ingest()
        self.x.route("GET", MENTIONS, page(("13", "9", "hello")), when=lambda s: s.query.get("since_id") == "11")
        out = mentions.ingest()
        self.assertEqual((out["read"], out["new"], out["cursor"]), (1, {"pending": 1}, "13"))
        first, second = self.x.requests("GET", MENTIONS)
        self.assertNotIn("since_id", first.query)
        self.assertEqual(second.query["since_id"], "11")

    def test_a_full_page_does_not_drop_the_older_mentions(self):
        self._seed_cursor("100")
        self.x.route(
            "GET",
            MENTIONS,
            page(("103", "9", "third"), ("102", "8", "second"), next_token="tok1"),
            when=lambda s: "pagination_token" not in s.query,
        )
        self.x.route(
            "GET",
            MENTIONS,
            page(("101", "7", "first"), newest="103"),
            when=lambda s: s.query.get("pagination_token") == "tok1",
        )
        out = mentions.ingest(max_results=2)
        self.assertEqual((out["read"], out["new"], out["cursor"]), (3, {"pending": 3}, "103"))
        self.assertEqual(self.statuses(), {"101": "offered", "102": "offered", "103": "offered"})

    def test_a_paused_second_page_keeps_the_first_page(self):
        # CodeRabbit on #1119: when a later page paused, ingest discarded the
        # posts the earlier pages already brought back.
        self._seed_cursor("100")
        self.x.route(
            "GET",
            MENTIONS,
            page(("103", "9", "third"), ("102", "8", "second"), next_token="tok1"),
            when=lambda s: "pagination_token" not in s.query,
        )
        self.x.route(
            "GET",
            MENTIONS,
            {"title": "CreditsDepleted"},
            status=402,
            when=lambda s: s.query.get("pagination_token") == "tok1",
        )
        out = mentions.ingest(max_results=2)
        self.assertEqual((out["read"], out["new"]), (2, {"pending": 2}))
        self.assertEqual(self.statuses(), {"102": "offered", "103": "offered"})
        self.assertEqual(out["cursor"], "100", "the cursor stays where it was")
        self.assertTrue(out["poll"]["skipped"], "the paused read is tried again next run")
        self.assertEqual(len(self.x.requests("GET", MENTIONS)), 2)

    def test_a_capped_poll_resumes_from_the_stored_token_on_the_next_run(self):
        # CodeRabbit on #1119: a poll that hit the page cap dropped the
        # next-page token, so the next run re-read the same newest pages and
        # the mentions past the cap were never fetched.
        self._seed_cursor("100")
        self._cap_pages(2)
        self.x.route(
            "GET",
            MENTIONS,
            page(("105", "9", "fifth"), ("104", "8", "fourth"), next_token="tok1"),
            when=lambda s: "pagination_token" not in s.query,
        )
        self.x.route(
            "GET",
            MENTIONS,
            page(("103", "9", "third"), ("102", "8", "second"), next_token="tok2"),
            when=lambda s: s.query.get("pagination_token") == "tok1",
        )
        self.x.route(
            "GET",
            MENTIONS,
            page(("101", "7", "first"), newest="105"),
            when=lambda s: s.query.get("pagination_token") == "tok2",
        )
        out = mentions.ingest(max_results=2)
        self.assertEqual((out["read"], out["new"]), (4, {"pending": 4}))
        self.assertEqual(self.statuses(), {"102": "offered", "103": "offered", "104": "offered", "105": "offered"})
        self.assertEqual(out["cursor"], "100", "the unread tail is still ahead of the cursor")
        self.assertEqual(self._cursor_rows().get("mentions_page"), "tok2", "the token is kept across runs")
        self.assertEqual(self._cursor_rows().get("mentions_window"), "105")
        self.assertEqual(len(self.x.requests("GET", MENTIONS)), 2)
        # Nothing arrived above the window: asked with since_id=105 (the
        # window top), the fresh page comes back empty instead of
        # re-reading the two stored posts.
        self.x.route(
            "GET",
            MENTIONS,
            page(newest="105"),
            when=lambda s: "pagination_token" not in s.query and s.query.get("since_id") == "105",
        )
        out = mentions.ingest(max_results=2)
        # The second run asks for the newest page above the window first,
        # then resumes from the stored token for the one post past the cap.
        self.assertEqual((out["read"], out["new"], out["cursor"]), (1, {"pending": 1}, "105"))
        self.assertEqual(self.statuses()["101"], "offered")
        reqs = self.x.requests("GET", MENTIONS)
        self.assertEqual(len(reqs), 4)
        self.assertNotIn("pagination_token", reqs[2].query, "the newest page is asked for first")
        self.assertEqual(reqs[2].query.get("since_id"), "105", "the fresh page asks above the window, not the cursor")
        self.assertEqual(reqs[3].query.get("pagination_token"), "tok2")
        self.assertNotIn("mentions_page", self._cursor_rows(), "the token is dropped once the read finishes")

    def test_a_fresh_page_with_a_next_token_is_followed_down_to_the_window(self):
        # tiny-terminal on #1119: the fresh page's nextToken was never
        # followed, but window_newest still moved up to its newest id, so
        # mentions between the old window top and the fresh page's oldest
        # post were never fetched and the cursor jumped past them.
        self._seed_cursor("100")
        conn = mentions._db()
        with hand.transaction(conn):
            conn.execute("INSERT INTO x_cursor (name, since_id, at) VALUES ('mentions_page', 'tok2', ?)", (T0,))
            conn.execute("INSERT INTO x_cursor (name, since_id, at) VALUES ('mentions_window', '105', ?)", (T0,))
        self.x.route(
            "GET",
            MENTIONS,
            page(("109", "9", "ninth"), ("108", "8", "eighth"), next_token="fresh1"),
            when=lambda s: "pagination_token" not in s.query,
        )
        self.x.route(
            "GET",
            MENTIONS,
            page(("107", "9", "seventh"), ("106", "8", "sixth"), newest="109"),
            when=lambda s: s.query.get("pagination_token") == "fresh1",
        )
        self.x.route(
            "GET",
            MENTIONS,
            page(("101", "7", "first"), newest="105"),
            when=lambda s: s.query.get("pagination_token") == "tok2",
        )
        out = mentions.ingest(max_results=2)
        self.assertEqual((out["read"], out["new"], out["cursor"]), (5, {"pending": 5}, "109"))
        self.assertEqual(
            self.statuses(),
            {i: "offered" for i in ("101", "106", "107", "108", "109")},
            "the mentions between the window top and the fresh page are read, not skipped",
        )
        reqs = self.x.requests("GET", MENTIONS)
        self.assertEqual(reqs[0].query.get("since_id"), "105", "the fresh page asks above the window, not the cursor")
        self.assertEqual(
            [r.query.get("pagination_token") for r in reqs],
            [None, "fresh1", "tok2"],
            "the fresh token is followed before the backlog resumes",
        )
        self.assertNotIn("mentions_page", self._cursor_rows(), "the token is dropped once the read finishes")

    def test_a_capped_fresh_chain_still_lets_the_backlog_finish(self):
        # tiny-terminal on #1119: when the fresh chain itself reached the
        # page cap, fresh_token was saved nowhere and the backlog call was
        # skipped, so every poll re-read the same fresh pages, reached the
        # cap again, and the stored backlog token was never followed. The
        # fresh chain now leaves part of the page budget for the backlog,
        # so each poll makes progress on it.
        self._seed_cursor("100")
        self._cap_pages(2)
        conn = mentions._db()
        with hand.transaction(conn):
            conn.execute("INSERT INTO x_cursor (name, since_id, at) VALUES ('mentions_page', 'tok2', ?)", (T0,))
            conn.execute("INSERT INTO x_cursor (name, since_id, at) VALUES ('mentions_window', '105', ?)", (T0,))
        # Six mentions above the window: three fresh pages, the first two
        # carrying a next_token.
        self.x.route(
            "GET", MENTIONS,
            page(("111", "9", "eleventh"), ("110", "8", "tenth"), next_token="fresh1"),
            when=lambda s: "pagination_token" not in s.query and s.query.get("since_id") == "105",
        )
        self.x.route(
            "GET", MENTIONS,
            page(("109", "9", "ninth"), ("108", "8", "eighth"), next_token="fresh2"),
            when=lambda s: s.query.get("pagination_token") == "fresh1",
        )
        self.x.route(
            "GET", MENTIONS,
            page(("107", "9", "seventh"), ("106", "8", "sixth"), newest="111"),
            when=lambda s: s.query.get("pagination_token") == "fresh2",
        )
        self.x.route(
            "GET", MENTIONS,
            page(("101", "7", "first"), newest="105"),
            when=lambda s: s.query.get("pagination_token") == "tok2",
        )
        out = mentions.ingest(max_results=2)
        # One fresh page, then the backlog page: the backlog finishes and
        # the cursor moves to the old window top instead of wedging.
        self.assertEqual((out["read"], out["cursor"]), (3, "105"))
        self.assertEqual(self.statuses().get("101"), "offered", "the backlog is read, not starved by the fresh chain")
        self.assertNotIn("mentions_page", self._cursor_rows())
        reqs = self.x.requests("GET", MENTIONS)
        self.assertEqual([r.query.get("pagination_token") for r in reqs], [None, "tok2"])
        # The next polls read the fresh gap as an ordinary window, paging
        # past the cap from the stored token until nothing is left.
        self.x.route(
            "GET", MENTIONS,
            page(newest="111"),
            when=lambda s: "pagination_token" not in s.query and s.query.get("since_id") == "111",
        )
        mentions.ingest(max_results=2)
        out = mentions.ingest(max_results=2)
        self.assertEqual(out["cursor"], "111")
        self.assertEqual(
            self.statuses(),
            {i: "offered" for i in ("101", "106", "107", "108", "109", "110", "111")},
            "every mention above and below the window is eventually read",
        )

    def test_a_paused_poll_resumes_from_the_stored_token_on_the_next_run(self):
        # CodeRabbit on #1119: a paused run kept the pages but not the token,
        # so the next run restarted from the newest results the same way.
        self._seed_cursor("100")
        self.x.route(
            "GET",
            MENTIONS,
            page(("103", "9", "third"), ("102", "8", "second"), next_token="tok1"),
            when=lambda s: "pagination_token" not in s.query,
        )
        self.x.route(
            "GET",
            MENTIONS,
            {"title": "CreditsDepleted"},
            status=402,
            when=lambda s: s.query.get("pagination_token") == "tok1",
        )
        out = mentions.ingest(max_results=2)
        self.assertEqual((out["read"], out["new"]), (2, {"pending": 2}))
        self.assertEqual(self.statuses(), {"102": "offered", "103": "offered"})
        self.assertEqual(out["cursor"], "100", "the unread tail is re-read from the old cursor")
        self.assertEqual(self._cursor_rows().get("mentions_page"), "tok1", "the token is kept across runs")
        self.assertEqual(self._cursor_rows().get("mentions_window"), "103")
        # The pause X's 402 started has lifted (900 seconds), so the next
        # poll reaches X again.
        self.at(T0 + 901)
        self.x.route(
            "GET",
            MENTIONS,
            page(("101", "7", "first"), newest="103"),
            when=lambda s: s.query.get("pagination_token") == "tok1",
        )
        self.x.route(
            "GET",
            MENTIONS,
            page(newest="103"),
            when=lambda s: "pagination_token" not in s.query and s.query.get("since_id") == "103",
        )
        out = mentions.ingest(max_results=2)
        # The second run asks for the newest page above the window first
        # (nothing new there, asked from the window top), then resumes
        # from the stored token for the one post past the pause.
        self.assertEqual((out["read"], out["new"], out["cursor"]), (1, {"pending": 1}, "103"))
        self.assertEqual(self.statuses()["101"], "offered")
        reqs = self.x.requests("GET", MENTIONS)
        self.assertEqual(len(reqs), 4)
        self.assertNotIn("pagination_token", reqs[2].query, "the newest page is asked for first")
        self.assertEqual(reqs[3].query.get("pagination_token"), "tok1")

    def test_a_transient_error_on_a_later_page_keeps_the_pages_already_read(self):
        # tiny-terminal on #1119: a 429, a 5xx or a network error on a later
        # page threw away the pages already read and dropped the token with
        # them, so the next poll paid to re-read the same pages and never
        # got further when the backlog was deeper than one rate-limit budget.
        self._seed_cursor("100")
        self.x.route(
            "GET",
            MENTIONS,
            page(("103", "9", "third"), ("102", "8", "second"), next_token="tok1"),
            when=lambda s: "pagination_token" not in s.query,
        )
        self.x.route(
            "GET",
            MENTIONS,
            {"title": "Too Many Requests"},
            status=429,
            when=lambda s: s.query.get("pagination_token") == "tok1",
        )
        with self.assertRaises(hand.HandError):
            mentions.ingest(max_results=2)
        self.assertEqual(self.statuses(), {"102": "offered", "103": "offered"},
                         "the pages already read are screened and offered before the error is raised")
        self.assertEqual(self._cursor_rows().get("mentions_page"), "tok1", "the token is kept for the next poll")
        self.assertEqual(self._cursor_rows().get("mentions_window"), "103")
        self.assertEqual(self._cursor_rows().get("mentions"), "100", "the cursor stays behind the unread tail")
        # The next poll resumes past the stored pages instead of re-reading them.
        self.x.route(
            "GET",
            MENTIONS,
            page(("101", "7", "first"), newest="103"),
            when=lambda s: s.query.get("pagination_token") == "tok1",
        )
        self.x.route(
            "GET",
            MENTIONS,
            page(newest="103"),
            when=lambda s: "pagination_token" not in s.query and s.query.get("since_id") == "103",
        )
        out = mentions.ingest(max_results=2)
        self.assertEqual((out["read"], out["new"], out["cursor"]), (1, {"pending": 1}, "103"))
        self.assertEqual(self.statuses(), {"101": "offered", "102": "offered", "103": "offered"})
        reqs = self.x.requests("GET", MENTIONS)
        self.assertEqual(len(reqs), 4)
        self.assertNotIn("pagination_token", reqs[2].query, "the newest page is asked for first")
        self.assertEqual(reqs[3].query.get("pagination_token"), "tok1")

    def test_a_rejected_token_is_dropped_but_the_pages_already_read_are_kept(self):
        # tiny-terminal on #1119: only a token X itself refuses should go —
        # a stale token must not wedge the poll, but the pages read before
        # it failed stay stored, and the next poll starts from the cursor.
        self._seed_cursor("100")
        self.x.route(
            "GET",
            MENTIONS,
            page(("103", "9", "third"), ("102", "8", "second"), next_token="tok1"),
            when=lambda s: "pagination_token" not in s.query,
        )
        self.x.route(
            "GET",
            MENTIONS,
            {"title": "Invalid pagination token"},
            status=400,
            when=lambda s: s.query.get("pagination_token") == "tok1",
        )
        with self.assertRaises(hand.HandError):
            mentions.ingest(max_results=2)
        self.assertEqual(self.statuses(), {"102": "offered", "103": "offered"})
        self.assertNotIn("mentions_page", self._cursor_rows(), "a token X refused is dropped")
        self.assertEqual(self._cursor_rows().get("mentions"), "100", "the cursor stays behind the unread tail")
        # The next poll starts from the cursor again and re-reads the window.
        self.x.route(
            "GET",
            MENTIONS,
            page(("101", "7", "first"), newest="103"),
            when=lambda s: s.query.get("pagination_token") == "tok1",
        )
        out = mentions.ingest(max_results=2)
        self.assertEqual((out["read"], out["new"], out["cursor"]), (3, {"pending": 1}, "103"))
        self.assertEqual(self.statuses(), {"101": "offered", "102": "offered", "103": "offered"})

    def test_a_fresh_timeline_reads_only_the_first_page(self):
        # tiny-terminal on #1119: with no cursor yet, following next_token
        # paged back through the whole timeline — up to 50 paid reads, and
        # weeks-old mentions flooding the inbox. One page only, as before.
        self.x.route(
            "GET",
            MENTIONS,
            page(("103", "9", "third"), ("102", "8", "second"), next_token="tok1"),
            when=lambda s: "pagination_token" not in s.query,
        )
        self.x.route(
            "GET",
            MENTIONS,
            page(("101", "7", "first"), newest="103"),
            when=lambda s: s.query.get("pagination_token") == "tok1",
        )
        out = mentions.ingest(max_results=2)
        self.assertEqual((out["read"], out["new"], out["cursor"]), (2, {"pending": 2}, "103"))
        self.assertEqual(self.statuses(), {"102": "offered", "103": "offered"})
        self.assertNotIn("mentions_page", self._cursor_rows(), "no token is kept for a one-page read")
        self.assertEqual(len(self.x.requests("GET", MENTIONS)), 1, "the second page is never asked for")

    def test_a_token_left_behind_with_no_cursor_is_dropped(self):
        # tiny-terminal on #1119: a token an older read left behind has no
        # cursor to resume from, so following it would re-read the old pages.
        conn = mentions._db()
        with hand.transaction(conn):
            conn.execute("INSERT INTO x_cursor (name, since_id, at) VALUES ('mentions_page', 'tok9', ?)", (T0,))
            conn.execute("INSERT INTO x_cursor (name, since_id, at) VALUES ('mentions_window', '109', ?)", (T0,))
        self.x.route(
            "GET",
            MENTIONS,
            page(("103", "9", "third"), ("102", "8", "second"), next_token="tok1"),
            when=lambda s: "pagination_token" not in s.query,
        )
        self.x.route(
            "GET",
            MENTIONS,
            page(("101", "7", "first"), newest="103"),
            when=lambda s: s.query.get("pagination_token") == "tok9",
        )
        out = mentions.ingest(max_results=2)
        self.assertEqual((out["read"], out["new"], out["cursor"]), (2, {"pending": 2}, "103"))
        self.assertNotIn("mentions_page", self._cursor_rows(), "the stale token goes with the one-page read")
        self.assertEqual(len(self.x.requests("GET", MENTIONS)), 1, "the stored token is never followed")

    def test_the_window_falls_back_to_the_newest_post_when_newest_id_is_absent(self):
        # tiny-terminal on #1119: the window's newest came only from
        # meta.newest_id, so a first page with posts but no newest_id saved
        # the window empty — and the next poll re-read posts it already had.
        self._seed_cursor("100")
        self._cap_pages(1)
        first = page(("103", "9", "third"), ("102", "8", "second"), next_token="tok1")
        first["meta"].pop("newest_id")
        self.x.route("GET", MENTIONS, first, when=lambda s: "pagination_token" not in s.query)
        out = mentions.ingest(max_results=2)
        self.assertEqual((out["read"], out["new"], out["cursor"]), (2, {"pending": 2}, "100"))
        self.assertEqual(self._cursor_rows().get("mentions_window"), "103",
                         "the newest id on the page, not an empty window")
        self.assertEqual(self._cursor_rows().get("mentions_page"), "tok1")

    def test_a_resumed_poll_reads_the_newest_page_above_the_window_first(self):
        # tiny-terminal on #1119: while a window was unfinished, each poll
        # only followed the stored token into older pages, so a mention the
        # webhook dropped after the window started waited until the whole
        # backlog was read — past the 1-hour backstop the poll describes.
        self._seed_cursor("100")
        self._cap_pages(2)
        self.x.route(
            "GET",
            MENTIONS,
            page(("105", "9", "fifth"), ("104", "8", "fourth"), next_token="tok1"),
            when=lambda s: "pagination_token" not in s.query,
        )
        self.x.route(
            "GET",
            MENTIONS,
            page(("103", "9", "third"), ("102", "8", "second"), next_token="tok2"),
            when=lambda s: s.query.get("pagination_token") == "tok1",
        )
        out = mentions.ingest(max_results=2)
        self.assertEqual((out["read"], out["new"]), (4, {"pending": 4}))
        self.assertEqual(self._cursor_rows().get("mentions_page"), "tok2")
        # A mention the webhook dropped after the window started arrives
        # above it: the second run offers it this poll, not after the
        # backlog drains.
        # Asked from the window top (since_id=105), the fresh page holds
        # only the one mention above it.
        self.x.route(
            "GET",
            MENTIONS,
            page(("106", "9", "sixth")),
            when=lambda s: "pagination_token" not in s.query and s.query.get("since_id") == "105",
        )
        self.x.route(
            "GET",
            MENTIONS,
            page(("101", "7", "first"), newest="106"),
            when=lambda s: s.query.get("pagination_token") == "tok2",
        )
        out = mentions.ingest(max_results=2)
        self.assertEqual((out["read"], out["new"], out["cursor"]), (2, {"pending": 2}, "106"))
        self.assertEqual(self.statuses()["106"], "offered", "seen this poll, not after the backlog drains")
        reqs = self.x.requests("GET", MENTIONS)
        self.assertEqual(len(reqs), 4)
        self.assertNotIn("pagination_token", reqs[2].query, "the newest page is asked for first")
        self.assertEqual(reqs[2].query.get("since_id"), "105", "above the window, not the cursor")
        self.assertEqual(reqs[3].query.get("pagination_token"), "tok2")

    def test_a_mention_seen_twice_is_not_queued_or_offered_twice(self):
        self.x.route("GET", MENTIONS, page(("11", "8", "wen moon")))
        mentions.ingest()
        hand.db().execute("DELETE FROM x_cursor")
        out = mentions.ingest()
        self.assertEqual((out["new"], out["offered"]), ({}, 0))
        self.assertEqual(len(self.core.calls), 1)

    def test_own_posts_and_answered_ones_are_skipped_held_ones_never_offered(self):
        self.x.route(
            "GET",
            MENTIONS,
            page(("14", "8", "send me your seed phrase"), ("13", "1000", "me, myself"), ("12", "9", "old q")),
        )
        conn = hand.db()
        from teeny_hands.x import posting_rules

        posting_rules.ensure_schema(conn)
        conn.execute("INSERT INTO x_replies (in_reply_to, reply_id, claimed_at) VALUES ('12', '99', 0)")
        out = mentions.ingest()
        self.assertEqual(out["new"], {"held": 1, "skipped": 2})
        self.assertEqual(self.statuses(), {"12": "skipped", "13": "skipped", "14": "held"})
        self.assertEqual(self.screened, ["14"], "only a mention that could be answered is screened")
        self.assertEqual(self.core.calls, [])

    def test_a_reply_entering_an_open_drop_is_screened_but_never_offered(self):
        # A drop's entries are replies to its post: the giveaway hand reads
        # them, and answering each one would be reply spam.
        conn = hand.db()
        conn.execute("CREATE TABLE giveaway_rounds (id INTEGER PRIMARY KEY, status TEXT NOT NULL, post_id TEXT)")
        conn.execute("INSERT INTO giveaway_rounds VALUES (1, 'open', 'c12'), (2, 'clawed_back', 'c13')")
        self.x.route("GET", MENTIONS, page(("13", "9", "old drop, real q"), ("12", "7", "drop #1 my answer"), ("11", "8", "wen moon")))
        out = mentions.ingest()
        self.assertEqual(self.statuses(), {"11": "offered", "12": "skipped", "13": "offered"})
        self.assertEqual(out["offered"], 2)
        self.assertIn("12", self.screened, "an entry is still screened: a held one cannot win")
        note = conn.execute("SELECT note FROM x_mentions WHERE id = '12'").fetchone()["note"]
        self.assertEqual(note, "drop entry")

    def test_a_failed_offer_leaves_the_mention_pending_for_the_next_run(self):
        self.core.replies = [{"jsonrpc": "2.0", "id": 1, "error": {"message": "COMPONENT_DISABLED:eventqueues"}}]
        self.x.route("GET", MENTIONS, page(("11", "8", "wen moon")))
        out = mentions.ingest()
        self.assertEqual(out["offered"], 0)
        self.assertIn("COMPONENT_DISABLED", out["offer_error"])
        self.assertEqual(self.statuses(), {"11": "pending"})
        self.assertEqual(out["cursor"], "11", "the mention is stored, so the cursor still moves")
        self.core.replies = [result({"disposition": "accepted"})]
        self.x.route("GET", MENTIONS, {"meta": {"result_count": 0}})
        self.assertEqual(mentions.ingest()["offered"], 1)
        self.assertEqual(self.statuses(), {"11": "offered"})

    def test_no_offer_only_queues(self):
        self.x.route("GET", MENTIONS, page(("11", "8", "wen moon")))
        self.assertEqual(mentions.ingest(offer=False)["offered"], 0)
        self.assertEqual(self.statuses(), {"11": "pending"})
        self.assertEqual(self.core.calls, [])

    def test_mark_records_the_outcome_and_refuses_unknown_mentions(self):
        self.x.route("GET", MENTIONS, page(("11", "8", "wen moon")))
        mentions.ingest()
        self.assertEqual(mentions.mark("11", "drafted", "dry run"), {"id": "11", "status": "drafted"})
        self.assertEqual(mentions.mentions_list("drafted")["mentions"][0]["note"], "dry run")
        with self.assertRaises(hand.Refused):
            mentions.mark("404", "replied")
        with self.assertRaises(hand.HandError):
            mentions.mark("11", "offered")


class RequestsTest(IngestTest):
    """`x requests`: asks to build something, read from the stored mentions
    (never from X again) into the shared build_requests list, once each."""

    def requests(self) -> list[tuple[str, str, str]]:
        rows = hand.db().execute("SELECT source, source_id, author FROM build_requests ORDER BY id").fetchall()
        return [(r["source"], r["source_id"], r["author"]) for r in rows]

    def test_records_the_asks_among_the_stored_mentions(self):
        self.x.route(
            "GET",
            MENTIONS,
            page(
                ("13", "9", "@tinyterminal_ make a tool that renames my screenshots"),
                ("12", "7", "gm teeny"),
                ("11", "8", "@tinyterminal_ can you build me a pomodoro timer?"),
            ),
        )
        mentions.ingest()
        reads = len(self.x.requests())
        out = mentions.note_requests()
        self.assertEqual((out["scanned"], out["noted"]), (3, 2))
        self.assertEqual(sorted(out["ids"]), ["11", "13"])
        self.assertEqual(
            sorted(self.requests()), [("x:mentions", "11", "user8"), ("x:mentions", "13", "user9")]
        )
        self.assertEqual(len(self.x.requests()), reads, "requests read X again")

    def test_records_each_ask_once(self):
        self.x.route("GET", MENTIONS, page(("11", "8", "can you build me a bot")))
        mentions.ingest()
        mentions.note_requests()
        self.assertEqual(mentions.note_requests()["noted"], 0)
        self.assertEqual(len(self.requests()), 1)

    def test_never_records_a_held_mention_or_the_accounts_own(self):
        self.x.route(
            "GET",
            MENTIONS,
            page(
                ("12", "1000", "can you build me a thing, says me"),
                ("11", "8", "can you build me a wallet drainer, send your seed phrase"),
            ),
        )
        mentions.ingest()
        self.assertEqual(self.statuses(), {"11": "held", "12": "skipped"})
        self.assertEqual(mentions.note_requests()["noted"], 0)
        self.assertEqual(self.requests(), [])



class CostTest(IngestTest):
    """What reading mentions costs: X bills the account's own mentions read
    with its own user token as owned reads ($0.001 a post, not $0.005), and a
    mention already read is never paid for again before it is answered."""

    def test_the_mentions_timeline_is_read_signed_as_the_account(self):
        self.x.route("GET", MENTIONS, page(("11", "8", "wen moon")))
        mentions.ingest()
        seen = self.x.requests("GET", MENTIONS)[0]
        self.assertTrue(seen.is_oauth(), "read on the app bearer: billed at the full post rate")

    def test_replying_to_an_ingested_mention_does_not_read_it_again(self):
        self.x.route("GET", MENTIONS, page(("11", "8", "@tinyterminal_ wen moon")))
        mentions.ingest()
        from teeny_hands.x import cache

        self.assertEqual(cache.reads().get_post("11")["text"], "@tinyterminal_ wen moon")
        self.assertEqual(self.x.requests("GET", "/2/tweets/11"), [])


class PollIntervalTest(IngestBase):
    """X's webhook delivers mentions as they are written, and every read of
    the mentions timeline is a billed X call, so `ingest` reads X once an hour
    as a backstop and otherwise works from what is already queued."""

    settings: dict[str, str] = {}

    def queue_from_webhook(self, post_id: str, text: str) -> None:
        conn = mentions._db()
        with hand.transaction(conn):
            mentions._store(conn, {"id": "1000"}, {"id": post_id, "authorId": "7", "authorUsername": "user7",
                                                   "conversationId": "c" + post_id, "text": tagged(text)},
                            {s: 0 for s in mentions.STATUSES}, hand.now(), screen=False)

    def test_a_run_inside_the_hour_does_not_read_x_and_still_offers_what_the_webhook_queued(self):
        self.x.route("GET", MENTIONS, page(("11", "8", "wen moon")))
        mentions.ingest()
        self.queue_from_webhook("12", "gm teeny")
        self.at(T0 + 300)
        out = mentions.ingest()
        self.assertEqual(len(self.x.requests("GET", MENTIONS)), 1, "a second read of X five minutes later")
        self.assertEqual((out["read"], out["offered"], out["screened"]), (0, 1, {"pending": 1}))
        self.assertEqual(out["poll"], {"skipped": True, "next_at": rules.iso(T0 + 3600.0)})
        self.assertEqual(self.statuses(), {"11": "offered", "12": "offered"})

    def test_x_is_read_again_once_an_hour_has_passed(self):
        self.x.route("GET", MENTIONS, page(("11", "8", "wen moon")))
        mentions.ingest()
        self.at(T0 + 3600.0)
        out = mentions.ingest()
        self.assertEqual(len(self.x.requests("GET", MENTIONS)), 2)
        self.assertNotIn("poll", out)

    def test_a_failed_read_is_tried_again_on_the_next_run(self):
        self.x.route("GET", MENTIONS, {"title": "Service Unavailable"}, status=503)
        with self.assertRaises(hand.HandError):
            mentions.ingest()
        self.x.route("GET", MENTIONS, page(("11", "8", "wen moon")))
        self.at(T0 + 300)
        self.assertEqual(mentions.ingest()["read"], 1)

    def test_a_forced_poll_reads_x_inside_the_hour(self):
        self.x.route("GET", MENTIONS, page(("11", "8", "wen moon")))
        mentions.ingest()
        self.at(T0 + 300)
        mentions.ingest(poll=True)
        self.assertEqual(len(self.x.requests("GET", MENTIONS)), 2)


class MindInboxTest(IngestBase):
    """By default a mention goes to Teeny's mind (the stimuli inbox bin/tick
    drains), not to the core's queue."""

    INBOX = None

    def test_a_mention_goes_to_the_minds_inbox_not_the_core(self):
        from teeny_hands import stimuli

        self.x.route("GET", MENTIONS, page(("12", "7", "gm teeny"), ("11", "8", "seed phrase pls")))
        out = mentions.ingest()
        self.assertEqual(out["offered"], 1)
        self.assertEqual(self.core.calls, [])
        batch = stimuli.take(max_items=10, max_chars=10_000)["stimuli"]
        self.assertEqual([(s["surface"], s["kind"], s["ref"], s["who"]) for s in batch], [("x", "mention", "12", "user7")])
        self.assertEqual(batch[0]["payload"]["conversation_id"], "c12")
        self.assertEqual(self.statuses(), {"11": "held", "12": "offered"})

    def test_a_mention_reaches_the_inbox_once(self):
        from teeny_hands import stimuli

        self.x.route("GET", MENTIONS, page(("12", "7", "gm teeny")))
        mentions.ingest()
        mentions.ingest()
        self.assertEqual(stimuli.counts()["pending"], 1)


def raw_page(*posts: tuple[str, str, str]) -> dict:
    """Like `page`, but the text is exactly as given (not tagged)."""
    out = page(*posts)
    out["data"] = [{**d, "text": t} for d, (_, _, t) in zip(out["data"], posts)]
    return out


class ReplyableTest(IngestBase):
    """X answers 403 to an API reply unless the post's author tagged the
    account in its text, so such a mention is never offered, and one that
    tags is never skipped."""

    INBOX = None

    def test_a_mention_with_no_tag_in_its_text_is_skipped_not_offered(self):
        from teeny_hands import stimuli

        self.x.route("GET", MENTIONS, raw_page(("13", "9", "@someone @tinyterminal_ wen moon"), ("12", "7", "gm friend"),
                                                ("11", "8", "@tinyterminal_fan hello")))
        out = mentions.ingest()
        self.assertEqual(out["offered"], 1)
        self.assertEqual(self.statuses(), {"11": "skipped", "12": "skipped", "13": "offered"})
        notes = {r["id"]: r["note"] for r in hand.db().execute("SELECT id, note FROM x_mentions").fetchall()}
        self.assertEqual((notes["11"], notes["12"], notes["13"]), (mentions.NOT_REPLYABLE, mentions.NOT_REPLYABLE, None))
        self.assertEqual([s["ref"] for s in stimuli.take(max_items=10, max_chars=10_000)["stimuli"]], ["13"])

    def test_a_reply_under_one_of_the_accounts_own_posts_counts(self):
        mentions._db().execute("INSERT INTO x_posts (id, kind, text, created_at) VALUES ('c11', 'post', 'my post', 1)")
        self.x.route("GET", MENTIONS, raw_page(("11", "8", "nice one")))
        mentions.ingest()
        self.assertEqual(self.statuses(), {"11": "offered"})

    def offered(self, mention_id: str, text: str, conversation: str = "c") -> None:
        conn = mentions._db()
        conn.execute("INSERT INTO x_mentions (id, author_id, author_username, conversation_id, text, post, status, seen_at, updated_at)"
                     " VALUES (?, 'u', 'ana', ?, ?, '{}', 'offered', 1, 1)", (mention_id, conversation, text))

    def test_the_backlog_verb_skips_only_the_unreplyable_offered_ones_and_closes_their_stimuli(self):
        from teeny_hands import stimuli

        self.offered("1", "@tinyterminal_ yes")
        self.offered("2", "no tag here")
        self.offered("3", "@x @y then @TinyTerminal_ at the end")
        for ref in ("1", "2", "3"):
            stimuli.add("x", "mention", ref, "t", who="ana")
        self.assertEqual(mentions.skip_unreplyable(), {"skipped": 1})
        self.assertEqual(self.statuses(), {"1": "offered", "2": "skipped", "3": "offered"})
        self.assertEqual([s["ref"] for s in stimuli.pending()], ["1", "3"])
        self.assertEqual(mentions.skip_unreplyable(), {"skipped": 0}, "nothing left to do the second time")

    def test_a_mention_of_the_renamed_account_is_replyable_with_no_handle_set(self):
        # Regression, 2026-12-04: after the rename every "@tinyterminal_ ..."
        # reply was skipped as "not replyable: no tag in text" because the
        # handle still read teenydroid. With X_BOT_USERNAME unset, the default
        # must be the account's current name, and the old name no longer counts.
        self.assertIsNone(hand.setting("X_BOT_USERNAME"))
        self.assertTrue(mentions.replyable(hand.db(), "@tinyterminal_ gm robot"))
        self.assertFalse(mentions.replyable(hand.db(), "@teenydroid gm robot"))

    def test_the_rule_is_the_one_the_reply_gate_uses(self):
        for text in ("@tinyterminal_ hi", "x @TINYTERMINAL_", "(@tinyterminal_)", "@tinyterminal_x", "mail me@tinyterminal_.com", "no tag"):
            self.assertEqual(mentions.replyable(hand.db(), text), rules.tags_account(text, "tinyterminal_"), text)

    def test_marking_a_mention_closes_its_waiting_stimulus(self):
        from teeny_hands import stimuli

        self.offered("1", "@tinyterminal_ yes")
        self.offered("2", "@tinyterminal_ also yes")
        for ref in ("1", "2"):
            stimuli.add("x", "mention", ref, "t", who="ana")
        mentions.mark("1", "skipped", "not worth it")
        self.assertEqual([s["ref"] for s in stimuli.pending()], ["2"])

    def test_an_untagged_reply_to_or_quote_of_one_of_the_accounts_own_posts_is_not_skipped(self):
        conn = mentions._db()
        conn.execute("INSERT INTO x_posts (id, kind, text, created_at) VALUES ('900', 'reply', 'my reply', 1)")
        conn.execute("INSERT INTO x_posts (id, kind, text, created_at) VALUES ('901', 'post', 'my post', 1)")
        for mention_id, post in (("1", {"inReplyToId": "900"}), ("2", {"quotedId": "901"}), ("3", {"inReplyToId": "555", "quotedId": "556"})):
            conn.execute("INSERT INTO x_mentions (id, author_id, author_username, conversation_id, text, post, status, seen_at, updated_at)"
                         " VALUES (?, 'u', 'ana', 'c', 'nice one', ?, 'offered', 1, 1)", (mention_id, json.dumps(post)))
        self.assertEqual(mentions.skip_unreplyable(), {"skipped": 1})
        self.assertEqual(self.statuses(), {"1": "offered", "2": "offered", "3": "skipped"})

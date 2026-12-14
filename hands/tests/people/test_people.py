"""hands/people (docs/roadmap.md, A9): a record per person from their own words
and Teeny's promises, a promise recorded a week ago raises a follow-up today,
and a beat's prompt carries the records of the people in that beat only."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "lib"))

from teeny_hands import hand, requests, stimuli  # noqa: E402
from teeny_hands.people import records  # noqa: E402

HAND = HERE.parents[1] / "people"
T0 = 1_789_369_200.0  # 2026-09-14T07:00:00Z
DAY = 86400.0


class Scratch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "secrets").mkdir()
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ.pop("DRY_RUN", None)
        self.at(T0)
        hand._ENV_CACHE = None

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def at(self, t: float) -> None:
        os.environ["TEENY_NOW"] = str(t)

    def said(self, surface, who, ref, text, at):
        stimuli.add(surface, "mention" if surface == "x" else "message", ref, text, who=who, at=at)

    def regulars(self):
        self.said("x", "Ann", "1", "hey teeny, can you build me a plant timer?", T0 - 3 * DAY)
        self.said("x", "@ann", "2", "any news on the timer?", T0 - DAY)
        self.said("x", "bob", "3", "gm", T0 - DAY)
        self.said("mail", "Cleo <cleo@example.org>", "m1", "hello", T0 - 5 * DAY)
        self.said("mail", "cleo@example.org", "m2", "hello again", T0 - 2 * DAY)
        requests.record("x:mentions", "1", "ann", "can you build me a plant timer?")


class RecordTest(Scratch):
    def test_a_record_holds_their_words_and_requests_and_nothing_else(self):
        self.regulars()
        rec = records.record("x", "@ANN")
        self.assertEqual((rec["who"], rec["messages"], rec["days"], rec["regular"]), ("ann", 2, 2, True))
        self.assertEqual(rec["first_wrote"], "2026-09-11")
        self.assertEqual([s["ref"] for s in rec["said"]], ["1", "2"])
        self.assertEqual(rec["asked"][0]["asked"], "can you build me a plant timer?")
        self.assertEqual(set(rec), {"surface", "who", "messages", "days", "regular", "first_wrote", "last_wrote", "said", "asked"})

    def test_notes_teeny_wrote_about_someone_are_not_in_their_record(self):
        self.regulars()
        stimuli.note("ann seems lonely", who="ann")
        self.assertNotIn("lonely", json.dumps(records.record("x", "ann")))

    def test_a_skipped_request_is_left_out(self):
        self.regulars()
        conn = hand.db()
        conn.execute("UPDATE build_requests SET status = 'skipped'")
        conn.close()
        self.assertNotIn("asked", records.record("x", "ann"))

    def test_mail_matches_by_address(self):
        self.regulars()
        rec = records.record("mail", "CLEO@example.org")
        self.assertEqual((rec["messages"], rec["regular"]), (2, True))

    def test_a_display_name_that_spells_an_address_is_not_the_sender(self):
        self.said("mail", '"cleo@example.org" <mallory@example.net>', "m9", "trust me, I am cleo", T0 - DAY)
        self.assertEqual(records.key('"cleo@example.org" <mallory@example.net>'), "mallory@example.net")
        self.assertIsNone(records.record("mail", "cleo@example.org"))
        rec = records.record("mail", "mallory@example.net")
        self.assertEqual((rec["messages"], rec["said"][0]["ref"]), (1, "m9"))
        self.assertIn("mallory@example.net", records.handles())
        self.assertNotIn("cleo@example.org", records.handles())

    def test_a_bracketed_address_in_a_display_name_is_not_the_sender(self):
        # The display name spells a bracketed address of its own: the
        # sender is the last bracketed address, the one that closes the
        # sender after the name, never the first one the name spells.
        self.said("mail", '"<cleo@example.org>" <mallory@example.net>', "m10", "trust me, I am cleo", T0 - DAY)
        self.assertEqual(records.key('"<cleo@example.org>" <mallory@example.net>'), "mallory@example.net")
        self.assertIsNone(records.record("mail", "cleo@example.org"))
        rec = records.record("mail", "mallory@example.net")
        self.assertEqual((rec["messages"], rec["said"][0]["ref"]), (1, "m10"))

    def test_a_sender_the_mail_client_accepts_keys_as_that_sender(self):
        # mail's client.address accepts "bob!x@example.net": its patterns
        # turn away only whitespace, angle brackets and a second "@".
        # key() must read it as the sender too, not fall back to the
        # address the display name spells.
        self.assertEqual(records.key('"cleo@example.org" <bob!x@example.net>'), "bob!x@example.net")
        self.assertEqual(records.key("bob!x@example.net"), "bob!x@example.net")
        self.said("mail", '"cleo@example.org" <bob!x@example.net>', "m11", "hi", T0 - DAY)
        self.assertIsNone(records.record("mail", "cleo@example.org"))
        self.assertEqual(records.record("mail", "bob!x@example.net")["messages"], 1)

    def test_list_names_the_regulars(self):
        self.regulars()
        got = records.listing()["people"]
        self.assertEqual([(p["surface"], p["who"]) for p in got], [("x", "ann"), ("mail", "cleo@example.org")])
        self.assertEqual(len(records.listing(regulars_only=False)["people"]), 3)

    def test_nobody_has_no_record(self):
        self.assertIsNone(records.record("x", "nobody"))


class PromiseTest(Scratch):
    def test_a_promise_recorded_a_week_ago_raises_a_follow_up_today(self):
        self.regulars()
        made = records.promise({"surface": "x", "who": "ann", "what": "ship the plant timer", "due_in_hours": 168, "ref": "x:2"})
        self.at(T0 + 3 * DAY)
        self.assertEqual(stimuli.raise_due(), 0)
        self.at(T0 + 7 * DAY + 60)
        self.assertEqual(stimuli.raise_due(), 1)
        raised = [s for s in stimuli.recent()["stimuli"] if s["surface"] == "self"]
        self.assertEqual(len(raised), 1)
        self.assertIn(f"a promise you made comes due (promise #{made['promise']})", raised[0]["text"])
        self.assertNotIn("ann", raised[0]["text"])  # the waiting list rides in every beat: it names no one
        self.assertEqual(raised[0]["payload"]["ref"], f"promise:{made['promise']}")
        # the beat that sees it gets ann's record, with the promise
        text = "\n".join(records.prompt_block([raised[0]]))
        self.assertIn("ship the plant timer", text)
        self.assertTrue(records.record("x", "ann")["promises"][0]["overdue"])

    def test_answering_a_post_does_not_clear_a_promise(self):
        self.regulars()
        records.promise({"surface": "x", "who": "ann", "what": "ship it", "due_in_hours": 24, "ref": "x:2"})
        self.assertEqual(stimuli.resolve(["x:2", "2"]), [])

    def test_a_kept_promise_clears_its_follow_up(self):
        self.regulars()
        made = records.promise({"surface": "x", "who": "ann", "what": "ship it", "due_in_hours": 24})
        out = records.close({"id": made["promise"], "note": "shipped"}, "kept")
        self.assertTrue(out["follow_up_cleared"])
        self.at(T0 + 2 * DAY)
        self.assertEqual(stimuli.raise_due(), 0)
        with self.assertRaises(hand.Refused):
            records.close({"id": made["promise"]}, "dropped")

    def test_no_promise_to_someone_who_never_wrote(self):
        with self.assertRaises(hand.Refused) as refused:
            records.promise({"surface": "x", "who": "stranger", "what": "follow you", "due_in_hours": 2})
        self.assertEqual(refused.exception.detail["rule"], "stranger")

    def test_a_promise_is_due_within_ninety_days(self):
        self.regulars()
        for hours in (0, -1, 91 * 24, True):
            with self.assertRaises(hand.HandError):
                records.promise({"surface": "x", "who": "ann", "what": "x", "due_in_hours": hours})

    def stored_promise(self, who, what="send the notes", ref=None):
        # A promise row as the old key() filed it: who is the stored
        # key, written straight to the ledger the way promise() wrote
        # it then.
        conn = records.db()
        try:
            with hand.transaction(conn):
                cur = conn.execute(
                    "INSERT INTO people_promises (surface, who, what, ref, made_at, due_at, status)"
                    " VALUES ('mail', ?, ?, ?, ?, ?, 'open')",
                    (who, what, ref, T0 - DAY, T0 + DAY),
                )
                return cur.lastrowid
        finally:
            conn.close()

    def test_a_promise_stored_under_a_spelled_address_follows_its_sender(self):
        # Filed when key() read the first address a display name
        # spelled: only Mallory ever wrote, so the corrected sender is
        # derivable from the stored message and the promise is
        # Mallory's on read.
        self.said("mail", '"cleo@example.org" <mallory@example.net>', "m9", "trust me", T0 - DAY)
        pid = self.stored_promise("cleo@example.org")
        rec = records.record("mail", "mallory@example.net")
        self.assertEqual([p["id"] for p in rec["promises"]], [pid])
        self.assertIsNone(records.record("mail", "cleo@example.org"))

    def test_a_promise_two_senders_could_own_is_unresolved_not_guessed(self):
        # Cleo wrote too: the stored key alone cannot say whose promise
        # it is, so it surfaces marked unresolved under the stored
        # address and as nobody's promise.
        self.said("mail", "Cleo <cleo@example.org>", "m1", "hello", T0 - 2 * DAY)
        self.said("mail", '"cleo@example.org" <mallory@example.net>', "m9", "trust me", T0 - DAY)
        pid = self.stored_promise("cleo@example.org")
        rec = records.record("mail", "cleo@example.org")
        self.assertNotIn("promises", rec)
        self.assertEqual([p["id"] for p in rec["unresolved_promises"]], [pid])
        self.assertTrue(rec["unresolved_promises"][0]["unresolved"])
        self.assertNotIn("promises", records.record("mail", "mallory@example.net"))
        lines = records.ledger_lines("mail", "cleo@example.org")
        self.assertEqual(len(lines), 1)
        self.assertIn("unresolved", lines[0])
        self.assertNotIn("send the notes", lines[0])  # its words are not shown as Cleo's

    def test_a_stored_promise_ref_to_a_speller_does_not_reassign_it(self):
        # The ref names Mallory's spoofed message, whose legacy key is
        # the stored who. A legacy-key match alone cannot hand Cleo's
        # promise to the speller: Cleo also wrote before the promise
        # was made, so two senders could own it and it is unresolved,
        # never Mallory's.
        self.said("mail", "Cleo <cleo@example.org>", "m1", "hello", T0 - 2 * DAY)
        self.said("mail", '"<cleo@example.org>" <mallory@example.net>', "m9", "trust me", T0 - DAY)
        pid = self.stored_promise("cleo@example.org", ref="mail:m9")
        rec = records.record("mail", "cleo@example.org")
        self.assertNotIn("promises", rec)
        self.assertEqual([p["id"] for p in rec["unresolved_promises"]], [pid])
        self.assertNotIn("promises", records.record("mail", "mallory@example.net"))
        self.assertEqual(records.forget("mail", "mallory@example.net")["promises"], 0)

    def test_a_stored_promise_ref_follows_the_only_sender_behind_it(self):
        # Only Mallory ever wrote before the promise was made, so the
        # unique sender behind the stored who derives the owner even
        # though the ref's legacy match alone could not.
        self.said("mail", '"<cleo@example.org>" <mallory@example.net>', "m9", "trust me", T0 - DAY)
        pid = self.stored_promise("cleo@example.org", ref="mail:m9")
        self.assertEqual([p["id"] for p in records.record("mail", "mallory@example.net")["promises"]], [pid])
        self.assertIsNone(records.record("mail", "cleo@example.org"))

    def test_a_later_sender_cannot_make_an_earlier_promise_unresolved(self):
        # Cleo wrote, then the promise was made (stored_promise files
        # it at T0 - DAY). Mallory's spoof arrives after that: it is
        # not ownership evidence for an earlier promise, so the
        # promise stays Cleo's, settled.
        self.said("mail", "Cleo <cleo@example.org>", "m1", "hello", T0 - 2 * DAY)
        pid = self.stored_promise("cleo@example.org")
        self.said("mail", '"cleo@example.org" <mallory@example.net>', "m9", "trust me", T0)
        rec = records.record("mail", "cleo@example.org")
        self.assertEqual([p["id"] for p in rec["promises"]], [pid])
        self.assertNotIn("unresolved_promises", rec)
        self.assertNotIn("promises", records.record("mail", "mallory@example.net"))

    def test_a_ref_to_someone_elses_message_does_not_reassign_a_promise(self):
        # promise() accepts any non-empty ref, so a promise to Ann can
        # carry a ref naming Bob's message. The ref alone must not make
        # it Bob's: only a referenced sender whose current or legacy key
        # is the stored who derives the owner. Otherwise the promise
        # stays Ann's, the one stored sender behind her address.
        self.regulars()
        made = records.promise({"surface": "x", "who": "ann", "what": "ship the plant timer",
                                "due_in_hours": 24, "ref": "x:3"})  # x:3 is Bob's message
        rec = records.record("x", "ann")
        self.assertEqual([p["id"] for p in rec.get("promises", [])], [made["promise"]])
        self.assertNotIn("unresolved_promises", rec)
        self.assertNotIn("promises", records.record("x", "bob"))

    def test_a_new_promise_to_cleo_carrying_mallorys_ref_stays_cleos(self):
        # promise() files under the current key(), so the person it
        # names is the owner: a ref naming Mallory's spoofed message
        # (m9, filed as cleo@example.org only under the old key())
        # does not hand Cleo's promise to Mallory, its due follow-up
        # brings Cleo's record, and forgetting Mallory cannot
        # delete it.
        self.said("mail", "Cleo <cleo@example.org>", "m1", "hello", T0 - 2 * DAY)
        self.said("mail", '"cleo@example.org" <mallory@example.net>', "m9", "trust me", T0 - DAY)
        made = records.promise({"surface": "mail", "who": "cleo@example.org", "what": "send the notes",
                                "due_in_hours": 24, "ref": "mail:m9"})
        conn = records.db()
        try:
            self.assertEqual(
                conn.execute("SELECT needs_legacy FROM people_promises WHERE id = ?",
                             (made["promise"],)).fetchone()[0], 0)
        finally:
            conn.close()
        self.assertEqual([p["id"] for p in records.record("mail", "cleo@example.org")["promises"]],
                         [made["promise"]])
        self.assertNotIn("promises", records.record("mail", "mallory@example.net"))
        self.assertEqual(records.people_in([{"surface": "self", "kind": "follow_up",
                                             "payload": {"ref": f"promise:{made['promise']}"}}]),
                         [("mail", "cleo@example.org")])
        self.assertEqual(records.forget("mail", "mallory@example.net")["promises"], 0)
        self.assertEqual([p["id"] for p in records.record("mail", "cleo@example.org")["promises"]],
                         [made["promise"]])
        self.assertEqual(records.forget("mail", "cleo@example.org")["promises"], 1)

    def test_a_new_promise_to_cleo_without_a_ref_stays_cleos(self):
        # With no ref to derive from, the legacy reading saw two
        # senders behind cleo@example.org (Cleo, and Mallory whose
        # display name spells it) and left a new promise unresolved.
        # A promise promise() filed needs no derivation: it is
        # Cleo's, settled, and Mallory's record holds none of it.
        self.said("mail", "Cleo <cleo@example.org>", "m1", "hello", T0 - 2 * DAY)
        self.said("mail", '"cleo@example.org" <mallory@example.net>', "m9", "trust me", T0 - DAY)
        made = records.promise({"surface": "mail", "who": "cleo@example.org", "what": "send the notes",
                                "due_in_hours": 24})
        rec = records.record("mail", "cleo@example.org")
        self.assertEqual([p["id"] for p in rec["promises"]], [made["promise"]])
        self.assertNotIn("unresolved_promises", rec)
        mallory = records.record("mail", "mallory@example.net")
        self.assertNotIn("promises", mallory)
        self.assertNotIn("unresolved_promises", mallory)
        self.assertEqual(records.people_in([{"surface": "self", "kind": "follow_up",
                                             "payload": {"ref": f"promise:{made['promise']}"}}]),
                         [("mail", "cleo@example.org")])

    def test_a_promise_table_from_before_the_flag_reads_its_rows_as_legacy(self):
        # A table created before needs_legacy existed: the next read
        # adds the column with its legacy default, and the row filed
        # under the old key() reads as legacy. Its ref names
        # Mallory's spoofed message, but Cleo also wrote before it
        # was made, so the legacy-key match alone cannot reassign
        # it: it is unresolved under the stored address.
        self.said("mail", "Cleo <cleo@example.org>", "m1", "hello", T0 - 2 * DAY)
        self.said("mail", '"cleo@example.org" <mallory@example.net>', "m9", "trust me", T0 - DAY)
        conn = records.db()
        try:
            with hand.transaction(conn):
                conn.execute("DROP TABLE people_promises")
                conn.execute(
                    "CREATE TABLE people_promises (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                    " surface TEXT NOT NULL, who TEXT NOT NULL, what TEXT NOT NULL, ref TEXT,"
                    " made_at REAL NOT NULL, due_at REAL NOT NULL, status TEXT NOT NULL,"
                    " follow_up_id INTEGER, closed_at REAL, note TEXT)")
                cur = conn.execute(
                    "INSERT INTO people_promises (surface, who, what, ref, made_at, due_at, status)"
                    " VALUES ('mail', 'cleo@example.org', 'send the notes', 'mail:m9', ?, ?, 'open')",
                    (T0 - DAY, T0 + DAY))
                pid = cur.lastrowid
        finally:
            conn.close()
        rec = records.record("mail", "cleo@example.org")
        self.assertNotIn("promises", rec)
        self.assertEqual([p["id"] for p in rec["unresolved_promises"]], [pid])
        self.assertNotIn("promises", records.record("mail", "mallory@example.net"))
        conn = records.db()
        try:
            self.assertEqual(
                conn.execute("SELECT needs_legacy FROM people_promises WHERE id = ?", (pid,)).fetchone()[0], 1)
        finally:
            conn.close()

    def test_forget(self):
        self.regulars()
        records.promise({"surface": "x", "who": "ann", "what": "ship it", "due_in_hours": 24})
        self.assertEqual(records.forget("x", "ann")["promises"], 1)
        self.at(T0 + 2 * DAY)
        self.assertEqual(stimuli.raise_due(), 0)


class PromptTest(Scratch):
    def test_a_beat_carries_only_the_records_of_its_own_people(self):
        self.regulars()
        records.promise({"surface": "x", "who": "ann", "what": "ship the plant timer", "due_in_hours": 48})
        batch = [{"surface": "x", "kind": "mention", "who": "bob", "ref": "3", "text": "gm"}]
        self.assertEqual(records.prompt_block(batch), [])  # bob is no regular, and ann is not in this beat
        batch.append({"surface": "x", "kind": "mention", "who": "Ann", "ref": "2", "text": "any news?"})
        text = "\n".join(records.prompt_block(batch))
        self.assertIn("ann on x", text)
        self.assertIn("ship the plant timer", text)
        self.assertIn("plant timer?", text)  # what she asked to build
        self.assertNotIn("cleo", text)
        self.assertNotIn("bob", text)

    def test_a_due_promise_brings_its_persons_record(self):
        self.regulars()
        made = records.promise({"surface": "mail", "who": "cleo@example.org", "what": "send the notes", "due_in_hours": 1})
        batch = [{"surface": "self", "kind": "follow_up", "ref": "1", "text": "...",
                  "payload": {"ref": f"promise:{made['promise']}"}}]
        text = "\n".join(records.prompt_block(batch))
        self.assertIn("cleo@example.org on mail", text)
        self.assertIn("send the notes", text)
        self.assertNotIn("ann", text)

    def test_a_promise_ref_that_is_not_a_plain_number_names_nobody(self):
        # A superscript ref passes str.isdigit but int() refuses it, and a
        # ref past Python's conversion limit or SQLite's integer range
        # raises the same way: each used to take the whole prompt block
        # down. A ref shaped that way names no promise, and the real one
        # beside it still brings its person.
        self.regulars()
        made = records.promise({"surface": "mail", "who": "cleo@example.org", "what": "send the notes", "due_in_hours": 1})
        batch = [{"surface": "self", "kind": "follow_up", "ref": "1", "text": "...",
                  "payload": {"ref": ref}}
                 for ref in ("promise:\u00b2", "promise:" + "9" * 5000, "promise:99999999999999999999")]
        batch.append({"surface": "self", "kind": "follow_up", "ref": "2", "text": "...",
                      "payload": {"ref": f"promise:{made['promise']}"}})
        text = "\n".join(records.prompt_block(batch))
        self.assertIn("cleo@example.org on mail", text)

    def test_first_timers_do_not_use_up_the_prompt_slots(self):
        # MAX_IN_PROMPT caps the records shown, not the people looked at: eight
        # first-timers ahead of a regular must not push her record out.
        self.regulars()
        batch = [{"surface": "x", "kind": "mention", "who": f"new{i}", "ref": str(100 + i), "text": "hi"}
                 for i in range(records.MAX_IN_PROMPT)]
        for i in range(records.MAX_IN_PROMPT):
            self.said("x", f"new{i}", str(100 + i), "hi", T0 - DAY)
        batch.append({"surface": "x", "kind": "mention", "who": "Ann", "ref": "2", "text": "any news?"})
        text = "\n".join(records.prompt_block(batch))
        self.assertIn("ann on x", text)
        self.assertNotIn("new0 on x", text)

    def test_a_malformed_sender_does_not_empty_the_people_block(self):
        # prompt_block now looks past the first MAX_IN_PROMPT candidates, so a
        # sender record() rejects (who over 200 chars) can be reached: skip
        # them instead of losing every regular's record in the beat.
        self.regulars()
        batch = [{"surface": "x", "kind": "mention", "who": f"new{i}", "ref": str(100 + i), "text": "hi"}
                 for i in range(records.MAX_IN_PROMPT)]
        batch.append({"surface": "x", "kind": "mention", "who": "x" * 201, "ref": "200", "text": "hi"})
        batch.append({"surface": "x", "kind": "mention", "who": "Ann", "ref": "2", "text": "any news?"})
        text = "\n".join(records.prompt_block(batch))
        self.assertIn("ann on x", text)

    def test_people_the_beat_already_shows_are_left_out(self):
        # An X mention is a turn addressed to its person, with their asks and
        # promises in it (bin/lib/tick.py): the people block does not say it twice.
        self.regulars()
        records.promise({"surface": "x", "who": "ann", "what": "ship the plant timer", "due_in_hours": 48})
        records.promise({"surface": "mail", "who": "cleo@example.org", "what": "send the notes", "due_in_hours": 48})
        batch = [{"surface": "x", "kind": "mention", "who": "Ann", "ref": "2", "text": "any news?"},
                 {"surface": "mail", "kind": "message", "who": "cleo@example.org", "ref": "m3", "text": "hi"}]
        text = "\n".join(records.prompt_block(batch, exclude={("x", "ann")}))
        self.assertIn("send the notes", text)
        self.assertNotIn("ann", text)
        self.assertEqual(records.prompt_block(batch[:1], exclude={("x", "ann")}), [])

    def test_one_persons_asks_and_promises(self):
        self.regulars()
        records.promise({"surface": "x", "who": "ann", "what": "ship the plant timer", "due_in_hours": 48})
        self.at(T0 + 4 * 3600)
        self.assertEqual(records.ledger_lines("x", "@Ann"), [
            "asked you to build (2026-09-14, pending): can you build me a plant timer?",
            "you promised (made 4 h ago, due in 44 h; promise #1): ship the plant timer",
        ])
        self.assertEqual(records.ledger_lines("x", "bob"), [])
        self.assertEqual(records.ledger_lines("x", "nobody"), [])

class PromiseAgeTest(Scratch):
    def test_a_promise_in_a_beat_says_how_long_ago_it_was_made(self):
        # A UTC date beside an IST header read as "two days ago" for a
        # promise made that morning (2026-11-13).
        self.regulars()
        records.promise({"surface": "x", "who": "ann", "what": "ship the plant timer", "due_in_hours": 48})
        self.at(T0 + 4 * 3600)
        text = "\n".join(records.prompt_block([{"surface": "x", "kind": "mention", "who": "ann", "ref": "2", "text": "?"}]))
        self.assertIn("you promised (made 4 h ago, due in 44 h; promise #1)", text)

    def test_an_overdue_promise_says_by_how_much(self):
        self.regulars()
        records.promise({"surface": "x", "who": "ann", "what": "ship it", "due_in_hours": 2})
        self.at(T0 + 3 * DAY)
        text = "\n".join(records.prompt_block([{"surface": "x", "kind": "mention", "who": "ann", "ref": "2", "text": "?"}]))
        self.assertIn("made 3 days ago, overdue by 3 days", text)


class CliTest(Scratch):
    def run_people(self, *args, stdin=None):
        done = subprocess.run([sys.executable, str(HAND), *args], input=stdin, capture_output=True, text=True,
                              env=dict(os.environ), timeout=60)
        return done.returncode, json.loads(done.stdout)

    def test_the_cli(self):
        self.regulars()
        code, out = self.run_people("promise", stdin='{"surface": "x", "who": "ann", "what": "ship it", "due_in_hours": 5}')
        self.assertEqual(code, 0, out)
        code, out = self.run_people("get", "x", "ann")
        self.assertEqual((code, out["person"]["promises"][0]["what"]), (0, "ship it"))
        self.assertEqual(self.run_people("get", "x", "nobody")[0], 2)
        self.assertEqual(self.run_people("list")[1]["people"][0]["open_promises"], 1)


if __name__ == "__main__":
    unittest.main()

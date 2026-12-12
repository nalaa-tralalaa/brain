"""bin/lib/cycle_exists.py: after my plan, one read-only turn per item asks
whether my code already does it, and code checks what it cites."""

import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(HERE))

import cycle  # noqa: E402
import cycle_exists  # noqa: E402
import cycle_file  # noqa: E402
from test_cycle import item  # noqa: E402

TRIED = {"cycle_issues": [
    {"issue": 880, "cycle": "2026-12-04", "title": "Reserve part of my daily X reply cap for people who are "
     "already talking to me", "verdict": "hurt"},
    {"issue": 920, "cycle": "2026-12-05", "title": "Count my original X posts per day with a tool",
     "verdict": "too-early"},
], "evolve_failed": [{"id": "g36c1", "title": "gm: the daily post is written as a scene", "verdict": "regressed"}]}


def answer(obj, fenced=True):
    body = json.dumps(obj)
    return {"ok": True, "text": f"I searched.\n```json\n{body}\n```" if fenced else f"Done: {body} that is all",
            "cost_usd": 0.1, "turns": 6, "seconds": 20, "error": None}


class Checkout:
    """A scratch checkout with one real file to cite."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        rules = self.root / "hands/lib/teeny_hands/x/posting_rules.py"
        rules.parent.mkdir(parents=True)
        rules.write_text("".join(f"line {n}\n" for n in range(1, 601)))
        (self.root / "state").mkdir()
        (self.root / "state/hands.db").write_text("x\n")
        self.day = self.root / "day"
        self.day.mkdir()


class SimilarTest(unittest.TestCase):
    def test_it_finds_the_earlier_attempt_by_its_words(self):
        # The 2026-12-09 title, word for word: it shares only "cap", "daily" and "reply" with #880's.
        got = cycle_exists.similar({"title": "Cap cold replies in my X hand so strangers' threads stop eating my "
                                             "daily 50", "files": ["hands/lib/teeny_hands/x/posting_rules.py"]}, TRIED)
        self.assertEqual(got[0]["issue"], 880)
        self.assertEqual(got[0]["grade"], "hurt")

    def test_nothing_alike_is_nothing(self):
        self.assertEqual(cycle_exists.similar({"title": "Mirror skill pages into the home"}, TRIED), [])
        self.assertEqual(cycle_exists.similar({"title": "anything"}, None), [])


class VerdictTest(unittest.TestCase):
    def setUp(self):
        self.co = Checkout()

    def tearDown(self):
        self.co.tmp.cleanup()

    def test_a_real_line_is_kept_and_a_made_up_one_is_marked(self):
        got = cycle_exists.verdict({"exists": "partly", "where": [
            {"path": "hands/lib/teeny_hands/x/posting_rules.py", "line": 544, "what": "X_REPLY_RESERVE"},
            {"path": "hands/lib/teeny_hands/x/posting_rules.py", "line": 9000, "what": "past the end"},
            {"path": "hands/lib/teeny_hands/x/nope.py", "line": 1, "what": "no such file"},
            {"path": "state/hands.db", "line": 1, "what": "not in git"},
            {"path": "../outside.py", "line": 1, "what": "outside"}]}, self.co.root, [])
        self.assertEqual(got["exists"], "partly")
        self.assertEqual([w["real"] for w in got["where"]], [True, False, False, False, False])

    def test_yes_with_no_real_line_is_unknown(self):
        got = cycle_exists.verdict({"exists": "yes", "where": [{"path": "hands/x/made_up.py", "line": 3}]},
                                   self.co.root, [])
        self.assertEqual(got["exists"], "unknown")
        self.assertIn("no real line", got["why"])

    def test_a_repeat_must_be_one_it_was_shown(self):
        earlier = cycle_exists.similar({"title": "Reserve my X reply cap for people talking to me"}, TRIED)
        got = cycle_exists.verdict({"exists": "no", "repeat_of": "#880", "different": ""}, self.co.root, earlier)
        self.assertEqual(got["repeat_of"]["grade"], "hurt")
        got = cycle_exists.verdict({"exists": "no", "repeat_of": 12345}, self.co.root, earlier)
        self.assertNotIn("repeat_of", got)

    def test_no_answer_or_a_strange_one_is_unknown(self):
        self.assertEqual(cycle_exists.verdict(None, self.co.root, [])["exists"], "unknown")
        self.assertEqual(cycle_exists.verdict({"exists": "maybe"}, self.co.root, [])["exists"], "unknown")

    def test_the_answer_is_read_fenced_or_bare(self):
        for fenced in (True, False):
            self.assertEqual(cycle_exists.parse(answer({"exists": "no", "searched": ["a"]}, fenced)["text"])["exists"],
                             "no")
        self.assertIsNone(cycle_exists.parse("no json here"))


class CheckPlanTest(unittest.TestCase):
    def setUp(self):
        self.co = Checkout()
        self.calls = []

    def tearDown(self):
        self.co.tmp.cleanup()

    def claude(self, prompt, **kw):
        self.calls.append((prompt, kw))
        if "Broken" in prompt:
            raise RuntimeError("the turn died")
        if "Cap cold" in prompt:
            return answer({"exists": "partly", "where": [
                {"path": "hands/lib/teeny_hands/x/posting_rules.py", "line": 544, "what": "a cold reply reserve"}],
                "repeat_of": 880, "different": "", "searched": ["grep cold"]})
        return answer({"exists": "no", "searched": ["grep link", "grep lint", "ls home/tools"]})

    def test_each_item_gets_one_read_only_turn_and_the_earlier_attempts(self):
        plan = {"items": [item(title="Cap cold replies in my X hand, a daily reply cap for people talking to me"),
                          item(title="Lint my drafts for link-shaped words"), item(title="Broken item")]}
        got = cycle_exists.check_plan(plan, root=self.co.root, prompts=REPO / "brain" / "cycle", tried=TRIED,
                                      claude=self.claude, day=self.co.day)
        self.assertEqual([c["exists"] for c in got["items"]], ["partly", "no", "unknown"])
        self.assertEqual(got["counts"], {"yes": 0, "partly": 1, "no": 1, "unknown": 1})
        self.assertIn("the turn died", got["items"][2]["why"])
        for prompt, kw in self.calls:
            self.assertEqual(kw["tools"], cycle_exists.TOOLS)
            self.assertEqual(kw["cwd"], self.co.root)
            self.assertTrue(kw["stage"].startswith("exists-"))
        cold = next(p for p, _ in self.calls if "Cap cold" in p)
        self.assertIn('"issue": 880', cold)
        self.assertNotIn("{{", cold)

    def test_it_only_reads_and_has_no_shell(self):
        # A path denial binds Read, Grep and Glob, never a command: `git grep --no-index` reads
        # secrets/, `ls` lists state/, `git log --output=` writes.
        self.assertEqual(cycle_exists.TOOLS, ["Read", "Grep", "Glob"])
        self.assertFalse(any(t.startswith("Bash") for t in cycle_exists.TOOLS))


class ApplyTest(unittest.TestCase):
    def plan(self):
        return {"summary": "s", "items": [item(title="Already there"), item(title="Half there"),
                                          item(title="Tried and hurt"), item(title="Tried, but different"),
                                          item(title="New")]}

    def checked(self):
        real = {"path": "hands/lib/teeny_hands/x/posting_rules.py", "line": 544, "what": "a reserve", "real": True}
        hurt = {"issue": 880, "grade": "hurt", "title": "Reserve part of my cap"}
        return {"mode": "on", "items": [
            {"title": "Already there", "exists": "yes", "where": [real]},
            {"title": "Half there", "exists": "partly", "where": [real, {**real, "line": 9000, "real": False}]},
            {"title": "Tried and hurt", "exists": "no", "repeat_of": hurt, "different": ""},
            {"title": "Tried, but different", "exists": "no", "repeat_of": hurt, "different": "this counts in code"},
            {"title": "New", "exists": "unknown"}]}

    def test_on_leaves_out_what_exists_and_failed_repeats(self):
        plan, left = cycle_exists.apply(self.plan(), self.checked())
        self.assertEqual([i["title"] for i in plan["items"]], ["Half there", "Tried, but different", "New"])
        self.assertEqual([l["title"] for l in left], ["Already there", "Tried and hurt"])
        self.assertIn("posting_rules.py:544", left[0]["why"])
        self.assertIn("#880 (hurt)", left[1]["why"])
        self.assertEqual(plan["items"][0]["existing"],
                         [{"path": "hands/lib/teeny_hands/x/posting_rules.py", "line": 544, "what": "a reserve"}])

    def test_the_issue_and_the_brief_name_the_code_to_build_on(self):
        plan, _ = cycle_exists.apply(self.plan(), self.checked())
        half = plan["items"][0]
        for text in (cycle_file.render(half, "2026-12-10", False), cycle_file.brief(half, 1, "o/r", False)):
            self.assertIn("Already in code\nExtend or reuse these rather than building beside them:\n"
                          "- `hands/lib/teeny_hands/x/posting_rules.py:544`: a reserve.", text)
        self.assertNotIn("Already in code", cycle_file.render(plan["items"][2], "2026-12-10", False))
        self.assertIn("a reserve", " ".join(cycle_file._spec_words(half)))

    def test_nothing_checked_changes_nothing(self):
        self.assertEqual(cycle_exists.apply(self.plan(), None), (self.plan(), []))
        self.assertEqual(cycle_exists.apply(self.plan(), {})[1], [])


class StageTest(unittest.TestCase):
    def setUp(self):
        self.co = Checkout()
        (self.co.day / "facts").mkdir()
        (self.co.day / "facts" / "tried_before.json").write_text(json.dumps(TRIED))
        (self.co.day / "plan.json").write_text(json.dumps({"items": [item(title="Lint my drafts")]}))
        self.saved = cycle.ROOT
        cycle.ROOT = self.co.root

    def tearDown(self):
        cycle.ROOT = self.saved
        self.co.tmp.cleanup()

    def stage(self, mode, claude=None):
        with unittest.mock.patch.dict(os.environ, {"CYCLE_EXISTS": mode}):
            cycle.stage_exists(self.co.day, "2026-12-10",
                               {"claude": claude or (lambda p, **kw: answer({"exists": "no", "searched": ["a"]}))})
        return json.loads((self.co.day / "exists.json").read_text())

    def test_shadow_checks_and_records(self):
        got = self.stage("shadow")
        self.assertEqual(got["mode"], "shadow")
        self.assertEqual(got["items"][0]["exists"], "no")

    def test_it_is_on_unless_told_otherwise(self):
        for value, expect in ((None, "on"), ("", "on"), ("SHADOW", "shadow"), ("off", "off"), ("maybe", "on")):
            env = {} if value is None else {"CYCLE_EXISTS": value}
            with unittest.mock.patch.dict(os.environ, env, clear=False):
                if value is None:
                    os.environ.pop("CYCLE_EXISTS", None)
                self.assertEqual(cycle_exists.mode(), expect, value)

    def test_off_asks_nothing(self):
        def never(*a, **kw):
            raise AssertionError("asked")
        self.assertEqual(self.stage("off", never), {"mode": "off"})

    def test_a_cycle_that_already_filed_is_not_checked_after_the_fact(self):
        (self.co.day / "filed.json").write_text("{}")
        self.assertIn("skipped", self.stage("on"))

    def test_it_never_stops_the_cycle(self):
        with unittest.mock.patch.object(cycle_exists, "check_plan", side_effect=RuntimeError("no claude")):
            got = self.stage("on")
        self.assertIn("no claude", got["error"])

    def test_the_file_stage_acts_only_when_it_is_on(self):
        filed_plans = []

        def fake_file_plan(plan, *a, **kw):
            filed_plans.append([i["title"] for i in plan["items"]])
            return {"issues": [], "refused": [], "duplicates": [], "problems": []}
        (self.co.day / "plan.json").write_text(json.dumps({"items": [item(title="Already there"), item(title="New")]}))
        for mode, expect in (("shadow", ["Already there", "New"]), ("on", ["New"])):
            (self.co.day / "exists.json").write_text(json.dumps({"mode": mode, "items": [
                {"title": "Already there", "exists": "yes",
                 "where": [{"path": "hands/lib/teeny_hands/x/posting_rules.py", "line": 5, "real": True}]}]}))
            with unittest.mock.patch.object(cycle_file, "file_plan", fake_file_plan):
                cycle.stage_file(self.co.day, "2026-12-10", {"gh": None, "dry_run": True})
            self.assertEqual(filed_plans[-1], expect, mode)
        record = json.loads((self.co.day / "filed.dry.json").read_text())
        self.assertEqual(record["already"][0]["title"], "Already there")

    def test_the_check_turn_is_refused_anything_it_was_not_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            fake = tmp / "claude"
            fake.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" > " + str(tmp / "args") + "\ncat > /dev/null\n"
                            "printf '%s\\n' '{\"type\": \"result\", \"result\": \"{}\"}'\n")
            fake.chmod(0o755)
            with unittest.mock.patch.dict(os.environ, {"PATH": f"{tmp}:{os.environ['PATH']}"}):
                cycle.claude_run("hi", model="m", cwd=tmp, tools=cycle_exists.TOOLS, max_turns=3, timeout=30,
                                 cost_log=tmp / "cost.jsonl", stage="exists-1")
            args = (tmp / "args").read_text().splitlines()
        self.assertIn("dontAsk", args)
        self.assertNotIn("acceptEdits", args)
        for tool in ("Read", "Grep", "Glob"):
            self.assertIn(f"{tool}(/{cycle.STATE}/**)", args)
            self.assertIn(f"{tool}(/{cycle.SECRETS}/**)", args)
        allowed = args[args.index("--allowedTools") + 1:args.index("--permission-mode")]
        self.assertEqual(allowed, ["Read", "Grep", "Glob"])
        self.assertFalse(any(a.startswith("Read(") and "state" in a for a in cycle.denied("audit")))


class PromptTest(unittest.TestCase):
    def test_it_searches_for_the_behaviour_not_the_new_file(self):
        text = (REPO / "brain" / "cycle" / "exists.md").read_text()
        for words in ("Search for that behaviour, not for the new file", "number_setting(", "brain/cron.toml",
                      "at least three different words", "{{item}}", "{{earlier}}", '"repeat_of"',
                      "Write `missing` first", "does not make it `partly`"):
            self.assertIn(words, text)


def full(title, change="build it", files=("home/tools/x/run.py",)):
    return item(title=title, change=change, files=list(files))


class ReviseTest(unittest.TestCase):
    """What the check found goes back to the plan, which writes itself again."""

    REAL = {"path": "hands/lib/teeny_hands/x/posting_rules.py", "line": 544, "what": "a cold reply reserve", "real": True}

    def setUp(self):
        self.co = Checkout()
        (self.co.root / "DIRECTIVE.md").write_text("the test\n")
        (self.co.root / "evals").mkdir()
        (self.co.root / "evals" / "frozen.txt").write_text("bin/\n")
        (self.co.day / "facts").mkdir()
        (self.co.day / "facts" / "tried_before.json").write_text(json.dumps(TRIED))
        (self.co.day / "audit.md").write_text("# Audit\nReplies to strangers eat the cap.\n")
        self.first = {"summary": "s", "scorecard": [], "items": [
            full("Cap cold replies in my X hand"), full("Lint my drafts"), full("Count my wakes"),
            full("Rank my replies")]}
        (self.co.day / "plan.json").write_text(json.dumps(self.first))
        self.saved = cycle.ROOT
        cycle.ROOT = self.co.root
        self.prompts = []

    def tearDown(self):
        cycle.ROOT = self.saved
        self.co.tmp.cleanup()

    def revised(self):
        plan = json.loads(json.dumps(self.first))
        plan["items"][0] = full("Count only cold replies against X_REPLY_RESERVE",
                                change="Extend `posting_rules.py:544`", files=["hands/lib/teeny_hands/x/posting_rules.py"])
        plan["revision"] = [{"title": "Cap cold replies in my X hand", "did": "rewritten",
                             "now": "Count only cold replies against X_REPLY_RESERVE", "why": "the reserve exists"},
                            *[{"title": i["title"], "did": "kept", "now": i["title"], "why": "new"}
                              for i in self.first["items"][1:]]]
        return plan

    def claude(self, reply_plan):
        def run(prompt, **kw):
            self.prompts.append((kw["stage"], prompt))
            if kw["stage"] == "revise":
                self.assertIsNone(kw["tools"])
                self.assertEqual(kw["model"], cycle.SYNTH_MODEL)
                return {"ok": True, "text": reply_plan if isinstance(reply_plan, str) else json.dumps(reply_plan)}
            if kw["stage"].startswith("exists-again"):
                return answer({"exists": "partly", "missing": "count cold only", "searched": ["a"],
                               "where": [{k: v for k, v in self.REAL.items() if k != "real"}]})
            if "Cap cold" in prompt:
                return answer({"exists": "yes", "missing": "", "searched": ["grep reserve"], "repeat_of": 880,
                               "where": [{k: v for k, v in self.REAL.items() if k != "real"}]})
            return answer({"exists": "no", "searched": ["a", "b", "c"]})
        return run

    def stage(self, mode, reply_plan):
        gh = lambda args: "[]"  # noqa: E731
        with unittest.mock.patch.dict(os.environ, {"CYCLE_EXISTS": mode}):
            cycle.stage_exists(self.co.day, "2026-12-10", {"claude": self.claude(reply_plan), "gh": gh,
                                                          "runner": "claude"})
        return json.loads((self.co.day / "exists.json").read_text())

    def test_the_plan_hears_what_was_found_and_a_rewrite_keeps_its_check(self):
        got = self.stage("on", self.revised())
        stages = [s for s, _ in self.prompts]
        self.assertEqual(sorted(stages), ["exists-1", "exists-2", "exists-3", "exists-4", "revise"])
        revise_prompt = dict(self.prompts)["revise"]
        self.assertIn("# The audit", revise_prompt)  # everything the first plan read
        self.assertIn("Your plan, checked against the code", revise_prompt)
        self.assertIn("posting_rules.py:544: a cold reply reserve", revise_prompt)
        self.assertIn('"title": "Lint my drafts"', revise_prompt)
        self.assertNotIn("{{", revise_prompt)
        self.assertTrue(got["revision"]["ok"])
        self.assertEqual(got["revision"]["did"], ["rewritten", "kept", "kept", "kept"])
        self.assertEqual(got["revision"]["rechecked"], {})
        rewritten = got["revision"]["final"][0]
        # It was `yes`; rewritten to extend that code, it files, naming the lines.
        self.assertEqual((rewritten["exists"], rewritten["carried_from"]), ("partly", "Cap cold replies in my X hand"))
        self.assertNotIn("repeat_of", rewritten)
        self.assertEqual([c["exists"] for c in got["revision"]["final"][1:]], ["no", "no", "no"])
        plan, left = cycle.plan_to_file(self.co.day)
        self.assertEqual(left, [])
        self.assertNotIn("revision", plan)
        self.assertEqual(plan["items"][0]["title"], "Count only cold replies against X_REPLY_RESERVE")
        self.assertEqual(plan["items"][0]["existing"][0]["line"], 544)

    def test_a_replaced_item_is_checked_again(self):
        plan = self.revised()
        plan["items"][0] = full("Rank the replies under my own posts")
        plan["revision"][0] = {**plan["revision"][0], "did": "replaced", "now": "Rank the replies under my own posts"}
        got = self.stage("on", plan)
        self.assertIn("exists-again-1", [s for s, _ in self.prompts])
        self.assertEqual(got["revision"]["rechecked"], {"yes": 0, "partly": 1, "no": 0, "unknown": 0})
        self.assertEqual(got["revision"]["final"][0]["missing"], "count cold only")

    def test_a_rewrite_with_no_check_to_carry_is_checked(self):
        plan = self.revised()
        plan["revision"][0] = {**plan["revision"][0], "title": "A title the first plan never had"}
        self.stage("on", plan)
        self.assertIn("exists-again-1", [s for s, _ in self.prompts])

    def test_shadow_revises_but_files_the_first_plan(self):
        self.stage("shadow", self.revised())
        self.assertTrue((self.co.day / "plan.revised.json").exists())
        self.assertEqual(cycle.plan_to_file(self.co.day), (self.first, []))

    def test_a_revise_that_answers_no_plan_leaves_the_first_one(self):
        got = self.stage("on", "I think the plan is fine.")
        self.assertFalse(got["revision"]["ok"])
        self.assertTrue((self.co.day / "revise.reply.md").exists())
        self.assertFalse((self.co.day / "plan.revised.json").exists())
        plan, left = cycle.plan_to_file(self.co.day)
        self.assertEqual([i["title"] for i in plan["items"]], ["Lint my drafts", "Count my wakes", "Rank my replies"])
        self.assertIn("posting_rules.py:544", left[0]["why"])

    def test_a_revise_that_keeps_what_exists_still_drops_it(self):
        plan = self.revised()
        plan["items"][0] = self.first["items"][0]
        got = self.stage("on", plan)
        self.assertNotIn("exists-again-1", [s for s, _ in self.prompts])
        self.assertEqual(got["revision"]["final"][0]["exists"], "yes")
        filed, left = cycle.plan_to_file(self.co.day)
        self.assertEqual(len(filed["items"]), 3)
        self.assertEqual(left[0]["title"], "Cap cold replies in my X hand")

    def test_nothing_found_asks_no_revise(self):
        (self.co.day / "plan.json").write_text(json.dumps({**self.first, "items": self.first["items"][1:]}))
        got = self.stage("on", self.revised())
        self.assertNotIn("revise", [s for s, _ in self.prompts])
        self.assertNotIn("revision", got)

    def test_a_revised_plan_must_be_whole(self):
        first = self.first
        self.assertIsNone(cycle_exists.revised_plan({"items": first["items"][:2]}, first))
        self.assertIsNone(cycle_exists.revised_plan({"items": [*first["items"][:3], {"title": "no fields"}]}, first))
        self.assertIsNone(cycle_exists.revised_plan(["not", "a", "plan"], first))
        self.assertIsNotNone(cycle_exists.revised_plan(self.revised(), first))

    def test_what_the_plan_reads_is_real_lines_and_repeats(self):
        got = cycle_exists.findings({"items": [{"index": 1, "title": "t", "exists": "partly", "missing": "m",
                                                "where": [self.REAL, {**self.REAL, "line": 9000, "real": False}],
                                                "repeat_of": {"issue": 880, "grade": "too-early"}, "different": ""}]})
        self.assertEqual(got[0]["where"], ["hands/lib/teeny_hands/x/posting_rules.py:544: a cold reply reserve"])
        self.assertEqual(got[0]["repeat_of"]["issue"], 880)
        self.assertTrue(cycle_exists.worth_revising({"items": [{"exists": "no", "repeat_of": {"issue": 1}}]}))
        self.assertFalse(cycle_exists.worth_revising({"items": [{"exists": "no"}, {"exists": "unknown"}]}))

    def test_the_revise_prompt_says_how_to_use_each_answer(self):
        text = (REPO / "brain" / "cycle" / "revise.md").read_text()
        for words in ("{{plan}}", "{{findings}}", "`partly`: rewrite the item to extend what is there",
                      "`yes`: my code already does it. Replace the item", '"revision"'):
            self.assertIn(words, text)


class ReviewFixesTest(unittest.TestCase):
    """What review found in the first version of this stage (brain#1076)."""

    REAL = {"path": "hands/lib/teeny_hands/x/posting_rules.py", "line": 544, "what": "a reserve", "real": True}

    def setUp(self):
        self.co = Checkout()
        gh = self.co.root / ".github" / "workflows"
        gh.mkdir(parents=True)
        (gh / "check.yml").write_text("on: push\n")

    def tearDown(self):
        self.co.tmp.cleanup()

    def test_a_merged_change_that_hurt_is_graded_by_what_it_did(self):
        tried = {"evolve_failed": [{"id": "g40c1", "verdict": "merged", "outcome": "hurt",
                                    "title": "Cap my cold X replies at a daily share"}]}
        got = cycle_exists.similar({"title": "Cap cold X replies at a daily number"}, tried)
        self.assertEqual((got[0]["change"], got[0]["grade"], got[0]["verdict"]), ("g40c1", "hurt", "merged"))

    def test_a_path_keeps_its_leading_dot_and_a_citation_needs_a_line(self):
        self.assertTrue(cycle_exists.cite_ok(self.co.root, ".github/workflows/check.yml", 1))
        self.assertTrue(cycle_exists.cite_ok(self.co.root, "./.github/workflows/check.yml", 1))
        self.assertFalse(cycle_exists.cite_ok(self.co.root, ".github/workflows/check.yml", None))
        got = cycle_exists.verdict({"exists": "yes", "where": [{"path": "hands/lib/teeny_hands/x/posting_rules.py"}]},
                                   self.co.root, [])
        self.assertEqual(got["exists"], "unknown")

    def test_an_evolve_change_can_be_the_repeat(self):
        earlier = [{"change": "g36c1", "grade": "regressed", "title": "gm as a scene"}]
        got = cycle_exists.verdict({"exists": "no", "repeat_of": "g36c1", "different": ""}, self.co.root, earlier)
        self.assertEqual(got["repeat_of"], {"change": "g36c1", "grade": "regressed", "title": "gm as a scene"})
        self.assertEqual(cycle_exists.blocks(got), "repeats change g36c1 (regressed) and says nothing different")
        self.assertNotIn("repeat_of", cycle_exists.verdict({"exists": "no", "repeat_of": "g99"}, self.co.root, earlier))

    def test_two_items_with_one_title_keep_their_own_checks(self):
        plan = {"items": [item(title="Same"), item(title="Same")]}
        checked = {"items": [{"index": 1, "title": "Same", "exists": "no"},
                             {"index": 2, "title": "Same", "exists": "yes", "where": [self.REAL]}]}
        kept, left = cycle_exists.apply(plan, checked)
        self.assertEqual((len(kept["items"]), len(left)), (1, 1))

    def test_a_revision_the_file_stage_would_refuse_is_no_revision(self):
        first = {"items": [item(title=f"t{n}") for n in range(4)]}
        thin = {"items": [{k: i[k] for k in ("title", "problem", "change", "files")} for i in first["items"]]}
        self.assertIsNone(cycle_exists.revised_plan(thin, first))
        self.assertIsNotNone(cycle_exists.revised_plan(json.loads(json.dumps(first)), first))

    def test_a_kept_repeat_that_now_says_what_is_different_is_checked_again(self):
        first = {"items": [item(title="Again", problem="p"), item(title="Other")]}
        checked = {"items": [{"index": 1, "title": "Again", "exists": "no", "repeat_of": {"issue": 690, "grade": "no-effect"}},
                             {"index": 2, "title": "Other", "exists": "no"}]}
        revised = json.loads(json.dumps(first))
        self.assertEqual(cycle_exists.to_recheck(first, revised, checked), [])
        revised["items"][0]["problem"] = "p. Unlike #690, this counts in code, so it can be graded."
        self.assertEqual([i["title"] for i in cycle_exists.to_recheck(first, revised, checked)], ["Again"])

    def test_a_rewrite_that_keeps_its_title_builds_on_its_check_and_files(self):
        first = {"items": [item(title="Cap", change="build a cap"), item(title="Other")]}
        checked = {"items": [{"index": 1, "title": "Cap", "exists": "yes", "where": [self.REAL]},
                             {"index": 2, "title": "Other", "exists": "no"}]}
        revised = {"items": [item(title="Cap", change="lower the reserve"), item(title="Other")],
                   "revision": [{"title": "Cap", "did": "rewritten", "now": "Cap"},
                                {"title": "Other", "did": "kept", "now": "Other"}]}
        self.assertEqual(cycle_exists.to_recheck(first, revised, checked), [])
        got = cycle_exists.final(checked, revised, {})
        self.assertEqual([(c["exists"], c["index"]) for c in got], [("partly", 1), ("no", 2)])
        kept, left = cycle_exists.apply(revised, {"items": got})
        self.assertEqual((len(kept["items"]), left), (2, []))

    def test_a_cycle_that_filed_an_issue_from_its_plan_is_not_revised(self):
        (self.co.day / "plan.json").write_text(json.dumps({"items": [item(title="A")]}))
        (self.co.day / "filed.partial.json").write_text(json.dumps({"issues": [{"title": "A", "number": 1100}]}))
        saved, cycle.ROOT = cycle.ROOT, self.co.root
        try:
            with unittest.mock.patch.dict(os.environ, {"CYCLE_EXISTS": "on"}):
                cycle.stage_exists(self.co.day, "2026-12-10", {"claude": None})
        finally:
            cycle.ROOT = saved
        got = json.loads((self.co.day / "exists.json").read_text())
        self.assertIn("skipped", got)
        self.assertEqual(cycle.plan_to_file(self.co.day)[0]["items"][0]["title"], "A")

    def test_a_rerun_after_filing_keeps_the_plan_filing_began_with(self):
        first = {"items": [item(title="Build a cap"), item(title="Other")]}
        revised = {"items": [item(title="Lower the reserve"), item(title="Other")]}
        (self.co.day / "plan.json").write_text(json.dumps(first))
        (self.co.day / "plan.revised.json").write_text(json.dumps(revised))
        chose = {"mode": "on", "revision": {"ok": True, "final": [
            {"index": 1, "title": "Lower the reserve", "exists": "no"}, {"index": 2, "title": "Other", "exists": "no"}]}}
        (self.co.day / "exists.json").write_text(json.dumps(chose))
        (self.co.day / "filed.partial.json").write_text(json.dumps({"issues": [{"title": "Lower the reserve", "number": 1100}]}))
        with unittest.mock.patch.dict(os.environ, {"CYCLE_EXISTS": "on"}):
            cycle.stage_exists(self.co.day, "2026-12-10", {"claude": None})
        self.assertEqual(json.loads((self.co.day / "exists.json").read_text()), chose)
        self.assertEqual([i["title"] for i in cycle.plan_to_file(self.co.day)[0]["items"]], ["Lower the reserve", "Other"])

    def test_an_item_called_rewritten_but_unchanged_keeps_its_yes(self):
        first = {"items": [item(title="Cap"), item(title="Other")]}
        checked = {"items": [{"index": 1, "title": "Cap", "exists": "yes", "where": [self.REAL]},
                             {"index": 2, "title": "Other", "exists": "no"}]}
        revised = {"items": json.loads(json.dumps(first["items"])),
                   "revision": [{"title": "Cap", "did": "rewritten", "now": "Cap"}]}
        got = cycle_exists.final(checked, revised, {}, first)
        self.assertEqual([c["exists"] for c in got], ["yes", "no"])
        kept, left = cycle_exists.apply(revised, {"items": got})
        self.assertEqual(([i["title"] for i in kept["items"]], len(left)), (["Other"], 1))

    def test_two_revised_items_with_one_title_keep_their_own_checks(self):
        # The first "Cap" is already in code, the second is not; the revised
        # plan keeps both word for word. Matching checks by title alone
        # handed both items the second check and filed the one already done.
        first = {"items": [item(title="Cap", change="build a cap", files=["a.py"]),
                           item(title="Cap", change="lower the reserve", files=["b.py"])]}
        checked = {"items": [{"index": 1, "title": "Cap", "exists": "yes", "where": [self.REAL]},
                             {"index": 2, "title": "Cap", "exists": "no"}]}
        revised = {"items": json.loads(json.dumps(first["items"]))}
        got = cycle_exists.final(checked, revised, {}, first)
        self.assertEqual([c["exists"] for c in got], ["yes", "no"])
        kept, left = cycle_exists.apply(revised, {"items": got})
        self.assertEqual(([i["change"] for i in kept["items"]], len(left)), (["lower the reserve"], 1))

    def test_two_new_items_with_one_title_keep_their_own_rechecks(self):
        first = {"items": [item(title="Old one"), item(title="Old two")]}
        checked = {"items": [{"index": 1, "title": "Old one", "exists": "no"},
                             {"index": 2, "title": "Old two", "exists": "no"}]}
        revised = {"items": [item(title="New", change="first new thing"),
                             item(title="New", change="second new thing")]}
        rechecked = {"items": [{"index": 1, "title": "New", "exists": "yes", "where": [self.REAL]},
                               {"index": 2, "title": "New", "exists": "no"}]}
        got = cycle_exists.final(checked, revised, rechecked, first)
        self.assertEqual([c["exists"] for c in got], ["yes", "no"])


def load_eval():
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("cycle_exists_eval", str(REPO / "bin" / "cycle-exists-eval"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class EvalTest(unittest.TestCase):
    """bin/cycle-exists-eval: past items against the code of their day, scored."""

    def setUp(self):
        self.eval = load_eval()
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_it_scores_finds_drops_and_made_up_lines(self):
        cases = {"cases": [
            {"id": "a#1", "expect": "yes", "paths": ["brain/cron.toml"], "repeat_of": None},
            {"id": "a#2", "expect": "partly", "paths": ["hands/lib/teeny_hands/x/"], "repeat_of": 880},
            {"id": "a#3", "expect": "no", "paths": [], "repeat_of": None}]}
        (self.out / "cases.json").write_text(json.dumps(cases))
        real = lambda path: {"path": path, "line": 3, "what": "w", "real": True}  # noqa: E731
        rows = [
            {"id": "a#1", "run": 1, "exists": "yes", "where": [real("brain/cron.toml")], "turn": {"ok": True, "cost_usd": 0.2}},
            {"id": "a#1", "run": 2, "exists": "partly", "where": [real("brain/cron.toml")], "turn": {"ok": True}},
            {"id": "a#2", "run": 1, "exists": "partly", "where": [real("hands/lib/teeny_hands/x/posting_rules.py")],
             "repeat_of": {"issue": 880, "grade": "too-early"}, "turn": {"ok": True}},
            {"id": "a#2", "run": 2, "exists": "partly", "where": [real("bin/lib/broker.py")], "turn": {"ok": True}},
            {"id": "a#3", "run": 1, "exists": "yes", "where": [real("bin/lib/broker.py"),
                                                          {"path": "x.py", "line": 1, "real": False}], "turn": {"ok": True}},
            {"id": "a#3", "run": 2, "exists": "no", "where": [], "turn": {"ok": False}}]
        (self.out / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        got = self.eval.score(self.out, self.out / "cases.json")["summary"]
        self.assertEqual(got["found_existing"], 1.0)
        self.assertEqual(got["found_in_right_place"], 0.75)
        self.assertEqual(got["wrong_drops"], 1)
        self.assertEqual(got["new_items_dropped"], 1)
        self.assertEqual(got["right_drops"], 0.5)
        self.assertEqual(got["said_exists_for_new"], 0.5)
        self.assertEqual(got["citations_real"], 0.833)
        self.assertEqual(got["repeat_recall"], 0.5)
        self.assertEqual(got["repeat_precision"], 1.0)
        self.assertEqual(got["runs_agree"], 0.333)
        self.assertEqual(got["failed_turns"], 1)
        self.assertTrue((self.out / "score.json").exists())
        first = self.eval.score(self.out, self.out / "cases.json", max_run=1)["summary"]
        self.assertEqual(first["turns"], 3)
        self.assertTrue((self.out / "score.r1.json").exists())

    def test_a_repeat_is_scored_by_issue_or_change_and_nothing_never_matches(self):
        self.assertTrue(self.eval._same_attempt({"change": "g36c1", "grade": "hurt"}, "g36c1"))
        self.assertTrue(self.eval._same_attempt({"issue": 880}, 880))
        self.assertTrue(self.eval._same_attempt({"issue": "#880"}, 880))
        self.assertFalse(self.eval._same_attempt({"grade": "hurt"}, None))
        self.assertFalse(self.eval._same_attempt({"change": "g36c1"}, 880))

    def test_a_replayed_cycle_sees_only_the_issues_open_before_it(self):
        issues = [{"number": 880, "labels": [{"name": "cycle:2026-12-04"}]},
                  {"number": 1065, "labels": [{"name": "evolve:cycle"}, {"name": "cycle:2026-12-09"}]},
                  {"number": 1100, "labels": [{"name": "cycle:2026-12-10"}]}]
        gh = self.eval.gh_as_of("2026-12-09", lambda args: json.dumps(issues))
        self.assertEqual([i["number"] for i in json.loads(gh(["issue", "list", "--repo", "r"]))], [880])
        self.assertEqual(json.loads(self.eval.gh_as_of("2026-12-09", lambda a: '{"x": 1}')(["issue", "view"])), {"x": 1})

    def test_a_half_written_row_is_cut_before_the_next(self):
        results = self.out / "results.jsonl"
        results.write_text(json.dumps({"id": "a#1", "run": 1, "exists": "no"}) + "\n" + '{"id": "a#2", "ru')
        self.eval.repair(results)
        self.assertEqual(self.eval.done(results), {("a#1", 1)})
        with results.open("a") as fh:
            fh.write(json.dumps({"id": "a#2", "run": 1, "exists": "no"}) + "\n")
        self.assertEqual(len(self.eval.rows(results)), 2)

    def test_a_replay_runs_the_live_core_not_the_snapshot_s(self):
        cases = self.out / "cases.json"
        cases.write_text(json.dumps({"cases": [{"id": "2026-12-09#1", "cycle": "2026-12-09", "sha": "abc"}]}))
        day = self.out / "cycles" / "2026-12-09"
        (day / "facts").mkdir(parents=True)
        (day / "plan.json").write_text("{}")
        (day / "audit.md").write_text("a")
        seen = {}

        def stage(out, date, ctx):
            seen["ask"] = os.environ.get("CYCLE_ASK")
            seen["root"] = self.eval.cycle.ROOT
            (out / "exists.json").write_text(json.dumps({"counts": {}}))
        live = ["docker", "compose", "-f", "/live/deploy/compose.yaml", "exec", "-T", "spine", "bin/ask"]
        args = __import__("argparse").Namespace(cases=str(cases), date="2026-12-09", out=str(self.out / "o"))
        for unset in (None, "  "):  # blank is unset, as ask_command reads it
            with unittest.mock.patch.object(self.eval.cycle, "CYCLES", self.out / "cycles"), \
                    unittest.mock.patch.object(self.eval.cycle, "ask_command", lambda: live), \
                    unittest.mock.patch.object(self.eval.cycle, "stage_exists", stage), \
                    unittest.mock.patch.object(self.eval, "snapshot", lambda sha, into: into), \
                    unittest.mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("CYCLE_ASK", None)
                if unset is not None:
                    os.environ["CYCLE_ASK"] = unset
                self.eval.replay_cycle(args)
            self.assertEqual(seen["ask"], "docker compose -f /live/deploy/compose.yaml exec -T spine bin/ask")
            self.assertNotEqual(seen["root"], self.eval.cycle.ROOT)

    def test_the_clone_knows_nothing_after_its_commit(self):
        import subprocess
        src = self.out / "src"
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(src)]
        subprocess.run(["git", "init", "-q", str(src)], check=True)
        for n in (1, 2):
            (src / "f.txt").write_text(f"v{n}\n")
            subprocess.run([*git, "add", "f.txt"], check=True)
            subprocess.run([*git, "commit", "-q", "-m", f"v{n}"], check=True)
        first = subprocess.run([*git, "rev-list", "--max-parents=0", "HEAD"], capture_output=True, text=True,
                               check=True).stdout.strip()
        saved = self.eval.cycle.ROOT
        self.eval.cycle.ROOT = src
        try:
            clone = self.eval.snapshot(first, self.out / "clone")
        finally:
            self.eval.cycle.ROOT = saved
        self.assertEqual((clone / "f.txt").read_text(), "v1\n")
        log = subprocess.run(["git", "-C", str(clone), "log", "--all", "--oneline"], capture_output=True, text=True,
                             check=True).stdout
        self.assertEqual(len(log.splitlines()), 1)
        refs = subprocess.run(["git", "-C", str(clone), "for-each-ref"], capture_output=True, text=True).stdout
        self.assertEqual(refs, "")


if __name__ == "__main__":
    unittest.main()

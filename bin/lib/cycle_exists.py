"""Does my code already do it? (bin/cycle's `exists` stage; docs/evolve.md).

My plan is written by a turn with no tools, so it proposes changes without
reading any code. On 2026-12-09 it filed #1065, a cap on cold X replies, while
`X_REPLY_RESERVE` already was one (posting_rules.py), and #1066, a daily job
for a count that `brain/cron.toml` already ran every morning. The audit before
it had read-only tools, but it searched before the plan had proposed anything,
and its turns went to the ledgers.

So after the plan, each item gets one read-only Claude Code turn with one
question: does the code already do this, or part of it? It answers
`yes`, `partly` or `no`, with the lines it read, what is missing, the
searches it ran, and whether the item repeats an earlier attempt. Code then
checks every line it cites.

When something is already there, what the check found goes back to the
plan: the same model, the same prompt, then its first plan and the check's
answers (brain/cycle/revise.md). It writes the plan again, extending what
exists or replacing what is done, into plan.revised.json, and each item it
replaced is checked; one it rewrote keeps its first check, since it now
extends the lines that check read. When CYCLE_EXISTS is `on`, the
file stage files that plan (the first one if the revise failed) and, last:

- `yes`, with a cited line that is real: not filed (filed.json `already`);
- a repeat of an attempt graded hurt, no-effect, regressed, rejected, parked
  or lost, that says nothing different: not filed;
- `partly`: filed with an "Already in code" section naming the lines, so
  whoever builds it extends them;
- anything else, a failed turn included: filed as before.

CYCLE_EXISTS is `on` by default. `shadow` runs the check and the revise and
writes their files but files the first plan as it was, to compare the two
(bin/cycle-exists-eval replays past plans and cycles).
`off` skips the stage."""

from __future__ import annotations

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

Json = dict[str, Any]

MODES = ("off", "shadow", "on")
MODEL = os.environ.get("CYCLE_EXISTS_MODEL", "claude-sonnet-5-5")
MAX_TURNS = int(os.environ.get("CYCLE_EXISTS_TURNS", "30"))
TIMEOUT = int(os.environ.get("CYCLE_EXISTS_TIMEOUT", "420"))
PARALLEL = max(1, int(os.environ.get("CYCLE_EXISTS_PARALLEL", "4")))
BUDGET_USD = float(os.environ.get("CYCLE_EXISTS_BUDGET_USD", "2"))
#: It reads code only: no ledgers, no GitHub, nothing it could write. No shell at all: a path
#: denial binds Read, Grep and Glob, but not a command, and `git grep --no-index` reads files git
#: does not track (secrets/ among them), `ls` lists state/, and `git log --output=` writes. On the
#: replays shell was 19 of about 970 calls, each one Glob or Grep could make.
TOOLS = ["Read", "Grep", "Glob"]
VERDICTS = ("yes", "partly", "no")
#: An earlier attempt with one of these grades did not work: repeating it needs a reason.
FAILED = {"hurt", "no-effect", "regressed", "rejected", "parked", "lost"}
#: How many earlier attempts each item is compared with, how many title words
#: they must share, and what share of the shorter title that must be.
SIMILAR_MAX = 4
SIMILAR_WORDS = 2
SIMILAR_MIN = 0.25
_WORD = re.compile(r"[a-z0-9_]{3,}")
_STOP = frozenset("the and for with that this from into when what who why how are not but its was has have "
                  "can will them they their than then each every one two any all own out per day days "
                  "make let give keep stop instead before after only so tool"
                  .split())
#: Never cited: not in git, or a secret.
NOT_IN_GIT = ("state", "secrets", ".git")


def mode() -> str:
    """CYCLE_EXISTS: `off`, `shadow` or `on` (the default)."""
    value = (os.environ.get("CYCLE_EXISTS") or "on").strip().lower()
    return value if value in MODES else "on"


def _stem(word: str) -> str:
    """Crudely: replies/reply, holds/hold, budgets/budget, rejecting/reject."""
    for end, keep in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if word.endswith(end) and len(word) - len(end) >= 3 and not word.endswith("ss"):
            return word[: -len(end)] + keep
    return word


def _words(text: str) -> set[str]:
    return {_stem(w) for w in _WORD.findall(text.lower()) if w not in _STOP} - _STOP


def similar(item: Json, tried: Any, n: int = SIMILAR_MAX) -> list[Json]:
    """The earlier attempts (tried_before.json: cycle issues and evolve
    changes) whose titles share the most words with ITEM's title.

    Titles only, and the share of the shorter one: on 2026-12-09 "Cap cold
    replies in my X hand…" shared "cap", "daily" and "reply" with #880's
    "Reserve part of my daily X reply cap…", which a Jaccard score over the
    title and its file paths put at 0.1, so the check never saw #880."""
    mine = _words(str(item.get("title") or ""))
    if not mine or not isinstance(tried, dict):
        return []
    scored = []
    for kind, key in (("cycle_issues", "issue"), ("evolve_failed", "id")):
        for entry in tried.get(kind) or []:
            if not isinstance(entry, dict) or not entry.get("title"):
                continue
            theirs = _words(str(entry["title"]))
            shared = mine & theirs
            if len(shared) < SIMILAR_WORDS or not theirs:
                continue
            score = len(shared) / min(len(mine), len(theirs))
            if score >= SIMILAR_MIN:
                # A change that merged and then hurt or did nothing failed: its outcome is its grade.
                grade = entry["outcome"] if entry.get("outcome") in FAILED else entry.get("verdict")
                scored.append((score, {"issue" if key == "issue" else "change": entry.get(key),
                                       "title": entry["title"], "grade": grade,
                                       **({"verdict": entry["verdict"]} if grade != entry.get("verdict") else {}),
                                       "cycle": entry.get("cycle")}))
    scored.sort(key=lambda s: -s[0])
    return [e for _, e in scored[:n]]


def _item_view(item: Json) -> Json:
    return {k: item.get(k) for k in ("title", "problem", "change", "files", "interface") if item.get(k)}


def prompt(item: Json, earlier: list[Json], prompts: Path) -> str:
    text = (prompts / "exists.md").read_text()
    return (text.replace("{{item}}", json.dumps(_item_view(item), indent=1))
            .replace("{{earlier}}", json.dumps(earlier, indent=1) if earlier else "[] (none found)"))


def parse(text: str) -> Json | None:
    """The answer's JSON object: the last fenced block, else the last
    top-level object that has `exists`."""
    for block in reversed(re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text or "", re.DOTALL)):
        try:
            got = json.loads(block)
        except ValueError:
            continue
        if isinstance(got, dict) and "exists" in got:
            return got
    starts = [i for i, c in enumerate(text or "") if c == "{"]
    for start in reversed(starts):
        depth = 0
        for j in range(start, len(text)):
            depth += {"{": 1, "}": -1}.get(text[j], 0)
            if depth == 0:
                try:
                    got = json.loads(text[start:j + 1])
                except ValueError:
                    break
                if isinstance(got, dict) and "exists" in got:
                    return got
                break
    return None


def cite_ok(root: Path, path: Any, line: Any) -> bool:
    """Whether PATH:LINE is a real line of a file in the checkout at ROOT. A
    citation with no line shows nothing, so it is not one."""
    if not isinstance(path, str) or not path.strip():
        return False
    text = path.strip()
    rel = Path(text[2:] if text.startswith("./") else text)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts or rel.parts[0] in NOT_IN_GIT:
        return False
    target = root / rel
    if not target.is_file():
        return False
    try:
        number = int(line)
    except (TypeError, ValueError):
        return False
    try:
        with target.open("rb") as fh:
            count = sum(1 for _ in fh)
    except OSError:
        return False
    return 1 <= number <= count


def verdict(raw: Json | None, root: Path, earlier: list[Json]) -> Json:
    """RAW, the turn's answer, checked: each cited line is real, `yes` needs
    at least one, and `repeat_of` names an attempt it was shown."""
    if not isinstance(raw, dict):
        return {"exists": "unknown", "why": "no answer"}
    exists = str(raw.get("exists") or "").strip().lower()
    where = []
    for w in raw.get("where") or []:
        if isinstance(w, dict):
            where.append({"path": str(w.get("path") or ""), "line": w.get("line"), "what": str(w.get("what") or ""),
                          "real": cite_ok(root, w.get("path"), w.get("line"))})
    real = [w for w in where if w["real"]]
    out: Json = {"exists": exists if exists in VERDICTS else "unknown", "where": where,
                 "searched": [str(s) for s in raw.get("searched") or []][:40],
                 "missing": str(raw.get("missing") or "")[:600], "note": str(raw.get("note") or "")[:600]}
    if out["exists"] in ("yes", "partly") and not real:
        # It says something is there and cannot show one real line of it.
        out["why"] = f"answered {out['exists']} with no real line"
        out["exists"] = "unknown"
    attempt = _shown(raw.get("repeat_of"), earlier)
    if attempt:
        key = "issue" if attempt.get("issue") is not None else "change"
        out["repeat_of"] = {key: attempt[key], "grade": attempt.get("grade"), "title": attempt.get("title")}
        out["different"] = str(raw.get("different") or "").strip()[:400]
    return out


def _shown(repeat: Any, earlier: list[Json]) -> Json | None:
    """The earlier attempt REPEAT names, among those the turn was shown: a
    cycle issue by number (`880`, `#880`) or an evolve change by its id."""
    text = str(repeat if repeat is not None else "").strip().lstrip("#")
    if not text or text == "null":
        return None
    for e in earlier:
        if e.get("issue") is not None and str(e["issue"]) == text:
            return e
        if e.get("change") is not None and str(e["change"]) == text:
            return e
    return None


def attempt_name(repeat: Json) -> str:
    return f"#{repeat['issue']}" if repeat.get("issue") is not None else f"change {repeat.get('change')}"


def check_item(item: Json, earlier: list[Json], *, root: Path, prompts: Path, claude: Callable[..., Json],
               day: Path, stage: str) -> Json:
    answer = claude(prompt(item, earlier, prompts), model=MODEL, cwd=root, tools=TOOLS, max_turns=MAX_TURNS,
                    timeout=TIMEOUT, cost_log=day / "cost.jsonl", stage=stage, budget_usd=BUDGET_USD)
    got = verdict(parse(answer.get("text") or ""), root, earlier)
    got["turn"] = {k: answer.get(k) for k in ("ok", "cost_usd", "turns", "seconds", "error")}
    return got


def check_plan(plan: Any, *, root: Path, prompts: Path, tried: Any, claude: Callable[..., Json], day: Path,
               items: list[Json] | None = None, stage: str = "exists") -> Json:
    """Every item of PLAN (or ITEMS) checked, PARALLEL at a time; one that
    fails is `unknown` and files as before."""
    items = items if items is not None else [i for i in (plan or {}).get("items") or [] if isinstance(i, dict)]

    def one(pair: tuple[int, Json]) -> Json:
        n, item = pair
        earlier = similar(item, tried)
        try:
            got = check_item(item, earlier, root=root, prompts=prompts, claude=claude, day=day, stage=f"{stage}-{n}")
        except Exception as exc:  # noqa: BLE001 - one item failing leaves it to file as before
            got = {"exists": "unknown", "why": f"{type(exc).__name__}: {str(exc)[:300]}"}
        return {"index": n, "title": item.get("title"), "earlier": earlier, **got}

    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        checked = list(pool.map(one, enumerate(items, 1)))
    counts = {v: sum(1 for c in checked if c["exists"] == v) for v in (*VERDICTS, "unknown")}
    return {"items": checked, "counts": counts}


def blocks(c: Json) -> str | None:
    """Why the file stage, with CYCLE_EXISTS=on, leaves the item out; None to file it."""
    if c.get("exists") == "yes":
        line = next((w for w in c.get("where") or [] if w.get("real")), {})
        return f"already in code: {line.get('path')}:{line.get('line')}"
    repeat = c.get("repeat_of")
    if isinstance(repeat, dict) and str(repeat.get("grade") or "") in FAILED and not c.get("different"):
        return f"repeats {attempt_name(repeat)} ({repeat['grade']}) and says nothing different"
    return None


def apply(plan: Any, checked: Json | None) -> tuple[Any, list[Json]]:
    """PLAN as the file stage files it with CYCLE_EXISTS=on: items the check
    blocks taken out (and returned, with why), and a `partly` item given the
    lines it should build on (`existing`, rendered as "Already in code")."""
    if not isinstance(plan, dict) or not isinstance(plan.get("items"), list) or not checked:
        return plan, []
    kept, left = [], []
    for n, item in enumerate(plan["items"], 1):
        c = check_of(checked, n, item)
        if not c:
            kept.append(item)
            continue
        why = blocks(c)
        if why:
            left.append({"title": item.get("title"), "why": why})
            continue
        if c.get("exists") == "partly":
            item = {**item, "existing": [{"path": w["path"], "line": w.get("line"), "what": w.get("what")}
                                         for w in c.get("where") or [] if w.get("real")][:5]}
        kept.append(item)
    return {**plan, "items": kept}, left


def check_of(checked: Json, n: int, item: Any) -> Json | None:
    """The check of ITEM, the Nth of its plan: the one with its place and
    title, so two items with one title keep their own; else by title."""
    if not isinstance(item, dict):
        return None
    items = [c for c in checked.get("items") or [] if isinstance(c, dict)]
    by_place = next((c for c in items if c.get("index") == n and c.get("title") == item.get("title")), None)
    return by_place or next((c for c in items if c.get("title") == item.get("title")), None)


# --- sending what it found back to the plan -------------------------------------------

def worth_revising(checked: Json | None) -> bool:
    """Whether the plan should hear what the check found: something it asks
    for is already in code, or it repeats an earlier attempt."""
    return any(c.get("exists") in ("yes", "partly") or c.get("repeat_of")
               for c in (checked or {}).get("items") or [])


def findings(checked: Json) -> list[Json]:
    """What the check found, as the plan's revise turn reads it: real lines only."""
    out = []
    for c in checked.get("items") or []:
        entry: Json = {"item": c.get("index"), "title": c.get("title"), "exists": c.get("exists"),
                       "missing": c.get("missing") or "", "note": c.get("note") or "",
                       "where": [f"{w['path']}:{w.get('line')}: {w.get('what')}"
                                 for w in c.get("where") or [] if w.get("real")][:6]}
        if c.get("repeat_of"):
            entry["repeat_of"] = c["repeat_of"]
            entry["different"] = c.get("different") or ""
        out.append(entry)
    return out


def revised_plan(raw: Any, first: Any) -> Json | None:
    """RAW, the revise turn's answer, when it is a whole plan: three to six
    items, every one of which the file stage would take (cycle_file.validate,
    with the interface, failure modes and states when the first plan had
    them). None otherwise, and the first plan stands."""
    import cycle_file  # the filing contract, in the same folder

    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        return None
    if not 3 <= len(raw["items"]) <= 6 or not all(isinstance(i, dict) for i in raw["items"]):
        return None
    spec = any(i.get("interface") for i in (first or {}).get("items") or [] if isinstance(i, dict))
    good, _ = cycle_file.validate(raw, spec=spec)
    return raw if len(good) == len(raw["items"]) else None


def _same(a: Json, b: Json) -> bool:
    return all(a.get(k) == b.get(k) for k in ("title", "change", "files"))


def _rewritten(revised: Json) -> dict[str, str]:
    """Each rewritten item's title now, to its title in the first plan."""
    return {str(r.get("now")): str(r.get("title")) for r in revised.get("revision") or []
            if isinstance(r, dict) and r.get("did") == "rewritten" and r.get("now") and r.get("title")}


def to_recheck(first: Any, revised: Json, checked: Json) -> list[Json]:
    """The items of REVISED to check again: the new ones. An item kept word
    for word keeps its check, and so does a rewritten one: it now extends the
    lines that check read, so a second turn would read them again (on the
    2026-12-09 replay it cost as much as the first check and said `partly`
    of all four). A rewritten item whose first plan's title no check knows
    is checked like a new one."""
    old = [i for i in (first or {}).get("items") or [] if isinstance(i, dict)]
    known = {c.get("title") for c in checked.get("items") or []}
    repeats = {c.get("title") for c in checked.get("items") or [] if c.get("repeat_of")}
    was = _rewritten(revised)

    def again(i: Json) -> bool:
        if any(_same(i, o) for o in old):
            # Kept: a repeat whose problem now says what is different is asked again,
            # so the check's `different` can say it and stop blocking it.
            return i["title"] in repeats and not any(o.get("problem") == i.get("problem") for o in old
                                                     if o.get("title") == i["title"])
        return was.get(i["title"]) not in known
    return [i for i in revised["items"] if again(i)]


def carried(c: Json, title: str) -> Json:
    """A rewritten item's first check, carried over: its lines still name
    what to extend. A `yes` becomes `partly`, since the item was rewritten
    to build on that code rather than dropped, and the repeat it was is not
    carried: the rewrite says what is different."""
    keep = {k: v for k, v in c.items() if k not in ("repeat_of", "different", "title", "exists")}
    exists = "partly" if c.get("exists") in ("yes", "partly") else c.get("exists")
    return {**keep, "title": title, "exists": exists, "carried_from": c.get("title")}


def final(checked: Json, revised: Json, rechecked: Json, plan: Any = None) -> list[Json]:
    """One check per item of REVISED: its recheck when it was checked again,
    else the first check of the same item, or of the item it was rewritten
    from (carried). An item called rewritten that is word for word the first
    plan's keeps its first check as it was: a `yes` stays `yes`. Two items
    with one title keep their own checks, as in `check_of`: a check is
    matched to its item (by place, by the words it kept, by the order it was
    checked again), never handed to every item that shares the title."""
    old = [o for o in (plan or {}).get("items") or [] if isinstance(o, dict)]
    was = _rewritten(revised)
    rechecked_items = [c for c in (rechecked or {}).get("items") or [] if isinstance(c, dict)]
    # The rechecks answer `to_recheck`'s items in their order (`check_plan`
    # keeps it), and those items are REVISED's own: match by the item, so a
    # kept item is never handed its same-titled neighbour's recheck.
    recheck_for: dict[int, Json] = {}
    if old:
        for pos, item in enumerate(to_recheck(plan, revised, checked)):
            if pos < len(rechecked_items):
                recheck_for[id(item)] = rechecked_items[pos]
    # Each first-plan item's own check, by its place and title (`check_of`).
    first_for_old = [check_of(checked, n, o) for n, o in enumerate(old, 1)]
    used_old: set[int] = set()

    def take_old(match: Callable[[Json], bool]) -> int | None:
        for k, o in enumerate(old):
            if k not in used_old and match(o):
                used_old.add(k)
                return k
        return None

    # With no first plan handed in, checks are consumed by title in the
    # order they were made, so same-titled items still keep their own.
    spare: dict[str, list[Json]] = {}
    for c in rechecked_items if not old else []:
        spare.setdefault(str(c.get("title")), []).append(c)
    first_spare: dict[str, list[Json]] = {}
    for c in checked.get("items") or []:
        if isinstance(c, dict):
            first_spare.setdefault(str(c.get("title")), []).append(c)

    def take_spare(queue: dict[str, list[Json]], title: str) -> Json | None:
        rows = queue.get(title) or []
        return rows.pop(0) if rows else None

    out = []
    for n, i in enumerate(revised["items"], 1):
        title = i["title"]
        c: Json | None = recheck_for.get(id(i)) or take_spare(spare, title)
        if c is None and old:
            k = take_old(lambda o: _same(i, o))
            if k is not None:
                c = first_for_old[k]
            if c is None and was.get(title) is not None:
                k = take_old(lambda o: o.get("title") == was[title])
                if k is not None and first_for_old[k]:
                    # Rewritten, its title kept or not: it builds on what the first check found.
                    c = carried(first_for_old[k], title)
            if c is None:
                k = take_old(lambda o: o.get("title") == title)
                if k is not None:
                    c = first_for_old[k]
        if c is None and not old:
            origin = was.get(title)
            origin_check = take_spare(first_spare, origin) if origin is not None else None
            if origin_check is not None:
                c = carried(origin_check, title)
            else:
                c = take_spare(first_spare, title)
        if c is None:
            c = {"title": title, "exists": "unknown", "why": "not checked"}
        out.append({**c, "index": n})
    return out


def to_file(plan: Any, checked: Json | None, revised: Any) -> tuple[Any, list[Json]]:
    """What the file stage files with CYCLE_EXISTS=on: the revised plan when
    the revise turn answered one, else the first, and in either case the
    items still found to be in code left out and the partly ones annotated
    (apply)."""
    checked = checked or {}
    revision = checked.get("revision") or {}
    if isinstance(revised, dict) and revision.get("ok") and revision.get("final"):
        clean = {k: v for k, v in revised.items() if k != "revision"}
        return apply(clean, {"items": revision["final"]})
    return apply(plan, checked)

You are checking one change that my evolve cycle's plan wants to file as a public issue. The plan was written without reading any code. Your one job is to find out whether my code already does what this change asks for, or part of it, so that nobody builds a second copy of something that is already there.

## What you have

- Three read-only tools: Read, Grep and Glob. There is no shell, and you cannot write anything. List a folder with Glob (`home/tools/*`), search with Grep, read with Read.
- Your working directory is a checkout of my repository. `AGENTS.md` is its map. `state/` and `secrets/` are closed to you, and hold no code.

## How to search

1. Say to yourself, in plain words, what behaviour the change adds: "a limit on replies to strangers", "a daily job that records a count". Search for that behaviour, not for the new file the change proposes: a new file name never exists yet, and finding nothing under it proves nothing.
2. Look where that behaviour would live:
   - the hand or module the change's files point at (`hands/lib/teeny_hands/<hand>/`, `bin/lib/`, `core/src/`);
   - my settings: grep for `number_setting(`, `hand.number(`, `hand.flag(` and `os.environ.get(` next to the behaviour's words;
   - my cron jobs: `brain/cron.toml` and `evals/cron.pinned.toml`;
   - my tools: `home/tools/<name>/` (each has `run.py`, `run.sh` or `run`);
   - my prompts and playbooks: `brain/agents/`, `brain/playbooks/`.
3. Grep for at least three different words for the behaviour (for a reply cap: `cold`, `reserve`, `reply_cap`). Read what you find before you judge it.
4. Check each file the change names: does it exist already, and what does it do today?
5. Compare the change with each earlier attempt listed below. It is a repeat when it asks for the same behaviour in the same place, whatever its title says.

## The change

```json
{{item}}
```

## Earlier attempts that look like it

Each with what became of it (`hurt`, `no-effect`, `regressed`: it was tried and did not work).

```json
{{earlier}}
```

## Your answer

Answer with one JSON object and nothing else:

```
{
  "missing": "what the change adds that no code does today, in one or two sentences; empty when nothing",
  "exists": "yes|partly|no",
  "where": [{"path": "repo-relative path", "line": 123, "what": "what that code already does, in one sentence"}],
  "repeat_of": null,
  "different": "",
  "searched": ["each search you ran, as you ran it"],
  "note": "one or two sentences: what is left for the change to do, or why it is new, and where it belongs"
}
```

Write `missing` first, then decide from it, by the change's core: the behaviour its title promises.

- `yes`: the core is already there and working. What is left is at most a number, a threshold, a time window, wording, or one more input to a check that already exists. That is a setting change or a small edit, not something to build, and building it would make a second copy.
- `partly`: code already does part of the core itself (the same trigger and the same effect, for some of the cases), and `missing` extends it.
- `no`: the core is not there. Code the change would sit in, call, be graded by, or copy from does not make it `partly`: list it in `where` anyway, so the builder starts from it.

Two examples. A change asks for three retries when a mail fails to send; the mail hand already retries twice with backoff, set by a constant: `yes`. A change asks for a weekly summary of what I spent; the wallet hand already logs every payment, but nothing sums or reports them: `no`, with the payment log in `where`.

- Every `where` entry is a line you read this turn, with its real path and line number. Code checks each one.
- `repeat_of`: the number of an earlier attempt that asked for the same behaviour, built or not, or null. `different`: when it repeats one, what this change does that the earlier one did not; empty when nothing.
- These words may reach a public issue: no people's names or handles, and no links.

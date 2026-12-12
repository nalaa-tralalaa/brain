---

# Your plan, checked against the code

You already answered once. That first plan is below. You wrote it without reading any code, so after it a read-only check searched my repository for each item, one item at a time: does my code already do this, or part of it? What it found is below that. Every line it cites is one it read, and code has checked that each one exists. Its `missing` says what the item adds that no code does today.

Write the plan again, with what the check found. Everything above still holds: the same rules, the same map, public-safe, the same shape.

## The first plan

```json
{{plan}}
```

## What the check found, item by item

```json
{{findings}}
```

## How to use it

- `no`: nothing does it yet. Keep the item. When the check's `where` names code it should sit in or call, name that code in `change` and its file in `files`.
- `partly`: rewrite the item to extend what is there, not to build beside it. Its `change` names each existing piece by `path:line` and says what it adds to it (the check's `missing`). Its `files` are the existing files it changes; a new file only for what has no home yet. Its `interface`, `acceptance` and `metric` follow the new scope. When what is missing is too small to be worth an issue of its own, replace the item.
- `yes`: my code already does it. Replace the item with the next most valuable gap from the audit, the findings or my learnings, one no item of this plan already covers. When all that is left is a different number for a setting that already exists, say which setting in `why`.
- `repeat_of`: the item repeats an earlier attempt. Keep it only when it says, in `problem`, what it does that the earlier one did not and why that should work where the other did not. Otherwise replace it.
- `unknown`: the check failed. Keep the item as it was.
- A replacement was not checked. Build it on code the audit or this check names wherever you can, and name that code.
- Keep four or five items, at most two frozen and at least two that are not.

## Your answer

The whole plan again, in the same shape as your first answer, with every field of every item, and one more key at the top level, `revision`, one entry for each item of the first plan, in its order:

```
"revision": [{"title": "the first plan's title", "did": "kept|rewritten|replaced", "now": "the title it has now", "why": "one sentence, from what the check found"}]
```

Answer with that one JSON object and nothing else.

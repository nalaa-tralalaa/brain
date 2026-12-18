"""What Teeny heard (`listen_heard`): one row per thing a scan brought in,
keyed on its source and the source's own id, with when it was first and last
heard and its score then. A scan shows a thing only while it is fresh, so the
evening's scan does not hand the mind the morning's stories again; a digest
reads the last days back for whoever wants them (build-idea, the morning
post, the evolve loop's evidence), without asking any source again.

It writes only state/hands.db, so `DRY_RUN` does not apply (as hands/hn's
`hn_watch`). Old rows go after KEEP_DAYS.
"""

from __future__ import annotations

import json
from typing import Any, Iterable, Mapping

from .. import hand

KEEP_DAYS = 30
#: What a row keeps besides its key and times: the item's other fields.
_EXTRA = ("by", "at", "topic", "tags", "summary", "kind", "story_id", "language", "about_me")

_CREATE = """
CREATE TABLE IF NOT EXISTS listen_heard (
    source     TEXT NOT NULL,
    ref        TEXT NOT NULL,
    title      TEXT NOT NULL,
    url        TEXT,
    link       TEXT,
    score      INTEGER,
    comments   INTEGER,
    extra      TEXT NOT NULL DEFAULT '{}',
    first_seen REAL NOT NULL,
    last_seen  REAL NOT NULL,
    PRIMARY KEY (source, ref)
);
"""
SCHEMA = _CREATE + "CREATE INDEX IF NOT EXISTS listen_heard_first ON listen_heard (first_seen);"

Json = dict[str, Any]


def db():
    conn = hand.open_db(SCHEMA)
    # Rows heard before an unreadable score was told apart from a
    # measured zero sit in NOT NULL columns, where "no reading yet"
    # had to pose as 0 and then outranked a later genuine negative.
    # Rebuild once with nullable columns: NULL is no measured
    # reading, and the loudest-reading merge can tell the two apart.
    cols = {row["name"]: row for row in conn.execute("PRAGMA table_info(listen_heard)")}
    if cols.get("score") is not None and cols["score"]["notnull"]:
        with hand.transaction(conn):
            conn.execute("ALTER TABLE listen_heard RENAME TO listen_heard_unmeasured")
            conn.execute(_CREATE)
            conn.execute("INSERT INTO listen_heard SELECT * FROM listen_heard_unmeasured")
            conn.execute("DROP TABLE listen_heard_unmeasured")
            conn.execute("CREATE INDEX IF NOT EXISTS listen_heard_first ON listen_heard (first_seen)")
    return conn


def _int(value: Any, *, nonnegative: bool = False) -> int | None:
    """A score or count for the INTEGER columns: the plain integer a
    source sent, within what SQLite holds, or None when no such reading
    was sent. The sources already read their counts this way
    (`sources._count`); this gate is the second line, so a shape `int()`
    would truncate or raise on -- a float, a bool, a word, an Infinity,
    a count past 2**63 -- can never crash the record transaction or be
    stored as a number nobody sent. A comment count may not be negative
    (the sources enforce the same per field; a score may, for HN and
    Lobsters). An unreadable reading stays None, apart from a measured
    0: `record` excludes it from the loudest-reading merge instead of
    letting it pose as a zero nobody measured."""
    if type(value) is not int or not (-(2**63) <= value <= 2**63 - 1):
        return None
    return value if value >= 0 or not nonnegative else None


def _loudest(kept: int | None, reading: int | None) -> int | None:
    """The stored score or count after one more reading: the loudest
    measured one. An unreadable reading changes nothing, and with no
    measured reading at all the row keeps NULL, no measured loudness
    (a brief omits it, as it omits a measured 0)."""
    if reading is None:
        return kept
    return reading if kept is None else max(kept, reading)


def record(items: Iterable[Mapping[str, Any]]) -> dict[tuple[str, str], float]:
    """Keeps each item (its score and comments as of now) and answers when
    each was first heard, by (source, ref)."""
    now = hand.now()
    first: dict[tuple[str, str], float] = {}
    conn = db()
    try:
        with hand.transaction(conn):
            conn.execute("DELETE FROM listen_heard WHERE last_seen < ?", (now - KEEP_DAYS * 86400,))
            for item in items:
                key = (str(item["source"]), str(item["ref"]))
                extra = {k: item[k] for k in _EXTRA if item.get(k) not in (None, "", [])}
                row = conn.execute("SELECT extra, score, comments FROM listen_heard WHERE source = ? AND ref = ?", key).fetchone()
                if row is not None:
                    # A sparser rescan (a topic query, no about-me hit) must
                    # not erase what an earlier scan heard, as score's MAX
                    # already keeps the loudest reading.
                    try:
                        kept = json.loads(row["extra"] or "{}")
                    except ValueError:
                        kept = {}
                    if isinstance(kept, dict):
                        extra = {**{k: v for k, v in kept.items() if k in _EXTRA}, **extra}
                extra = json.dumps(extra, ensure_ascii=False)
                # The loudest measured reading wins, as MAX did; an
                # unreadable one is excluded from that merge, so a
                # float rescan of a downvoted story cannot raise its
                # stored -3 to a zero nobody measured.
                score = _loudest(row["score"] if row is not None else None, _int(item.get("score")))
                comments = _loudest(row["comments"] if row is not None else None,
                                    _int(item.get("comments"), nonnegative=True))
                conn.execute(
                    "INSERT INTO listen_heard (source, ref, title, url, link, score, comments, extra, first_seen, last_seen)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT (source, ref) DO UPDATE SET title = excluded.title, url = excluded.url,"
                    " link = excluded.link, score = excluded.score,"
                    " comments = excluded.comments, extra = excluded.extra, last_seen = excluded.last_seen",
                    (key[0], key[1], str(item.get("title") or ""), item.get("url"), item.get("link"),
                     score, comments, extra, now, now),
                )
                row = conn.execute("SELECT first_seen FROM listen_heard WHERE source = ? AND ref = ?", key).fetchone()
                first[key] = float(row["first_seen"])
    finally:
        conn.close()
    return first


def _item(row: Mapping[str, Any]) -> Json:
    out: Json = {"source": row["source"], "ref": row["ref"], "title": row["title"]}
    for key in ("url", "link"):
        if row[key]:
            out[key] = row[key]
    for key in ("score", "comments"):
        if row[key] is not None:
            out[key] = row[key]
    try:
        extra = json.loads(row["extra"] or "{}")
    except ValueError:
        extra = {}
    out.update({k: v for k, v in extra.items() if k in _EXTRA})
    out["heard"] = row["first_seen"]
    return out


def digest(days: int, max_per_source: int) -> Json:
    """What was heard in the last `days` days, by source, the loudest first
    (score, then comments), at most `max_per_source` each; what mentioned
    Teeny itself is listed whole under `about_me`."""
    since = hand.now() - days * 86400
    conn = db()
    try:
        rows = conn.execute(
            "SELECT * FROM listen_heard WHERE first_seen >= ? ORDER BY score DESC, comments DESC, first_seen DESC",
            (since,),
        ).fetchall()
    finally:
        conn.close()
    by_source: dict[str, list[Json]] = {}
    about_me: list[Json] = []
    counts: dict[str, int] = {}
    for row in rows:
        item = _item(row)
        counts[item["source"]] = counts.get(item["source"], 0) + 1
        if item.get("about_me"):
            about_me.append(item)
            continue
        listed = by_source.setdefault(item["source"], [])
        if len(listed) < max_per_source:
            listed.append(item)
    return {"days": days, "counts": counts, "about_me": about_me, "heard": by_source}

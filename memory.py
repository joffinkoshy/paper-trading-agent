"""Memory for the paper-trading-agent v2 — four tiers over SQLite.

PAPER TRADING ONLY. Simulated trades, no broker, no real orders.

Tiers (ARCHITECTURE.md section 1, ``memory.py`` row; checklist sections 6-8):
  * working    — in-run buffer only, lost when the run ends (checklist 6.1).
  * episodic   — ``episodes`` table: timestamped (goal, steps, outcome,
                 reflection), retrievable by symbol / time (checklist 6.2).
  * semantic   — ``lessons`` table: distilled facts detached from any single
                 event (checklist 6.3). Written here and by ``learning.py``.
  * procedural — ``strategies`` table: the skill library of named, tested
                 rule sets (checklist 6.4). Written by ``strategies.py`` /
                 ``research.py``; read here.

Retrieval (checklist 6.5): keyword + symbol + recency, with re-ranking —
no vector store (stdlib only, no paid APIs, no keys). A query is scored
per candidate as keyword hits + symbol match + recency decay, then
re-ranked so the most keyword-relevant recent rows come first.

Consolidation (checklist 6.6): :func:`consolidate` summarises old episodes
into semantic lessons and prunes low-signal rows so the store does not
grow unboundedly. It never invents a cause: a consolidated lesson reports
only the observed counts and the episode ids it came from.

All persistence goes through ``db.py`` (``connect()`` / ``init_db()``) —
this module never imports sqlite3 and never creates tables itself. It is
a hard dependency: ``db.py`` must exist next to this file (it does in v2).

Usage (planner / agent code):
    from memory import Memory
    mem = Memory()                      # agent.db next to this file
    mem.remember_episode(run_id=3, symbol="TCS.NS", goal="intraday ORB",
                         steps=[...], outcome="fail",
                         reflection="Entered after the breakout faded.")
    mem.recall("ORB breakout failed", kind="episodes", symbol="TCS.NS")
    mem.consolidate()
"""

import json
import os
import re
from collections import deque
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import db

_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(_HERE, "agent.db")
_TZ = ZoneInfo("Asia/Kolkata")

# Consolidation policy (checklist 6.6). These are housekeeping choices,
# not market data: old episodes are summarised, not silently deleted, and
# only low-signal rows (no reflection, non-failure outcome) are pruned.
CONSOLIDATE_OLDER_THAN_DAYS = 30   # episodes older than this are summarised
PRUNE_OLDER_THAN_DAYS = 90         # low-signal episodes older than this go
MAX_EPISODES = 500                 # hard cap on the episodes table
MIN_GROUP_SIZE = 3                 # episodes needed before a pattern is a lesson
WORKING_CAPACITY = 50              # working-memory buffer size (checklist 6.1)

_STOPWORDS = frozenset(
    "a an the and or of to in on for with at by is was were be been it its "
    "this that these those i we you he she they as from re".split()
)


def _now():
    """Current time as Asia/Kolkata ISO text, matching db.py's convention."""
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _parse_ts(ts):
    """Parse an ISO timestamp string; unparseable/missing -> None."""
    if not ts:
        return None
    try:
        dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
        return dt.replace(tzinfo=_TZ)
    except ValueError:
        return None


def _age_days(ts):
    dt = _parse_ts(ts)
    if dt is None:
        return 0.0
    return max(0.0, (datetime.now(_TZ) - dt).total_seconds() / 86400.0)


def _keywords(text):
    """Lowercased content words from free text (for keyword retrieval)."""
    words = re.findall(r"[a-z0-9]+(?:\.[a-z]+)?", (text or "").lower())
    return {w for w in words if w not in _STOPWORDS and len(w) > 1}


def _score(query_words, text, ts, symbol=None, row_symbol=None):
    """Retrieval score: keyword hits + symbol match + recency decay.

    Returns (score, keyword_hits). Recency is a tie-breaker, not the
    driver: a keyword-relevant old row beats a keyword-irrelevant new one.
    """
    hits = len(query_words & _keywords(text))
    recency = 1.0 / (1.0 + _age_days(ts))          # 1.0 today, ~0.03 at 30d
    symbol_bonus = 2.0 if (symbol and row_symbol == symbol) else 0.0
    return 3.0 * hits + symbol_bonus + recency, hits


class WorkingMemory:
    """Short-term / working memory (checklist 6.1).

    The current run's context only: goal, recent steps, recent tool
    outputs. Held in a bounded in-memory buffer and lost when the run
    ends — nothing here is written to the database.
    """

    def __init__(self, capacity=WORKING_CAPACITY):
        self._buf = deque(maxlen=capacity)

    def add(self, item):
        """Append one item (any JSON-able value, e.g. a step dict)."""
        self._buf.append({"ts": _now(), "item": item})

    def recent(self, n=10):
        """The last ``n`` items, most recent first."""
        return [e["item"] for e in list(self._buf)[-n:]][::-1]

    def find(self, symbol):
        """Buffered items mentioning ``symbol`` (most recent first)."""
        return [e["item"] for e in reversed(self._buf)
                if symbol in json.dumps(e["item"], default=str)]

    def clear(self):
        self._buf.clear()

    def __len__(self):
        return len(self._buf)


class Memory:
    """The four memory tiers over the SQLite store (via ``db.py``)."""

    def __init__(self, db_path=None):
        self.db_path = db_path or DEFAULT_DB_PATH
        self.working = WorkingMemory()

    # -- plumbing ------------------------------------------------------
    def _conn(self):
        """Open an initialised connection. Caller owns closing it."""
        return db.init_db(self.db_path)

    # -- episodic (checklist 6.2) --------------------------------------
    def remember_episode(self, run_id, symbol, goal, steps, outcome,
                         reflection="", ts=None):
        """Append one episode row. ``steps`` is a list of step dicts.

        Returns the new episode id.
        """
        conn = self._conn()
        try:
            cur = conn.execute(
                "INSERT INTO episodes (run_id, ts, symbol, goal, steps_json,"
                " outcome, reflection) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (run_id, ts or _now(), symbol, goal,
                 json.dumps(steps, default=str), outcome, reflection),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def episodes_for(self, symbol=None, run_id=None, since=None, limit=50):
        """Episodes filtered by symbol / run / earliest ts, newest first."""
        conn = self._conn()
        try:
            sql = ("SELECT * FROM episodes WHERE 1=1")
            args = []
            if symbol is not None:
                sql += " AND symbol = ?"
                args.append(symbol)
            if run_id is not None:
                sql += " AND run_id = ?"
                args.append(run_id)
            if since is not None:
                sql += " AND ts >= ?"
                args.append(since)
            sql += " ORDER BY ts DESC, id DESC LIMIT ?"
            args.append(limit)
            return [dict(r) for r in conn.execute(sql, args)]
        finally:
            conn.close()

    # -- semantic (checklist 6.3) --------------------------------------
    def remember_lesson(self, symbol, setup, what_failed, why, change):
        """Store one distilled lesson. Returns the new lesson id.

        Duplicate lessons (same symbol + setup + what_failed) are not
        stored twice — the existing id is returned instead (checklist 6.3:
        duplicates merged).
        """
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT id FROM lessons WHERE symbol = ? AND setup = ?"
                " AND what_failed = ?",
                (symbol, setup, what_failed),
            ).fetchone()
            if row:
                return row["id"]
            cur = conn.execute(
                "INSERT INTO lessons (created_ts, symbol, setup, what_failed,"
                " why, change) VALUES (?, ?, ?, ?, ?, ?)",
                (_now(), symbol, setup, what_failed, why, change),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def lessons_for(self, symbol=None, setup=None, limit=10):
        """Lessons for a symbol/setup, most-applied then most-recent first.

        The planner reads these before deciding (ARCHITECTURE.md s.3 step 2).
        """
        conn = self._conn()
        try:
            sql = "SELECT * FROM lessons WHERE 1=1"
            args = []
            if symbol is not None:
                sql += " AND symbol = ?"
                args.append(symbol)
            if setup is not None:
                sql += " AND setup = ?"
                args.append(setup)
            sql += " ORDER BY applied_count DESC, created_ts DESC, id DESC LIMIT ?"
            args.append(limit)
            return [dict(r) for r in conn.execute(sql, args)]
        finally:
            conn.close()

    # -- procedural (checklist 6.4) ------------------------------------
    def strategies(self, mode=None, status="active"):
        """Named skills from the strategies table (the skill library).

        A repeated task reuses a saved strategy instead of re-deriving it.
        """
        conn = self._conn()
        try:
            sql = "SELECT * FROM strategies WHERE 1=1"
            args = []
            if mode is not None:
                sql += " AND mode = ?"
                args.append(mode)
            if status is not None:
                sql += " AND status = ?"
                args.append(status)
            sql += " ORDER BY name"
            return [dict(r) for r in conn.execute(sql, args)]
        finally:
            conn.close()

    def get_strategy(self, name):
        """One strategy by name, or None."""
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT * FROM strategies WHERE name = ?", (name,)
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    # -- retrieval (checklist 6.5) -------------------------------------
    def recall(self, query, kind="episodes", symbol=None, top_k=5):
        """Hybrid retrieval: keyword + symbol + recency, with re-ranking.

        ``kind`` is "episodes", "lessons" or "strategies". Returns up to
        ``top_k`` rows as dicts, each with ``_score`` and ``_hits`` added,
        ordered by score (keyword relevance first, recency as tie-breaker).
        With an empty query, returns the most recent rows for the symbol.
        """
        if kind not in ("episodes", "lessons", "strategies"):
            raise ValueError(f"unknown recall kind: {kind!r}")
        conn = self._conn()
        try:
            if kind == "episodes":
                text_cols = ("goal", "outcome", "reflection", "steps_json")
                table = "episodes"
            elif kind == "lessons":
                text_cols = ("setup", "what_failed", "why", "change")
                table = "lessons"
            else:
                text_cols = ("name", "mode", "source_desc", "rules_json")
                table = "strategies"
            sql = f"SELECT * FROM {table} WHERE 1=1"
            args = []
            if symbol is not None:
                sql += " AND symbol = ?" if kind != "strategies" else ""
                if kind != "strategies":
                    args.append(symbol)
            # Strategies have no symbol column: filter by symbol in text.
            rows = [dict(r) for r in conn.execute(sql, args)]
        finally:
            conn.close()

        query_words = _keywords(query)
        scored = []
        for row in rows:
            text = " ".join(str(row.get(c) or "") for c in text_cols)
            if kind == "strategies" and symbol:
                text += " " + symbol  # symbol match counts as a keyword hit
            score, hits = _score(query_words, text, row.get("ts")
                                 or row.get("created_ts"),
                                 symbol=symbol,
                                 row_symbol=row.get("symbol"))
            # With a non-empty query, drop rows with no keyword hit and no
            # symbol match — recency alone must not surface junk.
            if query_words and hits == 0 and row.get("symbol") != symbol:
                continue
            row["_score"] = round(score, 3)
            row["_hits"] = hits
            scored.append(row)
        scored.sort(key=lambda r: (r["_score"], r.get("id", 0)), reverse=True)
        return scored[:top_k]

    # -- consolidation & forgetting (checklist 6.6) --------------------
    def consolidate(self, older_than_days=CONSOLIDATE_OLDER_THAN_DAYS,
                    prune_older_than_days=PRUNE_OLDER_THAN_DAYS,
                    max_episodes=MAX_EPISODES, min_group_size=MIN_GROUP_SIZE):
        """Summarise old episodes into lessons; prune low-signal rows.

        1. Episodes older than ``older_than_days`` are grouped by
           (symbol, goal). A group of >= ``min_group_size`` becomes one
           semantic lesson reporting only observed counts and episode ids
           — no invented cause.
        2. Low-signal episodes (no reflection, outcome not a failure) older
           than ``prune_older_than_days`` are deleted.
        3. Duplicate lessons (same symbol + setup + what_failed) are
           merged, keeping the newest.
        4. If the episodes table still exceeds ``max_episodes``, the oldest
           low-signal rows are deleted until it fits.

        Returns a summary dict of what was done. Never deletes a failure
        episode or an episode with a reflection.
        """
        conn = self._conn()
        try:
            cutoff = (datetime.now(_TZ) - timedelta(days=older_than_days)
                      ).strftime("%Y-%m-%d %H:%M:%S")
            prune_cutoff = (datetime.now(_TZ)
                            - timedelta(days=prune_older_than_days)
                            ).strftime("%Y-%m-%d %H:%M:%S")

            # 1. Summarise old episodes into lessons.
            old = [dict(r) for r in conn.execute(
                "SELECT * FROM episodes WHERE ts < ? ORDER BY ts", (cutoff,))]
            groups = {}
            for ep in old:
                groups.setdefault((ep["symbol"], ep["goal"]), []).append(ep)
            lessons_created = 0
            for (symbol, goal), eps in sorted(groups.items()):
                if len(eps) < min_group_size:
                    continue
                fails = sum(1 for e in eps
                            if "fail" in (e["outcome"] or "").lower()
                            or "loss" in (e["outcome"] or "").lower())
                passes = sum(1 for e in eps
                             if "pass" in (e["outcome"] or "").lower()
                             or "win" in (e["outcome"] or "").lower()
                             or "profit" in (e["outcome"] or "").lower())
                ids = ", ".join(str(e["id"]) for e in eps)
                what_failed = (
                    f"Consolidated pattern over {len(eps)} episodes for "
                    f"{symbol} / {goal}: {fails} failed, {passes} passed, "
                    f"{len(eps) - fails - passes} other outcome(s)."
                )
                why = (f"Summary of episodes {ids} dated "
                       f"{eps[0]['ts']} to {eps[-1]['ts']}. Underlying cause "
                       f"not diagnosed here — read the episode reflections.")
                change = ("Before re-running this goal for this symbol, read "
                          "the listed episodes' reflections and do not repeat "
                          "a failing step unchanged.")
                existing = conn.execute(
                    "SELECT id FROM lessons WHERE symbol = ? AND setup = ?"
                    " AND what_failed = ?", (symbol, goal, what_failed)
                ).fetchone()
                if existing:
                    continue
                conn.execute(
                    "INSERT INTO lessons (created_ts, symbol, setup,"
                    " what_failed, why, change) VALUES (?, ?, ?, ?, ?, ?)",
                    (_now(), symbol, goal, what_failed, why, change),
                )
                lessons_created += 1

            # 2. Prune old low-signal episodes (never failures, never
            #    episodes carrying a reflection).
            cur = conn.execute(
                "DELETE FROM episodes WHERE ts < ?"
                " AND (reflection IS NULL OR reflection = '')"
                " AND LOWER(COALESCE(outcome, '')) NOT LIKE '%fail%'"
                " AND LOWER(COALESCE(outcome, '')) NOT LIKE '%loss%'",
                (prune_cutoff,),
            )
            pruned = cur.rowcount

            # 3. Merge duplicate lessons, keeping the newest of each set.
            dupes = conn.execute(
                "SELECT symbol, setup, what_failed, MAX(id) AS keep_id,"
                " COUNT(*) AS n FROM lessons"
                " GROUP BY symbol, setup, what_failed HAVING n > 1"
            ).fetchall()
            deduped = 0
            for d in dupes:
                cur = conn.execute(
                    "DELETE FROM lessons WHERE symbol = ? AND setup = ?"
                    " AND what_failed = ? AND id != ?",
                    (d["symbol"], d["setup"], d["what_failed"], d["keep_id"]),
                )
                deduped += cur.rowcount

            # 4. Enforce the hard cap on episodes, oldest low-signal first.
            count = conn.execute("SELECT COUNT(*) AS n FROM episodes"
                                 ).fetchone()["n"]
            if count > max_episodes:
                cur = conn.execute(
                    "DELETE FROM episodes WHERE id IN ("
                    "  SELECT id FROM episodes"
                    "  WHERE (reflection IS NULL OR reflection = '')"
                    "  AND LOWER(COALESCE(outcome, '')) NOT LIKE '%fail%'"
                    "  AND LOWER(COALESCE(outcome, '')) NOT LIKE '%loss%'"
                    "  ORDER BY ts ASC LIMIT ?)",
                    (count - max_episodes,),
                )
                pruned += cur.rowcount

            conn.commit()
            remaining_eps = conn.execute(
                "SELECT COUNT(*) AS n FROM episodes").fetchone()["n"]
            remaining_lessons = conn.execute(
                "SELECT COUNT(*) AS n FROM lessons").fetchone()["n"]
            return {
                "episodes_summarised": len(old),
                "lessons_created": lessons_created,
                "episodes_pruned": pruned,
                "lessons_deduped": deduped,
                "episodes_remaining": remaining_eps,
                "lessons_remaining": remaining_lessons,
            }
        finally:
            conn.close()


# -- module-level convenience wrappers (default DB) --------------------
_default = None


def _mem(db_path=None):
    global _default
    if db_path is not None:
        return Memory(db_path)
    if _default is None:
        _default = Memory()
    return _default


def recall(query, kind="episodes", symbol=None, top_k=5, db_path=None):
    """Module-level recall against the default (or given) database."""
    return _mem(db_path).recall(query, kind, symbol, top_k)


def remember_episode(run_id, symbol, goal, steps, outcome, reflection="",
                     ts=None, db_path=None):
    return _mem(db_path).remember_episode(run_id, symbol, goal, steps,
                                          outcome, reflection, ts)


def remember_lesson(symbol, setup, what_failed, why, change, db_path=None):
    return _mem(db_path).remember_lesson(symbol, setup, what_failed, why,
                                         change)


def consolidate(db_path=None, **kwargs):
    """Module-level consolidate against the default (or given) database."""
    return _mem(db_path).consolidate(**kwargs)

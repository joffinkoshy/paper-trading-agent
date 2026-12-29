"""Post-trade review / learning for the paper-trading-agent v2.

PAPER TRADING ONLY. Simulated trades, no broker, no real orders.

Learning lives in the harness, not the weights (checklist 7.1): after
each run or backtest, :func:`review_run` writes lessons (what failed,
why, what changes) to the ``lessons`` table, and the planner reads the
applicable lessons before deciding (ARCHITECTURE.md s.3 steps 2 and 4).
No LLM is involved — the review is rule-based over the run's own
recorded rows (episodes, trades, journal), so every lesson is traceable
to a row id. Nothing is invented: where the cause is not in the record,
the lesson says so instead of guessing one.

Functions:
  review_run(run_id) -> [Lesson]   post-trade review of one run
  lessons_for(symbol, setup)       applicable lessons, most-applied first
  mark_applied(lesson_id)          record that a lesson was used (applied_count)
  mistake_log(symbol)              the mistake log, newest first
  critique_plan(symbol, setup, action_text)
                                   pre-execution critique (checklist 8.3)

All persistence goes through ``db.py`` (``connect()`` / ``init_db()``) —
this module never imports sqlite3 and never creates tables itself. Lesson
writes go through ``memory.Memory.remember_lesson`` so duplicates are
merged in one place.
"""

import os
from datetime import datetime
from zoneinfo import ZoneInfo

import db
import journal
import memory

_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(_HERE, "agent.db")
_TZ = ZoneInfo("Asia/Kolkata")


def _now():
    """Current time as Asia/Kolkata ISO text, matching db.py's convention."""
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _lesson_exists(conn, symbol, setup, what_failed):
    row = conn.execute(
        "SELECT id FROM lessons WHERE symbol = ? AND setup = ?"
        " AND what_failed = ?",
        (symbol, setup, what_failed),
    ).fetchone()
    return row["id"] if row else None


def _add_lesson(mem, conn, symbol, setup, what_failed, why, change, out):
    """Append a lesson unless an identical one already exists.

    ``out`` collects only newly created lessons (the review's return
    value); duplicates are skipped, not re-counted.
    """
    if _lesson_exists(conn, symbol, setup, what_failed):
        return
    lesson_id = mem.remember_lesson(symbol, setup, what_failed, why, change)
    row = conn.execute(
        "SELECT * FROM lessons WHERE id = ?", (lesson_id,)).fetchone()
    if row:
        out.append(dict(row))


def _is_failure(outcome):
    text = (outcome or "").lower()
    return "fail" in text or "loss" in text or "stopped" in text


def review_run(run_id, db_path=None):
    """Post-trade review of one run -> list of newly written lessons.

    Reads the run's own rows only: its ``episodes``, the ``trades`` inside
    its start/end window (trades carry no run_id — ARCHITECTURE.md s.2),
    and ``halt`` journal entries in the same window. Each lesson states
    what failed, why (from the recorded numbers/reflection, or an honest
    "cause not recorded"), and what changes. A run with no rows, or with
    nothing that failed, yields an empty list — a clean run writes no
    lessons. The review itself is journalled as a ``review`` entry.
    """
    db_path = db_path or DEFAULT_DB_PATH
    mem = memory.Memory(db_path)
    conn = db.init_db(db_path)
    try:
        run = conn.execute(
            "SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if run is None:
            return []
        run = dict(run)
        start, end = run["started_ts"], run["ended_ts"] or _now()

        episodes = [dict(r) for r in conn.execute(
            "SELECT * FROM episodes WHERE run_id = ? ORDER BY ts", (run_id,))]
        trades = [dict(r) for r in conn.execute(
            "SELECT * FROM trades WHERE ts >= ? AND ts <= ? ORDER BY ts",
            (start, end))]
        halts = [dict(r) for r in conn.execute(
            "SELECT * FROM journal WHERE kind = 'halt'"
            " AND ts >= ? AND ts <= ? ORDER BY ts", (start, end))]

        new_lessons = []

        # 1. Losing closed trades: one lesson per trade, numbers verbatim.
        def _lost(t):
            if t["status"] != "closed":
                return False
            pnl = (t["pnl_after_costs"] if t["pnl_after_costs"] is not None
                   else t["pnl"])
            return pnl is not None and pnl < 0

        losing = [t for t in trades if _lost(t)]
        for t in losing:
            pnl = (t["pnl_after_costs"] if t["pnl_after_costs"] is not None
                   else t["pnl"])
            entry = t["price"]
            exit_price = t["exit_price"]
            stop, target = t["stop"], t["target"]
            what_failed = (
                f"Lost ₹{abs(pnl):.2f} after costs on {t['symbol']} "
                f"({t['side']} {t['qty']} @ ₹{entry:.2f}, "
                f"strategy {t['strategy'] or 'unknown'})"
            )
            why_bits = [f"exited at ₹{exit_price:.2f}" if exit_price else
                        "exit price not recorded"]
            if stop:
                why_bits.append(f"stop was ₹{stop:.2f}")
            if target:
                why_bits.append(f"target was ₹{target:.2f}")
            if t["reason"]:
                why_bits.append(f"entry reason: {t['reason']}")
            why = "; ".join(why_bits) + ". Cause beyond these numbers not recorded."
            change = ("Before re-entering this setup for this symbol, check "
                      "the stop distance and that the target is at least "
                      "1.5R from entry; if the stop is wide, reduce size so "
                      "the risk stays within 0.5% of capital.")
            _add_lesson(mem, conn, t["symbol"], t["strategy"] or "unknown",
                        what_failed, why, change, new_lessons)

        # 2. Repeated losses on the same symbol+setup in this run: one
        #    escalated lesson (checklist 8.2: a repeated failure must not
        #    fail the same way a second time without a change).
        loss_groups = {}
        for t in losing:
            loss_groups.setdefault((t["symbol"], t["strategy"] or "unknown"),
                                   []).append(t)
        for (symbol, setup), ts_ in sorted(loss_groups.items()):
            if len(ts_) < 2:
                continue
            total = sum((t["pnl_after_costs"] if t["pnl_after_costs"] is not None
                         else t["pnl"] or 0.0) for t in ts_)
            what_failed = (f"{len(ts_)} losing trades on {symbol} / {setup} "
                           f"in run {run_id} (₹{abs(total):.2f} after costs)")
            why = (f"Trades {', '.join(str(t['id']) for t in ts_)} all lost "
                   f"in the same run. Cause beyond the trade rows not recorded.")
            change = (f"Pause the {setup} setup for {symbol} until this is "
                      f"reviewed; do not re-enter it in the next run without "
                      f"a changed rule.")
            _add_lesson(mem, conn, symbol, setup, what_failed, why, change,
                        new_lessons)

        # 3. Failed episodes: the episode's own reflection is the lesson.
        for ep in episodes:
            if not _is_failure(ep["outcome"]):
                continue
            what_failed = (f"Episode {ep['id']} failed: {ep['goal']} "
                           f"for {ep['symbol']} (outcome: {ep['outcome']})")
            why = ep["reflection"] or ("No reflection was recorded for this "
                                       "episode — cause not recorded.")
            change = ("Re-plan this goal with this reflection in context "
                      "before the next attempt; do not repeat the failing "
                      "steps unchanged.")
            _add_lesson(mem, conn, ep["symbol"], ep["goal"], what_failed,
                        why, change, new_lessons)

        # 4. Halts in the run window: the halt text is the lesson.
        for h in halts:
            what_failed = f"Trading halted in run {run_id}: {h['text']}"
            why = (f"Halt recorded at {h['ts']} for {h['symbol'] or 'all symbols'}. "
                   f"Cause beyond the halt text not recorded.")
            change = ("Respect the halt: do not resume trading until the "
                      "halt condition (daily loss, consecutive losses, or "
                      "square-off) has cleared, and log the resume.")
            _add_lesson(mem, conn, h["symbol"] or "", "risk-halt",
                        what_failed, why, change, new_lessons)

        if new_lessons:
            journal.log_review(
                "",  # run-level review: no single symbol
                f"Post-trade review of run {run_id} ({run['goal'] or 'no goal'}): "
                f"{len(new_lessons)} lesson(s) written — " +
                "; ".join(f"[{l['symbol'] or '-'} / {l['setup']}] "
                          f"{l['what_failed']}" for l in new_lessons),
                db_path=db_path)
        return new_lessons
    finally:
        conn.close()


def lessons_for(symbol, setup=None, top_k=5, db_path=None):
    """Applicable lessons for the planner to read before deciding.

    Most-applied first, then most recent — a lesson that has already
    changed behaviour is the most proven one. The planner should call
    :func:`mark_applied` for each lesson it actually uses.
    """
    return memory.Memory(db_path or DEFAULT_DB_PATH).lessons_for(
        symbol, setup, limit=top_k)


def mark_applied(lesson_id, db_path=None):
    """Record that a lesson was applied to a decision.

    Increments ``applied_count`` and stamps ``last_applied_ts``. Returns
    True if the lesson exists, False otherwise.
    """
    conn = db.init_db(db_path or DEFAULT_DB_PATH)
    try:
        cur = conn.execute(
            "UPDATE lessons SET applied_count = applied_count + 1,"
            " last_applied_ts = ? WHERE id = ?", (_now(), lesson_id))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def mistake_log(symbol=None, limit=20, db_path=None):
    """The mistake log: lessons (failures) newest first, optionally per symbol.

    This is what the pre-execution critique (ARCHITECTURE.md s.3 step 4)
    checks a plan against.
    """
    conn = db.init_db(db_path or DEFAULT_DB_PATH)
    try:
        sql = "SELECT * FROM lessons WHERE 1=1"
        args = []
        if symbol is not None:
            sql += " AND symbol = ?"
            args.append(symbol)
        sql += " ORDER BY created_ts DESC, id DESC LIMIT ?"
        args.append(limit)
        return [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


def critique_plan(symbol, setup, action_text, db_path=None):
    """Pre-execution (prospective) critique (checklist 8.3).

    Returns the applicable lessons whose text shares a keyword with the
    planned action — a plan matching a known past error is flagged BEFORE
    execution, so the planner can revise or stop. An empty list means no
    known error pattern matches this plan (not that the plan is safe).
    """
    lessons = lessons_for(symbol, setup, top_k=10, db_path=db_path)
    plan_words = memory._keywords(action_text)
    flagged = []
    for lesson in lessons:
        lesson_words = memory._keywords(
            " ".join([lesson["setup"] or "", lesson["what_failed"] or "",
                      lesson["why"] or "", lesson["change"] or ""]))
        matched = sorted(plan_words & lesson_words)
        if matched:
            flagged.append({"lesson": lesson, "matched_keywords": matched})
    return flagged

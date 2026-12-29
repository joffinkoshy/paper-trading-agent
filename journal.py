"""Trade journal for the paper-trading-agent v2 — over the ``journal`` table.

PAPER TRADING ONLY. Simulated trades, no broker, no real orders.

Every signal, rejection, fill, halt and post-trade review is logged here,
so any past run can be reconstructed from the journal alone (checklist
9.10: observability / audit trail). The journal is the agent's audit
trail; the planner writes to it at every step of ARCHITECTURE.md s.3.

Kinds (ARCHITECTURE.md section 2, ``journal`` table comment):
  signal    — a strategy produced a signal (buy/sell/hold + reason)
  rejection — a signal was NOT acted on, and why (risk check, halt, cap)
  fill      — a simulated fill (paper only) with price/qty/cost
  halt      — a circuit breaker fired (daily-loss halt, max losses, square-off)
  review    — a post-trade / post-run review note

All persistence goes through ``db.py`` (``connect()`` / ``init_db()``) —
this module never imports sqlite3 and never creates tables itself.

CLI (ARCHITECTURE.md section 6: ``python agent.py journal`` is the thin
wrapper; this is the standalone entry point):
    python journal.py --days 7            # readable report, last 7 days
    python journal.py --days 30 --kind fill
    python journal.py --all               # everything in the journal
"""

import argparse
import os
import sys
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import db

_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(_HERE, "agent.db")
_TZ = ZoneInfo("Asia/Kolkata")

KINDS = ("signal", "rejection", "fill", "halt", "review")


def _now():
    """Current time as Asia/Kolkata ISO text, matching db.py's convention."""
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


def log(kind, symbol, text, ts=None, db_path=None):
    """Log one journal entry. Returns the new row id.

    ``kind`` must be one of KINDS; anything else raises ValueError so a
    typo can never silently create a new, unreported kind.
    """
    if kind not in KINDS:
        raise ValueError(f"unknown journal kind: {kind!r} (expected one of {KINDS})")
    conn = db.init_db(db_path or DEFAULT_DB_PATH)
    try:
        cur = conn.execute(
            "INSERT INTO journal (ts, kind, symbol, text) VALUES (?, ?, ?, ?)",
            (ts or _now(), kind, symbol, text),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def log_signal(symbol, text, db_path=None, **kw):
    """A strategy produced a signal."""
    return log("signal", symbol, text, db_path=db_path, **kw)


def log_rejection(symbol, text, db_path=None, **kw):
    """A signal was not acted on, and why."""
    return log("rejection", symbol, text, db_path=db_path, **kw)


def log_fill(symbol, text, db_path=None, **kw):
    """A simulated fill (paper only)."""
    return log("fill", symbol, text, db_path=db_path, **kw)


def log_halt(symbol, text, db_path=None, **kw):
    """A circuit breaker fired."""
    return log("halt", symbol, text, db_path=db_path, **kw)


def log_review(symbol, text, db_path=None, **kw):
    """A post-trade / post-run review note."""
    return log("review", symbol, text, db_path=db_path, **kw)


def entries(kind=None, symbol=None, since=None, until=None, limit=500,
            db_path=None):
    """Journal rows, newest first, optionally filtered."""
    conn = db.init_db(db_path or DEFAULT_DB_PATH)
    try:
        sql = "SELECT * FROM journal WHERE 1=1"
        args = []
        if kind is not None:
            sql += " AND kind = ?"
            args.append(kind)
        if symbol is not None:
            sql += " AND symbol = ?"
            args.append(symbol)
        if since is not None:
            sql += " AND ts >= ?"
            args.append(since)
        if until is not None:
            sql += " AND ts <= ?"
            args.append(until)
        sql += " ORDER BY ts DESC, id DESC LIMIT ?"
        args.append(limit)
        return [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


def _parse_period(period):
    """Normalise ``period`` to (since, until) ISO timestamps.

    Accepts an int (days back from now), a "Nd" string, or "all".
    Returns (since, until); since is None for "all".
    """
    if period == "all":
        return None, _now()
    if isinstance(period, str) and period.endswith("d"):
        period = int(period[:-1])
    days = int(period)
    if days < 0:
        raise ValueError("period must be >= 0 days, or 'all'")
    since = (datetime.now(_TZ) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    return since, _now()


def report(period=7, db_path=None):
    """Return a readable text report of the journal for ``period``.

    ``period`` is days (int), a "Nd" string, or "all". The report covers
    trades (fills), reasons (signals + rejections), outcomes and reviews,
    grouped by day — plain text, so it reads the same in a terminal, a
    log file, or an email.
    """
    since, until = _parse_period(period)
    rows = entries(since=since, until=until, limit=10000, db_path=db_path)
    label = "all time" if since is None else f"last {period} day(s)"

    lines = [f"Trade journal — {label} (to {until} IST)",
             f"Entries: {len(rows)}"]
    if not rows:
        lines.append("No journal entries in this period.")
        return "\n".join(lines) + "\n"

    counts = Counter(r["kind"] for r in rows)
    lines.append("By kind: " + ", ".join(
        f"{k}={counts.get(k, 0)}" for k in KINDS if counts.get(k, 0)))
    lines.append("")

    # Group by day, newest day first; within a day, oldest entry first so
    # the day reads as a story: signal -> rejection/fill -> halt/review.
    by_day = {}
    for r in rows:
        by_day.setdefault(r["ts"][:10], []).append(r)
    for day in sorted(by_day, reverse=True):
        lines.append(f"== {day} ==")
        for r in sorted(by_day[day], key=lambda x: x["id"]):
            sym = r["symbol"] or "-"
            lines.append(f"  [{r['ts'][11:]}] {r['kind'].upper():9} {sym:14} {r['text']}")
        lines.append("")

    # Outcome summary: fills and halts are what a reader checks first.
    fills = [r for r in rows if r["kind"] == "fill"]
    halts = [r for r in rows if r["kind"] == "halt"]
    rejections = [r for r in rows if r["kind"] == "rejection"]
    if fills:
        lines.append(f"Fills: {len(fills)}")
        for r in fills:
            lines.append(f"  {r['ts'][:10]} {r['symbol'] or '-':14} {r['text']}")
    if rejections:
        lines.append(f"Rejections: {len(rejections)}")
        for r in rejections:
            lines.append(f"  {r['ts'][:10]} {r['symbol'] or '-':14} {r['text']}")
    if halts:
        lines.append(f"Halts: {len(halts)}")
        for r in halts:
            lines.append(f"  {r['ts'][:10]} {r['symbol'] or '-':14} {r['text']}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    """``journal`` CLI entry point."""
    ap = argparse.ArgumentParser(
        description="Paper-trading agent journal (simulated trades only).")
    ap.add_argument("--days", type=int, default=7,
                    help="Report window in days back from now (default 7)")
    ap.add_argument("--all", action="store_true",
                    help="Report the whole journal instead of a window")
    ap.add_argument("--kind", choices=list(KINDS),
                    help="Only show entries of this kind")
    ap.add_argument("--symbol", help="Only show entries for this symbol")
    ap.add_argument("--db", default=None, help="Path to agent.db")
    args = ap.parse_args(argv)

    if args.kind or args.symbol:
        since, until = _parse_period("all" if args.all else args.days)
        rows = entries(kind=args.kind, symbol=args.symbol, since=since,
                       until=until, db_path=args.db)
        if not rows:
            print("No matching journal entries.")
            return 0
        for r in rows:
            print(f"{r['ts']} {r['kind'].upper():9} {r['symbol'] or '-':14} {r['text']}")
        return 0
    print(report("all" if args.all else args.days, db_path=args.db), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Reflection agent — score recorded decisions once the outcome is observable.

Paper trading only. No broker, no real money, no API keys.

What this module does (TradingTeam-style orchestration, workstream 4)
----------------------------------------------------------------------
The rest of the team proposes, debates, trades and mutates. Nothing yet
goes back over a *recorded* decision once later evidence exists and asks
"was that call right, and what changes because of it?" That is this
module: :func:`reflect` scores real recorded decisions against real
later evidence — never a hypothetical outcome — and feeds the result
back into two places:

  (a) the specialist pool (``specialists`` table, owned by workstream 1):
      the specialist(s) involved in the scored decision gain one
      decision, one correct/wrong, and a recomputed weight;
  (b) the IR primitives' parameters: NOT rewritten here. A parameter
      change is a PROPOSAL, stored as JSON in the reflection row's
      ``changes_json`` (and returned), for the coordinator's integration
      step to apply. This module never edits ``ir.py`` or ``config.py``.

Weight rule (documented here, applied in :func:`_new_weight`)
-------------------------------------------------------------
``weight = 0.5 + 0.5 * (correct / max(decisions, 1))``, clamped to
[0.1, 1.5]. A specialist that has never been right trends to 0.5; one
that is always right trends to 1.0; the clamp keeps a long hot streak
from dominating the weighted vote (max 1.5) and a cold streak from
being silenced entirely (min 0.1). A specialist with 3+ consecutive
wrong outcomes gets status ``'demoted'``. The table has no streak
column, so consecutiveness is derived from the recorded reflections
themselves: the trailing run of ``'wrong'`` outcomes for that
specialist in the ``reflections`` table (most recent first), plus the
outcome being recorded now. Demotion never deletes the specialist and
never touches a specialist that was not involved in the scored
decision.

Hunt order (first kind available wins a pass)
---------------------------------------------
``reflect()`` hunts for scorable decisions in this order and scores
the first kind that has anything scorable:

  (a) RECORDED PAPER TRADES — ``trades`` rows with status ``'closed'``
      and a recorded ``exit_price`` / ``pnl_after_costs``. The call was
      right iff ``pnl_after_costs > 0``. The specialist involved is the
      trade's strategy name. The next-session daily close after the
      exit is fetched with ``market.get_daily`` (real Yahoo data) and
      recorded as exit-timing context; the outcome itself comes from
      the recorded P&L, never from the later price.
  (b) RECORDED STRATEGY-VARIANT DECISIONS — a variant row marked
      ``'active'`` (kept) that was LATER re-tested under the same
      ``variant_name`` (a later ``strategy_variants`` row). The keep
      decision was right iff the later re-test's OOS expectancy after
      costs is > 0. The prime recorded case: ``vwap_pullback_relvol``
      kept ACTIVE on 3-symbol evidence (+Rs 1.80/trade OOS, 32 RT,
      variant id 2, 2026-12-30 00:21:27) and then failing the
      11-symbol validation (OOS -Rs 17.54/trade, 118 RT; hold-out
      -Rs 75.60 over 34 RT; variant ids 39/47). The specialist
      involved is the variant name itself.
  (c) JOURNAL-RECORDED DEBATE VERDICTS — journal ``review`` entries
      recording a debate winner for a symbol with a date. Scored by
      the symbol's next-session daily close from ``market.get_daily``:
      a bear win followed by a down next session is right, a bull win
      followed by an up next session is right, the opposite is wrong,
      an unchanged close is inconclusive. No strategy specialist is
      involved in a debate, so a debate reflection updates no pool
      weight (recorded explicitly as such).

If NO scorable decision exists at all, :func:`reflect` returns
``{"reflected": [], "note": "no scorable recorded decision yet — ..."}``
honestly and records nothing. A decision whose subsequent evidence
does not exist yet (e.g. a debate whose next session has not closed)
is reported as pending, not scored and not recorded.

Storage contract (workstream 1 owns the tables)
------------------------------------------------
The ``specialists`` and ``reflections`` tables, and the
``db.update_specialist`` / ``db.add_reflection`` helpers, are being
added by workstream 1. This module codes against their EXACT
signatures::

    db.update_specialist(conn, name,
        {"weight":..., "decisions":..., "correct":..., "wrong":...,
         "status":..., "last_outcome":..., "updated_ts":...})
    db.add_reflection(conn,
        {"created_ts","decision_id","decision_kind","subject","outcome",
         "outcome_detail","what_learned","changes_json","journal_id"})

SIGNATURE DEVIATION (found on first run, 2026-12-30): the helper as
landed in db.py takes a specialist ID, not a name —
``db.update_specialist(conn, specialist_id, fields)``. A name passed
as the id silently updates zero rows, so this module tries the
quoted name call first and, on zero rows updated, resolves the id
via ``db.get_specialist`` and retries with the id; a zero-row result
after both attempts raises instead of reporting a phantom pool
change. ``db.add_reflection`` matches the quoted signature.
``db.get_specialist`` / ``db.add_specialist`` are used for reads and
temp-DB seeding when present.

If those helpers are not present yet (workstream 1 has not landed),
this module falls back to local helpers that execute the same
parameterised SQL on the passed connection, and says so in the
returned ``"storage"`` field (``"db_helpers"`` vs
``"local_fallback"``). UPDATE 2026-12-30 ~00:52 IST: workstream 1
HAS landed — the ``specialists`` / ``reflections`` / ``ir_programs``
tables are in db.py's SCHEMA_SQL and ``db.update_specialist`` /
``db.add_reflection`` / ``db.get_specialist`` exist, so the live path
uses them. If the tables themselves are absent — the real
``agent.db`` before workstream 1 lands — :func:`reflect` runs in
compute-only mode: it scores the decision from the real recorded
rows, returns the full reflection, and records NOTHING (no pool
change, no reflection row, no journal entry), with
``"recorded": False`` and a note saying the pool tables are not
present yet. Since the tables are now in SCHEMA_SQL, ``init_db``
recreates them on any database, so compute-only is a defensive
fallback that no longer triggers on a normally-initialised DB.
The tables are NEVER created in the real ``agent.db``
by this module; :func:`init_pool_tables` exists only for temp-DB
mechanics tests (see :func:`seed_specialist`).

Every recorded reflection also writes one journal ``review`` entry
(via ``journal.log_review``) so the audit trail stays complete.

Public API:
    reflect(decision_id=None, db_path=None) -> dict
    reflect_trade(trade_id, db_path=None) -> dict
    premise_review(strategy_name, db_path=None) -> dict
    init_pool_tables(conn)   # temp-DB testing only — see docstring
    seed_specialist(conn, name, ...)  # temp-DB testing only

Premise review (workstream 5 — deeper reflection)
--------------------------------------------------
Scoring a decision as 'wrong' says the call was wrong; it never asks
whether the PREMISE the strategy rests on is wrong. :func:`premise_review`
does that, but only for a strategy that has failed REPEATEDLY: 2+
recorded FAIL diagnoses for the strategy itself, 2+ recorded 'wrong'
reflections, or a variant that was kept ACTIVE and later refuted by a
wider re-test. One failure is a bad run; repeated failure across
different windows, symbol sets and parameter tweaks is evidence the
premise itself may not hold on NSE intraday data at the tested
granularity — and that is the question the review asks.

Two paths, both honest about what they are:

  (a) LLM available (``GROQ_API_KEY`` set in the environment): the LLM
      is called (stdlib ``urllib`` only, Groq OpenAI-compatible chat
      endpoint) and asked to write a short premise review — the premise
      as stated, the evidence against it with the real numbers from
      the diagnosis / reflection rows, a replacement premise, and a
      falsifiable prediction. The LLM text is ADVISORY: it is stored
      verbatim with its source labelled (``llm:groq:<model>``) and is
      never presented as measured fact. The key is read from the
      environment at runtime only; it is never logged, never written
      to the database, and never written to any file.
  (b) NO LLM available (the verified case): no conclusion is invented.
      The review records the STRUCTURED EVIDENCE that would support
      such a review — regime-mismatch summary, cost share of the
      loss, sample sizes, OOS expectancies, hold-out results — and
      the review field says verbatim: 'premise review not generated —
      no LLM available; structured evidence below'. The replacement
      premise is left as a pending proposal for a human (or a later
      LLM run) to draft from that evidence; its text is None, not
      fabricated.

A premise revision becomes a NEW hypothesis: it is written to the
``hypotheses`` table via ``db.add_hypothesis`` when that table/helper
exists (another workstream is adding it — this module never creates
that table and never edits ``db.py``), otherwise it is recorded in
the premise-review reflection row's ``changes_json`` as a pending
hypothesis proposal with its full text (or, on the no-LLM path, with
its full evidence and an explicit 'not yet drafted' status), and the
return value says the hypotheses-table write is pending. A premise
review NEVER silently edits a strategy: no rule, parameter or status
in ``strategies.py`` / the ``strategies`` table is touched, and no
pool weight is changed by a premise review (it is not a scored
decision — it records no right/wrong outcome on any specialist).

:func:`reflect` wires premise review in automatically: after scoring,
each distinct strategy behind the scored decisions gets at most one
premise review per pass (``premise_review`` itself also refuses to
re-record an identical review — same failure fingerprint — so a
second pass with no new failures records nothing new).

CLI:
    python reflection.py --reflect [--db PATH] [--decision-id ID]
    python reflection.py --premise-review STRATEGY [--db PATH]
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

import db as _db
import journal as _journal
import market as _market

_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(_HERE, "agent.db")
_TZ = ZoneInfo("Asia/Kolkata")

# The keep rule this module's proposals argue against (innovator.py):
# a variant is kept when OOS expectancy after costs > 0 over >= 10
# OOS round trips. Proposals below raise that bar.
KEEP_MIN_OOS_ROUND_TRIPS = 10

# Weight rule (see module docstring): 0.5 + 0.5 * accuracy, clamped.
WEIGHT_MIN = 0.1
WEIGHT_MAX = 1.5
DEMOTE_AFTER_WRONG = 3  # consecutive wrong outcomes -> status 'demoted'

DECISION_KINDS = ("trade", "proposal", "debate", "team", "variant",
                  "premise_review")
OUTCOMES = ("right", "wrong", "inconclusive")

# Premise review (workstream 5): a strategy qualifies as repeatedly
# failing when ANY of these holds — 2+ FAIL diagnoses for the strategy
# itself, 2+ recorded 'wrong' reflections, or a kept variant later
# refuted by a wider re-test (see _failure_evidence / _premise_triggered).
PREMISE_FAIL_THRESHOLD = 2
PREMISE_WRONG_THRESHOLD = 2

# Groq OpenAI-compatible chat endpoint (stdlib urllib only). The key
# comes ONLY from the GROQ_API_KEY environment variable at runtime;
# this module never stores, logs or writes any key value.
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "llama-3.3-70b-versatile"
PREMISE_REVIEW_NOT_GENERATED = (
    "premise review not generated — no LLM available; "
    "structured evidence below")

# DDL for the pool tables — TEMP-DB TESTING ONLY (quoted in the task).
# Never applied to the real agent.db until workstream 1 lands the tables.
POOL_DDL = """
CREATE TABLE IF NOT EXISTS specialists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE,
    kind TEXT,
    role TEXT,
    suited_regimes TEXT,
    suited_modes TEXT,
    weight REAL NOT NULL DEFAULT 1.0,
    decisions INTEGER NOT NULL DEFAULT 0,
    correct INTEGER NOT NULL DEFAULT 0,
    wrong INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    last_outcome TEXT,
    created_ts TEXT,
    updated_ts TEXT
);
CREATE TABLE IF NOT EXISTS reflections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_ts TEXT,
    decision_id TEXT,
    decision_kind TEXT,
    subject TEXT,
    outcome TEXT,
    outcome_detail TEXT,
    what_learned TEXT,
    changes_json TEXT,
    journal_id INTEGER
);
"""

_SPECIALIST_UPDATE_COLS = ("weight", "decisions", "correct", "wrong",
                           "status", "last_outcome", "updated_ts")
_REFLECTION_COLS = ("created_ts", "decision_id", "decision_kind",
                    "subject", "outcome", "outcome_detail", "what_learned",
                    "changes_json", "journal_id")

_DEBATE_RE = re.compile(
    r"^Debate\s+(\S+)\s+[—-]\s+(Bull|Bear)\s+wins\b", re.IGNORECASE)


def _now():
    """Current time as Asia/Kolkata ISO text, matching db.py's convention."""
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _r(value, nd=2):
    try:
        return None if value is None else round(float(value), nd)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Pool-table access (workstream 1's tables; local fallbacks until it lands)
# ---------------------------------------------------------------------------

def init_pool_tables(conn):
    """Create the ``specialists`` / ``reflections`` tables on ``conn``.

    TEMP-DB TESTING ONLY. Call this on a throwaway copy of the database
    to exercise the mechanics before workstream 1 lands the tables in
    the real ``agent.db``. :func:`reflect` never calls this itself.
    """
    conn.executescript(POOL_DDL)
    conn.commit()


def _pool_tables_present(conn):
    """True when both pool tables exist on this connection."""
    have = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    return "specialists" in have and "reflections" in have


def seed_specialist(conn, name, weight=1.0, kind="strategy", role=None,
                    suited_regimes=None, suited_modes=None):
    """Insert one specialist row (temp-DB testing / pool seeding).

    Does nothing when a row with that name already exists. Returns the
    row id, or the existing row's id. Prefers ``db.add_specialist``
    when it exists; falls back to a direct INSERT. Never called by
    :func:`reflect` on the real database.
    """
    existing = conn.execute(
        "SELECT id FROM specialists WHERE name = ?", (name,)).fetchone()
    if existing:
        return existing["id"]
    add = getattr(_db, "add_specialist", None)
    if callable(add):
        return add(conn, {
            "name": name, "kind": kind, "role": role,
            "suited_regimes": suited_regimes,
            "suited_modes": suited_modes, "weight": weight,
            "decisions": 0, "correct": 0, "wrong": 0,
            "status": "active", "created_ts": _now(),
            "updated_ts": _now()})
    cur = conn.execute(
        "INSERT INTO specialists (name, kind, role, suited_regimes, "
        "suited_modes, weight, decisions, correct, wrong, status, "
        "created_ts, updated_ts) VALUES (?, ?, ?, ?, ?, ?, 0, 0, 0, "
        "'active', ?, ?)",
        (name, kind, role, suited_regimes, suited_modes, weight,
         _now(), _now()))
    conn.commit()
    return cur.lastrowid


def _get_specialist(conn, name):
    row = conn.execute(
        "SELECT * FROM specialists WHERE name = ?", (name,)).fetchone()
    return dict(row) if row else None


def _update_specialist(conn, name, fields):
    """Update one specialist row by name, via workstream 1's
    ``db.update_specialist`` when it exists, else a local fallback.

    SIGNATURE NOTE (landed vs quoted): the task quoted
    ``db.update_specialist(conn, name, fields)``, but the helper as
    landed in db.py takes a specialist ID —
    ``db.update_specialist(conn, specialist_id, fields)``. This
    function honours the quoted call first and, when that updates
    zero rows (the id-based helper silently matching nothing on a
    name), resolves the id via ``db.get_specialist`` and retries
    with the id. A zero-row result after both attempts raises
    RuntimeError — a pool change that did not land is never reported
    as if it had. ``fields`` is the allowlisted dict {weight,
    decisions, correct, wrong, status, last_outcome, updated_ts};
    unknown keys raise ValueError.
    """
    helper = getattr(_db, "update_specialist", None)
    if callable(helper):
        updated = helper(conn, name, fields)
        if updated:
            return updated
        get = getattr(_db, "get_specialist", None)
        row = get(conn, name) if callable(get) else None
        if row is not None:
            updated = helper(conn, row["id"], fields)
            if updated:
                return updated
        raise RuntimeError(
            f"update_specialist: no specialist row updated for {name!r} "
            "(tried name and id) — pool change NOT applied")
    unknown = [k for k in fields if k not in _SPECIALIST_UPDATE_COLS]
    if unknown:
        raise ValueError(
            f"update_specialist: unknown specialist column(s): {unknown}")
    if not fields:
        return 0
    assignments = ", ".join(f"{k} = ?" for k in fields)
    cur = conn.execute(
        f"UPDATE specialists SET {assignments} WHERE name = ?",
        list(fields.values()) + [name])
    conn.commit()
    if cur.rowcount == 0:
        raise RuntimeError(
            f"update_specialist: no specialist row updated for {name!r}")
    return cur.rowcount


def _add_reflection(conn, row):
    """Workstream 1's ``db.add_reflection`` contract, with a local
    fallback while that helper does not exist yet. ``changes_json``
    may be passed as a dict/list and is serialised here. Returns the
    new id.
    """
    helper = getattr(_db, "add_reflection", None)
    if callable(helper):
        return helper(conn, row)
    data = {}
    for c in _REFLECTION_COLS:
        if c not in row:
            continue
        v = row[c]
        if c == "changes_json" and isinstance(v, (dict, list)):
            v = json.dumps(v, default=str)
        data[c] = v
    cols = list(data)
    placeholders = ", ".join("?" for _ in cols)
    cur = conn.execute(
        f"INSERT INTO reflections ({', '.join(cols)}) "
        f"VALUES ({placeholders})",
        [data[c] for c in cols])
    conn.commit()
    return cur.lastrowid


def _already_reflected(conn, decision_id):
    """True when a reflection row already exists for this decision id."""
    row = conn.execute(
        "SELECT id FROM reflections WHERE decision_id = ?",
        (decision_id,)).fetchone()
    return row is not None


def _consecutive_wrong(conn, specialist_name):
    """Trailing run of 'wrong' outcomes for one specialist, read from
    the recorded reflections (most recent first). The reflections
    table is the only streak record — the specialists table has no
    streak column. Counts reflections whose subject is the specialist
    name, stopping at the first non-'wrong' outcome.
    """
    rows = conn.execute(
        "SELECT outcome FROM reflections WHERE subject = ? "
        "AND decision_kind != 'premise_review' "
        "ORDER BY created_ts DESC, id DESC",
        (specialist_name,)).fetchall()
    streak = 0
    for r in rows:
        if r["outcome"] == "wrong":
            streak += 1
        else:
            break
    return streak


def _new_weight(correct, decisions):
    """Weight rule (see module docstring): 0.5 + 0.5 * accuracy,
    clamped to [0.1, 1.5]."""
    acc = correct / max(decisions, 1)
    return round(min(WEIGHT_MAX, max(WEIGHT_MIN, 0.5 + 0.5 * acc)), 4)


def _apply_outcome(conn, specialist_name, outcome, now):
    """Apply one scored outcome to one specialist's pool row.

    Creates the pool row (weight 1.0, no decisions) when the involved
    specialist is not in the pool yet — a specialist that took part in
    a scored decision belongs in the pool. Returns the pool change
    dict {specialist, before, after, consecutive_wrong} where before /
    after carry {weight, decisions, correct, wrong, status,
    last_outcome}. Demotion (3+ consecutive wrong) never deletes the
    row and is only ever applied to this involved specialist.
    """
    before = _get_specialist(conn, specialist_name)
    if before is None:
        seed_specialist(conn, specialist_name)
        before = _get_specialist(conn, specialist_name)
    decisions = (before["decisions"] or 0) + 1
    correct = (before["correct"] or 0) + (1 if outcome == "right" else 0)
    wrong = (before["wrong"] or 0) + (1 if outcome == "wrong" else 0)
    weight = _new_weight(correct, decisions)
    prior_streak = _consecutive_wrong(conn, specialist_name)
    streak = prior_streak + 1 if outcome == "wrong" else 0
    status = before["status"] or "active"
    if streak >= DEMOTE_AFTER_WRONG:
        status = "demoted"
    elif outcome == "right" and status == "demoted":
        status = "active"  # a right call rehabilitates a demoted specialist
    fields = {"weight": weight, "decisions": decisions,
              "correct": correct, "wrong": wrong, "status": status,
              "last_outcome": outcome, "updated_ts": now}
    _update_specialist(conn, specialist_name, fields)
    after = _get_specialist(conn, specialist_name)
    slim = lambda r: {"weight": r["weight"], "decisions": r["decisions"],
                      "correct": r["correct"], "wrong": r["wrong"],
                      "status": r["status"],
                      "last_outcome": r["last_outcome"]}
    return {"specialist": specialist_name, "before": slim(before),
            "after": slim(after), "consecutive_wrong": streak}


# ---------------------------------------------------------------------------
# Subsequent-price lookup (real Yahoo data only, via market.get_daily)
# ---------------------------------------------------------------------------

def _next_session_close(symbol, after_ts, period="6mo"):
    """(reference, next) session closes around a decision timestamp.

    ``after_ts`` is a full ``'YYYY-MM-DD HH:MM:SS'`` timestamp (or a
    bare date, read as midnight at the start of that date). The NEXT
    session is the first session that OPENS after the decision — a
    debate at 00:17 IST before the open is scored on that same day's
    session; a trade exited at 15:15 IST during a session is scored
    on the following session. The REFERENCE close is the last session
    that opened on or before the decision (for a pre-open debate that
    is the previous session's close; for an exit it is the exit day's
    own close).

    Returns ``{"available": bool, "reference_date", "reference_close",
    "next_date", "next_close", "move_pct", ...}`` from real daily
    bars. ``available`` is False when no session has opened after the
    decision yet (the next session has not closed): the decision is
    then not scorable, never guessed. Raises RuntimeError when the
    market source itself fails, so the caller reports the failure
    instead of inventing a price.
    """
    bars = _market.get_daily(symbol, period=period)
    ts = str(after_ts)
    date = ts[:10]
    clock = ts[11:19] if len(ts) >= 19 else "00:00:00"
    nxt_idx = None
    for i, b in enumerate(bars):
        d = str(b["time"])[:10]
        # Session opens 09:15 IST; it is the next session when it
        # opens after the decision timestamp.
        if d > date or (d == date and "09:15:00" > clock):
            nxt_idx = i
            break
    if nxt_idx is None:
        if bars:
            latest = bars[-1]
            reason = (f"no session has opened after {ts} for {symbol} "
                      "yet — the next session has not closed (latest "
                      f"bar {str(latest['time'])[:10]} close "
                      f"{_r(latest['close'])})")
        else:
            reason = (f"no daily bars returned for {symbol} — the "
                      "source returned nothing")
        return {"available": False, "reason": reason,
                "reference_date": None, "reference_close": None}
    if nxt_idx == 0:
        return {"available": False, "reason": "no session on or before "
                f"{ts} for {symbol} in the fetched window — no "
                "reference close"}
    ref = bars[nxt_idx - 1]
    nxt = bars[nxt_idx]
    move_pct = _r((nxt["close"] - ref["close"]) / ref["close"] * 100.0, 4) \
        if ref["close"] else None
    return {"available": True,
            "reference_date": str(ref["time"])[:10],
            "reference_close": _r(ref["close"]),
            "next_date": str(nxt["time"])[:10],
            "next_close": _r(nxt["close"]),
            "move_pct": move_pct}


# ---------------------------------------------------------------------------
# Hunters — one per decision kind. Each returns a list of scored-decision
# dicts (unrecorded yet) plus a list of pending (not-yet-scorable) notes.
# ---------------------------------------------------------------------------

def _find_closed_trades(conn, trade_id=None):
    """Unreflected closed trades: status 'closed' with a recorded
    exit price and pnl_after_costs. A trade with no recorded P&L
    cannot be scored — it is pending, not guessed."""
    sql = ("SELECT * FROM trades WHERE status = 'closed' "
           "AND exit_price IS NOT NULL AND pnl_after_costs IS NOT NULL")
    args = []
    if trade_id is not None:
        sql += " AND id = ?"
        args.append(trade_id)
    sql += " ORDER BY id"
    rows = [dict(r) for r in conn.execute(sql, args)]
    scored, pending = [], []
    for t in rows:
        decision_id = f"trade:{t['id']}"
        if _pool_tables_present(conn) and _already_reflected(conn, decision_id):
            continue
        scored.append(t)
    return scored, pending


def _score_trade(conn, trade):
    """Score one closed trade. Outcome is the recorded P&L (never the
    later price). The next-session close after the exit is fetched as
    exit-timing context when it exists; when it does not exist yet it
    is recorded as unavailable, not guessed."""
    now = _now()
    pnl = trade["pnl_after_costs"]
    outcome = "right" if pnl > 0 else ("wrong" if pnl < 0 else "inconclusive")
    exit_date = str(trade.get("exit_ts") or trade.get("ts") or "")[:10]
    exit_ts = trade.get("exit_ts") or trade.get("ts") or ""
    price_ctx = None
    price_note = None
    if exit_ts:
        try:
            # Full exit timestamp: the next session is the first one
            # that OPENS after the exit (see _next_session_close).
            price_ctx = _next_session_close(trade["symbol"], exit_ts)
            if not price_ctx.get("available"):
                price_note = price_ctx.get("reason")
        except Exception as exc:  # noqa: BLE001 - market failure is a note
            price_note = f"subsequent price lookup failed: {exc}"
    detail = {
        "trade_id": trade["id"], "symbol": trade["symbol"],
        "side": trade["side"], "qty": trade["qty"],
        "strategy": trade["strategy"],
        "entry_price": _r(trade["price"]),
        "entry_ts": trade["ts"],
        "exit_price": _r(trade["exit_price"]),
        "exit_ts": trade["exit_ts"],
        "pnl_after_costs_rs": _r(pnl),
        "pnl_rs": _r(trade["pnl"]),
        "subsequent_price": price_ctx if price_ctx and price_ctx.get("available") else None,
        "subsequent_price_note": price_note,
    }
    if price_ctx and price_ctx.get("available"):
        detail["exit_timing_note"] = (
            f"price moved {price_ctx['move_pct']}% the next session "
            f"({price_ctx['reference_date']} close "
            f"{price_ctx['reference_close']} -> {price_ctx['next_date']} "
            f"close {price_ctx['next_close']}) after the exit")
    learned = (
        f"Closed {trade['symbol']} {trade['side']} via "
        f"{trade['strategy']} realised Rs {pnl:.2f} after costs — the "
        f"call was {'right' if outcome == 'right' else 'wrong' if outcome == 'wrong' else 'breakeven'}."
        + (f" {detail['exit_timing_note']}." if detail.get("exit_timing_note") else ""))
    proposals = []
    if outcome == "wrong":
        proposals.append({
            "primitive": "require_evidence",
            "param": "min_oos_round_trips",
            "old": KEEP_MIN_OOS_ROUND_TRIPS, "new": 20,
            "reason": "a losing closed trade from a kept strategy — "
                      "demand more out-of-sample evidence before a "
                      "strategy is trusted with live (paper) capital"})
    return {"decision_id": f"trade:{trade['id']}", "decision_kind": "trade",
            "subject": trade["strategy"] or trade["symbol"],
            "symbol": trade["symbol"], "outcome": outcome,
            "outcome_detail": detail, "what_learned": learned,
            "specialists": [trade["strategy"]] if trade["strategy"] else [],
            "primitive_proposals": proposals, "created_ts": now}


def _find_variant_decisions(conn, variant_id=None):
    """Unreflected keep decisions: a variant row marked 'active' with a
    LATER row of the same ``variant_name`` (the re-test). One scored
    decision per variant name — the earliest active row is the keep
    decision, duplicate active rows of the same variant are the same
    decision, not new ones. The re-test is the later same-name row
    with the most OOS round trips, and it must clear the
    ``KEEP_MIN_OOS_ROUND_TRIPS`` (10) evidence bar to score the
    decision — a thinner re-test leaves it pending, never guessed.
    A later row with no OOS expectancy recorded cannot score the
    decision either."""
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM strategy_variants ORDER BY variant_name, "
        "created_ts, id")]
    by_name = {}
    for r in rows:
        by_name.setdefault(r["variant_name"], []).append(r)
    scored, pending = [], []
    for name, rs in sorted(by_name.items()):
        actives = [r for r in rs if r["status"] == "active"]
        if not actives:
            continue
        keep = actives[0]  # earliest keep of this variant
        if variant_id is not None and keep["id"] != variant_id:
            continue
        later = [r for r in rs
                 if (r["created_ts"], r["id"]) > (keep["created_ts"], keep["id"])]
        if not later:
            continue
        decision_id = f"variant:{keep['id']}"
        if _pool_tables_present(conn) and _already_reflected(conn, decision_id):
            continue
        # Most-evidence re-test: max OOS round trips, latest on a tie.
        # A thin later run must not outrank a substantive one.
        retest = max(later, key=lambda r: (
            r.get("oos_round_trips") or 0, r["created_ts"], r["id"]))
        if retest.get("oos_expectancy_rs") is None:
            pending.append({
                "decision_id": decision_id, "decision_kind": "variant",
                "subject": name,
                "note": f"{name} was kept ACTIVE (variant {keep['id']}) "
                        f"and later re-tested (variant {retest['id']}) "
                        "but the re-test records no OOS expectancy — "
                        "not scorable yet"})
            continue
        if (retest.get("oos_round_trips") or 0) < KEEP_MIN_OOS_ROUND_TRIPS:
            # The keep rule's own bar (>= 10 OOS RT) is the bar a
            # re-test must clear before it can confirm or overturn a
            # keep — a thinner re-test leaves the decision pending.
            pending.append({
                "decision_id": decision_id, "decision_kind": "variant",
                "subject": name,
                "note": f"{name} was kept ACTIVE (variant {keep['id']}, "
                        f"OOS +Rs {keep['oos_expectancy_rs']}/trade over "
                        f"{keep['oos_round_trips']} RT) and its only later "
                        f"same-name re-test (variant {retest['id']}) has "
                        f"just {retest['oos_round_trips']} OOS round trips "
                        f"at Rs {retest['oos_expectancy_rs']}/trade — below "
                        f"the {KEEP_MIN_OOS_ROUND_TRIPS}-RT evidence bar, "
                        "so the keep decision is NOT scored on it"})
            continue
        scored.append((keep, retest))
    return scored, pending


def _score_variant(conn, keep, retest):
    """Score one keep decision against its later re-test.

    Right iff the re-test's OOS expectancy after costs is > 0 — the
    keep decision bet that the variant had a real edge. The numbers on
    both sides are the recorded walk-forward numbers; nothing is
    re-run or re-estimated here.
    """
    now = _now()
    name = keep["variant_name"]
    keep_exp = keep["oos_expectancy_rs"]
    keep_rt = keep["oos_round_trips"]
    re_exp = retest["oos_expectancy_rs"]
    re_rt = retest["oos_round_trips"]
    re_holdout_exp = retest.get("holdout_expectancy_rs")
    re_holdout_rt = retest.get("holdout_round_trips")
    outcome = "right" if re_exp > 0 else "wrong"
    detail = {
        "variant_name": name,
        "parent_strategy": keep["parent_strategy"],
        "keep_variant_id": keep["id"],
        "keep_created_ts": keep["created_ts"],
        "keep_evidence": {
            "oos_expectancy_rs": _r(keep_exp),
            "oos_round_trips": keep_rt,
            "holdout_return_pct": _r(keep.get("holdout_return_pct")),
            "diagnosis_id": keep.get("diagnosis_id"),
        },
        "retest_variant_id": retest["id"],
        "retest_created_ts": retest["created_ts"],
        "retest_evidence": {
            "oos_expectancy_rs": _r(re_exp),
            "oos_round_trips": re_rt,
            "holdout_expectancy_rs": _r(re_holdout_exp),
            "holdout_round_trips": re_holdout_rt,
            "holdout_return_pct": _r(retest.get("holdout_return_pct")),
            "diagnosis_id": retest.get("diagnosis_id"),
        },
        "swing_rs_per_trade": _r(re_exp - keep_exp)
        if keep_exp is not None else None,
    }
    # The 3-symbol keep also ignored its own failing hold-out — that is
    # part of what was learned, when the record shows it.
    holdout_note = ""
    if keep.get("holdout_return_pct") is not None \
            and keep["holdout_return_pct"] < 0:
        holdout_note = (f" The keep was made while the variant's own "
                        f"hold-out was already negative "
                        f"({keep['holdout_return_pct']}% return) — the "
                        "hold-out was not treated as a gate.")
    learned = (
        f"Keeping {name} ACTIVE on {keep_rt} OOS round trips at "
        f"Rs {keep_exp}/trade was {'right' if outcome == 'right' else 'wrong'}: "
        f"the wider re-test (variant {retest['id']}, "
        f"{retest['created_ts']}) came back at Rs {re_exp}/trade over "
        f"{re_rt} round trips"
        + (f", hold-out Rs {re_holdout_exp} over {re_holdout_rt} round trips"
           if re_holdout_exp is not None else "")
        + (f", hold-out return {retest.get('holdout_return_pct')}%"
           if re_holdout_exp is None
           and retest.get("holdout_return_pct") is not None else "")
        + f" — a swing of Rs {detail['swing_rs_per_trade']}/trade. "
        + (f"The +Rs {keep_exp} edge on {keep_rt} round trips over 3 "
           f"symbols survived the wider universe."
           if outcome == "right" else
           f"A +Rs {keep_exp} edge on {keep_rt} round trips over 3 symbols "
           f"did not survive a wider universe.")
        + holdout_note)
    proposals = []
    if outcome == "wrong":
        proposals.append({
            "primitive": "require_evidence",
            "param": "min_oos_round_trips",
            "old": KEEP_MIN_OOS_ROUND_TRIPS, "new": 20,
            "reason": f"kept variants with {keep_rt} RT failed on wider "
                      "validation — demand more evidence"})
        if keep.get("holdout_return_pct") is not None \
                and keep["holdout_return_pct"] < 0:
            proposals.append({
                "primitive": "require_evidence",
                "param": "require_holdout_pass",
                "old": None, "new": True,
                "reason": f"{name} was kept ACTIVE while its own "
                          f"hold-out was already negative "
                          f"({keep['holdout_return_pct']}% return) — a "
                          "failing hold-out must block a keep"})
    return {"decision_id": f"variant:{keep['id']}",
            "decision_kind": "variant", "subject": name, "symbol": None,
            "outcome": outcome, "outcome_detail": detail,
            "what_learned": learned, "specialists": [name],
            "primitive_proposals": proposals, "created_ts": now}


def _find_debate_verdicts(conn, journal_id=None):
    """Journal review entries recording a debate winner, deduped to
    one decision per (symbol, debate date, winner) — the same debate
    re-run in several graph runs is one decision, not several."""
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM journal WHERE kind = 'review' ORDER BY ts, id")]
    seen = {}
    for r in rows:
        m = _DEBATE_RE.match((r["text"] or "").strip())
        if not m:
            continue
        symbol, winner = m.group(1), m.group(2).lower()
        date = str(r["ts"])[:10]
        key = (symbol, date, winner)
        if key not in seen:
            seen[key] = r
    scored, pending = [], []
    for (symbol, date, winner), r in sorted(seen.items()):
        if journal_id is not None and r["id"] != journal_id:
            continue
        decision_id = f"debate:{r['id']}"
        if _pool_tables_present(conn) and _already_reflected(conn, decision_id):
            continue
        scored.append((r, symbol, date, winner))
    return scored, pending


def _score_debate(conn, entry, symbol, date, winner):
    """Score one debate verdict by the symbol's next-session close.

    Returns (scored_dict | None, pending_note | None). A debate whose
    next session has not closed yet is pending — never scored on a
    guessed price.
    """
    now = _now()
    try:
        # Full debate timestamp: the next session is the first one
        # that OPENS after the debate (see _next_session_close) — a
        # pre-open debate is scored on that same day's session.
        px = _next_session_close(symbol, entry["ts"])
    except Exception as exc:  # noqa: BLE001 - market failure is a note
        return None, {"decision_id": f"debate:{entry['id']}",
                      "decision_kind": "debate", "subject": symbol,
                      "note": f"debate {symbol} {date} ({winner} win): "
                              f"subsequent price lookup failed: {exc}"}
    if not px.get("available"):
        return None, {"decision_id": f"debate:{entry['id']}",
                      "decision_kind": "debate", "subject": symbol,
                      "note": f"debate {symbol} {date} ({winner} win): "
                              f"{px.get('reason')}"}
    move = px["move_pct"]
    if move == 0:
        outcome = "inconclusive"
    elif (winner == "bear" and move < 0) or (winner == "bull" and move > 0):
        outcome = "right"
    else:
        outcome = "wrong"
    detail = {
        "journal_id": entry["id"], "symbol": symbol,
        "debate_ts": entry["ts"], "winner": winner,
        "reference_date": px["reference_date"],
        "reference_close": px["reference_close"],
        "next_session_date": px["next_date"],
        "next_session_close": px["next_close"],
        "move_pct": move,
    }
    direction = "fell" if move < 0 else ("rose" if move > 0 else "was unchanged")
    learned = (
        f"The {date} debate on {symbol} was won by the {winner} "
        f"(journal {entry['id']}); the next session ({px['next_date']}) "
        f"closed at Rs {px['next_close']} vs Rs {px['reference_close']} "
        f"on {px['reference_date']} — the price {direction} "
        f"{abs(move)}% — so the verdict was {outcome}.")
    proposals = []
    if outcome == "wrong":
        proposals.append({
            "primitive": "debate_verdict",
            "param": "min_fact_margin",
            "old": None, "new": 5,
            "reason": "a debate verdict with a narrow cited-fact "
                      "margin was wrong the next session — no minimum "
                      "fact margin is recorded today (any margin counts "
                      "as a win), so require one before a verdict is "
                      "treated as a signal"})
    return {"decision_id": f"debate:{entry['id']}",
            "decision_kind": "debate", "subject": symbol, "symbol": symbol,
            "outcome": outcome, "outcome_detail": detail,
            "what_learned": learned,
            # No strategy specialist is involved in a debate verdict.
            "specialists": [],
            "primitive_proposals": proposals, "created_ts": now}, None


# ---------------------------------------------------------------------------
# Premise review (workstream 5) — is the premise itself wrong?
# ---------------------------------------------------------------------------

def _parse_json_col(value):
    """Parse a JSON text column; return None when unparseable."""
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return None


def _premise_text(conn, strategy_name):
    """The strategy's premise AS STATED — verbatim from the strategies
    table (research.py provenance: source_desc + rules_json), falling
    back to the live registry (strategies.STRATEGIES). An unknown
    strategy yields empty values and the callers say so instead of
    inventing a premise."""
    info = {"source_desc": "", "rules": [], "source_url": "",
            "from": "unknown"}
    if not strategy_name:
        return info
    try:
        row = conn.execute(
            "SELECT source_url, source_desc, rules_json FROM strategies"
            " WHERE name = ?", (strategy_name,)).fetchone()
    except Exception:
        row = None
    if row is not None:
        info["from"] = "strategies table"
        info["source_url"] = row["source_url"] or ""
        info["source_desc"] = row["source_desc"] or ""
        rules = _parse_json_col(row["rules_json"]) or []
        info["rules"] = [str(r) for r in rules] if isinstance(rules, list) else []
        return info
    try:
        import strategies as _strategies
        strat = _strategies.get_strategy(strategy_name)
        if strat is not None:
            info["from"] = "strategies registry"
            info["source_url"] = strat.source_url or ""
            info["source_desc"] = strat.description or ""
            info["rules"] = list(strat.rules or [])
    except Exception:
        pass
    return info


def _failure_evidence(conn, strategy_name):
    """All recorded failure evidence for one strategy, as numbers only.

    No conclusions are drawn here — this is the structured evidence a
    premise review (LLM or human) argues from. Counts and rows come
    from the diagnoses, reflections and strategy_variants tables.
    ``holdout`` figures are the variant rows' recorded
    ``holdout_return_pct`` and the latest diagnosis's hold-out
    segment; there is no hold-out EXPECTANCY column in the schema,
    so none is claimed.
    """
    like = strategy_name + "%"
    diag_exact = [dict(r) for r in conn.execute(
        "SELECT * FROM diagnoses WHERE subject = ? ORDER BY id",
        (strategy_name,))]
    diag_family = [dict(r) for r in conn.execute(
        "SELECT * FROM diagnoses WHERE subject LIKE ? ORDER BY id",
        (like,))]
    fail_exact = [d for d in diag_exact if str(d.get("verdict")).upper() == "FAIL"]
    fail_family = [d for d in diag_family if str(d.get("verdict")).upper() == "FAIL"]
    wrong_refl = [dict(r) for r in conn.execute(
        "SELECT * FROM reflections WHERE subject LIKE ? AND outcome = 'wrong'"
        " AND decision_kind != 'premise_review'"
        " ORDER BY id", (like,))]

    # Variant rows for the strategy family (the strategy itself as a
    # parent, or variant names built on it), oldest first.
    variant_rows = [dict(r) for r in conn.execute(
        "SELECT * FROM strategy_variants WHERE parent_strategy = ? "
        "OR variant_name LIKE ? ORDER BY variant_name, id",
        (strategy_name, like))]
    variant_oos = [{
        "variant_id": r["id"], "variant_name": r["variant_name"],
        "status": r.get("status"), "created_ts": r.get("created_ts"),
        "oos_expectancy_rs": _r(r.get("oos_expectancy_rs")),
        "oos_round_trips": r.get("oos_round_trips"),
        "holdout_return_pct": _r(r.get("holdout_return_pct")),
        "diagnosis_id": r.get("diagnosis_id"),
    } for r in variant_rows
        if r.get("oos_expectancy_rs") is not None
        or (r.get("oos_round_trips") or 0) > 0]

    # Kept-then-refuted: an ACTIVE keep row for a variant name, with a
    # LATER same-name row whose OOS expectancy is negative over >= 10
    # round trips (the keep rule's own evidence bar).
    kept_refuted = []
    by_name = {}
    for r in variant_rows:
        by_name.setdefault(r["variant_name"], []).append(r)
    for name, rs in sorted(by_name.items()):
        actives = [r for r in rs if r.get("status") == "active"]
        if not actives:
            continue
        keep = actives[0]
        for later in rs:
            if (str(later.get("created_ts")), later["id"]) <= \
                    (str(keep.get("created_ts")), keep["id"]):
                continue
            exp = later.get("oos_expectancy_rs")
            rt = later.get("oos_round_trips") or 0
            if exp is not None and exp < 0 and rt >= KEEP_MIN_OOS_ROUND_TRIPS:
                kept_refuted.append({
                    "variant_name": name,
                    "keep_variant_id": keep["id"],
                    "keep_created_ts": keep.get("created_ts"),
                    "keep_oos_expectancy_rs": _r(keep.get("oos_expectancy_rs")),
                    "keep_oos_round_trips": keep.get("oos_round_trips"),
                    "keep_holdout_return_pct": _r(keep.get("holdout_return_pct")),
                    "refuting_variant_id": later["id"],
                    "refuting_created_ts": later.get("created_ts"),
                    "refuting_oos_expectancy_rs": _r(exp),
                    "refuting_oos_round_trips": rt,
                    "refuting_holdout_return_pct": _r(later.get("holdout_return_pct")),
                    "refuting_diagnosis_id": later.get("diagnosis_id"),
                    "swing_rs_per_trade": _r(exp - keep["oos_expectancy_rs"])
                    if keep.get("oos_expectancy_rs") is not None else None,
                })

    # Latest FAIL diagnosis for the strategy itself, parsed for the
    # cost / regime / statistical numbers a review argues from.
    latest = None
    if fail_exact:
        d = fail_exact[-1]
        cost = _parse_json_col(d.get("cost_json")) or {}
        regime = _parse_json_col(d.get("regime_json")) or {}
        stat = _parse_json_col(d.get("statistical_json")) or {}
        known_regimes = {s: e for s, e in regime.items()
                         if isinstance(e, dict)
                         and e.get("regime") in ("trending", "ranging")}
        latest = {
            "diagnosis_id": d["id"], "created_ts": d.get("created_ts"),
            "verdict": d.get("verdict"), "summary": d.get("summary"),
            "net_return_pct": cost.get("net_return_pct"),
            "gross_return_pct": cost.get("gross_return_pct"),
            "total_costs_rs": cost.get("total_costs_rs"),
            "cost_share_of_loss_pct": cost.get("cost_share_of_loss_pct"),
            "cost_conclusion": cost.get("conclusion"),
            "round_trips": stat.get("round_trips"),
            "statistical_verdict": stat.get("verdict"),
            "statistical_note": stat.get("note"),
            "required_regime": regime.get("required_regime"),
            "regime_match": regime.get("regime_match"),
            "regime_match_note": regime.get("regime_match_note"),
            "per_symbol_regime": {
                s: {"adx14": e.get("adx14"), "regime": e.get("regime"),
                    "trend": e.get("trend")}
                for s, e in sorted(known_regimes.items())},
        }
    return {
        "strategy": strategy_name,
        "fail_diagnoses_exact": len(fail_exact),
        "fail_diagnosis_ids_exact": [d["id"] for d in fail_exact],
        "fail_diagnoses_family": len(fail_family),
        "fail_diagnosis_ids_family": [d["id"] for d in fail_family],
        "wrong_reflections": len(wrong_refl),
        "wrong_reflection_ids": [r["id"] for r in wrong_refl],
        "wrong_reflection_decisions": [
            {"reflection_id": r["id"], "decision_id": r.get("decision_id"),
             "decision_kind": r.get("decision_kind"),
             "subject": r.get("subject"),
             "created_ts": r.get("created_ts")} for r in wrong_refl],
        "kept_then_refuted": kept_refuted,
        "variant_oos": variant_oos,
        "variant_oos_rows": len(variant_oos),
        "latest_fail_diagnosis": latest,
    }


def _premise_triggered(evidence):
    """Whether a strategy qualifies as repeatedly failing, and why.

    ANY of: 2+ FAIL diagnoses for the strategy itself, 2+ recorded
    'wrong' reflections for the strategy family, or a kept variant
    later refuted. One failure is a bad run, not a premise question.
    """
    reasons = []
    if evidence["fail_diagnoses_exact"] >= PREMISE_FAIL_THRESHOLD:
        reasons.append(
            f"{evidence['fail_diagnoses_exact']} recorded FAIL diagnoses "
            f"for {evidence['strategy']} itself (ids "
            f"{evidence['fail_diagnosis_ids_exact']})")
    if evidence["wrong_reflections"] >= PREMISE_WRONG_THRESHOLD:
        reasons.append(
            f"{evidence['wrong_reflections']} recorded 'wrong' reflections "
            f"for the {evidence['strategy']} family (reflection ids "
            f"{evidence['wrong_reflection_ids']})")
    if evidence["kept_then_refuted"]:
        for kr in evidence["kept_then_refuted"]:
            reasons.append(
                f"variant {kr['variant_name']} was kept ACTIVE "
                f"(variant {kr['keep_variant_id']}, OOS "
                f"Rs {kr['keep_oos_expectancy_rs']}/trade over "
                f"{kr['keep_oos_round_trips']} RT) and later refuted "
                f"(variant {kr['refuting_variant_id']}, OOS "
                f"Rs {kr['refuting_oos_expectancy_rs']}/trade over "
                f"{kr['refuting_oos_round_trips']} RT)")
    return bool(reasons), reasons


def _evidence_fingerprint(evidence):
    """What counts as 'the same failure evidence' — a premise review
    is re-recorded only when this changes (new FAILs / reflections /
    refutations since the last review)."""
    latest = evidence.get("latest_fail_diagnosis") or {}
    return json.dumps({
        "fail_exact": evidence["fail_diagnoses_exact"],
        "fail_family": evidence["fail_diagnoses_family"],
        "wrong": evidence["wrong_reflections"],
        "kept_refuted": len(evidence["kept_then_refuted"]),
        "latest_fail_diagnosis_id": latest.get("diagnosis_id"),
        "latest_variant_id": (evidence["variant_oos"][-1]["variant_id"]
                              if evidence["variant_oos"] else None),
    }, sort_keys=True)


def _call_groq_premise_review(premise, evidence):
    """Ask Groq for a short premise review (advisory text only).

    Returns (text_or_None, error_or_None). The API key comes ONLY
    from the ``GROQ_API_KEY`` environment variable at runtime; it is
    sent as a Bearer header and is never logged, stored, or written
    anywhere. No key -> (None, reason) without any network call.
    The prompt carries the premise as stated and the recorded numbers
    only — the LLM is asked to argue from those numbers, not to
    invent new ones. Its text is returned verbatim and labelled
    advisory by the caller; it is never presented as measured fact.
    """
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        return None, ("GROQ_API_KEY is not set in the environment — "
                      "no LLM call made")
    system = ("You review a paper-trading strategy premise. Argue ONLY "
              "from the recorded numbers supplied; do not invent prices, "
              "returns, sample sizes or sources. Keep the review short "
              "(under 300 words) with exactly these sections: "
              "1) Premise as stated, 2) Evidence against it (cite the "
              "recorded numbers), 3) Replacement premise, "
              "4) Falsifiable prediction (a test with a numeric bar that "
              "would prove the replacement premise wrong).")
    user = json.dumps({
        "strategy": evidence["strategy"],
        "premise_as_stated": {
            "source_desc": premise.get("source_desc"),
            "rules": premise.get("rules"),
            "source_url": premise.get("source_url"),
            "premise_from": premise.get("from")},
        "recorded_failure_evidence": evidence,
    }, default=str)
    body = json.dumps({
        "model": GROQ_MODEL,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
        "temperature": 0.2, "max_tokens": 900}).encode("utf-8")
    req = urllib.request.Request(
        GROQ_API_URL, data=body, method="POST",
        headers={"Authorization": "Bearer " + key,
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return None, (f"Groq API returned HTTP {exc.code} — no LLM text "
                      "received (the key and the prompt were not logged)")
    except Exception as exc:  # noqa: BLE001 - network failure is a note
        return None, (f"Groq API call failed ({type(exc).__name__}: "
                      f"{exc}) — no LLM text received")
    try:
        text = payload["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError):
        return None, ("Groq API returned an unparseable response — "
                      "no LLM text received")
    if not text:
        return None, "Groq API returned empty text — no LLM text received"
    return text, None


def _try_write_hypothesis(conn, proposal):
    """Write one premise-revision proposal to the hypotheses table.

    Defensive by design: the table/helpers are owned by another
    workstream (paper hypotheses: columns paper / arxiv_id /
    mechanism / mechanism_kind / prediction / conditions / status /
    created_ts / updated_ts / result_json; status must be one of
    'proposed' | 'testing' | 'confirmed' | 'refuted' |
    'inconclusive', enforced by ``db.add_hypothesis``). The table is
    NEVER created here and db.py is never edited. The row is mapped
    onto the REAL columns: mechanism = the replacement-premise text
    (the advisory LLM review, verbatim), prediction = a pointer to
    section 4 of that text (the falsifiable prediction lives inside
    the verbatim text, not extracted mechanically), conditions = the
    recorded evidence summary, status = 'proposed', result_json =
    the provenance (strategy, source, fingerprint, trigger reasons).

    Two hard rules, learned the first time this ran: (1) a proposal
    with NO hypothesis text (the no-LLM path) is NEVER written as a
    content-free hypotheses row — it stays pending in the reflection
    row's changes_json; (2) when ``db.add_hypothesis`` rejects a row
    (e.g. an invalid status) the rejection is RESPECTED — this
    function never bypasses the helper's validation with a direct
    INSERT of the rejected values. A direct INSERT is attempted only
    when the helper does not exist at all, and only with the mapped
    columns above. Any failure leaves the proposal pending with the
    reason — never raised.
    """
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
    except Exception as exc:
        return {"written": False, "hypothesis_id": None,
                "reason": f"hypotheses table check failed: {exc}"}
    if "hypotheses" not in tables:
        return {"written": False, "hypothesis_id": None,
                "reason": "hypotheses table is not present in this "
                          "database (the workstream adding it has not "
                          "landed) — proposal recorded in the reflection "
                          "row's changes_json as pending"}
    text = proposal.get("hypothesis_text")
    if not text:
        return {"written": False, "hypothesis_id": None,
                "reason": "no hypothesis text to write (no LLM available "
                          "— no replacement premise was drafted, so no "
                          "hypotheses row was created; the proposal stays "
                          "pending in the reflection row's changes_json)"}
    strategy = proposal.get("strategy")
    row = {
        "paper": f"premise review: {strategy}",
        "arxiv_id": None,
        "mechanism": text,
        "mechanism_kind": "premise_revision",
        "prediction": ("see mechanism text, section 4 — the falsifiable "
                       "prediction is inside the advisory LLM review "
                       "stored verbatim as the mechanism"),
        "conditions": proposal.get("conditions") or (
            f"recorded failure evidence for {strategy} — see the "
            "premise-review reflection row's structured evidence"),
        "status": "proposed",
        "created_ts": _now(),
        "updated_ts": _now(),
        "result_json": {
            "source": proposal.get("source"),
            "strategy": strategy,
            "kind": "premise_revision",
            "advisory": True,
            "evidence_fingerprint": proposal.get("evidence_fingerprint"),
            "trigger_reasons": proposal.get("trigger_reasons"),
        },
    }
    helper = getattr(_db, "add_hypothesis", None)
    if callable(helper):
        try:
            hid = helper(conn, row)
            return {"written": True, "hypothesis_id": hid,
                    "reason": "written via db.add_hypothesis "
                              "(status 'proposed')"}
        except Exception as exc:  # noqa: BLE001 - helper rejection respected
            return {"written": False, "hypothesis_id": None,
                    "reason": f"db.add_hypothesis rejected the row: {exc} "
                              "— proposal recorded in the reflection row's "
                              "changes_json as pending (the rejection was "
                              "not bypassed with a direct INSERT)"}
    try:
        cols = [r[1] for r in conn.execute(
            "PRAGMA table_info(hypotheses)")]
    except Exception as exc:
        return {"written": False, "hypothesis_id": None,
                "reason": f"hypotheses table exists but its columns "
                          f"could not be read: {exc}"}
    data = {c: row[c] for c in cols if c in row and c != "id"}
    if "status" not in data:
        return {"written": False, "hypothesis_id": None,
                "reason": "hypotheses table has no status column to write "
                          "— proposal stays pending"}
    try:
        placeholders = ", ".join("?" for _ in data)
        cur = conn.execute(
            f"INSERT INTO hypotheses ({', '.join(data)}) "
            f"VALUES ({placeholders})", list(data.values()))
        conn.commit()
        return {"written": True, "hypothesis_id": cur.lastrowid,
                "reason": "written by direct INSERT on existing columns "
                          "(db.add_hypothesis unavailable)"}
    except Exception as exc:
        return {"written": False, "hypothesis_id": None,
                "reason": f"hypotheses-table write failed: {exc}"}


def premise_review(strategy_name, db_path=None):
    """Review the PREMISE of a repeatedly-failing strategy.

    Gathers the recorded failure evidence (FAIL diagnoses, 'wrong'
    reflections, kept-then-refuted variants, OOS expectancies,
    hold-out results, regime mismatch, cost share of the loss) and,
    when the strategy qualifies as repeatedly failing, produces a
    premise review: LLM-generated advisory text when GROQ_API_KEY is
    set, otherwise the structured evidence alone with the review
    field saying the review was not generated and no LLM is
    available — no conclusion is invented on that path. The review
    is recorded as a reflection row (decision_kind
    'premise_review', decision_id 'premise:<strategy>') plus a
    journal review entry; the premise revision becomes a NEW
    hypothesis proposal, written to the hypotheses table when it
    exists, else recorded pending in the reflection row's
    changes_json. No strategy is edited and no pool weight is
    changed. At most one review per failure fingerprint is recorded:
    a repeat call with unchanged evidence returns
    ``already_recorded`` without writing. Returns a dict with
    ``strategy``, ``triggered``, ``generated`` (LLM text or not),
    ``source``, ``review``, ``evidence``, ``pending_hypothesis_
    proposals``, ``hypotheses_written`` and, when recorded,
    ``reflection_id`` / ``journal_id``.
    """
    db_path = db_path or DEFAULT_DB_PATH
    conn = _db.init_db(db_path)
    try:
        now = _now()
        if not _pool_tables_present(conn):
            evidence = _failure_evidence(conn, strategy_name)
            premise = _premise_text(conn, strategy_name)
            triggered, reasons = _premise_triggered(evidence)
            return {"strategy": strategy_name, "triggered": triggered,
                    "trigger_reasons": reasons,
                    "generated": False, "source": "none",
                    "review": None, "premise": premise,
                    "evidence": evidence,
                    "pending_hypothesis_proposals": [],
                    "hypotheses_written": [],
                    "hypotheses_table": "absent (pool tables absent)",
                    "recorded": False, "reflection_id": None,
                    "journal_id": None,
                    "note": "pool tables (specialists / reflections) are "
                            "not present in this database — the review was "
                            "computed from the real recorded rows but "
                            "recorded NOWHERE"}
        premise = _premise_text(conn, strategy_name)
        evidence = _failure_evidence(conn, strategy_name)
        triggered, reasons = _premise_triggered(evidence)
        if not triggered:
            return {"strategy": strategy_name, "triggered": False,
                    "trigger_reasons": reasons,
                    "generated": False, "source": "none",
                    "review": None, "premise": premise,
                    "evidence": evidence,
                    "pending_hypothesis_proposals": [],
                    "hypotheses_written": [],
                    "hypotheses_table": ("present" if "hypotheses" in
                        {r[0] for r in conn.execute(
                            "SELECT name FROM sqlite_master "
                            "WHERE type='table'")} else "absent"),
                    "recorded": False, "reflection_id": None,
                    "journal_id": None,
                    "note": f"{strategy_name} has not failed repeatedly "
                            f"({PREMISE_FAIL_THRESHOLD}+ FAIL diagnoses, "
                            f"{PREMISE_WRONG_THRESHOLD}+ 'wrong' "
                            "reflections, or a kept-then-refuted variant) "
                            "— no premise review is warranted yet"}
        fingerprint = _evidence_fingerprint(evidence)
        decision_id = f"premise:{strategy_name}"
        prior = conn.execute(
            "SELECT id, changes_json FROM reflections WHERE decision_id = ? "
            "ORDER BY id DESC LIMIT 1", (decision_id,)).fetchone()
        if prior is not None:
            prior_changes = _parse_json_col(prior["changes_json"]) or {}
            prior_review = (prior_changes or {}).get("premise_review") or {}
            if prior_review.get("evidence_fingerprint") == fingerprint:
                return {"strategy": strategy_name, "triggered": True,
                        "trigger_reasons": reasons,
                        "generated": bool(prior_review.get("generated")),
                        "source": prior_review.get("source") or "none",
                        "review": prior_review,
                        "premise": premise, "evidence": evidence,
                        "pending_hypothesis_proposals": [],
                        "hypotheses_written": [],
                        "hypotheses_table": "checked at record time",
                        "recorded": False, "reflection_id": prior["id"],
                        "journal_id": None, "already_recorded": True,
                        "note": "an identical premise review (same "
                                "failure fingerprint) is already recorded "
                                f"as reflection {prior['id']} — not "
                                "re-recorded; a new review is recorded "
                                "only when new failure evidence arrives"}

        llm_text, llm_error = _call_groq_premise_review(premise, evidence)
        generated = llm_text is not None
        if generated:
            review = {
                "review": llm_text,
                "source": f"llm:groq:{GROQ_MODEL}",
                "generated": True,
                "generated_by": "llm (advisory — not measured fact)",
                "evidence_fingerprint": fingerprint,
                "trigger_reasons": reasons,
            }
            proposal = {
                "strategy": strategy_name,
                "status": "proposed",
                "source": f"premise_review:llm:groq:{GROQ_MODEL}",
                "hypothesis_text": llm_text,
                "evidence_fingerprint": fingerprint,
                "trigger_reasons": reasons,
                "conditions": (
                    f"{evidence['fail_diagnoses_exact']} FAIL diagnoses "
                    f"for {strategy_name} (ids "
                    f"{evidence['fail_diagnosis_ids_exact']}); "
                    f"{evidence['wrong_reflections']} 'wrong' reflections; "
                    f"{len(evidence['kept_then_refuted'])} kept-then-"
                    "refuted variant(s); latest FAIL diagnosis "
                    f"{(evidence['latest_fail_diagnosis'] or {}).get('diagnosis_id')}"),
                "note": "Replacement premise + falsifiable prediction are "
                        "inside the advisory LLM text above (stored "
                        "verbatim). The text is a PROPOSAL for a new "
                        "hypothesis, not a measured result and not an "
                        "applied strategy change.",
            }
        else:
            review = {
                "review": PREMISE_REVIEW_NOT_GENERATED,
                "source": "none (no LLM available)",
                "generated": False,
                "generated_by": None,
                "llm_error": llm_error,
                "evidence_fingerprint": fingerprint,
                "trigger_reasons": reasons,
                "structured_evidence": evidence,
            }
            proposal = {
                "strategy": strategy_name,
                "status": "pending_review",
                "source": "premise_review:no_llm",
                "hypothesis_text": None,
                "evidence_fingerprint": fingerprint,
                "trigger_reasons": reasons,
                "conditions": (
                    f"{evidence['fail_diagnoses_exact']} FAIL diagnoses "
                    f"for {strategy_name} (ids "
                    f"{evidence['fail_diagnosis_ids_exact']}); "
                    f"{evidence['wrong_reflections']} 'wrong' reflections; "
                    f"{len(evidence['kept_then_refuted'])} kept-then-"
                    "refuted variant(s); latest FAIL diagnosis "
                    f"{(evidence['latest_fail_diagnosis'] or {}).get('diagnosis_id')}"),
                "note": "No replacement premise is proposed on this path: "
                        "with no LLM available, no conclusion is invented. "
                        "A human (or a later LLM run) should draft the "
                        "replacement premise + falsifiable prediction from "
                        "the structured evidence in this review. This "
                        "proposal is pending, not a hypothesis.",
            }
        write = _try_write_hypothesis(conn, proposal)
        pending = [] if write["written"] else [dict(proposal, **{
            "write_attempt": write["reason"]})]
        written = [{"hypothesis_id": write["hypothesis_id"],
                    "strategy": strategy_name,
                    "source": proposal["source"],
                    "note": write["reason"]}] if write["written"] else []
        what_learned = (
            f"Premise review for {strategy_name}: the strategy has failed "
            f"repeatedly ({'; '.join(reasons)}). "
            + ("An LLM premise review was generated (advisory, stored "
               "verbatim) — see the review text."
               if generated else
               "No LLM was available, so no premise review was generated "
               "and no replacement premise was invented — the structured "
               "evidence below is what a review would argue from."))
        changes = {
            "premise_review": review,
            "premise_as_stated": premise,
            "pending_hypothesis_proposals": pending,
            "hypotheses_written": written,
            "note": ("Premise revisions are PROPOSALS for new hypotheses, "
                     "not applied changes: no strategy rule, parameter or "
                     "status was edited, and no pool weight was changed — "
                     "a premise review is not a scored decision."),
        }
        reflection_id = _add_reflection(conn, {
            "created_ts": now, "decision_id": decision_id,
            "decision_kind": "premise_review",
            "subject": strategy_name, "outcome": "inconclusive",
            "outcome_detail": json.dumps({
                "decision_id": decision_id,
                "trigger_reasons": reasons,
                "evidence_fingerprint": fingerprint,
                "fail_diagnoses_exact": evidence["fail_diagnoses_exact"],
                "wrong_reflections": evidence["wrong_reflections"],
                "kept_then_refuted": len(evidence["kept_then_refuted"]),
            }, default=str),
            "what_learned": what_learned,
            "changes_json": changes, "journal_id": None})
        journal_id = _journal.log_review(
            strategy_name,
            f"Premise review ({decision_id}): {what_learned} "
            f"Hypotheses written: {written or 'none — pending proposal '
            'recorded in the reflection row'}.",
            db_path=db_path)
        conn.execute("UPDATE reflections SET journal_id = ? WHERE id = ?",
                     (journal_id, reflection_id))
        conn.commit()
        return {"strategy": strategy_name, "triggered": True,
                "trigger_reasons": reasons,
                "generated": generated, "source": review["source"],
                "review": review, "premise": premise,
                "evidence": evidence,
                "pending_hypothesis_proposals": pending,
                "hypotheses_written": written,
                "hypotheses_table": ("present" if write["written"] or
                    "not present" not in write["reason"] else "absent"),
                "recorded": True, "reflection_id": reflection_id,
                "journal_id": journal_id, "already_recorded": False,
                "note": None if generated else llm_error}
    finally:
        conn.close()


def _premise_strategy_for(scored):
    """The strategy a scored decision's premise review belongs to:
    a trade's strategy, a variant's parent strategy, else None
    (debates have no strategy premise)."""
    if scored.get("decision_kind") == "trade":
        return scored.get("subject") or None
    if scored.get("decision_kind") == "variant":
        detail = scored.get("outcome_detail") or {}
        return detail.get("parent_strategy") or scored.get("subject")
    return None


# ---------------------------------------------------------------------------
# Recording one scored decision (pool + reflection row + journal)
# ---------------------------------------------------------------------------

def _record(conn, scored, storage, record, db_path):
    """Write one scored decision's reflection row + journal entry and
    apply its pool changes. ``record`` is False in compute-only mode
    (pool tables absent): nothing is written and the changes are
    reported as computed-only. Returns the reflection dict for the
    response (with reflection_id / journal_id when recorded).
    """
    now = scored["created_ts"]
    pool_changes = []
    if record:
        for name in scored["specialists"]:
            pool_changes.append(_apply_outcome(conn, name,
                                               scored["outcome"], now))
    else:
        # Compute-only: show what the pool change WOULD be, from the
        # current pool row if the tables exist (they do not, in
        # compute-only mode — so report the would-be counters from a
        # fresh row: decisions 1, weight per the rule).
        for name in scored["specialists"]:
            correct = 1 if scored["outcome"] == "right" else 0
            wrong = 1 if scored["outcome"] == "wrong" else 0
            pool_changes.append({
                "specialist": name,
                "before": {"weight": 1.0, "decisions": 0, "correct": 0,
                           "wrong": 0, "status": "active",
                           "last_outcome": None},
                "after": {"weight": _new_weight(correct, 1), "decisions": 1,
                          "correct": correct, "wrong": wrong,
                          "status": "active",
                          "last_outcome": scored["outcome"]},
                "consecutive_wrong": wrong,
                "computed_only": True,
            })
    changes = {
        "pool": pool_changes,
        "primitive_proposals": scored["primitive_proposals"],
        "note": ("Parameter changes are PROPOSALS stored here, not "
                 "applied: ir.py / config.py are never rewritten by "
                 "reflection — the coordinator's integration step "
                 "applies them.")
        if scored["primitive_proposals"] else None,
    }
    if not scored["specialists"]:
        changes["pool_note"] = ("no specialist involved in this decision "
                                "(debate verdict) — no pool weight changed")
    reflection = {
        "decision_id": scored["decision_id"],
        "decision_kind": scored["decision_kind"],
        "subject": scored["subject"],
        "outcome": scored["outcome"],
        "outcome_detail": scored["outcome_detail"],
        "what_learned": scored["what_learned"],
        "changes": changes,
        "reflection_id": None,
        "journal_id": None,
        "recorded": record,
        "storage": storage,
    }
    if not record:
        return reflection
    reflection_id = _add_reflection(conn, {
        "created_ts": now, "decision_id": scored["decision_id"],
        "decision_kind": scored["decision_kind"],
        "subject": scored["subject"], "outcome": scored["outcome"],
        "outcome_detail": json.dumps(scored["outcome_detail"], default=str),
        "what_learned": scored["what_learned"],
        "changes_json": changes, "journal_id": None})
    symbol = scored.get("symbol") or scored["subject"]
    journal_id = _journal.log_review(
        symbol,
        f"Reflection ({scored['decision_kind']} {scored['decision_id']}): "
        f"outcome {scored['outcome']} — {scored['what_learned']} "
        f"Pool changes: " + json.dumps(pool_changes, default=str)
        + (f" Primitive proposals: "
           + json.dumps(scored["primitive_proposals"], default=str)
           if scored["primitive_proposals"] else ""),
        db_path=db_path)
    conn.execute("UPDATE reflections SET journal_id = ? WHERE id = ?",
                 (journal_id, reflection_id))
    conn.commit()
    reflection["reflection_id"] = reflection_id
    reflection["journal_id"] = journal_id
    return reflection


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def reflect(decision_id=None, db_path=None):
    """Run one reflection pass over recorded decisions.

    ``decision_id`` targets one decision (``"trade:<id>"``,
    ``"variant:<variant_id>"`` or ``"debate:<journal_id>"``); with
    none, the pass hunts in priority order — closed paper trades,
    then kept-then-retested strategy variants, then debate verdicts —
    and scores the first kind that has anything scorable. A second
    pass scores nothing already reflected (reflection rows are
    keyed by decision id), so re-running is safe.

    Returns ``{"reflected": [...], "pending": [...], "note": ...,
    "recorded": bool, "storage": ...}``. When nothing at all is
    scorable, ``reflected`` is ``[]`` and ``note`` says so honestly.
    When the pool tables are absent (real agent.db before workstream 1
    lands them), the pass runs compute-only: the full reflection is
    computed from the real recorded rows and returned, but nothing is
    written anywhere (``recorded`` False).
    """
    db_path = db_path or DEFAULT_DB_PATH
    conn = _db.init_db(db_path)
    try:
        pool_present = _pool_tables_present(conn)
        storage = ("db_helpers" if callable(getattr(_db, "update_specialist", None))
                   and callable(getattr(_db, "add_reflection", None))
                   else "local_fallback") if pool_present else "compute_only"
        record = pool_present
        reflected, pending, note = [], [], None

        # Parse an explicit target, if any.
        kind = None
        target = None
        if decision_id is not None:
            try:
                kind, target = decision_id.split(":", 1)
                target = int(target)
            except ValueError:
                return {"reflected": [], "pending": [],
                        "note": f"bad decision_id {decision_id!r} — "
                                "expected 'trade:<id>', 'variant:<id>' or "
                                "'debate:<journal_id>'",
                        "recorded": False, "storage": storage,
                        "premise_reviews": []}

        def _hunt_trades():
            rows, _ = _find_closed_trades(
                conn, trade_id=target if kind == "trade" else None)
            return [_score_trade(conn, t) for t in rows]

        def _hunt_variants():
            pairs, pend = _find_variant_decisions(
                conn, variant_id=target if kind == "variant" else None)
            return [_score_variant(conn, k, r) for k, r in pairs], pend

        def _hunt_debates():
            found, _ = _find_debate_verdicts(
                conn, journal_id=target if kind == "debate" else None)
            out, pend = [], []
            for entry, symbol, date, winner in found:
                scored, note_ = _score_debate(conn, entry, symbol, date,
                                              winner)
                if scored is not None:
                    out.append(scored)
                elif note_ is not None:
                    pend.append(note_)
            return out, pend

        if kind == "trade":
            scored = _hunt_trades()
        elif kind == "variant":
            scored, pending = _hunt_variants()
        elif kind == "debate":
            scored, pending = _hunt_debates()
        elif kind is not None:
            return {"reflected": [], "pending": [],
                    "note": f"unknown decision kind {kind!r} — expected "
                            "'trade', 'variant' or 'debate'",
                    "recorded": False, "storage": storage,
                    "premise_reviews": []}
        else:
            # Priority hunt: first kind with anything scorable wins;
            # pending notes from every kind are kept, not overwritten.
            scored = _hunt_trades()
            if not scored:
                scored, pend = _hunt_variants()
                pending.extend(pend)
            if not scored:
                scored, pend = _hunt_debates()
                pending.extend(pend)

        for s in scored:
            reflected.append(_record(conn, s, storage, record, db_path))

        # Premise review (workstream 5): after scoring, each distinct
        # strategy behind the scored decisions gets at most one premise
        # review per pass — and premise_review itself refuses to
        # re-record an identical review (same failure fingerprint).
        # A failure here never breaks the reflection pass.
        premise_reviews = []
        if record:
            seen_strategies = []
            for s in scored:
                name = _premise_strategy_for(s)
                if not name or name in seen_strategies:
                    continue
                seen_strategies.append(name)
                try:
                    premise_reviews.append(
                        premise_review(name, db_path=db_path))
                except Exception as exc:  # noqa: BLE001 - report, don't fail
                    premise_reviews.append({
                        "strategy": name, "triggered": None,
                        "error": f"premise review failed: {exc}",
                        "recorded": False})

        if not reflected and not pending:
            note = ("no scorable recorded decision yet — no closed paper "
                    "trades with a recorded P&L, no kept variant with a "
                    "later re-test, and no debate verdict whose next "
                    "session has closed")
        elif not reflected:
            note = ("scorable decisions exist but none could be scored "
                    "yet — see 'pending'")
        elif not record:
            note = ("pool tables (specialists / reflections) are not "
                    "present in this database yet (workstream 1 has not "
                    "landed them) — the reflection(s) above were computed "
                    "from the real recorded rows but recorded NOWHERE: "
                    "no pool change, no reflection row, no journal "
                    "entry. Re-run once workstream 1 has seeded the pool.")
        return {"reflected": reflected, "pending": pending, "note": note,
                "premise_reviews": premise_reviews,
                "recorded": record, "storage": storage}
    finally:
        conn.close()


def reflect_trade(trade_id, db_path=None):
    """Score one closed trade (``trade:<id>``). Returns the same shape
    as :func:`reflect` for that single decision. Raises KeyError when
    the trade does not exist or is not a scorable closed trade."""
    result = reflect(decision_id=f"trade:{trade_id}", db_path=db_path)
    if not result["reflected"]:
        raise KeyError(
            f"reflect_trade: trade {trade_id} is not a scorable closed "
            "trade (missing, still open, or no recorded P&L) — "
            f"{result.get('note')}")
    return result


def main(argv=None):
    """``python reflection.py --reflect [--db PATH] [--decision-id ID]``.

    Prints the reflection pass as JSON. Exit 0 when at least one
    decision was reflected (or when the pass ran compute-only with a
    computed reflection); exit 2 when nothing was scorable.
    """
    ap = argparse.ArgumentParser(
        description="Reflection agent: score recorded decisions once "
                    "later evidence exists (paper trading only).")
    ap.add_argument("--reflect", action="store_true",
                    help="Run a reflection pass")
    ap.add_argument("--db", default=None, help="Path to agent.db")
    ap.add_argument("--decision-id", default=None,
                    help="Score one decision: trade:<id>, variant:<id> "
                         "or debate:<journal_id>")
    ap.add_argument("--premise-review", default=None, metavar="STRATEGY",
                    help="Review the premise of a repeatedly-failing "
                         "strategy, e.g. vwap_pullback")
    args = ap.parse_args(argv)
    if args.premise_review:
        result = premise_review(args.premise_review, db_path=args.db)
        print(json.dumps(result, indent=2, default=str))
        return 0 if result.get("triggered") else 2
    if not args.reflect and not args.decision_id:
        ap.print_help()
        return 2
    result = reflect(decision_id=args.decision_id, db_path=args.db)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result["reflected"] else 2


if __name__ == "__main__":
    sys.exit(main())

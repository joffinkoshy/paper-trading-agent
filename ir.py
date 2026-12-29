"""Orchestration agent + financial intermediate representation (IR).

PAPER TRADING ONLY. Simulated cash, no broker, no real orders, no login,
no credentials, no paid APIs, no API keys.

This module is workstream 3 of the TradingTeam-style orchestration build.
It defines the IR, the deterministic operator primitives, the program
generator (from the meta agent's team), and the program executor / replay
verifier. It does NOT edit graph.py / agent.py / db.py, and it never
places a trade without explicit ``confirm=True``.

===========================================================================
IR CONTRACT (the coordinator's integration uses exactly this)
===========================================================================

A program is a JSON list of steps. Each step is::

    {"step": int,                 # 1-based, runs in list order
     "op": "agent" | "primitive", # what kind of step this is
     "name": str,                 # agent name or primitive name
     "inputs": {...},             # explicit JSON inputs for the step
     "output_key": str,           # where the step's output is stored
     "condition": str}            # OPTIONAL: run only when true (see below)

A step's output is stored under ``output_key`` in the program's running
context dict (``context`` starts as a copy of the ``inputs`` passed to
``execute_program``). Later steps read earlier outputs through ``$ref``:

    {"$ref": "debate"}             -> context["debate"] (whole output)
    {"$ref": "trader.proposals"}   -> context["trader"]["proposals"]
    {"$ref": "risk_agent.vetoed"}  -> context["risk_agent"]["vetoed"]

A ``$ref`` that cannot be resolved yields ``None`` — never an invented
value, and the step that needed it records the miss in its output.

Agent names (the existing graph node names — graph.py ``AgentState`` /
``build_graph``)::

    researcher, fundamentals_analyst, technical_analyst,
    market_structure_analyst, news_sentiment_analyst, debate, trader,
    risk_agent, portfolio_manager, executor, critic, innovator,
    memory_agent, meta_agent, reflection_agent

``meta_agent`` and ``reflection_agent`` have no sibling module yet, so the
default dispatch records them as skipped (never invented). The meta agent
is the caller that assembles the team — it is not a step in the programs
``generate_program`` builds.

Primitive names (the four deterministic operators in this module)::

    weighted_vote, veto_if, require_evidence, cap_position

Conditions (``"condition"`` on a step; absent means "always run")::

    "pending_innovation"  — run only when the context carries a
                             ``pending_innovation`` (set by the critic's
                             output). Used by the innovator step.
    "not_vetoed"          — run only when no veto is recorded in the
                             context (no ``vetoed`` flag, no non-empty
                             ``risk_vetoes``). Used by the executor step.
    "pm_approved"         — run only when the portfolio manager's
                             decisions (context ``portfolio_manager``)
                             contain an ``approved`` decision matching the
                             step's ``inputs["proposal"]`` (symbol + side).
                             Used by cap_position steps.
    anything else         — unknown condition: the step is SKIPPED
                             (fail closed) with the reason recorded.

Execution / safety rules (mirroring graph.py's checkpoint + veto rules):

* Steps run in list order. A failed agent call is recorded as a skipped
  output (``{"skipped": True, "reason": ...}``) — never invented, never a
  crash of the whole run.
* ``veto_if`` returning ``vetoed=True`` halts all FURTHER TRADE steps
  (trader, risk_agent, portfolio_manager, cap_position, executor): each
  is recorded as skipped with the veto reason, and the run's status is
  ``"halted_veto"``. Review steps (critic, innovator, memory_agent)
  still run — exactly as graph.py routes a vetoed run to critic/memory,
  never to the executor.
* The executor agent step is NEVER run by ``execute_program`` unless the
  ``inputs`` explicitly contain ``{"confirm": True}``. Without it,
  execution stops BEFORE the executor step and returns status
  ``"awaiting_confirmation"`` with the program + outputs so far (the
  graph's ``interrupt_before=["executor"]`` checkpoint, in IR form).
  Later steps (critic / memory) do not run on that stop either.
* ``replay_program`` NEVER runs the executor step (it forces
  ``confirm=False`` and guards the executor dispatch entry), so a replay
  can never place a trade even for a program that was confirmed once.
  Replay flags diffs on network-dependent steps (researcher, analysts,
  trader, innovator), on the wall-clock session time embedded in
  ``risk_agent`` output, and on near-tie ranking swaps in
  ``memory_agent`` recall — those are properties of the underlying
  modules, not IR nondeterminism.

Primitives (exact semantics — see each function's docstring):

* ``weighted_vote(votes)`` — weighted mean of analyst scores in [-1, 1],
  side bull / bear / neutral at +/-0.1. Empty votes -> neutral, 0.0.
* ``veto_if(condition, reason)`` — ``{"vetoed": bool, "reason": str}``.
* ``require_evidence(strategy, ...)`` — FAILS CLOSED on the RECORDED
  out-of-sample record (strategies.backtest_json, same combined shape
  graph.py's ``_oos_record`` uses; strategy_variants for variants).
* ``cap_position(capital, qty, entry, stop, strategy=None, db_path=None)``
  — half-Kelly from a MEASURED expectancy triplet when the recorded
  backtest carries one, else fixed-fractional fallback; qty is hard
  capped so notional <= 25% of capital.

Storage: programs are stored via ``db.add_ir_program`` /
``db.get_ir_program`` (added by workstream 1; this module codes against
those EXACT signatures and never creates the table itself). Until
workstream 1 lands, ``execute_program`` records that storage is
unavailable and returns ``program_id=None`` — it never writes the
``ir_programs`` table into the real agent.db itself.
"""

import json
import uuid
from dataclasses import asdict, is_dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import risk

_TZ = ZoneInfo("Asia/Kolkata")

# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------

AGENT_NAMES = (
    "researcher", "fundamentals_analyst", "technical_analyst",
    "market_structure_analyst", "news_sentiment_analyst", "debate",
    "trader", "risk_agent", "portfolio_manager", "executor", "critic",
    "innovator", "memory_agent", "meta_agent", "reflection_agent",
)

PRIMITIVE_NAMES = ("weighted_vote", "veto_if", "require_evidence",
                   "cap_position")

ANALYST_KINDS = ("fundamentals", "technical", "market_structure",
                 "news_sentiment")

# Steps whose output can change run to run because they hit the network
# (live market / news / research fetches, or walk-forward replays over
# freshly fetched bars). Replay flags diffs on these steps as
# network-dependent instead of treating them as IR nondeterminism.
NETWORK_DEPENDENT = frozenset({
    "researcher", "fundamentals_analyst", "technical_analyst",
    "market_structure_analyst", "news_sentiment_analyst", "trader",
    "innovator",
})

# Steps whose output can change run to run for non-network reasons, also
# flagged by replay rather than treated as IR nondeterminism:
#   risk_agent   — risk.check_limits embeds the wall-clock session time
#                   in its check details ("now 00:59 IST ..."), so the
#                   minute rolling over changes the text (same verdict).
#   memory_agent — memory.py's hybrid recall ranks lessons by TF-IDF +
#                   recency; near-tied lessons can swap rank between
#                   runs seconds apart, so the top-k list can differ
#                   while every lesson itself is unchanged.
TIME_DEPENDENT = frozenset({"risk_agent"})
RANKING_DEPENDENT = frozenset({"memory_agent"})

# Steps a risk veto halts (trade steps only; critic / innovator /
# memory_agent are review steps and still run after a veto).
_TRADE_STEPS = frozenset({
    "trader", "risk_agent", "portfolio_manager", "executor",
    "cap_position",
})

# check_limits check names that veto a run (graph.py _VETO_CHECK_NAMES).
_VETO_CHECK_NAMES = {"capital", "daily_loss", "consecutive_losses",
                     "max_trades"}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _now():
    """Current time as Asia/Kolkata ISO text, matching db.py's convention."""
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _as_jsonable(value):
    """Make a value JSON-safe (dataclasses, tuples, dates, ...)."""
    if is_dataclass(value):
        return _as_jsonable(asdict(value))
    if isinstance(value, dict):
        return {str(k): _as_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_as_jsonable(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _try_call(fn, *args, **kwargs):
    """Call ``fn``; on a TypeError (signature mismatch) retry positionally
    with just the args. Returns (ok, result_or_error). Mirrors
    graph.py's ``_try_call``."""
    try:
        return True, fn(*args, **kwargs)
    except TypeError:
        try:
            return True, fn(*args)
        except Exception as exc:
            return False, str(exc)
    except Exception as exc:
        return False, str(exc)


def _skip(name, reason):
    """The standard skip marker: recorded, never invented content."""
    return {"skipped": True, "agent": name, "reason": reason}


# ---------------------------------------------------------------------------
# Primitives — deterministic operators with EXACT semantics
# ---------------------------------------------------------------------------

def weighted_vote(votes):
    """Weighted vote over specialist scores.

    ``votes`` is a list of ``{"specialist": name, "score": float in
    [-1, 1], "weight": float}``. Returns::

        {"weighted_score": sum(score*weight) / sum(weight),
         "side": "bull" if score > 0.1 else "bear" if score < -0.1
                 else "neutral",
         "total_weight": sum(weight),
         "votes": [...]}   # the votes as counted (echoed for audit)

    Empty votes (or no usable votes) -> ``{"weighted_score": 0.0,
    "side": "neutral", "total_weight": 0.0, "votes": []}`` — never divide
    by zero, never invent a vote. A malformed vote (missing / non-numeric
    score or weight, score outside [-1, 1]) is EXCLUDED from the count
    and listed under ``"excluded"`` instead of being guessed at.
    """
    counted, excluded = [], []
    for v in (votes or []):
        if not isinstance(v, dict):
            excluded.append({"vote": _as_jsonable(v),
                             "reason": "not a dict"})
            continue
        try:
            score = float(v.get("score"))
            weight = float(v.get("weight"))
        except (TypeError, ValueError):
            excluded.append({"vote": _as_jsonable(v),
                             "reason": "score/weight not numeric"})
            continue
        if not (-1.0 <= score <= 1.0):
            excluded.append({"vote": _as_jsonable(v),
                             "reason": "score outside [-1, 1]"})
            continue
        if weight < 0:
            excluded.append({"vote": _as_jsonable(v),
                             "reason": "negative weight"})
            continue
        counted.append({"specialist": str(v.get("specialist") or ""),
                        "score": score, "weight": weight})
    total = sum(v["weight"] for v in counted)
    if not counted or total <= 0:
        out = {"weighted_score": 0.0, "side": "neutral",
               "total_weight": 0.0, "votes": []}
    else:
        score = sum(v["score"] * v["weight"] for v in counted) / total
        out = {"weighted_score": round(score, 6),
               "side": ("bull" if score > 0.1 else
                        "bear" if score < -0.1 else "neutral"),
               "total_weight": round(total, 6),
               "votes": counted}
    if excluded:
        out["excluded"] = excluded
    return out


def veto_if(condition, reason=None):
    """Veto gate. Returns ``{"vetoed": bool(condition), "reason": str}``.

    When ``vetoed`` is True the executor MUST halt: ``execute_program``
    stops running further trade steps and records the halt (status
    ``"halted_veto"``). ``reason`` defaults to ``""``.
    """
    return {"vetoed": bool(condition), "reason": str(reason or "")}


def _oos_record(strategy_name, db_path=None):
    """The RECORDED out-of-sample evidence for a strategy, or None.

    Mirrors graph.py's ``_oos_record`` exactly for the strategies table:
    reads ``backtest_json`` (the combined shape research.py stores:
    ``{"plain", "walkforward", "verdict", "walkforward_note"}``) and
    returns ``{"has_oos", "verdict", "oos_expectancy_rs",
    "oos_round_trips", "wfe", "plain_verdict", "status", "note",
    "source", "record"}`` — or None when no row / no usable record
    exists. Never runs a backtest.

    If the strategies table has no row, ``strategy_variants`` is checked
    for a variant of that name (latest row wins): a variant kept
    ``active`` counts as verdict ``"PASS"`` (variants are kept active
    only when OOS expectancy after costs is > 0 over >= 10 OOS round
    trips — db.py), ``disabled`` counts as ``"FAIL"``, anything else has
    verdict None. ``"record"`` carries the raw stored report (strategies
    table) or variant row (strategy_variants) so callers can look for a
    measured expectancy triplet for Kelly sizing.
    """
    try:
        import db as _db
        conn = _db.init_db(db_path)
        try:
            row = conn.execute(
                "SELECT backtest_json, status FROM strategies WHERE name = ?",
                (strategy_name,)).fetchone()
            if row is None:
                vrow = conn.execute(
                    "SELECT * FROM strategy_variants WHERE variant_name = ?"
                    " ORDER BY id DESC LIMIT 1",
                    (strategy_name,)).fetchone()
            else:
                vrow = None
        finally:
            conn.close()
    except Exception:
        return None
    if row is not None:
        if not row[0]:
            return None
        try:
            stored = json.loads(row[0])
        except (ValueError, TypeError):
            return None
        if not isinstance(stored, dict):
            return None
        wf = stored.get("walkforward")
        if isinstance(wf, dict):
            agg = wf.get("aggregate_oos") or {}
            return {"has_oos": True, "verdict": wf.get("verdict"),
                    "oos_expectancy_rs": agg.get("oos_expectancy_rs"),
                    "oos_round_trips": agg.get("oos_round_trips"),
                    "wfe": wf.get("walkforward_efficiency"),
                    "plain_verdict":
                        (stored.get("plain") or {}).get("verdict"),
                    "status": row[1], "source": "strategies",
                    "note": stored.get("walkforward_note") or "",
                    "record": stored}
        plain = stored.get("plain") if isinstance(stored.get("plain"), dict) \
            else stored
        return {"has_oos": False, "verdict": None,
                "oos_expectancy_rs": None, "oos_round_trips": None,
                "wfe": None, "plain_verdict": plain.get("verdict"),
                "status": row[1], "source": "strategies",
                "note": stored.get("walkforward_note")
                        or "no walk-forward leg recorded",
                "record": stored}
    if vrow is None:
        return None
    v = dict(vrow)
    status = v.get("status")
    verdict = ("PASS" if status == "active" else
               "FAIL" if status == "disabled" else None)
    return {"has_oos": v.get("oos_round_trips") is not None,
            "verdict": verdict,
            "oos_expectancy_rs": v.get("oos_expectancy_rs"),
            "oos_round_trips": v.get("oos_round_trips"),
            "wfe": v.get("wfe"), "plain_verdict": None,
            "status": status, "source": "strategy_variants",
            "note": "variant row (latest) in strategy_variants",
            "record": v}


def _expectancy_triplet(record):
    """{win_rate, avg_win, avg_loss} measured in a stored record, or None.

    Looks for an ``"expectancy"`` dict with those three keys on the
    walk-forward aggregate, the plain aggregate, or the record top
    level. The records backtest.py currently stores do NOT carry such a
    triplet (``aggregate_oos`` has only the pooled expectancy in Rs and
    the round-trip count) — so this returns None for them and the caller
    must fall back to fixed-fractional sizing. A triplet is NEVER
    derived from a single expectancy number: Kelly needs the win rate
    AND the payoff ratio, and a pooled Rs expectancy cannot supply them.
    """
    if not isinstance(record, dict):
        return None
    candidates = []
    wf = record.get("walkforward")
    if isinstance(wf, dict):
        candidates.append((wf.get("aggregate_oos") or {}).get("expectancy"))
        candidates.append(wf.get("expectancy"))
    plain = record.get("plain")
    if isinstance(plain, dict):
        candidates.append((plain.get("aggregate") or {}).get("expectancy"))
        candidates.append(plain.get("expectancy"))
    candidates.append(record.get("expectancy"))
    for cand in candidates:
        if not isinstance(cand, dict):
            continue
        try:
            p = float(cand["win_rate"])
            w = float(cand["avg_win"])
            l = float(cand["avg_loss"])
        except (KeyError, TypeError, ValueError):
            continue
        if 0.0 <= p <= 1.0 and w > 0 and l > 0:
            return {"win_rate": p, "avg_win": w, "avg_loss": l}
    return None


def require_evidence(strategy, min_oos_expectancy_rs=0.0,
                     min_oos_round_trips=20, db_path=None):
    """Evidence gate for one strategy. FAILS CLOSED.

    Reads the RECORDED backtest (see ``_oos_record``). Returns::

        {"passed": bool, "strategy": name, "has_oos": bool,
         "verdict": str | None, "oos_expectancy_rs": float | None,
         "oos_round_trips": int | None, "reason": str,
         "plain_verdict": str | None, "source": "strategies" |
         "strategy_variants" | None}

    ``passed`` is True ONLY when ALL hold: a record exists, it has an
    out-of-sample leg, its OOS verdict is ``"PASS"``, OOS expectancy is
    strictly greater than ``min_oos_expectancy_rs`` (default 0.0), and
    OOS round trips are at least ``min_oos_round_trips`` (default 20 —
    raised from 10 by reflection id 4 on 2026-12-30: a keep made on 32
    round trips failed on wider validation, so the IR evidence bar is
    deliberately stricter than the innovator keep rule, which stays
    at 10 for historical verdicts).
    Every failure states its reason: no record, no OOS leg, verdict !=
    PASS, expectancy <= minimum, or round trips < minimum. Never runs a
    backtest, never invents evidence.
    """
    name = str(strategy or "")
    rec = _oos_record(name, db_path)
    base = {"strategy": name, "has_oos": False, "verdict": None,
            "oos_expectancy_rs": None, "oos_round_trips": None,
            "plain_verdict": None, "source": None}
    if rec is None:
        return dict(base, passed=False,
                    reason=f"no recorded backtest at all for strategy "
                           f"{name!r} — no OOS evidence")
    base.update({"has_oos": bool(rec["has_oos"]), "verdict": rec["verdict"],
                 "oos_expectancy_rs": rec["oos_expectancy_rs"],
                 "oos_round_trips": rec["oos_round_trips"],
                 "plain_verdict": rec["plain_verdict"],
                 "source": rec["source"]})
    if not rec["has_oos"]:
        return dict(base, passed=False,
                    reason=f"no out-of-sample record for {name} (plain "
                           f"verdict {rec['plain_verdict']}, "
                           f"{rec['note']}) — cannot approve without OOS "
                           f"evidence")
    if rec["verdict"] != "PASS":
        return dict(base, passed=False,
                    reason=f"OOS verdict {rec['verdict']} for {name} "
                           f"(OOS expectancy Rs "
                           f"{rec['oos_expectancy_rs']}, "
                           f"{rec['oos_round_trips']} OOS round trips)")
    exp = rec["oos_expectancy_rs"]
    if exp is None or not (exp > min_oos_expectancy_rs):
        return dict(base, passed=False,
                    reason=f"OOS expectancy Rs {exp} <= minimum Rs "
                           f"{min_oos_expectancy_rs} for {name}")
    rt = rec["oos_round_trips"]
    if rt is None or rt < min_oos_round_trips:
        return dict(base, passed=False,
                    reason=f"only {rt} OOS round trips for {name} "
                           f"(need >= {min_oos_round_trips})")
    return dict(base, passed=True,
                reason=f"OOS PASS for {name} (expectancy Rs {exp}, {rt} "
                       f"OOS round trips, WFE {rec['wfe']})")


def cap_position(capital, qty, entry, stop, strategy=None, db_path=None):
    """Cap a proposed quantity by measured risk sizing + the 25% hard cap.

    ``qty`` is the REQUESTED quantity. The function computes the
    risk-sized quantity (``risk_qty``) and returns::

        {"qty": capped int, "method": "half_kelly" | "fixed_fractional",
         "uncapped_qty": int, "capped": bool, "reason": str,
         "risk_qty": int, "cap_qty": int, "strategy": name | None}

    * ``method`` is ``"half_kelly"`` only when the strategy's RECORDED
      backtest carries a measured expectancy triplet (win_rate, avg_win,
      avg_loss — see ``_expectancy_triplet``) with a positive Kelly
      fraction; then ``risk_qty`` comes from ``risk.half_kelly_qty``
      (half-Kelly, itself capped at the risk-per-trade policy cap).
      Otherwise — no triplet, unusable numbers, or no edge — the method
      is ``"fixed_fractional"`` and ``risk_qty`` comes from
      ``risk.size_position`` at the policy risk-per-trade (0.5%).
      Expectancy is read from the recorded backtest, never invented.
    * ``cap_qty = int(0.25 * capital // entry)`` is the hard 25%
      position cap (notional <= 25% of capital), applied on top.
    * ``qty = min(requested qty, risk_qty, cap_qty)``;
      ``uncapped_qty`` is the requested qty (before any capping);
      ``capped`` is True exactly when the returned qty is smaller than
      the requested qty. ``reason`` names the binding bound (risk-size
      bound, 25% position cap, or within limits).
    * Direction-aware like ``risk.sizing_for_strategy``: entry > stop
      sizes a long, stop > entry sizes a short, on |entry - stop|.
      Returns qty 0 (fixed_fractional) when the trade cannot be sized
      (non-positive capital/entry, entry == stop, qty < 1).
    """
    try:
        capital_f = float(capital)
        qty_in = int(qty)
        entry_f = float(entry)
        stop_f = float(stop)
    except (TypeError, ValueError):
        return {"qty": 0, "method": "fixed_fractional", "uncapped_qty": 0,
                "capped": False, "risk_qty": 0, "cap_qty": 0,
                "strategy": strategy,
                "reason": "cannot size: capital/qty/entry/stop not numeric"}
    if capital_f <= 0 or entry_f <= 0 or qty_in <= 0:
        return {"qty": 0, "method": "fixed_fractional",
                "uncapped_qty": max(qty_in, 0), "capped": qty_in > 0,
                "risk_qty": 0, "cap_qty": 0, "strategy": strategy,
                "reason": "cannot size: non-positive capital/entry/qty"}
    if entry_f == stop_f:
        return {"qty": 0, "method": "fixed_fractional",
                "uncapped_qty": qty_in, "capped": True,
                "risk_qty": 0, "cap_qty": 0, "strategy": strategy,
                "reason": "cannot size: entry == stop (zero risk distance)"}
    hi, lo = (entry_f, stop_f) if entry_f > stop_f else (stop_f, entry_f)
    cap_qty = int(0.25 * capital_f // entry_f)
    method = "fixed_fractional"
    risk_qty = risk.size_position(capital_f, risk.POLICY["risk_per_trade"],
                                  hi, lo)
    triplet = None
    if strategy:
        rec = _oos_record(str(strategy), db_path)
        if rec is not None:
            triplet = _expectancy_triplet(rec.get("record"))
    if triplet is not None:
        f = risk.kelly_fraction(triplet["win_rate"], triplet["avg_win"],
                                triplet["avg_loss"])
        if f is not None and f > 0:
            risk_qty = risk.half_kelly_qty(
                capital_f, triplet["win_rate"], triplet["avg_win"],
                triplet["avg_loss"], hi, lo)
            method = "half_kelly"
    allowed = min(risk_qty, cap_qty)
    qty_out = max(0, min(qty_in, allowed))
    if qty_out == qty_in:
        reason = (f"within limits: requested {qty_in} <= risk-sized "
                  f"{risk_qty} ({method}) and 25% cap {cap_qty}")
    elif allowed == cap_qty and cap_qty < risk_qty:
        reason = (f"25% position cap bound: {qty_out} (notional Rs "
                  f"{qty_out * entry_f:,.2f} <= 25% of capital Rs "
                  f"{capital_f:,.2f}); risk-sized qty was {risk_qty} "
                  f"({method}), requested {qty_in}")
    else:
        reason = (f"risk-size bound: {qty_out} (risk-sized qty {risk_qty} "
                  f"via {method} at 0.5% risk per trade, 25% cap "
                  f"{cap_qty}); requested {qty_in}")
    return {"qty": qty_out, "method": method, "uncapped_qty": qty_in,
            "capped": qty_out < qty_in, "risk_qty": risk_qty,
            "cap_qty": cap_qty, "strategy": strategy, "reason": reason}


# ---------------------------------------------------------------------------
# Team normalisation (the meta agent's team, as generate_program receives it)
# ---------------------------------------------------------------------------

def _team_get(team, key, default=None):
    """Read ``key`` from a team dict or an object with attributes."""
    if isinstance(team, dict):
        return team.get(key, default)
    return getattr(team, key, default)


def _normalize_team(team):
    """Normalise a team assembly into a plain dict.

    Accepted shapes:

    * a dict (or an object) with ``analysts`` (list of the four kinds,
      default all four), ``debate`` (bool, default True when ``debaters``
      is non-empty), ``debaters`` (list, default ["bull", "bear"] when
      debate is on), ``trading`` (bool, default True) and ``weights``
      ({specialist kind: weight}, default 1.0 each);
    * the ``meta.assemble_team`` output (workstream 2): a dict with a
      ``"team"`` list of member dicts ``{name, kind, role, reason,
      weight}`` plus a top-level ``"trading"`` flag. Analysts are the
      members with kind ``"analyst"``, debaters the members with kind
      ``"debater"``, weights come from the pool, and members with kind
      ``"strategy"`` are recorded as ``selected_strategies`` (candidates
      the team will consider — the trader still has to propose them).

    Unknown analyst kinds raise ValueError — a bad team is a programming
    error, not something to silently reinterpret.
    """
    team = team or {}
    members = _team_get(team, "team", None)
    if isinstance(members, list):
        analysts = [str(m.get("name")) for m in members
                     if isinstance(m, dict) and m.get("kind") == "analyst"]
        debaters = [str(m.get("name")) for m in members
                    if isinstance(m, dict) and m.get("kind") == "debater"]
        weights = {str(m.get("name")): float(m.get("weight", 1.0))
                   for m in members
                   if isinstance(m, dict)
                   and str(m.get("name")) in ANALYST_KINDS}
        selected = [str(m.get("name")) for m in members
                    if isinstance(m, dict) and m.get("kind") == "strategy"]
        bad = [a for a in analysts if a not in ANALYST_KINDS]
        if bad:
            raise ValueError(f"unknown analyst(s) in team: {bad} "
                             f"(known: {list(ANALYST_KINDS)})")
        return {"analysts": analysts,
                "debate": bool(debaters),
                "debaters": debaters,
                "trading": bool(_team_get(team, "trading", bool(debaters))),
                "weights": {kind: weights.get(kind, 1.0)
                            for kind in ANALYST_KINDS},
                "selected_strategies": selected,
                "source": "meta.assemble_team output"}
    analysts = _team_get(team, "analysts", None)
    if analysts is None:
        analysts = list(ANALYST_KINDS)
    analysts = [str(a) for a in analysts]
    bad = [a for a in analysts if a not in ANALYST_KINDS]
    if bad:
        raise ValueError(f"unknown analyst(s) in team: {bad} "
                         f"(known: {list(ANALYST_KINDS)})")
    debaters = _team_get(team, "debaters", None)
    debate = _team_get(team, "debate", None)
    if debate is None:
        debate = bool(debaters)
    debate = bool(debate)
    if debaters is None:
        debaters = ["bull", "bear"] if debate else []
    weights_in = _team_get(team, "weights", None) or {}
    weights = {kind: float(weights_in.get(kind, 1.0))
               for kind in ANALYST_KINDS}
    trading = bool(_team_get(team, "trading", True))
    return {"analysts": analysts, "debate": debate,
            "debaters": [str(d) for d in debaters],
            "trading": trading, "weights": weights,
            "selected_strategies": [str(s) for s in
                                    (_team_get(team, "selected_strategies",
                                              None) or [])],
            "source": str(_team_get(
                team, "source",
                "team as supplied to generate_program"))}


# ---------------------------------------------------------------------------
# $ref resolution + conditions
# ---------------------------------------------------------------------------

def _resolve_refs(value, context):
    """Resolve ``{"$ref": "a.b.c"}`` against the context (dotted path,
    dict keys and list indices). Plain values pass through unchanged.
    An unresolvable ref yields None — never an invented value."""
    if isinstance(value, dict):
        if set(value.keys()) == {"$ref"} and isinstance(value["$ref"], str):
            cur = context
            for part in value["$ref"].split("."):
                if isinstance(cur, dict) and part in cur:
                    cur = cur[part]
                elif isinstance(cur, (list, tuple)) and part.isdigit() \
                        and int(part) < len(cur):
                    cur = cur[int(part)]
                else:
                    return None
            return _as_jsonable(cur)
        return {k: _resolve_refs(v, context) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve_refs(v, context) for v in value]
    return value


def _context_flag(context, key):
    """True when ``key`` is truthy at the context top level or inside any
    output dict in the context (one level deep)."""
    if context.get(key):
        return True
    for v in context.values():
        if isinstance(v, dict) and v.get(key):
            return True
    return False


def _context_vetoed(context):
    """True when a veto is recorded: a ``vetoed`` flag anywhere, or a
    non-empty ``risk_vetoes`` list anywhere in the context."""
    if _context_flag(context, "vetoed"):
        return True
    if context.get("risk_vetoes"):
        return True
    for v in context.values():
        if isinstance(v, dict) and v.get("risk_vetoes"):
            return True
    return False


def _pm_approved(context, proposal):
    """True when the PM's decisions approve ``proposal`` (symbol + side).

    Looks for a ``pm_decisions`` list at the context top level or inside
    the ``portfolio_manager`` output; a decision counts when
    ``decision == "approved"`` and symbol and side match.
    """
    if not isinstance(proposal, dict):
        return False
    decisions = context.get("pm_decisions")
    if decisions is None:
        pm = context.get("portfolio_manager")
        if isinstance(pm, dict):
            decisions = pm.get("pm_decisions")
    for d in (decisions or []):
        if not isinstance(d, dict):
            continue
        if d.get("decision") == "approved" \
                and d.get("symbol") == proposal.get("symbol") \
                and d.get("side") == proposal.get("side"):
            return True
    return False


def _eval_condition(condition, step, context):
    """(run, reason) for a step's ``"condition"``. Unknown conditions
    fail closed: the step is skipped."""
    if condition is None:
        return True, ""
    if condition == "pending_innovation":
        ok = _context_flag(context, "pending_innovation")
        return ok, ("pending_innovation present" if ok else
                    "no pending_innovation in context")
    if condition == "not_vetoed":
        ok = not _context_vetoed(context)
        return ok, ("not vetoed" if ok else "vetoed — halted")
    if condition == "pm_approved":
        proposal = (step.get("inputs") or {}).get("proposal")
        ok = _pm_approved(context, proposal)
        return ok, ("PM approved this proposal" if ok else
                    "PM did not approve this proposal")
    return False, f"unknown condition {condition!r} — skipped (fail closed)"


# ---------------------------------------------------------------------------
# Default dispatch — real sibling modules where they exist, lazy imports,
# skip markers where they do not (graph.py's lazy-import style).
# A dispatch callable takes (inputs, context) and returns a JSON-able dict.
# ---------------------------------------------------------------------------

def _call_analyst(kind):
    def fn(inputs, context, _kind=kind):
        try:
            import analysts
        except ImportError:
            return _skip(f"{_kind}_analyst",
                         "analysts.py not available — skipped with a note, "
                         "nothing invented")
        call = getattr(analysts, f"{_kind}_analyst", None)
        if call is None:
            return _skip(f"{_kind}_analyst",
                         f"analysts.py has no {_kind}_analyst()")
        ok, result = _try_call(call, inputs.get("symbol"),
                               db_path=inputs.get("db_path"))
        if not ok or not isinstance(result, dict):
            return _skip(f"{_kind}_analyst",
                         f"{_kind}_analyst failed: {result}")
        return _as_jsonable(result)
    return fn


def _call_researcher(inputs, context):
    try:
        import research
    except ImportError:
        return _skip("researcher",
                     "research.py not available — skipped with a note, "
                     "nothing invented")
    ok, result = _try_call(
        research.research_strategy, inputs.get("query") or
        "opening range breakout strategy rules",
        symbols=inputs.get("symbols") or [inputs.get("symbol")],
        days=60)
    if not ok:
        return {"query": inputs.get("query"), "verdict": "FAILED",
                "error": str(result)}
    return _as_jsonable(result)


def _call_debate(inputs, context):
    try:
        import debate as _debate
    except ImportError:
        return _skip("debate",
                     "debate.py not available — skipped with a note, "
                     "nothing invented")
    symbol = inputs.get("symbol")
    reports = {"symbol": symbol}
    for key in (inputs.get("analysts") or []):
        rep = context.get(key)
        if isinstance(rep, dict):
            kind = rep.get("analyst") or key.replace("_analyst", "")
            reports[kind] = rep
    ok, result = _try_call(_debate.debate, reports, symbol,
                           db_path=inputs.get("db_path"))
    if not ok or not isinstance(result, dict):
        return _skip("debate", f"debate() failed: {result}")
    return _as_jsonable(result)


def _call_trader(inputs, context):
    try:
        import planner
    except ImportError:
        return _skip("trader",
                     "planner.py not available — skipped with a note, "
                     "nothing invented")
    goal = {"mode": inputs.get("mode") or "intraday",
            "symbols": list(inputs.get("symbols") or [])}
    ok, result = _try_call(
        planner.propose_plan, goal,
        reasoner_name=inputs.get("reasoner") or "rule",
        db_path=inputs.get("db_path"),
        debate=inputs.get("debate") or {})
    if not ok or not isinstance(result, dict):
        return _skip("trader", f"propose_plan failed: {result}")
    return _as_jsonable(result)


def _call_risk_agent(inputs, context):
    """Run-level limits + per-proposal vetting, mirroring graph.py's
    risk_agent: only capital / daily-loss / consecutive-loss / max-trades
    failures veto; a session-clock failure alone is a time note."""
    capital = float(inputs.get("capital") or 0.0)
    state = {"capital": capital,
             "day_pnl": float(inputs.get("day_pnl") or 0.0),
             "trades_today": int(inputs.get("trades_today") or 0),
             "consecutive_losses": int(inputs.get("consecutive_losses") or 0),
             "mode": inputs.get("mode") or "intraday"}
    limits = risk.check_limits(state)
    failed = [c["name"] for c in (limits.get("checks") or [])
              if not c.get("ok")]
    veto_names = [n for n in failed if n in _VETO_CHECK_NAMES]
    proposals = inputs.get("proposals") or []
    if veto_names:
        veto = {"reason": limits.get("reason", "blocked"),
                "failed_checks": failed, "capital": capital,
                "day_pnl": state["day_pnl"],
                "trades_today": state["trades_today"]}
        return {"ok": False, "reason": veto["reason"],
                "checks": limits.get("checks"), "vetoed": True,
                "risk_vetoes": [veto],
                "risk_approvals": [
                    {"symbol": p.get("symbol"), "side": p.get("side"),
                     "approved": False,
                     "reasons": [f"run-level risk veto: {veto['reason']}"]}
                    for p in proposals]}
    approvals = []
    for p in (proposals or []):
        reasons, ok = [], True
        if int(p.get("qty") or 0) <= 0:
            ok = False
            reasons.append("qty is zero — cannot size the trade")
        if p.get("kind") == "entry":
            entry, stop, target = p.get("entry"), p.get("stop"), p.get("target")
            if entry and stop and target and entry != stop:
                rr = abs(target - entry) / abs(entry - stop)
                if rr < 1.5:
                    ok = False
                    reasons.append(f"target {rr:.2f}R is below the 1.5R "
                                   "minimum")
            notional = (p.get("qty") or 0) * (p.get("entry") or 0)
            if capital and notional > 0.25 * capital:
                ok = False
                reasons.append(
                    f"position cap: notional Rs {notional:,.2f} exceeds "
                    f"25% of capital Rs {capital:,.2f}")
            if not reasons:
                reasons.append("sized, bracket >= 1.5R, within position cap")
        else:
            if not reasons:
                reasons.append("exit of an open position, qty ok")
        approvals.append({"symbol": p.get("symbol"), "side": p.get("side"),
                          "approved": ok, "reasons": reasons})
    out = {"ok": True, "reason": limits.get("reason"),
           "checks": limits.get("checks"), "vetoed": False,
           "risk_vetoes": [], "risk_approvals": approvals,
           "capital": capital, "day_pnl": state["day_pnl"],
           "trades_today": state["trades_today"]}
    if failed:
        out["time_note"] = (f"{limits.get('reason')} — session-clock "
                            "failure only, not a veto (the planner "
                            "re-enforces the session gate per trade)")
    return out


def _call_portfolio_manager(inputs, context):
    """Final approve/reject per proposal on recorded evidence only —
    the same six rules as graph.py's portfolio_manager: (1) risk veto
    or missing risk decision -> REJECT; (2) no recorded backtest ->
    REJECT; (3) no OOS leg -> REJECT; (4) OOS verdict != PASS or OOS
    expectancy <= 0 -> REJECT; (5) debate contradicts / ties / missing
    -> REJECT; (6) position cap or qty <= 0 -> REJECT. Exits skip 2-5.
    Evidence comes from ``require_evidence`` (recorded only)."""
    proposals = inputs.get("proposals") or []
    debate = inputs.get("debate") or {}
    risk_map = {(r.get("symbol"), r.get("side")): r
                for r in (inputs.get("risk_approvals") or [])}
    capital = float(inputs.get("capital") or 0.0)
    db_path = inputs.get("db_path")
    if not proposals:
        return {"pm_decisions": [], "approved_proposals": [],
                "approved": False,
                "reason": "no proposals to decide on — nothing to approve"}
    decisions, approved = [], []
    for p in proposals:
        reasons, ok = [], True
        ra = risk_map.get((p.get("symbol"), p.get("side")))
        if ra is None:
            ok = False
            reasons.append("no risk-agent decision recorded for this "
                           "proposal")
        elif not ra.get("approved"):
            ok = False
            reasons.append("risk veto: "
                           + "; ".join(ra.get("reasons") or ["risk check "
                                                             "failed"]))
        else:
            reasons.append("risk agent approved")
        if ok and p.get("kind") != "exit":
            strat = p.get("strategy") or ""
            ev = require_evidence(strat, db_path=db_path)
            if not ev["has_oos"] and ev["verdict"] is None \
                    and ev["oos_expectancy_rs"] is None \
                    and "no recorded backtest" in ev["reason"]:
                ok = False
                reasons.append(f"no recorded backtest at all for strategy "
                               f"{strat!r} — no OOS evidence")
            elif not ev["passed"]:
                ok = False
                reasons.append(ev["reason"])
            else:
                reasons.append(ev["reason"])
            d = debate.get(p.get("symbol")) if isinstance(debate, dict) \
                else None
            if isinstance(d, dict):
                winner = str(d.get("winner") or "").lower()
            elif isinstance(debate, dict):
                winner = str(debate.get("winner") or "").lower()
            else:
                winner = ""
            if ok and not winner:
                ok = False
                reasons.append("no debate verdict for this symbol (debate "
                               "inconclusive or unavailable) — thin evidence")
            elif ok and winner == "tie":
                ok = False
                reasons.append("debate tied — no conviction either way")
            elif ok and ((p.get("side") == "BUY" and winner == "bear")
                         or (p.get("side") == "SHORT" and winner == "bull")):
                ok = False
                reasons.append(f"debate winner is {winner} — contradicts a "
                               f"{p.get('side')} proposal")
            elif ok:
                reasons.append(f"debate winner {winner} aligns with "
                               f"{p.get('side')}")
        if ok and p.get("kind") == "entry" and capital:
            notional = (p.get("qty") or 0) * (p.get("entry") or 0)
            if notional > 0.25 * capital:
                ok = False
                reasons.append(
                    f"position cap: notional Rs {notional:,.2f} exceeds 25% "
                    f"of capital Rs {capital:,.2f}")
            else:
                reasons.append(
                    f"within position cap (notional Rs {notional:,.2f} <= "
                    f"25% of capital)")
        if ok and int(p.get("qty") or 0) <= 0:
            ok = False
            reasons.append("qty is zero — cannot size the trade")
        decisions.append({"symbol": p.get("symbol"), "side": p.get("side"),
                          "strategy": p.get("strategy"),
                          "decision": "approved" if ok else "rejected",
                          "reasons": reasons})
        if ok:
            approved.append(p)
    return {"pm_decisions": decisions, "approved_proposals": approved,
            "approved": bool(approved)}


def _call_executor(inputs, context):
    """Place ONLY the PM-approved proposals, via portfolio.py (paper
    trades only). Reachable only when execute_program was called with
    confirm=True — see the executor gate in ``execute_program``."""
    approved = inputs.get("approved_proposals") or []
    if not approved:
        return {"trades": [], "placed": 0,
                "reason": "no approved proposals — nothing placed"}
    try:
        from portfolio import Portfolio
    except ImportError:
        return _skip("executor", "portfolio.py not available — nothing placed")
    mode = inputs.get("mode") or "intraday"
    try:
        pf = Portfolio(db_path=inputs.get("db_path"),
                       mode="intraday" if mode == "intraday" else "delivery")
    except Exception as exc:
        return {"trades": [], "placed": 0, "error": str(exc),
                "reason": f"portfolio unavailable: {exc}"}
    trades, failures = [], []
    for p in approved:
        side = str(p.get("side") or "").upper()
        sym, qty = p.get("symbol"), int(p.get("qty") or 0)
        try:
            if side == "BUY":
                res = pf.buy(sym, qty, float(p["entry"]),
                             stop=p.get("stop"), target=p.get("target"),
                             strategy=p.get("strategy") or "",
                             reason=p.get("reason") or "", mode=mode)
            elif side == "SHORT":
                res = pf.short(sym, qty, float(p["entry"]),
                               stop=p.get("stop"), target=p.get("target"),
                               strategy=p.get("strategy") or "",
                               reason=p.get("reason") or "", mode=mode)
            elif side == "SELL":
                res = pf.sell(sym, qty, float(p["entry"]),
                              reason=p.get("reason") or "",
                              strategy=p.get("strategy") or "")
            elif side == "COVER":
                res = pf.cover(sym, qty, float(p["entry"]),
                               reason=p.get("reason") or "",
                               strategy=p.get("strategy") or "")
            else:
                res = {"ok": False,
                       "reason": f"unknown side {side!r} — not placed"}
        except Exception as exc:
            res = {"ok": False, "reason": str(exc)}
        if res.get("ok"):
            trades.append({"symbol": sym, "side": side, "qty": qty,
                           "price": p.get("entry"),
                           "strategy": p.get("strategy")})
        else:
            failures.append({"symbol": sym, "side": side,
                             "reason": res.get("reason")})
    return {"trades": trades, "placed": len(trades), "failures": failures}


def _call_critic(inputs, context):
    try:
        import diagnosis
    except ImportError:
        return _skip("critic",
                     "diagnosis.py not available — skipped with a note")
    run_id = inputs.get("run_id") or context.get("run_id")
    if not run_id:
        return _skip("critic", "no run_id — nothing to diagnose")
    ok, result = _try_call(diagnosis.diagnose_run, run_id,
                           db_path=inputs.get("db_path"))
    if not ok or not isinstance(result, dict):
        return _skip("critic", f"diagnose_run failed: {result}")
    out = _as_jsonable(result)
    pending = None
    strat = out.get("strategy") or out.get("subject")
    if strat and str(out.get("verdict", "")).upper() == "FAIL":
        pending = {"strategy": strat, "diagnosis": out}
    out["pending_innovation"] = pending
    return out


def _call_innovator(inputs, context):
    pending = inputs.get("pending_innovation") or {}
    strategy = pending.get("strategy")
    if not strategy:
        return _skip("innovator", "nothing pending — skipped")
    try:
        import innovator as _innov
    except ImportError:
        return _skip("innovator",
                     "innovator.py not available — skipped with a note")
    fn = getattr(_innov, "mutate", None)
    if fn is None:
        return _skip("innovator", "innovator.py has no mutate()")
    symbols = list(inputs.get("symbols") or [])
    result, error = None, None
    for attempt in (
            lambda: fn(strategy, pending.get("diagnosis") or {}, symbols,
                       days=270, max_rounds=3,
                       db_path=inputs.get("db_path")),
            lambda: fn(strategy, pending.get("diagnosis") or {}, symbols),
            lambda: fn(strategy, pending.get("diagnosis") or {}),
            lambda: fn(strategy)):
        try:
            result = attempt()
            break
        except TypeError as exc:
            error = str(exc)
            continue
        except Exception as exc:
            error = str(exc)
            break
    if result is None or not isinstance(result, dict):
        return _skip("innovator", f"mutate({strategy}) failed: {error}")
    return _as_jsonable(result)


def _call_memory_agent(inputs, context):
    try:
        import learning
        import memory
    except ImportError:
        return _skip("memory_agent",
                     "memory.py / learning.py not available — skipped "
                     "with a note")
    lessons, msgs = [], []
    try:
        mem = memory.Memory(inputs.get("db_path"))
    except Exception as exc:
        return _skip("memory_agent", f"memory unavailable: {exc}")
    for symbol in (inputs.get("symbols") or []):
        try:
            recalled = mem.recall(symbol, kind="lessons", symbol=symbol,
                                  top_k=3) or []
            for les in recalled:
                lessons.append({k: les.get(k) for k in
                                ("id", "symbol", "setup", "what_failed",
                                 "why", "change") if k in les})
            msgs.append(f"recalled {len(recalled)} lesson(s) for {symbol}")
        except Exception as exc:
            msgs.append(f"recall for {symbol} failed: {exc}")
    run_id = inputs.get("run_id") or context.get("run_id")
    if run_id:
        try:
            new_lessons = learning.review_run(run_id) or []
            for les in new_lessons:
                lessons.append(dict(les))
            msgs.append(f"review_run({run_id}) wrote {len(new_lessons)} "
                        "lesson(s)")
        except Exception as exc:
            msgs.append(f"review_run({run_id}) failed: {exc}")
    return {"lessons": lessons, "notes": msgs}


def _default_dispatch():
    """{agent name: callable} for every agent name in the IR.

    ``meta_agent`` / ``reflection_agent`` have no sibling module yet and
    map to skip markers (recorded, never invented). Everything else
    calls the real sibling module where it exists and records a skip
    where it does not — graph.py's lazy-import style.
    """
    dispatch = {f"{kind}_analyst": _call_analyst(kind)
                for kind in ANALYST_KINDS}
    dispatch.update({
        "researcher": _call_researcher,
        "debate": _call_debate,
        "trader": _call_trader,
        "risk_agent": _call_risk_agent,
        "portfolio_manager": _call_portfolio_manager,
        "executor": _call_executor,
        "critic": _call_critic,
        "innovator": _call_innovator,
        "memory_agent": _call_memory_agent,
        "meta_agent": lambda inputs, context: _skip(
            "meta_agent", "no meta_agent module yet — the meta agent is "
                          "the caller that assembles the team, not a "
                          "program step"),
        "reflection_agent": lambda inputs, context: _skip(
            "reflection_agent", "no reflection_agent module yet — skipped "
                                "with a note, nothing invented"),
    })
    return dispatch


# ---------------------------------------------------------------------------
# Analyst score extraction (for the weighted_vote step)
# ---------------------------------------------------------------------------

def _analyst_score(report):
    """(score, weight, note) for one analyst report, or None (no vote).

    A vote is counted ONLY when the report carries an explicit numeric
    signal: a ``"score"`` in [-1, 1]; a ``"stance"`` of bull / bear /
    neutral; or a ``"signal"`` / ``"action"`` of BUY / SELL / HOLD with a
    numeric ``"confidence"``. The weight is the report's ``"confidence"``
    when numeric and in (0, 1], else the team's specialist weight
    (supplied by the caller via ``team_weight``). A report with no such
    field yields NO vote — the current analysts.py reports carry no
    score/confidence, so they are excluded (listed, not guessed at)
    rather than invented as 0.0 with weight.
    """
    if not isinstance(report, dict) or report.get("skipped"):
        return None
    score = None
    conf = report.get("confidence")
    try:
        conf_f = float(conf) if conf is not None else None
    except (TypeError, ValueError):
        conf_f = None
    if isinstance(report.get("score"), (int, float)) \
            and -1.0 <= float(report["score"]) <= 1.0:
        score = float(report["score"])
    elif str(report.get("stance") or "").lower() in ("bull", "bear",
                                                     "neutral"):
        score = {"bull": 1.0, "bear": -1.0, "neutral": 0.0}[
            str(report["stance"]).lower()]
    elif str(report.get("signal") or report.get("action") or "").upper() \
            in ("BUY", "SELL", "HOLD") and conf_f is not None:
        sign = {"BUY": 1.0, "SELL": -1.0, "HOLD": 0.0}[
            str(report.get("signal") or report.get("action")).upper()]
        score = sign * conf_f
    if score is None:
        return None
    weight = conf_f if (conf_f is not None and 0.0 < conf_f <= 1.0) else None
    return score, weight


# ---------------------------------------------------------------------------
# Program generation
# ---------------------------------------------------------------------------

def generate_program(decision, market_state, team, db_path=None):
    """Build the per-decision program from the meta agent's team.

    ``decision``: ``{"symbol", "mode", "capital", "decision_id",
    "proposals": [{symbol, side, qty, entry, stop, target, strategy,
    reason, confidence, sizing, kind}], "strategies": [...],
    "day_pnl", "trades_today", "consecutive_losses", "run_id", "goal"}``
    — ``proposals`` come from the meta agent / trader's plan; when there
    are none, no require_evidence / cap_position steps are generated
    (there is nothing to gate or cap). ``market_state`` is recorded
    verbatim into the analyst / trader step inputs. ``team`` is the
    normalised team (see ``_normalize_team``): either a plain team dict
    or a ``meta.assemble_team`` output (workstream 2) — the latter's
    selected strategies are passed to the trader step as candidates,
    not as proposals.

    Steps, in order:

    1. the selected analysts (one agent step each);
    2. debate (only if debaters are on the team);
    3. trader (only if team.trading);
    4. weighted_vote (primitive, over the analyst scores — resolved at
       run time from the analyst outputs via ``votes_from`` + the team's
       specialist weights);
    5. require_evidence (primitive) per proposed strategy;
    6. risk_agent;
    7. veto_if (primitive) on the risk veto;
    8. portfolio_manager;
    9. cap_position (primitive) per proposal — generated per proposal
       and gated at run time by condition ``"pm_approved"``, because
       approval is only known after the PM runs;
    10. executor (only if trading) with condition ``"not_vetoed"`` —
        the run-time veto halt and the confirm gate in
        ``execute_program`` enforce the rest;
    11. critic;
    12. innovator, as a conditional step (``"condition":
        "pending_innovation"``) — runs only when a diagnosis is pending;
    13. memory_agent.

    Every step records its inputs explicitly in the program JSON.
    Returns the program list.
    """
    decision = dict(decision or {})
    market_state = dict(market_state or {})
    team_n = _normalize_team(team)
    symbol = str(decision.get("symbol")
                 or (decision.get("symbols") or [None])[0]
                 or (market_state.get("symbol") or "TCS.NS"))
    mode = str(decision.get("mode") or market_state.get("mode")
               or "intraday")
    capital = float(decision.get("capital") or 100000.0)
    proposals = list(decision.get("proposals") or [])
    strategies = list(decision.get("strategies") or [])
    for p in proposals:
        if p.get("strategy") and p["strategy"] not in strategies:
            strategies.append(p["strategy"])
    steps = []

    def add(op, name, inputs, output_key, condition=None):
        step = {"step": len(steps) + 1, "op": op, "name": name,
                "inputs": _as_jsonable(inputs), "output_key": output_key}
        if condition is not None:
            step["condition"] = condition
        steps.append(step)
        return step

    analyst_keys = []
    for kind in team_n["analysts"]:
        key = f"{kind}_analyst"
        analyst_keys.append(key)
        add("agent", key,
            {"symbol": symbol, "mode": mode, "market_state": market_state,
             "db_path": db_path},
            key)
    if team_n["debate"]:
        add("agent", "debate",
            {"symbol": symbol, "analysts": analyst_keys, "rounds": 2,
             "debaters": team_n["debaters"], "db_path": db_path},
            "debate")
    if team_n["trading"]:
        trader_inputs = {"mode": mode, "symbols": [symbol],
                         "reasoner": "rule",
                         "strategies": team_n.get("selected_strategies") or [],
                         "market_state": market_state, "db_path": db_path}
        if team_n["debate"]:
            trader_inputs["debate"] = {"$ref": "debate"}
        add("agent", "trader", trader_inputs, "trader")
    add("primitive", "weighted_vote",
        {"votes_from": analyst_keys, "weights": team_n["weights"],
         "specialists": team_n["analysts"]},
        "weighted_vote")
    for strat in strategies:
        add("primitive", "require_evidence",
            {"strategy": strat, "min_oos_expectancy_rs": 0.0,
             "min_oos_round_trips": 20, "db_path": db_path},
            f"evidence_{strat}")
    add("agent", "risk_agent",
        {"capital": capital,
         "day_pnl": float(decision.get("day_pnl") or 0.0),
         "trades_today": int(decision.get("trades_today") or 0),
         "consecutive_losses": int(decision.get("consecutive_losses") or 0),
         "mode": mode,
         "proposals": {"$ref": "trader.proposals"} if team_n["trading"]
                        else list(proposals),
         "db_path": db_path},
        "risk_agent")
    add("primitive", "veto_if",
        {"condition": {"$ref": "risk_agent.vetoed"},
         "reason": "run-level risk veto recorded by risk_agent"},
        "veto")
    pm_inputs = {"proposals": {"$ref": "trader.proposals"}
                 if team_n["trading"] else list(proposals),
                 "risk_approvals": {"$ref": "risk_agent.risk_approvals"},
                 "capital": capital, "db_path": db_path}
    if team_n["debate"]:
        pm_inputs["debate"] = {"$ref": "debate"}
    add("agent", "portfolio_manager", pm_inputs, "portfolio_manager")
    for p in proposals:
        strat = p.get("strategy") or ""
        key = ("cap_" + str(p.get("symbol") or symbol).replace(".", "_")
               + "_" + str(strat or "nostrategy"))
        add("primitive", "cap_position",
            {"capital": capital, "qty": p.get("qty"), "entry": p.get("entry"),
             "stop": p.get("stop"), "strategy": strat or None,
             "symbol": p.get("symbol") or symbol, "side": p.get("side"),
             "proposal": {"symbol": p.get("symbol") or symbol,
                          "side": p.get("side")},
             "db_path": db_path},
            key, condition="pm_approved")
    if team_n["trading"]:
        add("agent", "executor",
            {"approved_proposals":
                 {"$ref": "portfolio_manager.approved_proposals"},
             "mode": mode, "db_path": db_path},
            "executor", condition="not_vetoed")
    add("agent", "critic",
        {"symbol": symbol, "run_id": decision.get("run_id"),
         "db_path": db_path},
        "critic")
    add("agent", "innovator",
        {"pending_innovation": {"$ref": "critic.pending_innovation"},
         "symbols": [symbol], "db_path": db_path},
        "innovator", condition="pending_innovation")
    add("agent", "memory_agent",
        {"symbols": [symbol],
         "goal": decision.get("goal") or f"{mode} run on {symbol}",
         "run_id": decision.get("run_id"), "db_path": db_path},
        "memory_agent")
    return steps


# ---------------------------------------------------------------------------
# Program execution + storage
# ---------------------------------------------------------------------------

def _store_program(db_path, record):
    """Store via ``db.add_ir_program`` (workstream 1's exact signature).

    Returns (program_id, note). When workstream 1 has not landed yet
    (no ``add_ir_program`` on the db module) nothing is written and the
    note says so — this module never creates the ``ir_programs`` table
    in the real agent.db itself.
    """
    try:
        import db as _db
    except ImportError as exc:
        return None, f"storage unavailable: db.py not importable ({exc})"
    fn = getattr(_db, "add_ir_program", None)
    if fn is None:
        return None, ("storage unavailable: db.add_ir_program not present "
                      "yet (workstream 1 has not landed it) — program not "
                      "stored")
    try:
        conn = _db.init_db(db_path)
        try:
            program_id = fn(conn, record)
        finally:
            conn.close()
    except Exception as exc:
        return None, f"storage failed: {exc}"
    return program_id, f"stored as ir_programs id {program_id}"


def _run_primitive(name, inputs, context, db_path):
    """Run one primitive step with resolved inputs."""
    if name == "weighted_vote":
        votes_in = inputs.get("votes")
        if votes_in is None and inputs.get("votes_from"):
            weights = inputs.get("weights") or {}
            votes_in, excluded_notes = [], []
            for key in inputs["votes_from"]:
                rep = context.get(key)
                got = _analyst_score(rep)
                if got is None:
                    excluded_notes.append(
                        {"specialist": key,
                         "reason": "no score/confidence in report — "
                                   "no vote invented"})
                    continue
                score, conf_weight = got
                specialist = (rep.get("analyst") if isinstance(rep, dict)
                              else None) or key
                w = conf_weight if conf_weight is not None else float(
                    weights.get(specialist, weights.get(key, 1.0)))
                votes_in.append({"specialist": specialist, "score": score,
                                 "weight": w})
            out = weighted_vote(votes_in)
            if excluded_notes:
                out["no_vote_from"] = excluded_notes
            return out
        return weighted_vote(votes_in or [])
    if name == "veto_if":
        return veto_if(inputs.get("condition"), inputs.get("reason"))
    if name == "require_evidence":
        return require_evidence(
            inputs.get("strategy"),
            min_oos_expectancy_rs=float(
                inputs.get("min_oos_expectancy_rs", 0.0)),
            min_oos_round_trips=int(inputs.get("min_oos_round_trips", 10)),
            db_path=inputs.get("db_path", db_path))
    if name == "cap_position":
        return cap_position(
            inputs.get("capital"), inputs.get("qty"), inputs.get("entry"),
            inputs.get("stop"), strategy=inputs.get("strategy"),
            db_path=inputs.get("db_path", db_path))
    raise ValueError(f"unknown primitive {name!r}")


def execute_program(program, inputs, db_path=None, dispatch=None,
                    store=True):
    """Run a program's steps in order against a dispatch table.

    ``program`` is the list from ``generate_program``. ``inputs`` is the
    run's input dict (symbol, mode, capital, decision_id, market_state,
    team, ...); the running context starts as a copy of it, and each
    step's output is stored under its ``output_key``. ``dispatch`` maps
    agent names to callables taking ``(inputs, context)``; the default
    dispatch calls the real sibling modules where they exist and records
    a skip for missing ones (graph.py's lazy-import style). Primitives
    run directly in this module.

    Safety (see the module docstring): a veto halts further trade steps
    (status ``"halted_veto"``); the executor step NEVER runs unless
    ``inputs`` explicitly contains ``{"confirm": True}`` — without it
    execution stops before the executor and returns status
    ``"awaiting_confirmation"`` with the program + outputs so far.

    Returns ``{"status", "program_id", "program", "outputs",
    "stopped_before", "vetoed", "storage", "decision_id"}`` where
    ``status`` is ``"done"`` | ``"awaiting_confirmation"`` |
    ``"halted_veto"``. When ``store`` is True the program + inputs +
    outputs are stored via ``db.add_ir_program`` (see ``_store_program``).
    """
    program = list(program or [])
    inputs = dict(inputs or {})
    context = dict(inputs)
    outputs = {}
    dispatch = dict(dispatch) if dispatch is not None \
        else _default_dispatch()
    status = "done"
    stopped_before = None
    vetoed = False
    for step in program:
        if not isinstance(step, dict) or step.get("op") not in (
                "agent", "primitive") or not step.get("name") \
                or not step.get("output_key"):
            key = step.get("output_key") if isinstance(step, dict) \
                else None
            if key:
                outputs[key] = {"error": "malformed step — skipped",
                                "step": _as_jsonable(step)}
            continue
        name = step["name"]
        key = step["output_key"]
        run, why = _eval_condition(step.get("condition"), step, context)
        if not run:
            outputs[key] = {"skipped": True, "condition": step.get("condition"),
                            "reason": why}
            context[key] = outputs[key]
            continue
        if _context_vetoed(context) and name in _TRADE_STEPS:
            vetoed = True
            outputs[key] = {"skipped": True,
                            "reason": "halted: risk veto recorded — trade "
                                      "steps halted, executor will not run"}
            context[key] = outputs[key]
            continue
        if name == "executor":
            if _context_vetoed(context):
                vetoed = True
                outputs[key] = {"skipped": True,
                                "reason": "halted: risk veto recorded — "
                                          "executor will not run"}
                context[key] = outputs[key]
                status = "halted_veto"
                continue
            if context.get("confirm") is not True:
                status = "awaiting_confirmation"
                stopped_before = "executor"
                break
        resolved = _resolve_refs(step.get("inputs") or {}, context)
        try:
            if step["op"] == "primitive":
                if name not in PRIMITIVE_NAMES:
                    raise ValueError(f"unknown primitive {name!r}")
                out = _run_primitive(name, resolved, context, db_path)
            else:
                fn = dispatch.get(name)
                if fn is None:
                    out = _skip(name, f"no dispatch entry for agent "
                                      f"{name!r} — skipped, nothing invented")
                else:
                    try:
                        out = fn(resolved, context)
                    except TypeError:
                        out = fn(resolved)
        except Exception as exc:
            out = {"skipped": True, "error": str(exc),
                   "reason": f"{name} raised: {exc}"}
        out = _as_jsonable(out)
        outputs[key] = out
        context[key] = out
        if _context_vetoed(context):
            vetoed = True
    if status == "done" and vetoed:
        status = "halted_veto"
    decision_id = str(inputs.get("decision_id")
                      or f"ir-{uuid.uuid4().hex[:12]}")
    symbol = str(inputs.get("symbol") or "")
    mode = str(inputs.get("mode") or "")
    program_id, storage_note = (None, "storage skipped (replay / store=False)") \
        if not store else _store_program(db_path, {
            "created_ts": _now(), "decision_id": decision_id,
            "symbol": symbol, "mode": mode,
            "market_state_json": json.dumps(
                inputs.get("market_state") or {}, default=str),
            "program_json": json.dumps(program, default=str),
            "inputs_json": json.dumps(inputs, default=str),
            "outputs_json": json.dumps(outputs, default=str),
            "status": status})
    return {"status": status, "program_id": program_id,
            "program": program, "outputs": outputs,
            "stopped_before": stopped_before, "vetoed": vetoed,
            "storage": storage_note, "decision_id": decision_id}


def _replay_executor_guard(inputs, context):
    """Executor replacement used by replay: replay NEVER places a trade."""
    return {"skipped": True,
            "reason": "replay never runs the executor step"}


def replay_program(program_id, db_path=None, dispatch=None):
    """Re-execute a stored program and compare outputs step by step.

    Loads the program + inputs via ``db.get_ir_program`` (workstream 1's
    exact signature), re-runs it with the same dispatch (``confirm``
    forced to False and the executor dispatch entry guarded, so a replay
    can never place a trade), and returns::

        {"identical": bool, "diff": [...], "program_id": ...,
         "stored_status": str, "replay_status": str,
         "compared_steps": int}

    Each ``diff`` entry is ``{"output_key", "step", "stored", "replayed",
    "network_dependent": bool, "time_dependent": bool,
    "ranking_dependent": bool, "note": str}``. Steps that hit the network
    (researcher, news sentiment, analysts, trader, innovator — see
    ``NETWORK_DEPENDENT``) may legitimately vary run to run; a diff on
    one is flagged ``network_dependent=True`` rather than treated as IR
    nondeterminism. The same holds for the wall-clock session time in
    ``risk_agent`` (``time_dependent``) and near-tie ranking swaps in
    ``memory_agent`` recall (``ranking_dependent``). A verification
    replay should use a program whose steps are deterministic
    (rule-based analysts / debate / primitives) and prove identical
    outputs.
    """
    try:
        import db as _db
    except ImportError as exc:
        raise RuntimeError(f"replay unavailable: db.py not importable "
                           f"({exc})") from exc
    fn = getattr(_db, "get_ir_program", None)
    if fn is None:
        raise RuntimeError(
            "replay unavailable: db.get_ir_program not present yet "
            "(workstream 1 has not landed it)")
    conn = _db.init_db(db_path)
    try:
        row = fn(conn, program_id)
    finally:
        conn.close()
    if not row:
        raise ValueError(f"no stored program with id {program_id!r}")
    program = row.get("program_json") or []
    inputs = row.get("inputs_json") or {}
    stored_outputs = row.get("outputs_json") or {}
    if isinstance(program, str):
        program = json.loads(program)
    if isinstance(inputs, str):
        inputs = json.loads(inputs)
    if isinstance(stored_outputs, str):
        stored_outputs = json.loads(stored_outputs)
    inputs = dict(inputs)
    inputs["confirm"] = False  # replay NEVER confirms execution
    replay_dispatch = dict(dispatch) if dispatch is not None \
        else _default_dispatch()
    replay_dispatch["executor"] = _replay_executor_guard
    result = execute_program(program, inputs, db_path=db_path,
                             dispatch=replay_dispatch, store=False)
    replayed = result["outputs"]
    key_to_step = {}
    for step in program:
        if isinstance(step, dict) and step.get("output_key"):
            key_to_step[step["output_key"]] = step.get("name")
    diffs = []
    for key in sorted(set(stored_outputs) | set(replayed)):
        if stored_outputs.get(key) == replayed.get(key):
            continue
        name = key_to_step.get(key)
        net = name in NETWORK_DEPENDENT
        timed = name in TIME_DEPENDENT
        ranked = name in RANKING_DEPENDENT
        if net:
            note = ("network-dependent step — output may legitimately "
                    "vary run to run")
        elif timed:
            note = ("time-dependent step — output embeds the wall-clock "
                    "session time, which moves between runs")
        elif ranked:
            note = ("ranking-dependent step — hybrid recall can swap "
                    "near-tied rows between runs")
        else:
            note = "deterministic step — outputs differ"
        diffs.append({
            "output_key": key, "step": name,
            "stored": stored_outputs.get(key),
            "replayed": replayed.get(key),
            "network_dependent": net,
            "time_dependent": timed,
            "ranking_dependent": ranked,
            "note": note,
        })
    return {"identical": not diffs, "diff": diffs,
            "program_id": program_id,
            "stored_status": row.get("status"),
            "replay_status": result["status"],
            "compared_steps": len(set(stored_outputs) | set(replayed))}


if __name__ == "__main__":
    import sys
    print("ir.py — Orchestration IR. Primitives:")
    print(" weighted_vote([]) ->", weighted_vote([]))
    print(" veto_if(True, 'x') ->", veto_if(True, "x"))
    print(" cap_position(100000, 100, 3400, 3366) ->",
          cap_position(100000, 100, 3400, 3366))
    sys.exit(0)

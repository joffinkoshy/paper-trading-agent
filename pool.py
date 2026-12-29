"""Specialist pool registry — TradingTeam-style orchestration, workstream 1.

PAPER TRADING ONLY. No broker, no real money, no LLM, no API key.

This module seeds and reads the ``specialists`` table (db.py): one row
per specialist that can be picked for a decision — the four analysts
(analysts.py), the bull/bear debaters (debate.py), the base and
researched strategies (strategies.py registry + ``strategies`` table),
the innovator's variants (``strategy_variants`` table), the Critic
(diagnosis.py) and the Risk agent (risk.py).

Track records come from REAL recorded outcomes ONLY — never invented:

  * A strategy's recorded verdict is its ``strategies.backtest_json``
    ``verdict`` field (``PASS`` / ``FAIL``), with the walk-forward OOS
    expectancy / round trips when the report carries a ``walkforward``
    sub-report. The four researched strategies have NO walk-forward
    sub-report in their stored JSON — their verdict is from the plain
    backtest — and that is stated in their evidence, not papered over.
  * A base strategy with no ``strategies``-table row has no backtest
    record there. ``vwap_pullback`` is the one exception: it has five
    recorded ``kind='backtest'`` diagnoses (all verdict FAIL), which
    are counted as its recorded verdicts and cited as such. The other
    three base strategies have no recorded verdict anywhere in the DB.
  * A variant's recorded verdicts are its ``strategy_variants`` rows
    with a recorded walk-forward result, i.e. ``oos_round_trips > 0``
    AND ``oos_expectancy_rs IS NOT NULL``. One such row = one recorded
    verdict. A row is a PASS exactly when it meets the innovator's own
    keep rule (innovator.py: OOS expectancy after costs > 0 AND at
    least 10 OOS round trips — the rule that sets status 'active').
    ``invented_bb_squeeze_breakout`` has three variant rows and NONE
    with a recorded walk-forward result (all NULL expectancy, 0 round
    trips), so it is NOT seeded at all.
  * Analysts, debaters, the Critic and the Risk agent have NO
    per-decision outcome records yet, so they are seeded neutral
    (weight 1.0, decisions 0, correct 0, wrong 0) and the seed report
    says so. Their track records can only be filled in once the
    coordinator starts recording their outcomes.

Weight rule (stated, deterministic):
  * latest recorded verdict is a PASS with positive expectancy -> 1.0
  * latest recorded verdict is a FAIL -> 0.5
  * no recorded verdict at all -> 1.0, decisions 0 (neutral)
``decisions`` / ``correct`` / ``wrong`` count ALL recorded verdicts
for the specialist, not just the latest one.

All seeded specialists get status 'active': the weight carries the
evidence, and demotion/retirement is a later pool-management action
for the coordinator — seeding must not silently drop a failed
specialist from ``get_pool``.

Suited regimes (from the task brief + the strategy's own rules):
  * momentum (orb, vwap_pullback and its variants, MACD-crossover and
    Donchian-breakout trend-following, VWAP volume-spike invention)
    -> ["trending"]
  * mean-reversion (sma_rsi, researched RSI / Bollinger mean reversion)
    -> ["ranging"]
  * graham_value (regime-agnostic value mode) -> ["trending","ranging"]
  * analysts, debaters, Critic, Risk -> ["trending","ranging"]
Suited modes are the strategy's own mode (delivery / intraday /
value); analysts, debaters, Critic and Risk are mode-agnostic, so
they list all three modes.

``seed_pool`` is idempotent: re-running it updates each specialist in
place by name (the ``name`` column is UNIQUE) and never duplicates.

Usage:
    python pool.py --seed          # seed (or refresh) the pool
    python pool.py                 # list the active pool
    python pool.py --db /tmp/x.db  # use a different database file
"""

import argparse
import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import db as _db

try:
    import strategies as _strategies
except ImportError:  # pragma: no cover
    _strategies = None

_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(_HERE, "agent.db")
_TZ = ZoneInfo("Asia/Kolkata")

# The innovator's keep rule (innovator.py KEEP_MIN_OOS_ROUND_TRIPS):
# OOS expectancy after costs > 0 AND at least 10 OOS round trips.
KEEP_MIN_OOS_ROUND_TRIPS = 10

_ALL_MODES = ["intraday", "delivery", "value"]
_ALL_REGIMES = ["trending", "ranging"]

# Suited regimes for the strategies named in the brief. Trend-following
# researched strategies not named there (MACD crossover, Donchian
# breakout) are ["trending"] because their rules are trend-following
# (MACD line crossing its signal; close breaking the 20-day high).
_STRATEGY_REGIMES = {
    "sma_rsi": ["ranging"],
    "orb": ["trending"],
    "vwap_pullback": ["trending"],
    "graham_value": ["trending", "ranging"],
    "researched_macd_crossover": ["trending"],
    "researched_rsi_mean_reversion": ["ranging"],
    "researched_bollinger_mean_reversion": ["ranging"],
    "researched_donchian_breakout": ["trending"],
}

_ANALYSTS = [
    ("fundamentals", "Fundamentals analyst"),
    ("technical", "Technical analyst"),
    ("market_structure", "Market-structure analyst"),
    ("news_sentiment", "News-sentiment analyst"),
]

_DEBATERS = [
    ("bull", "Bull debater"),
    ("bear", "Bear debater"),
]


def _now():
    """Current time as Asia/Kolkata ISO text, matching db.py's convention."""
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _is_pass(oos_expectancy_rs, oos_round_trips):
    """A recorded walk-forward verdict is a PASS exactly when it meets
    the innovator's keep rule: OOS expectancy after costs > 0 AND at
    least 10 OOS round trips."""
    return (oos_expectancy_rs is not None and oos_expectancy_rs > 0
            and (oos_round_trips or 0) >= KEEP_MIN_OOS_ROUND_TRIPS)


def _neutral(name, kind, role, regimes, modes, evidence):
    """A specialist entry with no recorded track record (neutral by
    necessity — weight 1.0, zero decisions)."""
    return {"name": name, "kind": kind, "role": role,
            "suited_regimes": list(regimes), "suited_modes": list(modes),
            "weight": 1.0, "decisions": 0, "correct": 0, "wrong": 0,
            "status": "active", "last_outcome": None,
            "evidence": evidence}


def _rule_weight(decisions, correct):
    """Weight from a recorded track record (the rule reflection.py
    documents and uses): neutral 1.0 with no decisions; otherwise
    0.5 + 0.5 * (correct / decisions), clamped to [0.1, 1.5]."""
    if not decisions:
        return 1.0
    return max(0.1, min(1.5, 0.5 + 0.5 * (correct / decisions)))


def _verdict_entry(name, kind, role, regimes, modes, decisions, correct,
                   wrong, latest_pass, evidence):
    """A specialist entry whose track record comes from recorded
    verdicts. Weight follows the track-record rule (see
    ``_rule_weight``); ``last_outcome`` uses the reflection
    vocabulary ("right"/"wrong") so seeding and reflection agree."""
    return {"name": name, "kind": kind, "role": role,
            "suited_regimes": list(regimes), "suited_modes": list(modes),
            "weight": _rule_weight(decisions, correct),
            "decisions": decisions, "correct": correct, "wrong": wrong,
            "status": "active",
            "last_outcome": "right" if latest_pass else "wrong",
            "evidence": evidence}


def _strategy_table_row(conn, name):
    """The ``strategies``-table row for ``name`` (or None)."""
    r = conn.execute(
        "SELECT name, mode, status, backtest_json FROM strategies "
        "WHERE name = ?", (name,)).fetchone()
    return dict(r) if r is not None else None


def _backtest_verdicts(conn, name):
    """Recorded backtest/walk-forward verdicts for a strategy, from the
    ``strategies`` table (``backtest_json`` verdict) and, when that
    table has no row for the strategy, from the ``diagnoses`` table
    (``kind='backtest'`` rows for the strategy name).

    Returns (decisions, correct, wrong, latest_pass, evidence) where
    ``latest_pass`` is None when there is no recorded verdict at all.
    A plain-backtest verdict is used as recorded — the evidence string
    says whether a walk-forward sub-report was present.
    """
    row = _strategy_table_row(conn, name)
    if row is not None:
        bt = None
        try:
            bt = json.loads(row["backtest_json"]) if row["backtest_json"] else None
        except (ValueError, TypeError):
            bt = None
        if isinstance(bt, dict) and bt.get("verdict"):
            verdict = str(bt["verdict"]).upper()
            wf = bt.get("walkforward") if isinstance(bt.get("walkforward"), dict) else None
            if wf:
                agg = wf.get("aggregate_oos") or {}
                exp = agg.get("oos_expectancy_rs")
                rt = agg.get("oos_round_trips")
                wf_note = (f"walk-forward OOS expectancy Rs {exp} over "
                           f"{rt} round trips")
            else:
                agg = bt.get("aggregate") or {}
                exp = agg.get("expectancy_per_trade_rs")
                rt = agg.get("round_trips")
                wf_note = (f"no walk-forward sub-report in backtest_json "
                           f"(plain backtest verdict); aggregate expectancy "
                           f"Rs {exp} over {rt} round trips")
            reasons = bt.get("verdict_reasons") or []
            prov = ("; " + reasons[-1]) if reasons and "provisional" in str(reasons[-1]) else ""
            evidence = (f"strategies.backtest_json verdict {verdict}; "
                        f"{wf_note}; status '{row['status']}'{prov}")
            passed = verdict == "PASS"
            return (1, 1 if passed else 0, 0 if passed else 1, passed, evidence)
        evidence = (f"strategies row exists (status '{row['status']}') but "
                    f"backtest_json carries no verdict — no recorded "
                    f"verdict")
        return (0, 0, 0, None, evidence)

    # No strategies-table row: fall back to recorded diagnoses.
    rows = conn.execute(
        "SELECT id, verdict FROM diagnoses WHERE kind = 'backtest' "
        "AND subject = ? ORDER BY id", (name,)).fetchall()
    if not rows:
        return (0, 0, 0, None,
                "no strategies-table row and no recorded backtest / "
                "walk-forward verdict anywhere in the DB — neutral by "
                "necessity")
    verdicts = [(r["id"], str(r["verdict"]).upper()) for r in rows]
    correct = sum(1 for _, v in verdicts if v == "PASS")
    wrong = len(verdicts) - correct
    latest_pass = verdicts[-1][1] == "PASS"
    ids = ", ".join(str(i) for i, _ in verdicts)
    evidence = (f"no strategies-table row; {len(verdicts)} recorded "
                f"backtest diagnoses (ids {ids}), all verdict "
                f"{verdicts[0][1]}" if len(set(v for _, v in verdicts)) == 1
                else f"no strategies-table row; {len(verdicts)} recorded "
                     f"backtest diagnoses (ids {ids}): "
                     + ", ".join(f"{i}:{v}" for i, v in verdicts))
    return (len(verdicts), correct, wrong, latest_pass, evidence)


def _variant_records(conn):
    """Recorded walk-forward results per variant name.

    Returns {variant_name: [row, ...]} for rows with a recorded
    walk-forward result (``oos_round_trips > 0`` AND
    ``oos_expectancy_rs IS NOT NULL``), oldest first. Variant names
    with no such row are absent — they have no recorded result and
    are not seeded.
    """
    out = {}
    for r in conn.execute(
            "SELECT * FROM strategy_variants "
            "WHERE oos_round_trips > 0 AND oos_expectancy_rs IS NOT NULL "
            "ORDER BY variant_name, id"):
        out.setdefault(r["variant_name"], []).append(dict(r))
    return out


def _variant_parent_mode(conn, parent_strategy, variant_name):
    """The mode of a variant: its parent strategy's mode, or — for
    parent 'invented' — the mode from innovator.py's INVENTIONS
    (invented_vwap_vol_spike is intraday, invented_macd_hist_rsi_adx
    is delivery). Falls back to the parent's registry mode, else None.
    """
    if parent_strategy == "invented":
        if variant_name == "invented_vwap_vol_spike":
            return "intraday"
        if variant_name == "invented_macd_hist_rsi_adx":
            return "delivery"
        if variant_name == "invented_bb_squeeze_breakout":
            return "delivery"
        return None
    if _strategies is not None:
        parent = _strategies.get_strategy(parent_strategy)
        if parent is not None:
            return parent.mode
    row = _strategy_table_row(conn, parent_strategy)
    if row is not None:
        return row.get("mode")
    return None


def _build_entries(conn):
    """The full specialist list to seed, with the evidence behind each
    track record. Returns (entries, excluded) where ``excluded`` is a
    list of (name, reason) for candidates deliberately NOT seeded.
    """
    entries = []
    excluded = []

    # --- analysts: no per-decision outcome records yet -------------------
    for name, role in _ANALYSTS:
        entries.append(_neutral(
            name, "analyst", role, _ALL_REGIMES, _ALL_MODES,
            "no per-decision outcome records exist yet for this analyst "
            "— neutral by necessity (weight 1.0, decisions 0)"))

    # --- debaters: no per-decision outcome records yet --------------------
    for name, role in _DEBATERS:
        entries.append(_neutral(
            name, "debater", role, _ALL_REGIMES, _ALL_MODES,
            "no per-decision outcome records exist yet for this debater "
            "— neutral by necessity (weight 1.0, decisions 0)"))

    # --- base strategies from the strategies.py registry ------------------
    registry = {}
    if _strategies is not None:
        registry = dict(_strategies.STRATEGIES)
    for name, strat in sorted(registry.items()):
        decisions, correct, wrong, latest_pass, evidence = \
            _backtest_verdicts(conn, name)
        regimes = _STRATEGY_REGIMES.get(name, _ALL_REGIMES)
        modes = [strat.mode] if strat.mode else _ALL_MODES
        role = (f"Strategy: {strat.description}" if strat.description
                else f"Strategy ({strat.mode} mode)")
        if latest_pass is None:
            entries.append(_neutral(name, "strategy", role, regimes,
                                    modes, evidence))
        else:
            entries.append(_verdict_entry(
                name, "strategy", role, regimes, modes,
                decisions, correct, wrong, latest_pass, evidence))

    # --- researched strategies (strategies table only) --------------------
    for r in conn.execute(
            "SELECT name, mode, status FROM strategies ORDER BY name"):
        name = r["name"]
        if name in registry:
            continue
        decisions, correct, wrong, latest_pass, evidence = \
            _backtest_verdicts(conn, name)
        regimes = _STRATEGY_REGIMES.get(name, _ALL_REGIMES)
        modes = [r["mode"]] if r["mode"] else _ALL_MODES
        role = f"Researched strategy (web research, {r['mode']} mode)"
        if latest_pass is None:
            entries.append(_neutral(name, "strategy", role, regimes,
                                    modes, evidence))
        else:
            entries.append(_verdict_entry(
                name, "strategy", role, regimes, modes,
                decisions, correct, wrong, latest_pass, evidence))

    # --- innovator variants ----------------------------------------------
    variants = _variant_records(conn)
    for variant_name in sorted(variants):
        rows = variants[variant_name]
        parent = rows[0].get("parent_strategy") or "invented"
        mode = _variant_parent_mode(conn, parent, variant_name)
        regimes = ["trending"]  # all recorded variants are momentum /
        # VWAP-pullback-lineage (incl. the two inventions, both
        # trend-gated); none is a mean-reversion variant.
        modes = [mode] if mode else _ALL_MODES
        verdicts = []
        for row in rows:
            exp, rt = row.get("oos_expectancy_rs"), row.get("oos_round_trips")
            verdicts.append((row["id"], exp, rt, _is_pass(exp, rt)))
        correct = sum(1 for _, _, _, p in verdicts if p)
        wrong = len(verdicts) - correct
        latest_pass = verdicts[-1][3]
        bits = []
        for vid, exp, rt, p in verdicts:
            bits.append(f"row {vid}: Rs {exp} / {rt} RT -> "
                        f"{'PASS' if p else 'FAIL'}")
        evidence = (f"strategy_variants: {len(verdicts)} recorded "
                    f"walk-forward row(s) — " + "; ".join(bits)
                    + f"; parent '{parent}'")
        role = (f"Innovator variant of {parent}"
                + (f" ({mode} mode)" if mode else ""))
        entries.append(_verdict_entry(
            variant_name, "strategy", role, regimes, modes,
            len(verdicts), correct, wrong, latest_pass, evidence))

    # --- variants with NO recorded walk-forward result: excluded ----------
    for r in conn.execute(
            "SELECT variant_name FROM strategy_variants GROUP BY variant_name "
            "HAVING SUM(CASE WHEN oos_round_trips > 0 "
            "AND oos_expectancy_rs IS NOT NULL THEN 1 ELSE 0 END) = 0 "
            "ORDER BY variant_name"):
        excluded.append((r["variant_name"],
                         "no recorded walk-forward result in any "
                         "strategy_variants row (all rows NULL expectancy / "
                         "0 round trips) — not seeded"))

    # --- Critic and Risk agent: no per-decision outcome records yet -------
    entries.append(_neutral(
        "critic", "critic",
        "Critic — diagnoses why a strategy/run failed (diagnosis.py)",
        _ALL_REGIMES, _ALL_MODES,
        "no per-decision outcome records exist yet for the Critic — "
        "neutral by necessity (weight 1.0, decisions 0)"))
    entries.append(_neutral(
        "risk", "risk",
        "Risk agent — position sizing, stops, limits, Indian costs "
        "(risk.py)",
        _ALL_REGIMES, _ALL_MODES,
        "no per-decision outcome records exist yet for the Risk agent — "
        "neutral by necessity (weight 1.0, decisions 0)"))

    return entries, excluded


def seed_pool(db_path=None):
    """Populate (or refresh) the specialists table from the existing
    agents and strategies, with track records from real recorded
    outcomes only (see the module docstring for the evidence rules).

    Idempotent: re-running updates each specialist in place by name
    and never duplicates. Returns a report dict:
    {"inserted", "updated", "specialists": [seeded entries with
    evidence], "excluded": [(name, reason)], "db_path"}.
    Also prints a human-readable summary.
    """
    db_path = db_path or DEFAULT_DB_PATH
    conn = _db.init_db(db_path)
    try:
        entries, excluded = _build_entries(conn)
        inserted, updated = 0, 0
        for entry in entries:
            evidence = entry.pop("evidence")
            existing = _db.get_specialist(conn, entry["name"])
            # Work on a copy for the DB write, but restore "evidence"
            # on the ORIGINAL dict in `entries` afterwards (the copy
            # would otherwise drop it from the report).
            write = dict(entry)
            if existing is None:
                row = dict(write)
                row["created_ts"] = _now()
                row["updated_ts"] = _now()
                _db.add_specialist(conn, row)
                inserted += 1
            else:
                # Preserve decisions reflection.py added: the seed
                # recomputes counts from recorded verdicts only, while
                # reflection scores decisions (e.g. a kept variant
                # later re-tested) that the seed cannot see. When the
                # stored count is higher, keep the stored counts and
                # recompute the weight from them via the rule; likewise
                # never re-activate a specialist reflection demoted.
                stored_dec = int(existing.get("decisions") or 0)
                if stored_dec > int(write["decisions"]):
                    write["decisions"] = stored_dec
                    write["correct"] = int(existing.get("correct") or 0)
                    write["wrong"] = int(existing.get("wrong") or 0)
                    write["weight"] = _rule_weight(
                        write["decisions"], write["correct"])
                    write["last_outcome"] = existing.get("last_outcome")
                if existing.get("status") in ("demoted", "retired"):
                    write["status"] = existing["status"]
                if existing.get("status") == "disabled":
                    # A specialist explicitly disabled on recorded
                    # evidence (e.g. statlearn_logreg / statlearn_gb,
                    # both recorded FAILs) must never be re-activated
                    # by a re-seed: the seed re-derives status
                    # "active" from _verdict_entry and regimes
                    # ["trending"] for every variant, which would undo
                    # the disable. Keep the stored status and the
                    # stored regime fit.
                    write["status"] = "disabled"
                    write["suited_regimes"] = existing.get("suited_regimes")
                _db.update_specialist(conn, existing["id"], {
                    "weight": write["weight"],
                    "decisions": write["decisions"],
                    "correct": write["correct"],
                    "wrong": write["wrong"],
                    "status": write["status"],
                    "last_outcome": write["last_outcome"],
                    "updated_ts": _now(),
                    "suited_regimes": write["suited_regimes"],
                    "suited_modes": write["suited_modes"],
                })
                updated += 1
                entry.update(write)
            entry["evidence"] = evidence
        report = {"db_path": db_path, "inserted": inserted,
                  "updated": updated, "specialists": entries,
                  "excluded": excluded}
    finally:
        conn.close()

    print(f"\n=== pool.seed_pool: {db_path} ===")
    print(f"inserted {inserted} new specialist(s), updated {updated} "
          f"existing specialist(s), {len(entries)} total in the pool")
    for e in entries:
        print(f"  {e['name']} [{e['kind']}] regimes={e['suited_regimes']} "
              f"modes={e['suited_modes']} weight={e['weight']} "
              f"decisions={e['decisions']} correct={e['correct']} "
              f"wrong={e['wrong']} last={e['last_outcome']}")
        print(f"      evidence: {e['evidence']}")
    for name, reason in excluded:
        print(f"  EXCLUDED {name}: {reason}")
    neutral = [e["name"] for e in entries if e["decisions"] == 0]
    print(f"neutral by necessity (no recorded outcomes): "
          f"{', '.join(neutral)}")
    return report


def get_pool(db_path=None):
    """All active specialists as dicts, ordered by name.

    ``suited_regimes`` / ``suited_modes`` come back as lists (parsed
    from the stored JSON). This is the read the coordinator uses to
    pick specialists for a decision.
    """
    conn = _db.init_db(db_path or DEFAULT_DB_PATH)
    try:
        return _db.list_specialists(conn, status="active")
    finally:
        conn.close()


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Specialist pool registry (TradingTeam-style).")
    ap.add_argument("--seed", action="store_true",
                    help="seed (or refresh) the specialists table")
    ap.add_argument("--db", default=None, help="Path to agent.db")
    args = ap.parse_args(argv)
    if args.seed:
        seed_pool(db_path=args.db)
        return 0
    pool = get_pool(db_path=args.db)
    print(f"active specialists ({len(pool)}):")
    for s in pool:
        print(f"  {s['name']} [{s['kind']}] regimes={s['suited_regimes']} "
              f"modes={s['suited_modes']} weight={s['weight']} "
              f"decisions={s['decisions']} correct={s['correct']} "
              f"wrong={s['wrong']} last={s['last_outcome']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

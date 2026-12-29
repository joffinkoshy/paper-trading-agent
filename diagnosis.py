"""Critic / Diagnosis agent — explains WHY a strategy failed here when its
source claims it works elsewhere.

Paper trading only. No broker, no real money, no credentials, no paid APIs.

What this module does
---------------------
Given a backtest.py report dict (plain backtest or walk-forward) or a
planner run id, it produces a structured diagnosis:

  * cost attribution — how much of the loss is Indian trading costs vs
    the signal itself losing money gross (recomputed from the report's
    recorded round-trip P&L and total costs, never guessed);
  * regime — per-symbol ADX(14) trend/range assessment over the tested
    window from real fetched bars, against the regime the strategy's own
    rules require;
  * source comparison — what the strategy's source claims (taken from
    the strategies table / registry rules, never invented) vs what was
    actually tested, with matches and mismatches;
  * per-trade — winners/losers, average win/loss, largest loss, and
    whether losses show any pattern in the recorded data;
  * statistical verdict — meaningful / inconclusive (too few trades) /
    no edge, against the project's 50-round-trip standard;
  * recommendations — concrete next steps.

Every figure comes from the report rows, the trades table, real fetched
bars, or ``risk.indian_costs()``. When something cannot be computed the
output says so (None + a reason) instead of guessing.

Side effects (best-effort, never raise): every ``diagnose_*`` call writes
one journal ``review`` entry with the one-paragraph summary and writes
each recommendation as a lesson via ``memory.remember_lesson`` (duplicates
are merged there). Storing the diagnosis itself in the ``diagnoses``
table is explicit — see :func:`store_diagnosis`.

Public API (imported by the graph coordinator workstream — do not rename):
    diagnose_backtest(report, strategy_name=None, bars_by_symbol=None,
                      db_path=None) -> dict
    diagnose_run(run_id, db_path=None) -> dict
    store_diagnosis(diagnosis, db_path=None) -> int
    get_diagnoses(subject=None, db_path=None) -> list[dict]

Stdlib + requests only (via market.py); no new dependencies.
"""

import json
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import db
import indicators
import journal
import memory
import risk

try:
    import market as _market
except ImportError:  # pragma: no cover - market.py missing
    _market = None

try:
    import strategies as _strategies
except ImportError:  # pragma: no cover - strategies.py missing
    _strategies = None

_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(_HERE, "agent.db")
_TZ = ZoneInfo("Asia/Kolkata")

MIN_ROUND_TRIPS = 50  # the project's standard (backtest.py verdict rules)
START_CASH_FALLBACK = 100_000.0  # backtest.START_CASH; read live when possible


def _now():
    """Current time as Asia/Kolkata ISO text, matching db.py's convention."""
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _start_cash():
    """Starting capital per symbol replay (backtest.START_CASH)."""
    try:
        import backtest as _bt
        return float(_bt.START_CASH)
    except Exception:
        return START_CASH_FALLBACK


def _f(value):
    """float(value) or None — never raises on missing/malformed numbers."""
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _r(value, nd=2):
    """Round a float for output, passing None through."""
    return None if value is None else round(value, nd)


# ---------------------------------------------------------------------------
# Strategy provenance — from the DB / registry, never invented
# ---------------------------------------------------------------------------

def _source_info(strategy_name, db_path=None):
    """Provenance for a strategy: source text, URL, rules list.

    Reads the ``strategies`` table row first (research.py provenance:
    source_desc + rules_json), falling back to the live registry
    (``strategies.STRATEGIES``). Returns {"source", "source_url",
    "rules", "source_desc", "from_db"}. Rules/source are verbatim from
    whichever store had them; an unknown strategy yields empty values
    and the callers say so instead of inventing a source.
    """
    info = {"source": "", "source_url": "", "rules": [],
            "source_desc": "", "from_db": False}
    if not strategy_name:
        return info
    try:
        conn = db.init_db(db_path or DEFAULT_DB_PATH)
        try:
            row = conn.execute(
                "SELECT source_url, source_desc, rules_json FROM strategies"
                " WHERE name = ?", (strategy_name,)).fetchone()
        finally:
            conn.close()
        if row is not None:
            info["from_db"] = True
            info["source_url"] = row["source_url"] or ""
            info["source_desc"] = row["source_desc"] or ""
            info["source"] = info["source_desc"]
            try:
                rules = json.loads(row["rules_json"] or "[]")
                if isinstance(rules, list):
                    info["rules"] = [str(r) for r in rules]
            except (ValueError, TypeError):
                info["rules"] = []
            return info
    except Exception:
        pass  # DB unreadable — fall through to the registry
    if _strategies is not None:
        strat = _strategies.get_strategy(strategy_name)
        if strat is not None:
            info["source"] = strat.source or ""
            info["source_url"] = strat.source_url or ""
            info["rules"] = list(strat.rules or [])
            info["source_desc"] = strat.description or ""
    return info


def _required_regime(strategy_name, rules):
    """The regime the strategy's own rules require.

    Returns (label, category) where category is "trending" | "ranging" |
    "none" (not regime-dependent) | "unknown" (rules do not state one).
    The label is quoted from / paraphrases the strategy's own rules.
    """
    text = " ".join(rules or []).lower()
    name = (strategy_name or "").lower()
    if name == "orb" or "opening range" in text or "opening-range" in text:
        return ("trending — a directional opening-range breakout "
                "(the rules stand aside when ADX(14) < 20)", "trending")
    if name == "vwap_pullback" or "vwap" in text:
        return ("trending (uptrend) — price above VWAP with EMA20 above "
                "EMA50", "trending")
    if name == "sma_rsi" or "sma20" in text or "sma 20" in text:
        return ("trending — SMA20 above SMA50", "trending")
    if name == "graham_value" or "graham" in text or "margin of safety" in text:
        return ("not regime-dependent — fundamentals and margin of safety, "
                "not price regime", "none")
    if "mean revert" in text or "mean-revert" in text or "bollinger" in text:
        return ("ranging (mean-reverting) — price reverting to its mean",
                "ranging")
    if "breakout" in text or "trend" in text or "momentum" in text:
        return ("trending — the rules need a directional move", "trending")
    return ("unknown — the strategy rules do not state a required regime",
            "unknown")


# ---------------------------------------------------------------------------
# Regime — real bars, real ADX, never invented
# ---------------------------------------------------------------------------

def _fetch_daily_bars(symbol):
    """Daily bars via market.get_daily (free Yahoo API, as backtest.py
    uses). Raises RuntimeError on failure — callers record it."""
    if _market is None:
        raise RuntimeError("market.py unavailable — cannot fetch bars")
    return _market.get_daily(symbol, "1y")


def _assess_regime(symbols, bars_by_symbol, mode=None):
    """Per-symbol regime over the tested window.

    Returns (per_symbol_dict, fetch_notes). Each entry: {"adx14",
    "regime", "trend", "note"}. ADX comes from
    ``indicators.latest_indicators`` (>25 trend, <20 range, else
    unknown — the Gujral thresholds in indicators.py). Bars are fetched
    via market.get_daily when not supplied; a failed fetch records the
    regime as unknown with the reason. Daily bars are a multi-day regime
    proxy for intraday strategies — the note says so.
    """
    per_symbol = {}
    notes = []
    if mode == "intraday":
        notes.append("regime is assessed on daily bars (a multi-day proxy); "
                     "the intraday session regime may differ")
    for symbol in symbols:
        entry = {"adx14": None, "regime": "unknown", "trend": "unknown",
                 "note": ""}
        bars = None
        if bars_by_symbol and symbol in bars_by_symbol:
            bars = bars_by_symbol[symbol]
            entry["note"] = "bars supplied by caller"
        else:
            try:
                bars = _fetch_daily_bars(symbol)
                entry["note"] = "daily bars fetched via market.get_daily"
            except Exception as exc:
                entry["note"] = (f"bars could not be fetched: {exc} — "
                                 "regime unknown, not guessed")
                per_symbol[symbol] = entry
                continue
        try:
            clean = [b for b in (bars or [])
                     if b.get("close") is not None
                     and b.get("high") is not None
                     and b.get("low") is not None
                     and b.get("open") is not None]
            if len(clean) < 30:
                entry["note"] = (f"only {len(clean)} usable bars — too few "
                                 "for ADX(14); regime unknown")
                per_symbol[symbol] = entry
                continue
            ind = indicators.latest_indicators(clean)
            adx14 = _f(ind.get("adx14"))
            entry["adx14"] = _r(adx14, 1) if adx14 is not None else None
            entry["regime"] = {"trend": "trending", "range": "ranging"}.get(
                ind.get("regime"), "unknown")
            entry["trend"] = ind.get("trend") or "unknown"
            if entry["adx14"] is None:
                entry["note"] += "; ADX(14) could not be computed"
        except Exception as exc:
            entry["note"] = (f"indicator computation failed: {exc} — "
                             "regime unknown, not guessed")
        per_symbol[symbol] = entry
    return per_symbol, notes


def _build_regime(symbols, bars_by_symbol, mode, strategy_name, rules):
    """Full regime section: per-symbol entries + required regime + match."""
    per_symbol, notes = _assess_regime(symbols, bars_by_symbol, mode)
    label, category = _required_regime(strategy_name, rules)
    known = {s: e for s, e in per_symbol.items()
             if e["regime"] in ("trending", "ranging")}
    if category == "none":
        match, note = None, ("regime_match is n/a: the strategy is not "
                             "regime-dependent (fundamentals, not price "
                             "regime)")
    elif category == "unknown":
        match, note = None, ("regime_match is n/a: the strategy rules do "
                             "not state a required regime")
    elif not known:
        match, note = None, ("regime_match is n/a: no symbol has a known "
                             "regime (bars or ADX unavailable)")
    else:
        matched = [s for s, e in known.items() if e["regime"] == category]
        if len(matched) == len(known):
            match = True
            note = (f"required regime ({category}) was present on every "
                    f"symbol with a known regime ({len(matched)}/{len(known)})")
        elif not matched:
            match = False
            note = (f"required regime ({category}) was absent: "
                    + "; ".join(f"{s} was {e['regime']} (ADX {e['adx14']})"
                                for s, e in known.items()))
        else:
            match = False
            note = (f"required regime ({category}) was present only on "
                    f"{len(matched)}/{len(known)} symbols with a known "
                    "regime: " + "; ".join(
                        f"{s} {e['regime']}" for s, e in known.items()))
    out = dict(per_symbol)
    out["required_regime"] = label
    out["regime_match"] = match
    out["regime_match_note"] = note
    if notes:
        out["note"] = " ".join(notes)
    return out


# ---------------------------------------------------------------------------
# Cost attribution
# ---------------------------------------------------------------------------

_COST_KEYS = ("brokerage", "stt", "exchange", "gst", "sebi", "stamp",
              "slippage", "dp_charge")


def _empty_breakdown(note):
    """A cost-breakdown dict whose components are all None + a reason."""
    out = {k: None for k in _COST_KEYS}
    out["note"] = note
    return out


def _cost_attribution(net_return_pct, gross_pnl_rs, total_costs_rs,
                      n_symbols, method, basis_note):
    """Shared cost-attribution assembly from a net return, a gross P&L
    (before costs, Rs) and a recorded total cost (Rs)."""
    start_cash = _start_cash()
    capital = start_cash * max(1, n_symbols or 1)
    gross_pct = (_r(gross_pnl_rs / capital * 100)
                 if gross_pnl_rs is not None else None)
    net = _f(net_return_pct)
    cost_share, cost_share_reason = None, None
    if net is None:
        cost_share_reason = ("net return is not recorded, so the share of "
                             "the loss explained by costs cannot be computed")
    elif net >= 0:
        cost_share_reason = ("no net loss to attribute — the strategy made "
                             "money net of costs, so costs explain 0% of a "
                             "loss that did not happen")
    elif total_costs_rs is None or total_costs_rs <= 0:
        cost_share_reason = ("no costs were recorded, so no share of the "
                             "loss can be attributed to costs")
    else:
        total_loss_rs = -net / 100.0 * capital
        if total_loss_rs > 0:
            cost_share = _r(total_costs_rs / total_loss_rs * 100, 1)
    if gross_pct is not None and net is not None:
        signal_pct = gross_pct  # gross return IS the signal's own return
        conclusion = (
            f"costs explain ~{cost_share}% of the loss; the signal itself "
            f"lost {abs(signal_pct):.2f}% gross"
            if cost_share is not None else
            f"the signal itself returned {gross_pct:+.2f}% gross "
            f"(net {net:+.2f}% after Rs {total_costs_rs:,.2f} of costs); "
            f"{cost_share_reason}")
    else:
        conclusion = ("cost attribution could not be completed: "
                      + (cost_share_reason or "insufficient data"))
    return {
        "gross_return_pct": gross_pct,
        "net_return_pct": _r(net),
        "total_costs_rs": _r(total_costs_rs),
        "cost_share_of_loss_pct": cost_share,
        "cost_share_reason": cost_share_reason,
        "cost_breakdown": _empty_breakdown(
            "per-leg turnover is not recorded in the backtest report, so "
            "the component split cannot be recomputed from "
            "risk.indian_costs(); total_costs_rs is the total actually "
            "charged by risk.indian_costs during the replay"),
        "method": method,
        "basis": basis_note,
        "conclusion": conclusion,
    }


def _cost_attribution_from_report(report, is_walkforward):
    """Cost attribution for a backtest / walk-forward report.

    Plain backtest: gross P&L = sum of per-symbol round-trip P&L
    (after costs) + recorded total costs, over Rs 1,00,000 starting
    capital per symbol. Walk-forward: fold-level cost totals are not
    recorded in the report, so the final hold-out segment (which does
    record total_costs_rs and round_trip_pnls per symbol) is the cost
    sample, and the section says so.
    """
    if is_walkforward:
        holdout = report.get("holdout") or {}
        per_symbol = [m for m in (holdout.get("per_symbol") or [])
                      if isinstance(m, dict)]
        if not per_symbol:
            return _cost_attribution(
                None, None, None, len(report.get("symbols") or []),
                "no cost data: the walk-forward report records no "
                "fold-level cost totals and the hold-out has no per-symbol "
                "rows",
                "walk-forward report — no hold-out cost data available")
        total_costs = sum(_f(m.get("total_costs_rs")) or 0.0
                          for m in per_symbol)
        gross_pnl = sum(sum(m.get("round_trip_pnls") or [])
                        for m in per_symbol) + total_costs
        return _cost_attribution(
            holdout.get("return_pct"), gross_pnl, total_costs,
            len(per_symbol),
            "gross recomputed from the hold-out segment's round-trip P&L "
            "(after costs) plus its recorded total costs",
            "hold-out segment only — fold-level cost totals are not "
            "recorded in the walk-forward report, so the hold-out is the "
            "only segment whose costs can be attributed")
    per_symbol = report.get("per_symbol") or []
    rows = [m for m in per_symbol if isinstance(m, dict)
            and not m.get("screen")]
    if not rows:
        return _cost_attribution(
            None, None, None, len(report.get("symbols") or []),
            "no cost data: the report has no per-symbol return rows "
            "(screen-only report?)",
            "plain backtest — no return rows to attribute")
    total_costs = sum(_f(m.get("total_costs_rs")) or 0.0 for m in rows)
    gross_pnl = sum(sum(m.get("round_trip_pnls") or []) for m in rows) \
        + total_costs
    agg = report.get("aggregate") or {}
    return _cost_attribution(
        agg.get("strategy_return_pct"), gross_pnl, total_costs, len(rows),
        "gross recomputed from per-trade round-trip P&L (after costs) "
        "plus recorded total costs, over Rs 1,00,000 starting capital "
        "per symbol (backtest START_CASH)",
        "plain backtest — all per-symbol rows")


# ---------------------------------------------------------------------------
# Per-trade section
# ---------------------------------------------------------------------------

def _per_trade(pnls, round_trips, pnl_source):
    """Per-trade section from a list of (symbol, pnl_after_costs_rs).

    ``pnls`` are the only per-trade numbers the report records; entry /
    exit reasons and dates are not in the report, so the loss pattern
    can only be assessed from the P&L values themselves.
    """
    wins = [p for _, p in pnls if p > 0]
    losses = [p for _, p in pnls if p < 0]
    trades = [{"symbol": s, "pnl_after_costs_rs": _r(p)}
              for s, p in pnls]
    largest = None
    if losses:
        sym, pnl = min(pnls, key=lambda t: t[1])
        largest = {"symbol": sym, "pnl_rs": _r(pnl),
                   "reason": "not recorded in the report — the backtest "
                             "report carries round-trip P&L only, without "
                             "entry/exit reasons"}
    if not pnls:
        pattern = ("no clear pattern in the recorded trades — no per-trade "
                   "rows are recorded in the report")
    else:
        pattern = ("no clear pattern in the recorded trades — the "
                   "report records round-trip P&L only, without dates "
                   "or exit reasons, so clustering (e.g. on gap-down "
                   "opens) cannot be checked")
    return {
        "round_trips": round_trips,
        "winners": len(wins),
        "losers": len(losses),
        "avg_win_rs": _r(sum(wins) / len(wins)) if wins else None,
        "avg_loss_rs": _r(sum(losses) / len(losses)) if losses else None,
        "largest_loss": largest,
        "loss_pattern": pattern,
        "trades": trades,
        "pnl_source": pnl_source,
        "note": ("per-trade rows in the backtest report carry P&L only — "
                 "no dates, entry reasons or exit reasons — so no "
                 "clustering claim is made"),
    }


def _statistical_verdict(round_trips, expectancy_rs):
    """Meaningful / inconclusive / no edge, against the 50-trip standard."""
    rt = round_trips or 0
    if rt < MIN_ROUND_TRIPS:
        verdict = "inconclusive — too few trades"
        note = (f"only {rt} round trips — below the {MIN_ROUND_TRIPS}-"
                "occurrence standard, so the expectancy estimate is not "
                "reliable")
    elif expectancy_rs is None:
        verdict = "inconclusive — too few trades"
        note = ("no expectancy could be computed from the recorded trades, "
                "so no edge can be claimed")
    elif expectancy_rs <= 0:
        verdict = "no edge"
        note = (f"expectancy after costs is Rs {expectancy_rs:.2f} per "
                f"trade over {rt} round trips — the setup loses money on "
                "average")
    else:
        verdict = "meaningful"
        note = (f"expectancy after costs is Rs {expectancy_rs:.2f} per "
                f"trade over {rt} round trips (>= {MIN_ROUND_TRIPS}), so "
                "the edge estimate is usable")
    return {"verdict": verdict, "round_trips": rt,
            "min_round_trips": MIN_ROUND_TRIPS, "note": note}


# ---------------------------------------------------------------------------
# Source comparison
# ---------------------------------------------------------------------------

def _source_comparison(strategy_name, info, report, is_walkforward):
    """Claimed vs tested conditions, from the strategy's own provenance."""
    claimed = []
    if info.get("source_desc"):
        claimed.append(f"source: {info['source_desc']}")
    elif info.get("source"):
        claimed.append(f"source: {info['source']}")
    for rule in info.get("rules") or []:
        claimed.append(f"rule: {rule}")
    if info.get("source_url"):
        claimed.append(f"source URL: {info['source_url']}")
    if not claimed:
        claimed = [f"no source or rules recorded for strategy "
                   f"'{strategy_name}' — nothing claimed can be quoted"]

    window = report.get("window") or {}
    tested = []
    tested.append(f"symbols: {', '.join(report.get('symbols') or []) or 'not recorded'}")
    if is_walkforward:
        tested.append(
            f"window: walk-forward, requested {window.get('days_requested')}d, "
            f"fetched {window.get('days_fetched')}d, interval "
            f"{window.get('interval')} — {window.get('note') or 'as requested'}")
        tested.append(f"folds: {len(report.get('folds') or [])} "
                      f"({(report.get('fold_params') or {}).get('unit', 'bars')}); "
                      "parameters fixed from the strategy definition")
    else:
        tested.append(
            f"window: {window.get('days')}d, interval "
            f"{window.get('interval')} — {window.get('note') or 'as requested'}")
    tested.append(f"mode: {report.get('mode') or 'not recorded'}")
    tested.append("costs: full Indian cost model charged on every leg "
                  "(brokerage, STT, exchange, GST, SEBI, stamp, slippage) "
                  "via risk.indian_costs")
    tested.append("benchmark: " + str(report.get("benchmark") or "not recorded"))
    # ADX gate status: backtest.py now supplies ctx["adx14"] (from the
    # fetched bars) so the gate fires; per-symbol rows record
    # adx_gate_holds. Older reports without that field say so instead of
    # claiming the gate never fired.
    gate_holds = []
    for m in (report.get("per_symbol") or []):
        if isinstance(m, dict) and m.get("adx_gate_holds") is not None:
            gate_holds.append((m.get("symbol"), m.get("adx_gate_holds")))
    if is_walkforward:
        for fold in (report.get("folds") or []):
            for m in ((fold or {}).get("per_symbol") or []):
                if isinstance(m, dict) and m.get("adx_gate_holds") is not None:
                    gate_holds.append((m.get("symbol"), m.get("adx_gate_holds")))
        for m in ((report.get("holdout") or {}).get("per_symbol") or []):
            if isinstance(m, dict) and m.get("adx_gate_holds") is not None:
                gate_holds.append((m.get("symbol"), m.get("adx_gate_holds")))
    if gate_holds:
        total_holds = sum(int(h) for _, h in gate_holds)
        tested.append(
            f"ADX regime gate: applied — backtest.py supplies adx14 in ctx "
            f"from the fetched bars ({total_holds} gate holds recorded "
            f"across the report's per-symbol rows)")
    else:
        tested.append(
            "ADX regime gate: gate status not recorded in this report "
            "(no adx_gate_holds rows — report predates the backtest.py "
            "fix that supplies adx14 in ctx, or the strategy has no ADX "
            "gate)")

    rules_text = " ".join(info.get("rules") or []).lower()
    source_text = (info.get("source") or "").lower()
    matches, mismatches = [], []
    if ("gujral" in source_text or "indian" in source_text
            or "intraday trading" in source_text):
        matches.append("source and test both cover Indian NSE equities, "
                       "intraday (Gujral intraday rules on NSE large caps)")
    if any(w in source_text for w in ("us equities", "s&p", "nyse",
                                      "nasdaq", "us stocks")):
        mismatches.append("source tested on US equities, we tested NSE "
                          "large caps")
    if "adx" in rules_text:
        if gate_holds and sum(int(h) for _, h in gate_holds) > 0:
            matches.append(
                "source rules include an ADX regime gate (stand aside when "
                "ADX(14) < 20); the backtest applied it — "
                f"{sum(int(h) for _, h in gate_holds)} gate holds recorded")
        elif gate_holds:
            mismatches.append(
                "source rules include an ADX regime gate (stand aside when "
                "ADX(14) < 20); the gate was supplied but never fired in "
                "this window (0 holds recorded)")
        else:
            mismatches.append(
                "source rules include an ADX regime gate (stand aside when "
                "ADX(14) < 20); this report records no adx_gate_holds, so "
                "whether the gate fired cannot be verified from it")
    if "cost" not in rules_text and "commission" not in rules_text \
            and "brokerage" not in rules_text:
        mismatches.append(
            "source rules state no cost assumption; the test charged the "
            "full Indian cost model (brokerage, STT, exchange, GST, SEBI, "
            "stamp, slippage) on every leg")
    if is_walkforward:
        note = (window.get("note") or "")
        if "clamped" in note:
            mismatches.append(
                f"window mismatch: {note} — the source rules assume full "
                "sessions, but only ~60 sessions of intraday bars were "
                "available")
    # Bull/bear window: only claimed when buy-and-hold actually fell.
    bh = []
    if is_walkforward:
        holdout = report.get("holdout") or {}
        bh = [_f(m.get("buy_hold_return_pct"))
              for m in (holdout.get("per_symbol") or [])]
    else:
        bh = [_f(m.get("buy_hold_return_pct"))
              for m in (report.get("per_symbol") or [])
              if isinstance(m, dict)]
    bh = [v for v in bh if v is not None]
    if bh and sum(1 for v in bh if v < 0) >= len(bh) / 2:
        mismatches.append(
            "tested window included falling prices (buy-and-hold was "
            f"negative on {sum(1 for v in bh if v < 0)} of {len(bh)} "
            "symbols); the source rules assume a tradeable trend, not a "
            "downtrend")
    return {"claimed_conditions": claimed,
            "tested_conditions": tested,
            "matches": matches,
            "mismatches": mismatches}


# ---------------------------------------------------------------------------
# Recommendations
# ---------------------------------------------------------------------------

def _recommendations(strategy_name, verdict, cost, regime, stat, oos_exp):
    """Concrete next steps, driven by what the diagnosis actually found."""
    recs = []
    if stat["verdict"] == "inconclusive — too few trades":
        recs.append(
            f"re-test with more symbols and/or a longer window to reach "
            f"{MIN_ROUND_TRIPS} round trips before judging this strategy — "
            f"only {stat['round_trips']} are recorded")
    if regime.get("regime_match") is False:
        recs.append(
            "test only in trending regimes — apply the ADX regime gate "
            "(stand aside when ADX(14) < 20) that the backtest currently "
            "never applies, and re-run")
    if cost.get("cost_share_of_loss_pct") is not None \
            and cost["cost_share_of_loss_pct"] >= 50:
        recs.append(
            "costs explain most of the loss — reduce trading frequency "
            "(fewer, higher-conviction entries) and re-check the cost "
            "assumptions before blaming the signal alone")
    if oos_exp is not None and oos_exp <= 0:
        recs.append(
            "do not trade until OOS expectancy > 0 — out-of-sample "
            "expectancy after costs is negative, so the setup is disabled "
            "under the project rules")
    elif verdict in ("FAIL",):
        recs.append(
            "do not trade this setup until a walk-forward run shows "
            "out-of-sample expectancy > 0 over at least "
            f"{MIN_ROUND_TRIPS} round trips")
    if stat["verdict"] == "no edge":
        recs.append(
            f"re-test {strategy_name} on a different window or symbol set "
            "to check whether the failure is window-specific before "
            "discarding the strategy entirely")
    if not recs:
        recs.append(
            "no blocking failure was found in this diagnosis — keep the "
            "setup under paper observation and re-diagnose after the next "
            "walk-forward run")
    return recs


# ---------------------------------------------------------------------------
# Side effects: journal review + lessons (best-effort, never raise)
# ---------------------------------------------------------------------------

def _record_side_effects(diagnosis, symbol, db_path=None):
    """Write the journal review entry and one lesson per recommendation.

    Best-effort: any failure is swallowed so a diagnosis can never fail
    because its audit trail did. Lessons are deduplicated by
    memory.remember_lesson.
    """
    strategy = diagnosis.get("strategy") or ""
    summary = diagnosis.get("summary") or ""
    verdict = diagnosis.get("verdict") or ""
    recs = diagnosis.get("recommendations") or []
    cost = diagnosis.get("cost_attribution") or {}
    stat = diagnosis.get("statistical_verdict") or {}
    what_failed = (
        f"{strategy} {verdict}: net "
        f"{cost.get('net_return_pct') if cost.get('net_return_pct') is not None else 'n/a'}% "
        f"over {stat.get('round_trips', 0)} round trips "
        f"({stat.get('verdict', '')})")
    try:
        journal.log("review", symbol or "",
                    f"Diagnosis: {strategy} — {verdict}. {summary} "
                    f"Recommendations: {'; '.join(recs) if recs else 'none'}.",
                    db_path=db_path)
    except Exception:
        pass
    for rec in recs:
        try:
            memory.remember_lesson(symbol or "", strategy, what_failed,
                                   summary, rec, db_path=db_path)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def diagnose_backtest(report, strategy_name=None, bars_by_symbol=None,
                      db_path=None):
    """Diagnose a backtest.py report dict (plain or walk-forward).

    Returns a dict with exactly these top-level keys: strategy, verdict,
    summary, cost_attribution, regime, source_comparison, per_trade,
    statistical_verdict, recommendations.
    """
    if not isinstance(report, dict):
        raise ValueError("diagnose_backtest: report must be a dict")
    strategy = strategy_name or report.get("strategy") or "unknown"
    verdict = report.get("verdict") or "unknown"
    is_wf = bool(report.get("walkforward"))
    symbols = list(report.get("symbols") or [])
    mode = report.get("mode")
    info = _source_info(strategy, db_path=db_path)

    # --- cost attribution -------------------------------------------------
    cost = _cost_attribution_from_report(report, is_wf)

    # --- per-trade + statistical verdict -----------------------------------
    if is_wf:
        holdout = report.get("holdout") or {}
        pnls = [(m.get("symbol"), p)
                for m in (holdout.get("per_symbol") or [])
                if isinstance(m, dict)
                for p in (m.get("round_trip_pnls") or [])]
        agg = report.get("aggregate_oos") or {}
        total_rt = agg.get("total_round_trips") or 0
        expectancy = agg.get("oos_expectancy_rs")
        pnl_source = ("hold-out segment only — fold-level round-trip P&L "
                      "is not recorded in the walk-forward report")
        net_pct = holdout.get("return_pct")
        oos_ret = agg.get("mean_oos_return_pct")
    else:
        rows = [m for m in (report.get("per_symbol") or [])
                if isinstance(m, dict) and not m.get("screen")]
        pnls = [(m.get("symbol"), p) for m in rows
                for p in (m.get("round_trip_pnls") or [])]
        agg = report.get("aggregate") or {}
        total_rt = agg.get("round_trips") or 0
        expectancy = agg.get("expectancy_per_trade_rs")
        pnl_source = "all per-symbol round-trip P&L in the report"
        net_pct = agg.get("strategy_return_pct")
        oos_ret = None
    if not symbols:
        symbols = sorted({s for s, _ in pnls if s})
    per_trade = _per_trade(pnls, total_rt, pnl_source)
    stat = _statistical_verdict(total_rt, expectancy)

    # --- regime -------------------------------------------------------------
    regime = _build_regime(symbols, bars_by_symbol, mode, strategy,
                           info.get("rules") or [])

    # --- source comparison --------------------------------------------------
    source_cmp = _source_comparison(strategy, info, report, is_wf)

    # --- summary (2-4 sentences, plain language) ----------------------------
    net_txt = (f"{net_pct:+.2f}%" if _f(net_pct) is not None else "n/a")
    gross_txt = (f"{cost['gross_return_pct']:+.2f}%"
                 if cost.get("gross_return_pct") is not None else "n/a")
    s1 = (f"{strategy} reported {verdict} with a hold-out net return of "
          f"{net_txt} after costs ({gross_txt} gross) over {total_rt} "
          f"round trips (IS+OOS)." if is_wf else
          f"{strategy} reported {verdict} with a net return of {net_txt} "
          f"after costs ({gross_txt} gross) over {total_rt} round trips.")
    if cost.get("cost_share_of_loss_pct") is not None:
        s2 = (f"Costs explain about {cost['cost_share_of_loss_pct']}% of "
              f"the loss (Rs {cost['total_costs_rs']:,.2f} in total); the "
              f"signal itself lost money before costs, so this is not a "
              f"cost-only failure.")
    elif cost.get("cost_share_reason"):
        s2 = f"Cost attribution: {cost['cost_share_reason']}."
    else:
        s2 = "Costs were recorded but their share of the loss could not be split out."
    regime_note = regime.get("regime_match_note") or ""
    s3 = (f"Regime: {regime_note} "
          f"Statistical verdict: {stat['verdict']} — {stat['note']}.")
    if is_wf and oos_ret is not None:
        s3 += (f" Out-of-sample mean return was {oos_ret:+.2f}% with "
               f"expectancy Rs {expectancy} per trade.")
    summary = " ".join([s1, s2, s3])

    recs = _recommendations(strategy, verdict, cost, regime, stat,
                            expectancy if is_wf else None)
    # Plain backtests have no OOS result; the "do not trade until OOS > 0"
    # recommendation still applies when expectancy is negative.
    if not is_wf and expectancy is not None and expectancy <= 0 \
            and not any("OOS expectancy" in r for r in recs):
        recs.append("do not trade until OOS expectancy > 0 — run "
                    "--walkforward and require a positive out-of-sample "
                    "expectancy before trading this setup")

    diagnosis = {
        "strategy": strategy,
        "verdict": verdict,
        "summary": summary,
        "cost_attribution": cost,
        "regime": regime,
        "source_comparison": source_cmp,
        "per_trade": per_trade,
        "statistical_verdict": stat,
        "recommendations": recs,
    }
    _record_side_effects(diagnosis, symbols[0] if symbols else "",
                         db_path=db_path)
    return diagnosis


def diagnose_run(run_id, db_path=None):
    """Diagnose one planner run from its runs/trades/journal rows.

    Same shape as :func:`diagnose_backtest` as far as applicable, plus
    ``kind`` ("run") and ``run_id``. Cost attribution comes from the
    run's closed trades; per-trade rows come from the trades table;
    regime comes from the run's symbols' recent bars. Source comparison
    is "n/a for a live run" unless the run used a researched strategy.
    """
    db_path = db_path or DEFAULT_DB_PATH
    conn = db.init_db(db_path)
    try:
        run = conn.execute(
            "SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if run is None:
            raise ValueError(f"diagnose_run: unknown run_id {run_id}")
        run = dict(run)
        start, end = run["started_ts"], run["ended_ts"] or _now()
        episodes = [dict(r) for r in conn.execute(
            "SELECT * FROM episodes WHERE run_id = ? ORDER BY ts", (run_id,))]
        trades = [dict(r) for r in conn.execute(
            "SELECT * FROM trades WHERE ts >= ? AND ts <= ? ORDER BY ts",
            (start, end))]
    finally:
        conn.close()

    goal = run.get("goal") or ""
    mode = run.get("mode") or ""
    symbols = []
    for tok in re.findall(r"[A-Z][A-Z0-9]*\.(?:NS|BO)", goal):
        if tok not in symbols:
            symbols.append(tok)
    for ep in episodes:
        if ep.get("symbol") and ep["symbol"] not in symbols:
            symbols.append(ep["symbol"])
    for t in trades:
        if t.get("symbol") and t["symbol"] not in symbols:
            symbols.append(t["symbol"])

    strategies_used = sorted({t["strategy"] for t in trades
                              if t.get("strategy")})
    strategy = (strategies_used[0] if strategies_used else
                f"run {run_id} ({mode or 'unknown'} mode)")
    verdict = run.get("status") or "unknown"

    # --- cost attribution from the run's trade legs -------------------------
    closed = [t for t in trades if t.get("status") == "closed"
              and t.get("pnl_after_costs") is not None]
    legs = [t for t in trades if t.get("cost") is not None]
    total_costs = sum(_f(t.get("cost")) or 0.0 for t in legs)
    net_pnl = sum(_f(t.get("pnl_after_costs")) or 0.0 for t in closed)
    gross_pnl = sum(_f(t.get("pnl")) or 0.0
                    for t in closed if t.get("pnl") is not None)
    if closed and all(t.get("pnl") is not None for t in closed):
        gross_known = gross_pnl
    else:
        gross_known = None
    breakdown = {k: 0.0 for k in _COST_KEYS}
    breakdown_note = ("recomputed with risk.indian_costs() on each "
                      "recorded trade leg (qty x price, side and mode "
                      "from the trades table)")
    if not legs:
        breakdown = _empty_breakdown(
            "no trade legs with a recorded cost exist in the run window, "
            "so no component split can be computed")
    else:
        for t in legs:
            try:
                leg = risk.indian_costs(
                    (_f(t.get("qty")) or 0) * (_f(t.get("price")) or 0.0),
                    side=t.get("side") or "buy",
                    mode=t.get("mode") or mode or "delivery")
            except Exception:
                continue
            for k in _COST_KEYS:
                breakdown[k] = _r((breakdown[k] or 0.0) + (leg.get(k) or 0.0))
    if closed:
        cost_share, cost_share_reason = None, None
        if net_pnl >= 0:
            cost_share_reason = ("no net loss to attribute — the run made "
                                 "money net of costs")
        elif total_costs > 0:
            cost_share = _r(total_costs / abs(net_pnl) * 100, 1)
        else:
            cost_share_reason = "no costs were recorded for this run"
        conclusion = (
            f"costs explain ~{cost_share}% of the run's net loss of "
            f"Rs {abs(net_pnl):,.2f}" if cost_share is not None else
            f"the run's net P&L after costs was Rs {net_pnl:,.2f} on "
            f"{len(closed)} closed trade(s) with Rs {total_costs:,.2f} of "
            f"costs; {cost_share_reason or ''}")
    else:
        cost_share, cost_share_reason = None, (
            "no closed trades in the run window, so there is no P&L to "
            "attribute costs against")
        conclusion = ("no closed trades in the run window — cost "
                      "attribution cannot be computed")
    cost = {
        "gross_return_pct": None,
        "gross_pnl_rs": _r(gross_known),
        "net_return_pct": None,
        "net_pnl_rs": _r(net_pnl) if closed else None,
        "total_costs_rs": _r(total_costs),
        "cost_share_of_loss_pct": cost_share,
        "cost_share_reason": cost_share_reason,
        "cost_breakdown": breakdown,
        "method": ("gross P&L from the trades table (pnl before costs); "
                   "net P&L from pnl_after_costs; no return % — the run "
                   "records no starting capital"),
        "basis": (f"run {run_id} window {start} → {end}: "
                  f"{len(closed)} closed trade(s), {len(legs)} leg(s) "
                  "with a recorded cost"),
        "conclusion": conclusion,
    }

    # --- per-trade ------------------------------------------------------------
    pnls = [(t["symbol"], _f(t.get("pnl_after_costs")))
            for t in closed if _f(t.get("pnl_after_costs")) is not None]
    per_trade = _per_trade(pnls, len(closed),
                           "closed trades in the trades table for the run "
                           "window")
    per_trade["trades"] = [
        {"symbol": t["symbol"], "pnl_after_costs_rs": _r(t.get("pnl_after_costs")),
         "trade_id": t["id"], "side": t.get("side"),
         "reason": t.get("reason") or "not recorded"}
        for t in closed]
    if not closed:
        per_trade["note"] = ("no closed trades in the run window — the run "
                             "placed no completed trades, so there is "
                             "nothing per-trade to diagnose")

    expectancy = (_r(sum(p for _, p in pnls) / len(pnls))
                  if pnls else None)
    stat = _statistical_verdict(len(closed), expectancy)

    # --- regime ---------------------------------------------------------------
    info = _source_info(strategies_used[0] if strategies_used else None,
                        db_path=db_path)
    regime = _build_regime(symbols, None, mode,
                           strategies_used[0] if strategies_used else None,
                           info.get("rules") or [])
    if not symbols:
        regime["note"] = ("no symbols could be read from the run goal, "
                          "episodes or trades, so no regime could be "
                          "assessed")

    # --- source comparison ------------------------------------------------------
    researched = [s for s in strategies_used if s.startswith("researched_")]
    if researched:
        src = _source_info(researched[0], db_path=db_path)
        claimed = []
        if src.get("source_desc"):
            claimed.append(f"source: {src['source_desc']}")
        for rule in src.get("rules") or []:
            claimed.append(f"rule: {rule}")
        source_cmp = {
            "claimed_conditions": claimed or [
                f"no source or rules recorded for '{researched[0]}'"],
            "tested_conditions": [
                f"live planner run {run_id}: goal '{goal}', mode {mode}, "
                f"symbols {', '.join(symbols) or 'none recorded'}, "
                f"{len(trades)} trade leg(s) in the run window"],
            "matches": [],
            "mismatches": [],
            "note": (f"run used researched strategy {researched[0]}; "
                     "comparison is against its recorded source"),
        }
    else:
        source_cmp = {
            "claimed_conditions": [],
            "tested_conditions": [
                f"live planner run {run_id}: goal '{goal}', mode {mode}, "
                f"symbols {', '.join(symbols) or 'none recorded'}, "
                f"{len(trades)} trade leg(s) in the run window"],
            "matches": [],
            "mismatches": [],
            "note": "n/a for a live run",
        }

    # --- summary ------------------------------------------------------------------
    s1 = (f"Planner run {run_id} ({goal or 'no goal'}) ended "
          f"{verdict} with {len(closed)} closed trade(s) and a net P&L of "
          f"Rs {net_pnl:,.2f} after costs." if closed else
          f"Planner run {run_id} ({goal or 'no goal'}) ended {verdict} "
          f"with no closed trades, so there is no trading P&L to explain.")
    s2 = (cost["conclusion"] + ".")
    s3 = (f"Statistical verdict: {stat['verdict']} — {stat['note']}. "
          f"{regime.get('regime_match_note', '')}")
    summary = " ".join([s1, s2, s3])

    recs = _recommendations(strategy, verdict, cost, regime, stat,
                            expectancy)
    if not closed:
        recs = ["no trades to diagnose — check the run's episodes and "
                "journal to see why no position was taken before "
                "re-running"] + recs

    diagnosis = {
        "strategy": strategy,
        "verdict": verdict,
        "summary": summary,
        "cost_attribution": cost,
        "regime": regime,
        "source_comparison": source_cmp,
        "per_trade": per_trade,
        "statistical_verdict": stat,
        "recommendations": recs,
        "kind": "run",
        "run_id": run_id,
    }
    _record_side_effects(diagnosis, symbols[0] if symbols else "",
                         db_path=db_path)
    return diagnosis


def store_diagnosis(diagnosis, db_path=None):
    """Write a diagnosis dict to the ``diagnoses`` table. Returns the id."""
    if not isinstance(diagnosis, dict):
        raise ValueError("store_diagnosis: diagnosis must be a dict")
    kind = diagnosis.get("kind") or "backtest"
    if kind not in ("backtest", "walkforward", "run"):
        # diagnose_backtest returns exactly the nine specified keys (no
        # kind), so infer walk-forward from its own cost basis note.
        basis = ((diagnosis.get("cost_attribution") or {}).get("basis") or "")
        kind = "walkforward" if "walk-forward" in basis else "backtest"
    subject = diagnosis.get("strategy") or ""
    if kind == "run" and diagnosis.get("run_id") is not None:
        subject = str(diagnosis["run_id"])
    row = {
        "created_ts": _now(),
        "kind": kind,
        "subject": subject,
        "verdict": diagnosis.get("verdict") or "",
        "summary": diagnosis.get("summary") or "",
        "cost_json": diagnosis.get("cost_attribution") or {},
        "regime_json": diagnosis.get("regime") or {},
        "source_json": diagnosis.get("source_comparison") or {},
        "per_trade_json": diagnosis.get("per_trade") or {},
        "statistical_json": diagnosis.get("statistical_verdict") or {},
        "recommendations_json": diagnosis.get("recommendations") or [],
    }
    conn = db.init_db(db_path or DEFAULT_DB_PATH)
    try:
        return db.add_diagnosis(conn, row)
    finally:
        conn.close()


def get_diagnoses(subject=None, db_path=None):
    """Diagnoses newest first, optionally filtered by subject (strategy
    name, or run id for kind='run'). JSON sub-dicts are parsed back."""
    conn = db.init_db(db_path or DEFAULT_DB_PATH)
    try:
        return db.list_diagnoses(conn, subject=subject)
    finally:
        conn.close()

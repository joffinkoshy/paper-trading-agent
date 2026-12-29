"""Workstream 3 — relvol-variant validation: DAILY long-window test
+ intraday history limits probe.

Paper trading only. No broker, no real money, no credentials, no paid
APIs, no API keys. Free Yahoo Finance data only.

What this does
---------------
1. Registers two DAILY-mode clones of vwap_pullback:
     - vwap_pullback_daily
       Same evaluate logic as strategies._eval_vwap_pullback, mode="delivery".
     - vwap_pullback_daily_relvol
       Same evaluate, wrapped in innovator._eval_relvol (entry only when
       the entry bar's volume is >= 1.5x the 20-bar average before it).
   Both are stored in the strategy_variants table via
   innovator._test_variant (change_made + hypothesis recorded).
2. Walk-forward backtests both on all 11 symbols with days=730
   (180d IS / 90d OOS / 90d step / 60-bar hold-out).
3. Probes whether longer INTRADAY history is available for free:
   _fetch_yahoo_bars(days=90, interval="5m") and (days=60, interval="15m")
   for one symbol, counting the sessions actually returned.

Adaptations of the intraday rules to daily bars (read first, stated
honestly — nothing silently changed)
---------------------------------------------------------------
strategies._eval_vwap_pullback contains NO intraday-specific logic
(no session-time checks, no square-off inside evaluate; the 15:15
square-off and the shorting live in backtest.backtest_symbol and are
gated on mode == "intraday", so they simply do not apply in delivery
mode). The rules translate to daily bars as follows:

  * Trend filter — unchanged: close above VWAP and EMA20 above EMA50.
  * VWAP — the one genuine adaptation. On 5-min bars VWAP is the
    session VWAP (backtest_symbol hands the evaluate only the current
    session's bars). On daily bars there is no intraday session to
    compute a session VWAP from, and a daily bar's own typical price
    would be a degenerate proxy. So the clone reuses the parent
    evaluate unchanged and lets the harness's own slicing decide the
    VWAP: in delivery mode backtest_symbol passes eval_bars =
    bars[:i+1], i.e. ALL bars up to the current bar, so VWAP is the
    cumulative (anchored) VWAP from the start of the replayed segment.
    Consequence to keep in mind: the VWAP anchor resets at the start
    of every IS / OOS / hold-out segment, because each segment is
    replayed separately. This is a property of the harness, not a
    re-tuning — no parameter was changed.
  * Pullback — unchanged: low touched VWAP (x1.003) within the last
    6 bars and the latest bar closed back above VWAP.
  * Volume confirmation — unchanged: bounce-bar volume >= the 20-bar
    average volume (parent rule). The relvol variant additionally
    requires >= 1.5x the 20-bar average BEFORE the entry bar
    (innovator._eval_relvol, current bar excluded from the average).
  * Stop / target — unchanged: stop below the pullback low /
    VWAP - 0.5x ATR(14); target 2R.
  * Square-off — NOT translated: there is no 15:15 square-off on
    daily bars. Positions are held across days and exit on stop /
    target / SELL signal, exactly as a delivery strategy behaves in
    this harness.
  * Shorting — NOT translated: delivery mode never shorts
    (backtest_symbol gates short entries on intraday mode).
  * ADX gate — unchanged: backtest_symbol supplies ctx["adx14"]
    (daily: adx14_source="same_bar_list") and the parent evaluate
    already calls strategies._adx_gate.

Mode check (from backtest.walkforward): intraday =
strat.mode == "intraday". Anything else that is not "value" uses 1d
bars and the daily fold parameters (180 IS / 90 OOS / 90 step /
60-bar hold-out). mode="delivery" therefore gives the daily
walk-forward. Confirmed from the code, not assumed.
"""

import sqlite3
import sys

import backtest
import innovator
import strategies

SYMBOLS = ["RELIANCE.NS", "TCS.NS", "INFY.NS", "HDFCBANK.NS",
           "ICICIBANK.NS", "SBIN.NS", "HINDUNILVR.NS", "ITC.NS",
           "BAJFINANCE.NS", "KOTAKBANK.NS", "LT.NS"]
DAYS = 730
DB_PATH = "agent.db"


def _pooled_per_symbol_oos(report):
    """Per-symbol OOS expectancy pooled across folds (RT-weighted mean
    of the per-fold per-symbol expectancies) + total OOS round trips.
    Only uses numbers the walk-forward report actually carries."""
    agg = {}
    for fold in report.get("folds", []):
        for p in fold.get("per_symbol", []):
            s = agg.setdefault(p["symbol"], {"rt": 0, "exp_x_rt": 0.0,
                                             "is_rt": 0, "is_exp_x_rt": 0.0})
            rt = p["oos_round_trips"] or 0
            s["rt"] += rt
            if p["oos_expectancy_rs"] is not None:
                s["exp_x_rt"] += p["oos_expectancy_rs"] * rt
            is_rt = p["is_round_trips"] or 0
            s["is_rt"] += is_rt
            if p["is_expectancy_rs"] is not None:
                s["is_exp_x_rt"] += p["is_expectancy_rs"] * is_rt
    out = []
    for sym in SYMBOLS:
        s = agg.get(sym)
        if not s:
            out.append((sym, None, 0, None, 0))
            continue
        oos_exp = (round(s["exp_x_rt"] / s["rt"], 2) if s["rt"] else None)
        is_exp = (round(s["is_exp_x_rt"] / s["is_rt"], 2)
                  if s["is_rt"] else None)
        out.append((sym, oos_exp, s["rt"], is_exp, s["is_rt"]))
    return out


def _print_per_symbol_tables(report, label):
    print(f"\n--- {label}: per-symbol OOS (pooled across folds, "
          f"RT-weighted) ---")
    print(f"{'symbol':<15} {'OOS exp Rs':>10} {'OOS RT':>7} "
          f"{'IS exp Rs':>10} {'IS RT':>6}")
    for sym, oos_exp, rt, is_exp, is_rt in _pooled_per_symbol_oos(report):
        print(f"{sym:<15} "
              f"{oos_exp if oos_exp is not None else 'n/a':>10} "
              f"{rt:>7} "
              f"{is_exp if is_exp is not None else 'n/a':>10} "
              f"{is_rt:>6}")
    ho = report.get("holdout") or {}
    print(f"\n--- {label}: per-symbol HOLD-OUT (60 bars, evaluated once) ---")
    print(f"{'symbol':<15} {'exp Rs':>8} {'RT':>4} {'win%':>6} "
          f"{'PF':>6} {'Sharpe':>7} {'return%':>8}")
    for m in ho.get("per_symbol", []):
        met = (m.get("metrics") or {}).get("strategy") or {}
        print(f"{m['symbol']:<15} "
              f"{m['expectancy_per_trade_rs'] if m['expectancy_per_trade_rs'] is not None else 'n/a':>8} "
              f"{m['round_trips']:>4} "
              f"{m['win_rate_pct'] if m['win_rate_pct'] is not None else 'n/a':>6} "
              f"{met.get('profit_factor') if met.get('profit_factor') is not None else 'n/a':>6} "
              f"{met.get('sharpe') if met.get('sharpe') is not None else 'n/a':>7} "
              f"{m['strategy_return_pct']:>+8.2f}")
    print(f"hold-out aggregate: expectancy Rs {ho.get('expectancy_rs')} "
          f"over {ho.get('round_trips')} RT | return "
          f"{ho.get('return_pct')}% vs buy-and-hold "
          f"{ho.get('buy_hold_return_pct')}% vs Nifty "
          f"{ho.get('nifty_return_pct')}% | verdict "
          f"{ho.get('verdict')} — {ho.get('verdict_note')}")


def _holdout_confirmation(report, label):
    ho = report.get("holdout") or {}
    agg = report.get("aggregate_oos") or {}
    oos_exp = agg.get("oos_expectancy_rs")
    ho_exp = ho.get("expectancy_rs")
    confirmed = (ho.get("verdict") == "PASS" and oos_exp is not None
                 and oos_exp > 0)
    print(f"\n>>> {label} HOLD-OUT CONFIRMATION: "
          f"{'CONFIRMED' if confirmed else 'NOT CONFIRMED'} — "
          f"OOS expectancy Rs {oos_exp} over "
          f"{agg.get('oos_round_trips')} RT; hold-out expectancy Rs "
          f"{ho_exp} over {ho.get('round_trips')} RT "
          f"(verdict {ho.get('verdict')})")
    return confirmed


def main():
    print("=== workstream 3: relvol daily long-window test ===")
    print(f"symbols ({len(SYMBOLS)}): {', '.join(SYMBOLS)}")
    print(f"days={DAYS} (walkforward raises the daily fetch to 730d)")

    parent = strategies.get_strategy("vwap_pullback")
    base_rules = list(parent.rules)
    base_source = parent.source + " (workstream 3 daily clone)"

    # --- register the two daily variants -------------------------------
    innovator._register_variant(
        "vwap_pullback_daily", "delivery", base_source,
        base_rules + [
            "DAILY ADAPTATION (see validate_relvol_daily.py header): "
            "VWAP is the cumulative VWAP from the start of the replayed "
            "segment (no session VWAP exists on daily bars); no 15:15 "
            "square-off; delivery mode never shorts; stop/target/ADX "
            "gate/pullback/volume rules unchanged."],
        strategies._eval_vwap_pullback, parent.min_bars,
        "Daily clone of vwap_pullback: same evaluate logic, delivery mode.")
    innovator._register_variant(
        "vwap_pullback_daily_relvol", "delivery", base_source,
        base_rules + [
            "DAILY ADAPTATION: as vwap_pullback_daily (cumulative VWAP, "
            "no square-off, no shorts).",
            "Relative-volume filter: entry only when the entry bar's "
            "volume is >= 1.5x the 20-bar average volume before it "
            "(innovator._eval_relvol, mult=1.5, window=20)."],
        innovator._eval_relvol(strategies._eval_vwap_pullback,
                               mult=1.5, window=20),
        parent.min_bars,
        "Daily clone of vwap_pullback with the 1.5x relative-volume "
        "entry filter.")
    print("registered: vwap_pullback_daily, vwap_pullback_daily_relvol "
          "(mode=delivery)")

    results = {}
    for name, change, hypothesis in [
        ("vwap_pullback_daily",
         "Daily clone of vwap_pullback: same evaluate logic "
         "(_eval_vwap_pullback) run in delivery mode on 1d bars. VWAP "
         "becomes the cumulative VWAP from the start of each replayed "
         "segment (no session VWAP exists on daily bars); no 15:15 "
         "square-off; delivery mode never shorts. Stop/target/ADX "
         "gate/pullback/volume rules unchanged.",
         "If the VWAP-pullback edge is real (not an intraday-window "
         "artefact), the same rules should show positive OOS expectancy "
         "on daily bars over a 730-day walk-forward; if the edge is "
         "intraday-only, the daily clone should fail."),
        ("vwap_pullback_daily_relvol",
         "Daily clone of vwap_pullback plus the relative-volume filter "
         "(innovator._eval_relvol, mult=1.5, window=20): entry only "
         "when the entry bar's volume is >= 1.5x the 20-bar average "
         "volume before it. Same daily adaptations as "
         "vwap_pullback_daily.",
         "The intraday relvol variant showed OOS +Rs 1.80/trade over "
         "32 RT but the hold-out did not confirm it. If relative "
         "volume is a genuine edge, the filter should also lift OOS "
         "expectancy on daily bars over a 730-day walk-forward and "
         "confirm on the 60-bar hold-out; if it was a short-window "
         "artefact, the daily relvol clone should fail like (or worse "
         "than) the daily baseline."),
    ]:
        print(f"\n########## {name} ##########")
        res = innovator._test_variant(
            name, SYMBOLS, DAYS, DB_PATH,
            parent_strategy="vwap_pullback", change_made=change,
            hypothesis=hypothesis, mode="mutation",
            rules=list(strategies.get_strategy(name).rules),
            source="workstream 3 relvol-variant validation (daily)")
        print(f"_test_variant: status={res['status']} "
              f"variant_id={res.get('variant_id')} "
              f"diagnosis_id={res.get('diagnosis_id')} "
              f"error={res.get('error')}")
        print(f"  summary: {res.get('summary')}")
        # Full walk-forward report (re-run; deterministic, same data).
        report = backtest.walkforward(name, SYMBOLS, days=DAYS)
        backtest._print_walkforward_report(report)
        _print_per_symbol_tables(report, name)
        confirmed = _holdout_confirmation(report, name)
        results[name] = {"test_variant": res, "report": report,
                         "holdout_confirmed": confirmed}

    # --- intraday history probe -----------------------------------------
    print("\n########## intraday history probe (free Yahoo API) ##########")
    probe = {}
    for days, interval in [(90, "5m"), (60, "15m")]:
        try:
            bars = backtest._fetch_yahoo_bars("RELIANCE.NS", days, interval)
            sessions = sorted({str(b["time"])[:10] for b in bars})
            probe[(days, interval)] = (len(bars), sessions)
            print(f"_fetch_yahoo_bars(RELIANCE.NS, days={days}, "
                  f"interval={interval!r}): {len(bars)} bars over "
                  f"{len(sessions)} sessions")
            print(f"  first session: {sessions[0]} | last session: "
                  f"{sessions[-1]}")
            print(f"  sessions: {sessions}")
        except Exception as exc:
            probe[(days, interval)] = None
            print(f"_fetch_yahoo_bars(RELIANCE.NS, days={days}, "
                  f"interval={interval!r}) FAILED: {exc}")

    # --- verify stored variant rows --------------------------------------
    print("\n########## strategy_variants rows (verification) ##########")
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, variant_name, parent_strategy, mode, status, "
        "oos_expectancy_rs, oos_round_trips, wfe, holdout_return_pct, "
        "change_made, hypothesis FROM strategy_variants "
        "WHERE variant_name IN ('vwap_pullback_daily', "
        "'vwap_pullback_daily_relvol') ORDER BY id").fetchall()
    conn.close()
    for r in rows:
        print(f"  id={r['id']} {r['variant_name']} parent={r['parent_strategy']} "
              f"mode={r['mode']} status={r['status']} "
              f"OOS exp Rs {r['oos_expectancy_rs']} over "
              f"{r['oos_round_trips']} RT | WFE {r['wfe']} | "
              f"hold-out return {r['holdout_return_pct']}%")
        print(f"    change_made: {(r['change_made'] or '')[:200]}")
        print(f"    hypothesis: {(r['hypothesis'] or '')[:200]}")
    print(f"  rows found for the two daily variants: {len(rows)}")

    # --- comparison verdict ----------------------------------------------
    print("\n########## comparison verdict ##########")
    for name, res in results.items():
        agg = res["report"].get("aggregate_oos") or {}
        ho = res["report"].get("holdout") or {}
        print(f"  {name}: OOS exp Rs {agg.get('oos_expectancy_rs')} over "
              f"{agg.get('oos_round_trips')} RT | WFE "
              f"{res['report'].get('walkforward_efficiency')} "
              f"({res['report'].get('wfe_label')}) | verdict "
              f"{res['report'].get('verdict')} | hold-out exp Rs "
              f"{ho.get('expectancy_rs')} over {ho.get('round_trips')} RT "
              f"({ho.get('verdict')}) | hold-out confirmed: "
              f"{res['holdout_confirmed']}")
    print("  intraday reference (from prior workstreams, NOT re-run here): "
          "vwap_pullback baseline OOS -Rs 0.83/trade, 36 RT, 3 symbols, "
          "FAIL; vwap_pullback_relvol OOS +Rs 1.80/trade, 32 RT, "
          "hold-out NOT confirmed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

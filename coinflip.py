"""Coin-flip (random-baseline) test — the sixth check from the trading-bot
reel (cost filter, regime filter, coin-flip test, sensitivity test,
out-of-sample test, kill switch). The agent already had five of the six;
this is the missing one.

The question it answers: does the strategy's *entry selection* carry any
skill, or would random entries do just as well? A strategy that cannot
beat random entries has no edge in timing — whatever its rules claim.

Method (the reel's test, stated precisely)
------------------------------------------
For each strategy, replay the SAME walk-forward out-of-sample segments
the walk-forward harness uses (same bars, same folds, same hold-out
exclusion), and:

1. Real result: replay ``backtest_symbol`` over each OOS segment with
   the same two-pass sizing walkforward() uses (in-sample expectancy
   measured, then half-Kelly on the OOS leg when it is positive,
   fixed-fractional otherwise), and pool the round-trip P&Ls into the
   real OOS expectancy. This is the number the coin-flip distribution
   is compared against — not a re-derived one.
2. Random result: N simulations (default 200, ``--sims``). In each sim,
   for each OOS segment, draw exactly N entry bars uniformly at random
   from the segment's eligible bars, where N is the real strategy's
   OOS round-trip count in that segment (the frequency-matching rule)
   and eligible means ``len(eval_bars) >= strat.min_bars`` with the
   same session-local eval bars backtest_symbol uses intraday.
   Entries that fall while a position is already open are skipped
   (the real strategy cannot enter while flat either); the per-sim
   round-trip count is reported so the match can be checked.
3. Everything else is IDENTICAL to the real replay: the bracket
   geometry is sampled from the real strategy's own BUY-signal
   stop/target fractions pooled across the OOS segments (so a random
   trade risks and targets what the real strategy risks and targets);
   direction is a coin flip per entry intraday (50/50 long/short —
   the real intraday strategies can short) and long-only in delivery
   mode (the real delivery strategy cannot short); sizing is the same
   as the real OOS leg's — the fold's measured in-sample expectancy
   (half-Kelly when positive, fixed-fractional otherwise); exits are
   the same stop / target / signal / 15:15 square-off logic, with the
   signal exits taken from the real strategy's own precomputed signal
   series for the segment; both legs pay the same Indian cost model;
   cash starts at Rs 1,00,000 per segment; an open position at the
   segment end is marked at the last close, not sold. The ONLY
   difference between real and random is entry selection — timing and
   direction. That is the whole point of the test.
4. Verdict: the strategy "BEATS RANDOM" only if its real OOS
   expectancy exceeds the 95th percentile of the random distribution.
   Profitability is reported separately: a strategy can beat random
   and still lose money after costs (better than chance is not the
   same as an edge worth trading).

Honesty notes
-------------
* The random baseline is itself usually negative: costs eat
  ~Rs 100-300 per round trip in these windows, so random entries lose
  money on average. If the random mean is negative, the strategy must
  beat *that*, not zero. The report prints the random mean, so a
  "beats random" verdict can be read against it.
* Signal exits use the real strategy's own signals: a random long is
  exited when the real strategy would emit SELL, a random short is
  covered when it would emit BUY. Without this the random trades
  could not exit early at all, which would flatter the real strategy.
* If any OOS leg of the real replay sizes half-Kelly (IS expectancy
  positive in that fold), the random legs size on the SAME measured
  IS expectancy, so sizing is identical on every leg and cannot
  confound the entry comparison. The report states how many legs
  sized half-Kelly.
* The test is about entry skill only. It says nothing about the
  strategy's risk control (which is tested by the drawdown checks) or
  about whether the strategy should be traded (which needs OOS
  expectancy > 0 — the walk-forward verdict).

Usage:
    python agent.py coinflip --strategy sma_rsi
    python agent.py coinflip --strategy orb --symbols RELIANCE.NS,TCS.NS,INFY.NS
    python agent.py coinflip --strategy vwap_pullback --sims 1000 --seed 7
    python agent.py coinflip --strategy vwap_pullback_relvol
    python coinflip.py --strategy vwap_pullback --sims 200 --seed 42

System Python only (stdlib + backtest/risk/strategies/innovator).
"""

import argparse
import math
import random
import statistics
import sys
import time

import backtest
import risk
import strategies

DEFAULT_SYMBOLS = ["RELIANCE.NS", "TCS.NS", "INFY.NS"]
DEFAULT_SIMS = 200
DEFAULT_SEED = 42
START_CASH = backtest.START_CASH

# The relvol variant is a runtime-registered mutation (innovator.py):
# vwap_pullback with a relative-volume filter (entry-bar volume >= 1.5x
# the 20-bar average). It is reconstructed here from the same fixed
# parameters the innovator used — never re-tuned.
RELVOL_VARIANT = "vwap_pullback_relvol"
# Geometry fallback when a strategy fires no BUY signal in any OOS
# segment: stop 2% / target 3% (documented wherever it is used).
_FALLBACK_RISK_FRAC = 0.02
_FALLBACK_REWARD_FRAC = 0.03


def ensure_variant(name):
    """Register a known runtime variant so it can be coin-flip tested.

    Currently only ``vwap_pullback_relvol``: the innovator's
    relative-volume mutation, rebuilt from innovator._eval_relvol with
    the same fixed parameters (mult 1.5, window 20). Returns the
    Strategy, or None when ``name`` is not a known variant.
    """
    if name != RELVOL_VARIANT:
        return None
    if strategies.get_strategy(name) is not None:
        return strategies.get_strategy(name)
    import innovator
    parent = strategies.get_strategy("vwap_pullback")
    if parent is None:
        return None
    evaluate = innovator._eval_relvol(parent.evaluate, mult=1.5, window=20)
    return innovator._register_variant(
        name, "intraday",
        "innovator mutation: vwap_pullback + relative-volume filter "
        "(entry-bar volume >= 1.5x 20-bar average)",
        ["Uptrend only: price above VWAP and EMA20 above EMA50",
         "BUY the bounce after a pullback touches VWAP and closes back "
         "above it, on >= average volume",
         "RELATIVE-VOLUME FILTER: entry-bar volume >= 1.5x the 20-bar "
         "average, else the BUY is refused",
         "Stop below the pullback low / VWAP - 0.5x ATR; target 2R",
         "ADX regime gate when supplied in ctx; square off 15:15 IST"],
        evaluate, parent.min_bars,
        "vwap_pullback + relvol >= 1.5x filter (innovator mutation, "
        "fixed parameters mult 1.5 / window 20)")


# ---------------------------------------------------------------------------
# Data: same fetch and same OOS segmentation as backtest.walkforward()
# ---------------------------------------------------------------------------

def _fetch_window(strategy_name, symbols, days):
    """Fetch bars exactly as walkforward() does.

    Intraday: window clamped to 60d by the free API. Daily: the fetch
    is raised to 730d so the 180d IS + 90d OOS folds fit after the
    60-bar hold-out is reserved. Returns (bars_by_symbol, errors,
    window_info)."""
    strat = strategies.get_strategy(strategy_name)
    intraday = strat.mode == "intraday"
    interval = "5m" if intraday else "1d"
    fetch_days = days
    note = ""
    if intraday:
        if days > 60:
            note = (f"intraday bars are limited to ~60 days by the free "
                    f"Yahoo API — window clamped from {days}d to 60d")
            fetch_days = 60
    else:
        if days < backtest.WF_FETCH_DAYS_DAILY:
            note = (f"fetch window raised from {days}d to "
                    f"{backtest.WF_FETCH_DAYS_DAILY}d so the "
                    f"{backtest.WF_IS_DAYS}d IS + "
                    f"{backtest.WF_OOS_DAYS}d OOS folds fit after the "
                    f"{backtest.WF_HOLDOUT_DAYS}-bar hold-out is reserved")
            fetch_days = backtest.WF_FETCH_DAYS_DAILY
    bars_by_symbol, errors = {}, []
    for symbol in symbols:
        try:
            if intraday:
                bars = backtest._fetch_bars(symbol, fetch_days, interval)
            else:
                try:
                    bars = backtest._fetch_yahoo_bars(symbol, fetch_days,
                                                      interval)
                except RuntimeError:
                    bars = backtest._fetch_bars(symbol,
                                                min(fetch_days, 365),
                                                interval)
            bars_by_symbol[symbol] = bars
        except RuntimeError as exc:
            errors.append(f"{symbol}: {exc}")
    return bars_by_symbol, errors, {
        "days_requested": days, "days_fetched": fetch_days,
        "interval": interval, "note": note or "as requested"}


def _fold_segments(bars_by_symbol, intraday):
    """Reconstruct walkforward()'s OOS segments from the fetched bars.

    Same constants, same fold-start arithmetic, same hold-out
    exclusion — so the coin-flip test runs on exactly the segments
    the walk-forward verdict was computed on. Returns a list of folds:
    {"fold", "is_range", "oos_range",
     "segments": {symbol: (is_bars, oos_bars)}}. The hold-out is never
    included (it stays untouched, as in walkforward)."""
    symbols = sorted(bars_by_symbol)
    folds = []
    if intraday:
        sessions = sorted({backtest._bar_date(b) for s in symbols
                           for b in bars_by_symbol[s]})
        wf = sessions[:-backtest.WF_HOLDOUT_SESSIONS]
        is_n = backtest.WF_IS_SESSIONS
        oos_n = backtest.WF_OOS_SESSIONS
        step_n = backtest.WF_STEP_SESSIONS
        min_oos = backtest.WF_MIN_OOS_SESSIONS

        def _slice(bars, wanted):
            w = set(wanted)
            return [b for b in bars if backtest._bar_date(b) in w]

        start = 0
        while True:
            is_end = start + is_n
            if is_end > len(wf):
                break
            oos_avail = min(oos_n, len(wf) - is_end)
            if oos_avail < min_oos:
                break
            oos_end = is_end + oos_avail
            folds.append({
                "fold": len(folds) + 1,
                "is_range": f"{wf[start]} → {wf[is_end - 1]}",
                "oos_range": f"{wf[is_end]} → {wf[oos_end - 1]}",
                "segments": {s: (_slice(bars_by_symbol[s], wf[start:is_end]),
                                 _slice(bars_by_symbol[s],
                                        wf[is_end:oos_end]))
                             for s in symbols}})
            start += step_n
    else:
        wf_len = min(len(bars_by_symbol[s]) for s in symbols)
        holdout_n = backtest.WF_HOLDOUT_DAYS
        is_n = backtest.WF_IS_DAYS
        oos_n = backtest.WF_OOS_DAYS
        step_n = backtest.WF_STEP_DAYS
        min_oos = backtest.WF_MIN_OOS_BARS
        first = bars_by_symbol[symbols[0]]
        start = 0
        while True:
            is_end = start + is_n
            if is_end > wf_len - holdout_n:
                break
            oos_avail = min(oos_n, wf_len - holdout_n - is_end)
            if oos_avail < min_oos:
                break
            oos_end = is_end + oos_avail
            folds.append({
                "fold": len(folds) + 1,
                "is_range": (f"{backtest._bar_date(first[start])} → "
                             f"{backtest._bar_date(first[is_end - 1])}"),
                "oos_range": (f"{backtest._bar_date(first[is_end])} → "
                              f"{backtest._bar_date(first[oos_end - 1])}"),
                "segments": {s: (bars_by_symbol[s][start:is_end],
                                 bars_by_symbol[s][is_end:oos_end])
                             for s in symbols}})
            start += step_n
    return folds


# ---------------------------------------------------------------------------
# Signal series + bracket geometry (computed once per segment, reused
# across all simulations — the signals are deterministic given the bars)
# ---------------------------------------------------------------------------

def _signal_series(strategy_name, symbol, bars):
    """Per-bar real-strategy signals for one replayed segment, plus the
    bracket geometry of its BUY signals.

    Mirrors backtest_symbol's evaluation exactly: session-local eval
    bars intraday (VWAP resets daily), full prefix bars for delivery,
    and ADX(14) computed causally from the segment's own bars and
    passed as ctx['adx14'] (the regime proxy for intraday). Returns
    (signals, geometry) where signals[i] is (action, stop, target) for
    bar i and geometry is {'risk_fracs': [...], 'reward_fracs': [...]}
    — the stop/target distances as fractions of entry price, pooled
    from every BUY signal in the segment."""
    strat = strategies.get_strategy(strategy_name)
    intraday = strat.mode == "intraday"
    adx = backtest._adx_series(bars, 14)
    signals = []
    risk_fracs, reward_fracs = [], []
    session_bars, session_date = [], None
    for i, bar in enumerate(bars):
        price = bar["close"]
        if intraday:
            d = backtest._bar_date(bar)
            if d != session_date:
                session_date, session_bars = d, []
            session_bars.append(bar)
            eval_bars = session_bars
        else:
            eval_bars = bars[:i + 1]
        ctx = {"symbol": symbol}
        v = adx[i] if i < len(adx) else None
        if v is not None:
            ctx["adx14"] = round(float(v), 2)
        sig = strat.evaluate(eval_bars, ctx)
        signals.append((sig.action, sig.stop, sig.target))
        if (sig.action == "BUY" and sig.stop is not None
                and sig.target is not None):
            rf = (price - float(sig.stop)) / price
            wf = (float(sig.target) - price) / price
            if 0 < rf < 1 and wf > 0:
                risk_fracs.append(round(rf, 4))
                reward_fracs.append(round(wf, 4))
    return signals, {"risk_fracs": risk_fracs, "reward_fracs": reward_fracs}


def _eligible_indices(strategy_name, bars, intraday):
    """Bar indices where an entry is allowed: len(eval_bars) >=
    strat.min_bars, with the same session-local eval bars intraday."""
    strat = strategies.get_strategy(strategy_name)
    elig = []
    session_bars, session_date = [], None
    for i, bar in enumerate(bars):
        if intraday:
            d = backtest._bar_date(bar)
            if d != session_date:
                session_date, session_bars = d, []
            session_bars.append(bar)
            n_eval = len(session_bars)
        else:
            n_eval = i + 1
        if n_eval >= strat.min_bars:
            elig.append(i)
    return elig


# ---------------------------------------------------------------------------
# Random replay — same lifecycle as backtest_symbol, random entries only
# ---------------------------------------------------------------------------

def _replay_random_segment(strategy_name, symbol, bars, signals,
                           entry_indices, rng, geometry, mode,
                           expectancy=None):
    """One random-entry replay of one OOS segment.

    Entry timing (the drawn indices) and direction (coin flip) are
    random; everything else mirrors backtest_symbol: bracket geometry
    sampled from the real strategy's own BUY-signal fractions, the
    SAME sizing as the real OOS leg (``expectancy`` is the fold's
    measured in-sample expectancy — half-Kelly when it is positive,
    fixed-fractional otherwise — so sizing cannot confound the
    comparison), stop / target / signal / 15:15 square-off exits, the
    Indian cost model on both legs, Rs 1,00,000 cash per segment, open
    position marked at the last close. Returns the same shape of result
    as a backtest_symbol replay needs: round-trip P&Ls, risks, final
    value, entries placed/skipped, total costs, sizing method used."""
    strat = strategies.get_strategy(strategy_name)
    intraday = mode == "intraday"
    risk_fracs = geometry["risk_fracs"] or [_FALLBACK_RISK_FRAC]
    reward_fracs = geometry["reward_fracs"] or [_FALLBACK_REWARD_FRAC]
    entry_set = set(entry_indices)
    cash = START_CASH
    shares, avg_cost = 0, 0.0
    entry_stop, entry_target, entry_risk_rs = None, None, None
    entry_buy_cost = 0.0
    short_shares, short_avg_cost = 0, 0.0
    short_stop, short_target, short_risk_rs = None, None, None
    short_entry_sell_cost = 0.0
    round_trips, risks = [], []
    total_costs = 0.0
    n_entries, n_skipped = 0, 0
    sizing_method = "fixed-fractional"
    session_bars, session_date = [], None

    for i, bar in enumerate(bars):
        price = bar["close"]
        if intraday:
            d = backtest._bar_date(bar)
            if d != session_date:
                session_date, session_bars = d, []
            session_bars.append(bar)
            eval_bars = session_bars
        else:
            eval_bars = bars[:i + 1]
        action = signals[i][0]
        exited_this_bar = False

        # --- exits first: stop / target / signal / square-off ----------
        if shares:
            exited, exit_price = False, None
            if (intraday and backtest._bar_hhmm(bar)
                    and backtest._bar_hhmm(bar) >= "15:15"):
                exited, exit_price = True, bar["open"]
            elif entry_stop is not None and bar["low"] <= entry_stop:
                exited, exit_price = True, entry_stop
            elif entry_target is not None and bar["high"] >= entry_target:
                exited, exit_price = True, entry_target
            if exited:
                exited_this_bar = True
                sell_cost = risk.indian_costs(shares * exit_price,
                                              side="sell",
                                              mode=mode)["total"]
                total_costs += sell_cost
                pnl_after = ((exit_price - avg_cost) * shares
                             - entry_buy_cost - sell_cost)
                round_trips.append(round(pnl_after, 2))
                risks.append(entry_risk_rs)
                cash += shares * exit_price - sell_cost
                shares = 0
            elif action == "SELL":
                exited_this_bar = True
                sell_cost = risk.indian_costs(shares * price, side="sell",
                                              mode=mode)["total"]
                total_costs += sell_cost
                pnl_after = ((price - avg_cost) * shares
                             - entry_buy_cost - sell_cost)
                round_trips.append(round(pnl_after, 2))
                risks.append(entry_risk_rs)
                cash += shares * price - sell_cost
                shares = 0
        elif short_shares:
            exited, exit_price = False, None
            if (intraday and backtest._bar_hhmm(bar)
                    and backtest._bar_hhmm(bar) >= "15:15"):
                exited, exit_price = True, bar["open"]
            elif short_stop is not None and bar["high"] >= short_stop:
                exited, exit_price = True, short_stop
            elif short_target is not None and bar["low"] <= short_target:
                exited, exit_price = True, short_target
            if exited:
                exited_this_bar = True
                cover_cost = risk.indian_costs(short_shares * exit_price,
                                               side="buy",
                                               mode=mode)["total"]
                total_costs += cover_cost
                pnl_after = ((short_avg_cost - exit_price) * short_shares
                             - short_entry_sell_cost - cover_cost)
                round_trips.append(round(pnl_after, 2))
                risks.append(short_risk_rs)
                cash -= short_shares * exit_price + cover_cost
                short_shares = 0
            elif action == "BUY":
                exited_this_bar = True
                cover_cost = risk.indian_costs(short_shares * price,
                                               side="buy",
                                               mode=mode)["total"]
                total_costs += cover_cost
                pnl_after = ((short_avg_cost - price) * short_shares
                             - short_entry_sell_cost - cover_cost)
                round_trips.append(round(pnl_after, 2))
                risks.append(short_risk_rs)
                cash -= short_shares * price + cover_cost
                short_shares = 0

        # --- entries: only from the drawn indices, never on an exit bar --
        if (not shares and not short_shares and not exited_this_bar
                and len(eval_bars) >= strat.min_bars
                and i in entry_set):
            is_short = intraday and rng.random() >= 0.5
            rf = rng.choice(risk_fracs)
            wf = rng.choice(reward_fracs)
            equity_now = cash
            if is_short:
                stop = round(price * (1 + rf), 2)
                target = round(price * (1 - wf), 2)
                qty, sizing_method = risk.sizing_for_strategy(
                    equity_now, price, stop, expectancy=expectancy)
                cap_qty = int(0.25 * equity_now // price)
                qty = min(qty, cap_qty)
                if qty < 1:
                    n_skipped += 1
                    continue
                sell_cost = risk.indian_costs(qty * price, side="sell",
                                              mode=mode)["total"]
                total_costs += sell_cost
                short_avg_cost, short_shares = price, qty
                short_stop, short_target = stop, target
                short_risk_rs = (
                    round(qty * (stop - price), 2)
                    if sizing_method == "half-kelly"
                    else round(0.005 * equity_now, 2))
                short_entry_sell_cost = sell_cost
                cash += qty * price - sell_cost
                n_entries += 1
            else:
                stop = round(price * (1 - rf), 2)
                target = round(price * (1 + wf), 2)
                if stop >= price:
                    n_skipped += 1
                    continue
                qty, sizing_method = risk.sizing_for_strategy(
                    equity_now, price, stop, expectancy=expectancy)
                cap_qty = int(0.25 * equity_now // price)
                qty = min(qty, cap_qty)
                if qty < 1:
                    n_skipped += 1
                    continue
                buy_cost = risk.indian_costs(qty * price, side="buy",
                                             mode=mode)["total"]
                if qty * price + buy_cost > cash:
                    n_skipped += 1
                    continue
                total_costs += buy_cost
                avg_cost, shares = price, qty
                entry_stop, entry_target = stop, target
                entry_risk_rs = (
                    round(qty * (price - stop), 2)
                    if sizing_method == "half-kelly"
                    else round(0.005 * equity_now, 2))
                entry_buy_cost = buy_cost
                cash -= qty * price + buy_cost
                n_entries += 1
        elif i in entry_set and (shares or short_shares or exited_this_bar):
            # A drawn entry that could not be placed (position already
            # open, or this bar exited a position) — counted, not hidden.
            n_skipped += 1

    final_value = (cash + shares * bars[-1]["close"]
                   - short_shares * bars[-1]["close"])
    return {
        "round_trip_pnls": round_trips,
        "risks_rs": risks,
        "final_value": round(final_value, 2),
        "n_entries": n_entries,
        "n_skipped": n_skipped,
        "total_costs_rs": round(total_costs, 2),
        "sizing": sizing_method,
    }


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def _percentile(sorted_vals, q):
    """q-th percentile (0..1) by linear interpolation, or None."""
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = q * (len(sorted_vals) - 1)
    lo, hi = math.floor(pos), math.ceil(pos)
    if lo == hi:
        return float(sorted_vals[int(pos)])
    return float(sorted_vals[lo] * (hi - pos)
                 + sorted_vals[hi] * (pos - lo))


def coinflip(strategy, symbols, sims=DEFAULT_SIMS, seed=DEFAULT_SEED,
             days=270):
    """Run the coin-flip test for one strategy. Returns a report dict.

    ``strategy`` must be a return strategy (delivery/intraday); the
    Graham screen has no returns to test. ``symbols`` is the symbol
    list. ``sims`` random simulations, ``seed`` fixed for
    reproducibility (each sim draws its own stream from the master
    seed). Raises KeyError / ValueError / RuntimeError on bad input
    or insufficient history."""
    ensure_variant(strategy)
    strat = strategies.get_strategy(strategy)
    if strat is None:
        raise KeyError(f"unknown strategy: {strategy} "
                       f"(registered: {sorted(strategies.STRATEGIES)})")
    if strat.mode == "value":
        raise ValueError("coinflip needs a return strategy; "
                         "graham_value is a point-in-time screen, not a "
                         "backtestable return series")
    symbols = list(symbols)
    t0 = time.time()
    bars_by_symbol, errors, window = _fetch_window(strategy, symbols, days)
    ok_symbols = [s for s in symbols if s in bars_by_symbol]
    if not ok_symbols:
        raise RuntimeError("no symbol fetched any bars: "
                           + "; ".join(errors))
    intraday = strat.mode == "intraday"
    folds = _fold_segments(bars_by_symbol, intraday)
    if not folds:
        raise RuntimeError("insufficient history for walk-forward OOS "
                           "segments — need a full IS + OOS fold before "
                           "the hold-out")

    # --- real OOS result (two-pass sizing, exactly as walkforward) -------
    real_pnls = []
    segment_data = []
    half_kelly_legs = 0
    geometry_pool = {"risk_fracs": [], "reward_fracs": []}
    for fold in folds:
        for symbol in ok_symbols:
            is_bars, oos_bars = fold["segments"][symbol]
            if len(is_bars) < 10 or len(oos_bars) < 5:
                continue
            is_m = backtest.backtest_symbol(strategy, symbol, is_bars)
            is_exp = backtest._expectancy_stats(is_m["round_trip_pnls"])
            oos_m = backtest.backtest_symbol(strategy, symbol, oos_bars,
                                            expectancy=is_exp)
            if oos_m["sizing"] == "half-kelly":
                half_kelly_legs += 1
            real_pnls.extend(oos_m["round_trip_pnls"])
            signals, geom = _signal_series(strategy, symbol, oos_bars)
            geometry_pool["risk_fracs"].extend(geom["risk_fracs"])
            geometry_pool["reward_fracs"].extend(geom["reward_fracs"])
            segment_data.append({
                "fold": fold["fold"], "symbol": symbol,
                "is_range": fold["is_range"],
                "oos_range": fold["oos_range"],
                "oos_bars": oos_bars, "signals": signals,
                "eligible": _eligible_indices(strategy, oos_bars, intraday),
                "n_target": oos_m["round_trips"],
                "real_sizing": oos_m["sizing"],
                # The fold's measured IS expectancy: the real OOS leg
                # sizes on it (half-Kelly when positive), and the random
                # legs size on the SAME expectancy, so sizing cannot
                # confound the entry comparison.
                "is_expectancy": is_exp,
            })
    real_rt = len(real_pnls)
    real_exp = (round(sum(real_pnls) / real_rt, 2) if real_rt else None)
    geometry_fallback = not geometry_pool["risk_fracs"]
    if geometry_fallback:
        geometry_pool = {"risk_fracs": [_FALLBACK_RISK_FRAC],
                         "reward_fracs": [_FALLBACK_REWARD_FRAC]}

    # --- random simulations -------------------------------------------------
    sim_exps, sim_rts = [], []
    sim_skipped_total = 0
    rng_master = random.Random(seed)
    for _ in range(sims):
        rng = random.Random(rng_master.random())
        sim_pnls = []
        for seg in segment_data:
            n_target = seg["n_target"]
            elig = seg["eligible"]
            if n_target <= 0 or not elig:
                continue
            k = min(n_target, len(elig))
            entry_idx = rng.sample(elig, k)
            res = _replay_random_segment(
                strategy, seg["symbol"], seg["oos_bars"], seg["signals"],
                entry_idx, rng, geometry_pool, strat.mode,
                expectancy=seg["is_expectancy"])
            sim_pnls.extend(res["round_trip_pnls"])
            sim_skipped_total += res["n_skipped"]
        if sim_pnls:
            sim_exps.append(round(sum(sim_pnls) / len(sim_pnls), 2))
            sim_rts.append(len(sim_pnls))
    sim_exps_sorted = sorted(sim_exps)
    p95 = _percentile(sim_exps_sorted, 0.95)
    p5 = _percentile(sim_exps_sorted, 0.05)
    n_beating = (sum(1 for e in sim_exps if real_exp is not None
                     and e > real_exp) if sim_exps else 0)
    beats_random = (real_exp is not None and p95 is not None
                    and real_exp > p95)

    return {
        "strategy": strategy, "mode": strat.mode,
        "symbols": ok_symbols, "window": window,
        "errors": errors,
        "folds": [{"fold": f["fold"], "is_range": f["is_range"],
                   "oos_range": f["oos_range"]} for f in folds],
        "sims": sims, "seed": seed,
        "real": {"oos_expectancy_rs": real_exp,
                 "oos_round_trips": real_rt,
                 "oos_segments": len(segment_data)},
        "geometry": {
            "n_buy_signals": len(geometry_pool["risk_fracs"])
                             if not geometry_fallback else 0,
            "median_risk_frac": (
                round(statistics.median(geometry_pool["risk_fracs"]), 4)
                if geometry_pool["risk_fracs"] else None),
            "median_reward_frac": (
                round(statistics.median(geometry_pool["reward_fracs"]), 4)
                if geometry_pool["reward_fracs"] else None),
            "fallback_used": geometry_fallback,
        },
        "random": {
            "n_sims": len(sim_exps),
            "n_sims_no_trades": sims - len(sim_exps),
            "mean_expectancy_rs": (round(statistics.mean(sim_exps), 2)
                                   if sim_exps else None),
            "median_expectancy_rs": (round(statistics.median(sim_exps), 2)
                                     if sim_exps else None),
            "stdev_expectancy_rs": (round(statistics.stdev(sim_exps), 2)
                                    if len(sim_exps) > 1 else None),
            "p5_expectancy_rs": (round(p5, 2) if p5 is not None else None),
            "p95_expectancy_rs": (round(p95, 2) if p95 is not None else None),
            "min_expectancy_rs": (min(sim_exps) if sim_exps else None),
            "max_expectancy_rs": (max(sim_exps) if sim_exps else None),
            "pct_sims_beating_real": (
                round(100.0 * n_beating / len(sim_exps), 1)
                if sim_exps else None),
            "pct_sims_positive": (
                round(100.0 * sum(1 for e in sim_exps if e > 0)
                      / len(sim_exps), 1) if sim_exps else None),
            "mean_round_trips_per_sim": (
                round(statistics.mean(sim_rts), 1) if sim_rts else None),
            "median_round_trips_per_sim": (
                statistics.median(sim_rts) if sim_rts else None),
            "skipped_entries_total": sim_skipped_total,
        },
        "sizing": {
            # The real OOS legs and the random legs size identically:
            # both use the fold's measured in-sample expectancy
            # (half-Kelly when it is positive, fixed-fractional
            # otherwise), so sizing cannot confound the entry test.
            "half_kelly_legs": half_kelly_legs,
            "total_legs": len(segment_data),
            "note": (f"{half_kelly_legs}/{len(segment_data)} OOS legs "
                     "sized half-Kelly (IS expectancy positive in those "
                     "folds); the rest fixed-fractional. Real and random "
                     "legs use the same sizing on every leg."),
        },
        "verdict": "BEATS RANDOM" if beats_random else "DOES NOT BEAT RANDOM",
        "profitable_after_costs": bool(real_exp is not None and real_exp > 0),
        "runtime_s": round(time.time() - t0, 1),
    }


# ---------------------------------------------------------------------------
# Reporting + CLI
# ---------------------------------------------------------------------------

def _fmt(value, fmt="{:.2f}"):
    if value is None:
        return "n/a"
    try:
        return fmt.format(value)
    except (ValueError, TypeError):
        return str(value)


def _print_report(report):
    r = report["random"]
    print(f"\n=== coin-flip test: {report['strategy']} "
          f"(mode: {report['mode']}) ===")
    w = report["window"]
    print(f"fetched: {w['days_fetched']}d (requested {w['days_requested']}d), "
          f"interval {w['interval']} — {w['note']}")
    print(f"symbols: {', '.join(report['symbols'])} | "
          f"OOS segments: {report['real']['oos_segments']} "
          f"({len(report['folds'])} folds) | "
          f"sims: {report['sims']} | seed: {report['seed']} | "
          f"runtime: {report['runtime_s']}s")
    print("method: random entries drawn uniformly per OOS segment "
          f"(N = the real strategy's OOS round trips in that segment); "
          "bracket geometry sampled from the real strategy's own "
          "BUY-signal stop/target fractions; direction a coin flip "
          "intraday, long-only in delivery; same sizing, exits, costs "
          "and cash as the real replay. Only entry selection differs.")
    g = report["geometry"]
    if g["fallback_used"]:
        print("geometry: FALLBACK — no BUY signal in any OOS segment, so "
              f"random brackets used stop 2% / target 3% "
              f"({_FALLBACK_RISK_FRAC:.0%} / {_FALLBACK_REWARD_FRAC:.0%})")
    else:
        print(f"geometry: {g['n_buy_signals']} real BUY signals pooled | "
              f"median stop distance {g['median_risk_frac']:.2%} of price | "
              f"median target distance {g['median_reward_frac']:.2%} of price")
    print(f"\nreal OOS expectancy: Rs {report['real']['oos_expectancy_rs']} "
          f"over {report['real']['oos_round_trips']} round trips")
    print(f"random distribution ({r['n_sims']} sims with trades, "
          f"{r['n_sims_no_trades']} with no trades):")
    print(f"  mean Rs {r['mean_expectancy_rs']} | median Rs "
          f"{r['median_expectancy_rs']} | stdev Rs {r['stdev_expectancy_rs']} | "
          f"p5 Rs {r['p5_expectancy_rs']} | p95 Rs {r['p95_expectancy_rs']} | "
          f"range Rs {r['min_expectancy_rs']} .. Rs {r['max_expectancy_rs']}")
    print(f"  {r['pct_sims_beating_real']}% of random sims beat the real "
          f"strategy | {r['pct_sims_positive']}% of random sims were "
          f"positive at all")
    print(f"  mean round trips per sim: {r['mean_round_trips_per_sim']} "
          f"(real: {report['real']['oos_round_trips']}) | median "
          f"{r['median_round_trips_per_sim']} | skipped entries (drawn "
          f"while a position was open): {r['skipped_entries_total']}")
    if report["sizing"]["half_kelly_legs"]:
        print(f"sizing: {report['sizing']['note']}")
    print(f"\nVERDICT: {report['verdict']} "
          f"(real Rs {report['real']['oos_expectancy_rs']} vs random p95 "
          f"Rs {r['p95_expectancy_rs']})")
    print(f"profitable after costs: "
          f"{'yes' if report['profitable_after_costs'] else 'no'} — "
          f"beating random is not the same as making money.")
    for e in report["errors"]:
        print(f"[ERROR] {e}")


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Coin-flip (random-baseline) test: does the strategy "
                    "beat random entries on the same walk-forward OOS "
                    "segments? Only entry selection differs.")
    ap.add_argument("--strategy", default="sma_rsi",
                    help="strategy name (vwap_pullback_relvol is "
                         "reconstructed from the innovator's fixed "
                         "parameters)")
    ap.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS),
                    help="comma-separated, e.g. RELIANCE.NS,TCS.NS")
    ap.add_argument("--sims", type=int, default=DEFAULT_SIMS,
                    help=f"random simulations (default {DEFAULT_SIMS})")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED,
                    help=f"RNG seed, fixed for reproducibility "
                         f"(default {DEFAULT_SEED})")
    ap.add_argument("--days", type=int, default=270,
                    help="window requested (daily fetch is raised to 730d "
                         "so the folds fit; intraday clamped to 60d)")
    args = ap.parse_args(argv)
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    if args.strategy.startswith("researched_"):
        loaded, load_errors = backtest._load_researched_strategies()
        if loaded:
            print(f"researched strategies re-registered from agent.db: "
                  f"{', '.join(loaded)}")
        for e in load_errors:
            print(f"[NOTE] researched strategies: {e}")
    if args.sims < 1:
        print("[FAIL] --sims must be >= 1")
        return 2
    try:
        report = coinflip(args.strategy, symbols, sims=args.sims,
                          seed=args.seed, days=args.days)
    except (KeyError, ValueError, RuntimeError) as exc:
        print(f"[FAIL] {exc}")
        return 2
    _print_report(report)
    return 0 if report["verdict"] == "BEATS RANDOM" else 1


# ---------------------------------------------------------------------------
# Self-test (no network): synthetic bars, determinism, percentiles
# ---------------------------------------------------------------------------

def _synthetic_bars(n=300, seed=123):
    """Fake daily OHLCV bars (random walk around Rs 1,000) for the
    self-test — no network, no Yahoo."""
    rng = random.Random(seed)
    bars, price = [], 1000.0
    for i in range(n):
        price *= 1 + rng.gauss(0, 0.01)
        o = price * (1 + rng.gauss(0, 0.002))
        h = max(o, price) * (1 + abs(rng.gauss(0, 0.002)))
        l = min(o, price) * (1 - abs(rng.gauss(0, 0.002)))
        bars.append({"time": f"2026-01-{(i % 28) + 1:02d}",
                     "open": round(o, 2), "high": round(h, 2),
                     "low": round(l, 2), "close": round(price, 2),
                     "volume": 100000 + rng.randint(0, 50000)})
    return bars


def self_test():
    """Determinism + replay sanity on synthetic bars. Returns
    (passed, failed)."""
    passed, failed = [], []

    def check(name, cond):
        (passed if cond else failed).append(name)

    # Percentiles: hand-computed on [0..100].
    vals = sorted(range(0, 101))
    check("p95 of 0..100 is 95", _percentile(vals, 0.95) == 95.0)
    check("p5 of 0..100 is 5", _percentile(vals, 0.05) == 5.0)
    check("percentile empty -> None", _percentile([], 0.95) is None)
    check("percentile single -> itself",
          _percentile([7.5], 0.95) == 7.5)

    bars = _synthetic_bars()
    signals, geom = _signal_series("sma_rsi", "TEST.NS", bars)
    check("signal series length == bars", len(signals) == len(bars))
    check("geometry lists are paired",
          len(geom["risk_fracs"]) == len(geom["reward_fracs"]))
    check("geometry fractions sane",
          all(0 < r < 1 for r in geom["risk_fracs"])
          and all(w > 0 for w in geom["reward_fracs"]))

    elig = _eligible_indices("sma_rsi", bars, intraday=False)
    check("eligible bars start at min_bars",
          elig and elig[0] == strategies.get_strategy("sma_rsi").min_bars - 1)
    check("eligible bars are all >= min_bars",
          all(i + 1 >= strategies.get_strategy("sma_rsi").min_bars
              for i in elig))

    # Random replay: same seed -> identical P&Ls (reproducibility).
    rng1 = random.Random(7)
    rng2 = random.Random(7)
    geom_pool = {"risk_fracs": geom["risk_fracs"] or [0.02],
                 "reward_fracs": geom["reward_fracs"] or [0.03]}
    entry_idx = rng1.sample(elig, 10)
    r1 = _replay_random_segment("sma_rsi", "TEST.NS", bars, signals,
                                entry_idx, rng1, geom_pool, "delivery")
    r2 = _replay_random_segment("sma_rsi", "TEST.NS", bars, signals,
                                entry_idx, rng2, geom_pool, "delivery")
    check("same seed -> identical round-trip P&Ls",
          r1["round_trip_pnls"] == r2["round_trip_pnls"])
    check("replay returns finite P&Ls",
          all(math.isfinite(p) for p in r1["round_trip_pnls"]))
    check("replay entries placed", r1["n_entries"] > 0)
    check("replay final value finite",
          math.isfinite(r1["final_value"]) and r1["final_value"] > 0)

    # Empty geometry -> fallback fractions, no crash.
    r3 = _replay_random_segment(
        "sma_rsi", "TEST.NS", bars, signals, entry_idx[:3],
        random.Random(1), {"risk_fracs": [], "reward_fracs": []},
        "delivery")
    check("empty geometry falls back without crashing",
          math.isfinite(r3["final_value"]))

    # Fold segmentation on synthetic bars: 400 bars hold a full 90-bar
    # OOS in fold 1 (180 IS + 90 OOS + 60 hold-out = 330 <= 400).
    bars400 = _synthetic_bars(n=400, seed=124)
    fake = {"A.NS": bars400, "B.NS": bars400, "C.NS": bars400}
    folds = _fold_segments(fake, intraday=False)
    check("daily folds exist on 400 bars", len(folds) >= 1)
    check("first fold OOS segment is 90 bars",
          len(folds[0]["segments"]["A.NS"][1]) == 90)

    # Variant reconstruction uses the innovator's fixed parameters.
    v = ensure_variant("vwap_pullback_relvol")
    check("relvol variant reconstructs",
          v is not None and v.name == "vwap_pullback_relvol"
          and v.mode == "intraday")
    check("unknown variant -> None",
          ensure_variant("not_a_variant") is None)

    print(f"coinflip self-test: {len(passed)} passed, {len(failed)} failed")
    for name in failed:
        print(f"  FAILED: {name}")
    return len(passed), len(failed)


if __name__ == "__main__":
    if "--self-test" in (sys.argv or []):
        _, failed = self_test()
        sys.exit(1 if failed else 0)
    sys.exit(main())

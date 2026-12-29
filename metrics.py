"""Risk/return metrics over an equity curve and per-trade P&L — pure functions.

Paper trading only. Every function here is pure: it takes an equity curve
(list of portfolio values, oldest first) and/or a list of per-trade P&L
in rupees, plus risk per trade in rupees, and returns a number or None.

Honesty rule: every function returns None on empty or insufficient data
instead of fabricating a number. A metric that cannot be computed (too
few bars, no losing trades for profit factor, zero volatility for Sharpe,
non-positive starting equity for CAGR) is None, and callers must print
it as "n/a" with the reason — never as 0.

Definitions
-----------
* Sharpe (annualised): mean(daily returns) / std(daily returns) * sqrt(252).
  Risk-free rate is 0. Uses the sample standard deviation (ddof=1).
* Sortino (annualised): mean(returns) / std(returns < 0) * sqrt(252).
  Only downside returns enter the denominator.
* CAGR: (final / initial) ** (1 / years) - 1. ``years`` is supplied by the
  caller (trading days / 252 for daily bars, sessions / 252 intraday).
* Calmar: CAGR / max drawdown (both as fractions). None when max
  drawdown is 0 or CAGR is None.
* Profit factor: gross profit / gross loss over round-trip P&Ls. None
  when there are no trades, no losing trades (would be infinite), or no
  gross profit.
* Max drawdown: largest peak-to-trough fall as a fraction of the peak,
  plus the drawdown duration — the longest underwater stretch in bars,
  i.e. the most bars between a new peak and the recovery back to it
  (a stretch still underwater at the end of the curve counts).
* Expectancy: mean P&L per round trip in Rs, and in R (P&L / risk Rs
  per trade, averaged).

Run the self-test: ``python metrics.py``
"""

import math
import statistics

TRADING_DAYS_PER_YEAR = 252


def _clean_equity(equity):
    """Equity as a list of positive floats, or None if unusable."""
    if not equity:
        return None
    try:
        vals = [float(v) for v in equity]
    except (TypeError, ValueError):
        return None
    if len(vals) < 2 or any(v <= 0 for v in vals):
        return None
    return vals


def daily_returns(equity):
    """Per-bar simple returns, or None when the curve is unusable."""
    vals = _clean_equity(equity)
    if vals is None:
        return None
    return [vals[i] / vals[i - 1] - 1.0 for i in range(1, len(vals))]


def sharpe_ratio(equity, periods_per_year=TRADING_DAYS_PER_YEAR):
    """Annualised Sharpe ratio (risk-free 0), or None.

    Needs at least 2 returns and non-zero volatility. ``periods_per_year``
    is 252 for daily bars (5-minute bars: 252 * 78).
    """
    rets = daily_returns(equity)
    if rets is None or len(rets) < 2:
        return None
    try:
        sd = statistics.stdev(rets)
    except statistics.StatisticsError:
        return None
    if sd == 0:
        return None
    return statistics.mean(rets) / sd * math.sqrt(periods_per_year)


def sortino_ratio(equity, periods_per_year=TRADING_DAYS_PER_YEAR):
    """Annualised Sortino ratio (risk-free 0), or None.

    Denominator is the standard deviation of negative returns only.
    None when there are fewer than 2 downside returns or their
    deviation is 0 (e.g. a curve that never falls — no downside risk
    was observed, so no Sortino can be computed).
    """
    rets = daily_returns(equity)
    if rets is None or len(rets) < 2:
        return None
    downside = [r for r in rets if r < 0]
    if len(downside) < 2:
        return None
    try:
        dd = statistics.stdev(downside)
    except statistics.StatisticsError:
        return None
    if dd == 0:
        return None
    return statistics.mean(rets) / dd * math.sqrt(periods_per_year)


def cagr(equity, years):
    """Compound annual growth rate as a fraction, or None.

    Needs a usable curve and years > 0.
    """
    vals = _clean_equity(equity)
    if vals is None:
        return None
    try:
        years = float(years)
    except (TypeError, ValueError):
        return None
    if years <= 0:
        return None
    return (vals[-1] / vals[0]) ** (1.0 / years) - 1.0


def max_drawdown(equity):
    """(max drawdown as a fraction, longest underwater stretch in bars).

    Returns (None, None) when the curve is unusable. The duration is the
    longest run of bars from a peak until the equity recovers to that
    peak; a run still underwater at the end of the curve counts up to
    the last bar.
    """
    vals = _clean_equity(equity)
    if vals is None:
        return None, None
    peak = vals[0]
    peak_idx = 0
    max_dd = 0.0
    longest = 0
    for i, v in enumerate(vals):
        if v > peak:
            peak, peak_idx = v, i
        dd = (peak - v) / peak if peak else 0.0
        if dd > max_dd:
            max_dd = dd
        if v < peak:
            longest = max(longest, i - peak_idx)
    return max_dd, longest


def max_drawdown_duration(equity):
    """Longest underwater stretch in bars, or None if unusable."""
    return max_drawdown(equity)[1]


def profit_factor(pnls):
    """Gross profit / gross loss over round-trip P&Ls (Rs), or None.

    None when there are no trades, when there is no gross profit, or
    when there are no losing trades (the ratio would be infinite — a
    perfect record over a handful of trades is not an infinite edge).
    """
    if not pnls:
        return None
    try:
        vals = [float(p) for p in pnls]
    except (TypeError, ValueError):
        return None
    gross_profit = sum(p for p in vals if p > 0)
    gross_loss = -sum(p for p in vals if p < 0)
    if gross_profit <= 0 or gross_loss <= 0:
        return None
    return gross_profit / gross_loss


def expectancy(pnls, risks=None):
    """(expectancy in Rs, expectancy in R) per round trip, or (None, None).

    Expectancy in R divides each trade's P&L by that trade's risk in Rs
    and averages; it is None when risks are missing, empty, or sum to
    zero. Expectancy in Rs is None when there are no trades.
    """
    if not pnls:
        return None, None
    try:
        vals = [float(p) for p in pnls]
    except (TypeError, ValueError):
        return None, None
    exp_rs = sum(vals) / len(vals)
    exp_r = None
    if risks:
        try:
            rvals = [float(r) for r in risks]
        except (TypeError, ValueError):
            rvals = []
        pairs = [(p, r) for p, r in zip(vals, rvals) if r]
        if pairs and sum(r for _, r in pairs) > 0:
            exp_r = sum(p / r for p, r in pairs) / len(vals)
    return exp_rs, exp_r


def win_rate(pnls):
    """Fraction of round trips with P&L > 0, or None when no trades."""
    if not pnls:
        return None
    try:
        vals = [float(p) for p in pnls]
    except (TypeError, ValueError):
        return None
    return sum(1 for p in vals if p > 0) / len(vals)


def compute_all(equity, pnls, risks=None, years=None,
                periods_per_year=TRADING_DAYS_PER_YEAR):
    """All metrics for one equity curve + its round-trip P&Ls, as a dict.

    Keys: sharpe, sortino, cagr, calmar, profit_factor, max_drawdown_pct,
    max_drawdown_duration_bars, expectancy_rs, expectancy_r, win_rate,
    n_trades. Values are None wherever the data cannot support the
    metric — callers print None as "n/a", never as 0.
    """
    dd, dd_bars = max_drawdown(equity)
    cg = cagr(equity, years) if years is not None else None
    calmar = None
    if cg is not None and dd:
        calmar = cg / dd
    exp_rs, exp_r = expectancy(pnls, risks)
    return {
        "sharpe": sharpe_ratio(equity, periods_per_year),
        "sortino": sortino_ratio(equity, periods_per_year),
        "cagr": cg,
        "calmar": calmar,
        "profit_factor": profit_factor(pnls),
        "max_drawdown_pct": (dd * 100.0 if dd is not None else None),
        "max_drawdown_duration_bars": dd_bars,
        "expectancy_rs": (round(exp_rs, 2) if exp_rs is not None else None),
        "expectancy_r": (round(exp_r, 3) if exp_r is not None else None),
        "win_rate": win_rate(pnls),
        "n_trades": len(pnls) if pnls else 0,
    }


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------

def _approx(a, b, tol=1e-6):
    return a is not None and b is not None and abs(a - b) <= tol


def self_test():
    """Small self-test with hand-computed cases. Returns (passed, failed)."""
    passed, failed = [], []

    def check(name, cond):
        (passed if cond else failed).append(name)

    # --- empty / insufficient data -> None, never a fabricated number ------
    check("sharpe empty -> None", sharpe_ratio([]) is None)
    check("sharpe 1 bar -> None", sharpe_ratio([100.0]) is None)
    check("sharpe flat -> None", sharpe_ratio([100.0, 100.0, 100.0]) is None)
    check("sortino empty -> None", sortino_ratio([]) is None)
    check("sortino no downside -> None",
          sortino_ratio([100.0, 101.0, 102.0]) is None)
    check("cagr empty -> None", cagr([], 1.0) is None)
    check("cagr years 0 -> None", cagr([100.0, 110.0], 0) is None)
    check("cagr negative start -> None", cagr([-100.0, 110.0], 1.0) is None)
    check("max_dd empty -> (None, None)",
          max_drawdown([]) == (None, None))
    check("profit_factor empty -> None", profit_factor([]) is None)
    check("profit_factor no losers -> None",
          profit_factor([100.0, 50.0]) is None)
    check("profit_factor no winners -> None",
          profit_factor([-100.0, -50.0]) is None)
    check("expectancy empty -> (None, None)",
          expectancy([]) == (None, None))
    check("win_rate empty -> None", win_rate([]) is None)

    # --- hand-computed cases -------------------------------------------------
    # Equity 100 -> 110 -> 105 -> 115 over exactly 1 year.
    eq = [100.0, 110.0, 105.0, 115.0]
    check("cagr 15% over 1y", _approx(cagr(eq, 1.0), 0.15))
    check("cagr 2y halves", _approx(cagr(eq, 2.0), math.sqrt(1.15) - 1))
    dd, dur = max_drawdown(eq)
    check("max_dd 4.545%",
          _approx(dd, (110.0 - 105.0) / 110.0))
    check("max_dd duration 1 bar", dur == 1)
    # Drawdown that never recovers: 100 -> 90 -> 80, underwater 2 bars.
    dd2, dur2 = max_drawdown([100.0, 90.0, 80.0])
    check("unrecovered dd 20%", _approx(dd2, 0.20))
    check("unrecovered dd duration 2 bars", dur2 == 2)
    # Longer underwater stretch: peak at bar 0, underwater bars 1-3,
    # recovery at bar 4.
    dd3, dur3 = max_drawdown([100.0, 90.0, 95.0, 98.0, 100.0, 101.0])
    check("recovered dd duration 3 bars", dur3 == 3)
    # Profit factor: wins 300+100, losses 100+100 -> 400/200 = 2.0.
    check("profit factor 2.0",
          _approx(profit_factor([300.0, -100.0, 100.0, -100.0]), 2.0))
    # Expectancy: mean of [100, -50, 100, -50] = 25 Rs.
    exp_rs, exp_r = expectancy([100.0, -50.0, 100.0, -50.0],
                               [100.0, 100.0, 100.0, 100.0])
    check("expectancy Rs 25", _approx(exp_rs, 25.0))
    check("expectancy 0.25R", _approx(exp_r, 0.25))
    check("expectancy R None without risks",
          expectancy([100.0, -50.0])[1] is None)
    check("win rate 0.5", _approx(win_rate([100.0, -50.0]), 0.5))
    # Sharpe on a known series: returns from eq above.
    rets = daily_returns(eq)
    expect = (statistics.mean(rets) / statistics.stdev(rets)
              * math.sqrt(252))
    check("sharpe matches hand calc",
          _approx(sharpe_ratio(eq), expect))
    # Sortino: downside returns are only [-0.04545...].
    # One downside return -> None (needs >= 2).
    check("sortino 1 downside -> None", sortino_ratio(eq) is None)
    # Calmar: CAGR 0.15 / max DD 0.04545 = 3.3.
    all_m = compute_all(eq, [300.0, -100.0, 100.0, -100.0],
                        [100.0] * 4, years=1.0)
    check("compute_all calmar 3.3",
          _approx(all_m["calmar"], 0.15 / ((110.0 - 105.0) / 110.0)))
    check("compute_all n_trades 4", all_m["n_trades"] == 4)
    check("compute_all empty -> all None/0",
          compute_all([], [], years=1.0)["sharpe"] is None
          and compute_all([], [], years=1.0)["n_trades"] == 0)

    print(f"metrics self-test: {len(passed)} passed, {len(failed)} failed")
    for name in failed:
        print(f"  FAILED: {name}")
    return len(passed), len(failed)


if __name__ == "__main__":
    import sys
    _, failed = self_test()
    sys.exit(1 if failed else 0)

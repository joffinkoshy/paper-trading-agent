"""Backtest harness (v3): replay a strategy over a real historical window,
with walk-forward validation, a final hold-out, and risk metrics.

Same no-lookahead rule as v1 — each bar's decision uses only bars up to
that bar. Every trade is charged the Indian cost model (risk.indian_costs)
on both legs; expectancy is reported AFTER costs.

Walk-forward validation (new in v3)
------------------------------------
``walkforward()`` splits the available history into a walk-forward
universe plus a final hold-out (default: last 60 bars, daily). Rolling
folds use an in-sample window (default 180 bars) followed by an
out-of-sample window (default 90 bars), stepped forward 90 bars at a
time. Parameters are FIXED from the strategy definition — nothing is
tuned on the out-of-sample segment; the in-sample window is used only
to decide whether the strategy was tradeable in that fold (IS
expectancy > 0). Each out-of-sample bar is touched exactly once per
fold, and hold-out bars are never part of any fold.

Walk-forward efficiency (WFE) = mean OOS return / mean IS return.
WFE > 0.5 is read as robust, 0.3-0.5 as weak, < 0.3 as likely overfit.
When the mean IS return is <= 0 no efficiency is computable — the
report says so instead of inventing a ratio.

Short selling (intraday strategies only): a SELL signal — or an ORB
downside break — with no open long opens a short; a BUY signal, a
stop-hit, a target-hit or the 15:15 square-off covers it. Short P&L
after costs flows into the same totals, and each per-symbol result
reports ``short_round_trips``. Delivery strategies never short.

ADX regime gate: ADX(14) is computed from the bars given (causally,
value at index ``i`` from bars up to ``i`` only) and passed as
ctx["adx14"] to every strategy evaluation, so strategies._adx_gate
actually fires. Previously no adx14 was ever supplied and the gate
never fired (see diagnosis.py's source comparison). For intraday
replays the per-session eval bars are too short for ADX, so the ADX
comes from the full fetched bar list for the symbol — a regime
proxy, labelled ``adx14_source="full_bar_list_regime_proxy"`` in
the result; for delivery replays it is ``"same_bar_list"``. The
first ~28 bars of any replayed segment have no ADX yet, so the gate
is skipped there (never guessed). The result also reports
``adx_gate_holds`` (bars on which an evaluation returned HOLD for
the ADX reason) and ``adx14_final``.

Two-pass sizing (walk-forward only): each fold first replays its
in-sample segment at fixed-fractional sizing and measures that
segment's expectancy per strategy/symbol (win rate, avg win, avg
loss from the IS round trips); the fold's out-of-sample leg is then
sized with that measured expectancy at half-Kelly, or stays
fixed-fractional when the IS expectancy is missing or non-positive.
The sizing used is recorded per fold (``sizing``). The plain
backtest keeps fixed-fractional sizing and only adds an informational
``kelly_suggestion`` per symbol — what half-Kelly would have sized
from that window's own measured expectancy.

Verdict rules (v3 — stricter than v2)
--------------------------------------
NO strategy reports PASS without an out-of-sample result. The plain
(non-walk-forward) backtest can at best report PROVISIONAL: it is
entirely in-sample. A walk-forward PASS requires: OOS expectancy after
costs > 0, at least 10 OOS round trips, OOS drawdown below buy-and-hold
drawdown on at least half the OOS segments, and WFE >= 0.3 when
computable. Negative after-cost expectancy still DISABLES the setup
(ARCHITECTURE.md sec. 5). Fewer than 50 round trips overall makes any
PASS provisional. The hold-out is reported separately as its own
confirmation — it does not change the walk-forward verdict.

Every per-symbol and aggregate report now includes the metrics from
metrics.py (Sharpe, Sortino, Calmar, CAGR, profit factor, max drawdown
+ drawdown duration) for the strategy equity curve and for
buy-and-hold, where meaningful. A metric that cannot be computed is
None, printed as "n/a" — never as 0.

Usage:
    python backtest.py                                  # sma_rsi, 3 symbols, 270d
    python backtest.py --strategy orb --symbols RELIANCE.NS --days 60
    python backtest.py --strategy vwap_pullback --days 30
    python backtest.py --all --days 270
    python backtest.py --all --walkforward --days 270
    python backtest.py --strategy graham_value          # point-in-time screen

API (ARCHITECTURE.md sec. 1):
    backtest(strategy, symbols, window) -> BacktestReport (dict)
    walkforward(strategy, symbols, days=270, is_days=180, oos_days=90,
                step_days=90, holdout_days=60) -> WalkForwardReport (dict)

``window`` is {"days": int} or {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}.
Intraday strategies use 5-min bars; the free Yahoo API serves ~60 days of
intraday bars, so intraday windows are clamped to 60 days and the report
states the window honestly. Intraday walk-forward folds are counted in
sessions (default IS 30 sessions / OOS 10 / step 10, hold-out 5 sessions)
because a 60-session window cannot hold 180-day folds.

Every report contains, per symbol and in aggregate:
  return vs buy-and-hold AND vs Nifty 50 (value/delivery mode; intraday
  mode is benchmarked against flat/cash), win rate, max drawdown, trade
  count, expectancy per setup after costs (Rs and R), and a pass/fail
  verdict. A setup with negative after-cost expectancy is flagged
  disabled=True (ARCHITECTURE.md sec. 5).

graham_value cannot be backtested on returns: point-in-time fundamentals
history is not available from the free API. For that strategy the report
is a point-in-time screen (signal + screen score + margin of safety),
labelled as such — never a fabricated historical backtest.
"""

import argparse
import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

import metrics
import risk
import strategies

try:
    import indicators as _indicators
except ImportError:  # pragma: no cover
    _indicators = None

try:
    import market as _market
except ImportError:  # pragma: no cover
    _market = None

SYMBOLS = ["RELIANCE.NS", "TCS.NS", "INFY.NS"]
NIFTY = "^NSEI"
START_CASH = 100_000.0
IST = timezone(timedelta(hours=5, minutes=30))
_HEADERS = {"User-Agent": "paper-trading-agent/0.1 (student project; contact: joffin2012@gmail.com)"}
_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
_QUOTE_URL = "https://query1.finance.yahoo.com/v7/finance/quote"

# Walk-forward defaults: daily bars. The fetch window is raised to 730
# calendar days when needed so the 180d IS + 90d OOS folds actually fit:
# a 270d fetch only yields ~185 trading days, which cannot hold one full
# fold after the 60-bar hold-out is reserved.
WF_IS_DAYS = 180
WF_OOS_DAYS = 90
WF_STEP_DAYS = 90
WF_HOLDOUT_DAYS = 60
WF_FETCH_DAYS_DAILY = 730
WF_MIN_OOS_BARS = 30
# Intraday: ~60 sessions available, so folds are counted in sessions.
WF_IS_SESSIONS = 30
WF_OOS_SESSIONS = 10
WF_STEP_SESSIONS = 10
WF_HOLDOUT_SESSIONS = 5
WF_MIN_OOS_SESSIONS = 5
BARS_PER_SESSION_5M = 78  # 09:15-15:30 IST in 5-min bars, for Sharpe annualisation


# ---------------------------------------------------------------------------
# Data fetching (Yahoo Finance chart API, free, no key)
# ---------------------------------------------------------------------------

def _to_ist_str(ts):
    return datetime.fromtimestamp(ts, tz=IST).strftime("%Y-%m-%d %H:%M:%S")


def _fetch_yahoo_bars(symbol, days, interval):
    """Full OHLCV bars from Yahoo chart API. Returns [{time, open, high,
    low, close, volume}] oldest first. Raises RuntimeError on failure."""
    now = int(time.time())
    period1 = now - int(days * 86400)
    try:
        r = requests.get(_CHART_URL.format(symbol=symbol),
                         params={"period1": period1, "period2": now,
                                 "interval": interval},
                         headers=_HEADERS, timeout=25)
        r.raise_for_status()
        result = r.json()["chart"]["result"][0]
        stamps = result["timestamp"]
        q = result["indicators"]["quote"][0]
        bars = []
        for i, ts in enumerate(stamps):
            c = q["close"][i]
            if c is None:
                continue
            bars.append({
                "time": _to_ist_str(ts) if interval != "1d"
                        else time.strftime("%Y-%m-%d", time.gmtime(ts)),
                "open": q["open"][i], "high": q["high"][i],
                "low": q["low"][i], "close": c,
                "volume": q["volume"][i],
            })
        if len(bars) < 10:
            raise RuntimeError(f"only {len(bars)} bars returned for {symbol}")
        return bars
    except Exception as exc:
        raise RuntimeError(f"fetch({symbol}, {interval}, {days}d) failed: {exc}") from exc


def _fetch_bars(symbol, days, interval):
    """Prefer market.py v2 (get_daily/get_intraday, OHLCV bars with retry)
    when it succeeds; otherwise fetch directly from Yahoo (same free
    endpoint). market.py signatures: get_daily(symbol, period="1y"),
    get_intraday(symbol, interval="5m", range_="5d")."""
    if _market is not None:
        try:
            if interval == "1d":
                period = ("1mo" if days <= 31 else "3mo" if days <= 92
                          else "6mo" if days <= 183 else "1y")
                bars = _market.get_daily(symbol, period)
            else:
                rng = "60d" if days > 5 else "5d"
                bars = _market.get_intraday(symbol, interval, rng)
            if bars and isinstance(bars, list) and "open" in bars[0]:
                return bars
        except Exception:
            pass
    return _fetch_yahoo_bars(symbol, days, interval)


def _fetch_nifty_return(days):
    """Nifty 50 total return over the same window (None if unreachable)."""
    try:
        bars = _fetch_yahoo_bars(NIFTY, days, "1d")
        return (bars[-1]["close"] / bars[0]["close"] - 1) * 100
    except RuntimeError:
        return None


def _nifty_return_for_dates(nifty_bars, start_date, end_date):
    """Nifty 50 return between two dates from fetched daily bars, or None
    when the dates are not covered."""
    if not nifty_bars:
        return None
    by_date = {str(b["time"])[:10]: b["close"] for b in nifty_bars}
    dates = sorted(d for d in by_date if start_date <= d <= end_date)
    if len(dates) < 2:
        return None
    first, last = by_date[dates[0]], by_date[dates[-1]]
    if not first:
        return None
    return round((last / first - 1) * 100, 2)


def _fetch_fundamentals(symbol):
    """Current fundamentals, via screener.py's fetcher (Screener.in first,
    Yahoo v7 quote as fallback) — same source the Graham screen uses, so
    the backtest and the screen can never disagree about a symbol.

    avg_eps_3y is now the TRUE 3y average of annual EPS from Screener
    (not the TTM proxy the old Yahoo-only fetch used). Several tests still
    cannot be evaluated from this source — current ratio (no
    current-assets/liabilities split on Screener) and the 20y dividend
    record (only ~12y of payouts shown) stay None / unavailable, never
    guessed. lt_debt is total borrowings: a proxy, labelled as such.
    """
    try:
        import screener
        data, source = screener.fetch_fundamentals(symbol)
        eps_hist = [v for _, v in (data.get("eps_history") or [])]
        last10 = eps_hist[-10:] if len(eps_hist) >= 10 else []
        eps_growth = None
        if len(eps_hist) >= 12:
            base3 = sum(eps_hist[:3]) / 3
            recent3 = sum(eps_hist[-3:]) / 3
            eps_growth = (recent3 / base3 - 1) if base3 > 0 else None
        return {
            "price": data.get("current_price"),
            "avg_eps_3y": data.get("avg_eps_3y"),  # true 3y avg, not a proxy
            "avg_eps_proxy": False,
            "pe": data.get("pe_avg_earnings") or data.get("trailing_pe"),
            "trailing_pe": data.get("trailing_pe"),
            "pb": data.get("price_to_book"),
            "book_value": data.get("book_value"),
            "current_ratio": data.get("current_ratio"),
            "lt_debt": data.get("total_borrowings"),  # PROXY: total borrowings, not LT only
            "lt_debt_proxy": True,
            "current_assets": data.get("current_assets"),
            "current_liabilities": data.get("current_liabilities"),
            "dividend_years": None,              # only ~12y evidenced; Graham needs 20
            "dividend_payout_years": data.get("dividend_payout_years"),
            "earnings_years": (sum(1 for e in last10 if e > 0) if last10 else None),
            "eps_growth_10y": eps_growth,
            "eps_history": data.get("eps_history"),
            "data_source": source,
        }
    except Exception:
        pass  # Screener + Yahoo both failed here; fall through to Yahoo-only

    try:
        r = requests.get(_QUOTE_URL, params={"symbols": symbol},
                         headers=_HEADERS, timeout=20)
        r.raise_for_status()
        q = r.json()["quoteResponse"]["result"][0]
    except Exception as exc:
        raise RuntimeError(f"fundamentals fetch({symbol}) failed: {exc}") from exc
    return {
        "price": q.get("regularMarketPrice"),
        "avg_eps_3y": q.get("trailingEps"),   # PROXY: latest TTM EPS, not 3y avg
        "avg_eps_proxy": True,
        "pe": q.get("trailingPE"),
        "pb": q.get("priceToBook"),
        "book_value": q.get("bookValue"),
        "current_ratio": q.get("currentRatio"),
        "lt_debt": q.get("totalDebt"),        # PROXY: total debt, not LT only
        "current_assets": None,              # not in quote endpoint
        "current_liabilities": None,
        "dividend_years": None,              # not available
        "earnings_years": None,              # not available
        "eps_growth_10y": None,              # not available
        "data_source": "yahoo_quote_v7",
    }


# ---------------------------------------------------------------------------
# Researched strategies: re-register from the DB (research.py provenance)
# ---------------------------------------------------------------------------

def _load_researched_strategies():
    """Re-register researched_* strategies stored in agent.db.

    research.py registers a researched strategy in the live registry only
    while it runs; the DB keeps its provenance (source URL, rules, source
    description). This rebuilds the Strategy objects from that stored
    provenance — parameters are re-extracted from the stored rules text
    with research.py's own _extract_params, so the standard defaults the
    rules state (MACD 12,26,9; RSI 14/30/70; Bollinger 20,2; Donchian
    20/10) are recovered, never re-tuned. Returns (loaded, errors):
    names loaded and per-name error strings. Never raises.
    """
    loaded, errors = [], []
    db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "agent.db")
    if not os.path.exists(db_path):
        return loaded, ["agent.db not found — no researched strategies stored"]
    try:
        import research
    except Exception as exc:  # pragma: no cover - research import failure
        return loaded, [f"research.py unavailable: {exc}"]
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT name, mode, source_url, source_desc, rules_json "
            "FROM strategies WHERE name LIKE 'researched_%'").fetchall()
        conn.close()
    except Exception as exc:
        return loaded, [f"strategies table read failed: {exc}"]
    for row in rows:
        name = row["name"]
        pattern_name = name[len("researched_"):]
        pattern = research.PATTERNS.get(pattern_name)
        if pattern is None:
            errors.append(f"{name}: no encodable pattern {pattern_name!r} "
                          f"in research.py — skipped, not guessed")
            continue
        try:
            rules = json.loads(row["rules_json"] or "[]")
        except (ValueError, TypeError):
            errors.append(f"{name}: stored rules_json unreadable — skipped")
            continue
        params, _ = research._extract_params(pattern, " ".join(rules))
        strat = strategies.Strategy(
            name=name, mode=row["mode"] or pattern["mode"],
            source="web research (see URL)",
            source_url=row["source_url"] or "",
            rules=rules,
            evaluate=pattern["evaluate"](params),
            min_bars=pattern["min_bars"],
            description=(row["source_desc"] or "")[:300],
        )
        strategies.STRATEGIES[name] = strat
        loaded.append(name)
    return loaded, errors


# ---------------------------------------------------------------------------
# Per-symbol replay
# ---------------------------------------------------------------------------

def _bar_date(bar):
    return str(bar["time"])[:10]


def _bar_hhmm(bar):
    """'HH:MM' IST from a bar time ('YYYY-MM-DD HH:MM:SS' or ISO
    'YYYY-MM-DDTHH:MM:SS+05:30'); None for date-only bars."""
    s = str(bar["time"]).replace("T", " ")
    return s[11:16] if len(s) >= 16 and s[10] == " " else None


def _short_setup_from_signal(strategy_name, sig, price):
    """(stop, target) for an intraday short entry from a strategy Signal,
    or None. Read as-is from the signal (strategies.py is not edited):
    a SELL action with a stop above the entry and a target below it, or
    — for orb / vwap_pullback — a breakdown reason (the ORB downside
    break is reported as HOLD with the range in extra). The short bracket
    mirrors the long ORB bracket: stop at the opposite end of the range
    (or_high), target 1.5R below the entry. Returns None in delivery
    mode and whenever no usable bracket can be derived.
    """
    if sig is None or price is None:
        return None
    if strategy_name not in ("orb", "vwap_pullback"):
        return None
    price = float(price)
    if sig.action == "SELL":
        stop, target = sig.stop, sig.target
        if (stop is not None and target is not None
                and float(stop) > price and float(target) < price):
            return {"stop": float(stop), "target": float(target)}
        return None
    reason = str(sig.reason or "").lower()
    if not any(m in reason for m in
               ("downside", "break below", "short setup", "below range",
                "below the range")):
        return None
    extra = sig.extra or {}
    or_high, or_low = extra.get("or_high"), extra.get("or_low")
    if or_high is None or or_low is None:
        return None
    stop = float(or_high)
    if stop <= price:
        return None
    risk_dist = stop - price
    return {"stop": round(stop, 2),
            "target": round(price - 1.5 * risk_dist, 2)}


def _expectancy_stats(pnls):
    """{win_rate, avg_win, avg_loss} from after-cost round-trip P&Ls, or
    None. None when there are no round trips, no wins, or no losses —
    Kelly needs both sides measured; a one-sided sample cannot support
    a payoff ratio, so no expectancy is claimed from it."""
    if not pnls:
        return None
    wins = [p for p in pnls if p > 0]
    losses = [-p for p in pnls if p <= 0]
    if not wins or not losses:
        return None
    return {"win_rate": round(len(wins) / len(pnls), 4),
            "avg_win": round(sum(wins) / len(wins), 2),
            "avg_loss": round(sum(losses) / len(losses), 2),
            "n_round_trips": len(pnls)}


def _kelly_suggestion(round_trip_pnls, capital):
    """Informational half-Kelly suggestion from a window's own measured
    expectancy — what half-Kelly WOULD size, not what was traded. The
    plain backtest still sizes fixed-fractionally; this field only
    reports the alternative. Expressed as risk rupees (no entry/stop is
    invented for a hypothetical trade). Returns {"available": False,
    "reason": ...} when no usable expectancy can be measured."""
    stats = _expectancy_stats(round_trip_pnls or [])
    if stats is None:
        return {"available": False,
                "reason": ("no usable measured expectancy in this window "
                           "(need round trips with both wins and losses)"),
                "note": "informational only — plain backtest sizes "
                        "fixed-fractionally"}
    f = risk.kelly_fraction(stats["win_rate"], stats["avg_win"],
                            stats["avg_loss"])
    if f is None or f <= 0:
        return {"available": False,
                "win_rate": stats["win_rate"],
                "avg_win_rs": stats["avg_win"],
                "avg_loss_rs": stats["avg_loss"],
                "kelly_fraction": f,
                "reason": ("measured expectancy gives no Kelly edge "
                           f"(f*={f}) — half-Kelly would size 0"),
                "note": "informational only — plain backtest sizes "
                        "fixed-fractionally"}
    half = f / 2.0
    fixed = risk.POLICY["risk_per_trade"]
    return {"available": True,
            "win_rate": stats["win_rate"],
            "avg_win_rs": stats["avg_win"],
            "avg_loss_rs": stats["avg_loss"],
            "kelly_fraction": round(f, 4),
            "half_kelly_fraction": round(half, 4),
            "half_kelly_risk_rs": round(capital * min(half, fixed), 2),
            "fixed_fractional_risk_rs": round(capital * fixed, 2),
            "note": ("informational only — plain backtest sizes "
                     "fixed-fractionally; half-Kelly would risk "
                     f"Rs {capital * min(half, fixed):,.2f} per trade "
                     f"(f*/2 = {half:.4f}, capped at the {fixed:.1%} "
                     "policy cap) instead of "
                     f"Rs {capital * fixed:,.2f}")}


def _adx_series(bars, window=14):
    """ADX(14) aligned with ``bars`` (None until enough data), or all
    None when indicators.py is unavailable / the computation fails.
    Computed causally from the bars given, so the value at index ``i``
    uses only bars up to ``i`` (no lookahead). For intraday replays the
    bars are concatenated 5-min bars across sessions, so this is a
    regime proxy, not a session-local ADX — see ``adx14_source`` in the
    per-symbol result."""
    n = len(bars or [])
    if _indicators is None or n == 0:
        return [None] * n
    try:
        series = _indicators.adx(bars, window)
        if isinstance(series, list) and len(series) == n:
            return series
    except Exception:
        pass
    return [None] * n


def backtest_symbol(strategy_name, symbol, bars, ctx=None, mode=None,
                    expectancy=None):
    """Replay one strategy over one symbol's bars. Returns a metrics dict.

    Single position at a time; sizing from risk.sizing_for_strategy
    (fixed-fractional 0.5% risk, capped at 25% of equity, unless a
    measured ``expectancy`` dict {win_rate, avg_win, avg_loss} is passed,
    in which case it sizes at half-Kelly — see risk.sizing_for_strategy);
    bracket stop/target exits checked on each later bar's high/low; SELL
    signal exits at the close; intraday mode squares off at the first bar
    at/after 15:15 IST.

    Intraday strategies may also SHORT: a SELL signal (or an ORB downside
    break) with no open long opens a short, and a subsequent BUY signal,
    stop-hit (high >= stop), target-hit (low <= target) or session
    square-off covers it. Short P&L after costs flows into the same
    totals (round_trips, expectancy, metrics, drawdown); the report adds
    ``short_round_trips``. Delivery mode never shorts.

    The returned dict also carries the raw material for metrics.py:
    ``equity_curve`` (portfolio value per bar), ``round_trip_pnls``
    (after-cost P&L per round trip, Rs), ``risks_rs`` (risk Rs per round
    trip), ``years`` (span in years: trading days / 252, or sessions /
    252 intraday) and ``periods_per_year`` (252 daily, 252*78 for 5-min
    bars) so callers can compute Sharpe/Sortino/CAGR honestly.
    """
    strat = strategies.get_strategy(strategy_name)
    if strat is None:
        raise KeyError(f"unknown strategy: {strategy_name}")
    mode = mode or strat.mode
    intraday = mode == "intraday"
    ctx = dict(ctx or {})
    ctx.setdefault("symbol", symbol)

    # ADX(14) regime gate supply (see module docstring): computed once,
    # causally, from the full bar list given — for intraday replays this
    # is a regime proxy over concatenated 5-min bars, because the
    # per-session eval bars are too short for ADX. A caller-supplied
    # ctx["adx14"] is kept only where this computation yields None.
    adx_series = _adx_series(bars, 14)
    adx_source = ("full_bar_list_regime_proxy" if intraday
                  else "same_bar_list")
    gate_bar_idx = set()

    def _ctx_for_bar(i):
        # Computed ADX wins when available; a caller-supplied adx14 is
        # kept only where this computation yields None (first ~28 bars).
        c = dict(ctx)
        v = adx_series[i] if i < len(adx_series) else None
        if v is not None:
            c["adx14"] = round(float(v), 2)
        return c

    def _note_gate(sig, i):
        if sig is not None and "ADX(14)" in str(sig.reason or ""):
            gate_bar_idx.add(i)

    cash = START_CASH
    shares, avg_cost = 0, 0.0
    entry_stop, entry_target, entry_risk_rs = None, None, None
    short_shares, short_avg_cost = 0, 0.0
    short_stop, short_target, short_risk_rs = None, None, None
    short_entry_sell_cost = 0.0
    sizing_method = "fixed-fractional"
    trades, round_trips = [], []     # round_trips: pnl_after_costs (Rs)
    short_round_trips = 0
    risks = []                       # risk Rs per round trip (for expectancy in R)
    equity, peak, max_dd = [], START_CASH, 0.0
    total_costs = 0.0
    skipped = []

    # Intraday strategies see only the current session's bars (VWAP resets
    # daily; the opening range is today's). Delivery strategies see all bars.
    session_bars = []
    session_date = None

    for i, bar in enumerate(bars):
        price = bar["close"]
        if intraday:
            d = _bar_date(bar)
            if d != session_date:
                session_date, session_bars = d, []
            session_bars.append(bar)
            eval_bars = session_bars
        else:
            eval_bars = bars[:i + 1]
        # ctx for this bar: ADX(14) from the full bar list (regime proxy
        # for intraday), so the strategy's ADX gate can actually fire.
        ctx_eval = _ctx_for_bar(i)

        # --- exits first: stop / target / signal / square-off -------------
        exited_this_bar = False
        if shares:
            exited, exit_price, why = False, None, ""
            if intraday and _bar_hhmm(bar) and _bar_hhmm(bar) >= "15:15":
                exited, exit_price, why = True, bar["open"], "square-off 15:15 IST"
            elif entry_stop is not None and bar["low"] <= entry_stop:
                exited, exit_price, why = True, entry_stop, "stop-loss"
            elif entry_target is not None and bar["high"] >= entry_target:
                exited, exit_price, why = True, entry_target, "target"
            if exited:
                exited_this_bar = True
                buy_cost = trades[-1]["buy_cost"]
                sell_cost = risk.indian_costs(shares * exit_price,
                                              side="sell", mode=mode)["total"]
                total_costs += sell_cost
                pnl = (exit_price - avg_cost) * shares
                pnl_after = pnl - buy_cost - sell_cost
                round_trips.append(round(pnl_after, 2))
                risks.append(entry_risk_rs)
                cash += shares * exit_price - sell_cost
                trades.append({"date": _bar_date(bar), "side": "SELL",
                               "qty": shares, "price": round(exit_price, 2),
                               "reason": why})
                shares = 0
            else:
                sig = strat.evaluate(eval_bars, ctx_eval)
                _note_gate(sig, i)
                if sig.action == "SELL":
                    exited_this_bar = True
                    sell_cost = risk.indian_costs(shares * price,
                                                  side="sell", mode=mode)["total"]
                    total_costs += sell_cost
                    pnl = (price - avg_cost) * shares
                    pnl_after = pnl - trades[-1]["buy_cost"] - sell_cost
                    round_trips.append(round(pnl_after, 2))
                    risks.append(entry_risk_rs)
                    cash += shares * price - sell_cost
                    trades.append({"date": _bar_date(bar), "side": "SELL",
                                   "qty": shares, "price": round(price, 2),
                                   "reason": sig.reason})
                    shares = 0
        elif short_shares:
            # Short exits mirror the long ones: stop above the entry is
            # hit by the bar's high, target below it by the bar's low;
            # a BUY signal covers at the close; square-off covers at
            # the bar's open.
            exited, exit_price, why = False, None, ""
            if intraday and _bar_hhmm(bar) and _bar_hhmm(bar) >= "15:15":
                exited, exit_price, why = True, bar["open"], "square-off 15:15 IST"
            elif short_stop is not None and bar["high"] >= short_stop:
                exited, exit_price, why = True, short_stop, "stop-loss"
            elif short_target is not None and bar["low"] <= short_target:
                exited, exit_price, why = True, short_target, "target"
            if exited:
                exited_this_bar = True
                cover_cost = risk.indian_costs(short_shares * exit_price,
                                               side="buy", mode=mode)["total"]
                total_costs += cover_cost
                pnl = (short_avg_cost - exit_price) * short_shares
                pnl_after = pnl - short_entry_sell_cost - cover_cost
                round_trips.append(round(pnl_after, 2))
                risks.append(short_risk_rs)
                short_round_trips += 1
                cash -= short_shares * exit_price + cover_cost
                trades.append({"date": _bar_date(bar), "side": "COVER",
                               "qty": short_shares,
                               "price": round(exit_price, 2),
                               "reason": why})
                short_shares = 0
            else:
                sig = strat.evaluate(eval_bars, ctx_eval)
                _note_gate(sig, i)
                if sig.action == "BUY":
                    exited_this_bar = True
                    cover_cost = risk.indian_costs(short_shares * price,
                                                   side="buy",
                                                   mode=mode)["total"]
                    total_costs += cover_cost
                    pnl = (short_avg_cost - price) * short_shares
                    pnl_after = pnl - short_entry_sell_cost - cover_cost
                    round_trips.append(round(pnl_after, 2))
                    risks.append(short_risk_rs)
                    short_round_trips += 1
                    cash -= short_shares * price + cover_cost
                    trades.append({"date": _bar_date(bar), "side": "COVER",
                                   "qty": short_shares,
                                   "price": round(price, 2),
                                   "reason": sig.reason})
                    short_shares = 0
        # --- entries (never on the same bar as an exit) ----------------------
        if (not shares and not short_shares and not exited_this_bar
                and len(eval_bars) >= strat.min_bars):
            sig = strat.evaluate(eval_bars, ctx_eval)
            _note_gate(sig, i)
            if sig.action == "BUY":
                stop = sig.stop if sig.stop is not None else price * 0.92
                if stop >= price:
                    skipped.append(f"{_bar_date(bar)}: stop {stop} >= entry {price}")
                else:
                    equity_now = cash
                    qty, sizing_method = risk.sizing_for_strategy(
                        equity_now, price, stop, expectancy)
                    cap_qty = int(0.25 * equity_now // price)
                    qty = min(qty, cap_qty)
                    if qty < 1:
                        skipped.append(f"{_bar_date(bar)}: qty 0 "
                                       f"(stop too wide for 0.5% risk)")
                    else:
                        buy_cost = risk.indian_costs(qty * price, side="buy",
                                                     mode=mode)["total"]
                        if qty * price + buy_cost > cash:
                            skipped.append(f"{_bar_date(bar)}: insufficient cash")
                        else:
                            total_costs += buy_cost
                            avg_cost, shares = price, qty
                            entry_stop = stop
                            entry_target = sig.target
                            entry_risk_rs = (
                                round(qty * (price - stop), 2)
                                if sizing_method == "half-kelly"
                                else round(0.005 * equity_now, 2))
                            cash -= qty * price + buy_cost
                            trades.append({"date": _bar_date(bar), "side": "BUY",
                                         "qty": qty, "price": round(price, 2),
                                         "reason": sig.reason,
                                         "buy_cost": round(buy_cost, 2)})
            elif intraday:
                # Short entry: a SELL signal, or an ORB downside break,
                # with no open long. Delivery mode never shorts.
                setup = _short_setup_from_signal(strategy_name, sig, price)
                if setup is not None:
                    stop = setup["stop"]
                    equity_now = cash
                    qty, sizing_method = risk.sizing_for_strategy(
                        equity_now, price, stop, expectancy)
                    cap_qty = int(0.25 * equity_now // price)
                    qty = min(qty, cap_qty)
                    if qty < 1:
                        skipped.append(f"{_bar_date(bar)}: short qty 0 "
                                       f"(stop too wide for 0.5% risk)")
                    else:
                        sell_cost = risk.indian_costs(qty * price,
                                                      side="sell",
                                                      mode=mode)["total"]
                        total_costs += sell_cost
                        short_avg_cost, short_shares = price, qty
                        short_stop = stop
                        short_target = setup["target"]
                        short_risk_rs = (
                            round(qty * (stop - price), 2)
                            if sizing_method == "half-kelly"
                            else round(0.005 * equity_now, 2))
                        short_entry_sell_cost = sell_cost
                        cash += qty * price - sell_cost
                        trades.append({"date": _bar_date(bar), "side": "SHORT",
                                     "qty": qty, "price": round(price, 2),
                                     "reason": sig.reason,
                                     "sell_cost": round(sell_cost, 2)})
        value = cash + shares * price - short_shares * price
        equity.append(value)
        peak = max(peak, value)
        max_dd = max(max_dd, (peak - value) / peak if peak else 0.0)

    final_value = cash + shares * bars[-1]["close"] - short_shares * bars[-1]["close"]
    # Close any open position in the report at the last close (marked, not sold).
    bh_return = (bars[-1]["close"] / bars[0]["close"] - 1) * 100
    strat_return = (final_value / START_CASH - 1) * 100
    wins = sum(1 for x in round_trips if x > 0)
    n_rt = len(round_trips)
    expectancy_rs = round(sum(round_trips) / n_rt, 2) if n_rt else None
    expectancy_r = None
    if n_rt and risks and sum(risks) > 0:
        expectancy_r = round(
            sum(p / r for p, r in zip(round_trips, risks) if r) / n_rt, 3)
    n_sessions = len({ _bar_date(b) for b in bars }) if intraday else None
    years = ((n_sessions if intraday else len(bars)) or 0) / 252.0
    return {
        "symbol": symbol,
        "start": _bar_date(bars[0]), "end": _bar_date(bars[-1]),
        "n_bars": len(bars),
        "n_sessions": n_sessions,
        "years": round(years, 4),
        "periods_per_year": (252 * BARS_PER_SESSION_5M if intraday else 252),
        "strategy_return_pct": round(strat_return, 2),
        "buy_hold_return_pct": round(bh_return, 2),
        "trades": len(trades),
        "round_trips": n_rt,
        "short_round_trips": short_round_trips,
        "sizing": sizing_method,
        "win_rate_pct": round(100 * wins / n_rt, 1) if n_rt else None,
        "max_drawdown_pct": round(max_dd * 100, 2),
        "expectancy_per_trade_rs": expectancy_rs,
        "expectancy_r": expectancy_r,
        "total_costs_rs": round(total_costs, 2),
        "final_value": round(final_value, 2),
        "open_position": {"shares": shares, "avg_cost": round(avg_cost, 2)}
                         if shares else None,
        "open_short_position": ({"shares": short_shares,
                                 "avg_cost": round(short_avg_cost, 2)}
                                if short_shares else None),
        "skipped": skipped[:5],
        # ADX regime-gate supply (see module docstring): ADX(14) computed
        # causally from the full bar list given and passed as ctx["adx14"]
        # to every evaluation. Intraday: a regime proxy over concatenated
        # 5-min bars (per-session bars are too short for ADX). The first
        # ~28 bars of a segment have no ADX, so the gate is skipped there.
        "adx14_source": adx_source,
        "adx14_final": (round(float(adx_series[-1]), 2)
                        if adx_series and adx_series[-1] is not None else None),
        "adx_gate_holds": len(gate_bar_idx),
        "adx14_note": ("ADX(14) computed from the full bar list for the "
                       "symbol and passed as ctx['adx14'] to every "
                       "evaluation" + (" (regime proxy: concatenated 5-min "
                       "bars across sessions, not session-local ADX)"
                       if intraday else "")),
        # Raw material for metrics.py (not printed raw; summarised via metrics).
        "equity_curve": [round(v, 2) for v in equity],
        "round_trip_pnls": list(round_trips),
        "risks_rs": list(risks),
    }


def _bh_drawdown(closes):
    peak, max_dd = closes[0], 0.0
    for c in closes:
        peak = max(peak, c)
        max_dd = max(max_dd, (peak - c) / peak)
    return round(max_dd * 100, 2)


def _bh_equity(closes):
    """Buy-and-hold equity curve on START_CASH (Rs), same scale as the
    strategy curve, so metrics.py can run on it."""
    if not closes or not closes[0]:
        return []
    return [round(START_CASH * c / closes[0], 2) for c in closes]


def _segment_metrics(result, closes):
    """metrics.py output for one replayed segment: {"strategy": {...},
    "buy_hold": {...}}. Buy-and-hold has no trades, so its profit factor
    / expectancy / win rate are None by construction."""
    ppy = result.get("periods_per_year") or 252
    years = result.get("years") or 0
    strat_m = metrics.compute_all(result.get("equity_curve") or [],
                                  result.get("round_trip_pnls") or [],
                                  result.get("risks_rs") or [],
                                  years=years, periods_per_year=ppy)
    bh_m = metrics.compute_all(_bh_equity(closes or []), [],
                               years=years, periods_per_year=ppy)
    return {"strategy": strat_m, "buy_hold": bh_m}


def _mean_metrics(metric_dicts):
    """Mean of each metric across per-symbol dicts, skipping None values.
    A metric with no computable value anywhere stays None. Labelled as a
    mean across symbols wherever it is printed."""
    keys = ["sharpe", "sortino", "cagr", "calmar", "profit_factor",
            "max_drawdown_pct", "max_drawdown_duration_bars",
            "expectancy_rs", "expectancy_r", "win_rate"]
    out = {}
    for k in keys:
        vals = [d[k] for d in metric_dicts if d.get(k) is not None]
        out[k] = round(sum(vals) / len(vals), 4) if vals else None
    out["n_trades"] = sum(d.get("n_trades") or 0 for d in metric_dicts)
    return out


def _fmt(value, fmt="{:.2f}"):
    """Format a metric value, or 'n/a' when it could not be computed."""
    if value is None:
        return "n/a"
    try:
        return fmt.format(value)
    except (ValueError, TypeError):
        return str(value)


def _fmt_pct(value):
    return "n/a" if value is None else f"{value * 100:+.2f}%"


# ---------------------------------------------------------------------------
# Report (plain backtest — in-sample only, so it can never PASS)
# ---------------------------------------------------------------------------

def backtest(strategy, symbols, window):
    """backtest(strategy, symbols, window) -> BacktestReport (dict).

    ``window``: {"days": int} or {"start": str, "end": str} (dates).
    """
    strat = strategies.get_strategy(strategy)
    if strat is None:
        raise KeyError(f"unknown strategy: {strategy} "
                       f"(registered: {sorted(strategies.STRATEGIES)})")
    symbols = list(symbols)
    days = 270
    if isinstance(window, dict):
        if "days" in window:
            days = int(window["days"])
        elif "start" in window and "end" in window:
            days = (datetime.strptime(window["end"], "%Y-%m-%d")
                    - datetime.strptime(window["start"], "%Y-%m-%d")).days or 1
    intraday = strat.mode == "intraday"
    interval = "5m" if intraday else "1d"
    window_note = ""
    if intraday and days > 60:
        window_note = (f"intraday bars are limited to ~60 days by the free "
                       f"Yahoo API — window clamped from {days}d to 60d")
        days = 60
    if not intraday and days > 365:
        window_note = "daily window capped at 365d by the free API range used here"
        days = 365

    report = {"strategy": strategy, "mode": strat.mode,
              "source": strat.source, "rules": strat.rules,
              "symbols": symbols,
              "window": {"days": days, "interval": interval,
                         "note": window_note or "as requested"},
              "per_symbol": [], "errors": []}

    # --- graham_value: point-in-time screen, not a return backtest ---------
    if strat.mode == "value":
        for symbol in symbols:
            try:
                bars = _fetch_bars(symbol, min(days, 365), "1d")
                fundamentals = _fetch_fundamentals(symbol)
                sig = strat.evaluate(bars, {"symbol": symbol,
                                            "fundamentals": fundamentals})
                report["per_symbol"].append({
                    "symbol": symbol,
                    "screen": True,
                    "signal": sig.action, "reason": sig.reason,
                    "stop": sig.stop, "target": sig.target,
                    "confidence": sig.confidence,
                    "screen_score": sig.extra.get("screen_score"),
                    "passed": sig.extra.get("passed"),
                    "failed": sig.extra.get("failed"),
                    "unavailable": sig.extra.get("unavailable"),
                    "intrinsic_value": sig.extra.get("intrinsic_value"),
                    "margin_of_safety": sig.extra.get("margin_of_safety"),
                    "fundamentals_note": ("avg EPS is the true 3y average of "
                                          "annual EPS from Screener.in; current "
                                          "ratio and the 20y dividend record are "
                                          "still unavailable from this source"),
                    "price": bars[-1]["close"],
                    "as_of": _bar_date(bars[-1]),
                })
            except Exception as exc:
                report["errors"].append(f"{symbol}: {exc}")
        report["verdict"] = "SCREEN ONLY"
        report["verdict_reasons"] = [
            "graham_value is a point-in-time screen, not a historical return "
            "backtest: point-in-time fundamentals history is not available "
            "from the free API, so no return / win-rate / drawdown is claimed."]
        report["disabled"] = False
        report["benchmark"] = "Nifty 50 (^NSEI) — for return comparison once a " \
                              "historical fundamentals source exists"
        return report

    # --- return backtest ------------------------------------------------------
    nifty_return = _fetch_nifty_return(days) if not intraday else None
    for symbol in symbols:
        try:
            bars = _fetch_bars(symbol, days, interval)
        except RuntimeError as exc:
            report["errors"].append(f"{symbol}: {exc}")
            continue
        m = backtest_symbol(strategy, symbol, bars)
        m["buy_hold_max_drawdown_pct"] = _bh_drawdown(
            [b["close"] for b in bars])
        m["nifty_return_pct"] = (round(nifty_return, 2)
                                 if nifty_return is not None else None)
        # Informational only: what half-Kelly would size from this
        # window's own measured expectancy. The replay above still used
        # fixed-fractional sizing, so no number here changes.
        m["kelly_suggestion"] = _kelly_suggestion(m["round_trip_pnls"],
                                                  START_CASH)
        m["metrics"] = _segment_metrics(m, [b["close"] for b in bars])
        report["per_symbol"].append(m)

    ok = report["per_symbol"]
    total_rt = sum(m["round_trips"] for m in ok)
    all_pnls = []
    for m in ok:
        # expectancy aggregated from per-symbol expectancy x round trips
        if m["expectancy_per_trade_rs"] is not None and m["round_trips"]:
            all_pnls.append(m["expectancy_per_trade_rs"] * m["round_trips"])
    agg_expectancy = (round(sum(all_pnls) / total_rt, 2)
                      if total_rt else None)
    agg_return = (round(sum(m["strategy_return_pct"] for m in ok) / len(ok), 2)
                  if ok else None)
    agg_bh = (round(sum(m["buy_hold_return_pct"] for m in ok) / len(ok), 2)
              if ok else None)
    agg_dd = (round(max(m["max_drawdown_pct"] for m in ok), 2) if ok else None)
    report["aggregate"] = {
        "strategy_return_pct": agg_return,
        "buy_hold_return_pct": agg_bh,
        "nifty_return_pct": (round(nifty_return, 2)
                             if nifty_return is not None else None),
        "round_trips": total_rt,
        "short_round_trips": sum(m["short_round_trips"] for m in ok),
        "trades": sum(m["trades"] for m in ok),
        "expectancy_per_trade_rs": agg_expectancy,
        "max_drawdown_pct": agg_dd,
        # Mean across symbols (each symbol's metrics computed on its own
        # equity curve); buy-and-hold likewise. None where uncomputable.
        "metrics": (_mean_metrics([m["metrics"]["strategy"] for m in ok])
                    if ok else None),
        "buy_hold_metrics": (_mean_metrics([m["metrics"]["buy_hold"] for m in ok])
                             if ok else None),
    }
    report["benchmark"] = ("Nifty 50 (^NSEI)" if not intraday
                           else "flat/cash (intraday expectancy)")

    # --- verdict (v3): no PASS without an out-of-sample result ---------------
    # This plain backtest is entirely in-sample, so the best it can report
    # is PROVISIONAL. A PASS needs --walkforward (OOS expectancy > 0).
    reasons, disabled = [], False
    checks = {
        "backtest completed for all symbols": len(ok) == len(symbols),
        "at least 10 round trips overall (study: judge expectancy over "
        ">= 50 occurrences)": total_rt >= 10,
        "expectancy per setup after costs > 0": (
            agg_expectancy is not None and agg_expectancy > 0),
    }
    if not intraday:
        checks["strategy drawdown < buy-and-hold drawdown on >= half the symbols"] = (
            bool(ok) and sum(1 for m in ok
                             if m["max_drawdown_pct"] < m["buy_hold_max_drawdown_pct"])
            >= len(ok) / 2)
    for name, passed in checks.items():
        if not passed:
            reasons.append(f"FAIL: {name}")
    if agg_expectancy is not None and agg_expectancy <= 0:
        disabled = True
        reasons.append("DISABLED: negative after-cost expectancy — setup must "
                       "not be traded until re-tested (ARCHITECTURE.md sec. 5)")
    if total_rt and total_rt < 50:
        reasons.append(f"NOTE: only {total_rt} round trips — below the "
                       f"50-occurrence standard; treat the verdict as provisional")
    reasons.append("NOTE: in-sample only — no out-of-sample result, so no PASS "
                   "is possible here; run --walkforward for a PASS/FAIL verdict")
    report["checks"] = checks
    report["disabled"] = disabled
    report["verdict"] = ("FAIL" if (not all(checks.values()) or disabled)
                         else "PROVISIONAL")
    report["verdict_reasons"] = reasons
    return report


# ---------------------------------------------------------------------------
# Walk-forward validation
# ---------------------------------------------------------------------------

def _wfe_label(wfe):
    """Robustness label for a walk-forward efficiency value."""
    if wfe is None:
        return "not computable (IS return <= 0)"
    if wfe > 0.5:
        return "robust (> 0.5)"
    if wfe >= 0.3:
        return "weak (0.3-0.5)"
    return "likely overfit (< 0.3)"


def _pooled_expectancy(pnl_lists):
    """Mean P&L per round trip pooled across lists, or None."""
    all_pnls = [p for lst in pnl_lists for p in (lst or [])]
    if not all_pnls:
        return None
    return round(sum(all_pnls) / len(all_pnls), 2)


def walkforward(strategy, symbols, days=270, is_days=WF_IS_DAYS,
                oos_days=WF_OOS_DAYS, step_days=WF_STEP_DAYS,
                holdout_days=WF_HOLDOUT_DAYS):
    """Walk-forward validation + final hold-out. Returns a report dict.

    Daily strategies: fetches up to max(days, 730) calendar days so the
    180d IS + 90d OOS folds fit after the 60-bar hold-out is reserved
    (a 270d fetch yields only ~185 trading days). Intraday strategies:
    folds are counted in sessions (IS 30 / OOS 10 / step 10, hold-out 5
    sessions) within the ~60-session window. Parameters are fixed from
    the strategy definition; nothing is tuned on any OOS segment. The
    hold-out is evaluated exactly once and never appears in any fold.
    """
    strat = strategies.get_strategy(strategy)
    if strat is None:
        raise KeyError(f"unknown strategy: {strategy} "
                       f"(registered: {sorted(strategies.STRATEGIES)})")
    symbols = list(symbols)
    intraday = strat.mode == "intraday"
    interval = "5m" if intraday else "1d"

    report = {"strategy": strategy, "mode": strat.mode,
              "source": strat.source, "rules": strat.rules,
              "symbols": symbols, "walkforward": True,
              "folds": [], "errors": [], "holdout": None}

    if strat.mode == "value":
        # Screen-only: no returns exist to walk forward. Delegate to the
        # plain screen report (same output as backtest()).
        rep = backtest(strategy, symbols, {"days": days})
        rep["walkforward"] = True
        return rep

    # --- fetch the full window once per symbol -------------------------------
    fetch_days = days
    fetch_note = ""
    if intraday:
        if days > 60:
            fetch_note = (f"intraday bars are limited to ~60 days by the free "
                          f"Yahoo API — window clamped from {days}d to 60d")
            fetch_days = 60
    else:
        if days < WF_FETCH_DAYS_DAILY:
            fetch_note = (f"fetch window raised from {days}d to "
                          f"{WF_FETCH_DAYS_DAILY}d so the {is_days}d IS + "
                          f"{oos_days}d OOS folds fit after the "
                          f"{holdout_days}-bar hold-out is reserved")
            fetch_days = WF_FETCH_DAYS_DAILY
    report["window"] = {"days_requested": days, "days_fetched": fetch_days,
                        "interval": interval,
                        "note": fetch_note or "as requested"}
    report["fold_params"] = (
        {"is_sessions": WF_IS_SESSIONS, "oos_sessions": WF_OOS_SESSIONS,
         "step_sessions": WF_STEP_SESSIONS,
         "holdout_sessions": WF_HOLDOUT_SESSIONS}
        if intraday else
        {"is_days": is_days, "oos_days": oos_days, "step_days": step_days,
         "holdout_days": holdout_days})

    bars_by_symbol = {}
    for symbol in symbols:
        try:
            if intraday:
                bars = _fetch_bars(symbol, fetch_days, interval)
            else:
                try:
                    bars = _fetch_yahoo_bars(symbol, fetch_days, interval)
                except RuntimeError:
                    bars = _fetch_bars(symbol, min(fetch_days, 365), interval)
            bars_by_symbol[symbol] = bars
        except RuntimeError as exc:
            report["errors"].append(f"{symbol}: {exc}")

    nifty_bars = None
    if not intraday:
        try:
            nifty_bars = _fetch_yahoo_bars(NIFTY, fetch_days, "1d")
        except RuntimeError:
            nifty_bars = None

    ok_symbols = [s for s in symbols if s in bars_by_symbol]
    if not ok_symbols:
        report["verdict"] = "FAIL"
        report["verdict_reasons"] = ["FAIL: no symbol fetched any bars"]
        report["disabled"] = False
        return report

    # --- split hold-out off; folds run on the rest ----------------------------
    if intraday:
        sessions = sorted({_bar_date(b) for s in ok_symbols
                           for b in bars_by_symbol[s]})
        holdout_sessions = set(sessions[-WF_HOLDOUT_SESSIONS:])
        wf_sessions = sessions[:-WF_HOLDOUT_SESSIONS]
        is_n, oos_n, step_n = WF_IS_SESSIONS, WF_OOS_SESSIONS, WF_STEP_SESSIONS
        min_oos, unit = WF_MIN_OOS_SESSIONS, "sessions"

        def _slice(bars, session_list):
            wanted = set(session_list)
            return [b for b in bars if _bar_date(b) in wanted]
    else:
        wf_len = min(len(bars_by_symbol[s]) for s in ok_symbols)
        holdout_n = holdout_days
        is_n, oos_n, step_n = is_days, oos_days, step_days
        min_oos, unit = WF_MIN_OOS_BARS, "bars"

        def _slice(bars, sl):
            return bars[sl]

    fold_starts = []
    start = 0
    while True:
        is_end = start + is_n
        oos_end = is_end + oos_n
        if intraday:
            if is_end > len(wf_sessions):
                break
            oos_avail = min(oos_n, len(wf_sessions) - is_end)
        else:
            if is_end > wf_len - holdout_n:
                break
            oos_avail = min(oos_n, wf_len - holdout_n - is_end)
        if oos_avail < min_oos:
            break
        fold_starts.append((start, is_end, is_end + oos_avail))
        start += step_n

    report["fold_params"]["unit"] = unit
    if not fold_starts:
        have = (len(wf_sessions) if intraday else wf_len - holdout_n)
        report["verdict"] = "FAIL"
        report["verdict_reasons"] = [
            f"FAIL: insufficient history for walk-forward — {have} {unit} "
            f"before the hold-out, need {is_n} IS + {min_oos} OOS"]
        report["disabled"] = False
        return report

    # --- run the folds ---------------------------------------------------------
    oos_pnls_all, is_pnls_all = [], []
    oos_returns, is_returns = [], []
    dd_beats, dd_total = 0, 0
    fold_oos_metrics, fold_oos_bh_metrics = [], []
    total_rt_oos = total_rt_is = 0
    total_short_rt_oos = total_short_rt_is = 0
    for (s0, s1, s2) in fold_starts:
        fold = {"fold": len(report["folds"]) + 1, "per_symbol": []}
        fold_sizing = {}
        if intraday:
            is_units, oos_units = wf_sessions[s0:s1], wf_sessions[s1:s2]
            fold["is_range"] = f"{is_units[0]} → {is_units[-1]}"
            fold["oos_range"] = f"{oos_units[0]} → {oos_units[-1]}"
        else:
            first = bars_by_symbol[ok_symbols[0]]
            fold["is_range"] = (f"{_bar_date(first[s0])} → "
                                f"{_bar_date(first[s1 - 1])}")
            fold["oos_range"] = (f"{_bar_date(first[s1])} → "
                                 f"{_bar_date(first[s2 - 1])}")
        fold_is_pnls, fold_oos_pnls = [], []
        for symbol in ok_symbols:
            bars = bars_by_symbol[symbol]
            if intraday:
                is_bars = _slice(bars, wf_sessions[s0:s1])
                oos_bars = _slice(bars, wf_sessions[s1:s2])
            else:
                # Per-symbol lengths can differ slightly; slice by index
                # within this symbol's own bars.
                is_bars = bars[s0:s1]
                oos_bars = bars[s1:s2]
            if len(is_bars) < 10 or len(oos_bars) < 5:
                continue
            # ADX gate: backtest_symbol computes ADX(14) from the bars
            # of each segment it replays and passes it as ctx["adx14"],
            # so the gate fires inside folds and the hold-out too. Note
            # the ADX is segment-local here: the first ~28 bars of each
            # IS / OOS / hold-out segment have no ADX yet and the gate
            # is skipped there (never guessed).
            is_m = backtest_symbol(strategy, symbol, is_bars)
            # Two-pass sizing: measure the IS expectancy for this
            # strategy/symbol from the fold's in-sample round trips,
            # then size this fold's OOS trades with it — half-Kelly
            # when the IS edge is positive, fixed-fractional when the
            # IS expectancy is missing or non-positive. Never guessed.
            is_exp = _expectancy_stats(is_m["round_trip_pnls"])
            oos_m = backtest_symbol(strategy, symbol, oos_bars,
                                    expectancy=is_exp)
            f_star = None
            if is_exp is not None:
                f_star = risk.kelly_fraction(is_exp["win_rate"],
                                             is_exp["avg_win"],
                                             is_exp["avg_loss"])
            if is_exp is None:
                sizing_reason = (
                    "fixed-fractional: IS expectancy missing — no IS "
                    "round trips with both wins and losses to measure "
                    "from")
            elif f_star is not None and f_star > 0:
                sizing_reason = (
                    f"half-kelly: IS f*={f_star:.4f} from "
                    f"{is_exp['n_round_trips']} IS round trips "
                    f"(win rate {is_exp['win_rate']:.2f}, avg win "
                    f"Rs {is_exp['avg_win']:.2f}, avg loss "
                    f"Rs {is_exp['avg_loss']:.2f})")
            else:
                sizing_reason = (
                    "fixed-fractional: IS expectancy non-positive "
                    f"(f*={f_star}) — no measured edge to size on")
            fold_sizing[symbol] = {
                "method": oos_m["sizing"],
                "kelly_fraction": (round(f_star, 4)
                                   if f_star is not None else None),
                "is_win_rate": (is_exp or {}).get("win_rate"),
                "is_avg_win_rs": (is_exp or {}).get("avg_win"),
                "is_avg_loss_rs": (is_exp or {}).get("avg_loss"),
                "is_round_trips": is_m["round_trips"],
                "reason": sizing_reason}
            total_short_rt_is += is_m["short_round_trips"]
            total_short_rt_oos += oos_m["short_round_trips"]
            oos_closes = [b["close"] for b in oos_bars]
            bh_dd = _bh_drawdown(oos_closes)
            dd_total += 1
            if oos_m["max_drawdown_pct"] < bh_dd:
                dd_beats += 1
            fold_is_pnls.append(is_m["round_trip_pnls"])
            fold_oos_pnls.append(oos_m["round_trip_pnls"])
            fold["per_symbol"].append({
                "symbol": symbol,
                "is_return_pct": is_m["strategy_return_pct"],
                "oos_return_pct": oos_m["strategy_return_pct"],
                "is_expectancy_rs": is_m["expectancy_per_trade_rs"],
                "oos_expectancy_rs": oos_m["expectancy_per_trade_rs"],
                "is_round_trips": is_m["round_trips"],
                "oos_round_trips": oos_m["round_trips"],
                "is_short_round_trips": is_m["short_round_trips"],
                "oos_short_round_trips": oos_m["short_round_trips"],
                "oos_sizing": oos_m["sizing"],
                "oos_metrics": _segment_metrics(oos_m, oos_closes),
            })
        is_pnls_all.extend(fold_is_pnls)
        oos_pnls_all.extend(fold_oos_pnls)
        is_ret = (round(sum(p["is_return_pct"] for p in fold["per_symbol"])
                        / len(fold["per_symbol"]), 2)
                  if fold["per_symbol"] else None)
        oos_ret = (round(sum(p["oos_return_pct"] for p in fold["per_symbol"])
                         / len(fold["per_symbol"]), 2)
                   if fold["per_symbol"] else None)
        is_exp = _pooled_expectancy(fold_is_pnls)
        oos_exp = _pooled_expectancy(fold_oos_pnls)
        fold["is_return_pct"] = is_ret
        fold["oos_return_pct"] = oos_ret
        fold["is_expectancy_rs"] = is_exp
        fold["oos_expectancy_rs"] = oos_exp
        fold["is_round_trips"] = sum(p["is_round_trips"]
                                     for p in fold["per_symbol"])
        fold["oos_round_trips"] = sum(p["oos_round_trips"]
                                      for p in fold["per_symbol"])
        fold["is_short_round_trips"] = sum(p["is_short_round_trips"]
                                           for p in fold["per_symbol"])
        fold["oos_short_round_trips"] = sum(p["oos_short_round_trips"]
                                            for p in fold["per_symbol"])
        # Two-pass sizing for this fold: per symbol, the method actually
        # used on the OOS leg and the measured IS expectancy behind it.
        fold["sizing"] = fold_sizing
        fold["tradeable"] = bool(is_exp is not None and is_exp > 0)
        fold["wfe"] = (round(oos_ret / is_ret, 3)
                       if is_ret and is_ret > 0 and oos_ret is not None
                       else None)
        fold["wfe_label"] = _wfe_label(fold["wfe"])
        fold["oos_metrics"] = _mean_metrics(
            [p["oos_metrics"]["strategy"] for p in fold["per_symbol"]])
        fold["oos_buy_hold_metrics"] = _mean_metrics(
            [p["oos_metrics"]["buy_hold"] for p in fold["per_symbol"]])
        if is_ret is not None:
            is_returns.append(is_ret)
        if oos_ret is not None:
            oos_returns.append(oos_ret)
        total_rt_is += fold["is_round_trips"]
        total_rt_oos += fold["oos_round_trips"]
        fold_oos_metrics.append(fold["oos_metrics"])
        fold_oos_bh_metrics.append(fold["oos_buy_hold_metrics"])
        report["folds"].append(fold)

    mean_is = (round(sum(is_returns) / len(is_returns), 2)
               if is_returns else None)
    mean_oos = (round(sum(oos_returns) / len(oos_returns), 2)
                if oos_returns else None)
    wfe = (round(mean_oos / mean_is, 3)
           if mean_is and mean_is > 0 and mean_oos is not None else None)
    oos_exp = _pooled_expectancy(oos_pnls_all)
    is_exp = _pooled_expectancy(is_pnls_all)
    report["aggregate_oos"] = {
        "mean_is_return_pct": mean_is,
        "mean_oos_return_pct": mean_oos,
        "is_expectancy_rs": is_exp,
        "oos_expectancy_rs": oos_exp,
        "is_round_trips": total_rt_is,
        "oos_round_trips": total_rt_oos,
        "is_short_round_trips": total_short_rt_is,
        "oos_short_round_trips": total_short_rt_oos,
        "total_round_trips": total_rt_is + total_rt_oos,
        "drawdown_beats": f"{dd_beats}/{dd_total} OOS segments",
        "metrics": (_mean_metrics(fold_oos_metrics)
                    if fold_oos_metrics else None),
        "buy_hold_metrics": (_mean_metrics(fold_oos_bh_metrics)
                             if fold_oos_bh_metrics else None),
    }
    report["walkforward_efficiency"] = wfe
    report["wfe_label"] = _wfe_label(wfe)
    report["benchmark"] = ("Nifty 50 (^NSEI)" if not intraday
                           else "flat/cash (intraday expectancy)")

    # --- final hold-out: evaluated exactly once, never in any fold -----------
    holdout = {"per_symbol": [], "errors": []}
    holdout_pnls = []
    for symbol in ok_symbols:
        bars = bars_by_symbol[symbol]
        if intraday:
            ho_bars = _slice(bars, sorted(holdout_sessions))
        else:
            ho_bars = bars[len(bars) - holdout_n:]
        if len(ho_bars) < 5:
            holdout["errors"].append(f"{symbol}: hold-out too short "
                                     f"({len(ho_bars)} bars)")
            continue
        m = backtest_symbol(strategy, symbol, ho_bars)
        ho_closes = [b["close"] for b in ho_bars]
        m["buy_hold_max_drawdown_pct"] = _bh_drawdown(ho_closes)
        m["metrics"] = _segment_metrics(m, ho_closes)
        m["nifty_return_pct"] = (
            _nifty_return_for_dates(nifty_bars, m["start"], m["end"])
            if nifty_bars is not None else None)
        holdout_pnls.append(m["round_trip_pnls"])
        holdout["per_symbol"].append(m)
    ho_ok = holdout["per_symbol"]
    holdout["return_pct"] = (round(sum(m["strategy_return_pct"] for m in ho_ok)
                                   / len(ho_ok), 2) if ho_ok else None)
    holdout["buy_hold_return_pct"] = (round(sum(m["buy_hold_return_pct"]
                                                for m in ho_ok) / len(ho_ok), 2)
                                      if ho_ok else None)
    holdout["nifty_return_pct"] = (
        _nifty_return_for_dates(nifty_bars, ho_ok[0]["start"], ho_ok[-1]["end"])
        if nifty_bars is not None and ho_ok else None)
    holdout["expectancy_rs"] = _pooled_expectancy(holdout_pnls)
    holdout["round_trips"] = sum(m["round_trips"] for m in ho_ok)
    holdout["metrics"] = (_mean_metrics([m["metrics"]["strategy"]
                                         for m in ho_ok]) if ho_ok else None)
    holdout["buy_hold_metrics"] = (_mean_metrics([m["metrics"]["buy_hold"]
                                                  for m in ho_ok])
                                   if ho_ok else None)
    holdout["verdict"] = (
        "PASS" if (holdout["expectancy_rs"] is not None
                   and holdout["expectancy_rs"] > 0
                   and holdout["round_trips"] >= 10)
        else "FAIL")
    holdout["verdict_note"] = (
        "hold-out expectancy > 0 over >= 10 round trips"
        if holdout["verdict"] == "PASS"
        else "hold-out expectancy <= 0 or < 10 round trips — does not "
             "confirm the walk-forward result")
    report["holdout"] = holdout

    # --- walk-forward verdict --------------------------------------------------
    reasons, disabled = [], False
    checks = {
        "walk-forward completed for all symbols": (
            len(ok_symbols) == len(symbols) and not report["errors"]),
        "at least 10 OOS round trips overall": total_rt_oos >= 10,
        "OOS expectancy per setup after costs > 0": (
            oos_exp is not None and oos_exp > 0),
        "OOS drawdown < buy-and-hold drawdown on >= half the OOS segments": (
            dd_total > 0 and dd_beats >= dd_total / 2),
        "walk-forward efficiency >= 0.3 (not likely overfit)": (
            wfe is not None and wfe >= 0.3),
    }
    for name, passed in checks.items():
        if not passed:
            reasons.append(f"FAIL: {name}")
    if wfe is None:
        reasons.append("NOTE: walk-forward efficiency not computable — mean "
                       "IS return <= 0, so OOS/IS has no meaning")
    if oos_exp is not None and oos_exp <= 0:
        disabled = True
        reasons.append("DISABLED: negative after-cost OOS expectancy — setup "
                       "must not be traded until re-tested "
                       "(ARCHITECTURE.md sec. 5)")
    total_rt = total_rt_is + total_rt_oos
    if total_rt and total_rt < 50:
        reasons.append(f"NOTE: only {total_rt} round trips overall (IS+OOS) "
                       f"— below the 50-occurrence standard; treat the "
                       f"verdict as provisional")
    if holdout["verdict"] != "PASS":
        reasons.append(f"NOTE: final hold-out does not confirm "
                       f"({holdout['verdict_note']})")
    report["checks"] = checks
    report["disabled"] = disabled
    if all(checks.values()) and not disabled:
        report["verdict"] = ("PROVISIONAL" if total_rt < 50 else "PASS")
    else:
        report["verdict"] = "FAIL"
    report["verdict_reasons"] = reasons
    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _print_metrics_line(label, m):
    """One metrics line for a strategy or buy-and-hold metrics dict."""
    if not m:
        print(f"  {label} metrics: n/a")
        return
    print(f"  {label} metrics: Sharpe {_fmt(m.get('sharpe'))} | "
          f"Sortino {_fmt(m.get('sortino'))} | "
          f"Calmar {_fmt(m.get('calmar'))} | "
          f"CAGR {_fmt_pct(m.get('cagr'))} | "
          f"profit factor {_fmt(m.get('profit_factor'))} | "
          f"max DD {_fmt(m.get('max_drawdown_pct'))}% over "
          f"{m.get('max_drawdown_duration_bars') if m.get('max_drawdown_duration_bars') is not None else 'n/a'} bars")


def _print_report(report):
    print(f"\n=== backtest: {report['strategy']} (mode: {report['mode']}) ===")
    print(f"window: {report['window']['days']}d, interval "
          f"{report['window']['interval']} — {report['window']['note']}")
    print(f"benchmark: {report['benchmark']}")
    for m in report["per_symbol"]:
        if m.get("screen"):
            print(f"\n{m['symbol']} (as of {m['as_of']}, price Rs {m['price']})")
            print(f"  signal: {m['signal']} — {m['reason']}")
            print(f"  screen: {m['screen_score']} passed; failed: {m['failed']}; "
                  f"unavailable: {m['unavailable']}")
            print(f"  intrinsic value: Rs {m['intrinsic_value']} | "
                  f"margin of safety: {m['margin_of_safety']}")
            print(f"  note: {m['fundamentals_note']}")
            continue
        print(f"\n{m['symbol']} ({m['start']} → {m['end']}, {m['n_bars']} bars)")
        print(f"  strategy return: {m['strategy_return_pct']:+.2f}%  |  "
              f"buy-and-hold: {m['buy_hold_return_pct']:+.2f}%  |  "
              f"Nifty 50: {m['nifty_return_pct'] if m['nifty_return_pct'] is not None else 'n/a'}%")
        n_short = m.get("short_round_trips") or 0
        short_txt = f", of which {n_short} short" if n_short else ""
        print(f"  trades: {m['trades']} ({m['round_trips']} round trips"
              f"{short_txt})  |  "
              f"win rate: {m['win_rate_pct']}%")
        print(f"  max drawdown: strategy {m['max_drawdown_pct']:.2f}%  |  "
              f"buy-and-hold {m['buy_hold_max_drawdown_pct']:.2f}%")
        print(f"  expectancy/trade after costs: Rs {m['expectancy_per_trade_rs']} "
              f"({m['expectancy_r']}R)  |  final value on Rs 1,00,000: Rs {m['final_value']:,.2f}")
        ks = m.get("kelly_suggestion") or {}
        if ks.get("available"):
            print(f"  kelly suggestion (informational only — this replay sized "
                  f"fixed-fractionally): f*={ks['kelly_fraction']}, half-Kelly "
                  f"would risk Rs {ks['half_kelly_risk_rs']:,.2f}/trade vs "
                  f"fixed Rs {ks['fixed_fractional_risk_rs']:,.2f}/trade")
        elif ks:
            print(f"  kelly suggestion (informational only): {ks.get('reason')}")
        if m.get("open_short_position"):
            print(f"  open short position at end (marked, not covered): {m['open_short_position']}")
        if m.get("metrics"):
            _print_metrics_line("strategy", m["metrics"]["strategy"])
            _print_metrics_line("buy-and-hold", m["metrics"]["buy_hold"])
        if m["open_position"]:
            print(f"  open position at end (marked, not sold): {m['open_position']}")
        if m["skipped"]:
            print(f"  skipped entries: {m['skipped']}")
    for e in report["errors"]:
        print(f"[ERROR] {e}")
    if "aggregate" in report:
        a = report["aggregate"]
        nifty_txt = (f"{a['nifty_return_pct']:+.2f}%"
                     if a["nifty_return_pct"] is not None else "n/a")
        print(f"\naggregate: strategy {a['strategy_return_pct']:+.2f}% vs "
              f"buy-and-hold {a['buy_hold_return_pct']:+.2f}% vs Nifty "
              f"{nifty_txt} | round trips {a['round_trips']} | "
              f"expectancy/trade Rs {a['expectancy_per_trade_rs']} | "
              f"max DD {a['max_drawdown_pct']:.2f}%")
        if a.get("metrics"):
            _print_metrics_line("aggregate strategy (mean across symbols)",
                                a["metrics"])
            _print_metrics_line("aggregate buy-and-hold (mean across symbols)",
                                a["buy_hold_metrics"])
    print(f"\nVERDICT: {report['verdict']}")
    for r in report["verdict_reasons"]:
        print(f"  - {r}")
    if report.get("disabled"):
        print("  SETUP DISABLED (negative after-cost expectancy).")


def _print_walkforward_report(report):
    print(f"\n=== walk-forward: {report['strategy']} "
          f"(mode: {report['mode']}) ===")
    if not report.get("folds"):
        for e in report.get("errors", []):
            print(f"[ERROR] {e}")
        print(f"\nVERDICT: {report['verdict']}")
        for r in report["verdict_reasons"]:
            print(f"  - {r}")
        return
    w = report["window"]
    print(f"fetched: {w['days_fetched']}d (requested {w['days_requested']}d), "
          f"interval {w['interval']} — {w['note']}")
    print(f"fold params: {report['fold_params']} | benchmark: "
          f"{report['benchmark']}")
    print("rules: parameters fixed from the strategy definition — nothing "
          "is tuned on any OOS segment; IS is used only to judge whether "
          "the strategy was tradeable in that fold (IS expectancy > 0).")
    for fold in report["folds"]:
        print(f"\nfold {fold['fold']}: IS {fold['is_range']} | "
              f"OOS {fold['oos_range']}")
        print(f"  IS return: {fold['is_return_pct']:+.2f}% | "
              f"OOS return: {fold['oos_return_pct']:+.2f}% | "
              f"WFE: {fold['wfe'] if fold['wfe'] is not None else 'n/a'} "
              f"({fold['wfe_label']})")
        print(f"  IS expectancy: Rs {fold['is_expectancy_rs']} "
              f"({fold['is_round_trips']} RT) | OOS expectancy: Rs "
              f"{fold['oos_expectancy_rs']} ({fold['oos_round_trips']} RT) | "
              f"tradeable in IS: {'yes' if fold['tradeable'] else 'no'}")
        print(f"  short round trips: IS {fold.get('is_short_round_trips', 0)} | "
              f"OOS {fold.get('oos_short_round_trips', 0)}")
        for sym, s in (fold.get("sizing") or {}).items():
            print(f"  sizing {sym}: {s['method']} — {s['reason']}")
        _print_metrics_line("  OOS strategy (mean across symbols)",
                            fold["oos_metrics"])
        _print_metrics_line("  OOS buy-and-hold (mean across symbols)",
                            fold["oos_buy_hold_metrics"])
    for e in report["errors"]:
        print(f"[ERROR] {e}")
    a = report.get("aggregate_oos") or {}
    mean_is, mean_oos = a.get('mean_is_return_pct'), a.get('mean_oos_return_pct')
    print(f"\naggregate OOS: mean IS return "
          f"{f'{mean_is:+.2f}%' if mean_is is not None else 'n/a'} | mean OOS return "
          f"{f'{mean_oos:+.2f}%' if mean_oos is not None else 'n/a'} | "
          f"OOS expectancy Rs {a.get('oos_expectancy_rs')} "
          f"({a.get('oos_round_trips')} RT, of which "
          f"{a.get('oos_short_round_trips', 0)} short) | IS expectancy Rs "
          f"{a.get('is_expectancy_rs')} ({a.get('is_round_trips')} RT, of which "
          f"{a.get('is_short_round_trips', 0)} short)")
    print(f"walk-forward efficiency: "
          f"{report['walkforward_efficiency'] if report['walkforward_efficiency'] is not None else 'n/a'} "
          f"({report['wfe_label']}) | drawdown beats: "
          f"{a.get('drawdown_beats')}")
    if a.get("metrics"):
        _print_metrics_line("aggregate OOS strategy (mean across folds)",
                            a["metrics"])
        _print_metrics_line("aggregate OOS buy-and-hold (mean across folds)",
                            a["buy_hold_metrics"])
    ho = report.get("holdout") or {}
    print(f"\n--- final hold-out (evaluated once, never in any fold) ---")
    for m in ho.get("per_symbol", []):
        print(f"  {m['symbol']} ({m['start']} → {m['end']}, {m['n_bars']} bars): "
              f"strategy {m['strategy_return_pct']:+.2f}% vs buy-and-hold "
              f"{m['buy_hold_return_pct']:+.2f}% vs Nifty "
              f"{m['nifty_return_pct'] if m['nifty_return_pct'] is not None else 'n/a'}% | "
              f"{m['round_trips']} RT | expectancy Rs "
              f"{m['expectancy_per_trade_rs']}")
        if m.get("metrics"):
            _print_metrics_line("  hold-out strategy", m["metrics"]["strategy"])
            _print_metrics_line("  hold-out buy-and-hold",
                                m["metrics"]["buy_hold"])
    for e in ho.get("errors", []):
        print(f"[ERROR] hold-out {e}")
    ho_ret = ho.get('return_pct')
    ho_bh = ho.get('buy_hold_return_pct')
    print(f"  hold-out aggregate: strategy "
          f"{f'{ho_ret:+.2f}%' if ho_ret is not None else 'n/a'} vs buy-and-hold "
          f"{f'{ho_bh:+.2f}%' if ho_bh is not None else 'n/a'} vs Nifty "
          f"{ho.get('nifty_return_pct') if ho.get('nifty_return_pct') is not None else 'n/a'}% | "
          f"{ho.get('round_trips')} RT | expectancy Rs "
          f"{ho.get('expectancy_rs')} | verdict {ho.get('verdict')} — "
          f"{ho.get('verdict_note')}")
    if ho.get("metrics"):
        _print_metrics_line("  hold-out aggregate strategy",
                            ho["metrics"])
        _print_metrics_line("  hold-out aggregate buy-and-hold",
                            ho["buy_hold_metrics"])
    print(f"\nVERDICT: {report['verdict']}")
    for r in report["verdict_reasons"]:
        print(f"  - {r}")
    if report.get("disabled"):
        print("  SETUP DISABLED (negative after-cost OOS expectancy).")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Backtest a paper-trading strategy")
    ap.add_argument("--strategy", default="sma_rsi",
                    help="strategy name (use --all for every registered "
                         "strategy, including researched_* from agent.db)")
    ap.add_argument("--symbols", default=",".join(SYMBOLS),
                    help="comma-separated, e.g. RELIANCE.NS,TCS.NS")
    ap.add_argument("--days", type=int, default=270)
    ap.add_argument("--all", action="store_true",
                    help="backtest every registered strategy")
    ap.add_argument("--walkforward", action="store_true",
                    help="walk-forward validation + final hold-out; "
                         "only this mode can report PASS")
    args = ap.parse_args(argv)
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    names = sorted(strategies.STRATEGIES) if args.all else [args.strategy]
    if args.all:
        loaded, load_errors = _load_researched_strategies()
        names = sorted(strategies.STRATEGIES)
        if loaded:
            print(f"researched strategies re-registered from agent.db: "
                  f"{', '.join(loaded)}")
        for e in load_errors:
            print(f"[NOTE] researched strategies: {e}")
    elif args.strategy.startswith("researched_"):
        # Single researched strategy: re-register from agent.db first.
        loaded, load_errors = _load_researched_strategies()
        if loaded:
            print(f"researched strategies re-registered from agent.db: "
                  f"{', '.join(loaded)}")
        for e in load_errors:
            print(f"[NOTE] researched strategies: {e}")
        if args.strategy not in strategies.STRATEGIES:
            print(f"[FAIL] unknown strategy: {args.strategy} "
                  f"(registered: {sorted(strategies.STRATEGIES)})")
            return 2
    elif args.strategy not in strategies.STRATEGIES:
        print(f"[FAIL] unknown strategy: {args.strategy} "
              f"(registered: {sorted(strategies.STRATEGIES)})")
        return 2
    overall_ok = True
    for name in names:
        try:
            if args.walkforward:
                report = walkforward(name, symbols, days=args.days)
                if report["verdict"] == "SCREEN ONLY":
                    _print_report(report)
                else:
                    _print_walkforward_report(report)
            else:
                report = backtest(name, symbols, {"days": args.days})
                _print_report(report)
        except Exception as exc:
            print(f"[FAIL] {name}: {exc}")
            overall_ok = False
            continue
        if not args.all and report["verdict"] == "FAIL":
            overall_ok = False
    return 0 if overall_ok else 1


if __name__ == "__main__":
    sys.exit(main())

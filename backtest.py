"""Backtest harness (v2): replay a strategy over a real historical window.

Same no-lookahead rule as v1 — each bar's decision uses only bars up to
that bar. Every trade is charged the Indian cost model (risk.indian_costs)
on both legs; expectancy is reported AFTER costs.

Usage:
    python backtest.py                                  # sma_rsi, 3 symbols, 270d
    python backtest.py --strategy orb --symbols RELIANCE.NS --days 60
    python backtest.py --strategy vwap_pullback --days 30
    python backtest.py --all --days 270
    python backtest.py --strategy graham_value          # point-in-time screen

API (ARCHITECTURE.md sec. 1):
    backtest(strategy, symbols, window) -> BacktestReport (dict)

``window`` is {"days": int} or {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}.
Intraday strategies use 5-min bars; the free Yahoo API serves ~60 days of
intraday bars, so intraday windows are clamped to 60 days and the report
states the window honestly.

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
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

import risk
import strategies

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


def _fetch_fundamentals(symbol):
    """Current quote fundamentals (Yahoo v7 quote, free, no key).

    Only a snapshot: trailingEps stands in for the 3y-average EPS Graham
    wants (labelled as a proxy in the report), and several tests cannot be
    evaluated at all from this endpoint — they are reported unavailable,
    never guessed.
    """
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
    }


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


def backtest_symbol(strategy_name, symbol, bars, ctx=None, mode=None):
    """Replay one strategy over one symbol's bars. Returns a metrics dict.

    Single position at a time; sizing from risk.size_position (0.5% risk,
    capped at 25% of equity); bracket stop/target exits checked on each
    later bar's high/low; SELL signal exits at the close; intraday mode
    squares off at the first bar at/after 15:15 IST.
    """
    strat = strategies.get_strategy(strategy_name)
    if strat is None:
        raise KeyError(f"unknown strategy: {strategy_name}")
    mode = mode or strat.mode
    intraday = mode == "intraday"
    ctx = dict(ctx or {})
    ctx.setdefault("symbol", symbol)

    cash = START_CASH
    shares, avg_cost = 0, 0.0
    entry_stop, entry_target, entry_risk_rs = None, None, None
    trades, round_trips = [], []     # round_trips: pnl_after_costs (Rs)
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
                sig = strat.evaluate(eval_bars, ctx)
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
        # --- entries (never on the same bar as an exit) ----------------------
        if not shares and not exited_this_bar and len(eval_bars) >= strat.min_bars:
            sig = strat.evaluate(eval_bars, ctx)
            if sig.action == "BUY":
                stop = sig.stop if sig.stop is not None else price * 0.92
                if stop >= price:
                    skipped.append(f"{_bar_date(bar)}: stop {stop} >= entry {price}")
                else:
                    equity_now = cash
                    qty = risk.size_position(equity_now, 0.005, price, stop)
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
                            entry_risk_rs = round(0.005 * equity_now, 2)
                            cash -= qty * price + buy_cost
                            trades.append({"date": _bar_date(bar), "side": "BUY",
                                         "qty": qty, "price": round(price, 2),
                                         "reason": sig.reason,
                                         "buy_cost": round(buy_cost, 2)})
        value = cash + shares * price
        equity.append(value)
        peak = max(peak, value)
        max_dd = max(max_dd, (peak - value) / peak if peak else 0.0)

    final_value = cash + shares * bars[-1]["close"]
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
    return {
        "symbol": symbol,
        "start": _bar_date(bars[0]), "end": _bar_date(bars[-1]),
        "n_bars": len(bars),
        "strategy_return_pct": round(strat_return, 2),
        "buy_hold_return_pct": round(bh_return, 2),
        "trades": len(trades),
        "round_trips": n_rt,
        "win_rate_pct": round(100 * wins / n_rt, 1) if n_rt else None,
        "max_drawdown_pct": round(max_dd * 100, 2),
        "expectancy_per_trade_rs": expectancy_rs,
        "expectancy_r": expectancy_r,
        "total_costs_rs": round(total_costs, 2),
        "final_value": round(final_value, 2),
        "open_position": {"shares": shares, "avg_cost": round(avg_cost, 2)}
                         if shares else None,
        "skipped": skipped[:5],
    }


def _bh_drawdown(closes):
    peak, max_dd = closes[0], 0.0
    for c in closes:
        peak = max(peak, c)
        max_dd = max(max_dd, (peak - c) / peak)
    return round(max_dd * 100, 2)


# ---------------------------------------------------------------------------
# Report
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
                    "fundamentals_note": ("avg EPS is the latest TTM EPS "
                                          "(proxy, not a 3y average); several "
                                          "tests unavailable from the free API"),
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
        "trades": sum(m["trades"] for m in ok),
        "expectancy_per_trade_rs": agg_expectancy,
        "max_drawdown_pct": agg_dd,
    }
    report["benchmark"] = ("Nifty 50 (^NSEI)" if not intraday
                           else "flat/cash (intraday expectancy)")

    # --- verdict (defined before running; see module docstring) --------------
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
    report["checks"] = checks
    report["disabled"] = disabled
    report["verdict"] = "PASS" if all(checks.values()) and not disabled else "FAIL"
    report["verdict_reasons"] = reasons
    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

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
        print(f"  trades: {m['trades']} ({m['round_trips']} round trips)  |  "
              f"win rate: {m['win_rate_pct']}%")
        print(f"  max drawdown: strategy {m['max_drawdown_pct']:.2f}%  |  "
              f"buy-and-hold {m['buy_hold_max_drawdown_pct']:.2f}%")
        print(f"  expectancy/trade after costs: Rs {m['expectancy_per_trade_rs']} "
              f"({m['expectancy_r']}R)  |  final value on Rs 1,00,000: Rs {m['final_value']:,.2f}")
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
    print(f"\nVERDICT: {report['verdict']}")
    for r in report["verdict_reasons"]:
        print(f"  - {r}")
    if report.get("disabled"):
        print("  SETUP DISABLED (negative after-cost expectancy).")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Backtest a paper-trading strategy")
    ap.add_argument("--strategy", default="sma_rsi",
                    choices=sorted(strategies.STRATEGIES))
    ap.add_argument("--symbols", default=",".join(SYMBOLS),
                    help="comma-separated, e.g. RELIANCE.NS,TCS.NS")
    ap.add_argument("--days", type=int, default=270)
    ap.add_argument("--all", action="store_true",
                    help="backtest every registered strategy")
    args = ap.parse_args(argv)
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    names = sorted(strategies.STRATEGIES) if args.all else [args.strategy]
    overall_ok = True
    for name in names:
        try:
            report = backtest(name, symbols, {"days": args.days})
        except Exception as exc:
            print(f"[FAIL] {name}: {exc}")
            overall_ok = False
            continue
        _print_report(report)
        if not args.all and report["verdict"] == "FAIL":
            overall_ok = False
    return 0 if overall_ok else 1


if __name__ == "__main__":
    sys.exit(main())

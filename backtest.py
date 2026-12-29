"""Backtest harness: runs the agent's strategy over historical data.

Same rules as agent.py (SMA20/SMA50 crossover + RSI filter, 25% position
cap, 8% stop-loss), applied day by day with no lookahead — each day's
decision uses only closes up to that day.

For each symbol it reports:
  - strategy return vs buy-and-hold return (same period)
  - number of trades, win rate (profitable round trips)
  - max drawdown of the strategy equity curve

Pass/fail (defined before running, printed at the end):
  - PASS: backtest completes for every symbol, at least one trade happened
    overall, and the strategy's max drawdown is smaller than buy-and-hold's
    on at least half the symbols (risk control is the claim being tested —
    this simple crossover is NOT expected to beat buy-and-hold on return).

Usage:
    python backtest.py
"""

import sys

import indicators
import market
import portfolio

SYMBOLS = ["RELIANCE.NS", "TCS.NS", "INFY.NS"]
START_CASH = 100_000.0


def backtest_symbol(symbol, bars):
    """Replay the strategy over one symbol's bars. Returns metrics dict."""
    closes = [b["close"] for b in bars]
    cash = START_CASH
    shares = 0
    avg_cost = 0.0
    trades = []          # (date, side, shares, price)
    round_trips = []     # realised P&L per completed buy->sell
    equity = []
    peak = START_CASH
    max_dd = 0.0

    for i in range(50, len(closes)):  # need 50 bars before SMA50 exists
        price = closes[i]
        sig = indicators.latest_signal(closes[: i + 1])
        if shares and price <= avg_cost * (1 - portfolio.STOP_LOSS_FRACTION):
            action, reason = "SELL", "stop-loss"
        elif sig["signal"] == "BUY" and shares == 0:
            action, reason = "BUY", sig["reason"]
        elif sig["signal"] == "SELL" and shares > 0:
            action, reason = "SELL", sig["reason"]
        else:
            action = None

        if action == "BUY":
            cap = (cash + shares * price) * portfolio.MAX_POSITION_FRACTION
            n = int(cap // price)
            if n > 0:
                avg_cost = price
                shares = n
                cash -= n * price
                trades.append((bars[i]["date"], "BUY", n, price))
        elif action == "SELL" and shares > 0:
            pnl = (price - avg_cost) * shares
            round_trips.append(pnl)
            cash += shares * price
            trades.append((bars[i]["date"], "SELL", shares, price))
            shares = 0

        value = cash + shares * price
        equity.append(value)
        peak = max(peak, value)
        max_dd = max(max_dd, (peak - value) / peak)

    final_value = cash + shares * closes[-1]
    bh_return = (closes[-1] / closes[50] - 1) * 100
    strat_return = (final_value / START_CASH - 1) * 100
    wins = sum(1 for x in round_trips if x > 0)
    return {
        "symbol": symbol,
        "start": bars[50]["date"], "end": bars[-1]["date"],
        "strategy_return_pct": round(strat_return, 2),
        "buy_hold_return_pct": round(bh_return, 2),
        "trades": len(trades),
        "round_trips": len(round_trips),
        "win_rate_pct": round(100 * wins / len(round_trips), 1) if round_trips else None,
        "max_drawdown_pct": round(max_dd * 100, 2),
        "final_value": round(final_value, 2),
    }


def bh_drawdown(closes):
    peak, max_dd = closes[0], 0.0
    for c in closes:
        peak = max(peak, c)
        max_dd = max(max_dd, (peak - c) / peak)
    return round(max_dd * 100, 2)


def main():
    results = []
    for symbol in SYMBOLS:
        try:
            bars = market.fetch_history(symbol)
        except RuntimeError as exc:
            print(f"[FAIL] {symbol}: {exc}")
            results.append({"symbol": symbol, "error": str(exc)})
            continue
        m = backtest_symbol(symbol, bars)
        m["buy_hold_max_drawdown_pct"] = bh_drawdown([b["close"] for b in bars[50:]])
        results.append(m)
        print(f"\n{symbol} ({m['start']} → {m['end']})")
        print(f"  strategy return: {m['strategy_return_pct']:+.2f}%  |  buy-and-hold: {m['buy_hold_return_pct']:+.2f}%")
        print(f"  trades: {m['trades']} ({m['round_trips']} round trips)  |  win rate: {m['win_rate_pct']}%")
        print(f"  max drawdown: strategy {m['max_drawdown_pct']:.2f}%  |  buy-and-hold {m['buy_hold_max_drawdown_pct']:.2f}%")
        print(f"  final value on ₹1,00,000: ₹{m['final_value']:,.2f}")

    print("\n=== PASS / FAIL ===")
    ok = [r for r in results if "error" not in r]
    checks = {
        "backtest completed for all symbols": len(ok) == len(SYMBOLS),
        "at least one trade overall": sum(r["trades"] for r in ok) > 0,
        "strategy drawdown < buy-and-hold drawdown on >= half the symbols":
            sum(1 for r in ok if r["max_drawdown_pct"] < r["buy_hold_max_drawdown_pct"]) >= len(ok) / 2,
    }
    for name, passed in checks.items():
        print(f"  [{'PASS' if passed else 'FAIL'}] {name}")
    overall = all(checks.values())
    print(f"OVERALL: {'PASS' if overall else 'FAIL'}")
    return 0 if overall else 1


if __name__ == "__main__":
    sys.exit(main())

"""Paper-trading agent — planner / reasoning loop.

PAPER TRADING ONLY. Simulated cash, no broker, no real orders, no login.

Each run:
  1. Observe  — fetch 1y daily closes for each watchlist symbol.
  2. Recall  — look up past episodes for that symbol (did the last
               decision work? what was the portfolio value then?).
  3. Plan    — for each symbol: compute SMA/RSI signal, then decide.
  4. Risk    — position-size check (max 25% of portfolio per symbol)
               and stop-loss check (sell if down 8% from average cost).
  5. Revise  — if a risk check fails, skip the trade and record why;
               if a data fetch fails, skip that symbol and continue.
  6. Act     — record simulated trades in portfolio.json.
  7. Remember— append an episodic memory of the run and its outcome.

Usage:
    python agent.py                 # run once on the default watchlist
    python agent.py RELIANCE.NS     # run on specific symbols
    python agent.py --show           # show portfolio state, no trading
    python agent.py --recall RELIANCE.NS
"""

import argparse
import sys

import indicators
import market
import portfolio

WATCHLIST = ["RELIANCE.NS", "TCS.NS", "INFY.NS"]


def evaluate_symbol(p, symbol, bars, prices=None):
    """One symbol: signal + risk checks -> decision dict (no trade yet)."""
    closes = [b["close"] for b in bars]
    price = closes[-1]
    prices = prices or {symbol: price}
    sig = indicators.latest_signal(closes)
    holding = p["holdings"].get(symbol)

    decision = {"symbol": symbol, "price": price, "signal": sig["signal"],
                "reason": sig["reason"], "sma20": sig["sma20"],
                "sma50": sig["sma50"], "rsi": sig["rsi"], "action": "HOLD",
                "detail": ""}

    # Stop-loss overrides everything: protect capital first.
    if holding and portfolio.stop_loss_hit(p, symbol, price):
        decision["action"] = "SELL"
        decision["detail"] = (f"stop-loss: price {price} is 8%+ below avg cost "
                              f"{holding['avg_cost']:.2f}")
        return decision

    if sig["signal"] == "BUY" and not holding:
        shares, why = portfolio.position_size(p, prices, symbol, price)
        if shares > 0:
            decision["action"] = "BUY"
            decision["detail"] = f"buy {shares} shares ({why})"
            decision["shares"] = shares
        else:
            decision["detail"] = f"BUY signal but trade skipped: {why}"
    elif sig["signal"] == "SELL" and holding:
        decision["action"] = "SELL"
        decision["detail"] = f"sell {holding['shares']} shares ({sig['reason']})"
        decision["shares"] = holding["shares"]
    elif holding:
        decision["detail"] = f"holding {holding['shares']} shares @ avg {holding['avg_cost']:.2f}"
    else:
        decision["detail"] = "no position, no buy signal"
    return decision


def run(symbols=None):
    symbols = symbols or WATCHLIST
    p = portfolio.load_portfolio()
    print(f"[observe] cash ₹{p['cash']:,.2f} | holdings: "
          f"{ {s: h['shares'] for s, h in p['holdings'].items()} or 'none' }")

    decisions, prices = [], {}
    for symbol in symbols:
        past = portfolio.recall(symbol)
        if past:
            last = past[0]
            print(f"[recall] {symbol}: last run {last['date']}, "
                  f"portfolio was ₹{last['portfolio_value']:,.2f}")
        try:
            bars = market.fetch_history(symbol)
        except RuntimeError as exc:
            print(f"[skip] {symbol}: {exc}")
            decisions.append(f"{symbol}: SKIPPED ({exc})")
            continue
        prices[symbol] = bars[-1]["close"]
        d = evaluate_symbol(p, symbol, bars, prices)
        print(f"[plan] {symbol} @ ₹{d['price']:,.2f} | SMA20 {d['sma20']} SMA50 {d['sma50']} "
              f"RSI {d['rsi']} | signal {d['signal']} ({d['reason']}) -> {d['action']}: {d['detail']}")
        if d["action"] == "BUY":
            portfolio.record_trade(p, symbol, "BUY", d["shares"], d["price"], d["reason"])
            print(f"[trade] BUY {d['shares']} {symbol} @ ₹{d['price']:,.2f}")
        elif d["action"] == "SELL":
            portfolio.record_trade(p, symbol, "SELL", d["shares"], d["price"], d["reason"])
            print(f"[trade] SELL {d['shares']} {symbol} @ ₹{d['price']:,.2f}")
        decisions.append(f"{symbol}: {d['action']} — {d['detail']}")

    value = portfolio.portfolio_value(p, prices)
    portfolio.record_episode(decisions, value, p["cash"])
    print(f"[summary] portfolio value ₹{value:,.2f} (cash ₹{p['cash']:,.2f}, "
          f"holdings { {s: h['shares'] for s, h in p['holdings'].items()} or 'none' })")
    print(f"[memory] episode recorded; total trades so far: {len(p['trades'])}")
    return p


def main(argv=None):
    ap = argparse.ArgumentParser(description="Paper-trading agent (simulated money only).")
    ap.add_argument("symbols", nargs="*", help="Symbols to evaluate, e.g. RELIANCE.NS")
    ap.add_argument("--show", action="store_true", help="Show portfolio state, no trading")
    ap.add_argument("--recall", help="Show past episodes mentioning this symbol")
    args = ap.parse_args(argv)

    if args.show:
        p = portfolio.load_portfolio()
        print(f"cash: ₹{p['cash']:,.2f}")
        print(f"holdings: {p['holdings'] or 'none'}")
        print(f"trades: {len(p['trades'])}")
        for t in p["trades"]:
            print(f"  {t['date']} {t['side']} {t['shares']} {t['symbol']} @ ₹{t['price']:,.2f} ({t['reason']})")
        return 0
    if args.recall:
        for e in portfolio.recall(args.recall):
            print(f"{e['date']} — value ₹{e['portfolio_value']:,.2f}: {e['decisions']}")
        return 0
    run(args.symbols or None)
    return 0


if __name__ == "__main__":
    sys.exit(main())

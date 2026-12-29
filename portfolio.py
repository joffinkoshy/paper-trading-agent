"""Persistent paper portfolio + episodic memory, stored as JSON.

portfolio.json:
  cash      — simulated INR cash (starts at 100,000; NOT real money)
  holdings  — {symbol: {"shares": n, "avg_cost": price}}
  trades    — every simulated trade, in order
  created   — first-run timestamp

memory.json (episodic):
  one record per agent run: the decision per symbol, the reason, and the
  mark-to-market P&L of the portfolio at that time, so later runs can
  recall what happened last time and whether it worked.
"""

import json
import os
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_PORTFOLIO = os.path.join(_HERE, "portfolio.json")
_MEMORY = os.path.join(_HERE, "memory.json")

STARTING_CASH = 100_000.0
MAX_POSITION_FRACTION = 0.25   # never put more than 25% of portfolio value in one symbol
STOP_LOSS_FRACTION = 0.08      # sell a holding if it falls 8% below its average cost


def _load(path, default):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return default


def _save(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load_portfolio():
    return _load(_PORTFOLIO, {"cash": STARTING_CASH, "holdings": {}, "trades": [],
                               "created": time.strftime("%Y-%m-%d")})


def save_portfolio(p):
    _save(_PORTFOLIO, p)


def portfolio_value(p, prices):
    """Total value = cash + holdings marked at latest prices."""
    value = p["cash"]
    for sym, h in p["holdings"].items():
        if sym in prices:
            value += h["shares"] * prices[sym]
    return value


def position_size(p, prices, symbol, price):
    """Risk tool: how many shares may be bought, respecting the 25% cap.

    Returns (shares, reason). shares == 0 means the risk check blocked it.
    """
    total = portfolio_value(p, prices)
    cap = total * MAX_POSITION_FRACTION
    already = p["holdings"].get(symbol, {}).get("shares", 0) * price
    room = cap - already
    if room <= 0:
        return 0, f"position cap reached ({MAX_POSITION_FRACTION:.0%} of portfolio)"
    shares = int(room // price)
    if shares <= 0:
        return 0, f"share price {price} exceeds the {room:.0f} room under the position cap"
    return shares, "within position cap"


def stop_loss_hit(p, symbol, price):
    """Risk tool: True if the holding is down 8%+ from its average cost."""
    h = p["holdings"].get(symbol)
    if not h:
        return False
    return price <= h["avg_cost"] * (1 - STOP_LOSS_FRACTION)


def record_trade(p, symbol, side, shares, price, reason):
    p["trades"].append({
        "date": time.strftime("%Y-%m-%d"), "symbol": symbol, "side": side,
        "shares": shares, "price": round(price, 2), "reason": reason,
    })
    if side == "BUY":
        h = p["holdings"].get(symbol, {"shares": 0, "avg_cost": 0.0})
        total_cost = h["shares"] * h["avg_cost"] + shares * price
        h["shares"] += shares
        h["avg_cost"] = total_cost / h["shares"]
        p["holdings"][symbol] = h
        p["cash"] -= shares * price
    else:
        h = p["holdings"][symbol]
        h["shares"] -= shares
        p["cash"] += shares * price
        if h["shares"] == 0:
            del p["holdings"][symbol]
    save_portfolio(p)


def record_episode(decisions, portfolio_value_now, cash):
    """Append one episodic memory of this run's decisions and outcome."""
    data = _load(_MEMORY, {"episodes": []})
    data["episodes"].append({
        "date": time.strftime("%Y-%m-%d %H:%M"),
        "decisions": decisions,
        "portfolio_value": round(portfolio_value_now, 2),
        "cash": round(cash, 2),
    })
    _save(_MEMORY, data)


def recall(symbol, top_k=3):
    """Past episodes whose decisions mention this symbol (most recent first)."""
    data = _load(_MEMORY, {"episodes": []})
    hits = [e for e in data["episodes"]
            if any(symbol in d for d in e["decisions"])]
    return hits[-top_k:][::-1]

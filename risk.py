"""Risk engine — position sizing, bracket/trailing stops, limits, Indian costs.

Paper trading only. No broker, no real money.

Rules encoded (see docs/indian-day-trading-study.md, Gujral):
  * risk per trade 0.5% of capital (1% absolute ceiling) — study sec. 2.9
  * qty = (capital x risk_per_trade) / (entry - stop) — study sec. 2.11
  * every trade carries a bracket stop; stop never widens — sec. 2.10
  * trailing stop activates at 1R profit — sec. 2.10
  * target >= 1.5x stop distance, else the setup is rejected — sec. 2.12
  * daily-loss halt at -2% of capital; max 3 consecutive losses — sec. 2.15
  * max 1-2 trades/day — sec. 2.15
  * hard square-off 15:15 IST, no overnight intraday holds — sec. 2.13

Cost rates: read from ``config.py`` (POLICY / COSTS, verified 2026-12-29
against Zerodha's charges page) when that module exists; otherwise the
fallback defaults below apply. The defaults are the rates
commonly published for Indian discount brokers / NSE as of Dec 2026
(brokerage 0.03% or Rs 20/order whichever lower, STT, NSE transaction
charges 0.00297%, GST 18% on brokerage+exchange charges, SEBI Rs 10/crore,
stamp duty). Slippage (0.05%/leg) is a stated estimate, not a verified
rate. If config.py supplies different rates, config wins. Verify against
live NSE/SEBI circulars before treating any rate as authoritative.

Public contract (ARCHITECTURE.md sec. 1):
  size_position(capital, risk, entry, stop) -> int qty
  indian_costs(turnover, side="buy", mode="delivery") -> dict breakdown
  check_limits(state) -> {"ok": bool, "reason": str, "checks": [...]}
"""

from datetime import datetime, time as dtime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

# --- policy defaults (overridden by config.py when present) -----------------
_DEFAULT_POLICY = {
    "risk_per_trade": 0.005,       # 0.5% of capital per trade
    "risk_per_trade_max": 0.01,    # 1% absolute ceiling
    "max_daily_loss_pct": 0.02,    # halt the day at -2% of capital
    "max_trades_per_day": 2,
    "max_consecutive_losses": 3,
    "min_risk_reward": 1.5,
    "square_off_time": "15:15",    # IST, intraday positions flat by now
    "session_open": "09:15",       # NSE cash session open (IST)
    "session_close": "15:30",
    "max_position_fraction": 0.25,  # v1 rule: <=25% of portfolio per symbol
}

# --- Indian cost rates (fractions of turnover unless noted) -----------------
# Two shapes are understood. config.py (real, verified 2026-12-29 against
# Zerodha's charges page) nests per-mode rates under COSTS["delivery"] /
# COSTS["intraday"]; the flat table below is the fallback when config.py
# is absent. Either way _load_config() normalises to _COST_MODEL:
#   {"exchange_pct", "gst_pct", "sebi_pct", "slippage_pct",
#    "delivery": {brokerage_pct, brokerage_cap, brokerage_flat,
#                 stt_buy, stt_sell, stamp_buy, dp_sell},
#    "intraday": {...}}
# GST is charged on (brokerage + exchange + SEBI) per config.py; STT and
# stamp duty are GST-free. Delivery sells also carry the DP charge
# (Rs 15.34 per scrip per day, i.e. Rs 13 + 18% GST). Slippage (0.05%/leg)
# is a STATED ESTIMATE, not a verified rate.
_DEFAULT_COST_MODEL = {
    "exchange_pct": 0.0000297,   # NSE 0.00297% (pre-Mar-2026 figure)
    "gst_pct": 0.18,
    "sebi_pct": 0.000001,        # Rs 10 per crore
    "slippage_pct": 0.0005,      # STATED ESTIMATE
    "delivery": {"brokerage_pct": 0.0003, "brokerage_cap": 20.0,
                 "brokerage_flat": 0.0, "stt_buy": 0.001, "stt_sell": 0.001,
                 "stamp_buy": 0.00015, "dp_sell": 0.0},
    "intraday": {"brokerage_pct": 0.0003, "brokerage_cap": 20.0,
                 "brokerage_flat": 0.0, "stt_buy": 0.0, "stt_sell": 0.00025,
                 "stamp_buy": 0.00003, "dp_sell": 0.0},
    "rates_as_of": "2026-12-29",
    "rates_note": ("Fallback rates (config.py absent): brokerage/STT/exchange/"
                   "GST/SEBI/stamp are rates commonly published for Indian "
                   "discount brokers / NSE as of Dec 2026; verify against "
                   "live NSE/SEBI circulars. Slippage is a stated estimate."),
}

# config.py POLICY uses different key names for a few limits; map them onto
# the keys this module uses internally.
_POLICY_KEYMAP = {
    "max_daily_loss": "max_daily_loss_pct",
    "max_trades_per_day_intraday": "max_trades_per_day",
    "min_reward_risk": "min_risk_reward",
    "square_off": "square_off_time",
}


def _model_from_config_costs(cfg):
    """Normalise config.py's nested COSTS dict into _COST_MODEL shape."""
    m = {k: v for k, v in _DEFAULT_COST_MODEL.items()}
    m["delivery"] = dict(_DEFAULT_COST_MODEL["delivery"])
    m["intraday"] = dict(_DEFAULT_COST_MODEL["intraday"])
    if not isinstance(cfg, dict):
        return m
    if cfg.get("exchange_charge_rate") is not None:
        m["exchange_pct"] = cfg["exchange_charge_rate"]
    if cfg.get("gst_rate") is not None:
        m["gst_pct"] = cfg["gst_rate"]
    if cfg.get("sebi_rate") is not None:
        m["sebi_pct"] = cfg["sebi_rate"]
    if cfg.get("slippage_per_leg") is not None:
        m["slippage_pct"] = cfg["slippage_per_leg"]
    m["rates_as_of"] = cfg.get("as_of", m["rates_as_of"])
    m["rates_note"] = cfg.get("source", m["rates_note"])
    for mode in ("delivery", "intraday"):
        leg = cfg.get(mode)
        if not isinstance(leg, dict):
            continue
        d = m[mode]
        if leg.get("brokerage_inr") is not None:
            d["brokerage_flat"] = leg["brokerage_inr"]
            d["brokerage_pct"] = 0.0   # flat fee replaces the % rate
        if leg.get("brokerage_rate") is not None:
            d["brokerage_pct"] = leg["brokerage_rate"]
            d["brokerage_flat"] = 0.0  # % rate replaces the flat fee
        if leg.get("brokerage_cap_per_order_inr") is not None:
            d["brokerage_cap"] = leg["brokerage_cap_per_order_inr"]
        if leg.get("stt_buy") is not None:
            d["stt_buy"] = leg["stt_buy"]
        if leg.get("stt_sell") is not None:
            d["stt_sell"] = leg["stt_sell"]
        if leg.get("stamp_duty_buy") is not None:
            d["stamp_buy"] = leg["stamp_duty_buy"]
        if leg.get("dp_charge_per_scrip_sell_inr") is not None:
            d["dp_sell"] = leg["dp_charge_per_scrip_sell_inr"]
    return m


def _load_config():
    """Return (policy, cost_model) from config.py when present, else defaults."""
    policy = dict(_DEFAULT_POLICY)
    model = {k: (dict(v) if isinstance(v, dict) else v)
             for k, v in _DEFAULT_COST_MODEL.items()}
    try:
        import config  # built by a parallel worker; may not exist yet
    except ImportError:
        return policy, model
    src = getattr(config, "POLICY", None)
    if isinstance(src, dict):
        for k, v in src.items():
            policy[_POLICY_KEYMAP.get(k, k)] = v
    costs_cfg = getattr(config, "COSTS", None)
    if isinstance(costs_cfg, dict):
        model = _model_from_config_costs(costs_cfg)
    return policy, model


POLICY, COSTS = _load_config()


def cost_rates():
    """The cost model actually in use (config.py if present, else defaults)."""
    return {k: (dict(v) if isinstance(v, dict) else v) for k, v in COSTS.items()}


def policy():
    """The risk-policy table actually in use."""
    return dict(POLICY)


# --- position sizing ---------------------------------------------------------

def size_position(capital, risk, entry, stop):
    """Shares to buy: qty = (capital x risk_per_trade) / (entry - stop).

    ``risk`` is a fraction of capital (e.g. 0.005 = 0.5%). It is clamped to
    the 1% absolute ceiling. Returns 0 when the trade cannot be sized
    (non-positive capital/risk, entry <= stop, or qty < 1 share — the stop
    is too wide for the account, so the trade is skipped).
    """
    try:
        capital = float(capital)
        risk = float(risk)
        entry = float(entry)
        stop = float(stop)
    except (TypeError, ValueError):
        return 0
    if capital <= 0 or risk <= 0 or entry <= 0 or stop <= 0:
        return 0
    if entry <= stop:
        return 0
    risk = min(risk, POLICY["risk_per_trade_max"])
    risk_rupees = capital * risk
    qty = int(risk_rupees // (entry - stop))
    return max(qty, 0)


def sizing_for_strategy(capital, entry, stop, expectancy=None,
                        risk_per_trade=None):
    """(qty, method) for one trade from a measured expectancy, or fixed-fractional.

    ``expectancy`` is {"win_rate": p, "avg_win": w, "avg_loss": l} (Rs per
    trade, after costs) measured from real round trips, or None. When it is
    present and gives a positive Kelly fraction (f* > 0, i.e. a measured
    edge), the trade is sized at half-Kelly via half_kelly_qty() and the
    method is "half-kelly". Otherwise — no measured expectancy, unusable
    numbers, or no edge (f* <= 0) — it falls back to the existing fixed
    fractional size_position() at the risk-per-trade cap and the method is
    "fixed-fractional". Expectancy is never guessed: None in means
    fixed-fractional out. Direction-aware: entry > stop sizes a long,
    stop > entry sizes a short, on the distance |entry - stop| (both
    size_position() and half_kelly_qty() take entry > stop, so a short
    swaps the two). ``risk_per_trade`` overrides the policy cap; it
    defaults to POLICY["risk_per_trade"] (0.5%). Returns (0, method)
    when the trade cannot be sized.
    """
    try:
        capital = float(capital)
        entry = float(entry)
        stop = float(stop)
    except (TypeError, ValueError):
        return 0, "fixed-fractional"
    if capital <= 0 or entry <= 0 or stop <= 0 or entry == stop:
        return 0, "fixed-fractional"
    cap = (float(risk_per_trade) if risk_per_trade is not None
           else POLICY["risk_per_trade"])
    if cap <= 0:
        return 0, "fixed-fractional"
    hi, lo = (entry, stop) if entry > stop else (stop, entry)
    f = None
    if isinstance(expectancy, dict):
        f = kelly_fraction(expectancy.get("win_rate"),
                           expectancy.get("avg_win"),
                           expectancy.get("avg_loss"))
    if f is not None and f > 0:
        qty = half_kelly_qty(capital, expectancy["win_rate"],
                             expectancy["avg_win"], expectancy["avg_loss"],
                             hi, lo, risk_per_trade_cap=cap)
        return qty, "half-kelly"
    return size_position(capital, cap, hi, lo), "fixed-fractional"


# --- Kelly sizing (half-Kelly, capped) ---------------------------------------
#
# Kelly criterion for a trade with win probability p and payoff ratio
# b = avg_win / avg_loss (both in Rs per trade, after costs):
#     f* = p - (1 - p) / b
# f* is the fraction of capital to RISK on the trade (the wager), not the
# fraction to invest: qty = (capital * f*) / (entry - stop). Full Kelly
# is notoriously aggressive and assumes the measured win rate and payoff
# are exact, so this module sizes at HALF Kelly (f*/2) and then applies
# two hard caps that half-Kelly alone can never exceed:
#   * the existing risk-per-trade cap (default 0.5% of capital), and
#   * the 25% position cap (qty * entry <= 25% of capital).
# When no measured expectancy exists (win_rate / avg_win / avg_loss
# unknown or non-positive), sizing falls back to the existing fixed
# fractional size_position() at the risk-per-trade cap — Kelly is never
# guessed from unmeasured numbers.

def kelly_fraction(win_rate, avg_win, avg_loss):
    """Kelly fraction f* = p - (1-p)/b, clipped to [0, 1], or None.

    ``win_rate`` is p in [0, 1]; ``avg_win`` / ``avg_loss`` are mean
    P&L magnitudes in Rs per trade (avg_loss positive). Returns None
    when the inputs cannot support a Kelly estimate (missing,
    non-numeric, win_rate outside [0, 1], or avg_win/avg_loss <= 0).
    A negative raw f* (no edge) clips to 0 — never a short, never a
    negative size. f* above 1 clips to 1.
    """
    try:
        p = float(win_rate)
        w = float(avg_win)
        l = float(avg_loss)
    except (TypeError, ValueError):
        return None
    if not (0.0 <= p <= 1.0) or w <= 0 or l <= 0:
        return None
    b = w / l
    f = p - (1.0 - p) / b
    return max(0.0, min(1.0, f))


def half_kelly_qty(capital, win_rate, avg_win, avg_loss, entry, stop,
                   risk_per_trade_cap=0.005):
    """Shares sized by half-Kelly, never exceeding the risk cap.

    Risk rupees = capital * (f*/2), capped at capital * risk_per_trade_cap
    (default 0.5%, the existing policy) and at the 25% position cap
    (qty * entry <= 25% of capital). Returns 0 when the trade cannot be
    sized (non-positive capital/entry, entry <= stop, or a zero Kelly
    fraction). When win_rate/avg_win/avg_loss are unknown or unusable,
    falls back to size_position(capital, risk_per_trade_cap, entry, stop)
    — the existing fixed-fractional size.
    """
    try:
        capital = float(capital)
        entry = float(entry)
        stop = float(stop)
        cap = float(risk_per_trade_cap)
    except (TypeError, ValueError):
        return 0
    if capital <= 0 or entry <= 0 or entry <= stop or cap <= 0:
        return 0
    f = kelly_fraction(win_rate, avg_win, avg_loss)
    if f is None:
        return size_position(capital, cap, entry, stop)
    risk_rupees = min(capital * (f / 2.0), capital * cap)
    qty = int(risk_rupees // (entry - stop))
    cap_qty = int(0.25 * capital // entry)
    return max(0, min(qty, cap_qty))


# --- Indian cost model -------------------------------------------------------

def indian_costs(turnover, side="buy", mode="delivery"):
    """Cost breakdown for one leg of a trade on ``turnover`` rupees.

    ``side``: "buy" | "sell". ``mode``: "delivery" | "intraday".
    Returns a dict with each component and ``"total"`` (all in rupees).
    A zero/negative turnover costs zero.
    """
    turnover = float(turnover or 0.0)
    if turnover <= 0:
        return {"brokerage": 0.0, "stt": 0.0, "exchange": 0.0, "gst": 0.0,
                "sebi": 0.0, "stamp": 0.0, "dp_charge": 0.0, "slippage": 0.0,
                "total": 0.0, "turnover": 0.0, "side": side, "mode": mode}
    mode = "intraday" if str(mode).lower().startswith("intra") else "delivery"
    side = "sell" if str(side).lower().startswith("sell") else "buy"
    c = COSTS
    leg = c[mode]
    brokerage = leg["brokerage_flat"]
    if leg["brokerage_pct"]:
        brokerage = min(leg["brokerage_pct"] * turnover, leg["brokerage_cap"])
    stt = (leg["stt_buy"] if side == "buy" else leg["stt_sell"]) * turnover
    exchange = c["exchange_pct"] * turnover
    sebi = c["sebi_pct"] * turnover
    gst = c["gst_pct"] * (brokerage + exchange + sebi)
    stamp = leg["stamp_buy"] * turnover if side == "buy" else 0.0
    dp_charge = leg["dp_sell"] if side == "sell" else 0.0
    slippage = c["slippage_pct"] * turnover
    total = brokerage + stt + exchange + gst + sebi + stamp + dp_charge + slippage
    return {"brokerage": round(brokerage, 2), "stt": round(stt, 2),
            "exchange": round(exchange, 2), "gst": round(gst, 2),
            "sebi": round(sebi, 2), "stamp": round(stamp, 2),
            "dp_charge": round(dp_charge, 2),
            "slippage": round(slippage, 2), "total": round(total, 2),
            "turnover": round(turnover, 2), "side": side, "mode": mode}


def roundtrip_costs(buy_value, sell_value, mode="delivery"):
    """Total cost of a buy leg + a sell leg. Returns (total, breakdown dict)."""
    buy = indian_costs(buy_value, side="buy", mode=mode)
    sell = indian_costs(sell_value, side="sell", mode=mode)
    return round(buy["total"] + sell["total"], 2), {"buy": buy, "sell": sell}


# --- bracket / trailing stops -------------------------------------------------

def bracket(entry, stop, risk_reward=2.0):
    """Bracket for a long entry: stop + target at ``risk_reward`` x risk.

    Raises ValueError if the target is under the 1.5R minimum — such a
    setup must be rejected, not traded (study sec. 2.12).
    """
    entry, stop = float(entry), float(stop)
    if entry <= stop:
        raise ValueError("bracket needs entry > stop")
    if risk_reward < POLICY["min_risk_reward"]:
        raise ValueError(
            f"target {risk_reward}R is below the {POLICY['min_risk_reward']}R minimum")
    risk_dist = entry - stop
    return {"stop": round(stop, 2),
            "target": round(entry + risk_reward * risk_dist, 2),
            "risk": round(risk_dist, 2),
            "risk_reward": risk_reward}


def bracket_short(entry, stop, risk_reward=2.0):
    """Bracket for a short entry: stop above the entry, target below it
    at ``risk_reward`` x risk. Mirror of bracket() for shorts.

    Raises ValueError if the stop is not above the entry, or the target
    is under the 1.5R minimum — such a setup must be rejected, not traded.
    """
    entry, stop = float(entry), float(stop)
    if stop <= entry:
        raise ValueError("short bracket needs stop > entry")
    if risk_reward < POLICY["min_risk_reward"]:
        raise ValueError(
            f"target {risk_reward}R is below the {POLICY['min_risk_reward']}R minimum")
    risk_dist = stop - entry
    return {"stop": round(stop, 2),
            "target": round(entry - risk_reward * risk_dist, 2),
            "risk": round(risk_dist, 2),
            "risk_reward": risk_reward,
            "side": "SHORT"}


def trailing_stop(entry, stop, price, activation_r=1.0):
    """Ratchet the stop up once the trade is ``activation_r`` R in profit.

    At >= 1R the stop moves to breakeven (entry); beyond that it trails
    one risk-distance behind the price. The stop never moves down.
    Returns the new stop (unchanged if the trail has not activated).
    """
    entry, stop, price = float(entry), float(stop), float(price)
    risk_dist = entry - stop
    if risk_dist <= 0:
        return stop
    if price < entry + activation_r * risk_dist:
        return stop
    candidate = max(entry, price - risk_dist)
    return round(max(stop, candidate), 2)


# --- limits / circuit breakers -------------------------------------------------

def _parse_hhmm(value, default):
    try:
        h, m = str(value).split(":")
        return dtime(int(h), int(m))
    except (ValueError, AttributeError):
        return default


def _state_time(state):
    """Session time for a state dict: datetime (assumed IST if naive),
    "HH:MM" string, or None (=> now, IST)."""
    now = state.get("now") if isinstance(state, dict) else None
    if isinstance(now, datetime):
        return now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
    if isinstance(now, str):
        t = _parse_hhmm(now, None)
        if t is not None:
            return datetime.combine(datetime.now(IST).date(), t, tzinfo=IST)
    return datetime.now(IST)


def check_limits(state):
    """Pre-trade gate. ``state`` keys (all optional except capital):

      capital, day_pnl (Rs, realised + unrealised today), trades_today,
      consecutive_losses, mode ("intraday"|"delivery"), now (datetime or
      "HH:MM" IST), max_trades_per_day (override).

    Returns {"ok": bool, "reason": str, "checks": [{name, ok, detail}]}.
    ``ok`` False means BLOCKED — do not place the trade. Checks run in
    order; the first failure is the reported reason.
    """
    state = dict(state or {})
    capital = float(state.get("capital") or 0.0)
    day_pnl = float(state.get("day_pnl") or 0.0)
    trades_today = int(state.get("trades_today") or 0)
    consec_losses = int(state.get("consecutive_losses") or 0)
    mode = str(state.get("mode") or "intraday").lower()
    max_trades = int(state.get("max_trades_per_day")
                     or POLICY["max_trades_per_day"])
    now = _state_time(state)
    t = now.time()
    sq = _parse_hhmm(POLICY["square_off_time"], dtime(15, 15))
    op = _parse_hhmm(POLICY["session_open"], dtime(9, 15))
    cl = _parse_hhmm(POLICY["session_close"], dtime(15, 30))

    checks = []

    def _check(name, ok, detail):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})
        return ok

    if not _check("capital", capital > 0, f"capital Rs {capital:,.2f}"):
        return {"ok": False, "reason": "blocked: no capital", "checks": checks}
    if not _check("session_open", t >= op,
                  f"now {t.strftime('%H:%M')} IST, session opens {op.strftime('%H:%M')}"):
        return {"ok": False, "reason": "blocked: market not open yet", "checks": checks}
    if mode.startswith("intra") and not _check(
            "square_off", t < sq,
            f"now {t.strftime('%H:%M')} IST, square-off {sq.strftime('%H:%M')} IST"):
        return {"ok": False,
                "reason": f"blocked: square-off time reached ({sq.strftime('%H:%M')} IST) — flat only",
                "checks": checks}
    if not _check("session_close", t <= cl,
                  f"now {t.strftime('%H:%M')} IST, session closes {cl.strftime('%H:%M')}"):
        return {"ok": False, "reason": "blocked: market closed", "checks": checks}
    daily_loss_limit = POLICY["max_daily_loss_pct"] * capital
    if not _check("daily_loss", day_pnl > -daily_loss_limit,
                  f"day P&L Rs {day_pnl:,.2f}, halt at Rs {-daily_loss_limit:,.2f}"):
        return {"ok": False,
                "reason": f"blocked: daily loss limit breached ({POLICY['max_daily_loss_pct']:.0%} of capital)",
                "checks": checks}
    if not _check("consecutive_losses",
                  consec_losses < POLICY["max_consecutive_losses"],
                  f"{consec_losses} consecutive losses (halt at {POLICY['max_consecutive_losses']})"):
        return {"ok": False,
                "reason": f"blocked: {consec_losses} consecutive losses — halt for the session",
                "checks": checks}
    if not _check("max_trades", trades_today < max_trades,
                  f"{trades_today} trades today (max {max_trades})"):
        return {"ok": False,
                "reason": f"blocked: max trades/day reached ({max_trades})",
                "checks": checks}
    return {"ok": True, "reason": "ok", "checks": checks}


def is_square_off_time(now=None):
    """True once the 15:15 IST square-off time has been reached."""
    return _state_time({"now": now}).time() >= _parse_hhmm(
        POLICY["square_off_time"], dtime(15, 15))

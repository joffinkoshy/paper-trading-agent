"""Strategy registry — named, parameterised rule sets with provenance.

Paper trading only. Each strategy declares its source (book/study), its
mode, and its rules in plain language, and exposes
``evaluate(bars, ctx) -> Signal``.

Modes (ARCHITECTURE.md sec. 0): the Graham/Gujral tension is resolved by
two modes under one risk engine — value (delivery, days-months) and
intraday (single session, hard square-off). Modes never share positions.

Strategies (ARCHITECTURE.md sec. 4):
  sma_rsi        — v1 rules kept: SMA20/50 crossover + RSI(14), delivery.
  orb            — Gujral opening-range breakout, 9:15-9:30, 5-min close +
                   volume >= 1.5x average, intraday.
  vwap_pullback  — Gujral pullback to VWAP in a trend, intraday.
  graham_value   — Graham defensive screen + margin of safety, value mode.

Bars: a list of dicts with ``time`` (or ``date``), ``open``, ``high``,
``low``, ``close``, ``volume`` — the market.py v2 contract. Bars missing
OHLC (v1 market.py returned date/close only) are normalised with
open=high=low=close and volume=None; volume-gated rules then refuse to
fire rather than guess.

Signal: {action, reason, stop, target, confidence} where action is
BUY / SELL / HOLD. A SELL from an intraday strategy means "exit a long";
no short entries are emitted — the agent trades cash equity only
(study sec. 2.14), so downside ORB breaks are reported, not traded.

Indicator note: SMA/RSI/EMA/ATR/VWAP come from indicators.py when it
provides them (v2 does); small local fallbacks remain so this module
still works standalone. The ADX regime gate (study sec. 2.2) applies
when the planner supplies ctx["adx14"]; it is never guessed.
"""

from dataclasses import dataclass, field

try:
    import indicators as _indicators
except ImportError:  # pragma: no cover
    _indicators = None


# --- pure indicator helpers (local until indicators.py is extended) -----------

def _sma(values, window):
    if _indicators is not None:
        return _indicators.sma(values, window)
    out = [None] * len(values)
    total = 0.0
    for i, v in enumerate(values):
        total += v
        if i >= window:
            total -= values[i - window]
        if i >= window - 1:
            out[i] = total / window
    return out


def _rsi(closes, window=14):
    if _indicators is not None:
        return _indicators.rsi(closes, window)
    out = [None] * len(closes)
    if len(closes) <= window:
        return out
    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, window + 1)]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, window + 1)]
    ag, al = sum(gains) / window, sum(losses) / window
    for i in range(window, len(closes)):
        if i > window:
            d = closes[i] - closes[i - 1]
            ag = (ag * (window - 1) + max(d, 0.0)) / window
            al = (al * (window - 1) + max(-d, 0.0)) / window
        out[i] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def _ema(values, window):
    if _indicators is not None and hasattr(_indicators, "ema"):
        return _indicators.ema(values, window)
    out = [None] * len(values)
    if len(values) < window:
        return out
    k = 2.0 / (window + 1)
    seed = sum(values[:window]) / window
    out[window - 1] = seed
    for i in range(window, len(values)):
        out[i] = values[i] * k + out[i - 1] * (1 - k)
    return out


def _atr(bars, window=14):
    """Average True Range; None until enough bars."""
    if _indicators is not None and hasattr(_indicators, "atr"):
        return _indicators.atr(bars, window)
    out = [None] * len(bars)
    if len(bars) <= window:
        return out
    trs = []
    for i in range(1, len(bars)):
        h, l, pc = bars[i]["high"], bars[i]["low"], bars[i - 1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    # Wilder smoothing over the first `window` TRs, then rolling.
    prev = sum(trs[:window]) / window
    out[window] = prev
    for i in range(window + 1, len(bars)):
        prev = (prev * (window - 1) + trs[i - 1]) / window
        out[i] = prev
    return out


def _vwap(bars):
    """Session VWAP (resets at the first bar given); None where volume is missing."""
    if _indicators is not None and hasattr(_indicators, "vwap"):
        return _indicators.vwap(bars)
    out, cum_pv, cum_v = [], 0.0, 0.0
    for b in bars:
        v = b.get("volume")
        if not v:
            out.append(out[-1] if out else None)
            continue
        cum_pv += ((b["high"] + b["low"] + b["close"]) / 3.0) * v
        cum_v += v
        out.append(cum_pv / cum_v if cum_v else None)
    return out


def _adx_gate(ctx):
    """Regime gate (study sec. 2.2): ADX < 20 -> range mode, stand aside.

    The planner may pass ctx["adx14"] (14-period ADX on the 15-min/daily
    chart). When it is not supplied the gate is skipped, never guessed.
    Returns a HOLD Signal when the gate blocks, else None.
    """
    adx14 = (ctx or {}).get("adx14")
    if adx14 is None:
        return None
    if adx14 < 20:
        return _hold(f"ADX(14) {adx14:.1f} < 20 — range regime, no trend "
                     f"setups (study sec. 2.2)")
    return None


# --- bar normalisation ---------------------------------------------------------

def _norm_bars(bars):
    """Normalise v1 {date, close} bars and v2 {time, o/h/l/c, volume} bars."""
    norm = []
    for b in bars or []:
        close = float(b["close"])
        norm.append({
            "time": str(b.get("time") or b.get("date") or ""),
            "open": float(b.get("open", close)),
            "high": float(b.get("high", close)),
            "low": float(b.get("low", close)),
            "close": close,
            "volume": (float(b["volume"]) if b.get("volume") is not None else None),
        })
    return norm


def _hhmm(bar_time):
    """'HH:MM' from a bar time string ('YYYY-MM-DD HH:MM:SS...', 'HH:MM', ...)."""
    s = str(bar_time or "")
    for part in s.replace("T", " ").split(" "):
        if len(part) >= 5 and part[2] == ":" and part[:2].isdigit():
            return part[:5]
    return None


def _avg_volume(bars):
    vols = [b["volume"] for b in bars if b.get("volume")]
    return sum(vols) / len(vols) if vols else None


# --- Signal / Strategy ----------------------------------------------------------

@dataclass
class Signal:
    action: str            # BUY | SELL | HOLD
    reason: str
    stop: float | None = None
    target: float | None = None
    confidence: float = 0.0   # 0..1
    extra: dict = field(default_factory=dict)


@dataclass
class Strategy:
    name: str
    mode: str              # delivery | intraday | value
    source: str            # book / study the rules come from
    source_url: str
    rules: list            # human-readable rule list
    evaluate: object       # fn(bars, ctx) -> Signal
    min_bars: int = 50
    description: str = ""


def _hold(reason, **kw):
    return Signal(action="HOLD", reason=reason, confidence=0.0, **kw)


# --- sma_rsi (v1 rules, delivery mode) -------------------------------------------

def _eval_sma_rsi(bars, ctx=None):
    bars = _norm_bars(bars)
    closes = [b["close"] for b in bars]
    if len(closes) < 50:
        return _hold(f"not enough history ({len(closes)} bars, need 50)")
    price = closes[-1]
    s20, s50, r = _sma(closes, 20), _sma(closes, 50), _rsi(closes, 14)
    i = len(closes) - 1
    if s20[i] is None or s50[i] is None or r[i] is None:
        return _hold("indicators not ready")
    # v1 stop: 8% below entry; v1 target: none (exit on SELL signal). v2 adds
    # a 2R take-profit target (>= 1.5R minimum) alongside the signal exit.
    stop = round(price * 0.92, 2)
    target = round(price * 1.16, 2)
    if s20[i] > s50[i] and r[i] < 70:
        conf = 0.65 if 40 <= r[i] <= 60 else 0.55
        return Signal("BUY", "SMA20 above SMA50 and RSI below 70",
                      stop=stop, target=target, confidence=conf,
                      extra={"sma20": round(s20[i], 2), "sma50": round(s50[i], 2),
                             "rsi": round(r[i], 1)})
    if s20[i] < s50[i] or r[i] > 75:
        why = "SMA20 below SMA50" if s20[i] < s50[i] else "RSI above 75 (overbought)"
        return Signal("SELL", why, stop=stop, target=target, confidence=0.6,
                      extra={"sma20": round(s20[i], 2), "sma50": round(s50[i], 2),
                             "rsi": round(r[i], 1)})
    return _hold("no crossover / RSI neutral",
                 extra={"sma20": round(s20[i], 2), "sma50": round(s50[i], 2),
                        "rsi": round(r[i], 1)})


# --- orb (Gujral opening-range breakout, intraday) ---------------------------------

ORB_START, ORB_END = "09:15", "09:30"
ORB_LAST_ENTRY = "11:00"   # no ORB trades after ~11:00 IST (study sec. 2.4)
ORB_VOLUME_MULT = 1.5


def _eval_orb(bars, ctx=None):
    bars = _norm_bars(bars)
    gate = _adx_gate(ctx)
    if gate is not None:
        return gate
    if len(bars) < 6:
        return _hold(f"not enough intraday bars ({len(bars)}, need >= 6)")
    times = [_hhmm(b["time"]) for b in bars]
    if any(t is None for t in times):
        return _hold("bars carry no intraday timestamps — ORB needs 5-min bars")
    or_bars = [b for b, t in zip(bars, times) if ORB_START <= t <= ORB_END]
    if len(or_bars) < 2:
        return _hold("opening range (09:15-09:30) not in bars yet")
    or_high = max(b["high"] for b in or_bars)
    or_low = min(b["low"] for b in or_bars)
    rng = or_high - or_low
    if rng <= 0:
        return _hold("opening range is flat")
    last = bars[-1]
    last_t = times[-1]
    if last_t >= ORB_LAST_ENTRY:
        return _hold(f"ORB window closed (last bar {last_t}, no entries after "
                     f"{ORB_LAST_ENTRY})")
    if last_t <= ORB_END:
        return _hold("still inside the opening range — waiting for a breakout close")
    avg_vol = _avg_volume(or_bars)
    if avg_vol is None or last.get("volume") is None:
        return _hold("no volume data — breakout needs volume confirmation, not guessed")
    vol_ok = last["volume"] >= ORB_VOLUME_MULT * avg_vol
    if last["close"] > or_high:
        if not vol_ok:
            return _hold(f"breakout above OR high {or_high:.2f} on weak volume "
                         f"({last['volume']:.0f} < 1.5x avg {avg_vol:.0f}) — rejected")
        stop = round(or_low, 2)            # opposite end of the range
        risk_dist = last["close"] - stop
        target = round(last["close"] + 1.5 * risk_dist, 2)  # 1.5R minimum
        return Signal("BUY",
                      f"5-min close {last['close']:.2f} above OR high {or_high:.2f} "
                      f"on {last['volume'] / avg_vol:.1f}x volume",
                      stop=stop, target=target, confidence=0.7,
                      extra={"or_high": round(or_high, 2), "or_low": round(or_low, 2),
                             "range": round(rng, 2),
                             "volume_mult": round(last["volume"] / avg_vol, 2)})
    if last["close"] < or_low:
        # Cash equity only: a downside break is a short setup, which this
        # agent does not trade. Report it; do not emit a short entry.
        return _hold(f"downside ORB break below {or_low:.2f} — short setup, "
                     f"not traded (cash equity only)",
                     extra={"or_high": round(or_high, 2), "or_low": round(or_low, 2)})
    return _hold(f"price {last['close']:.2f} inside opening range "
                 f"{or_low:.2f}-{or_high:.2f}",
                 extra={"or_high": round(or_high, 2), "or_low": round(or_low, 2)})


# --- vwap_pullback (Gujral, intraday) ----------------------------------------------

def _eval_vwap_pullback(bars, ctx=None):
    bars = _norm_bars(bars)
    gate = _adx_gate(ctx)
    if gate is not None:
        return gate
    if len(bars) < 30:
        return _hold(f"not enough intraday bars ({len(bars)}, need >= 30)")
    closes = [b["close"] for b in bars]
    e20, e50 = _ema(closes, 20), _ema(closes, 50)
    vw = _vwap(bars)
    atr = _atr(bars, 14)
    i = len(bars) - 1
    if e20[i] is None or e50[i] is None or vw[i] is None:
        return _hold("trend/VWAP not ready (need EMA20/50 + volume for VWAP)")
    price = closes[i]
    # Trend filter: uptrend only (price above VWAP and EMA20 above EMA50).
    uptrend = price > vw[i] and e20[i] > e50[i]
    if not uptrend:
        return _hold("no uptrend (price must be above VWAP and EMA20 above EMA50)",
                     extra={"vwap": round(vw[i], 2), "ema20": round(e20[i], 2),
                            "ema50": round(e50[i], 2)})
    # Pullback: within the last 6 bars price touched VWAP (low <= VWAP x 1.003)
    # and the latest bar closed back above VWAP.
    touched = any(bars[j]["low"] <= vw[j] * 1.003
                  for j in range(max(0, i - 5), i + 1) if vw[j] is not None)
    if not touched:
        return _hold("no pullback to VWAP in the last 6 bars",
                     extra={"vwap": round(vw[i], 2)})
    if price <= vw[i]:
        return _hold("pullback to VWAP but no bounce yet (close still below VWAP)",
                     extra={"vwap": round(vw[i], 2)})
    # Volume confirmation on the bounce bar.
    avg_vol = _avg_volume(bars[-20:])
    vol_ok = (bars[i].get("volume") is not None and avg_vol
              and bars[i]["volume"] >= avg_vol)
    if not vol_ok:
        return _hold("VWAP bounce on weak/missing volume — rejected",
                     extra={"vwap": round(vw[i], 2)})
    pullback_low = min(b["low"] for b in bars[max(0, i - 5):i + 1])
    atr_v = atr[i] if atr[i] else (price - pullback_low)
    stop = round(min(pullback_low, vw[i] - 0.5 * atr_v), 2)
    if stop >= price:
        stop = round(pullback_low * 0.999, 2)
    risk_dist = price - stop
    target = round(price + 2.0 * risk_dist, 2)   # 2R
    return Signal("BUY",
                  f"pullback to VWAP {vw[i]:.2f} bounced, close {price:.2f} "
                  f"in an uptrend (EMA20 {e20[i]:.2f} > EMA50 {e50[i]:.2f})",
                  stop=stop, target=target, confidence=0.65,
                  extra={"vwap": round(vw[i], 2), "ema20": round(e20[i], 2),
                         "ema50": round(e50[i], 2),
                         "pullback_low": round(pullback_low, 2)})


# --- graham_value (Graham defensive screen + margin of safety, value mode) ----------

GRAHAM = {
    # Graham Ch. 14 defensive tests, thresholds as parameters (study P7).
    # India adaptation note: Graham's 1973 US numbers are NOT copied
    # literally; the dividend-history bar (20y) and sales floor are kept
    # as parameters so backtests can re-calibrate them.
    "min_current_ratio": 2.0,       # current assets >= 2x current liabilities
    "min_dividend_years": 20,
    "min_earnings_years": 10,       # some earnings in each of past 10 years
    "min_eps_growth_10y": 1 / 3,    # >= 1/3 growth over 10y
    "max_pe_avg_earnings": 15.0,    # P/E <= 15x avg earnings of past 3y
    "max_pb": 1.5,                  # P/B <= 1.5
    "max_pe_x_pb": 22.5,            # P/E x P/B <= 22.5
    "margin_of_safety": 0.25,       # buy only at >= 25% below intrinsic value
    "min_screen_pass": 6,           # of the tests that could be evaluated
}

# Intrinsic value used here: avg EPS (3y) x 15 — Graham's maximum defensive
# P/E. It is deliberately conservative: the margin of safety, not a growth
# forecast, does the work (study P2/P11). No price-momentum input is used.


def _graham_screen(f):
    """Evaluate the defensive tests that the supplied fundamentals allow.
    Returns (passed, failed, unavailable) name lists. Missing data is
    recorded as unavailable — never a guessed pass (ARCHITECTURE.md sec. 1).
    """
    passed, failed, unavailable = [], [], []

    def check(name, ok):
        (passed if ok else failed).append(name)

    def need(name, *keys):
        if any(f.get(k) is None for k in keys):
            unavailable.append(name)
            return False
        return True

    if need("current_ratio>=2", "current_assets", "current_liabilities"):
        check("current_ratio>=2",
              f["current_assets"] >= GRAHAM["min_current_ratio"] * f["current_liabilities"])
    if need("lt_debt<=net_current_assets", "lt_debt", "current_assets",
            "current_liabilities"):
        check("lt_debt<=net_current_assets",
              f["lt_debt"] <= f["current_assets"] - f["current_liabilities"])
    if need("earnings_10y", "earnings_years"):
        check("earnings_10y", f["earnings_years"] >= GRAHAM["min_earnings_years"])
    if need("dividends_20y", "dividend_years"):
        check("dividends_20y", f["dividend_years"] >= GRAHAM["min_dividend_years"])
    if need("eps_growth_10y>=33%", "eps_growth_10y"):
        check("eps_growth_10y>=33%", f["eps_growth_10y"] >= GRAHAM["min_eps_growth_10y"])
    if need("pe<=15x_avg_earnings", "pe", "avg_eps_3y", "price"):
        # P/E on average (not latest) earnings: pe here must be price/avg_eps.
        check("pe<=15x_avg_earnings",
              f["price"] / f["avg_eps_3y"] <= GRAHAM["max_pe_avg_earnings"]
              if f["avg_eps_3y"] > 0 else False)
    if need("pb<=1.5", "pb"):
        check("pb<=1.5", f["pb"] <= GRAHAM["max_pb"])
    if need("pe_x_pb<=22.5", "pe", "pb"):
        check("pe_x_pb<=22.5", f["pe"] * f["pb"] <= GRAHAM["max_pe_x_pb"])
    return passed, failed, unavailable


def _eval_graham_value(bars, ctx=None):
    bars = _norm_bars(bars)
    ctx = dict(ctx or {})
    if not bars:
        return _hold("no price bars")
    price = bars[-1]["close"]
    fundamentals = ctx.get("fundamentals") or {}
    # A pre-computed screen (from screener.py) may be supplied in ctx.
    screen = ctx.get("screen") or {}
    if screen:
        passed = screen.get("passed", [])
        failed = screen.get("failed", [])
        unavailable = screen.get("unavailable", [])
        if fundamentals.get("avg_eps_3y") is None:
            fundamentals = dict(fundamentals)
            fundamentals["avg_eps_3y"] = screen.get("avg_eps_3y")
    elif fundamentals:
        passed, failed, unavailable = _graham_screen(dict(fundamentals, price=price))
    else:
        return _hold("fundamentals unavailable (data_unavailable) — no screen, "
                     "no guessed pass; value needs fundamentals, not price",
                     extra={"data_source": "unavailable"})
    evaluated = len(passed) + len(failed)
    if evaluated == 0:
        return _hold("no Graham test could be evaluated — fundamentals missing",
                     extra={"data_source": "unavailable",
                            "unavailable": unavailable})
    avg_eps = fundamentals.get("avg_eps_3y")
    if avg_eps is None or avg_eps <= 0:
        return _hold("no usable average EPS — intrinsic value cannot be estimated",
                     extra={"passed": passed, "failed": failed,
                            "unavailable": unavailable})
    intrinsic = avg_eps * GRAHAM["max_pe_avg_earnings"]
    margin = (intrinsic - price) / intrinsic if intrinsic > 0 else -1.0
    need = GRAHAM["margin_of_safety"]
    base = {"passed": passed, "failed": failed, "unavailable": unavailable,
            "intrinsic_value": round(intrinsic, 2),
            "margin_of_safety": round(margin, 3),
            "screen_score": f"{len(passed)}/{evaluated}"}
    if len(passed) >= GRAHAM["min_screen_pass"] and margin >= need:
        # Size follows the discount (study P8); confidence scales with it.
        conf = round(min(0.9, 0.55 + 0.35 * (margin - need) / max(need, 0.01)), 2)
        return Signal("BUY",
                      f"Graham screen {len(passed)}/{evaluated} passed; price "
                      f"{price:.2f} is {margin:.0%} below intrinsic value "
                      f"{intrinsic:.2f} (>= {need:.0%} margin of safety)",
                      stop=round(price * 0.85, 2),
                      target=round(intrinsic, 2),
                      confidence=conf, extra=base)
    reasons = []
    if len(passed) < GRAHAM["min_screen_pass"]:
        reasons.append(f"screen only {len(passed)}/{evaluated} passed "
                       f"(need {GRAHAM['min_screen_pass']})")
    if margin < need:
        reasons.append(f"margin of safety {margin:.0%} < required {need:.0%}")
    return _hold("Graham value: " + "; ".join(reasons), extra=base)


# --- registry ---------------------------------------------------------------------

STRATEGIES = {
    "sma_rsi": Strategy(
        name="sma_rsi", mode="delivery",
        source="v1 paper-trading-agent (kept); SMA20/50 + RSI(14) crossover rules",
        source_url="",
        rules=["BUY when SMA20 > SMA50 and RSI(14) < 70",
               "SELL when SMA20 < SMA50 or RSI(14) > 75",
               "HOLD otherwise; stop 8% below entry, 2R take-profit target"],
        evaluate=_eval_sma_rsi, min_bars=50,
        description="Delivery trend-following on daily bars (v1 rules)."),
    "orb": Strategy(
        name="orb", mode="intraday",
        source="Ashwani Gujral, How to Make Money in Intraday Trading (2018), "
               "via docs/indian-day-trading-study.md sec. 2.4",
        source_url="https://gale.in/best-intraday-trading-books/",
        rules=["Opening range = 09:15-09:30 IST highs/lows",
               "BUY on a 5-min close above the range high with volume >= 1.5x "
               "the opening-range average",
               "Stop at the opposite end of the range; target >= 1.5R",
               "No entries after 11:00 IST; square off 15:15 IST",
               "ADX regime gate when supplied in ctx (ADX < 20 -> stand aside)",
               "Downside breaks are short setups — not traded (cash equity only)"],
        evaluate=_eval_orb, min_bars=5,
        description="Opening-range breakout, intraday, 5-min bars."),
    "vwap_pullback": Strategy(
        name="vwap_pullback", mode="intraday",
        source="Ashwani Gujral, How to Make Money in Intraday Trading (2018), "
               "via docs/indian-day-trading-study.md sec. 2.5",
        source_url="https://gale.in/best-intraday-trading-books/",
        rules=["Uptrend only: price above VWAP and EMA20 above EMA50",
               "BUY the bounce after a pullback touches VWAP (last 6 bars) "
               "and closes back above it, on >= average volume",
               "Stop below the pullback low / VWAP - 0.5x ATR; target 2R",
               "ADX regime gate when supplied in ctx (ADX < 20 -> stand aside)",
               "Square off 15:15 IST"],
        evaluate=_eval_vwap_pullback, min_bars=30,
        description="Pullback to VWAP in a trend, intraday, 5-min bars."),
    "graham_value": Strategy(
        name="graham_value", mode="value",
        source="Benjamin Graham, The Intelligent Investor, Ch. 4/14, "
               "via docs/finance-economics-study.md (P1-P9)",
        source_url="https://www.stockeducation.com/book/intelligent-investor/",
        rules=["Defensive screen (Ch. 14): current ratio >= 2, LT debt <= net "
               "current assets, 10y earnings, 20y dividends, EPS growth >= 33% "
               "over 10y, P/E <= 15x avg earnings, P/B <= 1.5, P/E x P/B <= 22.5",
               "Intrinsic value = avg EPS (3y) x 15; buy only at >= 25% below it",
               "Missing fundamentals => no trade, never a guessed pass",
               "No price-momentum input; re-evaluate only on fundamentals change"],
        evaluate=_eval_graham_value, min_bars=1,
        description="Graham defensive value, delivery, days-months horizon."),
}


def get_strategy(name):
    """Return the Strategy, or None if unregistered."""
    return STRATEGIES.get(name)


def register_strategy(name, strategy):
    """Register a Strategy object at runtime under ``name`` (overwriting
    any existing entry of the same name) and return it.

    This is the only way innovator.py adds variants / inventions: they
    live in the live registry for the current process so backtest.py can
    replay them by name, and their provenance is stored in the
    ``strategy_variants`` table (db.py). Nothing here is persisted to
    the strategies table and no built-in strategy's rules are changed.
    Raises ValueError unless ``strategy`` is a Strategy instance.
    """
    if not isinstance(strategy, Strategy):
        raise ValueError("register_strategy: strategy must be a "
                         "strategies.Strategy instance")
    STRATEGIES[name] = strategy
    return strategy


def list_strategies(mode=None):
    """All registered strategies, optionally filtered by mode."""
    return [s for s in STRATEGIES.values() if mode is None or s.mode == mode]


def evaluate(strategy_name, bars, ctx=None):
    """Evaluate a registered strategy. Raises KeyError for unknown names."""
    strat = get_strategy(strategy_name)
    if strat is None:
        raise KeyError(f"unknown strategy: {strategy_name} "
                       f"(registered: {sorted(STRATEGIES)})")
    return strat.evaluate(bars, ctx)

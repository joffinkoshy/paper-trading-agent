"""Indicator tools: pure functions on bar lists. No I/O, no network.

Bars are dicts {"time", "open", "high", "low", "close", "volume"} as returned
by market.get_daily / market.get_intraday. Most functions also accept a plain
list of closes where noted.

Kept from v1: sma, rsi, latest_signal.
Added for v2 (rules from docs/indian-day-trading-study.md):
  ema, macd, atr, adx, vwap, pivot_points, previous_day_high_low.

Conventions:
- Series functions return a list aligned with the input (None until enough
  data), so callers can index by bar position without shifting.
- RSI / ADX use Wilder's smoothing.
- ADX thresholds (Gujral study note §2.2): <20-25 weak/sideways, >25 trend
  emerging, >40 strong trend.
- VWAP resets at the start of each session date (it is a daily, session-local
  benchmark; Gujral §2.5) — bars must carry ISO "time" strings for the reset
  to work; without a parseable date it accumulates over the whole list.
"""

from datetime import datetime


# ---------------------------------------------------------------- helpers

def _closes_from(bars):
    """Accept a list of bar dicts or a plain list of closes; return closes."""
    if not bars:
        return []
    if isinstance(bars[0], dict):
        return [b["close"] for b in bars]
    return list(bars)


def _last(series):
    """Last non-None value of an aligned series, or None."""
    for v in reversed(series):
        if v is not None:
            return v
    return None


# ---------------------------------------------------------------- v1 (kept)

def sma(closes, window):
    """Simple moving average; returns list aligned with closes (None until enough data)."""
    closes = _closes_from(closes)
    out = [None] * len(closes)
    total = 0.0
    for i, c in enumerate(closes):
        total += c
        if i >= window:
            total -= closes[i - window]
        if i >= window - 1:
            out[i] = total / window
    return out


def rsi(closes, window=14):
    """Relative Strength Index (0-100); None until enough data. Wilder's smoothing."""
    closes = _closes_from(closes)
    out = [None] * len(closes)
    if len(closes) <= window:
        return out
    gains, losses = [], []
    for i in range(1, window + 1):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_gain = sum(gains) / window
    avg_loss = sum(losses) / window
    for i in range(window, len(closes)):
        if i > window:
            d = closes[i] - closes[i - 1]
            avg_gain = (avg_gain * (window - 1) + max(d, 0.0)) / window
            avg_loss = (avg_loss * (window - 1) + max(-d, 0.0)) / window
        if avg_loss == 0:
            out[i] = 100.0
        else:
            rs = avg_gain / avg_loss
            out[i] = 100.0 - 100.0 / (1.0 + rs)
    return out


def latest_signal(closes):
    """One-line summary of the latest indicator state.

    Signal rules used by the agent:
      BUY  — SMA(20) above SMA(50) (uptrend) and RSI < 70 (not overbought)
      SELL — SMA(20) below SMA(50), or RSI > 75 (overbought)
      HOLD — otherwise
    """
    closes = _closes_from(closes)
    s20 = sma(closes, 20)
    s50 = sma(closes, 50)
    r = rsi(closes, 14)
    i = len(closes) - 1
    if s20[i] is None or s50[i] is None or r[i] is None:
        return {"signal": "HOLD", "reason": "not enough history", "sma20": None, "sma50": None, "rsi": None}
    if s20[i] > s50[i] and r[i] < 70:
        signal, reason = "BUY", "SMA20 above SMA50 and RSI below 70"
    elif s20[i] < s50[i] or r[i] > 75:
        signal, reason = "SELL", "SMA20 below SMA50" if s20[i] < s50[i] else "RSI above 75 (overbought)"
    else:
        signal, reason = "HOLD", "no crossover / RSI neutral"
    return {"signal": signal, "reason": reason,
            "sma20": round(s20[i], 2), "sma50": round(s50[i], 2), "rsi": round(r[i], 1)}


# ---------------------------------------------------------------- v2: EMA

def ema(closes, window):
    """Exponential moving average; list aligned with closes (None until window-1).

    Seeded with the SMA of the first ``window`` closes, then Wilder-style
    smoothing with k = 2 / (window + 1).
    """
    closes = _closes_from(closes)
    out = [None] * len(closes)
    if len(closes) < window:
        return out
    k = 2.0 / (window + 1)
    out[window - 1] = sum(closes[:window]) / window
    for i in range(window, len(closes)):
        out[i] = closes[i] * k + out[i - 1] * (1 - k)
    return out


# ---------------------------------------------------------------- v2: MACD

def macd(closes, fast=12, slow=26, signal=9):
    """MACD (fast EMA − slow EMA) with signal line and histogram.

    Returns {"macd": [...], "signal": [...], "histogram": [...]}, each list
    aligned with closes (None until enough data).
    """
    closes = _closes_from(closes)
    fast_e = ema(closes, fast)
    slow_e = ema(closes, slow)
    line = [None] * len(closes)
    for i in range(len(closes)):
        if fast_e[i] is not None and slow_e[i] is not None:
            line[i] = fast_e[i] - slow_e[i]
    # Signal line: EMA of the MACD line over its non-None stretch.
    sig = [None] * len(closes)
    first = next((i for i, v in enumerate(line) if v is not None), None)
    if first is not None:
        vals = line[first:]
        if len(vals) >= signal:
            s = ema(vals, signal)
            for j, v in enumerate(s):
                sig[first + j] = v
    hist = [None] * len(closes)
    for i in range(len(closes)):
        if line[i] is not None and sig[i] is not None:
            hist[i] = line[i] - sig[i]
    return {"macd": line, "signal": sig, "histogram": hist}


# ---------------------------------------------------------------- v2: ATR

def _true_ranges(bars):
    trs = []
    prev_close = None
    for b in bars:
        if prev_close is None:
            trs.append(b["high"] - b["low"])
        else:
            trs.append(max(b["high"] - b["low"],
                           abs(b["high"] - prev_close),
                           abs(b["low"] - prev_close)))
        prev_close = b["close"]
    return trs


def atr(bars, window=14):
    """Average True Range (Wilder's smoothing); list aligned with bars."""
    if not bars:
        return []
    trs = _true_ranges(bars)
    out = [None] * len(bars)
    if len(bars) < window:
        return out
    out[window - 1] = sum(trs[:window]) / window
    for i in range(window, len(bars)):
        out[i] = (out[i - 1] * (window - 1) + trs[i]) / window
    return out


# ---------------------------------------------------------------- v2: ADX

def adx(bars, window=14):
    """Average Directional Index (Wilder); list aligned with bars.

    Returns the ADX value only (0-100). Use adx_components() for +DI/-DI.
    Regime gate (Gujral §2.2): ADX > 25 trend mode, ADX < 20 range mode.
    """
    return adx_components(bars, window)["adx"]


def adx_components(bars, window=14):
    """ADX with +DI and -DI; returns {"adx": [...], "plus_di": [...], "minus_di": [...]}."""
    n = len(bars)
    empty = {"adx": [None] * n, "plus_di": [None] * n, "minus_di": [None] * n}
    if n <= window:
        return empty
    plus_dm, minus_dm, trs = [], [], []
    prev = bars[0]
    for b in bars[1:]:
        up = b["high"] - prev["high"]
        down = prev["low"] - b["low"]
        plus_dm.append(up if (up > down and up > 0) else 0.0)
        minus_dm.append(down if (down > up and down > 0) else 0.0)
        trs.append(max(b["high"] - b["low"],
                       abs(b["high"] - prev["close"]),
                       abs(b["low"] - prev["close"])))
        prev = b
    # Wilder smoothing over the first `window` moves, then rolling.
    sm_tr = sum(trs[:window])
    sm_plus = sum(plus_dm[:window])
    sm_minus = sum(minus_dm[:window])
    # Index i in the output corresponds to bars[i]; moves start at bars[1],
    # so the bar that produced move j (0-based) is bars[j].
    plus_di = [None] * n
    minus_di = [None] * n
    adx_out = [None] * n
    dx_vals = []
    for j in range(window, len(trs) + 1):
        i = j
        if j > window:
            sm_tr = sm_tr - sm_tr / window + trs[j - 1]
            sm_plus = sm_plus - sm_plus / window + plus_dm[j - 1]
            sm_minus = sm_minus - sm_minus / window + minus_dm[j - 1]
        if sm_tr == 0:
            pdi = mdi = 0.0
        else:
            pdi = 100.0 * sm_plus / sm_tr
            mdi = 100.0 * sm_minus / sm_tr
        plus_di[i] = pdi
        minus_di[i] = mdi
        denom = pdi + mdi
        dx_vals.append(0.0 if denom == 0 else 100.0 * abs(pdi - mdi) / denom)
    if len(dx_vals) >= window:
        adx_out[window + window - 1] = sum(dx_vals[:window]) / window
        for k in range(window, len(dx_vals)):
            idx = window + k
            adx_out[idx] = (adx_out[idx - 1] * (window - 1) + dx_vals[k]) / window
    return {"adx": adx_out, "plus_di": plus_di, "minus_di": minus_di}


# ---------------------------------------------------------------- v2: VWAP

def vwap(bars):
    """Volume-weighted average price; list aligned with bars.

    Resets at the start of each session date (bars carry ISO "time" strings).
    Typical price = (high + low + close) / 3, weighted by volume. Bars with
    missing/zero volume are skipped in the accumulation (they do not move
    VWAP); if a whole session has no volume data, VWAP is None there.
    """
    out = [None] * len(bars)
    cum_pv = 0.0
    cum_v = 0.0
    prev_date = None
    for i, b in enumerate(bars):
        try:
            date = datetime.fromisoformat(b["time"]).date()
        except Exception:
            date = prev_date
        if date != prev_date:
            cum_pv, cum_v = 0.0, 0.0
            prev_date = date
        vol = b.get("volume")
        if vol:
            tp = (b["high"] + b["low"] + b["close"]) / 3.0
            cum_pv += tp * vol
            cum_v += vol
        out[i] = (cum_pv / cum_v) if cum_v else None
    return out


# ---------------------------------------------------------------- v2: pivots

def pivot_points(prev_high, prev_low, prev_close):
    """Classic (floor-trader) pivot points from the previous session.

    P  = (H + L + C) / 3
    R1 = 2P − L,  S1 = 2P − H
    R2 = P + (H − L),  S2 = P − (H − L)
    Returns {"pivot", "r1", "s1", "r2", "s2"} (rounded to 2dp).
    """
    p = (prev_high + prev_low + prev_close) / 3.0
    return {
        "pivot": round(p, 2),
        "r1": round(2 * p - prev_low, 2),
        "s1": round(2 * p - prev_high, 2),
        "r2": round(p + (prev_high - prev_low), 2),
        "s2": round(p - (prev_high - prev_low), 2),
    }


def previous_day_high_low(daily_bars):
    """Previous completed day's high/low/close from daily bars.

    Takes the bar before the most recent one: if the latest bar is today's
    (in-progress or just closed) session, the bar before it is yesterday.
    Returns {"date", "high", "low", "close", "latest_date"} or None when
    fewer than 2 bars are supplied. Callers fetching pre-open should pass
    bars excluding today so "previous day" is unambiguous.
    """
    if len(daily_bars) < 2:
        return None
    prev = daily_bars[-2]
    return {
        "date": prev["time"][:10],
        "high": prev["high"],
        "low": prev["low"],
        "close": prev["close"],
        "latest_date": daily_bars[-1]["time"][:10],
    }


# ---------------------------------------------------------------- v2: summary

def latest_indicators(bars):
    """One dict with the latest value of every indicator for a bar list.

    Returns None values (with "enough_data": False) when the list is too
    short for an indicator, instead of raising.
    """
    closes = _closes_from(bars)
    n = len(closes)
    s20, s50 = sma(closes, 20), sma(closes, 50)
    e20, e50 = ema(closes, 20), ema(closes, 50)
    r = rsi(closes, 14)
    m = macd(closes)
    a = atr(bars, 14) if bars and isinstance(bars[0], dict) else [None] * n
    x = adx(bars, 14) if bars and isinstance(bars[0], dict) else [None] * n
    v = vwap(bars) if bars and isinstance(bars[0], dict) else [None] * n
    prev = previous_day_high_low(bars) if bars and isinstance(bars[0], dict) else None
    piv = pivot_points(prev["high"], prev["low"], prev["close"]) if prev else None
    return {
        "bars": n,
        "last_close": closes[-1] if closes else None,
        "last_time": bars[-1].get("time") if bars and isinstance(bars[0], dict) else None,
        "sma20": _last(s20), "sma50": _last(s50),
        "ema20": _last(e20), "ema50": _last(e50),
        "rsi14": _last(r),
        "macd": _last(m["macd"]), "macd_signal": _last(m["signal"]),
        "macd_histogram": _last(m["histogram"]),
        "atr14": _last(a),
        "adx14": _last(x),
        "vwap": _last(v),
        "prev_day": prev,
        "pivots": piv,
        "trend": ("uptrend" if (_last(e20) is not None and _last(e50) is not None
                                and _last(e20) > _last(e50)) else
                  "downtrend" if (_last(e20) is not None and _last(e50) is not None
                                 and _last(e20) < _last(e50)) else "unknown"),
        "regime": ("trend" if (_last(x) is not None and _last(x) > 25) else
                   "range" if (_last(x) is not None and _last(x) < 20) else
                   "unknown"),
    }

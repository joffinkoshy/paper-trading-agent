"""Indicator tools: SMA and RSI computed from plain close-price lists.

Pure standard library. RSI uses Wilder's smoothing.
"""


def sma(closes, window):
    """Simple moving average; returns list aligned with closes (None until enough data)."""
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
    """Relative Strength Index (0-100); None until enough data."""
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

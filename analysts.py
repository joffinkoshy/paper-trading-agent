"""Analyst agents — four rule-based analysts, no LLM, no API key.

PAPER TRADING ONLY. Simulated analysis, no broker, no real orders.
Stdlib + ``requests`` only (via the modules below); nothing here calls
an LLM, Gemini, or Ollama.

Each analyst takes ``(symbol, db_path=None)`` and returns a JSON-able
dict with concrete numbers, a one-line ``summary``, and an
``unavailable`` list: anything it could not compute is recorded there
with the reason — never invented, never guessed.

    fundamentals_analyst(symbol)      — screener.py fetch_fundamentals
    technical_analyst(symbol)         — indicators.py + market.py daily bars
    market_structure_analyst(symbol)  — Yahoo OHLCV: daily 1y + intraday 5m 5d
    news_sentiment_analyst(symbol)    — research.py DuckDuckGo search;
                                        price-derived sentiment ONLY when
                                        the search fails, labelled as such

    analyze_symbol(symbol, db_path=None) -> all four reports in one dict
    analyze_all(symbols)              -> {symbol: analyze_symbol(symbol)}

Usage:
    python analysts.py --symbol TCS.NS
    python analysts.py --symbols TCS.NS,RELIANCE.NS
"""

import argparse
import json
import math
import re
import statistics
import sys

import market
import screener

try:
    import indicators as _indicators
except ImportError:  # pragma: no cover
    _indicators = None
try:
    import research as _research
except ImportError:  # pragma: no cover
    _research = None


# ---------------------------------------------------------------- helpers

def _r(x, nd=2):
    """Round a float for JSON output; pass None through."""
    if x is None:
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    return round(v, nd)


def _pct(a, b):
    """(a/b - 1) * 100, or None when b is missing / zero."""
    if a is None or b is None or b == 0:
        return None
    try:
        return (float(a) / float(b) - 1.0) * 100.0
    except (TypeError, ValueError):
        return None


def _last(series):
    for v in reversed(series or []):
        if v is not None:
            return v
    return None


def _base(symbol):
    return symbol.upper().replace(".NS", "").replace(".BO", "")


# ---------------------------------------------------------------- fundamentals

def fundamentals_analyst(symbol, db_path=None):
    """Earnings quality, valuation, leverage (proxy), growth — from
    screener.fetch_fundamentals (Screener.in first, Yahoo fallback).

    ``db_path`` is accepted for a uniform analyst signature; fundamentals
    do not come from the DB, so it is unused here.
    """
    unavailable = []
    try:
        data, source = screener.fetch_fundamentals(symbol)
    except Exception as exc:
        return {
            "analyst": "fundamentals", "symbol": symbol,
            "data_source": "data_unavailable",
            "summary": f"Fundamentals unavailable for {symbol}: {exc}",
            "earnings_quality": {}, "valuation": {}, "leverage": {},
            "growth": {}, "raw": {},
            "unavailable": ["all fundamentals — fetch failed: %s" % exc],
        }

    eps_hist = data.get("eps_history") or []  # [(year, eps)]
    eps_vals = [v for _, v in eps_hist]
    price = data.get("current_price")
    avg_eps_3y = data.get("avg_eps_3y")
    if avg_eps_3y is None and len(eps_vals) >= 3:
        avg_eps_3y = sum(eps_vals[-3:]) / 3.0

    # --- earnings quality ------------------------------------------------
    eq = {}
    if eps_vals:
        eq["eps_years"] = [y for y, _ in eps_hist]
        eq["eps_values"] = [_r(v) for _, v in eps_hist]
        eq["positive_years"] = sum(1 for v in eps_vals if v > 0)
        eq["total_years"] = len(eps_vals)
        eq["avg_eps_3y"] = _r(avg_eps_3y)
        eq["latest_eps"] = _r(eps_vals[-1])
        eq["earliest_eps"] = _r(eps_vals[0])
        if len(eps_vals) >= 2:
            mean_eps = sum(eps_vals) / len(eps_vals)
            eq["eps_stddev"] = _r(statistics.pstdev(eps_vals)) if len(eps_vals) > 1 else None
            eq["eps_cv_pct"] = _r(100.0 * eq["eps_stddev"] / mean_eps) if mean_eps else None
        # Longest recent run of positive EPS (stability, not a 10y proof).
        run = 0
        for v in reversed(eps_vals):
            if v > 0:
                run += 1
            else:
                break
        eq["consecutive_positive_eps_years"] = run
    else:
        unavailable.append("eps_history — no annual EPS series from %s" % source)

    # --- valuation --------------------------------------------------------
    val = {}
    pe_avg = data.get("pe_avg_earnings")
    if pe_avg is None and price is not None and avg_eps_3y:
        pe_avg = price / avg_eps_3y
    val["current_price"] = _r(price)
    val["trailing_pe"] = _r(data.get("trailing_pe"))
    val["pe_on_avg_eps_3y"] = _r(pe_avg)
    val["price_to_book"] = _r(data.get("price_to_book"))
    val["book_value"] = _r(data.get("book_value"))
    val["dividend_yield_pct"] = _r(data.get("dividend_yield"))
    val["market_cap_rs"] = _r(data.get("market_cap"), 0) if data.get("market_cap") is not None else None
    val["roce_pct"] = _r(data.get("roce"))
    val["roe_pct"] = _r(data.get("roe"))
    intrinsic = None
    if avg_eps_3y and avg_eps_3y > 0:
        intrinsic = avg_eps_3y * 15.0  # Graham max defensive P/E (see strategies.GRAHAM)
    val["intrinsic_value_avg_eps_x15"] = _r(intrinsic)
    if intrinsic and price:
        val["margin_of_safety_pct"] = _r(100.0 * (intrinsic - price) / intrinsic)
        val["price_vs_intrinsic_pct"] = _r(100.0 * (price - intrinsic) / intrinsic)
    else:
        unavailable.append("intrinsic value / margin of safety — no usable avg EPS (3y)")
    if pe_avg is not None:
        val["pe_vs_graham_max_15"] = "above" if pe_avg > 15 else "at-or-below"
    if val["price_to_book"] is not None:
        val["pb_vs_graham_max_1_5"] = "above" if val["price_to_book"] > 1.5 else "at-or-below"
    if val["pe_on_avg_eps_3y"] is not None and val["price_to_book"] is not None:
        val["pe_x_pb"] = _r(val["pe_on_avg_eps_3y"] * val["price_to_book"])
        val["pe_x_pb_vs_graham_max_22_5"] = "above" if val["pe_x_pb"] > 22.5 else "at-or-below"

    # --- leverage (proxy only) --------------------------------------------
    lev = {}
    borrow = data.get("total_borrowings")
    if borrow is None:
        borrow = data.get("total_debt")
    if borrow is not None:
        lev["total_borrowings_rs"] = _r(borrow, 0)
        lev["total_borrowings_label"] = (
            "proxy: latest annual balance-sheet 'Borrowings +' from Screener.in "
            "(Rs crore x 1e7); NOT long-term debt and NOT net-current-assets — "
            "do not use as the Graham financial-condition test")
        if data.get("market_cap"):
            lev["borrowings_as_pct_of_market_cap"] = _r(100.0 * borrow / data["market_cap"])
    else:
        unavailable.append("leverage — no borrowings / total-debt field from %s" % source)
        lev["total_borrowings_rs"] = None
        lev["total_borrowings_label"] = "unavailable"

    # --- growth -------------------------------------------------------------
    gr = {}
    if len(eps_vals) >= 2 and eps_vals[0] > 0:
        gr["eps_growth_first_to_latest_pct"] = _r(_pct(eps_vals[-1], eps_vals[0]))
        gr["eps_growth_span"] = "%s to %s (%d years)" % (
            eps_hist[0][0], eps_hist[-1][0], len(eps_vals))
        n_years = len(eps_vals) - 1
        if n_years > 0 and eps_vals[-1] > 0:
            gr["eps_cagr_pct"] = _r(100.0 * ((eps_vals[-1] / eps_vals[0]) ** (1.0 / n_years) - 1.0))
    if len(eps_vals) >= 6:
        base3 = sum(eps_vals[:3]) / 3.0
        recent3 = sum(eps_vals[-3:]) / 3.0
        if base3 > 0:
            gr["eps_growth_3y_avg_vs_earliest_3y_avg_pct"] = _r(_pct(recent3, base3))
            gr["eps_growth_3y_windows"] = "%s-%s vs %s-%s" % (
                eps_hist[0][0], eps_hist[2][0], eps_hist[-3][0], eps_hist[-1][0])
    if not gr:
        unavailable.append("eps growth — fewer than 2 annual EPS values from %s" % source)

    # --- fields Screener/Yahoo cannot evidence ------------------------------
    unavailable.append("current_ratio — Screener.in publishes no current-assets / "
                       "current-liabilities split; Yahoo fallback may supply it, "
                       "but it did not for this symbol")
    if data.get("current_ratio") is not None:
        # Yahoo fallback did supply it after all — report it, drop the note.
        val["current_ratio"] = _r(data.get("current_ratio"))
        unavailable.pop()
    unavailable.append("20y dividend record — Screener.in shows only ~%d years of "
                       "dividend payouts (%d consecutive recent years > 0); "
                       "Graham needs 20 years, which this source cannot evidence"
                       % (data.get("dividend_payout_years_shown") or 0,
                          data.get("dividend_payout_years") or 0))

    parts = []
    if val.get("pe_on_avg_eps_3y") is not None:
        parts.append("P/E on 3y avg EPS %.1f" % val["pe_on_avg_eps_3y"])
    if val.get("margin_of_safety_pct") is not None:
        parts.append("margin of safety %.1f%%" % val["margin_of_safety_pct"])
    if gr.get("eps_growth_first_to_latest_pct") is not None:
        parts.append("EPS %+.1f%% over %d years" % (
            gr["eps_growth_first_to_latest_pct"], len(eps_vals)))
    if eq.get("positive_years") is not None:
        parts.append("EPS positive %d/%d years" % (eq["positive_years"], eq["total_years"]))
    summary = ("Fundamentals (%s): %s." % (source, "; ".join(parts))
               if parts else "Fundamentals (%s): no usable EPS/valuation numbers." % source)

    return {
        "analyst": "fundamentals", "symbol": symbol,
        "data_source": source,
        "summary": summary,
        "earnings_quality": eq, "valuation": val, "leverage": lev,
        "growth": gr,
        "raw": {k: v for k, v in data.items() if k != "eps_history"},
        "eps_history": [[y, _r(v)] for y, v in eps_hist],
        "unavailable": unavailable,
    }


# ---------------------------------------------------------------- technical

def _swing_points(bars, lookback=2):
    """Local swing highs/lows (a bar higher/lower than `lookback` bars
    either side). Returns list of {"date","type","price"} oldest first."""
    swings = []
    for i in range(lookback, len(bars) - lookback):
        h, l = bars[i]["high"], bars[i]["low"]
        if all(h >= bars[j]["high"] for j in range(i - lookback, i + lookback + 1) if j != i) \
                and h > bars[i - 1]["high"] and h > bars[i + 1]["high"]:
            swings.append({"date": bars[i]["time"][:10], "type": "swing_high", "price": _r(h)})
        elif all(l <= bars[j]["low"] for j in range(i - lookback, i + lookback + 1) if j != i) \
                and l < bars[i - 1]["low"] and l < bars[i + 1]["low"]:
            swings.append({"date": bars[i]["time"][:10], "type": "swing_low", "price": _r(l)})
    return swings


def technical_analyst(symbol, db_path=None):
    """Trend, momentum, support/resistance, OHLCV-only chart patterns —
    from market.get_daily(symbol, '1y') + indicators.py.

    ``db_path`` is accepted for a uniform analyst signature; technicals
    do not come from the DB, so it is unused here.
    """
    unavailable = []
    try:
        bars = market.get_daily(symbol, "1y")
    except Exception as exc:
        return {
            "analyst": "technical", "symbol": symbol,
            "data_source": "data_unavailable",
            "summary": f"Technical analysis unavailable for {symbol}: {exc}",
            "trend": {}, "momentum": {}, "support_resistance": {},
            "patterns": {}, "unavailable": ["daily bars — %s" % exc],
        }
    closes = [b["close"] for b in bars]
    n = len(bars)
    last_close = closes[-1]
    last_date = bars[-1]["time"][:10]

    ind = _indicators.latest_indicators(bars) if _indicators is not None else {}
    ema20 = _last(_indicators.ema(closes, 20)) if _indicators else None
    ema50 = _last(_indicators.ema(closes, 50)) if _indicators else None
    sma20 = _last(_indicators.sma(closes, 20)) if _indicators else None
    sma50 = _last(_indicators.sma(closes, 50)) if _indicators else None
    rsi14 = _last(_indicators.rsi(closes, 14)) if _indicators else None
    macd_d = _indicators.macd(closes) if _indicators else {}
    macd_line = _last(macd_d.get("macd", []))
    macd_sig = _last(macd_d.get("signal", []))
    macd_hist = _last(macd_d.get("histogram", []))
    atr14 = _last(_indicators.atr(bars, 14)) if _indicators else None
    adx14 = _last(_indicators.adx(bars, 14)) if _indicators else None
    vwap_series = _indicators.vwap(bars) if _indicators else []
    vwap_last = _last(vwap_series)

    trend = {
        "last_close": _r(last_close), "last_date": last_date, "bars": n,
        "ema20": _r(ema20), "ema50": _r(ema50),
        "sma20": _r(sma20), "sma50": _r(sma50),
        "ema20_vs_ema50": ("above" if ema20 is not None and ema50 is not None and ema20 > ema50
                           else "below" if ema20 is not None and ema50 is not None
                           else "unavailable"),
        "sma20_vs_sma50": ("above" if sma20 is not None and sma50 is not None and sma20 > sma50
                           else "below" if sma20 is not None and sma50 is not None
                           else "unavailable"),
        "price_vs_ema20_pct": _r(_pct(last_close, ema20)),
        "price_vs_sma50_pct": _r(_pct(last_close, sma50)),
        "trend_label": ind.get("trend"),
    }
    momentum = {
        "rsi14": _r(rsi14, 1),
        "rsi_label": ("overbought (>70)" if rsi14 is not None and rsi14 > 70
                      else "oversold (<30)" if rsi14 is not None and rsi14 < 30
                      else "neutral (30-70)" if rsi14 is not None else "unavailable"),
        "macd_line": _r(macd_line), "macd_signal": _r(macd_sig),
        "macd_histogram": _r(macd_hist),
        "macd_label": ("above signal (bullish)" if macd_line is not None and macd_sig is not None and macd_line > macd_sig
                       else "below signal (bearish)" if macd_line is not None and macd_sig is not None
                       else "unavailable"),
        "atr14": _r(atr14), "atr14_pct_of_price": _r(100.0 * atr14 / last_close) if atr14 else None,
        "adx14": _r(adx14, 1),
        "adx_label": ("trend (>25)" if adx14 is not None and adx14 > 25
                      else "range (<20)" if adx14 is not None and adx14 < 20
                      else "transitional (20-25)" if adx14 is not None else "unavailable"),
        "vwap_latest_daily": _r(vwap_last),
        "price_vs_vwap_pct": _r(_pct(last_close, vwap_last)),
    }

    prev = _indicators.previous_day_high_low(bars) if _indicators else None
    pivots = _indicators.pivot_points(prev["high"], prev["low"], prev["close"]) if prev and _indicators else None
    sr = {"previous_day": prev, "pivot_points": pivots}
    if prev:
        sr["price_vs_pivot_pct"] = _r(_pct(last_close, pivots["pivot"])) if pivots else None
        sr["distance_to_r1_pct"] = _r(_pct(pivots["r1"], last_close)) if pivots else None
        sr["distance_to_s1_pct"] = _r(_pct(last_close, pivots["s1"])) if pivots else None
    else:
        unavailable.append("previous-day high/low and pivot points — fewer than 2 daily bars")

    # --- OHLCV-only patterns (numbers only, never from a picture) ----------
    patterns = {}
    # Breakout: close above the highest high of the previous 20 days.
    if n >= 21:
        high20 = max(b["high"] for b in bars[-21:-1])
        patterns["breakout_20d"] = {
            "close": _r(last_close), "prior_20d_high": _r(high20),
            "is_breakout": bool(last_close > high20),
            "close_vs_20d_high_pct": _r(_pct(last_close, high20)),
        }
        low20 = min(b["low"] for b in bars[-21:-1])
        patterns["range_20d"] = {
            "high_20d": _r(high20), "low_20d": _r(low20),
            "range_pct": _r(100.0 * (high20 - low20) / last_close),
            "position_in_range_pct": _r(100.0 * (last_close - low20) / (high20 - low20)) if high20 > low20 else None,
        }
    else:
        unavailable.append("20-day breakout/range — fewer than 21 daily bars")
    # Pullback: in the last 10 bars a low touched EMA20 (within 0.5%) or
    # the daily VWAP (within 0.5%), and the latest close is back above it.
    ema20_series = _indicators.ema(closes, 20) if _indicators else []
    touch_ema = touch_vwap = None
    for j in range(max(0, n - 10), n):
        if ema20_series[j] is not None and bars[j]["low"] <= ema20_series[j] * 1.005:
            touch_ema = bars[j]["time"][:10]
        if vwap_series[j] is not None and bars[j]["low"] <= vwap_series[j] * 1.005:
            touch_vwap = bars[j]["time"][:10]
    patterns["pullback"] = {
        "touched_ema20_last_10d": touch_ema,
        "touched_vwap_last_10d": touch_vwap,
        "close_above_ema20": bool(ema20 is not None and last_close > ema20),
        "close_above_vwap": bool(vwap_last is not None and last_close > vwap_last),
        "is_pullback_bounce": bool(
            (touch_ema is not None or touch_vwap is not None)
            and ((ema20 is not None and last_close > ema20)
                 or (vwap_last is not None and last_close > vwap_last))),
        "note": "daily-bar VWAP resets each session (indicators.vwap); "
                "the touch test uses each day's own VWAP, not an intraday VWAP",
    }
    # Range regime: ADX < 20 and price inside the 20-day range.
    patterns["range_regime"] = {
        "adx14": _r(adx14, 1),
        "is_range": bool(adx14 is not None and adx14 < 20),
        "note": "ADX<20 = weak/sideways per Gujral study note §2.2",
    }
    # Higher highs / lower lows: last 5 swing points.
    swings = _swing_points(bars)
    last5 = swings[-5:]
    patterns["swings_last_5"] = last5
    if len(last5) >= 2:
        highs = [s["price"] for s in last5 if s["type"] == "swing_high"]
        lows = [s["price"] for s in last5 if s["type"] == "swing_low"]
        patterns["swing_structure"] = {
            "swing_highs_rising": bool(len(highs) >= 2 and highs[-1] > highs[0]),
            "swing_lows_rising": bool(len(lows) >= 2 and lows[-1] > lows[0]),
            "swing_highs": highs, "swing_lows": lows,
            "label": ("higher highs + higher lows (uptrend structure)"
                      if len(highs) >= 2 and len(lows) >= 2 and highs[-1] > highs[0] and lows[-1] > lows[0]
                      else "lower highs + lower lows (downtrend structure)"
                      if len(highs) >= 2 and len(lows) >= 2 and highs[-1] < highs[0] and lows[-1] < lows[0]
                      else "mixed / no clear swing structure"),
        }
    else:
        patterns["swing_structure"] = {"label": "unavailable — fewer than 2 swing points in the last year"}
        unavailable.append("swing structure — fewer than 2 swing points found")

    parts = []
    if trend["ema20_vs_ema50"] != "unavailable":
        parts.append("EMA20 %s EMA50" % trend["ema20_vs_ema50"])
    if rsi14 is not None:
        parts.append("RSI14 %.1f" % rsi14)
    if macd_line is not None and macd_sig is not None:
        parts.append("MACD %.2f vs signal %.2f" % (macd_line, macd_sig))
    if adx14 is not None:
        parts.append("ADX14 %.1f (%s)" % (adx14, momentum["adx_label"]))
    if patterns.get("breakout_20d", {}).get("is_breakout"):
        parts.append("20-day breakout")
    summary = ("Technical (%s, %d daily bars): %s."
               % (last_date, n, "; ".join(parts)) if parts
               else "Technical: no usable indicator numbers from %d daily bars." % n)

    return {
        "analyst": "technical", "symbol": symbol,
        "data_source": "yahoo_chart_daily_1y",
        "summary": summary,
        "trend": trend, "momentum": momentum,
        "support_resistance": sr, "patterns": patterns,
        "unavailable": unavailable,
    }


# ---------------------------------------------------------------- market structure

def market_structure_analyst(symbol, db_path=None):
    """Liquidity, volume, volume profile, volatility regime, session
    behaviour — from Yahoo OHLCV: daily bars 1y + intraday 5m 5d.

    ``db_path`` is accepted for a uniform analyst signature; market
    structure does not come from the DB, so it is unused here.
    """
    unavailable = []
    try:
        bars = market.get_daily(symbol, "1y")
    except Exception as exc:
        return {
            "analyst": "market_structure", "symbol": symbol,
            "data_source": "data_unavailable",
            "summary": f"Market structure unavailable for {symbol}: {exc}",
            "liquidity": {}, "volume": {}, "volume_profile": {},
            "volatility_regime": {}, "session_behaviour": {},
            "unavailable": ["daily bars — %s" % exc],
        }
    n = len(bars)
    last = bars[-1]
    last_close = last["close"]
    closes = [b["close"] for b in bars]
    vols = [b["volume"] for b in bars if b.get("volume") is not None]

    # --- liquidity proxy ---------------------------------------------------
    hl_pct = [100.0 * (b["high"] - b["low"]) / b["close"]
              for b in bars if b.get("high") is not None and b.get("low") is not None and b["close"]]
    avg_hl_pct = sum(hl_pct) / len(hl_pct) if hl_pct else None
    avg_close = sum(closes) / len(closes) if closes else None
    avg_vol = sum(vols) / len(vols) if vols else None
    avg_turnover = avg_vol * avg_close if avg_vol and avg_close else None
    liquidity = {
        "avg_high_low_range_pct_of_price": _r(avg_hl_pct),
        "avg_daily_volume": _r(avg_vol, 0) if avg_vol else None,
        "avg_close": _r(avg_close),
        "avg_daily_turnover_rs": _r(avg_turnover, 0) if avg_turnover else None,
        "bars_used": len(hl_pct),
        "note": "liquidity proxy only: average daily high-low range as % of "
                "price and average daily turnover (avg volume x avg close). "
                "No order-book / bid-ask data from the free Yahoo feed, so "
                "true spread/depth is unavailable.",
    }
    if avg_vol is None:
        unavailable.append("average volume / turnover — no volume in daily bars")

    # --- relative volume + spikes -------------------------------------------
    volume = {}
    last20 = bars[-20:]
    prior20_vols = [b["volume"] for b in bars[-21:-1] if b.get("volume") is not None]
    avg_vol20 = sum(prior20_vols) / len(prior20_vols) if prior20_vols else None
    latest_vol = last.get("volume")
    volume["latest_volume"] = _r(latest_vol, 0) if latest_vol is not None else None
    volume["latest_date"] = last["time"][:10]
    volume["avg_volume_prior_20d"] = _r(avg_vol20, 0) if avg_vol20 else None
    volume["relative_volume_latest_vs_20d_avg"] = (
        _r(latest_vol / avg_vol20) if latest_vol is not None and avg_vol20 else None)
    spikes = []
    if avg_vol20:
        for b in last20:
            v = b.get("volume")
            if v is not None and v > 2.0 * avg_vol20:
                spikes.append({"date": b["time"][:10], "volume": _r(v, 0),
                               "multiple_of_20d_avg": _r(v / avg_vol20)})
    volume["volume_spikes_last_20d_gt_2x_avg"] = spikes
    volume["volume_spike_count_last_20d"] = len(spikes)
    if latest_vol is None or avg_vol20 is None:
        unavailable.append("relative volume — latest or 20-day average volume missing")

    # --- volume profile by price level (approximation) ----------------------
    vp = {}
    last60 = bars[-60:]
    lo = min(b["low"] for b in last60 if b.get("low") is not None)
    hi = max(b["high"] for b in last60 if b.get("high") is not None)
    if hi > lo:
        width = (hi - lo) / 10.0
        bins = [{"bin_low": _r(lo + i * width), "bin_high": _r(lo + (i + 1) * width),
                 "volume": 0, "days": 0} for i in range(10)]
        for b in last60:
            v = b.get("volume") or 0
            idx = min(9, max(0, int((b["close"] - lo) / width))) if width else 0
            bins[idx]["volume"] += v
            bins[idx]["days"] += 1
        total_v = sum(x["volume"] for x in bins) or 1
        for x in bins:
            x["volume"] = _r(x["volume"], 0)
            x["volume_share_pct"] = _r(100.0 * x["volume"] / total_v)
        poc = max(bins, key=lambda x: x["volume"])
        vp = {
            "bins": bins,
            "point_of_control": {"bin_low": poc["bin_low"], "bin_high": poc["bin_high"],
                                 "bin_centre": _r((poc["bin_low"] + poc["bin_high"]) / 2.0),
                                 "volume": poc["volume"],
                                 "volume_share_pct": poc["volume_share_pct"],
                                 "days": poc["days"]},
            "price_range_60d": {"low": _r(lo), "high": _r(hi)},
            "last_close": _r(last_close),
            "poc_vs_last_close_pct": _r(_pct(last_close, (poc["bin_low"] + poc["bin_high"]) / 2.0)),
            "note": "APPROXIMATION from daily bars only: each day's whole "
                    "volume is bucketed at that day's close into 10 price "
                    "bins over the last 60 days. This is NOT tick-level "
                    "volume profile; intraday distribution within a day "
                    "is invisible to this feed.",
        }
    else:
        unavailable.append("volume profile — 60-day high/low range is degenerate")
        vp = {"note": "unavailable — 60-day high/low range is degenerate"}

    # --- volatility regime ---------------------------------------------------
    atr14 = _last(_indicators.atr(bars, 14)) if _indicators else None
    adx14 = _last(_indicators.adx(bars, 14)) if _indicators else None
    vol_reg = {
        "atr14": _r(atr14),
        "atr14_pct_of_price": _r(100.0 * atr14 / last_close) if atr14 else None,
        "adx14": _r(adx14, 1),
        "regime": ("trend" if adx14 is not None and adx14 > 25
                   else "range" if adx14 is not None and adx14 < 20
                   else "transitional" if adx14 is not None else "unavailable"),
        "note": "ADX thresholds per Gujral study note §2.2: <20 range, >25 trend.",
    }
    if atr14 is None:
        unavailable.append("ATR14 — fewer than 14 daily bars")
    if adx14 is None:
        unavailable.append("ADX14 — fewer than ~28 daily bars")

    # --- session behaviour ---------------------------------------------------
    sess = {}
    oc = [100.0 * (b["close"] - b["open"]) / b["open"]
          for b in bars if b.get("open")]
    cc = [100.0 * (closes[i] - closes[i - 1]) / closes[i - 1]
          for i in range(1, len(closes))]
    sess["avg_open_to_close_pct"] = _r(sum(oc) / len(oc)) if oc else None
    sess["avg_abs_open_to_close_pct"] = _r(sum(abs(x) for x in oc) / len(oc)) if oc else None
    sess["avg_close_to_close_pct"] = _r(sum(cc) / len(cc)) if cc else None
    sess["avg_abs_close_to_close_pct"] = _r(sum(abs(x) for x in cc) / len(cc)) if cc else None
    up20 = [b for b in last20 if b["close"] > b["open"]]
    sess["pct_days_closing_up_last_20d"] = _r(100.0 * len(up20) / len(last20)) if last20 else None
    sess["up_days_last_20d"] = len(up20)
    sess["days_last_20d"] = len(last20)
    ret20 = _pct(last_close, bars[-21]["close"]) if n >= 21 else None
    sess["return_last_20d_pct"] = _r(ret20)

    # First-hour range from intraday 5m bars, grouped by session date.
    try:
        intra = market.get_intraday(symbol, "5m", "5d")
        by_day = {}
        for b in intra:
            by_day.setdefault(b["time"][:10], []).append(b)
        first_hour_ranges = []
        for day, day_bars in sorted(by_day.items()):
            # First hour of the session: bars from 09:15 up to 10:15 IST.
            fh = [b for b in day_bars if "09:15" <= b["time"][11:16] < "10:15"]
            if len(fh) >= 2:
                rng = max(b["high"] for b in fh) - min(b["low"] for b in fh)
                first_hour_ranges.append({
                    "date": day,
                    "first_hour_range_rs": _r(rng),
                    "first_hour_range_pct_of_open": _r(100.0 * rng / fh[0]["open"]) if fh[0].get("open") else None,
                    "bars": len(fh),
                })
        if first_hour_ranges:
            vals = [x["first_hour_range_pct_of_open"] for x in first_hour_ranges
                    if x["first_hour_range_pct_of_open"] is not None]
            sess["avg_first_hour_range_pct_of_open"] = _r(sum(vals) / len(vals)) if vals else None
            sess["first_hour_ranges_by_day"] = first_hour_ranges
            sess["intraday_sessions_used"] = len(first_hour_ranges)
            sess["intraday_bars"] = len(intra)
        else:
            unavailable.append("first-hour range — no intraday bars in the 09:15-10:15 window")
            sess["avg_first_hour_range_pct_of_open"] = None
    except Exception as exc:
        unavailable.append("first-hour range — intraday 5m fetch failed: %s" % exc)
        sess["avg_first_hour_range_pct_of_open"] = None
        sess["intraday_error"] = str(exc)

    parts = []
    if avg_hl_pct is not None:
        parts.append("avg daily range %.2f%% of price" % avg_hl_pct)
    if volume.get("relative_volume_latest_vs_20d_avg") is not None:
        parts.append("relative volume %.2fx" % volume["relative_volume_latest_vs_20d_avg"])
    if vol_reg.get("atr14_pct_of_price") is not None:
        parts.append("ATR14 %.2f%%" % vol_reg["atr14_pct_of_price"])
    if adx14 is not None:
        parts.append("ADX14 %.1f (%s)" % (adx14, vol_reg["regime"]))
    if vp.get("point_of_control"):
        parts.append("point of control ~Rs %.0f" % vp["point_of_control"]["bin_centre"])
    summary = ("Market structure (%d daily bars): %s."
               % (n, "; ".join(parts)) if parts
               else "Market structure: no usable numbers from %d daily bars." % n)

    return {
        "analyst": "market_structure", "symbol": symbol,
        "data_source": "yahoo_chart_daily_1y + intraday_5m_5d",
        "summary": summary,
        "liquidity": liquidity, "volume": volume,
        "volume_profile": vp, "volatility_regime": vol_reg,
        "session_behaviour": sess,
        "unavailable": unavailable,
    }


# ---------------------------------------------------------------- news sentiment

_POS_WORDS = ("beat", "beats", "growth", "profit", "record", "surge", "surges",
              "gain", "gains", "upgrade", "upgrades", "strong", "wins", "win",
              "deal", "expansion", "launch", "positive", "rise", "rises")
_NEG_WORDS = ("miss", "misses", "fall", "falls", "drop", "drops", "decline",
              "declines", "loss", "losses", "downgrade", "downgrades", "weak",
              "probe", "fine", "fraud", "layoff", "layoffs", "negative",
              "slump", "plunge")


def news_sentiment_analyst(symbol, db_path=None):
    """Recent news via research.search_ddg (DuckDuckGo HTML, free, no key).

    When the search fails — DuckDuckGo often returns HTTP 202 from this
    environment — that is recorded honestly (status + what was attempted)
    and the analyst falls back to price-derived sentiment ONLY, labelled
    as such. No headline, event, or sentiment score is ever invented.

    ``db_path`` is accepted for a uniform analyst signature; news does
    not come from the DB, so it is unused here.
    """
    unavailable = []
    query = "%s stock news India" % _base(symbol)
    results = []
    search_error = None
    search_status = None
    if _research is None:
        search_error = "research.py could not be imported in this environment"
    else:
        try:
            results = _research.search_ddg(query, max_results=8)
        except Exception as exc:
            search_error = str(exc)
            m = re.search(r"HTTP (\d+)", search_error)
            search_status = int(m.group(1)) if m else None

    if search_error is not None:
        unavailable.append(
            "news search — DuckDuckGo HTML search for %r failed (%s); "
            "no headlines were retrieved, so no news sentiment can be "
            "computed from news" % (query, search_error))
    elif not results:
        unavailable.append("news search — DuckDuckGo returned no results for %r" % query)

    # Price-derived sentiment ONLY (real bars, never presented as news).
    price_sentiment = {}
    try:
        bars = market.get_daily(symbol, "1y")
        closes = [b["close"] for b in bars]
        last20 = bars[-20:]
        up = sum(1 for b in last20 if b["close"] > b["open"])
        rsi14 = _last(_indicators.rsi(closes, 14)) if _indicators else None
        price_sentiment = {
            "return_20d_pct": _r(_pct(closes[-1], closes[-21])) if len(closes) >= 21 else None,
            "return_60d_pct": _r(_pct(closes[-1], closes[-61])) if len(closes) >= 61 else None,
            "pct_up_days_last_20d": _r(100.0 * up / len(last20)) if last20 else None,
            "rsi14": _r(rsi14, 1) if rsi14 is not None else None,
            "label": "PRICE-DERIVED SENTIMENT ONLY — computed from real daily "
                     "bars (20d return, % up-days, RSI14). This is market "
                     "action, NOT news sentiment; no headline or event is "
                     "implied.",
        }
    except Exception as exc:
        price_sentiment = {"label": "price-derived sentiment also unavailable: %s" % exc}
        unavailable.append("price-derived sentiment — daily bars failed: %s" % exc)

    headlines = []
    sentiment_note = None
    if results:
        for r in results:
            headlines.append({"title": r.get("title", ""),
                              "url": r.get("url", ""),
                              "snippet": r.get("snippet", "")})
        # Crude keyword count over titles+snippets — labelled as such,
        # NOT a sentiment model or a score.
        text = " ".join((h["title"] + " " + h["snippet"]).lower() for h in headlines)
        pos = sum(text.count(w) for w in _POS_WORDS)
        neg = sum(text.count(w) for w in _NEG_WORDS)
        sentiment_note = {
            "positive_keyword_hits": pos, "negative_keyword_hits": neg,
            "label": "crude keyword count over %d retrieved headlines "
                     "(positive-word hits minus negative-word hits); NOT a "
                     "sentiment model, NOT a scored sentiment — read the "
                     "headlines themselves" % len(headlines),
        }

    if results:
        summary = ("News (%d DuckDuckGo results for %r): %d positive / %d "
                   "negative keyword hits (crude count only — see note)."
                   % (len(headlines), query,
                      sentiment_note["positive_keyword_hits"],
                      sentiment_note["negative_keyword_hits"]))
    else:
        ps = price_sentiment
        summary = ("News unavailable (DuckDuckGo search failed%s) — "
                   "price-derived sentiment only: 20d return %s%%, %s%% "
                   "up-days in last 20, RSI14 %s."
                   % (" — HTTP %s" % search_status if search_status else "",
                      ps.get("return_20d_pct"), ps.get("pct_up_days_last_20d"),
                      ps.get("rsi14")))

    return {
        "analyst": "news_sentiment", "symbol": symbol,
        "data_source": "duckduckgo_html_search" if results else "price_bars_only (news search failed)",
        "summary": summary,
        "query": query,
        "search_error": search_error,
        "search_http_status": search_status,
        "headlines": headlines,
        "keyword_sentiment": sentiment_note,
        "price_derived_sentiment": price_sentiment,
        "unavailable": unavailable,
    }


# ---------------------------------------------------------------- combined

def analyze_symbol(symbol, db_path=None):
    """All four analyst reports for one symbol, in one dict.

    One analyst failing never blocks the others: a failed analyst still
    returns its dict with data_source 'data_unavailable' and the reason
    in ``unavailable``.
    """
    return {
        "symbol": symbol,
        "fundamentals": fundamentals_analyst(symbol, db_path=db_path),
        "technical": technical_analyst(symbol, db_path=db_path),
        "market_structure": market_structure_analyst(symbol, db_path=db_path),
        "news_sentiment": news_sentiment_analyst(symbol, db_path=db_path),
    }


def analyze_all(symbols):
    """{symbol: analyze_symbol(symbol)} for a list of symbols."""
    out = {}
    for s in symbols:
        try:
            out[s] = analyze_symbol(s)
        except Exception as exc:  # never let one symbol kill the batch
            out[s] = {"symbol": s, "error": str(exc)}
    return out


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(description="Run the four analysts on NSE symbols.")
    ap.add_argument("--symbol", default=None)
    ap.add_argument("--symbols", default=None)
    ap.add_argument("--db", default=None, help="Path to agent.db (accepted, unused by analysts)")
    args = ap.parse_args(argv)
    symbols = []
    if args.symbols:
        symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    if args.symbol:
        symbols.append(args.symbol)
    if not symbols:
        symbols = ["TCS.NS"]
    for s in symbols:
        print(json.dumps(analyze_symbol(s, db_path=args.db), indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())

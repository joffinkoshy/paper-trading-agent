"""Market data: free Yahoo Finance chart API, no key, no login.

Fetches OHLCV bars for a symbol (e.g. RELIANCE.NS, TCS.NS, INFY.NS).

Public API (v2 contract, ARCHITECTURE.md section 1):
  get_daily(symbol, period="1y")        -> list of bars, oldest first
  get_intraday(symbol, interval="5m")   -> list of bars, oldest first
  fetch_history(symbol, range_="1y", interval="1d")  -> v1 compat, {"date", "close"}

A bar is {"time", "open", "high", "low", "close", "volume"} where "time" is an
ISO-8601 timestamp in Asia/Kolkata (IST). Daily bars carry the 09:15 IST
session-open time; intraday bars carry their own candle time.

Honesty rules (ARCHITECTURE.md section 5): every fetch retries up to 3 times
with exponential backoff; if Yahoo blocks the request or returns no usable
bars, a RuntimeError is raised with what happened — prices are NEVER invented
or filled in. Callers must surface the error, not guess.

Intraday range limits of the free API: 5m/15m bars are available for roughly
the last 60 days. get_intraday defaults to range "5d" (the last full sessions)
and accepts range="60d" at most.
"""

import time
from datetime import datetime, timezone

import requests

try:
    from zoneinfo import ZoneInfo
    _IST = ZoneInfo("Asia/Kolkata")
except Exception:  # pragma: no cover - very old Python without zoneinfo
    _IST = timezone.utc

_HEADERS = {"User-Agent": "paper-trading-agent/0.1 (student project; contact: joffin2012@gmail.com)"}
_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"

_MAX_RETRIES = 3
_BACKOFF_BASE_S = 2.0
_MIN_DAILY_BARS = 60


def _fetch_chart(symbol, range_, interval):
    """Raw chart fetch with retry + exponential backoff.

    Returns the parsed ``result`` dict from the chart API.
    Raises RuntimeError describing the failure (HTTP status / empty result /
    blocked) after all retries — never returns invented data.
    """
    last_exc = None
    for attempt in range(1, _MAX_RETRIES + 1):
        try:
            r = requests.get(
                _URL.format(symbol=symbol),
                params={"range": range_, "interval": interval},
                headers=_HEADERS,
                timeout=20,
            )
            if r.status_code == 429:
                raise RuntimeError("HTTP 429 rate-limited by Yahoo")
            r.raise_for_status()
            payload = r.json()
            chart = payload.get("chart", {})
            error = chart.get("error")
            if error:
                raise RuntimeError(f"Yahoo chart API error: {error.get('description') or error}")
            results = chart.get("result") or []
            if not results:
                raise RuntimeError("Yahoo returned no result for this symbol")
            return results[0]
        except RuntimeError:
            raise
        except Exception as exc:  # network / JSON / timeout
            last_exc = exc
            if attempt < _MAX_RETRIES:
                time.sleep(_BACKOFF_BASE_S ** attempt)
    raise RuntimeError(
        f"chart fetch for {symbol} ({range_}/{interval}) failed after "
        f"{_MAX_RETRIES} attempts: {last_exc}"
    )


def _bars_from_result(result):
    """Convert a chart-API result dict into a list of OHLCV bar dicts."""
    stamps = result.get("timestamp") or []
    quote = (result.get("indicators", {}).get("quote") or [{}])[0]
    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []
    volumes = quote.get("volume") or []
    bars = []
    for i, ts in enumerate(stamps):
        c = closes[i] if i < len(closes) else None
        if c is None:
            continue  # skip incomplete / null candles, never invent a close
        t = datetime.fromtimestamp(ts, tz=_IST).isoformat(timespec="seconds")
        bars.append({
            "time": t,
            "open": opens[i] if i < len(opens) else None,
            "high": highs[i] if i < len(highs) else None,
            "low": lows[i] if i < len(lows) else None,
            "close": c,
            "volume": volumes[i] if i < len(volumes) else None,
        })
    return bars


def get_daily(symbol, period="1y"):
    """Daily OHLCV bars, oldest first. ``period`` is a Yahoo range string
    ("1mo", "3mo", "6mo", "1y", "2y", "5y", "max"). Raises RuntimeError if
    fewer than 60 bars come back or the source is blocked/empty."""
    result = _fetch_chart(symbol, period, "1d")
    bars = _bars_from_result(result)
    if len(bars) < _MIN_DAILY_BARS:
        raise RuntimeError(
            f"get_daily({symbol}, {period!r}): only {len(bars)} daily bars returned "
            f"(need >= {_MIN_DAILY_BARS}); source may be blocked or the symbol invalid"
        )
    return bars


def get_intraday(symbol, interval="5m", range_="5d"):
    """Intraday OHLCV bars, oldest first.

    ``interval``: "5m" or "15m" (other Yahoo intervals are rejected — the v2
    contract only covers 5m/15m). ``range_``: "1d", "5d", "1mo", "60d" at most
    (the free API keeps ~60 days of intraday bars). Raises RuntimeError when
    blocked or when no bars come back.
    """
    if interval not in ("5m", "15m"):
        raise ValueError(f"get_intraday: interval must be '5m' or '15m', got {interval!r}")
    result = _fetch_chart(symbol, range_, interval)
    bars = _bars_from_result(result)
    if not bars:
        raise RuntimeError(
            f"get_intraday({symbol}, {interval!r}, {range_!r}): no intraday bars "
            f"returned; source may be blocked or the market may have been closed "
            f"for the whole range"
        )
    return bars


def fetch_history(symbol, range_="1y", interval="1d"):
    """v1 compatibility: daily closes as [{"date", "close"}] dicts, oldest first.

    Kept so agent.py / backtest.py (v1) keep working unchanged.
    Raises RuntimeError on failure so the caller can adapt.
    """
    try:
        result = _fetch_chart(symbol, range_, interval)
        stamps = result.get("timestamp") or []
        closes = (result.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
        bars = [
            {"date": time.strftime("%Y-%m-%d", time.gmtime(ts)), "close": c}
            for ts, c in zip(stamps, closes)
            if c is not None
        ]
        if len(bars) < _MIN_DAILY_BARS:
            raise RuntimeError(f"only {len(bars)} bars returned for {symbol}")
        return bars
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(f"fetch_history({symbol}) failed: {exc}") from exc

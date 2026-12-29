"""Extra market-data sources — widening the universe beyond the 11 symbols
and the 60-session intraday cap (workstream 5, expanded data).

Paper trading only. No broker, no real money, no API keys, no logins.

What was actually probed live from this environment (2026-12-30, see
``RUN_LOG_DISC_W5.md`` for the full terminal output):

  * Stooq daily CSV (``https://stooq.com/q/d/l/?s=<sym>&i=d``) — DEAD
    here: HTTP 200 but the body is a 796-byte JavaScript-challenge page
    ("This site requires JavaScript to verify your browser"), for every
    symbol tried (reliance.ns, RELIANCE.NS, tcs.ns, aapl.us,
    tatamotors.ns, hdfclife.ns) and with a browser User-Agent too. No
    CSV ever comes back, so there is no Stooq fetch in this module.
  * NSE India public API (``www.nseindia.com/api/quote-equity``,
    ``/api/historical/cm/equity``) — DEAD here: the homepage returns
    HTTP 403 (Akamai "Access Denied") and the API endpoints time out
    / are denied from this environment even with a session + browser
    headers. No NSE fetch in this module.
  * Yahoo Finance chart API, intervals/ranges ``market.py`` does not
    cover — WORKS. Same free endpoint ``market.py`` uses
    (``query1.finance.yahoo.com/v8/finance/chart/<symbol>``), no key.
    Verified live: 1h over 730d (5,109 bars) and 2y (3,464 bars,
    2024-12-30..2026-12-29); 30m and 90m over 60d (781 / 301 bars);
    1wk over 5y (263 bars); 1mo over max (373 bars); 1m over 5d
    (1,876 bars) and 8d (3,001 bars); 2m over 7d (1,317 bars). Two
    Yahoo caps were confirmed, not assumed: 1m over 60d returns HTTP
    422 ("Only 8 days worth of 1m granularity data are allowed"),
    and 2m is capped at 60d. TATAMOTORS.NS returns 404 ("symbol may
    be delisted") — a dead symbol, not a dead source.

What this actually buys (honest scope)
---------------------------------------
  * Universe: any Yahoo symbol works — HDFCLIFE.NS and SBILIFE.NS
    (both outside the 11-symbol universe) returned real 30m / 1m
    bars live. The 11-symbol cap was a choice, not a source limit.
  * Window: 1h bars reach back ~2 years (730d), vs ~60 sessions for
    5m/15m. That widens the lookback for HOURLY (and coarser)
    strategies only. It does NOT give more 5m sessions: 5m/15m/30m
    are still capped at ~60 days by Yahoo, and 1m at 8 days. A
    5-minute strategy still sees ~60 sessions; an hourly strategy
    can now see ~2 years.
  * Granularity: 30m/90m/1h are coarser than the 5m bars the
    intraday strategies replay, so they are NOT drop-in replacements
    for ``market.get_intraday`` — a strategy that needs 5m bars must
    keep using it. Daily bars (1d) are already covered by
    ``market.get_daily``.

Public API:
    get_yahoo_interval(symbol, interval="1h", range_="730d")
        -> list of bars, oldest first, same bar shape as market.py:
        {"time", "open", "high", "low", "close", "volume"}, "time" an
        ISO-8601 timestamp in Asia/Kolkata.
    probe_yahoo_interval(symbol, range_, interval) -> dict
        One live probe (status, bar count, date range, error).
    probe_all(symbol="RELIANCE.NS") -> dict
        The Stooq / NSE / Yahoo probe table (short timeouts; a probe
        that is blocked or times out reports that, never fake bars).

Honesty rules (same as market.py): retries with backoff; a blocked
source or an empty result raises RuntimeError with what happened —
prices are NEVER invented or filled in.
"""

import csv
import io
import time
from datetime import datetime, timezone

import requests

try:
    from zoneinfo import ZoneInfo
    _IST = ZoneInfo("Asia/Kolkata")
except Exception:  # pragma: no cover - very old Python without zoneinfo
    _IST = timezone.utc

_HEADERS = {"User-Agent": "paper-trading-agent/0.1 (student project; contact: joffin2012@gmail.com)"}
_BROWSER_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
    "Accept": "text/csv, text/html;q=0.9, */*;q=0.8",
    "Referer": "https://stooq.com/",
}
_YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
_STOOQ_URL = "https://stooq.com/q/d/l/?s={symbol}&i=d"
_NSE_QUOTE_URL = "https://www.nseindia.com/api/quote-equity?symbol={symbol}"

_MAX_RETRIES = 3
_BACKOFF_BASE_S = 2.0

# Yahoo's own caps, confirmed live (see module docstring): 1m data may
# cover at most 8 days per request, 2m at most 60 days. Ranges are
# Yahoo range strings; the day counts below are the request's span.
_RANGE_DAYS = {"1d": 1, "5d": 5, "7d": 7, "8d": 8, "1mo": 30, "3mo": 90,
               "6mo": 180, "60d": 60, "1y": 365, "2y": 730, "730d": 730,
               "5y": 1825, "max": 3650}
_INTERVAL_MAX_RANGE_DAYS = {"1m": 8, "2m": 60}
_INTERVALS = ("1m", "2m", "5m", "15m", "30m", "60m", "90m", "1h", "1d",
              "1wk", "1mo")


def _bars_from_result(result):
    """Chart-API result dict -> OHLCV bars (same shape as market.py)."""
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


def _fetch_chart(symbol, range_, interval):
    """Raw Yahoo chart fetch with retry + exponential backoff.

    Returns the parsed ``result`` dict. Raises RuntimeError describing
    the failure (HTTP status / Yahoo error description / empty result)
    after all retries — never returns invented data.
    """
    last_exc = None
    for attempt in range(1, _MAX_RETRIES + 1):
        try:
            r = requests.get(
                _YAHOO_URL.format(symbol=symbol),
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
                raise RuntimeError(
                    f"Yahoo chart API error: {error.get('description') or error}")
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


def get_yahoo_interval(symbol, interval="1h", range_="730d"):
    """Yahoo OHLCV bars at an interval ``market.py`` does not cover.

    ``interval``: "1m" | "2m" | "5m" | "15m" | "30m" | "60m" | "90m" |
    "1h" | "1d" | "1wk" | "1mo". ``range_``: a Yahoo range string
    ("5d", "60d", "730d", "2y", "5y", "max", ...). The intervals
    that add anything over ``market.py`` are "30m" / "60m" / "90m" /
    "1h" (a ~2-year lookback at 1h, vs ~60 sessions at 5m) and
    "1wk" / "1mo" (multi-year daily-aggregated bars); "1m" / "2m"
    are included for completeness and are capped by Yahoo at 8d /
    60d per request — a wider range raises ValueError here rather
    than wasting a 422 round trip. Returns bars oldest first, in
    ``market.py``'s bar shape. Raises RuntimeError when blocked or
    when no bars come back.
    """
    if interval not in _INTERVALS:
        raise ValueError(
            f"get_yahoo_interval: interval must be one of {_INTERVALS}, "
            f"got {interval!r}")
    cap = _INTERVAL_MAX_RANGE_DAYS.get(interval)
    if cap is not None and _RANGE_DAYS.get(range_, 0) > cap:
        raise ValueError(
            f"get_yahoo_interval: Yahoo allows at most {cap} days of "
            f"{interval} data per request (range {range_!r} is wider) — "
            "confirmed live: 1m/60d returns HTTP 422")
    result = _fetch_chart(symbol, range_, interval)
    bars = _bars_from_result(result)
    if not bars:
        raise RuntimeError(
            f"get_yahoo_interval({symbol}, {interval!r}, {range_!r}): "
            "no bars returned; source may be blocked or the symbol invalid"
        )
    return bars


def probe_yahoo_interval(symbol, range_, interval):
    """One live Yahoo probe: no raise, just the facts.

    Returns {"source": "yahoo", "symbol", "range", "interval",
    "http_status", "bars", "first_date", "last_date", "error",
    "usable": bool}. ``usable`` is True only when real bars came back.
    """
    out = {"source": "yahoo", "symbol": symbol, "range": range_,
           "interval": interval, "http_status": None, "bars": 0,
           "first_date": None, "last_date": None, "error": None,
           "usable": False}
    try:
        r = requests.get(
            _YAHOO_URL.format(symbol=symbol),
            params={"range": range_, "interval": interval},
            headers=_HEADERS, timeout=20)
        out["http_status"] = r.status_code
        payload = r.json()
        chart = payload.get("chart", {})
        error = chart.get("error")
        if error:
            out["error"] = error.get("description") or str(error)
            return out
        results = chart.get("result") or []
        stamps = (results[0].get("timestamp") or []) if results else []
        closes = ((results[0].get("indicators", {}).get("quote") or [{}])[0]
                  .get("close") or []) if results else []
        n = sum(1 for c in closes if c is not None)
        out["bars"] = n
        if stamps:
            out["first_date"] = datetime.fromtimestamp(
                stamps[0], tz=timezone.utc).date().isoformat()
            out["last_date"] = datetime.fromtimestamp(
                stamps[-1], tz=timezone.utc).date().isoformat()
        out["usable"] = n > 0
        return out
    except Exception as exc:  # noqa: BLE001 - a failed probe is a result
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out


def _probe_stooq(symbol="reliance.ns"):
    """One live Stooq probe: no raise, just the facts.

    As of 2026-12-30 Stooq answers HTTP 200 with a JavaScript-challenge
    page instead of CSV from this environment, so ``usable`` is False.
    """
    out = {"source": "stooq", "symbol": symbol, "url":
           _STOOQ_URL.format(symbol=symbol), "http_status": None,
           "bars": 0, "first_date": None, "last_date": None,
           "error": None, "usable": False}
    try:
        r = requests.get(_STOOQ_URL.format(symbol=symbol),
                         headers=_BROWSER_HEADERS, timeout=15)
        out["http_status"] = r.status_code
        if "requires JavaScript" in r.text:
            out["error"] = ("HTTP 200 but the body is a JavaScript-challenge "
                            "page, not CSV — Stooq is bot-blocked from this "
                            "environment")
            return out
        rows = list(csv.DictReader(io.StringIO(r.text)))
        out["bars"] = len(rows)
        if rows:
            out["first_date"] = rows[0].get("Date")
            out["last_date"] = rows[-1].get("Date")
        out["usable"] = len(rows) > 0
        return out
    except Exception as exc:  # noqa: BLE001 - a failed probe is a result
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out


def _probe_nse(symbol="RELIANCE"):
    """One live NSE India probe: no raise, just the facts.

    As of 2026-12-30 the NSE homepage returns HTTP 403 (Akamai) and
    the API endpoints time out / are denied from this environment,
    so ``usable`` is False.
    """
    out = {"source": "nse_india", "symbol": symbol, "url":
           _NSE_QUOTE_URL.format(symbol=symbol), "http_status": None,
           "bars": 0, "first_date": None, "last_date": None,
           "error": None, "usable": False}
    try:
        s = requests.Session()
        s.headers.update(_BROWSER_HEADERS)
        r = s.get("https://www.nseindia.com", timeout=15)
        out["http_status"] = r.status_code
        if r.status_code == 403:
            out["error"] = ("NSE homepage returns HTTP 403 (Akamai Access "
                            "Denied) from this environment — the API "
                            "behind it is unreachable without a browser "
                            "session")
            return out
        r2 = s.get(_NSE_QUOTE_URL.format(symbol=symbol), timeout=15)
        out["http_status"] = r2.status_code
        if r2.status_code != 200:
            out["error"] = f"NSE quote API returned HTTP {r2.status_code}"
            return out
        out["usable"] = True
        return out
    except Exception as exc:  # noqa: BLE001 - a failed probe is a result
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out


def probe_all(symbol="RELIANCE.NS"):
    """Probe every candidate source once and return the table.

    ``symbol`` is the Yahoo symbol; Stooq is probed with its
    lower-case form (``reliance.ns``) and NSE with the bare symbol
    (``RELIANCE``). Returns {"probes": [...], "usable": [...]}.
    """
    base = symbol.split(".")[0]
    probes = [
        _probe_stooq(base.lower() + ".ns"),
        _probe_nse(base),
        probe_yahoo_interval(symbol, "730d", "1h"),
        probe_yahoo_interval(symbol, "60d", "30m"),
        probe_yahoo_interval(symbol, "5d", "1m"),
        probe_yahoo_interval(symbol, "60d", "1m"),
    ]
    return {"probes": probes,
            "usable": [p["source"] + ":" + p["interval"]
                       for p in probes if p.get("usable")]}


if __name__ == "__main__":
    import sys

    sym = sys.argv[1] if len(sys.argv) > 1 else "RELIANCE.NS"
    print(f"probing data sources for {sym} ...")
    result = probe_all(sym)
    for p in result["probes"]:
        print(f"  {p['source']:10s} {p.get('interval') or '':5s} "
              f"HTTP {p['http_status']} bars={p['bars']} "
              f"{p['first_date'] or '-'}..{p['last_date'] or '-'} "
              f"usable={p['usable']}"
              + (f"  error: {p['error']}" if p.get("error") else ""))
    print("usable:", result["usable"] or "NONE")

"""Market data tool: free Yahoo Finance chart API, no key, no login.

Fetches daily OHLC closes for a symbol (e.g. RELIANCE.NS, TCS.NS).
Returns a list of {"date", "close"} dicts, oldest first.
"""

import time

import requests

_HEADERS = {"User-Agent": "paper-trading-agent/0.1 (student project; contact: joffin2012@gmail.com)"}
_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"


def fetch_history(symbol, range_="1y", interval="1d"):
    """Fetch daily closes. Raises RuntimeError on failure so the caller can adapt."""
    try:
        r = requests.get(
            _URL.format(symbol=symbol),
            params={"range": range_, "interval": interval},
            headers=_HEADERS,
            timeout=20,
        )
        r.raise_for_status()
        result = r.json()["chart"]["result"][0]
        stamps = result["timestamp"]
        closes = result["indicators"]["quote"][0]["close"]
        bars = [
            {"date": time.strftime("%Y-%m-%d", time.gmtime(ts)), "close": c}
            for ts, c in zip(stamps, closes)
            if c is not None
        ]
        if len(bars) < 60:
            raise RuntimeError(f"only {len(bars)} bars returned for {symbol}")
        return bars
    except Exception as exc:
        raise RuntimeError(f"fetch_history({symbol}) failed: {exc}") from exc

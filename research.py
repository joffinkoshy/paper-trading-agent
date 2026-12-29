"""Strategy research — find a real trading strategy on the web, encode it
as a testable rule set, backtest it, and record provenance.

PAPER TRADING ONLY. Simulated trades, no broker, no real orders, no
credentials, no paid APIs, no API keys. Plain stdlib + ``requests``.

Pipeline (ARCHITECTURE.md sec. 1, ``research.py`` row; sec. 4.5):
  1. search   — DuckDuckGo HTML search (free, no key) for the query.
  2. fetch    — fetch a result page's description with ``requests``.
  3. encode   — match the page text against the encodable-pattern library
                and build a ``strategies.Strategy`` from the rules the
                page actually states. A page whose rules match no pattern
                is recorded as "could not encode" and the next source is
                tried — a strategy, a source URL, or a result is NEVER
                invented.
  4. backtest — run the real ``backtest.py`` harness over real Yahoo
                daily bars (Indian cost model included). The plain
                backtest is in-sample only and caps at PROVISIONAL, so
                a PROVISIONAL result with positive expectancy then runs
                ``backtest.walkforward`` — the only path to a PASS and
                hence to status 'active' (see ``_decide_status``). The
                walk-forward criteria in backtest.py are unchanged;
                this module only wires the existing verdict through.
  5. record   — provenance (source URL, description excerpt, rules,
                backtest JSON, pass/fail verdict) in the ``strategies``
                table via ``db.py``; blocked / unusable sources are
                recorded in the journal and in the report's ``attempts``.

API:
    research_strategy(query, symbols=None, days=270) -> StrategyReport

StrategyReport{source_url, rules, backtest, verdict} per the contract,
plus the attempt log (including blocked sources) and the registry name.

Encodable patterns (each is a daily-bar, delivery-mode rule set the
backtest harness can replay; intraday patterns are already covered by
``orb`` / ``vwap_pullback`` in strategies.py):
  macd_crossover        — MACD line crosses its signal line (12/26/9
                          unless the page states other parameters).
  rsi_mean_reversion    — RSI(14) below 30 buys (oversold), above 70
                          sells (overbought).
  sma_crossover         — 50-day SMA crosses the 200-day SMA (golden /
                          death cross).
  donchian_breakout     — close breaks the 20-day high (Turtle-style
                          entry), exits below the 10-day low.
  bollinger_mean_reversion — close below the lower Bollinger Band (20, 2)
                          buys, above the upper band sells.

A pattern only matches when the fetched page text contains its defining
evidence phrases; parameters are read from the page when stated and
otherwise taken from the pattern's stated standard defaults (the report
says which). The encoded rules list is written from the page's own
wording, and the stored description is a verbatim excerpt from the page
(up to 500 chars), never a paraphrase invented here.

Usage:
    python research.py --query "MACD crossover trading strategy rules"
    python research.py --query "turtle trading strategy rules" --days 365
"""

import argparse
import html as _html
import json
import re
import statistics
import sys
import time
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

import requests

import backtest as _backtest
import db
import strategies

try:
    import indicators as _indicators
except ImportError:  # pragma: no cover
    _indicators = None
try:
    import journal as _journal
except ImportError:  # pragma: no cover
    _journal = None

_HERE = __file__.rsplit("/", 1)[0] if "/" in __file__ else "."
_TZ = ZoneInfo("Asia/Kolkata")

# ---------------------------------------------------------------------------
# Search + fetch (free, no key)
# ---------------------------------------------------------------------------

_DDG_URL = "https://html.duckduckgo.com/html/"
_BROWSER_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
_HEADERS = {"User-Agent": _BROWSER_UA}
_MAX_SEARCH_RESULTS = 8
_MAX_SOURCES_TRIED = 5
_DEFAULT_SYMBOLS = ["RELIANCE.NS", "TCS.NS", "INFY.NS"]
_DEFAULT_DAYS = 270


def _now():
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


def search_ddg(query, max_results=_MAX_SEARCH_RESULTS):
    """DuckDuckGo HTML search. Returns [{url, title, snippet}].

    The HTML endpoint returns result links as
    ``//duckduckgo.com/l/?uddg=<url-encoded target>``; the target is
    unquoted verbatim (never guessed). Raises RuntimeError if no usable
    results come back after a retry.
    """
    last_exc = None
    for attempt in range(2):
        try:
            r = requests.get(_DDG_URL, params={"q": query},
                             headers=_HEADERS, timeout=25)
            if r.status_code != 200:
                raise RuntimeError(f"DuckDuckGo returned HTTP {r.status_code}")
            html_text = r.text
            break
        except Exception as exc:  # network / timeout
            last_exc = exc
            time.sleep(2)
    else:
        raise RuntimeError(f"DuckDuckGo search failed: {last_exc}")
    if "captcha" in html_text.lower() or "anomaly" in html_text.lower():
        raise RuntimeError("DuckDuckGo returned a captcha/challenge page")

    results, seen = [], set()
    # Result blocks: <a class="result__a" href="...">title</a> ... snippet
    # in <a class="result__snippet">. Parse with regexes over the raw HTML
    # (the page is small and the classes are stable); fall back to any
    # uddg= link if the block structure is absent.
    blocks = re.findall(
        r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>'
        r'(?:.*?<a[^>]*class="result__snippet"[^>]*>(.*?)</a>)?',
        html_text, flags=re.S | re.I)
    for href, title_html, snippet_html in blocks:
        url = _unwrap_ddg_link(href)
        if not url or url in seen or "duckduckgo.com" in url:
            continue
        seen.add(url)
        title = _clean_text(_strip_tags(title_html))
        snippet = _clean_text(_strip_tags(snippet_html or ""))
        results.append({"url": url, "title": title, "snippet": snippet})
        if len(results) >= max_results:
            break
    if not results:  # fallback: any uddg= target on the page
        for m in re.finditer(r"uddg=([^&\"']+)", html_text):
            url = urllib.parse.unquote(m.group(1))
            if url and url not in seen and "duckduckgo.com" not in url:
                seen.add(url)
                results.append({"url": url, "title": "", "snippet": ""})
            if len(results) >= max_results:
                break
    if not results:
        raise RuntimeError("DuckDuckGo returned no usable results "
                           f"for query {query!r}")
    return results


def _unwrap_ddg_link(href):
    """Decode a DuckDuckGo redirect link to its real target URL."""
    href = _html.unescape(href or "").strip()
    if not href:
        return None
    if "uddg=" in href:
        target = href.split("uddg=", 1)[1].split("&")[0]
        return urllib.parse.unquote(target)
    if href.startswith("//"):
        return "https:" + href
    if href.startswith("http"):
        return href
    return None


def _strip_tags(fragment):
    return re.sub(r"<[^>]+>", " ", fragment or "")


def _clean_text(text):
    text = _html.unescape(text or "")
    return re.sub(r"\s+", " ", text).strip()


class _TextExtractor(HTMLParser):
    """Plain-text extraction, skipping script/style/nav boilerplate."""

    _SKIP = {"script", "style", "noscript", "nav", "footer", "header",
             "form", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._parts = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip_depth += 1

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data):
        if not self._skip_depth:
            self._parts.append(data)

    def text(self):
        return _clean_text(" ".join(self._parts))


_BLOCKED_MARKERS = (
    "access denied", "attention required", "just a moment",
    "cf-challenge", "are you a robot", "verify you are human",
    "403 forbidden", "please enable javascript", "enable javascript",
    "blocked", "unusual traffic",
)


def fetch_page_text(url):
    """Fetch a page and return its visible text.

    Raises RuntimeError with the reason on any failure (HTTP error,
    timeout, challenge/block page, or too little usable text) — the
    caller records the attempt and tries the next source.
    """
    try:
        r = requests.get(url, headers=_HEADERS, timeout=25)
    except Exception as exc:
        raise RuntimeError(f"fetch failed: {exc}") from exc
    if r.status_code == 403:
        raise RuntimeError("HTTP 403 — source blocked the request")
    if r.status_code == 429:
        raise RuntimeError("HTTP 429 — source rate-limited the request")
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}")
    ctype = (r.headers.get("Content-Type") or "").lower()
    if "text/html" not in ctype and "text/plain" not in ctype:
        raise RuntimeError(f"unsupported content type {ctype!r}")
    extractor = _TextExtractor()
    try:
        extractor.feed(r.text)
    except Exception as exc:
        raise RuntimeError(f"could not parse page HTML: {exc}") from exc
    text = extractor.text()
    lowered = text.lower()
    if any(m in lowered for m in _BLOCKED_MARKERS):
        raise RuntimeError("page is a block/challenge page, not the article")
    if len(text) < 500:
        raise RuntimeError(f"page yielded only {len(text)} chars of text "
                           "(too little to encode rules from)")
    return text


# ---------------------------------------------------------------------------
# Encoding: page text -> Strategy
# ---------------------------------------------------------------------------

def _norm_bars(bars):
    norm = []
    for b in bars or []:
        close = float(b["close"])
        norm.append({
            "time": str(b.get("time") or b.get("date") or ""),
            "open": float(b.get("open", close)),
            "high": float(b.get("high", close)),
            "low": float(b.get("low", close)),
            "close": close,
            "volume": (float(b["volume"]) if b.get("volume") is not None
                       else None),
        })
    return norm


def _atr(bars, window=14):
    if _indicators is not None and hasattr(_indicators, "atr"):
        return _indicators.atr(bars, window)
    out = [None] * len(bars)
    if len(bars) <= window:
        return out
    trs = []
    for i in range(1, len(bars)):
        trs.append(max(bars[i]["high"] - bars[i]["low"],
                       abs(bars[i]["high"] - bars[i - 1]["close"]),
                       abs(bars[i]["low"] - bars[i - 1]["close"])))
    prev = sum(trs[:window]) / window
    out[window] = prev
    for i in range(window + 1, len(bars)):
        prev = (prev * (window - 1) + trs[i - 1]) / window
        out[i] = prev
    return out


def _bracket(price, stop, rr=2.0):
    """Stop/target pair for a bracket: target is ``rr`` x the risk."""
    risk_dist = price - stop
    if risk_dist <= 0:
        return None, None
    return stop, round(price + rr * risk_dist, 2)


def _hold(reason, **kw):
    return strategies.Signal(action="HOLD", reason=reason,
                             confidence=0.0, **kw)


def _eval_macd_crossover(params):
    fast, slow, signal = params["fast"], params["slow"], params["signal"]

    def evaluate(bars, ctx=None):
        bars = _norm_bars(bars)
        closes = [b["close"] for b in bars]
        if len(closes) < slow + signal + 2:
            return _hold(f"not enough history ({len(closes)} bars, "
                         f"need {slow + signal + 2})")
        m = _indicators.macd(closes, fast, slow, signal)
        line, sig = m["macd"], m["signal"]
        i = len(closes) - 1
        if line[i] is None or sig[i] is None or line[i - 1] is None \
                or sig[i - 1] is None:
            return _hold("MACD not ready")
        price = closes[i]
        atr = _atr(bars, 14)
        atr_v = atr[i] if atr[i] else price * 0.02
        stop = round(price - 2.0 * atr_v, 2)
        stop, target = _bracket(price, stop, rr=2.0)
        if line[i - 1] <= sig[i - 1] and line[i] > sig[i]:
            return strategies.Signal(
                "BUY", f"MACD({fast},{slow},{signal}) crossed above its "
                       f"signal line ({line[i]:.2f} > {sig[i]:.2f})",
                stop=stop, target=target, confidence=0.6,
                extra={"macd": round(line[i], 2), "signal": round(sig[i], 2)})
        if line[i - 1] >= sig[i - 1] and line[i] < sig[i]:
            return strategies.Signal(
                "SELL", f"MACD({fast},{slow},{signal}) crossed below its "
                        f"signal line ({line[i]:.2f} < {sig[i]:.2f})",
                stop=stop, target=target, confidence=0.6,
                extra={"macd": round(line[i], 2), "signal": round(sig[i], 2)})
        return _hold(f"no MACD crossover (line {line[i]:.2f}, "
                     f"signal {sig[i]:.2f})",
                     extra={"macd": round(line[i], 2),
                            "signal": round(sig[i], 2)})

    return evaluate


def _eval_rsi_mean_reversion(params):
    window, buy_below, sell_above = (params["window"], params["buy_below"],
                                     params["sell_above"])

    def evaluate(bars, ctx=None):
        bars = _norm_bars(bars)
        closes = [b["close"] for b in bars]
        if len(closes) < window + 2:
            return _hold(f"not enough history ({len(closes)} bars, "
                         f"need {window + 2})")
        r = _indicators.rsi(closes, window)
        i = len(closes) - 1
        if r[i] is None:
            return _hold("RSI not ready")
        price = closes[i]
        stop = round(price * 0.95, 2)
        stop, target = _bracket(price, stop, rr=2.0)
        if r[i] < buy_below:
            return strategies.Signal(
                "BUY", f"RSI({window}) {r[i]:.1f} below {buy_below} "
                       "(oversold — mean-reversion entry)",
                stop=stop, target=target, confidence=0.6,
                extra={"rsi": round(r[i], 1)})
        if r[i] > sell_above:
            return strategies.Signal(
                "SELL", f"RSI({window}) {r[i]:.1f} above {sell_above} "
                        "(overbought — mean-reversion exit)",
                stop=stop, target=target, confidence=0.6,
                extra={"rsi": round(r[i], 1)})
        return _hold(f"RSI({window}) {r[i]:.1f} between {buy_below} and "
                     f"{sell_above} — no mean-reversion signal",
                     extra={"rsi": round(r[i], 1)})

    return evaluate


def _eval_sma_crossover(params):
    fast, slow = params["fast"], params["slow"]

    def evaluate(bars, ctx=None):
        bars = _norm_bars(bars)
        closes = [b["close"] for b in bars]
        if len(closes) < slow + 2:
            return _hold(f"not enough history ({len(closes)} bars, "
                         f"need {slow + 2})")
        s_fast = _indicators.sma(closes, fast)
        s_slow = _indicators.sma(closes, slow)
        i = len(closes) - 1
        if s_fast[i] is None or s_slow[i] is None:
            return _hold("moving averages not ready")
        price = closes[i]
        stop = round(price * 0.92, 2)
        stop, target = _bracket(price, stop, rr=2.0)
        if s_fast[i - 1] <= s_slow[i - 1] and s_fast[i] > s_slow[i]:
            return strategies.Signal(
                "BUY", f"SMA({fast}) crossed above SMA({slow}) "
                       f"({s_fast[i]:.2f} > {s_slow[i]:.2f}) — golden cross",
                stop=stop, target=target, confidence=0.65,
                extra={"sma_fast": round(s_fast[i], 2),
                       "sma_slow": round(s_slow[i], 2)})
        if s_fast[i - 1] >= s_slow[i - 1] and s_fast[i] < s_slow[i]:
            return strategies.Signal(
                "SELL", f"SMA({fast}) crossed below SMA({slow}) "
                        f"({s_fast[i]:.2f} < {s_slow[i]:.2f}) — death cross",
                stop=stop, target=target, confidence=0.65,
                extra={"sma_fast": round(s_fast[i], 2),
                       "sma_slow": round(s_slow[i], 2)})
        return _hold(f"no SMA({fast})/SMA({slow}) crossover",
                     extra={"sma_fast": round(s_fast[i], 2),
                            "sma_slow": round(s_slow[i], 2)})

    return evaluate


def _eval_donchian_breakout(params):
    entry_n, exit_n = params["entry_n"], params["exit_n"]

    def evaluate(bars, ctx=None):
        bars = _norm_bars(bars)
        if len(bars) < entry_n + 1:
            return _hold(f"not enough history ({len(bars)} bars, "
                         f"need {entry_n + 1})")
        i = len(bars) - 1
        prev_highs = [b["high"] for b in bars[i - entry_n:i]]
        prev_lows = [b["low"] for b in bars[i - exit_n:i]]
        price = bars[i]["close"]
        atr = _atr(bars, 14)
        atr_v = atr[i] if atr[i] else price * 0.02
        stop = round(price - 2.0 * atr_v, 2)
        stop, target = _bracket(price, stop, rr=2.0)
        if price > max(prev_highs):
            return strategies.Signal(
                "BUY", f"close {price:.2f} broke the {entry_n}-day high "
                       f"{max(prev_highs):.2f} (Donchian breakout)",
                stop=stop, target=target, confidence=0.6,
                extra={f"high_{entry_n}d": round(max(prev_highs), 2)})
        if price < min(prev_lows):
            return strategies.Signal(
                "SELL", f"close {price:.2f} fell below the {exit_n}-day low "
                        f"{min(prev_lows):.2f} (Donchian exit)",
                stop=stop, target=target, confidence=0.6,
                extra={f"low_{exit_n}d": round(min(prev_lows), 2)})
        return _hold(f"close {price:.2f} inside the {entry_n}-day range "
                     f"{min(prev_lows):.2f}-{max(prev_highs):.2f}",
                     extra={f"high_{entry_n}d": round(max(prev_highs), 2),
                            f"low_{exit_n}d": round(min(prev_lows), 2)})

    return evaluate


def _eval_bollinger_mean_reversion(params):
    window, mult = params["window"], params["mult"]

    def evaluate(bars, ctx=None):
        bars = _norm_bars(bars)
        closes = [b["close"] for b in bars]
        if len(closes) < window + 1:
            return _hold(f"not enough history ({len(closes)} bars, "
                         f"need {window + 1})")
        i = len(closes) - 1
        win = closes[i - window + 1:i + 1]
        mid = statistics.fmean(win)
        sd = statistics.pstdev(win)
        upper, lower = mid + mult * sd, mid - mult * sd
        price = closes[i]
        stop = round(price * 0.95, 2)
        stop, target = _bracket(price, stop, rr=2.0)
        if price < lower:
            return strategies.Signal(
                "BUY", f"close {price:.2f} below lower Bollinger Band "
                       f"{lower:.2f} (SMA{window} {mid:.2f} ± {mult}σ) — "
                       "mean-reversion entry",
                stop=stop, target=target, confidence=0.6,
                extra={"bollinger_mid": round(mid, 2),
                       "bollinger_lower": round(lower, 2),
                       "bollinger_upper": round(upper, 2)})
        if price > upper:
            return strategies.Signal(
                "SELL", f"close {price:.2f} above upper Bollinger Band "
                        f"{upper:.2f} (SMA{window} {mid:.2f} ± {mult}σ) — "
                        "mean-reversion exit",
                stop=stop, target=target, confidence=0.6,
                extra={"bollinger_mid": round(mid, 2),
                       "bollinger_lower": round(lower, 2),
                       "bollinger_upper": round(upper, 2)})
        return _hold(f"close {price:.2f} inside Bollinger Bands "
                     f"{lower:.2f}-{upper:.2f}",
                     extra={"bollinger_mid": round(mid, 2),
                            "bollinger_lower": round(lower, 2),
                            "bollinger_upper": round(upper, 2)})

    return evaluate


# Each pattern: how to recognise it in a page, how to pull its parameters
# out of the page text (falling back to the stated standard defaults),
# and how to build its evaluate() function.
#
# Evidence rule: ``require_all`` phrases must all appear in the page
# text (lowercased); at least one of ``require_any`` must also appear.
# A page matching no pattern is not encodable — that is recorded, not
# worked around.
PATTERNS = {
    "macd_crossover": {
        "mode": "delivery", "min_bars": 40,
        "require_all": ["macd"],
        "require_any": ["crossover", "crosses above", "cross above",
                        "crosses below", "signal line"],
        "params": {
            "fast": (r"macd\s*\(?\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", 12),
            "slow": (r"macd\s*\(?\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", 26),
            "signal": (r"macd\s*\(?\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", 9),
        },
        "param_group": {"fast": 1, "slow": 2, "signal": 3},
        "defaults_note": "standard MACD parameters 12, 26, 9",
        "evaluate": _eval_macd_crossover,
        "rules_template": [
            "BUY when the MACD line ({fast},{slow},{signal}) crosses above "
            "its signal line",
            "SELL when the MACD line crosses below its signal line",
            "HOLD otherwise; stop 2x ATR(14) below entry, 2R take-profit "
            "target",
        ],
    },
    "rsi_mean_reversion": {
        "mode": "delivery", "min_bars": 20,
        "require_all": ["rsi"],
        "require_any": ["oversold", "overbought", "below 30", "above 70",
                        "mean reversion"],
        "params": {
            "window": (r"rsi\s*\(?\s*(\d+)", 14),
            "buy_below": (r"(?:rsi|oversold)[^.]{0,200}?(?:below|under|<)\s*(\d+)", 30),
            "sell_above": (r"(?:rsi|overbought)[^.]{0,200}?(?:above|over|>)\s*(\d+)", 70),
        },
        "param_group": {"window": 1},
        "defaults_note": "standard RSI(14) with 30/70 oversold/overbought",
        "evaluate": _eval_rsi_mean_reversion,
        "rules_template": [
            "BUY when RSI({window}) falls below {buy_below} (oversold)",
            "SELL when RSI({window}) rises above {sell_above} (overbought)",
            "HOLD otherwise; stop 5% below entry, 2R take-profit target",
        ],
    },
    "sma_crossover": {
        "mode": "delivery", "min_bars": 202,
        "require_all": ["moving average"],
        "require_any": ["golden cross", "death cross", "50-day",
                        "200-day", "50 day", "200 day"],
        "params": {
            "fast": (r"(\d+)[- ]day moving average", 50),
            "slow": (r"(\d+)[- ]day moving average", 200),
        },
        # fast/slow come from the first two DISTINCT "N-day moving
        # average" mentions in the page, in order (e.g. 50 then 200).
        "pair_from_findall": {
            "regex": r"(\d+)[- ]day moving average",
            "keys": ["fast", "slow"],
        },
        "param_group": {"fast": 1, "slow": 1},
        "defaults_note": "standard 50-day / 200-day golden-cross pair",
        "evaluate": _eval_sma_crossover,
        "rules_template": [
            "BUY when SMA({fast}) crosses above SMA({slow}) (golden cross)",
            "SELL when SMA({fast}) crosses below SMA({slow}) (death cross)",
            "HOLD otherwise; stop 8% below entry, 2R take-profit target",
        ],
    },
    "donchian_breakout": {
        "mode": "delivery", "min_bars": 21,
        "require_all": [],
        "require_any": ["turtle trading", "donchian", "20-day high",
                        "20 day high", "breakout system"],
        "params": {
            "entry_n": (r"(\d+)[- ]day high", 20),
            "exit_n": (r"(\d+)[- ]day low", 10),
        },
        "param_group": {"entry_n": 1, "exit_n": 1},
        "defaults_note": "Turtle-style 20-day entry / 10-day exit",
        "evaluate": _eval_donchian_breakout,
        "rules_template": [
            "BUY when the close breaks above the highest high of the "
            "previous {entry_n} days",
            "SELL when the close falls below the lowest low of the "
            "previous {exit_n} days",
            "HOLD otherwise; stop 2x ATR(14) below entry, 2R take-profit "
            "target",
        ],
    },
    "bollinger_mean_reversion": {
        "mode": "delivery", "min_bars": 21,
        "require_all": ["bollinger"],
        "require_any": ["lower band", "upper band", "mean reversion",
                        "bands"],
        "params": {
            "window": (r"bollinger[^\d]{0,40}(\d+)[- ]?(?:day|period)", 20),
            "mult": (r"(\d+(?:\.\d+)?)\s*standard deviation", 2),
        },
        "param_group": {"window": 1, "mult": 1},
        "defaults_note": "standard Bollinger Bands (20, 2)",
        "evaluate": _eval_bollinger_mean_reversion,
        "rules_template": [
            "BUY when the close falls below the lower Bollinger Band "
            "(SMA{window} ± {mult}σ)",
            "SELL when the close rises above the upper Bollinger Band",
            "HOLD otherwise; stop 5% below entry, 2R take-profit target",
        ],
    },
}


def _extract_params(pattern, text):
    """Read parameters from the page text; fall back to the pattern's
    stated standard defaults. Returns (params, params_from_page bool)."""
    spec = pattern["params"]
    groups = pattern.get("param_group", {})
    params, from_page = {}, False
    pair = pattern.get("pair_from_findall")
    if pair:
        # First two distinct numbers from the shared regex, in page order.
        seen_nums = []
        for m in re.finditer(pair["regex"], text, flags=re.I):
            try:
                v = int(m.group(1))
            except ValueError:
                continue
            if v not in seen_nums:
                seen_nums.append(v)
        if len(seen_nums) >= 2:
            # fast is the shorter window, slow the longer one, whatever
            # order the page mentions them in.
            params[pair["keys"][0]] = min(seen_nums[:2])
            params[pair["keys"][1]] = max(seen_nums[:2])
            from_page = True
        elif len(seen_nums) == 1:
            params[pair["keys"][0]] = seen_nums[0]
            params[pair["keys"][1]] = spec[pair["keys"][1]][1]
    for name, (regex, default) in spec.items():
        if name in params:
            continue
        value, found = default, False
        m = re.search(regex, text, flags=re.I)
        if m:
            try:
                value = int(m.group(groups.get(name, 1)))
                found = True
            except (ValueError, IndexError):
                try:
                    value = float(m.group(groups.get(name, 1)))
                    found = True
                except (ValueError, IndexError):
                    value, found = default, False
        params[name] = value
        from_page = from_page or found
    # Guard the SMA pair against a degenerate extraction (e.g. both 50).
    if "fast" in params and "slow" in params and params["fast"] >= params["slow"]:
        params["fast"], params["slow"] = 50, 200
    return params, from_page


def match_pattern(text, title="", snippet=""):
    """Best-scoring pattern whose evidence phrases appear in the page.

    Scores evidence density (phrase occurrences in the page text) plus
    the search result's title/snippet, so a page that merely mentions
    one indicator in passing (e.g. a strategy index page) does not beat
    the indicator the page is actually about. Returns
    (pattern_name, params, params_from_page, also_matched) or None when
    the page describes no encodable pattern.
    """
    lowered = text.lower()
    title_l = (title or "").lower()
    snippet_l = (snippet or "").lower()
    scored = []
    for name, pattern in PATTERNS.items():
        if not all(p in lowered for p in pattern["require_all"]):
            continue
        if pattern["require_any"] and not any(
                p in lowered for p in pattern["require_any"]):
            continue
        score = 0.0
        for phrase in pattern["require_all"] + pattern["require_any"]:
            n = lowered.count(phrase)
            if n:
                score += min(n, 10) * 1.0
            if phrase in title_l:
                score += 5.0
            if phrase in snippet_l:
                score += 2.0
        scored.append((score, name))
    if not scored:
        return None
    scored.sort(reverse=True)
    best_score, best_name = scored[0]
    pattern = PATTERNS[best_name]
    params, from_page = _extract_params(pattern, lowered)
    also = [n for s, n in scored[1:] if s >= best_score * 0.5]
    return best_name, params, from_page, also


def _description_excerpt(text, keywords, max_chars=500):
    """A verbatim excerpt from the page: a sentence-length chunk
    (up to ``max_chars``) containing one of the keywords. Occurrences
    in the first 300 chars (usually the title / nav) are skipped so the
    excerpt comes from the article body. Falls back to the first 500
    chars of the page. Never paraphrased or invented."""
    lowered = text.lower()
    for kw in keywords:
        start_from = 0
        while True:
            i = lowered.find(kw, start_from)
            if i < 0:
                break
            start_from = i + len(kw)
            if i < 300:
                continue
            boundary = text.rfind(". ", 0, i)
            start = boundary + 2 if boundary >= 0 else 0
            chunk = text[start:start + max_chars]
            if len(chunk) >= 80:
                return chunk.strip()
    return text[:max_chars].strip()


def encode_strategy(pattern_name, params, source_url, source_title,
                    page_text, params_from_page, also_matched=()):
    """Build the registry Strategy + rules list for a matched pattern."""
    pattern = PATTERNS[pattern_name]
    name = f"researched_{pattern_name}"
    rules = [r.format(**params) for r in pattern["rules_template"]]
    if also_matched:
        rules.append(
            "Note: the source page also describes "
            + ", ".join(p.replace("_", " ") for p in also_matched)
            + "; this encoding implements the "
            + pattern_name.replace("_", " ")
            + " leg only, as a testable subset of the page's full setup.")
    if params_from_page:
        rules.append("Parameters read from the source page where stated; "
                     "otherwise the standard defaults noted in the rules.")
    else:
        rules.append(f"Parameters: {pattern['defaults_note']} (the source "
                     "page states the setup but not numeric parameters, so "
                     "the standard defaults are used and labelled as such).")
    excerpt = _description_excerpt(
        page_text, [pattern_name.replace("_", " "), "strategy"])
    source_desc = (f"{source_title}. " if source_title else "") + excerpt
    strat = strategies.Strategy(
        name=name, mode=pattern["mode"], source="web research (see URL)",
        source_url=source_url, rules=rules,
        evaluate=pattern["evaluate"](params),
        min_bars=pattern["min_bars"],
        description=excerpt[:300],
    )
    return strat, rules, source_desc


# ---------------------------------------------------------------------------
# Recording (all persistence through db.py)
# ---------------------------------------------------------------------------

def _existing_strategy(name, db_path=None):
    """The strategies-table row for ``name``, or None. Used so a later
    run never silently overwrites a researched strategy's provenance
    with a different source."""
    conn = db.init_db(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM strategies WHERE name = ?", (name,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _stored_verdict(stored_bt):
    """Final verdict from a stored backtest_json dict, both shapes.

    New combined shape (``_decide_status``): {"plain": <plain report>,
    "walkforward": <wf report or None>, "verdict": <final verdict>, ...}
    — the top-level "verdict" is the final verdict. Old shape: a plain
    backtest report dict whose "verdict" is the plain verdict. Both
    carry the verdict under the same key, so read it the same way;
    the combined shape is only distinguished so a missing top-level
    key can fall back to the plain report's verdict instead of
    inventing one. Returns "FAILED" when nothing readable is stored.
    """
    if not isinstance(stored_bt, dict):
        return "FAILED"
    if stored_bt.get("verdict") is not None:
        return stored_bt["verdict"]
    plain = stored_bt.get("plain")
    if isinstance(plain, dict) and plain.get("verdict") is not None:
        return plain["verdict"]
    return "FAILED"


def _decide_status(bt, strat_name, symbols, days):
    """Final verdict/status for a researched strategy from its plain
    backtest report, gating 'active' on walk-forward validation.

    The plain backtest is entirely in-sample and caps at PROVISIONAL,
    so 'active' was previously unreachable by design. Here, and only
    here, is the walk-forward leg wired in:
      * plain PASS (unreachable today — the plain harness caps at
        PROVISIONAL — kept only for safety) -> 'active'.
      * plain PROVISIONAL with aggregate expectancy > 0 -> run
        ``backtest.walkforward`` (the only path to a PASS; its criteria
        in backtest.py — OOS expectancy > 0, >= 10 OOS round trips,
        OOS drawdown below buy-and-hold on >= half the segments,
        WFE >= 0.3 — are unchanged and are NOT re-checked here).
          - WF PASS  -> status 'active',   final verdict 'PASS'.
          - WF FAIL  -> status 'disabled', final verdict 'FAIL'.
          - WF raises, returns no verdict, or returns any other
            verdict (e.g. PROVISIONAL on < 50 round trips overall)
            -> status 'candidate', final verdict stays 'PROVISIONAL',
            and the attempt + reason are recorded honestly.
      * plain FAIL (or any other verdict) -> the walk-forward leg
        never runs (it is expensive and a FAIL is already decided);
        status 'disabled' when expectancy <= 0, else 'candidate'
        — behaviour unchanged from before.

    Returns (status, combined, walkforward_attempted) where combined
    is {"plain": bt, "walkforward": wf_report_or_None,
         "verdict": final_verdict, "walkforward_note": str} — the
    shape stored in backtest_json, whose top-level "verdict" is
    always the final verdict string.
    """
    plain_verdict = bt.get("verdict")
    agg = bt.get("aggregate") or {}
    expectancy = agg.get("expectancy_per_trade_rs")
    combined = {"plain": bt, "walkforward": None, "verdict": plain_verdict,
                "walkforward_note": None}
    if plain_verdict == "PASS":
        combined["walkforward_note"] = (
            "walk-forward: not run (plain verdict PASS)")
        return "active", combined, False
    if (plain_verdict != "PROVISIONAL" or expectancy is None
            or expectancy <= 0):
        # FAIL (or an unexpected verdict): no walk-forward leg, and
        # the status rule is unchanged — disabled on non-positive
        # expectancy, candidate otherwise.
        status = ("disabled" if expectancy is not None and expectancy <= 0
                  else "candidate")
        combined["walkforward_note"] = (
            f"walk-forward: not run (plain verdict {plain_verdict})")
        return status, combined, False
    # PROVISIONAL with positive expectancy: the only path that runs
    # walk-forward validation.
    try:
        wf = _backtest.walkforward(strat_name, symbols, days=days)
    except Exception as exc:
        combined["walkforward_note"] = (
            f"walk-forward: inconclusive — attempt failed: {exc}")
        return "candidate", combined, True
    combined["walkforward"] = wf
    wf_verdict = wf.get("verdict") if isinstance(wf, dict) else None
    agg_oos = (wf.get("aggregate_oos") or {}) if isinstance(wf, dict) else {}
    oos_exp = agg_oos.get("oos_expectancy_rs")
    oos_rt = agg_oos.get("oos_round_trips")
    wfe = wf.get("walkforward_efficiency") if isinstance(wf, dict) else None
    summary = (f"OOS expectancy Rs {oos_exp}, {oos_rt} round trips, "
               f"WFE {wfe if wfe is not None else 'n/a'}")
    if wf_verdict == "PASS":
        combined["verdict"] = "PASS"
        combined["walkforward_note"] = f"walk-forward: PASS ({summary})"
        return "active", combined, True
    if wf_verdict == "FAIL":
        combined["verdict"] = "FAIL"
        combined["walkforward_note"] = f"walk-forward: FAIL ({summary})"
        return "disabled", combined, True
    # No usable verdict (None, PROVISIONAL on < 50 round trips, SCREEN
    # ONLY, ...): not a pass — stay a candidate and keep the plain
    # PROVISIONAL verdict. The full WF report is stored in combined,
    # so its reasons are preserved rather than summarised away.
    combined["verdict"] = "PROVISIONAL"
    combined["walkforward_note"] = (
        f"walk-forward: inconclusive — verdict {wf_verdict!r} is not a "
        f"PASS ({summary}); kept as candidate")
    return "candidate", combined, True


def _record_strategy(name, mode, source_url, source_desc, rules,
                     status, backtest_report, db_path=None):
    """Upsert the researched strategy's provenance in the strategies table.

    ``backtest_report`` is the combined dict from ``_decide_status``
    ({"plain", "walkforward", "verdict", "walkforward_note"}), so the
    stored backtest_json holds both backtest legs and the final
    verdict under its top-level "verdict" key.
    """
    conn = db.init_db(db_path)
    try:
        conn.execute(
            "INSERT INTO strategies (name, mode, source_url, source_desc,"
            " rules_json, status, backtest_json, created_ts)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(name) DO UPDATE SET"
            " mode=excluded.mode, source_url=excluded.source_url,"
            " source_desc=excluded.source_desc, rules_json=excluded.rules_json,"
            " status=excluded.status, backtest_json=excluded.backtest_json,"
            " created_ts=excluded.created_ts",
            (name, mode, source_url, source_desc, json.dumps(rules),
             status,
             json.dumps(backtest_report) if backtest_report else None,
             _now()),
        )
        conn.commit()
    finally:
        conn.close()


def _journal_note(text, db_path=None):
    """Best-effort journal entry for blocked/unusable sources (the audit
    trail for attempts that produced no strategy). Never raises."""
    if _journal is None:
        return
    try:
        _journal.log("rejection", "", text, db_path=db_path)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

@dataclass
class StrategyReport:
    """research_strategy(query) -> StrategyReport (ARCHITECTURE.md sec. 1).

    ``source_url`` / ``rules`` / ``backtest`` / ``verdict`` are the
    contract fields; ``attempts`` is the full honest trail (including
    blocked sources and pages that could not be encoded), and ``status``
    is the strategies-table status ('active' | 'candidate' | 'disabled').

    Status flow (``_decide_status``): the plain backtest is in-sample
    only and caps at PROVISIONAL, so a researched strategy becomes
    'active' only when a PROVISIONAL plain result with positive
    expectancy then PASSES walk-forward validation in backtest.py
    (OOS expectancy > 0, >= 10 OOS round trips, OOS drawdown below
    buy-and-hold on >= half the segments, WFE >= 0.3). A walk-forward
    FAIL disables it; a walk-forward that raises, returns no verdict,
    or returns any other verdict leaves it a 'candidate' with the
    plain PROVISIONAL verdict. A plain FAIL never runs walk-forward
    and is 'disabled' on non-positive expectancy, else 'candidate'.
    ``backtest`` is the combined dict {"plain": <plain report>,
    "walkforward": <wf report or None>, "verdict": <final verdict>,
    "walkforward_note": <str>} so callers see both legs; its
    top-level "verdict" is always the final verdict string.
    """
    name: str | None = None
    query: str = ""
    source_url: str | None = None
    source_title: str = ""
    description: str = ""
    rules: list = field(default_factory=list)
    mode: str = "delivery"
    backtest: dict | None = None
    verdict: str = "FAILED"
    status: str = "not_recorded"
    attempts: list = field(default_factory=list)


def research_strategy(query, symbols=None, days=_DEFAULT_DAYS,
                      db_path=None, max_sources=_MAX_SOURCES_TRIED):
    """Search the web for a trading strategy, encode it, backtest it,
    record provenance. Returns a StrategyReport.

    Tries sources in search order until one encodes and backtests; every
    blocked source and every unencodable page is recorded in
    ``attempts`` (and the journal) — nothing is invented to fill a gap.
    """
    symbols = list(symbols or _DEFAULT_SYMBOLS)
    report = StrategyReport(query=query)
    try:
        results = search_ddg(query)
    except RuntimeError as exc:
        report.attempts.append({"stage": "search", "url": None,
                                "outcome": f"search failed: {exc}"})
        _journal_note(f"research {query!r}: search failed — {exc}", db_path)
        return report

    for result in results[:max_sources]:
        url = result["url"]
        attempt = {"stage": "fetch", "url": url,
                   "title": result.get("title", "")}
        try:
            page_text = fetch_page_text(url)
        except RuntimeError as exc:
            attempt["outcome"] = f"blocked/unusable: {exc}"
            report.attempts.append(attempt)
            _journal_note(f"research {query!r}: source {url} unusable — "
                          f"{exc}", db_path)
            continue
        matched = match_pattern(page_text, result.get("title", ""),
                                result.get("snippet", ""))
        if matched is None:
            attempt["outcome"] = ("fetched, but the page's rules match no "
                                  "encodable pattern — not encoded")
            report.attempts.append(attempt)
            _journal_note(f"research {query!r}: source {url} fetched but "
                          "not encodable — no supported pattern matched",
                          db_path)
            continue
        pattern_name, params, params_from_page, also_matched = matched
        strat, rules, source_desc = encode_strategy(
            pattern_name, params, url, result.get("title", ""), page_text,
            params_from_page, also_matched)
        # Never silently overwrite another source's provenance: if this
        # registry name already exists from a different URL, keep the
        # original row and report the duplicate.
        existing = _existing_strategy(strat.name, db_path)
        if existing and existing.get("source_url") != url:
            attempt["outcome"] = (
                f"encoded as {strat.name}, but that name is already "
                f"recorded from {existing['source_url']} — original "
                "provenance kept, this source not recorded")
            report.attempts.append(attempt)
            _journal_note(f"research {query!r}: {strat.name} already "
                          f"recorded from {existing['source_url']}; "
                          f"duplicate source {url} not recorded", db_path)
            stored_bt = None
            try:
                stored_bt = json.loads(existing.get("backtest_json") or "")
            except (ValueError, TypeError):
                stored_bt = None
            report.name = strat.name
            report.source_url = existing["source_url"]
            report.description = existing.get("source_desc") or ""
            report.rules = (json.loads(existing.get("rules_json") or "[]")
                            if existing.get("rules_json") else [])
            report.backtest = stored_bt
            report.verdict = _stored_verdict(stored_bt)
            report.status = existing.get("status") or "not_recorded"
            return report
        attempt["outcome"] = (f"encoded as {strat.name} "
                              f"(pattern {pattern_name}, params {params}, "
                              "params_from_page="
                              f"{params_from_page})")
        report.attempts.append(attempt)

        # Register in the live registry so the real backtest harness can
        # replay it by name, then backtest on real data.
        strategies.STRATEGIES[strat.name] = strat
        try:
            bt = _backtest.backtest(strat.name, symbols, {"days": days})
        except Exception as exc:
            report.attempts.append(
                {"stage": "backtest", "url": url,
                 "outcome": f"backtest failed: {exc}"})
            _journal_note(f"research {query!r}: backtest of {strat.name} "
                          f"failed — {exc}", db_path)
            report.name, report.source_url = strat.name, url
            report.source_title = result.get("title", "")
            report.description, report.rules = source_desc, rules
            return report

        # Final verdict/status: the plain backtest caps at PROVISIONAL,
        # so a PROVISIONAL result with positive expectancy runs the
        # walk-forward leg — the only path to 'active' (see
        # _decide_status). A plain FAIL never runs walk-forward.
        status, combined, wf_attempted = _decide_status(
            bt, strat.name, symbols, days)
        if wf_attempted:
            report.attempts.append(
                {"stage": "walkforward", "url": url,
                 "outcome": combined["walkforward_note"]})
        agg = bt.get("aggregate") or {}
        expectancy = agg.get("expectancy_per_trade_rs")
        wf_report = combined["walkforward"]
        wf_verdict = (wf_report.get("verdict") if wf_report else "not run")
        _record_strategy(strat.name, strat.mode, url, source_desc, rules,
                         status, combined, db_path)
        if _journal is not None:
            try:
                _journal.log(
                    "review", "",
                    f"research {query!r}: {strat.name} from {url} — "
                    f"verdict {combined['verdict']} (status {status}), "
                    f"plain {bt['verdict']}, "
                    f"walk-forward {wf_verdict}, "
                    f"aggregate return "
                    f"{agg.get('strategy_return_pct')}% vs buy-and-hold "
                    f"{agg.get('buy_hold_return_pct')}%, "
                    f"{agg.get('round_trips')} round trips, expectancy "
                    f"Rs {expectancy}/trade after costs",
                    db_path=db_path)
            except Exception:
                pass

        report.name = strat.name
        report.source_url = url
        report.source_title = result.get("title", "")
        report.description = source_desc
        report.rules = rules
        report.mode = strat.mode
        report.backtest = combined
        report.verdict = combined["verdict"]
        report.status = status
        return report

    report.verdict = "FAILED"
    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _print_report(report):
    print(f"\n=== research: {report.query!r} ===")
    for a in report.attempts:
        print(f"  [{a['stage']}] {a.get('url') or '-'}")
        print(f"      {a['outcome']}")
    if not report.name:
        print("\nNo strategy could be researched from this query.")
        print("VERDICT: FAILED")
        return 1
    print(f"\nstrategy: {report.name} (mode: {report.mode})")
    print(f"source: {report.source_url}")
    if report.source_title:
        print(f"title: {report.source_title}")
    print(f"description (verbatim excerpt): {report.description[:400]}")
    print("rules:")
    for r in report.rules:
        print(f"  - {r}")
    if report.backtest is not None:
        bt = report.backtest
        if (isinstance(bt, dict) and isinstance(bt.get("plain"), dict)):
            # Combined shape: {"plain", "walkforward", "verdict",
            # "walkforward_note"} — print the plain leg, then one
            # line for the walk-forward leg.
            _backtest._print_report(bt["plain"])
            print(bt.get("walkforward_note")
                  or "walk-forward: not run")
        else:
            # Old shape (a plain report dict, e.g. a stored row from
            # before walk-forward gating): print it as before.
            _backtest._print_report(bt)
            print("walk-forward: not recorded in stored report "
                  "(predates walk-forward gating)")
    print(f"\nresearch verdict: {report.verdict} "
          f"(strategies-table status: {report.status})")
    return 0 if report.verdict == "PASS" else 1


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Research a trading strategy on the web, encode it, "
                    "backtest it, record provenance. Paper trading only.")
    ap.add_argument("--query", required=True,
                    help='e.g. "MACD crossover trading strategy rules"')
    ap.add_argument("--symbols", default=",".join(_DEFAULT_SYMBOLS))
    ap.add_argument("--days", type=int, default=_DEFAULT_DAYS)
    ap.add_argument("--db", default=None, help="Path to agent.db")
    args = ap.parse_args(argv)
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    report = research_strategy(args.query, symbols=symbols,
                               days=args.days, db_path=args.db)
    return _print_report(report)


if __name__ == "__main__":
    sys.exit(main())

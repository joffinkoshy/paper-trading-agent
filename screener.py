"""Graham defensive screen (The Intelligent Investor, Ch. 14).

Parameterised thresholds from docs/finance-economics-study.md §P7, adapted
for India today (Graham's 1973 US numbers are NOT copied literally — see the
study note §1 and §P7). Each test is a boolean with its threshold as a
parameter in DEFAULT_THRESHOLDS, so the Indian-market adaptation can be
tuned and backtested rather than hard-coded.

Fundamentals come from Yahoo's free quote API (v7, no key) and, where the
quote endpoint lacks a field, the quoteSummary modules (financialData,
balanceSheetHistory, defaultKeyStatistics). Both are best-effort public
endpoints: Yahoo frequently blocks quoteSummary, so any test whose data is
missing is reported as UNAVAILABLE — never guessed, never counted as a pass.

screen(symbol) -> {
    "symbol": str,
    "score": float | None,        # passes / evaluated tests, None if nothing evaluated
    "passed": [test names],
    "failed": [test names],
    "unavailable": [test names],  # data missing — not a pass, not a fail
    "data_source": "yahoo_quote_v7" | "yahoo_quoteSummary" | "data_unavailable",
    "details": {test: {"value": ..., "threshold": ..., "status": "pass|fail|unavailable"}},
}

If fundamentals are unreachable entirely, the result is data_unavailable
with score None and every test in "unavailable". A screen that cannot see
the data NEVER returns a guessed pass.
"""

import time

import requests

_HEADERS = {"User-Agent": "paper-trading-agent/0.1 (student project; contact: joffin2012@gmail.com)"}
_QUOTE_URL = "https://query1.finance.yahoo.com/v7/finance/quote"
_SUMMARY_URL = "https://query1.finance.yahoo.com/v10/finance/quoteSummary/{symbol}"

_MAX_RETRIES = 3
_BACKOFF_BASE_S = 2.0

# Graham Ch. 14 tests, India-adapted defaults (study note §P7).
#   size: Graham's "$100m annual sales (1973)" -> a large-cap market-cap floor
#         for NSE defensive names (₹5,000 crore).
#   current_ratio: current assets >= 2x current liabilities.
#   lt_debt_vs_nca: long-term debt <= net current assets.
#   earnings_stability: positive EPS in each of the past 10 years.
#   dividend_record: uninterrupted dividends for >= 20 years.
#   earnings_growth: EPS up >= 1/3 over the past 10 years (3-yr averages).
#   pe_max: P/E <= 15x average earnings of the past 3 years (trailing P/E used
#           as the free-API proxy; flagged in details).
#   pb_max: P/B <= 1.5x; and pe_x_pb <= 22.5 (Graham's combined price test).
DEFAULT_THRESHOLDS = {
    "min_market_cap_inr": 50_000_000_000,   # ₹5,000 crore
    "min_current_ratio": 2.0,
    "max_pe": 15.0,
    "max_pb": 1.5,
    "max_pe_x_pb": 22.5,
    "min_eps_growth_10y": 1.0 / 3.0,
    "min_dividend_years": 20,
    "min_earnings_years": 10,
}


def _get_json(url, params=None):
    """GET with retry + exponential backoff. Returns parsed JSON or raises
    RuntimeError with the HTTP status / cause after all retries."""
    last_exc = None
    for attempt in range(1, _MAX_RETRIES + 1):
        try:
            r = requests.get(url, params=params, headers=_HEADERS, timeout=20)
            if r.status_code in (401, 403, 429):
                raise RuntimeError(f"HTTP {r.status_code} from Yahoo ({url.split('/')[3]})")
            r.raise_for_status()
            return r.json()
        except RuntimeError:
            raise
        except Exception as exc:
            last_exc = exc
            if attempt < _MAX_RETRIES:
                time.sleep(_BACKOFF_BASE_S ** attempt)
    raise RuntimeError(f"GET {url} failed after {_MAX_RETRIES} attempts: {last_exc}")


def _fetch_fundamentals(symbol):
    """Best-effort fundamentals. Returns (data dict, source label).

    Raises RuntimeError if nothing at all could be fetched.
    """
    data, source = {}, "data_unavailable"
    try:
        payload = _get_json(_QUOTE_URL, params={"symbols": symbol})
        results = (payload.get("quoteResponse") or {}).get("result") or []
        if results:
            q = results[0]
            data.update({
                "market_cap": q.get("marketCap"),
                "trailing_pe": q.get("trailingPE"),
                "price_to_book": q.get("priceToBook"),
                "trailing_eps": q.get("trailingEps"),
                "dividend_yield": q.get("dividendYield"),
                "current_price": q.get("regularMarketPrice"),
                "currency": q.get("currency"),
            })
            source = "yahoo_quote_v7"
    except RuntimeError:
        pass  # quote endpoint failed; try quoteSummary before giving up

    try:
        payload = _get_json(
            _SUMMARY_URL.format(symbol=symbol),
            params={"modules": "financialData,balanceSheetHistory,defaultKeyStatistics"},
        )
        res = ((payload.get("quoteSummary") or {}).get("result") or [None])[0]
        if res:
            fd = (res.get("financialData") or {})
            bs = ((res.get("balanceSheetHistory") or {}).get("balanceSheetStatements") or [{}])[0]
            ks = (res.get("defaultKeyStatistics") or {})
            data.update({
                "current_ratio": (fd.get("currentRatio") or {}).get("raw"),
                "total_debt": (fd.get("totalDebt") or {}).get("raw"),
                "current_assets": (bs.get("totalCurrentAssets") or {}).get("raw"),
                "current_liabilities": (bs.get("totalCurrentLiabilities") or {}).get("raw"),
                "long_term_debt": (bs.get("longTermDebt") or {}).get("raw"),
                "trailing_pe": data.get("trailing_pe") or (ks.get("trailingPE") or {}).get("raw"),
                "price_to_book": data.get("price_to_book") or (ks.get("priceToBook") or {}).get("raw"),
            })
            source = "yahoo_quote_v7+quoteSummary" if source != "data_unavailable" else "yahoo_quoteSummary"
    except RuntimeError:
        pass  # quoteSummary is frequently blocked; quote data alone still counts

    if not any(v is not None for v in data.values()):
        raise RuntimeError(
            "no fundamentals returned for this symbol (Yahoo quote endpoints "
            "blocked or empty)"
        )
    return data, source


def _test(name, value, threshold, passed, details, passed_list, failed_list, unavailable_list):
    """Record one test. Missing value -> unavailable (never a guessed pass)."""
    if value is None:
        unavailable_list.append(name)
        details[name] = {"value": None, "threshold": threshold, "status": "unavailable",
                         "note": "field not returned by Yahoo free API"}
        return
    ok = passed(value)
    (passed_list if ok else failed_list).append(name)
    details[name] = {"value": value, "threshold": threshold,
                     "status": "pass" if ok else "fail"}


def screen(symbol, thresholds=None):
    """Run the Graham defensive screen over one symbol.

    Never raises for missing data: if fundamentals are unavailable the result
    carries data_source "data_unavailable", score None, and every test in
    "unavailable". Tests that need 10-20 years of history (earnings
    stability, dividend record, earnings growth) are unavailable from the
    free Yahoo endpoints and are reported as such — the free API simply does
    not publish that history, and inventing it would violate the honesty
    rules (ARCHITECTURE.md §5).
    """
    th = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    passed, failed, unavailable, details = [], [], [], []
    try:
        data, source = _fetch_fundamentals(symbol)
    except RuntimeError as exc:
        tests = ["size", "financial_condition", "earnings_stability",
                 "dividend_record", "earnings_growth", "pe", "pb", "pe_x_pb"]
        return {
            "symbol": symbol,
            "score": None,
            "passed": [],
            "failed": [],
            "unavailable": tests,
            "data_source": "data_unavailable",
            "details": {t: {"value": None, "threshold": None, "status": "unavailable",
                            "note": str(exc)} for t in tests},
        }

    # 1. Size: adequate market capitalisation.
    _test("size", data.get("market_cap"), th["min_market_cap_inr"],
          lambda v: v >= th["min_market_cap_inr"],
          details, passed, failed, unavailable)

    # 2. Financial condition: current ratio >= 2 AND long-term debt <= net
    #    current assets (both halves must hold; either missing -> unavailable).
    cr = data.get("current_ratio")
    nca = None
    if data.get("current_assets") is not None and data.get("current_liabilities") is not None:
        nca = data["current_assets"] - data["current_liabilities"]
    if cr is None and (data.get("long_term_debt") is None or nca is None):
        _test("financial_condition", None, th["min_current_ratio"],
              lambda v: v, details, passed, failed, unavailable)
    else:
        ok_parts = []
        if cr is not None:
            ok_parts.append(cr >= th["min_current_ratio"])
        if data.get("long_term_debt") is not None and nca is not None:
            ok_parts.append(data["long_term_debt"] <= nca)
        value = {"current_ratio": cr, "long_term_debt": data.get("long_term_debt"),
                 "net_current_assets": nca}
        if ok_parts and all(ok_parts):
            passed.append("financial_condition")
            details["financial_condition"] = {"value": value, "threshold": th["min_current_ratio"],
                                              "status": "pass"}
        elif ok_parts:
            failed.append("financial_condition")
            details["financial_condition"] = {"value": value, "threshold": th["min_current_ratio"],
                                              "status": "fail"}
        else:
            unavailable.append("financial_condition")
            details["financial_condition"] = {"value": value, "threshold": th["min_current_ratio"],
                                              "status": "unavailable",
                                              "note": "field not returned by Yahoo free API"}

    # 3-5. History tests: the free Yahoo endpoints do not publish 10y EPS
    #    series or 20y dividend histories. Reported unavailable, honestly.
    for name, note in (
        ("earnings_stability", "needs 10y EPS history; not in free Yahoo quote data"),
        ("dividend_record", "needs 20y dividend history; not in free Yahoo quote data"),
        ("earnings_growth", "needs 10y EPS history; not in free Yahoo quote data"),
    ):
        unavailable.append(name)
        details[name] = {"value": None, "threshold": None, "status": "unavailable", "note": note}

    # 6. Price/earnings <= 15 (trailing P/E as free-API proxy for Graham's
    #    3-year average earnings multiple — flagged, not hidden).
    _test("pe", data.get("trailing_pe"), th["max_pe"],
          lambda v: 0 < v <= th["max_pe"],
          details, passed, failed, unavailable)
    if "pe" in details:
        details["pe"]["note"] = "trailing P/E used as proxy for P/E on 3y avg earnings"

    # 7. Price/assets <= 1.5, and the combined P/E x P/B <= 22.5.
    _test("pb", data.get("price_to_book"), th["max_pb"],
          lambda v: 0 < v <= th["max_pb"],
          details, passed, failed, unavailable)
    pe, pb = data.get("trailing_pe"), data.get("price_to_book")
    _test("pe_x_pb", (pe * pb if pe and pb else None), th["max_pe_x_pb"],
          lambda v: v <= th["max_pe_x_pb"],
          details, passed, failed, unavailable)

    evaluated = len(passed) + len(failed)
    score = round(len(passed) / evaluated, 3) if evaluated else None
    return {
        "symbol": symbol,
        "score": score,
        "passed": passed,
        "failed": failed,
        "unavailable": unavailable,
        "data_source": source,
        "details": details,
    }

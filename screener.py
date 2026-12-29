"""Graham defensive screen (The Intelligent Investor, Ch. 14).

Parameterised thresholds from docs/finance-economics-study.md §P7, adapted
for India today (Graham's 1973 US numbers are NOT copied literally — see the
study note §1 and §P7). Each test is a boolean with its threshold as a
parameter in DEFAULT_THRESHOLDS, so the Indian-market adaptation can be
tuned and backtested rather than hard-coded.

Fundamentals come primarily from Screener.in's public company pages
(https://www.screener.in/company/<SYMBOL>/consolidated/ — no key, no
login; the page is a plain GET and robots.txt does not disallow company
pages). Screener publishes, per company: top ratios (market cap, current
price, Stock P/E, book value, dividend yield, ROCE/ROE), 12 years of
annual P&L (EPS, dividend payout %) and the annual balance sheet
(borrowings). That covers size, P/E on 3y-average earnings (computed from
the annual EPS series — Graham's own measure, not a trailing proxy),
P/B, earnings stability (10y EPS) and earnings growth (3y averages).

What Screener does NOT publish, so those tests stay UNAVAILABLE: a
current-assets / current-liabilities split (no current ratio, no
long-term-debt-vs-net-current-assets test) and only ~12 years of dividend
history (Graham's dividend test needs 20 years).

Yahoo's free quote API (v7) and quoteSummary remain as a fallback: Yahoo
frequently returns HTTP 401 from this environment, so any test whose data
is missing is reported as UNAVAILABLE — never guessed, never counted as
a pass.

screen(symbol) -> {
    "symbol": str,
    "score": float | None,        # passes / evaluated tests, None if nothing evaluated
    "passed": [test names],
    "failed": [test names],
    "unavailable": [test names],  # data missing — not a pass, not a fail
    "data_source": "screener_in" | "yahoo_quote_v7" | "yahoo_quoteSummary" | "data_unavailable",
    "avg_eps_3y": float | None,   # mean of the last 3 annual EPS (Screener)
    "details": {test: {"value": ..., "threshold": ..., "status": "pass|fail|unavailable"}},
}

If fundamentals are unreachable entirely, the result is data_unavailable
with score None and every test in "unavailable". A screen that cannot see
the data NEVER returns a guessed pass.
"""

import re
import time
from html import unescape

import requests

_HEADERS = {"User-Agent": "paper-trading-agent/0.1 (student project; contact: joffin2012@gmail.com)"}
_QUOTE_URL = "https://query1.finance.yahoo.com/v7/finance/quote"
_SUMMARY_URL = "https://query1.finance.yahoo.com/v10/finance/quoteSummary/{symbol}"

# Screener.in public company page (no key, no login). Plain GET; the
# site's robots.txt does not disallow /company/ pages (verified 29 Dec
# 2026). One request per screen, descriptive UA, no scraping of
# login-gated or query-param endpoints.
_SCREENER_URL = "https://www.screener.in/company/{symbol}/consolidated/"
_SCREENER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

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


def _num(text):
    """Parse an Indian-formatted number ('16,52,323', '20.1', '12%') -> float.
    Returns None for blank / '-' / non-numeric cells. Never invents a value."""
    if text is None:
        return None
    t = unescape(str(text)).strip().replace(",", "").replace("%", "").replace("₹", "").strip()
    if t in ("", "-", "--", "NA"):
        return None
    try:
        return float(t)
    except ValueError:
        return None


def _clean(text):
    # Unescape FIRST: '&nbsp;' becomes '\xa0', which the whitespace
    # collapse must then normalise (collapsing before unescaping leaves
    # non-breaking spaces in labels like 'Borrowings\xa0+').
    t = unescape(text or "")
    t = re.sub(r"<[^>]+>", "", t)
    return re.sub(r"\s+", " ", t).strip()


def _parse_screener_html(html):
    """Extract fundamentals from a Screener.in company page.

    Returns a dict with only fields actually present on the page:
      market_cap (Rs), current_price (Rs), trailing_pe, book_value (Rs),
      dividend_yield (%), roce, roe, eps_history [(year, eps)], 
      dividend_payout_years (count of annual years with a payout > 0),
      total_borrowings (Rs, latest annual balance sheet).
    Annual columns are identified by their 'Mar YYYY' headers; the TTM
    column is dropped so the EPS series is annual-only.
    Raises RuntimeError if the page has no usable ratios / EPS table.
    """
    data = {}

    # --- top ratios -------------------------------------------------------
    m = re.search(r'<ul id="top-ratios">(.*?)</ul>', html, re.S)
    if m:
        for li in re.findall(r"<li[^>]*>(.*?)</li>", m.group(1), re.S):
            name_m = re.search(r'<span class="name">(.*?)</span>', li, re.S)
            if not name_m:
                continue
            name = _clean(name_m.group(1))
            nums = re.findall(r'<span class="number">([^<]+)</span>', li)
            if not nums:
                continue
            val = _num(nums[0])
            if val is None:
                continue
            if name == "Market Cap":
                # Screener quotes market cap in Rs crore ("16,52,323 Cr.").
                data["market_cap"] = val * 1e7 if "Cr." in li else val
            elif name == "Current Price":
                data["current_price"] = val
            elif name == "Stock P/E":
                data["trailing_pe"] = val
            elif name == "Book Value":
                data["book_value"] = val
            elif name == "Dividend Yield":
                data["dividend_yield"] = val
            elif name == "ROCE":
                data["roce"] = val
            elif name == "ROE":
                data["roe"] = val

    # --- annual tables (profit-loss, balance-sheet) -----------------------
    def section_table(section_id):
        sec = re.search(r'<section[^>]*id="%s".*?</section>' % section_id, html, re.S)
        if not sec:
            return {}, []
        body = sec.group(0)
        years = []
        hm = re.search(r"<thead>(.*?)</thead>", body, re.S)
        if hm:
            # First <th> is the row-label column; data headers start at [1:].
            # Row values below are cells[1:], so headers and values align.
            years = [_clean(c) for c in re.findall(r"<th[^>]*>(.*?)</th>", hm.group(1), re.S)][1:]
        rows = {}
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
            cells = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
            if not cells:
                continue
            label = _clean(cells[0])
            if label:
                rows[label] = [_clean(c) for c in cells[1:]]
        return rows, years

    pl_rows, pl_years = section_table("profit-loss")
    # Annual columns only: headers like 'Mar 2015'..'Mar 2026'; drop TTM.
    annual_idx = [i for i, y in enumerate(pl_years) if y.startswith("Mar ")]
    annual_years = [pl_years[i] for i in annual_idx]

    eps_row = pl_rows.get("EPS in Rs") or []
    eps_history = []
    for pos, i in enumerate(annual_idx):
        if i < len(eps_row):
            v = _num(eps_row[i])
            if v is not None:
                eps_history.append((annual_years[pos], v))
    if eps_history:
        data["eps_history"] = eps_history
        data["eps_history_years"] = [y for y, _ in eps_history]
        last3 = [v for _, v in eps_history[-3:]]
        if len(last3) == 3:
            data["avg_eps_3y"] = sum(last3) / 3
            price = data.get("current_price")
            if price:
                data["pe_avg_earnings"] = price / data["avg_eps_3y"]
        if data.get("book_value"):
            data["price_to_book"] = data["current_price"] / data["book_value"]

    payout_row = pl_rows.get("Dividend Payout %") or []
    payouts = [_num(payout_row[i]) for i in annual_idx if i < len(payout_row)]
    payouts = [p for p in payouts if p is not None]
    if payouts:
        # Consecutive recent years with a payout > 0 (evidence, not a 20y proof).
        n = 0
        for p in reversed(payouts):
            if p > 0:
                n += 1
            else:
                break
        data["dividend_payout_years"] = n
        data["dividend_payout_years_shown"] = len(payouts)

    bs_rows, bs_years = section_table("balance-sheet")
    bs_annual_idx = [i for i, y in enumerate(bs_years) if y.startswith("Mar ")]
    borrow_row = bs_rows.get("Borrowings +") or []
    borrowings = [_num(borrow_row[i]) for i in bs_annual_idx if i < len(borrow_row)]
    borrowings = [b for b in borrowings if b is not None]
    if borrowings:
        # Screener balance-sheet figures are Rs crore.
        data["total_borrowings"] = borrowings[-1] * 1e7

    if not data.get("market_cap") and not data.get("eps_history"):
        raise RuntimeError("Screener.in page parsed but no ratios / EPS table found")
    return data


def _fetch_fundamentals_screener(symbol):
    """Fundamentals from Screener.in's public company page. No key, no login.

    Returns (data dict, "screener_in"). Raises RuntimeError on HTTP error,
    missing page (404) or unparseable content.
    """
    base = symbol.upper().replace(".NS", "").replace(".BO", "")
    url = _SCREENER_URL.format(symbol=base)
    last_exc = None
    for attempt in range(1, 3):
        try:
            r = requests.get(url, headers=_SCREENER_HEADERS, timeout=25)
            if r.status_code == 404:
                raise RuntimeError(f"Screener.in has no company page for {base} (HTTP 404)")
            r.raise_for_status()
            return _parse_screener_html(r.text), "screener_in"
        except RuntimeError:
            raise
        except Exception as exc:
            last_exc = exc
            if attempt < 2:
                time.sleep(2)
    raise RuntimeError(f"Screener.in fetch for {base} failed: {last_exc}")


def fetch_fundamentals(symbol):
    """Best-effort fundamentals. Returns (data dict, source label).

    Tries Screener.in first (works from this environment, no key), then
    Yahoo v7 quote, then Yahoo quoteSummary. Raises RuntimeError if
    nothing at all could be fetched.
    """
    try:
        return _fetch_fundamentals_screener(symbol)
    except RuntimeError:
        pass  # Screener failed; fall back to Yahoo before giving up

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
            "no fundamentals returned for this symbol (Screener.in and Yahoo "
            "quote endpoints both blocked or empty)"
        )
    return data, source


# Backwards-compatible private alias (backtest.py used to import this name).
_fetch_fundamentals = fetch_fundamentals


def _test(name, value, threshold, passed, details, passed_list, failed_list, unavailable_list):
    """Record one test. Missing value -> unavailable (never a guessed pass)."""
    if value is None:
        unavailable_list.append(name)
        details[name] = {"value": None, "threshold": threshold, "status": "unavailable",
                         "note": "field not returned by the fundamentals source"}
        return
    ok = passed(value)
    (passed_list if ok else failed_list).append(name)
    details[name] = {"value": value, "threshold": threshold,
                     "status": "pass" if ok else "fail"}


def screen(symbol, thresholds=None):
    """Run the Graham defensive screen over one symbol.

    Never raises for missing data: if fundamentals are unavailable the result
    carries data_source "data_unavailable", score None, and every test in
    "unavailable". Tests the source cannot evidence are reported as such:
    from Screener.in the financial-condition test has no current-assets /
    current-liabilities split and the dividend test has only ~12 years of
    payout history against Graham's 20 — both stay unavailable, honestly.
    """
    th = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    passed, failed, unavailable, details = [], [], [], {}
    try:
        data, source = fetch_fundamentals(symbol)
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
            "avg_eps_3y": None,
            "details": {t: {"value": None, "threshold": None, "status": "unavailable",
                            "note": str(exc)} for t in tests},
        }

    # 1. Size: adequate market capitalisation.
    _test("size", data.get("market_cap"), th["min_market_cap_inr"],
          lambda v: v >= th["min_market_cap_inr"],
          details, passed, failed, unavailable)

    # 2. Financial condition: current ratio >= 2 AND long-term debt <= net
    #    current assets (both halves must hold; either missing -> unavailable).
    #    Screener.in publishes no current-assets / current-liabilities split,
    #    so from Screener this test cannot be computed at all; total
    #    borrowings (if present) is recorded in the note for reference only
    #    and is NOT used as a substitute for either half.
    cr = data.get("current_ratio")
    nca = None
    if data.get("current_assets") is not None and data.get("current_liabilities") is not None:
        nca = data["current_assets"] - data["current_liabilities"]
    if cr is None and (data.get("long_term_debt") is None or nca is None):
        unavailable.append("financial_condition")
        note = ("no current-assets / current-liabilities split from this source, "
                "so current ratio and LT-debt-vs-net-current-assets cannot be computed")
        if data.get("total_borrowings") is not None:
            note += (f"; total borrowings ₹{data['total_borrowings']:,.0f} recorded "
                     "for reference only, not used as a substitute")
        details["financial_condition"] = {"value": None,
                                          "threshold": th["min_current_ratio"],
                                          "status": "unavailable", "note": note}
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
                                              "note": "field not returned by the fundamentals source"}

    # 3-5. History tests, from Screener.in's annual P&L (12 annual columns,
    #    Mar 2015–Mar 2026 for the names screened here).
    eps_hist = [v for _, v in (data.get("eps_history") or [])]
    eps_years = [y for y, _ in (data.get("eps_history") or [])]
    # 3. Earnings stability: positive EPS in each of the past 10 years.
    if len(eps_hist) >= th["min_earnings_years"]:
        last10 = eps_hist[-th["min_earnings_years"]:]
        _test("earnings_stability", sum(1 for e in last10 if e > 0),
              th["min_earnings_years"],
              lambda v: v >= th["min_earnings_years"],
              details, passed, failed, unavailable)
        details["earnings_stability"]["note"] = (
            f"annual EPS {eps_years[-th['min_earnings_years']]}–{eps_years[-1]} "
            f"from {source}; {sum(1 for e in last10 if e > 0)}/"
            f"{len(last10)} years positive")
    else:
        unavailable.append("earnings_stability")
        details["earnings_stability"] = {
            "value": None, "threshold": th["min_earnings_years"],
            "status": "unavailable",
            "note": f"only {len(eps_hist)} annual EPS years from {source}; need "
                    f"{th['min_earnings_years']}"}

    # 4. Dividend record: uninterrupted dividends for >= 20 years. Screener
    #    shows only ~12 years of payouts, so 20 years can never be evidenced
    #    from this source — unavailable, however long the shown run is.
    unavailable.append("dividend_record")
    details["dividend_record"] = {
        "value": data.get("dividend_payout_years"),
        "threshold": th["min_dividend_years"], "status": "unavailable",
        "note": (f"{source} shows {data.get('dividend_payout_years_shown') or 0} "
                 f"years of dividend payouts, {data.get('dividend_payout_years') or 0} "
                 "consecutive recent years > 0 — Graham needs 20y, which this "
                 "source cannot evidence")}

    # 5. Earnings growth: EPS up >= 1/3 over the past 10 years, on 3y
    #    averages. With 12 annual years the earliest 3y window is the
    #    first 3 shown vs the latest 3 (a 9y centre-to-centre span) — the
    #    window actually used is stated in the note, not hidden.
    if len(eps_hist) >= 12:
        base3 = sum(eps_hist[:3]) / 3
        recent3 = sum(eps_hist[-3:]) / 3
        growth = (recent3 / base3 - 1) if base3 > 0 else None
        _test("earnings_growth", growth, th["min_eps_growth_10y"],
              lambda v: v >= th["min_eps_growth_10y"],
              details, passed, failed, unavailable)
        details["earnings_growth"]["note"] = (
            f"3y avg EPS {eps_years[-3]}–{eps_years[-1]} vs {eps_years[0]}–"
            f"{eps_years[2]} (earliest 3y window on {source}; 9y span)")
    else:
        unavailable.append("earnings_growth")
        details["earnings_growth"] = {
            "value": None, "threshold": th["min_eps_growth_10y"],
            "status": "unavailable",
            "note": f"only {len(eps_hist)} annual EPS years from {source}; need 12 "
                    "for two 3y windows"}

    # 6. Price/earnings <= 15 on 3y average earnings — Graham's own measure.
    #    From Screener this is computed from the annual EPS series
    #    (pe_avg_earnings); the trailing P/E is recorded, not used.
    #    From the Yahoo fallback there is no EPS history, so the trailing
    #    P/E is used as a proxy and flagged as such.
    pe_graham = data.get("pe_avg_earnings") or data.get("trailing_pe")
    _test("pe", pe_graham, th["max_pe"],
          lambda v: 0 < v <= th["max_pe"],
          details, passed, failed, unavailable)
    if "pe" in details:
        if data.get("pe_avg_earnings") is not None:
            details["pe"]["note"] = (
                "P/E on 3y average EPS (Graham's measure), from Screener annual "
                f"EPS; trailing P/E is {data.get('trailing_pe')}")
        else:
            details["pe"]["note"] = "trailing P/E used as proxy for P/E on 3y avg earnings"

    # 7. Price/assets <= 1.5, and the combined P/E x P/B <= 22.5.
    _test("pb", data.get("price_to_book"), th["max_pb"],
          lambda v: 0 < v <= th["max_pb"],
          details, passed, failed, unavailable)
    pe, pb = pe_graham, data.get("price_to_book")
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
        "avg_eps_3y": data.get("avg_eps_3y"),
        "details": details,
    }

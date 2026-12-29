# RUN_LOG_FUND — Graham screen fundamentals source (Workstream 3)

Date: 2026-12-29 23:24 IST. All output below is real terminal output from the commands shown.

## 1. Source tests (live HTTP from this environment)

| Candidate | URL tested | Result |
|---|---|---|
| Yahoo v7 quote (baseline) | `https://query1.finance.yahoo.com/v7/finance/quote?symbols=RELIANCE.NS` | HTTP 401 `{"finance":{"result":null,"error":{"code":"Unauthorized"}}}` — blocked, as before |
| NSE India API | `https://www.nseindia.com` then `https://www.nseindia.com/api/quote-equity?symbol=RELIANCE` (session + browser UA + Referer) | HTTP 403 Akamai "Access Denied" on both homepage and API — session-cookie flow does not work from this environment |
| Screener.in API | `https://www.screener.in/api/company/RELIANCE/` | HTTP 404 — no such API endpoint |
| Screener.in company page | `https://www.screener.in/company/RELIANCE/consolidated/` (also TCS, INFY) | HTTP 200, ~270–340 KB HTML, repeatedly (5+ fetches across the session) |
| Screener.in robots.txt | `https://www.screener.in/robots.txt` | HTTP 200; disallows `/user/*`, query-param and screen-ordering URLs, `/company/source/quarter/*`, login URLs — `/company/` pages are NOT disallowed |
| Trendlyne | `https://trendlyne.com/equity/1247/RELIANCE/` | ProxyError — unreachable from this environment |
| MarketsMojo | `https://www.marketsmojo.com/StocksInfo/stockinfodetail.php?scripId=446987` | HTTP 404 on the tested URL |
| Stooq | `https://stooq.com/q/l/?s=reliance.ns&f=sd2t2ohlcv&h&e=csv` | HTTP 404 on the tested URL; Stooq is prices-only in any case — no fundamentals |

Fields actually returned by the Screener.in company page (verified by parsing):
market cap, current price, Stock P/E (trailing), book value, dividend yield, ROCE, ROE, face value;
12 annual EPS values (Mar 2015–Mar 2026), 12 annual dividend-payout % values, annual borrowings.
NOT on the page: current assets / current liabilities (no current ratio), long-term-debt split,
20y dividend history. Screener.in terms page could not be located (`/terms/` returns 404);
use is a plain GET of a public page with a descriptive UA, no login, one request per screen.

## 2. Graham screen — real runs

```
$ python3 -c "import screener; [screen of RELIANCE.NS, TCS.NS, INFY.NS]"
RELIANCE.NS: source=screener_in score=0.5 passed=['size', 'earnings_stability', 'earnings_growth'] failed=['pe', 'pb', 'pe_x_pb'] unavailable=['financial_condition', 'dividend_record']
  size: pass value=16523230000000.0 threshold=50000000000 note=
  financial_condition: unavailable value=None threshold=2.0 note=no current-assets / current-liabilities split from this source, so current ratio and LT-debt-vs-net-current-assets cannot be computed; total borrowings ₹4,029,620,000,000 recorded for reference only, not used as a substitute
  earnings_stability: pass value=10 threshold=10 note=annual EPS Mar 2017–Mar 2026 from screener_in; 10/10 years positive
  dividend_record: unavailable value=12 threshold=20 note=screener_in shows 12 years of dividend payouts, 12 consecutive recent years > 0 — Graham needs 20y, which this source cannot evidence
  earnings_growth: pass value=1.5587726199842646 threshold=0.3333333333333333 note=3y avg EPS Mar 2024–Mar 2026 vs Mar 2015–Mar 2017 (earliest 3y window on screener_in; 9y span)
  pe: fail value=22.52628989607035 threshold=15.0 note=P/E on 3y average EPS (Graham's measure), from Screener annual EPS; trailing P/E is 20.1
  pb: fail value=1.7492836676217765 threshold=1.5 note=
  pe_x_pb: fail value=39.4048710073093 threshold=22.5 note=
TCS.NS: source=screener_in score=0.5 passed=['size', 'earnings_stability', 'earnings_growth'] failed=['pe', 'pb', 'pe_x_pb'] unavailable=['financial_condition', 'dividend_record']
  size: pass value=8939210000000.0 threshold=50000000000 note=
  financial_condition: unavailable value=None threshold=2.0 note=no current-assets / current-liabilities split from this source, so current ratio and LT-debt-vs-net-current-assets cannot be computed; total borrowings ₹112,830,000,000 recorded for reference only, not used as a substitute
  earnings_stability: pass value=10 threshold=10 note=annual EPS Mar 2017–Mar 2026 from screener_in; 10/10 years positive
  dividend_record: unavailable value=12 threshold=20 note=screener_in shows 12 years of dividend payouts, 12 consecutive recent years > 0 — Graham needs 20y, which this source cannot evidence
  earnings_growth: pass value=1.2187517461026984 threshold=0.3333333333333333 note=3y avg EPS Mar 2024–Mar 2026 vs Mar 2015–Mar 2017 (earliest 3y window on screener_in; 9y span)
  pe: fail value=18.66831196957869 threshold=15.0 note=P/E on 3y average EPS (Graham's measure), from Screener annual EPS; trailing P/E is 16.4
  pb: fail value=7.51063829787234 threshold=1.5 note=
  pe_x_pb: fail value=140.21093883534633 threshold=22.5 note=
INFY.NS: source=screener_in score=0.5 passed=['size', 'earnings_stability', 'earnings_growth'] failed=['pe', 'pb', 'pe_x_pb'] unavailable=['financial_condition', 'dividend_record']
  size: pass value=4417760000000.0 threshold=50000000000 note=
  financial_condition: unavailable value=None threshold=2.0 note=no current-assets / current-liabilities split from this source, so current ratio and LT-debt-vs-net-current-assets cannot be computed; total borrowings ₹91,760,000,000 recorded for reference only, not used as a substitute
  earnings_stability: pass value=10 threshold=10 note=annual EPS Mar 2017–Mar 2026 from screener_in; 10/10 years positive
  dividend_record: unavailable value=12 threshold=20 note=screener_in shows 12 years of dividend payouts, 12 consecutive recent years > 0 — Graham needs 20y, which this source cannot evidence
  earnings_growth: pass value=1.2861875928253172 threshold=0.3333333333333333 note=3y avg EPS Mar 2024–Mar 2026 vs Mar 2015–Mar 2017 (earliest 3y window on screener_in; 9y span)
  pe: fail value=16.311028934086252 threshold=15.0 note=P/E on 3y average EPS (Graham's measure), from Screener annual EPS; trailing P/E is 14.0
  pb: fail value=4.459016393442623 threshold=1.5 note=
  pe_x_pb: fail value=72.73114541100755 threshold=22.5 note=

```

## 3. Backtest — graham_value (point-in-time screen)

```
$ python3 backtest.py --strategy graham_value --symbols RELIANCE.NS,TCS.NS,INFY.NS
=== backtest: graham_value (mode: value) ===
window: 270d, interval 1d — as requested
benchmark: Nifty 50 (^NSEI) — for return comparison once a historical fundamentals source exists

RELIANCE.NS (as of 2026-12-29, price Rs 1221.0)
  signal: HOLD — Graham value: screen only 2/5 passed (need 6); margin of safety -50% < required 25%
  screen: 2/5 passed; failed: ['pe<=15x_avg_earnings', 'pb<=1.5', 'pe_x_pb<=22.5']; unavailable: ['current_ratio>=2', 'lt_debt<=net_current_assets', 'dividends_20y']
  intrinsic value: Rs 813.05 | margin of safety: -0.502
  note: avg EPS is the true 3y average of annual EPS from Screener.in; current ratio and the 20y dividend record are still unavailable from this source

TCS.NS (as of 2026-12-29, price Rs 2470.699951171875)
  signal: HOLD — Graham value: screen only 2/5 passed (need 6); margin of safety -24% < required 25%
  screen: 2/5 passed; failed: ['pe<=15x_avg_earnings', 'pb<=1.5', 'pe_x_pb<=22.5']; unavailable: ['current_ratio>=2', 'lt_debt<=net_current_assets', 'dividends_20y']
  intrinsic value: Rs 1985.45 | margin of safety: -0.244
  note: avg EPS is the true 3y average of annual EPS from Screener.in; current ratio and the 20y dividend record are still unavailable from this source

INFY.NS (as of 2026-12-29, price Rs 1088.5)
  signal: HOLD — Graham value: screen only 2/5 passed (need 6); margin of safety -9% < required 25%
  screen: 2/5 passed; failed: ['pe<=15x_avg_earnings', 'pb<=1.5', 'pe_x_pb<=22.5']; unavailable: ['current_ratio>=2', 'lt_debt<=net_current_assets', 'dividends_20y']
  intrinsic value: Rs 1000.55 | margin of safety: -0.088
  note: avg EPS is the true 3y average of annual EPS from Screener.in; current ratio and the 20y dividend record are still unavailable from this source

VERDICT: SCREEN ONLY
  - graham_value is a point-in-time screen, not a historical return backtest: point-in-time fundamentals history is not available from the free API, so no return / win-rate / drawdown is claimed.

```

## 4. Agent — value mode

```
$ python3 agent.py run --mode value --symbols RELIANCE.NS,TCS.NS,INFY.NS
run 11: pass — value run on RELIANCE.NS, TCS.NS, INFY.NS
steps: 4 | paper trades: 0
  step 1 [perceive_portfolio] perceived
  step 2 [symbol_cycle:RELIANCE.NS] evaluated: HOLD — Graham value: screen only 3/6 passed (need 6); margin of safety -50% < required 25%
      reason: reasoner: rule-based
      reason: regime: trend (ADX14 36.9413115006577, trend downtrend)
      reason: setup: graham_value -> signal HOLD (Graham value: screen only 3/6 passed (need 6); margin of safety -50% < required 25%)
      reason: lesson check: 0 applicable lesson(s) recalled; critique: no known-error match
      reason: decision: HOLD — Graham value: screen only 3/6 passed (need 6); margin of safety -50% < required 25%
  step 3 [symbol_cycle:TCS.NS] evaluated: HOLD — Graham value: screen only 3/6 passed (need 6); margin of safety -24% < required 25%
      reason: reasoner: rule-based
      reason: regime: range (ADX14 17.161682792780233, trend uptrend)
      reason: setup: graham_value -> signal HOLD (Graham value: screen only 3/6 passed (need 6); margin of safety -24% < required 25%)
      reason: lesson check: 0 applicable lesson(s) recalled; critique: no known-error match
      reason: decision: HOLD — Graham value: screen only 3/6 passed (need 6); margin of safety -24% < required 25%
  step 4 [symbol_cycle:INFY.NS] evaluated: HOLD — Graham value: screen only 3/6 passed (need 6); margin of safety -9% < required 25%
      reason: reasoner: rule-based
      reason: regime: range (ADX14 17.851345125483654, trend downtrend)
      reason: setup: graham_value -> signal HOLD (Graham value: screen only 3/6 passed (need 6); margin of safety -9% < required 25%)
      reason: lesson check: 0 applicable lesson(s) recalled; critique: no known-error match
      reason: decision: HOLD — Graham value: screen only 3/6 passed (need 6); margin of safety -9% < required 25%
reflection: Run 11 passed its goal criteria: 3/3 symbol(s) evaluated, 0 paper trade(s), no stop condition fired. Goal: 'value run on RELIANCE.NS, TCS.NS, INFY.NS'.

```

## 5. What changed (code)

- `screener.py`: new `_fetch_fundamentals_screener()` + `_parse_screener_html()` (Screener.in
  public company page, no key/login); `fetch_fundamentals()` tries Screener first, Yahoo v7
  quote then quoteSummary as fallback, and labels the actual source in `data_source`.
  `screen()` now evaluates earnings_stability (10y EPS) and earnings_growth (3y averages)
  from the annual EPS series, and P/E on 3y-average EPS (Graham's measure) instead of the
  trailing-P/E proxy. financial_condition and dividend_record stay unavailable with the
  reason stated per test. Also fixed a latent bug: `details` was initialised as `[]`
  instead of `{}` — the success path of `screen()` could never have run before.
- `backtest.py`: `_fetch_fundamentals()` only — now uses `screener.fetch_fundamentals()`
  (same source as the screen) with the Yahoo-only code kept as fallback; avg_eps_3y is
  now a true 3y average, not the TTM proxy. No other backtest.py code touched.
- `README.md`: fundamentals section only (module table, results table, known limitations).
- No manual-input fallback was needed: a working free source was found, so no
  `--fundamentals-json` flag and no `screen_with_fundamentals()` were added.

## 6. Remaining limitations

- financial_condition (current ratio >= 2, LT debt <= net current assets): unavailable —
  Screener.in publishes no current-assets / current-liabilities split. Total borrowings
  is recorded in the note for reference only, never used as a substitute.
- dividend_record (20y uninterrupted): unavailable — Screener shows 12y of payouts, all
  > 0 for these three names, but 20y cannot be evidenced from this source.
- earnings_growth uses the earliest available 3y window (Mar 2015–17) vs the latest
  (Mar 2024–26): a 9y centre-to-centre span, stated in the test note, not 10y exactly.
- Backtest `graham_value` evaluates at most 5 tests while `strategies.GRAHAM
  ["min_screen_pass"]` is 6, so its BUY is unreachable on current data; that threshold
  is in strategies.py (out of scope for this workstream) and needs a deliberate decision.
- Screener.in is an HTML scrape of a public page: if the page layout changes, the parser
  fails loudly (RuntimeError -> data_unavailable) and the Yahoo fallback is tried; no
  data is ever guessed. Screener's terms page could not be located to quote; see §1.

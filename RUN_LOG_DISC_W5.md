# RUN_LOG — Workstream 5 (deeper reflection + expanded data)

Date: 2026-12-30 (IST). No API keys used or written anywhere. Nothing pushed
to GitHub (no git repo in this directory). Only files touched: `reflection.py`
(extended), `datasources.py` (new), this log. `db.py`, `agent.py`,
`market.py` and all other files NOT edited.

## Task A — premise review in reflection.py

### What was built

`premise_review(strategy_name, db_path=None)` in `reflection.py`, plus CLI
`python reflection.py --premise-review STRATEGY [--db PATH]`, wired into
`reflect()` (after scoring, each distinct strategy behind the scored
decisions gets at most one premise review per pass; a failure in the
review never breaks the pass).

Trigger — a strategy qualifies as repeatedly failing when ANY holds:
2+ recorded FAIL diagnoses for the strategy itself, 2+ recorded 'wrong'
reflections for the strategy family, or a variant kept ACTIVE and later
refuted by a wider re-test (>= 10 OOS round trips, OOS expectancy < 0).
One failure is a bad run, not a premise question.

Two paths:
- **LLM available** (`GROQ_API_KEY` set at runtime): stdlib `urllib` POST to
  `https://api.groq.com/openai/v1/chat/completions`, model
  `llama-3.3-70b-versatile`, temperature 0.2. The prompt carries the premise
  as stated plus the recorded numbers only. The LLM text is stored verbatim
  with source labelled `llm:groq:llama-3.3-70b-versatile` and marked
  advisory — never presented as measured fact. The key is read from the
  environment at runtime only; never logged, stored, or written anywhere.
- **No LLM available (the verified case)**: no conclusion is invented. The
  review field says verbatim `premise review not generated — no LLM
  available; structured evidence below`, and the review carries the
  structured evidence (regime mismatch, cost share of loss, sample sizes,
  OOS expectancies, hold-out results). The replacement premise is left as
  a pending proposal (`hypothesis_text: null`, status `pending_review`) for
  a human or a later LLM run to draft — not fabricated.

Premise revisions become NEW hypotheses: written to the `hypotheses` table
via `db.add_hypothesis` when a real hypothesis text exists, mapped onto
that table's real columns (mechanism = verbatim LLM text, prediction =
pointer to section 4 of that text, conditions = recorded evidence summary,
status = `proposed`, `result_json` = provenance). Otherwise recorded in the
premise-review reflection row's `changes_json` as a pending hypothesis
proposal with full text/evidence. A premise review NEVER edits a strategy
(no rule/parameter/status touched) and changes NO pool weight — the review
row is recorded with outcome `inconclusive` (it is not a scored decision)
and `decision_kind='premise_review'`, `decision_id='premise:<strategy>'`,
plus a journal `review` entry. Repeat calls with unchanged failure evidence
return `already_recorded` without writing (fingerprint: FAIL counts,
wrong-reflection count, kept-refuted count, latest FAIL diagnosis id,
latest variant id).

### Bugs found during testing (both fixed in reflection.py)

1. **Hypotheses-helper validation bypass (first test run).** The other
   workstream's `hypotheses` table had landed in `agent.db` while this
   workstream ran (it was absent at the start of the task, present by
   verification time — 6 paper-hypothesis rows). Its `db.add_hypothesis`
   enforces `status` in ('proposed','testing','confirmed','refuted',
   'inconclusive'); my first `_try_write_hypothesis` fell through to a
   direct INSERT with the invalid status `pending_review` after the helper
   rejected it. That invalid row was written only to a disposable /tmp
   test copy, never to the real DB. Fixed: the helper's rejection is now
   respected (no bypass INSERT of rejected values), statuses are mapped to
   the real vocabulary, and a proposal with no hypothesis text (no-LLM
   path) is never written as a content-free hypotheses row — it stays
   pending in `changes_json`.
2. **Self-referential evidence + streak pollution.** The first version
   counted the premise-review row itself in later failure evidence (its
   outcome was 'wrong', subject = strategy) so the fingerprint changed on
   every call and repeat calls re-recorded; and a premise-review row would
   also have broken `_consecutive_wrong`'s trailing streak for the
   strategy. Fixed: `_failure_evidence` and `_consecutive_wrong` both
   exclude `decision_kind='premise_review'`, and the premise-review row
   outcome is `inconclusive`.

### Real premise-review output — vwap_pullback (no LLM key set)

Command: `env -u GROQ_API_KEY python reflection.py --premise-review vwap_pullback`
(recorded in the real DB as reflection id 7, journal id 300; full JSON in
`/tmp/real_premise_out.txt`).

- triggered: true; generated: false; source: `none (no LLM available)`
- review: `premise review not generated — no LLM available; structured evidence below`
- trigger reasons:
  - `5 recorded FAIL diagnoses for vwap_pullback itself (ids [3, 7, 20, 37, 45])`
  - `variant vwap_pullback_relvol was kept ACTIVE (variant 2, OOS Rs 1.8/trade over 32 RT) and later refuted (variant 39, OOS Rs -17.54/trade over 118 RT)`
  - same keep refuted again by variant 47 (OOS Rs -17.54/trade over 118 RT)
- structured evidence (all numbers from recorded rows, no invented conclusions):
  - FAIL diagnoses: 5 exact (ids 3, 7, 20, 37, 45); 43 across the vwap family
  - 'wrong' reflections: 1 (reflection 4, decision `variant:2`)
  - kept-then-refuted: 2 (variants 39 and 47; swing Rs -19.34/trade; keep
    hold-out return -0.2%, refuting hold-out return -0.23%)
  - variant OOS rows for the family: 38
  - latest FAIL diagnosis (id 45, 2026-12-30 00:39:35, 11 symbols): net
    return -0.22% after costs (-0.04% gross) over 674 round trips;
    expectancy Rs -19.71/trade; statistical verdict `no edge`; total costs
    Rs 1,983.28; **cost share of loss 82.0%** (signal itself lost 0.04%
    gross — not a cost-only failure, but costs dominate the net loss)
  - regime mismatch: required regime `trending (uptrend) — price above VWAP
    with EMA20 above EMA50`; `regime_match: false` — trending present on
    only 6/9 symbols with a known regime (RELIANCE.NS, HDFCBANK.NS,
    ICICIBANK.NS, SBIN.NS, KOTAKBANK.NS, LT.NS trending; TCS.NS, INFY.NS,
    ITC.NS ranging)
  - premise as stated (strategies table, verbatim): source "Built-in
    strategy (Ashwani Gujral, How to Make Money in Intraday Trading (2018),
    via docs/indian-day-trading-study.md sec. 2.5)"; rules: uptrend only
    (price above VWAP, EMA20 above EMA50); BUY the bounce after a pullback
    touches VWAP (last 6 bars) and closes back above it, on >= average
    volume; stop below pullback low / VWAP - 0.5x ATR, target 2R; ADX gate
    (ADX < 20 -> stand aside); square off 15:15 IST.
  - hold-out results: keep hold-out -0.2% (variant 2); refuting re-tests
    hold-out -0.23% (variants 39/47). Note: there is no hold-out
    EXPECTANCY column in the schema, so none is claimed (the -Rs 75.60 /
    34 RT hold-out figure from the task brief was not found in the DB and
    is NOT cited).
- hypotheses: table present; `hypotheses_written: []` (correct — no
  replacement premise text exists on the no-LLM path, so no content-free
  row was created); pending proposal recorded in reflection 7's
  `changes_json` with full evidence, `hypothesis_text: null`,
  status `pending_review`.
- pool untouched by the review: vwap_pullback specialist still weight 0.5,
  decisions 5, correct 0, wrong 5, status active. Hypotheses table still
  6 rows.

### Verification (Task A)

- `python -m py_compile reflection.py` — OK.
- Temp-DB tests (`/tmp/test_premise.py`, copies of agent.db):
  - no-LLM vwap_pullback: triggered, recorded once (reflection 7 in temp
    DB), pending proposal in `changes_json`, hypotheses not written.
  - repeat call: `already_recorded: true`, recorded false, no duplicate row.
  - `orb`: not triggered ("has not failed repeatedly … — no premise review
    is warranted yet").
  - mocked-LLM path (stubbed `urllib.request.urlopen`, dummy key):
    generated true, source `llm:groq:llama-3.3-70b-versatile`, review text
    stored verbatim, hypothesis written via `db.add_hypothesis`
    (id 7 in temp DB, status `proposed`). The dummy key was a literal
    test string, never a real key; no real Groq call was made.
  - pool weight unchanged by premise reviews in all temp tests.
- Real DB: `python reflection.py --premise-review vwap_pullback` — exit 0,
  recorded reflection 7 / journal 300 (see above).
- Wiring test on a temp copy (`/tmp/wire.db`, reflections for `variant:2`
  and `premise:vwap_pullback` deleted first): `reflect()` scored
  `variant:2` as wrong, then automatically ran the premise review for
  parent `vwap_pullback` (triggered true, generated false, recorded true
  as reflection 9, outcome `inconclusive`). vwap_pullback specialist
  unchanged by the review (5 decisions); relvol specialist updated only
  by the variant scoring (7 decisions).
- Existing behaviour: `python agent.py reflect` and
  `python reflection.py --reflect` both run clean — no new scorable
  decision (variant:2 already reflected; variants 6/9 pending on thin
  7-RT re-tests below the 10-RT bar; debate:136 pending, next session not
  closed; latest daily bar 2026-12-28 close 2492.4). `premise_reviews: []`
  in that pass — correct, nothing was scored, so no review was attempted.
  `storage: db_helpers`, `recorded: true`.

## Task B — expanded data (probes live, 2026-12-30)

### Probe results

| Source | URL pattern tried | HTTP status | Bars returned | Usable by market.py? |
|---|---|---|---|---|
| Stooq daily CSV | `https://stooq.com/q/d/l/?s=reliance.ns&i=d` (also RELIANCE.NS, tcs.ns, aapl.us, tatamotors.ns, hdfclife.ns; browser UA; alt params) | 200 | 0 — body is a 796-byte JS-challenge page ("This site requires JavaScript to verify your browser"), not CSV | No — bot-blocked from this env |
| Stooq intraday | `...?s=reliance.ns&i=5`, `&i=60` | 200 | 0 — same challenge page | No |
| NSE India quote API | `https://www.nseindia.com/api/quote-equity?symbol=RELIANCE` (session + browser headers) | 403 on homepage (Akamai Access Denied); API timed out / denied | 0 | No |
| NSE India historical API | `https://www.nseindia.com/api/historical/cm/equity?symbol=RELIANCE&series=["EQ"]&from=01-11-2026&to=29-12-2026` | timed out (20s, then 60s session) | 0 | No |
| Yahoo 1h | `query1.finance.yahoo.com/v8/finance/chart/RELIANCE.NS?range=730d&interval=1h` | 200 | 5,067–5,109 bars, 2024-01-12..2026-12-29 | **Yes** — new in datasources.py |
| Yahoo 1h | `...?range=2y&interval=1h` | 200 | 3,464 bars, 2024-12-30..2026-12-29 | Yes |
| Yahoo 30m | `...?range=60d&interval=30m` | 200 | 781 bars, 2026-09-30..2026-12-29 | Yes |
| Yahoo 90m | `...?range=60d&interval=90m` | 200 | 301 bars | Yes |
| Yahoo 1wk / 1mo | `...?range=5y&interval=1wk`, `?range=max&interval=1mo` | 200 | 263 / 373 bars | Yes (coarse) |
| Yahoo 1m | `...?range=5d&interval=1m` | 200 | 1,876 bars, 2026-12-22..2026-12-29 | Yes (≤8d only) |
| Yahoo 1m | `...?range=8d&interval=1m` | 200 | 3,001 bars | Yes (8d max) |
| Yahoo 1m | `...?range=60d&interval=1m` | **422** | 0 — "Only 8 days worth of 1m granularity data are allowed to be fetched per request" | No (Yahoo cap, confirmed) |
| Yahoo 2m | `...?range=7d&interval=2m` | 200 | 1,317 bars | Yes (≤60d) |
| Yahoo other symbols | HDFCLIFE.NS 30m/60d: 779 bars; SBILIFE.NS 1m/5d: 1,873 bars — both outside the 11-symbol universe | 200 | real bars | Yes — universe is not source-limited |
| Yahoo dead symbol | TATAMOTORS.NS 1h/730d | 404 | 0 — "No data found, symbol may be delisted" | No (dead symbol, not dead source) |
| Yahoo (baseline) | 5m/60d 4,501 bars; 15m/60d 1,501 bars; 1d/60d 60 bars | 200 | as before | Already in market.py |

Full probe output: `/tmp/probe_w5_out.txt`, `/tmp/probe_w5b_out.txt`,
`/tmp/probe_all_out.txt`, `/tmp/ds_test_out.txt`.

### What was built — datasources.py (new)

Only the working source got a fetch: `get_yahoo_interval(symbol,
interval="1h", range_="730d")` returns bars in `market.py`'s exact shape
`{time, open, high, low, close, volume}` (IST ISO timestamps), with its own
retry/backoff fetch on the same Yahoo chart endpoint. It pre-validates
Yahoo's caps (1m ≤ 8d, 2m ≤ 60d → local ValueError instead of a wasted
422). `probe_yahoo_interval()` and `probe_all()` reproduce the probe
table above (Stooq/NSE probes report blocked/timeout, never fake bars).
`market.py` was NOT edited.

Verified live:
- `get_yahoo_interval('HDFCLIFE.NS', '30m', '60d')` → 779 bars, first
  2026-09-30T09:15:00+05:30 close 516.60, last 2026-12-29T15:30:00+05:30.
- `get_yahoo_interval('RELIANCE.NS', '1h', '730d')` → 5,067 bars,
  2024-01-12T09:15:00+05:30 .. 2026-12-29T15:30:00+05:30.
- `get_yahoo_interval('SBILIFE.NS', '1m', '5d')` → 1,873 bars.
- 1m/60d → ValueError (expected); TATAMOTORS.NS → RuntimeError 404 (expected).
- `python datasources.py RELIANCE.NS` probe table: stooq unusable, NSE
  unusable, yahoo 1h/30m/1m usable.

### Honest scope of the widening

- **Universe**: any Yahoo symbol works — HDFCLIFE.NS / SBILIFE.NS prove
  the 11-symbol cap was a choice, not a source limit.
- **Window**: 1h bars reach back ~2 years (730d), vs ~60 sessions for
  5m/15m. That helps HOURLY (and coarser) strategies only.
- **It does NOT lift the 60-session 5m cap**: 5m/15m/30m are still capped
  at ~60 days by Yahoo, 1m at 8 days. A 5-minute strategy still sees
  ~60 sessions. 30m/90m/1h bars are coarser than the 5m bars the intraday
  strategies replay, so they are NOT drop-in replacements for
  `market.get_intraday` — a strategy needing 5m bars keeps using it.
- Stooq and NSE India are dead from this environment (JS challenge /
  Akamai 403). Either might work from a browser session; that was not
  attempted (no live-browser work in this workstream).

## Remaining limitations

- No real Groq call was made (no key in this environment): the LLM path
  is verified with a stubbed transport only. The no-LLM path is the
  verified real path; a replacement premise for vwap_pullback is still
  undrafted (pending proposal in reflection 7's `changes_json`).
- The `hypotheses` table landed mid-task from another workstream; the
  mapping in `_try_write_hypothesis` follows its actual schema as read
  at verification time (paper/mechanism/prediction/conditions/status).
  If that workstream changes the schema, the defensive fallback (pending
  proposal + reason) applies.
- The -Rs 75.60 / 34 RT hold-out figure from the task brief is not in the
  DB and was not cited; hold-out evidence uses only recorded variant
  `holdout_return_pct` and diagnosis hold-out segments.
- `reflect()`'s early-return paths (bad/unknown decision id) do not
  include the `premise_reviews` key; only the main pass return does.
- Concurrent workstreams share `agent.db`; reflection ids / journal ids
  above are as observed at run time.

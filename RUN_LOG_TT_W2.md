# RUN_LOG_TT_W2 — Meta agent (team assembly), workstream 2

Date: 2026-12-30 (all times IST). Paper trading only; no real money,
no broker, no credentials, no paid APIs, no API keys.

## What was built

New module `meta.py` (only file created by this workstream; `graph.py`,
`agent.py`, `db.py` untouched; nothing pushed to GitHub):

- `get_market_state(symbols, db_path=None)` — per-symbol regime from
  `analysts.technical_analyst` + `analysts.market_structure_analyst`
  (lazy import; a missing module is a recorded skip, never invented
  evidence). Regime from ADX14: < 20 ranging, 20–25 weak_trend,
  > 25 trending. Trend from EMA20 vs EMA50, fallback price vs VWAP.
  Volatility = ATR14 % of price; relative volume = latest vs 20-bar
  average. Overall regime = majority across symbols; ties break to
  "ranging" (stated rule). A symbol with unavailable data is recorded
  as unavailable — never guessed.
- `assemble_team(market_state, symbols, mode="intraday", db_path=None)`
  — reads the specialists pool via `db.list_specialists(conn,
  kind=None, status='active')` (+ a best-effort `status=None` call so
  inactive specialists still appear in `excluded`) and
  `db.get_specialist(conn, name)`; falls back to a direct table read
  when the helpers have not landed. Selection rules (a)–(f) are in
  the module docstring. OOS track record is read, in order, from the
  strategies table `backtest_json` (walk-forward OOS leg, else plain
  aggregate), the `strategy_variants` table (latest row per variant
  name), and the `diagnoses` table (latest FAIL diagnosis, expectancy
  parsed from the stored statistical note when present). Selected
  trading strategies sort by weight desc, then OOS expectancy desc.
  The analysts-only "do nothing" outcome is journalled via
  `journal.log` (kind "review").
- `main()` — `python meta.py --symbols TCS.NS --mode intraday` prints
  the assembly as JSON.

Note on workstream 1 landing mid-task: `db.py` gained the
`specialists` table + `add_specialist` / `list_specialists` /
`get_specialist` / `update_specialist` while this workstream was
running (db.py now 29,725 bytes; `list_specialists(conn, kind=None,
status=None)` — status defaults to None, not 'active'), and the real
`agent.db` was seeded with a 36-specialist pool. `meta.py` therefore
ran against BOTH the temp DB and the real pool (see below). The real
pool names the analysts `fundamentals` / `technical` /
`market_structure` / `news_sentiment` and the risk agent `risk`;
`meta.py` looks those names up by alias and uses the pool row's own
name in the team, so both namings work.

## Market state at verification time (2026-12-30, live Yahoo data)

```
TCS.NS      | ADX 17.7 | EMA20 vs EMA50 above | price vs VWAP +0.6% | ATR14 2.73% | rel vol 0.36x
RELIANCE.NS | ADX 36.0 | EMA20 vs EMA50 below | price vs VWAP +0.08% | ATR14 1.93% | rel vol 0.48x
```

TCS.NS is ranging (ADX 17.7, as in the brief); RELIANCE.NS is still
trending down with ADX 36.0, exactly as in the earlier diagnosis
(regime_json in the diagnoses table: RELIANCE ADX 36.0 trending /
downtrend, TCS ADX 17.7 ranging / uptrend). So the regime contrast
the brief asked for is live in current data.

## Verification runs

Temp DB: `/tmp/meta_test.db`, seeded by `/tmp/seed_meta_test_db.py`
(full `db.py` schema + specialists DDL from the brief + 19
representative specialists + verbatim copies of the real `strategies`
(4 rows), `strategy_variants` (47 rows) and `diagnoses` (56 rows)
tables + ONE extra `strategies` row for `orb`, seeded from the
recorded walk-forward in RUN_LOG_MULTIAGENT.md — see "Headline
finding" below).

### 1. TCS.NS, intraday, temp DB — ranging, analysts-only

```
$ python3 meta.py --symbols TCS.NS --mode intraday --db /tmp/meta_test.db
overall_regime: ranging | trading: False
TCS state: regime ranging, adx 17.7, trend up, atr_pct 2.73, rel_volume 0.36,
  data_source: yahoo_chart_daily_1y + yahoo_chart_daily_1y + intraday_5m_5d
TEAM (5): fundamentals_analyst, technical_analyst, market_structure_analyst,
  news_sentiment_analyst, critic — all "always included: analysis, not trading (rule a)"
EXCLUDED (14), strategy reasons:
  - orb: regime 'ranging' not in suited_regimes ['trending', 'weak_trend'];
    momentum needs a trend; ranging regime (TCS.NS ADX 17.7);
    recorded OOS FAIL, OOS expectancy Rs -43.18 over 9 round trips
    (strategies.backtest_json walk-forward OOS)
  - vwap_pullback: regime 'ranging' not in suited_regimes ['trending'];
    momentum needs a trend; ranging regime (TCS.NS ADX 17.7);
    recorded OOS FAIL, OOS expectancy Rs -19.71 over 674 round trips
    (diagnoses table (latest diagnosis for this strategy))
  - vwap_pullback_relvol: regime 'ranging' not in suited_regimes ['trending'];
    momentum needs a trend; ranging regime (TCS.NS ADX 17.7);
    recorded OOS FAIL, OOS expectancy Rs -17.54 over 118 round trips
    (strategy_variants (latest row for this variant))
  - vwap_pullback_relvol_adx_gate: regime 'ranging' not in suited_regimes
    ['trending']; momentum needs a trend; ranging regime (TCS.NS ADX 17.7);
    insufficient OOS evidence: only 7 round trips (< 10) — OOS expectancy
    Rs 34.60 over 7 round trips (strategy_variants (latest row for this variant))
  - invented_vwap_vol_spike: regime 'ranging' not in suited_regimes ['trending'];
    momentum needs a trend; ranging regime (TCS.NS ADX 17.7);
    recorded OOS FAIL, OOS expectancy Rs -28.90 over 46 round trips
    (strategy_variants (latest row for this variant))
  - researched_donchian_breakout: regime 'ranging' not in suited_regimes
    ['trending']; mode 'intraday' not in suited_modes ['delivery'];
    momentum needs a trend; ranging regime (TCS.NS ADX 17.7);
    recorded OOS FAIL, OOS expectancy Rs -325.17 over 12 round trips
    (strategies.backtest_json plain aggregate (no walk-forward leg recorded))
  - researched_macd_crossover: weight 0.40 < 0.50 floor; regime 'ranging' not in
    suited_regimes ['trending']; mode 'intraday' not in suited_modes ['delivery'];
    momentum needs a trend; ranging regime (TCS.NS ADX 17.7);
    recorded OOS FAIL, OOS expectancy Rs -141.14 over 19 round trips
    (strategies.backtest_json plain aggregate (no walk-forward leg recorded))
  - researched_rsi_mean_reversion: mode 'intraday' not in suited_modes ['delivery'];
    recorded OOS FAIL, OOS expectancy Rs -77.33 over 16 round trips
    (strategies.backtest_json plain aggregate (no walk-forward leg recorded))
  - researched_bollinger_mean_reversion: status 'disabled' (not active);
    mode 'intraday' not in suited_modes ['delivery'];
    recorded OOS FAIL, OOS expectancy Rs -170.84 over 18 round trips
    (strategies.backtest_json plain aggregate (no walk-forward leg recorded))
  - sma_rsi: regime 'ranging' not in suited_regimes ['trending', 'weak_trend'];
    mode 'intraday' not in suited_modes ['delivery']
  - graham_value: mode 'intraday' not in suited_modes ['value']
  - bull / bear: no trading strategy selected, so no trade to debate (rule d)
  - risk_agent: no trading strategy selected, so no trade to risk-manage (rule e)
```

Momentum strategies are excluded in the ranging regime, with the
reason citing the regime + ADX 17.7 and, where a record exists, the
recorded OOS FAIL. The team is analysts-only, `trading: False`, and
the "do nothing" outcome was journalled (review, TCS.NS).

### 2. RELIANCE.NS, intraday, temp DB — trending, still analysts-only

```
$ python3 meta.py --symbols RELIANCE.NS --mode intraday --db /tmp/meta_test.db
overall_regime: trending | trading: False
RELIANCE state: regime trending, adx 36.0, trend down, atr_pct 1.93, rel_volume 0.48
TEAM (5): fundamentals_analyst, technical_analyst, market_structure_analyst,
  news_sentiment_analyst, critic
  - orb excluded: recorded OOS FAIL, OOS expectancy Rs -43.18 over 9 round trips
    (strategies.backtest_json walk-forward OOS)
```

In the trending regime the momentum regime-exclusion lifts, but every
momentum candidate then fails on track record: orb (FAIL −43.18),
vwap_pullback (FAIL −19.71 / 674 RT), vwap_pullback_relvol (FAIL
−17.54 / 118 RT), invented_vwap_vol_spike (FAIL −28.90 / 46 RT), and
vwap_pullback_relvol_adx_gate (+34.60 but only 7 RT — insufficient
OOS evidence, < 10). Mean-reversion strategies are excluded by rule
(c) in the trending regime ("mean reversion needs a range; trending
regime (RELIANCE.NS ADX 36.0)") plus their FAIL records. So the team
composition does NOT differ between the two regimes in intraday mode
— both are analysts-only — but the exclusion reasons do: regime in
ranging, track record in trending.

### 3. TCS.NS + RELIANCE.NS, intraday, temp DB — tie breaks to ranging

```
$ python3 meta.py --symbols TCS.NS,RELIANCE.NS --mode intraday --db /tmp/meta_test.db
overall_regime: ranging | trading: False
notes: ["overall regime tie between ranging / trending (1 symbol(s) each) —
  tie-break to 'ranging' (stated rule)", "specialists pool via db.list_specialists
  (active + inactive for the exclusion audit)"]
```

### 4. TCS.NS, value mode, temp DB — graham_value selected, full team

```
$ python3 meta.py --symbols TCS.NS --mode value --db /tmp/meta_test.db
overall_regime: ranging | trading: True
TEAM (9): fundamentals_analyst, technical_analyst, market_structure_analyst,
  news_sentiment_analyst, critic, bull, bear, graham_value, risk_agent
  + graham_value: regime fit: ranging in suited_regimes ['trending', 'ranging',
    'weak_trend']; mode value matches suited_modes ['value']; weight 1.00;
    no OOS record on file — included on regime/weight fit only (no recorded FAIL)
```

The team DOES differ by mode: value mode adds the strategy, the two
debaters (rule d) and Risk (rule e). (In the temp seed, sma_rsi is
suited to trending/weak_trend only, so it stays out in ranging.)

### 5. Real pool (agent.db, 36 specialists seeded by workstream 1)

```
$ python3 meta.py --symbols TCS.NS --mode intraday --db agent.db
overall_regime: ranging | trading: False
TEAM (5): fundamentals, technical, market_structure, news_sentiment, critic
EXCLUDED: 31
  - orb excluded: regime 'ranging' not in suited_regimes ['trending'];
    momentum needs a trend; ranging regime (TCS.NS ADX 17.7)
    [no FAIL cited — the real DB has no orb record; see headline finding]

$ python3 meta.py --symbols RELIANCE.NS --mode intraday --db agent.db
overall_regime: trending | trading: True
TEAM (9): fundamentals, technical, market_structure, news_sentiment, critic,
  bull, bear, orb, risk
  + orb selected: regime fit: trending in suited_regimes ['trending'];
    mode intraday matches suited_modes ['intraday']; weight 1.00;
    no OOS record on file — included on regime/weight fit only (no recorded FAIL)
  - vwap_pullback excluded: recorded OOS FAIL, OOS expectancy Rs -19.71 over
    674 round trips (diagnoses table (latest diagnosis for this strategy))
  - vwap_pullback_relvol excluded: recorded OOS FAIL, OOS expectancy Rs -17.54
    over 118 round trips (strategy_variants (latest row for this variant))
  - researched_rsi_mean_reversion excluded: regime 'trending' not in
    suited_regimes ['ranging']; mode 'intraday' not in suited_modes ['delivery'];
    mean reversion needs a range; trending regime (RELIANCE.NS ADX 36.0);
    recorded OOS FAIL, OOS expectancy Rs -77.33 over 16 round trips
    (strategies.backtest_json plain aggregate (no walk-forward leg recorded))

$ python3 meta.py --symbols TCS.NS --mode value --db agent.db
overall_regime: ranging | trading: True
TEAM (10): fundamentals, technical, market_structure, news_sentiment, critic,
  bull, bear, graham_value, sma_rsi, risk
  + graham_value selected: regime fit: ranging in suited_regimes ['trending',
    'ranging']; mode value matches suited_modes ['value']; weight 1.00;
    no OOS record on file — included on regime/weight fit only (no recorded FAIL)
  + sma_rsi selected: regime fit: ranging in suited_regimes ['ranging'];
    mode value matches suited_modes ['delivery']; weight 1.00;
    no OOS record on file — included on regime/weight fit only (no recorded FAIL)

$ python3 meta.py --symbols RELIANCE.NS --mode value --db agent.db
overall_regime: trending | trading: True
TEAM (9): ..., bull, bear, graham_value, risk
  (sma_rsi excluded: regime 'trending' not in suited_regimes ['ranging'])
```

Default invocation also verified (no --db → real agent.db):
```
$ python3 meta.py --symbols TCS.NS --mode intraday
default-db run: overall ranging | trading False | team ['fundamentals',
  'technical', 'market_structure', 'news_sentiment', 'critic'] | excluded 31
```

### 6. Graceful degradation — unavailable symbol

```
$ python3 meta.py --symbols FAKE.NS --mode intraday --db /tmp/meta_test.db
FAKE.NS state: available false, regime/adx/trend/atr_pct/rel_volume null,
  reason: "market data unavailable: Technical analysis unavailable for FAKE.NS:
  chart fetch for FAKE.NS (1y/1d) failed after 3 attempts: 404 Client Error:
  Not Found for url: https://query1.finance.yahoo.com/v8/finance/chart/FAKE.NS
  ...; Market structure unavailable for FAKE.NS: ..."
overall: None | trading: False | team: 4 analysts + critic
notes: ['no symbol had usable market data — overall regime is unknown, not guessed',
  'unavailable symbol(s), regime not guessed: FAKE.NS', ...]
```

No regime was guessed for FAKE.NS; the team fell back to analysts-only.

## Journal audit trail

Every assembly wrote one `review` row via `journal.log` (temp-DB runs
into `/tmp/meta_test.db`, real-DB runs into `agent.db`):

```
agent.db meta journal rows: 4
  2026-12-30 00:55:14 review TCS.NS      meta assembly (mode intraday, symbols TCS.NS): overall regime ranging (TCS.NS ADX 17.7). Team (5): fundamentals, technical, market_structure, ...
  2026-12-30 00:55:16 review RELIANCE.NS meta assembly (mode intraday, symbols RELIANCE.NS): overall regime trending (RELIANCE.NS ADX 36.0). Team (9): fundamentals, technical, market_structur...
  2026-12-30 00:55:18 review TCS.NS      meta assembly (mode value, symbols TCS.NS): overall regime ranging (TCS.NS ADX 17.7). Team (10): fundamentals, technical, market_structure, news_senti...
  2026-12-30 00:55:20 review RELIANCE.NS meta assembly (mode value, symbols RELIANCE.NS): overall regime trending (RELIANCE.NS ADX 36.0). Team (9): fundamentals, technical, market_structure, ...
/tmp/meta_test.db meta journal rows: 4 (same four assemblies against the temp DB, plus FAKE.NS)
```

## Headline finding — orb's recorded FAIL is not in the real DB

The brief's example reason ("orb excluded: ranging regime (ADX 17.7)
+ recorded OOS FAIL, expectancy Rs -43.18") is real, but only half of
it is in the database. The number is genuine and sourced:

```
RUN_LOG.md:358: Orb WF (TCS, 60d): OOS expectancy Rs -43.18 (9 RT, 7 short), FAIL, DISABLED.
RUN_LOG_MULTIAGENT.md:829: aggregate OOS: mean IS return -1.22% | mean OOS return -0.13% |
  OOS expectancy Rs -43.18 (9 RT, of which 7 short) | IS expectancy Rs -81.12 (45 RT, of which 31 short)
RUN_LOG_MULTIAGENT.md:945: Short backtest (orb, TCS.NS, 60d): 25 round trips, 19 short;
  expectancy Rs -79.50/trade; WF OOS 9 RT of which 7 short, OOS expectancy Rs -43.18;
  IS 45 RT of which 31 short. Verdict FAIL / DISABLED
```

But the real `agent.db` has NO `strategies` row for `orb`, no
`strategy_variants` row with parent `orb`, and no `diagnoses` row for
`orb` — the WF result was recorded in the run logs only, never
persisted to a table `meta.py` is allowed to read. Consequence, shown
live above: against the REAL pool in a trending regime, `orb` is
SELECTED ("no OOS record on file — included on regime/weight fit
only"), because rule (b) only excludes on a *recorded* FAIL. The temp
DB run (where the orb row was seeded from the log, provenance in
`walkforward_note`) correctly excludes it. This is a data-persistence
gap, not a selection-rule gap: the fix is to persist walk-forward
results for the built-in strategies (orb, vwap_pullback, sma_rsi,
graham_value) into the `strategies` table — a backtest-storage step
for the coordinator / workstream 1, not this module. Until then, any
trending-regime intraday run against the real pool will field orb.
Note the portfolio manager (graph.py) would still block an orb
proposal at the PM stage ("no recorded backtest at all"), so this does
not by itself place a trade — but the Meta agent should not be
fielding a strategy the logs already failed.

Related, smaller gaps (all documented in `meta.py`'s docstring):
- A strategy with NO recorded backtest at all is not excluded by
  track record (absence of a record ≠ failure). graham_value and
  sma_rsi are currently selected on regime/weight fit alone in value
  mode. The PM's stricter rule (reject on "no recorded backtest")
  remains the backstop.
- The OOS check reads the LATEST row per variant name; variants were
  re-tested in several windows with different results (e.g.
  vwap_pullback_relvol was +1.80 over 32 RT, active, in an early run
  and −17.54 over 118 RT, disabled, in the latest run). Latest-by-id
  is the documented choice.
- `vwap_pullback_relvol_adx_gate` has a positive OOS expectancy
  (+34.60) but only 7 round trips, so it is excluded as insufficient
  evidence (< 10, the innovator keep rule) — positive expectancy
  alone is not enough.
- Real-pool `sma_rsi` is suited to `["ranging"]` only (workstream 1's
  classification), while the temp seed used `["trending",
  "weak_trend"]` — pool data drives selection, so the two runs differ
  on sma_rsi in value mode. That is the pool's call, not this
  module's.

## Files

- `meta.py` — the Meta agent (new, ~39 KB).
- `RUN_LOG_TT_W2.md` — this log (new).
- Temp-only, NOT in the repo: `/tmp/meta_test.db`,
  `/tmp/seed_meta_test_db.py`, `/tmp/meta_runs/*.json` (full JSON
  outputs of all 8 verification runs + the FAKE.NS run).

## Reproduce

```bash
cd ~/workspace/lexsi-agent-demo
python3 meta.py --symbols TCS.NS --mode intraday --db /tmp/meta_test.db   # temp DB, ranging
python3 meta.py --symbols RELIANCE.NS --mode intraday --db /tmp/meta_test.db  # temp DB, trending
python3 meta.py --symbols TCS.NS,RELIANCE.NS --mode intraday --db /tmp/meta_test.db  # tie -> ranging
python3 meta.py --symbols TCS.NS --mode value --db /tmp/meta_test.db     # temp DB, graham_value in
python3 meta.py --symbols TCS.NS --mode intraday                         # real pool (default DB)
python3 meta.py --symbols RELIANCE.NS --mode intraday                   # real pool, orb selected (see finding)
python3 meta.py --symbols TCS.NS --mode value                           # real pool, graham_value + sma_rsi
python3 meta.py --symbols FAKE.NS --mode intraday --db /tmp/meta_test.db  # unavailable symbol
python3 /tmp/seed_meta_test_db.py   # re-create the temp DB if needed
```

To re-seed the temp DB from scratch, re-run the seed script; it
copies the live `strategies` / `strategy_variants` / `diagnoses`
tables from `agent.db` at that moment, so later backtests change the
temp DB's numbers — which is intended (they are real recorded data).

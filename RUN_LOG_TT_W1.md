# RUN_LOG_TT_W1 — Workstream 1: specialist pool registry (TradingTeam-style)

Date: 2026-12-30 (IST). Paper trading only; no real money, no broker, no credentials, no paid APIs.
Scope: `db.py` (3 new tables + helpers) and new `pool.py` only. `graph.py` and `agent.py`
were NOT edited (mtimes still 29 Dec 18:56; see verification below). Nothing pushed to GitHub.
`RUN_LOG.md` untouched — this is the workstream-1 log; the coordinator consolidates.

## 1. Evidence gathered before writing any code

### 1a. Strategies table — the 4 researched strategies (only rows in the table)

```
$ python3 -c "..."   # read strategies.backtest_json verdict + aggregate
strategies row count: 4
researched_bollinger_mean_reversion | status: disabled | verdict: FAIL | disabled: True | agg expectancy Rs: -170.84 | agg RT: 18 | verdict_reasons: ['FAIL: expectancy per setup after costs > 0', 'DISABLED: negative after-cost expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)', 'NOTE: only 18 round trips — below the 50-occurrence standard; treat the verdict as provisional']
researched_donchian_breakout | status: disabled | verdict: FAIL | disabled: True | agg expectancy Rs: -325.17 | agg RT: 12 | verdict_reasons: ['FAIL: expectancy per setup after costs > 0', 'DISABLED: negative after-cost expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)', 'NOTE: only 12 round trips — below the 50-occurrence standard; treat the verdict as provisional']
researched_macd_crossover | status: disabled | verdict: FAIL | disabled: True | agg expectancy Rs: -141.14 | agg RT: 19 | verdict_reasons: ['FAIL: expectancy per setup after costs > 0', 'DISABLED: negative after-cost expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)', 'NOTE: only 19 round trips — below the 50-occurrence standard; treat the verdict as provisional']
researched_rsi_mean_reversion | status: disabled | verdict: FAIL | disabled: True | agg expectancy Rs: -77.33 | agg RT: 16 | verdict_reasons: ['FAIL: expectancy per setup after costs > 0', 'DISABLED: negative after-cost expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)', 'NOTE: only 16 round trips — below the 50-occurrence standard; treat the verdict as provisional']
```

Key finding: **none of the four `backtest_json` blobs contains a `walkforward` sub-report**
(top-level keys are `aggregate, benchmark, checks, disabled, errors, mode, per_symbol, rules,
source, strategy, symbols, verdict, verdict_reasons, window`). Their verdicts are plain-backtest
verdicts, and that is stated in each specialist's evidence (see §4), not papered over.

The 4 base strategies (`sma_rsi`, `orb`, `vwap_pullback`, `graham_value`) have **no row at all**
in the `strategies` table — they live only in the `strategies.py` module registry. The task brief
lists 8 strategy names but calls them "7 base strategies"; all 8 that exist were seeded.

### 1b. Diagnoses — the only recorded verdicts for a base strategy

```
vwap_pullback backtest diagnoses: 5
diagnoses for sma_rsi/orb/graham_value: 0
```

All 5 `vwap_pullback` backtest diagnoses (ids 3, 7, 20, 37, 45) have verdict FAIL. `sma_rsi`,
`orb`, `graham_value` have no recorded verdict anywhere in the DB.

### 1c. Strategy variants — 47 rows, 21 distinct names

```
distinct variant names: 21
variant rows total: 47
distinct variant names with a recorded WF result (oos RT>0 and expectancy NOT NULL): 20
variant names with NO recorded WF result in any row: invented_bb_squeeze_breakout
```

Per-variant recorded-verdict counts (PASS = innovator keep rule: OOS expectancy > 0 AND
>= 10 OOS round trips; weight from the LATEST recorded verdict):

```
invented_macd_hist_rsi_adx                    n= 2 pass=0 fail=2 latest_exp=-523.43 latest_rt=1 latest_pass=False -> weight 0.5
invented_vwap_vol_spike                       n= 3 pass=0 fail=3 latest_exp=-28.9 latest_rt=46 latest_pass=False -> weight 0.5
vwap_pullback_adx_gate                        n= 4 pass=0 fail=4 latest_exp=-19.71 latest_rt=138 latest_pass=False -> weight 0.5
vwap_pullback_daily                           n= 1 pass=0 fail=1 latest_exp=-210.27 latest_rt=12 latest_pass=False -> weight 0.5
vwap_pullback_daily_relvol                    n= 1 pass=0 fail=1 latest_exp=-225.47 latest_rt=5 latest_pass=False -> weight 0.5
vwap_pullback_relvol                          n= 5 pass=2 fail=3 latest_exp=-17.54 latest_rt=118 latest_pass=False -> weight 0.5
vwap_pullback_relvol_125                      n= 1 pass=0 fail=1 latest_exp=-18.35 latest_rt=132 latest_pass=False -> weight 0.5
vwap_pullback_relvol_175                      n= 1 pass=0 fail=1 latest_exp=-11.65 latest_rt=106 latest_pass=False -> weight 0.5
vwap_pullback_relvol_adx                      n= 1 pass=0 fail=1 latest_exp=-17.54 latest_rt=118 latest_pass=False -> weight 0.5
vwap_pullback_relvol_adx_gate                 n= 2 pass=1 fail=1 latest_exp=34.6 latest_rt=7 latest_pass=False -> weight 0.5
vwap_pullback_relvol_band_1_1_5               n= 1 pass=0 fail=1 latest_exp=-29.02 latest_rt=87 latest_pass=False -> weight 0.5
vwap_pullback_relvol_skip_ranging             n= 2 pass=0 fail=2 latest_exp=45.33 latest_rt=6 latest_pass=False -> weight 0.5
vwap_pullback_relvol_skip_ranging_adx_gate    n= 1 pass=0 fail=1 latest_exp=45.33 latest_rt=6 latest_pass=False -> weight 0.5
vwap_pullback_relvol_skip_ranging_target_2r   n= 1 pass=0 fail=1 latest_exp=45.33 latest_rt=6 latest_pass=False -> weight 0.5
vwap_pullback_relvol_skip_ranging_tight_stop  n= 1 pass=0 fail=1 latest_exp=37.13 latest_rt=6 latest_pass=False -> weight 0.5
vwap_pullback_relvol_target_2r                n= 2 pass=1 fail=1 latest_exp=34.6 latest_rt=7 latest_pass=False -> weight 0.5
vwap_pullback_relvol_tight_stop               n= 2 pass=0 fail=2 latest_exp=35.62 latest_rt=7 latest_pass=False -> weight 0.5
vwap_pullback_skip_ranging                    n= 4 pass=0 fail=4 latest_exp=-33.03 latest_rt=84 latest_pass=False -> weight 0.5
vwap_pullback_target_2r                       n= 4 pass=0 fail=4 latest_exp=-19.71 latest_rt=138 latest_pass=False -> weight 0.5
vwap_pullback_tight_stop                      n= 4 pass=0 fail=4 latest_exp=-23.53 latest_rt=165 latest_pass=False -> weight 0.5
```

Note the honest tension the data shows: `vwap_pullback_relvol` PASSED twice on the early runs
(+Rs 1.8 over 32 RT, rows 2 and 31) but its latest runs (rows 39, 47: −Rs 17.54 over 118 RT)
fail, so its weight is 0.5 with decisions=5, correct=2, wrong=3. Positive-expectancy rows
with < 10 round trips (e.g. row 14: +Rs 34.6 / 7 RT) are FAILs under the keep rule, not passes.

## 2. Code changes

### `db.py`
- `TABLES` gained `"specialists"`, `"ir_programs"`, `"reflections"`.
- `SCHEMA_SQL` gained the three `CREATE TABLE IF NOT EXISTS` statements verbatim from the
  brief, plus one index each (`idx_specialists_kind_status`,
  `idx_ir_programs_symbol_ts`, `idx_reflections_subject_ts`) in the existing index style.
- New row helpers, in the existing `add_trade` / `add_diagnosis` style (allowlisted columns
  only, JSON serialisation inside the helper, commit before returning):
  - `add_specialist`, `list_specialists(kind, status)`, `get_specialist(name)`,
    `update_specialist` (allowlisted: weight, decisions, correct, wrong, status,
    last_outcome, updated_ts, suited_regimes, suited_modes; unknown keys raise ValueError).
  - `add_ir_program`, `get_ir_program`, `list_ir_programs(symbol)`,
    `update_ir_program` (allowlisted: outputs_json, status; unknown keys raise ValueError).
  - `add_reflection`, `list_reflections(subject)`.
  - `*_json` / `suited_*` columns accept dicts/lists and are serialised in the helper;
    list/get helpers parse them back.

### `pool.py` (new)
- `seed_pool(db_path=None)` — builds the pool from the analysts, debaters, the
  `strategies.py` registry, the `strategies` table, the `strategy_variants` table, the
  Critic and the Risk agent; upserts by name (UNIQUE), so re-running updates in place and
  never duplicates. Returns a report dict and prints the per-specialist evidence.
- `get_pool(db_path=None)` — all active specialists as dicts (`suited_*` parsed to lists).
- `main()` — `python pool.py --seed` seeds; `python pool.py` lists the active pool.
- Evidence rules are documented in the module docstring (see §1 findings and §5).

## 3. Verification on a TEMP copy first (real agent.db untouched at this point)

```
$ cp agent.db /tmp/pool_test.db && cp agent.db /tmp/pool_backup_pre_tt_w1.db
$ python3 -c "import db; db.init_db('/tmp/pool_test.db'); print('init_db on temp copy OK')"
init_db on temp copy OK
$ python3 db.py /tmp/pool_test.db
initialised /tmp/pool_test.db: ['diagnoses', 'embeddings', 'episodes', 'ir_programs', 'journal', 'lessons', 'observations', 'reflections', 'runs', 'specialists', 'sqlite_sequence', 'strategies', 'strategy_variants', 'trades']
```

Temp seed (identical output to the real seed except the db path — full output in §4):

```
$ python3 pool.py --seed --db /tmp/pool_test.db
=== pool.seed_pool: /tmp/pool_test.db ===
inserted 36 new specialist(s), updated 0 existing specialist(s), 36 total in the pool
... (36 specialists, same as §4) ...
  EXCLUDED invented_bb_squeeze_breakout: no recorded walk-forward result in any strategy_variants row (all rows NULL expectancy / 0 round trips) — not seeded
neutral by necessity (no recorded outcomes): fundamentals, technical, market_structure, news_sentiment, bull, bear, graham_value, orb, sma_rsi, critic, risk
```

Idempotency + helper tests on the temp DB (the orb weight change below was on the TEMP db only):

```
$ python3 pool.py --seed --db /tmp/pool_test.db 2>&1 | head -3
=== pool.seed_pool: /tmp/pool_test.db ===
inserted 0 new specialist(s), updated 36 existing specialist(s), 36 total in the pool

specialists rows after 2nd seed: 36
distinct names: 36
add_ir_program id: 1
get_ir_program: {'id': 1, 'created_ts': '2026-12-30 01:00:00', 'decision_id': 'd1', 'symbol': 'TCS.NS', 'mode': 'intraday', 'market_state_json': {'adx14': 31.2}, 'program_json': {'steps': ['fetch_bars']}, 'inputs_json': {'symbol': 'TCS.NS'}, 'outputs_json': None, 'status': 'generated'}
update_ir_program rows: 1
after update status: executed
list_ir_programs(TCS.NS): 1
update_ir_program correctly rejected non-allowlisted col: update_ir_program: unknown ir_programs column(s): ['symbol']
add_reflection id: 1
list_reflections(subject): 1
list_reflections(all): 1
get_specialist(orb): {'name': 'orb', 'kind': 'strategy', 'weight': 1.0, 'decisions': 0}
list_specialists(kind=strategy): 28
list_specialists(kind=analyst): 4
list_specialists(status=active): 36
update_specialist rows: 1
orb weight after update: 0.9
update_specialist correctly rejected non-allowlisted col: update_specialist: unknown specialist column(s): ['name']
```

## 4. Seeding the REAL agent.db (only after the temp run was clean)

Pre-seed check — real DB still identical to the pre-task backup:

```
$ python3 -c "..."   # table row counts, real vs /tmp/pool_backup_pre_tt_w1.db
real agent.db -> {'diagnoses': 56, 'embeddings': 111, 'episodes': 70, 'ir_programs': 0, 'journal': 216, 'lessons': 55, 'observations': 0, 'reflections': 0, 'runs': 20, 'specialists': 0, 'strategies': 4, 'strategy_variants': 47, 'trades': 0}
pre-task backup -> {'diagnoses': 56, 'embeddings': 111, 'episodes': 70, 'ir_programs': 0, 'journal': 216, 'lessons': 55, 'observations': 0, 'reflections': 0, 'runs': 20, 'specialists': 0, 'strategies': 4, 'strategy_variants': 47, 'trades': 0}
$ python3 -c "import db; db.init_db(); print('init_db() on real agent.db OK (idempotent)')"
init_db() on real agent.db OK (idempotent)
```

Full real seed output:

```
$ python3 pool.py --seed

=== pool.seed_pool: /home/hatch/workspace/lexsi-agent-demo/agent.db ===
inserted 36 new specialist(s), updated 0 existing specialist(s), 36 total in the pool
  fundamentals [analyst] regimes=['trending', 'ranging'] modes=['intraday', 'delivery', 'value'] weight=1.0 decisions=0 correct=0 wrong=0 last=None
      evidence: no per-decision outcome records exist yet for this analyst — neutral by necessity (weight 1.0, decisions 0)
  technical [analyst] regimes=['trending', 'ranging'] modes=['intraday', 'delivery', 'value'] weight=1.0 decisions=0 correct=0 wrong=0 last=None
      evidence: no per-decision outcome records exist yet for this analyst — neutral by necessity (weight 1.0, decisions 0)
  market_structure [analyst] regimes=['trending', 'ranging'] modes=['intraday', 'delivery', 'value'] weight=1.0 decisions=0 correct=0 wrong=0 last=None
      evidence: no per-decision outcome records exist yet for this analyst — neutral by necessity (weight 1.0, decisions 0)
  news_sentiment [analyst] regimes=['trending', 'ranging'] modes=['intraday', 'delivery', 'value'] weight=1.0 decisions=0 correct=0 wrong=0 last=None
      evidence: no per-decision outcome records exist yet for this analyst — neutral by necessity (weight 1.0, decisions 0)
  bull [debater] regimes=['trending', 'ranging'] modes=['intraday', 'delivery', 'value'] weight=1.0 decisions=0 correct=0 wrong=0 last=None
      evidence: no per-decision outcome records exist yet for this debater — neutral by necessity (weight 1.0, decisions 0)
  bear [debater] regimes=['trending', 'ranging'] modes=['intraday', 'delivery', 'value'] weight=1.0 decisions=0 correct=0 wrong=0 last=None
      evidence: no per-decision outcome records exist yet for this debater — neutral by necessity (weight 1.0, decisions 0)
  graham_value [strategy] regimes=['trending', 'ranging'] modes=['value'] weight=1.0 decisions=0 correct=0 wrong=0 last=None
      evidence: no strategies-table row and no recorded backtest / walk-forward verdict anywhere in the DB — neutral by necessity
  orb [strategy] regimes=['trending'] modes=['intraday'] weight=1.0 decisions=0 correct=0 wrong=0 last=None
      evidence: no strategies-table row and no recorded backtest / walk-forward verdict anywhere in the DB — neutral by necessity
  sma_rsi [strategy] regimes=['ranging'] modes=['delivery'] weight=1.0 decisions=0 correct=0 wrong=0 last=None
      evidence: no strategies-table row and no recorded backtest / walk-forward verdict anywhere in the DB — neutral by necessity
  vwap_pullback [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=5 correct=0 wrong=5 last=FAIL
      evidence: no strategies-table row; 5 recorded backtest diagnoses (ids 3, 7, 20, 37, 45), all verdict FAIL
  researched_bollinger_mean_reversion [strategy] regimes=['ranging'] modes=['delivery'] weight=0.5 decisions=1 correct=0 wrong=1 last=FAIL
      evidence: strategies.backtest_json verdict FAIL; no walk-forward sub-report in backtest_json (plain backtest verdict); aggregate expectancy Rs -170.84 over 18 round trips; status 'disabled'; NOTE: only 18 round trips — below the 50-occurrence standard; treat the verdict as provisional
  researched_donchian_breakout [strategy] regimes=['trending'] modes=['delivery'] weight=0.5 decisions=1 correct=0 wrong=1 last=FAIL
      evidence: strategies.backtest_json verdict FAIL; no walk-forward sub-report in backtest_json (plain backtest verdict); aggregate expectancy Rs -325.17 over 12 round trips; status 'disabled'; NOTE: only 12 round trips — below the 50-occurrence standard; treat the verdict as provisional
  researched_macd_crossover [strategy] regimes=['trending'] modes=['delivery'] weight=0.5 decisions=1 correct=0 wrong=1 last=FAIL
      evidence: strategies.backtest_json verdict FAIL; no walk-forward sub-report in backtest_json (plain backtest verdict); aggregate expectancy Rs -141.14 over 19 round trips; status 'disabled'; NOTE: only 19 round trips — below the 50-occurrence standard; treat the verdict as provisional
  researched_rsi_mean_reversion [strategy] regimes=['ranging'] modes=['delivery'] weight=0.5 decisions=1 correct=0 wrong=1 last=FAIL
      evidence: strategies.backtest_json verdict FAIL; no walk-forward sub-report in backtest_json (plain backtest verdict); aggregate expectancy Rs -77.33 over 16 round trips; status 'disabled'; NOTE: only 16 round trips — below the 50-occurrence standard; treat the verdict as provisional
  invented_macd_hist_rsi_adx [strategy] regimes=['trending'] modes=['delivery'] weight=0.5 decisions=2 correct=0 wrong=2 last=FAIL
      evidence: strategy_variants: 2 recorded walk-forward row(s) — row 11: Rs -523.43 / 1 RT -> FAIL; row 29: Rs -523.43 / 1 RT -> FAIL; parent 'invented'
  invented_vwap_vol_spike [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=3 correct=0 wrong=3 last=FAIL
      evidence: strategy_variants: 3 recorded walk-forward row(s) — row 10: Rs -28.9 / 46 RT -> FAIL; row 25: Rs -17.12 / 7 RT -> FAIL; row 28: Rs -28.9 / 46 RT -> FAIL; parent 'invented'
  vwap_pullback_adx_gate [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=4 correct=0 wrong=4 last=FAIL
      evidence: strategy_variants: 4 recorded walk-forward row(s) — row 1: Rs -0.83 / 36 RT -> FAIL; row 13: Rs 11.46 / 7 RT -> FAIL; row 30: Rs -0.83 / 36 RT -> FAIL; row 36: Rs -19.71 / 138 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_daily [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=1 correct=0 wrong=1 last=FAIL
      evidence: strategy_variants: 1 recorded walk-forward row(s) — row 37: Rs -210.27 / 12 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_daily_relvol [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=1 correct=0 wrong=1 last=FAIL
      evidence: strategy_variants: 1 recorded walk-forward row(s) — row 40: Rs -225.47 / 5 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_relvol [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=5 correct=2 wrong=3 last=FAIL
      evidence: strategy_variants: 5 recorded walk-forward row(s) — row 2: Rs 1.8 / 32 RT -> PASS; row 14: Rs 34.6 / 7 RT -> FAIL; row 31: Rs 1.8 / 32 RT -> PASS; row 39: Rs -17.54 / 118 RT -> FAIL; row 47: Rs -17.54 / 118 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_relvol_125 [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=1 correct=0 wrong=1 last=FAIL
      evidence: strategy_variants: 1 recorded walk-forward row(s) — row 38: Rs -18.35 / 132 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_relvol_175 [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=1 correct=0 wrong=1 last=FAIL
      evidence: strategy_variants: 1 recorded walk-forward row(s) — row 41: Rs -11.65 / 106 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_relvol_adx [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=1 correct=0 wrong=1 last=FAIL
      evidence: strategy_variants: 1 recorded walk-forward row(s) — row 45: Rs -17.54 / 118 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_relvol_adx_gate [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=2 correct=1 wrong=1 last=FAIL
      evidence: strategy_variants: 2 recorded walk-forward row(s) — row 6: Rs 1.8 / 32 RT -> PASS; row 18: Rs 34.6 / 7 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_relvol_band_1_1_5 [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=1 correct=0 wrong=1 last=FAIL
      evidence: strategy_variants: 1 recorded walk-forward row(s) — row 43: Rs -29.02 / 87 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_relvol_skip_ranging [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=2 correct=0 wrong=2 last=FAIL
      evidence: strategy_variants: 2 recorded walk-forward row(s) — row 8: Rs -8.07 / 23 RT -> FAIL; row 20: Rs 45.33 / 6 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_relvol_skip_ranging_adx_gate [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=1 correct=0 wrong=1 last=FAIL
      evidence: strategy_variants: 1 recorded walk-forward row(s) — row 22: Rs 45.33 / 6 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_relvol_skip_ranging_target_2r [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=1 correct=0 wrong=1 last=FAIL
      evidence: strategy_variants: 1 recorded walk-forward row(s) — row 24: Rs 45.33 / 6 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_relvol_skip_ranging_tight_stop [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=1 correct=0 wrong=1 last=FAIL
      evidence: strategy_variants: 1 recorded walk-forward row(s) — row 23: Rs 37.13 / 6 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_relvol_target_2r [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=2 correct=1 wrong=1 last=FAIL
      evidence: strategy_variants: 2 recorded walk-forward row(s) — row 9: Rs 1.8 / 32 RT -> PASS; row 21: Rs 34.6 / 7 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_relvol_tight_stop [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=2 correct=0 wrong=2 last=FAIL
      evidence: strategy_variants: 2 recorded walk-forward row(s) — row 7: Rs -4.06 / 38 RT -> FAIL; row 19: Rs 35.62 / 7 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_skip_ranging [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=4 correct=0 wrong=4 last=FAIL
      evidence: strategy_variants: 4 recorded walk-forward row(s) — row 4: Rs -5.21 / 24 RT -> FAIL; row 16: Rs 20.53 / 6 RT -> FAIL; row 34: Rs -5.21 / 24 RT -> FAIL; row 44: Rs -33.03 / 84 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_target_2r [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=4 correct=0 wrong=4 last=FAIL
      evidence: strategy_variants: 4 recorded walk-forward row(s) — row 5: Rs -0.83 / 36 RT -> FAIL; row 17: Rs 11.46 / 7 RT -> FAIL; row 35: Rs -0.83 / 36 RT -> FAIL; row 46: Rs -19.71 / 138 RT -> FAIL; parent 'vwap_pullback'
  vwap_pullback_tight_stop [strategy] regimes=['trending'] modes=['intraday'] weight=0.5 decisions=4 correct=0 wrong=4 last=FAIL
      evidence: strategy_variants: 4 recorded walk-forward row(s) — row 3: Rs -4.83 / 43 RT -> FAIL; row 15: Rs 16.95 / 8 RT -> FAIL; row 33: Rs -4.83 / 43 RT -> FAIL; row 42: Rs -23.53 / 165 RT -> FAIL; parent 'vwap_pullback'
  critic [critic] regimes=['trending', 'ranging'] modes=['intraday', 'delivery', 'value'] weight=1.0 decisions=0 correct=0 wrong=0 last=None
      evidence: no per-decision outcome records exist yet for the Critic — neutral by necessity (weight 1.0, decisions 0)
  risk [risk] regimes=['trending', 'ranging'] modes=['intraday', 'delivery', 'value'] weight=1.0 decisions=0 correct=0 wrong=0 last=None
      evidence: no per-decision outcome records exist yet for the Risk agent — neutral by necessity (weight 1.0, decisions 0)
  EXCLUDED invented_bb_squeeze_breakout: no recorded walk-forward result in any strategy_variants row (all rows NULL expectancy / 0 round trips) — not seeded
neutral by necessity (no recorded outcomes): fundamentals, technical, market_structure, news_sentiment, bull, bear, graham_value, orb, sma_rsi, critic, risk
```

Post-seed verification on the real DB:

```
specialists: 36
by kind: [('analyst', 4), ('critic', 1), ('debater', 2), ('risk', 1), ('strategy', 28)]
by weight: [(0.5, 25), (1.0, 11)]
total decisions recorded: 52
total correct: 4
total wrong: 48
ir_programs rows: 0 | reflections rows: 0
existing tables unchanged vs backup: trades 0 | strategy_variants 47 | strategies 4 | diagnoses 56

$ python3 -m py_compile db.py pool.py && echo 'py_compile db.py pool.py OK'
py_compile db.py pool.py OK
$ ls -la graph.py agent.py
-rw-rw---- 1 root root 28160 Dec 29 18:56 agent.py
-rw-rw---- 1 root root 77238 Dec 29 18:56 graph.py
```

Schema check (verbatim against the brief):

```
--- specialists
CREATE TABLE specialists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE,
    kind TEXT,
    role TEXT,
    suited_regimes TEXT,
    suited_modes TEXT,
    weight REAL NOT NULL DEFAULT 1.0,
    decisions INTEGER NOT NULL DEFAULT 0,
    correct INTEGER NOT NULL DEFAULT 0,
    wrong INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    last_outcome TEXT,
    created_ts TEXT,
    updated_ts TEXT
)
--- ir_programs
CREATE TABLE ir_programs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_ts TEXT,
    decision_id TEXT,
    symbol TEXT,
    mode TEXT,
    market_state_json TEXT,
    program_json TEXT,
    inputs_json TEXT,
    outputs_json TEXT,
    status TEXT
)
--- reflections
CREATE TABLE reflections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_ts TEXT,
    decision_id TEXT,
    decision_kind TEXT,
    subject TEXT,
    outcome TEXT,
    outcome_detail TEXT,
    what_learned TEXT,
    changes_json TEXT,
    journal_id INTEGER
)
```

## 5. Judgement calls made (for the coordinator — these deviate from a literal reading of the brief)

1. **`vwap_pullback` is NOT neutral.** The brief says track records come from
   `strategies.backtest_json`, but no base strategy has a `strategies`-table row at all.
   `vwap_pullback` does have 5 recorded backtest diagnoses, all FAIL — seeding it neutral
   (decisions 0) would misrepresent a real recorded outcome. It is seeded weight 0.5,
   decisions 5, correct 0, wrong 5, with the diagnoses cited as the evidence source.
   `sma_rsi`, `orb`, `graham_value` have no recorded verdict anywhere, so they are neutral.
2. **Researched strategies have no walk-forward sub-report.** Their `backtest_json` verdicts
   are plain-backtest FAILs with negative aggregate expectancy. Counted as one recorded
   FAIL each (weight 0.5), with the missing walk-forward sub-report stated in the evidence
   and the "provisional" note (12–19 round trips, below the 50-occurrence standard) carried over.
3. **Variant verdicts: one row = one verdict; weight from the latest.** `strategy_variants`
   holds 47 rows for 21 names (repeated innovator runs). Each row with a recorded WF result
   counts as one verdict; PASS = the innovator keep rule (OOS expectancy > 0 AND >= 10 OOS
   round trips); weight follows the latest recorded verdict. All 20 seeded variants end at
   weight 0.5 because every latest run fails — including `vwap_pullback_relvol`, which passed
   twice earlier (+Rs 1.8 / 32 RT) but failed on its latest runs (−Rs 17.54 / 118 RT).
4. **All seeded specialists are status 'active', including the failed ones.** The weight
   carries the evidence; demotion/retirement is a pool-management action for later
   workstreams. Seeding failures as 'demoted' would silently drop them from `get_pool`.
5. **`researched_macd_crossover` and `researched_donchian_breakout` are ["trending"].**
   The brief assigns regimes to momentum / mean-reversion / graham_value only; these two
   are trend-following rules (MACD crossover, 20-day-high breakout), so ["trending"].
6. **Analysts / debaters / Critic / Risk are mode-agnostic**: `suited_modes` lists all three
   modes `["intraday", "delivery", "value"]` rather than an empty list (which would read as
   "suited to no mode").
7. **No `memory`-kind specialist was seeded.** The schema allows kind 'memory' but no
   memory decision-maker exists yet in the codebase (memory.py is retrieval); seeding one
   would invent an agent.

## 6. Remaining limitations

- No specialist currently has weight 1.0 from a recorded PASS — every weight-1.0 row is
  neutral-by-necessity (11 of 36). The pool's only 4 recorded PASS verdicts are all
  `vwap_pullback_relvol`-lineage rows from earlier runs, and all three of those specialists'
  latest verdicts are FAIL.
- `ir_programs` and `reflections` are empty (0 rows) — the tables and helpers exist; the
  other workstreams / coordinator fill them.
- `seed_pool` re-reads the DB each run, so a future innovator run that adds variant rows
  will be picked up (new verdicts counted, weights refreshed) on the next seed. It does
  NOT delete specialists that no longer have a source — a variant name that disappears
  from `strategy_variants` would stay in the pool until explicitly retired.
- The temp test DB is `/tmp/pool_test.db` (contains the test ir_program/reflection rows and
  the orb weight 0.9 test edit); the real `agent.db` was never used for helper testing.
  A pre-task backup of the real DB is at `/tmp/pool_backup_pre_tt_w1.db`.
- `python pool.py` (no `--seed`) lists the pool; `python pool.py --seed` re-seeds in place.

## 7. Reproduce

```bash
cd ~/workspace/lexsi-agent-demo
python3 -c "import db; db.init_db()"          # idempotent schema init
python3 pool.py --seed                        # seed / refresh the pool (idempotent)
python3 pool.py                               # list the active pool
python3 -m py_compile db.py pool.py           # syntax check
```

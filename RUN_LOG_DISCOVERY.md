# RUN_LOG_DISCOVERY — discovery phase verification (30 Dec 2026)

Consolidated log for the discovery phase: Groq reasoner, paper
hypotheses, statistical learning, chart vision, premise review,
expanded data. Per-workstream logs with full terminal output:
`RUN_LOG_DISC_W1.md` (Groq), `RUN_LOG_DISC_W2.md` (papers/hypotheses),
`RUN_LOG_DISC_W3.md` (statlearn), `RUN_LOG_DISC_W4.md` (chart vision),
`RUN_LOG_DISC_W5.md` (premise review + data sources). This file holds
the coordinator's own end-to-end re-verification, run after merging
the five workstreams (CLI patches applied by the coordinator:
`--reasoner groq`, `hypothesise`, `statlearn`, `chart`).

Paper trading only. No API key is stored anywhere in this repo — the
Groq key is read only from the `GROQ_API_KEY` environment variable at
runtime, and no live-key call was made from this environment. The
parent verifies the live Groq call separately.

## I1. Groq reasoner — no-key fallback, end to end (coordinator, 30 Dec 2026 ~01:33 IST)

```
$ python3 agent.py run --mode intraday --symbols TCS.NS --reasoner groq
reasoner: rule-based (fallback: GROQ_API_KEY not set — no API call made)
run 24: pass — intraday run on TCS.NS
steps: 2 | paper trades: 0
  step 1 [perceive_portfolio] perceived
  step 2 [symbol_cycle:TCS.NS] evaluated: HOLD — orb: ORB window closed
  (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend
  (price must be above VWAP and EMA20 above EMA50)
      reason: reasoner: rule-based (fallback: GROQ_API_KEY not set — no API call made)
```

Exit 0. The `--reasoner groq` CLI choice works after the coordinator's
patch (before it, argparse rejected it with exit 2 — expected, not a
code bug). The Groq plumbing itself was verified by workstream 1 with
stubbed HTTP responses (6/6 unit checks: endpoint URL, Bearer header
present with value never printed, body shape model/messages/temperature
0/response_format json_object, fallback-model retry on a simulated 400
model error, both-models-fail → rule fallback, no-key → rule-based and
`llm_complete` → None, `auto` prefers groq then gemini). Full output
in `RUN_LOG_DISC_W1.md`.

## I2. Hypothesise loop — hypothesis 6 refuted (coordinator, 30 Dec 2026 ~01:34 IST)

```
$ python3 agent.py hypothesise --symbols RELIANCE.NS,TCS.NS,INFY.NS
-- one mutate round from the diagnosis --
=== innovator.mutate: researched_bollinger_mean_reversion ===
diagnosis findings: statistical verdict: inconclusive — too few trades
(40 round trips); regime_match=False: required regime (trending) was
present only on 1/3 symbols with a known regime: RELIANCE.NS trending;
TCS.NS ranging; INFY.NS ranging; mismatch: source rules state no cost
assumption; the test charged the full Indian cost model on every leg
baseline (walk-forward): OOS expectancy Rs -286.21 over 9 round trips |
OOS return -0.27% | WFE n/a | hold-out 0.5% (Rs 921.12, 2 RT) | verdict FAIL
-- round 1 --
  researched_bollinger_mean_reversion_adx_gate: OOS Rs -121.47 / 6 RT | FAIL | DISABLED (diagnosis 67)
  researched_bollinger_mean_reversion_relvol: OOS Rs -506.81 / 4 RT | FAIL | DISABLED (diagnosis 68)
  researched_bollinger_mean_reversion_tight_stop: OOS Rs -427.07 / 13 RT | FAIL | DISABLED (diagnosis 69)
  researched_bollinger_mean_reversion_skip_ranging: OOS Rs -36.59 / 2 RT | FAIL | DISABLED (diagnosis 70)
  researched_bollinger_mean_reversion_target_2r: OOS Rs -286.21 / 9 RT | FAIL | DISABLED (diagnosis 71)
mutate summary: 5 variant(s) tested, 0 kept (active), 5 disabled.
reflection: nothing scorable yet
hypothesis 6 recorded as REFUTED (verdict refuted)
hypothesis 6 (1103.4934v1): refuted (status refuted)
  walk-forward FAIL: OOS expectancy Rs -286.21 over 9 round trips | hold-out 0.5% (2 RT)
  mutate round: 5 variant(s), kept none
```

Hypotheses table after this run: 1 proposed (TradingAgents
2412.20138v7), 2 proposed (TradingTeam 2612.23566v1), 3 refuted (Shi &
Zhou time-series momentum 1702.07374v1 — OOS −₹396.93/10 RT, 0 kept of
5 mutations, workstream 2), 4 proposed, 5 proposed, 6 refuted
(1103.4934v1, this run). Workstream 2's full output is in
`RUN_LOG_DISC_W2.md`.

## I3. Statistical learning — self-test re-run (coordinator, 30 Dec 2026 ~01:33 IST)

```
$ .venv/bin/python statlearn.py --self-test
  [PASS] backtest_symbol replay runs (round trips counted)
  [PASS] costs charged when trades happened (total Rs 2838.65)
  [PASS] expectancy is None or a number (never invented)
statlearn self-test: 17 passed, 0 failed
```

scikit-learn 1.10.0 installed and verified in `.venv`. Workstream 3's
real walk-forward result (reproduced by the workstream, not re-run by
the coordinator — the full run is expensive): logreg OOS expectancy
−₹343.49/trade (25 RT, win 12.0%, PF 0.12, Sharpe −2.34, WFE −5.8);
gradient boosting −₹146.34/trade (26 RT, win 30.8%, PF 0.35, Sharpe
−1.50). Both FAIL / DISABLED. Label-shuffle control matches the real
result (logreg shuffled −₹303.96 vs real −₹343.49; GB shuffled
−₹146.95 vs real −₹146.34) — no signal was learned. Registered as
`statlearn_logreg` / `statlearn_gb` (strategy_variants rows 53/54,
specialists disabled, Meta excludes both). Full output in
`RUN_LOG_DISC_W3.md`.

## I4. Chart vision — chart command (coordinator, 30 Dec 2026 ~01:33 IST)

```
$ python3 agent.py chart --symbols TCS.NS
== chart: TCS.NS ==
  image: charts/TCS_NS_2026-12-28.png
  [computed, not seen] TCS.NS, 246 daily bars 2025-12-29 to 2026-12-28,
  last close Rs 2492.40; trend: uptrend (EMA20 above EMA50); EMA20
  Rs 2538.49 vs EMA50 Rs 2485.04; RSI14 46.1; ADX14 17.7; swing structure:
  lower highs + lower lows (downtrend structure); last close sits 15% up
  the 20-day range (Rs 2448.00-2743.00); price +0.60% vs latest daily VWAP
  Rs 2477.60; previous-day pivots P Rs 2480.47 / R1 Rs 2504.03 /
  S1 Rs 2451.33; 5 volume climax(es) (>2x 20d avg) in the last 60d, latest
  2026-11-23 (2.12x); 8 failed 20d breakout(s) in the last 90d
  (4 intraday failure, 4 follow through failure).
  journal entry: 306
```

PNG `charts/TCS_NS_2026-12-28.png` is 158,538 bytes (rendered by
workstream 4; re-rendered identically by this run). matplotlib is now
also installed in the venv (3.11.2) and listed in `requirements.txt`.
Vision path returns `status: "not_connected"` — never exercised, never
claimed. Full output in `RUN_LOG_DISC_W4.md`.

## I5. Premise review + reflection (coordinator, 30 Dec 2026 ~01:33 IST)

```
$ python3 reflection.py --premise-review vwap_pullback
  ...
  "pending_hypothesis_proposals": [],
  "hypotheses_written": [],
  "hypotheses_table": "checked at record time",
  "recorded": false,
  "reflection_id": 7,
  "journal_id": null,
  "already_recorded": true,
  "note": "an identical premise review (same failure fingerprint) is
  already recorded as reflection 7 — not re-recorded; a new review is
  recorded only when new failure evidence arrives"

$ python3 agent.py reflect
  pending: variant:6 — kept ACTIVE (variant 6, OOS +Rs 1.8/trade over
  32 RT), later re-test (variant 18) has just 7 OOS round trips at
  Rs 34.6/trade — below the 10-RT evidence bar, so the keep decision
  is NOT scored on it
  pending: variant:9 — same pattern (7 RT, below the bar)
  pending: debate:136 — no session has opened after 2026-12-30 00:17:43
  for TCS.NS yet (latest bar 2026-12-28 close 2492.4)
  recorded: True
```

Reflection 7 (vwap_pullback premise review, recorded by workstream 5):
5 FAIL diagnoses, `vwap_pullback_relvol` kept ACTIVE then refuted
twice, 43 FAILs across the vwap family, cost share of loss 82.0%,
regime match false on 6/9 symbols. No replacement premise drafted
without an LLM (pending in the reflection row). Full output in
`RUN_LOG_DISC_W5.md`.

## I6. Meta agent + pool re-seed fix (coordinator, 30 Dec 2026 ~01:33 IST)

```
$ python3 agent.py team --symbols TCS.NS --mode intraday
market state (as of 2026-12-30 01:33:42): overall regime ranging
  TCS.NS: regime ranging (ADX 17.7), trend up, ATR 2.73% of price,
  relative volume 0.36x
team (trading: False):
  + fundamentals [analyst] weight 1.0 — always included ...
```

Integration fix 1 (pool.py `seed_pool`): a re-seed re-derived status
`"active"` and regimes `["trending"]` for every variant, which would
have re-activated the explicitly-disabled statlearn specialists.
Verified on a temp copy of `agent.db`: after the fix, a re-seed leaves
`statlearn_gb` / `statlearn_logreg` as `disabled` with
`suited_regimes []`. Real DB confirms the same state.

Integration fix 2 (reflection.py `reflect`): the two early-return
paths (bad `decision_id`, unknown decision kind) now also carry the
`premise_reviews` key, matching the main pass return.

## I7. Data sources — probe re-run (coordinator, 30 Dec 2026 ~01:34 IST)

```
$ python3 -c "import datasources; ..."
probe_yahoo_interval('RELIANCE.NS', '730d', '1h'):
  {'http_status': 200, 'bars': 5067, 'first_date': '2024-01-12',
   'last_date': '2026-12-29', 'usable': True}
probe_yahoo_interval('RELIANCE.NS', '60d', '1m'):
  {'http_status': 422, 'bars': 0,
   'error': '1m data not available ... Only 8 days worth of 1m
   granularity data are allowed to be fetched per request.',
   'usable': False}
probe_yahoo_interval('RELIANCE.NS', '60d', '30m'):
  {'http_status': 200, 'bars': 781, 'first_date': '2026-09-30',
   'last_date': '2026-12-29', 'usable': True}
```

Matches workstream 5 exactly: 1h bars extend the lookback to ~2 years;
the 1m/60d 422 cap is real; Stooq is JS-challenged and NSE is
Akamai-blocked (workstream 5's probes). Full output in
`RUN_LOG_DISC_W5.md`.

## I8. Key-leak check (coordinator, 30 Dec 2026)

```
$ grep -rn "gsk_" --include="*.py" --include="*.md" --include="*.txt" \
    --include="*.json" .
./RUN_LOG_DISC_W2.md:198:- Grep for key values (`sk-…`, `gsk_…`, ...) ...
```

The single hit is a documentation line naming the pattern, not a key
value. No API key value exists anywhere in the repo (no `.env` file
was created by any workstream).

## Summary of the discovery phase (30 Dec 2026)

| Workstream | Built | Real result |
|---|---|---|
| 1 Groq reasoner | `GroqReasoner` (gpt-oss-120b → 20b), `auto` prefers groq, `llm_complete` | Plumbing verified via stubs; no-key fallback run 24 pass; live call pending parent verification |
| 2 Paper hypotheses | `papers.py`, `hypothesise.py`, `hypotheses` table (6 rows) | Hypothesis 3 REFUTED (−₹396.93/10 RT); hypothesis 6 REFUTED (−₹286.21/9 RT); 0 confirmed |
| 3 Statistical learning | `statlearn.py`, sklearn 1.10.0 in `.venv` | Logreg −₹343.49/25 RT FAIL; GB −₹146.34/26 RT FAIL; shuffle control matches — no signal learned |
| 4 Chart vision | `chartvision.py`, `charts/` PNGs, journal integration | TCS.NS chart rendered (158,538 bytes), computed description logged (journal 306); vision not connected |
| 5 Premise review + data | `reflection.premise_review`, `datasources.py` | vwap_pullback premise review recorded (reflection 7); 1h/730d = 5,067 bars usable; Stooq/NSE blocked |

Honest bottom line, unchanged: **no edge has been found anywhere yet**
— not by rules, not by mutation, not by invention, not by paper
hypotheses, not by learned models. The system now reasons with a real
LLM available, reads mechanisms from papers, learns models from data,
sees charts (computed), and questions its own premises — but every
candidate tested so far still fails out-of-sample after Indian costs.

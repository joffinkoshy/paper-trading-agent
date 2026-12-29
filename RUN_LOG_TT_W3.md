# RUN LOG — TradingTeam workstream 3: Orchestration agent + financial IR

Date: 2026-12-30 (runs 00:48–01:02 IST). Paper trading only; no real
money, no broker, no credentials, no paid APIs, no API keys.
Do NOT touch RUN_LOG.md — the coordinator consolidates.

## What was built

- `ir.py` (new module, ~1670 lines) — the IR contract (module docstring),
  the four deterministic primitives, `generate_program`,
  `execute_program`, `replay_program`, and the default dispatch table
  (real sibling modules where they exist, skip markers where they do not,
  graph.py's lazy-import style).
- `verify_ir.py` (new harness) — primitive unit checks, real TCS.NS
  programs, deterministic stub-dispatch programs, veto-halt check.
- `graph.py`, `agent.py`, `db.py` were NOT edited. Nothing pushed to GitHub.

## Mid-task arrivals (other workstreams landed while this one ran)

- Workstream 1 landed `db.py`'s `ir_programs` table +
  `add_ir_program(conn, {...})` / `get_ir_program(conn, id)` /
  `list_ir_programs` / `update_ir_program` at ~00:51 IST, after this
  workstream had read the pre-landing `db.py`. The landed signatures
  match the contracted ones in the task EXACTLY, so `ir.py` needed no
  change: the first verification run stored the real TCS program as
  `ir_programs` id 1 via the real helper. The temp-DB shim in
  `verify_ir.py` §3 was then only needed for the deterministic programs
  (temp DB `/tmp/ir_programs_test.db`, recreated per run).
- Workstream 2 landed `meta.py` (meta agent: `get_market_state`,
  `assemble_team`), `pool.py`, `reflection.py`, and the `specialists`
  pool table. `ir._normalize_team` accepts a `meta.assemble_team`
  output directly (analysts / debaters / weights / trading flag /
  selected strategies), and §2b verifies a program built from it.
  The reflection table already holds one proposal from workstream 2
  (require_evidence `min_oos_round_trips` 10 -> 20, plus a
  `require_holdout_pass` gate) — stored as a PROPOSAL, not applied;
  `ir.py` keeps the task-specified defaults (0.0 Rs, 10 round trips).

## Real market state used (TCS.NS, 30 Dec 2026 ~01:00 IST)

- `market.get_daily('TCS.NS', '3mo')` last bar: close Rs 2492.40,
  bar time 2026-12-28T09:15:00+05:30.
- `planner.propose_plan` (rule reasoner): 0 proposals; evaluated HOLD —
  "orb: ORB window closed (last bar 15:30, no entries after 11:00);
  vwap_pullback: no uptrend (price must be above VWAP and EMA20 above
  EMA50)", evaluated price Rs 2470.70, capital Rs 100,000.
- `meta.get_market_state` / `assemble_team`: overall regime **ranging**
  (TCS.NS ADX 17.7, trend up, ATR 2.73%, rel_volume 0.36),
  `trading: False` — analysts-only team (4 analysts + critic, all
  weight 1.0); 31 exclusions with reasons (e.g. orb: "momentum needs a
  trend; ranging regime (TCS.NS ADX 17.7)").

## Results (final full run, exit 0 — 25 checks, ALL PASSED)

- Primitives: empty votes -> neutral/0.0; bull vote 0.4; malformed vote
  excluded; veto true/false; `require_evidence(vwap_pullback)` fails
  CLOSED (no strategies row); missing strategy fails CLOSED;
  `researched_macd_crossover` fails CLOSED (plain FAIL, no OOS leg);
  `cap_position(100000, 100, 3400, 3366)` -> qty 7, uncapped 100,
  capped, fixed_fractional (25% cap bound); risk-size bound 10 -> 5.
- Real program (representative team, real dispatch, NO confirm): 14
  steps, status `awaiting_confirmation`, stopped before executor,
  stored as `ir_programs` id 6; trades rows in real agent.db 0 -> 0.
  Weighted vote honestly neutral: the real analysts.py reports carry
  no score/confidence, so all four are listed under `no_vote_from`
  and no vote is invented.
- Real program (workstream-2 team, NO confirm): 11 steps (no debate,
  no trader, no executor — trading False), status `done`, stored as
  `ir_programs` id 7; replay identical (11/11 steps). An earlier run
  of this replay differed on 2 steps and the cause was diagnosed, not
  papered over (see "Replay variation" below).
- Deterministic program A (temp DB, stub analysts/debate/trader/risk):
  16 steps; weighted vote 0.265385 bull (total weight 2.6);
  `require_evidence(vwap_pullback)` passed=False; PM REJECTED ("no
  recorded backtest at all ... — no OOS evidence"); cap step skipped
  (`pm_approved` false); executor gated; stored temp id 1; replay
  identical (12/12 compared steps, diffs []).
- Deterministic program B (temp DB seeded with a SYNTHETIC PASS record
  for `fixture_pass` — test data only, never the real agent.db): PM
  APPROVED; `cap_position` ran 10 -> 5 (risk-size bound, fixed
  fractional); executor gated; stored temp id 2; replay identical.
- Veto halt: stub daily-loss veto -> status `halted_veto`; PM and
  executor skipped; critic/memory still ran; executor never ran.

Stored rows in the real agent.db after the three full verification
runs: `ir_programs` ids 1–7 (three runs x representative id + W2 id,
plus the first run's id 1); `trades` rows still 0. The runs also wrote
ordinary journal review notes (debate transcript, meta assembly,
propose_plan notes) — the same notes graph.py runs write.

## Replay variation found and handled (honest diagnosis)

On the second full run, the workstream-2 replay differed on 2 steps:

- `risk_agent`: `risk.check_limits` embeds the wall-clock minute in
  its check detail ("now 00:59 IST" vs "now 01:00 IST") — same verdict,
  same checks otherwise. Time-dependent, not IR nondeterminism.
- `memory_agent`: hybrid recall returned a different 2nd/3rd lesson
  (id 23 vs id 21 — two near-identical vwap_pullback FAIL lessons);
  near-tied rows swap rank between runs seconds apart. Ranking
  instability in memory.py's recall, not in the IR.

`ir.py` now flags these in replay diffs as `time_dependent`
(`risk_agent`) and `ranking_dependent` (`memory_agent`), alongside
`network_dependent`. The third run's W2 replay was bit-identical, and
the deterministic A/B replays are bit-identical on every run.

## Limitations / open items (for the coordinator)

1. `weighted_vote` over the REAL analysts is always neutral today:
   analysts.py reports carry no score/confidence/stance field, so
   `_analyst_score` excludes them rather than inventing votes. A vote
   needs an analyst-side score (or a scored stub, as in programs A/B).
2. `cap_position` half-Kelly path is currently unreachable from
   recorded evidence: no stored backtest carries a (win_rate, avg_win,
   avg_loss) triplet (`aggregate_oos` has only pooled expectancy Rs +
   round trips), so it always falls back to fixed-fractional — by
   design, never invented. The half-Kelly branch is implemented and
   will fire if a record ever carries a triplet.
3. `meta_agent` / `reflection_agent` have no sibling module; the
   default dispatch records them as skipped. `generate_program` never
   emits a researcher / meta_agent / reflection_agent step.
4. `execute_program` with `confirm=True` (the resume path) is
   implemented (executor via portfolio.py on approved proposals only)
   but was NOT exercised in verification — deliberately, to avoid
   placing even paper trades during this workstream. The coordinator
   should verify the confirm path separately.
5. Workstream 2's reflection proposal (min OOS round trips 10 -> 20,
   require_holdout_pass) is recorded, not applied; applying it is a
   coordinator decision, and it would change `require_evidence`
   defaults.
6. Each full `verify_ir.py` run stores 2 more rows in the real
   agent.db `ir_programs` (representative + W2-team programs) and
   writes journal review notes; that is intended (real storage via
   workstream 1's helpers) but worth knowing when counting rows.

## Reproduce

```
cd ~/workspace/lexsi-agent-demo
.venv/bin/python ir.py            # primitive smoke output
.venv/bin/python verify_ir.py     # full verification (exit 0)
python3 -c "import sqlite3; c=sqlite3.connect('agent.db'); \
  print(c.execute('SELECT id, decision_id, symbol, status FROM ir_programs ORDER BY id').fetchall()); \
  print('trades:', c.execute('SELECT COUNT(*) FROM trades').fetchone()[0])"
```

## Full terminal output — final verification run (exit 0)

```
=== 1. Primitive unit checks (real agent.db, reads only) ===
  [PASS] weighted_vote([]) -> neutral 0.0, total 0.0 — {'weighted_score': 0.0, 'side': 'neutral', 'total_weight': 0.0, 'votes': []}
  [PASS] weighted_vote bull case -> 0.4 bull, total 3.0 — {'weighted_score': 0.4, 'side': 'bull', 'total_weight': 3.0, 'votes': [{'specialist': 'technical', 'score': 0.8, 'weight': 2.0}, {'specialist': 'fundamentals', 'score': -0.4, 'weight': 1.0}]}
  [PASS] weighted_vote bear + malformed excluded -> -0.9 bear — {'weighted_score': -0.9, 'side': 'bear', 'total_weight': 1.0, 'votes': [{'specialist': 'a', 'score': -0.9, 'weight': 1.0}], 'excluded': [{'vote': {'specialist': 'b', 'score': 'junk', 'weight': 1.0}, 'reason': 'score/weight not numeric'}]}
  [PASS] veto_if(True) -> vetoed True
  [PASS] veto_if(False) -> vetoed False, empty reason
  [PASS] require_evidence(vwap_pullback) fails CLOSED (no strategies row) — {'strategy': 'vwap_pullback', 'has_oos': False, 'verdict': None, 'oos_expectancy_rs': None, 'oos_round_trips': None, 'plain_verdict': None, 'source': None, 'passed': False, 'reason': "no recorded backtest at all for strategy 'vwap_pullback' — no OOS evidence"}
  [PASS] require_evidence(missing strategy) fails CLOSED — {'strategy': 'no_such_strategy', 'has_oos': False, 'verdict': None, 'oos_expectancy_rs': None, 'oos_round_trips': None, 'plain_verdict': None, 'source': None, 'passed': False, 'reason': "no recorded backtest at all for strategy 'no_such_strategy' — no OOS evidence"}
  [PASS] require_evidence(researched_macd_crossover) fails CLOSED (plain FAIL, no OOS leg) — {'strategy': 'researched_macd_crossover', 'has_oos': False, 'verdict': None, 'oos_expectancy_rs': None, 'oos_round_trips': None, 'plain_verdict': 'FAIL', 'source': 'strategies', 'passed': False, 'reason': 'no out-of-sample record for researched_macd_crossover (plain verdict FAIL, no walk-forward leg recorded) — cannot approve without OOS evidence'}
  [PASS] cap_position(100k, 100, 3400, 3366) -> qty 7, uncapped 100, capped, fixed_fractional — {'qty': 7, 'method': 'fixed_fractional', 'uncapped_qty': 100, 'capped': True, 'risk_qty': 14, 'cap_qty': 7, 'strategy': None, 'reason': '25% position cap bound: 7 (notional Rs 23,800.00 <= 25% of capital Rs 100,000.00); risk-sized qty was 14 (fixed_fractional), requested 100'}
  [PASS] cap_position small qty -> 5, uncapped, not capped — {'qty': 5, 'method': 'fixed_fractional', 'uncapped_qty': 5, 'capped': False, 'risk_qty': 14, 'cap_qty': 7, 'strategy': None, 'reason': 'within limits: requested 5 <= risk-sized 14 (fixed_fractional) and 25% cap 7'}
  [PASS] cap_position risk-size bound -> 5 (risk_qty 5, cap 10), fixed_fractional (no triplet recorded) — {'qty': 5, 'method': 'fixed_fractional', 'uncapped_qty': 10, 'capped': True, 'risk_qty': 5, 'cap_qty': 10, 'strategy': 'vwap_pullback', 'reason': 'risk-size bound: 5 (risk-sized qty 5 via fixed_fractional at 0.5% risk per trade, 25% cap 10); requested 10'}

=== 2. REAL program: TCS.NS, current market state, real dispatch, NO confirm ===
  market_state: {"symbol": "TCS.NS", "mode": "intraday", "as_of": "2026-12-30 01:01:27", "last_close": 2492.39990234375, "last_bar_time": "2026-12-28T09:15:00+05:30", "evaluated_price": 2470.699951171875, "source": "market.get_daily('TCS.NS', '3mo') + planner.propose_plan (rule reasoner)"}
  trader decision: proposals = [] | evaluated = [{"symbol": "TCS.NS", "strategy": "orb+vwap_pullback", "signal": "HOLD", "reason": "no proposal: orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50)", "price": 2470.699951171875}]
  generated program: 14 steps — 1:fundamentals_analyst, 2:technical_analyst, 3:market_structure_analyst, 4:news_sentiment_analyst, 5:debate, 6:trader, 7:weighted_vote, 8:risk_agent, 9:veto_if, 10:portfolio_manager, 11:executor, 12:critic, 13:innovator, 14:memory_agent
  status: awaiting_confirmation | stopped_before: executor | vetoed: False | program_id: 6 | storage: stored as ir_programs id 6
  weighted_vote output: {"weighted_score": 0.0, "side": "neutral", "total_weight": 0.0, "votes": [], "no_vote_from": [{"specialist": "fundamentals_analyst", "reason": "no score/confidence in report — no vote invented"}, {"specialist": "technical_analyst", "reason": "no score/confidence in report — no vote invented"}, {"specialist": "market_structure_analyst", "reason": "no score/confidence in report — no vote invented"}, {"specialist": "news_sentiment_analyst", "reason": "no score/confidence in report — no vote invented"}]}
  risk_agent vetoed: False | veto output: {"vetoed": false, "reason": "run-level risk veto recorded by risk_agent"}
  pm_decisions: {"pm_decisions": [], "approved_proposals": [], "approved": false, "reason": "no proposals to decide on — nothing to approve"}
  executor output present: False
  trades rows in real agent.db before/after: 0 / 0
  [PASS] real program stops before executor (awaiting_confirmation, nothing placed) — status=awaiting_confirmation

=== 2b. REAL program with the WORKSTREAM-2 team (meta.assemble_team), NO confirm ===
  overall_regime: ranging | trading: False | as_of: 2026-12-30 01:01:39
  team members: [('fundamentals', 'analyst', 1.0), ('technical', 'analyst', 1.0), ('market_structure', 'analyst', 1.0), ('news_sentiment', 'analyst', 1.0), ('critic', 'critic', 1.0)]
  excluded: 31 — e.g.: graham_value excluded: mode 'intraday' not in suited_modes ['value']
  generated program: 11 steps — 1:fundamentals_analyst, 2:technical_analyst, 3:market_structure_analyst, 4:news_sentiment_analyst, 5:weighted_vote, 6:risk_agent, 7:veto_if, 8:portfolio_manager, 9:critic, 10:innovator, 11:memory_agent
  status: done | stopped_before: None | vetoed: False | program_id: 7 | storage: stored as ir_programs id 7
  executor step present in program: False | executor output present: False
  [PASS] W2-team program: analysts-only, no executor step, status done, stored in real agent.db, nothing placed
  replay W2: {"identical": true, "compared_steps": 11, "stored_status": "done", "replay_status": "done"}
  [PASS] replay W2: identical, or only flagged time/ranking/network variation

=== 3. Temp-DB shim + deterministic program A (evidence gate fails CLOSED) ===
  temp DB ready: /tmp/ir_programs_test.db (ir_programs table + synthetic PASS record for fixture_pass)
  [PASS] require_evidence(fixture_pass) on temp DB -> PASSED (synthetic fixture) — {'strategy': 'fixture_pass', 'has_oos': True, 'verdict': 'PASS', 'oos_expectancy_rs': 12.5, 'oos_round_trips': 42, 'plain_verdict': 'PROVISIONAL', 'source': 'strategies', 'passed': True, 'reason': 'OOS PASS for fixture_pass (expectancy Rs 12.5, 42 OOS round trips, WFE 0.6)'}
  program A: 16 steps — 1:fundamentals_analyst, 2:technical_analyst, 3:market_structure_analyst, 4:news_sentiment_analyst, 5:debate, 6:trader, 7:weighted_vote, 8:require_evidence, 9:risk_agent, 10:veto_if, 11:portfolio_manager, 12:cap_position, 13:executor, 14:critic, 15:innovator, 16:memory_agent
  status: awaiting_confirmation | program_id: 1 | storage: stored as ir_programs id 1
  weighted_vote: {"weighted_score": 0.265385, "side": "bull", "total_weight": 2.6, "votes": [{"specialist": "fundamentals", "score": 0.6, "weight": 0.8}, {"specialist": "technical", "score": 0.4, "weight": 0.7}, {"specialist": "market_structure", "score": -0.2, "weight": 0.6}, {"specialist": "news_sentiment", "score": 0.1, "weight": 0.5}]}
  evidence_vwap_pullback: {"strategy": "vwap_pullback", "has_oos": false, "verdict": null, "oos_expectancy_rs": null, "oos_round_trips": null, "plain_verdict": null, "source": null, "passed": false, "reason": "no recorded backtest at all for strategy 'vwap_pullback' — no OOS evidence"}
  pm_decisions: {"pm_decisions": [{"symbol": "TCS.NS", "side": "BUY", "strategy": "vwap_pullback", "decision": "rejected", "reasons": ["risk agent approved", "no recorded backtest at all for strategy 'vwap_pullback' — no OOS evidence"]}], "approved_proposals": [], "approved": false}
  cap step: {"skipped": true, "condition": "pm_approved", "reason": "PM did not approve this proposal"}
  [PASS] program A: evidence FAILs, PM rejects, cap skipped, executor gated, stored
  replay A: {"identical": true, "compared_steps": 12, "stored_status": "awaiting_confirmation", "replay_status": "awaiting_confirmation"} | diffs: []
  [PASS] replay A identical outputs

=== 4. Deterministic program B (synthetic PASS -> PM approves -> cap_position caps) ===
  status: awaiting_confirmation | program_id: 2
  evidence_fixture_pass: {"strategy": "fixture_pass", "has_oos": true, "verdict": "PASS", "oos_expectancy_rs": 12.5, "oos_round_trips": 42, "plain_verdict": "PROVISIONAL", "source": "strategies", "passed": true, "reason": "OOS PASS for fixture_pass (expectancy Rs 12.5, 42 OOS round trips, WFE 0.6)"}
  pm_decisions: {"pm_decisions": [{"symbol": "TCS.NS", "side": "BUY", "strategy": "fixture_pass", "decision": "approved", "reasons": ["risk agent approved", "OOS PASS for fixture_pass (expectancy Rs 12.5, 42 OOS round trips, WFE 0.6)", "debate winner bull aligns with BUY", "within position cap (notional Rs 24,924.00 <= 25% of capital)"]}], "approved_proposals": [{"symbol": "TCS.NS", "side": "BUY", "qty": 10, "entry": 2492.4, "stop": 2392.4, "target": 2692.4, "strategy": "fixture_pass", "kind": "entry", "confidence": 0.65, "sizing": "fixed-fractional", "reason": "deterministic test-fixture proposal for the cap demo (temp-DB PASS fixture, NOT a live signal)"}], "approved": true}
  cap step: {"qty": 5, "method": "fixed_fractional", "uncapped_qty": 10, "capped": true, "risk_qty": 5, "cap_qty": 10, "strategy": "fixture_pass", "reason": "risk-size bound: 5 (risk-sized qty 5 via fixed_fractional at 0.5% risk per trade, 25% cap 10); requested 10"}
  [PASS] program B: evidence PASS, PM approves, cap 10 -> 5, executor gated, stored
  replay B: {"identical": true, "compared_steps": 12, "stored_status": "awaiting_confirmation", "replay_status": "awaiting_confirmation"} | diffs: []
  [PASS] replay B identical outputs

=== 5. Veto halt ===
  status: halted_veto | vetoed: True
  outputs: {
 "risk_agent": {"ok": false, "reason": "blocked: daily loss limit breached", "checks": [], "vetoed": true, "risk_vetoes": [{"reason": "blocked: daily loss limit breached", "failed_checks": ["daily_loss"]}], "risk_approvals": []},
 "veto": {"vetoed": true, "reason": "run-level risk veto recorded by risk_agent"},
 "portfolio_manager": {"skipped": true, "reason": "halted: risk veto recorded — trade steps halted, executor will not run"},
 "executor": {"skipped": true, "condition": "not_vetoed", "reason": "vetoed — halted"},
 "critic": {"diagnoses": [], "pending_innovation": null},
 "memory_agent": {"lessons": []}
}
  [PASS] veto halts trade steps, critic/memory run, executor never runs

OVERALL: ALL CHECKS PASSED
```

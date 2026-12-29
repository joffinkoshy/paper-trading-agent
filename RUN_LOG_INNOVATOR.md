# RUN_LOG_INNOVATOR.md — TradingAgents-style layer + Strategy Designer (v5)

Paper trading only. Real terminal outputs, appended by the coordinator
(30 Dec 2026, ~00:15–00:35 IST). Nothing pushed to GitHub.

## What was built

- `analysts.py` (new): fundamentals, technical, market-structure,
  news/sentiment analysts; `analyze_symbol` / `analyze_all`.
- `debate.py` (new): bull vs bear, 2 rounds, cites concrete numbers,
  transcript journalled (kind `review`).
- `innovator.py` (new): `mutate` / `discover_conditions` / `invent`;
  `strategy_variants` table in `db.py`; `register_strategy` in
  `strategies.py` (runtime only).
- `backtest.py`: now supplies `ctx["adx14"]` (causal, from the fetched
  bars) so the ADX regime gate actually fires; per-symbol results
  report `adx14_source`, `adx14_final`, `adx_gate_holds`.
- `diagnosis.py` (coordinator fix): the stale "the backtest never
  supplies adx14" text replaced — the source comparison now reads the
  recorded `adx_gate_holds` and reports gate-applied / never-fired /
  not-recorded accordingly.
- `graph.py`: supervisor → researcher → 4 parallel analysts → debate →
  trader (proposal only, `planner.propose_plan`) → risk_agent →
  portfolio_manager → [interrupt checkpoint] → executor (approved
  proposals only) → critic → [innovator, max 3 rounds] → memory_agent.
- `agent.py`: new `analyze`, `innovate`, `design` subcommands; `multi`
  gains the new flow; `--confirm` semantics unchanged.
- `docs/ARCHITECTURE.md` §9 (TradingAgents-style layer) and README.md
  updated.

## Coordinator verification — analyze (TCS.NS, 30 Dec 2026 ~00:25 IST, exit 0)

`python3 agent.py analyze --symbols TCS.NS` — reproduces W1 exactly:
fundamentals P/E on 3y avg EPS 18.7, margin of safety −24.5%, EPS
+168.4% over 12y; technical EMA20 2538.49 > EMA50 2485.04, RSI14 46.1,
MACD 2.07 vs signal 23.45, ADX14 17.7 (range); market structure avg
daily range 2.46%, rel. volume 0.36x, ATR14 2.73%, point of control
~Rs 2494 (38.22% of 60d volume); news 8 DuckDuckGo results, 0
positive / 1 negative keyword hits. Debate: **bear wins 17 vs 6**.

## Coordinator verification — multi (TCS.NS intraday, exit 0)

`.venv/bin/python agent.py multi --mode intraday --symbols TCS.NS`
— supervisor → researcher (DuckDuckGo FAILED, recorded) → 4 parallel
analysts → debate **bear 16 vs 6** (one fewer bear fact than `analyze`
because the news search failed with HTTP 202 this run — DuckDuckGo is
intermittent) → trader **0 proposals** ("ORB window closed; vwap:
no uptrend") → risk limits ok (session-clock time note, not a veto)
→ portfolio manager: nothing to decide → executor skipped → critic
(nothing to diagnose) → memory (3 lessons recalled). Status done,
8 steps, 0 trades. `--confirm` run identical (no checkpoint to
resume, 0 trades).

## Coordinator verification — innovate (vwap_pullback, 3 symbols, rounds 1, exit 0)

`.venv/bin/python agent.py innovate --strategy vwap_pullback --rounds 1
--symbols RELIANCE.NS,TCS.NS,INFY.NS` — reproduces W2's numbers exactly:
- Baseline WF: FAIL, OOS expectancy **−₹0.83 over 36 RT**, hold-out
  −0.20% (Rs −100.07, 6 RT). Diagnosis (fresh): costs explain ~49.4%
  of the loss (Rs 296.12); regime trending on 1/3 symbols; the ADX
  mismatch line is GONE from the diagnosis (the fix works — the
  remaining mismatches are no-cost-assumption in source, 60d window
  clamp, falling prices).
- Round 1 variants:
  - `vwap_pullback_adx_gate`: −₹0.83 / 36 RT, FAIL, DISABLED
  - `vwap_pullback_relvol` (≥1.5x 20-bar avg volume): **+₹1.80 / 32 RT**,
    FAIL verdict, **ACTIVE** (diagnosis 40)
  - `vwap_pullback_tight_stop`: −₹4.83 / 43 RT, FAIL, DISABLED
  - `vwap_pullback_skip_ranging` (ADX ≥ 25): −₹5.21 / 24 RT, FAIL, DISABLED
  - `vwap_pullback_target_2r`: −₹0.83 / 36 RT, FAIL, DISABLED (no-op:
    parent already targets 2R)
- ADX-gate proof (W2, re-verified in code): `vwap_pullback` on TCS 5m
  bars → `adx14_final=34.38, adx_gate_holds=1038`; orb → 1267 holds.

## Coordinator verification — design / invent (exit 0)

`.venv/bin/python agent.py design --invent --hypothesis "trend plus
volume confirmation"` — reproduces W2 exactly, 3 inventions, 0 kept:
- `invented_vwap_vol_spike`: −₹28.90 / 46 RT, FAIL, DISABLED
- `invented_macd_hist_rsi_adx`: −₹523.43 / 1 RT, FAIL, DISABLED
- `invented_bb_squeeze_breakout`: no expectancy / 0 RT, FAIL, DISABLED
  (needs 120 bars history; daily WF OOS segments are only 90 bars, so
  it can never trade OOS as configured — not re-tuned).

## Condition discovery (W2, vwap_pullback, plain replay, baseline −₹23.22 / 85 RT)

Only supported condition: **relvol 1.0–1.5x → +₹16.68 / 46 RT**
(mean +0.26%). All other bands negative: ADX 20–25 −₹15.37/49,
ADX ≥25 −₹23.82/55, relvol ≥1.5x −₹36.71/73, ATR% bands −₹13 to −₹40.
Note the tension: plain-replay relvol ≥1.5x loses while the WF relvol
variant (same filter, OOS segments, half-Kelly OOS sizing) is +₹1.80 —
different samples/sizing; the volume signal is fragile.

## Caveats the coordinator flags (not hidden)

1. **"ACTIVE" ≠ PASS.** `vwap_pullback_relvol` is kept per the specified
   rule (OOS expectancy > 0, ≥10 RT) but its WF verdict is still FAIL
   and its hold-out does NOT confirm it (−₹100.07). The PM will still
   reject it (it requires an OOS PASS). Whether "active" should also
   require hold-out confirmation / WFE is an open decision.
2. **W3's innovate run differs from W2's and mine** (baseline +₹11.46
   over 7 RT, 0 kept): it ran on fewer symbols/bars, so the sample was
   tiny. Same code, different fetched window — run-to-run variation
   from live Yahoo fetches is real; numbers above are the 3-symbol
   runs, reproduced exactly twice.
3. **Round 2+ selection uses OOS** (documented in innovator.py): stacked
   variants' OOS is no longer untouched; only the hold-out stays
   untouched — and it confirmed none of the variants.
4. **No live proposal has ever fired** (all runs out of market hours);
   the checkpoint/executor path is proven only via temp-DB graph test.
   PM can never approve orb/vwap_pullback today: neither has a stored
   OOS PASS row (only the 4 researched strategies do, all plain FAIL).
5. **Bear debate score is inflated** by 4 generic researched-strategy
   expectancies (not TCS-specific, not OOS). Without them: 13 vs 6 —
   bear still wins.
6. **News is intermittent**: DuckDuckGo succeeded for TCS (8 results)
   in one run and failed with HTTP 202 in another; RELIANCE failed.
   Fallback is price-derived sentiment only, labelled as such.
7. **BB squeeze 0 RT is partly a harness artefact** (min_bars 120 vs
   90-bar OOS segments). Intraday ADX remains a regime proxy
   (concatenated 5-min bars), labelled as such.
8. `strategy_variants` now holds 35 rows (W2 12 + W3 runs + coordinator
   runs); variant rows are runtime-registered only — a fresh process
   must re-register from stored `rules_json` before backtesting by name.

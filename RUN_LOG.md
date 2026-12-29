# RUN_LOG — real terminal output, 29 Dec 2026

Commands run (from `~/workspace/lexsi-agent-demo`):
- `python3 agent.py` (first run — fresh portfolio)
- `python3 agent.py` (second run — verifies recall + holding behaviour)
- `python3 backtest.py`

## 1. First agent run — `python3 agent.py`

```
[observe] cash ₹100,000.00 | holdings: none
[plan] RELIANCE.NS @ ₹1,221.00 | SMA20 1281.02 SMA50 1286.54 RSI 28.7 | signal SELL (SMA20 below SMA50) -> HOLD: no position, no buy signal
[plan] TCS.NS @ ₹2,470.70 | SMA20 2568.06 SMA50 2512.08 RSI 44.1 | signal BUY (SMA20 above SMA50 and RSI below 70) -> BUY: buy 10 shares (within position cap)
[trade] BUY 10 TCS.NS @ ₹2,470.70
[plan] INFY.NS @ ₹1,088.50 | SMA20 1153.55 SMA50 1148.91 RSI 39.8 | signal BUY (SMA20 above SMA50 and RSI below 70) -> BUY: buy 17 shares (within position cap)
[trade] BUY 17 INFY.NS @ ₹1,088.50
[summary] portfolio value ₹100,000.00 (cash ₹56,788.50, holdings {'TCS.NS': 10, 'INFY.NS': 17})
[memory] episode recorded; total trades so far: 2
```

## 2. Second agent run — `python3 agent.py` (recall check)

```
[observe] cash ₹56,788.50 | holdings: {'TCS.NS': 10, 'INFY.NS': 17}
[recall] RELIANCE.NS: last run 2026-12-29 16:10, portfolio was ₹100,000.00
[plan] RELIANCE.NS @ ₹1,221.00 | SMA20 1281.02 SMA50 1286.54 RSI 28.7 | signal SELL (SMA20 below SMA50) -> HOLD: no position, no buy signal
[recall] TCS.NS: last run 2026-12-29 16:10, portfolio was ₹100,000.00
[plan] TCS.NS @ ₹2,470.70 | SMA20 2568.06 SMA50 2512.08 RSI 44.1 | signal BUY (SMA20 above SMA50 and RSI below 70) -> HOLD: holding 10 shares @ avg 2470.70
[recall] INFY.NS: last run 2026-12-29 16:10, portfolio was ₹100,000.00
[plan] INFY.NS @ ₹1,088.50 | SMA20 1153.55 SMA50 1148.91 RSI 39.8 | signal BUY (SMA20 above SMA50 and RSI below 70) -> HOLD: holding 17 shares @ avg 1088.50
[summary] portfolio value ₹100,000.00 (cash ₹56,788.50, holdings {'TCS.NS': 10, 'INFY.NS': 17})
[memory] episode recorded; total trades so far: 2
```

Recall works (each symbol printed a `[recall]` line from the first run), and
the agent correctly held existing positions instead of re-buying.

One bug found and fixed during verification: the position-size check was
initially computed on a per-symbol price dict, understating total portfolio
value when other holdings existed. Fixed in `agent.py` (full price dict is
now passed to `evaluate_symbol`); the fix did not change the first run's
trades because the true cap was still respected.

## 3. Backtest — `python3 backtest.py` (exit code 0)

```
RELIANCE.NS (2026-03-11 → 2026-12-29)
  strategy return: -4.85%  |  buy-and-hold: -12.17%
  trades: 10 (5 round trips)  |  win rate: 0.0%
  max drawdown: strategy 4.85%  |  buy-and-hold 20.88%
  final value on ₹1,00,000: ₹95,151.20

TCS.NS (2026-03-11 → 2026-12-29)
  strategy return: -1.79%  |  buy-and-hold: +0.24%
  trades: 5 (2 round trips)  |  win rate: 0.0%
  max drawdown: strategy 3.59%  |  buy-and-hold 24.05%
  final value on ₹1,00,000: ₹98,208.20

INFY.NS (2026-03-11 → 2026-12-29)
  strategy return: -4.13%  |  buy-and-hold: -14.71%
  trades: 5 (2 round trips)  |  win rate: 50.0%
  max drawdown: strategy 4.55%  |  buy-and-hold 26.81%
  final value on ₹1,00,000: ₹95,867.50

=== PASS / FAIL ===
  [PASS] backtest completed for all symbols
  [PASS] at least one trade overall
  [PASS] strategy drawdown < buy-and-hold drawdown on >= half the symbols
OVERALL: PASS
```

Honest reading: the harness passes its stated criteria, but the strategy
lost money on all three symbols in this period. It lost less than
buy-and-hold on RELIANCE and INFY and cut drawdowns sharply (3.6–4.9% vs
20.9–26.8%), which is what the risk controls are for — but it is not a
profitable strategy, and the README says so.

---

# v2 verification — 29 Dec 2026 (evening, market closed)

v2 rebuilt the demo into a full agent per `docs/ARCHITECTURE.md`. All commands
below were run by the coordinator from `~/workspace/lexsi-agent-demo` against
the live modules and the shared `agent.db`. Market was closed, so live runs
correctly evaluated to HOLD by rule (ORB window closed / ADX gate / no
fundamentals) — the buy path itself was verified separately through
`Portfolio` (see §7).

## 4. `python3 agent.py run --mode intraday --symbols RELIANCE.NS,TCS.NS,INFY.NS` (run 4, exit 0)

```
run 4: pass — intraday run on RELIANCE.NS, TCS.NS, INFY.NS
steps: 4 | paper trades: 0
  step 1 [perceive_portfolio] perceived
  step 2 [symbol_cycle:RELIANCE.NS] evaluated: HOLD — orb: ADX(14) 17.4 < 20 — range regime, no trend setups (study sec. 2.2); vwap_pullback: ADX(14) 17.4 < 20 — range regime, no trend setups (study sec. 2.2)
      reason: lesson check: 0 applicable lesson(s) recalled; critique: no known-error match
  step 3 [symbol_cycle:TCS.NS] evaluated: HOLD — orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50)
  step 4 [symbol_cycle:INFY.NS] evaluated: HOLD — orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: VWAP bounce on weak/missing volume — rejected
reflection: Run 4 passed its goal criteria: 3/3 symbol(s) evaluated, 0 paper trade(s), no stop condition fired.
```

## 5. `python3 agent.py run --mode value --symbols TCS.NS` (run 5, exit 0)

```
run 5: pass — value run on TCS.NS
steps: 2 | paper trades: 0
  step 2 [symbol_cycle:TCS.NS] evaluated: HOLD — no Graham test could be evaluated — fundamentals missing
reflection: Run 5 passed its goal criteria: 1/1 symbol(s) evaluated, 0 paper trade(s), no stop condition fired.
```

Value mode honestly holds when fundamentals are unavailable: Yahoo's
quote/quoteSummary endpoints return HTTP 401 from this environment (verified
with two user-agents). No fundamentals are invented.

## 6. `python3 agent.py backtest --all --days 270` (exit 0)

```
=== backtest: graham_value (mode: value) ===
[ERROR] RELIANCE.NS: fundamentals fetch(RELIANCE.NS) failed: 401 Client Error: Unauthorized for url: https://query1.finance.yahoo.com/v7/finance/quote?symbols=RELIANCE.NS
[ERROR] TCS.NS: fundamentals fetch(TCS.NS) failed: 401 Client Error: Unauthorized for url: https://query1.finance.yahoo.com/v7/finance/quote?symbols=TCS.NS
[ERROR] INFY.NS: fundamentals fetch(INFY.NS) failed: 401 Client Error: Unauthorized for url: https://query1.finance.yahoo.com/v7/finance/quote?symbols=INFY.NS
VERDICT: SCREEN ONLY — no return / win-rate / drawdown is claimed.

=== backtest: orb (mode: intraday) ===
window: 60d, interval 5m — intraday bars limited to ~60 days by the free Yahoo API
RELIANCE.NS (2026-09-30 → 2026-12-29, 4443 bars)
  strategy return: -0.68%  |  buy-and-hold: +2.57%
  trades: 32 (16 round trips)  |  win rate: 50.0%
  max drawdown: strategy 1.45%  |  buy-and-hold 13.31%
  expectancy/trade after costs: Rs -42.63 (-0.085R)  |  final value on Rs 1,00,000: Rs 99,317.88
TCS.NS (2026-09-30 → 2026-12-29, 4436 bars)
  strategy return: -1.49%  |  buy-and-hold: +18.64%
  trades: 12 (6 round trips)  |  win rate: 16.7%
  max drawdown: strategy 1.57%  |  buy-and-hold 10.57%
  expectancy/trade after costs: Rs -248.46 (-0.5R)  |  final value on Rs 1,00,000: Rs 98,509.23
INFY.NS (2026-09-30 → 2026-12-29, 4437 bars)
  strategy return: -1.16%  |  buy-and-hold: +8.38%
  trades: 12 (6 round trips)  |  win rate: 16.7%
  max drawdown: strategy 1.35%  |  buy-and-hold 14.48%
  expectancy/trade after costs: Rs -193.33 (-0.388R)  |  final value on Rs 1,00,000: Rs 98,840.00
aggregate: strategy -1.11% vs buy-and-hold +9.86% | round trips 28 | expectancy/trade Rs -119.03 | max DD 1.57%
VERDICT: FAIL — DISABLED: negative after-cost expectancy. NOTE: only 28 round trips — below the 50-occurrence standard; verdict provisional.

=== backtest: sma_rsi (mode: delivery) ===
window: 270d, interval 1d — as requested; benchmark: Nifty 50 (^NSEI)
RELIANCE.NS (2025-12-29 → 2026-12-29, 247 bars)
  strategy return: -1.22%  |  buy-and-hold: -21.00%  |  Nifty 50: 10.04%
  trades: 10 (5 round trips)  |  win rate: 0.0%
  max drawdown: strategy 1.22%  |  buy-and-hold 27.28%
  expectancy/trade after costs: Rs -244.24 (-0.491R)  |  final value on Rs 1,00,000: Rs 98,778.78
TCS.NS (2025-12-29 → 2026-12-29, 247 bars)
  strategy return: -0.43%  |  buy-and-hold: -24.01%  |  Nifty 50: 10.04%
  trades: 5 (2 round trips)  |  win rate: 0.0%
  max drawdown: strategy 0.78%  |  buy-and-hold 39.84%
  expectancy/trade after costs: Rs -186.18 (-0.373R)  |  final value on Rs 1,00,000: Rs 99,566.81
  open position at end (marked, not sold): {'shares': 2, 'avg_cost': 2496.9}
INFY.NS (2025-12-29 → 2026-12-29, 247 bars)
  strategy return: -0.82%  |  buy-and-hold: -33.82%  |  Nifty 50: 10.04%
  trades: 5 (2 round trips)  |  win rate: 0.0%
  max drawdown: strategy 0.91%  |  buy-and-hold 41.69%
  expectancy/trade after costs: Rs -261.4 (-0.523R)  |  final value on Rs 1,00,000: Rs 99,177.53
  open position at end (marked, not sold): {'shares': 5, 'avg_cost': 1146.5}
aggregate: strategy -0.82% vs buy-and-hold -26.28% vs Nifty +10.04% | round trips 9 | expectancy/trade Rs -235.15 | max DD 1.22%
VERDICT: FAIL — DISABLED: negative after-cost expectancy. NOTE: only 9 round trips — below the 50-occurrence standard; verdict provisional.

=== backtest: vwap_pullback (mode: intraday) ===
window: 60d, interval 5m — intraday bars limited to ~60 days by the free Yahoo API
RELIANCE.NS (2026-09-30 → 2026-12-29, 4443 bars)
  strategy return: -2.40%  |  buy-and-hold: +2.57%
  trades: 116 (58 round trips)  |  win rate: 31.0%
  max drawdown: strategy 2.49%  |  buy-and-hold 13.31%
  expectancy/trade after costs: Rs -41.4 (-0.084R)  |  final value on Rs 1,00,000: Rs 97,598.54
TCS.NS (2026-09-30 → 2026-12-29, 4436 bars)
  strategy return: -0.54%  |  buy-and-hold: +18.64%
  trades: 62 (31 round trips)  |  win rate: 41.9%
  max drawdown: strategy 0.77%  |  buy-and-hold 10.57%
  expectancy/trade after costs: Rs -17.52 (-0.035R)  |  final value on Rs 1,00,000: Rs 99,457.03
INFY.NS (2026-09-30 → 2026-12-29, 4437 bars)
  strategy return: -0.74%  |  buy-and-hold: +8.38%
  trades: 84 (42 round trips)  |  win rate: 38.1%
  max drawdown: strategy 1.19%  |  buy-and-hold 14.48%
  expectancy/trade after costs: Rs -17.72 (-0.035R)  |  final value on Rs 1,00,000: Rs 99,255.87
aggregate: strategy -1.23% vs buy-and-hold +9.86% | round trips 131 | expectancy/trade Rs -28.16 | max DD 2.49%
VERDICT: FAIL — DISABLED: negative after-cost expectancy.
```

Honest reading: every return-tested setup has negative after-cost expectancy
and is disabled by the harness's own rule. vwap_pullback is closest to
viable (131 occurrences, above the 50-occurrence standard, only −0.035R to
−0.084R per trade — roughly break-even gross, costs eat it). sma_rsi won 0
of 9 round trips but crushed buy-and-hold on drawdown (∼1% vs 27–42%) in a
down year for these names, while Nifty 50 returned +10.04% — the Malkiel
check says the index wins.

## 7. Buy-path check (Portfolio, throwaway DB — market closed, so the live runs made no trades)

```
buy 8 TCS @3000 → partial sell 3 @3200 → close 5 @3100
cash conserved exactly: ₹100,000 → ₹100,990.23 (starting + ₹990.23 realised after-cost P&L)
duplicate fill, oversell, and cap violations all refused
buy 1 TCS.NS @ ₹2,470.70 then sell @ ₹2,500 → realised ₹29.30, ₹5.95 after costs, cash ₹1,00,005.95
```

## 8. `python3 agent.py journal --days 7` / `recall --symbol TCS.NS` / `report` (exit 0)

```
Trade journal — last 7 day(s) (to 2026-12-29 23:08:27 IST)
Entries: 37 — By kind: signal=9, rejection=6, review=22
Rejections include 5 ORB research sources fetched but not encodable and 1 Investopedia HTTP 402.

recall for TCS.NS:
episodes (5): run 5 (value, HOLD — fundamentals missing), run 4, run 3, run 2, run 1 — all retrieved with scores
lessons (0): none recorded

=== paper portfolio (simulated, no real money) ===
cash: Rs 100,000.00 (starting Rs 100,000.00) | holdings: none | total value: Rs 100,000.00
open trades: 0 | closed trades: 0
=== recent lessons (mistake log) ===
  none recorded
```

## 9. Learning demo — memory/learning influencing a decision (temp copy of agent.db, 29 Dec 2026)

A lesson was seeded exactly as `learning.review_run` would write it after
losing trades, then the planner's pre-execution critique was run against it:

```
lesson id: 1 — TCS.NS / orb: 'ORB breakout re-entry after a failed breakout lost money twice'
  change: 'Do not re-enter an ORB breakout on the same symbol on the same day after one failed breakout'
lessons_for TCS.NS/orb: [lesson 1, applied_count 0]
critique of matching plan 'buy ORB breakout re-entry on TCS.NS':
  [{'lesson': {...}, 'matched_keywords': ['breakout', 'entry', 'orb']}]
critique of unrelated plan 'buy VWAP pullback on INFY.NS': []
mark_applied: True
lessons_for after apply: [lesson 1, applied_count 1, last_applied_ts 2026-12-29 23:08:37]
```

The planner calls this critique before acting and revises a flagged BUY to
HOLD (demonstrated in the planner build). The live DB has 0 lessons only
because no losing trade has occurred in a live run yet — every live run so
far evaluated to HOLD.

## 10. `python3 agent.py research --query "Donchian channel breakout strategy rules"` (exit 0)

```
strategy research: 'Donchian channel breakout strategy rules'
  StrategyReport(name='researched_donchian_breakout',
    source_url='https://www.skyriss.com/guides/donchian-channel-strategy',
    source_title='Donchian Channel Strategy: Breakout Rules and Example')
  rules: BUY when the close breaks above the highest high of the previous 20 days;
         SELL when the close falls below the lowest low of the previous 10 days;
         stop 2x ATR(14), 2R take-profit target
  backtest (270d daily, RELIANCE/TCS/INFY): aggregate -1.30% vs buy-and-hold -26.28% vs Nifty +10.04%
  round trips 12 | expectancy/trade Rs -325.17 after costs | max DD 2.32%
  verdict='FAIL', status='disabled'
  attempts: therighttrader.com — blocked/unusable: HTTP 403 (recorded, skipped);
            skyriss.com — encoded as researched_donchian_breakout
```

Earlier research runs (same pipeline) delivered three more real strategies,
all FAIL/disabled: `researched_macd_crossover` (daytradingtoolkit.com,
−0.89% agg, −₹141.14/trade, 19 RT), `researched_rsi_mean_reversion`
(aiquantguide.com, −0.44% agg, −₹77.33/trade, 16 RT),
`researched_bollinger_mean_reversion` (tradingcompendium.com, −1.02% agg,
−₹170.84/trade, 18 RT). Investopedia returned HTTP 402 and was skipped.

## 11. `python3 agent.py learn --run 4` (exit 0)

```
post-trade review of run 4: 0 lesson(s) written
  (no failures in this run's rows — a clean run writes no lessons)
```

## 12. Data verification (29 Dec 2026)

Daily bars: 247 bars per symbol, 2025-12-29 → 2026-12-29. Intraday 5m: 376
bars (22–29 Dec); 15m: 126 bars. Last closes: RELIANCE ₹1,221.00, TCS
₹2,470.70, INFY ₹1,088.50. Indicators on real data: RELIANCE ADX 36.9
(trend), RSI 28.7; TCS ADX 17.2 (range), RSI 44.1; INFY ADX 17.9 (range),
RSI 39.8. Screener: all three symbols `data_unavailable` (Yahoo
fundamentals 401) — recorded, not worked around.

---

# v3 integration verification — 29 Dec 2026 ~23:42 IST (coordinator re-run)

All four v3 workstreams integrated; per-workstream full logs in
RUN_LOG_LLM.md, RUN_LOG_WF.md, RUN_LOG_FUND.md, RUN_LOG_MEM.md.
Commands below were re-run by the coordinator against live Yahoo data.

## 1. metrics self-test + intraday run (rule-based default)
```
$ python3 metrics.py
metrics self-test: 31 passed, 0 failed
$ python3 agent.py run --mode intraday --symbols TCS.NS
      reason: reasoner: rule-based
      reason: setup: orb+vwap_pullback -> signal HOLD (orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50))
reflection: Run 13 passed its goal criteria: 1/1 symbol(s) evaluated, 0 paper trade(s), no stop condition fired.
```

## 2. mock LLM reasoner + value mode (Screener.in fundamentals)
```
$ python3 agent.py run --mode intraday --symbols TCS.NS --reasoner mock
      reason: reasoner: mock
      reason: mock LLM: no signal strong enough to trade (canned)
      reason: decision: HOLD — mock LLM: canned response for plumbing test — no trade
reflection: Run 14 passed its goal criteria: 1/1 symbol(s) evaluated, 0 paper trade(s), no stop condition fired.
$ python3 agent.py run --mode value --symbols RELIANCE.NS,TCS.NS,INFY.NS
      reason: decision: HOLD — Graham value: screen only 3/6 passed (need 6); margin of safety -24% < required 25%
  step 4 [symbol_cycle:INFY.NS] evaluated: HOLD — Graham value: screen only 3/6 passed (need 6); margin of safety -9% < required 25%
reflection: Run 15 passed its goal criteria: 3/3 symbol(s) evaluated, 0 paper trade(s), no stop condition fired.
```
Value mode now genuinely evaluates (Screener.in): RELIANCE margin −50%, TCS −24%, INFY −9%.

## 3. reindex + recall + plain backtest (metrics)
```
$ python3 agent.py reindex
embeddings backend: tfidf (model tfidf, dim 162)
indexed: 0 lesson(s), 55 episode(s)
$ python3 agent.py recall --symbol TCS.NS
episodes (5): run 15 ... score 0.78; run 11 ... 0.777; run 10 ... 0.777; run 5 ... 0.776; run 2 ... 0.775
lessons (0): none recorded
$ python3 agent.py backtest --strategy sma_rsi --days 270
aggregate: strategy -0.82% vs buy-and-hold -26.28% vs Nifty +10.04% | round trips 9 | expectancy/trade Rs -235.15 | max DD 1.22%
  aggregate strategy (mean across symbols) metrics: Sharpe -1.39 | Sortino -1.21 | Calmar -0.83 | CAGR -0.84% | profit factor n/a | max DD 0.97%
VERDICT: FAIL (negative after-cost expectancy; in-sample only — no PASS possible without --walkforward)
```
Plain backtest reproduces the v2 numbers exactly (-0.82%, 9 RT, -Rs 235.15) and now prints metrics.

## 4. full walk-forward re-run (coordinator, 29 Dec 2026 ~23:43 IST)
```
$ python3 agent.py backtest --all --walkforward --days 270   (exit 0; 8 sections)
graham_value: VERDICT: SCREEN ONLY
orb: VERDICT: FAIL — OOS expectancy Rs -108.95 (11 RT), WFE n/a (IS <= 0), hold-out -0.02%, -Rs 64.74 (1 RT)
vwap_pullback: VERDICT: FAIL — OOS expectancy Rs -13.38 (54 RT), hold-out -0.29%, -Rs 61.71 (14 RT)
sma_rsi: VERDICT: FAIL — OOS expectancy Rs -204.26 (8 RT), hold-out -0.38%, -Rs 395.89 (2 RT)
researched_macd_crossover: FAIL — OOS -Rs 222.76 (11 RT)
researched_rsi_mean_reversion: FAIL — OOS -Rs 102.33 (7 RT)
researched_bollinger_mean_reversion: FAIL — OOS -Rs 308.71 (10 RT); hold-out +Rs 450.39 (3 RT — not evidence)
researched_donchian_breakout: FAIL — OOS -Rs 242.63 (12 RT)
```
Reproduces the RUN_LOG_WF.md numbers exactly. No strategy passes; all 7 return strategies FAIL with negative after-cost OOS expectancy and are DISABLED. Drawdowns beat buy-and-hold on 9/9 OOS segments.

## 5. report
```
$ python3 agent.py report
cash: Rs 100,000.00 | holdings: none | total value: Rs 100,000.00 | open trades: 0 | closed trades: 0
Trade journal — last 7 day(s): Entries: 85 (signal=25, rejection=7, review=53)
```

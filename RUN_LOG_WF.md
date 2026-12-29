# RUN_LOG_WF — walk-forward backtests (29 Dec 2026)

Real terminal output from the v3 walk-forward harness. Nothing here is
hand-written: each block is the verbatim stdout of the command shown,
run 29 Dec 2026 (evening IST). `RUN_LOG.md` is untouched.

Summary of the walk-forward run (`--all --walkforward --days 270`,
daily strategies fetched over 730 calendar days so the 180d IS + 90d
OOS folds fit after the 60-bar hold-out; intraday folds in sessions):
**no strategy passes. All 7 return strategies FAIL and are DISABLED
(negative after-cost OOS expectancy); graham_value is SCREEN ONLY.**
See the README "Evaluation" section for the numbers table.

## 1. `python metrics.py` (self-test)

```
metrics self-test: 31 passed, 0 failed
```

## 2. `python backtest.py --strategy sma_rsi --days 270` (plain, in-sample)

```

=== backtest: sma_rsi (mode: delivery) ===
window: 270d, interval 1d — as requested
benchmark: Nifty 50 (^NSEI)

RELIANCE.NS (2025-12-29 → 2026-12-29, 247 bars)
  strategy return: -1.22%  |  buy-and-hold: -21.00%  |  Nifty 50: 10.04%
  trades: 10 (5 round trips)  |  win rate: 0.0%
  max drawdown: strategy 1.22%  |  buy-and-hold 27.28%
  expectancy/trade after costs: Rs -244.24 (-0.491R)  |  final value on Rs 1,00,000: Rs 98,778.78
  strategy metrics: Sharpe -2.64 | Sortino -2.03 | Calmar -1.02 | CAGR -1.25% | profit factor n/a | max DD 1.22% over 246 bars
  buy-and-hold metrics: Sharpe -0.85 | Sortino -1.46 | Calmar -0.78 | CAGR -21.38% | profit factor n/a | max DD 27.28% over 242 bars

TCS.NS (2025-12-29 → 2026-12-29, 247 bars)
  strategy return: -0.43%  |  buy-and-hold: -24.01%  |  Nifty 50: 10.04%
  trades: 5 (2 round trips)  |  win rate: 0.0%
  max drawdown: strategy 0.78%  |  buy-and-hold 39.84%
  expectancy/trade after costs: Rs -186.18 (-0.373R)  |  final value on Rs 1,00,000: Rs 99,566.81
  strategy metrics: Sharpe -0.56 | Sortino -0.61 | Calmar -0.56 | CAGR -0.44% | profit factor n/a | max DD 0.78% over 145 bars
  buy-and-hold metrics: Sharpe -0.73 | Sortino -1.10 | Calmar -0.61 | CAGR -24.43% | profit factor n/a | max DD 39.84% over 239 bars
  open position at end (marked, not sold): {'shares': 2, 'avg_cost': 2496.9}

INFY.NS (2025-12-29 → 2026-12-29, 247 bars)
  strategy return: -0.82%  |  buy-and-hold: -33.82%  |  Nifty 50: 10.04%
  trades: 5 (2 round trips)  |  win rate: 0.0%
  max drawdown: strategy 0.91%  |  buy-and-hold 41.69%
  expectancy/trade after costs: Rs -261.4 (-0.523R)  |  final value on Rs 1,00,000: Rs 99,177.53
  strategy metrics: Sharpe -0.98 | Sortino -0.98 | Calmar -0.92 | CAGR -0.84% | profit factor n/a | max DD 0.91% over 150 bars
  buy-and-hold metrics: Sharpe -1.11 | Sortino -1.76 | Calmar -0.82 | CAGR -34.37% | profit factor n/a | max DD 41.69% over 232 bars
  open position at end (marked, not sold): {'shares': 5, 'avg_cost': 1146.5}

aggregate: strategy -0.82% vs buy-and-hold -26.28% vs Nifty +10.04% | round trips 9 | expectancy/trade Rs -235.15 | max DD 1.22%
  aggregate strategy (mean across symbols) metrics: Sharpe -1.39 | Sortino -1.21 | Calmar -0.83 | CAGR -0.84% | profit factor n/a | max DD 0.97% over 180.3333 bars
  aggregate buy-and-hold (mean across symbols) metrics: Sharpe -0.90 | Sortino -1.44 | Calmar -0.74 | CAGR -26.73% | profit factor n/a | max DD 36.27% over 237.6667 bars

VERDICT: FAIL
  - FAIL: at least 10 round trips overall (study: judge expectancy over >= 50 occurrences)
  - FAIL: expectancy per setup after costs > 0
  - DISABLED: negative after-cost expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: only 9 round trips — below the 50-occurrence standard; treat the verdict as provisional
  - NOTE: in-sample only — no out-of-sample result, so no PASS is possible here; run --walkforward for a PASS/FAIL verdict
  SETUP DISABLED (negative after-cost expectancy).
```

(exit code 1: single-strategy run exits non-zero on a FAIL verdict —
pre-existing behaviour, unchanged.)

## 3. `python backtest.py --all --walkforward --days 270`

```
researched strategies re-registered from agent.db: researched_macd_crossover, researched_rsi_mean_reversion, researched_bollinger_mean_reversion, researched_donchian_breakout

=== backtest: graham_value (mode: value) ===
window: 270d, interval 1d — as requested
benchmark: Nifty 50 (^NSEI) — for return comparison once a historical fundamentals source exists

RELIANCE.NS (as of 2026-12-29, price Rs 1221.0)
  signal: HOLD — Graham value: screen only 2/5 passed (need 6); margin of safety -50% < required 25%
  screen: 2/5 passed; failed: ['pe<=15x_avg_earnings', 'pb<=1.5', 'pe_x_pb<=22.5']; unavailable: ['current_ratio>=2', 'lt_debt<=net_current_assets', 'dividends_20y']
  intrinsic value: Rs 813.05 | margin of safety: -0.502
  note: avg EPS is the latest TTM EPS (proxy, not a 3y average); several tests unavailable from the free API

TCS.NS (as of 2026-12-29, price Rs 2470.699951171875)
  signal: HOLD — Graham value: screen only 2/5 passed (need 6); margin of safety -24% < required 25%
  screen: 2/5 passed; failed: ['pe<=15x_avg_earnings', 'pb<=1.5', 'pe_x_pb<=22.5']; unavailable: ['current_ratio>=2', 'lt_debt<=net_current_assets', 'dividends_20y']
  intrinsic value: Rs 1985.45 | margin of safety: -0.244
  note: avg EPS is the latest TTM EPS (proxy, not a 3y average); several tests unavailable from the free API

INFY.NS (as of 2026-12-29, price Rs 1088.5)
  signal: HOLD — Graham value: screen only 2/5 passed (need 6); margin of safety -9% < required 25%
  screen: 2/5 passed; failed: ['pe<=15x_avg_earnings', 'pb<=1.5', 'pe_x_pb<=22.5']; unavailable: ['current_ratio>=2', 'lt_debt<=net_current_assets', 'dividends_20y']
  intrinsic value: Rs 1000.55 | margin of safety: -0.088
  note: avg EPS is the latest TTM EPS (proxy, not a 3y average); several tests unavailable from the free API

VERDICT: SCREEN ONLY
  - graham_value is a point-in-time screen, not a historical return backtest: point-in-time fundamentals history is not available from the free API, so no return / win-rate / drawdown is claimed.

=== walk-forward: orb (mode: intraday) ===
fetched: 60d (requested 270d), interval 5m — intraday bars are limited to ~60 days by the free Yahoo API — window clamped from 270d to 60d
fold params: {'is_sessions': 30, 'oos_sessions': 10, 'step_sessions': 10, 'holdout_sessions': 5, 'unit': 'sessions'} | benchmark: flat/cash (intraday expectancy)
rules: parameters fixed from the strategy definition — nothing is tuned on any OOS segment; IS is used only to judge whether the strategy was tradeable in that fold (IS expectancy > 0).

fold 1: IS 2026-09-30 → 2026-11-13 | OOS 2026-11-16 → 2026-11-30
  IS return: -0.66% | OOS return: -0.11% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -132.92 (15 RT) | OOS expectancy: Rs -80.39 (4 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -2.08 | Sortino -1.06 | Calmar -1.15 | CAGR -2.31% | profit factor 0.14 | max DD 0.43% over 422.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe 3.78 | Sortino 5.71 | Calmar 50.35 | CAGR +221.08% | profit factor n/a | max DD 4.80% over 313.6667 bars

fold 2: IS 2026-10-15 → 2026-11-30 | OOS 2026-12-01 → 2026-12-14
  IS return: -0.81% | OOS return: -0.24% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -160.76 (15 RT) | OOS expectancy: Rs -145.48 (5 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -5.42 | Sortino -3.57 | Calmar -17.32 | CAGR -5.81% | profit factor 0.36 | max DD 0.33% over 293.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -2.09 | Sortino -3.24 | Calmar 3.11 | CAGR +10.31% | profit factor n/a | max DD 6.53% over 445.3333 bars

fold 3: IS 2026-10-30 → 2026-12-14 | OOS 2026-12-15 → 2026-12-21
  IS return: -0.72% | OOS return: -0.05% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -153.65 (14 RT) | OOS expectancy: Rs -74.75 (2 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -2.26 | Sortino -1.90 | Calmar -10.87 | CAGR -2.38% | profit factor n/a | max DD 0.14% over 186.3333 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -9.86 | Sortino -10.04 | Calmar -14.78 | CAGR -90.21% | profit factor n/a | max DD 6.37% over 352.0 bars

aggregate OOS: mean IS return -0.73% | mean OOS return -0.13% | OOS expectancy Rs -108.95 (11 RT) | IS expectancy Rs -149.01 (44 RT)
walk-forward efficiency: n/a (not computable (IS return <= 0)) | drawdown beats: 9/9 OOS segments
  aggregate OOS strategy (mean across folds) metrics: Sharpe -3.25 | Sortino -2.18 | Calmar -9.78 | CAGR -3.50% | profit factor 0.25 | max DD 0.30% over 300.4444 bars
  aggregate OOS buy-and-hold (mean across folds) metrics: Sharpe -2.72 | Sortino -2.52 | Calmar 12.89 | CAGR +47.06% | profit factor n/a | max DD 5.90% over 370.3333 bars

--- final hold-out (evaluated once, never in any fold) ---
  RELIANCE.NS (2026-12-22 → 2026-12-29, 376 bars): strategy -0.06% vs buy-and-hold -0.61% vs Nifty n/a% | 1 RT | expectancy Rs -64.74
    hold-out strategy metrics: Sharpe -2.71 | Sortino -2.56 | Calmar -15.19 | CAGR -3.22% | profit factor n/a | max DD 0.21% over 236 bars
    hold-out buy-and-hold metrics: Sharpe -2.28 | Sortino -3.72 | Calmar -14.18 | CAGR -26.60% | profit factor n/a | max DD 1.88% over 134 bars
  TCS.NS (2026-12-22 → 2026-12-29, 376 bars): strategy +0.00% vs buy-and-hold -1.50% vs Nifty n/a% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe -4.38 | Sortino -6.28 | Calmar -17.57 | CAGR -53.36% | profit factor n/a | max DD 3.04% over 301 bars
  INFY.NS (2026-12-22 → 2026-12-29, 376 bars): strategy +0.00% vs buy-and-hold -2.38% vs Nifty n/a% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe -6.09 | Sortino -9.10 | Calmar -20.64 | CAGR -70.32% | profit factor n/a | max DD 3.41% over 344 bars
  hold-out aggregate: strategy -0.02% vs buy-and-hold -1.50% vs Nifty n/a% | 1 RT | expectancy Rs -64.74 | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result
    hold-out aggregate strategy metrics: Sharpe -2.71 | Sortino -2.56 | Calmar -15.19 | CAGR -1.07% | profit factor n/a | max DD 0.07% over 78.6667 bars
    hold-out aggregate buy-and-hold metrics: Sharpe -4.25 | Sortino -6.37 | Calmar -17.47 | CAGR -50.10% | profit factor n/a | max DD 2.77% over 259.6667 bars

VERDICT: FAIL
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)
  SETUP DISABLED (negative after-cost OOS expectancy).

=== walk-forward: researched_bollinger_mean_reversion (mode: delivery) ===
fetched: 730d (requested 270d), interval 1d — fetch window raised from 270d to 730d so the 180d IS + 90d OOS folds fit after the 60-bar hold-out is reserved
fold params: {'is_days': 180, 'oos_days': 90, 'step_days': 90, 'holdout_days': 60, 'unit': 'bars'} | benchmark: Nifty 50 (^NSEI)
rules: parameters fixed from the strategy definition — nothing is tuned on any OOS segment; IS is used only to judge whether the strategy was tradeable in that fold (IS expectancy > 0).

fold 1: IS 2024-12-30 → 2025-09-17 | OOS 2025-09-18 → 2026-01-28
  IS return: -0.73% | OOS return: -0.07% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -178.72 (14 RT) | OOS expectancy: Rs -496.09 (1 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe 0.15 | Sortino 15.29 | Calmar 23.43 | CAGR -0.20% | profit factor n/a | max DD 0.17% over 57.6667 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe 0.40 | Sortino 0.80 | Calmar 1.26 | CAGR +7.70% | profit factor n/a | max DD 9.61% over 34.6667 bars

fold 2: IS 2025-05-13 → 2026-01-28 | OOS 2026-01-29 → 2026-06-12
  IS return: -0.32% | OOS return: -0.12% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -205.27 (6 RT) | OOS expectancy: Rs -113.43 (5 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -0.46 | Sortino -0.23 | Calmar -0.53 | CAGR -0.35% | profit factor 0.94 | max DD 0.92% over 53.3333 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -2.30 | Sortino -2.98 | Calmar -1.73 | CAGR -50.18% | profit factor n/a | max DD 27.36% over 85.0 bars

fold 3: IS 2025-09-18 → 2026-06-12 | OOS 2026-06-15 → 2026-09-29
  IS return: -1.11% | OOS return: -0.67% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -321.18 (11 RT) | OOS expectancy: Rs -505.96 (4 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -2.21 | Sortino -1.53 | Calmar -2.68 | CAGR -2.25% | profit factor n/a | max DD 0.81% over 63.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -1.06 | Sortino -2.01 | Calmar -1.84 | CAGR -26.20% | profit factor n/a | max DD 15.10% over 36.6667 bars

aggregate OOS: mean IS return -0.72% | mean OOS return -0.29% | OOS expectancy Rs -308.71 (10 RT) | IS expectancy Rs -234.41 (31 RT)
walk-forward efficiency: n/a (not computable (IS return <= 0)) | drawdown beats: 9/9 OOS segments
  aggregate OOS strategy (mean across folds) metrics: Sharpe -0.84 | Sortino 4.51 | Calmar 6.74 | CAGR -0.93% | profit factor 0.94 | max DD 0.63% over 58.0 bars
  aggregate OOS buy-and-hold (mean across folds) metrics: Sharpe -0.99 | Sortino -1.40 | Calmar -0.77 | CAGR -22.89% | profit factor n/a | max DD 17.36% over 52.1111 bars

--- final hold-out (evaluated once, never in any fold) ---
  RELIANCE.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -0.49% vs buy-and-hold +2.86% vs Nifty 11.73% | 1 RT | expectancy Rs -491.09
    hold-out strategy metrics: Sharpe -3.56 | Sortino -1.78 | Calmar -3.96 | CAGR -2.05% | profit factor n/a | max DD 0.52% over 47 bars
    hold-out buy-and-hold metrics: Sharpe 0.53 | Sortino 1.14 | Calmar 1.00 | CAGR +12.59% | profit factor n/a | max DD 12.55% over 22 bars
  TCS.NS (2026-09-30 → 2026-12-29, 60 bars): strategy +0.89% vs buy-and-hold +20.49% vs Nifty 11.73% | 1 RT | expectancy Rs 893.39
    hold-out strategy metrics: Sharpe 2.84 | Sortino 3.56 | Calmar 14.34 | CAGR +3.81% | profit factor n/a | max DD 0.27% over 34 bars
    hold-out buy-and-hold metrics: Sharpe 2.58 | Sortino 5.97 | Calmar 14.39 | CAGR +118.74% | profit factor n/a | max DD 8.25% over 20 bars
  INFY.NS (2026-09-30 → 2026-12-29, 60 bars): strategy +0.95% vs buy-and-hold +9.50% vs Nifty 11.73% | 1 RT | expectancy Rs 948.86
    hold-out strategy metrics: Sharpe 2.32 | Sortino 2.50 | Calmar 13.88 | CAGR +4.05% | profit factor n/a | max DD 0.29% over 35 bars
    hold-out buy-and-hold metrics: Sharpe 1.29 | Sortino 3.19 | Calmar 3.43 | CAGR +46.38% | profit factor n/a | max DD 13.51% over 23 bars
  hold-out aggregate: strategy +0.45% vs buy-and-hold +10.95% vs Nifty 11.73% | 3 RT | expectancy Rs 450.39 | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result
    hold-out aggregate strategy metrics: Sharpe 0.54 | Sortino 1.43 | Calmar 8.09 | CAGR +1.94% | profit factor n/a | max DD 0.36% over 38.6667 bars
    hold-out aggregate buy-and-hold metrics: Sharpe 1.47 | Sortino 3.43 | Calmar 6.27 | CAGR +59.24% | profit factor n/a | max DD 11.44% over 21.6667 bars

VERDICT: FAIL
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: only 41 round trips overall (IS+OOS) — below the 50-occurrence standard; treat the verdict as provisional
  - NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)
  SETUP DISABLED (negative after-cost OOS expectancy).

=== walk-forward: researched_donchian_breakout (mode: delivery) ===
fetched: 730d (requested 270d), interval 1d — fetch window raised from 270d to 730d so the 180d IS + 90d OOS folds fit after the 60-bar hold-out is reserved
fold params: {'is_days': 180, 'oos_days': 90, 'step_days': 90, 'holdout_days': 60, 'unit': 'bars'} | benchmark: Nifty 50 (^NSEI)
rules: parameters fixed from the strategy definition — nothing is tuned on any OOS segment; IS is used only to judge whether the strategy was tradeable in that fold (IS expectancy > 0).

fold 1: IS 2024-12-30 → 2025-09-17 | OOS 2025-09-18 → 2026-01-28
  IS return: -0.71% | OOS return: -0.21% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -299.25 (7 RT) | OOS expectancy: Rs -106.07 (6 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -0.39 | Sortino -0.33 | Calmar -0.12 | CAGR -0.58% | profit factor 0.82 | max DD 0.87% over 58.6667 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe 0.40 | Sortino 0.80 | Calmar 1.26 | CAGR +7.70% | profit factor n/a | max DD 9.61% over 34.6667 bars

fold 2: IS 2025-05-13 → 2026-01-28 | OOS 2026-01-29 → 2026-06-12
  IS return: -0.90% | OOS return: -0.65% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -245.28 (11 RT) | OOS expectancy: Rs -486.38 (4 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -2.07 | Sortino -0.99 | Calmar -2.36 | CAGR -1.80% | profit factor n/a | max DD 0.76% over 51.6667 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -2.30 | Sortino -2.98 | Calmar -1.73 | CAGR -50.18% | profit factor n/a | max DD 27.36% over 85.0 bars

fold 3: IS 2025-09-18 → 2026-06-12 | OOS 2026-06-15 → 2026-09-29
  IS return: -0.86% | OOS return: -0.11% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -255.88 (10 RT) | OOS expectancy: Rs -164.77 (2 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -0.57 | Sortino -0.44 | Calmar -0.99 | CAGR -0.37% | profit factor n/a | max DD 0.39% over 24.6667 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -1.06 | Sortino -2.01 | Calmar -1.84 | CAGR -26.20% | profit factor n/a | max DD 15.10% over 36.6667 bars

aggregate OOS: mean IS return -0.82% | mean OOS return -0.32% | OOS expectancy Rs -242.63 (12 RT) | IS expectancy Rs -262.56 (28 RT)
walk-forward efficiency: n/a (not computable (IS return <= 0)) | drawdown beats: 9/9 OOS segments
  aggregate OOS strategy (mean across folds) metrics: Sharpe -1.01 | Sortino -0.59 | Calmar -1.16 | CAGR -0.92% | profit factor 0.82 | max DD 0.67% over 45.0 bars
  aggregate OOS buy-and-hold (mean across folds) metrics: Sharpe -0.99 | Sortino -1.40 | Calmar -0.77 | CAGR -22.89% | profit factor n/a | max DD 17.36% over 52.1111 bars

--- final hold-out (evaluated once, never in any fold) ---
  RELIANCE.NS (2026-09-30 → 2026-12-29, 60 bars): strategy +0.20% vs buy-and-hold +2.86% vs Nifty 11.73% | 1 RT | expectancy Rs 204.83
    hold-out strategy metrics: Sharpe 0.98 | Sortino 0.92 | Calmar 1.92 | CAGR +0.86% | profit factor n/a | max DD 0.45% over 22 bars
    hold-out buy-and-hold metrics: Sharpe 0.53 | Sortino 1.14 | Calmar 1.00 | CAGR +12.59% | profit factor n/a | max DD 12.55% over 22 bars
  TCS.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -1.00% vs buy-and-hold +20.49% vs Nifty 11.73% | 2 RT | expectancy Rs -502.24
    hold-out strategy metrics: Sharpe -4.09 | Sortino -2.83 | Calmar -4.13 | CAGR -4.15% | profit factor n/a | max DD 1.00% over 59 bars
    hold-out buy-and-hold metrics: Sharpe 2.58 | Sortino 5.97 | Calmar 14.39 | CAGR +118.74% | profit factor n/a | max DD 8.25% over 20 bars
  INFY.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -0.47% vs buy-and-hold +9.50% vs Nifty 11.73% | 1 RT | expectancy Rs -472.59
    hold-out strategy metrics: Sharpe -2.99 | Sortino -2.38 | Calmar -3.06 | CAGR -1.97% | profit factor n/a | max DD 0.64% over 44 bars
    hold-out buy-and-hold metrics: Sharpe 1.29 | Sortino 3.19 | Calmar 3.43 | CAGR +46.38% | profit factor n/a | max DD 13.51% over 23 bars
  hold-out aggregate: strategy -0.42% vs buy-and-hold +10.95% vs Nifty 11.73% | 4 RT | expectancy Rs -318.06 | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result
    hold-out aggregate strategy metrics: Sharpe -2.03 | Sortino -1.43 | Calmar -1.76 | CAGR -1.75% | profit factor n/a | max DD 0.70% over 41.6667 bars
    hold-out aggregate buy-and-hold metrics: Sharpe 1.47 | Sortino 3.43 | Calmar 6.27 | CAGR +59.24% | profit factor n/a | max DD 11.44% over 21.6667 bars

VERDICT: FAIL
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: only 40 round trips overall (IS+OOS) — below the 50-occurrence standard; treat the verdict as provisional
  - NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)
  SETUP DISABLED (negative after-cost OOS expectancy).

=== walk-forward: researched_macd_crossover (mode: delivery) ===
fetched: 730d (requested 270d), interval 1d — fetch window raised from 270d to 730d so the 180d IS + 90d OOS folds fit after the 60-bar hold-out is reserved
fold params: {'is_days': 180, 'oos_days': 90, 'step_days': 90, 'holdout_days': 60, 'unit': 'bars'} | benchmark: Nifty 50 (^NSEI)
rules: parameters fixed from the strategy definition — nothing is tuned on any OOS segment; IS is used only to judge whether the strategy was tradeable in that fold (IS expectancy > 0).

fold 1: IS 2024-12-30 → 2025-09-17 | OOS 2025-09-18 → 2026-01-28
  IS return: -0.09% | OOS return: -0.38% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -100.15 (13 RT) | OOS expectancy: Rs -141.61 (7 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -1.31 | Sortino -0.57 | Calmar -1.16 | CAGR -1.05% | profit factor 1.78 | max DD 0.79% over 60.6667 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe 0.40 | Sortino 0.80 | Calmar 1.26 | CAGR +7.70% | profit factor n/a | max DD 9.61% over 34.6667 bars

fold 2: IS 2025-05-13 → 2026-01-28 | OOS 2026-01-29 → 2026-06-12
  IS return: -0.46% | OOS return: -0.37% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -83.46 (15 RT) | OOS expectancy: Rs -366.39 (3 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -0.72 | Sortino -0.48 | Calmar -1.05 | CAGR -1.02% | profit factor n/a | max DD 0.92% over 72.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -2.30 | Sortino -2.98 | Calmar -1.73 | CAGR -50.18% | profit factor n/a | max DD 27.36% over 85.0 bars

fold 3: IS 2025-09-18 → 2026-06-12 | OOS 2026-06-15 → 2026-09-29
  IS return: -1.64% | OOS return: -0.12% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -273.49 (18 RT) | OOS expectancy: Rs -359.88 (1 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -2.76 | Sortino -0.88 | Calmar -3.35 | CAGR -0.40% | profit factor n/a | max DD 0.12% over 24.6667 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -1.06 | Sortino -2.01 | Calmar -1.84 | CAGR -26.20% | profit factor n/a | max DD 15.10% over 36.6667 bars

aggregate OOS: mean IS return -0.73% | mean OOS return -0.29% | OOS expectancy Rs -222.76 (11 RT) | IS expectancy Rs -162.54 (46 RT)
walk-forward efficiency: n/a (not computable (IS return <= 0)) | drawdown beats: 9/9 OOS segments
  aggregate OOS strategy (mean across folds) metrics: Sharpe -1.60 | Sortino -0.64 | Calmar -1.85 | CAGR -0.82% | profit factor 1.78 | max DD 0.61% over 52.4445 bars
  aggregate OOS buy-and-hold (mean across folds) metrics: Sharpe -0.99 | Sortino -1.40 | Calmar -0.77 | CAGR -22.89% | profit factor n/a | max DD 17.36% over 52.1111 bars

--- final hold-out (evaluated once, never in any fold) ---
  RELIANCE.NS (2026-09-30 → 2026-12-29, 60 bars): strategy +0.00% vs buy-and-hold +2.86% vs Nifty 11.73% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 0.53 | Sortino 1.14 | Calmar 1.00 | CAGR +12.59% | profit factor n/a | max DD 12.55% over 22 bars
  TCS.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -0.14% vs buy-and-hold +20.49% vs Nifty 11.73% | 1 RT | expectancy Rs -144.76
    hold-out strategy metrics: Sharpe -1.87 | Sortino -1.12 | Calmar -2.58 | CAGR -0.61% | profit factor n/a | max DD 0.24% over 45 bars
    hold-out buy-and-hold metrics: Sharpe 2.58 | Sortino 5.97 | Calmar 14.39 | CAGR +118.74% | profit factor n/a | max DD 8.25% over 20 bars
  INFY.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -0.39% vs buy-and-hold +9.50% vs Nifty 11.73% | 1 RT | expectancy Rs -385.25
    hold-out strategy metrics: Sharpe -2.47 | Sortino -1.59 | Calmar -2.89 | CAGR -1.61% | profit factor n/a | max DD 0.56% over 44 bars
    hold-out buy-and-hold metrics: Sharpe 1.29 | Sortino 3.19 | Calmar 3.43 | CAGR +46.38% | profit factor n/a | max DD 13.51% over 23 bars
  hold-out aggregate: strategy -0.18% vs buy-and-hold +10.95% vs Nifty 11.73% | 2 RT | expectancy Rs -265.0 | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result
    hold-out aggregate strategy metrics: Sharpe -2.17 | Sortino -1.35 | Calmar -2.73 | CAGR -0.74% | profit factor n/a | max DD 0.26% over 29.6667 bars
    hold-out aggregate buy-and-hold metrics: Sharpe 1.47 | Sortino 3.43 | Calmar 6.27 | CAGR +59.24% | profit factor n/a | max DD 11.44% over 21.6667 bars

VERDICT: FAIL
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)
  SETUP DISABLED (negative after-cost OOS expectancy).

=== walk-forward: researched_rsi_mean_reversion (mode: delivery) ===
fetched: 730d (requested 270d), interval 1d — fetch window raised from 270d to 730d so the 180d IS + 90d OOS folds fit after the 60-bar hold-out is reserved
fold params: {'is_days': 180, 'oos_days': 90, 'step_days': 90, 'holdout_days': 60, 'unit': 'bars'} | benchmark: Nifty 50 (^NSEI)
rules: parameters fixed from the strategy definition — nothing is tuned on any OOS segment; IS is used only to judge whether the strategy was tradeable in that fold (IS expectancy > 0).

fold 1: IS 2024-12-30 → 2025-09-17 | OOS 2025-09-18 → 2026-01-28
  IS return: +0.21% | OOS return: +0.23% | WFE: 1.095 (robust (> 0.5))
  IS expectancy: Rs -19.13 (9 RT) | OOS expectancy: Rs 820.17 (1 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe 0.49 | Sortino 0.98 | Calmar 2.21 | CAGR +0.65% | profit factor n/a | max DD 0.21% over 36.3333 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe 0.40 | Sortino 0.80 | Calmar 1.26 | CAGR +7.70% | profit factor n/a | max DD 9.61% over 34.6667 bars

fold 2: IS 2025-05-13 → 2026-01-28 | OOS 2026-01-29 → 2026-06-12
  IS return: +0.32% | OOS return: -0.45% | WFE: -1.406 (likely overfit (< 0.3))
  IS expectancy: Rs 220.04 (5 RT) | OOS expectancy: Rs -256.08 (6 RT) | tradeable in IS: yes
    OOS strategy (mean across symbols) metrics: Sharpe -0.09 | Sortino -0.33 | Calmar 1.55 | CAGR -1.24% | profit factor 0.94 | max DD 0.81% over 50.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -2.30 | Sortino -2.98 | Calmar -1.73 | CAGR -50.18% | profit factor n/a | max DD 27.36% over 85.0 bars

fold 3: IS 2025-09-18 → 2026-06-12 | OOS 2026-06-15 → 2026-09-29
  IS return: -0.99% | OOS return: +0.03% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -263.97 (12 RT) | OOS expectancy: Rs None (0 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -0.57 | Sortino n/a | Calmar 6.74 | CAGR +0.10% | profit factor n/a | max DD 0.01% over 73.3333 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -1.06 | Sortino -2.01 | Calmar -1.84 | CAGR -26.20% | profit factor n/a | max DD 15.10% over 36.6667 bars

aggregate OOS: mean IS return -0.15% | mean OOS return -0.06% | OOS expectancy Rs -102.33 (7 RT) | IS expectancy Rs -86.14 (26 RT)
walk-forward efficiency: n/a (not computable (IS return <= 0)) | drawdown beats: 9/9 OOS segments
  aggregate OOS strategy (mean across folds) metrics: Sharpe -0.06 | Sortino 0.32 | Calmar 3.50 | CAGR -0.16% | profit factor 0.94 | max DD 0.35% over 53.2222 bars
  aggregate OOS buy-and-hold (mean across folds) metrics: Sharpe -0.99 | Sortino -1.40 | Calmar -0.77 | CAGR -22.89% | profit factor n/a | max DD 17.36% over 52.1111 bars

--- final hold-out (evaluated once, never in any fold) ---
  RELIANCE.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -0.02% vs buy-and-hold +2.86% vs Nifty 11.73% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe -2.07 | Sortino n/a | Calmar -4.20 | CAGR -0.07% | profit factor n/a | max DD 0.02% over 59 bars
    hold-out buy-and-hold metrics: Sharpe 0.53 | Sortino 1.14 | Calmar 1.00 | CAGR +12.59% | profit factor n/a | max DD 12.55% over 22 bars
  TCS.NS (2026-09-30 → 2026-12-29, 60 bars): strategy +0.00% vs buy-and-hold +20.49% vs Nifty 11.73% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 2.58 | Sortino 5.97 | Calmar 14.39 | CAGR +118.74% | profit factor n/a | max DD 8.25% over 20 bars
  INFY.NS (2026-09-30 → 2026-12-29, 60 bars): strategy +0.00% vs buy-and-hold +9.50% vs Nifty 11.73% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 1.29 | Sortino 3.19 | Calmar 3.43 | CAGR +46.38% | profit factor n/a | max DD 13.51% over 23 bars
  hold-out aggregate: strategy -0.01% vs buy-and-hold +10.95% vs Nifty 11.73% | 0 RT | expectancy Rs None | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result
    hold-out aggregate strategy metrics: Sharpe -2.07 | Sortino n/a | Calmar -4.20 | CAGR -0.02% | profit factor n/a | max DD 0.01% over 19.6667 bars
    hold-out aggregate buy-and-hold metrics: Sharpe 1.47 | Sortino 3.43 | Calmar 6.27 | CAGR +59.24% | profit factor n/a | max DD 11.44% over 21.6667 bars

VERDICT: FAIL
  - FAIL: at least 10 OOS round trips overall
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: only 33 round trips overall (IS+OOS) — below the 50-occurrence standard; treat the verdict as provisional
  - NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)
  SETUP DISABLED (negative after-cost OOS expectancy).

=== walk-forward: sma_rsi (mode: delivery) ===
fetched: 730d (requested 270d), interval 1d — fetch window raised from 270d to 730d so the 180d IS + 90d OOS folds fit after the 60-bar hold-out is reserved
fold params: {'is_days': 180, 'oos_days': 90, 'step_days': 90, 'holdout_days': 60, 'unit': 'bars'} | benchmark: Nifty 50 (^NSEI)
rules: parameters fixed from the strategy definition — nothing is tuned on any OOS segment; IS is used only to judge whether the strategy was tradeable in that fold (IS expectancy > 0).

fold 1: IS 2024-12-30 → 2025-09-17 | OOS 2025-09-18 → 2026-01-28
  IS return: +0.06% | OOS return: -0.01% | WFE: -0.167 (likely overfit (< 0.3))
  IS expectancy: Rs 33.11 (5 RT) | OOS expectancy: Rs -171.8 (2 RT) | tradeable in IS: yes
    OOS strategy (mean across symbols) metrics: Sharpe -0.02 | Sortino 0.44 | Calmar 0.53 | CAGR -0.04% | profit factor n/a | max DD 0.35% over 52.3333 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe 0.40 | Sortino 0.80 | Calmar 1.26 | CAGR +7.70% | profit factor n/a | max DD 9.61% over 34.6667 bars

fold 2: IS 2025-05-13 → 2026-01-28 | OOS 2026-01-29 → 2026-06-12
  IS return: +0.08% | OOS return: -0.15% | WFE: -1.875 (likely overfit (< 0.3))
  IS expectancy: Rs 25.02 (10 RT) | OOS expectancy: Rs -220.06 (2 RT) | tradeable in IS: yes
    OOS strategy (mean across symbols) metrics: Sharpe -2.29 | Sortino -1.08 | Calmar -2.79 | CAGR -0.41% | profit factor n/a | max DD 0.15% over 59.3333 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -2.30 | Sortino -2.98 | Calmar -1.73 | CAGR -50.18% | profit factor n/a | max DD 27.36% over 85.0 bars

fold 3: IS 2025-09-18 → 2026-06-12 | OOS 2026-06-15 → 2026-09-29
  IS return: -0.34% | OOS return: -0.28% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -202.5 (5 RT) | OOS expectancy: Rs -212.59 (4 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -1.59 | Sortino -1.43 | Calmar -2.13 | CAGR -0.95% | profit factor n/a | max DD 0.44% over 49.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -1.06 | Sortino -2.01 | Calmar -1.84 | CAGR -26.20% | profit factor n/a | max DD 15.10% over 36.6667 bars

aggregate OOS: mean IS return -0.07% | mean OOS return -0.15% | OOS expectancy Rs -204.26 (8 RT) | IS expectancy Rs -29.84 (20 RT)
walk-forward efficiency: n/a (not computable (IS return <= 0)) | drawdown beats: 9/9 OOS segments
  aggregate OOS strategy (mean across folds) metrics: Sharpe -1.30 | Sortino -0.69 | Calmar -1.47 | CAGR -0.47% | profit factor n/a | max DD 0.31% over 53.5555 bars
  aggregate OOS buy-and-hold (mean across folds) metrics: Sharpe -0.99 | Sortino -1.40 | Calmar -0.77 | CAGR -22.89% | profit factor n/a | max DD 17.36% over 52.1111 bars

--- final hold-out (evaluated once, never in any fold) ---
  RELIANCE.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -0.28% vs buy-and-hold +2.86% vs Nifty 11.73% | 1 RT | expectancy Rs -282.31
    hold-out strategy metrics: Sharpe -3.81 | Sortino -1.85 | Calmar -4.18 | CAGR -1.18% | profit factor n/a | max DD 0.28% over 59 bars
    hold-out buy-and-hold metrics: Sharpe 0.53 | Sortino 1.14 | Calmar 1.00 | CAGR +12.59% | profit factor n/a | max DD 12.55% over 22 bars
  TCS.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -0.30% vs buy-and-hold +20.49% vs Nifty 11.73% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe -2.51 | Sortino -1.68 | Calmar -3.89 | CAGR -1.24% | profit factor n/a | max DD 0.32% over 49 bars
    hold-out buy-and-hold metrics: Sharpe 2.58 | Sortino 5.97 | Calmar 14.39 | CAGR +118.74% | profit factor n/a | max DD 8.25% over 20 bars
  INFY.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -0.57% vs buy-and-hold +9.50% vs Nifty 11.73% | 1 RT | expectancy Rs -509.48
    hold-out strategy metrics: Sharpe -3.58 | Sortino -2.06 | Calmar -3.99 | CAGR -2.38% | profit factor n/a | max DD 0.60% over 59 bars
    hold-out buy-and-hold metrics: Sharpe 1.29 | Sortino 3.19 | Calmar 3.43 | CAGR +46.38% | profit factor n/a | max DD 13.51% over 23 bars
  hold-out aggregate: strategy -0.38% vs buy-and-hold +10.95% vs Nifty 11.73% | 2 RT | expectancy Rs -395.89 | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result
    hold-out aggregate strategy metrics: Sharpe -3.30 | Sortino -1.86 | Calmar -4.02 | CAGR -1.60% | profit factor n/a | max DD 0.40% over 55.6667 bars
    hold-out aggregate buy-and-hold metrics: Sharpe 1.47 | Sortino 3.43 | Calmar 6.27 | CAGR +59.24% | profit factor n/a | max DD 11.44% over 21.6667 bars

VERDICT: FAIL
  - FAIL: at least 10 OOS round trips overall
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: only 28 round trips overall (IS+OOS) — below the 50-occurrence standard; treat the verdict as provisional
  - NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)
  SETUP DISABLED (negative after-cost OOS expectancy).

=== walk-forward: vwap_pullback (mode: intraday) ===
fetched: 60d (requested 270d), interval 5m — intraday bars are limited to ~60 days by the free Yahoo API — window clamped from 270d to 60d
fold params: {'is_sessions': 30, 'oos_sessions': 10, 'step_sessions': 10, 'holdout_sessions': 5, 'unit': 'sessions'} | benchmark: flat/cash (intraday expectancy)
rules: parameters fixed from the strategy definition — nothing is tuned on any OOS segment; IS is used only to judge whether the strategy was tradeable in that fold (IS expectancy > 0).

fold 1: IS 2026-09-30 → 2026-11-13 | OOS 2026-11-16 → 2026-11-30
  IS return: -0.54% | OOS return: +0.12% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -28.02 (57 RT) | OOS expectancy: Rs 25.68 (16 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe 2.33 | Sortino 1.26 | Calmar 16.05 | CAGR +3.20% | profit factor 2.07 | max DD 0.31% over 487.3333 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe 3.78 | Sortino 5.71 | Calmar 50.35 | CAGR +221.08% | profit factor n/a | max DD 4.80% over 313.6667 bars

fold 2: IS 2026-10-15 → 2026-11-30 | OOS 2026-12-01 → 2026-12-14
  IS return: -0.48% | OOS return: -0.22% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -23.96 (59 RT) | OOS expectancy: Rs -24.94 (26 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -4.15 | Sortino -1.20 | Calmar -7.37 | CAGR -5.14% | profit factor 0.74 | max DD 0.47% over 519.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -2.09 | Sortino -3.24 | Calmar 3.11 | CAGR +10.31% | profit factor n/a | max DD 6.53% over 445.3333 bars

fold 3: IS 2026-10-30 → 2026-12-14 | OOS 2026-12-15 → 2026-12-21
  IS return: -0.52% | OOS return: -0.16% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -25.14 (62 RT) | OOS expectancy: Rs -40.39 (12 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -10.17 | Sortino -3.71 | Calmar -42.99 | CAGR -7.84% | profit factor 0.41 | max DD 0.19% over 329.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -9.86 | Sortino -10.04 | Calmar -14.78 | CAGR -90.21% | profit factor n/a | max DD 6.37% over 352.0 bars

aggregate OOS: mean IS return -0.51% | mean OOS return -0.09% | OOS expectancy Rs -13.38 (54 RT) | IS expectancy Rs -25.67 (178 RT)
walk-forward efficiency: n/a (not computable (IS return <= 0)) | drawdown beats: 9/9 OOS segments
  aggregate OOS strategy (mean across folds) metrics: Sharpe -4.00 | Sortino -1.22 | Calmar -11.44 | CAGR -3.26% | profit factor 1.07 | max DD 0.32% over 445.1111 bars
  aggregate OOS buy-and-hold (mean across folds) metrics: Sharpe -2.72 | Sortino -2.52 | Calmar 12.89 | CAGR +47.06% | profit factor n/a | max DD 5.90% over 370.3333 bars

--- final hold-out (evaluated once, never in any fold) ---
  RELIANCE.NS (2026-12-22 → 2026-12-29, 376 bars): strategy -0.55% vs buy-and-hold -0.61% vs Nifty n/a% | 6 RT | expectancy Rs -91.45
    hold-out strategy metrics: Sharpe -22.81 | Sortino -9.38 | Calmar -44.22 | CAGR -24.26% | profit factor n/a | max DD 0.55% over 375 bars
    hold-out buy-and-hold metrics: Sharpe -2.28 | Sortino -3.72 | Calmar -14.18 | CAGR -26.60% | profit factor n/a | max DD 1.88% over 134 bars
  TCS.NS (2026-12-22 → 2026-12-29, 376 bars): strategy -0.09% vs buy-and-hold -1.50% vs Nifty n/a% | 5 RT | expectancy Rs -18.23
    hold-out strategy metrics: Sharpe -5.82 | Sortino -3.77 | Calmar -35.71 | CAGR -4.50% | profit factor 0.22 | max DD 0.13% over 304 bars
    hold-out buy-and-hold metrics: Sharpe -4.38 | Sortino -6.28 | Calmar -17.57 | CAGR -53.36% | profit factor n/a | max DD 3.04% over 301 bars
  INFY.NS (2026-12-22 → 2026-12-29, 376 bars): strategy -0.22% vs buy-and-hold -2.38% vs Nifty n/a% | 3 RT | expectancy Rs -74.69
    hold-out strategy metrics: Sharpe -10.20 | Sortino -2.23 | Calmar -47.80 | CAGR -10.71% | profit factor n/a | max DD 0.22% over 375 bars
    hold-out buy-and-hold metrics: Sharpe -6.09 | Sortino -9.10 | Calmar -20.64 | CAGR -70.32% | profit factor n/a | max DD 3.41% over 344 bars
  hold-out aggregate: strategy -0.29% vs buy-and-hold -1.50% vs Nifty n/a% | 14 RT | expectancy Rs -61.71 | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result
    hold-out aggregate strategy metrics: Sharpe -12.94 | Sortino -5.13 | Calmar -42.58 | CAGR -13.16% | profit factor 0.22 | max DD 0.30% over 351.3333 bars
    hold-out aggregate buy-and-hold metrics: Sharpe -4.25 | Sortino -6.37 | Calmar -17.47 | CAGR -50.10% | profit factor n/a | max DD 2.77% over 259.6667 bars

VERDICT: FAIL
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)
  SETUP DISABLED (negative after-cost OOS expectancy).
```

## 4. `python agent.py backtest --all --walkforward`

```
researched strategies re-registered from agent.db: researched_macd_crossover, researched_rsi_mean_reversion, researched_bollinger_mean_reversion, researched_donchian_breakout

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

=== walk-forward: orb (mode: intraday) ===
fetched: 60d (requested 270d), interval 5m — intraday bars are limited to ~60 days by the free Yahoo API — window clamped from 270d to 60d
fold params: {'is_sessions': 30, 'oos_sessions': 10, 'step_sessions': 10, 'holdout_sessions': 5, 'unit': 'sessions'} | benchmark: flat/cash (intraday expectancy)
rules: parameters fixed from the strategy definition — nothing is tuned on any OOS segment; IS is used only to judge whether the strategy was tradeable in that fold (IS expectancy > 0).

fold 1: IS 2026-09-30 → 2026-11-13 | OOS 2026-11-16 → 2026-11-30
  IS return: -0.66% | OOS return: -0.11% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -132.92 (15 RT) | OOS expectancy: Rs -80.39 (4 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -2.08 | Sortino -1.06 | Calmar -1.15 | CAGR -2.31% | profit factor 0.14 | max DD 0.43% over 422.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe 3.78 | Sortino 5.71 | Calmar 50.35 | CAGR +221.08% | profit factor n/a | max DD 4.80% over 313.6667 bars

fold 2: IS 2026-10-15 → 2026-11-30 | OOS 2026-12-01 → 2026-12-14
  IS return: -0.81% | OOS return: -0.24% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -160.76 (15 RT) | OOS expectancy: Rs -145.48 (5 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -5.42 | Sortino -3.57 | Calmar -17.32 | CAGR -5.81% | profit factor 0.36 | max DD 0.33% over 293.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -2.09 | Sortino -3.24 | Calmar 3.11 | CAGR +10.31% | profit factor n/a | max DD 6.53% over 445.3333 bars

fold 3: IS 2026-10-30 → 2026-12-14 | OOS 2026-12-15 → 2026-12-21
  IS return: -0.72% | OOS return: -0.05% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -153.65 (14 RT) | OOS expectancy: Rs -74.75 (2 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -2.26 | Sortino -1.90 | Calmar -10.87 | CAGR -2.38% | profit factor n/a | max DD 0.14% over 186.3333 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -9.86 | Sortino -10.04 | Calmar -14.78 | CAGR -90.21% | profit factor n/a | max DD 6.37% over 352.0 bars

aggregate OOS: mean IS return -0.73% | mean OOS return -0.13% | OOS expectancy Rs -108.95 (11 RT) | IS expectancy Rs -149.01 (44 RT)
walk-forward efficiency: n/a (not computable (IS return <= 0)) | drawdown beats: 9/9 OOS segments
  aggregate OOS strategy (mean across folds) metrics: Sharpe -3.25 | Sortino -2.18 | Calmar -9.78 | CAGR -3.50% | profit factor 0.25 | max DD 0.30% over 300.4444 bars
  aggregate OOS buy-and-hold (mean across folds) metrics: Sharpe -2.72 | Sortino -2.52 | Calmar 12.89 | CAGR +47.06% | profit factor n/a | max DD 5.90% over 370.3333 bars

--- final hold-out (evaluated once, never in any fold) ---
  RELIANCE.NS (2026-12-22 → 2026-12-29, 376 bars): strategy -0.06% vs buy-and-hold -0.61% vs Nifty n/a% | 1 RT | expectancy Rs -64.74
    hold-out strategy metrics: Sharpe -2.71 | Sortino -2.56 | Calmar -15.19 | CAGR -3.22% | profit factor n/a | max DD 0.21% over 236 bars
    hold-out buy-and-hold metrics: Sharpe -2.28 | Sortino -3.72 | Calmar -14.18 | CAGR -26.60% | profit factor n/a | max DD 1.88% over 134 bars
  TCS.NS (2026-12-22 → 2026-12-29, 376 bars): strategy +0.00% vs buy-and-hold -1.50% vs Nifty n/a% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe -4.38 | Sortino -6.28 | Calmar -17.57 | CAGR -53.36% | profit factor n/a | max DD 3.04% over 301 bars
  INFY.NS (2026-12-22 → 2026-12-29, 376 bars): strategy +0.00% vs buy-and-hold -2.38% vs Nifty n/a% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe -6.09 | Sortino -9.10 | Calmar -20.64 | CAGR -70.32% | profit factor n/a | max DD 3.41% over 344 bars
  hold-out aggregate: strategy -0.02% vs buy-and-hold -1.50% vs Nifty n/a% | 1 RT | expectancy Rs -64.74 | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result
    hold-out aggregate strategy metrics: Sharpe -2.71 | Sortino -2.56 | Calmar -15.19 | CAGR -1.07% | profit factor n/a | max DD 0.07% over 78.6667 bars
    hold-out aggregate buy-and-hold metrics: Sharpe -4.25 | Sortino -6.37 | Calmar -17.47 | CAGR -50.10% | profit factor n/a | max DD 2.77% over 259.6667 bars

VERDICT: FAIL
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)
  SETUP DISABLED (negative after-cost OOS expectancy).

=== walk-forward: researched_bollinger_mean_reversion (mode: delivery) ===
fetched: 730d (requested 270d), interval 1d — fetch window raised from 270d to 730d so the 180d IS + 90d OOS folds fit after the 60-bar hold-out is reserved
fold params: {'is_days': 180, 'oos_days': 90, 'step_days': 90, 'holdout_days': 60, 'unit': 'bars'} | benchmark: Nifty 50 (^NSEI)
rules: parameters fixed from the strategy definition — nothing is tuned on any OOS segment; IS is used only to judge whether the strategy was tradeable in that fold (IS expectancy > 0).

fold 1: IS 2024-12-30 → 2025-09-17 | OOS 2025-09-18 → 2026-01-28
  IS return: -0.73% | OOS return: -0.07% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -178.72 (14 RT) | OOS expectancy: Rs -496.09 (1 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe 0.15 | Sortino 15.29 | Calmar 23.43 | CAGR -0.20% | profit factor n/a | max DD 0.17% over 57.6667 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe 0.40 | Sortino 0.80 | Calmar 1.26 | CAGR +7.70% | profit factor n/a | max DD 9.61% over 34.6667 bars

fold 2: IS 2025-05-13 → 2026-01-28 | OOS 2026-01-29 → 2026-06-12
  IS return: -0.32% | OOS return: -0.12% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -205.27 (6 RT) | OOS expectancy: Rs -113.43 (5 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -0.46 | Sortino -0.23 | Calmar -0.53 | CAGR -0.35% | profit factor 0.94 | max DD 0.92% over 53.3333 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -2.30 | Sortino -2.98 | Calmar -1.73 | CAGR -50.18% | profit factor n/a | max DD 27.36% over 85.0 bars

fold 3: IS 2025-09-18 → 2026-06-12 | OOS 2026-06-15 → 2026-09-29
  IS return: -1.11% | OOS return: -0.67% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -321.18 (11 RT) | OOS expectancy: Rs -505.96 (4 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -2.21 | Sortino -1.53 | Calmar -2.68 | CAGR -2.25% | profit factor n/a | max DD 0.81% over 63.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -1.06 | Sortino -2.01 | Calmar -1.84 | CAGR -26.20% | profit factor n/a | max DD 15.10% over 36.6667 bars

aggregate OOS: mean IS return -0.72% | mean OOS return -0.29% | OOS expectancy Rs -308.71 (10 RT) | IS expectancy Rs -234.41 (31 RT)
walk-forward efficiency: n/a (not computable (IS return <= 0)) | drawdown beats: 9/9 OOS segments
  aggregate OOS strategy (mean across folds) metrics: Sharpe -0.84 | Sortino 4.51 | Calmar 6.74 | CAGR -0.93% | profit factor 0.94 | max DD 0.63% over 58.0 bars
  aggregate OOS buy-and-hold (mean across folds) metrics: Sharpe -0.99 | Sortino -1.40 | Calmar -0.77 | CAGR -22.89% | profit factor n/a | max DD 17.36% over 52.1111 bars

--- final hold-out (evaluated once, never in any fold) ---
  RELIANCE.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -0.49% vs buy-and-hold +2.86% vs Nifty 11.73% | 1 RT | expectancy Rs -491.09
    hold-out strategy metrics: Sharpe -3.56 | Sortino -1.78 | Calmar -3.96 | CAGR -2.05% | profit factor n/a | max DD 0.52% over 47 bars
    hold-out buy-and-hold metrics: Sharpe 0.53 | Sortino 1.14 | Calmar 1.00 | CAGR +12.59% | profit factor n/a | max DD 12.55% over 22 bars
  TCS.NS (2026-09-30 → 2026-12-29, 60 bars): strategy +0.89% vs buy-and-hold +20.49% vs Nifty 11.73% | 1 RT | expectancy Rs 893.39
    hold-out strategy metrics: Sharpe 2.84 | Sortino 3.56 | Calmar 14.34 | CAGR +3.81% | profit factor n/a | max DD 0.27% over 34 bars
    hold-out buy-and-hold metrics: Sharpe 2.58 | Sortino 5.97 | Calmar 14.39 | CAGR +118.74% | profit factor n/a | max DD 8.25% over 20 bars
  INFY.NS (2026-09-30 → 2026-12-29, 60 bars): strategy +0.95% vs buy-and-hold +9.50% vs Nifty 11.73% | 1 RT | expectancy Rs 948.86
    hold-out strategy metrics: Sharpe 2.32 | Sortino 2.50 | Calmar 13.88 | CAGR +4.05% | profit factor n/a | max DD 0.29% over 35 bars
    hold-out buy-and-hold metrics: Sharpe 1.29 | Sortino 3.19 | Calmar 3.43 | CAGR +46.38% | profit factor n/a | max DD 13.51% over 23 bars
  hold-out aggregate: strategy +0.45% vs buy-and-hold +10.95% vs Nifty 11.73% | 3 RT | expectancy Rs 450.39 | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result
    hold-out aggregate strategy metrics: Sharpe 0.54 | Sortino 1.43 | Calmar 8.09 | CAGR +1.94% | profit factor n/a | max DD 0.36% over 38.6667 bars
    hold-out aggregate buy-and-hold metrics: Sharpe 1.47 | Sortino 3.43 | Calmar 6.27 | CAGR +59.24% | profit factor n/a | max DD 11.44% over 21.6667 bars

VERDICT: FAIL
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: only 41 round trips overall (IS+OOS) — below the 50-occurrence standard; treat the verdict as provisional
  - NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)
  SETUP DISABLED (negative after-cost OOS expectancy).

=== walk-forward: researched_donchian_breakout (mode: delivery) ===
fetched: 730d (requested 270d), interval 1d — fetch window raised from 270d to 730d so the 180d IS + 90d OOS folds fit after the 60-bar hold-out is reserved
fold params: {'is_days': 180, 'oos_days': 90, 'step_days': 90, 'holdout_days': 60, 'unit': 'bars'} | benchmark: Nifty 50 (^NSEI)
rules: parameters fixed from the strategy definition — nothing is tuned on any OOS segment; IS is used only to judge whether the strategy was tradeable in that fold (IS expectancy > 0).

fold 1: IS 2024-12-30 → 2025-09-17 | OOS 2025-09-18 → 2026-01-28
  IS return: -0.71% | OOS return: -0.21% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -299.25 (7 RT) | OOS expectancy: Rs -106.07 (6 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -0.39 | Sortino -0.33 | Calmar -0.12 | CAGR -0.58% | profit factor 0.82 | max DD 0.87% over 58.6667 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe 0.40 | Sortino 0.80 | Calmar 1.26 | CAGR +7.70% | profit factor n/a | max DD 9.61% over 34.6667 bars

fold 2: IS 2025-05-13 → 2026-01-28 | OOS 2026-01-29 → 2026-06-12
  IS return: -0.90% | OOS return: -0.65% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -245.28 (11 RT) | OOS expectancy: Rs -486.38 (4 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -2.07 | Sortino -0.99 | Calmar -2.36 | CAGR -1.80% | profit factor n/a | max DD 0.76% over 51.6667 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -2.30 | Sortino -2.98 | Calmar -1.73 | CAGR -50.18% | profit factor n/a | max DD 27.36% over 85.0 bars

fold 3: IS 2025-09-18 → 2026-06-12 | OOS 2026-06-15 → 2026-09-29
  IS return: -0.86% | OOS return: -0.11% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -255.88 (10 RT) | OOS expectancy: Rs -164.77 (2 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -0.57 | Sortino -0.44 | Calmar -0.99 | CAGR -0.37% | profit factor n/a | max DD 0.39% over 24.6667 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -1.06 | Sortino -2.01 | Calmar -1.84 | CAGR -26.20% | profit factor n/a | max DD 15.10% over 36.6667 bars

aggregate OOS: mean IS return -0.82% | mean OOS return -0.32% | OOS expectancy Rs -242.63 (12 RT) | IS expectancy Rs -262.56 (28 RT)
walk-forward efficiency: n/a (not computable (IS return <= 0)) | drawdown beats: 9/9 OOS segments
  aggregate OOS strategy (mean across folds) metrics: Sharpe -1.01 | Sortino -0.59 | Calmar -1.16 | CAGR -0.92% | profit factor 0.82 | max DD 0.67% over 45.0 bars
  aggregate OOS buy-and-hold (mean across folds) metrics: Sharpe -0.99 | Sortino -1.40 | Calmar -0.77 | CAGR -22.89% | profit factor n/a | max DD 17.36% over 52.1111 bars

--- final hold-out (evaluated once, never in any fold) ---
  RELIANCE.NS (2026-09-30 → 2026-12-29, 60 bars): strategy +0.20% vs buy-and-hold +2.86% vs Nifty 11.73% | 1 RT | expectancy Rs 204.83
    hold-out strategy metrics: Sharpe 0.98 | Sortino 0.92 | Calmar 1.92 | CAGR +0.86% | profit factor n/a | max DD 0.45% over 22 bars
    hold-out buy-and-hold metrics: Sharpe 0.53 | Sortino 1.14 | Calmar 1.00 | CAGR +12.59% | profit factor n/a | max DD 12.55% over 22 bars
  TCS.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -1.00% vs buy-and-hold +20.49% vs Nifty 11.73% | 2 RT | expectancy Rs -502.24
    hold-out strategy metrics: Sharpe -4.09 | Sortino -2.83 | Calmar -4.13 | CAGR -4.15% | profit factor n/a | max DD 1.00% over 59 bars
    hold-out buy-and-hold metrics: Sharpe 2.58 | Sortino 5.97 | Calmar 14.39 | CAGR +118.74% | profit factor n/a | max DD 8.25% over 20 bars
  INFY.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -0.47% vs buy-and-hold +9.50% vs Nifty 11.73% | 1 RT | expectancy Rs -472.59
    hold-out strategy metrics: Sharpe -2.99 | Sortino -2.38 | Calmar -3.06 | CAGR -1.97% | profit factor n/a | max DD 0.64% over 44 bars
    hold-out buy-and-hold metrics: Sharpe 1.29 | Sortino 3.19 | Calmar 3.43 | CAGR +46.38% | profit factor n/a | max DD 13.51% over 23 bars
  hold-out aggregate: strategy -0.42% vs buy-and-hold +10.95% vs Nifty 11.73% | 4 RT | expectancy Rs -318.06 | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result
    hold-out aggregate strategy metrics: Sharpe -2.03 | Sortino -1.43 | Calmar -1.76 | CAGR -1.75% | profit factor n/a | max DD 0.70% over 41.6667 bars
    hold-out aggregate buy-and-hold metrics: Sharpe 1.47 | Sortino 3.43 | Calmar 6.27 | CAGR +59.24% | profit factor n/a | max DD 11.44% over 21.6667 bars

VERDICT: FAIL
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: only 40 round trips overall (IS+OOS) — below the 50-occurrence standard; treat the verdict as provisional
  - NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)
  SETUP DISABLED (negative after-cost OOS expectancy).

=== walk-forward: researched_macd_crossover (mode: delivery) ===
fetched: 730d (requested 270d), interval 1d — fetch window raised from 270d to 730d so the 180d IS + 90d OOS folds fit after the 60-bar hold-out is reserved
fold params: {'is_days': 180, 'oos_days': 90, 'step_days': 90, 'holdout_days': 60, 'unit': 'bars'} | benchmark: Nifty 50 (^NSEI)
rules: parameters fixed from the strategy definition — nothing is tuned on any OOS segment; IS is used only to judge whether the strategy was tradeable in that fold (IS expectancy > 0).

fold 1: IS 2024-12-30 → 2025-09-17 | OOS 2025-09-18 → 2026-01-28
  IS return: -0.09% | OOS return: -0.38% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -100.15 (13 RT) | OOS expectancy: Rs -141.61 (7 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -1.31 | Sortino -0.57 | Calmar -1.16 | CAGR -1.05% | profit factor 1.78 | max DD 0.79% over 60.6667 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe 0.40 | Sortino 0.80 | Calmar 1.26 | CAGR +7.70% | profit factor n/a | max DD 9.61% over 34.6667 bars

fold 2: IS 2025-05-13 → 2026-01-28 | OOS 2026-01-29 → 2026-06-12
  IS return: -0.46% | OOS return: -0.37% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -83.46 (15 RT) | OOS expectancy: Rs -366.39 (3 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -0.72 | Sortino -0.48 | Calmar -1.05 | CAGR -1.02% | profit factor n/a | max DD 0.92% over 72.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -2.30 | Sortino -2.98 | Calmar -1.73 | CAGR -50.18% | profit factor n/a | max DD 27.36% over 85.0 bars

fold 3: IS 2025-09-18 → 2026-06-12 | OOS 2026-06-15 → 2026-09-29
  IS return: -1.64% | OOS return: -0.12% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -273.49 (18 RT) | OOS expectancy: Rs -359.88 (1 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -2.76 | Sortino -0.88 | Calmar -3.35 | CAGR -0.40% | profit factor n/a | max DD 0.12% over 24.6667 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -1.06 | Sortino -2.01 | Calmar -1.84 | CAGR -26.20% | profit factor n/a | max DD 15.10% over 36.6667 bars

aggregate OOS: mean IS return -0.73% | mean OOS return -0.29% | OOS expectancy Rs -222.76 (11 RT) | IS expectancy Rs -162.54 (46 RT)
walk-forward efficiency: n/a (not computable (IS return <= 0)) | drawdown beats: 9/9 OOS segments
  aggregate OOS strategy (mean across folds) metrics: Sharpe -1.60 | Sortino -0.64 | Calmar -1.85 | CAGR -0.82% | profit factor 1.78 | max DD 0.61% over 52.4445 bars
  aggregate OOS buy-and-hold (mean across folds) metrics: Sharpe -0.99 | Sortino -1.40 | Calmar -0.77 | CAGR -22.89% | profit factor n/a | max DD 17.36% over 52.1111 bars

--- final hold-out (evaluated once, never in any fold) ---
  RELIANCE.NS (2026-09-30 → 2026-12-29, 60 bars): strategy +0.00% vs buy-and-hold +2.86% vs Nifty 11.73% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 0.53 | Sortino 1.14 | Calmar 1.00 | CAGR +12.59% | profit factor n/a | max DD 12.55% over 22 bars
  TCS.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -0.14% vs buy-and-hold +20.49% vs Nifty 11.73% | 1 RT | expectancy Rs -144.76
    hold-out strategy metrics: Sharpe -1.87 | Sortino -1.12 | Calmar -2.58 | CAGR -0.61% | profit factor n/a | max DD 0.24% over 45 bars
    hold-out buy-and-hold metrics: Sharpe 2.58 | Sortino 5.97 | Calmar 14.39 | CAGR +118.74% | profit factor n/a | max DD 8.25% over 20 bars
  INFY.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -0.39% vs buy-and-hold +9.50% vs Nifty 11.73% | 1 RT | expectancy Rs -385.25
    hold-out strategy metrics: Sharpe -2.47 | Sortino -1.59 | Calmar -2.89 | CAGR -1.61% | profit factor n/a | max DD 0.56% over 44 bars
    hold-out buy-and-hold metrics: Sharpe 1.29 | Sortino 3.19 | Calmar 3.43 | CAGR +46.38% | profit factor n/a | max DD 13.51% over 23 bars
  hold-out aggregate: strategy -0.18% vs buy-and-hold +10.95% vs Nifty 11.73% | 2 RT | expectancy Rs -265.0 | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result
    hold-out aggregate strategy metrics: Sharpe -2.17 | Sortino -1.35 | Calmar -2.73 | CAGR -0.74% | profit factor n/a | max DD 0.26% over 29.6667 bars
    hold-out aggregate buy-and-hold metrics: Sharpe 1.47 | Sortino 3.43 | Calmar 6.27 | CAGR +59.24% | profit factor n/a | max DD 11.44% over 21.6667 bars

VERDICT: FAIL
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)
  SETUP DISABLED (negative after-cost OOS expectancy).

=== walk-forward: researched_rsi_mean_reversion (mode: delivery) ===
fetched: 730d (requested 270d), interval 1d — fetch window raised from 270d to 730d so the 180d IS + 90d OOS folds fit after the 60-bar hold-out is reserved
fold params: {'is_days': 180, 'oos_days': 90, 'step_days': 90, 'holdout_days': 60, 'unit': 'bars'} | benchmark: Nifty 50 (^NSEI)
rules: parameters fixed from the strategy definition — nothing is tuned on any OOS segment; IS is used only to judge whether the strategy was tradeable in that fold (IS expectancy > 0).

fold 1: IS 2024-12-30 → 2025-09-17 | OOS 2025-09-18 → 2026-01-28
  IS return: +0.21% | OOS return: +0.23% | WFE: 1.095 (robust (> 0.5))
  IS expectancy: Rs -19.13 (9 RT) | OOS expectancy: Rs 820.17 (1 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe 0.49 | Sortino 0.98 | Calmar 2.21 | CAGR +0.65% | profit factor n/a | max DD 0.21% over 36.3333 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe 0.40 | Sortino 0.80 | Calmar 1.26 | CAGR +7.70% | profit factor n/a | max DD 9.61% over 34.6667 bars

fold 2: IS 2025-05-13 → 2026-01-28 | OOS 2026-01-29 → 2026-06-12
  IS return: +0.32% | OOS return: -0.45% | WFE: -1.406 (likely overfit (< 0.3))
  IS expectancy: Rs 220.04 (5 RT) | OOS expectancy: Rs -256.08 (6 RT) | tradeable in IS: yes
    OOS strategy (mean across symbols) metrics: Sharpe -0.09 | Sortino -0.33 | Calmar 1.55 | CAGR -1.24% | profit factor 0.94 | max DD 0.81% over 50.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -2.30 | Sortino -2.98 | Calmar -1.73 | CAGR -50.18% | profit factor n/a | max DD 27.36% over 85.0 bars

fold 3: IS 2025-09-18 → 2026-06-12 | OOS 2026-06-15 → 2026-09-29
  IS return: -0.99% | OOS return: +0.03% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -263.97 (12 RT) | OOS expectancy: Rs None (0 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -0.57 | Sortino n/a | Calmar 6.74 | CAGR +0.10% | profit factor n/a | max DD 0.01% over 73.3333 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -1.06 | Sortino -2.01 | Calmar -1.84 | CAGR -26.20% | profit factor n/a | max DD 15.10% over 36.6667 bars

aggregate OOS: mean IS return -0.15% | mean OOS return -0.06% | OOS expectancy Rs -102.33 (7 RT) | IS expectancy Rs -86.14 (26 RT)
walk-forward efficiency: n/a (not computable (IS return <= 0)) | drawdown beats: 9/9 OOS segments
  aggregate OOS strategy (mean across folds) metrics: Sharpe -0.06 | Sortino 0.32 | Calmar 3.50 | CAGR -0.16% | profit factor 0.94 | max DD 0.35% over 53.2222 bars
  aggregate OOS buy-and-hold (mean across folds) metrics: Sharpe -0.99 | Sortino -1.40 | Calmar -0.77 | CAGR -22.89% | profit factor n/a | max DD 17.36% over 52.1111 bars

--- final hold-out (evaluated once, never in any fold) ---
  RELIANCE.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -0.02% vs buy-and-hold +2.86% vs Nifty 11.73% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe -2.07 | Sortino n/a | Calmar -4.20 | CAGR -0.07% | profit factor n/a | max DD 0.02% over 59 bars
    hold-out buy-and-hold metrics: Sharpe 0.53 | Sortino 1.14 | Calmar 1.00 | CAGR +12.59% | profit factor n/a | max DD 12.55% over 22 bars
  TCS.NS (2026-09-30 → 2026-12-29, 60 bars): strategy +0.00% vs buy-and-hold +20.49% vs Nifty 11.73% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 2.58 | Sortino 5.97 | Calmar 14.39 | CAGR +118.74% | profit factor n/a | max DD 8.25% over 20 bars
  INFY.NS (2026-09-30 → 2026-12-29, 60 bars): strategy +0.00% vs buy-and-hold +9.50% vs Nifty 11.73% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 1.29 | Sortino 3.19 | Calmar 3.43 | CAGR +46.38% | profit factor n/a | max DD 13.51% over 23 bars
  hold-out aggregate: strategy -0.01% vs buy-and-hold +10.95% vs Nifty 11.73% | 0 RT | expectancy Rs None | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result
    hold-out aggregate strategy metrics: Sharpe -2.07 | Sortino n/a | Calmar -4.20 | CAGR -0.02% | profit factor n/a | max DD 0.01% over 19.6667 bars
    hold-out aggregate buy-and-hold metrics: Sharpe 1.47 | Sortino 3.43 | Calmar 6.27 | CAGR +59.24% | profit factor n/a | max DD 11.44% over 21.6667 bars

VERDICT: FAIL
  - FAIL: at least 10 OOS round trips overall
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: only 33 round trips overall (IS+OOS) — below the 50-occurrence standard; treat the verdict as provisional
  - NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)
  SETUP DISABLED (negative after-cost OOS expectancy).

=== walk-forward: sma_rsi (mode: delivery) ===
fetched: 730d (requested 270d), interval 1d — fetch window raised from 270d to 730d so the 180d IS + 90d OOS folds fit after the 60-bar hold-out is reserved
fold params: {'is_days': 180, 'oos_days': 90, 'step_days': 90, 'holdout_days': 60, 'unit': 'bars'} | benchmark: Nifty 50 (^NSEI)
rules: parameters fixed from the strategy definition — nothing is tuned on any OOS segment; IS is used only to judge whether the strategy was tradeable in that fold (IS expectancy > 0).

fold 1: IS 2024-12-30 → 2025-09-17 | OOS 2025-09-18 → 2026-01-28
  IS return: +0.06% | OOS return: -0.01% | WFE: -0.167 (likely overfit (< 0.3))
  IS expectancy: Rs 33.11 (5 RT) | OOS expectancy: Rs -171.8 (2 RT) | tradeable in IS: yes
    OOS strategy (mean across symbols) metrics: Sharpe -0.02 | Sortino 0.44 | Calmar 0.53 | CAGR -0.04% | profit factor n/a | max DD 0.35% over 52.3333 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe 0.40 | Sortino 0.80 | Calmar 1.26 | CAGR +7.70% | profit factor n/a | max DD 9.61% over 34.6667 bars

fold 2: IS 2025-05-13 → 2026-01-28 | OOS 2026-01-29 → 2026-06-12
  IS return: +0.08% | OOS return: -0.15% | WFE: -1.875 (likely overfit (< 0.3))
  IS expectancy: Rs 25.02 (10 RT) | OOS expectancy: Rs -220.06 (2 RT) | tradeable in IS: yes
    OOS strategy (mean across symbols) metrics: Sharpe -2.29 | Sortino -1.08 | Calmar -2.79 | CAGR -0.41% | profit factor n/a | max DD 0.15% over 59.3333 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -2.30 | Sortino -2.98 | Calmar -1.73 | CAGR -50.18% | profit factor n/a | max DD 27.36% over 85.0 bars

fold 3: IS 2025-09-18 → 2026-06-12 | OOS 2026-06-15 → 2026-09-29
  IS return: -0.34% | OOS return: -0.28% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -202.5 (5 RT) | OOS expectancy: Rs -212.59 (4 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -1.59 | Sortino -1.43 | Calmar -2.13 | CAGR -0.95% | profit factor n/a | max DD 0.44% over 49.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -1.06 | Sortino -2.01 | Calmar -1.84 | CAGR -26.20% | profit factor n/a | max DD 15.10% over 36.6667 bars

aggregate OOS: mean IS return -0.07% | mean OOS return -0.15% | OOS expectancy Rs -204.26 (8 RT) | IS expectancy Rs -29.84 (20 RT)
walk-forward efficiency: n/a (not computable (IS return <= 0)) | drawdown beats: 9/9 OOS segments
  aggregate OOS strategy (mean across folds) metrics: Sharpe -1.30 | Sortino -0.69 | Calmar -1.47 | CAGR -0.47% | profit factor n/a | max DD 0.31% over 53.5555 bars
  aggregate OOS buy-and-hold (mean across folds) metrics: Sharpe -0.99 | Sortino -1.40 | Calmar -0.77 | CAGR -22.89% | profit factor n/a | max DD 17.36% over 52.1111 bars

--- final hold-out (evaluated once, never in any fold) ---
  RELIANCE.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -0.28% vs buy-and-hold +2.86% vs Nifty 11.73% | 1 RT | expectancy Rs -282.31
    hold-out strategy metrics: Sharpe -3.81 | Sortino -1.85 | Calmar -4.18 | CAGR -1.18% | profit factor n/a | max DD 0.28% over 59 bars
    hold-out buy-and-hold metrics: Sharpe 0.53 | Sortino 1.14 | Calmar 1.00 | CAGR +12.59% | profit factor n/a | max DD 12.55% over 22 bars
  TCS.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -0.30% vs buy-and-hold +20.49% vs Nifty 11.73% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe -2.51 | Sortino -1.68 | Calmar -3.89 | CAGR -1.24% | profit factor n/a | max DD 0.32% over 49 bars
    hold-out buy-and-hold metrics: Sharpe 2.58 | Sortino 5.97 | Calmar 14.39 | CAGR +118.74% | profit factor n/a | max DD 8.25% over 20 bars
  INFY.NS (2026-09-30 → 2026-12-29, 60 bars): strategy -0.57% vs buy-and-hold +9.50% vs Nifty 11.73% | 1 RT | expectancy Rs -509.48
    hold-out strategy metrics: Sharpe -3.58 | Sortino -2.06 | Calmar -3.99 | CAGR -2.38% | profit factor n/a | max DD 0.60% over 59 bars
    hold-out buy-and-hold metrics: Sharpe 1.29 | Sortino 3.19 | Calmar 3.43 | CAGR +46.38% | profit factor n/a | max DD 13.51% over 23 bars
  hold-out aggregate: strategy -0.38% vs buy-and-hold +10.95% vs Nifty 11.73% | 2 RT | expectancy Rs -395.89 | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result
    hold-out aggregate strategy metrics: Sharpe -3.30 | Sortino -1.86 | Calmar -4.02 | CAGR -1.60% | profit factor n/a | max DD 0.40% over 55.6667 bars
    hold-out aggregate buy-and-hold metrics: Sharpe 1.47 | Sortino 3.43 | Calmar 6.27 | CAGR +59.24% | profit factor n/a | max DD 11.44% over 21.6667 bars

VERDICT: FAIL
  - FAIL: at least 10 OOS round trips overall
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: only 28 round trips overall (IS+OOS) — below the 50-occurrence standard; treat the verdict as provisional
  - NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)
  SETUP DISABLED (negative after-cost OOS expectancy).

=== walk-forward: vwap_pullback (mode: intraday) ===
fetched: 60d (requested 270d), interval 5m — intraday bars are limited to ~60 days by the free Yahoo API — window clamped from 270d to 60d
fold params: {'is_sessions': 30, 'oos_sessions': 10, 'step_sessions': 10, 'holdout_sessions': 5, 'unit': 'sessions'} | benchmark: flat/cash (intraday expectancy)
rules: parameters fixed from the strategy definition — nothing is tuned on any OOS segment; IS is used only to judge whether the strategy was tradeable in that fold (IS expectancy > 0).

fold 1: IS 2026-09-30 → 2026-11-13 | OOS 2026-11-16 → 2026-11-30
  IS return: -0.54% | OOS return: +0.12% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -28.02 (57 RT) | OOS expectancy: Rs 25.68 (16 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe 2.33 | Sortino 1.26 | Calmar 16.05 | CAGR +3.20% | profit factor 2.07 | max DD 0.31% over 487.3333 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe 3.78 | Sortino 5.71 | Calmar 50.35 | CAGR +221.08% | profit factor n/a | max DD 4.80% over 313.6667 bars

fold 2: IS 2026-10-15 → 2026-11-30 | OOS 2026-12-01 → 2026-12-14
  IS return: -0.48% | OOS return: -0.22% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -23.96 (59 RT) | OOS expectancy: Rs -24.94 (26 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -4.15 | Sortino -1.20 | Calmar -7.37 | CAGR -5.14% | profit factor 0.74 | max DD 0.47% over 519.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -2.09 | Sortino -3.24 | Calmar 3.11 | CAGR +10.31% | profit factor n/a | max DD 6.53% over 445.3333 bars

fold 3: IS 2026-10-30 → 2026-12-14 | OOS 2026-12-15 → 2026-12-21
  IS return: -0.52% | OOS return: -0.16% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -25.14 (62 RT) | OOS expectancy: Rs -40.39 (12 RT) | tradeable in IS: no
    OOS strategy (mean across symbols) metrics: Sharpe -10.17 | Sortino -3.71 | Calmar -42.99 | CAGR -7.84% | profit factor 0.41 | max DD 0.19% over 329.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -9.86 | Sortino -10.04 | Calmar -14.78 | CAGR -90.21% | profit factor n/a | max DD 6.37% over 352.0 bars

aggregate OOS: mean IS return -0.51% | mean OOS return -0.09% | OOS expectancy Rs -13.38 (54 RT) | IS expectancy Rs -25.67 (178 RT)
walk-forward efficiency: n/a (not computable (IS return <= 0)) | drawdown beats: 9/9 OOS segments
  aggregate OOS strategy (mean across folds) metrics: Sharpe -4.00 | Sortino -1.22 | Calmar -11.44 | CAGR -3.26% | profit factor 1.07 | max DD 0.32% over 445.1111 bars
  aggregate OOS buy-and-hold (mean across folds) metrics: Sharpe -2.72 | Sortino -2.52 | Calmar 12.89 | CAGR +47.06% | profit factor n/a | max DD 5.90% over 370.3333 bars

--- final hold-out (evaluated once, never in any fold) ---
  RELIANCE.NS (2026-12-22 → 2026-12-29, 376 bars): strategy -0.55% vs buy-and-hold -0.61% vs Nifty n/a% | 6 RT | expectancy Rs -91.45
    hold-out strategy metrics: Sharpe -22.81 | Sortino -9.38 | Calmar -44.22 | CAGR -24.26% | profit factor n/a | max DD 0.55% over 375 bars
    hold-out buy-and-hold metrics: Sharpe -2.28 | Sortino -3.72 | Calmar -14.18 | CAGR -26.60% | profit factor n/a | max DD 1.88% over 134 bars
  TCS.NS (2026-12-22 → 2026-12-29, 376 bars): strategy -0.09% vs buy-and-hold -1.50% vs Nifty n/a% | 5 RT | expectancy Rs -18.23
    hold-out strategy metrics: Sharpe -5.82 | Sortino -3.77 | Calmar -35.71 | CAGR -4.50% | profit factor 0.22 | max DD 0.13% over 304 bars
    hold-out buy-and-hold metrics: Sharpe -4.38 | Sortino -6.28 | Calmar -17.57 | CAGR -53.36% | profit factor n/a | max DD 3.04% over 301 bars
  INFY.NS (2026-12-22 → 2026-12-29, 376 bars): strategy -0.22% vs buy-and-hold -2.38% vs Nifty n/a% | 3 RT | expectancy Rs -74.69
    hold-out strategy metrics: Sharpe -10.20 | Sortino -2.23 | Calmar -47.80 | CAGR -10.71% | profit factor n/a | max DD 0.22% over 375 bars
    hold-out buy-and-hold metrics: Sharpe -6.09 | Sortino -9.10 | Calmar -20.64 | CAGR -70.32% | profit factor n/a | max DD 3.41% over 344 bars
  hold-out aggregate: strategy -0.29% vs buy-and-hold -1.50% vs Nifty n/a% | 14 RT | expectancy Rs -61.71 | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result
    hold-out aggregate strategy metrics: Sharpe -12.94 | Sortino -5.13 | Calmar -42.58 | CAGR -13.16% | profit factor 0.22 | max DD 0.30% over 351.3333 bars
    hold-out aggregate buy-and-hold metrics: Sharpe -4.25 | Sortino -6.37 | Calmar -17.47 | CAGR -50.10% | profit factor n/a | max DD 2.77% over 259.6667 bars

VERDICT: FAIL
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)
  SETUP DISABLED (negative after-cost OOS expectancy).
```

(The agent.py run reproduces the backtest.py run: same 8 sections,
same verdicts — 1 SCREEN ONLY, 7 FAIL — and identical aggregate
OOS / hold-out lines; verified by diff on those lines.)

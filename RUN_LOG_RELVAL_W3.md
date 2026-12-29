=== workstream 3: relvol daily long-window test ===
symbols (11): RELIANCE.NS, TCS.NS, INFY.NS, HDFCBANK.NS, ICICIBANK.NS, SBIN.NS, HINDUNILVR.NS, ITC.NS, BAJFINANCE.NS, KOTAKBANK.NS, LT.NS
days=730 (walkforward raises the daily fetch to 730d)
registered: vwap_pullback_daily, vwap_pullback_daily_relvol (mode=delivery)

########## vwap_pullback_daily ##########
_test_variant: status=disabled variant_id=37 diagnosis_id=47 error=None
  summary: {'verdict': 'FAIL', 'is_return_pct': -0.08, 'oos_return_pct': -0.05, 'oos_expectancy_rs': -210.27, 'oos_round_trips': 12, 'wfe': None, 'wfe_label': 'not computable (IS return <= 0)', 'holdout_return_pct': -0.17, 'holdout_expectancy_rs': -503.55, 'holdout_round_trips': 3, 'holdout_verdict': 'FAIL', 'disabled': True, 'verdict_reasons': ['FAIL: OOS expectancy per setup after costs > 0', 'FAIL: walk-forward efficiency >= 0.3 (not likely overfit)', 'NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning', 'DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)', 'NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)']}

=== walk-forward: vwap_pullback_daily (mode: delivery) ===
fetched: 730d (requested 730d), interval 1d — as requested
fold params: {'is_days': 180, 'oos_days': 90, 'step_days': 90, 'holdout_days': 60, 'unit': 'bars'} | benchmark: Nifty 50 (^NSEI)
rules: parameters fixed from the strategy definition — nothing is tuned on any OOS segment; IS is used only to judge whether the strategy was tradeable in that fold (IS expectancy > 0).

fold 1: IS 2024-12-30 → 2025-09-17 | OOS 2025-09-18 → 2026-01-28
  IS return: +0.27% | OOS return: -0.05% | WFE: -0.185 (likely overfit (< 0.3))
  IS expectancy: Rs 174.86 (14 RT) | OOS expectancy: Rs -141.42 (10 RT) | tradeable in IS: yes
  short round trips: IS 0 | OOS 0
  sizing RELIANCE.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing TCS.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing INFY.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing HDFCBANK.NS: fixed-fractional — half-kelly: IS f*=0.1448 from 2 IS round trips (win rate 0.50, avg win Rs 770.20, avg loss Rs 547.16)
  sizing ICICIBANK.NS: half-kelly — half-kelly: IS f*=0.2847 from 2 IS round trips (win rate 0.50, avg win Rs 826.02, avg loss Rs 355.62)
  sizing SBIN.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing HINDUNILVR.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing ITC.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing BAJFINANCE.NS: fixed-fractional — half-kelly: IS f*=0.4714 from 3 IS round trips (win rate 0.67, avg win Rs 901.18, avg loss Rs 527.94)
  sizing KOTAKBANK.NS: fixed-fractional — half-kelly: IS f*=0.2129 from 2 IS round trips (win rate 0.50, avg win Rs 923.44, avg loss Rs 530.30)
  sizing LT.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
    OOS strategy (mean across symbols) metrics: Sharpe -0.39 | Sortino 0.13 | Calmar 0.84 | CAGR -0.12% | profit factor 0.50 | max DD 0.46% over 34.6364 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -0.06 | Sortino 0.42 | Calmar 1.89 | CAGR +0.67% | profit factor n/a | max DD 11.10% over 46.1818 bars

fold 2: IS 2025-05-13 → 2026-01-28 | OOS 2026-01-29 → 2026-06-12
  IS return: -0.21% | OOS return: +0.00% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -141.75 (19 RT) | OOS expectancy: Rs None (0 RT) | tradeable in IS: no
  short round trips: IS 0 | OOS 0
  sizing RELIANCE.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing TCS.NS: fixed-fractional — fixed-fractional: IS expectancy non-positive (f*=0.0) — no measured edge to size on
  sizing INFY.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing HDFCBANK.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing ICICIBANK.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing SBIN.NS: fixed-fractional — half-kelly: IS f*=0.5295 from 3 IS round trips (win rate 0.67, avg win Rs 896.23, avg loss Rs 368.81)
  sizing HINDUNILVR.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing ITC.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing BAJFINANCE.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing KOTAKBANK.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing LT.NS: fixed-fractional — half-kelly: IS f*=0.2038 from 4 IS round trips (win rate 0.50, avg win Rs 709.85, avg loss Rs 420.58)
    OOS strategy (mean across symbols) metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -1.00 | Sortino -1.44 | Calmar -1.01 | CAGR -23.86% | profit factor n/a | max DD 22.04% over 78.3636 bars

fold 3: IS 2025-09-18 → 2026-06-12 | OOS 2026-06-15 → 2026-09-28
  IS return: -0.30% | OOS return: -0.10% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -171.1 (19 RT) | OOS expectancy: Rs -554.52 (2 RT) | tradeable in IS: no
  short round trips: IS 0 | OOS 0
  sizing RELIANCE.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing TCS.NS: fixed-fractional — fixed-fractional: IS expectancy non-positive (f*=0.0) — no measured edge to size on
  sizing INFY.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing HDFCBANK.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing ICICIBANK.NS: fixed-fractional — half-kelly: IS f*=0.2045 from 2 IS round trips (win rate 0.50, avg win Rs 901.29, avg loss Rs 532.72)
  sizing SBIN.NS: fixed-fractional — fixed-fractional: IS expectancy non-positive (f*=0.0) — no measured edge to size on
  sizing HINDUNILVR.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing ITC.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing BAJFINANCE.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing KOTAKBANK.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing LT.NS: fixed-fractional — fixed-fractional: IS expectancy non-positive (f*=0.0) — no measured edge to size on
    OOS strategy (mean across symbols) metrics: Sharpe -1.66 | Sortino -0.63 | Calmar -1.73 | CAGR -0.35% | profit factor n/a | max DD 0.17% over 11.1818 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -0.91 | Sortino -1.44 | Calmar -1.39 | CAGR -18.00% | profit factor n/a | max DD 13.25% over 48.3636 bars

aggregate OOS: mean IS return -0.08% | mean OOS return -0.05% | OOS expectancy Rs -210.27 (12 RT, of which 0 short) | IS expectancy Rs -67.23 (52 RT, of which 0 short)
walk-forward efficiency: n/a (not computable (IS return <= 0)) | drawdown beats: 33/33 OOS segments
  aggregate OOS strategy (mean across folds) metrics: Sharpe -1.03 | Sortino -0.25 | Calmar -0.44 | CAGR -0.16% | profit factor 0.50 | max DD 0.21% over 15.2727 bars
  aggregate OOS buy-and-hold (mean across folds) metrics: Sharpe -0.66 | Sortino -0.82 | Calmar -0.17 | CAGR -13.73% | profit factor n/a | max DD 15.46% over 57.6363 bars

--- final hold-out (evaluated once, never in any fold) ---
  RELIANCE.NS (2026-09-29 → 2026-12-28, 60 bars): strategy -0.46% vs buy-and-hold +4.09% vs Nifty 11.77% | 1 RT | expectancy Rs -463.4
    hold-out strategy metrics: Sharpe -2.90 | Sortino -1.12 | Calmar -4.17 | CAGR -1.93% | profit factor n/a | max DD 0.46% over 59 bars
    hold-out buy-and-hold metrics: Sharpe 0.70 | Sortino 1.46 | Calmar 1.53 | CAGR +18.36% | profit factor n/a | max DD 11.99% over 21 bars
  TCS.NS (2026-09-29 → 2026-12-28, 60 bars): strategy -0.49% vs buy-and-hold +22.63% vs Nifty 11.77% | 1 RT | expectancy Rs -494.03
    hold-out strategy metrics: Sharpe -2.85 | Sortino -1.49 | Calmar -4.17 | CAGR -2.06% | profit factor n/a | max DD 0.49% over 59 bars
    hold-out buy-and-hold metrics: Sharpe 2.82 | Sortino 6.40 | Calmar 16.74 | CAGR +135.59% | profit factor n/a | max DD 8.10% over 20 bars
  INFY.NS (2026-09-29 → 2026-12-28, 60 bars): strategy +0.00% vs buy-and-hold +7.67% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 1.08 | Sortino 2.75 | Calmar 2.69 | CAGR +36.40% | profit factor n/a | max DD 13.51% over 23 bars
  HDFCBANK.NS (2026-09-29 → 2026-12-28, 60 bars): strategy +0.00% vs buy-and-hold +18.66% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 3.12 | Sortino 6.08 | Calmar 15.75 | CAGR +105.14% | profit factor n/a | max DD 6.67% over 11 bars
  ICICIBANK.NS (2026-09-29 → 2026-12-28, 60 bars): strategy +0.00% vs buy-and-hold +27.38% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 3.89 | Sortino 8.80 | Calmar 45.64 | CAGR +176.32% | profit factor n/a | max DD 3.86% over 19 bars
  SBIN.NS (2026-09-29 → 2026-12-28, 60 bars): strategy -0.55% vs buy-and-hold +14.21% vs Nifty 11.77% | 1 RT | expectancy Rs -553.21
    hold-out strategy metrics: Sharpe -2.93 | Sortino -0.92 | Calmar -4.16 | CAGR -2.30% | profit factor n/a | max DD 0.55% over 59 bars
    hold-out buy-and-hold metrics: Sharpe 2.43 | Sortino 3.87 | Calmar 9.56 | CAGR +74.73% | profit factor n/a | max DD 7.82% over 24 bars
  HINDUNILVR.NS (2026-09-29 → 2026-12-28, 60 bars): strategy +0.00% vs buy-and-hold +15.30% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 2.47 | Sortino 5.20 | Calmar 14.37 | CAGR +81.85% | profit factor n/a | max DD 5.69% over 13 bars
  ITC.NS (2026-09-29 → 2026-12-28, 60 bars): strategy -0.31% vs buy-and-hold +12.11% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe -1.82 | Sortino -0.60 | Calmar -3.79 | CAGR -1.29% | profit factor n/a | max DD 0.34% over 53 bars
    hold-out buy-and-hold metrics: Sharpe 1.96 | Sortino 3.52 | Calmar 11.92 | CAGR +61.61% | profit factor n/a | max DD 5.17% over 19 bars
  BAJFINANCE.NS (2026-09-29 → 2026-12-28, 60 bars): strategy -0.00% vs buy-and-hold +11.90% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe -0.00 | Sortino -0.00 | Calmar -0.03 | CAGR -0.01% | profit factor n/a | max DD 0.24% over 59 bars
    hold-out buy-and-hold metrics: Sharpe 1.68 | Sortino 3.69 | Calmar 8.39 | CAGR +60.37% | profit factor n/a | max DD 7.20% over 22 bars
  KOTAKBANK.NS (2026-09-29 → 2026-12-28, 60 bars): strategy +0.00% vs buy-and-hold +27.28% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 4.54 | Sortino 10.36 | Calmar 45.03 | CAGR +175.40% | profit factor n/a | max DD 3.90% over 15 bars
  LT.NS (2026-09-29 → 2026-12-28, 60 bars): strategy -0.10% vs buy-and-hold +12.56% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe -1.03 | Sortino -0.54 | Calmar -1.93 | CAGR -0.40% | profit factor n/a | max DD 0.21% over 51 bars
    hold-out buy-and-hold metrics: Sharpe 2.66 | Sortino 4.58 | Calmar 16.75 | CAGR +64.37% | profit factor n/a | max DD 3.84% over 22 bars
  hold-out aggregate: strategy -0.17% vs buy-and-hold +15.80% vs Nifty 11.77% | 3 RT | expectancy Rs -503.55 | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result
    hold-out aggregate strategy metrics: Sharpe -1.92 | Sortino -0.78 | Calmar -3.04 | CAGR -0.73% | profit factor n/a | max DD 0.21% over 30.9091 bars
    hold-out aggregate buy-and-hold metrics: Sharpe 2.49 | Sortino 5.16 | Calmar 17.12 | CAGR +90.01% | profit factor n/a | max DD 7.07% over 19.0 bars

VERDICT: FAIL
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)
  SETUP DISABLED (negative after-cost OOS expectancy).

--- vwap_pullback_daily: per-symbol OOS (pooled across folds, RT-weighted) ---
symbol          OOS exp Rs  OOS RT  IS exp Rs  IS RT
RELIANCE.NS        -538.85       1    -530.42      4
TCS.NS             -183.08       4    -183.08      8
INFY.NS                n/a       0    -524.27      4
HDFCBANK.NS            n/a       0     -111.5      3
ICICIBANK.NS       -532.72       1      -8.23      6
SBIN.NS             900.57       1     311.73      7
HINDUNILVR.NS          n/a       0     118.43      2
ITC.NS                 n/a       0        n/a      0
BAJFINANCE.NS      -554.52       2      45.17      5
KOTAKBANK.NS           n/a       0     -10.24      3
LT.NS              -170.28       3       -4.3     10

--- vwap_pullback_daily: per-symbol HOLD-OUT (60 bars, evaluated once) ---
symbol            exp Rs   RT   win%     PF  Sharpe  return%
RELIANCE.NS       -463.4    1    0.0    n/a -2.9020843672563474    -0.46
TCS.NS           -494.03    1    0.0    n/a -2.8489692247902014    -0.49
INFY.NS              n/a    0    n/a    n/a     n/a    +0.00
HDFCBANK.NS          n/a    0    n/a    n/a     n/a    +0.00
ICICIBANK.NS         n/a    0    n/a    n/a     n/a    +0.00
SBIN.NS          -553.21    1    0.0    n/a -2.9300348756225145    -0.55
HINDUNILVR.NS        n/a    0    n/a    n/a     n/a    +0.00
ITC.NS               n/a    0    n/a    n/a -1.815450279630175    -0.31
BAJFINANCE.NS        n/a    0    n/a    n/a -0.004931149894181454    -0.00
KOTAKBANK.NS         n/a    0    n/a    n/a     n/a    +0.00
LT.NS                n/a    0    n/a    n/a -1.0278189936505566    -0.10
hold-out aggregate: expectancy Rs -503.55 over 3 RT | return -0.17% vs buy-and-hold 15.8% vs Nifty 11.77% | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result

>>> vwap_pullback_daily HOLD-OUT CONFIRMATION: NOT CONFIRMED — OOS expectancy Rs -210.27 over 12 RT; hold-out expectancy Rs -503.55 over 3 RT (verdict FAIL)

########## vwap_pullback_daily_relvol ##########
_test_variant: status=disabled variant_id=40 diagnosis_id=50 error=None
  summary: {'verdict': 'FAIL', 'is_return_pct': -0.09, 'oos_return_pct': -0.04, 'oos_expectancy_rs': -225.47, 'oos_round_trips': 5, 'wfe': None, 'wfe_label': 'not computable (IS return <= 0)', 'holdout_return_pct': -0.01, 'holdout_expectancy_rs': None, 'holdout_round_trips': 0, 'holdout_verdict': 'FAIL', 'disabled': True, 'verdict_reasons': ['FAIL: at least 10 OOS round trips overall', 'FAIL: OOS expectancy per setup after costs > 0', 'FAIL: walk-forward efficiency >= 0.3 (not likely overfit)', 'NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning', 'DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)', 'NOTE: only 35 round trips overall (IS+OOS) — below the 50-occurrence standard; treat the verdict as provisional', 'NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)']}

=== walk-forward: vwap_pullback_daily_relvol (mode: delivery) ===
fetched: 730d (requested 730d), interval 1d — as requested
fold params: {'is_days': 180, 'oos_days': 90, 'step_days': 90, 'holdout_days': 60, 'unit': 'bars'} | benchmark: Nifty 50 (^NSEI)
rules: parameters fixed from the strategy definition — nothing is tuned on any OOS segment; IS is used only to judge whether the strategy was tradeable in that fold (IS expectancy > 0).

fold 1: IS 2024-12-30 → 2025-09-17 | OOS 2025-09-18 → 2026-01-28
  IS return: +0.20% | OOS return: -0.04% | WFE: -0.2 (likely overfit (< 0.3))
  IS expectancy: Rs 165.2 (8 RT) | OOS expectancy: Rs -144.64 (4 RT) | tradeable in IS: yes
  short round trips: IS 0 | OOS 0
  sizing RELIANCE.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing TCS.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing INFY.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing HDFCBANK.NS: fixed-fractional — half-kelly: IS f*=0.1448 from 2 IS round trips (win rate 0.50, avg win Rs 770.20, avg loss Rs 547.16)
  sizing ICICIBANK.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing SBIN.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing HINDUNILVR.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing ITC.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing BAJFINANCE.NS: fixed-fractional — fixed-fractional: IS expectancy non-positive (f*=0.0) — no measured edge to size on
  sizing KOTAKBANK.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing LT.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
    OOS strategy (mean across symbols) metrics: Sharpe -1.05 | Sortino -0.38 | Calmar 0.45 | CAGR -0.10% | profit factor n/a | max DD 0.22% over 26.3636 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -0.06 | Sortino 0.42 | Calmar 1.89 | CAGR +0.67% | profit factor n/a | max DD 11.10% over 46.1818 bars

fold 2: IS 2025-05-13 → 2026-01-28 | OOS 2026-01-29 → 2026-06-12
  IS return: -0.23% | OOS return: +0.00% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -243.64 (11 RT) | OOS expectancy: Rs None (0 RT) | tradeable in IS: no
  short round trips: IS 0 | OOS 0
  sizing RELIANCE.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing TCS.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing INFY.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing HDFCBANK.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing ICICIBANK.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing SBIN.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing HINDUNILVR.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing ITC.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing BAJFINANCE.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing KOTAKBANK.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing LT.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
    OOS strategy (mean across symbols) metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0.0 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -1.00 | Sortino -1.44 | Calmar -1.01 | CAGR -23.86% | profit factor n/a | max DD 22.04% over 78.3636 bars

fold 3: IS 2025-09-18 → 2026-06-12 | OOS 2026-06-15 → 2026-09-28
  IS return: -0.23% | OOS return: -0.07% | WFE: n/a (not computable (IS return <= 0))
  IS expectancy: Rs -230.44 (11 RT) | OOS expectancy: Rs -548.76 (1 RT) | tradeable in IS: no
  short round trips: IS 0 | OOS 0
  sizing RELIANCE.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing TCS.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing INFY.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing HDFCBANK.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing ICICIBANK.NS: fixed-fractional — half-kelly: IS f*=0.2045 from 2 IS round trips (win rate 0.50, avg win Rs 901.29, avg loss Rs 532.72)
  sizing SBIN.NS: fixed-fractional — fixed-fractional: IS expectancy non-positive (f*=0.0) — no measured edge to size on
  sizing HINDUNILVR.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing ITC.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing BAJFINANCE.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing KOTAKBANK.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
  sizing LT.NS: fixed-fractional — fixed-fractional: IS expectancy missing — no IS round trips with both wins and losses to measure from
    OOS strategy (mean across symbols) metrics: Sharpe -2.12 | Sortino -1.08 | Calmar -2.84 | CAGR -0.25% | profit factor n/a | max DD 0.08% over 11.2727 bars
    OOS buy-and-hold (mean across symbols) metrics: Sharpe -0.91 | Sortino -1.44 | Calmar -1.39 | CAGR -18.00% | profit factor n/a | max DD 13.25% over 48.3636 bars

aggregate OOS: mean IS return -0.09% | mean OOS return -0.04% | OOS expectancy Rs -225.47 (5 RT, of which 0 short) | IS expectancy Rs -129.78 (30 RT, of which 0 short)
walk-forward efficiency: n/a (not computable (IS return <= 0)) | drawdown beats: 33/33 OOS segments
  aggregate OOS strategy (mean across folds) metrics: Sharpe -1.59 | Sortino -0.73 | Calmar -1.20 | CAGR -0.12% | profit factor n/a | max DD 0.10% over 12.5454 bars
  aggregate OOS buy-and-hold (mean across folds) metrics: Sharpe -0.66 | Sortino -0.82 | Calmar -0.17 | CAGR -13.73% | profit factor n/a | max DD 15.46% over 57.6363 bars

--- final hold-out (evaluated once, never in any fold) ---
  RELIANCE.NS (2026-09-29 → 2026-12-28, 60 bars): strategy +0.00% vs buy-and-hold +4.09% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 0.70 | Sortino 1.46 | Calmar 1.53 | CAGR +18.36% | profit factor n/a | max DD 11.99% over 21 bars
  TCS.NS (2026-09-29 → 2026-12-28, 60 bars): strategy +0.00% vs buy-and-hold +22.63% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 2.82 | Sortino 6.40 | Calmar 16.74 | CAGR +135.59% | profit factor n/a | max DD 8.10% over 20 bars
  INFY.NS (2026-09-29 → 2026-12-28, 60 bars): strategy +0.00% vs buy-and-hold +7.67% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 1.08 | Sortino 2.75 | Calmar 2.69 | CAGR +36.40% | profit factor n/a | max DD 13.51% over 23 bars
  HDFCBANK.NS (2026-09-29 → 2026-12-28, 60 bars): strategy +0.00% vs buy-and-hold +18.66% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 3.12 | Sortino 6.08 | Calmar 15.75 | CAGR +105.14% | profit factor n/a | max DD 6.67% over 11 bars
  ICICIBANK.NS (2026-09-29 → 2026-12-28, 60 bars): strategy +0.00% vs buy-and-hold +27.38% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 3.89 | Sortino 8.80 | Calmar 45.64 | CAGR +176.32% | profit factor n/a | max DD 3.86% over 19 bars
  SBIN.NS (2026-09-29 → 2026-12-28, 60 bars): strategy +0.00% vs buy-and-hold +14.21% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 2.43 | Sortino 3.87 | Calmar 9.56 | CAGR +74.73% | profit factor n/a | max DD 7.82% over 24 bars
  HINDUNILVR.NS (2026-09-29 → 2026-12-28, 60 bars): strategy +0.00% vs buy-and-hold +15.30% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 2.47 | Sortino 5.20 | Calmar 14.37 | CAGR +81.85% | profit factor n/a | max DD 5.69% over 13 bars
  ITC.NS (2026-09-29 → 2026-12-28, 60 bars): strategy +0.00% vs buy-and-hold +12.11% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 1.96 | Sortino 3.52 | Calmar 11.92 | CAGR +61.61% | profit factor n/a | max DD 5.17% over 19 bars
  BAJFINANCE.NS (2026-09-29 → 2026-12-28, 60 bars): strategy +0.00% vs buy-and-hold +11.90% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 1.68 | Sortino 3.69 | Calmar 8.39 | CAGR +60.37% | profit factor n/a | max DD 7.20% over 22 bars
  KOTAKBANK.NS (2026-09-29 → 2026-12-28, 60 bars): strategy +0.00% vs buy-and-hold +27.28% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe n/a | Sortino n/a | Calmar n/a | CAGR +0.00% | profit factor n/a | max DD 0.00% over 0 bars
    hold-out buy-and-hold metrics: Sharpe 4.54 | Sortino 10.36 | Calmar 45.03 | CAGR +175.40% | profit factor n/a | max DD 3.90% over 15 bars
  LT.NS (2026-09-29 → 2026-12-28, 60 bars): strategy -0.10% vs buy-and-hold +12.56% vs Nifty 11.77% | 0 RT | expectancy Rs None
    hold-out strategy metrics: Sharpe -1.03 | Sortino -0.54 | Calmar -1.93 | CAGR -0.40% | profit factor n/a | max DD 0.21% over 51 bars
    hold-out buy-and-hold metrics: Sharpe 2.66 | Sortino 4.58 | Calmar 16.75 | CAGR +64.37% | profit factor n/a | max DD 3.84% over 22 bars
  hold-out aggregate: strategy -0.01% vs buy-and-hold +15.80% vs Nifty 11.77% | 0 RT | expectancy Rs None | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result
    hold-out aggregate strategy metrics: Sharpe -1.03 | Sortino -0.54 | Calmar -1.93 | CAGR -0.04% | profit factor n/a | max DD 0.02% over 4.6364 bars
    hold-out aggregate buy-and-hold metrics: Sharpe 2.49 | Sortino 5.16 | Calmar 17.12 | CAGR +90.01% | profit factor n/a | max DD 7.07% over 19.0 bars

VERDICT: FAIL
  - FAIL: at least 10 OOS round trips overall
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - NOTE: walk-forward efficiency not computable — mean IS return <= 0, so OOS/IS has no meaning
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  - NOTE: only 35 round trips overall (IS+OOS) — below the 50-occurrence standard; treat the verdict as provisional
  - NOTE: final hold-out does not confirm (hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result)
  SETUP DISABLED (negative after-cost OOS expectancy).

--- vwap_pullback_daily_relvol: per-symbol OOS (pooled across folds, RT-weighted) ---
symbol          OOS exp Rs  OOS RT  IS exp Rs  IS RT
RELIANCE.NS            n/a       0    -549.15      1
TCS.NS             -491.53       1    -491.53      2
INFY.NS            -454.89       1    -493.87      5
HDFCBANK.NS            n/a       0     -54.51      3
ICICIBANK.NS       -532.72       1     -54.72      3
SBIN.NS             900.57       1     426.94      6
HINDUNILVR.NS          n/a       0    -537.91      1
ITC.NS                 n/a       0        n/a      0
BAJFINANCE.NS      -548.76       1    -171.04      4
KOTAKBANK.NS           n/a       0     187.53      2
LT.NS                  n/a       0    -426.24      3

--- vwap_pullback_daily_relvol: per-symbol HOLD-OUT (60 bars, evaluated once) ---
symbol            exp Rs   RT   win%     PF  Sharpe  return%
RELIANCE.NS          n/a    0    n/a    n/a     n/a    +0.00
TCS.NS               n/a    0    n/a    n/a     n/a    +0.00
INFY.NS              n/a    0    n/a    n/a     n/a    +0.00
HDFCBANK.NS          n/a    0    n/a    n/a     n/a    +0.00
ICICIBANK.NS         n/a    0    n/a    n/a     n/a    +0.00
SBIN.NS              n/a    0    n/a    n/a     n/a    +0.00
HINDUNILVR.NS        n/a    0    n/a    n/a     n/a    +0.00
ITC.NS               n/a    0    n/a    n/a     n/a    +0.00
BAJFINANCE.NS        n/a    0    n/a    n/a     n/a    +0.00
KOTAKBANK.NS         n/a    0    n/a    n/a     n/a    +0.00
LT.NS                n/a    0    n/a    n/a -1.0278189936505566    -0.10
hold-out aggregate: expectancy Rs None over 0 RT | return -0.01% vs buy-and-hold 15.8% vs Nifty 11.77% | verdict FAIL — hold-out expectancy <= 0 or < 10 round trips — does not confirm the walk-forward result

>>> vwap_pullback_daily_relvol HOLD-OUT CONFIRMATION: NOT CONFIRMED — OOS expectancy Rs -225.47 over 5 RT; hold-out expectancy Rs None over 0 RT (verdict FAIL)

########## intraday history probe (free Yahoo API) ##########
_fetch_yahoo_bars(RELIANCE.NS, days=90, interval='5m') FAILED: fetch(RELIANCE.NS, 5m, 90d) failed: 422 Client Error: Unprocessable Entity for url: https://query1.finance.yahoo.com/v8/finance/chart/RELIANCE.NS?period1=1790795452&period2=1798571452&interval=5m
_fetch_yahoo_bars(RELIANCE.NS, days=60, interval='15m') FAILED: fetch(RELIANCE.NS, 15m, 60d) failed: 422 Client Error: Unprocessable Entity for url: https://query1.finance.yahoo.com/v8/finance/chart/RELIANCE.NS?period1=1793387453&period2=1798571453&interval=15m

########## strategy_variants rows (verification) ##########
  id=37 vwap_pullback_daily parent=vwap_pullback mode=mutation status=disabled OOS exp Rs -210.27 over 12 RT | WFE None | hold-out return -0.17%
    change_made: Daily clone of vwap_pullback: same evaluate logic (_eval_vwap_pullback) run in delivery mode on 1d bars. VWAP becomes the cumulative VWAP from the start of each replayed segment (no session VWAP exist
    hypothesis: If the VWAP-pullback edge is real (not an intraday-window artefact), the same rules should show positive OOS expectancy on daily bars over a 730-day walk-forward; if the edge is intraday-only, the dai
  id=40 vwap_pullback_daily_relvol parent=vwap_pullback mode=mutation status=disabled OOS exp Rs -225.47 over 5 RT | WFE None | hold-out return -0.01%
    change_made: Daily clone of vwap_pullback plus the relative-volume filter (innovator._eval_relvol, mult=1.5, window=20): entry only when the entry bar's volume is >= 1.5x the 20-bar average volume before it. Same 
    hypothesis: The intraday relvol variant showed OOS +Rs 1.80/trade over 32 RT but the hold-out did not confirm it. If relative volume is a genuine edge, the filter should also lift OOS expectancy on daily bars ove
  rows found for the two daily variants: 2

########## comparison verdict ##########
  vwap_pullback_daily: OOS exp Rs -210.27 over 12 RT | WFE None (not computable (IS return <= 0)) | verdict FAIL | hold-out exp Rs -503.55 over 3 RT (FAIL) | hold-out confirmed: False
  vwap_pullback_daily_relvol: OOS exp Rs -225.47 over 5 RT | WFE None (not computable (IS return <= 0)) | verdict FAIL | hold-out exp Rs None over 0 RT (FAIL) | hold-out confirmed: False
  intraday reference (from prior workstreams, NOT re-run here): vwap_pullback baseline OOS -Rs 0.83/trade, 36 RT, 3 symbols, FAIL; vwap_pullback_relvol OOS +Rs 1.80/trade, 32 RT, hold-out NOT confirmed.
_fetch_yahoo_bars days=60 interval=5m: FAILED: fetch(RELIANCE.NS, 5m, 60d) failed: 422 Client Error: Unprocessable Entity for url: https://query1.finance.yahoo.com/v8/finance/chart/RELIANCE.NS?period1=179338
_fetch_yahoo_bars days=61 interval=5m: FAILED: fetch(RELIANCE.NS, 5m, 61d) failed: 422 Client Error: Unprocessable Entity for url: https://query1.finance.yahoo.com/v8/finance/chart/RELIANCE.NS?period1=179330
_fetch_yahoo_bars 5m/15m days=59 interval=15m: 976 bars, 39 sessions, 2026-11-02 -> 2026-12-29
_fetch_yahoo_bars 5m/15m days=30 interval=15m: 526 bars, 21 sessions, 2026-11-30 -> 2026-12-29
_fetch_yahoo_bars days=90 interval=15m: FAILED: fetch(RELIANCE.NS, 15m, 90d) failed: 422 Client Error: Unprocessable Entity for url: https://query1.finance.yahoo.com/v8/finance/chart/RELIANCE.NS?period1=17907
market.get_intraday 5m 60d: 4443 bars, 60 sessions, 2026-09-30 -> 2026-12-29
market.get_intraday 15m 60d: 1501 bars, 60 sessions, 2026-09-30 -> 2026-12-29

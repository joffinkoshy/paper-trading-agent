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

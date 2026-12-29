# RUN_LOG_RELVAL.md — Relvol variant validation (v5 follow-up)

Paper trading only. Real terminal outputs. Coordinator: 30 Dec 2026 ~00:45 IST.
Nothing pushed to GitHub. Question: does the VWAP-pullback + relative-volume
edge (+₹1.80/trade OOS, 32 RT, 3 symbols) hold up on more symbols and longer
windows, or was it a small-sample fluke?

## Answer up front: FLUKE. No edge anywhere.

On 11 symbols the relvol ≥1.5× variant is OOS **−₹17.54/trade over 118 RT**,
hold-out −₹75.60 over 34 RT — FAIL, DISABLED. No threshold (1.25× / 1.5× /
1.75× / band 1.0–1.5× / stacked with ADX) is positive. On daily bars over
730 days the relvol clone is −₹225.47 over 5 RT. The 3-symbol +₹1.80 was a
narrow-universe / small-sample artefact.

## Workstream 1 — expanded-symbol intraday (11 symbols)

`.venv/bin/python agent.py innovate --strategy vwap_pullback --rounds 1
--symbols RELIANCE.NS,TCS.NS,INFY.NS,HDFCBANK.NS,ICICIBANK.NS,SBIN.NS,
HINDUNILVR.NS,ITC.NS,BAJFINANCE.NS,KOTAKBANK.NS,LT.NS` — exit 0.
All 11 symbols fetched via the WF harness: 2026-09-30 → 2026-12-29,
60 sessions each, ~4,429–4,443 bars/symbol. No fetch failures.
Folds: IS 09-30→11-13 / OOS 11-16→11-30; IS 10-15→11-30 / OOS 12-01→12-14;
IS 10-30→12-14 / OOS 12-15→12-21; hold-out 12-22→12-29 (5 sessions).

| | 3 symbols (prior) | 11 symbols (this run) |
|---|---|---|
| Baseline OOS expectancy | −₹0.83 / 36 RT | **−₹19.71 / 138 RT**, FAIL |
| relvol ≥1.5× OOS expectancy | +₹1.80 / 32 RT | **−₹17.54 / 118 RT**, FAIL, DISABLED |
| relvol hold-out | −₹100.07 | **−₹75.60 / 34 RT** (baseline −₹61.66 / 40 RT) |
| Condition discovery relvol 1.0–1.5× | +₹16.68 / 46 RT | **−₹24.71 / 209 RT** |

All 5 mutations DISABLED, 0 kept. IS expectancy negative in every fold for
both variants (WFE not computable anywhere); most recent OOS fold (15–21 Dec)
worst for both (baseline −₹43.05, relvol −₹41.87).
Condition discovery on 11 symbols: baseline plain replay −₹26.80 / 350 RT;
**supported conditions: none**. Every band negative (ADX 20–25 −₹20.22/216,
ADX ≥25 −₹37.48/225, relvol ≥1.5× −₹29.57/295, ATR bands −₹17.87 to −₹31.59).
Per-symbol relvol OOS: positive only on SBIN (+₹64.64/11 RT, PF 2.08, win
63.6%), TCS (+₹34.60/7), INFY (+₹17.86/9), HINDUNILVR (+₹9.56/13); worst
HDFCBANK (−₹79.54/16), KOTAKBANK (−₹69.76/12), ICICIBANK (−₹43.15/9).
**Hold-out: every symbol negative for both variants** — all four OOS-positive
relvol symbols flip (SBIN −₹82.98, 0% win). Aggregate OOS win/PF: baseline
29.6% / 0.87; relvol 32.8% / 0.98. Hold-out win/PF: baseline 14.9% / 0.20;
relvol 9.4% / 0.18. No short round trips anywhere. Buy-and-hold was negative
on 8 of 11 symbols and the strategy loses before costs too, so it is not
purely a cost problem. Full log: RUN_LOG_RELVAL_W1.md (490 lines).

## Workstream 2 — threshold sensitivity + stacking (11 symbols, one process)

Driver: validate_relvol.py. Same fetched data for all five variants
(2026-09-30 → 2026-12-29, 60 sessions). All verdicts FAIL, WFE n/a (mean IS
return ≤ 0), every hold-out FAIL with negative expectancy.

| Variant | Threshold | OOS expectancy | OOS RT | OOS return | Hold-out expectancy | Hold-out RT | Status |
|---|---|---|---|---|---|---|---|
| vwap_pullback_relvol_125 | 1.25× | −₹18.35 | 132 | −0.08% | −₹68.80 | 37 | disabled |
| vwap_pullback_relvol_175 | 1.75× | −₹11.65 | 106 | −0.04% | −₹77.36 | 29 | disabled |
| vwap_pullback_relvol_band_1_1_5 | 1.0–1.5× band | −₹29.02 | 87 | −0.08% | −₹46.56 | 20 | disabled |
| vwap_pullback_relvol_adx | 1.5× + ADX gate | −₹17.54 | 118 | −0.07% | −₹75.60 | 34 | disabled |
| vwap_pullback_relvol (re-run) | 1.5× | −₹17.54 | 118 | −0.07% | −₹75.60 | 34 | disabled |

Expectancy improves monotonically as the threshold tightens
(−18.35 → −17.54 → −11.65) but never crosses zero: a gradient toward zero,
not a cliff and not a plateau of edge. The 1.0–1.5× band is worst (−₹29.02):
moderate-volume bounces are the worst entries, which supports the *direction*
of the surge idea (surges lose less than moderate volume) — but "loses less"
is still losing. Stacked ADX + 1.5× is bit-identical to plain 1.5× (expected:
`_eval_vwap_pullback` already applies `_adx_gate` itself, so the extra gate
is a documented no-op). Best variant (1.75×) per-symbol OOS: SBIN +₹97.41/9,
TCS +₹60.15/6, HINDUNILVR +₹9.56/13, INFY +₹1.72/7 positive; but SBIN and
TCS are both negative in the hold-out (−₹84.55, −₹19.37). Full log:
RUN_LOG_RELVAL_W2.md. Driver kept in repo: validate_relvol.py.

## Workstream 3 — daily long-window test (730 days, 11 symbols)

Driver: validate_relvol_daily.py. Daily clone reuses the parent evaluate
unchanged with mode="delivery" (read `_eval_vwap_pullback` first: it contains
no intraday-specific logic; the 15:15 square-off and shorting live in
`backtest_symbol`, gated on mode == "intraday"). VWAP on daily bars is the
cumulative (anchored) VWAP from the start of each replayed segment — the
anchor resets at every IS/OOS/hold-out segment start. No parameter changed.
No 15:15 square-off on daily bars; delivery never shorts. All 11 symbols
returned daily data. Folds: IS 2024-12-30→2025-09-17 / OOS 2025-09-18→
2026-01-28; IS 2025-05-13→2026-01-28 / OOS 2026-01-29→2026-06-12; IS
2025-09-18→2026-06-12 / OOS 2026-06-15→2026-09-28. Hold-out 2026-09-29→
2026-12-28 (60 bars). Nifty 50 +11.77% over the hold-out.

- **vwap_pullback_daily (baseline clone): FAIL, DISABLED.** OOS −₹210.27 / 12 RT
  (IS −₹67.23 / 52 RT); mean OOS return −0.05%; WFE not computable (mean IS
  return −0.08% ≤ 0); OOS Sharpe −1.03, profit factor 0.50. Per-symbol OOS:
  SBIN +₹900.57 (1 RT — the only positive symbol, on a single trade),
  RELIANCE −₹538.85 (1), ICICIBANK −₹532.72 (1), BAJFINANCE −₹554.52 (2),
  TCS −₹183.08 (4), LT −₹170.28 (3); INFY, HDFCBANK, ITC, KOTAKBANK 0 RT.
  Fold 2 OOS had 0 round trips. **Hold-out NOT CONFIRMED: −₹503.55 / 3 RT,
  all losers, win rate 0%, return −0.17% vs buy-and-hold +15.80%.**
- **vwap_pullback_daily_relvol (1.5× filter): FAIL, DISABLED.** OOS −₹225.47 /
  5 RT (IS −₹129.78 / 30 RT); OOS Sharpe −1.59. Only 35 RT total (IS+OOS),
  below the 50-occurrence standard. Per-symbol OOS: SBIN +₹900.57 (1, same
  single trade), TCS −₹491.53 (1), INFY −₹454.89 (1), ICICIBANK −₹532.72 (1),
  BAJFINANCE −₹548.76 (1); six symbols 0 OOS RT. **Hold-out NOT CONFIRMED:
  0 round trips in the entire 60-bar hold-out across all 11 symbols.**
  The filter cut OOS trades 12 → 5 and made expectancy slightly worse.
- **Scale caution:** daily ₹/trade magnitudes (−₹200 to −₹550) are NOT
  comparable to intraday (−₹0.83 / +₹1.80) — daily stops are far wider, so
  risk rupees per trade are far larger. The comparison is about sign and
  confirmation, not magnitude.
- The setup barely fires on daily bars (12 and 5 OOS RT across 11 symbols ×
  3 folds) — VWAP-pullback as defined is an intraday-frequency setup.

Intraday history probe (free Yahoo API): 5m/90d, 5m/60d, 15m/60d, 15m/90d
via explicit timestamp ranges all **HTTP 422** (Yahoo rejects the request
outright). 15m/59d works: 976 bars, 39 sessions, 2026-11-02 → 2026-12-29.
`market.get_intraday` (range form, the path the harness uses): 5m/60d →
4,443 bars, 60 sessions, 2026-09-30 → 2026-12-29; 15m/60d → 1,501 bars,
60 sessions, same window. **Maximum free intraday history is 60 sessions;
no free route returns more.** Full log: RUN_LOG_RELVAL_W3.md (321 lines).
Driver kept in repo: validate_relvol_daily.py.

## Coordinator verification (fresh process, 30 Dec 2026 ~00:45 IST, exit 0)

Re-registered `vwap_pullback_relvol` from innovator internals and re-ran
walk-forward on the 11 symbols (no DB writes — no duplicate rows):

```
VERIFY relvol 1.5x 11 symbols: verdict FAIL, is_return -0.26%,
oos_return -0.07%, oos_expectancy_rs -17.54, oos_round_trips 118,
wfe None ('not computable (IS return <= 0)'), holdout_return -0.23%,
holdout_expectancy_rs -75.6, holdout_round_trips 34, holdout FAIL,
disabled True
window: days_requested 270, days_fetched 60, interval 5m, 3 folds
 fold 1 OOS 2026-11-16 → 2026-11-30 exp -6.66 RT 57
 fold 2 OOS 2026-12-01 → 2026-12-14 exp -19.72 RT 39
 fold 3 OOS 2026-12-15 → 2026-12-21 exp -41.87 RT 22
```

Reproduces W1 and W2 exactly. `strategy_variants` now holds 47 rows
(35 → 47 in this validation; relvol rows include the original 3-symbol
+₹1.80/32 ACTIVE row and the new 11-symbol −₹17.54/118 DISABLED rows).

## Open flag (not from these workstreams)

The table also contains stacked-variant rows (`vwap_pullback_relvol_skip_ranging_target_2r`
+₹45.33/6 RT, `..._tight_stop` +₹37.13/6, `..._adx_gate` +₹45.33/6,
`vwap_pullback_relvol_target_2r` +₹34.60/7 — all DISABLED) whose provenance
is not any of the three workstreams here (they imply a multi-round mutate
run elsewhere). Positive expectancy but only 6–7 round trips — below the
10-RT keep rule and far below any significance bar. Do not treat them as
evidence; their origin should be checked before anyone re-tests them.

## Verdict for the Portfolio Manager

**Never approve any relvol variant of vwap_pullback.** No variant has a
positive OOS expectancy on the 11-symbol universe, no hold-out confirms
anything, and the daily test fails outright. The relvol line of investigation
for vwap_pullback should be dropped. The system worked as designed: a
promising small-sample lead was tested harder and killed by the evidence.

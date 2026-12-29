# RUN_LOG_RELVAL_W1.md — relvol-variant validation, workstream 1 (expanded 11-symbol universe)

Paper trading only. Real terminal outputs, appended by the W1 subagent
(30 Dec 2026, ~00:40 IST). Nothing pushed to GitHub. No real money,
no credentials, no paid APIs, no API keys.

## Scope

- Strategy: `vwap_pullback` (intraday, 5m bars) and its relvol variant
  (entry only when volume >= 1.5x the 20-bar average).
- Universe (11 symbols): RELIANCE.NS, TCS.NS, INFY.NS, HDFCBANK.NS,
  ICICIBANK.NS, SBIN.NS, HINDUNILVR.NS, ITC.NS, BAJFINANCE.NS,
  KOTAKBANK.NS, LT.NS.
- Walk-forward: intraday folds IS 30 sessions / OOS 10 / step 10,
  hold-out 5 sessions (backtest.py defaults).
- Prior 3-symbol results (RUN_LOG_INNOVATOR.md): baseline WF FAIL,
  OOS -Rs 0.83/trade over 36 RT; relvol variant OOS +Rs 1.80/trade
  over 32 RT, hold-out NOT confirming (-Rs 100.07); condition discovery
  relvol 1.0-1.5x -> +Rs 16.68/trade over 46 RT.
- All fetches go through the WF harness / innovator (backtest._fetch_bars,
  range 60d for intraday), never raw market.get_intraday defaults.

## Pre-run state

- strategy_variants rows before this run: 35.
- Latest stored relvol row: `vwap_pullback_relvol` | active |
  OOS expectancy Rs 1.80 | 32 RT (the 3-symbol run).


## Fetched window (recorded 30 Dec 2026 ~00:42 IST)

`backtest._fetch_bars(symbol, 60, "5m")` — i.e. market.get_intraday
range 60d — for all 11 symbols. **No symbol failed to fetch.**

| symbol | bars | sessions | first bar | last bar |
|---|---|---|---|---|
| RELIANCE.NS | 4443 | 60 | 2026-09-30 09:15 | 2026-12-29 15:30 |
| TCS.NS | 4436 | 60 | 2026-09-30 09:15 | 2026-12-29 15:30 |
| INFY.NS | 4437 | 60 | 2026-09-30 09:15 | 2026-12-29 15:30 |
| HDFCBANK.NS | 4439 | 60 | 2026-09-30 09:15 | 2026-12-29 15:30 |
| ICICIBANK.NS | 4429 | 60 | 2026-09-30 09:15 | 2026-12-29 15:30 |
| SBIN.NS | 4435 | 60 | 2026-09-30 09:15 | 2026-12-29 15:30 |
| HINDUNILVR.NS | 4438 | 60 | 2026-09-30 09:15 | 2026-12-29 15:30 |
| ITC.NS | 4442 | 60 | 2026-09-30 09:15 | 2026-12-29 15:30 |
| BAJFINANCE.NS | 4440 | 60 | 2026-09-30 09:15 | 2026-12-29 15:30 |
| KOTAKBANK.NS | 4438 | 60 | 2026-09-30 09:15 | 2026-12-29 15:30 |
| LT.NS | 4434 | 60 | 2026-09-30 09:15 | 2026-12-29 15:30 |

Window: **2026-09-30 → 2026-12-29, 60 sessions per symbol.**
Walk-forward split: 3 folds (IS 30 / OOS 10 / step 10) + 5-session
hold-out **2026-12-22 → 2026-12-29**.

Fold ranges (identical for baseline and relvol — same fetched bars):
- Fold 1: IS 2026-09-30 → 2026-11-13 | OOS 2026-11-16 → 2026-11-30
- Fold 2: IS 2026-10-15 → 2026-11-30 | OOS 2026-12-01 → 2026-12-14
- Fold 3: IS 2026-10-30 → 2026-12-14 | OOS 2026-12-15 → 2026-12-21

## 1. innovate, rounds 1, 11 symbols (exit 0)

Command: `.venv/bin/python agent.py innovate --strategy vwap_pullback
--rounds 1 --symbols <11 above>` (CLI accepts --symbols; no direct
mutate() call needed). Full verbatim output in the appendix below.

- Baseline WF: **FAIL, OOS expectancy −Rs 19.71 over 138 RT**,
  OOS return −0.09%, WFE n/a (mean IS return ≤ 0), hold-out −0.22%
  (Rs −61.66, 40 RT). Diagnosis: costs explain ~82.0% of the loss
  (Rs 1,983.28); the signal itself lost money before costs, so this is
  not a cost-only failure. Regime trending on 6/9 symbols with a known
  regime (RELIANCE, HDFCBANK, ICICIBANK, SBIN, KOTAKBANK, LT trending;
  TCS, INFY, ITC ranging; HINDUNILVR and BAJFINANCE regime unknown).
  Buy-and-hold negative on 8 of 11 symbols.
- Round 1 variants (all DISABLED, 0 kept):
  - `vwap_pullback_adx_gate`: −Rs 19.71 / 138 RT, hold-out −0.22%
    (Rs −61.66, 40 RT)
  - **`vwap_pullback_relvol` (≥1.5x): −Rs 17.54 / 118 RT**,
    OOS return −0.07%, hold-out −0.23% (**Rs −75.60, 34 RT**)
  - `vwap_pullback_tight_stop`: −Rs 23.53 / 165 RT, hold-out −0.22%
    (Rs −51.36, 47 RT)
  - `vwap_pullback_skip_ranging`: −Rs 33.03 / 84 RT, hold-out −0.17%
    (Rs −70.36, 27 RT)
  - `vwap_pullback_target_2r`: −Rs 19.71 / 138 RT (no-op, as before),
    hold-out −0.22% (Rs −61.66, 40 RT)
- relvol was the best of the five (least negative) but still negative,
  so it was DISABLED under the keep rule (OOS expectancy > 0 and
  ≥ 10 RT). The 3-symbol +Rs 1.80 edge did **not** survive the
  11-symbol universe: it flipped to −Rs 17.54.

Fold-level OOS expectancy (baseline / relvol):
- Fold 1 (OOS 16–30 Nov): −Rs 8.14 / 65 RT | −Rs 6.66 / 57 RT
- Fold 2 (OOS 1–14 Dec): −Rs 21.41 / 44 RT | −Rs 19.72 / 39 RT
- Fold 3 (OOS 15–21 Dec): −Rs 43.05 / 29 RT | −Rs 41.87 / 22 RT
- IS expectancy was negative in **every** fold for both (baseline
  −22.88 / −19.28 / −15.48; relvol −26.26 / −17.80 / −13.83), so no
  fold was "tradeable" by the IS > 0 rule and WFE is not computable
  anywhere. The most recent OOS segment is the worst for both.

## 2. Per-symbol results (pooled across the 3 OOS folds)

Method: per-symbol OOS expectancy pooled as
sum(exp × RT)/sum(RT) over folds; win rate / profit factor are
RT-weighted means of the per-fold `oos_metrics`; Sharpe is the simple
mean across folds of the harness's own segment Sharpe (annualised at
5-min frequency, 252×78 periods/year — these magnitudes are the
harness's own computation and are NOT comparable to daily Sharpe;
do not over-interpret them). Hold-out per-symbol rows come straight
from `report["holdout"]["per_symbol"]` (5 sessions, 22–29 Dec 2026).
No short round trips anywhere (0 in every cell).

### OOS (pooled, 3 folds)

| symbol | baseline exp (Rs) | baseline RT | baseline win | baseline PF | baseline Sharpe* | relvol exp (Rs) | relvol RT | relvol win | relvol PF | relvol Sharpe* |
|---|---|---|---|---|---|---|---|---|---|---|
| RELIANCE.NS | −8.21 | 18 | 0.4444 | 0.9018 | −2.50 | −21.59 | 16 | 0.4375 | 0.7241 | −2.62 |
| TCS.NS | +11.47 | 7 | 0.4286 | 1.2967 | −1.72 | +34.60 | 7 | 0.5714 | 1.3163 | +2.30 |
| INFY.NS | +3.43 | 11 | 0.5455 | 0.3967 | −4.37 | +17.86 | 9 | 0.5556 | 0.5243 | +1.44 |
| HDFCBANK.NS | −70.31 | 19 | 0.2105 | 0.1530 | −11.31 | −79.54 | 16 | 0.1250 | 0.1426 | −12.89 |
| ICICIBANK.NS | −41.17 | 9 | 0.2222 | 0.3011 | −6.05 | −43.15 | 9 | 0.2222 | 0.2819 | −6.61 |
| SBIN.NS | +36.13 | 14 | 0.5714 | 1.2907 | +3.74 | +64.64 | 11 | 0.6364 | 2.0802 | +3.85 |
| HINDUNILVR.NS | −3.44 | 15 | 0.4000 | 1.0887 | −4.53 | +9.56 | 13 | 0.4615 | 1.3137 | −2.83 |
| ITC.NS | −1.26 | 16 | 0.5000 | 1.0278 | −1.76 | −8.02 | 16 | 0.4375 | 0.9688 | −4.42 |
| BAJFINANCE.NS | −44.93 | 4 | 0.2500 | 1.4162 | −5.31 | −44.93 | 4 | 0.2500 | 1.4162 | −5.31 |
| KOTAKBANK.NS | −61.64 | 15 | 0.0667 | 0.0664 | −10.67 | −69.76 | 12 | 0.0833 | 0.0066 | −13.26 |
| LT.NS | −31.33 | 10 | 0.1000 | 0.2204 | −6.42 | −31.25 | 5 | 0.2000 | 0.1829 | −3.82 |
| **Aggregate** | **−19.71** | **138** | **0.2959** | **0.8651** | **−4.63** | **−17.54** | **118** | **0.3282** | **0.9813** | **−4.25** |

\* Sharpe = mean across folds of the harness segment Sharpe (see method
note above). Aggregate win/PF/Sharpe are the harness's own
`aggregate_oos.metrics` (mean across folds).

Reading: relvol improves the OOS expectancy on only 4 of 11 symbols
(SBIN +36.13 → +64.64, TCS +11.47 → +34.60, INFY +3.43 → +17.86,
HINDUNILVR −3.44 → +9.56) and worsens it on 5 (RELIANCE, HDFCBANK,
ICICIBANK, ITC, KOTAKBANK), unchanged on BAJFINANCE, near-unchanged
on LT. The four positive relvol symbols are all small samples
(7–13 RT). No symbol is positive for the baseline with ≥ 15 RT.

### Hold-out (5 sessions, 2026-12-22 → 2026-12-29, per symbol)

| symbol | baseline exp (Rs) | baseline RT | baseline win% | baseline PF | baseline Sharpe | relvol exp (Rs) | relvol RT | relvol win% | relvol PF | relvol Sharpe |
|---|---|---|---|---|---|---|---|---|---|---|
| RELIANCE.NS | −134.49 | 3 | 0.0 | n/a | −18.78 | −134.49 | 3 | 0.0 | n/a | −18.78 |
| TCS.NS | −19.37 | 2 | 50.0 | 0.1889 | −4.08 | −19.37 | 2 | 50.0 | 0.1889 | −4.08 |
| INFY.NS | −158.23 | 1 | 0.0 | n/a | −8.33 | −158.23 | 1 | 0.0 | n/a | −8.33 |
| HDFCBANK.NS | −29.86 | 3 | 0.0 | n/a | −4.28 | −63.23 | 2 | 0.0 | n/a | −12.10 |
| ICICIBANK.NS | −48.82 | 6 | 33.3 | 0.3697 | −8.93 | −59.41 | 5 | 20.0 | 0.2520 | −9.94 |
| SBIN.NS | −40.38 | 9 | 22.2 | 0.2111 | −14.23 | −82.98 | 7 | 0.0 | n/a | −25.88 |
| HINDUNILVR.NS | −61.73 | 3 | 33.3 | 0.0912 | −9.18 | −61.73 | 3 | 33.3 | 0.0912 | −9.18 |
| ITC.NS | −87.95 | 4 | 0.0 | n/a | −16.02 | −93.33 | 3 | 0.0 | n/a | −13.74 |
| BAJFINANCE.NS | −67.57 | 1 | 0.0 | n/a | −6.89 | −67.57 | 1 | 0.0 | n/a | −6.89 |
| KOTAKBANK.NS | −56.55 | 4 | 25.0 | 0.1351 | −6.68 | −47.88 | 3 | 0.0 | n/a | −13.13 |
| LT.NS | −72.33 | 4 | 0.0 | n/a | −16.93 | −72.33 | 4 | 0.0 | n/a | −16.93 |
| **Aggregate** | **−61.66** | **40** | **14.9%** | **0.1992** | **−10.39** | **−75.60** | **34** | **9.4%** | **0.1774** | **−12.64** |

Hold-out verdict: **FAIL for both**. Every single symbol is negative
in the hold-out for both variants — including SBIN, TCS, INFY and
HINDUNILVR, the four symbols where relvol looked positive OOS. The
hold-out does not confirm the OOS result for either variant, and for
relvol it contradicts it outright (its OOS-positive symbols all lose
in the hold-out; SBIN goes from +Rs 64.64 OOS to −Rs 82.98, 0% win,
in the hold-out).

Note: hold-out PF is n/a (None) on symbols with no winning round trip
— the harness returns None rather than 0; reported as n/a, never
guessed.

## 3. Condition discovery, 11 symbols (exit 0)

`innovator.discover_conditions("vwap_pullback", <11 symbols>)`, plain
replay on the same fetched bars. Baseline (unrestricted, same bars):
**−Rs 26.80 over 350 RT**. ATR% terciles from the actual data:
p33 0.17%, p67 0.22%. **Supported conditions: none.**

| condition | expectancy (Rs) | RT | win rate |
|---|---|---|---|
| ADX < 20 (ranging) | n/a | 0 | n/a — never admitted an entry (parent already stands aside) |
| ADX 20–25 (weak trend) | −20.22 | 216 | 36.1% |
| ADX ≥ 25 (trending) | −37.48 | 225 | 32.4% |
| relvol < 1.0x | −11.67 | 21 | 42.9% |
| **relvol 1.0–1.5x** | **−24.71** | **209** | **33.0%** |
| relvol ≥ 1.5x | −29.57 | 295 | 34.6% |
| ATR% ≤ 0.17% (low) | −31.59 | 200 | 31.5% |
| ATR% 0.17–0.22% (mid) | −28.99 | 144 | 34.0% |
| ATR% > 0.22% (high) | −17.87 | 63 | 46.0% |

The 3-symbol finding is **gone**: relvol 1.0–1.5x was +Rs 16.68 over
46 RT on 3 symbols; on 11 symbols it is −Rs 24.71 over 209 RT.
Every band is negative; the least-bad is relvol < 1.0x (−Rs 11.67)
on only 21 RT, far below the ≥ 20 RT support bar in spirit and still
negative, so nothing qualifies. Per-symbol detail for the relvol
bands is in the verbatim appendix (only INFY is positive in the
1.0–1.5x band, +Rs 61.12 / 15 RT; every other symbol negative).

## 4. strategy_variants table verification

- Rows before this run: **35**. Rows after: **47**.
- My run's rows (ids 36, 39, 42, 44, 46 — the round-1 mutations,
  created 2026-12-30 00:40:06–00:41:27):
  - 36 `vwap_pullback_adx_gate` | disabled | −19.71 | 138 RT | hold-out −0.22%
  - 39 `vwap_pullback_relvol` | disabled | −17.54 | 118 RT | hold-out −0.23%
  - 42 `vwap_pullback_tight_stop` | disabled | −23.53 | 165 RT | hold-out −0.22%
  - 44 `vwap_pullback_skip_ranging` | disabled | −33.03 | 84 RT | hold-out −0.17%
  - 46 `vwap_pullback_target_2r` | disabled | −19.71 | 138 RT | hold-out −0.22%
- **Concurrent-work note:** 7 further rows (ids 37, 38, 40, 41, 43,
  45, 47) appeared in the same time window (00:40:15–00:41:42) from
  other workstreams sharing agent.db — `vwap_pullback_daily`,
  `vwap_pullback_relvol_125`, `vwap_pullback_daily_relvol`,
  `vwap_pullback_relvol_175`, `vwap_pullback_relvol_band_1_1_5`,
  `vwap_pullback_relvol_adx`, and a second `vwap_pullback_relvol`
  row (id 47, −17.54 / 118 RT, same numbers as mine). Those are NOT
  my rows and I do not claim them. The pre-existing 3-symbol relvol
  row (id 31, active, +1.80 / 32 RT) is untouched.
- The per-symbol extraction script (`/tmp/w1_persymbol.py`) re-ran
  walkforward for baseline and relvol in a separate process and
  reproduced the innovate numbers exactly (baseline −19.71/138 RT,
  relvol −17.54/118 RT, hold-outs −61.66/40 and −75.60/34), so the
  aggregates are not a one-process artefact. It stored no variant rows.

## Verdict (W1)

**The relvol edge vanished on the bigger universe.** On 3 symbols it
was +Rs 1.80/trade OOS (32 RT); on 11 symbols it is −Rs 17.54/trade
OOS (118 RT) — still the best of the five mutations, but negative,
disabled, and with a hold-out (−Rs 75.60, 34 RT) that is worse than
the baseline's (−Rs 61.66, 40 RT). The condition-discovery band that
motivated it (relvol 1.0–1.5x, +Rs 16.68/46 RT) is also negative on
11 symbols (−Rs 24.71/209 RT), with no condition supported at all.
Per-symbol, relvol's OOS positives (SBIN, TCS, INFY, HINDUNILVR) are
small samples (7–13 RT) and every one of them loses in the hold-out.
The 3-symbol relvol result looks like a small-sample artefact of that
universe/window, not a durable edge. Nothing here is tradeable: both
variants FAIL walk-forward and FAIL hold-out confirmation.

Caveats:
- The whole window is 60 sessions (30 Sep–29 Dec 2026); buy-and-hold
  was negative on 8 of 11 symbols, i.e. a falling market for most of
  the window. The strategy loses before costs too, so it is not purely
  a cost problem.
- Per-fold OOS Sharpe magnitudes are the harness's own 5-min-annualised
  computation; treat them as relative/comparative only.
- The hold-out is only 5 sessions (22–29 Dec 2026) and 34–40 RT; it
  contradicts rather than confirms, but it is a short window.
- No errors, no fetch failures, no symbols missing from any run.

## Appendix — verbatim terminal outputs

### A. Fetched window check (/tmp/w1_fetch_window.py)
```
RELIANCE.NS     bars= 4443 sessions= 60 first=2026-09-30T09:15:00+05:30 last=2026-12-29T15:30:00+05:30 first_session=2026-09-30 last_session=2026-12-29
TCS.NS          bars= 4436 sessions= 60 first=2026-09-30T09:15:00+05:30 last=2026-12-29T15:30:00+05:30 first_session=2026-09-30 last_session=2026-12-29
INFY.NS         bars= 4437 sessions= 60 first=2026-09-30T09:15:00+05:30 last=2026-12-29T15:30:00+05:30 first_session=2026-09-30 last_session=2026-12-29
HDFCBANK.NS     bars= 4439 sessions= 60 first=2026-09-30T09:15:00+05:30 last=2026-12-29T15:30:00+05:30 first_session=2026-09-30 last_session=2026-12-29
ICICIBANK.NS    bars= 4429 sessions= 60 first=2026-09-30T09:15:00+05:30 last=2026-12-29T15:30:00+05:30 first_session=2026-09-30 last_session=2026-12-29
SBIN.NS         bars= 4435 sessions= 60 first=2026-09-30T09:15:00+05:30 last=2026-12-29T15:30:00+05:30 first_session=2026-09-30 last_session=2026-12-29
HINDUNILVR.NS   bars= 4438 sessions= 60 first=2026-09-30T09:15:00+05:30 last=2026-12-29T15:30:00+05:30 first_session=2026-09-30 last_session=2026-12-29
ITC.NS          bars= 4442 sessions= 60 first=2026-09-30T09:15:00+05:30 last=2026-12-29T15:30:00+05:30 first_session=2026-09-30 last_session=2026-12-29
BAJFINANCE.NS   bars= 4440 sessions= 60 first=2026-09-30T09:15:00+05:30 last=2026-12-29T15:30:00+05:30 first_session=2026-09-30 last_session=2026-12-29
KOTAKBANK.NS    bars= 4438 sessions= 60 first=2026-09-30T09:15:00+05:30 last=2026-12-29T15:30:00+05:30 first_session=2026-09-30 last_session=2026-12-29
LT.NS           bars= 4434 sessions= 60 first=2026-09-30T09:15:00+05:30 last=2026-12-29T15:30:00+05:30 first_session=2026-09-30 last_session=2026-12-29
```

### B. innovate, rounds 1, 11 symbols
```
baseline walk-forward: vwap_pullback on RELIANCE.NS, TCS.NS, INFY.NS, HDFCBANK.NS, ICICIBANK.NS, SBIN.NS, HINDUNILVR.NS, ITC.NS, BAJFINANCE.NS, KOTAKBANK.NS, LT.NS (270d)
  verdict FAIL — OOS expectancy Rs -19.71 over 138 round trips
diagnosis: vwap_pullback reported FAIL with a hold-out net return of -0.22% after costs (-0.04% gross) over 674 round trips (IS+OOS). Costs explain about 82.0% of the loss (Rs 1,983.28 in total); the signal itself lost money before costs, so this is not a cost-only failure. Regime: required regime (trending) was present only on 6/9 symbols with a known regime: RELIANCE.NS trending; TCS.NS ranging; INFY.NS ranging; HDFCBANK.NS trending; ICICIBANK.NS trending; SBIN.NS trending; ITC.NS ranging; KOTAKBANK.NS trending; LT.NS trending Statistical verdict: no edge — expectancy after costs is Rs -19.71 per trade over 674 round trips — the setup loses money on average. Out-of-sample mean return was -0.09% with expectancy Rs -19.71 per trade.

=== innovator.mutate: vwap_pullback ===
diagnosis findings: statistical verdict: no edge (674 round trips); costs explain ~82.0% of the loss; regime_match=False: required regime (trending) was present only on 6/9 symbols with a known regime: RELIANCE.NS trending; TCS.NS ranging; INFY.NS ranging; HDFCBANK.NS trending; ICICIBANK.NS trending; SBIN.NS trending; ITC.NS ranging; KOTAKBANK.NS trending; LT.NS trending; mismatch: source rules state no cost assumption; the test charged the full Indian cost model (brokerage, STT, exchange, GST, SEBI, stamp, slippage) on every leg; mismatch: window mismatch: intraday bars are limited to ~60 days by the free Yahoo API — window clamped from 270d to 60d — the source rules assume full sessions, but only ~60 sessions of intraday bars were available; mismatch: tested window included falling prices (buy-and-hold was negative on 8 of 11 symbols); the source rules assume a tradeable trend, not a downtrend
baseline (walk-forward): OOS expectancy Rs -19.71 over 138 round trips | OOS return -0.09% | WFE n/a | hold-out -0.22% (Rs -61.66, 40 RT) | verdict FAIL

-- round 1 (parent: vwap_pullback; current best OOS expectancy Rs -19.71) --
  vwap_pullback_adx_gate: OOS expectancy Rs -19.71 over 138 round trips | OOS return -0.09% | WFE n/a | hold-out -0.22% (Rs -61.66, 40 RT) | verdict FAIL | DISABLED (diagnosis 46)
  vwap_pullback_relvol: OOS expectancy Rs -17.54 over 118 round trips | OOS return -0.07% | WFE n/a | hold-out -0.23% (Rs -75.6, 34 RT) | verdict FAIL | DISABLED (diagnosis 49)
  vwap_pullback_tight_stop: OOS expectancy Rs -23.53 over 165 round trips | OOS return -0.12% | WFE n/a | hold-out -0.22% (Rs -51.36, 47 RT) | verdict FAIL | DISABLED (diagnosis 52)
  vwap_pullback_skip_ranging: OOS expectancy Rs -33.03 over 84 round trips | OOS return -0.09% | WFE n/a | hold-out -0.17% (Rs -70.36, 27 RT) | verdict FAIL | DISABLED (diagnosis 54)
  vwap_pullback_target_2r: OOS expectancy Rs -19.71 over 138 round trips | OOS return -0.09% | WFE n/a | hold-out -0.22% (Rs -61.66, 40 RT) | verdict FAIL | DISABLED (diagnosis 56)
round 1 improved: best is now vwap_pullback_relvol (OOS expectancy Rs -17.54)

STOPPED: max_rounds (1) reached — loop stopped at the bound

mutate summary: 5 variant(s) tested, 0 kept (active), 5 disabled. Best OOS expectancy Rs -17.54 (vwap_pullback_relvol).

mutate summary: 5 variant(s) tested, 0 kept, 5 disabled; best variant vwap_pullback_relvol
  vwap_pullback_adx_gate (disabled): Apply the ADX regime gate (stand aside when ADX(14) < 20) — the gate the backtest previously never applied because ctx carried no adx14; the variant is the same rules with the gate actually firing.
    OOS expectancy Rs -19.71 over 138 RT | OOS return -0.09% | WFE None | hold-out -0.22% (40 RT) | verdict FAIL
  vwap_pullback_relvol (disabled): Add a relative-volume filter: entry only when the entry bar's volume is >= 1.5x the 20-bar average volume before it.
    OOS expectancy Rs -17.54 over 118 RT | OOS return -0.07% | WFE None | hold-out -0.23% (34 RT) | verdict FAIL
  vwap_pullback_tight_stop (disabled): Tighten the stop to 0.5x the original risk distance (half the ATR/range distance from the entry); target unchanged.
    OOS expectancy Rs -23.53 over 165 RT | OOS return -0.12% | WFE None | hold-out -0.22% (47 RT) | verdict FAIL
  vwap_pullback_skip_ranging (disabled): Skip ranging regimes entirely: HOLD unless ADX(14) >= 25 (stricter than the parent's stand-aside below 20).
    OOS expectancy Rs -33.03 over 84 RT | OOS return -0.09% | WFE None | hold-out -0.17% (27 RT) | verdict FAIL
  vwap_pullback_target_2r (disabled): Raise the target to a 2R minimum where the original used 1.5R (for a parent already at 2R this is a documented no-op).
    OOS expectancy Rs -19.71 over 138 RT | OOS return -0.09% | WFE None | hold-out -0.22% (40 RT) | verdict FAIL
  stopped: max_rounds (1) reached — loop stopped at the bound
EXIT=0
```

### C. Condition discovery, 11 symbols (/tmp/w1_discover.py)
```

=== innovator.discover_conditions: vwap_pullback ===
baseline (unrestricted, same bars): expectancy Rs -26.8 over 350 round trips
ATR% terciles (actual data): p33 0.17%, p67 0.22%
  ADX(14) < 20 (ranging): expectancy Rs None over 0 round trips | mean return 0.0% | not supported — no round trips under this condition — the condition never admitted an entry (for ADX < 20 this is expected: the parent already stands aside there)
  ADX(14) 20–25 (weak trend): expectancy Rs -20.22 over 216 round trips | mean return -0.4% | not supported
  ADX(14) >= 25 (trending): expectancy Rs -37.48 over 225 round trips | mean return -0.77% | not supported
  relative volume < 1.0x (below-average volume): expectancy Rs -11.67 over 21 round trips | mean return -0.02% | not supported
  relative volume 1.0–1.5x: expectancy Rs -24.71 over 209 round trips | mean return -0.47% | not supported
  relative volume >= 1.5x (volume surge): expectancy Rs -29.57 over 295 round trips | mean return -0.79% | not supported
  ATR% <= 0.17% (low-vol tercile): expectancy Rs -31.59 over 200 round trips | mean return -0.57% | not supported
  ATR% 0.17–0.22% (mid-vol tercile): expectancy Rs -28.99 over 144 round trips | mean return -0.38% | not supported
  ATR% > 0.22% (high-vol tercile): expectancy Rs -17.87 over 63 round trips | mean return -0.1% | not supported
supported conditions: none

[JSON saved to /tmp/w1_discover_11sym.json]
=== CONDITION SUMMARY (11 symbols) ===
baseline: expectancy Rs -26.8 over 350 RT
adx_lt20        ADX(14) < 20 (ranging)                        exp Rs None over 0 RT | win None% | supported=False | skipped=False | no round trips under this condition — the condition never admitted an entry (for ADX < 20 this is expected: the parent already stands aside there)
    RELIANCE.NS     RT   0 exp Rs None return 0.0%
    TCS.NS          RT   0 exp Rs None return 0.0%
    INFY.NS         RT   0 exp Rs None return 0.0%
    HDFCBANK.NS     RT   0 exp Rs None return 0.0%
    ICICIBANK.NS    RT   0 exp Rs None return 0.0%
    SBIN.NS         RT   0 exp Rs None return 0.0%
    HINDUNILVR.NS   RT   0 exp Rs None return 0.0%
    ITC.NS          RT   0 exp Rs None return 0.0%
    BAJFINANCE.NS   RT   0 exp Rs None return 0.0%
    KOTAKBANK.NS    RT   0 exp Rs None return 0.0%
    LT.NS           RT   0 exp Rs None return 0.0%
adx_20_25       ADX(14) 20–25 (weak trend)                    exp Rs -20.22 over 216 RT | win 36.1% | supported=False | skipped=False | 
    RELIANCE.NS     RT  22 exp Rs -44.24 return -0.97%
    TCS.NS          RT   7 exp Rs 54.19 return 0.38%
    INFY.NS         RT  20 exp Rs -7.97 return -0.16%
    HDFCBANK.NS     RT  28 exp Rs -49.27 return -1.38%
    ICICIBANK.NS    RT  20 exp Rs -19.8 return -0.4%
    SBIN.NS         RT  29 exp Rs 0.39 return 0.01%
    HINDUNILVR.NS   RT  17 exp Rs 23.22 return 0.39%
    ITC.NS          RT  24 exp Rs -7.61 return -0.18%
    BAJFINANCE.NS   RT  13 exp Rs -26.52 return -0.34%
    KOTAKBANK.NS    RT  20 exp Rs -61.98 return -1.24%
    LT.NS           RT  16 exp Rs -29.86 return -0.48%
adx_gt25        ADX(14) >= 25 (trending)                      exp Rs -37.48 over 225 RT | win 32.4% | supported=False | skipped=False | 
    RELIANCE.NS     RT  25 exp Rs -22.89 return -0.57%
    TCS.NS          RT  12 exp Rs -19.46 return -0.23%
    INFY.NS         RT  18 exp Rs -28.02 return -0.5%
    HDFCBANK.NS     RT  26 exp Rs -46.15 return -1.2%
    ICICIBANK.NS    RT  27 exp Rs -50.07 return -1.35%
    SBIN.NS         RT  25 exp Rs -51.59 return -1.29%
    HINDUNILVR.NS   RT  17 exp Rs -64.28 return -1.09%
    ITC.NS          RT  25 exp Rs -8.08 return -0.2%
    BAJFINANCE.NS   RT   5 exp Rs -35.29 return -0.18%
    KOTAKBANK.NS    RT  25 exp Rs -44.21 return -1.11%
    LT.NS           RT  20 exp Rs -35.29 return -0.71%
relvol_lt1      relative volume < 1.0x (below-average volume) exp Rs -11.67 over 21 RT | win 42.9% | supported=False | skipped=False | 
    RELIANCE.NS     RT   4 exp Rs -57.47 return -0.23%
    TCS.NS          RT   2 exp Rs -0.49 return -0.0%
    INFY.NS         RT   0 exp Rs None return 0.0%
    HDFCBANK.NS     RT   2 exp Rs -20.83 return -0.04%
    ICICIBANK.NS    RT   0 exp Rs None return 0.0%
    SBIN.NS         RT   4 exp Rs 8.93 return 0.04%
    HINDUNILVR.NS   RT   1 exp Rs -85.78 return -0.09%
    ITC.NS          RT   1 exp Rs -103.25 return -0.1%
    BAJFINANCE.NS   RT   1 exp Rs 73.58 return 0.07%
    KOTAKBANK.NS    RT   5 exp Rs 16.94 return 0.08%
    LT.NS           RT   1 exp Rs 22.54 return 0.02%
relvol_1_1_5    relative volume 1.0–1.5x                      exp Rs -24.71 over 209 RT | win 33.0% | supported=False | skipped=False | 
    RELIANCE.NS     RT  23 exp Rs -4.96 return -0.11%
    TCS.NS          RT   8 exp Rs -4.41 return -0.04%
    INFY.NS         RT  15 exp Rs 61.12 return 0.92%
    HDFCBANK.NS     RT  26 exp Rs -55.36 return -1.44%
    ICICIBANK.NS    RT  22 exp Rs -43.9 return -0.97%
    SBIN.NS         RT  28 exp Rs -8.58 return -0.24%
    HINDUNILVR.NS   RT  14 exp Rs -42.04 return -0.59%
    ITC.NS          RT  23 exp Rs -39.68 return -0.91%
    BAJFINANCE.NS   RT  11 exp Rs -17.18 return -0.19%
    KOTAKBANK.NS    RT  21 exp Rs -51.67 return -1.09%
    LT.NS           RT  18 exp Rs -28.39 return -0.51%
relvol_gt1_5    relative volume >= 1.5x (volume surge)        exp Rs -29.57 over 295 RT | win 34.6% | supported=False | skipped=False | 
    RELIANCE.NS     RT  34 exp Rs -41.38 return -1.41%
    TCS.NS          RT  15 exp Rs -14.68 return -0.22%
    INFY.NS         RT  24 exp Rs -43.87 return -1.05%
    HDFCBANK.NS     RT  37 exp Rs -45.82 return -1.7%
    ICICIBANK.NS    RT  31 exp Rs -29.49 return -0.91%
    SBIN.NS         RT  34 exp Rs -5.58 return -0.19%
    HINDUNILVR.NS   RT  24 exp Rs -12.19 return -0.29%
    ITC.NS          RT  34 exp Rs -13.8 return -0.47%
    BAJFINANCE.NS   RT  12 exp Rs -10.78 return -0.13%
    KOTAKBANK.NS    RT  28 exp Rs -56.45 return -1.58%
    LT.NS           RT  22 exp Rs -35.05 return -0.77%
atr_low         ATR% <= 0.17% (low-vol tercile)               exp Rs -31.59 over 200 RT | win 31.5% | supported=False | skipped=False | 
    RELIANCE.NS     RT  17 exp Rs -22.0 return -0.37%
    TCS.NS          RT   4 exp Rs -61.47 return -0.25%
    INFY.NS         RT   5 exp Rs -47.88 return -0.24%
    HDFCBANK.NS     RT  34 exp Rs -37.13 return -1.26%
    ICICIBANK.NS    RT  27 exp Rs -48.55 return -1.31%
    SBIN.NS         RT  24 exp Rs -31.76 return -0.76%
    HINDUNILVR.NS   RT  17 exp Rs 16.8 return 0.29%
    ITC.NS          RT  19 exp Rs -26.7 return -0.51%
    BAJFINANCE.NS   RT   6 exp Rs -36.58 return -0.22%
    KOTAKBANK.NS    RT  22 exp Rs -46.97 return -1.03%
    LT.NS           RT  25 exp Rs -25.91 return -0.65%
atr_mid         ATR% 0.17–0.22% (mid-vol tercile)             exp Rs -28.99 over 144 RT | win 34.0% | supported=False | skipped=False | 
    RELIANCE.NS     RT  16 exp Rs -58.42 return -0.93%
    TCS.NS          RT  10 exp Rs -22.39 return -0.22%
    INFY.NS         RT  14 exp Rs -34.7 return -0.49%
    HDFCBANK.NS     RT  12 exp Rs -38.69 return -0.46%
    ICICIBANK.NS    RT  12 exp Rs -2.45 return -0.03%
    SBIN.NS         RT  20 exp Rs 14.39 return 0.29%
    HINDUNILVR.NS   RT  13 exp Rs -41.12 return -0.53%
    ITC.NS          RT  17 exp Rs -44.98 return -0.76%
    BAJFINANCE.NS   RT   8 exp Rs -46.43 return -0.37%
    KOTAKBANK.NS    RT  18 exp Rs -44.47 return -0.8%
    LT.NS           RT   4 exp Rs 36.8 return 0.15%
atr_high        ATR% > 0.22% (high-vol tercile)               exp Rs -17.87 over 63 RT | win 46.0% | supported=False | skipped=False | 
    RELIANCE.NS     RT  11 exp Rs 1.83 return 0.02%
    TCS.NS          RT   5 exp Rs 27.48 return 0.14%
    INFY.NS         RT  15 exp Rs -1.61 return -0.02%
    HDFCBANK.NS     RT   2 exp Rs -71.86 return -0.14%
    ICICIBANK.NS    RT   2 exp Rs -244.1 return -0.49%
    SBIN.NS         RT   8 exp Rs -22.15 return -0.18%
    HINDUNILVR.NS   RT   2 exp Rs -137.62 return -0.28%
    ITC.NS          RT   8 exp Rs 23.3 return 0.19%
    BAJFINANCE.NS   RT   4 exp Rs 39.27 return 0.16%
    KOTAKBANK.NS    RT   3 exp Rs -67.95 return -0.2%
    LT.NS           RT   3 exp Rs -104.88 return -0.31%
supported: []
errors: []
EXIT=0
```

### D. Per-symbol walk-forward extraction (/tmp/w1_persymbol.py)
```

### vwap_pullback: verdict FAIL | OOS exp Rs -19.71 over 138 RT | hold-out exp Rs -61.66 over 40 RT (FAIL)
window: {'days_requested': 270, 'days_fetched': 60, 'interval': '5m', 'note': 'intraday bars are limited to ~60 days by the free Yahoo API — window clamped from 270d to 60d'} | errors: []
per-symbol OOS (pooled across folds):
  BAJFINANCE.NS   exp Rs -44.93 | RT   4 (short 0) | IS exp Rs 6.73 (26 RT) | win 0.25 | PF 1.4162 | Sharpe(mean) -5.3116 | folds 3
  HDFCBANK.NS     exp Rs -70.31 | RT  19 (short 0) | IS exp Rs -27.21 (63 RT) | win 0.2105 | PF 0.153 | Sharpe(mean) -11.3124 | folds 3
  HINDUNILVR.NS   exp Rs -3.44 | RT  15 (short 0) | IS exp Rs -10.54 (50 RT) | win 0.4 | PF 1.0887 | Sharpe(mean) -4.5282 | folds 3
  ICICIBANK.NS    exp Rs -41.17 | RT   9 (short 0) | IS exp Rs -30.17 (49 RT) | win 0.2222 | PF 0.3011 | Sharpe(mean) -6.0535 | folds 3
  INFY.NS         exp Rs 3.43 | RT  11 (short 0) | IS exp Rs -13.0 (46 RT) | win 0.5455 | PF 0.3967 | Sharpe(mean) -4.3707 | folds 3
  ITC.NS          exp Rs -1.26 | RT  16 (short 0) | IS exp Rs -9.17 (66 RT) | win 0.5 | PF 1.0278 | Sharpe(mean) -1.7554 | folds 3
  KOTAKBANK.NS    exp Rs -61.64 | RT  15 (short 0) | IS exp Rs -41.57 (49 RT) | win 0.0667 | PF 0.0664 | Sharpe(mean) -10.6706 | folds 3
  LT.NS           exp Rs -31.33 | RT  10 (short 0) | IS exp Rs -18.2 (43 RT) | win 0.1 | PF 0.2204 | Sharpe(mean) -6.4215 | folds 3
  RELIANCE.NS     exp Rs -8.21 | RT  18 (short 0) | IS exp Rs -30.86 (63 RT) | win 0.4444 | PF 0.9018 | Sharpe(mean) -2.5018 | folds 3
  SBIN.NS         exp Rs 36.13 | RT  14 (short 0) | IS exp Rs -6.47 (60 RT) | win 0.5714 | PF 1.2907 | Sharpe(mean) 3.7382 | folds 3
  TCS.NS          exp Rs 11.47 | RT   7 (short 0) | IS exp Rs -15.48 (21 RT) | win 0.4286 | PF 1.2967 | Sharpe(mean) -1.7168 | folds 3
per-symbol hold-out:
  BAJFINANCE.NS   2026-12-22->2026-12-29 exp Rs -67.57 | RT 1 | win 0.0% | PF None | Sharpe -6.890732462950015 | return -0.07%
  HDFCBANK.NS     2026-12-22->2026-12-29 exp Rs -29.86 | RT 3 | win 0.0% | PF None | Sharpe -4.282552771820321 | return -0.09%
  HINDUNILVR.NS   2026-12-22->2026-12-29 exp Rs -61.73 | RT 3 | win 33.3% | PF 0.09117675925017174 | Sharpe -9.175411431793943 | return -0.19%
  ICICIBANK.NS    2026-12-22->2026-12-29 exp Rs -48.82 | RT 6 | win 33.3% | PF 0.3696793630299118 | Sharpe -8.928608433773734 | return -0.29%
  INFY.NS         2026-12-22->2026-12-29 exp Rs -158.23 | RT 1 | win 0.0% | PF None | Sharpe -8.333795322486141 | return -0.16%
  ITC.NS          2026-12-22->2026-12-29 exp Rs -87.95 | RT 4 | win 0.0% | PF None | Sharpe -16.01646613737891 | return -0.35%
  KOTAKBANK.NS    2026-12-22->2026-12-29 exp Rs -56.55 | RT 4 | win 25.0% | PF 0.1350844995029441 | Sharpe -6.682102993612957 | return -0.23%
  LT.NS           2026-12-22->2026-12-29 exp Rs -72.33 | RT 4 | win 0.0% | PF None | Sharpe -16.927015488405424 | return -0.29%
  RELIANCE.NS     2026-12-22->2026-12-29 exp Rs -134.49 | RT 3 | win 0.0% | PF None | Sharpe -18.7809605066944 | return -0.4%
  SBIN.NS         2026-12-22->2026-12-29 exp Rs -40.38 | RT 9 | win 22.2% | PF 0.21105418548106983 | Sharpe -14.23095573368667 | return -0.36%
  TCS.NS          2026-12-22->2026-12-29 exp Rs -19.37 | RT 2 | win 50.0% | PF 0.18890052356020942 | Sharpe -4.084152362086686 | return -0.04%

### vwap_pullback_relvol: verdict FAIL | OOS exp Rs -17.54 over 118 RT | hold-out exp Rs -75.6 over 34 RT (FAIL)
window: {'days_requested': 270, 'days_fetched': 60, 'interval': '5m', 'note': 'intraday bars are limited to ~60 days by the free Yahoo API — window clamped from 270d to 60d'} | errors: []
per-symbol OOS (pooled across folds):
  BAJFINANCE.NS   exp Rs -44.93 | RT   4 (short 0) | IS exp Rs 44.43 (22 RT) | win 0.25 | PF 1.4162 | Sharpe(mean) -5.3116 | folds 3
  HDFCBANK.NS     exp Rs -79.54 | RT  16 (short 0) | IS exp Rs -29.24 (54 RT) | win 0.125 | PF 0.1426 | Sharpe(mean) -12.8939 | folds 3
  HINDUNILVR.NS   exp Rs 9.56 | RT  13 (short 0) | IS exp Rs -2.34 (39 RT) | win 0.4615 | PF 1.3137 | Sharpe(mean) -2.8322 | folds 3
  ICICIBANK.NS    exp Rs -43.15 | RT   9 (short 0) | IS exp Rs -20.73 (42 RT) | win 0.2222 | PF 0.2819 | Sharpe(mean) -6.6122 | folds 3
  INFY.NS         exp Rs 17.86 | RT   9 (short 0) | IS exp Rs -46.93 (37 RT) | win 0.5556 | PF 0.5243 | Sharpe(mean) 1.4357 | folds 3
  ITC.NS          exp Rs -8.02 | RT  16 (short 0) | IS exp Rs -2.02 (58 RT) | win 0.4375 | PF 0.9688 | Sharpe(mean) -4.4214 | folds 3
  KOTAKBANK.NS    exp Rs -69.76 | RT  12 (short 0) | IS exp Rs -45.06 (39 RT) | win 0.0833 | PF 0.0066 | Sharpe(mean) -13.2563 | folds 3
  LT.NS           exp Rs -31.25 | RT   5 (short 0) | IS exp Rs -25.68 (34 RT) | win 0.2 | PF 0.1829 | Sharpe(mean) -3.8235 | folds 3
  RELIANCE.NS     exp Rs -21.59 | RT  16 (short 0) | IS exp Rs -39.67 (55 RT) | win 0.4375 | PF 0.7241 | Sharpe(mean) -2.6226 | folds 3
  SBIN.NS         exp Rs 64.64 | RT  11 (short 0) | IS exp Rs 5.11 (51 RT) | win 0.6364 | PF 2.0802 | Sharpe(mean) 3.8473 | folds 3
  TCS.NS          exp Rs 34.6 | RT   7 (short 0) | IS exp Rs -29.71 (19 RT) | win 0.5714 | PF 1.3163 | Sharpe(mean) 2.3017 | folds 3
per-symbol hold-out:
  BAJFINANCE.NS   2026-12-22->2026-12-29 exp Rs -67.57 | RT 1 | win 0.0% | PF None | Sharpe -6.890732462950015 | return -0.07%
  HDFCBANK.NS     2026-12-22->2026-12-29 exp Rs -63.23 | RT 2 | win 0.0% | PF None | Sharpe -12.104654026866118 | return -0.13%
  HINDUNILVR.NS   2026-12-22->2026-12-29 exp Rs -61.73 | RT 3 | win 33.3% | PF 0.09117675925017174 | Sharpe -9.175411431793943 | return -0.19%
  ICICIBANK.NS    2026-12-22->2026-12-29 exp Rs -59.41 | RT 5 | win 20.0% | PF 0.25200815853750663 | Sharpe -9.935575007648481 | return -0.3%
  INFY.NS         2026-12-22->2026-12-29 exp Rs -158.23 | RT 1 | win 0.0% | PF None | Sharpe -8.333795322486141 | return -0.16%
  ITC.NS          2026-12-22->2026-12-29 exp Rs -93.33 | RT 3 | win 0.0% | PF None | Sharpe -13.740544347131701 | return -0.28%
  KOTAKBANK.NS    2026-12-22->2026-12-29 exp Rs -47.88 | RT 3 | win 0.0% | PF None | Sharpe -13.132269019942921 | return -0.14%
  LT.NS           2026-12-22->2026-12-29 exp Rs -72.33 | RT 4 | win 0.0% | PF None | Sharpe -16.927015488405424 | return -0.29%
  RELIANCE.NS     2026-12-22->2026-12-29 exp Rs -134.49 | RT 3 | win 0.0% | PF None | Sharpe -18.7809605066944 | return -0.4%
  SBIN.NS         2026-12-22->2026-12-29 exp Rs -82.98 | RT 7 | win 0.0% | PF None | Sharpe -25.88437260918635 | return -0.58%
  TCS.NS          2026-12-22->2026-12-29 exp Rs -19.37 | RT 2 | win 50.0% | PF 0.18890052356020942 | Sharpe -4.084152362086686 | return -0.04%

[JSON saved to /tmp/w1_persymbol.json]
EXIT=0
```

# RUN_LOG — Workstream 3 (statistical learning module, statlearn.py)

Date: 2026-12-30 (IST). All output below is real terminal output from the commands shown; nothing is transcribed by hand except the section headings and the notes in brackets.

## 1. Environment: scikit-learn install

```
$ .venv/bin/pip install scikit-learn
Successfully installed cloudpickle-3.1.3 joblib-1.6.0 narwhals-2.31.0 numpy-2.6.0 scikit-learn-1.10.0 scipy-1.18.1 threadpoolctl-3.8.0
$ .venv/bin/python -c "import sklearn, numpy, scipy; print(...)"
sklearn 1.10.0 | numpy 2.6.0 | scipy 1.18.1
```

`requirements.txt` gained one line (install genuinely succeeded): `scikit-learn>=1.5`. No other file was edited except `statlearn.py` (created) and `agent.db` (pool registration rows, as tasked).

## 2. Self-test (offline, synthetic data)

```
$ .venv/bin/python statlearn.py --self-test
statlearn backend: scikit-learn 1.10.0
statlearn self-test (offline, synthetic data):
  [PASS] causality: rows unchanged when later bars appended (50 common rows)
  [PASS] feature count is 14
  [PASS] label at bar t is fwd-5d return > +1.5%
  [PASS] label is None where the horizon runs out
  [PASS] scaler fit timestamps recorded
  [PASS] scaler transform finite
  [PASS] leakage check passes on a clean split
  [PASS] leakage check FAILS on a reversed (dirty) split
  [PASS] logreg backend is sklearn-logreg
  [PASS] probabilities in [0, 1]
       (synthetic held-out accuracy: 0.564, AUC: 0.582; majority-class baseline accuracy: 0.601)
  [PASS] logreg ranks the planted signal (AUC > 0.5)
       (from-scratch logreg held-out accuracy: 0.568, AUC: 0.596)
  [PASS] from-scratch logreg ranks the planted signal (AUC > 0.5)
  [PASS] from-scratch logreg probabilities in [0, 1]
       (GB held-out accuracy: 0.579, AUC: 0.590)
  [PASS] gradient boosting trains and predicts in [0, 1]
  [PASS] backtest_symbol replay runs (round trips counted)
  [PASS] costs charged when trades happened (total Rs 2838.65)
  [PASS] expectancy is None or a number (never invented)
statlearn self-test: 17 passed, 0 failed
```

Exit 0. Note the two fixes made while getting here (both in the code, both documented in statlearn.py): the first synthetic signal was too weak (AR(1) 0.3) so the AUC check was replaced by a stronger planted signal (AR(1) 0.7) plus an AUC check instead of raw accuracy, because the +1.5% label is imbalanced (~29% positives) and raw accuracy vs a ~71% majority baseline is the wrong bar; and sklearn 1.10 renamed `C` to `alpha` in LogisticRegression, handled with a try/except fallback to `C`.

## 3. Walk-forward on real data (default symbols, daily, 730d fetch)

```
$ .venv/bin/python statlearn.py
statlearn backend: scikit-learn 1.10.0

=== statlearn walk-forward (backend: sklearn 1.10.0) ===
symbols: RELIANCE.NS, TCS.NS, INFY.NS | bars/symbol: {'RELIANCE.NS': 494, 'TCS.NS': 494, 'INFY.NS': 494} | folds: 3 (IS 180 / OOS 90 / step 90, hold-out 60 bars)
label: next-5d return > +1.5% | rule: BUY P>=0.55, SELL P<=0.45, stop 1.5x ATR, target 2R

--- model: logreg ---
fold 1: IS 2024-12-30 → 2025-09-17 | OOS 2025-09-18 → 2026-01-28
  train rows: 312 (pos rate 0.288) | backend: sklearn-logreg
  IS return: +0.91% | OOS return: -0.24% | WFE: -0.264
  IS expectancy: Rs 124.76 (22 RT) | OOS expectancy: Rs -316.35 (4 RT) | tradeable in IS: yes
fold 2: IS 2025-05-13 → 2026-01-28 | OOS 2026-01-29 → 2026-06-12
  train rows: 363 (pos rate 0.303) | backend: sklearn-logreg
  IS return: -0.37% | OOS return: -1.89% | WFE: n/a
  IS expectancy: Rs -22.03 (50 RT) | OOS expectancy: Rs -348.02 (17 RT) | tradeable in IS: no
fold 3: IS 2025-09-18 → 2026-06-12 | OOS 2026-06-15 → 2026-09-28
  train rows: 312 (pos rate 0.221) | backend: sklearn-logreg
  IS return: -0.08% | OOS return: -0.47% | WFE: n/a
  IS expectancy: Rs -14.28 (35 RT) | OOS expectancy: Rs -351.39 (4 RT) | tradeable in IS: no
aggregate OOS: expectancy Rs -343.49 (25 RT) | win rate 12.0% | profit factor 0.12 | Sharpe -2.34 | Sortino -1.82
  mean IS return 0.15% | mean OOS return -0.87% | WFE -5.8 (likely overfit (< 0.3)) | drawdown beats: 9/9 OOS segments
  regime OOS expectancy (segment-level attribution): ranging: Rs -375.94 over 11 RT in 5 segment(s) (win 9%); trending: Rs -318.0 over 14 RT in 4 segment(s) (win 14%)
  label-shuffle control: shuffled OOS expectancy Rs -303.96 over 19 RT vs real Rs -343.49 over 25 RT
    fold 1 shuffle: Rs -153.41 (4 RT) vs real Rs -316.35 (4 RT)
    fold 2 shuffle: Rs -315.15 (7 RT) vs real Rs -348.02 (17 RT)
    fold 3 shuffle: Rs -369.44 (8 RT) vs real Rs -351.39 (4 RT)
  hold-out: return 0.0% | expectancy Rs None (0 RT) | verdict FAIL
  leakage checks: 4 passed, 4 ok
    fold 1: max train 2025-09-10 < min OOS 2025-09-18 — PASSED
    fold 2: max train 2026-01-14 < min OOS 2026-01-29 — PASSED
    fold 3: max train 2026-06-05 < min OOS 2026-06-15 — PASSED
    fold holdout: max train 2026-09-21 < min OOS 2026-09-29 — PASSED

VERDICT (logreg): FAIL
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  SETUP DISABLED (negative after-cost OOS expectancy).

--- model: gb ---
fold 1: IS 2024-12-30 → 2025-09-17 | OOS 2025-09-18 → 2026-01-28
  train rows: 312 (pos rate 0.288) | backend: sklearn-gb
  IS return: +2.74% | OOS return: -0.20% | WFE: -0.073
  IS expectancy: Rs 256.57 (32 RT) | OOS expectancy: Rs -189.71 (6 RT) | tradeable in IS: yes
fold 2: IS 2025-05-13 → 2026-01-28 | OOS 2026-01-29 → 2026-06-12
  train rows: 363 (pos rate 0.303) | backend: sklearn-gb
  IS return: +3.40% | OOS return: -0.86% | WFE: -0.253
  IS expectancy: Rs 246.36 (39 RT) | OOS expectancy: Rs -149.42 (17 RT) | tradeable in IS: yes
fold 3: IS 2025-09-18 → 2026-06-12 | OOS 2026-06-15 → 2026-09-28
  train rows: 312 (pos rate 0.221) | backend: sklearn-gb
  IS return: +1.64% | OOS return: -0.05% | WFE: -0.03
  IS expectancy: Rs 164.45 (30 RT) | OOS expectancy: Rs -42.18 (3 RT) | tradeable in IS: yes
aggregate OOS: expectancy Rs -146.34 (26 RT) | win rate 30.8% | profit factor 0.35 | Sharpe -1.50 | Sortino -0.78
  mean IS return 2.59% | mean OOS return -0.37% | WFE -0.143 (likely overfit (< 0.3)) | drawdown beats: 9/9 OOS segments
  regime OOS expectancy (segment-level attribution): ranging: Rs -38.61 over 14 RT in 5 segment(s) (win 43%); trending: Rs -272.03 over 12 RT in 4 segment(s) (win 17%)
  label-shuffle control: shuffled OOS expectancy Rs -146.95 over 39 RT vs real Rs -146.34 over 26 RT
    fold 1 shuffle: Rs -185.95 (11 RT) vs real Rs -189.71 (6 RT)
    fold 2 shuffle: Rs -101.2 (16 RT) vs real Rs -149.42 (17 RT)
    fold 3 shuffle: Rs -172.21 (12 RT) vs real Rs -42.18 (3 RT)
  hold-out: return -0.11% | expectancy Rs -108.1 (3 RT) | verdict FAIL
  leakage checks: 4 passed, 4 ok
    fold 1: max train 2025-09-10 < min OOS 2025-09-18 — PASSED
    fold 2: max train 2026-01-14 < min OOS 2026-01-29 — PASSED
    fold 3: max train 2026-06-05 < min OOS 2026-06-15 — PASSED
    fold holdout: max train 2026-09-21 < min OOS 2026-09-29 — PASSED

VERDICT (gb): FAIL
  - FAIL: OOS expectancy per setup after costs > 0
  - FAIL: walk-forward efficiency >= 0.3 (not likely overfit)
  - DISABLED: negative after-cost OOS expectancy — setup must not be traded until re-tested (ARCHITECTURE.md sec. 5)
  SETUP DISABLED (negative after-cost OOS expectancy).
```

## 4. Pool registration (tail of the same run)

```
=== pool registration ===
  statlearn_logreg: variant row 53 (disabled), OOS expectancy Rs -343.49 over 25 RT, verdict FAIL, suited_regimes [] — seeded by pool.seed_pool, then corrected
    specialist row: status disabled, weight 0.5, decisions 1, correct 0, wrong 1, last_outcome wrong
  statlearn_gb: variant row 54 (disabled), OOS expectancy Rs -146.34 over 26 RT, verdict FAIL, suited_regimes [] — seeded by pool.seed_pool, then corrected
    specialist row: status disabled, weight 0.5, decisions 1, correct 0, wrong 1, last_outcome wrong
```

[The `=== pool.seed_pool ===` dump between sections 3 and 4 is omitted here for length; it listed 44–45 specialists. The statlearn entries in it read: `statlearn_logreg [strategy] ... weight=0.5 decisions=1 correct=0 wrong=1 last=wrong — evidence: strategy_variants: 1 recorded walk-forward row(s) — row 53: Rs -343.49 / 25 RT -> FAIL; parent 'statlearn_logreg'` and the same for `statlearn_gb`, row 54: Rs -146.34 / 26 RT -> FAIL.]

## 5. Registration bug found by verification, and the fix

After the first full run, a direct DB read showed `statlearn_logreg` as `status active, suited_regimes ['trending']` while `statlearn_gb` was correctly `disabled, []`. Cause: `register_in_pool` called `pool.seed_pool()` inside the per-model loop, so the second seed re-derived logreg from its variant row and undid the first model's correction. Fix (in statlearn.py): all variant rows are inserted first, `seed_pool` runs exactly once, then each specialist row is corrected. Verified on a temp copy of the DB (`/tmp/test_statlearn.db`, fabricated report with the real numbers):

```
logreg -> variant 55 disabled | specialist: disabled regimes [] weight 0.5 dec 1 correct 0 wrong 1
gb -> variant 56 disabled | specialist: disabled regimes [] weight 0.5 dec 1 correct 0 wrong 1
```

The real DB row for `statlearn_logreg` was then corrected with the same `db.update_specialist` call the fixed code performs (variant rows 53/54 kept — they are correct records). Final DB state (direct read):

```
statlearn_gb     | status disabled | regimes [] | modes ['delivery'] | weight 0.5 | dec 1 correct 0 wrong 1 | last wrong
statlearn_logreg | status disabled | regimes [] | modes ['delivery'] | weight 0.5 | dec 1 correct 0 wrong 1 | last wrong
```

## 6. Meta-agent exclusion check (read-only)

```
$ .venv/bin/python -c "import meta; ..."  # assemble_team, overall regime trending, mode delivery
EXCLUDED: statlearn_gb -> statlearn_gb excluded: status 'disabled' (not active); regime 'trending' not in suited_regimes [] (none recorded); recorded OOS FAIL, OOS expectancy Rs -146.34 over 26 round trips (strategy_variants (latest row for this variant))
EXCLUDED: statlearn_logreg -> statlearn_logreg excluded: status 'disabled' (not active); regime 'trending' not in suited_regimes [] (none recorded); recorded OOS FAIL, OOS expectancy Rs -343.49 over 25 round trips (strategy_variants (latest row for this variant))
```

## 7. Headline result (honest FAIL)

| model | OOS expectancy (Rs/trade) | win rate | profit factor | Sharpe | OOS round trips | WFE | verdict |
|---|---|---|---|---|---|---|---|
| logreg (sklearn) | -343.49 | 12.0% | 0.12 | -2.34 | 25 | -5.8 | FAIL / DISABLED |
| gradient boosting (sklearn HGB) | -146.34 | 30.8% | 0.35 | -1.50 | 26 | -0.143 | FAIL / DISABLED |

Label-shuffle control: logreg shuffled Rs -303.96 (19 RT) vs real Rs -343.49 (25 RT); GB shuffled Rs -146.95 (39 RT) vs real Rs -146.34 (26 RT). Shuffling does not destroy the result — the models learned no usable signal; the losses are what a random-label model also loses. Both models are registered DISABLED with the real numbers; neither will be picked by the Meta agent.

## 8. Limitations (for the coordinator)

- Only 3 symbols, one 730d window (494 bars/symbol), 3 folds. The hold-out is nearly uninformative: 60 bars minus 50 warm-up leaves ~10 decision bars (logreg 0 RTs, GB 3 RTs).
- Segment replay handicap: `backtest_symbol` replays a segment with only that segment's bars, so the first 50 bars of every IS/OOS segment have no features. A live deployment would have full history; the WF numbers are therefore a lower bound on trade frequency, not an upper bound on skill.
- Regime attribution is segment-level (dominant ADX regime of each fold x symbol segment), not trade-level: `backtest_symbol` returns round-trip counts, not entry dates, so trade-level pairing would need a replay re-implementation. Both regimes were negative, so `suited_regimes` is empty either way.
- A later `python pool.py --seed` re-derives these specialists from the variant table and would reset status to 'active' and regimes to `['trending']`; the variant rows keep the honest status/numbers, and meta.py excludes a recorded FAIL regardless of pool status.
- The live `statlearn_logreg` / `statlearn_gb` registry entries exist only in a process that has run statlearn.py (final refit); a fresh `python backtest.py --strategy statlearn_logreg` will not resolve the name. The agent.py patch below runs the WF (which registers) instead of assuming the name exists.

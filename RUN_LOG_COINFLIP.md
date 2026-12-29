# Coin-flip test — RUN LOG (30 Dec 2026)

The sixth check from the trading-bot reel (cost filter, regime filter,
coin-flip test, sensitivity test, out-of-sample test, kill switch).
The agent already had five of the six; this is the missing one. The
question: does a strategy's *entry selection* carry any skill, or would
random entries do just as well?

Module: `coinflip.py` (see its docstring for the full method).
CLI: `python agent.py coinflip --strategy <name> --sims 1000 --seed 42`
(also `python coinflip.py ...` standalone). System Python only.
Self-test: `python coinflip.py --self-test` — 18/18 passed.

## Method (one paragraph)

For each strategy, replay the SAME walk-forward out-of-sample segments
the walk-forward harness uses (same bars, same folds, hold-out
excluded). Real result: `backtest_symbol` over each OOS segment with
the same two-pass sizing walkforward() uses, pooled into the real OOS
expectancy. Random result: 1,000 simulations (seed 42); per sim, per
OOS segment, draw exactly N entry bars uniformly at random, where N is
the real strategy's OOS round-trip count in that segment (the
frequency-matching rule); entries that fall while a position is open
are skipped and counted. Bracket geometry is sampled from the real
strategy's own BUY-signal stop/target fractions pooled across the OOS
segments. Direction is a coin flip per entry intraday (50/50
long/short) and long-only in delivery. Sizing is the same as the real
OOS leg's (the fold's measured in-sample expectancy — half-Kelly when
positive, fixed-fractional otherwise). Exits are the same stop /
target / signal / 15:15 square-off logic, with signal exits taken from
the real strategy's own precomputed signal series. Both legs pay the
same Indian cost model; cash starts at Rs 1,00,000 per segment; an
open position at the segment end is marked at the last close.
Verdict: "BEATS RANDOM" only if the real OOS expectancy exceeds the
95th percentile of the random distribution. Profitability is reported
separately — beating random is not the same as making money.

## Results (1,000 sims, seed 42, 3 symbols RELIANCE/TCS/INFY)

| Strategy | Real OOS exp (RT) | Random mean | Random median | Random p5 | Random p95 | % sims beating real | % sims positive | Verdict | Profitable? |
|---|---|---|---|---|---|---|---|---|---|
| sma_rsi (delivery) | −₹204.26 (8) | −₹143.38 | −₹145.10 | −₹219.45 | −₹63.32 | 91.1% | 0.2% | DOES NOT BEAT RANDOM | no |
| orb (5m) | −₹45.72 (37, 28 short) | −₹48.31 | −₹47.39 | −₹101.48 | +₹3.12 | 47.8% | 6.5% | DOES NOT BEAT RANDOM | no |
| vwap_pullback (5m) | −₹0.83 (36) | −₹43.69 | −₹45.66 | −₹73.26 | −₹7.92 | 1.9% | 1.8% | BEATS RANDOM | no |
| vwap_pullback_relvol (5m) | +₹1.80 (32) | −₹44.79 | −₹45.48 | −₹79.35 | −₹8.43 | 2.4% | 2.6% | BEATS RANDOM | yes (nominal — see below) |

Full per-strategy output (verbatim from the runs):

### sma_rsi — DOES NOT BEAT RANDOM (exit 1, runtime 3.3s)

```
real OOS expectancy: Rs -204.26 over 8 round trips
random distribution (1000 sims with trades, 0 with no trades):
  mean Rs -143.38 | median Rs -145.1 | stdev Rs 47.12 | p5 Rs -219.45 |
  p95 Rs -63.32 | range Rs -301.84 .. Rs 5.11
  91.1% of random sims beat the real strategy | 0.2% of random sims
  were positive at all
  mean round trips per sim: 7.4 (real: 8) | median 7.0 | skipped entries
  (drawn while a position was open): 343
sizing: 1/9 OOS legs sized half-Kelly (IS expectancy positive in those
folds); the rest fixed-fractional. Real and random legs use the same
sizing on every leg.
geometry: 170 real BUY signals pooled | median stop distance 8.00% of
price | median target distance 16.00% of price
VERDICT: DOES NOT BEAT RANDOM (real Rs -204.26 vs random p95 Rs -63.32)
profitable after costs: no
```

Reading: sma_rsi's entries are *worse than chance*. Random entries
lose ₹143/trade on average in this window (costs + a falling market);
the real strategy loses ₹204/trade — 91.1% of random sims beat it.
The crossover entries buy into downtrends (the SMA lag buys the
dead-cat bounce and rides it to the 8% stop). This is the strongest
negative result in the test: not just "no edge", but negative entry
skill. Note the small sample (8 real round trips, ~7 per sim), so the
random distribution is wide (stdev ₹47) — but the real number sits
near the bottom of it, not the top.

### orb — DOES NOT BEAT RANDOM (exit 1, runtime 7.6s)

```
real OOS expectancy: Rs -45.72 over 37 round trips
random distribution (1000 sims with trades, 0 with no trades):
  mean Rs -48.31 | median Rs -47.39 | stdev Rs 31.71 | p5 Rs -101.48 |
  p95 Rs 3.12 | range Rs -165.92 .. Rs 47.76
  47.8% of random sims beat the real strategy | 6.5% of random sims
  were positive at all
  mean round trips per sim: 30.3 (real: 37) | median 30.0 | skipped
  entries (drawn while a position was open): 6682
geometry: 21 real BUY signals pooled | median stop distance 1.56% of
price | median target distance 2.35% of price
VERDICT: DOES NOT BEAT RANDOM (real Rs -45.72 vs random p95 Rs 3.12)
profitable after costs: no
```

Reading: orb is statistically indistinguishable from random entries —
47.8% of random sims beat it, i.e. a coin flip about a coin flip. The
opening-range breakout adds no timing skill over uniform random
entries in this window. Caveat: the geometry pool is thin (only 21
BUY signals in the OOS segments), and 28 of the 37 real round trips
are shorts whose brackets are mirrored from the long geometry (the
real short bracket is range-based: stop at the range high, target
1.5R below — the same 1.5R family, so the mirroring is reasonable,
but it is an assumption, stated here).

### vwap_pullback — BEATS RANDOM (exit 0, runtime 6.9s)

```
real OOS expectancy: Rs -0.83 over 36 round trips
random distribution (1000 sims with trades, 0 with no trades):
  mean Rs -43.69 | median Rs -45.66 | stdev Rs 19.6 | p5 Rs -73.26 |
  p95 Rs -7.92 | range Rs -115.33 .. Rs 26.53
  1.9% of random sims beat the real strategy | 1.8% of random sims
  were positive at all
  mean round trips per sim: 31.2 (real: 36) | median 31.0 | skipped
  entries (drawn while a position was open): 4754
sizing: 1/9 OOS legs sized half-Kelly (IS expectancy positive in those
folds); the rest fixed-fractional. Real and random legs use the same
sizing on every leg.
geometry: 142 real BUY signals pooled | median stop distance 0.49% of
price | median target distance 0.97% of price
VERDICT: BEATS RANDOM (real Rs -0.83 vs random p95 Rs -7.92)
profitable after costs: no — beating random is not the same as making
money.
```

Reading: vwap_pullback's entries DO carry skill — random entries lose
₹44/trade in the same segments, the real entries lose ₹0.83/trade,
and only 1.9% of random sims beat it. The VWAP-bounce + trend +
volume entry filter is worth about ₹43/trade over chance. But the
strategy still loses money after costs: the skill is real and
insufficient. This is the cleanest illustration of the two questions
the test separates — (a) is there entry skill? yes; (b) does it make
money? no.

### vwap_pullback_relvol — BEATS RANDOM (exit 0, runtime 7.1s)

```
real OOS expectancy: Rs 1.8 over 32 round trips
random distribution (1000 sims with trades, 0 with no trades):
  mean Rs -44.79 | median Rs -45.48 | stdev Rs 21.59 | p5 Rs -79.35 |
  p95 Rs -8.43 | range Rs -105.78 .. Rs 17.87
  2.4% of random sims beat the real strategy | 2.6% of random sims
  were positive at all
  mean round trips per sim: 27.5 (real: 32) | median 28.0 | skipped
  entries (drawn while a position was open): 4443
geometry: 100 real BUY signals pooled | median stop distance 0.58% of
price | median target distance 1.17% of price
VERDICT: BEATS RANDOM (real Rs 1.8 vs random p95 Rs -8.43)
profitable after costs: yes — beating random is not the same as making
money.
```

Reading: the relvol variant is the only strategy that is both
better than random AND nominally profitable — but "profitable" here
means +₹1.80/trade over 32 round trips, i.e. about ₹58 total. That
is statistical noise with a positive sign, not an edge. The 11-symbol
validation (RUN_LOG_RELVAL) already refuted this variant at
−₹17.54/trade over 118 round trips, and the coin-flip test does not
rescue it: beating random on 3 symbols in one window is consistent
with a small-sample fluke that a bigger universe kills. The variant
stays DISABLED. Its entries do show the same skill vs random as the
parent (2.4% of sims beat it, vs 1.9% for the parent) — the volume
filter adds nothing measurable on top of the parent's entry skill.

## Cross-checks (the numbers are real, not re-derived)

* Real OOS expectancies were cross-checked against a fresh
  `backtest.py --walkforward` run the same day (30 Dec 2026):
  vwap_pullback −₹0.83/36 RT and orb −₹45.72/37 RT match exactly.
  sma_rsi −₹204.26/8 RT matches RUN_LOG_WF exactly (the 730d daily
  window is stable day to day).
* The relvol variant was reconstructed from innovator._eval_relvol
  with the same fixed parameters (mult 1.5, window 20); its real OOS
  +₹1.80/32 RT reproduces the innovator's stored record (variant
  rows 2/31) exactly, so the reconstruction is faithful.
* The half-Kelly leg (fold 2, TCS, vwap_pullback and sma_rsi): IS
  f* = 0.0464 from 6 IS round trips (win rate 0.50, avg win
  ₹179.46, avg loss ₹162.82). Half-Kelly risk would be 2.32% of
  capital, which the 0.5% policy cap cuts to 0.5% — so that leg
  sizes identically to fixed-fractional in practice; only the
  risk-Rs accounting differs, which does not touch expectancy in Rs.
  Random legs use the same IS expectancy on the same legs, so sizing
  cannot confound the comparison either way.

## Window-shift note (why orb/vwap differ from RUN_LOG_WF)

RUN_LOG_WF (29 Dec 2026 fetch) recorded orb OOS −₹108.95/11 RT and
vwap_pullback OOS −₹13.38/54 RT. Today's fresh fetch (30 Dec) gives
orb −₹45.72/37 RT and vwap_pullback −₹0.83/36 RT. The intraday
window is a rolling ~60 sessions: each day's fetch drops the oldest
session and adds the newest, so the fold boundaries move and the OOS
segments contain different sessions. Orb's entries are sparse and
session-dependent, so its OOS count moves a lot (11 → 37 RT). The
coin-flip comparison is unaffected — real and random are always
computed on the SAME segments in the SAME run — but it is a reminder
that intraday OOS numbers on a 60-session window are themselves
unstable. The daily (sma_rsi) numbers did not move at all.

## Honest caveats

* Frequency matching is by drawn entries, not by realised trades:
  entries drawn while a position is open are skipped, so sims average
  fewer round trips than the real strategy (e.g. vwap 31.2 vs 36,
  orb 30.3 vs 37, relvol 27.5 vs 32, sma_rsi 7.4 vs 8). The comparison
  is per-trade expectancy, which is count-invariant in expectation,
  but the skip rate is reported, not hidden.
* Signal exits use the real strategy's own signals. A random long is
  exited when the real strategy would emit SELL, a random short when
  it would emit BUY. Without this the random trades could not exit
  early at all, which would flatter the real strategy. The test is
  therefore strictly about entry timing/direction, not about exits.
* Bracket geometry is sampled from the real strategy's BUY signals
  only; random shorts mirror the long geometry. For orb the pool is
  thin (21 signals) — see its section.
* 1,000 sims, seed 42 — the p95 is estimated from 1,000 draws, so it
  carries Monte Carlo noise of roughly ±₹2-4 (stdev/sqrt(1000) on the
  mean is ~₹0.6-1.5; the p95 is noisier). No verdict here is close to
  its threshold except orb's, which is nowhere near it (47.8% of
  sims beat real — the middle of the distribution).
* The test does not touch the risk engine, the Portfolio Manager's
  evidence bar, or the human checkpoint. Nothing was tuned to make
  any strategy pass — and two of the four did not.

## Bottom line

* Entry skill exists in exactly one family: vwap_pullback (and its
  relvol variant) beat random decisively (1.9% / 2.4% of sims beat
  them). sma_rsi is worse than random; orb is random.
* Nothing here changes the trading conclusion: no strategy makes
  money after costs except the relvol variant's +₹1.80/trade, which
  the 11-symbol validation already showed was a fluke. The coin-flip
  test adds a sharper diagnosis — vwap's problem is not its entries
  (they beat chance by ~₹43/trade) but that the edge is too small to
  survive Indian costs — while sma_rsi's problem IS its entries.

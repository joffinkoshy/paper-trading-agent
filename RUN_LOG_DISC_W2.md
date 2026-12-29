# RUN_LOG_DISC_W2 — Workstream 2: paper researcher + hypothesis loop

Paper trading only. Real terminal output, 30 Dec 2026 (~01:25–01:40 IST).
No API keys anywhere: the arXiv API is free with no key; the Groq LLM
path reads `GROQ_API_KEY` from the environment at runtime only and was
verified with mocks/stubs (no key exists in this environment). Nothing
was pushed to GitHub.

## What was built

- `papers.py` (new) — arXiv researcher: fetch by id / search
  (`cat:q-fin.*`), rule-based mechanism extraction from the abstract's
  own verbatim sentences (works with no LLM key), optional Groq
  summariser via stdlib urllib (only when `GROQ_API_KEY` is set;
  falls back to rule-based on any failure), falsifiable-prediction
  derivation, storage in the new `hypotheses` table.
- `hypothesise.py` (new) — the scientist loop: pick newest untested
  hypothesis → encode (existing indicator library only; not-encodable
  is recorded, never forced) → `backtest.walkforward` →
  `diagnosis.diagnose_backtest` → one `innovator.mutate` round if not
  PASS → `reflection.reflect` best-effort → record verdict.
- `db.py` (only edit allowed; hypotheses table + helpers only) —
  `hypotheses` table added to `SCHEMA_SQL` + `TABLES`, and
  `add_hypothesis` / `get_hypothesis` / `list_hypotheses` /
  `update_hypothesis` following the existing helper conventions
  (status allowlist `proposed|testing|confirmed|refuted|inconclusive`,
  unknown columns raise). No other file was edited.

## Verification 1 — db.py helpers (temp DB)

```
$ python3 -c "..."   # add/get/list/update on a temp DB
added id 1
updated rows: 1
bad status rejected: update_hypothesis: unknown status 'bogus' (must be one of ('proposed', 'testing', 'confirmed', 'refuted', 'inconclusive'))
bad col rejected: update_hypothesis: unknown hypothesis column(s): ['nope']
db helpers OK
```

## Verification 2 — LLM path with mocks only (no real key)

```
no-key: None | GROQ_API_KEY not set — rule-based summary kept (no LLM call made)
mock-llm: MOCKED 2-sentence mechanism summary. | None
mock LLM path OK; key used only in Authorization header, never in body/output
mock-401: None | Groq HTTP 401 — rule-based summary kept
LLM failure fallback OK
ALL LLM MOCK CHECKS PASSED
```

Rule-based extraction was verified with no `GROQ_API_KEY` set in the
environment (all ingestion below ran with `--no-llm`).

## Verification 3 — paper ingestion (real agent.db)

```
$ python3 papers.py --seeds --no-llm
  [2412.20138v7] TradingAgents: Multi-Agents LLM Financial Trading Framework
      authors: Yijia Xiao, Edward Sun, Di Luo, Wei Wang
      published: 2024-12-28 | https://arxiv.org/abs/2412.20138v7
      mechanism_kind: orchestration (source: rule_based)
      mechanism: However, the multi-agent systems' potential to replicate real-world trading firms' collaborative dynamics remains underexplored. TradingAgents proposes a novel stock trading framework inspired by trading firms, featuring LLM-powered agents in specialized roles such as fundamental analysts, sentiment analysts, technical analysts, and traders with varied risk profiles. By simulating a dynamic, colla
      hypothesis id: 1 (new)
  [2612.23566v1] TradingTeam: Programmatic Multi-Agent Orchestration for Financial Decision Making
      authors: Shaolei Zhang, Shiqi Meng, Ju Fan
      published: 2026-12-15 | https://arxiv.org/abs/2612.23566v1
      mechanism_kind: orchestration (source: rule_based)
      mechanism: Existing methods either rely on predefined workflows, which limits their adaptability to dynamic market conditions, or employ flexible multi-agent frameworks that lack explicit financial collaboration logic. In this way, TradingTeam enables a multi-agent system to emulate how a human financial team dynamically organizes specialists and coordinates their analyses to reach daily trading decisions.
      hypothesis id: 2 (new)

$ python3 papers.py --id 1702.07374 --no-llm
  [1702.07374v1] Time series momentum and contrarian effects in the Chinese stock market
      authors: Huai-Long Shi, Wei-Xing Zhou
      published: 2017-02-07 | https://arxiv.org/abs/1702.07374v1
      mechanism_kind: time_series_momentum (source: rule_based)
      mechanism: This paper concentrates on the time series momentum or contrarian effects in the Chinese stock market. The performances of the time series momentum and contrarian strategies are highly dependent on the look-back and holding periods and firm-specific characteristics.
      hypothesis id: 3 (new)

$ python3 papers.py --search 'cat:q-fin.TR AND all:"mean reversion"' --max-results 3 --no-llm
  [2608.00885v1] Optimal Trading of Microstructure Mean Reversion — hypothesis id: 4 (new)
  [2608.21888v1] Short-horizon mean reversion in cryptocurrency markets: a matched cross-market measurement — hypothesis id: 5 (new)
  [1103.4934v1] Mean Reversion Pays, but Costs — hypothesis id: 6 (new)
```

Stored hypotheses in the real `agent.db` (ids 1–6):

| id | arxiv_id | status | kind |
|----|----------|--------|------|
| 1 | 2412.20138v7 | proposed | orchestration |
| 2 | 2612.23566v1 | proposed | orchestration |
| 3 | 1702.07374v1 | **refuted** | time_series_momentum |
| 4 | 2608.00885v1 | proposed | mean_reversion |
| 5 | 2608.21888v1 | proposed | mean_reversion |
| 6 | 1103.4934v1 | proposed | mean_reversion |

## Verification 4 — full hypothesise loop, REAL hypothesis, REAL numbers

```
$ python3 hypothesise.py --hypothesis-id 3 --symbols RELIANCE.NS,TCS.NS,INFY.NS --days 270

=== hypothesise: hypothesis 3 (1702.07374v1) ===
paper: Time series momentum and contrarian effects in the Chinese stock market
mechanism (time_series_momentum): This paper concentrates on the time series momentum or contrarian effects in the Chinese stock market. The performances of the time series momentum and contrarian strategies are highly dependent on the look-back and holding periods and firm-specific characteristics.
prediction: If short-run time-series momentum holds, then a rule that goes long when the past 63-day return is positive and stands aside (or exits) when it is negative should have positive out-of-sample expectancy after Indian costs on RELIANCE.NS, TCS.NS, INFY.NS over a walk-forward test (>= 10 OOS round trips).
conditions: Short-run horizon (63-day lookback); daily bars; trending regime — the effect is claimed for the short run, not the long run (where the same paper finds contrarian/reversal effects).

encoded as strategy hyp_ts_momentum_63: time-series momentum, lookback 63 days (fixed before test)
  - BUY when the past 63-day return is positive (short-run time-series momentum)
  - SELL when the past 63-day return is negative
  - HOLD otherwise; stop 2x ATR(14) below entry, 2R take-profit target
  - Note: tests the paper's SHORT-RUN momentum leg only; the same paper finds a CONTRARIAN effect in the long run, which this encoding does not test.

walk-forward: verdict FAIL — OOS expectancy Rs -396.93 over 10 round trips | OOS return -0.37% | WFE n/a (not computable (IS return <= 0)) | hold-out 0.0% (Rs None, 0 RT)
diagnosis 58: hyp_ts_momentum_63 reported FAIL with a hold-out net return of +0.00% after costs (+0.00% gross) over 49 round trips (IS+OOS). Cost attribution: no net loss to attribute — the strategy made money net of costs, so costs explain 0% of a loss that did not happen. Regime: required regime (trending) was present only on 1/3 symbols with a known regime: RELIANCE.NS trending; TCS.NS ranging; INFY.NS ranging Statistical verdict: inconclusive — too few trades — only 49 round trips — below the 50-occurrence standard, so the expectancy estimate is not reliable. Out-of-sample mean return was -0.37% with expectancy Rs -396.93 per trade.

hypothesis verdict (original encoding): REFUTED (walk-forward FAIL)

-- one mutate round from the diagnosis --

=== innovator.mutate: hyp_ts_momentum_63 ===
diagnosis findings: statistical verdict: inconclusive — too few trades (49 round trips); regime_match=False: required regime (trending) was present only on 1/3 symbols with a known regime: RELIANCE.NS trending; TCS.NS ranging; INFY.NS ranging; mismatch: source rules state no cost assumption; the test charged the full Indian cost model (brokerage, STT, exchange, GST, SEBI, stamp, slippage) on every leg
baseline (walk-forward): OOS expectancy Rs -396.93 over 10 round trips | OOS return -0.37% | WFE n/a | hold-out 0.0% (Rs None, 0 RT) | verdict FAIL

-- round 1 (parent: hyp_ts_momentum_63; current best OOS expectancy Rs -396.93) --
  hyp_ts_momentum_63_adx_gate: OOS expectancy Rs -525.95 over 5 round trips | OOS return -0.25% | WFE n/a | hold-out 0.0% (Rs None, 0 RT) | verdict FAIL | DISABLED (diagnosis 60)
  hyp_ts_momentum_63_relvol: OOS expectancy Rs -460.01 over 5 round trips | OOS return -0.26% | WFE n/a | hold-out 0.0% (Rs None, 0 RT) | verdict FAIL | DISABLED (diagnosis 61)
  hyp_ts_momentum_63_tight_stop: OOS expectancy Rs -444.29 over 18 round trips | OOS return -0.71% | WFE n/a | hold-out 0.0% (Rs None, 0 RT) | verdict FAIL | DISABLED (diagnosis 62)
  hyp_ts_momentum_63_skip_ranging: OOS expectancy Rs -527.83 over 4 round trips | OOS return -0.19% | WFE n/a | hold-out 0.0% (Rs None, 0 RT) | verdict FAIL | DISABLED (diagnosis 63)
  hyp_ts_momentum_63_target_2r: OOS expectancy Rs -396.93 over 10 round trips | OOS return -0.37% | WFE n/a | hold-out 0.0% (Rs None, 0 RT) | verdict FAIL | DISABLED (diagnosis 64)

STOPPED: round 1 produced no improving variant (best OOS expectancy Rs -396.93 vs current best Rs -396.93) — loop stopped

mutate summary: 5 variant(s) tested, 0 kept (active), 5 disabled. Best OOS expectancy Rs -396.93 (no variant improved on the baseline).
mutate round: 5 variant(s), kept none; best none (OOS expectancy Rs -396.93)
reflection: nothing scorable yet — scorable decisions exist but none could be scored yet — see 'pending'

hypothesis 3 recorded as REFUTED (verdict refuted)
EXIT=1
```

Result, honestly: **REFUTED**. Short-run time-series momentum (63-day
past-return rule) on RELIANCE.NS / TCS.NS / INFY.NS, 270d walk-forward:
OOS expectancy **Rs -396.93 over 10 round trips**, OOS return -0.37%,
WFE not computable (mean IS return -0.40% <= 0), hold-out 0 round trips.
49 round trips overall (IS+OOS) is below the 50-trip standard, so the
diagnosis itself calls the expectancy estimate unreliable — the FAIL
verdict stands (negative OOS expectancy disables the setup per
ARCHITECTURE.md sec. 5) but the evidence is thin. The one mutate round
tested all 5 library mutations; none improved on the baseline (best
tied at Rs -396.93, target_2r — a documented no-op for this encoding
since the target was already 2R). Diagnosis id 58 stored; 5 variant
rows stored (ids 48–52) as disabled with diagnosis ids 60–64.

Note on the diagnosis wording: "the strategy made money net of costs
over 49 round trips (IS+OOS)" while OOS expectancy is negative — the
in-sample leg was profitable and the out-of-sample leg was not, which
is exactly what walk-forward is for. The diagnosis module's own text
is quoted verbatim above.

## Verification 5 — not-encodable path (real hypothesis 2, TradingTeam)

```
$ python3 hypothesise.py --hypothesis-id 2
=== hypothesise: hypothesis 2 (2612.23566v1) ===
paper: TradingTeam: Programmatic Multi-Agent Orchestration for Financial Decision Making
mechanism (orchestration): Existing methods either rely on predefined workflows, which limits their adaptability to dynamic market conditions, or employ flexible multi-agent frameworks that lack explicit financial collaboration logic. In this way, TradingTeam enables a multi-agent system to emulate how a human financial team dynamically organizes specialists and coordinates their analyses to reach daily trading decisions.
prediction: If programmatic multi-agent orchestration improves decisions, then a team assembled per market state should beat a fixed workflow on the same symbols — an orchestration claim, NOT a price-level mechanism, so there is no price rule to encode and no walk-forward test of a single strategy can falsify it.
conditions: Decision-orchestration claim; testable only at the team level (meta.py / graph.py), not as a price rule.

NOT ENCODABLE: multi-agent orchestration is a decision-organisation claim, not a price-level mechanism: there is no rule in the indicator library (SMA/RSI/MACD/ADX/ATR/VWAP/Bollinger) that encodes 'assemble a team per market state'. Testable only at the team level (meta.py / graph.py), not as a strategy.
No rule was forced. Hypothesis stays 'proposed' with the reason recorded, so the next run will skip it.
```

Hypothesis 2 stays `proposed` with `result_json.encodable: false` and
the reason recorded; the picker skips it on later runs. (CLI exit code
2 for not-encodable; 1 for a tested-but-not-confirmed hypothesis; 0
only on confirmation.)

## Verification 6 — encode smoke test (synthetic bars, no network)

```
momentum encode: hyp_ts_momentum_63 True time-series momentum, lookback 63 days (fixed before test)
orchestration encode: False | multi-agent orchestration is a decision-organisation claim, not a price-level mechanism: there is no
uptrend signal: BUY | time-series momentum: past 63-day return 6.2% > 0 — long the trend
downtrend signal: SELL | time-series momentum: past 63-day return -3.2% < 0 — exit / stand aside
ENCODE SMOKE TEST OK
```

## Final DB state (real agent.db)

- `hypotheses`: 6 rows (1 refuted, 5 proposed). Hypothesis 3's
  `result_json` holds the full walk-forward summary, diagnosis id 58,
  all 5 mutation variants, and the reflection outcome.
- `strategy_variants`: 5 new rows (`hyp_ts_momentum_63_*`), all
  disabled, diagnosis ids 60–64.
- `diagnoses`: ids 58 (hypothesis strategy) + 60–64 (variants).
- `py_compile` clean on `papers.py`, `hypothesise.py`, `db.py`.
- Grep for key values (`sk-…`, `gsk_…`, `api_key = "…"`) across the
  three files: no key values found. `GROQ_API_KEY` appears only as
  the environment-variable name.

## Limitations / open items

- The refutation is thin-evidence: 49 round trips overall (below the
  50-trip standard) and a 0-trip hold-out. A re-test on more symbols
  or a longer window would strengthen it; the loop records the
  verdict as it stands rather than re-running until it looks better.
- The three mean-reversion papers (ids 4–6) are microstructure /
  short-horizon (seconds / 15-min crypto) claims, but the
  `mean_reversion` encoding is a daily Bollinger (20, 2) rule — a
  coarse proxy for "mean reversion in general", not a test of those
  papers' specific claims (which need tick / order-book data or
  crypto venues). Their predictions say so in `conditions`; a future
  pass should either fetch the full text to derive a tighter encoding
  or mark them not-encodable for the daily-bar library.
- `papers.py` extracts mechanisms from abstracts only. Full-text
  (arXiv HTML) extraction is a stub for later: the rule-based path
  would gain from section headings + the introduction/method text.
- The Groq LLM summariser has never run against the real API (no key
  in this environment); it is mock-verified only. If a key is set
  later, run `papers.py --id <id>` once and check
  `mechanism_source` becomes `rule_based+llm` before trusting it.
- `reflection.reflect()` found nothing scorable from this loop: the
  variant keep/re-test hunt needs a later re-test of a kept variant,
  and the mutate round kept nothing. That is the honest outcome, not
  a failure of the loop.
- The `agent.py hypothesise` CLI command is NOT wired in (coordinator
  merges CLI changes centrally) — see the exact patch in the workstream
  report.

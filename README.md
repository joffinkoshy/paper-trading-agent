# paper-trading-agent

A fully developed **paper-trading agent** in plain Python. It watches NSE
stocks, plans with a Perceive → Plan → Act → Observe loop, uses typed tools,
keeps working + episodic + semantic + procedural memory in SQLite, journals
every signal and trade, learns lessons from failures, researches trading
strategies on the web, backtests them with a realistic Indian cost model, and
disables any setup whose after-cost expectancy is negative.

> **PAPER TRADING ONLY.** The portfolio is simulated cash (₹1,00,000
> starting balance) stored in a local SQLite database (`agent.db`). There is
> no broker, no live order, no login and no credential of any kind. Nothing
> here places a real trade. **Not financial advice.**

## What it is — and what it is not

- **Rule-based planner by default, LLM strictly optional.** The planner
  reasons with explicit logged traces (regime, setup, risk, lesson check)
  and a `Reasoner` interface. An LLM reasoner (`llm_reasoner.py`) can
  plug into it — Gemini (free tier, your own key via env var) or local
  Ollama — but with no key and no Ollama it runs exactly as before on
  rules. See "LLM reasoner (optional)" below.
- **Two modes, one risk engine.** Graham value investing and Gujral
  intraday trading are kept separate, not mixed: `--mode value` (delivery,
  defensive screen + margin of safety + allocation) and `--mode intraday`
  (opening-range breakout + VWAP pullback, hard 15:15 IST square-off).
- **It learns, but it has not learned to make money.** Every strategy
  backtested so far has negative after-cost expectancy and is disabled by
  the harness's own rule. See "Evaluation" below.

## Foundations (researched 29 Dec 2026)

- **Agent design** — `docs/agent-features-checklist.md`: 45 features from
  Anthropic's "Building effective agents", Reflexion (NeurIPS 2023) and 16
  other sources.
- **Finance & economics** — `docs/finance-economics-study.md`: Benjamin
  Graham, *The Intelligent Investor* (value vs price, margin of safety,
  Mr. Market, defensive screen, 25–75% allocation, behavioural guardrails);
  Malkiel kept as the index benchmark / null hypothesis.
- **Indian day trading** — `docs/indian-day-trading-study.md`: Ashwani
  Gujral, *How to Make Money in Intraday Trading* (ADX regime filter, ORB,
  VWAP, 0.5% risk/trade, 15:15 square-off, 2% daily-loss halt, Indian
  costs). Both study notes are honest that they come from summaries/reviews,
  not cover-to-cover reads.
- **Architecture** — `docs/ARCHITECTURE.md`: module breakdown, DB schema,
  planner loop, costs and honesty rules.

## How to run it

```bash
pip install -r requirements.txt   # only requests; stdlib otherwise
python agent.py run --mode intraday --symbols RELIANCE.NS,TCS.NS,INFY.NS
python agent.py run --mode value --symbols RELIANCE.NS,TCS.NS,INFY.NS
python agent.py run --mode intraday --symbols TCS.NS --reasoner mock   # LLM plumbing test, no key/server
python agent.py run --mode intraday --symbols TCS.NS --reasoner gemini # needs GEMINI_API_KEY; falls back to rules without it
python agent.py backtest --strategy orb --symbols RELIANCE.NS --days 60
python agent.py backtest --all --days 270
python agent.py backtest --all --walkforward --days 270   # v3: folds + hold-out; only this mode can PASS
python metrics.py   # metrics self-test (31 checks)
python agent.py journal --days 7
python agent.py recall --symbol TCS.NS
python agent.py reindex
python agent.py research --query "opening range breakout strategy rules"
python agent.py learn --run 4
python agent.py report
```

## Files

| File | What it is |
|---|---|
| `agent.py` | CLI only (run / backtest / journal / recall / research / learn / report) |
| `agent_v1.py` | The original v1 single-file agent, preserved for history |
| `planner.py` | Perceive → Plan → Act → Observe loop, reasoning traces, lesson recall, pre-execution critique, stopping conditions, checkpointing |
| `llm_reasoner.py` | Optional LLM reasoners behind the planner's `Reasoner` interface: Gemini (free tier, `GEMINI_API_KEY` env var only), local Ollama (`llama3.1:8b`), and a mock reasoner for plumbing tests. Every reply is parsed defensively and the rule-based safety vetoes always win; an unavailable backend falls back to rules. |
| `config.py` | Policy constants + written investment policy (0.5% risk/trade, 2% daily-loss halt, 15:15 square-off, Graham 25–75% allocation, Indian cost rates verified against Zerodha 29 Dec 2026) |
| `db.py` | SQLite `agent.db`, all SQL lives here (trades, episodes, lessons, strategies, journal, runs, observations) |
| `market.py` | Price data via Yahoo Finance free chart API (daily + 5m/15m intraday), retries with backoff, never invents prices |
| `indicators.py` | SMA, EMA, RSI, MACD, ATR, ADX, VWAP, pivot points, previous-day high/low |
| `screener.py` | Graham defensive screen (parameterised); fundamentals from Screener.in public pages (no key, no login), Yahoo quote as fallback; returns `data_unavailable` when both are blocked — never a guessed pass |
| `strategies.py` | Strategy registry with provenance: `sma_rsi`, `orb`, `vwap_pullback`, `graham_value`, plus researched strategies |
| `risk.py` | Position sizing (risk ÷ stop distance), bracket/trailing stops, limits, Indian cost model; v3 adds half-Kelly sizing (`kelly_fraction`, `half_kelly_qty`), capped at the 0.5% risk-per-trade cap and the 25% position cap, falling back to fixed-fractional sizing when no measured expectancy exists |
| `portfolio.py` | Simulated portfolio over the DB (FIFO closes, idempotent fills, 25% position cap) |
| `tools.py` | Tool registry — 10 schema-validated tools the planner calls |
| `memory.py` | Working, episodic, semantic and procedural memory over SQLite, with hybrid retrieval (TF-IDF vector similarity + keyword + symbol + recency) and consolidation; vectors in the `embeddings` table, rebuilt with `python agent.py reindex` |
| `journal.py` | Trade journal (signals, rejections, fills, halts, reviews) + readable report |
| `learning.py` | Post-trade review, lesson extraction, mistake log, pre-execution critique |
| `research.py` | Web strategy research (DuckDuckGo HTML, free, no key): fetch, encode, backtest, record provenance |
| `backtest.py` | Evaluation harness: costs included, return vs buy-and-hold and Nifty 50, win rate, max drawdown, expectancy, pass/fail verdict; v3 adds walk-forward validation (180d IS / 90d OOS / 90d step, 60-bar hold-out), metrics.py metrics per symbol and in aggregate, and a rule that no strategy can PASS without an out-of-sample result |
| `metrics.py` | Pure risk/return metrics over an equity curve + per-trade P&L: Sharpe, Sortino, Calmar, CAGR, profit factor, max drawdown + drawdown duration, expectancy (Rs and R). Returns None on insufficient data, never a fabricated number; `python metrics.py` runs its self-test |
| `agent.db` | SQLite state (created on first run) |
| `portfolio.json`, `memory.json` | v1 state files — history only, no longer read |
| `RUN_LOG.md` | Real terminal output from the verification runs |
| `RUN_LOG_WF.md` | Real terminal output from the v3 walk-forward verification runs (29 Dec 2026) |
| `RUN_LOG_LLM.md` | Real terminal output from the LLM-reasoner verification runs (default, mock, Gemini-no-key fallback, Ollama-no-server fallback) |
| `docs/` | Research notes and architecture |

## How the agent works (one run)

1. **Perceive** — re-read ground truth: portfolio from the DB, market via tools.
2. **Recall** — lessons and episodes for this symbol/setup from memory.
3. **Reason** — explicit logged trace: regime (ADX), setup/signal, risk, lesson check.
4. **Critique** — pre-execution check against the mistake log; a plan matching a known past error is revised (a flagged BUY becomes HOLD).
5. **Act** — exactly one state-changing tool call; the result feeds the next observation.
6. **Checkpoint** — each step persisted to the episodes table.
7. **Evaluate & reflect** — pass/fail vs goal criteria, Reflexion-style verbal reflection on failure, lessons written by `learn`.

Stopping conditions: max 12 steps, wall-clock budget, no-progress detection
(same failing call 3× → reflect once, then stop with a handoff packet in the
journal). Transient failures retry ≤2 with backoff; permanent errors are never
blind-retried.

## LLM reasoner (optional)

The LLM is **strictly optional**. With no key and no Ollama server, the
planner runs exactly as before on deterministic rules — no API call is made,
and every step's trace says `reasoner: rule-based`. The LLM only ever
*advises* on the same context the rules use (regime, ADX, strategy, signal,
lessons, critique flags, risk); its reply must be strict JSON
`{"decision", "rationale", "trace"}`, and anything malformed or unsafe falls
back to the rule-based decision. The rule safety vetoes always win: an exit
(stop-loss / square-off) always forces SELL, and a BUY the rules veto
(critique matched a known past error, or the risk check blocked it) stays
HOLD whatever the model says. Every step's trace and the journal's
"run started" line record which reasoner decided.

```bash
# Use Gemini (free tier) — get a free key at https://aistudio.google.com/apikey
# and export it in your shell; never paste it into code, config or docs.
export GEMINI_API_KEY="your-free-key-here"
python agent.py run --mode intraday --symbols TCS.NS --reasoner gemini

# Or run Ollama locally (no key, no cloud): install from https://ollama.com,
# then: ollama pull llama3.1:8b && ollama serve
python agent.py run --mode intraday --symbols TCS.NS --reasoner ollama

# --reasoner auto (the default) tries Gemini if a key is set, else Ollama if
# it answers, else the rules. --reasoner rule forces rules; --reasoner mock
# runs a canned HOLD to test the plumbing with no key and no server.
# The same choice is available as the AGENT_REASONER env var
# (auto|rule|gemini|ollama|mock). A requested backend that is unavailable
# falls back to rule-based with a clear log line — it never crashes a run
# and never calls a paid API.
```

Verification (real runs, 29 Dec 2026 — full output in `RUN_LOG_LLM.md`):
default run → rule-based, exit 0; `--reasoner mock` → mock path, logged as
mock; `--reasoner gemini` with no key → rule-based fallback, no API call;
`--reasoner ollama` with no server → rule-based fallback, no model call.
A live Gemini or Ollama reply has not yet been exercised end-to-end in this
environment (no key, no server here) — that is the remaining check.

## Evaluation — backtest (real results, 29 Dec 2026; full output in `RUN_LOG.md`)

270-day daily window (2025-12-29 → 2026-12-29), ₹1,00,000 per symbol,
Indian costs on every trade. Nifty 50 returned **+10.04%** over the window.

| Strategy | Return | Buy-and-hold | Round trips | Win rate | Max DD | Expectancy/trade (after costs) | Verdict |
|---|---|---|---|---|---|---|---|
| sma_rsi | −0.82% | −26.28% | 9 | 0% | 1.22% | −₹235.15 (−0.49R) | FAIL — DISABLED |
| orb (60d, 5m) | −1.11% | +9.86% | 28 | 17–50% | 1.57% | −₹119.03 | FAIL — DISABLED |
| vwap_pullback (60d, 5m) | −1.23% | +9.86% | 131 | 31–42% | 2.49% | −₹28.16 (−0.06R) | FAIL — DISABLED |
| graham_value | SCREEN ONLY | — | — | — | — | — | evaluates via Screener.in; 6/8 tests, 2 still unavailable (see below) |

Researched strategies (web, encoded, backtested, provenance recorded):
`researched_macd_crossover` −0.89%, −₹141.14/trade (19 RT);
`researched_rsi_mean_reversion` −0.44%, −₹77.33/trade (16 RT);
`researched_bollinger_mean_reversion` −1.02%, −₹170.84/trade (18 RT);
`researched_donchian_breakout` −1.30%, −₹325.17/trade (12 RT).
All FAIL — DISABLED.

Honest reading: **no strategy tested so far makes money after Indian costs.**
vwap_pullback is closest to viable (131 occurrences, only −0.06R/trade —
roughly break-even gross, costs eat it). sma_rsi won 0 of 9 round trips but
cut drawdowns to ~1% vs 27–42% for buy-and-hold. The agent's correct output
right now is "no edge found" — and the Malkiel check says the index wins.
The value of the build is the machinery (loop, memory, learning, research,
harness), not the strategies.

### Walk-forward validation — v3 (real results, 29 Dec 2026; full output in `RUN_LOG_WF.md`)

`python backtest.py --all --walkforward --days 270` (same via
`agent.py backtest --all --walkforward`). Daily strategies: 3 folds of
180d in-sample / 90d out-of-sample, stepped 90d, over 730 calendar days
of history (the fetch is raised from 270d so the folds fit after the
60-bar hold-out is reserved), hold-out = last 60 bars (2026-09-30 →
2026-12-29). Intraday strategies: folds in sessions (IS 30 / OOS 10 /
step 10, hold-out 5 sessions) inside the ~60-session window.
Parameters are fixed from the strategy definition — nothing is tuned on
any OOS segment. Walk-forward efficiency (WFE) = mean OOS return / mean
IS return: > 0.5 robust, 0.3–0.5 weak, < 0.3 likely overfit; when mean
IS return is ≤ 0 no efficiency is computable and the report says so.
**No strategy can PASS without an out-of-sample result**: the plain
backtest now reports at best PROVISIONAL, and a walk-forward PASS needs
OOS expectancy > 0, ≥ 10 OOS round trips, OOS drawdown below
buy-and-hold on ≥ half the OOS segments, and WFE ≥ 0.3.

| Strategy | Folds | Mean IS ret | Mean OOS ret | OOS expectancy | OOS RT | WFE | OOS Sharpe* | Hold-out | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| sma_rsi | 3 | −0.07% | −0.15% | −₹204.26 | 8 | n/a (IS ≤ 0) | −1.30 | −0.38%, −₹395.89 (2 RT) | FAIL — DISABLED |
| orb (5m) | 3 | −0.73% | −0.13% | −₹108.95 | 11 | n/a (IS ≤ 0) | −3.25 | −0.02%, −₹64.74 (1 RT) | FAIL — DISABLED |
| vwap_pullback (5m) | 3 | −0.51% | −0.09% | −₹13.38 | 54 | n/a (IS ≤ 0) | −4.00 | −0.29%, −₹61.71 (14 RT) | FAIL — DISABLED |
| researched_macd_crossover | 3 | −0.73% | −0.29% | −₹222.76 | 11 | n/a (IS ≤ 0) | −1.60 | −0.18%, −₹265.00 (2 RT) | FAIL — DISABLED |
| researched_rsi_mean_reversion | 3 | −0.15% | −0.06% | −₹102.33 | 7 | n/a (IS ≤ 0) | −0.06 | −0.01%, no trades | FAIL — DISABLED |
| researched_bollinger_mean_reversion | 3 | −0.72% | −0.29% | −₹308.71 | 10 | n/a (IS ≤ 0) | −0.84 | +0.45%, +₹450.39 (3 RT) | FAIL — DISABLED |
| researched_donchian_breakout | 3 | −0.82% | −0.32% | −₹242.63 | 12 | n/a (IS ≤ 0) | −1.01 | −0.42%, −₹318.06 (4 RT) | FAIL — DISABLED |
| graham_value | — | — | — | — | — | — | — | — | SCREEN ONLY |

\* OOS Sharpe is the mean across folds/symbols of each segment's Sharpe
on its own equity curve (daily: annualised ×√252; 5-min bars:
×√(252×78)); aggregate metrics are independent means, so e.g. mean
Calmar need not equal mean CAGR / mean max drawdown. A metric that
cannot be computed (e.g. profit factor with no winning trades) is
reported as n/a, never as 0. Every strategy's OOS drawdown beat
buy-and-hold on 9/9 OOS segments — the strategies lose less than
holding, but still lose after costs.

Honest reading, v3: **walk-forward confirms the v2 result — there is
still no edge.** Every strategy's mean IS return is ≤ 0 except
researched_rsi_mean_reversion's fold 1 (WFE 1.095, robust — then fold 2
gave −1.406, so the aggregate is not computable and the OOS expectancy
is still −₹102.33). vwap_pullback remains closest (54 OOS round trips,
only −₹13.38/trade, profit factor 1.07) but its OOS expectancy is
negative and its hold-out (−₹61.71, 14 RT) does not confirm it.
researched_bollinger_mean_reversion's hold-out is positive (+₹450.39)
but on only 3 round trips — not evidence. No parameters were tuned to
chase a pass.

## Known limitations (read before claiming anything about this project)

- **Rule-based planner by default; LLM optional and unverified live.**
  "Reasoning" is explicit if/then logic with logged traces unless an LLM
  reasoner is selected (`--reasoner gemini|ollama`); the Gemini/Ollama
  backends have been verified only for their fallback paths so far — a live
  model reply has not yet been exercised (see `RUN_LOG_LLM.md`).
- **No live execution.** Paper only. No broker integration is planned.
- **Fundamentals come from Screener.in, not Yahoo.** Yahoo's quote
  endpoints return HTTP 401 from this environment, so the Graham screen
  now fetches Screener.in's public company pages
  (`screener.in/company/<SYMBOL>/consolidated/`, no key, no login; one
  plain GET per screen, company pages not disallowed by its robots.txt —
  verified 29 Dec 2026), with Yahoo as fallback. Screener covers market
  cap, price, Stock P/E, book value, dividend yield and 12 years of
  annual EPS (Mar 2015–Mar 2026) plus total borrowings, so 6 of the 8
  Graham tests evaluate — including P/E on true 3y-average EPS and the
  10y earnings-stability and earnings-growth tests. Still unavailable:
  the financial-condition test (Screener publishes no current-assets /
  current-liabilities split, so no current ratio or LT-debt-vs-NCA) and
  the 20y dividend record (only ~12y of payouts shown). NSE India's API
  is Akamai-blocked (HTTP 403) from this environment and Trendlyne /
  MarketsMojo pages were unreachable, so they are not used. Price data
  via Yahoo's chart API works.
- **Backtest `graham_value` can evaluate only 5 of its 8 tests** (it has
  no size test and shares the two unavailable ones), while
  `strategies.GRAHAM["min_screen_pass"]` is 6 — so the backtest path can
  never reach a BUY on current data even for a stock passing everything
  evaluable. That threshold lives in `strategies.py` and was left
  untouched; it needs a deliberate decision, not a silent edit.
- **Intraday backtests are limited to ~60 days** by the free API's 5m/15m
  history. sma_rsi and orb verdicts are provisional (9 and 28 round trips
  — below the 50-occurrence standard).
- **Backtest is simplified.** Trades at bar close; slippage is a stated
  0.05%/leg estimate, not measured; only three symbols and one window were
  tested. Results do not generalise.
- **Walk-forward is thin.** Only 3 folds per strategy (daily: 180d IS /
  90d OOS over ~2y; intraday: 30/10 sessions inside ~60 sessions), and
  OOS round-trip counts are small (7–12 for most delivery strategies),
  so the OOS expectancies are noisy. The 60-bar hold-out is a single
  3-month window (Sep–Dec 2026) — one regime, not a stress test.
- **Memory retrieval is hybrid, but the vector part is TF-IDF, not
  neural semantic search.** `recall()` scores each row as 0.5 × TF-IDF
  cosine similarity + 0.3 × keyword share + 0.2 × recency (+ 0.2 symbol
  bonus), with vectors stored as float32 blobs in the `embeddings`
  table. TF-IDF matches shared (stemmed) terms weighted by IDF, so it
  can surface a differently worded lesson about the same failure when
  the wording still shares discriminative terms — e.g. a lesson stored
  as "do not re-enter an ORB breakout after one failed breakout" is
  retrieved by "failed momentum entry after a volume spike", which
  keyword-only ranking misses (demo output in `RUN_LOG_MEM.md`). It
  cannot match true synonyms with no shared term. A neural backend
  (`sentence-transformers`, all-MiniLM-L6-v2) is supported by
  `memory.py` and used automatically when the package is installed and
  its model loads, but it is **not** installed here: the install needs
  ~1 GB (PyTorch) and was not completed in this environment, so
  `requirements.txt` does not list it and the active backend is TF-IDF.
  New lessons/episodes are indexed lazily on the next hybrid recall;
  `python agent.py reindex` rebuilds the index explicitly.
- **Research encoding covers 5 pattern families** (MACD crossover, RSI mean
  reversion, SMA 50/200, Donchian breakout, Bollinger mean reversion); other
  strategies are recorded as not encodable, not forced into a pattern.
- **Not financial advice.** This is a learning project. Do not trade real
  money based on it.

## Author

Joffin Koshy — B.Tech Mechanical, IIT Guwahati. Python, RAG/LLMs, PyTorch.
Built as a demonstrable agent project: planner loop, tool use, SQLite
memory, journal, learning from mistakes, web strategy research, and an
evaluation harness.

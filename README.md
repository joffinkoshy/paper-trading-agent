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

- **Rule-based planner, no LLM.** The planner reasons with explicit logged
  traces (regime, setup, risk, lesson check) and a `Reasoner` interface an
  LLM can later plug into. It does not claim LLM reasoning.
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
python agent.py backtest --strategy orb --symbols RELIANCE.NS --days 60
python agent.py backtest --all --days 270
python agent.py journal --days 7
python agent.py recall --symbol TCS.NS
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
| `config.py` | Policy constants + written investment policy (0.5% risk/trade, 2% daily-loss halt, 15:15 square-off, Graham 25–75% allocation, Indian cost rates verified against Zerodha 29 Dec 2026) |
| `db.py` | SQLite `agent.db`, all SQL lives here (trades, episodes, lessons, strategies, journal, runs, observations) |
| `market.py` | Price data via Yahoo Finance free chart API (daily + 5m/15m intraday), retries with backoff, never invents prices |
| `indicators.py` | SMA, EMA, RSI, MACD, ATR, ADX, VWAP, pivot points, previous-day high/low |
| `screener.py` | Graham defensive screen (parameterised); returns `data_unavailable` when fundamentals are blocked — never a guessed pass |
| `strategies.py` | Strategy registry with provenance: `sma_rsi`, `orb`, `vwap_pullback`, `graham_value`, plus researched strategies |
| `risk.py` | Position sizing (risk ÷ stop distance), bracket/trailing stops, limits, Indian cost model |
| `portfolio.py` | Simulated portfolio over the DB (FIFO closes, idempotent fills, 25% position cap) |
| `tools.py` | Tool registry — 10 schema-validated tools the planner calls |
| `memory.py` | Working, episodic, semantic and procedural memory over SQLite, with retrieval and consolidation |
| `journal.py` | Trade journal (signals, rejections, fills, halts, reviews) + readable report |
| `learning.py` | Post-trade review, lesson extraction, mistake log, pre-execution critique |
| `research.py` | Web strategy research (DuckDuckGo HTML, free, no key): fetch, encode, backtest, record provenance |
| `backtest.py` | Evaluation harness: costs included, return vs buy-and-hold and Nifty 50, win rate, max drawdown, expectancy, pass/fail verdict |
| `agent.db` | SQLite state (created on first run) |
| `portfolio.json`, `memory.json` | v1 state files — history only, no longer read |
| `RUN_LOG.md` | Real terminal output from the verification runs |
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

## Evaluation — backtest (real results, 29 Dec 2026; full output in `RUN_LOG.md`)

270-day daily window (2025-12-29 → 2026-12-29), ₹1,00,000 per symbol,
Indian costs on every trade. Nifty 50 returned **+10.04%** over the window.

| Strategy | Return | Buy-and-hold | Round trips | Win rate | Max DD | Expectancy/trade (after costs) | Verdict |
|---|---|---|---|---|---|---|---|
| sma_rsi | −0.82% | −26.28% | 9 | 0% | 1.22% | −₹235.15 (−0.49R) | FAIL — DISABLED |
| orb (60d, 5m) | −1.11% | +9.86% | 28 | 17–50% | 1.57% | −₹119.03 | FAIL — DISABLED |
| vwap_pullback (60d, 5m) | −1.23% | +9.86% | 131 | 31–42% | 2.49% | −₹28.16 (−0.06R) | FAIL — DISABLED |
| graham_value | SCREEN ONLY | — | — | — | — | — | no fundamentals (Yahoo 401) |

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

## Known limitations (read before claiming anything about this project)

- **Rule-based planner, no LLM.** "Reasoning" is explicit if/then logic
  with logged traces. An LLM reasoner can plug into the `Reasoner`
  interface later; it is not there now.
- **No live execution.** Paper only. No broker integration is planned.
- **Yahoo fundamentals are blocked (HTTP 401) from this environment**, so
  the Graham screen and value mode cannot evaluate any stock right now.
  The agent reports this instead of guessing. Price data via the chart API
  works.
- **Intraday backtests are limited to ~60 days** by the free API's 5m/15m
  history. sma_rsi and orb verdicts are provisional (9 and 28 round trips
  — below the 50-occurrence standard).
- **Backtest is simplified.** Trades at bar close; slippage is a stated
  0.05%/leg estimate, not measured; only three symbols and one window were
  tested. Results do not generalise.
- **Memory retrieval is keyword + symbol + recency**, not vector/semantic
  search.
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

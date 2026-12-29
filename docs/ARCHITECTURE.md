# Architecture — paper-trading-agent v3

**Project:** paper-trading-agent (evolves `~/workspace/lexsi-agent-demo/`, already public at
https://github.com/joffinkoshy/paper-trading-agent)
**Date:** 29 December 2026 (v3: LLM reasoner, walk-forward validation, Screener.in
fundamentals, hybrid TF-IDF memory, risk metrics + half-Kelly)
**Status:** design for the v2 build, updated for v3. Paper trading only — no real money, no broker,
no credentials, no paid APIs, no API keys.

## 0. What v2 must be (from the research)

- `docs/agent-features-checklist.md` — the agent must implement the single-agent core:
  Perceive → Plan → Act → Observe loop, typed tool use, working + episodic +
  semantic + procedural memory, learning in the harness (not the weights),
  self-evaluation (Reflexion-style), bounded retries, loop detection,
  budgets/circuit breakers, and a full audit trail. LLM reasoning is the
  reference design; v3 adds an **optional** LLM reasoner (`llm_reasoner.py`:
  Gemini free tier and/or local Ollama, key only from `GEMINI_API_KEY`,
  rule-based fallback when no LLM is available — see README "LLM reasoner
  (optional)"). The planner is rule-based by default with explicit logged
  reasoning traces, behind a `reasoner` interface the LLM plugs into. The
  README must say this plainly.
- `docs/finance-economics-study.md` — Graham, *The Intelligent Investor*:
  value vs price, margin of safety, Mr. Market, investing-vs-speculation
  justification, risk as permanent loss, diversification, the defensive
  screen, position sizing by margin of safety, 25–75% allocation with
  mechanical rebalancing, behavioural guardrails, and the Malkiel check
  (beat the index net of costs, or recommend the index).
- `docs/indian-day-trading-study.md` — Gujral, *How to Make Money in
  Intraday Trading*: regime classification (ADX), trend filter, ORB,
  VWAP, volume confirmation, multiple timeframes, 0.5% risk/trade,
  bracket stop-loss, size from stop distance, ≥1.5R targets, Indian cost
  model, 15:15 IST square-off, 2% daily-loss halt, max 1–2 trades/day,
  cash equity only, liquid names only.

**The Graham/Gujral tension is resolved by two modes, not by mixing them.**
Graham rejects day trading; Gujral is day trading. v2 therefore has two
strategy families under one risk engine and one journal:

- **Value mode** (delivery, days–months): Graham screen + margin of safety +
  allocation/rebalance. No intraday signals.
- **Intraday mode** (single session): ORB + VWAP pullback, hard square-off.
A run picks one mode by goal (`--mode value|intraday`). Modes never share
positions. The backtest reports each mode separately, each against its own
benchmark (Nifty 50 for value; flat/cash for intraday expectancy).

## 1. Module breakdown (one file per module, flat layout, keep v1 files)

| File | Owns | Key contract |
|---|---|---|
| `config.py` | All policy constants (risk/trade, caps, session times, cost rates) + the written investment policy the agent cannot override intraday | `POLICY` dict; `load_policy()` |
| `db.py` | SQLite database, schema, migrations, all SQL | `connect()`, `init_db()`. Tables: `trades`, `episodes`, `lessons`, `strategies`, `journal`, `runs`, `observations`. DB file: `agent.db` |
| `market.py` (extend v1) | Free price data: Yahoo Finance chart API (daily + 5m/15m intraday), retry + backoff, fallback message when blocked | `get_daily(symbol, period)`, `get_intraday(symbol, interval)` → list of bars `{time, open, high, low, close, volume}` |
| `indicators.py` (extend v1) | SMA, EMA, RSI (v1) + MACD, ATR, ADX, VWAP, pivots, previous-day high/low | Pure functions on bar lists; each returns named values; no I/O |
| `screener.py` | Graham defensive screen (Ch. 14, parameterised) over fundamentals from Yahoo quote API where reachable; records pass/fail per test | `screen(symbol) -> {score, passed[], failed[], data_source}`; missing data → `data_unavailable`, never a guessed pass |
| `strategies.py` | Strategy registry: every strategy is a named, parameterised rule set with provenance (source, author, URL where researched) | `STRATEGIES: dict[name, Strategy]`; `Strategy.evaluate(bars, ctx) -> Signal`; `Signal{action, reason, stop, target, confidence}` |
| `risk.py` | Position sizing, bracket stops, trailing stops, daily-loss halt, max trades/day, square-off, Indian cost model (brokerage, STT, GST, stamp, SEBI charges, slippage) | `size_position(capital, risk, entry, stop)`, `indian_costs(turnover)`, `check_limits(state) -> ok/blocked + reason` |
| `portfolio.py` (rework v1) | Simulated portfolio over the DB: cash, holdings, orders, fills; idempotent fills (stable order ids) | `Portfolio` class; `buy/sell` write `trades` rows; no JSON state files |
| `tools.py` | Tool registry: every tool declared with name, description, typed args, permission scope; the planner calls tools only through here | `TOOLS: dict`; `call_tool(name, **args) -> ToolResult`; malformed calls rejected by schema before execution |
| `planner.py` | The Perceive → Plan → Act → Observe loop: goal decomposition, short-horizon re-planning, logged reasoning traces, lesson recall before deciding, pre-execution critique against the mistake log, stopping conditions (max steps, budget, no-progress detection), checkpointing | `run_goal(goal) -> RunReport`; each step appends an `episodes` row |
| `memory.py` | Memory over SQLite: working (in-run buffer), episodic (episodes table), semantic (lessons table, distilled facts), procedural (strategies table = skill library). Retrieval: hybrid — TF-IDF vector similarity + keyword + symbol + recency (weights 0.5 / 0.3 / 0.2, +0.2 symbol bonus); vectors in the `embeddings` table (float32 blobs). The vector part is **lexical, not neural semantic search** (see README): a `sentence-transformers` backend is used automatically when installed, but it is not installed in this environment. New rows are indexed lazily on the next hybrid recall; `reindex_embeddings()` / `python agent.py reindex` rebuilds explicitly. | `recall(query, kind, hybrid=True)`, `remember_episode(...)`, `remember_lesson(...)`, `reindex_embeddings()`, `consolidate()` (summarise old episodes, prune low-signal rows; also drops embeddings of pruned rows) |
| `journal.py` | Trade journal: every signal, rejection, fill, halt and post-trade review; readable report command | `log(...)`, `report(period) -> text`; `journal` CLI |
| `learning.py` | Post-trade review: after each run/backtest, write lessons (what failed, why, what changes); mistake log; planner reads applicable lessons before deciding | `review_run(run_id) -> [Lesson]`; `lessons_for(symbol, setup)` |
| `research.py` | Strategy research: search the web (DuckDuckGo HTML, free, no key) for a trading strategy, fetch a description, encode it as a testable rule set, backtest it, record provenance + pass/fail in the `strategies` table | `research_strategy(query) -> StrategyReport{source_url, rules, backtest, verdict}`; blocked source → record and try another, never invent |
| `backtest.py` (extend v1) | Evaluation harness: replay a strategy over a real historical window, costs included, return vs buy-and-hold AND vs Nifty 50, win rate, max drawdown, trade count, expectancy per setup, pass/fail verdict | `backtest(strategy, symbols, window) -> BacktestReport`; intraday bars limited to ~60 days by the free API — state the window honestly |
| `agent.py` (rework v1) | CLI entry: `run`, `backtest`, `journal`, `recall`, `reindex`, `research`, `report`, `learn` | Thin: parse args, call planner/backtest/journal; no strategy logic here |

## 2. Data & state

- **SQLite `agent.db` replaces `portfolio.json` / `memory.json`.** v1 JSON
  files are kept in the repo as history but are no longer read. A one-off
  migration is not required (v1 state was demo-only); the README says so.
- Tables:
  - `trades(id, ts, symbol, side, qty, price, stop, target, strategy, mode, cost, reason, status, exit_price, exit_ts, pnl, pnl_after_costs)`
  - `episodes(id, run_id, ts, symbol, goal, steps_json, outcome, reflection)`
  - `lessons(id, created_ts, symbol, setup, what_failed, why, change, applied_count, last_applied_ts)`
  - `strategies(id, name, mode, source_url, source_desc, rules_json, status, backtest_json, created_ts)`
  - `journal(id, ts, kind, symbol, text)` — signal/rejection/fill/halt/review
  - `runs(id, started_ts, ended_ts, goal, mode, steps, status, summary_json)`
  - `embeddings(row_kind, row_id, model, dim, vector, updated_ts)` — one
    float32 vector blob per embedded lesson/episode row (workstream 4);
    `model` is `"tfidf"` for the stdlib TF-IDF backend, or a
    sentence-transformers model id when that backend is in use. Rebuilt
    by `memory.reindex_embeddings()`; rows for pruned lessons/episodes
    are deleted by `consolidate()`.
- All writes go through `db.py`; no module opens sqlite3 directly.

## 3. The planner loop (v2)

```
goal → decompose into sub-tasks (logged)
loop (max_steps=12, wall-clock budget, no-progress detection):
  1. perceive: re-read ground truth (portfolio from DB, market via tools)
  2. recall: lessons + episodes for this symbol/setup (memory.py)
  3. reason: explicit trace (logged) — regime, setup, risk, lesson check
  4. critique: pre-execution check against the mistake log; revise or stop
  5. act: ONE tool call through the registry; result feeds next observation
  6. checkpoint: persist step to episodes table
on exit: evaluate (pass/fail vs goal criteria), reflect (Reflexion-style
verbal critique on failure), write lessons, journal the run
```

- Failure classes: transient (retry ≤2 with backoff), permanent (surface,
  never blind-retry), no-progress (same failing call 3× → reflect once, then
  stop with a handoff packet in the journal).
- Paper execution is the only execution: `portfolio.py` never places a real
  order. There is no broker code anywhere.

## 4. Strategies in v2 (minimum)

1. **sma_rsi** (v1, kept): SMA20/50 crossover + RSI(14), delivery mode.
2. **orb** (new, Gujral): opening-range breakout, 9:15–9:30 range, 5-min
   close + volume ≥1.5× average, intraday mode.
3. **vwap_pullback** (new, Gujral): pullback to VWAP in a trend, intraday.
4. **graham_value** (new, Graham): defensive screen + margin of safety,
   value mode, delivery.
5. **researched** (new, from `research.py`): at least one real strategy
   found on the web, encoded, backtested, provenance recorded — pass or
   fail, reported honestly.
- The agent can select the better strategy by measured criteria (after-cost
  expectancy, max drawdown) from the backtest table — selection is a
  reported decision, not a silent default.

## 5. Costs, benchmarks, honesty rules

- Every trade and backtest charges the Indian cost model (STT, exchange
  charges, GST, stamp duty, SEBI charges, slippage estimate) — rates in
  `config.py`, sourced and dated; if a rate cannot be verified, the config
  says so and uses a stated estimate.
- Every backtest reports: return vs buy-and-hold, return vs Nifty 50
  (value mode), win rate, max drawdown, trade count, expectancy per setup
  after costs, and a pass/fail verdict. A setup with negative after-cost
  expectancy is disabled automatically and the journal says so.
- Never fabricate: numbers come from real runs recorded in `RUN_LOG.md`
  (append to the v1 log, do not overwrite it). A blocked data source or a
  failed strategy fetch is recorded, not worked around with invented data.
- The README states: rule-based planner (no LLM unless actually
  integrated), paper only, simplified backtest, no costs/slippage unless
  modelled (they are modelled in v2 — say so), not financial advice.

## 6. Commands (v2 CLI)

```
python agent.py run --mode intraday --symbols RELIANCE.NS,TCS.NS,INFY.NS
python agent.py run --mode value --symbols RELIANCE.NS,TCS.NS,INFY.NS
python agent.py backtest --strategy orb --symbols RELIANCE.NS --days 60
python agent.py backtest --all --days 270
python agent.py journal --days 7
python agent.py recall --symbol TCS.NS
python agent.py research --query "opening range breakout strategy rules"
python agent.py learn --run <run_id>
python agent.py report
```

## 7. Build order

1. `config.py`, `db.py` (foundation — everything depends on them)
2. `market.py`, `indicators.py`, `screener.py` (data)
3. `risk.py`, `portfolio.py`, `tools.py` (execution + tools)
4. `strategies.py`, `backtest.py` (strategies + harness)
5. `memory.py`, `journal.py`, `learning.py` (memory + learning)
6. `research.py`, `planner.py`, `agent.py` (integration + CLI)
7. Verify every command end to end; append real output to `RUN_LOG.md`;
   update `README.md`.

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
.venv/bin/python agent.py multi --mode intraday --symbols TCS.NS
.venv/bin/python agent.py multi --mode intraday --symbols TCS.NS --confirm
.venv/bin/python agent.py diagnose --strategy vwap_pullback --walkforward
.venv/bin/python agent.py diagnose --run <run_id>
python agent.py analyze --symbols TCS.NS
.venv/bin/python agent.py innovate --strategy vwap_pullback --rounds 3
.venv/bin/python agent.py design --invent
```

## 8. Multi-agent graph (LangGraph) — `graph.py`

The planner loop (s.3) stays the single-agent core. `graph.py` adds a
LangGraph orchestration layer on top of it: twelve nodes (see s.9 for
the TradingAgents-style layer added on top of the original six), each
a thin wrapper around an existing module — no strategy, risk, memory,
learning, research or diagnosis logic is reimplemented here.
LangGraph 1.3.6 lives in the project venv (`.venv`); see the README for
setup. `langchain` is never imported directly (`langchain-core` arrives
as a LangGraph transitive dependency and only its message types are
used). The graph runs on the rule-based reasoner by default, so it works
end to end with no LLM key and no Ollama.

```
                    ┌─────────────┐
                    │ supervisor  │  routes; enforces max_steps;
                    └──────┬──────┘  no trading here
           ┌──────┬───────┼────────┬──────────┐
           ▼      ▼       ▼        ▼          ▼
      researcher risk_agent executor critic memory_agent
      (research  (risk:    (places  (diagnosis (memory +
       .py)      check_     ONLY the  .py; may   learning
                  limits +  PM-       queue an  .py)
                  sizing;   approved  innovation)
                  ONLY veto proposals)
           └──────┴───────┴────────┴──────────┘
                           │ each specialist
                           ▼ returns to supervisor
                    ┌─────────────┐
                    │     END     │
                    └─────────────┘

  Upstream of risk (s.9, TradingAgents-style layer), in order:
  researcher -> four parallel analysts (fundamentals, technical,
  market_structure, news_sentiment) -> debate (bull vs bear) ->
  trader (planner.propose_plan — a PROPOSAL only, no trades) ->
  risk_agent -> portfolio_manager (final approve/reject) ->
  [checkpoint] -> executor.
```

State (`AgentState`, TypedDict): `goal`, `mode`, `symbols`, `reasoner`,
`plan` (list of step strings, written by the supervisor on its first
visit), `messages` (LangGraph `add_messages` channel — the supervisor's
routing decisions and each agent's one-line report), `run_id`,
`trades`, `diagnoses`, `lessons`, `research_reports`, `risk_vetoes`,
`step_count`, `max_steps`, `confirm`, `status`, `error`, `db_path`
(threaded to every node; default None = the project agent.db), plus
the TradingAgents-style layer's fields (s.9): `analyst_reports` (an
append reducer — the four parallel analyst nodes merge into it),
`debate` ({symbol: verdict}), `proposals` (the trader's plan),
`evaluated` (per-symbol notes, including HOLDs), `risk_approvals`
(per-proposal risk decisions), `pm_decisions` (the PM's approve/reject
per proposal + reasons), `approved_proposals` (the only thing the
executor may place), `innovations` (mutant variants), `mutation_rounds`
({strategy: rounds used}), `pending_innovation` (the diagnosed
strategy awaiting a mutation round), `capital` (cash at proposal time),
and internal routing flags (`next_agent`, `research_done`,
`analysts_done`, `debate_done`, `trader_done`, `risk_done`, `pm_done`,
`executed`, `critic_done`, `memory_done`, `approved`,
`run_diagnosed`).

Routing rules (encoded in `supervisor`, read by the conditional edge
`_route`): research first, then the four analysts (parallel fan-out —
`_route` returns a list of the four analyst nodes; they fan back in at
the debate node), then debate, then the trader's proposal, then the
risk agent, then the portfolio manager, then — only if the PM approved
at least one proposal and nothing was vetoed — the executor, then
critic (which may set a pending innovation), then the innovator, then
memory, then END. When the PM approves nothing, the supervisor skips
the executor entirely and routes to the critic. `step_count` is
incremented on every supervisor visit and past `max_steps` the run
stops with status `"stopped"`.

Veto authority: **only the risk agent can veto a trade at run level.**
It calls `risk.check_limits` and sizing (`size_position`,
`half_kelly_qty` — half-Kelly with no measured expectancy falls back
to fixed-fractional sizing by design). A run-level veto is appended to
`risk_vetoes` AND written to the journal as a `rejection` with the
reason. When the risk agent vetoes, the supervisor routes to the
critic / memory agent, never to the executor — the executor never runs
on a vetoed plan. Per-proposal vetting failures (zero qty, target
below the 1.5R minimum, position cap) live in `risk_approvals` and the
journal, not in `risk_vetoes`: they veto that proposal only, and the
PM decides on them. The PM can additionally REJECT a risk-approved
trade (s.9) — a PM rejection routes to the critic, never to the
executor. One honest nuance: a `check_limits` failure on
session-clock checks only (`session_open` / `square_off` /
`session_close`) is recorded as a time note, not a veto, because the
planner's own per-trade risk check re-enforces the session gate before
any order — vetoing on the clock would make every out-of-hours run
unexecutable by design. Capital, daily-loss, consecutive-loss and
max-trades failures always veto.

Human-in-the-loop / checkpoint: the graph compiles with
`interrupt_before=["executor"]` and an in-process `MemorySaver`
checkpointer. `run_multi_agent(..., confirm=False)` invokes the graph
and stops BEFORE the executor node — the trader has proposed, the risk
agent has vetted and the portfolio manager has decided, and no trade
has been placed; the summary status is `"awaiting_confirmation"`. With
`confirm=True` the same process resumes past the checkpoint with
`Command(resume=True)` and executes only the PM-approved proposals.
When the PM approves nothing there is nothing to execute: the
supervisor skips the executor entirely (no checkpoint stop) and the
run ends with status `"done"`. The checkpointer is in-process only: a
`--confirm` run in a new process re-runs the pre-execution agents
fresh and then resumes past its own checkpoint; it does not resume
another process's thread. There is no LangSmith tracing — the journal
+ run logs remain the observability (see README limitations).

What each agent owns:

| Agent | Owns (existing module) | Notes |
|---|---|---|
| supervisor | routing, `max_steps` budget | reads goal/plan/step_count; writes routing decision into `messages`; no trading |
| researcher | `research.research_strategy` | queries from `plan`, else one default query per mode; a failed search is recorded, never invented |
| analysts (×4, parallel) | `analysts.{fundamentals,technical,market_structure,news_sentiment}_analyst` | one node per analyst, fanned out from the supervisor; reports merge into `analyst_reports` (append reducer) and fan back in at the debate node; a missing module/function is a skipped marker report, never invented evidence |
| debate | `debate.debate` | bull vs bear over the `analyze_symbol` dict; returns winner/verdict/rounds/scores; a missing module is recorded as no verdict |
| trader | `planner.propose_plan` | plan-only: same evaluation + sizing as the planner loop, zero trades placed; a proposal contradicting the debate winner is flagged and its confidence halved |
| risk_agent | `risk.check_limits`, `size_position`, `half_kelly_qty` | only run-level veto authority; per-proposal vetting (qty, 1.5R minimum, position cap) lives in `risk_approvals`; sizing is a reference at a 1% stop distance on the latest close — the trader re-sizes per live signal/stop |
| portfolio_manager | `risk` approvals, debate verdict, strategies-table OOS record, position limits | the fund boss: final approve/reject per proposal on recorded evidence only (s.9); can reject a risk-approved trade; every decision + reason goes to the journal and `pm_decisions` |
| executor | `portfolio.Place` via `portfolio.py` (`buy`/`short`/`sell`/`cover`) | places ONLY `approved_proposals`; opens a runs row, journals fills/rejections; guarded by the interrupt |
| critic | `diagnosis.diagnose_backtest` / `diagnose_run` | lazy import — if `diagnosis.py` is absent the node is skipped with a journal note; recommendations become lessons; a NEW failed diagnosis with rounds left sets `pending_innovation`; variant diagnoses are loaded from the diagnoses table (the innovator already stored them) |
| innovator | `innovator.mutate` | bounded: at most 3 mutation rounds per strategy per run (`MAX_MUTATION_ROUNDS`); variants + real walk-forward numbers go into `innovations` and the journal; the critic is re-run so the variants get diagnosed |
| memory_agent | `memory.Memory.recall`, `learning.review_run`, `memory.consolidate()` | `consolidate()` runs only when the goal asks for it ("consolidate" in the goal text) |

Entry point: `run_multi_agent(goal, mode="intraday", symbols=None,
reasoner="auto", confirm=False, max_steps=12, db_path=None,
thread_id=None) -> dict` with `{status, run_id, trades, diagnoses,
lessons, risk_vetoes, risk_approvals, research_reports,
analyst_reports, debate, proposals, evaluated, pm_decisions,
approved_proposals, innovations, mutation_rounds, steps, plan, mode,
symbols, reasoner, thread_id, error, messages}`. CLI: `agent.py multi`,
`agent.py analyze`, `agent.py innovate` and `agent.py design` (see s.6 /
README). `agent.py` imports `graph` lazily inside `cmd_multi`, so every
existing subcommand keeps working on system Python, which cannot
install LangGraph.

## 9. TradingAgents-style layer — analysts, debate, trader, portfolio manager, innovator

Modelled on the TradingAgents fund structure (analyst team -> debate ->
trader -> risk -> fund boss), with one deliberate difference: **no node
here is an LLM call.** The analysts compute rule-based reports from
market data and the screen, the debate scores the two cases from those
reports, the trader proposes from the same deterministic strategy
evaluation the planner loop uses, the PM applies deterministic rules to
recorded evidence, and the innovator's mutations are fixed rule changes
from a library. The optional LLM reasoner (Gemini/Ollama) still only
advises the planner's reasoning step, exactly as in `agent.py run`.

```
researcher ──► analysts (4 parallel) ──► debate ──► trader (proposal)
                                                        │
                                              risk_agent (vet / vetting)
                                                        │
                                        portfolio_manager (approve/reject)
                                                        │
                                              [checkpoint: interrupt]
                                                        │
                                     executor (approved proposals only)
                                                        │
                              critic ──► innovator (≤3 rounds/strategy)
                                                        │
                                                 memory_agent ──► END
```

### Sibling API contract (what graph.py expects)

`graph.py` imports these lazily inside the node that needs them; a
missing module or entry point degrades to a skipped node with a journal
note, never a crash and never invented content. The real sibling
modules implement:

| Module | Entry point used | Returns |
|---|---|---|
| `analysts.py` | `fundamentals_analyst(symbol, db_path=None)`, `technical_analyst(...)`, `market_structure_analyst(...)`, `news_sentiment_analyst(...)`; or `analyze_symbol(symbol, db_path=None)` returning all four | one report dict per analyst: `{"analyst", "symbol", "summary", ...}`; `analyze_symbol` returns `{symbol, fundamentals, technical, market_structure, news_sentiment}` |
| `debate.py` | `debate(reports_dict, symbol, rounds=2, db_path=None)` where `reports_dict` is the `analyze_symbol` shape | `{"symbol", "rounds": [{round, bull, bear}], "bull_score", "bear_score", "winner" ("bull"\|"bear"\|"tie"), "verdict", "evidence_cited"}` |
| `innovator.py` | `mutate(strategy_name, diagnosis, symbols, days=270, max_rounds=3, db_path=None)` | `{"strategy", "baseline": {walk-forward summary}, "rounds": [...], "variants": [{variant_name, change_made, summary: {oos_expectancy_rs, oos_round_trips, wfe, ...}, status, diagnosis_id, ...}], "kept", "disabled", "best_variant", "stopped_reason"}` — every variant number is a real walk-forward result; each variant is diagnosed + stored by the innovator itself |
| `innovator.py` | `invent(hypothesis, symbols, days=270, db_path=None)` | `{"hypothesis_direction", "inventions": [...], "kept", "disabled"}` — same per-invention shape as a variant |

### Trader proposal (`planner.propose_plan`)

The executor used to run `planner.run_goal`, which places trades
immediately — that cannot sit after risk/PM approval. `propose_plan`
is the plan-only path: it builds a `_Planner`, perceives the portfolio
(read-only), and per symbol reuses the loop's own `_evaluate_symbol`,
`_exit_reason` and `_risk_check` (factored out of `_symbol_cycle`
unchanged) plus `risk.sizing_for_strategy` (half-Kelly from measured
expectancy, else fixed-fractional — expectancy is never invented).
It returns `{goal, mode, symbols, proposals, evaluated, capital,
reasoner}` and places nothing, opens no run row, writes no episode —
one journal review note only. A proposal is `{symbol, side, qty,
entry, stop, target, strategy, reason, confidence, sizing, kind}`:
entries need a live BUY signal or a short setup, a risk check that
allows the trade with qty > 0, and a target >= 1.5R; exits (stop-loss
/ square-off / short stop / short target) are proposed first, exactly
as the loop acts on them. A proposal whose direction contradicts the
debate winner is flagged (`debate_flag`) and its confidence halved —
the PM still makes the final call.

### Portfolio Manager rules

Decides on recorded evidence only — it never runs a backtest and never
invents a number. Per proposal, in order:

1. risk veto -> REJECT (the PM cannot override a risk veto; a missing
   risk decision also rejects);
2. no recorded backtest at all for the strategy -> REJECT;
3. a record with no out-of-sample leg -> REJECT (a plain backtest alone
   is not evidence the strategy works out of sample);
4. OOS verdict != PASS, or OOS expectancy <= 0 -> REJECT;
5. the debate winner contradicts the proposal's direction, the debate
   tied, or there is no debate verdict -> REJECT;
6. position-limit breach (notional > 25% of capital) or qty <= 0 ->
   REJECT.

Exits (SELL / COVER of an open position) skip checks 2–5 — closing a
position is risk-reducing — and are approved on the risk agent's
say-so alone. The OOS record is read from the strategies table
`backtest_json` (the combined shape research.py stores:
`{"plain", "walkforward", "verdict", "walkforward_note"}`); a missing
row, an unparsable record, or a plain-only record all count against
approval and the PM says so in its reasons. Every decision + reason
is written to the journal (review on approve, rejection on reject)
and into state (`pm_decisions`); the approved subset goes to
`approved_proposals`, which is the ONLY thing the executor may place.
A rejection routes to the critic, never to the executor. The PM can
therefore reject a risk-approved trade — that is its job: in the
30 Dec 2026 verification a risk-approved BUY of TCS.NS via
vwap_pullback was rejected for "no recorded backtest at all ... — no
OOS evidence" (see README).

### Innovator bound

At most **3 mutation rounds per strategy per run**
(`MAX_MUTATION_ROUNDS = 3` in `graph.py`). `innovator.mutate` runs its
own internal loop (up to the remaining rounds) and returns how many
rounds it actually ran; `graph.py` records that in state
(`mutation_rounds`) and will not call it again for that strategy once
the bound is hit — the supervisor routes to memory instead, and the
critic records the bound in the journal. `max_steps` is the backstop:
each innovator round costs supervisor steps, so a default 12-step run
fits at most ~2 graph-level mutation rounds; the full 3-round loop is
exercised directly via `agent.py innovate --rounds 3`, which calls
`mutate` once with `max_rounds=3`.

### Checkpoint semantics (recap)

`interrupt_before=["executor"]` guards the only node that places
trades. With `confirm=False` a run stops there (status
`"awaiting_confirmation"`) with the PM's decisions in the summary; with
`--confirm` the same process resumes past it and executes only the
approved proposals. If the PM approved nothing, the supervisor skips
the executor entirely — no checkpoint stop, no trade, status `"done"`.
A risk veto or a PM rejection of every proposal never routes to the
executor (see s.8 routing rules).

## 10. TradingTeam-style orchestration — pool, meta agent, IR, reflection

Modelled on TradingTeam (Zhang, Meng & Fan, arXiv:2612.23566v1,
15 Dec 2026): a meta agent assembles a fresh team per decision from
a shared specialist pool; an orchestration agent generates an
executable program in a financial intermediate representation (IR);
a reflection agent updates both the pool and the IR primitives from
prior decisions and subsequent market movements. This is the direct
answer to the failure the gap analysis found: the fixed workflow kept
running momentum strategies (ORB, VWAP pullback) in a ranging market
(ADX 17.7) and kept re-testing the same failed ideas. A meta agent
assembles a different team that day; a reflection agent learns from
what the market actually did after each decision.

### 10.1 Specialist pool (`pool.py`, table `specialists`)

One row per specialist: `name` (unique), `kind` (`analyst` |
`strategy` | `debater` | `critic` | `risk` | `memory`),
`role`, `suited_regimes` / `suited_modes` (JSON lists), `weight`,
`decisions`, `correct`, `wrong`, `status` (`active` | `demoted` |
`retired`), `last_outcome` ("right"/"wrong" — one vocabulary,
settled 30 Dec 2026, used by both seeding and reflection),
`created_ts`, `updated_ts`. `pool.seed_pool` populates it from the
existing agents and strategies: the 4 analysts, bull/bear debaters,
Critic, Risk agent, the 7 base strategies + researched strategies +
innovator variants with recorded walk-forward results. Track records
come from recorded outcomes only: a strategies-table `backtest_json`
verdict, a `strategy_variants` row, or a `diagnoses` row. A recorded
PASS counts as a right decision, a recorded FAIL as a wrong one;
specialists with no recorded outcomes are neutral (weight 1.0, 0
decisions) and the seed report says so. Weight rule (shared by
seeding and reflection): 1.0 with no decisions, else
`0.5 + 0.5 * (correct / decisions)`, clamped to [0.1, 1.5].
Re-seeding is idempotent and preserves reflection's work: it never
overwrites a higher stored decision count, never re-activates a
demoted/retired specialist, and recomputes the weight from the
stored counts via the rule. Row helpers live in `db.py`
(`add_specialist`, `list_specialists`, `get_specialist`,
`update_specialist` — allowlisted columns only, unknown keys raise).

Two gaps the seeding exposed and the integration fixed: (a) no base
strategy had a `strategies`-table row, so their walk-forward FAILs
lived only in run logs — `persist_builtin_wf.py` ran the real plain +
walk-forward backtests for orb, vwap_pullback and sma_rsi and stored
the combined record (`{"plain", "walkforward", "verdict",
"walkforward_note"}`) via `research._record_strategy`, the same shape
a researched strategy gets; (b) seed weights did not follow the
documented rule — fixed in `pool._rule_weight`, with re-seeding
preserving reflection id 4's update (see s.10.4).

### 10.2 Meta agent (`meta.py`)

`get_market_state(symbols, db_path)` calls the market-structure and
technical analysts and derives, per symbol: regime (ADX14 < 20
ranging, 20–25 weak trend, > 25 trending), trend direction (EMA20
vs EMA50 / price vs VWAP), volatility (ATR14 % of price), relative
volume (latest vs 20-bar average). Overall regime is the majority
across symbols (ties break to ranging, stated). Unavailable market
data is recorded as unavailable — a regime is never guessed.
`assemble_team(market_state, symbols, mode, db_path)` returns
`{"market_state", "team", "excluded", "trading", "symbols", "mode",
"as_of", "overall_regime", "notes"}`. Selection rules, in order:
(a) the 4 analysts + Critic are always included (analysis, not
trading); (b) a strategy is included only if the current regime is
in its suited_regimes, its mode matches, its status is active, its
weight ≥ 0.5, it has no recorded FAIL with negative OOS expectancy,
and any OOS record covers ≥ 10 round trips (the innovator keep
rule); (c) in a ranging regime momentum strategies are excluded
("momentum needs a trend; ADX < 20"), in a trending regime
mean-reversion strategies are excluded; (d) bull/bear debaters only
when ≥ 1 trading strategy is selected; (e) Risk always when any
trading strategy is selected; (f) the team may be analysts-only with
no trading strategies — `trading: False`, the honest "do nothing"
outcome, journalled. Every pick and exclusion carries a reason
citing regime fit and/or track record. Selected trading strategies
are sorted by weight desc, then recorded OOS expectancy desc. The
graph's supervisor enforces the team: when `trading` is False the
trader node is skipped entirely. Known inconsistency (cosmetic, not
a trading one): the debate node still runs even when the debaters
were excluded, because the four analysts fan back in at the debate
node by graph construction — the debate proposes nothing.

### 10.3 Orchestration agent + financial IR (`ir.py`)

A program is a JSON list of steps; each step is `{"step": int,
"op": "agent" | "primitive", "name": str, "inputs": {...},
"output_key": str}` plus an optional `"condition"`. Agent names are
the graph node names (researcher, `*_analyst`, debate, trader,
risk_agent, portfolio_manager, executor, critic, innovator,
memory_agent, meta_agent, reflection_agent). Outputs are stored
under `output_key` in the running context; later steps read earlier
outputs via `{"$ref": "dotted.path"}` (unresolvable → `None`, never
invented). `generate_program(decision, market_state, team)` builds
the steps in order: selected analysts → debate (if debaters on the
team) → trader (only if trading) → `weighted_vote` → `require_evidence`
per proposed strategy → risk_agent → `veto_if` → portfolio_manager
→ `cap_position` per proposal (condition `pm_approved`) → executor
(only if trading, condition `not_vetoed`) → critic → innovator
(condition `pending_innovation`) → memory_agent.

Primitives — plain, auditable Python functions with exact semantics
(in the module docstring):
- `weighted_vote(votes)`: `sum(score·weight)/sum(weight)`; side
  bull > 0.1, bear < −0.1, else neutral. Empty votes → neutral with
  total weight 0.0 (never divide by zero, never invent a vote).
- `veto_if(condition, reason)`: `{"vetoed": bool, "reason"}`; a
  veto halts all further trade steps (status `halted_veto`).
- `require_evidence(strategy, min_oos_expectancy_rs=0.0,
  min_oos_round_trips=20, db_path)`: reads the recorded backtest
  (strategies table, then strategy_variants); `passed` is True only
  when a record exists, it has an OOS leg, its OOS verdict is PASS,
  OOS expectancy > minimum, and OOS round trips ≥ minimum. Fails
  closed on every other case with a stated reason. The 20-round-trip
  default was raised from 10 by reflection id 4 (see s.10.4) and is
  deliberately stricter than the innovator keep rule (10) — the IR
  gate is the final check, the keep rule governs historical verdicts.
- `cap_position(capital, qty, entry, stop, strategy, db_path)`:
  `qty = min(requested, risk_qty, cap_qty)` where `risk_qty` is
  `half_kelly_qty` only when the recorded backtest carries a
  measured (win_rate, avg_win, avg_loss) triplet, else
  `size_position` fixed-fractional; `cap_qty = int(0.25·capital //
  entry)`. Returns qty, method, uncapped_qty, capped flag, risk_qty,
  cap_qty, reason.

`execute_program(program, inputs, db_path, dispatch, store=True)`
runs steps in order against a dispatch table mapping agent names to
callables `(inputs, context)`; the default dispatch calls the real
sibling modules (lazy imports, skip markers). Primitives run
directly. Safety: a veto halts trade steps; the executor step NEVER
runs unless `inputs` explicitly contains `{"confirm": True}` —
without it execution stops before the executor with status
`awaiting_confirmation`. When `store` is True the program + inputs +
outputs go to `ir_programs` (`decision_id`, symbol, mode,
`market_state_json`, `program_json`, `inputs_json`, `outputs_json`,
status) via `db.add_ir_program`. `replay_program(program_id,
db_path, dispatch)` re-executes a stored program (confirm forced
False, executor guarded — a replay can never place a trade) and
compares outputs step by step, flagging each diff as
network/time/ranking-dependent or a genuine deterministic mismatch.
Determinism claim: the same program + same inputs (+ same dispatch)
gives the same result — verified in `RUN_LOG_TRADINGTEAM.md`
(recorded-dispatch replay identical on 11/11 steps; live
re-execution differs only on the flagged sources).

Graph wiring (`graph.py`): the `orchestrator` node runs after the
portfolio manager, before the executor checkpoint. It generates the
program from the meta agent's team and executes it with a dispatch
whose agent steps return the RECORDED outputs of the graph nodes
that already ran (analysts, debate, trader, risk, PM) — agents are
never re-run inside the program. The primitives run live. If a
primitive contradicts the PM (a PM-approved proposal whose
`require_evidence` fails, or a recorded risk veto), the proposal is
dropped from `approved_proposals`, the contradiction is journalled,
and `ir_veto` is set — the supervisor then routes to the critic,
never to the executor. A `cap_position` that shrinks a proposal's
qty is applied to the approved proposal and journalled. The
orchestrator's program stops before its executor step (confirm is
never passed there); the graph's own checkpoint governs execution.

### 10.4 Reflection agent (`reflection.py`)

`reflect(decision_id=None, db_path=None)` scores REAL recorded
decisions once subsequent market movement is observable, using real
recorded data and real subsequent prices only. It hunts in priority
order: (a) closed paper trades in the `trades` table (was the call
right — `pnl_after_costs > 0`?); (b) kept-then-retested variant
decisions in `strategy_variants` (a variant kept ACTIVE on earlier
evidence, later re-tested); (c) journal-recorded debate verdicts
(scored by the symbol's next-session daily close from
`market.get_daily`). A decision is scored only when its re-test
clears the 10-round-trip evidence bar and the next session has
closed; otherwise it is reported pending, never scored on thin
evidence. When nothing at all is scorable the pass returns an empty
list and says so honestly — it never invents a decision to reflect
on. Re-running is safe: reflection rows are keyed by decision id, so
nothing already reflected is scored twice.

On each scored decision it updates two things: (a) the specialist
pool, via `db.update_specialist` — decisions +1, correct or wrong
+1, weight recomputed by the shared rule (s.10.1), `last_outcome`
right/wrong, status `demoted` at 3+ consecutive wrongs (demotion
never deletes the specialist and never touches one not involved in
the scored decision); (b) IR primitive parameters — as PROPOSALS
stored in the reflection row's `changes_json`, never silently
applied to `ir.py`/`config.py`. Every reflection writes a
`reflections` row (`decision_id`, `decision_kind`, `subject`,
`outcome`, `outcome_detail`, `what_learned`, `changes_json`,
`journal_id`) and a journal entry. `reflect_trade(trade_id)` scores
one closed trade. CLI: `agent.py reflect [--decision-id ...]`.

Applied so far (30 Dec 2026, reflection id 4): keeping
`vwap_pullback_relvol` ACTIVE on +₹1.80/trade over 32 RT was scored
**wrong** against the 11-symbol re-test (−₹17.54/118 RT, swing
−₹19.34/trade); the specialist went 5 → 6 decisions, 2 correct / 4
wrong, weight 0.5 → 0.6667. Its primitive proposal was applied by
the integration step: `require_evidence`'s `min_oos_round_trips`
default 10 → 20 (in both the function default and
`generate_program`; verified on a temp-DB fixture — a 12-RT PASS
record fails at 20, passes at 10). Its second proposal — a
holdout-pass gate (`require_holdout_pass`) — is DEFERRED:
`strategy_variants` has no hold-out expectancy (Rs) column to gate
on, and the −₹75.60 hold-out figure lives only in run logs.

### 10.5 Graph flow with the TradingTeam layer

```
researcher ──► meta_agent (team for today's market state)
                    │
              analysts (4 parallel, as selected)
                    │
                 debate ──► trader (skipped when team.trading is False)
                    │              │
              risk_agent ──► portfolio_manager
                    │
             orchestrator (IR program: primitives over recorded
                           outputs; contradiction → ir_veto)
                    │
             [checkpoint: interrupt_before executor]
                    │
     executor (approved proposals only, unless ir_veto)
                    │
        critic ──► innovator (≤3 rounds) ──► memory_agent
                    │
             reflection_agent ──► END
```

New state fields: `team`, `excluded`, `team_assembly`,
`team_trading`, `market_state`, `ir_program_id`, `ir_outputs`,
`ir_veto`, `reflections`, `meta_done`, `orchestrator_done`,
`reflection_done`. New CLI: `agent.py team`, `agent.py reflect`,
`agent.py ir --show <id> | --replay <id>` (all run on system
Python — no LangGraph needed; only `multi` needs the venv).

## 11. Build order

1. `config.py`, `db.py` (foundation — everything depends on them)
2. `market.py`, `indicators.py`, `screener.py` (data)
3. `risk.py`, `portfolio.py`, `tools.py` (execution + tools)
4. `strategies.py`, `backtest.py` (strategies + harness)
5. `memory.py`, `journal.py`, `learning.py` (memory + learning)
6. `research.py`, `planner.py`, `agent.py` (integration + CLI)
7. Verify every command end to end; append real output to `RUN_LOG.md`;
   update `README.md`.

## 12. Discovery phase — learning to invent (30 Dec 2026)

Closes the gaps the 29 Dec questions exposed: the system could vary
strategies but not invent them — no reasoning engine switched on, rules
copied without mechanisms, a fixed feature space, no chart ever seen,
no model learning from data, reflection that tuned weights but never
premises. Full output in `RUN_LOG_DISCOVERY.md` (per-workstream logs
`RUN_LOG_DISC_W1.md`–`RUN_LOG_DISC_W5.md`).

### 12.1 Groq reasoner (`llm_reasoner.py`)

`GroqReasoner` — Groq's OpenAI-compatible chat-completions endpoint,
stdlib `urllib` only. Default model `openai/gpt-oss-120b`; on any
HTTP/model error it retries once with `openai/gpt-oss-20b`, then falls
back to rules. Key ONLY from `GROQ_API_KEY` (never hardcoded, logged
or written). `select_reasoner` gains a `"groq"` preference; `"auto"`
now prefers groq → gemini → ollama → rules. Every LLM decision trace
logs model, tokens used (`usage` fields, `?` when absent) and latency.
`llm_complete(prompt, max_tokens=512, temperature=0.0)` is the generic
free-text helper for the paper researcher / reflection: same backend
preference, raw text or `None` on any failure, never raises, never
logs secrets. Verified with stubbed HTTP responses (endpoint, Bearer
header, body shape, retry, no-key fallback); a live Groq call is
verified separately by the parent — the key is never stored in this
repo. CLI: `--reasoner groq` on `run` and `multi`; env var
`AGENT_REASONER` accepts `groq`.

### 12.2 Paper hypotheses (`papers.py`, `hypothesise.py`, `hypotheses` table)

`papers.py` fetches arXiv papers (free API, no key) by id or
`cat:q-fin.*` search, and extracts the MECHANISM — why an effect
should exist, under what conditions — rule-based from the abstract's
own verbatim sentences (causal-cue scoring + kind classification;
works with no LLM), optionally LLM-summarised when a key is set
(tiny stdlib helper inside `papers.py`; `llm_reasoner.py` untouched).
Each mechanism becomes a hypothesis with a falsifiable prediction and
conditions, stored in `hypotheses` (`paper`, `arxiv_id`, `mechanism`,
`prediction`, `conditions`, `status` proposed|testing|confirmed|
refuted|inconclusive, `result_json`) via `db.add_hypothesis` /
`get_hypothesis` / `list_hypotheses` / `update_hypothesis` (status
allowlist, unknown columns raise). `hypothesise.py` runs one scientist
loop per invocation: newest untested `proposed` hypothesis (or
`--hypothesis-id N`) → encode with the existing indicator library →
`backtest.walkforward` → `diagnosis.diagnose_backtest` (+ store) → one
`innovator.mutate` round (max_rounds=1) if not PASS → `reflection.reflect`
best-effort → record confirmed|refuted|inconclusive. A mechanism the
indicator library cannot encode is recorded with the reason, never
forced. CONFIRMED needs a walk-forward PASS of the original encoding
(OOS expectancy > 0, ≥ 10 OOS round trips); a kept mutation is a
refinement, never confirmation of the hypothesis as stated. CLI:
`agent.py hypothesise [--hypothesis-id N] [--symbols ...] [--days 270]`
(exit 0 confirmed, 1 tested-but-not-confirmed / none to test,
2 not encodable).

### 12.3 Statistical learning (`statlearn.py`)

14 causal features (returns 1/5/20d, RSI14, MACD line/signal/histogram
as % of close, ADX14, ATR14 as % of price, relative volume vs prior
20-bar average excluding today, trailing-20-bar VWAP distance %,
ADX-band flags, EMA20/50 spread %); warm-up 50 bars; rows with any
missing feature dropped, never filled. Label: 1 when the close 5 bars
ahead is > +1.5% above the decision bar's close (future closes are the
target, never a feature). Trading rule fixed a priori: BUY at P ≥ 0.55,
SELL at P ≤ 0.45, stop 1.5× ATR, target 2R via `risk.bracket`; trades
through the existing `backtest.backtest_symbol` replay and Indian cost
model. Walk-forward mirrors `backtest.py` (730d fetch, last 60 bars
hold-out, folds IS 180 / OOS 90 / step 90, one pooled model per fold
across all 3 symbols, two-pass sizing). Models: sklearn
`LogisticRegression` (with a `C`/`alpha` compat shim for sklearn
1.10) and `HistGradientBoostingClassifier` when sklearn is available
(installed and verified: scikit-learn 1.10.0 in `.venv`;
`requirements.txt` gained `scikit-learn>=1.5`); a from-scratch
pure-Python logistic regression (`NumpyLogReg`, gradient descent +
L2) is implemented anyway and exercised in `--self-test` even when
sklearn is present. Leakage is checked, not assumed: per-fold
timestamp asserts (max train < min OOS, scaler fit likewise) plus a
label-shuffle control — a result shuffling cannot destroy is not a
learned signal. The model is registered as a specialist in the pool
with its real track record (variant rows + `pool.seed_pool`); the Meta
agent excludes it on a recorded FAIL. CLI: `.venv/bin/python agent.py
statlearn [--model all|logreg|gb]` or `python statlearn.py
[--self-test]` (17 checks). Status 30 Dec 2026: both models FAIL and
are DISABLED (logreg OOS −₹343.49/25 RT; GB −₹146.34/26 RT).

### 12.4 Chart vision (`chartvision.py`)

`render_chart(symbol, bars, path, ...)` renders a daily chart PNG
(`charts/<SYMBOL>_<date>.png`: candles, volume bars, EMA20/EMA50,
daily VWAP dotted and labelled session-resetting, dashed key levels —
previous-day pivots P/R1/S1, latest daily VWAP, most recent swing
high/low, right-edge labels staggered). `compute_chart_description`
produces the structured description that runs today: trend structure,
swing highs/lows with dates and prices, volume climaxes (> 2× 20d
average), failed 20-day breakouts (intraday and follow-through),
20d/60d range position, VWAP position — labelled `source: "computed"`,
"computed, not seen" everywhere. `describe_chart(..., source="vision")`
is the vision-consumer interface + plumbing stub
(`describe_chart_vision`, `register_vision_provider`,
`vision_status`): **not connected** — no vision model is confirmed on
the current Groq account; it returns `status: "not_connected"` rather
than a fabricated description. `attach_chart_description` renders,
computes and logs to the journal (kind `review`) so the debate can
cite it; `debate_facts` exposes the description in debate.py's fact
shape (debate.py itself untouched — wiring it in is future work).
Rendering needs matplotlib (system Python 3.6.3; now also installed
in the venv, 3.11.2, and listed in `requirements.txt`); without it
`render_chart` raises the named `ChartRenderUnavailable` and the
computed description still works. CLI: `python agent.py chart
--symbols TCS.NS [--out charts/] [--no-render]`.

### 12.5 Deeper reflection — premise review (`reflection.py`)

`premise_review(strategy_name, db_path=None)` (+ CLI `python
reflection.py --premise-review STRATEGY`), wired into `reflect()` (at
most one review per strategy per pass; a review failure never breaks
the pass). Trigger: 2+ FAIL diagnoses, 2+ 'wrong' reflections, or a
kept variant later refuted. With an LLM available (Groq, stdlib
urllib, model `llama-3.3-70b-versatile`, key from `GROQ_API_KEY` only)
it writes a short premise review (premise as stated, evidence against
it with real numbers, a replacement premise, a falsifiable
prediction), stored verbatim and labelled advisory, never as fact.
Without an LLM it records the structured evidence that would support
such a review (regime mismatch, cost share of loss, sample sizes, OOS
expectancies, hold-out results) and says "premise review not
generated — no LLM available", inventing no conclusions. Premise
revisions become new hypotheses via `db.add_hypothesis` when text
exists, else pending proposals in the reflection row's `changes_json`.
A review never edits a strategy and never changes a pool weight (row
outcome `inconclusive`, kind `premise_review`); repeat calls with the
same failure fingerprint return `already_recorded`. The review row
itself is excluded from the failure fingerprint and the demotion
streak. `reflect()` early-return paths all carry the
`premise_reviews` key (fixed during integration).

### 12.6 Expanded data (`datasources.py`)

`get_yahoo_interval(symbol, interval, range_)` fetches Yahoo bars
beyond the 5m cap in `market.py`'s exact bar shape (own retry fetch,
pre-validates the 1m ≤ 8d / 2m ≤ 60d caps); `probe_yahoo_interval` /
`probe_all` report live reachability. Probed live 30 Dec 2026: Stooq
daily CSV returns a JS-challenge page (0 bars, unusable); NSE India's
API is Akamai-blocked (403 / timeout, 0 bars); Yahoo 1h/730d returns
5,067 bars back to 2024-01-12 (usable), 30m/60d 781 bars, 1m/60d a
confirmed 422 ("Only 8 days worth of 1m granularity data are
allowed"). The 60-session 5m cap stands; 1h bars extend the lookback
to ~2 years for hourly/coarser strategies, and any Yahoo symbol works
(HDFCLIFE 30m, SBILIFE 1m verified) — the universe is not
source-limited. `market.py` is untouched; 30m/1h bars are not drop-in
replacements for `market.get_intraday`.

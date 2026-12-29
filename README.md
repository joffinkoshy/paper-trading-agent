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
  plug into it — Groq (`openai/gpt-oss-120b`, your own key via env var),
  Gemini (free tier, your own key via env var) or local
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
```

Graph commands need the project venv (LangGraph cannot be installed
into the system Python here — PEP 668 + a Debian `typing_extensions`
conflict — so it lives in `.venv` only):

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python agent.py multi --mode intraday --symbols TCS.NS            # plan only, stops at the checkpoint
.venv/bin/python agent.py multi --mode intraday --symbols TCS.NS --confirm  # resume past the checkpoint and execute
.venv/bin/python agent.py diagnose --strategy vwap_pullback --walkforward
.venv/bin/python agent.py diagnose --run 16
```

Every non-graph command works on either interpreter (`python3 agent.py
report` and `.venv/bin/python agent.py report` both work); `python3
agent.py multi` on system Python prints the venv command instead of
crashing.

```bash
python agent.py run --mode value --symbols RELIANCE.NS,TCS.NS,INFY.NS
python agent.py run --mode intraday --symbols TCS.NS --reasoner mock   # LLM plumbing test, no key/server
python agent.py run --mode intraday --symbols TCS.NS --reasoner gemini # needs GEMINI_API_KEY; falls back to rules without it
python agent.py analyze --symbols TCS.NS                  # four analysts + bull/bear debate, no trades
python agent.py chart --symbols TCS.NS                    # chart PNG + computed chart description (computed, not seen)
.venv/bin/python agent.py innovate --strategy vwap_pullback --rounds 3   # mutate a diagnosed strategy (walk-forward per variant)
.venv/bin/python agent.py design --invent                 # invent new strategies, each walk-forward tested
python agent.py hypothesise                               # test one stored paper hypothesis (encode, walk-forward, diagnose, mutate, reflect)
.venv/bin/python agent.py statlearn                       # learn a classifier strategy, walk-forward test it, register it
python reflection.py --premise-review vwap_pullback       # premise review for a repeatedly-failing strategy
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
| `agent.py` | CLI only (run / backtest / journal / recall / research / learn / report / multi / diagnose / analyze / innovate / design / team / reflect / ir / hypothesise / statlearn / chart / coinflip) |
| `graph.py` | LangGraph multi-agent system: supervisor, researcher, meta_agent, four parallel analysts, debate, trader, risk_agent, portfolio_manager, orchestrator, executor, critic, innovator, memory_agent, reflection_agent; `run_multi_agent`; interrupt-before-executor human-in-the-loop checkpoint (venv only) |
| `analysts.py` | Four rule-based analysts (fundamentals, technical, market structure, news sentiment) over real market data / the Graham screen; `analyze_symbol` returns all four |
| `debate.py` | Rule-based bull vs bear debate over the analyst reports (cited facts, scored); returns winner/verdict/rounds |
| `innovator.py` | Strategy Designer: `mutate` (diagnosis-driven mutations — ADX gate, relative volume, tight stop, skip-ranging, 2R target — each walk-forward tested, kept only on OOS expectancy > 0 over ≥ 10 OOS round trips) and `invent` (novel rule combinations, same keep rule) |
| `diagnosis.py` | Backtest/run diagnosis: cost attribution, regime, source comparison, statistical verdict |
| `agent_v1.py` | The original v1 single-file agent, preserved for history |
| `planner.py` | Perceive → Plan → Act → Observe loop, reasoning traces, lesson recall, pre-execution critique, stopping conditions, checkpointing; `propose_plan` is the plan-only path the graph's trader node uses (same evaluation + sizing, no trades placed) |
| `llm_reasoner.py` | Optional LLM reasoners behind the planner's `Reasoner` interface: Groq (`openai/gpt-oss-120b`, fallback `openai/gpt-oss-20b`, `GROQ_API_KEY` env var only), Gemini (free tier, `GEMINI_API_KEY` env var only), local Ollama (`llama3.1:8b`), and a mock reasoner for plumbing tests. Every reply is parsed defensively and the rule-based safety vetoes always win; an unavailable backend falls back to rules. `llm_complete()` is a generic free-text completion helper for the paper researcher / reflection modules (same backend preference, returns text or None, never raises). |
| `papers.py` / `hypothesise.py` | Paper researcher + hypothesis loop: arXiv mechanism extraction → falsifiable hypothesis (`hypotheses` table) → encode → walk-forward → diagnose → one mutate round → reflect. Real output in `RUN_LOG_DISC_W2.md`. |
| `statlearn.py` | Statistical learning: 14 causal OHLCV+indicator features, logistic regression (sklearn, or a from-scratch numpy fallback when sklearn is absent) + gradient boosting (sklearn only); walk-forward mirrors `backtest.py`; trades through the existing `backtest_symbol` replay and Indian cost model; leakage checked (per-fold timestamp asserts + label-shuffle control). Registered in the pool with its real track record. Real output in `RUN_LOG_DISC_W3.md`. |
| `chartvision.py` | Chart rendering + computed chart description: PNG charts (`charts/<SYMBOL>_<date>.png`: candles, volume, EMA20/EMA50, daily VWAP, pivot levels, swing highs/lows) and a structured description that is **computed from the real bars, not seen** (`source: "computed"`). A vision-LLM path exists as interface + stub only — not connected. Real output in `RUN_LOG_DISC_W4.md`. |
| `datasources.py` | Free data-source probes: `probe_yahoo_interval()` / `probe_all()` / `get_yahoo_interval()` (Yahoo intervals beyond the 5m cap — 1h/30m/1d/1wk/1mo — same bar shape as `market.py`). Stooq daily CSV is JS-challenged and NSE's API is Akamai-blocked from this environment. Real output in `RUN_LOG_DISC_W5.md`. |
| `config.py` | Policy constants + written investment policy (0.5% risk/trade, 2% daily-loss halt, 15:15 square-off, Graham 25–75% allocation, Indian cost rates verified against Zerodha 29 Dec 2026) |
| `db.py` | SQLite `agent.db`, all SQL lives here (trades, episodes, lessons, strategies, journal, runs, observations, embeddings, diagnoses, strategy_variants, specialists, ir_programs, reflections) |
| `pool.py` | Specialist pool registry (`seed_pool`, `get_pool`): the 4 analysts, debaters, Critic, Risk agent and every strategy/variant, each with suited regimes/modes, weight and a track record computed from recorded outcomes only |
| `meta.py` | Meta agent: `get_market_state` (regime/ADX/volatility per symbol) + `assemble_team` (fresh team per decision from the pool, with a reason for every pick and exclusion; analysts-only "do nothing" team is legitimate) |
| `ir.py` | Orchestration agent + financial IR: `generate_program` (agent steps + deterministic primitives), `execute_program`, `replay_program`; primitives `weighted_vote`, `veto_if`, `require_evidence`, `cap_position` |
| `reflection.py` | Reflection agent: `reflect` / `reflect_trade` — scores recorded decisions on real subsequent prices, updates pool weights/track records, proposes IR parameter changes (stored, never silently applied). `premise_review(strategy)` — for a repeatedly-failing strategy, asks whether the premise itself is wrong: with an LLM available it writes a short premise review (stored verbatim, labelled advisory); without one it records the structured evidence (regime mismatch, cost share, sample sizes) and no invented conclusions. Premise revisions become new hypotheses in the `hypotheses` table — never silent edits to a strategy. |
| `persist_builtin_wf.py` | One-off backfill (30 Dec 2026): ran the real plain + walk-forward backtests for the built-in strategies (orb, vwap_pullback, sma_rsi) and stored the combined record in the strategies table |
| `verify_tt_replay.py` | IR replay verification: recorded-dispatch replay (determinism claim) + default-dispatch replay (live re-execution) for the latest stored program |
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
| `coinflip.py` | Random-entry baseline (coin-flip) test: replays the same walk-forward OOS segments with random entries (same frequency, geometry sampled from the real strategy's own signals, coin-flip direction, same sizing/exits/costs); "beats random" only if real OOS expectancy exceeds the random distribution's 95th percentile. CLI: `agent.py coinflip --strategy <name> --sims 1000 --seed 42`. Real output in `RUN_LOG_COINFLIP.md` |
| `metrics.py` | Pure risk/return metrics over an equity curve + per-trade P&L: Sharpe, Sortino, Calmar, CAGR, profit factor, max drawdown + drawdown duration, expectancy (Rs and R). Returns None on insufficient data, never a fabricated number; `python metrics.py` runs its self-test |
| `agent.db` | SQLite state (created on first run) |
| `portfolio.json`, `memory.json` | v1 state files — history only, no longer read |
| `RUN_LOG_MULTIAGENT.md` | Real terminal output from the multi-agent verification runs (29–30 Dec 2026) |
| `RUN_LOG_DISCOVERY.md` | Real terminal output from the discovery-phase verification runs (30 Dec 2026): Groq reasoner, paper hypotheses, statistical learning, chart vision, premise review, data-source probes |
| `RUN_LOG_TRADINGTEAM.md` | Real terminal output from the TradingTeam-style orchestration verification runs (30 Dec 2026) |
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
# Use Groq (OpenAI-compatible API) — get a key at https://console.groq.com/keys
# and export it in your shell (add the line to ~/.zshrc so it persists);
# never paste the key into code, config or docs.
export GROQ_API_KEY="your-groq-key-here"
python agent.py run --mode intraday --symbols TCS.NS --reasoner groq

# Use Gemini (free tier) — get a free key at https://aistudio.google.com/apikey
# and export it in your shell; never paste it into code, config or docs.
export GEMINI_API_KEY="your-free-key-here"
python agent.py run --mode intraday --symbols TCS.NS --reasoner gemini

# Or run Ollama locally (no key, no cloud): install from https://ollama.com,
# then: ollama pull llama3.1:8b && ollama serve
python agent.py run --mode intraday --symbols TCS.NS --reasoner ollama

# --reasoner auto (the default) tries Groq first when GROQ_API_KEY is set,
# else Gemini if GEMINI_API_KEY is set, else Ollama if it answers, else the
# rules. Groq defaults to openai/gpt-oss-120b and retries once with
# openai/gpt-oss-20b on an HTTP / model error before falling back to the
# rules. Every step's trace records the model, token usage and latency.
# The same choice is available as the AGENT_REASONER env var
# (auto|rule|groq|gemini|ollama|mock). A requested backend that is
# unavailable falls back to rule-based with a clear log line — it never
# crashes a run and never calls a paid API.
```

Verification (real runs, 30 Dec 2026 — full output in
`RUN_LOG_DISC_W1.md`): Groq plumbing verified with stubbed HTTP
responses (endpoint, Bearer header, body shape, fallback-model retry,
token/latency trace lines, no-key fallback); `--reasoner groq` with no
key → rule-based fallback, no API call (run 24, pass, exit 0). A live
Groq call is verified separately by the parent (the key is never stored
in this repo). The earlier Gemini/Ollama fallback paths are in
`RUN_LOG_LLM.md`.

## Multi-agent graph (LangGraph)

`graph.py` orchestrates the existing modules as LangGraph agents
(architecture + text diagram in `docs/ARCHITECTURE.md` s.8–s.9). The
planner loop, risk engine, memory, learning, research and diagnosis
modules do the work; the graph only routes between them. The flow is
TradingAgents-style with a TradingTeam layer on top (s.10 below):
meta assembles the team -> analysts -> debate -> trader proposal ->
risk -> portfolio manager (fund boss) -> orchestrator (IR program) ->
checkpoint -> executor (approved proposals only) -> critic (->
innovator) -> memory -> reflection.

| Agent | What it does | Module it calls |
|---|---|---|
| supervisor | Routes between agents, enforces `max_steps`, writes each routing decision into the message log. No trading. | — |
| researcher | Researches the goal's strategy queries on the web and backtests what it finds. | `research.research_strategy` |
| analysts (×4, parallel) | Fundamentals, technical, market structure and news sentiment reports for each symbol, from real market data / the Graham screen. | `analysts.{fundamentals,technical,market_structure,news_sentiment}_analyst` |
| debate | Bull vs bear over the analyst reports; winner, verdict, rounds, cited-fact scores. | `debate.debate` |
| trader | Proposes a trade plan (symbol, side, qty, entry, stop, target, strategy, reason, confidence) from fresh bars with the same evaluation + sizing as the planner loop. Places nothing. | `planner.propose_plan` |
| risk_agent | **The only agent that can veto a trade at run level.** Checks limits and sizing, and vets each proposal (qty, 1.5R minimum, position cap); a run-level veto goes to `risk_vetoes` AND the journal. A vetoed plan is routed to the critic, never to the executor. | `risk.check_limits`, `size_position`, `half_kelly_qty` |
| portfolio_manager | **The fund boss: final approve/reject per proposal on recorded evidence only** — risk approval, the strategy's out-of-sample record, the debate verdict, position limits. It can reject a risk-approved trade, and a rejection routes to the critic, never to the executor. | strategies-table OOS record, debate verdict, `risk_approvals` |
| executor | Places ONLY the PM-approved proposals as paper trades. Guarded by the human-in-the-loop checkpoint. | `portfolio.buy` / `short` / `sell` / `cover` |
| critic | Diagnoses the latest backtest report and/or the run; recommendations become lessons. A new failed diagnosis with mutation rounds left queues the innovator. | `diagnosis.diagnose_backtest`, `diagnose_run` |
| innovator | Mutates a diagnosed strategy (ADX gate, relative volume, tight stop, skip-ranging, 2R target), each variant walk-forward tested with a real number. Bounded to 3 rounds per strategy per run. | `innovator.mutate` |
| memory_agent | Recalls lessons/episodes for the symbols, reviews the run, consolidates only when the goal asks for it. | `memory.Memory`, `learning.review_run` |

**What is LangGraph vs hand-rolled:** the graph, its conditional
edges, the parallel analyst fan-out, the `MemorySaver` checkpointer
and the `interrupt_before` checkpoint are LangGraph; the agents, the
state machine's routing rules, the veto authority, the PM's decision
rules and every trading decision are hand-rolled code on top of the
existing modules. No agent is an LLM call — the analysts, debate, PM
and innovator are rule-based (the analysts compute from market data,
the debate scores cited facts, the PM applies deterministic rules to
recorded evidence, the innovator applies fixed rule changes from a
library); the reasoner inside the trader is the same rule-based /
optional-LLM reasoner as `agent.py run`.

**Human-in-the-loop:** without `--confirm`, `multi` stops BEFORE the
executor node, prints the supervisor's plan, the proposals, the risk
vetting and the PM's decisions, and exits — no trade is placed.
Re-run with `--confirm` to resume past the checkpoint and execute only
the PM-approved proposals (paper trades only). If the PM approves
nothing there is nothing to execute: the run skips the executor
entirely (no checkpoint stop) and ends with status `done`. The
checkpointer is in-process (`MemorySaver`): a `--confirm` run in a new
process re-runs the pre-execution agents fresh, then resumes past its
own checkpoint.

**Honest limitations:** no LangSmith tracing — the journal + run logs
remain the observability; LangSmith can be added later with a key.
The researcher depends on DuckDuckGo, which returned HTTP 202 from
this environment during verification (29–30 Dec 2026), so research
failed honestly and was recorded, not invented. The analysts, debate
and PM are rule-based, not LLM calls: the news/sentiment analyst has
no live news feed (DuckDuckGo HTTP 202), so it falls back to
price-derived sentiment and says so. The PM's OOS-record check depends
entirely on recorded backtests in the strategies table — a strategy
with no stored walk-forward record can never be approved, however
good its live signal looks (that is the rule working as designed, not
a bug: on 30 Dec 2026 a risk-approved BUY via vwap_pullback was
rejected for exactly that reason). The risk agent's sizing is a
reference at a 1% stop distance on the latest close; the trader
re-sizes per live signal/stop. The 29–30 Dec 2026 verification runs
(full output in `RUN_LOG_MULTIAGENT.md`) ran out of market hours, so
the risk agent recorded a session-clock time note (not a veto) and the
trader proposed nothing — the planner's own per-trade risk check
re-enforces the session gate, so no trade could slip through. A veto
has not yet been observed end to end in a live run.

**Verification, 30 Dec 2026 (workstream 3, real sibling modules):**
`analyze` on TCS.NS — four real analyst reports, debate winner bear
(16 vs 6 cited facts). Full `multi` on TCS.NS intraday, rule-based —
research FAILED (DuckDuckGo HTTP 202, recorded), analysts -> debate
(bear) -> trader proposed 0 trades (ORB window closed out of hours;
no uptrend) -> risk time note (not a veto) -> PM nothing to decide ->
executor skipped -> critic -> memory, status `done`, 0 trades.
PM decisions were verified directly against the real DB: a
risk-approved BUY via vwap_pullback was REJECTED ("no recorded
backtest at all for strategy 'vwap_pullback' — no OOS evidence"), a
risk-approved BUY via researched_macd_crossover was REJECTED ("no
out-of-sample record ... plain verdict FAIL"), and the approve path was
verified in a temp DB with a seeded OOS-PASS record. The checkpoint +
executor were verified through the real graph in a temp DB: `invoke`
stopped with `executor` pending and 0 trades, and resuming placed
exactly the one approved paper trade (BUY 10 TCS.NS @ Rs 2492.40).
`innovate --strategy vwap_pullback --rounds 3` — baseline walk-forward
FAIL (OOS expectancy Rs 11.46 over 7 round trips, too few to trust);
12 variants tested, 0 kept; the ADX-gate variant
(`vwap_pullback_adx_gate`) gave OOS expectancy Rs 11.46 over 7 RT,
verdict FAIL, disabled; best was `vwap_pullback_relvol_skip_ranging`
(Rs 45.33 over 6 RT, still FAIL/disabled — below the 10-RT keep rule).
`design --invent` — 3 inventions tested, 0 kept (best
`invented_vwap_vol_spike`, OOS expectancy Rs −17.12 over 7 RT). The
planner `run` regression still passes after the `propose_plan`
refactor (run 20, HOLD, exit 0). Raw output: `/tmp/w3_verify.txt`.

## TradingTeam-style orchestration (meta / IR / reflection)

Modelled on TradingTeam (Zhang, Meng & Fan, arXiv:2612.23566v1, 15 Dec
2026): a meta agent that assembles a fresh team per decision from a
shared pool, an orchestration agent that generates an executable
program in a financial intermediate representation (IR), and a
reflection agent that updates both the pool and the IR primitives
from what the market actually did after each decision. The full spec
is in `docs/ARCHITECTURE.md` s.10. The flow is now: meta assembles
the team → researcher → analysts → debate → trader → risk → PM →
orchestrator (IR program) → checkpoint → executor → critic →
innovator → memory → reflection.

**Specialist pool (`pool.py`, table `specialists`).** 36 specialists:
4 analysts, 2 debaters, Critic, Risk agent, 28 strategies/variants.
Each has suited regimes/modes, a weight and a track record computed
from recorded outcomes only — a recorded OOS FAIL counts as a wrong
decision, a recorded PASS as a right one; specialists with no
recorded outcomes are neutral (weight 1.0, 0 decisions) and say so.
Weight rule (shared by seeding and reflection): 1.0 with no
decisions, else `0.5 + 0.5 * (correct / decisions)`, clamped to
[0.1, 1.5]. Re-seeding never overwrites decisions reflection added
and never re-activates a demoted specialist. `last_outcome` uses the
vocabulary "right"/"wrong" everywhere (settled 30 Dec 2026).

**Meta agent (`meta.py`).** Reads the current market state (regime
from ADX: < 20 ranging, 20–25 weak trend, > 25 trending; trend,
volatility, relative volume) and assembles a fresh team: analysts +
Critic always; a strategy only if the regime fits, the mode fits, it
is active, weight ≥ 0.5, and it has no recorded FAIL with negative
OOS expectancy; debaters and Risk only when a trading strategy is
selected. In a ranging regime momentum strategies (ORB, VWAP
pullback) are excluded; in a trending regime mean-reversion ones
are. An analysts-only team (`trading: False`) is legitimate — the
supervisor then skips the trader and no trade is proposed. Every
pick and exclusion carries a reason citing regime fit and/or track
record. Commands: `python agent.py team --symbols TCS.NS`.

**Financial IR (`ir.py`).** A program is a JSON list of steps;
each step is `{"step", "op": "agent"|"primitive", "name", "inputs",
"output_key"}` plus an optional `"condition"`. Primitives (plain,
auditable Python, exact semantics in the module docstring):
`weighted_vote` (score-weighted mean over analyst votes, side
bull/bear/neutral at ±0.1; empty votes → neutral, never a guessed
vote), `veto_if` (halts all further trade steps when true),
`require_evidence` (fails closed — no record, no OOS leg, verdict ≠
PASS, expectancy ≤ minimum, or round trips < minimum all give
`passed: False` with a stated reason), `cap_position` (half-Kelly
from a measured expectancy triplet, else fixed-fractional, hard
capped at 25% of capital). The orchestrator node generates the
program from the meta agent's team and executes it with a dispatch
whose agent steps return the graph nodes' *recorded* outputs (agents
are never re-run inside the program); the primitives run live. If a
primitive contradicts the PM — a PM-approved proposal whose evidence
gate fails, or a recorded risk veto — the proposal is dropped,
`ir_veto` is set, and the supervisor routes to the critic, never to
the executor. A `cap_position` that shrinks a proposal's qty is
applied to the approved proposal. Programs + inputs + outputs are
stored in `ir_programs` and replayable: `python agent.py ir --show
<id>` / `--replay <id>` (replay never places a trade).

**Reflection agent (`reflection.py`).** Scores real recorded
decisions once subsequent prices are observable — closed paper
trades, kept-then-retested variants, debate verdicts vs the next
session's close — and updates the pool (decisions/correct/wrong,
weight via the rule above, demotion at 3 consecutive wrongs) and
proposes IR parameter changes, stored in the reflection row's
`changes_json` (never silently applied). Commands: `python agent.py
reflect` (idempotent — re-running scores nothing already reflected).

**Verification, 30 Dec 2026 (full output in
`RUN_LOG_TRADINGTEAM.md`).** Pool seeded: 36 specialists, 25 at
weight 0.5 (all with recorded FAILs), 11 neutral at 1.0 — no
specialist holds 1.0 from a recorded PASS. Built-in strategies'
walk-forward records backfilled into the strategies table
(`persist_builtin_wf.py`): orb FAIL (OOS −₹45.72/37 RT), vwap_pullback
FAIL (−₹0.83/36 RT), sma_rsi FAIL (−₹204.26/8 RT) — this fixed the
gap where orb's FAIL lived only in run logs and the Meta agent
selected it on regime fit alone. Team assembly: TCS.NS ranging (ADX
17.7) → analysts-only, 31 excluded with reasons; RELIANCE.NS
trending (ADX 36.0) → also analysts-only, but for a different reason
(momentum passes the regime gate, fails on track record); value mode
on TCS.NS → trading team with graham_value + bull/bear + Risk.
Full `multi` run (rule-based, no key): researcher → meta →
analysts → debate (bear) → trader skipped → risk → PM (no
proposals) → orchestrator (IR program 10, 11 steps, status done, no
contradiction) → critic → memory → reflection (0 new, 3 pending) →
done, 0 trades. IR replay: recorded-dispatch replay of program 10
identical on 11/11 steps; live re-execution differs only on the
flagged sources (news/network, risk wall-clock, memory recall
ranking) — no deterministic primitive differs. IR-veto path verified
in isolation: a PM-approved BUY via vwap_pullback was dropped by
`require_evidence` (OOS FAIL, −₹0.83/36 RT), `ir_veto: True`.
Reflection id 4 (recorded): keeping `vwap_pullback_relvol` ACTIVE on
+₹1.80/32 RT was scored **wrong** against the 11-symbol re-test
(−₹17.54/118 RT, swing −₹19.34/trade); the specialist went 5 → 6
decisions, 2 correct / 4 wrong, weight 0.5 → 0.6667. Its primitive
proposal was applied: the IR evidence bar `min_oos_round_trips`
10 → 20 (verified on a temp-DB fixture: a 12-RT PASS record fails at
20, passes at 10). The holdout-pass proposal is deferred: the
`strategy_variants` table has no hold-out expectancy (Rs) column to
gate on. `agent.py team`, `reflect` and `ir` all run on system
Python (no LangGraph needed).

**Honest limitations.** The debate node still runs even when the
Meta agent excluded the debaters (the analysts fan back in at the
debate node by graph construction; the debate proposes nothing, so
this is a cosmetic inconsistency, not a trading one). No live trade
or live veto has been observed end to end — every verification run
was out of market hours, so all runs had 0 trades; the orchestrator's
cap path is unit-verified at the primitive level but has never fired
on a live approved proposal (no strategy has a passing OOS record to
approve). The reflection pool has exactly one recorded reflection so
far (id 4); trade/debate scoring paths are verified only on temp-DB
fixtures (no closed paper trade exists yet; the next session after
the 30 Dec debate had not closed). Intraday history is still capped
at ~60 sessions by the free API. The IR evidence bar (20 RT) is
deliberately stricter than the innovator keep rule (10 RT) — the two
are different gates and say so.

## Discovery phase — learning to invent (30 Dec 2026)

The gap the 29 Dec questions exposed: the system could vary strategies
but not invent them, because (a) no real reasoning engine was switched
on, (b) it copied rules without understanding mechanisms, (c) its
feature space was fixed, (d) it never saw a chart, (e) no model ever
learned from data, and (f) reflection only tuned weights, never
premises. This phase closes those gaps. Full output in
`RUN_LOG_DISC_W1.md`–`RUN_LOG_DISC_W5.md` (consolidated in
`RUN_LOG_DISCOVERY.md`).

**Groq reasoner — reasoning switched on** (`llm_reasoner.py`).
`GroqReasoner` on Groq's OpenAI-compatible endpoint, default model
`openai/gpt-oss-120b`, one retry with `openai/gpt-oss-20b` on an HTTP /
model error, then rules. Key only from `GROQ_API_KEY` (never in code,
config, docs or logs). `auto` now prefers Groq → Gemini → Ollama →
rules; `--reasoner groq` works on `run` and `multi`. Every LLM decision
logs model, tokens and latency. The plumbing was verified with stubbed
HTTP responses (endpoint, Bearer header, body shape, retry, no-key
fallback); a live Groq call is verified separately by the parent, since
the key is never stored in this repo. `llm_complete()` is the generic
free-text helper the paper researcher and reflection use.

**Paper hypotheses** (`papers.py`, `hypothesise.py`, `hypotheses`
table). The researcher fetches arXiv papers (free API, no key) and
extracts the MECHANISM — why an effect should exist, under what
conditions — rule-based from the abstract's own sentences (works with
no LLM), optionally LLM-summarised when a key is set. Each mechanism
becomes a falsifiable hypothesis with a prediction and conditions.
`agent.py hypothesise` runs one loop: encode → walk-forward → diagnose
→ one mutate round → reflect → record `confirmed` / `refuted` /
`inconclusive`. A mechanism the indicator library cannot encode is
recorded as not-encodable with the reason — never forced. Results so
far: 6 hypotheses ingested (TradingAgents, TradingTeam, Shi & Zhou
time-series momentum, 3 mean-reversion papers); hypothesis 3 (63-day
time-series momentum) **refuted** (OOS −₹396.93/10 RT, 0 kept of 5
mutations); hypothesis 6 (mean reversion, Bollinger encoding)
**refuted** (OOS −₹286.21/9 RT, 0 kept of 5 mutations). CONFIRMED
needs a walk-forward PASS of the original encoding.

**Statistical learning** (`statlearn.py`). 14 causal OHLCV+indicator
features, label = next-5-day return > +1.5%. Logistic regression
(sklearn 1.10.0, or a from-scratch numpy fallback when sklearn is
absent — never claimed otherwise) and gradient boosting (sklearn
only). Walk-forward mirrors `backtest.py` (IS 180 / OOS 90 / step 90,
60-bar hold-out); trades go through the existing `backtest_symbol`
replay and Indian cost model. Leakage is checked, not assumed:
per-fold timestamp asserts plus a label-shuffle control. **Both models
FAIL and are DISABLED:** logreg OOS −₹343.49/trade (25 RT, win 12%,
PF 0.12, Sharpe −2.34); gradient boosting −₹146.34/trade (26 RT, win
31%, PF 0.35, Sharpe −1.50). The shuffle control matches the real
result, so no signal was learned. Registered as `statlearn_logreg` /
`statlearn_gb` (strategy_variants rows 53/54, specialists disabled,
Meta excludes both). Run: `.venv/bin/python agent.py statlearn`.

**Chart vision** (`chartvision.py`). Renders a daily chart PNG per
symbol (`charts/<SYMBOL>_<date>.png`: candles, volume, EMA20/EMA50,
daily VWAP, pivot levels, swing highs/lows) and produces a structured
description that is **computed from the real bars, not seen** (`source:
"computed"`): trend structure, swing highs/lows with dates, volume
climaxes, failed 20-day breakouts, range/VWAP position. Logged to the
journal so the debate can cite it. A vision-LLM path exists as
interface + stub only — **not connected** (no vision model is
confirmed on the current Groq account). Rendering needs matplotlib
(present in system Python and now in the venv, 3.11.2). Run:
`python agent.py chart --symbols TCS.NS`.

**Deeper reflection** (`reflection.py`, `premise_review`). For a
repeatedly-failing strategy (2+ FAIL diagnoses, 2+ wrong reflections,
or a kept variant later refuted), reflection now asks whether the
premise itself is wrong. With an LLM it writes a short premise review
(stored verbatim, labelled advisory); without one it records the
structured evidence and no invented conclusions. Premise revisions
become new hypotheses — never silent edits. Recorded so far:
vwap_pullback premise review (reflection 7, journal 300): 5 FAIL
diagnoses, 43 FAILs across the family, cost share of loss 82.0%,
regime match false on 6/9 symbols; no replacement premise drafted
without an LLM (pending in the reflection row). Run:
`python reflection.py --premise-review vwap_pullback`.

**Expanded data** (`datasources.py`). Probed live: Stooq daily CSV is
JS-challenged (no data), NSE's API is Akamai-blocked (403), but Yahoo
intervals beyond the 5m cap work — 1h/730d returns 5,067 bars back to
2024-01-12, 30m/60d returns 781 bars, 1m/60d is a confirmed 422 cap
(8 days max). `get_yahoo_interval()` fetches those in `market.py`'s
bar shape. The 60-session 5m cap stands; 1h bars extend the lookback
to ~2 years for hourly/coarser strategies. Any Yahoo symbol works
(HDFCLIFE, SBILIFE verified) — the universe is not source-limited.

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

### Coin-flip test — the sixth check (real results, 30 Dec 2026; full output in `RUN_LOG_COINFLIP.md`)

`python agent.py coinflip --strategy <name> --sims 1000 --seed 42`
(system Python, no venv-only deps; `coinflip.py` is the module).
The test replays the same walk-forward OOS segments as the harness
and asks whether the strategy's *entries* carry any skill: 1,000
simulations of random entries — same number of entries per segment as
the real strategy, bracket geometry sampled from the real strategy's
own BUY signals, direction a coin flip intraday, same sizing, exits,
costs and cash. The only difference is entry selection. A strategy
"beats random" only if its real OOS expectancy exceeds the 95th
percentile of the random distribution. Beating random is not the same
as making money — that is reported separately.

| Strategy | Real OOS exp (RT) | Random mean | Random p95 | % sims beating real | Verdict | Profitable? |
|---|---|---|---|---|---|---|
| sma_rsi | −₹204.26 (8) | −₹143.38 | −₹63.32 | 91.1% | DOES NOT BEAT RANDOM | no |
| orb (5m) | −₹45.72 (37) | −₹48.31 | +₹3.12 | 47.8% | DOES NOT BEAT RANDOM | no |
| vwap_pullback (5m) | −₹0.83 (36) | −₹43.69 | −₹7.92 | 1.9% | BEATS RANDOM | no |
| vwap_pullback_relvol | +₹1.80 (32) | −₹44.79 | −₹8.43 | 2.4% | BEATS RANDOM | yes (nominal) |

Honest reading: vwap_pullback's entries carry real skill — random
entries lose ₹44/trade in the same segments, the real entries lose
₹0.83, and only 1.9% of random sims beat it — but the skill is too
small to survive Indian costs. sma_rsi is *worse* than random
(91.1% of random sims beat it): its crossover entries actively
destroy value. orb is indistinguishable from random (47.8%). The
relvol variant is the only nominally profitable one (+₹1.80/trade,
about ₹58 total over 32 round trips) and stays DISABLED — the
11-symbol validation already refuted it, and beating random on 3
symbols in one window is consistent with a small-sample fluke. The
real OOS numbers were cross-checked against a fresh walk-forward run
the same day (exact match); they differ from `RUN_LOG_WF.md` for the
intraday strategies because the rolling 60-session window moved by a
day (orb 11 → 37 RT). Nothing was tuned to make any strategy pass —
two of the four did not.

## Known limitations (read before claiming anything about this project)

- **Rule-based planner by default; LLM optional — Groq plumbing
  verified, live call pending.** "Reasoning" is explicit if/then logic
  with logged traces unless an LLM reasoner is selected (`--reasoner
  groq|gemini|ollama`); the Groq backend has been verified with stubbed
  HTTP responses and a no-key fallback run (run 24, pass), but a live
  model reply has not yet been exercised in this environment — the key
  is never stored here, so that check runs separately. The Gemini/Ollama
  backends have been verified only for their fallback paths so far — a
  live model reply has not yet been exercised (see `RUN_LOG_LLM.md`).
- **Statistical learning finds no edge either.** Both learned models
  (logistic regression, gradient boosting) fail out-of-sample with
  negative expectancy and are disabled; the label-shuffle control
  matches the real result, so no signal was learned. See the discovery
  section above.
- **Chart vision is computed, not seen.** The chart description is
  computed from real bars and labelled as such; no vision model has
  ever looked at a chart in this project.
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

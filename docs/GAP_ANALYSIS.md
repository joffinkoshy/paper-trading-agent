# Gap Analysis — paper-trading-agent v2

**Date:** 30 December 2026 (analysis run)
**Project reviewed:** `~/workspace/lexsi-agent-demo/` — v2, ~7,600 lines of Python + docs,
rule-based planner, SQLite memory, journal, learning module, strategy researcher,
backtests with an Indian cost model. Already public at
https://github.com/joffinkoshy/paper-trading-agent.
**Method:** read the code and docs in the project directory (README, ARCHITECTURE,
agent-features-checklist, finance-economics-study, indian-day-trading-study,
planner.py, memory.py, learning.py, research.py, strategies.py, risk.py,
backtest.py, config.py, market.py, tools.py); searched the web and YouTube for
current material on trading, day trading in India, and advanced agent building.
**Analysis only — no code was changed.**

## Short answer to Joffin's question

All three areas have gaps, but they are **not equal**. Ranked by what limits the
agent most today:

1. **Agent setup is the biggest gap.** The project is, by Anthropic's own
   definition, a *workflow*, not an *agent*: the LLM never decides anything,
   because there is no LLM at all. The planner is a fixed, hand-coded
   decision tree. Everything else (memory, learning, research) is scaffolding
   around a reasoner that cannot reason, plan, or adapt beyond its if/then
   rules. This is the single largest missing piece.
2. **Day-trading knowledge is the second gap.** The agent knows two intraday
   setups (ORB, VWAP pullback) and one regime filter (ADX) from a single 2018
   book. It knows nothing about order flow, volume profile, market breadth,
   gap/news handling, or the 2025–26 SEBI rule changes — and its backtests
   have the classic validation holes (single window, no out-of-sample,
   no walk-forward, 3 symbols, ~60 days of intraday data).
3. **Finance/economics depth is the third gap — and the least urgent.**
   Graham's principles are encoded, but the agent has no portfolio theory at
   all: no Sharpe/Sortino/Calmar, no Kelly or volatility-based sizing, no
   factor thinking, no risk-of-ruin. These would change *how it sizes and
   compares*, not *what it trades*. They matter, but they matter less than
   (1) and (2) while every strategy still loses money after costs.

The honest headline from v2's own results: **no strategy tested so far makes
money after Indian costs, and the agent cannot yet find one on its own** —
its research module only recognises 5 pre-coded pattern families, so it can
only "discover" strategies it already knows. The machinery is good; the
intelligence inside it is the bottleneck.

---

## 1. Agent setup — what's present, what's missing

### Present (verified in code)

- Perceive → Plan → Act → Observe loop, max 12 steps, wall-clock budget,
  no-progress detection (same failing call 3× → reflect once → stop with a
  handoff packet). `planner.py`, verified.
- Typed tool registry: 10 schema-validated tools, scope-checked
  (`tools.py`); malformed calls rejected before execution.
- Four memory tiers over SQLite (`memory.py`): working buffer, episodic
  (`episodes`), semantic (`lessons`), procedural (`strategies` table).
  Consolidation + pruning exist.
- Reflexion-style reflection after failure, pre-execution critique against
  the mistake log, post-trade review writing lessons (`learning.py`).
  Demonstrated: a lesson recalled by `lessons_for` changed a BUY to HOLD.
- Journal of every signal/rejection/fill/halt/review (`journal.py`).
- Strategy researcher: DuckDuckGo search → fetch → encode → backtest →
  provenance (`research.py`, ~1,000 lines).
- Checkpointing per step (episodes table), idempotent fills (`portfolio.py`),
  bounded retries with backoff, failure classification (transient vs
  permanent).
- The 45-item `docs/agent-features-checklist.md` already documents most of
  the below as *desired* — the checklist itself is more advanced than the
  implementation.

### Missing (specific, checkable)

| # | Missing piece | Evidence in project | Why it matters |
|---|---|---|---|
| A1 | **No LLM reasoning engine.** The `Reasoner` interface exists but only `RuleBasedReasoner` implements it. No model call, no key, no API anywhere in the code (verified by grep: zero LLM/API references outside the "no LLM" disclaimers). | `planner.py` lines 101–160; README "Rule-based planner, no LLM" | By Anthropic's definition this is a *workflow* (predefined code paths), not an *agent* (LLM dynamically directing its own process and tool use). The planner cannot handle anything not pre-coded: a new market regime, an ambiguous signal, a novel strategy description. Every "decision" is a branch in a decision tree Joffin wrote in advance. |
| A2 | **No vector/semantic memory retrieval.** Retrieval is keyword hits + symbol match + recency decay (`memory.py` `_score`). The docstring says so explicitly: "no vector store (stdlib only…)". | `memory.py` lines 9–21, `_score` | Lessons are recalled only when words overlap. A lesson about "breakout fading after a volume spike" will not be recalled for a query about "failed momentum entry" even though they are the same failure. Semantic similarity is the difference between a memory that *works* and one that only works when you phrase the query the same way twice. |
| A3 | **No experience replay / skill extraction.** Checklist items 7.2 and 7.3 are unticked in the design: successful traces are stored as episodes but never injected as few-shot context, and no solved sub-problem is saved as a reusable skill. | `memory.py`, `learning.py` — no replay or skill-saving code | The agent re-derives every decision from scratch. It can avoid a *recorded mistake* (critique) but cannot reuse a *recorded success*. Learning is one-directional (only from failure). |
| A4 | **No multi-agent orchestration.** Single planner, single thread. No supervisor/worker, router, parallel fan-out, or handoff pattern. Checklist §10 lists this as "later" — correctly, per Anthropic — but it is still missing. | No multi-agent code; `ARCHITECTURE.md` is single-agent throughout | Research, backtesting, risk-checking and journaling all run inside one loop with a 12-step cap. A research task alone can eat the step budget. Splitting (e.g. researcher agent + risk agent + trader agent) is what lets each part have its own context and tools — the LangGraph sources stress max ~5 tools per agent; this planner already has 10. |
| A5 | **No agent-level evaluation suite.** There is a *strategy* backtest harness, but no *agent* evaluation: no fixed suite of hard tasks re-run on schedule, no success-rate/latency/cost tracking over time (checklist 8.5), no regression test that the planner still behaves after a change. No `tests/` directory exists at all. | `find . -name "*test*"` returns nothing except `backtest.py` | You cannot tell whether a change to the planner made the agent better or worse. The backtest answers "does this strategy make money?" — nothing answers "does this agent still do its job?". |
| A6 | **No fallback data source.** `market.py` has exactly one source (Yahoo Finance chart API). No second source, no cached-data fallback. Checklist 9.4 (fallback paths) is unimplemented. | `grep fallback market.py` → nothing | When Yahoo returns 401 (as it already does for fundamentals — the Graham screen is dead because of this), the agent reports `data_unavailable` and stops. A second free source (e.g. NSE's own endpoints, Stooq, or cached bars) would keep value mode alive. |
| A7 | **No human-in-the-loop / approval gates for risky actions.** Checklist 9.7/9.9. Paper trading makes this low-stakes today, but there is no approval checkpoint anywhere in the design, so the habit and the code path do not exist for the day real money is considered. | No approval code in `planner.py`/`tools.py` | The day the agent gets a broker key, an irreversible order can fire with no human in the loop. Approval gates should be built while the stakes are zero. |
| A8 | **No observability beyond the journal.** Steps are logged, but there is no tracing (which tool, how long, how much it cost), no run dashboard, no alerting on repeated failures. | `journal.py` only; no tracing/metrics code | Debugging a bad run means reading raw journal rows. LangSmith-style tracing (or a simple local equivalent) is what makes agent failures diagnosable. |
| A9 | **No prompt optimisation from accumulated runs.** Checklist 10.3 (e.g. GEPA-style: sample trajectories, diagnose, A/B-test prompt changes). Depends on A1 — no LLM, no prompts to optimise. | — | The learning loop improves *rules*, not *reasoning*. Once an LLM reasoner exists, its prompts are the highest-leverage thing to tune. |
| A10 | **Planner cannot plan.** Goal decomposition is a fixed list (`perceive_portfolio` + one `symbol_cycle` per symbol + `evaluate_run`). There is no hierarchical planning, no dynamic sub-task discovery, no re-planning beyond "evaluate the next symbol". | `planner.py` `_decompose` | A genuinely new goal (e.g. "find the best strategy for this week and justify it") cannot be decomposed — the planner only knows its one fixed decomposition. |

---

## 2. Finance & economics knowledge — what's present, what's missing

### Present (verified in docs + code)

- Graham's *Intelligent Investor*: 12 principles encoded or described
  (value vs price, margin of safety, Mr. Market, investing vs speculation,
  risk as permanent loss, diversification, 7-test defensive screen, sizing
  by margin of safety, 25–75% allocation + 5pp rebalancing, behavioural
  guardrails, no forecasting, Malkiel index benchmark). `docs/finance-economics-study.md`.
- Graham screen implemented (`screener.py`, parameterised) — **but
  non-functional right now**: Yahoo fundamentals return HTTP 401, so value
  mode evaluates nothing.
- Indian cost model (STT, exchange charges, GST, stamp duty, SEBI charges,
  slippage estimate) verified against Zerodha's charges page 29 Dec 2026.
- Every backtest reports return vs buy-and-hold and vs Nifty 50, win rate,
  max drawdown, expectancy per trade after costs, pass/fail verdict.

### Missing (specific, checkable)

| # | Missing piece | Evidence | Why it matters / what would change |
|---|---|---|---|
| F1 | **No risk-adjusted return metrics.** No Sharpe, Sortino, Calmar, information ratio, or CAGR anywhere in code or docs (verified by grep: zero hits). Backtests report raw return, win rate, max drawdown and expectancy only. | `backtest.py` — metrics are return / BH / DD / expectancy | You cannot compare strategies honestly without risk adjustment. A strategy returning −0.82% with 1.22% max DD (sma_rsi) may be *better* than one returning +2% with 30% DD — the current report cannot say. Sharpe < 1 vs > 1 is also the standard first check for "is this edge real or noise" (López de Prado: naïve backtests overstate live performance 2–5×). |
| F2 | **No Kelly / growth-optimal sizing.** Position sizing is fixed-fractional 0.5% risk/trade only (`config.py`). No Kelly fraction, no half-Kelly, no volatility-based sizing (ATR × multiplier), no risk parity. | `config.py` RISK_PER_TRADE only | Sizing is where a small edge becomes a survivable one and a big edge becomes ruin. Kelly (f\* = edge/odds, or μ/σ²) ties size to *measured* edge; the agent currently sizes the same whether a setup's expectancy is −0.06R or +2R. Half-Kelly keeps ~75% of growth at half the volatility — the standard practitioner compromise. |
| F3 | **No risk-of-ruin / drawdown-duration analysis.** Max drawdown is reported as a single number; no drawdown duration, no Ulcer index, no recovery factor, no probability-of-ruin estimate. | `backtest.py` `_bh_drawdown` only | Depth of drawdown is not the whole story: a 5% drawdown lasting 9 months kills a trader psychologically and financially in ways a 5% drawdown lasting a week does not. Ruin probability is the number that decides whether a sizing rule is safe. |
| F4 | **No portfolio theory.** No Markowitz optimisation, no covariance/correlation between holdings, no factor exposure (beta, size, value, momentum). The agent evaluates one symbol at a time and never asks "how do these positions interact?". | `portfolio.py` — per-symbol only; no correlation code | Two positions in highly correlated stocks (e.g. RELIANCE + TCS both tracking the same market factor) are not two independent bets — they are one bet twice. Without correlation, the 25% per-symbol cap does not actually limit concentration risk. |
| F5 | **No factor / regime-aware benchmarking.** Benchmark is Nifty 50 return only. No beta, no alpha, no information ratio, no attribution of returns to market vs strategy. | `backtest.py` `_fetch_nifty_return` only | A strategy that "beats buy-and-hold" by simply being long a high-beta stock in a bull market has no edge — it has leverage. Alpha vs beta is the distinction that decides whether a strategy deserves capital. |
| F6 | **No behavioural-finance depth beyond Graham's list.** The study note lists biases (overconfidence, herd, loss aversion, anchoring, confirmation) but the agent encodes only cooldowns and a policy file. No disposition-effect tracking (are winners sold early and losers held?), no overconfidence metric, no audit of *its own* bias-like behaviour. | `docs/finance-economics-study.md` P10; no bias-audit code | The agent's advantage over a human is discipline — but nobody measures whether it actually *has* it. A behavioural audit (e.g. "how many trades were exits after a loss vs after a win?") is checkable and cheap. |
| F7 | **No market-microstructure knowledge.** Nothing about bid-ask spread, slippage as a function of spread/volume, market impact, or how a market order actually executes. Slippage is a flat 0.05%/leg *estimate*, not measured. | `config.py` slippage estimate; README admits it | In intraday trading, spread + slippage is often larger than the edge. A flat estimate hides the fact that the agent's losing strategies might lose *because* of execution costs it never measured. |
| F8 | **Value mode is dead on arrival.** The Graham screen cannot run (Yahoo fundamentals 401). The entire value half of the agent — the half built on the finance book — has never evaluated a single stock. | README "Known limitations"; `screener.py` returns `data_unavailable` | The finance knowledge exists only as documentation. Until a working fundamentals source exists, the agent is an intraday-only agent wearing a value-investing costume. |
| F9 | **No tax treatment.** Intraday profits in India are speculative business income (taxed at slab rates, up to 30%), not capital gains; speculative losses carry forward 4 years. The cost model charges STT etc. but no tax, so reported returns are pre-tax. | `risk.py` cost model — no tax line | After-tax expectancy is the number that matters to a real trader, and it is strictly worse than what the agent reports. |
| F10 | **No asset-allocation engine.** The 25–75% rule and 5pp rebalancing are *described* in the study note but not implemented as a running allocation policy (no bond/cash sleeve, no drift-triggered rebalance in `portfolio.py`). | `docs/finance-economics-study.md` P9 vs `portfolio.py` | Graham's single most actionable rule — mechanical rebalancing that forces selling high and buying low — is documentation, not code. |

---

## 3. Day-trading knowledge — what's present, what's missing

### Present (verified in docs + code)

- Gujral's *How to Make Money in Intraday Trading* (2018): ADX regime
  filter, ORB (9:15–9:30 range, volume ≥1.5×), VWAP pullback, volume
  confirmation, multiple timeframes, 0.5% risk/trade, bracket stops,
  1.5R minimum target, Indian costs, 15:15 square-off, 2% daily-loss halt,
  max 2 trades/day, cash equity only, liquid names only.
  `docs/indian-day-trading-study.md`.
- Indicators: SMA, EMA, RSI, MACD, ATR, ADX, VWAP, pivots, previous-day
  high/low (`indicators.py`).
- Strategies: `sma_rsi`, `orb`, `vwap_pullback`, `graham_value` +
  4 researched (MACD crossover, RSI mean reversion, Bollinger mean
  reversion, Donchian breakout) — all backtested, all FAIL/disabled.
- SEBI base rates noted (71% of intraday traders lost money in FY23;
  ~9 in 10 F&O traders lose).

### Missing (specific, checkable)

| # | Missing piece | Evidence | Why it matters |
|---|---|---|---|
| D1 | **No walk-forward validation / out-of-sample discipline.** Backtests run on a *single* window (270d daily / 60d intraday). No in-sample / validation / out-of-sample split, no walk-forward optimisation, no hold-out set touched exactly once. | `backtest.py` — one `window` parameter, no split logic; grep for walk-forward/OOS → nothing | This is the single biggest methodological hole. A strategy tuned or selected on the same data it is judged on will look better than it is — López de Prado's work says naïve backtests overstate live performance 2–5×. Every "FAIL" verdict so far is honest, but any future "PASS" would be untrustworthy without OOS. Walk-forward efficiency (OOS return ÷ IS return, >0.5 = robust) is the standard check. |
| D2 | **No overfitting / data-snooping control.** Parameters (SMA 20/50, RSI 14, ADX 25, ORB 15 min) are fixed from the book, never tested for robustness. No parameter-sensitivity plot (is the good region a plateau or a spike?), no multiple-testing correction (divide reported edge by ~√N for N strategies tested). | No parameter sweep or robustness code | The agent has now tested 8 strategies on the same 3 symbols in the same window. The more strategies you test, the more likely one looks good by chance. Without a snooping correction, the first "winning" strategy it finds will probably be luck. |
| D3 | **No survivorship / selection bias control.** Universe is 3 hand-picked large caps (RELIANCE, TCS, INFY) that survived to today. No point-in-time constituency, no delisted/failed names, no broader universe. | `planner.py` DEFAULT_SYMBOLS; no universe module | Academic estimates put survivorship bias at 1–3% per year of inflated returns for equity strategies. Testing only on winners flatters every strategy — including the ones that already failed. |
| D4 | **No order flow / volume profile / market depth.** No DOM, footprint, delta/CVD, volume profile (POC, value area), or open-interest analysis. The agent sees OHLCV bars only. | No order-flow code; `indicators.py` has no volume-profile function | Order flow answers "who is winning *at this level, right now*" — the question that decides whether a breakout is real or a trap. Volume profile shows where the market actually did business (POC/value area), which is where support/resistance really lives. For NSE cash stocks this needs tick data; for Nifty/Bank Nifty futures it is the standard professional read. |
| D5 | **No market breadth / internals.** No advance-decline line, no % of Nifty stocks above their 50-day MA, no India VIX, no FII/DII flows, no sector rotation. The agent trades each symbol as if the market around it did not exist. | No breadth code anywhere | A breakout in a stock while 80% of the market is falling is a different trade from the same breakout on a broad up day. Breadth is the cheapest regime signal available and the agent has none of it. |
| D6 | **No news / event handling.** No earnings calendar, no results dates, no RBI/policy events, no news sentiment. A stock can gap 10% on results and the agent's only response is "price moved". | No news/event code | Most intraday blow-ups come from events, not charts. At minimum the agent should *know* when a stock has an event today and stand aside — currently it cannot. |
| D7 | **No gap trading.** Gaps (overnight news priced in at the open) are one of the most common intraday setups — the Sharekhan/Amuktha guides list gap-and-go explicitly — but the agent has no gap rule: no gap-size filter, no gap-fill vs gap-continuation logic. | No gap code in `strategies.py` | The ORB *uses* the open, but the agent never asks *why* the open is where it is. A 5% gap-up into an ORB breakout is a different trade from a flat open. |
| D8 | **No short selling in intraday mode.** The planner can SELL only to exit a holding (`planner.py`: SELL requires `held`). There is no intraday short (sell first, buy back later), even though Gujral's ORB is explicitly two-sided (break below range low → short) and the study note says so. | `planner.py` `_symbol_cycle`: `decision == "SELL" and held` | Half the ORB setup is untradeable. In a downtrend — which is exactly when the backtests show the agent losing least — the agent can only sit out, never profit from the fall. |
| D9 | **2025–26 SEBI rules not encoded.** The study note warns 2018 rules are stale. Current rules the agent does not model: 20% minimum upfront margin, peak-margin collection by T+1, leverage capped ~5×, and the 2025 F&O changes. The cost model was verified against Zerodha in Dec 2026, but margin mechanics are not simulated at all. | `docs/indian-day-trading-study.md` §2.14 caveat; no margin simulation in `risk.py`/`portfolio.py` | A strategy that "works" on paper with 10× leverage is fiction under a 5× cap. Margin is a hard constraint on position size, and the agent does not simulate it. |
| D10 | **Tiny, short backtest universe.** 3 symbols, one 270-day daily window, ~60 days of 5-minute data (free-API limit). Intraday verdicts rest on 9–28 round trips — below the project's own 50-occurrence standard, which the README itself flags as "provisional". | README "Known limitations"; RUN_LOG | With 9 trades, a 0% win rate could be bad luck as easily as a bad strategy, and a 50% win rate could be luck too. Nothing the agent has "learned" about intraday setups is statistically meaningful yet. |
| D11 | **Execution is bar-close only, no order types.** All backtest trades execute at the daily/5-min bar close. No limit orders, no stop orders that trigger intra-bar, no partial fills, no GTT. The live planner places paper orders at the last close price. | `backtest.py` trades at bar close; `portfolio.py` no order-type code | Real ORB entries happen *during* a bar, at the breakout price — not at the close. Bar-close execution systematically misprices entries and stops, usually optimistically. |
| D12 | **No chart-pattern detection beyond flags.** The study note promises flag/pennant detection and logs head-and-shoulders/double-tops as observations only. Neither is implemented as a traded or even a detected signal. | No pattern-detection code in `strategies.py`/`indicators.py` | Gujral's pattern chapters are a third of his method. The agent currently trades two setups; the pattern library is a documented intention, not a capability. |

---

## 4. Ranked top 10 missing pieces overall

Ordered by impact on the agent's quality — what would most change its
decisions, its trustworthiness, or its ability to find an edge.

| Rank | Missing piece | Area | Concrete improvement action | Rough size |
|---|---|---|---|---|
| 1 | **LLM reasoning engine** (A1) | Agent | Plug a real model into the existing `Reasoner` interface: start with a free-tier model (Gemini free tier via Google AI Studio, or a local model via Ollama) so no paid key is required; the reasoner returns the same `{trace, decision, rationale}` shape; keep the rule-based reasoner as the fallback when the model is unavailable. Add cost/token budget to the loop. | Medium — 1–2 days. The seam exists; the work is prompt design, tool-call parsing, and the fallback path. |
| 2 | **Walk-forward + out-of-sample validation** (D1) | Day trading | Rebuild the harness: split history into in-sample / validation / out-of-sample; add a walk-forward mode (optimise on a rolling 24-month window, test on the next 6, slide forward); report walk-forward efficiency; reserve a final hold-out window touched exactly once. No strategy may be called "PASS" without an OOS result. | Medium — 1 day. Mostly `backtest.py` surgery + a reporting change. |
| 3 | **Working fundamentals source** (F8) | Finance | Replace the dead Yahoo fundamentals endpoint: try NSE's official API, Screener.in, or a free fundamentals provider; if none works reliably, implement a *stated* proxy (e.g. trailing P/E from price history is already used — label it honestly) and mark the Graham screen as "proxy mode". Without this, value mode stays dead. | Small–Medium — half a day of source-hunting + a `screener.py` rewrite. |
| 4 | **Vector/semantic memory** (A2) | Agent | Add embeddings for lessons/episodes (free: `sentence-transformers` local model, or SQLite-vec) and hybrid retrieval (vector similarity + keyword + recency, with re-ranking, as checklist 6.5 already specifies). Keep keyword retrieval as the fallback. | Medium — 1 day. Needs a small embedding dependency and a migration of the `lessons`/`episodes` tables. |
| 5 | **Risk-adjusted metrics + Kelly sizing** (F1, F2) | Finance | Add Sharpe, Sortino, Calmar, CAGR and profit factor to every backtest report; add half-Kelly sizing as an option in `risk.py` (size from *measured* expectancy, capped by the existing 0.5% rule); report risk-of-ruin for the chosen size. | Small — half a day. Pure functions + report fields. |
| 6 | **Agent evaluation suite** (A5) | Agent | Build a fixed suite of ~10 hard tasks (e.g. "evaluate a symbol with no data", "run with a known-bad strategy", "recall a lesson and apply it", "research an unencodable strategy") with pass/fail criteria, run it on every change, and log success rate over time. Add a `tests/` directory. | Small–Medium — half a day to write the suite, then ongoing. |
| 7 | **Intraday short selling** (D8) | Day trading | Allow SELL without a holding in intraday mode (borrowed/short paper position, squared off by 15:15), with the same risk checks and stop-loss. This makes the ORB two-sided as Gujral wrote it. | Small — a few hours in `planner.py` + `portfolio.py` (short holdings, buy-to-cover). |
| 8 | **Fallback data source** (A6) | Agent | Add a second price source (e.g. Stooq daily CSVs, or NSE endpoints) behind the same `market.py` interface; on Yahoo failure, retry the fallback once and record which source served the bars. | Small — half a day. |
| 9 | **Overfitting / snooping controls** (D2) | Day trading | Add parameter-sensitivity checks (vary each parameter ±, report whether performance is a plateau or a spike), a multiple-testing correction (divide reported edge by √N strategies tested), and a minimum-occurrence rule enforced in code (not just documented) before any strategy can pass. | Small–Medium — half a day. |
| 10 | **Market breadth + event calendar** (D5, D6) | Day trading | Add a daily breadth fetch (NSE advance/decline, % of Nifty 50 above 50-DMA, India VIX) as a regime input to the planner, and an earnings/event calendar check that stands aside on event days. Both are free data. | Small — half a day. |

Deliberately **not** in the top 10 (good ideas, lower impact right now):
multi-agent orchestration (the single agent is not yet the bottleneck — the
reasoner is); order flow / volume profile (needs tick data the free stack
cannot supply reliably — revisit after D1–D3); options/futures (out of scope
until cash equity shows an edge); chart-pattern detection (only worth it once
the two existing setups are validated); tax modelling (matters for real money,
not for paper).

---

## 5. Best sources per area

### Agent setup (advanced agents)

| Source | What it teaches that the project does not yet implement |
|---|---|
| Anthropic — "Building effective agents" — https://www.anthropic.com/engineering/building-effective-agents | The workflow-vs-agent distinction (this project is currently a workflow), the 7 patterns (prompt chaining, routing, parallelization, orchestrator-workers, evaluator-optimizer, autonomous agent), and "start with the simplest solution; use LLM APIs directly before reaching for a framework". |
| LangGraph multi-agent orchestration (DEV) — https://dev.to/ayinedjimi-consultants/multi-agent-orchestration-with-langgraph-patterns-and-pitfalls-1dk7 | Production patterns that hold up: explicit state transitions, bounded loops (5–10 iterations), typed state, validation after parallel fan-out; and the pitfalls: state explosion from passing full history, non-deterministic routing, skipping checkpointing. |
| Multi-agent orchestration patterns (Ganji) — https://abhilashganji.com/research/agentic-ai-orchestration.html | Supervisor/router/parallel fan-out patterns; the practical rules that matter here: max ~5 tools per agent (this planner has 10), typed tool signatures with Pydantic, fallback chains per tool, three-level memory. |
| Google ADK quickstart — https://adk.dev/get-started/agents-cli/ | The most accessible route to a real LLM agent for this project: `pip install google-adk`, Gemini free tier, sessions with pluggable state backends, `SequentialAgent`/`ParallelAgent` composition, built-in evaluation. |
| OpenAI Agents SDK vs Google ADK comparison — https://stepagent.io/frameworks/google-adk-vs-openai-agents-sdk | Side-by-side of the two SDKs on the same agent: OpenAI's handoffs vs ADK's session state; which to choose (OpenAI for fewest concepts, ADK for state management and the free Gemini tier). |
| Reflexion (Shinn et al., NeurIPS 2023) — https://arxiv.org/html/2303.11366 | Verbal reinforcement learning: generate a critique after failure, store it, use it next attempt. The project implements a rule-based shadow of this; the paper is the real thing, and it needs an LLM. |

### Trading / day trading (how trading works, Indian market)

| Source | What it teaches that the project does not yet encode |
|---|---|
| Zerodha Varsity (free course) — https://zerodha.com/varsity/ | The single best free structured path: modules on markets, order types, technical analysis, trading systems, risk management, and psychology, with quizzes and certification. The project has no equivalent structured curriculum behind its rules. |
| Zerodha Varsity — "Build a Trading Algo with AI" (YouTube) — https://www.youtube.com/watch?v=V9Ra8klDzrM and Part 2 https://www.youtube.com/watch?v=M2SO-du5PVc | How a real algo goes from idea → screener → signal verification on Kite charts → automated GTT orders with stops; static IP, duplicate-order prevention, daily login, and checking AI-generated code. The project's execution has none of this operational layer. |
| Big Bull Series Ep 94 — profitable F&O trader (YouTube) — https://www.youtube.com/watch?v=Fpx9M8-do2Y | A realistic profitable trader: 35 trades/year, backtests across bad years, curve-fitting warnings (a result that works at only one entry time is curve fitting), STT with real numbers (₹788 charges on a Nifty futures lot vs ₹85 buy side), synthetic futures to cut costs. Directly relevant to D2 and F7. |
| Sharekhan — intraday guide — https://www.sharekhan.com/financial-blog/blogs/intraday-trading-tips-for-beginners-6-best-intraday-strategies-to-follow | Gap trading, momentum trading, and the mechanics the project skips: order types, the 9:15–3:30 session, broker auto square-off, STT 0.025% sell-side vs 0.1% delivery. |
| Amuktha — intraday guide 2026 — https://amuktha.com/what-is-intraday-trading | SEBI 2025 rules the project does not model: 20% minimum upfront margin, leverage capped at 5×, margins collected by T+1, ESM/T2T restrictions, and intraday profits taxed as speculative business income. |
| Order flow explained (OrderFlow.in) — https://orderflow.in/learn/footprint-dom-cvd and The Prime Trader — https://theprimetrader.com/articles/order-flow-trading | Footprint, delta/CVD, DOM, absorption and divergence; why order flow is a precision tool for Nifty/Bank Nifty futures and only a partial view for cash stocks split across NSE/BSE. The project's biggest missing market-reading layer. |

### Finance / economics depth (what would change decisions)

| Source | What it teaches that the project does not yet encode |
|---|---|
| Backtesting pitfalls (Kaufman / López de Prado summary) — https://ta.dac.sg/learn/backtesting-pitfalls | The seven ways a backtest lies: lookahead, survivorship (1–3%/yr inflation), curve-fitting (plateau vs spike test), data-snooping (divide edge by √N), IS/OOS discipline, walk-forward (expect 30–60% of in-sample performance). The project's harness has none of these guards. |
| Backtesting Strategies: 2026 Guide — https://neomfunded.com/knowledge/backtesting-strategies | Walk-forward optimisation in six steps, walk-forward efficiency >0.6 = excellent, and the seven biases including start-date cherry-picking. The project's single-window backtest is exactly what this guide warns against. |
| Overfitting, walk-forward & survivorship — https://quantneuraledge.com/blog/backtesting-best-practices-building-edge | The 1-parameter-per-10-trades rule, Sharpe >3.0 in backtest ≈ certainly overfit, hold-out set touched exactly once, and the walk-forward efficiency ratio (>0.5 robust, <0.3 overfit). |
| Measuring Edge: quant metrics — https://www.marketmonarch.co/measuring-edge-quant-metrics | Sharpe/Sortino/Calmar with correct annualisation, drawdown duration, risk of ruin, Kelly sizing (half-Kelly standard), and signal-level metrics before strategy-level ones. The project's missing metrics, in one place. |
| Quantitative Foundations (Kelly, Sharpe, portfolio theory) — https://www.hevangel.com/wyandanch-library/docs/read/quant-foundations.html | Kelly f\* = edge/odds (half-Kelly keeps 75% of growth at half the volatility), Sharpe vs Sortino vs Calmar, Markowitz weights (w ∝ Σ⁻¹μ), risk parity, Black-Litterman. The portfolio-theory layer the agent has none of. |

---

## 6. What I could NOT verify (honesty note)

- **YouTube videos were not watched in full.** I studied titles, descriptions,
  chapter lists and the linked documentation (Varsity modules, Kite Connect
  docs) surfaced by search. A video's spoken content beyond its description
  was not verified. The Zerodha Varsity algo videos and the Big Bull episode
  are recommended as *watch-next* items for Joffin, not as sources I fully
  consumed.
- **Paywalled material was not accessed.** Any source behind a paywall or
  login (e.g. full NSE circulars, broker research) is cited only from its
  public summary.
- **The books were not read cover to cover** — neither here nor in the
  earlier study notes. Graham and Gujral are represented by summaries,
  reviews and comparisons, as the earlier notes already state honestly.
- **SEBI 2025–26 rule changes** are reported from secondary guides
  (Amuktha, Sharekhan, Stock Phoenix), not from SEBI circulars directly.
  Margin and F&O mechanics should be verified against live NSE/SEBI sources
  before being encoded.
- **Free data sources were not re-tested here** (Yahoo 401 on fundamentals,
  DuckDuckGo availability, NSE endpoints). The 401 is reported in the
  README from the v2 build; I did not re-probe the endpoints in this
  analysis.
- **No code was executed in this analysis.** Claims about what the code
  does come from reading it (plus `grep`/`wc` checks), not from running it.
  Line references are to the files as they stood on 30 Dec 2026.

---

## 7. Bottom line

The v2 build is genuinely good machinery — loop, tools, SQLite memory,
journal, learning, research, honest backtests — and its honesty about
losing money is its best feature. But three things are true at once:

1. **It is a workflow, not an agent.** No LLM means no reasoning, no
   adaptation, no planning beyond a fixed decomposition. Adding a model
   (even a free-tier one) behind the existing `Reasoner` interface is the
   highest-impact change available.
2. **Its trading knowledge is one book deep and its validation is one
   window wide.** Two intraday setups, three symbols, sixty days of
   5-minute data, no out-of-sample, no walk-forward, no shorts, no order
   flow, no breadth, no events. Any "PASS" it ever reports will be
   untrustworthy until the harness is rebuilt around OOS discipline.
3. **Its finance knowledge is principles without portfolio maths.**
   Graham's rules are encoded, but there is no Sharpe, no Kelly, no
   correlation, no risk-of-ruin — and the value mode that was supposed to
   use Graham's screen cannot run at all because its data source is dead.

Fix in this order: LLM reasoner → walk-forward/OOS harness → working
fundamentals source → vector memory → risk metrics + Kelly. That sequence
turns the project from "a well-built workflow that honestly reports it has
no edge" into "an agent that can actually look for one".

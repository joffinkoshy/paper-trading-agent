# paper-trading-agent

A small, real, working **paper-trading agent** in plain Python. It watches a
few NSE stocks, forms a plan each run, uses tools to fetch prices and compute
indicators, checks risk limits before trading, and remembers what it did.

> **PAPER TRADING ONLY.** The portfolio is simulated cash (₹1,00,000 starting
> balance) stored in a local JSON file. There is no broker, no live order, no
> login and no credential of any kind. Nothing here places a real trade.

## What it does

Each run of `agent.py` follows a planner / reasoning loop:

1. **Observe** — fetches 1 year of daily closes per symbol from Yahoo
   Finance's free chart API (no key).
2. **Recall** — looks up past episodes for each symbol from `memory.json`
   (what it decided last time, and what the portfolio was worth then).
3. **Plan** — computes SMA(20), SMA(50) and RSI(14) and derives a signal:
   - **BUY** — SMA20 above SMA50 (uptrend) and RSI < 70 (not overbought)
   - **SELL** — SMA20 below SMA50, or RSI > 75 (overbought)
   - **HOLD** — otherwise
4. **Risk check** — before any buy, a position-sizing tool caps exposure at
   25% of portfolio value per symbol; a stop-loss rule sells any holding
   down 8%+ from its average cost, overriding the signal.
5. **Revise** — if a risk check fails, the trade is skipped and the reason
   is recorded; if a data fetch fails, that symbol is skipped and the run
   continues with the rest.
6. **Act** — simulated trades are written to `portfolio.json`.
7. **Remember** — an episodic record of the run's decisions and the
   mark-to-market portfolio value is appended to `memory.json`.

## How to run it

```bash
pip install -r requirements.txt   # only requests; stdlib otherwise
python agent.py                   # one run on RELIANCE.NS, TCS.NS, INFY.NS
python agent.py RELIANCE.NS       # run on specific symbols
python agent.py --show            # portfolio state, no trading
python agent.py --recall TCS.NS   # past episodes for a symbol
python backtest.py                # backtest the strategy (see below)
```

## Files

| File | What it is |
|---|---|
| `agent.py` | Planner/reasoning loop, CLI |
| `market.py` | Tool: price history via Yahoo Finance chart API |
| `indicators.py` | Tools: SMA, RSI, signal derivation |
| `portfolio.py` | Tools: position sizing, stop-loss, persistent portfolio + episodic memory |
| `backtest.py` | Evaluation harness (see below) |
| `portfolio.json` | Persistent simulated portfolio (created on first run) |
| `memory.json` | Episodic memory of past runs (created on first run) |
| `RUN_LOG.md` | Real terminal output from the verification runs |

## Evaluation — backtest

`backtest.py` replays the same strategy day by day over ~9 months of history
for RELIANCE.NS, TCS.NS and INFY.NS, with no lookahead, and reports strategy
return vs buy-and-hold, trade count, win rate and max drawdown.

Real results from 29 Dec 2026 (full output in `RUN_LOG.md`):

| Symbol | Strategy | Buy-and-hold | Trades | Win rate | Max DD (strategy / B&H) |
|---|---|---|---|---|---|
| RELIANCE.NS | −4.85% | −12.17% | 10 | 0.0% | 4.85% / 20.88% |
| TCS.NS | −1.79% | +0.24% | 5 | 0.0% | 3.59% / 24.05% |
| INFY.NS | −4.13% | −14.71% | 5 | 50.0% | 4.55% / 26.81% |

Overall: **PASS** on the harness's own criteria (all symbols completed, trades
happened, strategy drawdown < buy-and-hold drawdown on all three symbols).
Read honestly: the strategy **lost money on all three symbols** in this
down-trending period — it lost *less* than buy-and-hold on two of them and
cut drawdowns sharply, but it did not make money. It is a risk-control demo,
not a profitable strategy.

## Known limitations (read before claiming anything about this project)

- **Heuristic strategy, no learning.** The planner is rule-based (SMA
  crossover + RSI). There is no LLM and no model training; "reasoning" is
  explicit if/then logic.
- **No live execution.** Paper only. No broker integration is planned.
- **Free data, no guarantees.** Prices come from Yahoo Finance's public
  chart endpoint, which can rate-limit or change; there is no data-quality
  validation beyond a minimum bar count.
- **Backtest is simplified.** No transaction costs, taxes or slippage; trades
  execute at the daily close; only three symbols and one ~9-month window
  were tested. Results do not generalise.
- **Memory is keyword/JSON, not vector search.** Recall matches symbols
  exactly; there is no semantic retrieval.
- **Not financial advice.** This is a learning project. Do not trade real
  money based on it.

## Author

Joffin Koshy — B.Tech Mechanical, IIT Guwahati. Python, RAG/LLMs, PyTorch.
Built as a demonstrable agent project: planner loop, tool use, persistent
state/memory, and an evaluation harness.

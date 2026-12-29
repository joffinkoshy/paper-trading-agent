# RUN_LOG_LLM — LLM reasoner verification (real terminal output)

29 Dec 2026, ~23:19 IST. Environment for every run below: `GEMINI_API_KEY`
unset, no Ollama server on `localhost:11434` (verified with
`curl http://localhost:11434/api/tags` → connection refused). No API key
exists anywhere in this repo; no key was used in any run. Each run was a
real `python agent.py run --mode intraday --symbols TCS.NS` against live
Yahoo price data (TCS.NS @ Rs 2470.70). No paper trades were placed in any
of them (all HOLD).

## (a) Default run — no key, no Ollama → rule-based, exit 0

```
$ env -u GEMINI_API_KEY python3 agent.py run --mode intraday --symbols TCS.NS
run 6: pass — intraday run on TCS.NS
steps: 2 | paper trades: 0
  step 1 [perceive_portfolio] perceived
  step 2 [symbol_cycle:TCS.NS] evaluated: HOLD — orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50)
      reason: reasoner: rule-based
      reason: regime: trend (ADX14 34.378627253890706, trend downtrend)
      reason: setup: orb+vwap_pullback -> signal HOLD (orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50))
      reason: lesson check: 0 applicable lesson(s) recalled; critique: no known-error match
      reason: decision: HOLD — orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50)
reflection: Run 6 passed its goal criteria: 1/1 symbol(s) evaluated, 0 paper trade(s), no stop condition fired. Goal: 'intraday run on TCS.NS'.
```

Exit code 0. Journal "run started" line (from `agent.db`, journal id 40,
23:19:29 IST):

```
run 6 started: goal 'intraday run on TCS.NS' | sub-tasks: perceive_portfolio, symbol_cycle:TCS.NS, evaluate_run | max_steps=12, budget=300s (reasoner: rule-based)
```

## (b) `--reasoner mock` — mock decision path, logged as mock, exit 0

```
$ env -u GEMINI_API_KEY python3 agent.py run --mode intraday --symbols TCS.NS --reasoner mock
run 7: pass — intraday run on TCS.NS
steps: 2 | paper trades: 0
  step 1 [perceive_portfolio] perceived
  step 2 [symbol_cycle:TCS.NS] evaluated: HOLD — orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50)
      reason: reasoner: mock
      reason: mock LLM: prompt received and parsed
      reason: mock LLM: no signal strong enough to trade (canned)
      reason: decision: HOLD — mock LLM: canned response for plumbing test — no trade
reflection: Run 7 passed its goal criteria: 1/1 symbol(s) evaluated, 0 paper trade(s), no stop condition fired. Goal: 'intraday run on TCS.NS'.
```

Exit code 0. Journal "run started" line (id 44, 23:19:33 IST):

```
run 7 started: goal 'intraday run on TCS.NS' | sub-tasks: perceive_portfolio, symbol_cycle:TCS.NS, evaluate_run | max_steps=12, budget=300s (reasoner: mock)
```

## (c) `--reasoner gemini` with NO key — falls back to rule-based, exit 0, no API call

```
$ env -u GEMINI_API_KEY python3 agent.py run --mode intraday --symbols TCS.NS --reasoner gemini
reasoner: rule-based (fallback: GEMINI_API_KEY not set — no API call made)
run 8: pass — intraday run on TCS.NS
steps: 2 | paper trades: 0
  step 1 [perceive_portfolio] perceived
  step 2 [symbol_cycle:TCS.NS] evaluated: HOLD — orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50)
      reason: reasoner: rule-based (fallback: GEMINI_API_KEY not set — no API call made)
      reason: regime: trend (ADX14 34.378627253890706, trend downtrend)
      reason: setup: orb+vwap_pullback -> signal HOLD (orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50))
      reason: lesson check: 0 applicable lesson(s) recalled; critique: no known-error match
      reason: decision: HOLD — orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50)
reflection: Run 8 passed its goal criteria: 1/1 symbol(s) evaluated, 0 paper trade(s), no stop condition fired. Goal: 'intraday run on TCS.NS'.
```

Exit code 0. No request to `generativelanguage.googleapis.com` was made:
`select_reasoner("gemini")` checks the env var first and returns the
rule-based reasoner without touching the network. Journal "run started"
line (id 48, 23:19:36 IST):

```
run 8 started: goal 'intraday run on TCS.NS' | sub-tasks: perceive_portfolio, symbol_cycle:TCS.NS, evaluate_run | max_steps=12, budget=300s (reasoner: rule-based (fallback: GEMINI_API_KEY not set — no API call made))
```

## (d) `--reasoner ollama` with no server — falls back to rule-based, exit 0, no model call

```
$ env -u GEMINI_API_KEY python3 agent.py run --mode intraday --symbols TCS.NS --reasoner ollama
reasoner: rule-based (fallback: Ollama not reachable at http://localhost:11434 — no API call made)
run 9: pass — intraday run on TCS.NS
steps: 2 | paper trades: 0
  step 1 [perceive_portfolio] perceived
  step 2 [symbol_cycle:TCS.NS] evaluated: HOLD — orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50)
      reason: reasoner: rule-based (fallback: Ollama not reachable at http://localhost:11434 — no API call made)
      reason: regime: trend (ADX14 34.378627253890706, trend downtrend)
      reason: setup: orb+vwap_pullback -> signal HOLD (orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50))
      reason: lesson check: 0 applicable lesson(s) recalled; critique: no known-error match
      reason: decision: HOLD — orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50)
reflection: Run 9 passed its goal criteria: 1/1 symbol(s) evaluated, 0 paper trade(s), no stop condition fired. Goal: 'intraday run on TCS.NS'.
```

Exit code 0. Only a 2-second `GET /api/tags` reachability probe was made;
no generation request was sent. Journal "run started" line (id 52,
23:19:37 IST):

```
run 9 started: goal 'intraday run on TCS.NS' | sub-tasks: perceive_portfolio, symbol_cycle:TCS.NS, evaluate_run | max_steps=12, budget=300s (reasoner: rule-based (fallback: Ollama not reachable at http://localhost:11434 — no API call made))
```

## Unit checks (same session, no network beyond the Ollama probe)

Selection matrix with no key and no Ollama:

```
'auto'     -> RuleBasedReasoner    'rule-based'
'rule'     -> RuleBasedReasoner    'rule-based'
'gemini'   -> RuleBasedReasoner    'rule-based (fallback: GEMINI_API_KEY not set — no API call made)'
'ollama'   -> RuleBasedReasoner    'rule-based (fallback: Ollama not reachable at http://localhost:11434 — no API call made)'
'mock'     -> MockReasoner         'mock'
unknown reasoner 'bogus' — using rule-based
'bogus'    -> RuleBasedReasoner    'rule-based'
```

Safety vetoes (in-process, `_safe_decision`):

```
veto BUY-> HOLD | trace[0:2]: ['reasoner: gemini-test', 'safety veto: rule-based check refused this BUY (critique match or risk block) — HOLD stands']
exit HOLD-> SELL
malformed -> HOLD fell_back: True
```

i.e. an LLM BUY vetoed by a critique match stays HOLD; an LLM HOLD with an
exit reason still becomes SELL; an unparseable reply falls back to the
rule-based decision. A grep for key-like patterns (`AIza...`, `sk-...`)
over `llm_reasoner.py`, `planner.py`, `agent.py`, `README.md` found nothing.

## Not verified (no key, no server in this environment)

- A real Gemini call (`--reasoner gemini` with a valid `GEMINI_API_KEY`)
  and a real Ollama call (`--reasoner ollama` with a server running
  `llama3.1:8b`) have NOT been exercised end-to-end. The code paths exist
  and the prompt/parse/safety layers around them are the ones tested
  above via mock and the veto checks, but a live model reply has not been
  seen. To verify: set the key (env var only) and re-run (c), or start
  Ollama and re-run (d) — both should then show `reasoner: gemini` /
  `reasoner: ollama` in the trace instead of the fallback line.

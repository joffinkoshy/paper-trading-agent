# RUN_LOG_DISC_W1 — Groq reasoner (workstream 1)

Date: 2026-12-30 (IST). Scope: add `GroqReasoner` to `llm_reasoner.py`
only. No live Groq key was used anywhere in this workstream; verification
is stubbed-`urlopen` unit tests plus end-to-end runs that fall back to
rules. No `.env` file was created; the key is read only from the
`GROQ_API_KEY` environment variable at runtime.

## What changed (llm_reasoner.py only)

- `GroqReasoner` — Groq OpenAI-compatible endpoint
  `https://api.groq.com/openai/v1/chat/completions`, stdlib `urllib`
  only, no new dependency. Default model `openai/gpt-oss-120b`;
  on any HTTP / model error it retries ONCE with `openai/gpt-oss-20b`,
  then falls back to rules. Reuses `build_prompt` / `_extract_json` /
  `_safe_decision` / `_fallback_result` exactly like `GeminiReasoner`.
  Trace records `groq model <name>`, `groq tokens prompt=.. completion=..
  total=..` (from the response `usage` block when present) and
  `groq latency ..s`. The key / Authorization header are never logged.
- `select_reasoner` — new `"groq"` preference (falls back to rules with
  `rule-based (fallback: GROQ_API_KEY not set — no API call made)` when
  the key is unset); `"auto"` now prefers groq when `GROQ_API_KEY` is
  set, else gemini, else ollama, else rules.
- `llm_complete(prompt, max_tokens=512, temperature=0.0)` — generic
  free-text completion for other modules (paper researcher, reflection):
  same backend preference (groq first if key set), returns raw text or
  `None` on any failure, never raises, never logs secrets.
- `agent.py` was NOT edited (coordinator merges CLI changes centrally);
  the exact patch is in the workstream report.

## 1. Stubbed unit tests (no live key, no network)

Test script: `/tmp/test_groq_reasoner.py` (temp only, not in the repo).
It monkeypatches `urllib.request.urlopen`, uses the fake placeholder key
`test-key-not-real` (not a real credential), and asserts: correct
endpoint URL, `Authorization: Bearer` header present (value never
printed), request body shape (model, system+user messages, temperature
0, `response_format: {"type": "json_object"}`), token/latency logging
in the trace, fallback-model retry on a simulated model error, graceful
rule fallback when `GROQ_API_KEY` is unset, and that
`select_reasoner('groq')` without the key returns rule-based.

```
$ python3 /tmp/test_groq_reasoner.py
PASS: happy path: endpoint/auth/body/trace
PASS: fallback-model retry on model error
PASS: both models fail -> rule fallback
PASS: no key: groq -> rule fallback, llm_complete -> None
PASS: select_reasoner groq/auto preference
PASS: llm_complete groq happy path + failure -> None
ALL GROQ STUB TESTS PASSED
EXIT=0
```

## 2. End-to-end: --reasoner mock (exit 0)

```
$ env -u GROQ_API_KEY -u GEMINI_API_KEY python3 agent.py run --mode intraday --symbols TCS.NS --reasoner mock
run 21: pass — intraday run on TCS.NS
steps: 2 | paper trades: 0
  step 1 [perceive_portfolio] perceived
  step 2 [symbol_cycle:TCS.NS] evaluated: HOLD — orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50)
      reason: reasoner: mock
      reason: mock LLM: prompt received and parsed
      reason: mock LLM: no signal strong enough to trade (canned)
      reason: decision: HOLD — mock LLM: canned response for plumbing test — no trade
reflection: Run 21 passed its goal criteria: 1/1 symbol(s) evaluated, 0 paper trade(s), no stop condition fired. Goal: 'intraday run on TCS.NS'.
EXIT=0
```

## 3. End-to-end: groq preference with no key -> rule fallback (exit 0)

`--reasoner groq` is not yet a valid CLI choice (agent.py patch pending
with the coordinator), so the groq path was exercised end-to-end via the
`AGENT_REASONER=groq` env var, which `planner.run_goal` resolves through
the same `select_reasoner`:

```
$ env -u GROQ_API_KEY -u GEMINI_API_KEY AGENT_REASONER=groq python3 agent.py run --mode intraday --symbols TCS.NS
run 22: pass — intraday run on TCS.NS
steps: 2 | paper trades: 0
  step 1 [perceive_portfolio] perceived
  step 2 [symbol_cycle:TCS.NS] evaluated: HOLD — orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50)
      reason: reasoner: rule-based
      reason: regime: trend (ADX14 34.378627253890706, trend downtrend)
      reason: setup: orb+vwap_pullback -> signal HOLD (orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50))
      reason: lesson check: 5 applicable lesson(s) recalled; critique: no known-error match
      reason: decision: HOLD — orb: ORB window closed (last bar 15:30, no entries after 11:00); vwap_pullback: no uptrend (price must be above VWAP and EMA20 above EMA50)
reflection: Run 22 passed its goal criteria: 1/1 symbol(s) evaluated, 0 paper trade(s), no stop condition fired. Goal: 'intraday run on TCS.NS'.
EXIT=0
```

Journal "run started" line for run 23 (repeat of the same command):
`run 23 started: goal 'intraday run on TCS.NS' | ... | max_steps=12, budget=300s (reasoner: rule-based)`

## 4. --reasoner groq before the CLI patch (expected failure, not a code bug)

```
$ env -u GROQ_API_KEY python3 agent.py run --mode intraday --symbols TCS.NS --reasoner groq
usage: agent.py run [-h] [--mode {intraday,value}] [--symbols SYMBOLS]
                    [--reasoner {auto,rule,gemini,ollama,mock}]
agent.py run: error: argument --reasoner: invalid choice: 'groq' (choose from 'auto', 'rule', 'gemini', 'ollama', 'mock')
EXIT=2
```

This is argparse rejecting the not-yet-wired choice; it disappears once
the coordinator applies the agent.py patch (see report). The groq
selection/fallback logic itself is proven by §1 and §3 above.

## Remaining limitations

- A live Groq call has NOT been exercised in this environment (no live
  key here by design); the parent verifies the live call separately.
- `--reasoner groq` on the CLI needs the coordinator's agent.py patch.
- `llm_complete`'s Groq path uses the primary model only (no fallback
  retry); it returns `None` on failure, which is the specified contract.
- Token usage lines show `?` for any field the response omits.

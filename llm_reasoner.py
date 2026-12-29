"""Optional LLM reasoners for the planner (planner.py ``Reasoner`` seam).

PAPER TRADING ONLY. These reasoners only *decide* BUY/SELL/HOLD for the
paper portfolio; they never place a real order, never touch a broker and
never spend money. The LLM is STRICTLY OPTIONAL:

  * with no ``GEMINI_API_KEY`` and no local Ollama server, the planner
    runs exactly as before on ``RuleBasedReasoner`` — no API call is made;
  * an LLM answer is only ever advisory: it is parsed defensively, and
    any malformed, missing or unsafe response falls back to the
    rule-based decision (never crash a run, never invent a trade);
  * the rule-based safety vetoes always win: an exit (stop-loss /
    square-off) always forces SELL, and a BUY the rules veto (critique
    matched a known past error, or the risk check blocked it) stays HOLD
    no matter what the model says.

Backends (all stdlib-only, no new dependency):

  * ``GeminiReasoner`` — Google Gemini via REST
    (generativelanguage.googleapis.com), free-tier model
    ``gemini-2.0-flash``. The API key comes ONLY from the ``GEMINI_API_KEY``
    environment variable; it is never hardcoded and never written anywhere.
  * ``OllamaReasoner`` — a local Ollama server
    (http://localhost:11434, model ``llama3.1:8b``). No key, no cloud.
  * ``MockReasoner`` — a canned valid decision, used ONLY to verify the
    LLM plumbing (prompt -> parse -> safety check -> trace) with no key
    and no server.

``select_reasoner(preference)`` resolves "auto" | "rule" | "gemini" |
"ollama" | "mock" (or the ``AGENT_REASONER`` env var) to
``(reasoner, name)``. It never raises: when the requested backend is
unavailable it returns ``RuleBasedReasoner`` with a name that says so
(e.g. "rule-based (fallback: GEMINI_API_KEY not set — no API call made)").
"""

import json
import os
import re
import urllib.error
import urllib.request

GEMINI_MODEL = "gemini-2.0-flash"
GEMINI_URL = ("https://generativelanguage.googleapis.com/v1beta/models/"
              f"{GEMINI_MODEL}:generateContent")
OLLAMA_URL = "http://localhost:11434"
OLLAMA_MODEL = "llama3.1:8b"

_VALID_DECISIONS = ("BUY", "SELL", "HOLD")


def _rule_reasoner():
    """Lazy import of the rule-based reasoner (avoids a planner <->
    llm_reasoner import cycle at module load)."""
    from planner import RuleBasedReasoner
    return RuleBasedReasoner()


# ---------------------------------------------------------------------------
# Prompt + defensive parsing (shared by every backend)
# ---------------------------------------------------------------------------

def build_prompt(ctx):
    """Render the reasoning context as a prompt. Includes exactly the
    fields the rule reasoner uses: regime, ADX, strategy, signal, signal
    reason, lessons, critique flags, risk and exit reason."""
    lessons = ctx.get("lessons") or []
    lesson_lines = []
    for les in lessons:
        if isinstance(les, dict):
            lesson_lines.append(
                f"- [{les.get('symbol') or '-'}/{les.get('setup')}] "
                f"{les.get('what_failed')}: {les.get('change')}")
        else:
            lesson_lines.append(f"- {les}")
    flags = ctx.get("critique_flags") or []
    flag_lines = []
    for f in flags:
        if isinstance(f, dict):
            les = f.get("lesson") or {}
            flag_lines.append(
                f"- lesson {les.get('id')}: {les.get('what_failed')} "
                f"(matched: {', '.join(f.get('matched_keywords') or [])})")
        else:
            flag_lines.append(f"- {f}")
    risk = ctx.get("risk") or {}
    limits = (risk.get("limits") or {}) if isinstance(risk, dict) else {}
    prompt = (
        "You are the reasoning step of a PAPER-TRADING agent (simulated "
        "money only, no real orders). Decide BUY, SELL or HOLD for one "
        "stock, using only the context below. Do not invent prices, data "
        "or facts not given here.\n\n"
        f"Symbol: {ctx.get('symbol', '?')}\n"
        f"Strategy: {ctx.get('strategy', '?')}\n"
        f"Signal from the strategy: {ctx.get('signal', 'HOLD')} "
        f"({ctx.get('signal_reason', '')})\n"
        f"Regime: {ctx.get('regime', 'unknown')} "
        f"(ADX14 {ctx.get('adx14', 'n/a')}, trend "
        f"{ctx.get('trend', 'unknown')})\n"
        f"Exit reason (stop-loss / square-off, if any): "
        f"{ctx.get('exit_reason') or 'none'}\n"
        f"Lessons recalled ({len(lessons)}):\n"
        + ("\n".join(lesson_lines) if lesson_lines else "- none")
        + "\n"
        f"Critique flags — known past errors matched ({len(flags)}):\n"
        + ("\n".join(flag_lines) if flag_lines else "- none")
        + "\n"
        "Risk check for a BUY: "
        f"allowed={risk.get('allowed')}, qty={risk.get('qty', 0)}, "
        f"limits_ok={limits.get('ok')}, "
        f"limits_reason={limits.get('reason') or '-'}\n\n"
        "Hard rules — these override anything else:\n"
        "1. If an exit reason is given, decide SELL.\n"
        "2. Never decide BUY when critique flags are non-empty.\n"
        "3. Never decide BUY when the risk check says allowed=false.\n"
        "4. Otherwise you may agree with the strategy signal or HOLD.\n\n"
        "Reply with STRICT JSON only, no other text:\n"
        '{"decision": "BUY" | "SELL" | "HOLD", '
        '"rationale": "<one sentence>", '
        '"trace": ["<short reasoning line>", ...]}'
    )
    return prompt


def _extract_json(text):
    """Parse a strict-JSON LLM reply defensively. Returns a dict or None:
    direct parse first, then the first {...} block, otherwise None."""
    if not text or not isinstance(text, str):
        return None
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except (json.JSONDecodeError, ValueError):
        pass
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return parsed
        except (json.JSONDecodeError, ValueError):
            return None
    return None


def _safe_decision(parsed, ctx, backend_name):
    """Turn a parsed LLM reply into a ``reason()`` result, enforcing the
    rule-based safety vetoes. Returns (result_dict, fell_back: bool)."""
    rule = _rule_reasoner().reason(ctx)
    trace = [f"reasoner: {backend_name}"]
    if not parsed:
        trace.append("LLM reply unparseable — fell back to rule-based decision")
        trace.extend(rule["trace"])
        trace.append(f"decision: {rule['decision']} — {rule['rationale']}")
        return {"trace": trace, "decision": rule["decision"],
                "rationale": rule["rationale"]}, True

    decision = str(parsed.get("decision", "")).strip().upper()
    rationale = str(parsed.get("rationale", "")).strip() or "no rationale given"
    llm_trace = parsed.get("trace") or []
    if not isinstance(llm_trace, list):
        llm_trace = [str(llm_trace)]
    llm_trace = [str(line) for line in llm_trace if str(line).strip()]

    if decision not in _VALID_DECISIONS:
        trace.append(f"LLM decision {decision!r} invalid — fell back to "
                     "rule-based decision")
        trace.extend(rule["trace"])
        trace.append(f"decision: {rule['decision']} — {rule['rationale']}")
        return {"trace": trace, "decision": rule["decision"],
                "rationale": rule["rationale"]}, True

    # Safety vetoes (the rule decision encodes them): an exit always wins,
    # and a vetoed BUY stays HOLD whatever the model says.
    if ctx.get("exit_reason") and rule["decision"] == "SELL":
        if decision != "SELL":
            trace.append("safety veto: exit reason present — SELL stands "
                         "over the LLM decision")
            decision = "SELL"
            rationale = rule["rationale"]
    elif decision == "BUY" and rule["decision"] == "HOLD":
        trace.append("safety veto: rule-based check refused this BUY "
                     "(critique match or risk block) — HOLD stands")
        decision = "HOLD"
        rationale = rule["rationale"]

    trace.extend(llm_trace)
    trace.append(f"decision: {decision} — {rationale}")
    return {"trace": trace, "decision": decision,
            "rationale": rationale}, False


def _fallback_result(ctx, backend_name, why):
    """A rule-based result labelled with the backend that failed."""
    rule = _rule_reasoner().reason(ctx)
    trace = [f"reasoner: {backend_name}",
             f"LLM unavailable ({why}) — fell back to rule-based decision"]
    trace.extend(rule["trace"])
    trace.append(f"decision: {rule['decision']} — {rule['rationale']}")
    return {"trace": trace, "decision": rule["decision"],
            "rationale": rule["rationale"]}


# ---------------------------------------------------------------------------
# Backends
# ---------------------------------------------------------------------------

class GeminiReasoner:
    """Google Gemini (free tier) via REST. Key from ``GEMINI_API_KEY``
    only — never hardcoded, never logged, never written to disk."""

    name = "gemini"

    def __init__(self, api_key=None, model=GEMINI_MODEL):
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY")
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY is not set")
        self.model = model
        self.url = (f"https://generativelanguage.googleapis.com/v1beta/"
                    f"models/{model}:generateContent")

    def reason(self, ctx):
        prompt = build_prompt(ctx)
        body = json.dumps({
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json",
                                 "temperature": 0.0, "maxOutputTokens": 512},
        }).encode("utf-8")
        try:
            req = urllib.request.Request(
                self.url + "?key=" + self.api_key, data=body,
                headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            candidates = payload.get("candidates") or []
            if not candidates:
                return _fallback_result(
                    ctx, self.name,
                    "Gemini returned no candidates (prompt may have been blocked)")
            parts = (candidates[0].get("content") or {}).get("parts") or []
            text = "".join(p.get("text", "") for p in parts)
            result, _ = _safe_decision(_extract_json(text), ctx, self.name)
            return result
        except Exception as exc:  # network / HTTP / parse — never crash a run
            return _fallback_result(ctx, self.name, f"Gemini call failed: {exc}")


class OllamaReasoner:
    """Local Ollama server (http://localhost:11434). No key, no cloud."""

    name = "ollama"

    def __init__(self, base_url=OLLAMA_URL, model=OLLAMA_MODEL):
        self.base_url = base_url.rstrip("/")
        self.model = model

    def reason(self, ctx):
        body = json.dumps({
            "model": self.model, "prompt": build_prompt(ctx),
            "format": "json", "stream": False,
            "options": {"temperature": 0},
        }).encode("utf-8")
        try:
            req = urllib.request.Request(
                self.base_url + "/api/generate", data=body,
                headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=60) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            result, _ = _safe_decision(
                _extract_json(payload.get("response", "")), ctx, self.name)
            return result
        except Exception as exc:  # server down / model missing — fall back
            return _fallback_result(ctx, self.name, f"Ollama call failed: {exc}")


class MockReasoner:
    """Canned valid decision, for verifying the LLM plumbing (prompt ->
    parse -> safety check -> trace) with no key and no server. NOT a real
    model: it always returns the same canned HOLD."""

    name = "mock"

    # A fixed canned reply, parsed through the same defensive path as a
    # real LLM response so the plumbing is genuinely exercised.
    CANNED_REPLY = json.dumps({
        "decision": "HOLD",
        "rationale": "mock LLM: canned response for plumbing test — no trade",
        "trace": ["mock LLM: prompt received and parsed",
                  "mock LLM: no signal strong enough to trade (canned)"],
    })

    def reason(self, ctx):
        result, _ = _safe_decision(
            _extract_json(self.CANNED_REPLY), ctx, self.name)
        return result


# ---------------------------------------------------------------------------
# Selection — never raises, never calls an API to decide
# ---------------------------------------------------------------------------

def ollama_reachable(base_url=OLLAMA_URL, timeout=2):
    """True if a local Ollama server answers /api/tags. No model call."""
    try:
        req = urllib.request.Request(base_url.rstrip("/") + "/api/tags",
                                     method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def select_reasoner(preference=None):
    """Resolve a preference to ``(reasoner, name)``. Preference values:
    "auto" | "rule" | "gemini" | "ollama" | "mock" (default "auto", or the
    ``AGENT_REASONER`` env var). Never raises and never calls a paid API:
    a requested backend that is unavailable falls back to the rule-based
    reasoner, and the returned name says so plainly."""
    try:
        pref = str(preference or os.environ.get("AGENT_REASONER")
                   or "auto").strip().lower()
        if pref == "rule":
            return _rule_reasoner(), "rule-based"
        if pref == "mock":
            return MockReasoner(), "mock"
        if pref == "gemini":
            if os.environ.get("GEMINI_API_KEY"):
                return GeminiReasoner(), "gemini"
            return (_rule_reasoner(),
                    "rule-based (fallback: GEMINI_API_KEY not set — "
                    "no API call made)")
        if pref == "ollama":
            if ollama_reachable():
                return OllamaReasoner(), "ollama"
            return (_rule_reasoner(),
                    "rule-based (fallback: Ollama not reachable at "
                    "http://localhost:11434 — no API call made)")
        # "auto" (and anything unrecognised): Gemini if a key is set,
        # else Ollama if it answers, else the rules — exactly as before.
        if pref != "auto":
            print(f"unknown reasoner {pref!r} — using rule-based")
        if os.environ.get("GEMINI_API_KEY"):
            return GeminiReasoner(), "gemini"
        if ollama_reachable():
            return OllamaReasoner(), "ollama"
        return _rule_reasoner(), "rule-based"
    except Exception as exc:  # selection must never break a run
        print(f"reasoner selection failed ({exc}) — using rule-based")
        return _rule_reasoner(), "rule-based"

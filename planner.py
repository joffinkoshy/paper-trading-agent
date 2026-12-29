"""Planner — the Perceive -> Plan -> Act -> Observe loop (ARCHITECTURE.md s.3).

PAPER TRADING ONLY. Simulated cash, no broker, no real orders, no login.

Reasoning is RULE-BASED by default, not an LLM: there is no model call,
no paid key and no network call made for reasoning. Every decision is
produced by deterministic rules over fetched market data, indicator
values, the risk engine and the lesson log, and every step records an
explicit reasoning trace (regime, setup, signal, risk, lesson check) in
the journal and in the ``episodes`` table. The ``Reasoner`` interface
below is the seam an LLM plugs into: ``llm_reasoner.py`` provides
optional Gemini / Ollama / mock reasoners behind the same
``reason(ctx) -> dict`` shape, selected with ``run_goal(..., 
reasoner_name=...)`` or the ``AGENT_REASONER`` env var
(auto|rule|gemini|ollama|mock). With no key and no Ollama server the
planner falls back to the rules and runs exactly as before; an LLM
answer is advisory only — malformed or unsafe replies fall back to the
rule-based decision and the rule safety vetoes (exit first, vetoed BUY
stays HOLD) always win. The loop, the tools and the stopping conditions
stay unchanged either way.

Loop (ARCHITECTURE.md s.3):

    goal -> decompose into sub-tasks (logged)
    loop (max_steps=12, wall-clock budget, no-progress detection):
      1. perceive: re-read ground truth (portfolio from DB, market via tools)
      2. recall:   lessons + episodes for this symbol/setup (memory.py)
      3. reason:   explicit trace (logged) — regime, setup, risk, lesson check
      4. critique: pre-execution check against the mistake log; revise or stop
      5. act:      ONE state-changing tool call through the registry
      6. checkpoint: persist the step to the episodes table
    on exit: evaluate (pass/fail vs goal criteria), reflect (Reflexion-style
    verbal critique on failure), write lessons (learning.review_run),
    journal the run.

Failure classes (s.3): transient failures retry <= 2 with backoff;
permanent failures (bad tool name, bad args, missing scope) are surfaced
and never blind-retried; no-progress (the same failing call 3x) triggers
exactly one reflection and then the run stops with a handoff packet in
the journal.

Goal shape — ``run_goal(goal)`` accepts:
  * a dict: {"mode": "intraday" | "value", "symbols": [...],
             "budget_seconds": int, "max_steps": int}
  * a string: e.g. "intraday TCS.NS" / "value mode on RELIANCE.NS, TCS.NS"
    (mode defaults to "intraday"; symbols default to the watchlist)

Modes never share positions: an intraday run uses a Portfolio in
"intraday" mode and only the orb / vwap_pullback strategies; a value run
uses a Portfolio in "delivery" mode and only graham_value (plus the 8%
stop-loss exit on existing holdings). All orders go through
``tools.call_tool("place_paper_order", ...)`` — never a direct buy.

Public contract (ARCHITECTURE.md s.1): ``run_goal(goal) -> RunReport``.
``propose_plan(goal, ...)`` is the plan-only path the multi-agent
graph's trader node uses: same evaluation + sizing, no trades placed.
"""

import argparse
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

import db
import journal
import learning
import memory
import strategies
import tools
from indicators import latest_indicators

try:
    import risk
except ImportError:  # pragma: no cover - risk.py ships in the same folder
    risk = None

try:
    import llm_reasoner
except ImportError:  # pragma: no cover - llm_reasoner.py ships here too
    llm_reasoner = None

try:
    from portfolio import Portfolio
except ImportError as exc:  # pragma: no cover
    Portfolio = None
    _PORTFOLIO_IMPORT_ERROR = exc
else:
    _PORTFOLIO_IMPORT_ERROR = None

_TZ = ZoneInfo("Asia/Kolkata")
DEFAULT_SYMBOLS = ["RELIANCE.NS", "TCS.NS", "INFY.NS"]
MAX_STEPS = 12
DEFAULT_BUDGET_SECONDS = 300
MAX_RETRIES = 2                 # transient retries after the first attempt
NO_PROGRESS_LIMIT = 3           # same failing call 3x -> reflect once, stop
VALUE_STOP_FRACTION = 0.08      # value mode: sell if 8% below average cost

# Scopes the planner is granted (least privilege for this loop).
PLANNER_SCOPES = frozenset({
    "read:market", "read:portfolio", "write:portfolio", "read:screener",
    "read:risk", "write:journal", "read:memory", "write:memory",
})


def _now():
    """Current time as Asia/Kolkata ISO text, matching db.py's convention."""
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


# --- short setups (intraday only) ---------------------------------------------
#
# strategies.py is not edited: an intraday SELL means "exit a long", and
# the ORB downside break is reported as HOLD with the range in extra
# ("downside ORB break below ... — short setup, not traded"). This helper
# reads that signal as-is and derives the short bracket from it: a SELL
# action with a stop above the entry and a target below it is used
# directly; a breakdown reason uses the range's opposite end as the stop
# (or_high) and a 1.5R target below the entry — the mirror of the long
# ORB bracket. Value/delivery mode never returns a setup.

_SHORT_BREAKDOWN_MARKERS = ("downside", "break below", "short setup",
                            "below range", "below the range")


def _short_setup(ev):
    """{"stop", "target", "reason"} for an intraday short entry from the
    strategy evaluation dict, or None when there is no short setup."""
    if ev.get("price") is None:
        return None
    if (ev.get("strategy") or "") not in ("orb", "vwap_pullback"):
        return None
    price = float(ev["price"])
    if ev.get("signal") == "SELL":
        stop, target = ev.get("stop"), ev.get("target")
        if (stop is not None and target is not None
                and float(stop) > price and float(target) < price):
            return {"stop": float(stop), "target": float(target),
                    "reason": ev.get("signal_reason") or "SELL signal"}
        return None
    reason = str(ev.get("signal_reason") or "")
    if not any(m in reason.lower() for m in _SHORT_BREAKDOWN_MARKERS):
        return None
    extra = ev.get("extra") or {}
    or_high, or_low = extra.get("or_high"), extra.get("or_low")
    if or_high is None or or_low is None:
        return None
    stop = float(or_high)
    if stop <= price:
        return None
    risk_dist = stop - price
    return {"stop": round(stop, 2),
            "target": round(price - 1.5 * risk_dist, 2),
            "reason": reason}


# ---------------------------------------------------------------------------
# Reasoner interface (rule-based today; an LLM plugs in here later)
# ---------------------------------------------------------------------------

class Reasoner:
    """Interface for the reasoning step. ``reason(ctx)`` returns a dict
    with at least ``trace`` (list of human-readable reasoning lines),
    ``decision`` ("BUY" | "SELL" | "SHORT" | "HOLD") and ``rationale``
    (one line). "SHORT" is an intraday short entry (planner only; the
    live loop never shorts in value mode). Any future LLM reasoner must
    return the same shape so the loop, the tools and the stopping
    conditions need no change."""

    def reason(self, ctx):
        raise NotImplementedError


class RuleBasedReasoner(Reasoner):
    """Deterministic rule-based reasoner. No LLM, no model call, no key.

    Decision rule, in order:
      1. an exit (stop-loss / square-off) always wins — protect capital;
      2. a BUY signal is refused when the critique flagged a known past
         error, or when the risk check blocks it;
      3. a SHORT setup (intraday only) is refused on the same grounds —
         critique match or a blocked risk check — and otherwise stands;
      4. otherwise the strategy signal stands (BUY / SELL / HOLD).
    The trace states regime, setup, signal, risk and lesson check so the
    decision is auditable from the journal alone.
    """

    def reason(self, ctx):
        trace = []
        trace.append(
            f"regime: {ctx.get('regime', 'unknown')} "
            f"(ADX14 {ctx.get('adx14', 'n/a')}, trend "
            f"{ctx.get('trend', 'unknown')})")
        trace.append(
            f"setup: {ctx.get('strategy', '?')} -> signal "
            f"{ctx.get('signal', 'HOLD')} ({ctx.get('signal_reason', '')})")
        short_setup = ctx.get("short_setup") or {}
        if short_setup:
            trace.append(
                f"short setup: stop {short_setup.get('stop')} target "
                f"{short_setup.get('target')} "
                f"({short_setup.get('reason', '')})")
        lessons = ctx.get("lessons") or []
        trace.append(
            f"lesson check: {len(lessons)} applicable lesson(s) recalled"
            + (f"; critique flagged {len(ctx.get('critique_flags') or [])} "
               f"known-error match(es)" if ctx.get("critique_flags") else
               "; critique: no known-error match"))
        risk_info = ctx.get("risk") or {}
        if risk_info:
            trace.append(
                f"risk: qty {risk_info.get('qty', 0)}, sizing "
                f"{risk_info.get('sizing', 'fixed-fractional')}, limits "
                f"{'ok' if (risk_info.get('limits') or {}).get('ok') else 'BLOCKED'}"
                + (f" ({(risk_info.get('limits') or {}).get('reason')})"
                   if not (risk_info.get('limits') or {}).get("ok") else ""))
        if ctx.get("exit_reason"):
            decision = "SELL"
            rationale = f"exit first: {ctx['exit_reason']}"
        elif short_setup and ctx.get("critique_flags"):
            decision = "HOLD"
            rationale = ("SHORT signal revised to HOLD: critique matched a "
                         "known past error — do not repeat it unchanged")
        elif short_setup and risk_info and not (risk_info.get("allowed")):
            decision = "HOLD"
            rationale = ("SHORT signal held: risk check blocked it "
                         f"({(risk_info.get('limits') or {}).get('reason', 'no size')})")
        elif short_setup:
            decision = "SHORT"
            rationale = f"short setup: {short_setup.get('reason', '')}"
        elif ctx.get("signal") == "BUY" and ctx.get("critique_flags"):
            decision = "HOLD"
            rationale = ("BUY signal revised to HOLD: critique matched a "
                         "known past error — do not repeat it unchanged")
        elif ctx.get("signal") == "BUY" and risk_info and not (
                risk_info.get("allowed")):
            decision = "HOLD"
            rationale = ("BUY signal held: risk check blocked it "
                         f"({(risk_info.get('limits') or {}).get('reason', 'no size')})")
        else:
            decision = ctx.get("signal", "HOLD")
            rationale = ctx.get("signal_reason", "no signal")
        trace.append(f"decision: {decision} — {rationale}")
        return {"trace": trace, "decision": decision, "rationale": rationale}


# ---------------------------------------------------------------------------
# Run report
# ---------------------------------------------------------------------------

@dataclass
class RunReport:
    run_id: int
    goal: str
    mode: str
    symbols: list
    status: str               # "pass" | "fail" | "stopped"
    steps: list = field(default_factory=list)
    trades: list = field(default_factory=list)
    reflection: str = ""
    lessons: list = field(default_factory=list)
    handoff: str = ""
    started_ts: str = ""
    ended_ts: str = ""
    summary: dict = field(default_factory=dict)

    def to_dict(self):
        return {
            "run_id": self.run_id, "goal": self.goal, "mode": self.mode,
            "symbols": list(self.symbols), "status": self.status,
            "steps": self.steps, "trades": self.trades,
            "reflection": self.reflection,
            "lessons": self.lessons, "handoff": self.handoff,
            "started_ts": self.started_ts, "ended_ts": self.ended_ts,
            "summary": self.summary,
        }


# ---------------------------------------------------------------------------
# Goal parsing / decomposition
# ---------------------------------------------------------------------------

def _parse_goal(goal):
    """Normalise a dict / string goal to (goal_text, mode, symbols,
    budget_seconds, max_steps). Raises ValueError on a bad mode."""
    budget = DEFAULT_BUDGET_SECONDS
    max_steps = MAX_STEPS
    if isinstance(goal, dict):
        mode = str(goal.get("mode", "intraday")).lower()
        symbols = list(goal.get("symbols") or goal.get("symbol") or [])
        if isinstance(symbols, str):
            symbols = [symbols]
        budget = int(goal.get("budget_seconds", budget))
        max_steps = int(goal.get("max_steps", max_steps))
        goal_text = goal.get("goal") or goal.get("text") or ""
    elif isinstance(goal, str):
        goal_text = goal
        low = goal.lower()
        mode = "value" if "value" in low else "intraday"
        symbols = re.findall(r"[A-Z0-9.^]+\.NS\b", goal)
    else:
        raise TypeError(f"goal must be a dict or str, got {type(goal).__name__}")
    if mode not in ("intraday", "value"):
        raise ValueError(f"mode must be 'intraday' or 'value', got {mode!r}")
    symbols = [s.strip().upper() for s in symbols if s and s.strip()]
    if not symbols:
        symbols = list(DEFAULT_SYMBOLS)
    if not goal_text:
        goal_text = f"{mode} run on {', '.join(symbols)}"
    return goal_text, mode, symbols, budget, max_steps


def _decompose(goal_text, mode, symbols):
    """Goal -> logged sub-tasks (ARCHITECTURE.md s.3)."""
    subtasks = ["perceive_portfolio"]
    subtasks += [f"symbol_cycle:{s}" for s in symbols]
    subtasks.append("evaluate_run")
    return subtasks


# ---------------------------------------------------------------------------
# Planner internals
# ---------------------------------------------------------------------------

class _NoProgressStop(Exception):
    """Same failing call 3x — reflect once, then stop with a handoff."""


class _Planner:
    def __init__(self, goal_text, mode, symbols, budget_seconds, max_steps,
                 reasoner=None, reasoner_name=None, db_path=None):
        self.goal_text = goal_text
        self.mode = mode
        self.symbols = symbols
        self.budget_seconds = budget_seconds
        self.max_steps = max_steps
        self.reasoner = reasoner or RuleBasedReasoner()
        # Name recorded on every step's trace and the run-started journal
        # line (e.g. "rule-based", "gemini", "ollama", "mock", or a
        # "rule-based (fallback: ...)" note when an LLM was unavailable).
        self.reasoner_name = (
            reasoner_name
            or getattr(self.reasoner, "name", None)
            or "rule-based")
        self.db_path = db_path
        self.mem = memory.Memory(db_path)
        self.started_mono = time.monotonic()
        self.started_ts = _now()
        self.steps = []
        self.trades = []
        self.failures = {}          # (tool, symbol) -> failed-attempt count
        self.reflected_no_progress = False
        self.stop_reason = ""
        self.handoff = ""
        self.run_id = None
        self.portfolio = None
        self.portfolio_state = {}
        if Portfolio is None:
            raise RuntimeError(
                f"portfolio.py unavailable: {_PORTFOLIO_IMPORT_ERROR}")
        self.portfolio = Portfolio(
            db_path=db_path, mode="intraday" if mode == "intraday" else "delivery")
        tools.set_portfolio(self.portfolio)

    # -- runs table (insert/update; no helper exists in db.py for runs) ----
    def _open_run(self):
        conn = db.init_db(self.db_path)
        try:
            cur = conn.execute(
                "INSERT INTO runs (started_ts, ended_ts, goal, mode, steps,"
                " status, summary_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (self.started_ts, None, self.goal_text, self.mode, 0,
                 "running", None))
            conn.commit()
            self.run_id = cur.lastrowid
        finally:
            conn.close()

    def _close_run(self, status, summary):
        conn = db.init_db(self.db_path)
        try:
            conn.execute(
                "UPDATE runs SET ended_ts = ?, steps = ?, status = ?,"
                " summary_json = ? WHERE id = ?",
                (_now(), len(self.steps), status,
                 json.dumps(summary, default=str), self.run_id))
            conn.commit()
        finally:
            conn.close()

    # -- budget -----------------------------------------------------------
    def _budget_left(self):
        return self.budget_seconds - (time.monotonic() - self.started_mono)

    # -- tool calls with transient retry + no-progress detection ----------
    def _call(self, name, track="", **kwargs):
        """One tool call through the registry, with transient retry (<=2).

        Permanent errors (unknown tool, bad args, scope) are never
        retried. Every failed attempt counts toward no-progress: the same
        (tool, track) failing 3x raises _NoProgressStop. ``track`` is the
        failure-tracking key (usually the symbol); tool args go in kwargs.
        """
        key = (name, track)
        last_error = ""
        for attempt in range(1, MAX_RETRIES + 2):
            result = tools.call_tool(name, scopes=PLANNER_SCOPES, **kwargs)
            if result.ok:
                return result
            last_error = result.error or "unknown tool error"
            permanent = last_error.startswith(
                ("unknown tool:", "missing required arg", "unknown arg",
                 "scope ", "arg "))
            self.failures[key] = self.failures.get(key, 0) + 1
            if self.failures[key] >= NO_PROGRESS_LIMIT:
                raise _NoProgressStop(
                    f"tool {name!r} for {track or '-'} failed "
                    f"{self.failures[key]}x: {last_error}")
            if permanent:
                return result
            if attempt <= MAX_RETRIES:
                time.sleep(2.0 ** attempt)
        return tools.ToolResult(ok=False, tool=name, error=last_error)

    # -- checkpoint ---------------------------------------------------------
    def _checkpoint(self, step):
        """Persist one step to the episodes table (s.3 step 6)."""
        self.steps.append(step)
        try:
            self.mem.remember_episode(
                run_id=self.run_id, symbol=step.get("symbol", ""),
                goal=self.goal_text, steps=[step],
                outcome=step.get("outcome", ""),
                reflection=step.get("reflection", ""))
        except Exception as exc:  # checkpoint failure must not kill the run
            journal.log("review", step.get("symbol", ""),
                        f"checkpoint failed for step {step.get('n')}: {exc}")

    # -- step 1: perceive ----------------------------------------------------
    def _perceive_portfolio(self):
        result = self._call("get_portfolio")
        if result.ok:
            self.portfolio_state = result.data or {}
            obs = (f"cash Rs {self.portfolio_state.get('cash', 0):,.2f}, "
                   f"holdings {self.portfolio_state.get('holdings') or 'none'}, "
                   f"open trades {len(self.portfolio_state.get('open_trades') or [])}")
        else:
            obs = f"portfolio read failed: {result.error}"
        step = {"n": 1, "subtask": "perceive_portfolio", "symbol": "",
                "perceive": obs, "recall": "", "reason": [],
                "critique": "", "action": "get_portfolio",
                "observation": obs,
                "outcome": "perceived" if result.ok else f"failed: {result.error}"}
        self._checkpoint(step)
        journal.log("review", "", f"run {self.run_id} perceive: {obs}")
        return result.ok

    # -- step 2-5: one symbol cycle -------------------------------------------
    def _evaluate_symbol(self, symbol):
        """Perceive market + reason about one symbol. Returns an eval dict
        (never raises for a bad signal — HOLD with a reason instead)."""
        ev = {"symbol": symbol, "price": None, "signal": "HOLD",
              "signal_reason": "not evaluated", "strategy": "",
              "stop": None, "target": None, "confidence": 0.0,
              "regime": "unknown", "trend": "unknown", "adx14": None,
              "screen": None, "error": ""}
        if self.mode == "intraday":
            ev["strategy"] = "orb+vwap_pullback"
            res = self._call("get_price_history", symbol,
                             symbol=symbol, days=5, interval="5m")
            if not res.ok:
                ev["error"] = res.error
                ev["signal_reason"] = f"price fetch failed: {res.error}"
                return ev
            bars = (res.data or {}).get("bars") or []
            ev["bars"] = len(bars)
            if not bars:
                ev["error"] = "no intraday bars returned"
                ev["signal_reason"] = "no intraday bars returned"
                return ev
            ev["price"] = bars[-1]["close"]
            ind = latest_indicators(bars)
            ev["adx14"] = ind.get("adx14")
            ev["regime"] = ind.get("regime", "unknown")
            ev["trend"] = ind.get("trend", "unknown")
            ctx = {"adx14": ev["adx14"], "symbol": symbol}
            sig = strategies.evaluate("orb", bars, ctx)
            if sig.action == "HOLD":
                sig2 = strategies.evaluate("vwap_pullback", bars, ctx)
                if sig2.action != "HOLD":
                    sig = sig2
                    ev["strategy"] = "vwap_pullback"
                else:
                    ev["signal_reason"] = (f"orb: {sig.reason}; "
                                           f"vwap_pullback: {sig2.reason}")
                    # sig is still the orb signal here; keep its extra
                    # (or_high/or_low) so a downside ORB break stays
                    # detectable as a short setup.
                    ev["extra"] = sig.extra or {}
            if sig.action != "HOLD":
                ev["strategy"] = ("orb" if ev["strategy"] == "orb+vwap_pullback"
                                  else ev["strategy"])
                ev["signal"] = sig.action
                ev["signal_reason"] = sig.reason
                ev["stop"] = sig.stop
                ev["target"] = sig.target
                ev["confidence"] = sig.confidence
                ev["extra"] = sig.extra or {}
            elif not ev["signal_reason"].startswith("orb:"):
                ev["signal_reason"] = sig.reason
                ev["extra"] = sig.extra or {}
            return ev

        # value mode: Graham screen + margin of safety (delivery)
        ev["strategy"] = "graham_value"
        res = self._call("get_price_history", symbol,
                         symbol=symbol, days=120, interval="1d")
        if not res.ok:
            ev["error"] = res.error
            ev["signal_reason"] = f"price fetch failed: {res.error}"
            return ev
        bars = (res.data or {}).get("bars") or []
        ev["bars"] = len(bars)
        if not bars:
            ev["error"] = "no daily bars returned"
            ev["signal_reason"] = "no daily bars returned"
            return ev
        ev["price"] = bars[-1]["close"]
        ind = latest_indicators(bars)
        ev["adx14"] = ind.get("adx14")
        ev["regime"] = ind.get("regime", "unknown")
        ev["trend"] = ind.get("trend", "unknown")
        screen_res = self._call("screen_symbol", symbol, symbol=symbol)
        if screen_res.ok:
            ev["screen"] = screen_res.data
        else:
            ev["screen"] = {"data_source": "data_unavailable",
                            "passed": [], "failed": [], "unavailable": [],
                            "details": {}}
            ev["signal_reason"] = f"screen failed: {screen_res.error}"
        screen = ev["screen"]
        # Trailing EPS proxy (same proxy backtest.py uses): price / trailing P/E.
        pe = (screen.get("details") or {}).get("pe", {}).get("value")
        avg_eps = (ev["price"] / pe) if pe else None
        fundamentals = {"avg_eps_3y": avg_eps, "price": ev["price"],
                        "pe": pe,
                        "pb": (screen.get("details") or {}).get("pb", {}).get("value"),
                        "avg_eps_proxy": True}
        sig = strategies.evaluate(
            "graham_value", bars,
            {"symbol": symbol, "screen": screen, "fundamentals": fundamentals})
        ev["signal"] = sig.action
        ev["signal_reason"] = sig.reason
        ev["stop"] = sig.stop
        ev["target"] = sig.target
        ev["confidence"] = sig.confidence
        ev["intrinsic_value"] = (sig.extra or {}).get("intrinsic_value")
        ev["margin_of_safety"] = (sig.extra or {}).get("margin_of_safety")
        return ev

    def _measured_expectancy(self, strategy_name, symbol):
        """Measured {win_rate, avg_win, avg_loss} for (strategy, symbol)
        from the strategies table backtest_json, or None when nothing
        usable is stored. Only real round-trip P&Ls are used — the plain
        report's per-symbol ``round_trip_pnls`` (the combined stored
        shape keeps the plain report under "plain"). Nothing is guessed:
        no stored round trips, no one-sided sample, or no row at all
        means None, and the caller then sizes fixed-fractionally."""
        try:
            conn = db.init_db(self.db_path)
            try:
                row = conn.execute(
                    "SELECT backtest_json FROM strategies WHERE name = ?",
                    (strategy_name,)).fetchone()
            finally:
                conn.close()
        except Exception:
            return None
        if not row or not row[0]:
            return None
        try:
            stored = json.loads(row[0])
        except (ValueError, TypeError):
            return None
        if not isinstance(stored, dict):
            return None
        plain = stored.get("plain")
        report = plain if isinstance(plain, dict) else stored
        pnls = None
        for entry in (report.get("per_symbol") or []):
            if isinstance(entry, dict) and entry.get("symbol") == symbol:
                pnls = entry.get("round_trip_pnls")
                break
        if not pnls:
            return None
        wins = [p for p in pnls if p > 0]
        losses = [-p for p in pnls if p <= 0]
        if not wins or not losses:
            return None
        return {"win_rate": len(wins) / len(pnls),
                "avg_win": sum(wins) / len(wins),
                "avg_loss": sum(losses) / len(losses)}

    def _exit_reason(self, ev):
        """Exit check for one evaluated symbol (exit first — protect
        capital). Returns (exit_reason, exit_is_short, held, short_held):
        ``held`` is the open long (or None), ``short_held`` the open
        short (or None). The same check the planner loop uses before
        deciding, factored out so propose_plan() can offer exits without
        placing them."""
        symbol = ev["symbol"]
        exit_reason = ""
        exit_is_short = False
        held = (self.portfolio_state.get("holdings") or {}).get(symbol)
        short_held = (self.portfolio_state.get("short_positions") or {}).get(symbol)
        if ev["price"] is not None:
            if held:
                if self.mode == "value" and ev["price"] <= held["avg_cost"] * (1 - VALUE_STOP_FRACTION):
                    exit_reason = (f"stop-loss: price Rs {ev['price']:.2f} is 8%+ "
                                   f"below avg cost Rs {held['avg_cost']:.2f}")
                elif self.mode == "intraday" and risk is not None and risk.is_square_off_time():
                    exit_reason = "square-off 15:15 IST — flat only"
            if not exit_reason and short_held and self.mode == "intraday":
                for row in [t for t in (self.portfolio_state.get("open_shorts") or [])
                            if t.get("symbol") == symbol]:
                    stop, target = row.get("stop"), row.get("target")
                    if stop is not None and ev["price"] >= float(stop):
                        exit_reason = (f"short stop-loss: price Rs {ev['price']:.2f} "
                                       f"at/above short stop Rs {float(stop):.2f}")
                        exit_is_short = True
                        break
                    if target is not None and ev["price"] <= float(target):
                        exit_reason = (f"short target hit: price Rs {ev['price']:.2f} "
                                       f"at/below short target Rs {float(target):.2f}")
                        exit_is_short = True
                        break
                if not exit_reason and risk is not None and risk.is_square_off_time():
                    exit_reason = "square-off 15:15 IST — flat only"
                    exit_is_short = True
        return exit_reason, exit_is_short, held, short_held

    def _risk_check(self, symbol, ev, short_setup):
        """Read-only risk check for a BUY or a SHORT entry (no state
        change). Returns the check_risk tool result dict, or
        {"allowed": False, ...} when there is no entry to check or the
        call failed. When the strategy has a measured expectancy stored
        in the strategies table backtest_json, it is passed through so
        the check sizes at half-Kelly; otherwise sizing stays
        fixed-fractional. Expectancy is never invented. Factored out of
        _symbol_cycle so propose_plan() reuses the same sizing."""
        risk_info = {}
        risk_entry_stop = None
        if ev["signal"] == "BUY" and ev["price"] is not None and ev["stop"]:
            risk_entry_stop = (float(ev["price"]), float(ev["stop"]))
        elif short_setup and ev["price"] is not None:
            risk_entry_stop = (float(ev["price"]),
                               float(short_setup["stop"]))
        if risk_entry_stop is None:
            return risk_info
        expectancy = self._measured_expectancy(ev["strategy"], symbol)
        extra = {}
        if expectancy is not None:
            extra = {"win_rate": expectancy["win_rate"],
                     "avg_win": expectancy["avg_win"],
                     "avg_loss": expectancy["avg_loss"]}
        res = self._call(
            "check_risk", symbol, symbol=symbol,
            capital=float(self.portfolio_state.get("cash") or 0.0),
            entry=risk_entry_stop[0], stop=risk_entry_stop[1],
            day_pnl=float(self.portfolio_state.get("day_pnl") or 0.0),
            trades_today=int(self.portfolio.trades_today()),
            consecutive_losses=0, mode=self.mode, risk_per_trade=0.005,
            **extra)
        if res.ok:
            return res.data or {}
        return {"allowed": False,
                "limits": {"ok": False, "reason": res.error},
                "qty": 0}

    def _entry_proposal(self, ev, side, entry, stop, target, reason,
                        risk_info):
        """One sized entry proposal, or None when it cannot be sized or
        its target is below the 1.5R minimum (the risk.bracket rule —
        such a setup is rejected, not traded)."""
        qty = int((risk_info or {}).get("qty") or 0)
        if qty <= 0 or not (risk_info or {}).get("allowed"):
            return None
        risk_dist = abs(entry - stop)
        if risk_dist <= 0:
            return None
        if target is not None:
            if abs(target - entry) / risk_dist < 1.5:
                return None
        return {"symbol": ev["symbol"], "side": side, "qty": qty,
                "entry": round(entry, 2), "stop": round(stop, 2),
                "target": round(target, 2) if target is not None else None,
                "strategy": ev["strategy"], "reason": reason,
                "confidence": float(ev.get("confidence") or 0.0),
                "sizing": (risk_info or {}).get("sizing",
                                                "fixed-fractional"),
                "kind": "entry"}

    def _propose_symbol(self, symbol, debate=None):
        """Evaluate one symbol and return (proposal, evaluated_note).

        ``proposal`` is {symbol, side, qty, entry, stop, target,
        strategy, reason, confidence, sizing, kind} or None when there
        is no actionable trade; the note records what was evaluated and
        why nothing was proposed. NOTHING is placed here — the executor
        places only proposals the portfolio manager approved. Exits
        (stop-loss / square-off / short stop / short target) are
        proposed first, exactly as the planner loop acts on them.
        A proposal whose direction contradicts the debate winner is
        flagged and its confidence halved — the portfolio manager still
        makes the final call."""
        ev = self._evaluate_symbol(symbol)
        note = {"symbol": symbol, "strategy": ev.get("strategy", ""),
                "signal": ev.get("signal", "HOLD"),
                "reason": ev.get("signal_reason", ""),
                "price": ev.get("price")}
        if ev.get("price") is None:
            note["reason"] = f"no proposal: {ev.get('signal_reason')}"
            return None, note
        short_setup = (_short_setup(ev) if self.mode == "intraday" else None)
        exit_reason, exit_is_short, held, short_held = self._exit_reason(ev)
        if exit_reason and (held or short_held):
            qty = int((short_held if exit_is_short else held)["shares"])
            return {"symbol": symbol,
                    "side": "COVER" if exit_is_short else "SELL",
                    "qty": qty, "entry": float(ev["price"]),
                    "stop": None, "target": None,
                    "strategy": ev["strategy"], "reason": exit_reason,
                    "confidence": 1.0, "sizing": "exit",
                    "kind": "exit"}, note
        risk_info = self._risk_check(symbol, ev, short_setup)
        proposal = None
        if ev.get("signal") == "BUY" and ev["stop"]:
            proposal = self._entry_proposal(
                ev, "BUY", float(ev["price"]), float(ev["stop"]),
                float(ev["target"]) if ev.get("target") else None,
                ev.get("signal_reason", ""), risk_info)
        elif short_setup:
            proposal = self._entry_proposal(
                ev, "SHORT", float(ev["price"]),
                float(short_setup["stop"]), float(short_setup["target"]),
                short_setup["reason"], risk_info)
        if proposal is None:
            blocked = (risk_info and not risk_info.get("allowed")
                       and (risk_info.get("limits") or {}).get("reason"))
            note["reason"] = (f"no proposal: {ev.get('signal_reason')}"
                              + (f"; risk blocked: {blocked}"
                                 if blocked else ""))
            return None, note
        if isinstance(debate, dict):
            winner = str(debate.get("winner") or "").lower()
            contradicts = ((proposal["side"] == "BUY" and winner == "bear")
                           or (proposal["side"] == "SHORT"
                               and winner == "bull"))
            if contradicts:
                proposal["confidence"] = round(
                    proposal["confidence"] * 0.5, 3)
                proposal["reason"] += (
                    f" [debate winner is {winner} — direction contradicts "
                    "the debate]")
                proposal["debate_flag"] = f"contradicts {winner} debate win"
        return proposal, note

    def _symbol_cycle(self, symbol, step_no):
        """One full Perceive -> Plan -> Act -> Observe cycle for a symbol."""
        step = {"n": step_no, "subtask": f"symbol_cycle:{symbol}",
                "symbol": symbol, "perceive": "", "recall": "",
                "reason": [], "critique": "", "action": "",
                "observation": "", "outcome": ""}

        # 2. recall: lessons + episodes before deciding (memory.py).
        lessons = []
        episodes = []
        try:
            lessons = learning.lessons_for(symbol, top_k=5) or []
            episodes = self.mem.recall(symbol, kind="episodes",
                                       symbol=symbol, top_k=3) or []
        except Exception as exc:
            step["recall"] = f"recall failed (continuing without memory): {exc}"
        else:
            step["recall"] = (
                f"{len(lessons)} lesson(s), {len(episodes)} episode(s) recalled")
            for les in lessons:
                try:
                    learning.mark_applied(les["id"])
                except Exception:
                    pass

        # 1/3. perceive market + evaluate (reasoning input).
        ev = self._evaluate_symbol(symbol)
        step["perceive"] = (
            f"{symbol} @ Rs {ev['price']}" if ev["price"] is not None
            else f"{symbol}: no price ({ev.get('error') or 'no bars'})")
        if ev.get("bars"):
            step["perceive"] += f" ({ev['bars']} bars)"

        # Intraday short setup from the strategy signal as-is (None in
        # value mode, and None when the signal carries no short setup).
        short_setup = (_short_setup(ev) if self.mode == "intraday" else None)

        # Exit check first: stop-loss on a holding / intraday square-off,
        # and the same exit-first rule for an open short (stop-loss when
        # the price reaches the short's stop, target when it reaches the
        # short's target, 15:15 square-off).
        exit_reason, exit_is_short, held, short_held = self._exit_reason(ev)

        # 4. critique: pre-execution check against the mistake log.
        setup = ev["strategy"]
        if short_setup:
            action_text = (f"SHORT {symbol} via {setup}: "
                           f"{short_setup['reason']}")
        else:
            action_text = (f"{ev['signal']} {symbol} via {setup}: "
                           f"{ev['signal_reason']}")
        flags = []
        try:
            flags = learning.critique_plan(symbol, setup, action_text) or []
        except Exception as exc:
            step["critique"] = f"critique failed (continuing): {exc}"
        else:
            step["critique"] = (
                f"{len(flags)} known-error match(es): "
                + "; ".join(f"lesson {f['lesson']['id']} "
                            f"({', '.join(f['matched_keywords'])})"
                            for f in flags)
                if flags else "no known-error match")

        # Risk check for a BUY or a SHORT (read-only; no state change).
        risk_info = self._risk_check(symbol, ev, short_setup)

        ctx = {"symbol": symbol, "strategy": setup, "signal": ev["signal"],
               "signal_reason": ev["signal_reason"], "regime": ev["regime"],
               "trend": ev["trend"], "adx14": ev["adx14"],
               "lessons": lessons, "critique_flags": flags,
               "risk": risk_info, "exit_reason": exit_reason,
               "short_setup": short_setup, "exit_is_short": exit_is_short}
        reasoned = self.reasoner.reason(ctx)
        step["reason"] = list(reasoned["trace"])
        # Every step's trace records which reasoner made the decision.
        if not step["reason"] or not str(step["reason"][0]).startswith("reasoner:"):
            step["reason"].insert(0, f"reasoner: {self.reasoner_name}")
        decision = reasoned["decision"]

        # 5. act: exactly ONE state-changing tool call.
        if ev.get("error") and not exit_reason:
            step["action"] = "none (data error)"
            step["observation"] = ev["error"]
            step["outcome"] = f"failed: {ev['error']}"
            journal.log_rejection(symbol, f"{self.goal_text}: no action — {ev['error']}")
        elif decision == "SELL" and held:
            res = self._call("place_paper_order", symbol, symbol=symbol,
                             side="SELL", qty=int(held["shares"]),
                             price=float(ev["price"]), strategy=setup,
                             reason=exit_reason or ev["signal_reason"],
                             mode=self.mode)
            step["action"] = (f"place_paper_order SELL {held['shares']} "
                              f"{symbol} @ Rs {ev['price']:.2f}")
            step["observation"] = json.dumps(res.data or {"error": res.error},
                                            default=str)
            if res.ok and (res.data or {}).get("ok"):
                step["outcome"] = (f"sold {held['shares']} {symbol} — "
                                   f"realised Rs {(res.data or {}).get('pnl_after_costs')}")
                self.trades.append({"symbol": symbol, "side": "SELL",
                                    "qty": held["shares"], "price": ev["price"],
                                    "reason": exit_reason or ev["signal_reason"]})
                journal.log_fill(symbol, step["outcome"])
            else:
                step["outcome"] = f"sell failed: {res.error or (res.data or {}).get('reason')}"
                journal.log_rejection(symbol, step["outcome"])
        elif decision == "SELL" and short_held and exit_is_short:
            # Exit-first on an open short: stop-loss / target / square-off.
            res = self._call("place_paper_order", symbol, symbol=symbol,
                             side="COVER", qty=int(short_held["shares"]),
                             price=float(ev["price"]), strategy=setup,
                             reason=exit_reason or ev["signal_reason"],
                             mode=self.mode)
            step["action"] = (f"place_paper_order COVER {short_held['shares']} "
                              f"{symbol} @ Rs {ev['price']:.2f}")
            step["observation"] = json.dumps(res.data or {"error": res.error},
                                            default=str)
            if res.ok and (res.data or {}).get("ok"):
                step["outcome"] = (f"covered {short_held['shares']} {symbol} — "
                                   f"realised Rs {(res.data or {}).get('pnl_after_costs')}")
                self.trades.append({"symbol": symbol, "side": "COVER",
                                    "qty": short_held["shares"], "price": ev["price"],
                                    "reason": exit_reason or ev["signal_reason"]})
                journal.log_fill(symbol, step["outcome"])
            else:
                step["outcome"] = f"cover failed: {res.error or (res.data or {}).get('reason')}"
                journal.log_rejection(symbol, step["outcome"])
        elif decision == "SHORT":
            qty = int((risk_info or {}).get("qty") or 0)
            if qty <= 0:
                step["action"] = "none (no size)"
                step["observation"] = "risk check gave qty 0 or blocked the short"
                step["outcome"] = "rejected: no size / risk blocked"
                journal.log_rejection(
                    symbol,
                    f"SHORT {symbol} rejected: {(risk_info.get('limits') or {}).get('reason', 'qty 0')}")
            else:
                res = self._call(
                    "place_paper_order", symbol, symbol=symbol, side="SHORT",
                    qty=qty, price=float(ev["price"]),
                    stop=float(short_setup["stop"]),
                    target=float(short_setup["target"]),
                    strategy=setup, reason=short_setup["reason"], mode=self.mode)
                step["action"] = (f"place_paper_order SHORT {qty} {symbol} @ "
                                  f"Rs {ev['price']:.2f} stop {short_setup['stop']} "
                                  f"target {short_setup['target']}")
                step["observation"] = json.dumps(
                    res.data or {"error": res.error}, default=str)
                if res.ok and (res.data or {}).get("ok"):
                    step["outcome"] = (f"shorted {qty} {symbol} @ "
                                       f"Rs {ev['price']:.2f}")
                    self.trades.append({"symbol": symbol, "side": "SHORT",
                                        "qty": qty, "price": ev["price"],
                                        "strategy": setup,
                                        "reason": short_setup["reason"]})
                    journal.log_fill(symbol, step["outcome"])
                else:
                    step["outcome"] = (f"short failed: "
                                       f"{res.error or (res.data or {}).get('reason')}")
                    journal.log_rejection(symbol, step["outcome"])
        elif decision == "BUY" and short_held and not held:
            # A BUY signal while short (and not long) covers the short,
            # mirroring the backtest — it does not open a second,
            # opposite position in the same symbol.
            res = self._call("place_paper_order", symbol, symbol=symbol,
                             side="COVER", qty=int(short_held["shares"]),
                             price=float(ev["price"]), strategy=setup,
                             reason=(f"BUY signal covers short: "
                                     f"{ev['signal_reason']}"),
                             mode=self.mode)
            step["action"] = (f"place_paper_order COVER {short_held['shares']} "
                              f"{symbol} @ Rs {ev['price']:.2f} (BUY signal)")
            step["observation"] = json.dumps(res.data or {"error": res.error},
                                            default=str)
            if res.ok and (res.data or {}).get("ok"):
                step["outcome"] = (f"covered {short_held['shares']} {symbol} on BUY "
                                   f"signal — realised Rs {(res.data or {}).get('pnl_after_costs')}")
                self.trades.append({"symbol": symbol, "side": "COVER",
                                    "qty": short_held["shares"], "price": ev["price"],
                                    "reason": f"BUY signal covers short: {ev['signal_reason']}"})
                journal.log_fill(symbol, step["outcome"])
            else:
                step["outcome"] = f"cover failed: {res.error or (res.data or {}).get('reason')}"
                journal.log_rejection(symbol, step["outcome"])
        elif decision == "BUY":
            qty = int((risk_info or {}).get("qty") or 0)
            if qty <= 0:
                step["action"] = "none (no size)"
                step["observation"] = "risk check gave qty 0 or blocked the trade"
                step["outcome"] = "rejected: no size / risk blocked"
                journal.log_rejection(
                    symbol,
                    f"BUY {symbol} rejected: {(risk_info.get('limits') or {}).get('reason', 'qty 0')}")
            else:
                res = self._call(
                    "place_paper_order", symbol, symbol=symbol, side="BUY",
                    qty=qty, price=float(ev["price"]),
                    stop=float(ev["stop"]) if ev["stop"] else None,
                    target=float(ev["target"]) if ev["target"] else None,
                    strategy=setup, reason=ev["signal_reason"], mode=self.mode)
                step["action"] = (f"place_paper_order BUY {qty} {symbol} @ "
                                  f"Rs {ev['price']:.2f} stop {ev['stop']} "
                                  f"target {ev['target']}")
                step["observation"] = json.dumps(
                    res.data or {"error": res.error}, default=str)
                if res.ok and (res.data or {}).get("ok"):
                    step["outcome"] = (f"bought {qty} {symbol} @ "
                                       f"Rs {ev['price']:.2f}")
                    self.trades.append({"symbol": symbol, "side": "BUY",
                                        "qty": qty, "price": ev["price"],
                                        "strategy": setup,
                                        "reason": ev["signal_reason"]})
                    journal.log_fill(symbol, step["outcome"])
                else:
                    step["outcome"] = (f"buy failed: "
                                       f"{res.error or (res.data or {}).get('reason')}")
                    journal.log_rejection(symbol, step["outcome"])
        else:
            # HOLD (or a revised BUY): the act is logging the signal.
            res = self._call("write_journal", symbol,
                             text=(f"{symbol}: {decision} — {ev['signal_reason']} "
                                   f"(strategy {setup}"
                                   + (f", price Rs {ev['price']:.2f})"
                                      if ev["price"] is not None else ")")),
                             kind="signal", symbol=symbol)
            step["action"] = "write_journal signal"
            step["observation"] = (f"journal id {(res.data if res.ok else res.error)}")
            step["outcome"] = f"evaluated: {decision} — {ev['signal_reason']}"
        self._checkpoint(step)
        # Refresh portfolio state so the next symbol sees fills.
        try:
            state = self._call("get_portfolio")
            if state.ok:
                self.portfolio_state = state.data or {}
        except _NoProgressStop:
            raise
        except Exception:
            pass
        return step

    # -- no-progress reflection + handoff ------------------------------------
    def _reflect_no_progress(self, error_text):
        """Exactly one reflection, then stop with a handoff packet."""
        if self.reflected_no_progress:
            return
        self.reflected_no_progress = True
        reflection = (
            f"Reflexion (no-progress stop, run {self.run_id}): the goal was "
            f"'{self.goal_text}'. The same call kept failing — {error_text}. "
            f"Retrying it unchanged did not help, so the run stopped instead "
            f"of looping. Next attempt should check the data source / tool "
            f"first (is Yahoo reachable? is the symbol valid?) and only then "
            f"re-run this goal.")
        self.handoff = (
            f"HANDOFF run {self.run_id} | goal: {self.goal_text} | "
            f"stopped: no-progress (same failing call 3x) | error: {error_text} | "
            f"steps completed: {len(self.steps)} | trades so far: {self.trades} | "
            f"next action: verify the failing data source/tool, then re-run "
            f"'{self.goal_text}'")
        journal.log_halt("", self.handoff)
        journal.log_review("", reflection)
        step = {"n": len(self.steps) + 1, "subtask": "reflect_no_progress",
                "symbol": "", "perceive": "", "recall": "",
                "reason": [reflection], "critique": "", "action": "stop",
                "observation": self.handoff, "outcome": "stopped: no-progress",
                "reflection": reflection}
        self._checkpoint(step)

    # -- exit: evaluate, reflect, learn ---------------------------------------
    def _finish(self, status):
        ended_ts = _now()
        evaluated = [s for s in self.steps
                     if s.get("subtask", "").startswith("symbol_cycle:")]
        failed = [s for s in evaluated if s.get("outcome", "").startswith("failed:")]
        if status == "pass":
            reflection = (
                f"Run {self.run_id} passed its goal criteria: "
                f"{len(evaluated)}/{len(self.symbols)} symbol(s) evaluated, "
                f"{len(self.trades)} paper trade(s), no stop condition fired. "
                f"Goal: '{self.goal_text}'.")
        elif status == "stopped":
            reflection = (
                f"Run {self.run_id} stopped early: {self.stop_reason}. "
                f"{len(evaluated)}/{len(self.symbols)} symbol(s) evaluated, "
                f"{len(self.trades)} paper trade(s). Goal: '{self.goal_text}'. "
                f"Change for next time: resolve the stop cause "
                f"({self.stop_reason}) before re-running, rather than "
                f"repeating the same steps.")
        else:  # fail
            reflection = (
                f"Reflexion — run {self.run_id} FAILED its goal criteria: "
                f"{len(failed)} of {len(evaluated)} evaluated symbol(s) "
                f"failed ({'; '.join(s.get('outcome', '') for s in failed) or 'no detail'}). "
                f"Goal: '{self.goal_text}'. What went wrong: the failing "
                f"steps above. What changes next time: fix the failing data "
                f"source or tool first, then re-run; do not re-enter any "
                f"trade from this run without a fresh signal.")
        summary = {
            "goal": self.goal_text, "mode": self.mode,
            "symbols_evaluated": len(evaluated),
            "symbols_failed": len(failed),
            "trades": self.trades, "steps": len(self.steps),
            "stop_reason": self.stop_reason, "handoff": self.handoff,
            "reflection": reflection,
        }
        self._close_run(status, summary)
        # Final episode carrying the whole run + the reflection.
        try:
            self.mem.remember_episode(
                run_id=self.run_id, symbol="", goal=self.goal_text,
                steps=self.steps, outcome=status, reflection=reflection)
        except Exception as exc:
            journal.log("review", "", f"final episode write failed: {exc}")
        journal.log_review("", f"run {self.run_id} {status}: {reflection}")
        # Learning: post-trade review writes lessons from this run's rows.
        lessons = []
        try:
            lessons = learning.review_run(self.run_id) or []
        except Exception as exc:
            journal.log("review", "", f"review_run failed: {exc}")
        return RunReport(
            run_id=self.run_id, goal=self.goal_text, mode=self.mode,
            symbols=list(self.symbols), status=status, steps=self.steps,
            trades=self.trades, reflection=reflection,
            lessons=[dict(l) for l in lessons], handoff=self.handoff,
            started_ts=self.started_ts, ended_ts=ended_ts, summary=summary)


def run_goal(goal, budget_seconds=None, max_steps=None, reasoner=None,
             reasoner_name=None, db_path=None):
    """Run one goal through the Perceive -> Plan -> Act -> Observe loop.

    Returns a RunReport. See the module docstring for the goal shape,
    the rule-based reasoning note, and the stopping conditions.

    ``reasoner`` (a ``Reasoner`` instance) wins when given; otherwise
    ``reasoner_name`` ("auto" | "rule" | "gemini" | "ollama" | "mock", or
    the ``AGENT_REASONER`` env var, default "rule") is resolved via
    ``llm_reasoner.select_reasoner`` — it never raises and falls back to
    the rule-based reasoner when the requested LLM backend is
    unavailable, so the default run is exactly the rule-based run.
    """
    goal_text, mode, symbols, budget, steps_cap = _parse_goal(goal)
    if budget_seconds is not None:
        budget = int(budget_seconds)
    if max_steps is not None:
        steps_cap = int(max_steps)
    if reasoner is None:
        if reasoner_name is None:
            reasoner_name = os.environ.get("AGENT_REASONER", "rule")
        if llm_reasoner is not None:
            reasoner, resolved_name = llm_reasoner.select_reasoner(reasoner_name)
            reasoner_name = resolved_name
        else:
            reasoner = RuleBasedReasoner()
            reasoner_name = "rule-based"
    planner = _Planner(goal_text, mode, symbols, budget, steps_cap,
                       reasoner=reasoner, reasoner_name=reasoner_name,
                       db_path=db_path)
    planner._open_run()
    subtasks = _decompose(goal_text, mode, symbols)
    if "fallback:" in reasoner_name:
        print(f"reasoner: {reasoner_name}")
    journal.log("review", "",
                f"run {planner.run_id} started: goal '{goal_text}' | "
                f"sub-tasks: {', '.join(subtasks)} | max_steps={steps_cap}, "
                f"budget={budget}s (reasoner: {reasoner_name})")
    status = "pass"
    try:
        if not planner._perceive_portfolio():
            planner.stop_reason = "portfolio perceive failed"
        for symbol in symbols:
            if len(planner.steps) >= steps_cap:
                status = "stopped"
                planner.stop_reason = (f"max_steps={steps_cap} reached with "
                                       f"symbol(s) still unevaluated")
                break
            if planner._budget_left() <= 0:
                status = "stopped"
                planner.stop_reason = (f"wall-clock budget {budget}s exhausted")
                break
            planner._symbol_cycle(symbol, len(planner.steps) + 1)
    except _NoProgressStop as exc:
        status = "fail"
        planner.stop_reason = f"no-progress: {exc}"
        planner._reflect_no_progress(str(exc))
    except Exception as exc:  # an unhandled planner error fails the run, honestly
        status = "fail"
        planner.stop_reason = f"planner error: {type(exc).__name__}: {exc}"
        journal.log_halt("", f"run {planner.run_id} planner error: {exc}")

    if status == "pass":
        evaluated = [s for s in planner.steps
                     if s.get("subtask", "").startswith("symbol_cycle:")]
        failed = [s for s in evaluated
                  if s.get("outcome", "").startswith("failed:")]
        if not evaluated:
            status = "fail"
            planner.stop_reason = "no symbol was evaluated"
        elif len(failed) == len(evaluated):
            status = "fail"
            planner.stop_reason = "every symbol evaluation failed"
        elif planner.stop_reason:
            status = "stopped"
    return planner._finish(status)


def propose_plan(goal, reasoner_name=None, db_path=None, debate=None):
    """Plan-only path for the multi-agent graph's trader node.

    Evaluates the registered strategies on fresh bars for the run's
    symbols/mode — the same ``_evaluate_symbol`` + ``_risk_check`` the
    planner loop uses, with the same half-Kelly / fixed-fractional
    sizing from measured expectancy — and returns a PROPOSED trade plan
    WITHOUT placing any trade, opening a run row, or writing an
    episode: no state changes, only reads plus one journal review note.
    The executor places only proposals the portfolio manager approved.

    ``debate`` is the debate node's verdict dict (optional); a proposal
    whose direction contradicts the debate winner is flagged and its
    confidence halved. Returns {"goal", "mode", "symbols", "proposals",
    "evaluated", "capital", "reasoner"}; "proposals" is a list of
    {symbol, side, qty, entry, stop, target, strategy, reason,
    confidence, sizing, kind} and "evaluated" records every symbol
    evaluated (including HOLDs, with the reason nothing was proposed).
    """
    goal_text, mode, symbols, budget, steps_cap = _parse_goal(goal)
    if reasoner_name is None:
        reasoner_name = os.environ.get("AGENT_REASONER", "rule")
    if llm_reasoner is not None:
        reasoner, resolved_name = llm_reasoner.select_reasoner(reasoner_name)
        reasoner_name = resolved_name
    else:
        reasoner = RuleBasedReasoner()
        reasoner_name = "rule-based"
    planner = _Planner(goal_text, mode, symbols, budget, steps_cap,
                       reasoner=reasoner, reasoner_name=reasoner_name,
                       db_path=db_path)
    # Perceive only (read-only): portfolio state for sizing / exits.
    result = planner._call("get_portfolio")
    if result.ok:
        planner.portfolio_state = result.data or {}
    proposals, evaluated = [], []
    for symbol in symbols:
        try:
            proposal, note = planner._propose_symbol(symbol, debate=debate)
        except Exception as exc:
            evaluated.append({"symbol": symbol, "strategy": "",
                              "signal": "HOLD",
                              "reason": f"proposal failed: {exc}",
                              "price": None})
            continue
        evaluated.append(note)
        if proposal is not None:
            proposals.append(proposal)
    journal.log("review", "",
                f"proposed plan ({mode}, reasoner: {reasoner_name}): "
                f"{len(proposals)} proposal(s) for {', '.join(symbols)} — "
                + (", ".join(
                    f"{p['side']} {p['qty']} {p['symbol']} @ "
                    f"Rs {p['entry']:.2f} via {p['strategy']}"
                    for p in proposals) or "no actionable trade"))
    return {"goal": goal_text, "mode": mode, "symbols": list(symbols),
            "proposals": proposals, "evaluated": evaluated,
            "capital": float(planner.portfolio_state.get("cash") or 0.0),
            "reasoner": reasoner_name}


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Paper-trading planner loop (rule-based by default; "
                    "optional LLM reasoner via --reasoner).")
    ap.add_argument("--mode", default="intraday", choices=["intraday", "value"])
    ap.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    ap.add_argument("--budget-seconds", type=int, default=DEFAULT_BUDGET_SECONDS)
    ap.add_argument("--max-steps", type=int, default=MAX_STEPS)
    ap.add_argument("--reasoner", default="rule",
                    choices=["auto", "rule", "gemini", "ollama", "mock"],
                    help="reasoner backend (default rule-based; auto uses "
                         "Gemini if GEMINI_API_KEY is set, else Ollama if "
                         "reachable, else rules)")
    args = ap.parse_args(argv)
    report = run_goal({"mode": args.mode,
                       "symbols": [s.strip() for s in args.symbols.split(",") if s.strip()],
                       "budget_seconds": args.budget_seconds,
                       "max_steps": args.max_steps},
                      reasoner_name=args.reasoner)
    print(f"run {report.run_id}: {report.status} — {report.goal}")
    print(f"steps: {len(report.steps)} | trades: {len(report.trades)}")
    for s in report.steps:
        print(f"  step {s['n']} [{s.get('subtask')}] {s.get('outcome', '')}")
    print(f"reflection: {report.reflection}")
    if report.lessons:
        print(f"lessons written: {len(report.lessons)}")
    if report.handoff:
        print(f"handoff: {report.handoff}")
    return 0 if report.status == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())

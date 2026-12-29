"""Multi-agent system for the paper-trading agent — LangGraph edition.

PAPER TRADING ONLY. Simulated cash, no broker, no real orders, no login,
no credentials, no paid APIs, no API keys.

The graph is an orchestration layer on top of the existing modules. Every
agent is a thin node that calls an existing module — nothing here
reimplements strategy, risk, memory, learning, research or diagnosis
logic:

  supervisor   — routes between agents, enforces max_steps / budget.
  researcher   — research.research_strategy (web strategy research).
  analysts     — four parallel analysts (fundamentals, technical,
                 market structure, news sentiment) from analysts.py
                 (TradingAgents-style).
  debate       — bull/bear debate over the analyst reports (debate.py).
  trader       — planner.propose_plan: a PROPOSED trade plan only, no
                 trades placed.
  risk_agent   — risk.check_limits + per-proposal vetting; the ONLY
                 agent that can veto.
  portfolio_manager — the fund boss (TradingAgents-style): final
                 approve/reject per proposal on recorded evidence only
                 (debate verdict, strategy OOS record, risk approval,
                 position limits). Can reject a risk-approved trade.
  executor     — places ONLY the PM-approved proposals via portfolio.py
                 (paper trades only).
  critic       — diagnosis.diagnose_backtest / diagnose_run; a failed
                 strategy diagnosis may route to the innovator.
  innovator    — innovator.mutate on a diagnosed strategy, bounded to
                 3 mutation rounds per strategy per run.
  memory_agent — memory.Memory recall/consolidate + learning.review_run.
  meta_agent   — TradingTeam-style (s.10): meta.assemble_team builds
                 today's team from the specialist pool for the current
                 market state; an analysts-only team skips the trader.
  orchestrator — TradingTeam-style (s.10): ir.generate_program +
                 ir.execute_program over the recorded node outputs —
                 deterministic primitives (weighted_vote,
                 require_evidence, veto_if, cap_position) that can
                 contradict the PM and veto the executor.
  reflection_agent — TradingTeam-style (s.10): reflection.reflect
                 scores past decisions on subsequent prices and updates
                 the specialist pool (never on hypothetical outcomes).

The graph runs on the RULE-BASED reasoner by default: with no
``GEMINI_API_KEY`` and no Ollama server, ``planner.propose_plan`` falls
back to rules exactly as ``python agent.py run`` does, so the whole graph
works end to end with no LLM key and no Ollama. An LLM reasoner can be
selected with ``reasoner="gemini"|"ollama"|"mock"`` and is advisory only
— the rule safety vetoes always win (see planner.py / llm_reasoner.py).

Analysts, debate, the innovator and the portfolio manager are
RULE-BASED, not LLM calls: the analysts compute their reports from
market data / the screen, the debate scores the two cases from those
reports, the PM applies deterministic rules to recorded evidence, and
the innovator's variants are rule-based mutations. No node in this graph
is an LLM call (see docs/ARCHITECTURE.md s.9 and the README's honest
limitations).

Human-in-the-loop: the graph is compiled with
``interrupt_before=["executor"]``. A run with ``confirm=False`` stops
BEFORE the executor node — the trader has proposed, the risk agent has
vetted, and the portfolio manager has decided, and no trade has been
placed. Re-running with ``confirm=True`` resumes past the checkpoint with
``Command(resume=True)`` in the same process and executes only the
PM-approved proposals. The checkpointer is an in-process ``MemorySaver``:
a ``--confirm`` run in a new process re-runs the pre-execution agents
fresh and then resumes past its own checkpoint — it does not resume
another process's thread. When the PM approves nothing there is nothing
to execute: the supervisor skips the executor entirely (no checkpoint
stop) and the run goes to the critic / memory agent with status "done".

Veto authority: only the risk agent can veto a trade at run level. A
run-level veto is appended to ``risk_vetoes`` AND written to the journal
with the reason. When the risk agent vetoes, the supervisor must route
to the critic / memory agent, never directly to the executor — that rule
is encoded in ``supervisor`` (see ``_route``) and the executor never
runs on a vetoed plan. Per-proposal vetting failures live in
``risk_approvals`` (not ``risk_vetoes``) and are decided on by the PM.
The PM can additionally REJECT a risk-approved trade — on a missing or
negative OOS record, a debate that contradicts it, or a position-limit
breach — and a PM rejection routes to the critic, never to the executor.

Sibling modules (built by parallel workstreams) are imported LAZILY
inside the node that needs them, and a missing one degrades gracefully:
the node is skipped with a journal note instead of raising. That covers
``diagnosis.py`` (``diagnose_backtest``, ``diagnose_run``,
``store_diagnosis``, ``get_diagnoses``), ``analysts.py``
(``fundamentals_analyst`` / ``technical_analyst`` /
``market_structure_analyst`` / ``news_sentiment_analyst``,
``analyze_symbol``), ``debate.py`` (``debate``) and ``innovator.py``
(``mutate``, ``invent``) — if one is not present when the graph runs,
the node records the skip and the run continues. The expected sibling
API contract is documented in docs/ARCHITECTURE.md s.9.

LangGraph lives in the project venv (``.venv``) — see README "Multi-agent
graph (LangGraph)": graph commands must run via ``.venv/bin/python``.
``requirements.txt`` lists ``langgraph==1.3.6``. ``langchain`` itself is
never imported directly; ``langchain-core`` arrives as a LangGraph
transitive dependency and only its message types are used.
"""

import json
import time
import uuid
from dataclasses import asdict, is_dataclass
from datetime import datetime
from operator import add
from typing import Annotated, TypedDict
from zoneinfo import ZoneInfo

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command
from langchain_core.messages import AIMessage

import journal
import planner

_TZ = ZoneInfo("Asia/Kolkata")
MAX_MUTATION_ROUNDS = 3   # at most 3 innovator rounds per strategy per run


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

class AgentState(TypedDict, total=False):
    """State carried through the graph.

    The fields the task specifies: goal, mode, symbols, reasoner, plan,
    messages, run_id, trades, diagnoses, lessons, research_reports,
    risk_vetoes, step_count, max_steps, confirm, status, error. The
    ``*_done`` / ``approved`` / ``next_agent`` fields are internal
    routing flags so the supervisor can tell which agents have already
    run — they carry no market data. New in the TradingAgents-style
    layer: analyst_reports (one per analyst per symbol, appended by the
    four parallel analyst nodes), debate ({symbol: verdict}), proposals
    (the trader's plan), evaluated (per-symbol evaluation notes),
    risk_approvals (per-proposal risk decisions), pm_decisions (the
    PM's approve/reject per proposal + reasons), approved_proposals
    (the subset the executor may place), innovations (mutant variants),
    mutation_rounds ({strategy: rounds used}), pending_innovation (the
    diagnosed strategy awaiting a mutation round), capital (cash at
    proposal time, for the PM's position-cap check), db_path.
    """
    goal: str
    mode: str
    symbols: list
    reasoner: str
    plan: list
    messages: Annotated[list, add_messages]
    run_id: int | None
    trades: list
    diagnoses: list
    lessons: list
    research_reports: list
    risk_vetoes: list
    step_count: int
    max_steps: int
    confirm: bool
    status: str
    error: str | None
    db_path: str | None
    # TradingAgents-style layer.
    analyst_reports: Annotated[list, add]
    debate: dict
    proposals: list
    evaluated: list
    risk_approvals: list
    pm_decisions: list
    approved_proposals: list
    innovations: list
    mutation_rounds: dict
    pending_innovation: dict | None
    run_diagnosed: bool
    capital: float
    # TradingTeam-style layer (s.10): the meta agent's assembly, the
    # orchestrator's IR program, and the reflection agent's output.
    team: list
    excluded: list
    team_assembly: dict
    team_trading: bool | None
    market_state: dict
    ir_program_id: int | None
    ir_outputs: dict
    ir_veto: bool
    reflections: list
    # Internal routing flags.
    next_agent: str
    research_done: bool
    meta_done: bool
    analysts_done: bool
    debate_done: bool
    trader_done: bool
    risk_done: bool
    pm_done: bool
    orchestrator_done: bool
    executed: bool
    critic_done: bool
    memory_done: bool
    reflection_done: bool
    approved: bool


DEFAULT_SYMBOLS = ["TCS.NS"]
DEFAULT_QUERIES = {
    "intraday": ["opening range breakout strategy rules"],
    "value": ["value investing margin of safety strategy rules"],
}
# check_limits check names that are about the session clock, not about
# the plan being unsafe. A failure on ONLY these checks is recorded as a
# time note, not a veto: the planner's own per-trade risk check
# re-enforces the session gate before any order, so no trade can slip
# through, and vetoing on the clock would make every out-of-hours run
# unexecutable by design. Capital / loss / trade-count failures veto.
_TIME_CHECK_NAMES = {"session_open", "square_off", "session_close"}
_VETO_CHECK_NAMES = {"capital", "daily_loss", "consecutive_losses",
                     "max_trades"}
_ANALYST_KINDS = ("fundamentals", "technical", "market_structure",
                 "news_sentiment")


def _now():
    """Current time as Asia/Kolkata ISO text, matching db.py's convention."""
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _initial_state(goal, mode, symbols, reasoner, confirm, max_steps,
                   db_path=None):
    goal_text = goal or f"{mode} run on {', '.join(symbols)}"
    return {
        "goal": goal_text,
        "mode": mode,
        "symbols": list(symbols),
        "reasoner": reasoner,
        "plan": [],
        "messages": [],
        "run_id": None,
        "trades": [],
        "diagnoses": [],
        "lessons": [],
        "research_reports": [],
        "risk_vetoes": [],
        "step_count": 0,
        "max_steps": max_steps,
        "confirm": confirm,
        "status": "running",
        "error": None,
        "db_path": db_path,
        "analyst_reports": [],
        "debate": {},
        "proposals": [],
        "evaluated": [],
        "risk_approvals": [],
        "pm_decisions": [],
        "approved_proposals": [],
        "innovations": [],
        "mutation_rounds": {},
        "pending_innovation": None,
        "run_diagnosed": False,
        "capital": 0.0,
        "team": [],
        "excluded": [],
        "team_assembly": {},
        "team_trading": None,
        "market_state": {},
        "ir_program_id": None,
        "ir_outputs": {},
        "ir_veto": False,
        "reflections": [],
        "next_agent": "",
        "research_done": False,
        "meta_done": False,
        "analysts_done": False,
        "debate_done": False,
        "trader_done": False,
        "risk_done": False,
        "pm_done": False,
        "orchestrator_done": False,
        "executed": False,
        "critic_done": False,
        "memory_done": False,
        "reflection_done": False,
        "approved": False,
    }


def _note(text, db_path=None):
    """Best-effort journal note (review kind). Never raises."""
    try:
        journal.log("review", "", text, db_path=db_path)
    except Exception:
        pass


def _as_jsonable(value):
    """Make a value JSON-safe for summaries (dataclasses, dates, ...)."""
    if is_dataclass(value):
        return _as_jsonable(asdict(value))
    if isinstance(value, dict):
        return {str(k): _as_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_as_jsonable(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _slim_report(report):
    """A research report for the summary: full verdict/aggregate, but
    without per-bar equity curves (they would bloat the summary)."""
    rep = _as_jsonable(report)
    if isinstance(rep, dict):
        bt = rep.get("backtest")
        if isinstance(bt, dict):
            for per in bt.get("per_symbol") or []:
                if isinstance(per, dict):
                    per.pop("equity_curve", None)
                    per.pop("round_trip_pnls", None)
                    per.pop("risks_rs", None)
    return rep


def _try_call(fn, *args, **kwargs):
    """Call ``fn`` with the given args; on a TypeError (signature
    mismatch with a sibling module's version) retry positionally with
    just the args. Returns (ok, result_or_error)."""
    try:
        return True, fn(*args, **kwargs)
    except TypeError:
        try:
            return True, fn(*args)
        except Exception as exc:
            return False, str(exc)
    except Exception as exc:
        return False, str(exc)


# ---------------------------------------------------------------------------
# Supervisor — routing only. No trading here.
# ---------------------------------------------------------------------------

def _default_plan(state):
    """The plan the supervisor writes on its first visit."""
    queries = DEFAULT_QUERIES.get(state["mode"], DEFAULT_QUERIES["intraday"])
    plan = [f"research: {q}" for q in queries]
    plan.append("meta: assemble today's team from the specialist pool "
                "for the current market state (regime + track record)")
    plan.append("analysts: fundamentals + technical + market structure "
                "+ news sentiment on " + ", ".join(state["symbols"]))
    plan.append("debate: bull vs bear over the analyst reports")
    plan.append("trader: propose a trade plan (no trades placed)")
    plan.append("risk: check limits + vet each proposal")
    plan.append("portfolio manager: approve / reject each proposal on "
                "recorded evidence")
    plan.append("orchestrator: generate + execute the IR program — "
                "deterministic primitives (evidence, veto, caps) over "
                "the recorded node outputs")
    plan.append(f"execute: approved proposals only, {state['mode']} run on "
                + ", ".join(state["symbols"])
                + f" (reasoner: {state['reasoner']})")
    plan.append("critic: diagnose backtest / run (failed strategies may "
                "route to the innovator, max "
                f"{MAX_MUTATION_ROUNDS} rounds each)")
    plan.append("memory: recall lessons, review run, consolidate if asked")
    plan.append("reflection: score past decisions on subsequent prices; "
                "update the specialist pool and IR evidence bar")
    return plan


def supervisor(state):
    """Decide the next agent and record the decision in messages.

    Routing order: research first, then the four analysts (in parallel),
    then debate, then the trader's proposal, then the risk agent, then
    the portfolio manager, then — only if the PM approved at least one
    proposal and nothing was vetoed — the executor, then critic (which
    may set a pending innovation), then the innovator, then memory,
    then END. A risk veto routes to the critic / memory agent — never
    to the executor — and so does a PM rejection of every proposal.
    ``max_steps`` is enforced here: once the budget is spent the run
    stops with status "stopped".
    """
    step_count = int(state.get("step_count") or 0) + 1
    update = {"step_count": step_count}
    if not state.get("plan"):
        update["plan"] = _default_plan(state)
    if step_count > int(state.get("max_steps") or 12):
        update["next_agent"] = "end"
        update["status"] = "stopped"
        update["messages"] = [AIMessage(
            content=f"supervisor: max_steps={state.get('max_steps')} "
                    "reached — stopping without further agents.")]
        return update
    if state.get("error"):
        update["next_agent"] = "end"
        update["status"] = "failed"
        update["messages"] = [AIMessage(
            content=f"supervisor: stopping on error: {state['error']}")]
        return update

    vetoed = bool(state.get("risk_vetoes"))
    if vetoed:
        # Veto authority: never route a vetoed plan to the executor.
        if not state.get("critic_done"):
            nxt = "critic"
            why = "risk veto recorded — routing to critic, not executor"
        elif not state.get("memory_done"):
            nxt = "memory_agent"
            why = "risk veto recorded — routing to memory agent"
        elif not state.get("reflection_done"):
            nxt = "reflection_agent"
            why = "risk veto recorded — routing to reflection agent"
        else:
            nxt = "end"
            why = "vetoed plan reviewed — done"
            update["status"] = "vetoed"
    elif not state.get("research_done"):
        nxt, why = "researcher", "no research yet — routing to researcher"
    elif not state.get("meta_done"):
        nxt, why = ("meta_agent",
                    "research done — routing to meta agent (assemble "
                    "today's team from the pool)")
    elif not state.get("analysts_done"):
        nxt, why = ("analysts",
                    "team assembled — routing to the four analysts "
                    "(parallel fan-out)")
    elif not state.get("debate_done"):
        nxt, why = "debate", "analysts done — routing to debate"
    elif not state.get("trader_done"):
        if state.get("meta_done") and state.get("team_trading") is False:
            # The meta agent assembled an analysts-only team: there is
            # nothing to trade today. Skip the trader (mark it done so
            # the run continues to risk / PM on zero proposals).
            nxt, why = ("risk_agent",
                        "meta agent assembled an analysts-only team "
                        "(trading: False) — skipping trader, routing to "
                        "risk agent on zero proposals")
            update["trader_done"] = True
            update["proposals"] = []
            update["evaluated"] = []
        else:
            nxt, why = ("trader",
                        "debate done — routing to trader (proposal only)")
    elif not state.get("risk_done"):
        nxt, why = "risk_agent", "proposal ready — routing to risk agent"
    elif not state.get("pm_done"):
        nxt, why = ("portfolio_manager",
                    "risk done — routing to portfolio manager")
    elif not state.get("orchestrator_done"):
        nxt, why = ("orchestrator",
                    "portfolio manager done — routing to orchestrator "
                    "(generate + execute the IR program)")
    elif not state.get("executed"):
        if not state.get("approved_proposals") or state.get("ir_veto"):
            # Nothing the PM approved, or the orchestrator's IR
            # primitives contradicted the approval: skip the executor
            # entirely (no checkpoint stop — there is nothing to
            # execute) and review.
            nxt, why = "critic", ("portfolio manager approved no proposal "
                                  "or the IR program vetoed the approval "
                                  "— skipping executor, routing to critic")
            update["executed"] = True
        else:
            nxt, why = ("executor",
                        "PM approved proposal(s) and the IR program "
                        "agrees — routing to executor")
    elif not state.get("critic_done"):
        nxt, why = "critic", "execution done — routing to critic"
    elif state.get("pending_innovation"):
        pending = state["pending_innovation"] or {}
        rounds = state.get("mutation_rounds") or {}
        if int(rounds.get(pending.get("strategy"), 0)) < MAX_MUTATION_ROUNDS:
            nxt, why = ("innovator",
                        f"critic diagnosed failed strategy "
                        f"{pending.get('strategy')} — routing to innovator "
                        f"(round {int(rounds.get(pending.get('strategy'), 0)) + 1}"
                        f" of {MAX_MUTATION_ROUNDS})")
        else:
            nxt, why = ("memory_agent",
                        f"mutation bound ({MAX_MUTATION_ROUNDS} rounds) "
                        f"reached for {pending.get('strategy')} — no more "
                        "rounds, routing to memory agent")
            update["pending_innovation"] = None
    elif not state.get("memory_done"):
        nxt, why = "memory_agent", "critic done — routing to memory agent"
    elif not state.get("reflection_done"):
        nxt, why = ("reflection_agent",
                    "memory done — routing to reflection agent (score "
                    "past decisions on subsequent prices)")
    else:
        nxt, why = "end", "all agents done"
        update["status"] = "done"
    update["next_agent"] = nxt
    update["messages"] = [AIMessage(
        content=f"supervisor (step {step_count}): {why} -> {nxt}")]
    return update


def _route(state):
    """Conditional-edge function: the supervisor node's routing decision.

    ``"analysts"`` fans out to the four parallel analyst nodes (a list
    return — LangGraph runs all four, then waits for the fan-in at the
    debate node); every other value routes to a single node."""
    nxt = state.get("next_agent") or "end"
    if nxt == "analysts":
        return [f"{kind}_analyst" for kind in _ANALYST_KINDS]
    return nxt if nxt in ("researcher", "meta_agent", "debate", "trader",
                          "risk_agent", "portfolio_manager", "orchestrator",
                          "executor", "critic", "innovator", "memory_agent",
                          "reflection_agent") else "end"


# ---------------------------------------------------------------------------
# Researcher — research.research_strategy for the goal's queries.
# ---------------------------------------------------------------------------

def researcher(state):
    """Research the goal's queries (from the plan, else the default list)
    and append StrategyReports to research_reports. A missing research
    module or a failed query is recorded, never invented, and the run
    continues without research."""
    db_path = state.get("db_path")
    queries = [p[len("research: "):] for p in (state.get("plan") or [])
               if p.startswith("research: ")]
    if not queries:
        queries = DEFAULT_QUERIES.get(state["mode"],
                                      DEFAULT_QUERIES["intraday"])
    queries = queries[:2]  # bound the (slow, network) research step
    try:
        import research
    except ImportError:
        _note("multi-agent researcher skipped: research.py not available",
              db_path)
        return {"research_done": True,
                "messages": [AIMessage(
                    content="researcher: research.py unavailable — skipped "
                            "with a journal note, nothing invented.")]}
    reports, msgs = [], []
    for query in queries:
        try:
            rep = research.research_strategy(
                query, symbols=list(state["symbols"])[:1], days=60)
            reports.append(_as_jsonable(rep))
            msgs.append(f"researcher: {query!r} -> {rep.name or 'none'} "
                        f"(verdict {rep.verdict})")
        except Exception as exc:  # network / fetch failure — record, continue
            reports.append({"query": query, "verdict": "FAILED",
                            "error": str(exc)})
            msgs.append(f"researcher: {query!r} failed: {exc}")
            _note(f"multi-agent researcher: query {query!r} failed: {exc}",
                  db_path)
    return {"research_done": True, "research_reports": reports,
            "messages": [AIMessage(content="; ".join(msgs))]}


# ---------------------------------------------------------------------------
# Meta agent — TradingTeam-style team assembly (meta.py).
# ---------------------------------------------------------------------------

def meta_agent(state):
    """Assemble today's team from the specialist pool for the current
    market state (meta.py). The team is recorded in state (``team``,
    ``excluded``, ``market_state``, ``team_trading``) and the
    supervisor enforces it: when the team is analysts-only
    (``trading`` False) the trader is skipped entirely. A missing
    meta.py degrades to an analysts-only run with a journal note —
    the run continues, nothing is invented."""
    db_path = state.get("db_path")
    symbols = list(state.get("symbols") or [])
    mode = state.get("mode") or "intraday"
    try:
        import meta as _meta
    except ImportError:
        _note("multi-agent meta agent skipped: meta.py not available yet",
              db_path)
        return {"meta_done": True, "team": [], "excluded": [],
                "team_assembly": {}, "team_trading": None,
                "market_state": {},
                "messages": [AIMessage(
                    content="meta_agent: meta.py unavailable — no team "
                            "assembled, run continues without team "
                            "gating.")]}
    try:
        market_state = _meta.get_market_state(symbols, db_path=db_path)
        assembly = _meta.assemble_team(market_state, symbols, mode=mode,
                                       db_path=db_path)
    except Exception as exc:
        _note(f"multi-agent meta agent failed: {exc}", db_path)
        return {"meta_done": True, "team": [], "excluded": [],
                "team_assembly": {}, "team_trading": None,
                "market_state": {},
                "messages": [AIMessage(
                    content=f"meta_agent failed: {exc} — no team "
                            "assembled, run continues without team "
                            "gating.")]}
    team = assembly.get("team") or []
    excluded = assembly.get("excluded") or []
    trading = bool(assembly.get("trading"))
    regime = (assembly.get("overall_regime")
              or (market_state.get("overall_regime") if isinstance(
                  market_state, dict) else None) or "unknown")
    names = ", ".join(t.get("name", "?") for t in team) or "none"
    msg = (f"meta_agent: regime {regime} — team of {len(team)} "
           f"({names}), trading={trading}; excluded {len(excluded)} "
           f"specialist(s) with reasons recorded.")
    if not trading:
        msg += (" Analysts-only team: the trader will be skipped, no "
                "trade will be proposed today.")
    try:
        journal.log("review", symbols[0] if symbols else "",
                    f"meta_agent: {msg} Excluded: "
                    + "; ".join(f"{e.get('name')} ({e.get('reason', '')[:120]})"
                                for e in excluded[:6]),
                    db_path=db_path)
    except Exception:
        pass
    return {"meta_done": True, "team": team, "excluded": excluded,
            "team_assembly": _as_jsonable(assembly),
            "team_trading": trading,
            "market_state": _as_jsonable(market_state),
            "messages": [AIMessage(content=msg)]}


# ---------------------------------------------------------------------------
# Analysts — four parallel nodes (TradingAgents-style), analysts.py.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Analysts — four parallel nodes (TradingAgents-style), analysts.py.
# ---------------------------------------------------------------------------

def _call_analyst(kind, symbol, mode, db_path):
    """One analyst report from analysts.py (lazy import).

    Contract (docs/ARCHITECTURE.md s.9): ``{kind}_analyst(symbol,
    db_path=...)`` returning {"analyst", "symbol", "summary", ...} —
    the four kinds are fundamentals, technical, market_structure and
    news_sentiment; ``analyze_symbol(symbol, db_path=...)`` returns all
    four at once. A missing module / function / failed call is recorded
    as a skipped marker report, never invented evidence."""
    try:
        import analysts
    except ImportError:
        _note(f"multi-agent {kind} analyst skipped: analysts.py not "
              "available yet", db_path)
        return {"analyst": kind, "symbol": symbol,
                "summary": "analysts.py not available — skipped with a "
                           "journal note, nothing invented",
                "evidence": [], "confidence": 0.0, "skipped": True,
                "data_source": "data_unavailable"}
    fn = getattr(analysts, f"{kind}_analyst", None)
    if fn is not None:
        # Real signature is (symbol, db_path=None); older/alternate
        # shapes are tried in turn.
        for args, kwargs in (
                ((symbol,), {"db_path": db_path}),
                ((symbol,), {"mode": mode, "db_path": db_path}),
                ((symbol,), {})):
            ok, result = _try_call(fn, *args, **kwargs)
            if ok and isinstance(result, dict):
                rep = dict(result)
                rep.setdefault("analyst", kind)
                rep.setdefault("symbol", symbol)
                return _as_jsonable(rep)
        _note(f"multi-agent {kind} analyst failed: {result}", db_path)
    else:
        for name in ("analyze_symbol", "analyze", "run_analysts",
                     "analyze_all"):
            generic = getattr(analysts, name, None)
            if generic is None:
                continue
            ok, result = _try_call(generic, symbol, db_path=db_path) \
                if name != "analyze_all" else _try_call(generic, [symbol])
            if not ok:
                ok, result = _try_call(generic, symbol)
            if ok and isinstance(result, dict):
                rep = result.get(kind)
                if isinstance(rep, dict):
                    rep = dict(rep)
                    rep.setdefault("analyst", kind)
                    rep.setdefault("symbol", symbol)
                    return _as_jsonable(rep)
                if result.get("symbol") == symbol and kind in result:
                    continue
            _note(f"multi-agent {kind} analyst failed via {name}: {result}",
                  db_path)
        _note(f"multi-agent {kind} analyst skipped: analysts.py has no "
              f"{kind}_analyst() (or analyze_symbol)", db_path)
    return {"analyst": kind, "symbol": symbol,
            "summary": f"{kind} analyst produced no report — recorded, "
                       "nothing invented",
            "evidence": [], "confidence": 0.0, "skipped": True,
            "data_source": "data_unavailable"}


def _analyst_node(kind):
    """Build one of the four parallel analyst nodes.

    Each node reports on every symbol in the run (one report per
    symbol); the ``analyst_reports`` state field is an append reducer,
    so the four parallel writes merge instead of clobbering each other,
    and the debate node only runs once all four have returned (fan-in).
    """
    def node(state):
        db_path = state.get("db_path")
        mode = state.get("mode") or "intraday"
        reports = [_call_analyst(kind, sym, mode, db_path)
                   for sym in (state.get("symbols") or [])]
        done = [r for r in reports if not r.get("skipped")]
        return {"analyst_reports": reports,
                "messages": [AIMessage(
                    content=f"{kind}_analyst: {len(done)}/{len(reports)} "
                            f"report(s) for "
                            f"{', '.join(state.get('symbols') or [])} "
                            f"({'; '.join((r.get('summary', '') or '')[:100] for r in reports)})")]}
    node.__name__ = f"{kind}_analyst"
    return node


# ---------------------------------------------------------------------------
# Debate — bull vs bear over the analyst reports (debate.py).
# ---------------------------------------------------------------------------

def _call_debate(reports, symbol, db_path):
    """Run the bull/bear debate (lazy import of debate.py).

    Contract (docs/ARCHITECTURE.md s.9): ``debate(reports_dict,
    symbol, rounds=2, db_path=...)`` where ``reports_dict`` is the
    ``analysts.analyze_symbol`` shape ({fundamentals, technical,
    market_structure, news_sentiment}), returning {"winner" ("bull" |
    "bear" | "tie"), "verdict", "rounds" ([{round, bull, bear}]),
    "bull_score", "bear_score", "evidence_cited"}. A "transcript" list
    is synthesised from the rounds. A missing module / function is
    recorded as no verdict — the PM treats that as thin evidence, not
    as a win."""
    try:
        import debate
    except ImportError:
        _note("multi-agent debate skipped: debate.py not available yet",
              db_path)
        return {"symbol": symbol, "winner": None,
                "verdict": "no debate — debate.py not available",
                "bull_case": "", "bear_case": "", "transcript": [],
                "rounds": [], "confidence": 0.0, "skipped": True}
    for name in ("debate", "run_debate", "bull_bear_debate"):
        fn = getattr(debate, name, None)
        if fn is None:
            continue
        ok, result = _try_call(fn, reports, symbol, db_path=db_path)
        if not ok:
            ok, result = _try_call(fn, reports, symbol)
        if ok and isinstance(result, dict):
            out = dict(result)
            out.setdefault("symbol", symbol)
            out.setdefault("winner", None)
            transcript = []
            for rd in (out.get("rounds") or []):
                if isinstance(rd, dict):
                    transcript.append(
                        f"Round {rd.get('round')}: Bull — {rd.get('bull')}")
                    transcript.append(
                        f"Round {rd.get('round')}: Bear — {rd.get('bear')}")
            if not transcript and out.get("transcript"):
                transcript = list(out["transcript"])
            out["transcript"] = transcript
            return _as_jsonable(out)
        _note(f"multi-agent debate: {name}() failed: {result}", db_path)
        break
    _note("multi-agent debate skipped: debate.py has no debate() "
          "(or run_debate/bull_bear_debate)", db_path)
    return {"symbol": symbol, "winner": None,
            "verdict": "no debate — debate.py has no usable entry point",
            "bull_case": "", "bear_case": "", "transcript": [],
            "rounds": [], "confidence": 0.0, "skipped": True}


def debate(state):
    """Debate each symbol's analyst reports (bull vs bear) and store
    {symbol: verdict} in state. This node is the fan-in after the four
    parallel analysts, so it also marks analysts_done. The debate
    module takes the ``analyze_symbol`` dict shape, so the per-kind
    reports are reassembled into that shape here."""
    db_path = state.get("db_path")
    reports = state.get("analyst_reports") or []
    debates, msgs = {}, []
    for symbol in (state.get("symbols") or []):
        mine = [r for r in reports if r.get("symbol") == symbol]
        by_kind = {"symbol": symbol}
        for r in mine:
            kind = r.get("analyst")
            if kind in _ANALYST_KINDS:
                by_kind[kind] = r
        verdict = _call_debate(by_kind, symbol, db_path)
        debates[symbol] = verdict
        msgs.append(f"debate {symbol}: winner "
                    f"{verdict.get('winner') or 'none'} — "
                    f"{verdict.get('verdict', '')[:100]}")
    return {"analysts_done": True, "debate_done": True, "debate": debates,
            "messages": [AIMessage(content="; ".join(msgs))]}


# ---------------------------------------------------------------------------
# Trader — planner.propose_plan. Proposes only; never places a trade.
# ---------------------------------------------------------------------------

def trader(state):
    """Propose a trade plan for the run's symbols/mode (plan-only path:
    fresh bars, same strategy evaluation + risk sizing as the planner
    loop, zero trades placed). The debate verdicts are passed in so a
    proposal contradicting the debate winner is flagged and its
    confidence halved — the PM still makes the final call."""
    db_path = state.get("db_path")
    try:
        plan = planner.propose_plan(
            {"mode": state["mode"], "symbols": list(state["symbols"])},
            reasoner_name=state.get("reasoner") or "auto",
            db_path=db_path, debate=state.get("debate") or {})
    except Exception as exc:
        _note(f"multi-agent trader failed: {exc}", db_path)
        return {"trader_done": True, "proposals": [], "evaluated": [],
                "capital": 0.0,
                "messages": [AIMessage(
                    content=f"trader: propose_plan failed: {exc} — no "
                            "proposals, nothing to execute.")]}
    props = plan.get("proposals") or []
    desc = ("; ".join(
        f"{p['side']} {p['qty']} {p['symbol']} @ Rs {p['entry']:.2f} "
        f"stop {p.get('stop')} target {p.get('target')} via "
        f"{p.get('strategy')} ({p.get('sizing')})" for p in props)
        or "no actionable trade")
    return {"trader_done": True, "proposals": props,
            "evaluated": plan.get("evaluated") or [],
            "capital": float(plan.get("capital") or 0.0),
            "messages": [AIMessage(
                content=f"trader: proposed {len(props)} trade(s) — {desc}. "
                        "Proposals only; no trade placed.")]}


# ---------------------------------------------------------------------------
# Risk agent — the ONLY agent allowed to veto a trade.
# ---------------------------------------------------------------------------

def risk_agent(state):
    """Check limits and sizing for the plan, and vet each proposed trade.

    A run-level veto (capital / daily-loss / consecutive-loss /
    max-trades) is appended to ``risk_vetoes`` AND written to the journal
    with the reason — that vetoes the whole run. Per-proposal vetting
    failures (zero qty, target below the 1.5R minimum, position cap)
    live in ``risk_approvals`` and the journal, not in ``risk_vetoes``:
    they veto that proposal only, and the PM decides on them. Only
    capital / daily-loss / consecutive-loss / max-trades failures veto;
    a failure on session-clock checks only is a time note (see
    _TIME_CHECK_NAMES) because the planner re-enforces the session gate
    per trade."""
    db_path = state.get("db_path")
    try:
        import risk
    except ImportError:
        _note("multi-agent risk agent skipped: risk.py not available",
              db_path)
        return {"risk_done": True, "approved": False,
                "risk_approvals": [
                    {"symbol": p.get("symbol"), "side": p.get("side"),
                     "approved": False,
                     "reasons": ["risk.py unavailable — plan NOT approved"]}
                    for p in (state.get("proposals") or [])],
                "messages": [AIMessage(
                    content="risk_agent: risk.py unavailable — plan NOT "
                            "approved, executor will not run.")]}
    from portfolio import Portfolio
    capital, day_pnl, trades_today = 100000.0, 0.0, 0
    try:
        pf = Portfolio(db_path=db_path,
                       mode="intraday" if state["mode"] == "intraday"
                       else "delivery")
        capital = float(pf.get_state().get("cash") or capital)
        day_pnl = float(pf.day_pnl() or 0.0)
        trades_today = int(pf.trades_today() or 0)
    except Exception as exc:
        _note(f"multi-agent risk agent: portfolio read failed: {exc}",
              db_path)
    limits = risk.check_limits({
        "capital": capital, "day_pnl": day_pnl,
        "trades_today": trades_today, "consecutive_losses": 0,
        "mode": state["mode"]})
    failed = [c["name"] for c in (limits.get("checks") or [])
              if not c.get("ok")]
    veto_names = [n for n in failed if n in _VETO_CHECK_NAMES]
    time_only = bool(failed) and not veto_names

    # Reference sizing at a 1% stop distance on the latest close, for the
    # first symbol. The trader re-sizes per live signal/stop; this is
    # only the risk agent's own sizing check (fixed-fractional, and
    # half-Kelly with no measured expectancy, which falls back to the
    # same fixed-fractional size by design).
    sizing = None
    try:
        import market
        bars = market.get_daily(state["symbols"][0], "3mo")
        if bars:
            entry = float(bars[-1]["close"])
            stop = round(entry * 0.99, 2)
            sizing = {
                "symbol": state["symbols"][0], "entry": entry, "stop": stop,
                "size_position_qty": risk.size_position(
                    capital, 0.005, entry, stop),
                "half_kelly_qty": risk.half_kelly_qty(
                    capital, None, None, None, entry, stop),
            }
    except Exception as exc:
        sizing = {"error": str(exc)}

    if veto_names:
        veto = {"reason": limits.get("reason", "blocked"),
                "failed_checks": failed,
                "capital": capital, "day_pnl": day_pnl,
                "trades_today": trades_today, "sizing": sizing}
        try:
            journal.log("rejection", state["symbols"][0] if state["symbols"] else "",
                        f"multi-agent risk veto: {veto['reason']} "
                        f"(failed checks: {', '.join(failed)})",
                        db_path=db_path)
        except Exception:
            pass
        return {"risk_done": True, "approved": False,
                "risk_vetoes": [veto],
                "risk_approvals": [
                    {"symbol": p.get("symbol"), "side": p.get("side"),
                     "approved": False,
                     "reasons": [f"run-level risk veto: {veto['reason']}"]}
                    for p in (state.get("proposals") or [])],
                "messages": [AIMessage(
                    content=f"risk_agent: VETO — {veto['reason']} "
                            f"(failed checks: {', '.join(failed)}). "
                            "Veto journalled; supervisor must not route "
                            "to executor.")]}

    # Per-proposal vetting (run-level limits passed).
    approvals = []
    for p in (state.get("proposals") or []):
        reasons, ok = [], True
        if int(p.get("qty") or 0) <= 0:
            ok = False
            reasons.append("qty is zero — cannot size the trade")
        if p.get("kind") == "entry":
            entry, stop, target = p.get("entry"), p.get("stop"), p.get("target")
            if entry and stop and target and entry != stop:
                rr = abs(target - entry) / abs(entry - stop)
                if rr < 1.5:
                    ok = False
                    reasons.append(f"target {rr:.2f}R is below the 1.5R "
                                   "minimum")
            notional = (p.get("qty") or 0) * (p.get("entry") or 0)
            if capital and notional > 0.25 * capital:
                ok = False
                reasons.append(
                    f"position cap: notional Rs {notional:,.2f} exceeds "
                    f"25% of capital Rs {capital:,.2f}")
            if not reasons:
                reasons.append("sized, bracket >= 1.5R, within position cap")
        else:  # exit (SELL / COVER): risk-reducing; qty is the check.
            if not reasons:
                reasons.append("exit of an open position, qty ok")
        approvals.append({"symbol": p.get("symbol"), "side": p.get("side"),
                          "approved": ok, "reasons": reasons})
        if not ok:
            try:
                journal.log("rejection", p.get("symbol") or "",
                            f"multi-agent risk veto on proposal "
                            f"{p.get('side')} {p.get('symbol')}: "
                            f"{'; '.join(reasons)}", db_path=db_path)
            except Exception:
                pass
    note = ""
    if time_only:
        note = (f" Time note (not a veto): {limits.get('reason')} — the "
                "planner re-enforces the session gate per trade.")
    vetted = "; ".join(
        f"{a['side']} {a['symbol']}: {'ok' if a['approved'] else 'VETOED'}"
        for a in approvals) or "no proposals to vet"
    return {"risk_done": True, "approved": True,
            "risk_approvals": approvals,
            "messages": [AIMessage(
                content=f"risk_agent: limits ok ({limits.get('reason')}) — "
                        f"capital Rs {capital:,.2f}, day P&L "
                        f"Rs {day_pnl:,.2f}, {trades_today} trade(s) today; "
                        f"sizing {sizing}. Proposals vetted: {vetted}.{note}")]}


# ---------------------------------------------------------------------------
# Portfolio Manager — the fund boss. Final approve/reject on evidence.
# ---------------------------------------------------------------------------

def _oos_record(strategy_name, db_path=None):
    """The RECORDED out-of-sample evidence for a strategy, or None.

    Reads the strategies table ``backtest_json`` (the combined shape
    research.py stores: {"plain", "walkforward", "verdict",
    "walkforward_note"}). Returns {"has_oos": bool, "verdict",
    "oos_expectancy_rs", "oos_round_trips", "wfe", "plain_verdict",
    "status", "note"} — or None when no row / no usable record exists.
    Never runs a backtest: the PM decides on recorded evidence only.
    """
    try:
        import db as _db
        conn = _db.init_db(db_path)
        try:
            row = conn.execute(
                "SELECT backtest_json, status FROM strategies WHERE name = ?",
                (strategy_name,)).fetchone()
        finally:
            conn.close()
    except Exception:
        return None
    if row is None or not row[0]:
        return None
    try:
        stored = json.loads(row[0])
    except (ValueError, TypeError):
        return None
    if not isinstance(stored, dict):
        return None
    wf = stored.get("walkforward")
    if isinstance(wf, dict):
        agg = wf.get("aggregate_oos") or {}
        return {"has_oos": True, "verdict": wf.get("verdict"),
                "oos_expectancy_rs": agg.get("oos_expectancy_rs"),
                "oos_round_trips": agg.get("oos_round_trips"),
                "wfe": wf.get("walkforward_efficiency"),
                "plain_verdict": (stored.get("plain") or {}).get("verdict"),
                "status": row[1],
                "note": stored.get("walkforward_note") or ""}
    plain = stored.get("plain") if isinstance(stored.get("plain"), dict) \
        else stored
    return {"has_oos": False, "verdict": None,
            "oos_expectancy_rs": None, "oos_round_trips": None,
            "wfe": None, "plain_verdict": plain.get("verdict"),
            "status": row[1],
            "note": stored.get("walkforward_note")
                    or "no walk-forward leg recorded"}


def portfolio_manager(state):
    """Final approve/reject for each proposed trade and for the run.

    Decides on recorded evidence only — never on a fresh backtest, never
    on invented numbers:

      1. risk veto -> REJECT (the PM cannot override a risk veto);
      2. no recorded backtest at all for the strategy -> REJECT;
      3. a record with no out-of-sample leg -> REJECT (a plain backtest
         alone is not evidence the strategy works out of sample);
      4. OOS verdict != PASS, or OOS expectancy <= 0 -> REJECT;
      5. the debate winner contradicts the proposal's direction, the
         debate tied, or there is no debate verdict -> REJECT;
      6. position-limit breach (notional > 25% of capital) -> REJECT.

    Exits (SELL / COVER of an open position) skip checks 2–5 — closing
    a position is risk-reducing — and are approved on the risk agent's
    say-so alone. Every decision + reason is written to the journal and
    into state (``pm_decisions``); the approved subset goes to
    ``approved_proposals``, which is the ONLY thing the executor may
    place. A rejection routes to the critic, never to the executor.
    """
    db_path = state.get("db_path")
    proposals = state.get("proposals") or []
    debate = state.get("debate") or {}
    risk_map = {(r.get("symbol"), r.get("side")): r
                for r in (state.get("risk_approvals") or [])}
    capital = float(state.get("capital") or 0.0)
    if not proposals:
        _note("portfolio_manager: no proposals to decide on — nothing to "
              "approve", db_path)
        return {"pm_done": True, "pm_decisions": [],
                "approved_proposals": [], "approved": False,
                "messages": [AIMessage(
                    content="portfolio_manager: no proposals — nothing to "
                            "approve, nothing for the executor.")]}
    decisions, approved = [], []
    for p in proposals:
        reasons, ok = [], True
        ra = risk_map.get((p.get("symbol"), p.get("side")))
        if ra is None:
            ok = False
            reasons.append("no risk-agent decision recorded for this "
                           "proposal")
        elif not ra.get("approved"):
            ok = False
            reasons.append("risk veto: "
                           + "; ".join(ra.get("reasons") or ["risk check "
                                                             "failed"]))
        else:
            reasons.append("risk agent approved")
        if ok and p.get("kind") != "exit":
            strat = p.get("strategy") or ""
            oos = _oos_record(strat, db_path)
            if oos is None:
                ok = False
                reasons.append(f"no recorded backtest at all for strategy "
                               f"{strat!r} — no OOS evidence")
            elif not oos["has_oos"]:
                ok = False
                reasons.append(
                    f"no out-of-sample record for {strat} (plain verdict "
                    f"{oos['plain_verdict']}, {oos['note']}) — cannot "
                    "approve without OOS evidence")
            elif oos["verdict"] != "PASS":
                ok = False
                reasons.append(
                    f"OOS verdict {oos['verdict']} for {strat} (OOS "
                    f"expectancy Rs {oos['oos_expectancy_rs']}, "
                    f"{oos['oos_round_trips']} OOS round trips, "
                    f"WFE {oos['wfe']})")
            elif (oos["oos_expectancy_rs"] or 0) <= 0:
                ok = False
                reasons.append(
                    f"OOS expectancy Rs {oos['oos_expectancy_rs']} <= 0 "
                    f"for {strat}")
            else:
                reasons.append(
                    f"OOS PASS for {strat} (expectancy Rs "
                    f"{oos['oos_expectancy_rs']}, "
                    f"{oos['oos_round_trips']} RT, WFE {oos['wfe']})")
            d = debate.get(p.get("symbol")) if isinstance(debate, dict) \
                else None
            winner = str((d or {}).get("winner") or "").lower() \
                if isinstance(d, dict) else ""
            if ok and not winner:
                ok = False
                reasons.append("no debate verdict for this symbol (debate "
                               "inconclusive or unavailable) — thin evidence")
            elif ok and winner == "tie":
                ok = False
                reasons.append("debate tied — no conviction either way")
            elif ok and ((p.get("side") == "BUY" and winner == "bear")
                         or (p.get("side") == "SHORT" and winner == "bull")):
                ok = False
                reasons.append(f"debate winner is {winner} — contradicts a "
                               f"{p.get('side')} proposal")
            elif ok:
                reasons.append(f"debate winner {winner} aligns with "
                               f"{p.get('side')}")
        if ok and p.get("kind") == "entry" and capital:
            notional = (p.get("qty") or 0) * (p.get("entry") or 0)
            if notional > 0.25 * capital:
                ok = False
                reasons.append(
                    f"position cap: notional Rs {notional:,.2f} exceeds 25% "
                    f"of capital Rs {capital:,.2f}")
            else:
                reasons.append(
                    f"within position cap (notional Rs {notional:,.2f} <= "
                    f"25% of capital)")
        if ok and int(p.get("qty") or 0) <= 0:
            ok = False
            reasons.append("qty is zero — cannot size the trade")
        decision = {"symbol": p.get("symbol"), "side": p.get("side"),
                    "strategy": p.get("strategy"),
                    "decision": "approved" if ok else "rejected",
                    "reasons": reasons,
                    "proposal": {k: p.get(k) for k in
                                 ("symbol", "side", "qty", "entry", "stop",
                                  "target", "strategy", "confidence",
                                  "sizing", "kind")}}
        decisions.append(decision)
        if ok:
            approved.append(p)
        try:
            journal.log("review" if ok else "rejection",
                        p.get("symbol") or "",
                        f"portfolio_manager {'APPROVED' if ok else 'REJECTED'} "
                        f"{p.get('side')} {p.get('qty')} {p.get('symbol')} "
                        f"via {p.get('strategy')}: {'; '.join(reasons)}",
                        db_path=db_path)
        except Exception:
            pass
    msg = "; ".join(
        f"{d['side']} {d['symbol']}: {d['decision'].upper()} "
        f"({'; '.join(d['reasons'])})" for d in decisions)
    return {"pm_done": True, "pm_decisions": decisions,
            "approved_proposals": approved, "approved": bool(approved),
            "messages": [AIMessage(
                content=f"portfolio_manager: {len(approved)}/{len(proposals)} "
                        f"proposal(s) approved — {msg}")]}


# ---------------------------------------------------------------------------
# Orchestrator — TradingTeam-style IR program (ir.py).
#
# Runs after the portfolio manager, before the executor checkpoint. It
# generates the per-decision IR program from the meta agent's team and
# the current market state, then executes it with a dispatch whose
# agent steps return the RECORDED outputs of the graph nodes that
# already ran (analysts, debate, trader, risk, PM) — the agents are
# never re-run inside the program. The deterministic primitives run
# live: weighted_vote over the analyst scores, require_evidence per
# proposed strategy, veto_if on the risk veto, cap_position per
# approved proposal. The program + inputs + outputs are stored in
# ``ir_programs`` (replayable via ir.replay_program).
#
# The program stops before its executor step (confirm is never passed
# here — the graph's own human-in-the-loop checkpoint governs
# execution), so steps after the executor in the program (critic,
# innovator, memory) are recorded as not-yet-run; they run as graph
# nodes afterwards. If a primitive contradicts the PM — a PM-approved
# proposal whose require_evidence fails, or a recorded risk veto —
# the proposal is removed from ``approved_proposals``, the
# contradiction is journalled, and ``ir_veto`` is set: the supervisor
# then routes to the critic, never to the executor. A cap_position
# that shrinks a proposal's qty is applied to the approved proposal
# and journalled.
# ---------------------------------------------------------------------------

def _orchestrator_recorded_dispatch(state):
    """Dispatch for ir.execute_program whose agent steps return the
    graph nodes' RECORDED outputs (never re-running an agent). Each
    callable takes (inputs, context) as ir.py expects."""
    reports = state.get("analyst_reports") or []
    debate = state.get("debate") or {}
    proposals = state.get("proposals") or []
    evaluated = state.get("evaluated") or []
    risk_vetoes = state.get("risk_vetoes") or []
    risk_approvals = state.get("risk_approvals") or []
    pm_decisions = state.get("pm_decisions") or []
    approved = state.get("approved_proposals") or []

    def _analyst(kind):
        def fn(inputs, context):
            for r in reports:
                if r.get("analyst") == kind:
                    return dict(r)
            return {"skipped": True, "analyst": kind,
                    "reason": "no recorded report for this analyst — "
                              "recorded, nothing invented"}
        return fn

    def _debate(inputs, context):
        symbol = (inputs or {}).get("symbol")
        if symbol and isinstance(debate.get(symbol), dict):
            return dict(debate[symbol])
        return {"skipped": True, "reason": "no recorded debate verdict"}

    def _trader(inputs, context):
        return {"proposals": proposals, "evaluated": evaluated}

    def _risk(inputs, context):
        return {"vetoed": bool(risk_vetoes),
                "risk_vetoes": risk_vetoes,
                "risk_approvals": risk_approvals}

    def _pm(inputs, context):
        out = {"pm_decisions": pm_decisions,
               "approved_proposals": approved,
               "approved": bool(approved)}
        if not proposals:
            out["reason"] = ("no proposals to decide on — nothing to "
                             "approve")
        return out

    def _later(name):
        # Same skip-marker shape as ir._skip, so a stored program and
        # its replay describe the same skip the same way.
        def fn(inputs, context):
            return {"skipped": True, "agent": name,
                    "reason": f"{name} runs as a graph node after the "
                              "checkpoint, not inside the IR program"}
        return fn

    def _critic(inputs, context):
        # Match ir._call_critic's skip exactly when there is no run to
        # diagnose (the only case at orchestrator time — the executor
        # has not opened a run row yet), so a live replay of the
        # program describes the same skip the same way.
        if not state.get("run_id"):
            return {"skipped": True, "agent": "critic",
                    "reason": "no run_id — nothing to diagnose"}
        return {"skipped": True, "agent": "critic",
                "reason": "critic runs as a graph node after the "
                          "checkpoint, not inside the IR program"}

    dispatch = {"debate": _debate, "trader": _trader,
                "risk_agent": _risk, "portfolio_manager": _pm,
                "executor": _later("executor"),
                "critic": _critic,
                "innovator": _later("innovator"),
                "memory_agent": _later("memory_agent"),
                "researcher": _later("researcher"),
                "meta_agent": _later("meta_agent"),
                "reflection_agent": _later("reflection_agent")}
    for kind in _ANALYST_KINDS:
        dispatch[f"{kind}_analyst"] = _analyst(kind)
    return dispatch


def orchestrator(state):
    """Generate + execute the IR program for this decision (see the
    section header above). Returns the program id, its outputs, and
    ``ir_veto`` when a primitive contradicts the PM's approval."""
    import uuid as _uuid
    db_path = state.get("db_path")
    symbols = list(state.get("symbols") or [])
    mode = state.get("mode") or "intraday"
    proposals = list(state.get("proposals") or [])
    approved = list(state.get("approved_proposals") or [])
    try:
        import ir as _ir
    except ImportError:
        _note("multi-agent orchestrator skipped: ir.py not available yet",
              db_path)
        return {"orchestrator_done": True, "ir_program_id": None,
                "ir_outputs": {}, "ir_veto": False,
                "messages": [AIMessage(
                    content="orchestrator: ir.py unavailable — no IR "
                            "program generated, run continues without "
                            "the IR check.")]}
    decision_id = f"multi-{_uuid.uuid4().hex[:12]}"
    decision = {"symbol": symbols[0] if symbols else "TCS.NS",
                "symbols": symbols, "mode": mode,
                "capital": float(state.get("capital") or 0.0),
                "decision_id": decision_id, "proposals": proposals,
                "goal": state.get("goal") or "",
                "run_id": state.get("run_id")}
    team = state.get("team_assembly") or {}
    market_state = state.get("market_state") or {}
    try:
        program = _ir.generate_program(decision, market_state, team,
                                       db_path=db_path)
        result = _ir.execute_program(
            program,
            {"decision_id": decision_id,
             "symbol": decision["symbol"], "mode": mode,
             "market_state": market_state, "team": team,
             "confirm": False},
            db_path=db_path,
            dispatch=_orchestrator_recorded_dispatch(state))
    except Exception as exc:
        _note(f"multi-agent orchestrator failed: {exc}", db_path)
        return {"orchestrator_done": True, "ir_program_id": None,
                "ir_outputs": {}, "ir_veto": False,
                "messages": [AIMessage(
                    content=f"orchestrator failed: {exc} — no IR program "
                            "executed, run continues without the IR "
                            "check.")]}
    outputs = result.get("outputs") or {}
    program_id = result.get("program_id")
    ir_veto, msgs, dropped = False, [], []
    # Contradiction 1: a PM-approved proposal whose evidence gate fails.
    for p in list(approved):
        ev = outputs.get(f"evidence_{p.get('strategy') or ''}")
        if isinstance(ev, dict) and ev.get("passed") is False:
            approved = [a for a in approved if a is not p]
            dropped.append(p)
            ir_veto = True
            reason = (f"IR require_evidence failed for "
                      f"{p.get('strategy')}: {ev.get('reason')}")
            msgs.append(f"orchestrator: DROPPED {p.get('side')} "
                        f"{p.get('symbol')} — {reason}")
            try:
                journal.log("rejection", p.get("symbol") or "",
                            f"orchestrator IR veto: PM-approved "
                            f"{p.get('side')} {p.get('symbol')} via "
                            f"{p.get('strategy')} dropped — {reason}",
                            db_path=db_path)
            except Exception:
                pass
    # Contradiction 2: a recorded risk veto (the veto_if primitive).
    veto_out = outputs.get("veto")
    if isinstance(veto_out, dict) and veto_out.get("vetoed"):
        ir_veto = True
        msgs.append("orchestrator: veto_if fired — recorded risk veto; "
                    "executor will not run")
    # Caps: apply a cap_position that shrinks an approved proposal.
    steps_by_key = {s.get("output_key"): s for s in (program or [])
                    if isinstance(s, dict)}
    for key, out in outputs.items():
        if not (isinstance(key, str) and key.startswith("cap_")
                and isinstance(out, dict)):
            continue
        step = steps_by_key.get(key) or {}
        step_inputs = step.get("inputs") or {}
        capped_qty = out.get("qty")
        for p in approved:
            if (p.get("symbol") == step_inputs.get("symbol")
                    and p.get("side") == step_inputs.get("side")
                    and p.get("strategy") == step_inputs.get("strategy")
                    and isinstance(capped_qty, int)
                    and capped_qty < int(p.get("qty") or 0)):
                old_qty = int(p.get("qty"))
                p["qty"] = capped_qty
                msgs.append(f"orchestrator: cap_position shrank "
                            f"{p.get('side')} {p.get('symbol')} "
                            f"{old_qty} -> {capped_qty} "
                            f"({out.get('method')})")
                try:
                    journal.log("review", p.get("symbol") or "",
                                f"orchestrator IR cap: {p.get('side')} "
                                f"{p.get('symbol')} qty {old_qty} -> "
                                f"{capped_qty} ({out.get('method')})",
                                db_path=db_path)
                except Exception:
                    pass
    status = result.get("status")
    msg = (f"orchestrator: IR program {program_id} ({len(program)} "
           f"steps) executed, status {status}"
           + (f", stopped before {result.get('stopped_before')}"
              if result.get("stopped_before") else "")
           + (", IR VETO — approval contradicted, executor will not run"
              if ir_veto else ", no contradiction with the PM"))
    msgs.insert(0, msg)
    try:
        journal.log("review", symbols[0] if symbols else "",
                    msg + (" Dropped: " + "; ".join(
                        f"{p.get('side')} {p.get('symbol')} via "
                        f"{p.get('strategy')}" for p in dropped)
                        if dropped else ""),
                    db_path=db_path)
    except Exception:
        pass
    return {"orchestrator_done": True, "ir_program_id": program_id,
            "ir_outputs": _as_jsonable(outputs), "ir_veto": ir_veto,
            "approved_proposals": approved,
            "messages": [AIMessage(content="; ".join(msgs))]}


# ---------------------------------------------------------------------------
# Executor — places ONLY the PM-approved proposals. Guarded by the
# human-in-the-loop checkpoint (interrupt_before=["executor"]).
# ---------------------------------------------------------------------------

def _open_run_row(state, db_path):
    """Insert a runs row for the executor's fills; returns the run id."""
    import db as _db
    conn = _db.init_db(db_path)
    try:
        cur = conn.execute(
            "INSERT INTO runs (started_ts, ended_ts, goal, mode, steps,"
            " status, summary_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (_now(), None, state.get("goal") or "", state.get("mode") or "",
             int(state.get("step_count") or 0), "running", None))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def _close_run_row(run_id, status, summary, db_path):
    """Close the executor's runs row. Never raises."""
    try:
        import db as _db
        conn = _db.init_db(db_path)
        try:
            conn.execute(
                "UPDATE runs SET ended_ts = ?, steps = ?, status = ?,"
                " summary_json = ? WHERE id = ?",
                (_now(), 0, status, json.dumps(summary, default=str),
                 run_id))
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


def executor(state):
    """Place the PM-approved proposals as paper trades — nothing else.

    Each approved proposal is placed via portfolio.py (BUY / SHORT /
    SELL / COVER, with its bracket stop/target); a placement failure is
    journalled as a rejection and does not stop the other proposals.
    A proposal the PM did not approve is never placed — the executor
    only ever sees ``approved_proposals``. This is the node
    interrupt_before=["executor"] guards."""
    db_path = state.get("db_path")
    approved = state.get("approved_proposals") or []
    if not approved:
        return {"executed": True,
                "messages": [AIMessage(
                    content="executor: no approved proposals — nothing "
                            "placed.")]}
    from portfolio import Portfolio
    try:
        pf = Portfolio(db_path=db_path,
                       mode="intraday" if state["mode"] == "intraday"
                       else "delivery")
    except Exception as exc:
        _note(f"multi-agent executor failed: portfolio unavailable: {exc}",
              db_path)
        return {"executed": True, "error": str(exc), "status": "failed",
                "messages": [AIMessage(
                    content=f"executor: portfolio unavailable: {exc}")]}
    run_id = _open_run_row(state, db_path)
    trades, msgs = [], []
    for p in approved:
        side = str(p.get("side") or "").upper()
        sym, qty = p.get("symbol"), int(p.get("qty") or 0)
        try:
            if side == "BUY":
                res = pf.buy(sym, qty, float(p["entry"]),
                             stop=p.get("stop"), target=p.get("target"),
                             strategy=p.get("strategy") or "",
                             reason=p.get("reason") or "",
                             mode=state["mode"])
            elif side == "SHORT":
                res = pf.short(sym, qty, float(p["entry"]),
                               stop=p.get("stop"), target=p.get("target"),
                               strategy=p.get("strategy") or "",
                               reason=p.get("reason") or "",
                               mode=state["mode"])
            elif side == "SELL":
                res = pf.sell(sym, qty, float(p["entry"]),
                              reason=p.get("reason") or "",
                              strategy=p.get("strategy") or "")
            elif side == "COVER":
                res = pf.cover(sym, qty, float(p["entry"]),
                               reason=p.get("reason") or "",
                               strategy=p.get("strategy") or "")
            else:
                res = {"ok": False,
                       "reason": f"unknown side {side!r} — not placed"}
        except Exception as exc:
            res = {"ok": False, "reason": str(exc)}
        if res.get("ok"):
            trade = {"symbol": sym, "side": side, "qty": qty,
                     "price": p.get("entry"), "strategy": p.get("strategy"),
                     "reason": p.get("reason") or ""}
            trades.append(trade)
            msgs.append(f"executor: placed {side} {qty} {sym} @ "
                        f"Rs {p.get('entry')} via {p.get('strategy')}")
            try:
                journal.log_fill(
                    sym or "",
                    f"PM-approved {side} {qty} {sym} @ Rs {p.get('entry')} "
                    f"via {p.get('strategy')} (run {run_id})",
                    db_path=db_path)
            except Exception:
                pass
        else:
            msgs.append(f"executor: {side} {qty} {sym} FAILED: "
                        f"{res.get('reason')}")
            try:
                journal.log_rejection(
                    sym or "",
                    f"PM-approved {side} {qty} {sym} could not be placed: "
                    f"{res.get('reason')}", db_path=db_path)
            except Exception:
                pass
    _close_run_row(run_id, "pass" if trades else "fail",
                   {"trades": trades, "approved_proposals": approved},
                   db_path)
    return {"executed": True, "run_id": run_id, "trades": trades,
            "status": "executed",
            "messages": [AIMessage(
                content=f"executor: run {run_id} — {len(trades)}/"
                        f"{len(approved)} approved proposal(s) placed as "
                        f"paper trades. " + "; ".join(msgs))]}


# ---------------------------------------------------------------------------
# Critic — diagnosis.diagnose_backtest / diagnose_run (lazy, optional).
# A failed strategy diagnosis may set a pending innovation.
# ---------------------------------------------------------------------------

def critic(state):
    """Diagnose the latest backtest report in state and/or the run, and
    turn recommendations into lessons. If diagnosis.py is not present
    (sibling workstream still building it), skip with a journal note.

    New: variants the innovator produced are diagnosed from their
    recorded walk-forward report (once each). A NEW failed diagnosis
    whose strategy still has mutation rounds left sets
    ``pending_innovation`` — the supervisor may then route to the
    innovator (bounded: at most MAX_MUTATION_ROUNDS rounds per strategy
    per run); when the bound is hit the critic records that in the
    journal instead of setting another round."""
    db_path = state.get("db_path")
    try:
        import diagnosis
    except ImportError:
        _note("multi-agent critic skipped: diagnosis.py not available yet",
              db_path)
        return {"critic_done": True,
                "messages": [AIMessage(
                    content="critic: diagnosis.py unavailable — skipped "
                            "with a journal note.")]}
    diagnoses = list(state.get("diagnoses") or [])
    already = {d.get("strategy") for d in diagnoses
               if isinstance(d, dict)}
    new_diagnoses, lessons, msgs = [], [], []
    run_id = state.get("run_id")
    run_diagnosed = bool(state.get("run_diagnosed"))
    if run_id and not run_diagnosed:
        try:
            d = diagnosis.diagnose_run(run_id, db_path=db_path)
            if d:
                new_diagnoses.append(_as_jsonable(d))
                msgs.append(f"critic: diagnose_run({run_id}) recorded")
        except Exception as exc:
            msgs.append(f"critic: diagnose_run({run_id}) failed: {exc}")
        run_diagnosed = True
    for rep in (state.get("research_reports") or []):
        bt = rep.get("backtest") if isinstance(rep, dict) else None
        if not bt or rep.get("name") in already:
            continue
        try:
            d = diagnosis.diagnose_backtest(
                bt, strategy_name=rep.get("name"), db_path=db_path)
            if d:
                new_diagnoses.append(_as_jsonable(d))
                msgs.append(
                    f"critic: diagnose_backtest({rep.get('name')}) recorded")
        except Exception as exc:
            msgs.append(f"critic: diagnose_backtest failed: {exc}")
    # Variants from the innovator, diagnosed once each. The innovator
    # already diagnoses + stores each variant (diagnosis_id) when it
    # tests it, so the critic loads that stored diagnosis from the DB
    # instead of re-diagnosing; a variant carrying a full walk-forward
    # report dict (other innovator shapes) is diagnosed directly.
    innovations = list(state.get("innovations") or [])
    for i, var in enumerate(innovations):
        if not isinstance(var, dict) or var.get("diagnosed"):
            continue
        vname = var.get("variant_name") or var.get("variant") \
            or var.get("name")
        loaded = None
        if var.get("diagnosis_id") and hasattr(diagnosis, "get_diagnoses"):
            try:
                rows = diagnosis.get_diagnoses(subject=vname,
                                               db_path=db_path) or []
                if rows:
                    row = rows[0]
                    loaded = {"strategy": vname,
                              "subject": vname,
                              "verdict": row.get("verdict"),
                              "summary": row.get("summary"),
                              "recommendations":
                                  row.get("recommendations_json") or [],
                              "kind": row.get("kind") or "walkforward",
                              "diagnosis_id": row.get("id"),
                              "already_stored": True}
            except Exception as exc:
                msgs.append(f"critic: loading diagnosis for {vname} "
                            f"failed: {exc}")
        if loaded is not None:
            new_diagnoses.append(loaded)
            msgs.append(f"critic: variant {vname} diagnosis loaded "
                        f"(stored id {loaded.get('diagnosis_id')}, verdict "
                        f"{loaded.get('verdict')})")
            innovations[i] = dict(var, diagnosed=True)
            continue
        wf = var.get("walkforward") or var.get("backtest")
        if not isinstance(wf, dict):
            innovations[i] = dict(var, diagnosed=True)
            msgs.append(f"critic: variant {vname} has no stored diagnosis "
                        "or walk-forward report — nothing to diagnose")
            continue
        try:
            d = diagnosis.diagnose_backtest(
                wf, strategy_name=vname, db_path=db_path)
            if d:
                new_diagnoses.append(_as_jsonable(d))
                msgs.append(f"critic: diagnose_backtest({vname}) recorded")
        except Exception as exc:
            msgs.append(f"critic: diagnose_backtest(variant) failed: {exc}")
        innovations[i] = dict(var, diagnosed=True)
    for d in new_diagnoses:
        if not isinstance(d, dict):
            continue
        diagnoses.append(d)
        for rec in (d.get("recommendations") or d.get("lessons") or []):
            text = rec if isinstance(rec, str) else json.dumps(
                _as_jsonable(rec), default=str)
            lessons.append({"source": "critic",
                            "what_failed": text,
                            "symbol": "",
                            "setup": d.get("strategy")
                                     or d.get("subject") or ""})
        try:
            if hasattr(diagnosis, "store_diagnosis") \
                    and not d.get("already_stored"):
                diagnosis.store_diagnosis(d, db_path=db_path)
        except Exception:
            pass
    # Pending innovation: the first NEW failed diagnosis whose strategy
    # still has mutation rounds left.
    pending = None
    rounds = dict(state.get("mutation_rounds") or {})
    for d in new_diagnoses:
        if not isinstance(d, dict):
            continue
        strat = d.get("strategy") or d.get("subject")
        if not strat or str(d.get("verdict", "")).upper() != "FAIL":
            continue
        if int(rounds.get(strat, 0)) >= MAX_MUTATION_ROUNDS:
            _note(f"multi-agent critic: mutation bound "
                  f"({MAX_MUTATION_ROUNDS} rounds) reached for {strat} — "
                  "no further rounds", db_path)
            msgs.append(f"critic: mutation bound reached for {strat}")
            continue
        pending = {"strategy": strat, "diagnosis": d}
        msgs.append(f"critic: failed strategy {strat} queued for "
                    f"innovation (round {int(rounds.get(strat, 0)) + 1} of "
                    f"{MAX_MUTATION_ROUNDS})")
        break
    if not msgs:
        msgs.append("critic: no backtest report or run to diagnose")
    return {"critic_done": True, "diagnoses": diagnoses,
            "lessons": lessons, "innovations": innovations,
            "pending_innovation": pending,
            "run_diagnosed": run_diagnosed,
            "messages": [AIMessage(content="; ".join(msgs))]}


# ---------------------------------------------------------------------------
# Innovator — innovator.mutate on a diagnosed strategy (lazy, optional).
# ---------------------------------------------------------------------------

def innovator(state):
    """Mutate the diagnosed strategy pending innovation, bounded to
    MAX_MUTATION_ROUNDS rounds per strategy per run. ``innovator.mutate``
    runs its own internal loop (up to the remaining rounds) and returns
    {"baseline", "rounds", "variants", "kept", "best_variant", ...} with
    a real walk-forward number per variant; the variants' results go
    into state (``innovations``) and the journal, and the critic is
    re-run (critic_done=False) so the variants' stored diagnoses get
    loaded. If innovator.py is not present, skip with a journal note."""
    db_path = state.get("db_path")
    pending = state.get("pending_innovation") or {}
    strategy = pending.get("strategy")
    diagnosis = pending.get("diagnosis") or {}
    rounds = dict(state.get("mutation_rounds") or {})
    if not strategy:
        return {"messages": [AIMessage(
            content="innovator: nothing pending — skipped.")]}
    used = int(rounds.get(strategy, 0))
    if used >= MAX_MUTATION_ROUNDS:
        _note(f"multi-agent innovator: mutation bound "
              f"({MAX_MUTATION_ROUNDS} rounds) reached for {strategy} — "
              "stopping with a journal note", db_path)
        return {"pending_innovation": None,
                "messages": [AIMessage(
                    content=f"innovator: mutation bound reached for "
                            f"{strategy} — no further rounds.")]}
    try:
        import innovator as _innov
    except ImportError:
        _note("multi-agent innovator skipped: innovator.py not available yet",
              db_path)
        return {"pending_innovation": None,
                "messages": [AIMessage(
                    content="innovator: innovator.py unavailable — skipped "
                            "with a journal note.")]}
    fn = getattr(_innov, "mutate", None)
    if fn is None:
        _note("multi-agent innovator skipped: innovator.py has no mutate()",
              db_path)
        return {"pending_innovation": None,
                "messages": [AIMessage(
                    content="innovator: innovator.py has no mutate() — "
                            "skipped with a journal note.")]}
    symbols = list(state.get("symbols") or [])
    result, error = None, None
    # Real signature: mutate(strategy, diagnosis, symbols, days=...,
    # max_rounds=..., db_path=...). Older/alternate shapes are tried in
    # turn; a real failure (not a signature mismatch) is recorded.
    attempts = [
        (lambda: fn(strategy, diagnosis, symbols, days=270,
                    max_rounds=remaining, db_path=db_path)),
        (lambda: fn(strategy, diagnosis, symbols)),
        (lambda: fn(strategy, diagnosis)),
        (lambda: fn(strategy)),
    ]
    for attempt in attempts:
        try:
            result = attempt()
            break
        except TypeError as exc:
            error = str(exc)
            continue
        except Exception as exc:
            error = str(exc)
            break
    if result is None or not isinstance(result, dict):
        _note(f"multi-agent innovator: mutate({strategy}) failed: {error}",
              db_path)
        return {"pending_innovation": None,
                "messages": [AIMessage(
                    content=f"innovator: mutate({strategy}) failed: {error}")]}
    variants = result.get("variants") or []
    if isinstance(variants, dict):
        variants = [variants]
    innovations = list(state.get("innovations") or [])
    msgs = []
    for var in variants:
        if not isinstance(var, dict):
            continue
        var = dict(var)
        var.setdefault("base_strategy", strategy)
        innovations.append(_as_jsonable(var))
        s = var.get("summary") or {}
        vname = var.get("variant_name") or var.get("variant") \
            or var.get("name")
        msgs.append(f"innovator: {vname} ({var.get('status')}) — OOS "
                    f"expectancy Rs {s.get('oos_expectancy_rs')} over "
                    f"{s.get('oos_round_trips')} RT, WFE {s.get('wfe')}")
        try:
            journal.log("review", "",
                        f"innovator: {strategy} -> {vname} "
                        f"({var.get('status')}): "
                        f"{var.get('change_made') or ''} OOS expectancy Rs "
                        f"{s.get('oos_expectancy_rs')}, "
                        f"{s.get('oos_round_trips')} RT",
                        db_path=db_path)
        except Exception:
            pass
    done_rounds = len(result.get("rounds") or [])
    if not msgs:
        msgs.append(f"innovator: mutate({strategy}) returned no variants "
                    f"({result.get('stopped_reason') or 'no detail'})")
    else:
        msgs.append(f"innovator: best variant "
                    f"{result.get('best_variant') or 'none'} (baseline OOS "
                    f"expectancy Rs "
                    f"{(result.get('baseline') or {}).get('oos_expectancy_rs')})")
    rounds[strategy] = used + max(done_rounds, 1 if variants else 0)
    return {"innovations": innovations, "mutation_rounds": rounds,
            "pending_innovation": None, "critic_done": False,
            "messages": [AIMessage(content="; ".join(msgs))]}


# ---------------------------------------------------------------------------
# Memory agent — recall, review_run, consolidate when asked.
# ---------------------------------------------------------------------------

def memory_agent(state):
    """Recall lessons/episodes for the goal's symbols, run the post-trade
    review after execution, and consolidate only when the goal asks for
    it ("consolidate" in the goal text)."""
    import learning
    import memory
    db_path = state.get("db_path")
    mem = memory.Memory(db_path)
    lessons, msgs = list(state.get("lessons") or []), []
    for symbol in (state.get("symbols") or []):
        try:
            recalled = mem.recall(symbol, kind="lessons", symbol=symbol,
                                  top_k=3) or []
            for les in recalled:
                lessons.append({k: les.get(k) for k in
                                ("id", "symbol", "setup", "what_failed",
                                 "why", "change") if k in les})
            msgs.append(f"memory_agent: recalled {len(recalled)} lesson(s) "
                        f"for {symbol}")
        except Exception as exc:
            msgs.append(f"memory_agent: recall for {symbol} failed: {exc}")
    run_id = state.get("run_id")
    if run_id:
        try:
            new_lessons = learning.review_run(run_id) or []
            for les in new_lessons:
                lessons.append(dict(les))
            msgs.append(f"memory_agent: review_run({run_id}) wrote "
                        f"{len(new_lessons)} lesson(s)")
        except Exception as exc:
            msgs.append(f"memory_agent: review_run({run_id}) failed: {exc}")
    if "consolidate" in (state.get("goal") or "").lower():
        try:
            result = mem.consolidate()
            msgs.append(f"memory_agent: consolidate done: {result}")
        except Exception as exc:
            msgs.append(f"memory_agent: consolidate failed: {exc}")
    if not msgs:
        msgs.append("memory_agent: nothing to recall or review")
    return {"memory_done": True, "lessons": lessons, "status": "done",
            "messages": [AIMessage(content="; ".join(msgs))]}


# ---------------------------------------------------------------------------
# Reflection agent — score past decisions on subsequent prices
# (reflection.py). Runs after the memory agent, once per run: it hunts
# for recorded decisions that have become scorable (closed paper
# trades, kept-then-retested variants, debate verdicts whose next
# session has closed) and scores them on real subsequent prices. It
# updates the specialist pool (weights / track records / demotions)
# and proposes IR primitive parameter changes (stored in the
# reflection row, never silently applied). Re-running is safe —
# reflection.py scores nothing already reflected.
# ---------------------------------------------------------------------------

def reflection_agent(state):
    """Run one reflection pass over recorded decisions."""
    db_path = state.get("db_path")
    try:
        import reflection as _refl
    except ImportError:
        _note("multi-agent reflection agent skipped: reflection.py not "
              "available yet", db_path)
        return {"reflection_done": True, "reflections": [],
                "messages": [AIMessage(
                    content="reflection_agent: reflection.py unavailable "
                            "— skipped with a journal note.")]}
    try:
        result = _refl.reflect(db_path=db_path)
    except Exception as exc:
        _note(f"multi-agent reflection agent failed: {exc}", db_path)
        return {"reflection_done": True, "reflections": [],
                "messages": [AIMessage(
                    content=f"reflection_agent failed: {exc} — no "
                            "reflection recorded.")]}
    reflected = result.get("reflected") or []
    pending = result.get("pending") or []
    msgs = []
    for r in reflected:
        changes = []
        try:
            import json as _json
            changes = _json.loads(r.get("changes_json") or "[]")
        except (ValueError, TypeError):
            changes = []
        change_txt = "; ".join(
            f"{c.get('specialist') or c.get('primitive')}: "
            f"{c.get('old')} -> {c.get('new')}" for c in changes
            if isinstance(c, dict)) or "no pool/primitive change"
        msgs.append(f"reflection_agent: {r.get('decision_kind')} "
                    f"{r.get('subject')} scored "
                    f"{r.get('outcome')} — {r.get('outcome_detail', '')} "
                    f"({change_txt})")
    if not reflected:
        msgs.append("reflection_agent: no new scorable decision — "
                    f"{result.get('note') or 'nothing to score yet'}")
    if pending:
        msgs.append(f"reflection_agent: {len(pending)} decision(s) "
                    "pending (next session not closed yet)")
    return {"reflection_done": True, "reflections": reflected,
            "messages": [AIMessage(content="; ".join(msgs))]}


# ---------------------------------------------------------------------------
# Graph construction
# ---------------------------------------------------------------------------

def build_graph(checkpointer=None, interrupt_before_executor=True):
    """Build and compile the multi-agent graph.

    ``checkpointer`` defaults to an in-process ``MemorySaver``.
    ``interrupt_before_executor=True`` compiles with
    ``interrupt_before=["executor"]`` — the human-in-the-loop checkpoint:
    an invoke stops before the executor node until resumed with
    ``Command(resume=...)``. The four analyst nodes fan out in parallel
    from the supervisor (``_route`` returns a list) and fan back in at
    the debate node; every other node returns to the supervisor.
    """
    if checkpointer is None:
        checkpointer = MemorySaver()
    graph = StateGraph(AgentState)
    graph.add_node("supervisor", supervisor)
    graph.add_node("researcher", researcher)
    graph.add_node("meta_agent", meta_agent)
    for kind in _ANALYST_KINDS:
        graph.add_node(f"{kind}_analyst", _analyst_node(kind))
    graph.add_node("debate", debate)
    graph.add_node("trader", trader)
    graph.add_node("risk_agent", risk_agent)
    graph.add_node("portfolio_manager", portfolio_manager)
    graph.add_node("orchestrator", orchestrator)
    graph.add_node("executor", executor)
    graph.add_node("critic", critic)
    graph.add_node("innovator", innovator)
    graph.add_node("memory_agent", memory_agent)
    graph.add_node("reflection_agent", reflection_agent)
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor", _route,
        {"researcher": "researcher",
         "meta_agent": "meta_agent",
         "fundamentals_analyst": "fundamentals_analyst",
         "technical_analyst": "technical_analyst",
         "market_structure_analyst": "market_structure_analyst",
         "news_sentiment_analyst": "news_sentiment_analyst",
         "debate": "debate", "trader": "trader",
         "risk_agent": "risk_agent",
         "portfolio_manager": "portfolio_manager",
         "orchestrator": "orchestrator",
         "executor": "executor", "critic": "critic",
         "innovator": "innovator", "memory_agent": "memory_agent",
         "reflection_agent": "reflection_agent",
         "end": END})
    for kind in _ANALYST_KINDS:
        graph.add_edge(f"{kind}_analyst", "debate")
    for node in ("researcher", "meta_agent", "debate", "trader",
                 "risk_agent", "portfolio_manager", "orchestrator",
                 "executor", "critic", "innovator", "memory_agent",
                 "reflection_agent"):
        graph.add_edge(node, "supervisor")
    return graph.compile(
        checkpointer=checkpointer,
        interrupt_before=["executor"] if interrupt_before_executor else [])


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def run_multi_agent(goal, mode="intraday", symbols=None, reasoner="auto",
                    confirm=False, max_steps=12, db_path=None,
                    thread_id=None):
    """Run the multi-agent graph and return a final summary dict.

    ``confirm=False`` (default) stops BEFORE the executor node
    (interrupt) after the trader has proposed, the risk agent has
    vetted and the portfolio manager has decided — the caller prints
    the plan and the PM decisions and re-runs with ``confirm=True``.
    ``confirm=True`` resumes past the checkpoint with
    ``Command(resume=True)`` in the same process and executes only the
    PM-approved proposals. When the PM approves nothing the supervisor
    skips the executor entirely (no checkpoint stop) and the run ends
    with status "done". Never raises on a missing sibling module:
    the affected node is skipped with a journal note (see researcher /
    analysts / debate / critic / innovator). Works end to end on the
    rule-based reasoner with no LLM key and no Ollama. ``db_path``
    threads through to every node (default: the project agent.db).
    """
    symbols = [s.strip().upper() for s in (symbols or DEFAULT_SYMBOLS)
               if s and s.strip()] or list(DEFAULT_SYMBOLS)
    if mode not in ("intraday", "value"):
        raise ValueError(f"mode must be 'intraday' or 'value', got {mode!r}")
    thread_id = thread_id or f"multi-{uuid.uuid4().hex[:12]}"
    config = {"configurable": {"thread_id": thread_id}}
    graph = build_graph(interrupt_before_executor=True)
    state = _initial_state(goal, mode, symbols, reasoner, confirm,
                           max_steps, db_path=db_path)
    try:
        final = graph.invoke(state, config)
        # If the run stopped at the executor checkpoint, resume only when
        # the caller confirmed. A vetoed / finished run has no pending
        # executor step, so there is nothing to resume.
        pending = graph.get_state(config).next or ()
        if confirm and "executor" in pending:
            final = graph.invoke(Command(resume=True), config)
            pending = graph.get_state(config).next or ()
        if "executor" in pending and not confirm:
            status = "awaiting_confirmation"
        elif final.get("status") in ("done", "vetoed", "stopped", "failed",
                                     "executed"):
            status = final.get("status")
            if status == "executed":
                # Executor ran but critic/memory did not finish (should
                # not happen — the graph routes on) — report honestly.
                status = "done"
        else:
            status = final.get("status") or "done"
        summary = {
            "status": status,
            "run_id": final.get("run_id"),
            "trades": final.get("trades") or [],
            "diagnoses": final.get("diagnoses") or [],
            "lessons": final.get("lessons") or [],
            "risk_vetoes": final.get("risk_vetoes") or [],
            "risk_approvals": final.get("risk_approvals") or [],
            "research_reports": [_slim_report(r) for r in
                                 (final.get("research_reports") or [])],
            "analyst_reports": final.get("analyst_reports") or [],
            "debate": final.get("debate") or {},
            "proposals": final.get("proposals") or [],
            "evaluated": final.get("evaluated") or [],
            "pm_decisions": final.get("pm_decisions") or [],
            "approved_proposals": final.get("approved_proposals") or [],
            "innovations": final.get("innovations") or [],
            "mutation_rounds": final.get("mutation_rounds") or {},
            "team": final.get("team") or [],
            "excluded": final.get("excluded") or [],
            "team_assembly": final.get("team_assembly") or {},
            "team_trading": final.get("team_trading"),
            "market_state": final.get("market_state") or {},
            "ir_program_id": final.get("ir_program_id"),
            "ir_outputs": final.get("ir_outputs") or {},
            "ir_veto": bool(final.get("ir_veto")),
            "reflections": final.get("reflections") or [],
            "steps": int(final.get("step_count") or 0),
            "plan": final.get("plan") or [],
            "mode": mode,
            "symbols": symbols,
            "reasoner": reasoner,
            "thread_id": thread_id,
            "error": final.get("error"),
            "messages": [getattr(m, "content", str(m)) for m in
                         (final.get("messages") or [])],
        }
        return summary
    except Exception as exc:
        _note(f"multi-agent run failed: {exc}", db_path)
        return {"status": "failed", "run_id": None, "trades": [],
                "diagnoses": [], "lessons": [], "risk_vetoes": [],
                "risk_approvals": [], "research_reports": [],
                "analyst_reports": [], "debate": {}, "proposals": [],
                "evaluated": [], "pm_decisions": [],
                "approved_proposals": [], "innovations": [],
                "mutation_rounds": {}, "team": [], "excluded": [],
                "team_assembly": {}, "team_trading": None,
                "market_state": {}, "ir_program_id": None,
                "ir_outputs": {}, "ir_veto": False, "reflections": [],
                "steps": 0, "plan": [],
                "mode": mode, "symbols": symbols, "reasoner": reasoner,
                "thread_id": thread_id, "error": str(exc), "messages": []}


def main(argv=None):
    """``python graph.py --mode intraday --symbols TCS.NS [--confirm]`` —
    thin manual entry point; the CLI lives in agent.py (``multi``)."""
    import argparse
    ap = argparse.ArgumentParser(
        description="Multi-agent paper-trading graph (LangGraph). "
                    "Paper trading only.")
    ap.add_argument("--mode", default="intraday",
                    choices=["intraday", "value"])
    ap.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    ap.add_argument("--reasoner", default="auto",
                    choices=["auto", "rule", "gemini", "ollama", "mock"])
    ap.add_argument("--confirm", action="store_true",
                    help="resume past the executor checkpoint and execute")
    ap.add_argument("--max-steps", type=int, default=12)
    ap.add_argument("--db", default=None, help="Path to agent.db")
    args = ap.parse_args(argv)
    summary = run_multi_agent(
        goal=None, mode=args.mode,
        symbols=[s.strip() for s in args.symbols.split(",") if s.strip()],
        reasoner=args.reasoner, confirm=args.confirm,
        max_steps=args.max_steps, db_path=args.db)
    print(json.dumps(summary, indent=2, default=str))
    return 0 if summary["status"] in ("done", "awaiting_confirmation",
                                       "vetoed") else 1


if __name__ == "__main__":
    raise SystemExit(main())

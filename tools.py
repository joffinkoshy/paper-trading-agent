"""Tool registry — the planner calls tools only through here.

Every tool is declared with a name, description, typed args and a
permission scope. ``call_tool(name, **args)`` validates the args against
the tool's schema BEFORE execution and returns a ToolResult; malformed
calls (unknown tool, missing/extra arg, wrong type) are rejected without
executing anything.

Permission scopes (paper trading; no real money, no broker):
  read:market     price history, indicators
  read:portfolio  portfolio state
  write:portfolio simulated (paper) orders
  read:screener   Graham screen results
  read:risk       position sizing / limit checks (no state change)
  write:journal   journal entries
  read:memory     recall episodes/lessons
  write:memory    write episodes/lessons
  read:web        web strategy search

``call_tool`` accepts ``scopes=`` — the set of scopes granted to the
caller. ``scopes=None`` (default) means all scopes are granted, which is
the local paper-run default; a stricter caller (the planner) passes its
own granted set and any tool outside it is refused with an error result,
never executed.

Tools whose backing module does not exist yet (screener.py, memory.py,
journal.py, research.py — built by later stages / parallel workers) fail
honestly with a ToolResult error naming the missing module instead of
inventing data. ``list_tools()`` reports each tool's availability.
"""

from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Types & validation
# ---------------------------------------------------------------------------

_TYPES = {
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "array": list,
    "object": dict,
}


def _type_ok(value, typename):
    if typename == "integer":
        # bool is a subclass of int — reject it as an integer.
        return isinstance(value, int) and not isinstance(value, bool)
    if typename == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, _TYPES[typename])


@dataclass
class ToolSpec:
    name: str
    description: str
    args: dict          # arg -> {"type", "required", "description", "default"?}
    scope: str
    handler: object     # fn(**validated_kwargs) -> data (any JSON-able value)
    available: bool = True
    unavailable_reason: str = ""


@dataclass
class ToolResult:
    ok: bool
    tool: str
    data: object = None
    error: str = ""
    scope: str = ""

    def to_dict(self):
        return {"ok": self.ok, "tool": self.tool, "data": self.data,
                "error": self.error, "scope": self.scope}


TOOLS = {}


def register(spec):
    TOOLS[spec.name] = spec
    return spec


def _missing_module_tool(name, description, args, scope, module):
    """A tool whose backing module is not built yet: honest unavailability."""
    def _handler(**kwargs):
        raise RuntimeError(f"{module} is not built yet — tool unavailable")
    return ToolSpec(name=name, description=description, args=args,
                    scope=scope, handler=_handler, available=False,
                    unavailable_reason=f"backing module {module} not present")


# ---------------------------------------------------------------------------
# Backing state: the attached paper portfolio (set by agent.py / planner.py)
# ---------------------------------------------------------------------------

_portfolio = None


def set_portfolio(portfolio):
    """Attach the Portfolio instance paper-order tools act on."""
    global _portfolio
    _portfolio = portfolio


def get_portfolio():
    return _portfolio


# ---------------------------------------------------------------------------
# Tool handlers (thin; each delegates to the owning module)
# ---------------------------------------------------------------------------

def _h_price_history(symbol, days=90, interval="1d"):
    try:
        import market
    except ImportError as exc:
        raise RuntimeError(f"market.py unavailable: {exc}") from exc
    # Prefer the v2 market.py contract (OHLCV bars) when it exists.
    # market.py signatures: get_daily(symbol, period="1y") with a Yahoo
    # range string; get_intraday(symbol, interval="5m", range_="5d").
    if hasattr(market, "get_daily") and interval == "1d":
        period = ("1mo" if days <= 31 else "3mo" if days <= 92
                  else "6mo" if days <= 183 else "1y" if days <= 365 else "2y")
        bars = market.get_daily(symbol, period)
    elif hasattr(market, "get_intraday") and interval != "1d":
        bars = market.get_intraday(symbol, interval,
                                   "60d" if days > 5 else "5d")
    elif hasattr(market, "fetch_history"):
        range_ = f"{days}d" if interval == "1d" else "60d"
        bars = market.fetch_history(symbol, range_=range_, interval=interval)
    else:
        raise RuntimeError("market.py provides no recognised fetch function")
    return {"symbol": symbol, "interval": interval, "bars": bars,
            "n_bars": len(bars),
            "note": "v1 market.py returns date/close only; OHLCV bars need "
                    "the market.py v2 extension (get_daily/get_intraday)"}


def _h_indicators(symbol, days=120):
    import indicators
    hist = _h_price_history(symbol, days=days, interval="1d")
    closes = [b["close"] for b in hist["bars"]]
    if len(closes) < 50:
        return {"symbol": symbol, "signal": "HOLD",
                "reason": f"not enough history ({len(closes)} bars)",
                "closes": len(closes)}
    sig = indicators.latest_signal(closes)
    sig["symbol"] = symbol
    return sig


def _h_screen_symbol(symbol):
    try:
        import screener
    except ImportError as exc:
        raise RuntimeError(f"screener.py not built yet: {exc}") from exc
    return screener.screen(symbol)


def _h_check_risk(symbol, capital, entry, stop, day_pnl=0.0,
                  trades_today=0, consecutive_losses=0, mode="intraday",
                  now=None, risk_per_trade=0.005,
                  win_rate=None, avg_win=None, avg_loss=None):
    import risk
    # Half-Kelly sizing only when a MEASURED expectancy is supplied (all
    # three of win_rate / avg_win / avg_loss); otherwise the existing
    # fixed-fractional size. Nothing is guessed here.
    expectancy = None
    if win_rate is not None and avg_win is not None and avg_loss is not None:
        expectancy = {"win_rate": win_rate, "avg_win": avg_win,
                      "avg_loss": avg_loss}
    qty, sizing = risk.sizing_for_strategy(
        capital, entry, stop, expectancy, risk_per_trade=risk_per_trade)
    limits = risk.check_limits({
        "capital": capital, "day_pnl": day_pnl, "trades_today": trades_today,
        "consecutive_losses": consecutive_losses, "mode": mode, "now": now})
    bracket = None
    if entry > stop:
        try:
            bracket = risk.bracket(entry, stop)
        except ValueError as exc:
            bracket = {"error": str(exc)}
    elif stop > entry:
        # Short: stop above the entry, target below it.
        try:
            bracket = risk.bracket_short(entry, stop)
        except ValueError as exc:
            bracket = {"error": str(exc)}
    entry_side = "sell" if stop > entry else "buy"
    entry_leg_cost = risk.indian_costs(qty * entry, side=entry_side,
                                       mode=mode)
    result = {"symbol": symbol, "qty": qty, "sizing": sizing,
              "limits": limits, "bracket": bracket,
              "buy_leg_cost": entry_leg_cost,
              "entry_leg_cost": entry_leg_cost,
              "allowed": qty > 0 and limits["ok"]}
    if expectancy is not None:
        result["kelly_fraction"] = risk.kelly_fraction(
            win_rate, avg_win, avg_loss)
    return result


def _h_get_portfolio():
    if _portfolio is None:
        raise RuntimeError("no portfolio attached — call tools.set_portfolio() first")
    return _portfolio.get_state()


def _h_place_paper_order(symbol, side, qty, price, stop=None, target=None,
                         strategy="", reason="", mode=None):
    if _portfolio is None:
        raise RuntimeError("no portfolio attached — call tools.set_portfolio() first")
    side = str(side).upper()
    if side == "BUY":
        return _portfolio.buy(symbol, qty, price, stop=stop, target=target,
                              strategy=strategy, reason=reason, mode=mode)
    if side == "SELL":
        return _portfolio.sell(symbol, qty, price, reason=reason,
                               strategy=strategy)
    if side == "SHORT":
        # Intraday short entry: stop must be above the entry, target
        # below it (portfolio.short enforces both).
        return _portfolio.short(symbol, qty, price, stop=stop, target=target,
                                strategy=strategy, reason=reason, mode=mode)
    if side == "COVER":
        return _portfolio.cover(symbol, qty, price, reason=reason,
                                strategy=strategy)
    raise ValueError(f"side must be BUY, SELL, SHORT or COVER, got {side!r}")


def _h_write_journal(text, kind="note", symbol=""):
    try:
        import journal
    except ImportError as exc:
        raise RuntimeError(f"journal.py not built yet: {exc}") from exc
    return journal.log(kind=kind, symbol=symbol, text=text)


def _h_recall_memory(query, kind="episodes", symbol="", top_k=3):
    try:
        import memory
    except ImportError as exc:
        raise RuntimeError(f"memory.py not built yet: {exc}") from exc
    if kind not in ("episodes", "lessons", "strategies"):
        raise ValueError(f"kind must be episodes, lessons or strategies, got {kind!r}")
    return memory.recall(query, kind=kind, symbol=symbol or None, top_k=top_k)


def _h_write_memory(kind="lesson", symbol="", setup="", what_failed="",
                    why="", change="", run_id=0, goal="", steps=None,
                    outcome="", reflection=""):
    try:
        import memory
    except ImportError as exc:
        raise RuntimeError(f"memory.py not built yet: {exc}") from exc
    if kind == "lesson":
        missing = [f for f, v in (("symbol", symbol), ("setup", setup),
                                  ("what_failed", what_failed), ("why", why),
                                  ("change", change)) if not v]
        if missing:
            raise ValueError(f"lesson needs: {', '.join(missing)}")
        return memory.remember_lesson(symbol=symbol, setup=setup,
                                      what_failed=what_failed, why=why,
                                      change=change)
    if kind == "episode":
        missing = [f for f, v in (("run_id", run_id), ("symbol", symbol),
                                  ("goal", goal), ("outcome", outcome)) if not v]
        if missing:
            raise ValueError(f"episode needs: {', '.join(missing)}")
        return memory.remember_episode(run_id=run_id, symbol=symbol, goal=goal,
                                       steps=steps or [], outcome=outcome,
                                       reflection=reflection)
    raise ValueError(f"kind must be 'lesson' or 'episode', got {kind!r}")


def _h_search_strategy(query):
    try:
        import research
    except ImportError as exc:
        raise RuntimeError(f"research.py not built yet: {exc}") from exc
    return research.research_strategy(query)


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

register(ToolSpec(
    name="get_price_history",
    description="Fetch historical price bars for a symbol (Yahoo Finance, free, no key).",
    args={"symbol": {"type": "string", "required": True,
                     "description": "e.g. RELIANCE.NS, TCS.NS, ^NSEI"},
          "days": {"type": "integer", "required": False, "default": 90,
                   "description": "how many days of history (intraday capped at ~60 by the free API)"},
          "interval": {"type": "string", "required": False, "default": "1d",
                       "description": "1d, 5m or 15m"}},
    scope="read:market", handler=_h_price_history))

register(ToolSpec(
    name="get_indicators",
    description="Latest SMA20/50 + RSI(14) signal for a symbol on daily bars.",
    args={"symbol": {"type": "string", "required": True, "description": "e.g. TCS.NS"},
          "days": {"type": "integer", "required": False, "default": 120,
                   "description": "days of history to compute over"}},
    scope="read:market", handler=_h_indicators))

register(ToolSpec(
    name="screen_symbol",
    description="Run the Graham defensive screen on a symbol (screener.py).",
    args={"symbol": {"type": "string", "required": True, "description": "e.g. TCS.NS"}},
    scope="read:screener", handler=_h_screen_symbol))

register(ToolSpec(
    name="check_risk",
    description="Position size, bracket stop/target, Indian costs and limit checks for a planned trade. No state change. Sizing is fixed-fractional (0.5% risk) unless a MEASURED expectancy is passed (win_rate/avg_win/avg_loss from real round trips), in which case it sizes at half-Kelly and reports sizing 'half-kelly'. Works for longs (stop < entry) and intraday shorts (stop > entry).",
    args={"symbol": {"type": "string", "required": True, "description": "e.g. TCS.NS"},
          "capital": {"type": "number", "required": True, "description": "paper capital in Rs"},
          "entry": {"type": "number", "required": True, "description": "planned entry price"},
          "stop": {"type": "number", "required": True, "description": "stop-loss price (< entry for a long, > entry for a short)"},
          "day_pnl": {"type": "number", "required": False, "default": 0.0, "description": "today's P&L in Rs"},
          "trades_today": {"type": "integer", "required": False, "default": 0},
          "consecutive_losses": {"type": "integer", "required": False, "default": 0},
          "mode": {"type": "string", "required": False, "default": "intraday",
                   "description": "intraday or delivery"},
          "now": {"type": "string", "required": False, "default": None,
                  "description": "\"HH:MM\" IST, or omit for now"},
          "risk_per_trade": {"type": "number", "required": False, "default": 0.005,
                             "description": "fraction of capital risked (0.005 = 0.5%)"},
          "win_rate": {"type": "number", "required": False, "default": None,
                       "description": "measured win rate 0..1 from real round trips (all three expectancy args together switch sizing to half-Kelly; omit all three for fixed-fractional)"},
          "avg_win": {"type": "number", "required": False, "default": None,
                      "description": "measured mean winning round-trip P&L in Rs (after costs)"},
          "avg_loss": {"type": "number", "required": False, "default": None,
                       "description": "measured mean losing round-trip P&L magnitude in Rs (after costs, positive)"}},
    scope="read:risk", handler=_h_check_risk))

register(ToolSpec(
    name="get_portfolio",
    description="Read the simulated portfolio: cash, holdings, open/closed trades, total value.",
    args={}, scope="read:portfolio", handler=_h_get_portfolio))

register(ToolSpec(
    name="place_paper_order",
    description="Place a SIMULATED (paper) order in the portfolio. No real money, no broker. BUY/SELL are long entries/exits; SHORT opens an intraday short (stop must be above the entry, target below it) and COVER closes one. Intraday buys require a stop; intraday shorts require a stop above the entry. Shorts are intraday only.",
    args={"symbol": {"type": "string", "required": True, "description": "e.g. TCS.NS"},
          "side": {"type": "string", "required": True, "description": "BUY, SELL, SHORT (intraday short entry) or COVER (close a short)"},
          "qty": {"type": "integer", "required": True, "description": "whole shares"},
          "price": {"type": "number", "required": True, "description": "fill price in Rs"},
          "stop": {"type": "number", "required": False, "default": None, "description": "bracket stop (required for intraday buys; for intraday shorts it must be above the entry price)"},
          "target": {"type": "number", "required": False, "default": None, "description": "take-profit target (for shorts, below the entry price)"},
          "strategy": {"type": "string", "required": False, "default": "", "description": "strategy name for the journal"},
          "reason": {"type": "string", "required": False, "default": "", "description": "why this order"},
          "mode": {"type": "string", "required": False, "default": None, "description": "intraday or delivery"}},
    scope="write:portfolio", handler=_h_place_paper_order))

register(ToolSpec(
    name="write_journal",
    description="Append an entry to the trade journal (journal.py).",
    args={"text": {"type": "string", "required": True, "description": "journal text"},
          "kind": {"type": "string", "required": False, "default": "review",
                   "description": "signal, rejection, fill, halt or review (journal.py vocabulary)"},
          "symbol": {"type": "string", "required": False, "default": ""}},
    scope="write:journal", handler=_h_write_journal))

register(ToolSpec(
    name="recall_memory",
    description="Recall past episodes/lessons/strategies for a query (memory.py).",
    args={"query": {"type": "string", "required": True, "description": "symbol or setup to recall"},
          "kind": {"type": "string", "required": False, "default": "episodes",
                   "description": "episodes, lessons or strategies"},
          "symbol": {"type": "string", "required": False, "default": "",
                     "description": "filter to one symbol (omit for all)"},
          "top_k": {"type": "integer", "required": False, "default": 3}},
    scope="read:memory", handler=_h_recall_memory))

register(ToolSpec(
    name="write_memory",
    description="Write a lesson or an episode to memory (memory.py). Lessons need symbol/setup/what_failed/why/change; episodes need run_id/symbol/goal/outcome (steps optional).",
    args={"kind": {"type": "string", "required": False, "default": "lesson",
                   "description": "lesson or episode"},
          "symbol": {"type": "string", "required": False, "default": ""},
          "setup": {"type": "string", "required": False, "default": ""},
          "what_failed": {"type": "string", "required": False, "default": ""},
          "why": {"type": "string", "required": False, "default": ""},
          "change": {"type": "string", "required": False, "default": ""},
          "run_id": {"type": "integer", "required": False, "default": 0},
          "goal": {"type": "string", "required": False, "default": ""},
          "steps": {"type": "array", "required": False, "default": []},
          "outcome": {"type": "string", "required": False, "default": ""},
          "reflection": {"type": "string", "required": False, "default": ""}},
    scope="write:memory", handler=_h_write_memory))

register(ToolSpec(
    name="search_strategy",
    description="Research a trading strategy on the web and encode it as a testable rule set (research.py).",
    args={"query": {"type": "string", "required": True,
                   "description": "e.g. 'opening range breakout strategy rules'"}},
    scope="read:web", handler=_h_search_strategy))


# ---------------------------------------------------------------------------
# call_tool — validate first, then execute
# ---------------------------------------------------------------------------

def _refresh_availability():
    """Mark tools unavailable when their backing module is missing."""
    for name, spec in TOOLS.items():
        if name == "screen_symbol":
            try:
                import screener  # noqa: F401
                spec.available, spec.unavailable_reason = True, ""
            except ImportError:
                spec.available, spec.unavailable_reason = False, "screener.py not present"
        elif name in ("write_journal",):
            try:
                import journal  # noqa: F401
                spec.available, spec.unavailable_reason = True, ""
            except ImportError:
                spec.available, spec.unavailable_reason = False, "journal.py not present"
        elif name in ("recall_memory", "write_memory"):
            try:
                import memory  # noqa: F401
                spec.available, spec.unavailable_reason = True, ""
            except ImportError:
                spec.available, spec.unavailable_reason = False, "memory.py not present"
        elif name == "search_strategy":
            try:
                import research  # noqa: F401
                spec.available, spec.unavailable_reason = True, ""
            except ImportError:
                spec.available, spec.unavailable_reason = False, "research.py not present"


def list_tools():
    """[{name, description, scope, available, args}] for every tool."""
    _refresh_availability()
    return [{"name": s.name, "description": s.description, "scope": s.scope,
             "available": s.available,
             "unavailable_reason": s.unavailable_reason,
             "args": s.args} for s in TOOLS.values()]


def call_tool(name, scopes=None, **kwargs):
    """Validate args by schema, check scope, then execute.

    Returns ToolResult (never raises for a bad call). ``scopes=None``
    grants all scopes (local paper-run default); pass an explicit set to
    enforce least privilege.
    """
    spec = TOOLS.get(name)
    if spec is None:
        return ToolResult(ok=False, tool=str(name), error=(
            f"unknown tool: {name!r} (registered: {sorted(TOOLS)})"))
    _refresh_availability()
    if not spec.available:
        return ToolResult(ok=False, tool=name, scope=spec.scope, error=(
            f"tool {name!r} unavailable: {spec.unavailable_reason}"))
    if scopes is not None and spec.scope not in scopes:
        return ToolResult(ok=False, tool=name, scope=spec.scope, error=(
            f"scope {spec.scope!r} not granted for tool {name!r}"))
    # Schema validation BEFORE execution.
    validated = {}
    for arg, decl in spec.args.items():
        if arg in kwargs:
            value = kwargs.pop(arg)
            if value is None and not decl.get("required", False):
                validated[arg] = None
                continue
            if not _type_ok(value, decl["type"]):
                return ToolResult(ok=False, tool=name, scope=spec.scope, error=(
                    f"arg {arg!r} must be {decl['type']}, got "
                    f"{type(value).__name__} ({value!r})"))
            validated[arg] = value
        elif decl.get("required", False):
            return ToolResult(ok=False, tool=name, scope=spec.scope, error=(
                f"missing required arg {arg!r} for tool {name!r}"))
        elif "default" in decl:
            validated[arg] = decl["default"]
    if kwargs:
        return ToolResult(ok=False, tool=name, scope=spec.scope, error=(
            f"unknown arg(s) for tool {name!r}: {sorted(kwargs)}"))
    try:
        data = spec.handler(**validated)
    except Exception as exc:  # handler failure -> error result, not a crash
        return ToolResult(ok=False, tool=name, scope=spec.scope,
                          error=f"{type(exc).__name__}: {exc}")
    return ToolResult(ok=True, tool=name, scope=spec.scope, data=data)

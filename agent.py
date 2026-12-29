"""Paper-trading agent — v2 CLI (thin entry point).

PAPER TRADING ONLY. Simulated cash, no broker, no real orders, no login.

This file is a THIN CLI only: it parses arguments and calls the owning
modules. It contains no strategy logic, no sizing, no signal rules —
those live in planner.py / strategies.py / risk.py / backtest.py.

The v1 agent (a single-file observe/recall/plan loop over JSON state)
is kept as ``agent_v1.py`` next to this file; the v1 JSON state files
(portfolio.json / memory.json) are history and are no longer read —
state lives in ``agent.db`` (ARCHITECTURE.md s.2).

Commands (ARCHITECTURE.md s.6):
    python agent.py run --mode intraday --symbols RELIANCE.NS,TCS.NS,INFY.NS
    python agent.py run --mode value --symbols RELIANCE.NS,TCS.NS,INFY.NS
    python agent.py run --mode intraday --symbols TCS.NS --reasoner mock
    python agent.py run --mode intraday --symbols TCS.NS --reasoner gemini
    python agent.py backtest --strategy orb --symbols RELIANCE.NS --days 60
    python agent.py backtest --all --days 270
    python agent.py backtest --all --walkforward --days 270
    python agent.py journal --days 7
    python agent.py recall --symbol TCS.NS
    python agent.py reindex
    python agent.py research --query "opening range breakout strategy rules"
    python agent.py learn --run <run_id>
    python agent.py report
"""

import argparse
import sys

import backtest
import journal
import learning
import memory
import planner
import strategies
from portfolio import Portfolio

DEFAULT_SYMBOLS = ["RELIANCE.NS", "TCS.NS", "INFY.NS"]


def _symbols(text):
    return [s.strip().upper() for s in (text or "").split(",") if s.strip()]


def cmd_run(args):
    """run --mode intraday|value --symbols ... [--reasoner ...] -> planner.run_goal."""
    report = planner.run_goal({
        "mode": args.mode,
        "symbols": _symbols(args.symbols) or list(DEFAULT_SYMBOLS),
    }, reasoner_name=args.reasoner)
    print(f"run {report.run_id}: {report.status} — {report.goal}")
    print(f"steps: {len(report.steps)} | paper trades: {len(report.trades)}")
    for s in report.steps:
        print(f"  step {s['n']} [{s.get('subtask')}] {s.get('outcome', '')}")
        for line in s.get("reason") or []:
            print(f"      reason: {line}")
    print(f"reflection: {report.reflection}")
    if report.lessons:
        print(f"lessons written: {len(report.lessons)}")
        for les in report.lessons:
            print(f"  [{les.get('symbol') or '-'} / {les.get('setup')}] "
                  f"{les.get('what_failed')}")
    if report.handoff:
        print(f"handoff: {report.handoff}")
    return 0 if report.status == "pass" else 1


def cmd_backtest(args):
    """backtest --strategy ... | --all --days N [--walkforward] -> backtest.py harness."""
    argv = []
    if args.all:
        argv.append("--all")
    else:
        argv += ["--strategy", args.strategy]
    argv += ["--days", str(args.days)]
    if args.walkforward:
        argv.append("--walkforward")
    if args.symbols:
        argv += ["--symbols", args.symbols]
    return backtest.main(argv)


def cmd_journal(args):
    """journal --days N -> journal.report."""
    print(journal.report(args.days), end="")
    return 0


def cmd_recall(args):
    """recall --symbol ... -> memory recall (episodes + lessons)."""
    symbol = args.symbol
    print(f"recall for {symbol}:")
    episodes = memory.recall(symbol, kind="episodes", symbol=symbol, top_k=5)
    print(f"\nepisodes ({len(episodes)}):")
    if not episodes:
        print("  none recorded")
    for ep in episodes:
        print(f"  run {ep.get('run_id')} {ep.get('ts')} — {ep.get('goal')} "
              f"[{ep.get('outcome')}] score {ep.get('_score')}")
        if ep.get("reflection"):
            print(f"    reflection: {ep['reflection']}")
    lessons = learning.lessons_for(symbol, top_k=5)
    print(f"\nlessons ({len(lessons)}):")
    if not lessons:
        print("  none recorded")
    for les in lessons:
        print(f"  [{les.get('setup')}] {les.get('what_failed')}")
        print(f"    why: {les.get('why')}")
        print(f"    change: {les.get('change')} "
              f"(applied {les.get('applied_count', 0)}x)")
    return 0


def cmd_reindex(args):
    """reindex -> memory.reindex_embeddings (rebuild vector index)."""
    summary = memory.reindex_embeddings()
    print(f"embeddings backend: {summary.get('backend')}"
          f" (model {summary.get('model')}, dim {summary.get('dim')})")
    print(f"indexed: {summary.get('lessons', 0)} lesson(s), "
          f"{summary.get('episodes', 0)} episode(s)")
    return 0


def cmd_research(args):
    """research --query ... -> research.research_strategy (if built)."""
    try:
        import research
    except ImportError:
        print("research is unavailable: research.py is not built yet "
              "(ARCHITECTURE.md build order step 6). No strategy was "
              "researched and nothing was invented.")
        return 1
    result = research.research_strategy(args.query)
    print(f"strategy research: {args.query!r}")
    if isinstance(result, dict):
        for key in ("source_url", "rules", "backtest", "verdict"):
            if key in result:
                print(f"  {key}: {result[key]}")
    else:
        print(f"  {result}")
    return 0


def cmd_learn(args):
    """learn --run <run_id> -> learning.review_run."""
    lessons = learning.review_run(args.run)
    print(f"post-trade review of run {args.run}: "
          f"{len(lessons)} lesson(s) written")
    for les in lessons:
        print(f"  [{les.get('symbol') or '-'} / {les.get('setup')}] "
              f"{les.get('what_failed')}")
        print(f"    why: {les.get('why')}")
        print(f"    change: {les.get('change')}")
    if not lessons:
        print("  (no failures in this run's rows — a clean run writes no lessons)")
    return 0


def cmd_report(args):
    """report -> portfolio state + journal (7d) + recent lessons."""
    portfolio = Portfolio()
    state = portfolio.get_state()
    print("=== paper portfolio (simulated, no real money) ===")
    print(f"cash: Rs {state['cash']:,.2f} "
          f"(starting Rs {state['starting_cash']:,.2f})")
    print(f"holdings: {state['holdings'] or 'none'}")
    print(f"total value: Rs {state['total_value']:,.2f}")
    print(f"open trades: {len(state['open_trades'])} | "
          f"closed trades: {len(state['closed_trades'])}")
    for t in state["open_trades"]:
        print(f"  open: {t['symbol']} {t['side']} {t['qty']} @ Rs {t['price']:.2f} "
              f"({t.get('strategy') or 'no strategy'}, {t.get('mode')})")
    for t in state["closed_trades"][-5:]:
        print(f"  closed: {t['symbol']} {t['qty']} @ Rs {t['price']:.2f} -> "
              f"Rs {t.get('exit_price')} | pnl after costs "
              f"Rs {t.get('pnl_after_costs')}")
    print()
    print(journal.report(7), end="")
    print("=== recent lessons (mistake log) ===")
    lessons = learning.mistake_log(limit=5)
    if not lessons:
        print("  none recorded")
    for les in lessons:
        print(f"  [{les.get('symbol') or '-'} / {les.get('setup')}] "
              f"{les.get('what_failed')}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Paper-trading agent v2 (simulated money only).")
    sub = ap.add_subparsers(dest="command")

    p_run = sub.add_parser("run", help="Run one goal through the planner loop")
    p_run.add_argument("--mode", default="intraday",
                       choices=["intraday", "value"])
    p_run.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS),
                       help="comma-separated, e.g. RELIANCE.NS,TCS.NS")
    p_run.add_argument("--reasoner", default="auto",
                       choices=["auto", "rule", "gemini", "ollama", "mock"],
                       help="reasoner backend: auto (Gemini if "
                            "GEMINI_API_KEY is set, else Ollama if reachable, "
                            "else rule-based), rule, gemini, ollama or mock "
                            "(plumbing test only). Unavailable LLM backends "
                            "fall back to rule-based.")
    p_run.set_defaults(func=cmd_run)

    p_bt = sub.add_parser("backtest", help="Backtest a strategy (or all)")
    p_bt.add_argument("--strategy", default="sma_rsi",
                      choices=sorted(strategies.STRATEGIES))
    p_bt.add_argument("--all", action="store_true",
                      help="backtest every registered strategy")
    p_bt.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    p_bt.add_argument("--days", type=int, default=270)
    p_bt.add_argument("--walkforward", action="store_true",
                      help="walk-forward validation + final hold-out; "
                           "only this mode can report PASS")
    p_bt.set_defaults(func=cmd_backtest)

    p_j = sub.add_parser("journal", help="Show the trade journal")
    p_j.add_argument("--days", type=int, default=7)
    p_j.set_defaults(func=cmd_journal)

    p_r = sub.add_parser("recall", help="Recall episodes/lessons for a symbol")
    p_r.add_argument("--symbol", required=True, help="e.g. TCS.NS")
    p_r.set_defaults(func=cmd_recall)

    p_re = sub.add_parser("reindex",
                          help="Rebuild the memory vector index "
                               "(embeddings table)")
    p_re.set_defaults(func=cmd_reindex)

    p_res = sub.add_parser("research", help="Research a strategy on the web")
    p_res.add_argument("--query", required=True)
    p_res.set_defaults(func=cmd_research)

    p_l = sub.add_parser("learn", help="Post-trade review of a run")
    p_l.add_argument("--run", type=int, required=True, help="run id")
    p_l.set_defaults(func=cmd_learn)

    p_rep = sub.add_parser("report", help="Portfolio + journal + lessons")
    p_rep.set_defaults(func=cmd_report)

    args = ap.parse_args(argv)
    if not hasattr(args, "func"):
        ap.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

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
    python agent.py coinflip --strategy vwap_pullback --sims 200 --seed 42
    python agent.py journal --days 7
    python agent.py recall --symbol TCS.NS
    python agent.py reindex
    python agent.py research --query "opening range breakout strategy rules"
    python agent.py learn --run <run_id>
    python agent.py report
    .venv/bin/python agent.py multi --mode intraday --symbols TCS.NS
    .venv/bin/python agent.py multi --mode intraday --symbols TCS.NS --confirm
    .venv/bin/python agent.py diagnose --strategy vwap_pullback --walkforward
    .venv/bin/python agent.py diagnose --run <run_id>
    python agent.py analyze --symbols TCS.NS
    .venv/bin/python agent.py innovate --strategy vwap_pullback --rounds 3
    .venv/bin/python agent.py design --invent
"""

import argparse
import sys

import backtest
import coinflip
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


def cmd_coinflip(args):
    """coinflip --strategy ... --symbols ... [--sims N] [--seed N]
    -> coin-flip (random-baseline) test on the walk-forward OOS
    segments. Exit 0 only when the strategy beats random."""
    return coinflip.main([
        "--strategy", args.strategy,
        "--symbols", args.symbols,
        "--sims", str(args.sims),
        "--seed", str(args.seed),
        "--days", str(args.days),
    ])


def cmd_statlearn(args):
    """statlearn --model ... --symbols ... [--no-register] -> learn a
    classifier strategy, walk-forward test it, register it in the pool
    with its real track record (statlearn.py). Needs the project venv
    (.venv/bin/python) for scikit-learn; the from-scratch fallback
    runs on system Python."""
    try:
        import statlearn
    except ImportError as exc:
        print(f"statlearn is unavailable: {exc}")
        return 1
    argv = ["--model", args.model, "--symbols", args.symbols,
            "--days", str(args.days)]
    if args.no_shuffle:
        argv.append("--no-shuffle")
    if args.no_register:
        argv.append("--no-register")
    if args.db:
        argv += ["--db", args.db]
    return statlearn.main(argv)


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


def cmd_multi(args):
    """multi --mode ... --symbols ... [--reasoner ...] [--confirm] [--max-steps N]
    -> graph.run_multi_agent (LangGraph; needs the project venv:
    ``.venv/bin/python agent.py multi ...``). Without --confirm the run
    stops at the executor checkpoint and only the plan is printed; with
    --confirm it resumes past the checkpoint and executes."""
    try:
        import graph
    except ImportError as exc:
        print("the multi-agent graph needs LangGraph, which lives in the "
              "project venv — run it as:\n"
              "  .venv/bin/python agent.py multi --mode "
              f"{args.mode} --symbols {args.symbols}"
              + (" --confirm" if args.confirm else "")
              + f"\n(import error: {exc})")
        return 1
    summary = graph.run_multi_agent(
        goal=None, mode=args.mode,
        symbols=_symbols(args.symbols) or list(DEFAULT_SYMBOLS),
        reasoner=args.reasoner, confirm=args.confirm,
        max_steps=args.max_steps, db_path=args.db)
    print(f"multi-agent run: {summary['status']} "
          f"(thread {summary['thread_id']}, {summary['steps']} step(s), "
          f"reasoner: {summary['reasoner']})")
    print("plan:")
    for step in summary["plan"]:
        print(f"  - {step}")
    print("analysts:")
    for rep in summary.get("analyst_reports") or []:
        print(f"  [{rep.get('analyst')}] {rep.get('symbol')}: "
              f"{rep.get('summary', '')}")
        if rep.get("skipped"):
            print("    (skipped — see journal note)")
    print("debate:")
    for symbol, d in (summary.get("debate") or {}).items():
        print(f"  {symbol}: winner {d.get('winner') or 'none'} — "
              f"{d.get('verdict', '')}")
        for line in (d.get("transcript") or [])[:6]:
            print(f"    {line}")
    print("trader proposals:")
    for p in summary.get("proposals") or []:
        print(f"  {p.get('side')} {p.get('qty')} {p.get('symbol')} @ "
              f"Rs {p.get('entry')} stop {p.get('stop')} target "
              f"{p.get('target')} via {p.get('strategy')} "
              f"({p.get('sizing')}, confidence {p.get('confidence')})")
        if p.get("debate_flag"):
            print(f"    debate flag: {p['debate_flag']}")
    if not summary.get("proposals"):
        for ev in summary.get("evaluated") or []:
            print(f"  {ev.get('symbol')}: no proposal — {ev.get('reason')}")
    print("risk approvals:")
    for a in summary.get("risk_approvals") or []:
        print(f"  {a.get('side')} {a.get('symbol')}: "
              f"{'ok' if a.get('approved') else 'VETOED'} — "
              f"{'; '.join(a.get('reasons') or [])}")
    print("portfolio manager decisions:")
    for d in summary.get("pm_decisions") or []:
        print(f"  {d.get('side')} {d.get('symbol')}: "
              f"{d.get('decision', '').upper()} — "
              f"{'; '.join(d.get('reasons') or [])}")
    if not summary.get("pm_decisions"):
        print("  (no proposals to decide on)")
    print("meta agent team:")
    ms = summary.get("market_state") or {}
    per_symbol = ms.get("symbols") or {}
    for symbol in summary.get("symbols") or []:
        st = per_symbol.get(symbol) or {}
        if st:
            print(f"  {symbol}: regime {st.get('regime')} "
                  f"(ADX {st.get('adx')}), trading: "
                  f"{summary.get('team_trading')}")
    for t in summary.get("team") or []:
        print(f"  + {t.get('name')} [{t.get('kind')}] — "
              f"{t.get('reason')}")
    for e in summary.get("excluded") or []:
        print(f"  - {e.get('name')} — {e.get('reason')}")
    print(f"IR program: id {summary.get('ir_program_id')} "
          f"(veto: {summary.get('ir_veto')})")
    for key, out in (summary.get("ir_outputs") or {}).items():
        if isinstance(out, dict) and out.get("passed") is False:
            print(f"  {key}: evidence FAILED — {out.get('reason')}")
        elif key == "veto" and isinstance(out, dict) and out.get("vetoed"):
            print(f"  veto: {out.get('reason')}")
        elif key == "weighted_vote" and isinstance(out, dict):
            print(f"  weighted_vote: {out.get('weighted_score')} "
                  f"({out.get('side')})")
    if summary.get("reflections"):
        print("reflections:")
        for r in summary["reflections"]:
            print(f"  {r.get('decision_kind')} {r.get('subject')}: "
                  f"{r.get('outcome')} — {r.get('outcome_detail', '')}")
    if summary.get("innovations"):
        print("innovations:")
        for var in summary["innovations"]:
            s = var.get("summary") or {}
            print(f"  {var.get('variant_name') or var.get('variant')} "
                  f"({var.get('status')}): OOS expectancy Rs "
                  f"{s.get('oos_expectancy_rs')} over "
                  f"{s.get('oos_round_trips')} RT")
    for msg in summary["messages"]:
        print(f"  [{msg}]")
    if summary["status"] == "awaiting_confirmation":
        print()
        print("STOPPED at the human-in-the-loop checkpoint: no trade has "
              "been placed. The supervisor's plan above is what would run.")
        print("Re-run with --confirm to resume past the checkpoint and "
              "execute it (paper trades only):")
        print(f"  .venv/bin/python agent.py multi --mode {args.mode} "
              f"--symbols {','.join(summary['symbols'])} "
              f"--reasoner {args.reasoner} --confirm")
        return 0
    print(f"run id: {summary['run_id']}")
    print(f"paper trades: {len(summary['trades'])}")
    for t in summary["trades"]:
        print(f"  {t.get('symbol')} {t.get('side')} {t.get('qty')} @ "
              f"Rs {t.get('price')} ({t.get('strategy') or t.get('reason') or ''})")
    print(f"risk vetoes: {len(summary['risk_vetoes'])}")
    for v in summary["risk_vetoes"]:
        print(f"  VETO: {v.get('reason')}")
    print(f"diagnoses: {len(summary['diagnoses'])} | "
          f"lessons: {len(summary['lessons'])}")
    for d in summary["diagnoses"]:
        _print_value(d, indent="  ")
    for les in summary["lessons"]:
        if isinstance(les, dict):
            print(f"  lesson [{les.get('symbol') or '-'} / "
                  f"{les.get('setup') or les.get('source') or '-'}] "
                  f"{les.get('what_failed')}")
        else:
            print(f"  lesson: {les}")
    if summary.get("error"):
        print(f"error: {summary['error']}")
    return 0 if summary["status"] in ("done", "vetoed") else 1


def _print_value(value, indent=""):
    """Print a nested diagnosis dict/list readably, truncating long
    lists/strings so a diagnosis never floods the terminal."""
    if isinstance(value, dict):
        for key, val in value.items():
            if key in ("equity_curve", "round_trip_pnls", "risks_rs"):
                continue
            if isinstance(val, (dict, list)):
                print(f"{indent}{key}:")
                _print_value(val, indent + "  ")
            else:
                text = str(val)
                if len(text) > 400:
                    text = text[:400] + "…"
                print(f"{indent}{key}: {text}")
    elif isinstance(value, list):
        for item in value[:10]:
            _print_value(item, indent + "- ")
        if len(value) > 10:
            print(f"{indent}… ({len(value) - 10} more)")
    else:
        text = str(value)
        if len(text) > 400:
            text = text[:400] + "…"
        print(f"{indent}{text}")


def cmd_diagnose(args):
    """diagnose --strategy <name> [--walkforward] | --run <run_id>
    -> backtest/walkforward, then diagnosis.diagnose_backtest /
    diagnose_run, printed (cost attribution, regime, source comparison,
    statistical verdict). diagnosis.py is built by a sibling workstream;
    if it is not present yet this reports that honestly and runs nothing."""
    try:
        import diagnosis
    except ImportError:
        print("diagnosis is unavailable: diagnosis.py is not built yet. "
              "No diagnosis was produced and nothing was invented.")
        return 1
    if args.run is not None:
        result = diagnosis.diagnose_run(args.run)
        print(f"diagnosis of run {args.run}:")
        _print_value(result)
        return 0 if result else 1
    if not args.strategy:
        print("diagnose needs --strategy <name> or --run <run_id>")
        return 2
    symbols = _symbols(args.symbols) or list(DEFAULT_SYMBOLS)
    if args.walkforward:
        report = backtest.walkforward(args.strategy, symbols,
                                      days=args.days)
    else:
        report = backtest.backtest(args.strategy, symbols,
                                   {"days": args.days})
    print(f"backtest: {args.strategy} on {', '.join(symbols)} "
          f"({'walk-forward' if args.walkforward else 'plain'}) — "
          f"verdict {report.get('verdict')}")
    result = diagnosis.diagnose_backtest(report, strategy_name=args.strategy)
    print(f"diagnosis of {args.strategy}:")
    _print_value(result)
    return 0 if result else 1


_ANALYST_KINDS = ("fundamentals", "technical", "market_structure",
                 "news_sentiment")


def _analyst_reports_for(symbol):
    """All four analyst reports for one symbol, via analysts.py.

    Uses ``analyze_symbol`` when present, else the four individual
    ``{kind}_analyst`` functions. Returns {kind: report dict}."""
    import analysts
    if hasattr(analysts, "analyze_symbol"):
        reports = analysts.analyze_symbol(symbol)
        if isinstance(reports, dict):
            return {k: reports[k] for k in _ANALYST_KINDS
                    if isinstance(reports.get(k), dict)}
    out = {}
    for kind in _ANALYST_KINDS:
        fn = getattr(analysts, f"{kind}_analyst", None)
        if fn is not None:
            out[kind] = fn(symbol)
    return out


def cmd_analyze(args):
    """analyze --symbols TCS.NS -> analysts + bull/bear debate, printed.

    Rule-based throughout: the analysts compute from market data / the
    screen, the debate scores the two cases from those reports. No LLM,
    no trades placed. analysts.py / debate.py are sibling modules; if
    one is not present yet this reports that honestly and runs nothing."""
    try:
        import analysts  # noqa: F401  (checked for presence)
    except ImportError:
        print("analysts are unavailable: analysts.py is not built yet. "
              "No reports were produced and nothing was invented.")
        return 1
    symbols = _symbols(args.symbols) or list(DEFAULT_SYMBOLS)
    for symbol in symbols:
        print(f"== analysts: {symbol} ==")
        try:
            reports = _analyst_reports_for(symbol)
        except Exception as exc:
            print(f"  analysts failed: {exc}")
            continue
        if not reports:
            print("  (no analyst reports produced)")
            continue
        for kind in _ANALYST_KINDS:
            rep = reports.get(kind) or {}
            print(f"  [{kind}] {rep.get('summary', '')}")
            for key in ("earnings_quality", "valuation", "trend",
                        "momentum", "support_resistance", "patterns"):
                if rep.get(key):
                    print(f"    {key}: {rep[key]}")
            if rep.get("unavailable"):
                print(f"    unavailable: {rep['unavailable']}")
        try:
            import debate
        except ImportError:
            print("  debate unavailable: debate.py is not built yet.")
            continue
        bundle = dict(reports)
        bundle["symbol"] = symbol
        result = debate.debate(bundle, symbol)
        print(f"  debate: winner {result.get('winner')} — "
              f"{result.get('verdict', '')}")
        for rd in result.get("rounds") or []:
            print(f"    round {rd.get('round')} Bull: {rd.get('bull')}")
            print(f"    round {rd.get('round')} Bear: {rd.get('bear')}")
    return 0


def cmd_chart(args):
    """chart --symbols TCS.NS [--out charts/] -> render chart PNG(s) and
    print the computed chart description (computed, not seen) for each
    symbol, logged to the journal. No trades. Needs matplotlib for the
    PNG; without it the description is still computed and the missing
    render is reported honestly."""
    try:
        import chartvision
    except ImportError:
        print("chart vision unavailable: chartvision.py is not built yet.")
        return 1
    symbols = _symbols(args.symbols) or list(DEFAULT_SYMBOLS)
    rc = 0
    for symbol in symbols:
        try:
            desc = chartvision.attach_chart_description(
                symbol, render=not args.no_render, out_dir=args.out)
        except Exception as exc:
            print(f"  {symbol}: chart failed — {exc}")
            rc = 1
            continue
        print(f"== chart: {symbol} ==")
        print(f"  image: {desc.get('chart_image') or '(not rendered)'}")
        print(f"  {desc.get('summary', '')}")
        if desc.get("render_error"):
            print(f"  render: {desc['render_error']}")
        print(f"  journal entry: {desc.get('journal_entry_id')}")
    return rc


def cmd_innovate(args):
    """innovate --strategy vwap_pullback --rounds 3 [--symbols ...]
    -> fresh walk-forward + diagnosis of the strategy, then
    innovator.mutate (bounded to --rounds rounds; the ADX-gate variant
    is the first mutation in the library). Every variant number is a
    real walk-forward result from backtest.py; nothing is invented.
    innovator.py is a sibling module — if it is not present yet this
    reports that honestly and runs nothing."""
    try:
        import innovator
    except ImportError:
        print("innovator is unavailable: innovator.py is not built yet. "
              "No mutation was attempted and nothing was invented.")
        return 1
    import diagnosis
    strategy = args.strategy
    symbols = _symbols(args.symbols) or list(DEFAULT_SYMBOLS)
    rounds = max(1, min(3, int(args.rounds)))
    print(f"baseline walk-forward: {strategy} on {', '.join(symbols)} "
          f"({args.days}d)")
    report = backtest.walkforward(strategy, symbols, days=args.days)
    agg = report.get("aggregate_oos") or {}
    print(f"  verdict {report.get('verdict')} — OOS expectancy Rs "
          f"{agg.get('oos_expectancy_rs')} over "
          f"{agg.get('oos_round_trips')} round trips")
    diag = diagnosis.diagnose_backtest(report, strategy_name=strategy)
    print(f"diagnosis: {diag.get('summary', '')}")
    result = innovator.mutate(strategy, diag, symbols, days=args.days,
                              max_rounds=rounds)
    print(f"\nmutate summary: {len(result.get('variants') or [])} variant(s) "
          f"tested, {len(result.get('kept') or [])} kept, "
          f"{len(result.get('disabled') or [])} disabled; best variant "
          f"{result.get('best_variant') or 'none'}")
    for var in result.get("variants") or []:
        s = var.get("summary") or {}
        print(f"  {var.get('variant_name')} ({var.get('status')}): "
              f"{var.get('change_made')}")
        print(f"    OOS expectancy Rs {s.get('oos_expectancy_rs')} over "
              f"{s.get('oos_round_trips')} RT | OOS return "
              f"{s.get('oos_return_pct')}% | WFE {s.get('wfe')} | "
              f"hold-out {s.get('holdout_return_pct')}% "
              f"({s.get('holdout_round_trips')} RT) | verdict "
              f"{s.get('verdict')}")
    if result.get("stopped_reason"):
        print(f"  stopped: {result['stopped_reason']}")
    return 0


def cmd_design(args):
    """design --invent [--hypothesis ...] [--symbols ...]
    -> innovator.invent: novel rule combinations, each walk-forward
    backtested (real numbers from backtest.py) and kept/disabled by the
    OOS rule. innovator.py is a sibling module — if it is not present
    yet this reports that honestly and runs nothing."""
    if not args.invent:
        print("design needs --invent (invent novel rule combinations).")
        return 2
    try:
        import innovator
    except ImportError:
        print("innovator is unavailable: innovator.py is not built yet. "
              "No invention was attempted and nothing was invented.")
        return 1
    symbols = _symbols(args.symbols) or list(DEFAULT_SYMBOLS)
    hypothesis = args.hypothesis or "trend + volume confirmation"
    result = innovator.invent(hypothesis, symbols, days=args.days)
    print(f"inventions for hypothesis: {hypothesis!r}")
    for inv in result.get("inventions") or []:
        s = inv.get("summary") or {}
        print(f"  {inv.get('variant_name')} ({inv.get('status')}): "
              f"{inv.get('change_made')}")
        print(f"    OOS expectancy Rs {s.get('oos_expectancy_rs')} over "
              f"{s.get('oos_round_trips')} RT | verdict {s.get('verdict')}")
    print(f"kept: {result.get('kept') or []} | "
          f"disabled: {result.get('disabled') or []}")
    return 0


def cmd_hypothesise(args):
    """hypothesise [--hypothesis-id N] [--symbols ...] [--days 270]
    -> hypothesise.hypothesise: test one stored paper hypothesis —
    encode, walk-forward backtest, diagnose, one mutate round,
    reflect, record the verdict in the hypotheses table.
    hypothesise.py is a sibling module — if it is not present yet this
    reports that honestly and runs nothing."""
    try:
        import hypothesise
    except ImportError:
        print("hypothesise is unavailable: hypothesise.py is not built "
              "yet. No hypothesis was tested and nothing was recorded.")
        return 1
    symbols = _symbols(args.symbols) or list(DEFAULT_SYMBOLS)
    result = hypothesise.hypothesise(
        hypothesis_id=args.hypothesis_id, symbols=symbols,
        days=args.days)
    if result.get("status") == "none":
        print("no untested 'proposed' hypothesis found — ingest papers "
              "first (papers.py --seeds / --search).")
        return 1
    if result.get("encodable") is False:
        print(f"hypothesis {result.get('hypothesis_id')} is not "
              f"encodable: {result.get('note')}")
        return 2
    print(f"hypothesis {result.get('hypothesis_id')} "
          f"({result.get('arxiv_id')}): {result.get('verdict')} "
          f"(status {result.get('status')})")
    wf = result.get("walkforward") or {}
    print(f"  walk-forward {wf.get('verdict')}: OOS expectancy Rs "
          f"{wf.get('oos_expectancy_rs')} over "
          f"{wf.get('oos_round_trips')} round trips | hold-out "
          f"{wf.get('holdout_return_pct')}% "
          f"({wf.get('holdout_round_trips')} RT)")
    mut = result.get("mutation") or {}
    if mut.get("variants_tested") is not None:
        print(f"  mutate round: {mut.get('variants_tested')} variant(s), "
              f"kept {mut.get('kept') or 'none'}")
    return 0 if result.get("verdict") == "confirmed" else 1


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


def cmd_team(args):
    """team --symbols TCS.NS [--mode intraday] -> meta agent assembly.

    Prints the current market state per symbol and the team the meta
    agent assembles from the specialist pool, with the reason for
    every pick and every exclusion. An analysts-only team
    (trading: False) is a legitimate outcome, not an error."""
    try:
        import meta
    except ImportError:
        print("meta agent unavailable: meta.py is not built yet.")
        return 1
    symbols = _symbols(args.symbols) or list(DEFAULT_SYMBOLS)
    try:
        market_state = meta.get_market_state(symbols)
        assembly = meta.assemble_team(market_state, symbols,
                                      mode=args.mode)
    except Exception as exc:
        print(f"team assembly failed: {exc}")
        return 1
    per_symbol = (market_state.get("symbols") or {})
    print(f"market state (as of {assembly.get('as_of')}): "
          f"overall regime {assembly.get('overall_regime')}")
    for symbol in symbols:
        st = per_symbol.get(symbol) or {}
        if not st.get("available"):
            print(f"  {symbol}: unavailable — "
                  f"{st.get('reason', 'no market data')}")
            continue
        print(f"  {symbol}: regime {st.get('regime')} (ADX "
              f"{st.get('adx')}), trend {st.get('trend')}, ATR "
              f"{st.get('atr_pct')}% of price, relative volume "
              f"{st.get('rel_volume')}x")
    print(f"team (trading: {assembly.get('trading')}):")
    for t in assembly.get("team") or []:
        print(f"  + {t.get('name')} [{t.get('kind')}] "
              f"weight {t.get('weight')} — {t.get('reason')}")
    print(f"excluded ({len(assembly.get('excluded') or [])}):")
    for e in assembly.get("excluded") or []:
        print(f"  - {e.get('name')} [{e.get('kind')}] — {e.get('reason')}")
    for note in assembly.get("notes") or []:
        print(f"  note: {note}")
    return 0


def cmd_reflect(args):
    """reflect [--decision-id trade:<id>|variant:<id>|debate:<journal_id>]
    -> reflection.reflect: score recorded decisions on subsequent
    prices and update the specialist pool. Idempotent: re-running
    scores nothing already reflected."""
    try:
        import reflection
    except ImportError:
        print("reflection agent unavailable: reflection.py is not built yet.")
        return 1
    try:
        result = reflection.reflect(decision_id=args.decision_id)
    except Exception as exc:
        print(f"reflection failed: {exc}")
        return 1
    for r in result.get("reflected") or []:
        print(f"  {r.get('decision_kind')} {r.get('subject')}: "
              f"{r.get('outcome')} — {r.get('outcome_detail', '')}")
        print(f"    learned: {r.get('what_learned', '')}")
        print(f"    changes: {r.get('changes_json', '')}")
    if not result.get("reflected"):
        print(f"  no new scorable decision — "
              f"{result.get('note') or 'nothing to score yet'}")
    for p in result.get("pending") or []:
        print(f"  pending: {p}")
    print(f"recorded: {result.get('recorded')}")
    return 0


def cmd_ir(args):
    """ir --show <program_id> | --replay <program_id> -> inspect or
    replay a stored IR program. Replay never places a trade: the
    executor step is guarded and confirm is forced False."""
    try:
        import ir as _ir
    except ImportError:
        print("IR module unavailable: ir.py is not built yet.")
        return 1
    if args.replay is not None:
        try:
            result = _ir.replay_program(args.replay)
        except Exception as exc:
            print(f"replay failed: {exc}")
            return 1
        print(f"replay of program {args.replay}: "
              f"identical={result.get('identical')}")
        for d in result.get("diff") or []:
            print(f"  diff: {d}")
        for note in result.get("notes") or []:
            print(f"  note: {note}")
        return 0 if result.get("identical") else 1
    if args.show is not None:
        try:
            import db as _db
            conn = _db.init_db()
            try:
                row = _db.get_ir_program(conn, args.show)
            finally:
                conn.close()
        except Exception as exc:
            print(f"show failed: {exc}")
            return 1
        if row is None:
            print(f"no IR program with id {args.show}")
            return 1
        import json as _json
        print(f"program {row.get('id')} (decision "
              f"{row.get('decision_id')}, {row.get('symbol')} "
              f"{row.get('mode')}, status {row.get('status')}):")
        steps = row.get("program_json") or []
        if isinstance(steps, str):
            try:
                steps = _json.loads(steps)
            except ValueError:
                steps = []
        for s in steps:
            print(f"  step {s.get('step')}: {s.get('op')} "
                  f"{s.get('name')} -> {s.get('output_key')}"
                  + (f" [condition: {s.get('condition')}]"
                     if s.get("condition") else ""))
        print(f"outputs: {(row.get('outputs_json') or '')[:2000]}")
        return 0
    print("ir needs --show <program_id> or --replay <program_id>")
    return 2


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
                       choices=["auto", "rule", "groq", "gemini", "ollama",
                                "mock"],
                       help="reasoner backend: auto (Groq if "
                            "GROQ_API_KEY is set, else Gemini if "
                            "GEMINI_API_KEY is set, else Ollama if reachable, "
                            "else rule-based), rule, groq, gemini, ollama or "
                            "mock (plumbing test only). Unavailable LLM "
                            "backends fall back to rule-based.")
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

    p_cf = sub.add_parser(
        "coinflip",
        help="Coin-flip (random-baseline) test: does the strategy beat "
             "random entries on the same walk-forward OOS segments?")
    p_cf.add_argument("--strategy", default="sma_rsi",
                      help="strategy name (vwap_pullback_relvol is "
                           "reconstructed from the innovator's fixed "
                           "parameters)")
    p_cf.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    p_cf.add_argument("--sims", type=int, default=200,
                      help="random simulations (default 200)")
    p_cf.add_argument("--seed", type=int, default=42,
                      help="RNG seed, fixed for reproducibility "
                           "(default 42)")
    p_cf.add_argument("--days", type=int, default=270)
    p_cf.set_defaults(func=cmd_coinflip)

    p_sl = sub.add_parser("statlearn",
                          help="Learn a classifier strategy from data, "
                               "walk-forward test it, register it in the "
                               "pool with its real track record")
    p_sl.add_argument("--model", default="all",
                      choices=["all", "logreg", "gb"])
    p_sl.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    p_sl.add_argument("--days", type=int, default=730)
    p_sl.add_argument("--no-shuffle", action="store_true",
                      help="skip the label-shuffle control")
    p_sl.add_argument("--no-register", action="store_true",
                      help="do not write anything to agent.db")
    p_sl.add_argument("--db", default=None,
                      help="path to agent.db")
    p_sl.set_defaults(func=cmd_statlearn)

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

    p_m = sub.add_parser(
        "multi", help="Run the LangGraph multi-agent system "
                      "(needs the project venv: .venv/bin/python)")
    p_m.add_argument("--mode", default="intraday",
                     choices=["intraday", "value"])
    p_m.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS),
                     help="comma-separated, e.g. TCS.NS")
    p_m.add_argument("--reasoner", default="auto",
                     choices=["auto", "rule", "groq", "gemini", "ollama",
                              "mock"],
                     help="reasoner backend (default auto; Groq first when "
                          "GROQ_API_KEY is set, else Gemini, else Ollama; "
                          "rule-based when no LLM is available)")
    p_m.add_argument("--confirm", action="store_true",
                     help="resume past the executor checkpoint and execute "
                          "(paper trades only). Without it the run stops "
                          "at the checkpoint and only the plan is printed.")
    p_m.add_argument("--max-steps", type=int, default=12)
    p_m.add_argument("--db", default=None,
                     help="path to agent.db (default: the project agent.db)")
    p_m.set_defaults(func=cmd_multi)

    p_an = sub.add_parser("analyze", help="Run the four analysts + "
                          "bull/bear debate for symbols (no trades)")
    p_an.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS),
                      help="comma-separated, e.g. TCS.NS")
    p_an.set_defaults(func=cmd_analyze)

    p_ch = sub.add_parser("chart", help="Render chart PNG(s) + computed "
                          "chart description (computed, not seen) for "
                          "symbols, logged to the journal")
    p_ch.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS),
                      help="comma-separated, e.g. TCS.NS")
    p_ch.add_argument("--out", default="charts",
                      help="directory for rendered PNGs (default charts/)")
    p_ch.add_argument("--no-render", action="store_true",
                      help="skip PNG rendering (computed description only)")
    p_ch.set_defaults(func=cmd_chart)

    p_in = sub.add_parser("innovate", help="Mutate a diagnosed strategy "
                          "(walk-forward + diagnosis, then innovator.mutate)")
    p_in.add_argument("--strategy", required=True,
                      help="strategy to mutate, e.g. vwap_pullback")
    p_in.add_argument("--rounds", type=int, default=3,
                      help="mutation rounds, 1-3 (default 3)")
    p_in.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    p_in.add_argument("--days", type=int, default=270)
    p_in.set_defaults(func=cmd_innovate)

    p_de = sub.add_parser("design", help="Invent new strategies "
                          "(innovator.invent, each walk-forward tested)")
    p_de.add_argument("--invent", action="store_true",
                      help="invent novel rule combinations")
    p_de.add_argument("--hypothesis", default=None,
                      help="direction to explore, e.g. 'trend + volume "
                           "confirmation' (default: that)")
    p_de.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    p_de.add_argument("--days", type=int, default=270)
    p_de.set_defaults(func=cmd_design)

    p_d = sub.add_parser("diagnose", help="Diagnose a backtest or a run")
    p_d.add_argument("--strategy", default=None,
                     help="strategy to backtest then diagnose, "
                          "e.g. vwap_pullback")
    p_d.add_argument("--run", type=int, default=None,
                     help="run id to diagnose (diagnose_run)")
    p_d.add_argument("--walkforward", action="store_true",
                     help="walk-forward validation before diagnosing "
                          "(strategy mode only)")
    p_d.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    p_d.add_argument("--days", type=int, default=270)
    p_d.set_defaults(func=cmd_diagnose)

    p_t = sub.add_parser("team", help="Assemble today's team from the "
                         "specialist pool (meta agent, no trades)")
    p_t.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS),
                     help="comma-separated, e.g. TCS.NS")
    p_t.add_argument("--mode", default="intraday",
                     choices=["intraday", "value"])
    p_t.set_defaults(func=cmd_team)

    p_rf = sub.add_parser("reflect", help="Score recorded decisions on "
                          "subsequent prices and update the pool "
                          "(reflection agent)")
    p_rf.add_argument("--decision-id", default=None,
                      help="one decision, e.g. variant:2, trade:3 or "
                           "debate:136 (default: a full pass)")
    p_rf.set_defaults(func=cmd_reflect)

    p_ir = sub.add_parser("ir", help="Inspect or replay a stored IR "
                          "program (never places a trade)")
    p_ir.add_argument("--show", type=int, default=None,
                      help="program id to print")
    p_ir.add_argument("--replay", type=int, default=None,
                      help="program id to re-execute and compare")
    p_ir.set_defaults(func=cmd_ir)

    p_hy = sub.add_parser("hypothesise", help="Test one stored paper "
                          "hypothesis (encode, walk-forward, diagnose, "
                          "one mutate round, reflect, record)")
    p_hy.add_argument("--hypothesis-id", type=int, default=None,
                      help="hypothesis id to test (default: newest "
                           "untested 'proposed' hypothesis)")
    p_hy.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    p_hy.add_argument("--days", type=int, default=270)
    p_hy.set_defaults(func=cmd_hypothesise)

    args = ap.parse_args(argv)
    if not hasattr(args, "func"):
        ap.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

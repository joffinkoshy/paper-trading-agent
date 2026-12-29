"""Persist walk-forward results for the BUILT-IN strategies into the
``strategies`` table (one-off backfill, 2026-12-30).

Why: the Meta agent and the Portfolio Manager decide on RECORDED
evidence only, but the built-in strategies (orb, vwap_pullback,
sma_rsi) had no ``strategies``-table rows — their walk-forward FAILs
lived only in run logs. The Meta agent therefore selected orb on
regime fit alone in a trending regime even though the logs already
failed it. This script runs the real plain + walk-forward backtests
for each built-in strategy over RELIANCE.NS / TCS.NS / INFY.NS and
stores the combined shape research.py uses
({"plain", "walkforward", "verdict", "walkforward_note"}) via
research._record_strategy, so the recorded evidence is the same shape
a researched strategy gets. Nothing is invented: a strategy whose
walk-forward run fails is stored as PROVISIONAL/candidate with the
failure recorded in the note.

PAPER TRADING ONLY. No broker, no real orders.
"""

import json
import sys

import backtest as _backtest
import research as _research
import strategies as _strategies

SYMBOLS = ["RELIANCE.NS", "TCS.NS", "INFY.NS"]
STRATEGY_NAMES = ["orb", "vwap_pullback", "sma_rsi"]


def persist(name, symbols=None, days=270):
    """Run plain + walk-forward for ``name`` and store the combined
    record. Returns (status, combined)."""
    symbols = symbols or SYMBOLS
    strat = _strategies.get_strategy(name)
    if strat is None:
        raise KeyError(f"unknown strategy: {name}")
    plain = _backtest.backtest(name, symbols, {"days": days})
    try:
        wf = _backtest.walkforward(name, symbols, days=days)
    except Exception as exc:  # noqa: BLE001 - record, don't crash the batch
        wf = None
        wf_error = str(exc)
    else:
        wf_error = None
    wf_verdict = wf.get("verdict") if isinstance(wf, dict) else None
    agg_oos = (wf.get("aggregate_oos") or {}) if isinstance(wf, dict) else {}
    summary = (f"OOS expectancy Rs {agg_oos.get('oos_expectancy_rs')}, "
               f"{agg_oos.get('oos_round_trips')} round trips, "
               f"WFE {wf.get('walkforward_efficiency') if isinstance(wf, dict) else 'n/a'}")
    if wf_verdict == "PASS":
        verdict, status = "PASS", "active"
        note = f"walk-forward: PASS ({summary})"
    elif wf_verdict == "FAIL":
        verdict, status = "FAIL", "disabled"
        note = f"walk-forward: FAIL ({summary})"
    elif wf is None:
        verdict, status = "PROVISIONAL", "candidate"
        note = f"walk-forward: inconclusive — attempt failed: {wf_error}"
    else:
        verdict, status = "PROVISIONAL", "candidate"
        note = (f"walk-forward: inconclusive — verdict {wf_verdict!r} is "
                f"not a PASS ({summary}); kept as candidate")
    combined = {"plain": plain, "walkforward": wf, "verdict": verdict,
                "walkforward_note": note,
                "source": "persist_builtin_wf.py backfill 2026-12-30"}
    _research._record_strategy(
        name, strat.mode, strat.source_url,
        f"Built-in strategy ({strat.source}); backfilled from a live "
        f"walk-forward run on {', '.join(symbols)} on 2026-12-30.",
        strat.rules, status, combined)
    print(f"{name}: verdict {verdict}, status {status} — {note}", flush=True)
    return status, combined


def main(argv=None):
    names = (argv or STRATEGY_NAMES) or STRATEGY_NAMES
    out = {}
    for name in names:
        out[name] = persist(name)
    print(json.dumps({k: v[0] for k, v in out.items()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:] or None))

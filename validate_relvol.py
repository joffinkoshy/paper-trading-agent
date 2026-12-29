"""Workstream 2 — relvol threshold sensitivity + stacking validation.

Paper trading only. No broker, no real money, no API keys.

Registers five runtime variants of vwap_pullback and walk-forward tests
each on the same 11 symbols in one process (identical fetched data), via
innovator._test_variant so each lands in the strategy_variants table:

  1. vwap_pullback_relvol_125       — relvol filter at 1.25x (20-bar avg)
  2. vwap_pullback_relvol_175       — relvol filter at 1.75x
  3. vwap_pullback_relvol_band_1_1_5 — entry ONLY when 1.0 <= vol/avg < 1.5
  4. vwap_pullback_relvol_adx       — relvol >= 1.5x STACKED with ADX gate
  5. vwap_pullback_relvol           — plain 1.5x re-run (same process/data)

Question: does the 1.5x edge survive at other thresholds (plateau) or
only at exactly 1.5x (cliff = likely overfit)? And does it survive with
the ADX gate stacked on top?

Run:  python validate_relvol.py
Output: full results printed here AND written to RUN_LOG_RELVAL_W2.md.
"""

import json
import os
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import backtest as _backtest
import innovator as _innovator
import strategies as _strategies

SYMBOLS = ["RELIANCE.NS", "TCS.NS", "INFY.NS", "HDFCBANK.NS",
           "ICICIBANK.NS", "SBIN.NS", "HINDUNILVR.NS", "ITC.NS",
           "BAJFINANCE.NS", "KOTAKBANK.NS", "LT.NS"]
DAYS = 270  # intraday walk-forward clamps the fetch to 60d (Yahoo limit)
DB_PATH = None  # innovator default: agent.db next to this script
_TZ = ZoneInfo("Asia/Kolkata")

PARENT = "vwap_pullback"


def _now():
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _eval_relvol_band(parent_eval, lo=1.0, hi=1.5, window=20):
    """Entry ONLY when lo <= entry-bar volume / 20-bar avg volume < hi.
    Same pattern as innovator._eval_relvol; BUYs outside the band (or
    with missing volume data) become HOLD — never guessed entries."""
    def evaluate(bars, ctx=None):
        sig = parent_eval(bars, ctx)
        if sig.action != "BUY":
            return sig
        norm = _innovator._norm(bars)
        vol = norm[-1].get("volume")
        avg = _innovator._avg_volume_prior(bars, window)
        if vol is None or avg is None or avg <= 0:
            return _strategies.Signal(
                "HOLD", "relative-volume band: volume data missing — "
                        "entry refused, not guessed",
                confidence=0.0, extra=dict(sig.extra or {}))
        rv = vol / avg
        if not (lo <= rv < hi):
            return _strategies.Signal(
                "HOLD", f"relative-volume band: entry-bar volume ratio "
                        f"{rv:.2f}x outside [{lo}x, {hi}x) — rejected",
                confidence=0.0, extra=dict(sig.extra or {}))
        return sig
    return evaluate


def _fetch_window_note():
    """Record the actual fetched window (dates + session count) per
    symbol, using the same fetcher walkforward uses (backtest._fetch_bars,
    5m, 60d range for intraday). Never raw market.get_intraday defaults."""
    lines = []
    for symbol in SYMBOLS:
        try:
            bars = _backtest._fetch_bars(symbol, 60, "5m")
            dates = sorted({str(b["time"])[:10] for b in bars})
            lines.append(f"  {symbol}: {len(bars)} bars, "
                         f"{len(dates)} sessions, "
                         f"{dates[0]} -> {dates[-1]}")
        except Exception as exc:  # noqa: BLE001 - fetch failure is a result
            lines.append(f"  {symbol}: FETCH FAILED: {exc}")
    return lines


def _per_symbol_oos(report):
    """Aggregate OOS expectancy / round trips per symbol across folds.

    Pooled expectancy = sum(exp * rt) / sum(rt) per symbol, built only
    from fold['per_symbol'] entries the walk-forward report actually
    carries. Nothing is guessed."""
    agg = {}
    for fold in report.get("folds") or []:
        for p in fold.get("per_symbol") or []:
            sym = p["symbol"]
            rt = p.get("oos_round_trips") or 0
            exp = p.get("oos_expectancy_rs")
            cur = agg.setdefault(sym, {"rt": 0, "pnl_sum": 0.0,
                                       "has_exp": False})
            cur["rt"] += rt
            if exp is not None and rt:
                cur["pnl_sum"] += exp * rt
                cur["has_exp"] = True
    out = {}
    for sym in SYMBOLS:
        cur = agg.get(sym, {"rt": 0, "pnl_sum": 0.0, "has_exp": False})
        out[sym] = {
            "oos_round_trips": cur["rt"],
            "oos_expectancy_rs": (round(cur["pnl_sum"] / cur["rt"], 2)
                                  if cur["has_exp"] and cur["rt"] else None),
        }
    return out


def _per_symbol_holdout(report):
    out = {}
    for m in (report.get("holdout") or {}).get("per_symbol") or []:
        out[m["symbol"]] = {
            "holdout_return_pct": m.get("strategy_return_pct"),
            "holdout_expectancy_rs": m.get("expectancy_per_trade_rs"),
            "holdout_round_trips": m.get("round_trips"),
        }
    return out


def _store_with_retry(result, db_path):
    """Store one variant row, retrying once after a few seconds on a
    SQLite 'database is locked' error (another workstream may be
    writing). Returns (variant_id, error_or_None). Never loses a result
    silently: a failed store is reported in the result dict."""
    s = result.get("summary") or {}
    row = {
        "created_ts": _now(),
        "parent_strategy": result["parent_strategy"],
        "variant_name": result["variant_name"],
        "change_made": result["change_made"],
        "hypothesis": result["hypothesis"],
        "mode": result["mode"],
        "rules_json": result["rules"],
        "status": result["status"],
        "is_return_pct": s.get("is_return_pct"),
        "oos_return_pct": s.get("oos_return_pct"),
        "oos_expectancy_rs": s.get("oos_expectancy_rs"),
        "oos_round_trips": s.get("oos_round_trips"),
        "wfe": s.get("wfe"),
        "holdout_return_pct": s.get("holdout_return_pct"),
        "diagnosis_id": result.get("diagnosis_id"),
        "source": result["source"],
    }
    for attempt in (1, 2):
        try:
            return _innovator._store_variant(db_path, row), None
        except Exception as exc:  # noqa: BLE001
            if "locked" in str(exc).lower() and attempt == 1:
                print(f"  [DB locked storing {result['variant_name']} — "
                      f"retrying in 5s]")
                time.sleep(5)
                continue
            return None, f"variant could not be stored: {exc}"
    return None, "variant could not be stored: unknown error"


def _test_one(name, evaluate, change_made, hypothesis, rules_extra):
    """Register + walk-forward test + store one variant, with the
    DB-lock retry applied to the store step. Returns (result, report):
    the report is captured from the walk-forward run _test_variant
    itself performs (via a temporary wrapper), so per-symbol detail
    comes from the tested run, not a re-run."""
    parent = _strategies.get_strategy(PARENT)
    _innovator._register_variant(
        name, parent.mode, parent.source + " (relvol threshold validation)",
        list(parent.rules) + [change_made], evaluate, parent.min_bars,
        (parent.description or "") + f" Validation variant: {change_made}")
    captured = {}
    orig_wf = _backtest.walkforward

    def _capture(*args, **kwargs):
        rep = orig_wf(*args, **kwargs)
        captured["report"] = rep
        return rep

    _backtest.walkforward = _capture
    try:
        res = _innovator._test_variant(
            name, SYMBOLS, DAYS, DB_PATH, parent_strategy=PARENT,
            change_made=change_made, hypothesis=hypothesis, mode="mutation",
            rules=list(parent.rules) + [change_made],
            source="relvol-threshold-validation-w2")
    finally:
        _backtest.walkforward = orig_wf
    # _test_variant already tried to store; if it failed on a lock,
    # retry once here so the result is not lost.
    if res.get("variant_id") is None and res.get("error"):
        vid, err = _store_with_retry(res, DB_PATH)
        if vid is not None:
            res["variant_id"] = vid
            res["error"] = None
            print(f"  {name}: stored on retry (variant_id {vid})")
        else:
            res["error"] = err
    return res, captured.get("report")


def main():
    out = []
    def log(line=""):
        print(line)
        out.append(line)

    log("=== relvol threshold sensitivity + stacking (workstream 2) ===")
    log(f"started: {_now()} IST")
    log(f"parent: {PARENT} | symbols: {len(SYMBOLS)} | days requested: {DAYS}")
    log(f"symbols: {', '.join(SYMBOLS)}")
    log("")
    log("--- fetched window (backtest._fetch_bars, 5m, 60d range) ---")
    for line in _fetch_window_note():
        log(line)
    log("NOTE: walkforward re-fetches the same 60d window internally per "
        "variant; the window above is the actual fetched window at run "
        "time. Intraday folds: IS 30 sessions / OOS 10 / step 10 / "
        "hold-out 5 sessions.")
    log("")

    parent = _strategies.get_strategy(PARENT)
    parent_eval = parent.evaluate

    specs = [
        ("vwap_pullback_relvol_125",
         _innovator._eval_relvol(parent_eval, mult=1.25, window=20),
         "Add a relative-volume filter: entry only when the entry bar's "
         "volume is >= 1.25x the 20-bar average volume before it.",
         "If the 1.5x edge is a real volume-surge effect, a looser 1.25x "
         "threshold should still show positive OOS expectancy (more "
         "trades, slightly weaker filter); if the edge exists only at "
         "exactly 1.5x, 1.25x should fail."),
        ("vwap_pullback_relvol_175",
         _innovator._eval_relvol(parent_eval, mult=1.75, window=20),
         "Add a relative-volume filter: entry only when the entry bar's "
         "volume is >= 1.75x the 20-bar average volume before it.",
         "If the 1.5x edge is a real volume-surge effect, a stricter "
         "1.75x threshold should still show positive OOS expectancy "
         "(fewer, stronger-surge trades); if the edge exists only at "
         "exactly 1.5x, 1.75x should fail."),
        ("vwap_pullback_relvol_band_1_1_5",
         _eval_relvol_band(parent_eval, lo=1.0, hi=1.5, window=20),
         "Entry ONLY when 1.0 <= entry-bar volume / 20-bar average "
         "volume < 1.5 (moderate volume band); BUYs outside the band "
         "become HOLD.",
         "If only moderate-volume bounces pay and true surges (>= 1.5x) "
         "are exhaustion, the 1.0-1.5x band should beat the 1.5x filter; "
         "if the surge itself is the edge, the band should fail while "
         "1.5x passes."),
        ("vwap_pullback_relvol_adx",
         _innovator._eval_relvol(
             _innovator._eval_adx_gate(parent_eval), mult=1.5, window=20),
         "Stack the ADX regime gate (stand aside when ADX(14) < 20) with "
         "the relative-volume filter (entry only when volume >= 1.5x the "
         "20-bar average). Gate first, then volume filter.",
         "Stacking two individually-positive filters should keep (or "
         "improve) the 1.5x edge if both select the same good trades; if "
         "the ADX gate removes the trades the volume filter needs, the "
         "stacked variant should fail or shrink sharply."),
        ("vwap_pullback_relvol",
         _innovator._eval_relvol(parent_eval, mult=1.5, window=20),
         "Add a relative-volume filter: entry only when the entry bar's "
         "volume is >= 1.5x the 20-bar average volume before it "
         "(re-run in this process on the same 11 symbols for direct "
         "comparability).",
         "Re-run of the 1.5x variant on the same fetched data as the "
         "other thresholds, so all five numbers are directly comparable."),
    ]

    results = []
    reports = {}
    for name, evaluate, change, hypothesis in specs:
        log(f"--- testing {name} ---")
        try:
            res, rep = _test_one(name, evaluate, change, hypothesis, change)
            reports[name] = rep
        except Exception as exc:  # noqa: BLE001 - a failed variant is a result
            res = {"variant_name": name, "parent_strategy": PARENT,
                   "change_made": change, "hypothesis": hypothesis,
                   "mode": "mutation", "rules": [], "source": "relvol-threshold-validation-w2",
                   "status": "disabled", "diagnosis_id": None,
                   "variant_id": None,
                   "error": f"test failed: {exc}",
                   "summary": _innovator._wf_summary(None)}
            reports[name] = None
            log(f"  [ERROR] {name}: {exc}")
        results.append(res)
        _innovator._print_variant(res)
        s = res.get("summary") or {}
        log(f"  {name}: OOS expectancy Rs {s.get('oos_expectancy_rs')} over "
            f"{s.get('oos_round_trips')} RT | OOS return "
            f"{s.get('oos_return_pct')}% | WFE "
            f"{s.get('wfe') if s.get('wfe') is not None else 'n/a'} | "
            f"hold-out {s.get('holdout_return_pct')}% "
            f"(Rs {s.get('holdout_expectancy_rs')}, "
            f"{s.get('holdout_round_trips')} RT, verdict "
            f"{s.get('holdout_verdict')}) | verdict {s.get('verdict')} | "
            f"{res['status'].upper()} | variant_id {res.get('variant_id')}"
            + (f" | ERROR: {res['error']}" if res.get("error") else ""))
        log("")

    # Per-symbol detail from the walk-forward reports captured during
    # each variant's own tested run (no re-runs, same bars).
    log("--- per-symbol breakdown (OOS pooled across folds, from each "
        "variant's own tested walk-forward run) ---")
    per_symbol = {}
    for name, _, _, _ in specs:
        rep = reports.get(name)
        if not isinstance(rep, dict):
            log(f"  [ERROR] per-symbol detail for {name}: no report "
                f"captured from the tested run")
            per_symbol[name] = None
            continue
        per_symbol[name] = {
            "oos": _per_symbol_oos(rep),
            "holdout": _per_symbol_holdout(rep),
            "aggregate_oos": rep.get("aggregate_oos") or {},
            "holdout_agg": rep.get("holdout") or {},
            "folds": [{k: f.get(k) for k in
                       ("fold", "is_range", "oos_range", "is_expectancy_rs",
                        "oos_expectancy_rs", "is_round_trips",
                        "oos_round_trips", "wfe", "tradeable")}
                      for f in rep.get("folds") or []],
            "verdict": rep.get("verdict"),
            "verdict_reasons": rep.get("verdict_reasons") or [],
        }
        log(f"  {name} (verdict {rep.get('verdict')}):")
        for sym in SYMBOLS:
            o = per_symbol[name]["oos"][sym]
            h = per_symbol[name]["holdout"].get(sym, {})
            log(f"    {sym}: OOS exp Rs {o['oos_expectancy_rs']} over "
                f"{o['oos_round_trips']} RT | hold-out exp Rs "
                f"{h.get('holdout_expectancy_rs')} over "
                f"{h.get('holdout_round_trips')} RT "
                f"(return {h.get('holdout_return_pct')}%)")
    log("")

    # Summary table
    log("--- summary table ---")
    log(f"{'variant':36} {'OOS exp':>9} {'OOS RT':>7} {'OOS ret%':>8} "
        f"{'WFE':>6} {'HO exp':>8} {'HO RT':>6} {'HO conf':>8} {'status':>9}")
    for res in results:
        s = res.get("summary") or {}
        ho_conf = ("YES" if s.get("holdout_verdict") == "PASS" else "no")
        log(f"{res['variant_name']:36} "
            f"{str(s.get('oos_expectancy_rs')):>9} "
            f"{str(s.get('oos_round_trips')):>7} "
            f"{str(s.get('oos_return_pct')):>8} "
            f"{str(s.get('wfe')):>6} "
            f"{str(s.get('holdout_expectancy_rs')):>8} "
            f"{str(s.get('holdout_round_trips')):>6} "
            f"{ho_conf:>8} {res['status']:>9}")
    log("")
    log(f"finished: {_now()} IST")

    log_path = os.path.join(_HERE, "RUN_LOG_RELVAL_W2.md")
    with open(log_path, "w") as f:
        f.write("# relvol threshold sensitivity + stacking — run log (workstream 2)\n\n")
        f.write("Paper trading only. Generated by validate_relvol.py.\n\n")
        f.write("```\n")
        f.write("\n".join(out))
        f.write("\n```\n")
        f.write("\n## Raw results (JSON)\n\n```json\n")
        f.write(json.dumps(results, indent=2, default=str))
        f.write("\n```\n")
        f.write("\n## Per-symbol detail (JSON)\n\n```json\n")
        f.write(json.dumps(per_symbol, indent=2, default=str))
        f.write("\n```\n")
    print(f"\nrun log written to {log_path}")
    return results, per_symbol


if __name__ == "__main__":
    main()

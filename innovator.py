"""Strategy Designer / Innovator — mutate, discover, invent.

Paper trading only. No broker, no real money, no LLM, no API key, no
Ollama. Stdlib + requests only (via backtest.py / market.py).

What this module does (the gap it fills)
-----------------------------------------
The Critic (diagnosis.py) explains why a strategy failed. The
Researcher (research.py) copies web strategies as-is. Nothing yet
mutates a failed strategy and re-tests it, discovers the conditions
under which it works, or invents new strategies. That is this module:

  * :func:`mutate` — take a diagnosis dict, propose concrete one-change
    variants from its findings, walk-forward backtest each, diagnose
    each, and store each in the ``strategy_variants`` table (db.py).
  * :func:`discover_conditions` — test a strategy under candidate
    conditions (ADX bands, relative-volume bands, ATR% volatility
    terciles from the actual data) and report which conditions help.
  * :func:`invent` — generate novel rule combinations from the
    indicator/pattern library in indicators.py + strategies.py,
    walk-forward backtest each, diagnose each, store each.

Verification rule (project-wide, never bent here)
--------------------------------------------------
A variant is kept (status ``"active"``) ONLY when its walk-forward
out-of-sample expectancy after Indian costs is > 0 AND it has at
least 10 OOS round trips; otherwise it is ``"disabled"`` with the
diagnosis id that explains why. No claim is made without a
walk-forward backtest, and parameters are fixed BEFORE the test —
nothing is tuned after seeing a result to force a pass. Mutation
rounds after the first select the next parent on OOS results, so a
stacked (round 2+) variant's OOS segment is no longer untouched
selection-wise; the final hold-out segment remains the untouched
confirmation and is always reported alongside.

Public API (imported by the graph coordinator workstream — do not rename):
    mutate(strategy_name, diagnosis, symbols, days=270, max_rounds=3,
           db_path=None) -> dict
    discover_conditions(strategy_name, symbols, days=270,
                        db_path=None) -> dict
    invent(hypothesis, symbols, days=270, db_path=None) -> dict

All three return JSON-able dicts, print a human-readable summary, and
take ``db_path`` so tests can use a temp DB. Variants are registered at
runtime in ``strategies.STRATEGIES`` (via strategies.register_strategy)
for the current process only; their provenance lives in the
``strategy_variants`` table.
"""

import json
import os
import statistics
from datetime import datetime
from zoneinfo import ZoneInfo

import backtest as _backtest
import db as _db
import diagnosis as _diagnosis
import indicators as _indicators
import strategies as _strategies

_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(_HERE, "agent.db")
DEFAULT_SYMBOLS = ["RELIANCE.NS", "TCS.NS", "INFY.NS"]
_TZ = ZoneInfo("Asia/Kolkata")

# Keep rule (project rule, see module docstring): OOS expectancy after
# costs > 0 AND at least 10 OOS round trips.
KEEP_MIN_OOS_ROUND_TRIPS = 10
# A condition is "supported" only with >= 20 round trips and positive
# expectancy after costs (a stricter bar than the keep rule, because a
# condition slice is a smaller, selected sample).
SUPPORT_MIN_ROUND_TRIPS = 20


def _now():
    """Current time as Asia/Kolkata ISO text, matching db.py's convention."""
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _r(value, nd=2):
    try:
        return None if value is None else round(float(value), nd)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _wf_summary(report):
    """The numbers that decide keep/disable, pulled from a walk-forward
    report dict. Missing pieces stay None — never guessed."""
    if not isinstance(report, dict):
        return {"verdict": "FAILED", "error": "walk-forward returned no report",
                "is_return_pct": None, "oos_return_pct": None,
                "oos_expectancy_rs": None, "oos_round_trips": 0,
                "wfe": None, "holdout_return_pct": None,
                "holdout_expectancy_rs": None, "holdout_round_trips": 0,
                "holdout_verdict": None}
    agg = report.get("aggregate_oos") or {}
    holdout = report.get("holdout") or {}
    return {
        "verdict": report.get("verdict"),
        "is_return_pct": _r(agg.get("mean_is_return_pct")),
        "oos_return_pct": _r(agg.get("mean_oos_return_pct")),
        "oos_expectancy_rs": _r(agg.get("oos_expectancy_rs")),
        "oos_round_trips": agg.get("oos_round_trips") or 0,
        "wfe": _r(report.get("walkforward_efficiency"), 3),
        "wfe_label": report.get("wfe_label"),
        "holdout_return_pct": _r(holdout.get("return_pct")),
        "holdout_expectancy_rs": _r(holdout.get("expectancy_rs")),
        "holdout_round_trips": holdout.get("round_trips") or 0,
        "holdout_verdict": holdout.get("verdict"),
        "disabled": bool(report.get("disabled")),
        "verdict_reasons": list(report.get("verdict_reasons") or []),
    }


def _is_kept(oos_expectancy_rs, oos_round_trips):
    """Keep rule: OOS expectancy after costs > 0 AND >= 10 OOS trips."""
    return (oos_expectancy_rs is not None and oos_expectancy_rs > 0
            and (oos_round_trips or 0) >= KEEP_MIN_OOS_ROUND_TRIPS)


def _diagnose_and_store(report, variant_name, db_path):
    """Diagnose a walk-forward report and store the diagnosis.

    Returns the diagnoses-table id, or None (with the error noted by
    the caller) when diagnosis/storage fails. Never raises: a variant
    must still be recorded even if its diagnosis could not be stored.
    """
    try:
        diag = _diagnosis.diagnose_backtest(
            report, strategy_name=variant_name, db_path=db_path)
        return _diagnosis.store_diagnosis(diag, db_path=db_path)
    except Exception as exc:  # noqa: BLE001 - best-effort audit trail
        return None


def _store_variant(db_path, row):
    """Insert one strategy_variants row. Returns the id. Raises on DB
    failure — the caller records that as the variant's error."""
    conn = _db.init_db(db_path or DEFAULT_DB_PATH)
    try:
        return _db.add_strategy_variant(conn, row)
    finally:
        conn.close()


def _register_variant(name, mode, source, rules, evaluate, min_bars,
                      description):
    """Register a variant/invention at runtime and return the Strategy."""
    strat = _strategies.Strategy(
        name=name, mode=mode, source=source, source_url="",
        rules=list(rules), evaluate=evaluate, min_bars=min_bars,
        description=description)
    return _strategies.register_strategy(name, strat)


def _test_variant(name, symbols, days, db_path, parent_strategy, change_made,
                  hypothesis, mode, rules, source):
    """Walk-forward backtest + diagnose + store one registered variant.

    Returns a JSON-able result dict (never raises for a backtest /
    diagnosis failure — the failure is recorded in the dict and the
    variant is stored as disabled). The variant row is always stored
    when the DB is writable; a DB failure is recorded, not hidden.
    """
    result = {"variant_name": name, "parent_strategy": parent_strategy,
              "change_made": change_made, "hypothesis": hypothesis,
              "mode": mode, "rules": list(rules), "source": source,
              "status": "disabled", "diagnosis_id": None,
              "variant_id": None, "error": None}
    try:
        report = _backtest.walkforward(name, symbols, days=days)
    except Exception as exc:  # noqa: BLE001 - a failed WF is a result
        result["error"] = f"walk-forward failed: {exc}"
        result["summary"] = _wf_summary(None)
        result["summary"]["error"] = result["error"]
        try:
            result["variant_id"] = _store_variant(db_path, {
                "created_ts": _now(), "parent_strategy": parent_strategy,
                "variant_name": name, "change_made": change_made,
                "hypothesis": hypothesis, "mode": mode,
                "rules_json": rules, "status": "disabled",
                "is_return_pct": None, "oos_return_pct": None,
                "oos_expectancy_rs": None, "oos_round_trips": 0,
                "wfe": None, "holdout_return_pct": None,
                "diagnosis_id": None, "source": source})
        except Exception as db_exc:  # noqa: BLE001
            result["error"] += f"; variant could not be stored: {db_exc}"
        return result
    summary = _wf_summary(report)
    result["summary"] = summary
    diag_id = _diagnose_and_store(report, name, db_path)
    result["diagnosis_id"] = diag_id
    kept = _is_kept(summary["oos_expectancy_rs"], summary["oos_round_trips"])
    result["status"] = "active" if kept else "disabled"
    result["kept_reason"] = (
        "OOS expectancy after costs > 0 over >= 10 OOS round trips"
        if kept else
        "OOS expectancy after costs <= 0 or < 10 OOS round trips "
        "(keep rule not met)")
    try:
        result["variant_id"] = _store_variant(db_path, {
            "created_ts": _now(), "parent_strategy": parent_strategy,
            "variant_name": name, "change_made": change_made,
            "hypothesis": hypothesis, "mode": mode,
            "rules_json": rules, "status": result["status"],
            "is_return_pct": summary["is_return_pct"],
            "oos_return_pct": summary["oos_return_pct"],
            "oos_expectancy_rs": summary["oos_expectancy_rs"],
            "oos_round_trips": summary["oos_round_trips"],
            "wfe": summary["wfe"],
            "holdout_return_pct": summary["holdout_return_pct"],
            "diagnosis_id": diag_id, "source": source})
    except Exception as db_exc:  # noqa: BLE001
        result["error"] = f"variant could not be stored: {db_exc}"
    return result


def _print_variant(result):
    """One human-readable line per tested variant."""
    s = result.get("summary") or {}
    print(f"  {result['variant_name']}: OOS expectancy "
          f"Rs {s.get('oos_expectancy_rs')} over "
          f"{s.get('oos_round_trips')} round trips | "
          f"OOS return {s.get('oos_return_pct')}% | WFE "
          f"{s.get('wfe') if s.get('wfe') is not None else 'n/a'} | "
          f"hold-out {s.get('holdout_return_pct')}% "
          f"(Rs {s.get('holdout_expectancy_rs')}, "
          f"{s.get('holdout_round_trips')} RT) | "
          f"verdict {s.get('verdict')} | "
          f"{result['status'].upper()}"
          + (f" (diagnosis {result.get('diagnosis_id')})"
             if result.get("diagnosis_id") else "")
          + (f" [ERROR: {result['error']}]" if result.get("error") else ""))


# ---------------------------------------------------------------------------
# Small shared evaluate helpers (wrappers around a parent evaluate)
# ---------------------------------------------------------------------------

def _norm(bars):
    return _strategies._norm_bars(bars)


def _avg_volume_prior(bars, window=20):
    """Mean volume of the ``window`` bars before the last bar (None when
    volume is missing or there are too few prior bars). The current bar
    is excluded so the ratio is a genuine surprise measure, not diluted
    by the bar being judged."""
    norm = _norm(bars)
    prior = [b["volume"] for b in norm[:-1][-window:]
             if b.get("volume") is not None]
    if len(prior) < 5:
        return None
    return sum(prior) / len(prior)


def _last_atr_pct(bars):
    """Latest ATR(14) as a % of the latest close, or None."""
    norm = _norm(bars)
    if len(norm) < 15:
        return None
    atr = _indicators.atr(norm, 14)
    last = atr[-1] if atr else None
    price = norm[-1]["close"]
    if last is None or not price:
        return None
    return last / price * 100.0


# ---------------------------------------------------------------------------
# Mutation library — one change per variant, parameters fixed before the
# test (never tuned after seeing a result). Each entry:
#   key, suffix, change_made, hypothesis, make(parent_evaluate) -> evaluate
# ---------------------------------------------------------------------------

def _eval_adx_gate(parent_eval):
    """(a) Same rules, WITH the ADX regime gate actually applied.

    The parent already calls strategies._adx_gate(ctx); this variant
    makes the gate explicit at the wrapper level too, so the variant is
    the gated rules even if the parent's own gate call were ever
    removed. It only differs from the pre-fix parent in that ctx now
    carries adx14 (backtest.py supplies it) — before the fix the gate
    never fired at all. HOLD when ADX(14) < 20 (range regime)."""
    def evaluate(bars, ctx=None):
        gate = _strategies._adx_gate(ctx)
        if gate is not None:
            return gate
        return parent_eval(bars, ctx)
    return evaluate


def _eval_relvol(parent_eval, mult=1.5, window=20):
    """(b) Relative-volume filter: a BUY fires only when the entry bar's
    volume is >= ``mult``x the ``window``-bar average volume before it.
    Other signals pass through unchanged; a rejected BUY becomes HOLD
    (never a guessed entry)."""
    def evaluate(bars, ctx=None):
        sig = parent_eval(bars, ctx)
        if sig.action != "BUY":
            return sig
        norm = _norm(bars)
        vol = norm[-1].get("volume")
        avg = _avg_volume_prior(bars, window)
        if vol is None or avg is None:
            return _strategies.Signal(
                "HOLD", "relative-volume filter: volume data missing — "
                        "entry refused, not guessed",
                confidence=0.0, extra=dict(sig.extra or {}))
        if vol < mult * avg:
            return _strategies.Signal(
                "HOLD", f"relative-volume filter: entry-bar volume "
                        f"{vol:.0f} < {mult}x 20-bar avg {avg:.0f} — "
                        "rejected",
                confidence=0.0, extra=dict(sig.extra or {}))
        return sig
    return evaluate


def _eval_tight_stop(parent_eval, factor=0.5):
    """(c) Tighten the stop: the stop moves to ``factor``x the original
    risk distance from the entry (half the ATR/range distance). The
    target is left as the parent set it, so the R-multiple changes
    honestly with the stop — nothing else moves."""
    def evaluate(bars, ctx=None):
        sig = parent_eval(bars, ctx)
        if sig.action != "BUY" or sig.stop is None:
            return sig
        norm = _norm(bars)
        price = norm[-1]["close"]
        risk = price - float(sig.stop)
        if risk <= 0:
            return sig
        new_stop = round(price - factor * risk, 2)
        if new_stop >= price:
            return sig
        extra = dict(sig.extra or {})
        extra["orig_stop"] = sig.stop
        extra["stop_factor"] = factor
        return _strategies.Signal(
            "BUY", sig.reason + " [stop tightened to 0.5x risk distance]",
            stop=new_stop, target=sig.target, confidence=sig.confidence,
            extra=extra)
    return evaluate


def _eval_skip_ranging(parent_eval, min_adx=25):
    """(d) Skip ranging regimes entirely: HOLD unless ADX(14) >= 25.
    Stricter than the parent's ADX < 20 stand-aside — the 20-25 band
    (weak/uncertain trend) is also stood aside. Unknown ADX is a HOLD
    too: a trending regime that cannot be confirmed is not assumed."""
    def evaluate(bars, ctx=None):
        adx = (ctx or {}).get("adx14")
        if adx is None:
            return _strategies.Signal(
                "HOLD", "skip-ranging variant: ADX(14) unknown — cannot "
                        "confirm a trending regime (need >= 25), standing "
                        "aside", confidence=0.0)
        if adx < min_adx:
            return _strategies.Signal(
                "HOLD", f"skip-ranging variant: ADX(14) {adx:.1f} < 25 — "
                        "ranging/weak-trend regime, standing aside",
                confidence=0.0)
        return parent_eval(bars, ctx)
    return evaluate


def _eval_target_2r(parent_eval, min_rr=2.0):
    """(e) Raise the target to a 2R minimum: when the parent's target is
    below entry + 2x the risk distance, move it up to exactly 2R. When
    the parent already targets >= 2R (vwap_pullback does), this is a
    documented no-op — the variant is tested anyway and the change is
    recorded as such, never silently re-based to a higher target."""
    def evaluate(bars, ctx=None):
        sig = parent_eval(bars, ctx)
        if sig.action != "BUY" or sig.stop is None or sig.target is None:
            return sig
        norm = _norm(bars)
        price = norm[-1]["close"]
        risk = price - float(sig.stop)
        if risk <= 0:
            return sig
        min_target = round(price + min_rr * risk, 2)
        if float(sig.target) >= min_target:
            extra = dict(sig.extra or {})
            extra["target_2r"] = "already >= 2R — no change"
            return _strategies.Signal(
                "BUY", sig.reason, stop=sig.stop, target=sig.target,
                confidence=sig.confidence, extra=extra)
        extra = dict(sig.extra or {})
        extra["orig_target"] = sig.target
        return _strategies.Signal(
            "BUY", sig.reason + " [target raised to 2R minimum]",
            stop=sig.stop, target=min_target, confidence=sig.confidence,
            extra=extra)
    return evaluate


# (key, suffix, change_made, hypothesis, make)
MUTATIONS = [
    ("adx_gate", "adx_gate",
     "Apply the ADX regime gate (stand aside when ADX(14) < 20) — the "
     "gate the backtest previously never applied because ctx carried no "
     "adx14; the variant is the same rules with the gate actually firing.",
     "The diagnosis found the required trending regime was absent on "
     "ranging days and the gate never fired, so range-regime trades "
     "were taken anyway; standing aside in range regimes should cut "
     "losing trades without cutting the trending winners.",
     _eval_adx_gate),
    ("relvol", "relvol",
     "Add a relative-volume filter: entry only when the entry bar's "
     "volume is >= 1.5x the 20-bar average volume before it.",
     "Weak-volume entries are the ones that fail (the parent already "
     "rejects some weak-volume bounces); demanding a genuine volume "
     "surge should keep only the bounces with real buying behind them.",
     lambda parent_eval: _eval_relvol(parent_eval, mult=1.5, window=20)),
    ("tight_stop", "tight_stop",
     "Tighten the stop to 0.5x the original risk distance (half the "
     "ATR/range distance from the entry); target unchanged.",
     "The diagnosis shows losing trades run to the full stop; halving "
     "the risk distance halves the average loss, so expectancy can turn "
     "positive even if the win rate falls, provided winners still reach "
     "their (unchanged) target.",
     lambda parent_eval: _eval_tight_stop(parent_eval, factor=0.5)),
    ("skip_ranging", "skip_ranging",
     "Skip ranging regimes entirely: HOLD unless ADX(14) >= 25 "
     "(stricter than the parent's stand-aside below 20).",
     "ADX 20-25 is a weak/uncertain trend, not a tradeable one; the "
     "parent still trades there. Requiring a confirmed trend (>= 25) "
     "should concentrate entries in the regime the rules were written "
     "for.",
     lambda parent_eval: _eval_skip_ranging(parent_eval, min_adx=25)),
    ("target_2r", "target_2r",
     "Raise the target to a 2R minimum where the original used 1.5R "
     "(for a parent already at 2R this is a documented no-op).",
     "A 1.5R target needs a high win rate to survive Indian costs; a "
     "2R target lets fewer, larger winners pay for the losers and the "
     "costs, so expectancy per trade should rise even if fewer targets "
     "are hit.",
     lambda parent_eval: _eval_target_2r(parent_eval, min_rr=2.0)),
]


def _diagnosis_findings(diagnosis):
    """One-line findings summary pulled from a diagnosis dict (never
    invented: only fields the diagnosis actually carries)."""
    if not isinstance(diagnosis, dict):
        return "no diagnosis supplied"
    bits = []
    stat = diagnosis.get("statistical_verdict") or {}
    if stat.get("verdict"):
        bits.append(f"statistical verdict: {stat['verdict']} "
                    f"({stat.get('round_trips')} round trips)")
    cost = diagnosis.get("cost_attribution") or {}
    if cost.get("cost_share_of_loss_pct") is not None:
        bits.append(f"costs explain ~{cost['cost_share_of_loss_pct']}% "
                    "of the loss")
    regime = diagnosis.get("regime") or {}
    if regime.get("regime_match") is not None:
        bits.append(f"regime_match={regime['regime_match']}: "
                    f"{regime.get('regime_match_note', '')}")
    src = diagnosis.get("source_comparison") or {}
    for m in (src.get("mismatches") or [])[:3]:
        bits.append(f"mismatch: {m}")
    return "; ".join(bits) if bits else "diagnosis carries no usable findings"


def _baseline_diagnosis(strategy_name, symbols, days, db_path):
    """Walk-forward report + diagnosis for the parent, used when the
    caller passes no diagnosis (CLI path). Returns (report, diagnosis)."""
    report = _backtest.walkforward(strategy_name, symbols, days=days)
    diag = _diagnosis.diagnose_backtest(report, strategy_name=strategy_name,
                                        db_path=db_path)
    return report, diag


def mutate(strategy_name, diagnosis, symbols, days=270, max_rounds=3,
           db_path=None):
    """Mutate a failed strategy from its diagnosis and re-test.

    ``diagnosis`` is a diagnosis.diagnose_backtest output dict (or None
    — a fresh walk-forward + diagnosis is then run for the parent).
    Each round tests every not-yet-applied single-change variant from
    MUTATIONS against the current best parent (round 1: the named
    strategy; later rounds: the best variant so far, stacking one more
    change). A round that produces no variant improving on the current
    best OOS expectancy stops the loop. Bounded by ``max_rounds``.
    Returns a JSON-able dict; also prints a human-readable summary.
    """
    symbols = list(symbols or DEFAULT_SYMBOLS)
    db_path = db_path or DEFAULT_DB_PATH
    parent = _strategies.get_strategy(strategy_name)
    if parent is None:
        raise KeyError(f"mutate: unknown strategy: {strategy_name} "
                       f"(registered: {sorted(_strategies.STRATEGIES)})")
    if diagnosis is None:
        _, diagnosis = _baseline_diagnosis(strategy_name, symbols, days,
                                           db_path)
    findings = _diagnosis_findings(diagnosis)
    parent_diag_id = diagnosis.get("id") or diagnosis.get("diagnosis_id")
    if parent_diag_id is None:
        try:
            parent_diag_id = _diagnosis.store_diagnosis(diagnosis,
                                                         db_path=db_path)
        except Exception:
            parent_diag_id = None

    # Baseline: the parent's own walk-forward numbers (post-fix, so the
    # ADX gate already fires for the parent too — the adx_gate variant
    # is therefore the gated rules made explicit, not a different gate).
    baseline_report = _backtest.walkforward(strategy_name, symbols,
                                            days=days)
    baseline = _wf_summary(baseline_report)
    baseline["diagnosis_id"] = parent_diag_id

    result = {
        "strategy": strategy_name,
        "symbols": symbols, "days": days, "max_rounds": max_rounds,
        "diagnosis_findings": findings,
        "parent_diagnosis_id": parent_diag_id,
        "baseline": baseline,
        "rounds": [], "variants": [], "kept": [], "disabled": [],
        "stopped_reason": None,
        "best_variant": None, "best_oos_expectancy_rs": baseline["oos_expectancy_rs"],
    }
    print(f"\n=== innovator.mutate: {strategy_name} ===")
    print(f"diagnosis findings: {findings}")
    print(f"baseline (walk-forward): OOS expectancy "
          f"Rs {baseline['oos_expectancy_rs']} over "
          f"{baseline['oos_round_trips']} round trips | OOS return "
          f"{baseline['oos_return_pct']}% | WFE "
          f"{baseline['wfe'] if baseline['wfe'] is not None else 'n/a'} | "
          f"hold-out {baseline['holdout_return_pct']}% "
          f"(Rs {baseline['holdout_expectancy_rs']}, "
          f"{baseline['holdout_round_trips']} RT) | "
          f"verdict {baseline['verdict']}")

    current_parent_name = strategy_name
    current_parent_eval = parent.evaluate
    current_parent_rules = list(parent.rules)
    current_best_exp = baseline["oos_expectancy_rs"]
    applied = []
    for round_no in range(1, max_rounds + 1):
        remaining = [m for m in MUTATIONS if m[0] not in applied]
        if not remaining:
            result["stopped_reason"] = (
                f"round {round_no}: no further single changes left to "
                "apply — all mutation-library changes have been stacked")
            break
        print(f"\n-- round {round_no} (parent: {current_parent_name}; "
              f"current best OOS expectancy Rs {current_best_exp}) --")
        round_entry = {"round": round_no, "parent": current_parent_name,
                       "variants": [], "best_variant": None,
                       "best_oos_expectancy_rs": None,
                       "improved": False}
        round_best = None
        for key, suffix, change, hypothesis, make in remaining:
            variant_name = f"{current_parent_name}_{suffix}"
            # Stacking guard: a stacked name must stay a fresh registry
            # entry; if it somehow already exists it is overwritten by
            # register (same fixed parameters — never re-tuned).
            variant_eval = make(current_parent_eval)
            rules = current_parent_rules + [change]
            _register_variant(
                variant_name, parent.mode,
                parent.source + " (innovator mutation)",
                rules, variant_eval, parent.min_bars,
                (parent.description or "") +
                f" Mutation: {change}")
            hyp = (f"{hypothesis} Diagnosis findings: {findings}")
            res = _test_variant(
                variant_name, symbols, days, db_path,
                parent_strategy=strategy_name, change_made=change,
                hypothesis=hyp, mode="mutation", rules=rules,
                source=(f"diagnosis:{parent_diag_id}"
                        if parent_diag_id is not None else "diagnosis:unrecorded"))
            res["mutation_key"] = key
            res["round"] = round_no
            _print_variant(res)
            round_entry["variants"].append(res)
            result["variants"].append(res)
            (result["kept"] if res["status"] == "active"
             else result["disabled"]).append(res["variant_name"])
            exp = (res.get("summary") or {}).get("oos_expectancy_rs")
            if exp is not None and (round_best is None
                                    or exp > round_best[1]):
                round_best = (res, exp)
        if round_best is not None:
            round_entry["best_variant"] = round_best[0]["variant_name"]
            round_entry["best_oos_expectancy_rs"] = round_best[1]
        result["rounds"].append(round_entry)
        if round_best is None or round_best[1] is None \
                or current_best_exp is None \
                or round_best[1] <= current_best_exp:
            best_txt = (f"Rs {round_best[1]}" if round_best is not None
                        and round_best[1] is not None else "no usable OOS expectancy")
            result["stopped_reason"] = (
                f"round {round_no} produced no improving variant "
                f"(best OOS expectancy {best_txt} vs current best "
                f"Rs {current_best_exp}) — loop stopped")
            print(f"\nSTOPPED: {result['stopped_reason']}")
            break
        # Improving variant becomes the next round's parent (one more
        # change stacked on it). This selects on OOS — see the module
        # docstring: the hold-out stays the untouched confirmation.
        current_best_exp = round_best[1]
        current_parent_name = round_best[0]["variant_name"]
        current_parent_eval = _strategies.get_strategy(
            current_parent_name).evaluate
        current_parent_rules = list(round_best[0]["rules"])
        applied.append(round_best[0]["mutation_key"])
        round_entry["improved"] = True
        result["best_variant"] = current_parent_name
        result["best_oos_expectancy_rs"] = current_best_exp
        print(f"round {round_no} improved: best is now "
              f"{current_parent_name} (OOS expectancy Rs {current_best_exp})")
    else:
        result["stopped_reason"] = (
            f"max_rounds ({max_rounds}) reached — loop stopped at the bound")
        print(f"\nSTOPPED: {result['stopped_reason']}")
    if result["stopped_reason"] is None:
        result["stopped_reason"] = "loop ended"
    print(f"\nmutate summary: {len(result['variants'])} variant(s) tested, "
          f"{len(result['kept'])} kept (active), "
          f"{len(result['disabled'])} disabled. "
          f"Best OOS expectancy Rs {result['best_oos_expectancy_rs']} "
          f"({result['best_variant'] or 'no variant improved on the baseline'}).")
    return result


# ---------------------------------------------------------------------------
# Condition discovery — under which conditions does the strategy work?
# ---------------------------------------------------------------------------

def _condition_checkers(atr_p33, atr_p67):
    """(key, label, check(bars, ctx) -> bool or None) for each candidate
    condition. ``None`` means the condition cannot be judged on this bar
    (e.g. ADX not yet computed) — the wrapper then treats the entry as
    not meeting the condition. Checks use only the bars/ctx the
    evaluation itself sees (no future bars)."""
    def adx_band(lo, hi):
        def check(bars, ctx):
            adx = (ctx or {}).get("adx14")
            if adx is None:
                return None
            return lo <= adx < hi if hi is not None else adx >= lo
        return check

    def relvol_band(lo, hi):
        def check(bars, ctx):
            norm = _norm(bars)
            vol = norm[-1].get("volume")
            avg = _avg_volume_prior(bars, 20)
            if vol is None or avg is None or avg <= 0:
                return None
            rv = vol / avg
            return lo <= rv < hi if hi is not None else rv >= lo
        return check

    def atr_band(lo, hi):
        def check(bars, ctx):
            pct = _last_atr_pct(bars)
            if pct is None:
                return None
            if lo is None:
                return pct <= hi
            if hi is None:
                return pct > lo
            return lo < pct <= hi
        return check

    return [
        ("adx_lt20", "ADX(14) < 20 (ranging)",
         adx_band(0, 20)),
        ("adx_20_25", "ADX(14) 20–25 (weak trend)",
         adx_band(20, 25)),
        ("adx_gt25", "ADX(14) >= 25 (trending)",
         adx_band(25, None)),
        ("relvol_lt1", "relative volume < 1.0x (below-average volume)",
         relvol_band(0, 1.0)),
        ("relvol_1_1_5", "relative volume 1.0–1.5x",
         relvol_band(1.0, 1.5)),
        ("relvol_gt1_5", "relative volume >= 1.5x (volume surge)",
         relvol_band(1.5, None)),
        ("atr_low", f"ATR% <= {atr_p33:.2f}% (low-vol tercile)"
         if atr_p33 is not None else "ATR% low tercile",
         atr_band(None, atr_p33) if atr_p33 is not None else None),
        ("atr_mid", f"ATR% {atr_p33:.2f}–{atr_p67:.2f}% (mid-vol tercile)"
         if atr_p33 is not None else "ATR% mid tercile",
         atr_band(atr_p33, atr_p67) if atr_p33 is not None else None),
        ("atr_high", f"ATR% > {atr_p67:.2f}% (high-vol tercile)"
         if atr_p67 is not None else "ATR% high tercile",
         atr_band(atr_p67, None) if atr_p67 is not None else None),
    ]


def _atr_terciles(bars_by_symbol):
    """ATR(14)-as-%-of-close tercile cutoffs pooled over all fetched
    bars (actual data, not assumed values). Returns (p33, p67) or
    (None, None) when too few ATR values exist."""
    vals = []
    for bars in bars_by_symbol.values():
        norm = _norm(bars)
        atr = _indicators.atr(norm, 14)
        for b, a in zip(norm, atr):
            if a is not None and b["close"]:
                vals.append(a / b["close"] * 100.0)
    if len(vals) < 30:
        return None, None
    vals.sort()
    return vals[len(vals) // 3], vals[2 * len(vals) // 3]


def discover_conditions(strategy_name, symbols, days=270, db_path=None):
    """Test ``strategy_name`` under candidate conditions and report
    which help.

    Method (honest, no faking): for each condition a runtime wrapper
    strategy is registered that delegates to the parent — but a BUY is
    only passed through when the condition holds on that bar; otherwise
    it becomes HOLD. Exits (SELL signals, stops, targets, square-off)
    are never gated: a position entered under the condition is still
    exited normally. Each condition is then replayed with
    backtest.backtest_symbol on the real fetched bars, per symbol, and
    pooled. A condition is "supported" only with >= 20 round trips and
    positive expectancy after costs. Conditions that cannot be
    implemented cleanly are skipped with the reason stated, not faked.
    Condition wrappers are diagnostic only — they are NOT stored in
    ``strategy_variants`` (only mutate/invent store rows there).
    Returns a JSON-able dict; also prints a human-readable summary.
    """
    symbols = list(symbols or DEFAULT_SYMBOLS)
    parent = _strategies.get_strategy(strategy_name)
    if parent is None:
        raise KeyError(f"discover_conditions: unknown strategy: "
                       f"{strategy_name} (registered: "
                       f"{sorted(_strategies.STRATEGIES)})")
    intraday = parent.mode == "intraday"
    interval = "5m" if intraday else "1d"
    fetch_days = min(days, 60) if intraday else min(days, 365)

    bars_by_symbol = {}
    errors = []
    for symbol in symbols:
        try:
            bars_by_symbol[symbol] = _backtest._fetch_bars(
                symbol, fetch_days, interval)
        except Exception as exc:  # noqa: BLE001 - fetch failure is a result
            errors.append(f"{symbol}: fetch failed: {exc}")
    if not bars_by_symbol:
        result = {"strategy": strategy_name, "symbols": symbols,
                  "days": days, "conditions": [], "supported": [],
                  "errors": errors,
                  "note": "no bars could be fetched for any symbol — "
                          "no condition could be tested"}
        print(f"\n=== innovator.discover_conditions: {strategy_name} ===")
        print("no bars fetched — nothing tested.")
        return result

    atr_p33, atr_p67 = _atr_terciles(bars_by_symbol)
    checkers = _condition_checkers(atr_p33, atr_p67)

    # Baseline: the parent unrestricted, on the same fetched bars, so
    # condition numbers are comparable to something.
    baseline_pnls, baseline_rt = [], 0
    for symbol, bars in bars_by_symbol.items():
        m = _backtest.backtest_symbol(strategy_name, symbol, bars)
        baseline_pnls.extend(m["round_trip_pnls"])
        baseline_rt += m["round_trips"]
    baseline_exp = (round(sum(baseline_pnls) / len(baseline_pnls), 2)
                    if baseline_pnls else None)

    conditions = []
    for key, label, check in checkers:
        if check is None:
            conditions.append({
                "condition": key, "label": label,
                "expectancy_rs": None, "round_trips": 0,
                "mean_return_pct": None, "supported": False,
                "skipped": True,
                "note": "could not be implemented: ATR% terciles could "
                        "not be computed from the fetched bars (too few "
                        "ATR values) — skipped rather than faked"})
            continue
        wrapper_name = f"{strategy_name}_cond_{key}"

        def _make_eval(parent_eval, check_fn, label_txt):
            def evaluate(bars, ctx=None):
                sig = parent_eval(bars, ctx)
                if sig.action != "BUY":
                    return sig
                met = check_fn(bars, ctx)
                if met is True:
                    return sig
                why = ("condition could not be judged on this bar "
                       "(indicator not ready)")
                if met is False:
                    why = f"condition not met: {label_txt}"
                return _strategies.Signal(
                    "HOLD", f"condition-gated entry refused — {why}",
                    confidence=0.0, extra=dict(sig.extra or {}))
            return evaluate

        _register_variant(
            wrapper_name, parent.mode,
            parent.source + " (innovator condition-discovery wrapper)",
            list(parent.rules) + [f"BUY only when: {label}"],
            _make_eval(parent.evaluate, check, label),
            parent.min_bars,
            (parent.description or "") + f" Condition discovery: {label}.")
        pnls, rts, rets = [], 0, []
        per_symbol = []
        for symbol, bars in bars_by_symbol.items():
            m = _backtest.backtest_symbol(wrapper_name, symbol, bars)
            pnls.extend(m["round_trip_pnls"])
            rts += m["round_trips"]
            rets.append(m["strategy_return_pct"])
            per_symbol.append({"symbol": symbol,
                               "round_trips": m["round_trips"],
                               "expectancy_rs": m["expectancy_per_trade_rs"],
                               "return_pct": m["strategy_return_pct"]})
        exp = (round(sum(pnls) / len(pnls), 2) if pnls else None)
        supported = bool(exp is not None and exp > 0
                         and rts >= SUPPORT_MIN_ROUND_TRIPS)
        note = ""
        if rts == 0:
            note = ("no round trips under this condition — the condition "
                    "never admitted an entry"
                    + (" (for ADX < 20 this is expected: the parent "
                       "already stands aside there)" if key == "adx_lt20"
                       else ""))
        elif not supported and exp is not None and exp > 0:
            note = (f"positive expectancy but only {rts} round trips "
                    f"(need >= {SUPPORT_MIN_ROUND_TRIPS} to call it "
                    "supported)")
        conditions.append({
            "condition": key, "label": label,
            "expectancy_rs": exp, "round_trips": rts,
            "mean_return_pct": (round(sum(rets) / len(rets), 2)
                                if rets else None),
            "win_rate_pct": (round(100 * sum(1 for p in pnls if p > 0)
                                   / len(pnls), 1) if pnls else None),
            "supported": supported, "skipped": False, "note": note,
            "per_symbol": per_symbol})

    supported = [c["condition"] for c in conditions if c["supported"]]
    result = {
        "strategy": strategy_name, "symbols": symbols, "days": days,
        "mode": parent.mode, "interval": interval,
        "atr_pct_terciles": {"p33": _r(atr_p33), "p67": _r(atr_p67),
                             "note": "ATR(14) as % of close, pooled over "
                                     "all fetched bars"},
        "baseline": {"expectancy_rs": baseline_exp,
                     "round_trips": baseline_rt,
                     "note": "parent unrestricted, same fetched bars"},
        "conditions": conditions, "supported": supported,
        "errors": errors,
        "support_rule": (f"supported only with >= "
                         f"{SUPPORT_MIN_ROUND_TRIPS} round trips and "
                         "positive expectancy after costs"),
    }
    print(f"\n=== innovator.discover_conditions: {strategy_name} ===")
    print(f"baseline (unrestricted, same bars): expectancy "
          f"Rs {baseline_exp} over {baseline_rt} round trips")
    print(f"ATR% terciles (actual data): p33 "
          f"{_r(atr_p33) if atr_p33 is not None else 'n/a'}%, p67 "
          f"{_r(atr_p67) if atr_p67 is not None else 'n/a'}%")
    for c in conditions:
        flag = "SUPPORTED" if c["supported"] else ("SKIPPED" if c["skipped"]
                                                   else "not supported")
        print(f"  {c['label']}: expectancy Rs {c['expectancy_rs']} over "
              f"{c['round_trips']} round trips | mean return "
              f"{c['mean_return_pct']}% | {flag}"
              + (f" — {c['note']}" if c.get("note") else ""))
    for e in errors:
        print(f"  [ERROR] {e}")
    print(f"supported conditions: {supported or 'none'}")
    return result


# ---------------------------------------------------------------------------
# Inventions — novel rule combinations from the indicator/pattern library
# ---------------------------------------------------------------------------

def _eval_invented_vwap_vol_spike(bars, ctx=None):
    """VWAP + volume-spike + ATR-based stop (intraday).

    Rules: ADX gate (>= 20 to trade, via ctx adx14 when supplied);
    uptrend (price above VWAP and EMA20 above EMA50); pullback touched
    VWAP in the last 6 bars and closed back above it; entry-bar volume
    >= 1.5x the 20-bar average before it; stop = entry - 1.0x ATR(14);
    target = 2R. The difference from vwap_pullback: the volume bar is
    1.5x (not 1.0x average) and the stop is a pure ATR stop, not the
    pullback low / VWAP - 0.5x ATR."""
    bars = _norm(bars)
    gate = _strategies._adx_gate(ctx)
    if gate is not None:
        return gate
    if len(bars) < 30:
        return _strategies.Signal(
            "HOLD", f"not enough intraday bars ({len(bars)}, need >= 30)",
            confidence=0.0)
    closes = [b["close"] for b in bars]
    e20 = _indicators.ema(closes, 20)
    e50 = _indicators.ema(closes, 50)
    vw = _indicators.vwap(bars)
    atr = _indicators.atr(bars, 14)
    i = len(bars) - 1
    if e20[i] is None or e50[i] is None or vw[i] is None or atr[i] is None:
        return _strategies.Signal(
            "HOLD", "trend/VWAP/ATR not ready", confidence=0.0)
    price = closes[i]
    if not (price > vw[i] and e20[i] > e50[i]):
        return _strategies.Signal(
            "HOLD", "no uptrend (price must be above VWAP and EMA20 above "
                    "EMA50)", confidence=0.0,
            extra={"vwap": round(vw[i], 2), "ema20": round(e20[i], 2),
                   "ema50": round(e50[i], 2)})
    touched = any(bars[j]["low"] <= vw[j] * 1.003
                  for j in range(max(0, i - 5), i + 1)
                  if vw[j] is not None)
    if not touched or price <= vw[i]:
        return _strategies.Signal(
            "HOLD", "no VWAP pullback bounce in the last 6 bars",
            confidence=0.0, extra={"vwap": round(vw[i], 2)})
    avg_vol = _avg_volume_prior(bars, 20)
    vol = bars[i].get("volume")
    if vol is None or avg_vol is None or vol < 1.5 * avg_vol:
        return _strategies.Signal(
            "HOLD", "VWAP bounce without a 1.5x volume spike — rejected",
            confidence=0.0, extra={"vwap": round(vw[i], 2)})
    stop = round(price - atr[i], 2)
    if stop >= price:
        return _strategies.Signal("HOLD", "ATR stop invalid", confidence=0.0)
    target = round(price + 2.0 * (price - stop), 2)
    return _strategies.Signal(
        "BUY", f"VWAP pullback bounce on {vol / avg_vol:.1f}x volume, "
               f"stop 1.0x ATR(14) ({atr[i]:.2f}) below entry, target 2R",
        stop=stop, target=target, confidence=0.65,
        extra={"vwap": round(vw[i], 2), "ema20": round(e20[i], 2),
               "ema50": round(e50[i], 2), "atr14": round(atr[i], 2),
               "volume_mult": round(vol / avg_vol, 2)})


def _eval_invented_macd_hist_rsi_adx(bars, ctx=None):
    """MACD histogram flip + RSI filter + ADX gate (delivery, daily).

    Rules: MACD(12,26,9) histogram flips from <= 0 to > 0 (momentum
    turning up); RSI(14) between 40 and 65 (not overbought, not weak);
    ADX(14) >= 25 from ctx (confirmed trend — HOLD when unknown or
    below 25, never guessed); stop = entry - 2.0x ATR(14); target 2R.
    The histogram flip is the timing trigger, RSI/ADX are the filters —
    a combination none of the built-in or researched strategies uses."""
    bars = _norm(bars)
    closes = [b["close"] for b in bars]
    if len(closes) < 40:
        return _strategies.Signal(
            "HOLD", f"not enough history ({len(closes)} bars, need 40)",
            confidence=0.0)
    m = _indicators.macd(closes, 12, 26, 9)
    hist = m["histogram"]
    r = _indicators.rsi(closes, 14)
    atr = _indicators.atr(bars, 14)
    i = len(closes) - 1
    if hist[i] is None or hist[i - 1] is None or r[i] is None \
            or atr[i] is None:
        return _strategies.Signal(
            "HOLD", "MACD/RSI/ATR not ready", confidence=0.0)
    adx = (ctx or {}).get("adx14")
    if adx is None:
        return _strategies.Signal(
            "HOLD", "ADX(14) unknown — trend cannot be confirmed "
                    "(need >= 25), standing aside", confidence=0.0)
    if adx < 25:
        return _strategies.Signal(
            "HOLD", f"ADX(14) {adx:.1f} < 25 — no confirmed trend",
            confidence=0.0)
    price = closes[i]
    if not (hist[i - 1] <= 0 < hist[i]):
        return _strategies.Signal(
            "HOLD", f"no MACD histogram flip (hist {hist[i - 1]:.2f} -> "
                    f"{hist[i]:.2f})", confidence=0.0,
            extra={"macd_histogram": round(hist[i], 2)})
    if not (40 <= r[i] <= 65):
        return _strategies.Signal(
            "HOLD", f"MACD histogram flipped up but RSI(14) {r[i]:.1f} "
                    "outside 40-65 — filtered out", confidence=0.0,
            extra={"rsi": round(r[i], 1),
                   "macd_histogram": round(hist[i], 2)})
    stop = round(price - 2.0 * atr[i], 2)
    if stop >= price:
        return _strategies.Signal("HOLD", "ATR stop invalid", confidence=0.0)
    target = round(price + 2.0 * (price - stop), 2)
    return _strategies.Signal(
        "BUY", f"MACD histogram flipped positive ({hist[i - 1]:.2f} -> "
               f"{hist[i]:.2f}) with RSI {r[i]:.1f} and ADX {adx:.1f}; "
               "stop 2.0x ATR, target 2R",
        stop=stop, target=target, confidence=0.65,
        extra={"macd_histogram": round(hist[i], 2), "rsi": round(r[i], 1),
               "adx14": round(adx, 1), "atr14": round(atr[i], 2)})


def _bollinger_bands(closes, window=20, mult=2.0):
    """(mid, upper, lower) for the window ending at the last close."""
    win = closes[-window:]
    mid = statistics.fmean(win)
    sd = statistics.pstdev(win)
    return mid, mid + mult * sd, mid - mult * sd


def _eval_invented_bb_squeeze_breakout(bars, ctx=None):
    """Bollinger-band squeeze (bandwidth percentile) + breakout
    (delivery, daily).

    Rules: Bollinger Bands (20, 2); bandwidth = (upper - lower) / mid.
    A squeeze is present when the lowest bandwidth in the last 6 bars
    is at or below the 20th percentile of the last 100 bandwidths
    (volatility compressed — the coil before a move). BUY when the
    close breaks above the upper band while a squeeze was present in
    the last 6 bars; stop = entry - 2.0x ATR(14); target 2R. The
    squeeze percentile is computed from the actual bars in the window,
    never an assumed threshold."""
    bars = _norm(bars)
    closes = [b["close"] for b in bars]
    if len(closes) < 120:
        return _strategies.Signal(
            "HOLD", f"not enough history ({len(closes)} bars, need 120 "
                    "for the 100-bar bandwidth percentile)",
            confidence=0.0)
    atr = _indicators.atr(bars, 14)
    i = len(closes) - 1
    if atr[i] is None:
        return _strategies.Signal("HOLD", "ATR not ready", confidence=0.0)
    # Bandwidth series for the last 100 windows ending at or before i.
    bandwidths = []
    for j in range(i - 99, i + 1):
        mid, upper, lower = _bollinger_bands(closes[:j + 1])
        bandwidths.append((upper - lower) / mid if mid else 0.0)
    ordered = sorted(bandwidths)
    p20 = ordered[int(0.20 * (len(ordered) - 1))]
    recent_low = min(bandwidths[-6:])
    squeeze = recent_low <= p20
    mid, upper, lower = _bollinger_bands(closes)
    price = closes[i]
    if not squeeze:
        return _strategies.Signal(
            "HOLD", f"no Bollinger squeeze (recent bandwidth low "
                    f"{recent_low:.4f} > 20th percentile {p20:.4f})",
            confidence=0.0,
            extra={"bandwidth_p20": round(p20, 4),
                   "bandwidth_now": round(bandwidths[-1], 4)})
    if price <= upper:
        return _strategies.Signal(
            "HOLD", f"Bollinger squeeze present but no breakout — close "
                    f"{price:.2f} below upper band {upper:.2f}",
            confidence=0.0,
            extra={"bollinger_upper": round(upper, 2),
                   "bandwidth_p20": round(p20, 4)})
    stop = round(price - 2.0 * atr[i], 2)
    if stop >= price:
        return _strategies.Signal("HOLD", "ATR stop invalid", confidence=0.0)
    target = round(price + 2.0 * (price - stop), 2)
    return _strategies.Signal(
        "BUY", f"Bollinger squeeze breakout: close {price:.2f} above "
               f"upper band {upper:.2f} after bandwidth compressed to "
               f"<= 20th percentile ({p20:.4f}); stop 2.0x ATR, target 2R",
        stop=stop, target=target, confidence=0.65,
        extra={"bollinger_mid": round(mid, 2),
               "bollinger_upper": round(upper, 2),
               "bandwidth_p20": round(p20, 4),
               "atr14": round(atr[i], 2)})


# (name, mode, min_bars, hypothesis, indicators_used, parameters, rules,
#  evaluate) — parameters fixed before any test.
INVENTIONS = [
    ("invented_vwap_vol_spike", "intraday", 30,
     "A VWAP pullback only pays when real buying arrives on the bounce: "
     "demanding a 1.5x volume spike (not just average volume) plus a "
     "clean 1.0x ATR stop should filter out the weak bounces that bleed "
     "the parent strategy, while the ATR stop keeps losers uniform.",
     ["VWAP", "EMA20/EMA50", "ATR(14)", "relative volume (1.5x, 20-bar)",
      "ADX(14) gate"],
     {"volume_mult": 1.5, "volume_window": 20, "stop_atr_mult": 1.0,
      "target_rr": 2.0, "adx_gate": 20},
     ["ADX regime gate when supplied in ctx (ADX < 20 -> stand aside)",
      "Uptrend only: price above VWAP and EMA20 above EMA50",
      "BUY the bounce after a pullback touches VWAP (last 6 bars) and "
      "closes back above it, on >= 1.5x the 20-bar average volume",
      "Stop = entry - 1.0x ATR(14); target 2R",
      "Square off 15:15 IST"],
     _eval_invented_vwap_vol_spike),
    ("invented_macd_hist_rsi_adx", "delivery", 40,
     "Momentum turning points (MACD histogram flips) are only worth "
     "buying when the move has strength behind it: RSI in the 40-65 "
     "band says the stock is neither weak nor overbought, and ADX >= 25 "
     "says a trend is actually under way. The flip times the entry; the "
     "filters should keep it out of choppy, trendless flips.",
     ["MACD(12,26,9) histogram", "RSI(14)", "ADX(14)", "ATR(14)"],
     {"macd": [12, 26, 9], "rsi_low": 40, "rsi_high": 65,
      "adx_min": 25, "stop_atr_mult": 2.0, "target_rr": 2.0},
     ["BUY when the MACD histogram flips from <= 0 to > 0",
      "Only when RSI(14) is between 40 and 65",
      "Only when ADX(14) >= 25 (confirmed trend; unknown ADX -> no trade)",
      "Stop = entry - 2.0x ATR(14); target 2R"],
     _eval_invented_macd_hist_rsi_adx),
    ("invented_bb_squeeze_breakout", "delivery", 120,
     "Volatility compresses before it expands: a Bollinger squeeze "
     "(bandwidth at or below its 20th percentile over the last 100 "
     "bars) marks the coil, and the breakout above the upper band marks "
     "the direction. Buying only the breakout out of a measured squeeze "
     "should avoid chasing breakouts out of already-expanded bands, "
     "which are the ones that reverse.",
     ["Bollinger Bands (20, 2)", "bandwidth percentile (20th of last 100)",
      "ATR(14)"],
     {"bollinger_window": 20, "bollinger_mult": 2.0,
      "squeeze_percentile": 20, "squeeze_lookback_bars": 100,
      "stop_atr_mult": 2.0, "target_rr": 2.0},
     ["Bollinger squeeze: lowest bandwidth in the last 6 bars <= 20th "
      "percentile of the last 100 bandwidths",
      "BUY when the close breaks above the upper Bollinger Band while a "
      "squeeze was present in the last 6 bars",
      "Stop = entry - 2.0x ATR(14); target 2R"],
     _eval_invented_bb_squeeze_breakout),
]


def invent(hypothesis, symbols, days=270, db_path=None):
    """Invent novel rule combinations, walk-forward backtest each, and
    store each in ``strategy_variants`` with parent_strategy 'invented'.

    ``hypothesis`` is the direction the inventions should explore (free
    text, e.g. "trend + volume confirmation"); each invention records
    it plus its own specific hypothesis, the indicators used, and its
    fixed parameters (provenance). Same keep/disable rule as mutate.
    Returns a JSON-able dict; also prints a human-readable summary.
    """
    symbols = list(symbols or DEFAULT_SYMBOLS)
    db_path = db_path or DEFAULT_DB_PATH
    direction = (str(hypothesis).strip()
                 if hypothesis else "novel rule combinations from the "
                 "indicator/pattern library")
    result = {"hypothesis_direction": direction, "symbols": symbols,
              "days": days, "inventions": [], "kept": [], "disabled": []}
    print(f"\n=== innovator.invent: {direction} ===")
    for name, mode, min_bars, hyp, indicators_used, params, rules, evaluate in INVENTIONS:
        full_hypothesis = f"{direction} — {hyp}"
        _register_variant(
            name, mode,
            "innovator invention (no external source — rule combination "
            "designed from indicators.py + strategies.py)",
            list(rules), evaluate, min_bars,
            f"Invention: {hyp}")
        res = _test_variant(
            name, symbols, days, db_path, parent_strategy="invented",
            change_made=("novel rule combination (no parent strategy): "
                         + "; ".join(rules)),
            hypothesis=full_hypothesis, mode="invention", rules=rules,
            source=f"invent:{direction[:120]}")
        res["indicators_used"] = list(indicators_used)
        res["parameters"] = params
        _print_variant(res)
        result["inventions"].append(res)
        (result["kept"] if res["status"] == "active"
         else result["disabled"]).append(name)
    print(f"\ninvent summary: {len(result['inventions'])} invention(s) "
          f"tested, {len(result['kept'])} kept (active), "
          f"{len(result['disabled'])} disabled.")
    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv=None):
    """CLI: mutate / discover / invent, each printing its summary.
    mutate with no --diagnosis runs a fresh walk-forward + diagnosis
    for the parent first."""
    import argparse

    ap = argparse.ArgumentParser(
        description="Strategy Designer / Innovator — mutate, discover, "
                    "invent. Paper trading only.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("mutate", "discover", "invent"):
        p = sub.add_parser(name)
        p.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
        p.add_argument("--days", type=int, default=270)
        p.add_argument("--db", default=None, help="Path to agent.db")
        if name == "mutate":
            p.add_argument("--strategy", required=True)
            p.add_argument("--max-rounds", type=int, default=3)
        elif name == "discover":
            p.add_argument("--strategy", required=True)
        else:
            p.add_argument("--hypothesis", default="",
                           help="direction to explore, e.g. 'trend + "
                                "volume confirmation'")
    args = ap.parse_args(argv)
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    if args.cmd == "mutate":
        _, diag = _baseline_diagnosis(args.strategy, symbols, args.days,
                                      args.db)
        out = mutate(args.strategy, diag, symbols, days=args.days,
                     max_rounds=args.max_rounds, db_path=args.db)
        return 0 if out["kept"] else 1
    if args.cmd == "discover":
        out = discover_conditions(args.strategy, symbols, days=args.days,
                                  db_path=args.db)
        return 0 if out["supported"] else 1
    out = invent(args.hypothesis, symbols, days=args.days, db_path=args.db)
    return 0 if out["kept"] else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())

"""Hypothesis loop (scientist loop) — test one stored paper hypothesis
end to end.

PAPER TRADING ONLY. Simulated trades, no broker, no real orders, no
credentials, no paid APIs.

Pipeline (one hypothesis per run, unless told otherwise):
  1. pick     — the newest untested hypothesis from the ``hypotheses``
                table (status 'proposed', not already recorded as
                not-encodable), or the one named by --hypothesis-id.
  2. encode   — turn the hypothesis into a testable rule using the
                existing indicator library:
                  * time_series_momentum -> a past-return rule: long
                    when the past 63-day return is positive, exit when
                    it is negative (the paper's "short-run" momentum,
                    lookback fixed BEFORE the test);
                  * mean_reversion -> research.py's Bollinger
                    mean-reversion pattern (reused, not re-implemented);
                  * volume -> the time-series momentum rule with
                    innovator's relative-volume filter (1.5x, 20-bar);
                A hypothesis whose mechanism_kind has no encoding in
                the library (orchestration, ml_architecture,
                order_flow_microstructure, ...) is recorded as
                not-encodable with the reason and NEVER forced into a
                rule.
  3. test     — ``backtest.walkforward`` on real Yahoo daily bars
                (the only path to a PASS verdict).
  4. diagnose — ``diagnosis.diagnose_backtest`` + store the diagnosis.
  5. mutate   — if the walk-forward verdict is not PASS, ONE
                ``innovator.mutate`` round (max_rounds=1) from the
                diagnosis. The hypothesis verdict itself is still
                decided by the ORIGINAL encoding's walk-forward result:
                a mutation that passes is recorded as a refinement,
                not as confirmation of the hypothesis as stated.
  6. reflect  — ``reflection.reflect`` best-effort, where applicable
                (it scores recorded decisions; a fresh hypothesis test
                usually leaves nothing scorable yet, and that is
                reported honestly rather than forced).
  7. record   — the hypothesis row is updated to confirmed / refuted /
                inconclusive with the full walk-forward numbers in
                ``result_json``.

Verdict rule (same keep rule as innovator.py): the hypothesis is
CONFIRMED only when the walk-forward report verdict is PASS (OOS
expectancy after costs > 0, >= 10 OOS round trips, OOS drawdown below
buy-and-hold on >= half the segments, WFE >= 0.3). A walk-forward
FAIL refutes it. Any other verdict (PROVISIONAL on too few trips,
SCREEN ONLY, or an error) is INCONCLUSIVE — never a pass, never a
refutation on insufficient evidence.

Public API:
    hypothesise(hypothesis_id=None, symbols=None, days=270,
                db_path=None) -> dict
    pick_hypothesis(conn, hypothesis_id=None) -> dict | None

CLI:
    python hypothesise.py [--hypothesis-id N] [--symbols ...] [--days 270]
"""

import argparse
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import backtest as _backtest
import db as _db
import diagnosis as _diagnosis
import indicators as _indicators
import strategies as _strategies

try:
    import innovator as _innovator
except ImportError:  # pragma: no cover - innovator missing
    _innovator = None
try:
    import reflection as _reflection
except ImportError:  # pragma: no cover - reflection missing
    _reflection = None
try:
    import research as _research
except ImportError:  # pragma: no cover - research missing
    _research = None

_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(_HERE, "agent.db")
DEFAULT_SYMBOLS = ["RELIANCE.NS", "TCS.NS", "INFY.NS"]
_TZ = ZoneInfo("Asia/Kolkata")

# The paper's "short run" for time-series momentum: a 63-trading-day
# (~3 month) lookback, fixed BEFORE any test — never tuned after
# seeing a result.
TS_MOMENTUM_LOOKBACK = 63


def _now():
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _r(value, nd=2):
    try:
        return None if value is None else round(float(value), nd)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Picking
# ---------------------------------------------------------------------------

def pick_hypothesis(conn, hypothesis_id=None):
    """The hypothesis to test: the named id, or the newest 'proposed'
    row that has not already been recorded as not-encodable.

    A not-encodable hypothesis stays 'proposed' (it was never tested),
    so the picker skips rows whose stored ``result_json`` already says
    ``{"encodable": false, ...}`` — otherwise every run would re-pick
    the same untestable paper. Returns the row dict or None.
    """
    if hypothesis_id is not None:
        row = _db.get_hypothesis(conn, hypothesis_id)
        if row is None:
            raise KeyError(f"no hypothesis with id {hypothesis_id}")
        return row
    for row in _db.list_hypotheses(conn, status="proposed"):
        result = row.get("result_json")
        if isinstance(result, dict) and result.get("encodable") is False:
            continue
        return row
    return None


def _update(conn, hyp_id, fields):
    fields = dict(fields)
    fields["updated_ts"] = _now()
    _db.update_hypothesis(conn, hyp_id, fields)


# ---------------------------------------------------------------------------
# Encoding — hypothesis -> Strategy (existing indicator library only)
# ---------------------------------------------------------------------------

def _norm(bars):
    return _strategies._norm_bars(bars)


def _bracket(price, stop, rr=2.0):
    risk = price - stop
    if risk <= 0:
        return None, None
    return stop, round(price + rr * risk, 2)


def _eval_time_series_momentum(lookback=TS_MOMENTUM_LOOKBACK):
    """Past-return momentum (Shi & Zhou 2017, arXiv:1702.07374):
    time-series momentum in the SHORT run — an asset whose own past
    return is positive keeps rising; the long-run effect in the same
    paper is contrarian, so this encoding tests the short-run leg
    only and says so.

    BUY when close > close ``lookback`` bars ago (positive past
    return); SELL when close < close ``lookback`` bars ago. Stop =
    entry - 2.0x ATR(14); target 2R (the research.py convention).
    """
    def evaluate(bars, ctx=None):
        bars = _norm(bars)
        closes = [b["close"] for b in bars]
        if len(closes) < lookback + 2:
            return _strategies.Signal(
                "HOLD", f"not enough history ({len(closes)} bars, need "
                        f"{lookback + 2})", confidence=0.0)
        i = len(closes) - 1
        price = closes[i]
        past = closes[i - lookback]
        past_return = (price - past) / past if past else 0.0
        atr = _indicators.atr(bars, 14)
        atr_v = atr[i] if atr[i] else price * 0.02
        stop = round(price - 2.0 * atr_v, 2)
        stop, target = _bracket(price, stop, rr=2.0)
        if past_return > 0:
            return _strategies.Signal(
                "BUY", f"time-series momentum: past {lookback}-day return "
                       f"{past_return * 100:.1f}% > 0 — long the trend",
                stop=stop, target=target, confidence=0.6,
                extra={"past_return_pct": round(past_return * 100, 2),
                       "lookback_days": lookback})
        if past_return < 0:
            return _strategies.Signal(
                "SELL", f"time-series momentum: past {lookback}-day return "
                        f"{past_return * 100:.1f}% < 0 — exit / stand aside",
                stop=stop, target=target, confidence=0.6,
                extra={"past_return_pct": round(past_return * 100, 2),
                       "lookback_days": lookback})
        return _strategies.Signal(
            "HOLD", f"past {lookback}-day return is 0 — no momentum "
                    "signal", confidence=0.0,
            extra={"past_return_pct": 0.0, "lookback_days": lookback})

    return evaluate


def _encode_mean_reversion(hyp):
    """Reuse research.py's Bollinger mean-reversion pattern (the
    pattern library's encoding of mean reversion), sourced from the
    paper's arXiv URL. Returns (strategy_name, rules, note)."""
    if _research is None:
        return None, [], "research.py unavailable — cannot reuse its pattern"
    pattern_name = "bollinger_mean_reversion"
    pattern = _research.PATTERNS[pattern_name]
    params, from_page = _research._extract_params(
        pattern, (hyp.get("mechanism") or "").lower())
    result_json = hyp.get("result_json") or {}
    source_url = (result_json.get("abs_url")
                  or f"https://arxiv.org/abs/{hyp.get('arxiv_id') or ''}")
    strat, rules, _desc = _research.encode_strategy(
        pattern_name, params, source_url, hyp.get("paper") or "",
        hyp.get("mechanism") or "", from_page)
    _strategies.register_strategy(strat.name, strat)
    return strat.name, rules, (
        "research.py bollinger_mean_reversion pattern "
        f"(params {params}, params_from_page={from_page})")


def _encode_volume(hyp):
    """Volume hypothesis: the time-series momentum rule with
    innovator's relative-volume filter (entry only on >= 1.5x the
    20-bar average volume). Returns (strategy_name, rules, note)."""
    if _innovator is None:
        return None, [], "innovator.py unavailable — no relvol filter"
    name = "hyp_ts_momentum_relvol"
    evaluate = _innovator._eval_relvol(
        _eval_time_series_momentum(), mult=1.5, window=20)
    rules = [
        f"BUY when the past {TS_MOMENTUM_LOOKBACK}-day return is positive "
        "(time-series momentum)",
        "SELL when the past 63-day return is negative",
        "Entry only when the entry bar's volume is >= 1.5x the 20-bar "
        "average volume before it (relative-volume filter)",
        "HOLD otherwise; stop 2x ATR(14) below entry, 2R take-profit "
        "target",
    ]
    strat = _strategies.Strategy(
        name=name, mode="delivery",
        source="hypothesis loop (volume filter on time-series momentum)",
        source_url=(f"https://arxiv.org/abs/{hyp.get('arxiv_id') or ''}"),
        rules=rules, evaluate=evaluate,
        min_bars=TS_MOMENTUM_LOOKBACK + 2,
        description=("Time-series momentum (past 63-day return) with a "
                     "1.5x relative-volume entry filter, from hypothesis "
                     f"{hyp.get('id')}."))
    _strategies.register_strategy(name, strat)
    return name, rules, "time-series momentum + innovator relvol filter"


# mechanism_kind -> encoder(hyp) -> (strategy_name, rules, note) or
# (None, [], reason) when not encodable.
_ENCODERS = {
    "time_series_momentum": None,  # handled inline (needs the lookback)
    "mean_reversion": _encode_mean_reversion,
    "volume": _encode_volume,
}

_NOT_ENCODABLE_REASONS = {
    "orchestration": (
        "multi-agent orchestration is a decision-organisation claim, "
        "not a price-level mechanism: there is no rule in the "
        "indicator library (SMA/RSI/MACD/ADX/ATR/VWAP/Bollinger) that "
        "encodes 'assemble a team per market state'. Testable only at "
        "the team level (meta.py / graph.py), not as a strategy."),
    "ml_architecture": (
        "the paper's claim is about a trained attention/transformer "
        "architecture; no transformer/LSTM exists in the indicator "
        "library, so there is no rule to encode."),
    "order_flow_microstructure": (
        "the mechanism needs order-book / tick-level order-flow data; "
        "the current data source (daily Yahoo bars) has no order flow, "
        "so no rule can be encoded from it."),
    "risk_premium": (
        "the paper names a risk premium but no price-level rule for "
        "harvesting it; encoding would require the specific premium's "
        "construction, which the abstract does not state."),
    "unclassified": (
        "the abstract could not be classified into a mechanism kind, "
        "so no encoding is attempted rather than one being forced."),
}


def encode_hypothesis(hyp):
    """Encode a hypothesis row into a registered Strategy.

    Returns {"strategy_name", "rules", "note", "encodable", "reason"}.
    ``encodable`` False means the hypothesis cannot be encoded with
    the existing indicator library — the reason is recorded and no
    rule is forced.
    """
    kind = hyp.get("mechanism_kind") or "unclassified"
    if kind == "time_series_momentum":
        name = f"hyp_ts_momentum_{TS_MOMENTUM_LOOKBACK}"
        rules = [
            f"BUY when the past {TS_MOMENTUM_LOOKBACK}-day return is "
            "positive (short-run time-series momentum)",
            f"SELL when the past {TS_MOMENTUM_LOOKBACK}-day return is "
            "negative",
            "HOLD otherwise; stop 2x ATR(14) below entry, 2R "
            "take-profit target",
            "Note: tests the paper's SHORT-RUN momentum leg only; the "
            "same paper finds a CONTRARIAN effect in the long run, "
            "which this encoding does not test.",
        ]
        strat = _strategies.Strategy(
            name=name, mode="delivery",
            source="paper hypothesis (arXiv:1702.07374)",
            source_url=(f"https://arxiv.org/abs/"
                        f"{hyp.get('arxiv_id') or ''}"),
            rules=rules, evaluate=_eval_time_series_momentum(),
            min_bars=TS_MOMENTUM_LOOKBACK + 2,
            description=("Short-run time-series momentum: long when the "
                         f"past {TS_MOMENTUM_LOOKBACK}-day return is "
                         "positive. From hypothesis "
                         f"{hyp.get('id')}."))
        _strategies.register_strategy(name, strat)
        return {"strategy_name": name, "rules": rules,
                "note": f"time-series momentum, lookback "
                        f"{TS_MOMENTUM_LOOKBACK} days (fixed before test)",
                "encodable": True, "reason": None}
    encoder = _ENCODERS.get(kind)
    if encoder is not None:
        name, rules, note = encoder(hyp)
        if name is None:
            return {"strategy_name": None, "rules": [], "note": note,
                    "encodable": False, "reason": note}
        return {"strategy_name": name, "rules": rules, "note": note,
                "encodable": True, "reason": None}
    reason = _NOT_ENCODABLE_REASONS.get(
        kind, _NOT_ENCODABLE_REASONS["unclassified"])
    return {"strategy_name": None, "rules": [], "note": reason,
            "encodable": False, "reason": reason}


# ---------------------------------------------------------------------------
# The loop
# ---------------------------------------------------------------------------

def _wf_summary(report):
    """The deciding numbers from a walk-forward report. Missing pieces
    stay None — never guessed."""
    if not isinstance(report, dict):
        return {"verdict": "FAILED", "error": "walk-forward returned no report",
                "oos_expectancy_rs": None, "oos_round_trips": 0,
                "oos_return_pct": None, "wfe": None,
                "holdout_return_pct": None, "holdout_expectancy_rs": None,
                "holdout_round_trips": 0}
    agg = report.get("aggregate_oos") or {}
    holdout = report.get("holdout") or {}
    return {
        "verdict": report.get("verdict"),
        "oos_expectancy_rs": _r(agg.get("oos_expectancy_rs")),
        "oos_round_trips": agg.get("oos_round_trips") or 0,
        "oos_return_pct": _r(agg.get("mean_oos_return_pct")),
        "is_return_pct": _r(agg.get("mean_is_return_pct")),
        "wfe": _r(report.get("walkforward_efficiency"), 3),
        "wfe_label": report.get("wfe_label"),
        "verdict_reasons": list(report.get("verdict_reasons") or []),
        "holdout_return_pct": _r(holdout.get("return_pct")),
        "holdout_expectancy_rs": _r(holdout.get("expectancy_rs")),
        "holdout_round_trips": holdout.get("round_trips") or 0,
        "holdout_verdict": holdout.get("verdict"),
        "disabled": bool(report.get("disabled")),
    }


def hypothesise(hypothesis_id=None, symbols=None, days=270, db_path=None):
    """Run the scientist loop on ONE hypothesis.

    Returns a JSON-able dict and prints a human-readable summary.
    Bounded: one hypothesis per call, one mutate round at most.
    """
    symbols = list(symbols or DEFAULT_SYMBOLS)
    db_path = db_path or DEFAULT_DB_PATH
    conn = _db.init_db(db_path)
    try:
        hyp = pick_hypothesis(conn, hypothesis_id)
    finally:
        conn.close()
    if hyp is None:
        result = {"hypothesis_id": hypothesis_id, "status": "none",
                  "note": "no untested 'proposed' hypothesis found — "
                          "ingest papers first (papers.py --seeds / "
                          "--search)"}
        print("\n=== hypothesise: no hypothesis to test ===")
        print(result["note"])
        return result

    hyp_id = hyp["id"]
    print(f"\n=== hypothesise: hypothesis {hyp_id} "
          f"({hyp.get('arxiv_id')}) ===")
    print(f"paper: {hyp.get('paper')}")
    print(f"mechanism ({hyp.get('mechanism_kind')}): "
          f"{(hyp.get('mechanism') or '')[:300]}")
    print(f"prediction: {hyp.get('prediction')}")
    print(f"conditions: {hyp.get('conditions')}")

    conn = _db.init_db(db_path)
    try:
        _update(conn, hyp_id, {"status": "testing"})
    finally:
        conn.close()

    result = {
        "hypothesis_id": hyp_id, "arxiv_id": hyp.get("arxiv_id"),
        "paper": hyp.get("paper"),
        "mechanism_kind": hyp.get("mechanism_kind"),
        "prediction": hyp.get("prediction"),
        "conditions": hyp.get("conditions"),
        "symbols": symbols, "days": days,
        "encodable": None, "strategy_name": None, "rules": [],
        "walkforward": None, "diagnosis_id": None,
        "diagnosis_summary": None, "mutation": None,
        "reflection": None, "verdict": None, "status": "testing",
        "note": None,
    }

    # --- encode -----------------------------------------------------------
    enc = encode_hypothesis(hyp)
    result["encodable"] = enc["encodable"]
    result["strategy_name"] = enc["strategy_name"]
    result["rules"] = enc["rules"]
    if not enc["encodable"]:
        print(f"\nNOT ENCODABLE: {enc['reason']}")
        print("No rule was forced. Hypothesis stays 'proposed' with the "
              "reason recorded, so the next run will skip it.")
        conn = _db.init_db(db_path)
        try:
            stored = _db.get_hypothesis(conn, hyp_id) or {}
            prev = stored.get("result_json") or {}
            if not isinstance(prev, dict):
                prev = {}
            prev.update({"encodable": False, "reason": enc["reason"],
                         "encoding_note": enc["note"]})
            _update(conn, hyp_id, {"status": "proposed",
                                   "result_json": prev})
        finally:
            conn.close()
        result["status"] = "proposed"
        result["note"] = ("not encodable with the existing indicator "
                          f"library: {enc['reason']}")
        return result
    print(f"\nencoded as strategy {enc['strategy_name']}: {enc['note']}")
    for r in enc["rules"]:
        print(f"  - {r}")

    # --- walk-forward test -------------------------------------------------
    try:
        wf = _backtest.walkforward(enc["strategy_name"], symbols, days=days)
    except Exception as exc:
        print(f"\nwalk-forward FAILED: {exc}")
        conn = _db.init_db(db_path)
        try:
            stored = _db.get_hypothesis(conn, hyp_id) or {}
            prev = stored.get("result_json") or {}
            if not isinstance(prev, dict):
                prev = {}
            prev.update({"encodable": True,
                         "strategy_name": enc["strategy_name"],
                         "walkforward_error": str(exc)})
            _update(conn, hyp_id, {"status": "inconclusive",
                                   "result_json": prev})
        finally:
            conn.close()
        result["status"] = "inconclusive"
        result["verdict"] = "FAILED"
        result["note"] = f"walk-forward raised: {exc}"
        return result
    summary = _wf_summary(wf)
    result["walkforward"] = summary
    print(f"\nwalk-forward: verdict {summary['verdict']} — OOS expectancy "
          f"Rs {summary['oos_expectancy_rs']} over "
          f"{summary['oos_round_trips']} round trips | OOS return "
          f"{summary['oos_return_pct']}% | WFE "
          f"{summary['wfe'] if summary['wfe'] is not None else 'n/a'} "
          f"({summary['wfe_label']}) | hold-out "
          f"{summary['holdout_return_pct']}% "
          f"(Rs {summary['holdout_expectancy_rs']}, "
          f"{summary['holdout_round_trips']} RT)")

    # --- diagnose -----------------------------------------------------------
    diag_id, diag_summary = None, None
    diag_dict = None
    try:
        diag_dict = _diagnosis.diagnose_backtest(
            wf, strategy_name=enc["strategy_name"], db_path=db_path)
        diag_summary = diag_dict.get("summary")
        diag_id = _diagnosis.store_diagnosis(diag_dict, db_path=db_path)
    except Exception as exc:
        diag_summary = f"diagnosis failed: {exc}"
    result["diagnosis_id"] = diag_id
    result["diagnosis_summary"] = diag_summary
    print(f"diagnosis {diag_id}: {diag_summary}")

    # --- verdict on the hypothesis AS STATED --------------------------------
    wf_verdict = summary["verdict"]
    if wf_verdict == "PASS":
        verdict, status = "confirmed", "confirmed"
    elif wf_verdict == "FAIL":
        verdict, status = "refuted", "refuted"
    else:
        verdict, status = "inconclusive", "inconclusive"
    result["verdict"] = verdict
    result["status"] = status
    print(f"\nhypothesis verdict (original encoding): "
          f"{verdict.upper()} (walk-forward {wf_verdict})")

    # --- one mutate round, only when the original encoding did not pass ----
    if wf_verdict != "PASS" and _innovator is not None:
        print("\n-- one mutate round from the diagnosis --")
        try:
            mut = _innovator.mutate(enc["strategy_name"], diag_dict,
                                    symbols, days=days, max_rounds=1,
                                    db_path=db_path)
            kept = mut.get("kept") or []
            mut_summary = {
                "variants_tested": len(mut.get("variants") or []),
                "kept": kept,
                "disabled": mut.get("disabled") or [],
                "best_variant": mut.get("best_variant"),
                "best_oos_expectancy_rs": mut.get("best_oos_expectancy_rs"),
                "stopped_reason": mut.get("stopped_reason"),
                "variants": [
                    {"variant_name": v.get("variant_name"),
                     "status": v.get("status"),
                     "change_made": v.get("change_made"),
                     "oos_expectancy_rs": (v.get("summary") or {}).get(
                         "oos_expectancy_rs"),
                     "oos_round_trips": (v.get("summary") or {}).get(
                         "oos_round_trips"),
                     "verdict": (v.get("summary") or {}).get("verdict"),
                     "diagnosis_id": v.get("diagnosis_id")}
                    for v in (mut.get("variants") or [])],
            }
            result["mutation"] = mut_summary
            print(f"mutate round: {mut_summary['variants_tested']} "
                  f"variant(s), kept {kept or 'none'}; best "
                  f"{mut_summary['best_variant'] or 'none'} "
                  f"(OOS expectancy Rs "
                  f"{mut_summary['best_oos_expectancy_rs']})")
            if kept:
                print("Note: a kept mutation is a REFINEMENT of the "
                      "encoding, not confirmation of the hypothesis as "
                      "stated — the verdict above stands.")
        except Exception as exc:
            result["mutation"] = {"error": f"mutate round failed: {exc}"}
            print(f"mutate round failed: {exc}")
    elif wf_verdict != "PASS":
        result["mutation"] = {"error": "innovator.py unavailable — no "
                              "mutate round run"}
        print("innovator.py unavailable — no mutate round run.")

    # --- reflection, where applicable ----------------------------------------
    if _reflection is not None:
        try:
            refl = _reflection.reflect(db_path=db_path)
            result["reflection"] = {
                "reflected": refl.get("reflected") or [],
                "pending": refl.get("pending") or [],
                "note": refl.get("note"),
                "recorded": refl.get("recorded"),
            }
            if refl.get("reflected"):
                print(f"reflection: scored "
                      f"{len(refl['reflected'])} decision(s)")
            else:
                print(f"reflection: nothing scorable yet — "
                      f"{refl.get('note') or ''}")
        except Exception as exc:
            result["reflection"] = {"error": f"reflection failed: {exc}"}
            print(f"reflection failed: {exc}")
    else:
        result["reflection"] = {"error": "reflection.py unavailable"}
        print("reflection.py unavailable — no reflection pass run.")

    # --- record --------------------------------------------------------------
    conn = _db.init_db(db_path)
    try:
        stored = _db.get_hypothesis(conn, hyp_id) or {}
        prev = stored.get("result_json") or {}
        if not isinstance(prev, dict):
            prev = {}
        prev.update({
            "encodable": True,
            "strategy_name": enc["strategy_name"],
            "rules": enc["rules"],
            "encoding_note": enc["note"],
            "walkforward": summary,
            "diagnosis_id": diag_id,
            "diagnosis_summary": diag_summary,
            "mutation": result["mutation"],
            "reflection": result["reflection"],
            "symbols": symbols, "days": days,
        })
        _update(conn, hyp_id, {"status": status, "result_json": prev})
    finally:
        conn.close()
    print(f"\nhypothesis {hyp_id} recorded as {status.upper()} "
          f"(verdict {verdict})")
    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Hypothesis loop: test one stored paper hypothesis "
                    "— encode, walk-forward backtest, diagnose, one "
                    "mutate round, reflect, record. Paper trading only.")
    ap.add_argument("--hypothesis-id", type=int, default=None,
                    help="hypothesis id to test (default: newest untested)")
    ap.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    ap.add_argument("--days", type=int, default=270)
    ap.add_argument("--db", default=None, help="Path to agent.db")
    args = ap.parse_args(argv)
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    result = hypothesise(hypothesis_id=args.hypothesis_id,
                         symbols=symbols, days=args.days,
                         db_path=args.db)
    if result.get("status") == "none":
        return 1
    if result.get("encodable") is False:
        return 2
    return 0 if result.get("verdict") == "confirmed" else 1


if __name__ == "__main__":
    sys.exit(main())

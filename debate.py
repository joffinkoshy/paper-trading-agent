"""Bull vs Bear debate over analyst reports — rule-based, no LLM.

PAPER TRADING ONLY. No broker, no real orders, no API key, no LLM.

    debate(analyst_reports, symbol, rounds=2, db_path=None) -> dict

The Bull argues the long case and the Bear argues the short / avoid
case, using ONLY numbers from the analyst reports. Every argument must
cite at least one concrete number from the reports; if a side has no
supporting number, it says so rather than inventing one.

Structure (default 2 rounds, alternating):
  round 1: bull opens, bear rebuts
  round 2: bull responds, bear closes
(``rounds`` may be 1..4; each round is one bull + one bear turn.)

Scores are simple counts of cited supporting facts per side, labelled
as such — not a statistical claim, not a probability, not a
recommendation. The winner is the side with more cited facts; equal
counts tie.

The full transcript is written to the journal (journal.log, kind
"review") so it is auditable — best-effort: journaling never raises.

The Bear may also cite the strategies table (via db.py) when
available: a strategy whose stored walk-forward / backtest expectancy
is negative is a real, recorded fact against trading the name on that
setup. If the table cannot be read, that line is omitted, not guessed.
"""

import argparse
import json
import sys

try:
    import db as _db
except ImportError:  # pragma: no cover
    _db = None
try:
    import journal as _journal
except ImportError:  # pragma: no cover
    _journal = None


# ---------------------------------------------------------------- helpers

def _get(report, *path, default=None):
    """Nested dict lookup: _get(r, 'technical', 'momentum', 'rsi14')."""
    cur = report
    for p in path:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(p, default)
        if cur is None:
            return default
    return cur


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _oos_expectancies(db_path=None):
    """Negative-expectancy facts from the strategies table, if readable.

    Returns a list of {"strategy", "expectancy_rs", "verdict", "source"}
    for rows whose stored backtest shows a negative expectancy (walk-
    forward OOS first, then the plain aggregate). Returns [] when the
    DB / table / JSON cannot be read — never raises, never invents.
    """
    if _db is None:
        return []
    try:
        conn = _db.init_db(db_path)
    except Exception:
        return []
    try:
        rows = conn.execute(
            "SELECT name, status, backtest_json FROM strategies").fetchall()
    except Exception:
        return []
    finally:
        conn.close()
    out = []
    for r in rows:
        try:
            bt = json.loads(r["backtest_json"]) if r["backtest_json"] else None
        except (ValueError, TypeError):
            continue
        if not isinstance(bt, dict):
            continue
        exp = None
        src = None
        wf = bt.get("walkforward") if isinstance(bt.get("walkforward"), dict) else None
        if wf:
            agg_oos = wf.get("aggregate_oos") or {}
            exp = _num(agg_oos.get("oos_expectancy_rs"))
            if exp is not None:
                src = "walk-forward OOS expectancy"
        if exp is None:
            agg = bt.get("aggregate") or {}
            exp = _num(agg.get("expectancy_per_trade_rs"))
            if exp is not None:
                src = "plain backtest expectancy"
        if exp is None and isinstance(bt.get("plain"), dict):
            agg = bt["plain"].get("aggregate") or {}
            exp = _num(agg.get("expectancy_per_trade_rs"))
            if exp is not None:
                src = "plain backtest expectancy (combined report)"
        if exp is not None and exp < 0:
            out.append({"strategy": r["name"], "expectancy_rs": round(exp, 2),
                        "verdict": bt.get("verdict"), "status": r["status"],
                        "source": src})
    return out


def _collect_facts(reports, symbol, db_path=None):
    """Split the reports' numbers into bull facts and bear facts.

    Each fact is {"text": str, "value": <number or str>} — the text
    always embeds the concrete number it cites.
    """
    bull, bear = [], []

    # --- fundamentals ------------------------------------------------------
    fund = reports.get("fundamentals") or {}
    val = fund.get("valuation") or {}
    gr = fund.get("growth") or {}
    eq = fund.get("earnings_quality") or {}
    pe_avg = _num(val.get("pe_on_avg_eps_3y"))
    pb = _num(val.get("price_to_book"))
    mos = _num(val.get("margin_of_safety_pct"))
    intrinsic = _num(val.get("intrinsic_value_avg_eps_x15"))
    price = _num(val.get("current_price"))
    eps_growth = _num(gr.get("eps_growth_first_to_latest_pct"))
    eps_cagr = _num(gr.get("eps_cagr_pct"))
    pos_years = eq.get("positive_years")
    tot_years = eq.get("total_years")
    if eps_growth is not None and eps_growth > 0:
        bull.append({"text": "EPS grew %.1f%% from first to latest annual year "
                     "(CAGR %.1f%%)" % (eps_growth, eps_cagr or 0.0),
                     "value": eps_growth})
    elif eps_growth is not None:
        bear.append({"text": "EPS fell %.1f%% from first to latest annual year"
                     % eps_growth, "value": eps_growth})
    if pos_years is not None and tot_years:
        if pos_years == tot_years:
            bull.append({"text": "EPS positive in %d/%d annual years"
                         % (pos_years, tot_years), "value": pos_years})
        else:
            bear.append({"text": "EPS positive in only %d/%d annual years"
                         % (pos_years, tot_years), "value": pos_years})
    if mos is not None and mos >= 25:
        bull.append({"text": "margin of safety %.1f%% (intrinsic Rs %.2f vs "
                     "price Rs %.2f) — at/above Graham's 25%% bar"
                     % (mos, intrinsic or 0.0, price or 0.0), "value": mos})
    elif mos is not None:
        bear.append({"text": "margin of safety only %.1f%% (intrinsic Rs %.2f "
                     "vs price Rs %.2f) — below Graham's 25%% bar"
                     % (mos, intrinsic or 0.0, price or 0.0), "value": mos})
    if pe_avg is not None and pe_avg > 15:
        bear.append({"text": "P/E on 3y average EPS is %.1f, above Graham's "
                     "15x maximum" % pe_avg, "value": pe_avg})
    elif pe_avg is not None:
        bull.append({"text": "P/E on 3y average EPS is %.1f, at or below "
                     "Graham's 15x maximum" % pe_avg, "value": pe_avg})
    if pb is not None and pb > 1.5:
        bear.append({"text": "P/B is %.2f, above Graham's 1.5x maximum" % pb,
                     "value": pb})
    elif pb is not None:
        bull.append({"text": "P/B is %.2f, at or below Graham's 1.5x maximum"
                     % pb, "value": pb})
    pe_x_pb = _num(val.get("pe_x_pb"))
    if pe_x_pb is not None and pe_x_pb > 22.5:
        bear.append({"text": "P/E x P/B is %.1f, above Graham's 22.5 combined "
                     "maximum" % pe_x_pb, "value": pe_x_pb})
    elif pe_x_pb is not None:
        bull.append({"text": "P/E x P/B is %.1f, at or below Graham's 22.5 "
                     "combined maximum" % pe_x_pb, "value": pe_x_pb})

    # --- technical ----------------------------------------------------------
    tech = reports.get("technical") or {}
    trend = tech.get("trend") or {}
    mom = tech.get("momentum") or {}
    pat = tech.get("patterns") or {}
    ema_rel = trend.get("ema20_vs_ema50")
    if ema_rel == "above":
        bull.append({"text": "EMA20 Rs %.2f above EMA50 Rs %.2f (uptrend)"
                     % (_num(trend.get("ema20")) or 0.0, _num(trend.get("ema50")) or 0.0),
                     "value": _num(trend.get("ema20"))})
    elif ema_rel == "below":
        bear.append({"text": "EMA20 Rs %.2f below EMA50 Rs %.2f (downtrend)"
                     % (_num(trend.get("ema20")) or 0.0, _num(trend.get("ema50")) or 0.0),
                     "value": _num(trend.get("ema20"))})
    rsi = _num(mom.get("rsi14"))
    if rsi is not None:
        if rsi > 70:
            bear.append({"text": "RSI14 is %.1f — overbought (>70)" % rsi, "value": rsi})
        elif rsi < 30:
            bear.append({"text": "RSI14 is %.1f — oversold (<30), momentum is "
                         "down, not basing" % rsi, "value": rsi})
        elif 40 <= rsi <= 65:
            bull.append({"text": "RSI14 is %.1f — neutral-to-firm (40-65), "
                         "not overbought" % rsi, "value": rsi})
    macd_line = _num(mom.get("macd_line"))
    macd_sig = _num(mom.get("macd_signal"))
    if macd_line is not None and macd_sig is not None:
        if macd_line > macd_sig:
            bull.append({"text": "MACD line %.2f above signal %.2f"
                         % (macd_line, macd_sig), "value": macd_line})
        else:
            bear.append({"text": "MACD line %.2f below signal %.2f"
                         % (macd_line, macd_sig), "value": macd_line})
    adx = _num(mom.get("adx14"))
    if adx is not None:
        if adx > 25:
            bull.append({"text": "ADX14 is %.1f — a trend is in place (>25)"
                         % adx, "value": adx})
        elif adx < 20:
            bear.append({"text": "ADX14 is %.1f — ranging regime (<20), no "
                         "trend to ride" % adx, "value": adx})
    vwap_pct = _num(mom.get("price_vs_vwap_pct"))
    if vwap_pct is not None and vwap_pct > 0:
        bull.append({"text": "price is %.2f%% above the latest daily VWAP"
                     % vwap_pct, "value": vwap_pct})
    elif vwap_pct is not None:
        bear.append({"text": "price is %.2f%% below the latest daily VWAP"
                     % vwap_pct, "value": vwap_pct})
    br = pat.get("breakout_20d") or {}
    if br.get("is_breakout"):
        bull.append({"text": "20-day breakout: close Rs %.2f above the prior "
                     "20-day high Rs %.2f" % (_num(br.get("close")) or 0.0,
                                              _num(br.get("prior_20d_high")) or 0.0),
                     "value": _num(br.get("close"))})
    elif br.get("close") is not None:
        bear.append({"text": "no 20-day breakout: close Rs %.2f is %.2f%% "
                     "below the prior 20-day high Rs %.2f"
                     % (_num(br.get("close")) or 0.0,
                        -(_num(br.get("close_vs_20d_high_pct")) or 0.0),
                        _num(br.get("prior_20d_high")) or 0.0),
                     "value": _num(br.get("close"))})
    pbk = pat.get("pullback") or {}
    if pbk.get("is_pullback_bounce"):
        bull.append({"text": "pullback bounce: price touched EMA20/VWAP in "
                     "the last 10 days (%s) and closed back above it"
                     % (pbk.get("touched_ema20_last_10d") or pbk.get("touched_vwap_last_10d")),
                     "value": _num(trend.get("last_close"))})
    swing = pat.get("swing_structure") or {}
    if swing.get("label", "").startswith("higher highs"):
        bull.append({"text": "swing structure is higher highs + higher lows",
                     "value": swing.get("label")})
    elif swing.get("label", "").startswith("lower highs"):
        bear.append({"text": "swing structure is lower highs + lower lows",
                     "value": swing.get("label")})

    # --- market structure ----------------------------------------------------
    ms = reports.get("market_structure") or {}
    vol = ms.get("volume") or {}
    vreg = ms.get("volatility_regime") or {}
    sess = ms.get("session_behaviour") or {}
    vp = ms.get("volume_profile") or {}
    rel_vol = _num(vol.get("relative_volume_latest_vs_20d_avg"))
    if rel_vol is not None:
        if rel_vol >= 1.0:
            bull.append({"text": "relative volume %.2fx the 20-day average — "
                         "interest is at or above normal" % rel_vol, "value": rel_vol})
        else:
            bear.append({"text": "relative volume only %.2fx the 20-day "
                         "average — weak participation" % rel_vol, "value": rel_vol})
    spikes = vol.get("volume_spike_count_last_20d")
    if spikes:
        bull.append({"text": "%d volume spike(s) (>2x average) in the last "
                     "20 days" % spikes, "value": spikes})
    poc = vp.get("point_of_control") or {}
    poc_centre = _num(poc.get("bin_centre"))
    last_close = _num(trend.get("last_close")) or _num(val.get("current_price"))
    if poc_centre is not None and last_close is not None:
        if last_close > poc_centre:
            bull.append({"text": "price Rs %.2f is above the volume point of "
                         "control Rs %.2f (most-traded 60-day price level)"
                         % (last_close, poc_centre), "value": poc_centre})
        else:
            bear.append({"text": "price Rs %.2f is below the volume point of "
                         "control Rs %.2f (most-traded 60-day price level)"
                         % (last_close, poc_centre), "value": poc_centre})
    ret20 = _num(sess.get("return_last_20d_pct"))
    if ret20 is not None:
        if ret20 > 0:
            bull.append({"text": "20-day return is %+.2f%%" % ret20, "value": ret20})
        else:
            bear.append({"text": "20-day return is %.2f%%" % ret20, "value": ret20})
    up_pct = _num(sess.get("pct_days_closing_up_last_20d"))
    if up_pct is not None:
        if up_pct >= 55:
            bull.append({"text": "%.0f%% of the last 20 days closed up"
                         % up_pct, "value": up_pct})
        elif up_pct <= 45:
            bear.append({"text": "only %.0f%% of the last 20 days closed up"
                         % up_pct, "value": up_pct})

    # --- news / price-derived sentiment ---------------------------------------
    news = reports.get("news_sentiment") or {}
    ps = news.get("price_derived_sentiment") or {}
    if news.get("headlines"):
        kw = news.get("keyword_sentiment") or {}
        p, n_ = kw.get("positive_keyword_hits"), kw.get("negative_keyword_hits")
        if isinstance(p, int) and isinstance(n_, int):
            if p > n_:
                bull.append({"text": "retrieved headlines carry %d positive vs "
                             "%d negative keyword hits (crude count only)"
                             % (p, n_), "value": p - n_})
            elif n_ > p:
                bear.append({"text": "retrieved headlines carry %d negative vs "
                             "%d positive keyword hits (crude count only)"
                             % (n_, p), "value": n_ - p})
    elif _num(ps.get("return_20d_pct")) is not None:
        # News search failed: the price-derived numbers are already cited
        # above from market structure; do not double-count them here.
        pass

    # --- strategies table: negative OOS expectancy (bear only) ----------------
    for row in _oos_expectancies(db_path):
        bear.append({"text": "strategy '%s' has %s Rs %.2f/trade (verdict %s, "
                     "status %s) — no tested edge on this setup"
                     % (row["strategy"], row["source"], row["expectancy_rs"],
                        row["verdict"], row["status"]),
                     "value": row["expectancy_rs"]})

    return bull, bear


def _turn(facts, side, label):
    """One debate turn: cite up to 3 facts, or say honestly there are none."""
    if not facts:
        return ("[%s — %s] I have no supporting number in the analyst "
                "reports for this side, so I make no claim rather than "
                "inventing one." % (side, label))
    cited = facts[:3]
    lines = " ".join("(%d) %s." % (i + 1, f["text"]) for i, f in enumerate(cited))
    return "[%s — %s] %s" % (side, label, lines)


# ---------------------------------------------------------------- public API

def debate(analyst_reports, symbol, rounds=2, db_path=None):
    """Bull vs Bear debate over ``analyst_reports`` (the dict from
    analysts.analyze_symbol, or a dict with the same four analyst keys).

    Returns {"symbol", "rounds": [{round, bull, bear}], "bull_score",
    "bear_score", "winner", "verdict", "evidence_cited"}.
    Scores are counts of cited supporting facts per side.
    """
    rounds = max(1, min(4, int(rounds or 2)))
    bull_facts, bear_facts = _collect_facts(analyst_reports or {}, symbol, db_path)
    labels = ["opening", "response", "rebuttal", "closing"]
    out_rounds = []
    for r in range(1, rounds + 1):
        if r == 1:
            b_label, be_label = "opening", "rebuttal"
        elif r == rounds:
            b_label, be_label = "response", "closing"
        else:
            b_label, be_label = labels[1], labels[2]
        # Each round re-uses the fact pool (the debate is over one fixed
        # set of reports); turns cite the strongest facts first, then
        # the remainder, so later rounds add new numbers, not repeats.
        b_slice = bull_facts[(r - 1) * 3: r * 3] or bull_facts[:3]
        be_slice = bear_facts[(r - 1) * 3: r * 3] or bear_facts[:3]
        # On the final round, if the slice is empty because the pool ran
        # out, fall back to the full pool rather than claiming nothing.
        if r > 1 and not bull_facts[(r - 1) * 3: r * 3]:
            b_slice = bull_facts[:3]
        if r > 1 and not bear_facts[(r - 1) * 3: r * 3]:
            be_slice = bear_facts[:3]
        out_rounds.append({
            "round": r,
            "bull": _turn(b_slice if r == 1 or bull_facts[(r - 1) * 3: r * 3] else bull_facts[:3],
                          "Bull", b_label),
            "bear": _turn(be_slice if r == 1 or bear_facts[(r - 1) * 3: r * 3] else bear_facts[:3],
                          "Bear", be_label),
        })

    bull_score = len(bull_facts)
    bear_score = len(bear_facts)
    winner = "bull" if bull_score > bear_score else "bear" if bear_score > bull_score else "tie"
    evidence = []
    for f in bull_facts + bear_facts:
        v = f.get("value")
        if v is not None and v not in evidence:
            evidence.append(v)
    if winner == "bull":
        verdict = ("Bull wins on cited facts (%d vs %d): the reports give "
                   "more concrete support for the long case than the short case."
                   % (bull_score, bear_score))
    elif winner == "bear":
        verdict = ("Bear wins on cited facts (%d vs %d): the reports give "
                   "more concrete support for avoiding / shorting than for going long."
                   % (bear_score, bull_score))
    else:
        verdict = ("Tie on cited facts (%d vs %d): the reports give equal "
                   "concrete support to both sides." % (bull_score, bear_score))
    verdict += " Scores are counts of cited facts only — not a statistical claim."

    result = {
        "symbol": symbol,
        "rounds": out_rounds,
        "bull_score": bull_score,
        "bear_score": bear_score,
        "winner": winner,
        "verdict": verdict,
        "evidence_cited": evidence,
        "bull_facts": bull_facts,
        "bear_facts": bear_facts,
    }

    # Auditable transcript in the journal (best-effort, never raises).
    if _journal is not None:
        try:
            lines = ["Debate %s — %s (bull %d facts vs bear %d facts, winner: %s)"
                     % (symbol, verdict, bull_score, bear_score, winner)]
            for rd in out_rounds:
                lines.append("Round %d — Bull: %s" % (rd["round"], rd["bull"]))
                lines.append("Round %d — Bear: %s" % (rd["round"], rd["bear"]))
            _journal.log("review", symbol, "\n".join(lines), db_path=db_path)
        except Exception:
            pass
    return result


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(description="Bull vs Bear debate over analyst reports.")
    ap.add_argument("--symbol", default="TCS.NS")
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--db", default=None, help="Path to agent.db")
    args = ap.parse_args(argv)
    import analysts as _analysts
    reports = _analysts.analyze_symbol(args.symbol, db_path=args.db)
    result = debate(reports, args.symbol, rounds=args.rounds, db_path=args.db)
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())

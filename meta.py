"""Meta agent — team assembly (TradingAgents-style fund boss, selection only).

PAPER TRADING ONLY. No broker, no real orders, no credentials, no paid
APIs, no API keys. This module selects *which* specialists work a
session; it places no trade, runs no backtest, and invents no number.

    get_market_state(symbols, db_path=None) -> per-symbol market regimes
    assemble_team(market_state, symbols, mode="intraday", db_path=None)
        -> {"market_state", "team", "excluded", "trading", "symbols",
            "mode", "as_of", "overall_regime", "notes"}

Selection rules (deterministic; every pick and every exclusion carries
a "reason" string citing regime fit and/or track record):

  (a) The 4 analysts (fundamentals, technical, market_structure,
      news_sentiment) and the Critic are ALWAYS included — analysis,
      not trading. They are looked up in the specialists pool by name
      when the pool has them; when the pool does not (yet) list them
      they are included as built-in roles per docs/ARCHITECTURE.md
      s.8/s.9, and the reason says so.
  (b) A strategy specialist is included ONLY when ALL of these hold:
        - the current (overall) regime is in its suited_regimes, AND
        - the run mode matches one of its suited_modes (mode "value"
          also matches a "delivery" suited_mode: value runs hold
          delivery positions; see _MODE_ALIASES), AND
        - its status is 'active', AND
        - its weight is >= 0.5, AND
        - it is NOT a recorded FAIL with negative out-of-sample
          expectancy (checked, in order, in the strategies table
          backtest_json — walk-forward OOS leg first, then the plain
          aggregate — then the strategy_variants table (latest row
          for that variant name), then the diagnoses table (latest
          FAIL diagnosis for that strategy)), AND
        - when an OOS record exists, it covers >= 10 round trips
          (the innovator keep rule: fewer trips is insufficient
          evidence, not a pass).
      A strategy with NO recorded backtest at all is NOT excluded by
      track record — absence of a record is not evidence of failure.
      That is a deliberate, documented gap vs the portfolio manager
      (graph.py), which rejects on "no recorded backtest at all":
      the Meta agent selects a team to *consider* trading; the PM
      still demands OOS evidence before any proposal is approved.
  (c) Regime-shape exclusions, applied on top of (b) with their own
      reason (so the reason cites the regime even when (b) would
      also exclude):
        - ranging regime: momentum strategies (orb, vwap_pullback and
          their variants, plus donchian/macd-crossover breakout
          names) are EXCLUDED — "momentum needs a trend; ADX < 20".
        - trending regime: mean-reversion strategies are EXCLUDED —
          "mean reversion needs a range".
  (d) The bull/bear debaters are included ONLY when at least one
      trading strategy is selected — there is no trade to debate
      otherwise, and the exclusion reason records that.
  (e) The Risk agent is ALWAYS included when any trading strategy is
      selected (and only then).
  (f) The team may legitimately be analysts-only with NO trading
      strategies. That returns "trading": False and the honest
      "do nothing" outcome, journalled via journal.log (kind
      "review"). No strategy is picked to fill the silence.

Selected trading strategies are sorted by weight descending, then by
recorded OOS expectancy descending (no record sorts last).

Regimes (Gujral study note s.2.2, via analysts.technical_analyst
ADX14): ADX < 20 = ranging, 20-25 = weak_trend, > 25 = trending.
Trend direction: EMA20 vs EMA50 first, price vs (daily) VWAP as the
fallback. Volatility: ATR14 as % of price. Relative volume: latest
daily volume vs the 20-bar average, from the market-structure report.
Overall regime: the majority regime across symbols with usable data;
ties break to "ranging" (stated rule). A symbol whose market data is
unavailable is recorded as unavailable — its regime is never guessed.

Graceful degradation (same style as graph.py): analysts.py, db.py,
journal.py and strategies.py are imported lazily where they are used.
A missing module is a recorded skip, never invented evidence. The
specialists pool is read through db.list_specialists(conn, kind=None,
status='active') / db.get_specialist(conn, name) when those helpers
exist (workstream 1); until they land, the same connection is queried
directly for the specialists table when it exists. meta.py NEVER
creates the specialists table — the pool is workstream 1's job; the
DDL in the task brief is for temp-DB testing only. Note: the landed
helper is list_specialists(conn, kind=None, status=None) — status
defaults to None (no filter); meta.py passes status="active" for
the eligible pool and status=None best-effort for the exclusion
audit, so demoted/retired specialists still appear in "excluded".

Usage:
    python meta.py --symbols TCS.NS --mode intraday
    python meta.py --symbols TCS.NS,RELIANCE.NS --mode value --db /tmp/test.db
"""

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

_TZ = ZoneInfo("Asia/Kolkata")

# --- policy constants ---------------------------------------------------------

MIN_WEIGHT = 0.5            # rule (b): weight floor for a strategy specialist
MIN_OOS_ROUND_TRIPS = 10    # rule (b): innovator keep rule — OOS evidence bar
REGIME_RANGING_MAX = 20.0   # ADX < 20 -> ranging
REGIME_TREND_MIN = 25.0     # ADX > 25 -> trending; 20-25 -> weak_trend

# Run mode -> suited_modes values that match it. "value" runs hold
# delivery positions (graph.py maps a value run to a delivery
# portfolio), so a specialist suited to "delivery" fits a value run.
_MODE_ALIASES = {
    "intraday": {"intraday"},
    "value": {"value", "delivery"},
    "delivery": {"delivery", "value"},
}

# Fixed (non-trading) roles, always in the team per rule (a)/(d)/(e).
# Each entry: (display name, pool-name aliases, kind, role). The pool
# (workstream 1, pool.py) names the analysts "fundamentals" /
# "technical" / "market_structure" / "news_sentiment" and the risk
# agent "risk"; the graph nodes are "{kind}_analyst" / "risk_agent".
# When a pool row is found under any alias, the TEAM entry uses the
# pool row's own name, so the team references the real specialist.
FIXED_ANALYSTS = (
    ("fundamentals_analyst", ("fundamentals_analyst", "fundamentals"),
     "analyst",
     "Fundamentals analyst — earnings quality, valuation, leverage, growth"),
    ("technical_analyst", ("technical_analyst", "technical"),
     "analyst",
     "Technical analyst — trend, momentum, support/resistance, patterns"),
    ("market_structure_analyst",
     ("market_structure_analyst", "market_structure"),
     "analyst",
     "Market-structure analyst — liquidity, volume, volatility regime"),
    ("news_sentiment_analyst", ("news_sentiment_analyst", "news_sentiment"),
     "analyst",
     "News-sentiment analyst — headlines / price-derived sentiment"),
)
CRITIC = ("critic", ("critic",), "critic",
          "Critic — diagnoses backtests/runs, explains failures")
DEBATERS = (
    ("bull", ("bull",), "debater",
     "Bull — argues the long case from the reports"),
    ("bear", ("bear",), "debater",
     "Bear — argues the short / avoid case from the reports"),
)
RISK_AGENT = ("risk_agent", ("risk_agent", "risk"), "risk",
              "Risk agent — limits, sizing, the only veto authority")

# Strategy-shape classification by name (rule (c)). The momentum list
# is the task's list — orb, vwap_pullback and their variants — plus
# the breakout names in the pool (donchian, macd crossover), which
# are momentum by construction. Mean reversion is any name built on
# it. Anything else (sma_rsi trend-following, graham_value) is
# neither, so rule (c) does not touch it; its suited_regimes decide.
_MOMENTUM_MARKERS = ("orb", "vwap", "donchian", "macd_crossover",
                     "breakout")
_MEAN_REVERSION_MARKERS = ("mean_reversion", "mean-reversion",
                           "bollinger", "rsi_mean")


# --------------------------------------------------------------------------- helpers

def _now():
    """Current time as Asia/Kolkata ISO text, matching db.py's convention."""
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _r(x, nd=2):
    """Round a float for JSON output; pass None through."""
    if x is None:
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float("inf"), float("-inf")):
        return None
    return round(v, nd)


def _parse_str_list(value):
    """suited_regimes / suited_modes arrive as JSON text or a list.

    Returns a list of lower-cased strings, or [] when the value is
    missing / unparseable — never a guessed fit.
    """
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip().lower() for v in value if str(v).strip()]
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(v).strip().lower() for v in parsed if str(v).strip()]
        except (ValueError, TypeError):
            pass
        return [p.strip().lower() for p in text.split(",") if p.strip()]
    return []


def _classify_strategy(name):
    """'momentum' | 'mean_reversion' | 'other' for rule (c), by name."""
    low = (name or "").lower()
    if any(m in low for m in _MEAN_REVERSION_MARKERS):
        return "mean_reversion"
    if any(m in low for m in _MOMENTUM_MARKERS):
        return "momentum"
    return "other"


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- market state

def _analyst_reports(symbol, db_path=None):
    """(technical_report, market_structure_report) via lazy analysts import.

    Returns (tech, ms, import_error). A missing analysts module is a
    recorded skip, never invented evidence.
    """
    try:
        import analysts as _analysts
    except ImportError as exc:
        return None, None, "analysts.py not available: %s" % exc
    tech = ms = None
    tech_err = ms_err = None
    try:
        tech = _analysts.technical_analyst(symbol, db_path=db_path)
    except Exception as exc:  # noqa: BLE001 - a failed analyst is a result
        tech_err = str(exc)
    try:
        ms = _analysts.market_structure_analyst(symbol, db_path=db_path)
    except Exception as exc:  # noqa: BLE001
        ms_err = str(exc)
    err = "; ".join(e for e in (tech_err, ms_err) if e) or None
    return tech, ms, err


def _regime_from_adx(adx):
    if adx is None:
        return None
    if adx < REGIME_RANGING_MAX:
        return "ranging"
    if adx <= REGIME_TREND_MIN:
        return "weak_trend"
    return "trending"


def get_market_state(symbols, db_path=None):
    """Per-symbol regime from the market-structure + technical analysts.

    Returns {"symbols": {symbol: {...}}, "overall_regime": ...,
    "unavailable": [...], "notes": [...], "as_of": ...}. A symbol
    whose data is unavailable is recorded as such — never guessed.
    """
    symbols = [str(s).strip().upper() for s in (symbols or []) if str(s).strip()]
    as_of = _now()
    per_symbol = {}
    unavailable = []
    notes = []
    for symbol in symbols:
        tech, ms, err = _analyst_reports(symbol, db_path=db_path)
        entry = {"regime": None, "adx": None, "trend": None,
                 "atr_pct": None, "rel_volume": None,
                 "data_source": None, "available": False,
                 "reason": None, "notes": []}
        if err is not None and tech is None and ms is None:
            entry["reason"] = ("analysts unavailable: %s" % err)
            per_symbol[symbol] = entry
            unavailable.append(symbol)
            continue
        tech = tech or {}
        ms = ms or {}
        if (tech.get("data_source") == "data_unavailable"
                and ms.get("data_source") == "data_unavailable"):
            entry["reason"] = ("market data unavailable: %s"
                               % "; ".join(
                                   (tech.get("summary") or "",
                                    ms.get("summary") or "")).strip("; "))
            per_symbol[symbol] = entry
            unavailable.append(symbol)
            continue
        momentum = tech.get("momentum") or {}
        trend_d = tech.get("trend") or {}
        volume = (ms.get("volume") or {})
        adx = _num(momentum.get("adx14"))
        if adx is None:
            entry["reason"] = ("ADX14 unavailable for %s — technical report "
                               "carries no ADX14 (%s)"
                               % (symbol, tech.get("data_source")))
            entry["data_source"] = tech.get("data_source")
            per_symbol[symbol] = entry
            unavailable.append(symbol)
            continue
        regime = _regime_from_adx(adx)
        # Trend: EMA20 vs EMA50 first, price vs (daily) VWAP fallback.
        ema_rel = trend_d.get("ema20_vs_ema50")
        vwap_pct = _num(momentum.get("price_vs_vwap_pct"))
        if ema_rel == "above":
            trend = "up"
        elif ema_rel == "below":
            trend = "down"
        elif vwap_pct is not None:
            trend = "up" if vwap_pct > 0 else "down" if vwap_pct < 0 else "flat"
            entry["notes"].append("trend from price vs VWAP (EMA20/EMA50 "
                                  "unavailable in the technical report)")
        else:
            trend = "flat"
            entry["notes"].append("trend unknown (no EMA20/EMA50, no VWAP) "
                                  "— recorded as flat, not guessed up/down")
        atr_pct = _num(momentum.get("atr14_pct_of_price"))
        if atr_pct is None:
            atr14 = _num(momentum.get("atr14"))
            last_close = _num(trend_d.get("last_close"))
            if atr14 is not None and last_close:
                atr_pct = 100.0 * atr14 / last_close
        rel_volume = _num(volume.get("relative_volume_latest_vs_20d_avg"))
        if rel_volume is None:
            entry["notes"].append("relative volume unavailable — latest or "
                                  "20-day average volume missing in the "
                                  "market-structure report")
        sources = [s for s in (tech.get("data_source"),
                               ms.get("data_source")) if s]
        entry.update({
            "regime": regime, "adx": _r(adx, 1), "trend": trend,
            "atr_pct": _r(atr_pct), "rel_volume": _r(rel_volume),
            "data_source": " + ".join(dict.fromkeys(sources)) or None,
            "available": True, "reason": None,
        })
        per_symbol[symbol] = entry

    available = [s for s, e in per_symbol.items() if e["available"]]
    if available:
        counts = Counter(per_symbol[s]["regime"] for s in available)
        top = counts.most_common()
        best_count = top[0][1]
        winners = [r for r, c in top if c == best_count]
        if len(winners) == 1:
            overall = winners[0]
        else:
            overall = "ranging"
            notes.append("overall regime tie between %s (%d symbol(s) each) "
                         "— tie-break to 'ranging' (stated rule)"
                         % (" / ".join(sorted(winners)), best_count))
    else:
        overall = None
        notes.append("no symbol had usable market data — overall regime "
                     "is unknown, not guessed")
    if unavailable:
        notes.append("unavailable symbol(s), regime not guessed: %s"
                     % ", ".join(unavailable))
    return {"symbols": per_symbol, "overall_regime": overall,
            "unavailable": unavailable, "notes": notes, "as_of": as_of}


# --------------------------------------------------------------------------- specialists pool

def _load_pool(conn):
    """All specialists rows as dicts, plus a note on where they came from.

    Uses db.list_specialists(conn, kind=None, status='active') when
    that helper exists (workstream 1); a second best-effort call with
    status=None tries to also surface inactive specialists for the
    exclusion audit. Until the helper lands, the same connection is
    queried directly for the specialists table when it exists. The
    pool being absent is a recorded fact, not an error: the team then
    falls back to the built-in fixed roles and no strategy specialist.
    Returns (rows, note).
    """
    try:
        import db as _db
    except ImportError as exc:
        return [], "db.py not available: %s — no specialists pool" % exc

    list_fn = getattr(_db, "list_specialists", None)
    if list_fn is not None:
        try:
            active = list_fn(conn, kind=None, status="active") or []
        except Exception as exc:
            return [], ("db.list_specialists failed: %s — pool unreadable"
                        % exc)
        rows = list(active)
        seen = {str(r.get("name")) for r in rows}
        try:
            all_rows = list_fn(conn, kind=None, status=None) or []
            extra = [r for r in all_rows if str(r.get("name")) not in seen]
            if extra:
                rows.extend(extra)
                note = ("specialists pool via db.list_specialists "
                        "(active + inactive for the exclusion audit)")
            else:
                note = "specialists pool via db.list_specialists (active)"
        except Exception:
            note = ("specialists pool via db.list_specialists (active only; "
                    "inactive specialists are not enumerable via the "
                    "helper, so they cannot appear in 'excluded')")
        return rows, note

    # Helper not landed yet: direct query on the same connection when
    # the table exists (workstream 1's DDL). Never creates the table.
    try:
        has = conn.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='table' "
            "AND name='specialists'").fetchone()[0]
    except Exception as exc:
        return [], "specialists table check failed: %s" % exc
    if not has:
        return [], ("no specialists table in this DB yet (workstream 1 has "
                    "not seeded the pool) — team falls back to the built-in "
                    "fixed roles and no strategy specialist")
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT name, kind, role, suited_regimes, suited_modes, "
            "weight, decisions, correct, wrong, status FROM specialists")]
    except Exception as exc:
        return [], "specialists table unreadable: %s" % exc
    return rows, ("specialists pool via direct table read "
                  "(db.list_specialists not landed yet)")


def _find_in_pool(rows, conn, name):
    """A pool row by name, else a best-effort db.get_specialist lookup."""
    for r in rows or []:
        if str(r.get("name")) == name:
            return r
    try:
        import db as _db
        get_fn = getattr(_db, "get_specialist", None)
        if get_fn is not None:
            row = get_fn(conn, name)
            if isinstance(row, dict) and row.get("name"):
                return row
    except Exception:
        pass
    return None


def _find_fixed(rows, conn, aliases):
    """A pool row for a fixed role, trying each pool-name alias in turn."""
    for alias in aliases:
        row = _find_in_pool(rows, conn, alias)
        if row is not None:
            return row
    return None


def _is_strategy_specialist(row):
    """Kind 'strategy', or a name that is a registered strategy / variant.

    The kind label is workstream 1's; the name check keeps selection
    working if the pool uses a different kind word for strategies.
    """
    if str(row.get("kind") or "").lower() == "strategy":
        return True
    name = str(row.get("name") or "")
    if not name:
        return False
    try:
        import strategies as _strategies
        if _strategies.get_strategy(name) is not None:
            return True
    except Exception:
        pass
    return False


# --------------------------------------------------------------------------- OOS track record

def _oos_record(conn, strategy_name):
    """The RECORDED out-of-sample evidence for a strategy, or None.

    Sources, in order (first hit wins):
      1. strategies table backtest_json — walk-forward OOS leg first
         (aggregate_oos.oos_expectancy_rs / oos_round_trips /
         walkforward verdict), else the plain aggregate
         (expectancy_per_trade_rs / round_trips / verdict).
      2. strategy_variants table — latest row (max id) whose
         variant_name == the strategy name.
      3. diagnoses table — latest FAIL diagnosis for the strategy;
         expectancy / round trips are parsed out of the stored
         statistical note when it carries them ("expectancy after
         costs is Rs X per trade over N round trips"), else None.
    Never runs a backtest: the Meta agent decides on recorded evidence
    only. Returns {"expectancy_rs", "round_trips", "verdict", "status",
    "source"} or None when no record exists anywhere.
    """
    # 1. strategies table.
    try:
        row = conn.execute(
            "SELECT backtest_json, status FROM strategies WHERE name = ?",
            (strategy_name,)).fetchone()
    except Exception:
        row = None
    if row is not None and row[0]:
        try:
            stored = json.loads(row[0])
        except (ValueError, TypeError):
            stored = None
        if isinstance(stored, dict):
            wf = stored.get("walkforward")
            if isinstance(wf, dict):
                agg = wf.get("aggregate_oos") or {}
                return {"expectancy_rs": _num(agg.get("oos_expectancy_rs")),
                        "round_trips": agg.get("oos_round_trips"),
                        "verdict": wf.get("verdict"),
                        "status": row[1],
                        "source": "strategies.backtest_json walk-forward OOS"}
            agg = stored.get("aggregate") or {}
            if agg:
                return {"expectancy_rs": _num(agg.get("expectancy_per_trade_rs")),
                        "round_trips": agg.get("round_trips"),
                        "verdict": stored.get("verdict"),
                        "status": row[1],
                        "source": "strategies.backtest_json plain aggregate "
                                  "(no walk-forward leg recorded)"}
            if stored.get("verdict"):
                return {"expectancy_rs": None, "round_trips": None,
                        "verdict": stored.get("verdict"),
                        "status": row[1],
                        "source": "strategies.backtest_json (verdict only, "
                                  "no expectancy number)"}
    # 2. strategy_variants table (latest row for this variant name).
    try:
        vrow = conn.execute(
            "SELECT oos_expectancy_rs, oos_round_trips, status "
            "FROM strategy_variants WHERE variant_name = ? "
            "ORDER BY id DESC LIMIT 1", (strategy_name,)).fetchone()
    except Exception:
        vrow = None
    if vrow is not None:
        exp = _num(vrow[0])
        status = vrow[2]
        verdict = None
        if status == "active":
            verdict = "PASS"
        elif status == "disabled" and exp is not None and exp < 0:
            verdict = "FAIL"
        return {"expectancy_rs": exp, "round_trips": vrow[1],
                "verdict": verdict, "status": status,
                "source": "strategy_variants (latest row for this variant)"}
    # 3. diagnoses table (latest diagnosis for the strategy).
    try:
        drow = conn.execute(
            "SELECT verdict, statistical_json FROM diagnoses "
            "WHERE subject = ? ORDER BY id DESC LIMIT 1",
            (strategy_name,)).fetchone()
    except Exception:
        drow = None
    if drow is not None:
        exp = rt = None
        stat = drow[1]
        if stat:
            try:
                stat_d = json.loads(stat)
                note = (stat_d or {}).get("note") or ""
                m = re.search(r"expectancy after costs is Rs\s+(-?[\d,]+\.?\d*)"
                              r"\s+per trade", note)
                if m:
                    exp = _num(m.group(1).replace(",", ""))
                m2 = re.search(r"over\s+(\d+)\s+round trips", note)
                if m2:
                    rt = int(m2.group(1))
                if rt is None:
                    rt = (stat_d or {}).get("round_trips")
            except (ValueError, TypeError):
                pass
        return {"expectancy_rs": exp, "round_trips": rt,
                "verdict": drow[0], "status": None,
                "source": "diagnoses table (latest diagnosis for this "
                          "strategy)"}
    return None


def _is_recorded_fail(record):
    """A recorded FAIL with negative OOS expectancy (rule (b)).

    A FAIL verdict with no expectancy number in the record still
    counts: the verdict itself is the recorded failure.
    """
    if not record:
        return False
    if record.get("verdict") != "FAIL":
        return False
    exp = record.get("expectancy_rs")
    return exp is None or exp < 0


def _oos_text(record):
    """One-line OOS citation for a reason string, or '' when no record."""
    if not record:
        return ""
    exp = record.get("expectancy_rs")
    rt = record.get("round_trips")
    if exp is not None and rt is not None:
        return ("OOS expectancy Rs %.2f over %d round trips (%s)"
                % (exp, rt, record.get("source")))
    if exp is not None:
        return "OOS expectancy Rs %.2f (%s)" % (exp, record.get("source"))
    if record.get("verdict"):
        return ("recorded verdict %s, no expectancy number (%s)"
                % (record.get("verdict"), record.get("source")))
    return ""


# --------------------------------------------------------------------------- team assembly

def assemble_team(market_state, symbols, mode="intraday", db_path=None):
    """Assemble the team for ``symbols`` in ``mode`` from ``market_state``.

    See the module docstring for the selection rules. Returns
    {"market_state", "team", "excluded", "trading", "symbols", "mode",
    "as_of", "overall_regime", "notes"}. The "do nothing" outcome
    (trading False) is journalled via journal.log (best-effort).
    """
    mode = str(mode or "intraday").lower()
    symbols = [str(s).strip().upper() for s in (symbols or []) if str(s).strip()]
    as_of = _now()
    market_state = market_state or {}
    overall = market_state.get("overall_regime")
    notes = list(market_state.get("notes") or [])
    per_symbol = market_state.get("symbols") or {}
    available = [s for s, e in per_symbol.items()
                 if isinstance(e, dict) and e.get("available")]
    adx_bits = []
    for s in available:
        adx = (per_symbol[s] or {}).get("adx")
        if adx is not None:
            adx_bits.append("%s ADX %.1f" % (s, adx))
    adx_cite = "; ".join(adx_bits) if adx_bits else "ADX unavailable"

    # --- specialists pool ----------------------------------------------------
    conn = None
    pool_rows, pool_note = [], "no DB connection attempted"
    try:
        import db as _db
        conn = _db.init_db(db_path)
        pool_rows, pool_note = _load_pool(conn)
    except Exception as exc:
        pool_rows, pool_note = [], "pool unreadable: %s" % exc
        conn = None
    notes.append(pool_note)

    team, excluded = [], []

    def _fixed_entry(name, kind, role, reason, weight=1.0):
        return {"name": name, "kind": kind, "role": role,
                "reason": reason, "weight": weight}

    # --- (a) the 4 analysts + the Critic: always included --------------------
    for display, aliases, kind, role in FIXED_ANALYSTS:
        row = _find_fixed(pool_rows, conn, aliases)
        if row is not None and str(row.get("status") or "active") == "active":
            w = _num(row.get("weight"))
            team.append(_fixed_entry(
                str(row.get("name") or display), kind,
                row.get("role") or role,
                "always included: analysis, not trading (rule a); in the "
                "specialists pool, weight %.2f" % (w if w is not None else 1.0),
                w if w is not None else 1.0))
        elif row is not None:
            team.append(_fixed_entry(
                str(row.get("name") or display), kind,
                row.get("role") or role,
                "always included: analysis, not trading (rule a); pool "
                "status is %r, but analysis roles are not gated on "
                "trading status" % (row.get("status"),), 1.0))
        else:
            team.append(_fixed_entry(
                display, kind, role,
                "always included: analysis, not trading (rule a); not in "
                "the specialists pool — built-in role per ARCHITECTURE.md "
                "s.8/s.9", 1.0))
    crow = _find_fixed(pool_rows, conn, CRITIC[1])
    if crow is not None and str(crow.get("status") or "active") == "active":
        w = _num(crow.get("weight"))
        team.append(_fixed_entry(
            str(crow.get("name") or CRITIC[0]), CRITIC[2],
            crow.get("role") or CRITIC[3],
            "always included: analysis, not trading (rule a); in the "
            "specialists pool, weight %.2f" % (w if w is not None else 1.0),
            w if w is not None else 1.0))
    else:
        team.append(_fixed_entry(
            CRITIC[0], CRITIC[2], CRITIC[3],
            "always included: analysis, not trading (rule a)%s"
            % ("; not in the specialists pool — built-in role per "
               "ARCHITECTURE.md s.8/s.9" if crow is None else
               "; pool status is %r, but analysis roles are not gated "
               "on trading status" % (crow.get("status"),)), 1.0))

    # --- (b)+(c) strategy specialists -----------------------------------------
    selected = []  # (sort_key, entry)
    strategy_rows = [r for r in (pool_rows or []) if _is_strategy_specialist(r)]
    if not strategy_rows:
        notes.append("no strategy specialist in the pool — no trading "
                     "strategy can be selected")
    for row in strategy_rows:
        name = str(row.get("name") or "")
        kind = str(row.get("kind") or "strategy")
        role = row.get("role") or ""
        weight = _num(row.get("weight"))
        if weight is None:
            weight = 1.0
        status = str(row.get("status") or "active")
        suited_regimes = _parse_str_list(row.get("suited_regimes"))
        suited_modes = _parse_str_list(row.get("suited_modes"))
        shape = _classify_strategy(name)
        decisions = row.get("decisions") or 0
        correct = row.get("correct") or 0
        wrong = row.get("wrong") or 0
        record = _oos_record(conn, name) if conn is not None else None
        oos_exp = (record or {}).get("expectancy_rs")

        problems = []
        if status != "active":
            problems.append("status %r (not active)" % status)
        if weight < MIN_WEIGHT:
            problems.append("weight %.2f < %.2f floor" % (weight, MIN_WEIGHT))
        if overall is None:
            problems.append("regime unknown — no usable market data, "
                            "so no regime fit can be shown")
        elif overall not in suited_regimes:
            problems.append("regime %r not in suited_regimes %s"
                            % (overall, suited_regimes or "[] (none recorded)"))
        mode_ok = bool(_MODE_ALIASES.get(mode, {mode}) & set(suited_modes))
        if not mode_ok:
            problems.append("mode %r not in suited_modes %s"
                            % (mode, suited_modes or "[] (none recorded)"))
        if overall == "ranging" and shape == "momentum":
            problems.append("momentum needs a trend; %s regime (%s)"
                            % ("ranging", adx_cite))
        if overall == "trending" and shape == "mean_reversion":
            problems.append("mean reversion needs a range; %s regime (%s)"
                            % ("trending", adx_cite))
        if _is_recorded_fail(record):
            problems.append("recorded OOS FAIL, %s"
                            % (_oos_text(record) or "verdict FAIL"))
        elif record is not None and record.get("round_trips") is not None \
                and record["round_trips"] < MIN_OOS_ROUND_TRIPS:
            problems.append("insufficient OOS evidence: only %d round trips "
                            "(< %d) — %s"
                            % (record["round_trips"], MIN_OOS_ROUND_TRIPS,
                               _oos_text(record)))

        if problems:
            excluded.append({"name": name, "kind": kind,
                             "reason": "%s excluded: %s"
                                       % (name, "; ".join(problems))})
            continue

        fit_bits = [
            "regime fit: %s in suited_regimes %s" % (overall, suited_regimes),
            "mode %s matches suited_modes %s" % (mode, suited_modes),
            "weight %.2f" % weight,
        ]
        if decisions:
            fit_bits.append("pool record: %d decisions, %d correct, %d wrong"
                            % (decisions, correct, wrong))
        if record is not None:
            fit_bits.append(_oos_text(record))
        else:
            fit_bits.append("no OOS record on file — included on "
                            "regime/weight fit only (no recorded FAIL)")
        entry = _fixed_entry(name, kind, role,
                             "%s selected: %s" % (name, "; ".join(fit_bits)),
                             weight)
        sort_key = (-weight,
                    -(oos_exp if oos_exp is not None else float("-inf")))
        selected.append((sort_key, entry))

    selected.sort(key=lambda kv: kv[0])
    trading_strategies = [e for _, e in selected]

    # --- (d) debaters: only when a trade is on the table -----------------------
    if trading_strategies:
        for display, aliases, kind, role in DEBATERS:
            row = _find_fixed(pool_rows, conn, aliases)
            w = _num(row.get("weight")) if row is not None else None
            team.append(_fixed_entry(
                str(row.get("name") or display) if row is not None else display,
                kind, (row.get("role") if row else None) or role,
                "included: %d trading strateg%s selected, so there is a "
                "trade to debate (rule d)%s"
                % (len(trading_strategies),
                   "y" if len(trading_strategies) == 1 else "ies",
                   "; in the specialists pool" if row is not None else
                   "; not in the specialists pool — built-in role"),
                w if w is not None else 1.0))
    else:
        for display, aliases, kind, role in DEBATERS:
            excluded.append({"name": display, "kind": kind,
                             "reason": "%s excluded: no trading strategy "
                                       "selected, so no trade to debate "
                                       "(rule d)" % display})

    # --- trading strategies, sorted (weight desc, OOS expectancy desc) --------
    team.extend(trading_strategies)

    # --- (e) Risk agent: always when any trading strategy is selected ---------
    if trading_strategies:
        row = _find_fixed(pool_rows, conn, RISK_AGENT[1])
        w = _num(row.get("weight")) if row is not None else None
        team.append(_fixed_entry(
            str(row.get("name") or RISK_AGENT[0]) if row is not None
            else RISK_AGENT[0],
            RISK_AGENT[2],
            (row.get("role") if row else None) or RISK_AGENT[3],
            "included: %d trading strateg%s selected — Risk always joins "
            "when trading (rule e)%s"
            % (len(trading_strategies),
               "y" if len(trading_strategies) == 1 else "ies",
               "; in the specialists pool" if row is not None else
               "; not in the specialists pool — built-in role"),
            w if w is not None else 1.0))
    else:
        excluded.append({"name": RISK_AGENT[0], "kind": RISK_AGENT[2],
                         "reason": "risk_agent excluded: no trading strategy "
                                   "selected, so no trade to risk-manage "
                                   "(rule e)"})

    trading = bool(trading_strategies)
    result = {"market_state": market_state, "team": team,
              "excluded": excluded, "trading": trading,
              "symbols": symbols, "mode": mode, "as_of": as_of,
              "overall_regime": overall, "notes": notes}

    # --- journal the outcome (best-effort, never raises) ----------------------
    try:
        import journal as _journal
        picked = ", ".join(e["name"] for e in team)
        if trading:
            outcome = ("TRADING: %d strateg%s selected (%s)"
                       % (len(trading_strategies),
                          "y" if len(trading_strategies) == 1 else "ies",
                          ", ".join(e["name"] for e in trading_strategies)))
        else:
            outcome = ("DO NOTHING: no trading strategy selected — "
                       "analysts-only team, no trade")
        _journal.log(
            "review", symbols[0] if symbols else "",
            "meta assembly (mode %s, symbols %s): overall regime %s (%s). "
            "Team (%d): %s. Excluded (%d): %s. Outcome: %s."
            % (mode, ", ".join(symbols) or "-", overall or "unknown",
               adx_cite, len(team), picked, len(excluded),
               "; ".join("%s (%s)" % (e["name"], e["reason"])
                         for e in excluded) or "none",
               outcome),
            db_path=db_path)
    except Exception:
        pass
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return result


# --------------------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Meta agent: assemble the trading team for a market state.")
    ap.add_argument("--symbol", default=None)
    ap.add_argument("--symbols", default=None,
                    help="Comma-separated symbols, e.g. TCS.NS,RELIANCE.NS")
    ap.add_argument("--mode", default="intraday",
                    choices=["intraday", "value"],
                    help="Run mode (default intraday)")
    ap.add_argument("--db", default=None,
                    help="Path to agent.db (default: agent.db next to meta.py)")
    args = ap.parse_args(argv)
    symbols = []
    if args.symbols:
        symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    if args.symbol:
        symbols.append(args.symbol)
    if not symbols:
        symbols = ["TCS.NS"]
    state = get_market_state(symbols, db_path=args.db)
    result = assemble_team(state, symbols, mode=args.mode, db_path=args.db)
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())

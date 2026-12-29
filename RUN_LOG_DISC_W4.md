# RUN LOG — Disc W4: chart vision (chartvision.py)

Workstream 4 for the paper-trading-agent. Date: 2026-12-30 (IST).
Module: `chartvision.py` (new). Generated PNGs under `charts/`.
No other project file was edited. Nothing was pushed to GitHub.
No API keys anywhere; no paid APIs.

## 1. matplotlib availability (verified by running the imports, not assumed)

```
$ python3 -c "import matplotlib; print('system python3:', matplotlib.__version__)"
system python3: 3.6.3
$ python3 --version
Python 3.12.3
$ .venv/bin/python -c "import matplotlib; print('venv matplotlib:', matplotlib.__version__)"
Traceback (most recent call last):
  File "<string>", line 1, in <module>
ModuleNotFoundError: No module named 'matplotlib'
$ cat requirements.txt
requests>=2.31
langgraph==1.3.6
```

Result: matplotlib 3.6.3 present in system Python 3.12.3; ABSENT from the
project `.venv` (and absent from requirements.txt). Chart rendering therefore
runs under system Python; the module degrades gracefully in the venv (see §5).

## 2. Vision path — NOT YET CONNECTED (honest stub)

```
$ python3 chartvision.py --symbol TCS.NS --out charts --source vision
{
  "source": "vision",
  "status": "not_connected",
  "description": null,
  "detail": "Vision description is NOT CONNECTED: no vision provider is registered.
  No vision model is confirmed on the current Groq account. Use source='computed'
  for the description that actually runs today, or wire a provider in with
  register_vision_provider()."
}
```

## 3. Render + computed description + journal (real TCS.NS bars, Yahoo)

```
$ python3 chartvision.py --symbol TCS.NS --out charts
{
  "source": "computed",
  "symbol": "TCS.NS",
  "bars": 246,
  "first_date": "2025-12-29",
  "last_date": "2026-12-28",
  "last_close": 2492.4,
  "chart_image": "charts/TCS_NS_2026-12-28.png",
  "trend": {"label": "uptrend (EMA20 above EMA50)", "ema20": 2538.49,
            "ema50": 2485.04, "price_vs_ema20_pct": -1.81,
            "price_vs_ema50_pct": 0.29, "rsi14": 46.1, "adx14": 17.7,
            "atr14": 45.32},
  "swings": {"label": "lower highs + lower lows (downtrend structure)",
             "last_swing_high": {"date": "2026-12-22", "type": "swing_high", "price": 2552.8},
             "last_swing_low":  {"date": "2026-12-18", "type": "swing_low",  "price": 2468.3}},
  "volume_climaxes_last_60d": [5 entries, latest 2026-11-23, 2.12x 20d avg],
  "failed_breakouts_last_90d": [8 entries: 2026-10-14, 2026-10-19, 2026-10-23,
                                2026-10-27, 2026-12-02, 2026-12-09, 2026-12-11,
                                2026-12-14 — 4 intraday failures, 4 follow-through failures],
  "range_position_20d": {"high": 2743.0, "low": 2448.0, "range_pct": 11.84,
                         "position_pct": 15.05},
  "range_position_60d": {"high": 2743.0, "low": 2032.4, "range_pct": 28.51,
                         "position_pct": 64.73},
  "vwap": {"latest_daily_vwap": 2477.6, "price_vs_vwap_pct": 0.6},
  "key_levels": {"previous_day": {"date": "2026-12-24", "high": 2509.6,
                                  "low": 2456.9, "close": 2474.9,
                                  "latest_date": "2026-12-28"},
                 "pivot_points": {"pivot": 2480.47, "r1": 2504.03, "s1": 2451.33,
                                  "r2": 2533.17, "s2": 2427.77}},
  "unavailable": [],
  "summary": "[computed, not seen] TCS.NS, 246 daily bars 2025-12-29 to 2026-12-28,
              last close Rs 2492.40; trend: uptrend (EMA20 above EMA50);
              EMA20 Rs 2538.49 vs EMA50 Rs 2485.04; RSI14 46.1; ADX14 17.7;
              swing structure: lower highs + lower lows (downtrend structure);
              last close sits 15% up the 20-day range (Rs 2448.00-2743.00);
              price +0.60% vs latest daily VWAP Rs 2477.60;
              previous-day pivots P Rs 2480.47 / R1 Rs 2504.03 / S1 Rs 2451.33;
              5 volume climax(es) (>2x 20d avg) in the last 60d, latest 2026-11-23 (2.12x);
              8 failed 20d breakout(s) in the last 90d (4 intraday failure,
              4 follow through failure).",
  "status": "ok",
  "journal_entry_id": 293
}
```

```
$ ls -la charts/
-rw-rw---- 1 root root 158538 Dec 29 19:55 TCS_NS_2026-12-28.png
$ python3 -c "import sqlite3; c=sqlite3.connect('agent.db'); \
  print(c.execute(\"SELECT id, ts FROM journal WHERE text LIKE 'Chart description%' \
  ORDER BY id DESC LIMIT 1\").fetchall())"
[(293, '2026-12-30 01:25:11')]
```

The PNG was also opened and visually checked: daily candles, EMA20 (blue) /
EMA50 (purple), dotted daily VWAP, volume bars below, dashed levels for
Pivot P 2480.47 / R1 2504.03 / S1 2451.33, VWAP 2477.60, swing high 2552.80
(2026-12-22), swing low 2468.30 (2026-12-18) — right-edge labels are
staggered so they do not overlap. (An earlier render had the clustered
labels printing on top of each other; fixed with vertical nudging, then
re-rendered and re-verified.)

Two fixes made during verification, both in chartvision.py only:
- Failed breakouts are now sorted by date (follow-through failures are dated
  by the fallback day, so breakout order is not date order).
- Swing-structure label now uses the LAST 5 swing points, the same convention
  as analysts.technical_analyst — previously it compared first-vs-last over
  the whole year, which is not "structure".

## 4. Journal proof

```
$ python3 journal.py --symbol TCS.NS --kind review --days 1 | grep -c "Chart description"
2
```
(Journal entries 291, 292, 293 are the three verification runs; the latest,
293 at 2026-12-30 01:25:11 IST, matches the final render above. The entry
text carries the "[computed, not seen]" summary, the chart path, and the
"source: computed (not seen)" line.)

## 5. venv graceful degradation (matplotlib missing)

```
$ .venv/bin/python -c "import chartvision; ..."
matplotlib_available: (False, None, "No module named 'matplotlib'")
render raised: ChartRenderUnavailable
matplotlib is not available in this Python (No module named 'matplotlib').
Chart rendering needs it: run with the system Python (which has matplotlib 3.6.3)
or install it into the venv with `pip install matplotlib`. The computed chart
description (describe_chart source='computed') still works without matplotlib.

$ .venv/bin/python -c "import market, chartvision; ..."
source: computed
bars: 246
last_close: 2492.4
debate_facts: 7
  - chart (computed, not seen): EMA20 Rs 2538.49 above EMA50 Rs 2485.04
  - chart (computed, not seen): last close sits 15% up the 20-day range (Rs 2448.00-2743.00)
  - chart (computed, not seen): price is +0.60% vs the latest daily VWAP Rs 2477.60
  - chart (computed, not seen): last swing high Rs 2552.80 on 2026-12-22
  - chart (computed, not seen): last swing low Rs 2468.30 on 2026-12-18
  - chart (computed, not seen): 8 failed 20-day breakout(s) in the last 90 days, latest 2026-12-14
  - chart (computed, not seen): 5 volume climax(es) (>2x 20d avg) in the last 60 days, latest 2026-11-23 (2.12x)
```

Rendering fails cleanly with a named exception and a fix-it message; the
computed description and `debate_facts()` work identically in the venv
(same 246 bars, same numbers — only the PNG is missing).

## 6. Files created (only these)

- `chartvision.py` — the module (render + describe_chart + journal helper).
- `charts/TCS_NS_2026-12-28.png` — 158,538 bytes, rendered from real bars.
- `RUN_LOG_DISC_W4.md` — this log.
- `agent.db` gained journal entries 291/292/293 (kind "review", symbol TCS.NS)
  via the module's own `attach_chart_description()` — no other file edited.

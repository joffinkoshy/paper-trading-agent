"""Chart vision — let the system SEE a chart (honestly).

PAPER TRADING ONLY. Simulated analysis, no broker, no real orders.
No API keys, no paid APIs.

What this module does
---------------------
1. ``render_chart(symbol, bars, path, indicators=...) -> path``
   Renders a price chart as a PNG under ``charts/`` (candles + volume
   bars + EMA20/EMA50 + VWAP + key levels: pivot points and recent
   swing highs/lows) using matplotlib when it is available.
2. ``describe_chart(image_path_or_bars, ...)``
   A vision-consumer interface with two paths:
     (a) ``source="vision"`` — describe the chart with a vision LLM.
         NOT YET CONNECTED: no vision model is confirmed on the
         current Groq account, so this path is an interface + request
         plumbing stub only. It never claims a vision description
         exists; it returns ``status: "not_connected"``.
     (b) ``source="computed"`` (the path that actually runs today) —
         a STRUCTURED chart description computed from the real bars:
         trend structure from EMA/swings, swing highs/lows with dates
         and prices, volume climaxes, failed breakouts, range position,
         VWAP position. Labelled honestly everywhere as
         ``source: "computed"`` — computed, not seen.
3. ``attach_chart_description(symbol, ...)`` — renders the chart,
   computes the description and records it in the journal
   (``journal.log``, kind ``"review"``) so the debate can cite it.
   ``debate_facts(description)`` returns the description as
   ``{"text", "value"}`` facts in the shape ``debate._collect_facts``
   produces, for a future debate.py integration (no debate.py edit
   is made here).

matplotlib availability
-----------------------
Rendering needs matplotlib. It is present in the system Python
(verified: 3.6.3 on Python 3.12.3) but NOT in the project ``.venv``
(verified: ``ModuleNotFoundError``). When matplotlib is missing,
``render_chart`` raises ``ChartRenderUnavailable`` with a clear
message telling the user to run with system Python or
``pip install matplotlib`` — it never crashes with a bare
ImportError, and the computed description still works without it.

Bars are the same dicts as everywhere else in the project:
``{"time", "open", "high", "low", "close", "volume"}`` from
``market.get_daily`` / ``market.get_intraday``.

CLI:
    python chartvision.py --symbol TCS.NS [--out charts/] [--no-render]
    python chartvision.py --symbol TCS.NS --source vision   # shows not-connected
"""

import json
import os
import sys

try:
    import indicators as _indicators
except ImportError:  # pragma: no cover
    _indicators = None


# ---------------------------------------------------------------- matplotlib

def matplotlib_available():
    """(available: bool, version: str | None, error: str | None).

    Checked by actually importing matplotlib — never assumed.
    """
    try:
        import matplotlib
        return True, getattr(matplotlib, "__version__", None), None
    except Exception as exc:  # ImportError or a broken install
        return False, None, str(exc)


class ChartRenderUnavailable(RuntimeError):
    """Raised by render_chart when matplotlib cannot be imported.

    Message tells the user exactly how to fix it; callers that want
    best-effort rendering should use render_chart_safe() instead.
    """


class VisionNotConnected(RuntimeError):
    """Raised by the vision path: no vision model is configured.

    No vision model is confirmed on the current Groq account, so this
    is the honest state of the vision path until a provider is wired
    in (see register_vision_provider()).
    """


# ---------------------------------------------------------------- helpers

def _r(x, nd=2):
    if x is None:
        return None
    try:
        return round(float(x), nd)
    except (TypeError, ValueError):
        return None


def _pct(a, b):
    if a is None or b is None or b == 0:
        return None
    try:
        return (float(a) / float(b) - 1.0) * 100.0
    except (TypeError, ValueError):
        return None


def _last(series):
    for v in reversed(series or []):
        if v is not None:
            return v
    return None


def _date(bar):
    return (bar.get("time") or "")[:10]


def _swing_points(bars, lookback=2):
    """Local swing highs/lows — same rule as analysts._swing_points:
    a bar higher/lower than ``lookback`` bars either side.
    Returns [{"date", "type", "price"}] oldest first."""
    swings = []
    for i in range(lookback, len(bars) - lookback):
        h, l = bars[i]["high"], bars[i]["low"]
        if h is None or l is None:
            continue
        neigh_h = [bars[j]["high"] for j in range(i - lookback, i + lookback + 1)
                   if j != i and bars[j].get("high") is not None]
        neigh_l = [bars[j]["low"] for j in range(i - lookback, i + lookback + 1)
                   if j != i and bars[j].get("low") is not None]
        if (neigh_h and h >= max(neigh_h) and h > bars[i - 1]["high"]
                and h > bars[i + 1]["high"]):
            swings.append({"date": _date(bars[i]), "type": "swing_high",
                           "price": _r(h)})
        elif (neigh_l and l <= min(neigh_l) and l < bars[i - 1]["low"]
                and l < bars[i + 1]["low"]):
            swings.append({"date": _date(bars[i]), "type": "swing_low",
                           "price": _r(l)})
    return swings


def _failed_breakouts(bars, window=90):
    """Failed 20-day breakouts in the last ``window`` bars.

    Two honest, checkable definitions, both from real bars only:
      * intraday failure — the day's high beat the prior 20-day high
        but the close finished back below that high;
      * follow-through failure — the close beat the prior 20-day high
        but a close within the next 5 sessions fell back below it.
    Returns a list of {"date", "kind", "level", "close"} oldest first.
    """
    out = []
    n = len(bars)
    start = max(21, n - window)
    for i in range(start, n):
        prior = bars[i - 20:i]
        highs = [b["high"] for b in prior if b.get("high") is not None]
        if not highs:
            continue
        level = max(highs)
        b = bars[i]
        if b.get("high") is None or b.get("close") is None:
            continue
        if b["high"] > level and b["close"] < level:
            out.append({"date": _date(b), "kind": "intraday_failure",
                        "level": _r(level), "close": _r(b["close"])})
        elif b["close"] > level:
            for j in range(i + 1, min(i + 6, n)):
                cj = bars[j].get("close")
                if cj is not None and cj < level:
                    out.append({"date": _date(bars[j]),
                                "kind": "follow_through_failure",
                                "level": _r(level), "close": _r(cj)})
                    break
    # Follow-through failures are dated by the fallback day, not the
    # breakout day, so sort by date for presentation.
    return sorted(out, key=lambda f: f["date"])


def _volume_climaxes(bars, window=60, multiple=2.0):
    """Days in the last ``window`` bars whose volume exceeded
    ``multiple`` x the prior 20-day average volume.

    Returns [{"date", "volume", "multiple_of_20d_avg"}] oldest first.
    """
    out = []
    n = len(bars)
    for i in range(max(21, n - window), n):
        prior = [b["volume"] for b in bars[i - 20:i]
                 if b.get("volume") is not None]
        v = bars[i].get("volume")
        if not prior or v is None:
            continue
        avg = sum(prior) / len(prior)
        if avg and v > multiple * avg:
            out.append({"date": _date(bars[i]), "volume": _r(v, 0),
                        "multiple_of_20d_avg": _r(v / avg)})
    return out


def _range_position(bars, window):
    """Where the last close sits inside the last ``window``-day range.

    Returns {"high", "low", "range_pct", "position_pct"} or None.
    """
    seg = bars[-window:] if len(bars) >= window else bars
    highs = [b["high"] for b in seg if b.get("high") is not None]
    lows = [b["low"] for b in seg if b.get("low") is not None]
    if not highs or not lows:
        return None
    hi, lo = max(highs), min(lows)
    last = bars[-1]["close"]
    return {
        "high": _r(hi), "low": _r(lo),
        "range_pct": _r(100.0 * (hi - lo) / last) if last else None,
        "position_pct": (_r(100.0 * (last - lo) / (hi - lo))
                        if hi > lo else None),
    }


# ---------------------------------------------------------------- (1) rendering

def render_chart(symbol, bars, path=None, indicators=None, out_dir="charts",
                 window=120):
    """Render a price chart PNG and return the path that was written.

    Candles + volume bars + EMA20/EMA50 + VWAP + key levels (previous-
    day pivot points P/R1/S1 and the most recent swing high/low).
    ``bars`` are OHLCV dicts, oldest first; only the last ``window``
    bars are drawn. ``indicators`` may supply precomputed series
    ({"ema20", "ema50", "vwap", "pivots"}); otherwise they are computed
    here from ``indicators.py``. When ``path`` is None the file is
    ``<out_dir>/<SYMBOL>_<last-date>.png``.

    Raises ChartRenderUnavailable (never a bare ImportError) when
    matplotlib is missing, and ValueError when the bars are unusable.
    """
    if not bars or len(bars) < 2:
        raise ValueError("render_chart: need at least 2 bars, got %s"
                         % (len(bars) if bars else 0))
    avail, version, err = matplotlib_available()
    if not avail:
        raise ChartRenderUnavailable(
            "matplotlib is not available in this Python (%s). "
            "Chart rendering needs it: run with the system Python "
            "(which has matplotlib %s) or install it into the venv "
            "with `pip install matplotlib`. The computed chart "
            "description (describe_chart source='computed') still "
            "works without matplotlib." % (err, "3.6.3"))

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    from datetime import datetime

    seg = bars[-window:]
    closes = [b["close"] for b in seg]
    n = len(seg)

    # --- indicator series (computed here unless supplied) --------------
    if indicators is None:
        indicators = {}
    ema20 = indicators.get("ema20")
    ema50 = indicators.get("ema50")
    vwap_s = indicators.get("vwap")
    pivots = indicators.get("pivots")
    if _indicators is not None:
        if ema20 is None:
            ema20 = _indicators.ema(closes, 20)[-n:]
        if ema50 is None:
            ema50 = _indicators.ema(closes, 50)[-n:]
        if vwap_s is None:
            vwap_s = _indicators.vwap(seg)
        if pivots is None:
            prev = _indicators.previous_day_high_low(bars)
            pivots = (_indicators.pivot_points(prev["high"], prev["low"],
                                               prev["close"])
                      if prev else None)
    else:
        ema20 = ema20 or [None] * n
        ema50 = ema50 or [None] * n
        vwap_s = vwap_s or [None] * n

    swings = _swing_points(bars)
    last_swing_high = next((s for s in reversed(swings)
                            if s["type"] == "swing_high"), None)
    last_swing_low = next((s for s in reversed(swings)
                           if s["type"] == "swing_low"), None)
    vwap_last = _last(vwap_s)

    # --- draw -----------------------------------------------------------
    dates = []
    for b in seg:
        try:
            dates.append(datetime.fromisoformat(b["time"]))
        except Exception:
            dates.append(datetime.fromisoformat(bars[0]["time"]))
    x = mdates.date2num(dates)

    fig, (ax, axv) = plt.subplots(
        2, 1, figsize=(12, 7), sharex=True,
        gridspec_kw={"height_ratios": [3, 1], "hspace": 0.08})
    fig.patch.set_facecolor("white")

    width = max((x[1] - x[0]) * 0.6 if n > 1 else 0.6, 0.2)
    for i, b in enumerate(seg):
        o, h, l, c = b["open"], b["high"], b["low"], b["close"]
        if None in (o, h, l, c):
            continue
        up = c >= o
        colour = "#1a7f37" if up else "#cf222e"
        ax.plot([x[i], x[i]], [l, h], color=colour, linewidth=1)
        ax.add_patch(plt.Rectangle(
            (x[i] - width / 2, min(o, c)), width, max(abs(c - o), 1e-9),
            facecolor=colour, edgecolor=colour))

    def _line(series, label, colour, ls="-"):
        xs, ys = [], []
        for xi, v in zip(x, series):
            if v is not None:
                xs.append(xi)
                ys.append(v)
        if xs:
            ax.plot(xs, ys, label=label, color=colour, linewidth=1.2,
                    linestyle=ls)

    _line(ema20, "EMA20", "#0969da")
    _line(ema50, "EMA50", "#8250df")
    _line(vwap_s, "VWAP (daily, resets each session)", "#bf8700", ls=":")

    # Key levels: pivots from the previous day + recent swings + VWAP.
    levels = []
    if pivots:
        levels += [("Pivot P %.2f" % pivots["pivot"], pivots["pivot"], "#6e7781"),
                   ("R1 %.2f" % pivots["r1"], pivots["r1"], "#cf222e"),
                   ("S1 %.2f" % pivots["s1"], pivots["s1"], "#1a7f37")]
    if vwap_last is not None:
        levels.append(("VWAP %.2f" % vwap_last, vwap_last, "#bf8700"))
    if last_swing_high:
        levels.append(("Swing high %.2f (%s)" % (last_swing_high["price"],
                                                 last_swing_high["date"]),
                       last_swing_high["price"], "#cf222e"))
    if last_swing_low:
        levels.append(("Swing low %.2f (%s)" % (last_swing_low["price"],
                                                last_swing_low["date"]),
                       last_swing_low["price"], "#1a7f37"))
    for label, level, colour in levels:
        ax.axhline(level, color=colour, linewidth=0.9, linestyle="--",
                   alpha=0.7)
    # Right-edge labels: the levels cluster (pivots, VWAP, swings all
    # sit within a few rupees), so nudge each label up until it clears
    # the ones already placed — otherwise they print on top of each other.
    lo_all = min(b["low"] for b in seg if b.get("low") is not None)
    hi_all = max(b["high"] for b in seg if b.get("high") is not None)
    span = max(hi_all - lo_all, 1.0)
    step = 0.014 * span
    placed = []
    for label, level, colour in sorted(levels, key=lambda t: t[1]):
        y = level
        while any(abs(y - p) < step for p in placed):
            y += step
        placed.append(y)
        ax.text(x[-1], y, " " + label, color=colour, fontsize=7,
                va="center", ha="left")

    ax.set_title("%s — daily candles, %s to %s (last close Rs %.2f)"
                 % (symbol, _date(seg[0]), _date(seg[-1]), closes[-1]),
                 fontsize=11)
    ax.set_ylabel("Price (Rs)")
    ax.grid(True, alpha=0.25)
    ax.legend(loc="upper left", fontsize=8)
    ax.margins(x=0.01)

    vols = [b.get("volume") or 0 for b in seg]
    vcolours = ["#1a7f37" if seg[i]["close"] >= (seg[i]["open"] or seg[i]["close"])
                else "#cf222e" for i in range(n)]
    axv.bar(x, vols, width=width, color=vcolours, alpha=0.8)
    axv.set_ylabel("Volume")
    axv.grid(True, alpha=0.25)
    axv.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))
    fig.autofmt_xdate(rotation=30)

    if path is None:
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir,
                            "%s_%s.png" % (symbol.replace(".", "_"),
                                           _date(seg[-1])))
    else:
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return path


def render_chart_safe(symbol, bars, path=None, indicators=None,
                      out_dir="charts", window=120):
    """Best-effort render_chart: returns (path_or_None, error_or_None).

    Never raises for a missing matplotlib — the error string is the
    return value instead, so callers can log it and carry on with the
    computed description.
    """
    try:
        return render_chart(symbol, bars, path=path, indicators=indicators,
                            out_dir=out_dir, window=window), None
    except Exception as exc:  # ChartRenderUnavailable, ValueError, ...
        return None, str(exc)


# ---------------------------------------------------------------- (2a) vision

# Registry of vision providers: name -> callable(image_path, prompt) -> str.
# Empty by default: no vision model is confirmed on the current Groq
# account, so nothing is registered and the vision path reports
# "not_connected" until someone wires one in.
_VISION_PROVIDERS = {}


def register_vision_provider(name, fn):
    """Register a vision provider.

    ``fn(image_path, prompt) -> str`` must return the model's plain-
    text description of the chart image. Registering a provider is
    the only step that turns the vision path on; until then
    describe_chart(source="vision") honestly reports not-connected.
    """
    _VISION_PROVIDERS[name] = fn


def vision_status():
    """Honest status of the vision path (no claims, just facts)."""
    model = os.environ.get("CHARTVISION_VISION_MODEL")
    return {
        "connected": bool(_VISION_PROVIDERS),
        "providers_registered": sorted(_VISION_PROVIDERS),
        "model_env": model,
        "note": ("No vision model is confirmed on the current Groq "
                 "account. The vision path is an interface + plumbing "
                 "stub only until a provider is registered with "
                 "register_vision_provider() and CHARTVISION_VISION_MODEL "
                 "is set."),
    }


def describe_chart_vision(image_path, provider=None, model=None,
                          prompt=None):
    """Describe a chart PNG with a vision LLM — NOT YET CONNECTED.

    Plumbing: resolves the provider (explicit ``provider`` arg, else
    ``CHARTVISION_VISION_MODEL`` env), builds the standard prompt,
    and calls the registered provider. Raises VisionNotConnected when
    no provider is registered — which is the current state — so no
    caller can mistake a stub for a real vision description.
    """
    name = provider or os.environ.get("CHARTVISION_VISION_MODEL") or model
    fn = _VISION_PROVIDERS.get(name) if name else None
    if fn is None:
        raise VisionNotConnected(
            "Vision description is NOT CONNECTED: no vision provider "
            "is registered%s. No vision model is confirmed on the "
            "current Groq account. Use source='computed' for the "
            "description that actually runs today, or wire a provider "
            "in with register_vision_provider()."
            % (" for %r" % name if name else ""))
    prompt = prompt or (
        "Describe this price chart in one paragraph: trend, key levels, "
        "volume behaviour, and anything that looks like a breakout, "
        "reversal or range. Quote the prices you can read off the chart.")
    return fn(image_path, prompt)


# ---------------------------------------------------------------- (2b) computed

def compute_chart_description(symbol, bars, chart_path=None):
    """STRUCTURED chart description computed from real bars.

    ``source`` is always ``"computed"`` — computed, not seen. Every
    number below is a real computed value from the supplied bars;
    anything that could not be computed is None / an empty list with
    the reason in ``unavailable``. Nothing here looked at a picture.
    """
    if not bars:
        return {"source": "computed", "symbol": symbol, "error":
                "no bars supplied — nothing computed", "unavailable":
                ["all fields — no bars"]}
    closes = [b["close"] for b in bars]
    n = len(bars)
    last_close = closes[-1]
    last_date = _date(bars[-1])
    first_date = _date(bars[0])
    unavailable = []

    ema20 = ema50 = None
    rsi14 = adx14 = atr14 = None
    vwap_last = None
    pivots = prev_day = None
    if _indicators is not None:
        ema20 = _last(_indicators.ema(closes, 20))
        ema50 = _last(_indicators.ema(closes, 50))
        rsi14 = _last(_indicators.rsi(closes, 14))
        atr14 = _last(_indicators.atr(bars, 14))
        adx14 = _last(_indicators.adx(bars, 14))
        vwap_last = _last(_indicators.vwap(bars))
        prev_day = _indicators.previous_day_high_low(bars)
        if prev_day:
            pivots = _indicators.pivot_points(prev_day["high"],
                                              prev_day["low"],
                                              prev_day["close"])
    else:  # pragma: no cover - indicators.py is stdlib-only, always present
        unavailable.append("indicators.py could not be imported — EMA/RSI/ADX/ATR/VWAP/pivots unavailable")

    if ema20 is None or ema50 is None:
        trend_label = "unknown (not enough history for EMA20/EMA50)"
    elif ema20 > ema50:
        trend_label = "uptrend (EMA20 above EMA50)"
    else:
        trend_label = "downtrend (EMA20 below EMA50)"

    swings = _swing_points(bars)
    swing_highs = [s for s in swings if s["type"] == "swing_high"]
    swing_lows = [s for s in swings if s["type"] == "swing_low"]
    # Structure from the LAST 5 swing points, the same convention as
    # analysts.technical_analyst (patterns["swing_structure"]) — the
    # recent structure, not first-vs-last over the whole year.
    last5 = swings[-5:]
    highs5 = [s["price"] for s in last5 if s["type"] == "swing_high"]
    lows5 = [s["price"] for s in last5 if s["type"] == "swing_low"]
    if len(highs5) >= 2 and len(lows5) >= 2:
        if highs5[-1] > highs5[0] and lows5[-1] > lows5[0]:
            swing_label = "higher highs + higher lows (uptrend structure)"
        elif highs5[-1] < highs5[0] and lows5[-1] < lows5[0]:
            swing_label = "lower highs + lower lows (downtrend structure)"
        else:
            swing_label = "mixed swing structure"
    else:
        swing_label = "no clear swing structure (fewer than 2 swing highs and 2 swing lows in the last 5 swing points)"
        unavailable.append("swing structure — fewer than 2 swing highs and 2 swing lows in the last 5 swing points")

    desc = {
        "source": "computed",  # computed, not seen — never claim otherwise
        "symbol": symbol,
        "bars": n,
        "first_date": first_date,
        "last_date": last_date,
        "last_close": _r(last_close),
        "chart_image": chart_path,
        "trend": {
            "label": trend_label,
            "ema20": _r(ema20), "ema50": _r(ema50),
            "price_vs_ema20_pct": _r(_pct(last_close, ema20)),
            "price_vs_ema50_pct": _r(_pct(last_close, ema50)),
            "rsi14": _r(rsi14, 1),
            "adx14": _r(adx14, 1),
            "atr14": _r(atr14),
        },
        "swings": {
            "label": swing_label,
            "recent_swings": swings[-6:],
            "last_swing_high": swing_highs[-1] if swing_highs else None,
            "last_swing_low": swing_lows[-1] if swing_lows else None,
        },
        "volume_climaxes_last_60d": _volume_climaxes(bars),
        "failed_breakouts_last_90d": _failed_breakouts(bars),
        "range_position_20d": _range_position(bars, 20),
        "range_position_60d": _range_position(bars, 60),
        "vwap": {
            "latest_daily_vwap": _r(vwap_last),
            "price_vs_vwap_pct": _r(_pct(last_close, vwap_last)),
            "note": "daily-bar VWAP resets each session (indicators.vwap); "
                    "the latest value is the current session's VWAP",
        },
        "key_levels": {
            "previous_day": prev_day,
            "pivot_points": pivots,
        },
        "unavailable": unavailable,
    }

    # One-paragraph human-readable summary, still computed-only.
    bits = ["%s, %d daily bars %s to %s, last close Rs %.2f"
            % (symbol, n, first_date, last_date, last_close),
            "trend: %s" % trend_label]
    if ema20 is not None and ema50 is not None:
        bits.append("EMA20 Rs %.2f vs EMA50 Rs %.2f" % (ema20, ema50))
    if rsi14 is not None:
        bits.append("RSI14 %.1f" % rsi14)
    if adx14 is not None:
        bits.append("ADX14 %.1f" % adx14)
    bits.append("swing structure: %s" % swing_label)
    rp20 = desc["range_position_20d"]
    if rp20 and rp20.get("position_pct") is not None:
        bits.append("last close sits %.0f%% up the 20-day range "
                    "(Rs %.2f-%.2f)" % (rp20["position_pct"], rp20["low"],
                                        rp20["high"]))
    if vwap_last is not None:
        bits.append("price %+.2f%% vs latest daily VWAP Rs %.2f"
                    % (_pct(last_close, vwap_last), vwap_last))
    if pivots:
        bits.append("previous-day pivots P Rs %.2f / R1 Rs %.2f / S1 Rs %.2f"
                    % (pivots["pivot"], pivots["r1"], pivots["s1"]))
    clim = desc["volume_climaxes_last_60d"]
    if clim:
        bits.append("%d volume climax(es) (>2x 20d avg) in the last 60d, "
                    "latest %s (%.2fx)" % (len(clim), clim[-1]["date"],
                                           clim[-1]["multiple_of_20d_avg"]))
    fb = desc["failed_breakouts_last_90d"]
    if fb:
        kinds = {}
        for f in fb:
            kinds[f["kind"]] = kinds.get(f["kind"], 0) + 1
        bits.append("%d failed 20d breakout(s) in the last 90d (%s)"
                    % (len(fb), ", ".join("%d %s" % (v, k.replace("_", " "))
                                          for k, v in kinds.items())))
    desc["summary"] = ("[computed, not seen] " + "; ".join(bits) + ".")
    return desc


def describe_chart(image_path_or_bars, symbol=None, source="auto",
                   render=True, out_dir="charts", window=120):
    """Describe a chart — the vision-consumer interface.

    ``image_path_or_bars`` is either a path to a chart PNG (str/Path)
    or a list of OHLCV bars. ``source``:
      * ``"computed"`` — structured description computed from real
        bars (the path that actually runs today). When given bars it
        is computed directly; when given an image path it cannot
        recover the bars from the picture, so it returns
        ``status: "unavailable"`` and says so.
      * ``"vision"`` — describe the image with a vision LLM.
        NOT YET CONNECTED (see describe_chart_vision): returns
        ``{"source": "vision", "status": "not_connected", ...}`` and
        never a fabricated description.
      * ``"auto"`` (default) — vision when a provider is registered,
        otherwise the computed description, with the source recorded
        honestly in the returned dict.

    Returns a dict that always carries ``source`` and ``status`` so a
    caller can never mistake a computed description for a seen one.
    """
    if source not in ("auto", "computed", "vision"):
        raise ValueError("describe_chart: source must be 'auto', "
                         "'computed' or 'vision', got %r" % source)

    if source == "vision":
        if isinstance(image_path_or_bars, (list, tuple)):
            return {"source": "vision", "status": "not_connected",
                    "description": None,
                    "detail": "Vision needs a chart image path, not bars, "
                              "and no vision model is connected. Pass a PNG "
                              "path once a provider is registered; until "
                              "then use source='computed'."}
        try:
            text = describe_chart_vision(str(image_path_or_bars))
        except VisionNotConnected as exc:
            return {"source": "vision", "status": "not_connected",
                    "description": None, "detail": str(exc)}
        return {"source": "vision", "status": "ok", "description": text,
                "image_path": str(image_path_or_bars)}

    # computed / auto-without-vision
    if isinstance(image_path_or_bars, (list, tuple)):
        bars = list(image_path_or_bars)
        sym = symbol or "UNKNOWN"
        chart_path = None
        render_error = None
        if render:
            chart_path, render_error = render_chart_safe(
                sym, bars, out_dir=out_dir, window=window)
        desc = compute_chart_description(sym, bars, chart_path=chart_path)
        desc["status"] = "ok"
        if render_error:
            desc["render_error"] = render_error
        if source == "auto" and not _VISION_PROVIDERS:
            desc["vision_note"] = ("vision path not connected — no vision "
                                   "model confirmed; this description is "
                                   "computed, not seen")
        return desc

    # An image path with source computed/auto: bars cannot be recovered
    # from a picture, so say so instead of inventing numbers.
    return {"source": "computed", "status": "unavailable",
            "description": None, "image_path": str(image_path_or_bars),
            "detail": "A computed description needs the underlying bars, "
                      "not just the PNG — bars cannot be recovered from "
                      "the image. Pass the bar list, or use "
                      "source='vision' once a vision model is connected."}


# ---------------------------------------------------------------- (3) journal

def attach_chart_description(symbol, bars=None, image_path=None,
                             db_path=None, render=True, out_dir="charts",
                             window=120):
    """Render the chart, compute its description, log it to the journal.

    Fetches daily bars via market.get_daily when ``bars`` is not given.
    The journal entry (kind ``"review"``, the kind debate.py uses for
    its transcripts) carries the ``[computed, not seen]`` summary plus
    the chart path, so the debate can cite it. Returns the description
    dict with ``journal_entry_id`` (None when journaling failed —
    journaling never raises here).

    This is the helper analysts/debate call to attach a chart
    description to a symbol's analysis.
    """
    if bars is None:
        import market
        bars = market.get_daily(symbol, "1y")
    if image_path is not None:
        desc = compute_chart_description(symbol, bars,
                                         chart_path=image_path)
        desc["status"] = "ok"
    else:
        desc = describe_chart(bars, symbol=symbol, source="computed",
                              render=render, out_dir=out_dir, window=window)
    desc["journal_entry_id"] = None
    try:
        import journal
        text_lines = [
            "Chart description for %s (%s) — %s"
            % (symbol, desc.get("last_date"), desc["summary"]),
            "chart: %s" % (desc.get("chart_image") or
                           image_path or "(not rendered)"),
            "source: computed (not seen) — numbers from %d daily bars, "
            "no vision model involved" % desc.get("bars", 0),
        ]
        desc["journal_entry_id"] = journal.log(
            "review", symbol, "\n".join(text_lines), db_path=db_path)
    except Exception:
        pass  # journaling is best-effort, like debate.py's transcript log
    return desc


def debate_facts(description):
    """The chart description as debate-style {"text", "value"} facts.

    Same shape as debate._collect_facts produces, so a future
    debate.py integration can cite chart evidence without changing
    this module. Every fact embeds a concrete computed number; a
    description with no usable numbers yields an empty list rather
    than invented facts.
    """
    if not isinstance(description, dict) or \
            description.get("source") != "computed":
        return []
    facts = []
    sym = description.get("symbol")
    trend = description.get("trend") or {}
    if trend.get("ema20") is not None and trend.get("ema50") is not None:
        side = "above" if trend["ema20"] > trend["ema50"] else "below"
        facts.append({"text": "chart (computed, not seen): EMA20 Rs %.2f "
                              "%s EMA50 Rs %.2f"
                              % (trend["ema20"], side, trend["ema50"]),
                      "value": trend["ema20"], "side_hint": side})
    rp = description.get("range_position_20d") or {}
    if rp.get("position_pct") is not None:
        facts.append({"text": "chart (computed, not seen): last close sits "
                              "%.0f%% up the 20-day range (Rs %.2f-%.2f)"
                              % (rp["position_pct"], rp["low"], rp["high"]),
                      "value": rp["position_pct"]})
    vwap = description.get("vwap") or {}
    if vwap.get("price_vs_vwap_pct") is not None:
        facts.append({"text": "chart (computed, not seen): price is %+.2f%% "
                              "vs the latest daily VWAP Rs %.2f"
                              % (vwap["price_vs_vwap_pct"],
                                 vwap["latest_daily_vwap"]),
                      "value": vwap["price_vs_vwap_pct"]})
    swings = description.get("swings") or {}
    last_high = swings.get("last_swing_high")
    last_low = swings.get("last_swing_low")
    if last_high:
        facts.append({"text": "chart (computed, not seen): last swing high "
                              "Rs %.2f on %s"
                              % (last_high["price"], last_high["date"]),
                      "value": last_high["price"]})
    if last_low:
        facts.append({"text": "chart (computed, not seen): last swing low "
                              "Rs %.2f on %s"
                              % (last_low["price"], last_low["date"]),
                      "value": last_low["price"]})
    fb = description.get("failed_breakouts_last_90d") or []
    if fb:
        facts.append({"text": "chart (computed, not seen): %d failed 20-day "
                              "breakout(s) in the last 90 days, latest %s"
                              % (len(fb), fb[-1]["date"]),
                      "value": len(fb)})
    clim = description.get("volume_climaxes_last_60d") or []
    if clim:
        facts.append({"text": "chart (computed, not seen): %d volume "
                              "climax(es) (>2x 20d avg) in the last 60 days, "
                              "latest %s (%.2fx)"
                              % (len(clim), clim[-1]["date"],
                                 clim[-1]["multiple_of_20d_avg"]),
                      "value": len(clim)})
    return facts


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = __import__("argparse").ArgumentParser(
        description="Render a chart PNG and print its computed description "
                    "(computed, not seen). PAPER TRADING ONLY.")
    ap.add_argument("--symbol", default="TCS.NS")
    ap.add_argument("--symbols", default=None,
                    help="comma-separated symbols (overrides --symbol)")
    ap.add_argument("--out", default="charts",
                    help="directory for rendered PNGs (default charts/)")
    ap.add_argument("--no-render", action="store_true",
                    help="skip PNG rendering (computed description only)")
    ap.add_argument("--no-journal", action="store_true",
                    help="do not write the description to the journal")
    ap.add_argument("--source", default="computed",
                    choices=["computed", "vision"],
                    help="vision shows the not-connected status (default: computed)")
    ap.add_argument("--db", default=None, help="Path to agent.db")
    args = ap.parse_args(argv)

    symbols = ([s.strip().upper() for s in args.symbols.split(",") if s.strip()]
               if args.symbols else [args.symbol.upper()])
    import market
    rc = 0
    for symbol in symbols:
        if args.source == "vision":
            result = describe_chart("charts/%s.png" % symbol, symbol=symbol,
                                    source="vision")
            print(json.dumps(result, indent=2, default=str))
            continue
        try:
            bars = market.get_daily(symbol, "1y")
        except Exception as exc:
            print("%s: bars unavailable — %s" % (symbol, exc))
            rc = 1
            continue
        if args.no_journal:
            desc = describe_chart(bars, symbol=symbol, source="computed",
                                  render=not args.no_render, out_dir=args.out)
        else:
            desc = attach_chart_description(
                symbol, bars=bars, render=not args.no_render,
                out_dir=args.out, db_path=args.db)
        print(json.dumps(desc, indent=2, default=str))
    return rc


if __name__ == "__main__":
    sys.exit(main())

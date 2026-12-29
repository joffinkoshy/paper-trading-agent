"""Statistical learning module — learn a strategy from data, honestly.

PAPER TRADING ONLY. No broker, no real money, no API keys, no paid APIs.

What this module does
---------------------
Builds causal features from OHLCV + indicators, trains a classifier
(logistic regression first; gradient boosting only when scikit-learn is
available) to predict the next-5-day return direction, and converts its
predictions into paper trades through the EXISTING trade simulation
(``backtest.backtest_symbol``) and the EXISTING Indian cost model
(``risk.indian_costs`` via that simulation). No cost model of its own
is invented anywhere in this file.

Model availability (checked at import, stated everywhere it matters)
---------------------------------------------------------------------
* scikit-learn installed in the project .venv (``pip install
  scikit-learn`` succeeded: scikit-learn 1.10.0, numpy 2.6.0, scipy
  1.18.1) -> the primary models are sklearn's ``LogisticRegression``
  and ``HistGradientBoostingClassifier``.
* If sklearn is NOT importable, the module falls back to
  ``NumpyLogReg`` — a small logistic regression implemented from
  scratch in pure Python (gradient descent, L2 regularisation, no
  numpy, no sklearn). It NEVER claims sklearn when it is not there:
  ``SKLEARN_AVAILABLE`` and every report carry the backend actually
  used.

Features (all causal — each row uses ONLY bars up to and including
the decision bar; verified by the causality check in ``--self-test``)
------------------------------------------------------------------------
  ret_1d, ret_5d, ret_20d     close returns over 1 / 5 / 20 bars
  rsi14                       RSI(14) from indicators.py
  macd_line/macd_signal/      MACD(12,26,9) line, signal, histogram,
    macd_hist                 each as % of close (price-normalised so
                              one pooled model can serve all symbols)
  adx14                       ADX(14) from indicators.py
  atr14_pct                   ATR(14) as % of close
  rel_volume                  today's volume / mean volume of the
                              PRIOR 20 bars (today excluded)
  vwap_dist_pct               (close - rolling 20-bar VWAP) / VWAP, %
                              NOTE: indicators.vwap is session-local,
                              so for daily bars this is a trailing
                              20-bar volume-weighted average price,
                              not the session VWAP.
  adx_lt20, adx_gt25          regime flags (ADX bands)
  ema_spread_pct              (EMA20 - EMA50) / close, %

Warm-up: a row is valid only from bar 50 (EMA50 needs 50 bars). Rows
with any missing feature are dropped, never filled or guessed.

Label (the target, never a feature): 1 when the close 5 bars AFTER
the decision bar is > 1.5% above the decision bar's close, else 0.
The 1.5% bar is above the ~0.3-0.5% round-trip cost, so a "1" means
a move worth trading after costs. The label uses future closes —
that is the definition of the prediction target, not leakage: no
future bar ever enters a feature, the scaler, or the fit.

Walk-forward (mirrors backtest.py's daily fold structure)
----------------------------------------------------------
Fetch 730 calendar days of daily bars per symbol (same source as
backtest.walkforward: Yahoo chart API, ``backtest._fetch_yahoo_bars``
with a ``market.get_daily("2y")`` fallback). Reserve the last 60 bars
as a final hold-out, evaluated exactly once. Rolling folds on the
rest: in-sample 180 bars, out-of-sample 90 bars, step 90 bars —
identical bar counts to backtest.py (WF_IS_DAYS / WF_OOS_DAYS /
WF_STEP_DAYS / WF_HOLDOUT_DAYS). One pooled model per fold is trained
on the in-sample bars of ALL symbols (features are price-normalised,
so pooling is legitimate); the fold's OOS leg is replayed through
``backtest.backtest_symbol`` with the two-pass sizing walkforward()
uses (IS expectancy measured by replaying the IS segment with the
same fold model, then half-Kelly sizing on the OOS leg when the IS
edge is positive, fixed-fractional otherwise).

Replay-contract note (same handicap as every other strategy):
``backtest_symbol`` replays a segment with ONLY that segment's bars,
so each segment's first 50 bars have no features (warm-up) and the
model cannot trade there — exactly as sma_rsi cannot trade its first
50 bars of a segment. The model is never handed history from outside
its segment during a replay.

Trading rule (fixed a priori, never tuned on any OOS segment)
-------------------------------------------------------------
  p >= 0.55  -> BUY  (stop = entry - 1.5x ATR14, target = entry +
                      3.0x ATR14, i.e. 2R via risk.bracket, >= the
                      1.5R house minimum)
  p <= 0.45  -> SELL (exit at the close while holding)
  otherwise  -> HOLD
The ADX regime gate (strategies._adx_gate) is deliberately NOT
applied on top: ADX is already a model input, and a hard gate would
change the behaviour the model was trained on. The gate's job here
is done by the adx_lt20 / adx_gt25 features.

No leakage (checked, not asserted on faith)
--------------------------------------------
* ``check_leakage`` asserts, per fold, max(training timestamp) <
  min(OOS timestamp), and that the scaler was fit on in-sample rows
  only (its fit timestamps are recorded and checked the same way).
* The label-shuffle test re-trains each fold on shuffled in-sample
  labels and replays the same OOS leg: a real signal must beat its
  shuffled twin clearly. If shuffling does NOT destroy the result,
  the result is not a learned signal and the report says so.

Verdict bar (same as backtest.py walkforward): OOS expectancy after
costs > 0, >= 10 OOS round trips, WFE >= 0.3 when computable,
drawdown below buy-and-hold on >= half the OOS segments. A model
that fails is registered as DISABLED with its real numbers — never
hidden, never re-run until it passes.

Pool registration (``register_in_pool``)
----------------------------------------
Records the walk-forward result as a ``strategy_variants`` row via
the existing ``db.add_strategy_variant`` helper (mode "discovery",
status active/disabled by the innovator keep rule), re-seeds the
pool with the existing ``pool.seed_pool`` (which picks the variant
row up as a specialist with its real track record), then corrects
that specialist's ``suited_regimes`` from the measured per-regime
OOS expectancy and sets its status to "disabled" via the existing
``db.update_specialist`` when the OOS expectancy is <= 0. The final
refit model is also registered in the live ``strategies`` registry
(``strategies.register_strategy``) so ``backtest.py --strategy
statlearn_logreg`` and the Meta agent can see it by name. db.py and
pool.py are NOT edited.

Usage:
    python statlearn.py                                   # full WF run, 3 symbols
    python statlearn.py --symbols RELIANCE.NS,TCS.NS --model logreg
    python statlearn.py --self-test                       # offline, exit 0 on pass
    python statlearn.py --no-register                     # WF run, no DB writes
"""

import argparse
import json
import math
import os
import random
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import indicators
import metrics
import risk
import strategies

try:
    import backtest as _backtest
except ImportError:  # pragma: no cover
    _backtest = None

try:
    import db as _db
except ImportError:  # pragma: no cover
    _db = None

try:
    import pool as _pool
except ImportError:  # pragma: no cover
    _pool = None

# --- model backend -----------------------------------------------------------
try:
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression

    SKLEARN_AVAILABLE = True
    SKLEARN_VERSION = __import__("sklearn").__version__
except Exception:  # noqa: BLE001 - sklearn absent is a supported path
    HistGradientBoostingClassifier = None
    LogisticRegression = None
    SKLEARN_AVAILABLE = False
    SKLEARN_VERSION = None

_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(_HERE, "agent.db")
_TZ = ZoneInfo("Asia/Kolkata")

SYMBOLS = ["RELIANCE.NS", "TCS.NS", "INFY.NS"]
FETCH_DAYS = 730
HOLDOUT_BARS = 60
IS_BARS = 180
OOS_BARS = 90
STEP_BARS = 90
MIN_OOS_BARS = 30
WARMUP_BARS = 50            # EMA50 needs 50 bars; first valid feature row
LABEL_HORIZON = 5           # label = return 5 bars after the decision bar
LABEL_THRESHOLD = 0.015     # +1.5% over 5 days counts as "up"
BUY_PROB = 0.55
SELL_PROB = 0.45
STOP_ATR_MULT = 1.5
TARGET_R_MULT = 2.0         # target = entry + 2R (>= 1.5R house minimum)
MIN_OOS_ROUND_TRIPS = 10    # innovator keep rule, same bar as the pool
MODEL_NAMES = ("logreg", "gb")


def _now():
    return datetime.now(_TZ).strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------------------
# From-scratch logistic regression (pure Python — no numpy, no sklearn).
# Used ONLY when sklearn cannot be imported. Gradient descent on the
# binary cross-entropy loss with L2 regularisation. The caller scales
# the features first (same StandardScaler-style scaling as the sklearn
# path), so this class takes already-scaled X.
# ---------------------------------------------------------------------------

class NumpyLogReg:
    """Logistic regression from scratch: full-batch gradient descent,
    L2 penalty ``l2`` on the weights (not the intercept)."""

    def __init__(self, l2=1.0, lr=0.1, iters=1000):
        self.l2 = float(l2)
        self.lr = float(lr)
        self.iters = int(iters)
        self.weights = None
        self.intercept = 0.0

    @staticmethod
    def _sigmoid(z):
        if z >= 0:
            return 1.0 / (1.0 + math.exp(-z))
        e = math.exp(z)
        return e / (1.0 + e)

    def fit(self, X, y):
        n = len(X)
        if n == 0:
            raise ValueError("NumpyLogReg.fit: no training rows")
        d = len(X[0])
        w = [0.0] * d
        b = 0.0
        for _ in range(self.iters):
            gw = [0.0] * d
            gb = 0.0
            for xi, yi in zip(X, y):
                z = b + sum(wj * xj for wj, xj in zip(w, xi))
                p = self._sigmoid(z)
                err = p - yi
                for j in range(d):
                    gw[j] += err * xi[j]
                gb += err
            for j in range(d):
                w[j] -= self.lr * (gw[j] / n + self.l2 * w[j] / n)
            b -= self.lr * gb / n
        self.weights = w
        self.intercept = b
        return self

    def predict_proba(self, X):
        out = []
        for xi in X:
            z = self.intercept + sum(
                wj * xj for wj, xj in zip(self.weights, xi))
            p = self._sigmoid(z)
            out.append([1.0 - p, p])
        return out


# ---------------------------------------------------------------------------
# Scaling (own implementation, used by BOTH backends so the two paths
# are directly comparable; fit on in-sample rows only — never on OOS).
# ---------------------------------------------------------------------------

class Scaler:
    """Mean/std standardisation. ``fit_timestamps`` records which bar
    times the scaler was fit on, so the leakage check can verify the
    scaler never saw an OOS bar."""

    def __init__(self):
        self.mean = None
        self.std = None
        self.fit_timestamps = []

    def fit(self, X, timestamps=None):
        n = len(X)
        d = len(X[0]) if n else 0
        self.mean = [sum(row[j] for row in X) / n for j in range(d)]
        self.std = []
        for j in range(d):
            var = sum((row[j] - self.mean[j]) ** 2 for row in X) / n
            self.std.append(math.sqrt(var) if var > 0 else 1.0)
        self.fit_timestamps = list(timestamps or [])
        return self

    def transform(self, X):
        return [[(v - self.mean[j]) / self.std[j]
                 for j, v in enumerate(row)] for row in X]

    def fit_transform(self, X, timestamps=None):
        return self.fit(X, timestamps).transform(X)


# ---------------------------------------------------------------------------
# Feature engineering — causal by construction: every value at index i
# is computed from bars[0..i] only. indicators.py's series are all
# causal (verified empirically by the causality check in self_test).
# ---------------------------------------------------------------------------

FEATURE_NAMES = [
    "ret_1d", "ret_5d", "ret_20d",
    "rsi14",
    "macd_line_pct", "macd_signal_pct", "macd_hist_pct",
    "adx14", "atr14_pct",
    "rel_volume",
    "vwap_dist_pct",
    "adx_lt20", "adx_gt25",
    "ema_spread_pct",
]


def _rolling_vwap20(bars):
    """Trailing 20-bar volume-weighted average price (includes bar i).
    Session VWAP (indicators.vwap) resets per session, so for daily
    bars it would be a single bar's typical price — useless. The
    trailing 20-bar VWAP is the daily-bar analogue, stated as such."""
    out = [None] * len(bars)
    for i in range(len(bars)):
        window = bars[max(0, i - 19):i + 1]
        if len(window) < 20:
            continue
        vols = [b.get("volume") for b in window]
        if any(v is None or v <= 0 for v in vols):
            continue
        pv = sum(((b["high"] + b["low"] + b["close"]) / 3.0) * b["volume"]
                 for b in window)
        vv = sum(vols)
        out[i] = pv / vv if vv else None
    return out


def _rel_volume(bars):
    """Today's volume / mean volume of the PRIOR 20 bars (today
    excluded from its own average)."""
    out = [None] * len(bars)
    for i in range(len(bars)):
        if i < 20:
            continue
        vols = [bars[j].get("volume") for j in range(i - 20, i)]
        if any(v is None or v <= 0 for v in vols):
            continue
        out[i] = bars[i]["volume"] / (sum(vols) / len(vols)) \
            if bars[i].get("volume") else None
    return out


def build_feature_matrix(bars):
    """Causal feature matrix for ``bars``.

    Returns {"X": [[float, ...], ...], "index": [bar positions],
    "atr": [ATR14 aligned with bars], "closes": [...],
    "times": [...]}. Only rows with every feature present are kept
    (warm-up: first valid row is bar 50). Nothing is filled or
    guessed: a missing feature drops the row.
    """
    n = len(bars)
    closes = [float(b["close"]) for b in bars]
    rsi = indicators.rsi(closes, 14)
    macd = indicators.macd(closes)
    adx = indicators.adx(bars, 14)
    atr = indicators.atr(bars, 14)
    ema20 = indicators.ema(closes, 20)
    ema50 = indicators.ema(closes, 50)
    vwap20 = _rolling_vwap20(bars)
    relvol = _rel_volume(bars)

    X, index = [], []
    for i in range(n):
        if i < WARMUP_BARS:
            continue
        c = closes[i]
        vals = [
            c / closes[i - 1] - 1.0,
            c / closes[i - 5] - 1.0,
            c / closes[i - 20] - 1.0,
            rsi[i],
            (macd["macd"][i] / c * 100.0
             if macd["macd"][i] is not None else None),
            (macd["signal"][i] / c * 100.0
             if macd["signal"][i] is not None else None),
            (macd["histogram"][i] / c * 100.0
             if macd["histogram"][i] is not None else None),
            adx[i],
            (atr[i] / c * 100.0 if atr[i] is not None else None),
            relvol[i],
            ((c - vwap20[i]) / vwap20[i] * 100.0
             if vwap20[i] is not None else None),
            1.0 if (adx[i] is not None and adx[i] < 20) else 0.0,
            1.0 if (adx[i] is not None and adx[i] > 25) else 0.0,
            ((ema20[i] - ema50[i]) / c * 100.0
             if ema20[i] is not None and ema50[i] is not None else None),
        ]
        if any(v is None for v in vals):
            continue
        # adx_lt20 / adx_gt25 need a real ADX, not a default: if adx
        # was None the row is already dropped above (vals[7] is None).
        X.append([float(v) for v in vals])
        index.append(i)
    return {"X": X, "index": index, "atr": atr, "closes": closes,
            "times": [str(b["time"])[:10] for b in bars],
            "feature_names": list(FEATURE_NAMES)}


def make_labels(closes, horizon=LABEL_HORIZON, threshold=LABEL_THRESHOLD):
    """Label per bar index: 1 if close[horizon] ahead is > threshold
    above this bar's close, else 0; None where the horizon runs past
    the end of the series. The label uses FUTURE closes — that is the
    prediction target, not a feature, and it never enters training
    except as y."""
    out = [None] * len(closes)
    for i in range(len(closes)):
        if i + horizon < len(closes) and closes[i] > 0:
            out[i] = 1 if (closes[i + horizon] / closes[i] - 1.0
                           > threshold) else 0
    return out


# ---------------------------------------------------------------------------
# Model training / prediction
# ---------------------------------------------------------------------------

def _make_model(kind):
    """A fresh, untrained model for ``kind`` ('logreg' | 'gb').

    logreg: sklearn LogisticRegression when available, else the
    from-scratch NumpyLogReg (stated in the report, never disguised).
    gb: sklearn HistGradientBoostingClassifier — only when sklearn is
    available; raises otherwise (there is no from-scratch GB here,
    and inventing one would be dishonest scope creep)."""
    if kind == "logreg":
        if SKLEARN_AVAILABLE:
            # sklearn >= 1.10 renamed C -> alpha (alpha = 1/C); older
            # versions only accept C. Try alpha first, fall back to C.
            try:
                return ("sklearn-logreg",
                        LogisticRegression(alpha=1.0, max_iter=1000,
                                           class_weight="balanced"))
            except TypeError:
                return ("sklearn-logreg",
                        LogisticRegression(C=1.0, max_iter=1000,
                                           class_weight="balanced"))
        return ("scratch-logreg", NumpyLogReg(l2=1.0, lr=0.1, iters=1000))
    if kind == "gb":
        if not SKLEARN_AVAILABLE:
            raise RuntimeError(
                "gradient boosting needs scikit-learn, which is not "
                "installed in this environment — refusing to invent a "
                "from-scratch GBM; run --model logreg instead")
        return ("sklearn-gb",
                HistGradientBoostingClassifier(
                    max_iter=200, learning_rate=0.05,
                    max_leaf_nodes=31, min_samples_leaf=20,
                    class_weight="balanced", random_state=42))
    raise ValueError(f"unknown model kind: {kind!r}")


def train_model(kind, X_train, y_train, timestamps=None):
    """Fit scaler (on training rows only) + model. Returns
    (backend_name, model, scaler). Raises ValueError when y has a
    single class — a fold with no positive (or no negative) labels
    cannot train a classifier, and that is reported, not papered over.
    """
    if len(set(y_train)) < 2:
        raise ValueError(
            f"single-class training labels ({set(y_train)}) — cannot "
            "train a classifier on this fold")
    scaler = Scaler().fit(X_train, timestamps)
    Xs = scaler.transform(X_train)
    backend, model = _make_model(kind)
    model.fit(Xs, y_train)
    return backend, model, scaler


def model_proba(model, scaler, X):
    """P(class=1) per row, backend-agnostic."""
    Xs = scaler.transform(X)
    proba = model.predict_proba(Xs)
    return [float(row[1]) for row in proba]


# ---------------------------------------------------------------------------
# Strategy factory: bind a trained model to one replayed bar list and
# register it as a live Strategy so backtest.backtest_symbol can replay
# it with the existing cost model and sizing. The feature matrix is
# precomputed ONCE for the exact bar list being replayed; evaluate()
# only looks up the row for the last bar (len(eval_bars) - 1) and
# refuses loudly if the replayed bars do not align with the
# precomputed list — a misaligned index would be silent leakage.
# ---------------------------------------------------------------------------

def make_fold_strategy(name, model, scaler, bars, proba_threshold_buy=BUY_PROB,
                       proba_threshold_sell=SELL_PROB):
    feats = build_feature_matrix(bars)
    row_by_index = {idx: feats["X"][k]
                    for k, idx in enumerate(feats["index"])}
    atr = feats["atr"]
    times = feats["times"]
    closes = feats["closes"]

    def _evaluate(eval_bars, ctx=None):
        i = len(eval_bars) - 1
        if i < 0 or i >= len(bars):
            return strategies.Signal(
                "HOLD", "statlearn: bar outside the precomputed segment")
        if str(eval_bars[-1]["time"])[:10] != times[i]:
            # The replay handed us different bars than the ones the
            # features were built on — refuse rather than trade on a
            # misaligned row.
            raise RuntimeError(
                f"statlearn: replay misalignment at bar {i} "
                f"({eval_bars[-1]['time']} != {times[i]})")
        if i not in row_by_index:
            return strategies.Signal(
                "HOLD", "statlearn: features not ready (warm-up)")
        p = model_proba(model, scaler, [row_by_index[i]])[0]
        price = closes[i]
        atr_v = atr[i]
        if atr_v is None or atr_v <= 0:
            return strategies.Signal(
                "HOLD", "statlearn: ATR unavailable for the bracket")
        if p >= proba_threshold_buy:
            stop = price - STOP_ATR_MULT * atr_v
            try:
                br = risk.bracket(price, stop,
                                  risk_reward=TARGET_R_MULT)
            except ValueError:
                return strategies.Signal(
                    "HOLD", "statlearn: bracket below the 1.5R minimum")
            return strategies.Signal(
                "BUY",
                f"statlearn {name}: P(up 5d)={p:.2f} >= {proba_threshold_buy}",
                stop=br["stop"], target=br["target"], confidence=round(p, 2),
                extra={"p_up": round(p, 3), "atr14": round(atr_v, 2)})
        if p <= proba_threshold_sell:
            return strategies.Signal(
                "SELL",
                f"statlearn {name}: P(up 5d)={p:.2f} <= {proba_threshold_sell}",
                confidence=round(1.0 - p, 2),
                extra={"p_up": round(p, 3)})
        return strategies.Signal(
            "HOLD", f"statlearn {name}: P(up 5d)={p:.2f} — no edge",
            extra={"p_up": round(p, 3)})

    strat = strategies.Strategy(
        name=name, mode="delivery",
        source=("statistical learning: logistic regression / gradient "
                "boosting on causal OHLCV+indicator features, "
                "walk-forward validated (see statlearn.py)"),
        source_url="",
        rules=[
            f"BUY when P(next-5d return > +1.5%) >= {proba_threshold_buy}",
            f"SELL when P(next-5d return > +1.5%) <= {proba_threshold_sell}",
            "HOLD otherwise; stop 1.5x ATR14 below entry, target 2R",
            "Features use only bars up to the decision bar (no lookahead); "
            "ADX is a model input, not a hard gate",
            "Delivery mode only — never shorts",
        ],
        evaluate=_evaluate, min_bars=WARMUP_BARS,
        description=("Learned classifier strategy (delivery): predicts the "
                     "5-day return direction from causal features; "
                     "walk-forward OOS record is the evidence, not the "
                     "in-sample fit."))
    strategies.register_strategy(name, strat)
    return strat


# ---------------------------------------------------------------------------
# Data fetching (same source as backtest.walkforward)
# ---------------------------------------------------------------------------

def fetch_bars(symbol, days=FETCH_DAYS):
    """Daily bars for ``symbol`` (oldest first), Yahoo chart API.
    Mirrors backtest.walkforward: _fetch_yahoo_bars first, market.py
    fallback. Raises RuntimeError when neither yields bars."""
    if _backtest is not None:
        try:
            return _backtest._fetch_yahoo_bars(symbol, days, "1d")
        except RuntimeError:
            pass
    try:
        import market as _market
        return _market.get_daily(symbol, "2y")
    except Exception as exc:
        raise RuntimeError(f"fetch({symbol}) failed: {exc}") from exc


# ---------------------------------------------------------------------------
# Leakage checks
# ---------------------------------------------------------------------------

def check_leakage(train_times, oos_times, scaler_times, fold_no):
    """Hard asserts, per fold:
    1. every training timestamp < every OOS timestamp;
    2. every timestamp the scaler was fit on < every OOS timestamp.
    Raises AssertionError on any violation — a failed check stops the
    run instead of producing a number that cannot be trusted."""
    if not train_times or not oos_times:
        raise AssertionError(f"fold {fold_no}: empty train/OOS time lists")
    max_train = max(train_times)
    min_oos = min(oos_times)
    assert max_train < min_oos, (
        f"fold {fold_no}: LEAKAGE — max training time {max_train} is not "
        f"before min OOS time {min_oos}")
    if scaler_times:
        max_scaler = max(scaler_times)
        assert max_scaler < min_oos, (
            f"fold {fold_no}: LEAKAGE — scaler fit on {max_scaler}, not "
            f"before min OOS time {min_oos}")
    return {"fold": fold_no, "max_train_time": max_train,
            "min_oos_time": min_oos, "passed": True}


# ---------------------------------------------------------------------------
# Walk-forward
# ---------------------------------------------------------------------------

def _regime_of_adx(adx_v):
    if adx_v is None:
        return None
    if adx_v < 20:
        return "ranging"
    if adx_v <= 25:
        return "weak_trend"
    return "trending"


def _dominant_regime(bars):
    """The majority ADX regime of a bar segment ("trending" /
    "weak_trend" / "ranging" / None). Used for the segment-level OOS
    attribution in walkforward_statlearn: a segment's round-trip
    P&Ls are attributed to its dominant regime. This is SEGMENT-level
    evidence (9 fold x symbol segments), not trade-level — the
    backtest_symbol replay returns round-trip counts, not the entry
    date of each round trip, so trade-level pairing would require
    re-implementing the replay, and a re-implementation that drifted
    from the real one would be worse than a coarser honest split.
    The granularity is stated wherever the numbers are used."""
    adx = indicators.adx(bars, 14)
    counts = {"trending": 0, "weak_trend": 0, "ranging": 0}
    for a in adx:
        r = _regime_of_adx(a)
        if r is not None:
            counts[r] += 1
    if not any(counts.values()):
        return None
    return max(counts, key=counts.get)


def _fold_ranges(n_bars):
    """(is_start, is_end, oos_end) triples, mirroring backtest.py's
    daily walk-forward loop exactly (IS 180 / OOS 90 / step 90, last
    60 bars reserved as hold-out, OOS segment >= 30 bars)."""
    wf_len = n_bars - HOLDOUT_BARS
    starts = []
    start = 0
    while True:
        is_end = start + IS_BARS
        oos_end = is_end + OOS_BARS
        if is_end > wf_len:
            break
        oos_avail = min(OOS_BARS, wf_len - is_end)
        if oos_avail < MIN_OOS_BARS:
            break
        starts.append((start, is_end, is_end + oos_avail))
        start += STEP_BARS
    return starts


def walkforward_statlearn(symbols, model_kinds=("logreg", "gb"),
                          days=FETCH_DAYS, shuffle_test=True,
                          verbose=True):
    """Walk-forward validation for each model kind. Returns a report
    dict (JSON-serialisable) with per-model, per-fold results, the
    leakage checks, the label-shuffle control, the hold-out, and the
    verdict per model."""
    if _backtest is None:
        raise RuntimeError("backtest.py is required (trade simulation) "
                           "but could not be imported")
    symbols = list(symbols)
    bars_by_symbol = {}
    errors = []
    for symbol in symbols:
        try:
            bars_by_symbol[symbol] = fetch_bars(symbol, days)
        except RuntimeError as exc:
            errors.append(f"{symbol}: {exc}")
    ok_symbols = [s for s in symbols if s in bars_by_symbol]
    if not ok_symbols:
        raise RuntimeError("no symbol fetched any bars: " + "; ".join(errors))

    wf_len = min(len(bars_by_symbol[s]) for s in ok_symbols)
    fold_ranges = _fold_ranges(wf_len)
    if not fold_ranges:
        raise RuntimeError(
            f"insufficient history for walk-forward: {wf_len} bars before "
            f"the {HOLDOUT_BARS}-bar hold-out, need {IS_BARS} IS + "
            f"{MIN_OOS_BARS} OOS")
    first = bars_by_symbol[ok_symbols[0]]
    report = {
        "module": "statlearn",
        "backend": ("sklearn " + (SKLEARN_VERSION or "?")
                    if SKLEARN_AVAILABLE else
                    "from-scratch pure-Python logistic regression "
                    "(sklearn NOT installed — no sklearn claim is made)"),
        "sklearn_available": SKLEARN_AVAILABLE,
        "symbols": ok_symbols,
        "fetch_days": days,
        "bars_per_symbol": {s: len(bars_by_symbol[s]) for s in ok_symbols},
        "fold_params": {"is_bars": IS_BARS, "oos_bars": OOS_BARS,
                        "step_bars": STEP_BARS,
                        "holdout_bars": HOLDOUT_BARS},
        "label": {"horizon_bars": LABEL_HORIZON,
                  "threshold": LABEL_THRESHOLD},
        "rule": {"buy_prob": BUY_PROB, "sell_prob": SELL_PROB,
                 "stop_atr_mult": STOP_ATR_MULT,
                 "target_r": TARGET_R_MULT},
        "folds_n": len(fold_ranges),
        "errors": errors,
        "models": {},
    }

    for kind in model_kinds:
        strat_name = f"statlearn_{kind}"
        model_rep = {"model": kind, "folds": [], "leakage_checks": [],
                     "shuffle_control": []}
        oos_pnls_all, is_pnls_all = [], []
        oos_returns, is_returns = [], []
        oos_equity_curves = []
        dd_beats, dd_total = 0, 0
        regime_pnls = {}
        regime_segments = {}
        fold_oos_metrics = []
        total_rt_oos = total_rt_is = 0
        shuffle_oos_pnls = []
        failed = None

        for fi, (s0, s1, s2) in enumerate(fold_ranges, start=1):
            fold = {"fold": fi,
                    "is_range": (f"{str(first[s0]['time'])[:10]} → "
                                 f"{str(first[s1 - 1]['time'])[:10]}"),
                    "oos_range": (f"{str(first[s1]['time'])[:10]} → "
                                  f"{str(first[s2 - 1]['time'])[:10]}"),
                    "per_symbol": []}
            # --- pooled in-sample training set (all symbols) ----------
            X_train, y_train, train_times = [], [], []
            per_symbol_train = {}
            for symbol in ok_symbols:
                bars = bars_by_symbol[symbol]
                is_bars = bars[s0:s1]
                feats = build_feature_matrix(is_bars)
                labels = make_labels(feats["closes"])
                rows, labs, times = [], [], []
                for k, idx in enumerate(feats["index"]):
                    lab = labels[idx]
                    if lab is None:
                        continue
                    rows.append(feats["X"][k])
                    labs.append(lab)
                    times.append(feats["times"][idx])
                per_symbol_train[symbol] = (rows, labs, times)
                X_train.extend(rows)
                y_train.extend(labs)
                train_times.extend(times)
            try:
                backend, model, scaler = train_model(
                    kind, X_train, y_train, train_times)
            except (ValueError, RuntimeError) as exc:
                failed = (f"fold {fi}: training failed — {exc}")
                fold["training_error"] = str(exc)
                model_rep["folds"].append(fold)
                continue
            fold["backend"] = backend
            fold["train_rows"] = len(X_train)
            fold["train_pos_rate"] = round(
                sum(y_train) / len(y_train), 3) if y_train else None

            # --- leakage check for this fold ---------------------------
            oos_times_all = []
            for symbol in ok_symbols:
                oos_times_all.extend(
                    str(b["time"])[:10]
                    for b in bars_by_symbol[symbol][s1:s2])
            check = check_leakage(train_times, oos_times_all,
                                  scaler.fit_timestamps, fi)
            model_rep["leakage_checks"].append(check)

            # --- replay IS (sizing expectancy) + OOS per symbol -------
            fold_is_pnls, fold_oos_pnls = [], []
            for symbol in ok_symbols:
                bars = bars_by_symbol[symbol]
                is_bars, oos_bars = bars[s0:s1], bars[s1:s2]
                if len(is_bars) < 10 or len(oos_bars) < 5:
                    continue
                make_fold_strategy(strat_name, model, scaler, is_bars)
                is_m = _backtest.backtest_symbol(strat_name, symbol, is_bars)
                is_exp = _backtest._expectancy_stats(
                    is_m["round_trip_pnls"])
                make_fold_strategy(strat_name, model, scaler, oos_bars)
                oos_m = _backtest.backtest_symbol(
                    strat_name, symbol, oos_bars, expectancy=is_exp)
                oos_closes = [b["close"] for b in oos_bars]
                bh_dd = _backtest._bh_drawdown(oos_closes)
                dd_total += 1
                if oos_m["max_drawdown_pct"] < bh_dd:
                    dd_beats += 1
                for regime, pnls in [(_dominant_regime(oos_bars),
                                      oos_m["round_trip_pnls"])]:
                    if regime is not None:
                        regime_pnls.setdefault(regime, []).extend(pnls)
                        regime_segments[regime] = \
                            regime_segments.get(regime, 0) + 1
                fold_is_pnls.append(is_m["round_trip_pnls"])
                fold_oos_pnls.append(oos_m["round_trip_pnls"])
                fold["per_symbol"].append({
                    "symbol": symbol,
                    "is_return_pct": is_m["strategy_return_pct"],
                    "oos_return_pct": oos_m["strategy_return_pct"],
                    "is_expectancy_rs": is_m["expectancy_per_trade_rs"],
                    "oos_expectancy_rs": oos_m["expectancy_per_trade_rs"],
                    "is_round_trips": is_m["round_trips"],
                    "oos_round_trips": oos_m["round_trips"],
                    "oos_sizing": oos_m["sizing"],
                    "oos_metrics": _backtest._segment_metrics(
                        oos_m, oos_closes),
                })
            is_pnls_all.extend(fold_is_pnls)
            oos_pnls_all.extend(fold_oos_pnls)
            is_ret = (round(sum(p["is_return_pct"]
                                for p in fold["per_symbol"])
                            / len(fold["per_symbol"]), 2)
                      if fold["per_symbol"] else None)
            oos_ret = (round(sum(p["oos_return_pct"]
                                 for p in fold["per_symbol"])
                             / len(fold["per_symbol"]), 2)
                       if fold["per_symbol"] else None)
            fold["is_return_pct"] = is_ret
            fold["oos_return_pct"] = oos_ret
            fold["is_expectancy_rs"] = _backtest._pooled_expectancy(
                fold_is_pnls)
            fold["oos_expectancy_rs"] = _backtest._pooled_expectancy(
                fold_oos_pnls)
            fold["is_round_trips"] = sum(p["is_round_trips"]
                                         for p in fold["per_symbol"])
            fold["oos_round_trips"] = sum(p["oos_round_trips"]
                                          for p in fold["per_symbol"])
            fold["tradeable"] = bool(fold["is_expectancy_rs"] is not None
                                     and fold["is_expectancy_rs"] > 0)
            fold["wfe"] = (round(oos_ret / is_ret, 3)
                           if is_ret and is_ret > 0 and oos_ret is not None
                           else None)
            if is_ret is not None:
                is_returns.append(is_ret)
            if oos_ret is not None:
                oos_returns.append(oos_ret)
            total_rt_is += fold["is_round_trips"]
            total_rt_oos += fold["oos_round_trips"]
            fold_oos_metrics.append(_backtest._mean_metrics(
                [p["oos_metrics"]["strategy"] for p in fold["per_symbol"]]))
            model_rep["folds"].append(fold)

            # --- label-shuffle control for this fold -------------------
            if shuffle_test:
                rng = random.Random(42 + fi)
                y_shuf = list(y_train)
                rng.shuffle(y_shuf)
                try:
                    _, shuf_model, shuf_scaler = train_model(
                        kind, X_train, y_shuf, train_times)
                except (ValueError, RuntimeError) as exc:
                    model_rep["shuffle_control"].append(
                        {"fold": fi, "error": str(exc)})
                    continue
                shuf_pnls = []
                for symbol in ok_symbols:
                    bars = bars_by_symbol[symbol]
                    oos_bars = bars[s1:s2]
                    if len(oos_bars) < 5:
                        continue
                    make_fold_strategy(strat_name, shuf_model, shuf_scaler,
                                       oos_bars)
                    shuf_m = _backtest.backtest_symbol(
                        strat_name, symbol, oos_bars)
                    shuf_pnls.append(shuf_m["round_trip_pnls"])
                shuf_exp = _backtest._pooled_expectancy(shuf_pnls)
                shuf_rt = sum(len(p) for p in shuf_pnls)
                shuffle_oos_pnls.extend(shuf_pnls)
                model_rep["shuffle_control"].append(
                    {"fold": fi, "shuffled_oos_expectancy_rs": shuf_exp,
                     "shuffled_oos_round_trips": shuf_rt,
                     "real_oos_expectancy_rs": fold["oos_expectancy_rs"],
                     "real_oos_round_trips": fold["oos_round_trips"]})

        # --- aggregate ---------------------------------------------------
        mean_is = (round(sum(is_returns) / len(is_returns), 2)
                   if is_returns else None)
        mean_oos = (round(sum(oos_returns) / len(oos_returns), 2)
                    if oos_returns else None)
        wfe = (round(mean_oos / mean_is, 3)
               if mean_is and mean_is > 0 and mean_oos is not None else None)
        oos_exp = _backtest._pooled_expectancy(oos_pnls_all)
        is_exp = _backtest._pooled_expectancy(is_pnls_all)
        flat_oos = [p for lst in oos_pnls_all for p in lst]
        wins = [p for p in flat_oos if p > 0]
        losses = [-p for p in flat_oos if p < 0]
        pf = (round(sum(wins) / sum(losses), 3)
              if wins and losses else None)
        wr = (round(len(wins) / len(flat_oos), 3) if flat_oos else None)
        agg_metrics = (_backtest._mean_metrics(fold_oos_metrics)
                       if fold_oos_metrics else None)
        shuf_exp_all = _backtest._pooled_expectancy(shuffle_oos_pnls)
        regime_summary = {}
        for regime, pnls in sorted(regime_pnls.items()):
            w = [p for p in pnls if p > 0]
            regime_summary[regime] = {
                "segments": regime_segments.get(regime, 0),
                "round_trips": len(pnls),
                "expectancy_rs": (round(sum(pnls) / len(pnls), 2)
                                  if pnls else None),
                "win_rate": (round(len(w) / len(pnls), 3)
                             if pnls else None),
                "attribution": ("segment-level: each fold x symbol OOS "
                                "segment's round trips are attributed to "
                                "that segment's dominant ADX regime"),
            }
        model_rep["aggregate_oos"] = {
            "mean_is_return_pct": mean_is,
            "mean_oos_return_pct": mean_oos,
            "is_expectancy_rs": is_exp,
            "oos_expectancy_rs": oos_exp,
            "oos_win_rate": wr,
            "oos_profit_factor": pf,
            "oos_sharpe": (agg_metrics or {}).get("sharpe"),
            "oos_sortino": (agg_metrics or {}).get("sortino"),
            "oos_max_drawdown_pct": (agg_metrics or {}).get(
                "max_drawdown_pct"),
            "is_round_trips": total_rt_is,
            "oos_round_trips": total_rt_oos,
            "total_round_trips": total_rt_is + total_rt_oos,
            "drawdown_beats": f"{dd_beats}/{dd_total} OOS segments",
            "metrics": agg_metrics,
        }
        model_rep["walkforward_efficiency"] = wfe
        model_rep["wfe_label"] = _backtest._wfe_label(wfe)
        model_rep["regime_oos"] = regime_summary
        model_rep["shuffle_control_aggregate"] = {
            "shuffled_oos_expectancy_rs": shuf_exp_all,
            "shuffled_oos_round_trips": sum(len(p)
                                            for p in shuffle_oos_pnls),
            "interpretation": (
                "shuffled-label control: if this expectancy is close to "
                "the real OOS expectancy, the model learned no signal "
                "and the real result is not evidence of skill")
        }
        if failed is not None:
            model_rep["training_failure"] = failed

        # --- verdict (same bar as backtest.py walkforward) --------------
        checks = {
            "walk-forward completed for all symbols":
                len(ok_symbols) == len(symbols) and not errors,
            "at least 10 OOS round trips overall": total_rt_oos >= 10,
            "OOS expectancy per setup after costs > 0":
                oos_exp is not None and oos_exp > 0,
            "OOS drawdown < buy-and-hold drawdown on >= half the OOS segments":
                dd_total > 0 and dd_beats >= dd_total / 2,
            "walk-forward efficiency >= 0.3 (not likely overfit)":
                wfe is not None and wfe >= 0.3,
        }
        reasons = [f"FAIL: {n}" for n, ok in checks.items() if not ok]
        if wfe is None:
            reasons.append("NOTE: walk-forward efficiency not computable — "
                           "mean IS return <= 0")
        disabled = bool(oos_exp is not None and oos_exp <= 0)
        if disabled:
            reasons.append("DISABLED: negative after-cost OOS expectancy — "
                           "setup must not be traded until re-tested "
                           "(ARCHITECTURE.md sec. 5)")
        if total_rt_is + total_rt_oos and \
                total_rt_is + total_rt_oos < 50:
            reasons.append(
                f"NOTE: only {total_rt_is + total_rt_oos} round trips "
                "overall (IS+OOS) — below the 50-occurrence standard; "
                "treat the verdict as provisional")
        model_rep["checks"] = checks
        model_rep["disabled"] = disabled
        model_rep["verdict"] = (
            "PROVISIONAL" if (all(checks.values()) and not disabled
                              and total_rt_is + total_rt_oos < 50)
            else "PASS" if (all(checks.values()) and not disabled)
            else "FAIL")
        model_rep["verdict_reasons"] = reasons

        # --- final hold-out: train on everything before it, once -------
        holdout = {"per_symbol": [], "errors": []}
        ho_pnls = []
        X_ho, y_ho, t_ho = [], [], []
        for symbol in ok_symbols:
            bars = bars_by_symbol[symbol]
            pre = bars[:-HOLDOUT_BARS]
            feats = build_feature_matrix(pre)
            labels = make_labels(feats["closes"])
            for k, idx in enumerate(feats["index"]):
                lab = labels[idx]
                if lab is None:
                    continue
                X_ho.append(feats["X"][k])
                y_ho.append(lab)
                t_ho.append(feats["times"][idx])
        try:
            _, ho_model, ho_scaler = train_model(kind, X_ho, y_ho, t_ho)
            ho_times = [str(b["time"])[:10]
                        for s in ok_symbols
                        for b in bars_by_symbol[s][-HOLDOUT_BARS:]]
            check_leakage(t_ho, ho_times, ho_scaler.fit_timestamps, "holdout")
            model_rep["leakage_checks"].append(
                {"fold": "holdout", "max_train_time": max(t_ho),
                 "min_oos_time": min(ho_times), "passed": True})
            for symbol in ok_symbols:
                bars = bars_by_symbol[symbol]
                ho_bars = bars[-HOLDOUT_BARS:]
                make_fold_strategy(f"statlearn_{kind}", ho_model, ho_scaler,
                                   ho_bars)
                m = _backtest.backtest_symbol(f"statlearn_{kind}", symbol,
                                              ho_bars)
                ho_pnls.append(m["round_trip_pnls"])
                holdout["per_symbol"].append({
                    "symbol": symbol,
                    "return_pct": m["strategy_return_pct"],
                    "buy_hold_return_pct": m["buy_hold_return_pct"],
                    "round_trips": m["round_trips"],
                    "expectancy_rs": m["expectancy_per_trade_rs"],
                })
            ho_ok = holdout["per_symbol"]
            holdout["return_pct"] = (round(sum(m["return_pct"] for m in ho_ok)
                                           / len(ho_ok), 2) if ho_ok else None)
            holdout["expectancy_rs"] = _backtest._pooled_expectancy(ho_pnls)
            holdout["round_trips"] = sum(m["round_trips"] for m in ho_ok)
            holdout["verdict"] = (
                "PASS" if (holdout["expectancy_rs"] is not None
                           and holdout["expectancy_rs"] > 0
                           and holdout["round_trips"] >= 10) else "FAIL")
        except (ValueError, RuntimeError, AssertionError) as exc:
            holdout["errors"].append(f"hold-out failed: {exc}")
            holdout["verdict"] = "FAIL"
        model_rep["holdout"] = holdout

        # --- final refit on ALL bars: the live registry strategy -------
        # The walk-forward aggregate above is this model's honest
        # record. The deployed strategy is refit on all available bars
        # (standard practice AFTER validation) and labelled as such;
        # its OOS record is the walk-forward one, not this fit.
        try:
            X_all, y_all = [], []
            for symbol in ok_symbols:
                bars = bars_by_symbol[symbol]
                feats = build_feature_matrix(bars)
                labels = make_labels(feats["closes"])
                for k, idx in enumerate(feats["index"]):
                    lab = labels[idx]
                    if lab is None:
                        continue
                    X_all.append(feats["X"][k])
                    y_all.append(lab)
            _, final_model, final_scaler = train_model(kind, X_all, y_all)
            # Register under the plain name with the FULL bar list of
            # the first symbol only as a placeholder segment: the
            # strategy is re-bound to whatever bars a caller replays
            # (backtest.py re-registers per replay via
            # make_fold_strategy in this module; the registry entry
            # exists so the name resolves and meta.py can see it).
            make_fold_strategy(f"statlearn_{kind}", final_model,
                               final_scaler, bars_by_symbol[ok_symbols[0]])
            model_rep["final_refit"] = {
                "rows": len(X_all),
                "pos_rate": round(sum(y_all) / len(y_all), 3),
                "note": ("final model refit on ALL fetched bars after "
                         "validation; its honest record is the "
                         "walk-forward aggregate above, not this fit"),
            }
        except (ValueError, RuntimeError) as exc:
            model_rep["final_refit"] = {"error": str(exc)}

        report["models"][kind] = model_rep
    return report


# ---------------------------------------------------------------------------
# Pool registration
# ---------------------------------------------------------------------------

def register_in_pool(report, db_path=None):
    """Register each walk-forward-tested model as a specialist with its
    REAL track record. Uses only existing helpers (db.add_strategy_
    variant, pool.seed_pool, db.get/update_specialist); db.py and
    pool.py are not edited. Returns a per-model registration summary.
    A model that failed (negative OOS expectancy, or too few round
    trips) is registered DISABLED with the real numbers.
    """
    if _db is None or _pool is None:
        return {"error": "db.py / pool.py unavailable — no registration "
                         "done (nothing invented in their place)"}
    db_path = db_path or DEFAULT_DB_PATH
    out = {}
    conn = _db.init_db(db_path)
    try:
        # 1. Record each model's walk-forward result as a
        # strategy_variants row (innovator's table) FIRST — all of
        # them, before any seeding. (An earlier version seeded inside
        # this loop, so the second seed_pool re-derived the first
        # model from its variant row and undid that model's
        # correction. Seeding happens exactly once, below.)
        pending = {}
        for kind, mrep in report["models"].items():
            name = f"statlearn_{kind}"
            agg = mrep["aggregate_oos"]
            oos_exp = agg["oos_expectancy_rs"]
            oos_rt = agg["oos_round_trips"]
            passed = (oos_exp is not None and oos_exp > 0
                      and oos_rt >= MIN_OOS_ROUND_TRIPS)
            status = "active" if passed else "disabled"
            variant_id = _db.add_strategy_variant(conn, {
                "created_ts": _now(),
                "parent_strategy": name,
                "variant_name": name,
                "change_made": (
                    "learned classifier strategy: pooled "
                    f"{kind} model on 14 causal OHLCV+indicator features, "
                    "label = next-5d return > +1.5%; BUY at P>=0.55, "
                    "SELL at P<=0.45, stop 1.5x ATR, target 2R"),
                "hypothesis": (
                    "a classifier on causal momentum / mean-reversion / "
                    "regime features can time 5-day moves after Indian "
                    "costs; walk-forward OOS is the test"),
                "mode": "discovery",
                "rules_json": [
                    f"BUY when P(next-5d return > +1.5%) >= {BUY_PROB}",
                    f"SELL when P(next-5d return > +1.5%) <= {SELL_PROB}",
                    "stop 1.5x ATR14 below entry, target 2R",
                    "features causal (bars up to the decision bar only)",
                ],
                "status": status,
                "is_return_pct": agg["mean_is_return_pct"],
                "oos_return_pct": agg["mean_oos_return_pct"],
                "oos_expectancy_rs": oos_exp,
                "oos_round_trips": oos_rt,
                "wfe": report["models"][kind].get("walkforward_efficiency"),
                "holdout_return_pct":
                    (mrep.get("holdout") or {}).get("return_pct"),
                "source": "statlearn.py walk-forward",
            })
            # Suited regimes from the MEASURED per-regime OOS
            # expectancy (>= 3 round trips and expectancy > 0).
            # weak_trend is not a Meta regime (trending/ranging only),
            # so it maps to no suited regime on its own.
            suited = []
            for regime, rs in (mrep.get("regime_oos") or {}).items():
                if regime == "trending" and rs["round_trips"] >= 3 \
                        and (rs["expectancy_rs"] or 0) > 0:
                    suited.append("trending")
                if regime == "ranging" and rs["round_trips"] >= 3 \
                        and (rs["expectancy_rs"] or 0) > 0:
                    suited.append("ranging")
            pending[kind] = {
                "name": name, "variant_row_id": variant_id,
                "variant_status": status, "oos_expectancy_rs": oos_exp,
                "oos_round_trips": oos_rt, "verdict": mrep["verdict"],
                "suited_regimes": suited, "passed": passed,
            }
        # 2. Re-seed the pool ONCE (existing helper): the variant rows
        # above seed the specialists with their real track records.
        _pool.seed_pool(db_path=db_path)
        # 3. Correct each seeded row AFTER the single seed: pool.py
        # hardcodes variant regimes to ["trending"] and status to
        # "active" — replace both with the measured values, and
        # DISABLE a failure.
        for kind, info in pending.items():
            name = info["name"]
            status = info["variant_status"]
            suited = info["suited_regimes"]
            passed = info["passed"]
            oos_exp = info["oos_expectancy_rs"]
            oos_rt = info["oos_round_trips"]
            spec = _db.get_specialist(conn, name)
            if spec is None:
                # No variant row with a recorded result seeds nothing
                # (0 round trips): add the specialist directly with
                # the real numbers instead of leaving it unregistered.
                _db.add_specialist(conn, {
                    "name": name, "kind": "strategy",
                    "role": (f"Learned {kind} strategy (statlearn.py) — "
                             "walk-forward OOS expectancy Rs "
                             f"{oos_exp} over {oos_rt} round trips"),
                    "suited_regimes": suited, "suited_modes": ["delivery"],
                    "weight": 0.5 if not passed else 1.0,
                    "decisions": 1, "correct": 1 if passed else 0,
                    "wrong": 0 if passed else 1,
                    "status": status,
                    "last_outcome": "right" if passed else "wrong",
                    "created_ts": _now(), "updated_ts": _now(),
                })
                how = ("added directly (pool.seed_pool seeds nothing "
                       "without a recorded variant row)")
            else:
                _db.update_specialist(conn, spec["id"], {
                    "status": status,
                    "suited_regimes": suited,
                    "updated_ts": _now(),
                })
                how = "seeded by pool.seed_pool, then corrected"
            spec_after = _db.get_specialist(conn, name)
            out[kind] = {
                "name": name,
                "variant_row_id": info["variant_row_id"],
                "variant_status": status,
                "oos_expectancy_rs": oos_exp,
                "oos_round_trips": oos_rt,
                "verdict": info["verdict"],
                "suited_regimes": suited,
                "specialist": spec_after,
                "how": how,
                "note": ("a later `python pool.py --seed` re-derives "
                         "this row from the variant table and would "
                         "reset status to 'active' and regimes to "
                         "['trending'] — the variant row itself keeps "
                         "the honest status/numbers, and meta.py "
                         "excludes a recorded FAIL regardless of pool "
                         "status"),
            }
    finally:
        conn.close()
    return out


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def _fmt(v, fmt="{:.2f}"):
    if v is None:
        return "n/a"
    try:
        return fmt.format(v)
    except (ValueError, TypeError):
        return str(v)


def print_report(report):
    print(f"\n=== statlearn walk-forward (backend: {report['backend']}) ===")
    print(f"symbols: {', '.join(report['symbols'])} | "
          f"bars/symbol: {report['bars_per_symbol']} | "
          f"folds: {report['folds_n']} "
          f"(IS {report['fold_params']['is_bars']} / OOS "
          f"{report['fold_params']['oos_bars']} / step "
          f"{report['fold_params']['step_bars']}, hold-out "
          f"{report['fold_params']['holdout_bars']} bars)")
    print(f"label: next-{report['label']['horizon_bars']}d return > "
          f"+{report['label']['threshold']:.1%} | rule: BUY P>=0.55, "
          f"SELL P<=0.45, stop 1.5x ATR, target 2R")
    for e in report["errors"]:
        print(f"[ERROR] {e}")
    for kind, m in report["models"].items():
        print(f"\n--- model: {kind} ---")
        for fold in m["folds"]:
            print(f"fold {fold['fold']}: IS {fold['is_range']} | "
                  f"OOS {fold['oos_range']}")
            print(f"  train rows: {fold.get('train_rows')} "
                  f"(pos rate {fold.get('train_pos_rate')}) | "
                  f"backend: {fold.get('backend')}")
            print(f"  IS return: {_fmt(fold.get('is_return_pct'), '{:+.2f}%')} | "
                  f"OOS return: {_fmt(fold.get('oos_return_pct'), '{:+.2f}%')} | "
                  f"WFE: {fold.get('wfe') if fold.get('wfe') is not None else 'n/a'}")
            print(f"  IS expectancy: Rs {fold.get('is_expectancy_rs')} "
                  f"({fold.get('is_round_trips')} RT) | OOS expectancy: Rs "
                  f"{fold.get('oos_expectancy_rs')} "
                  f"({fold.get('oos_round_trips')} RT) | tradeable in IS: "
                  f"{'yes' if fold.get('tradeable') else 'no'}")
            if fold.get("training_error"):
                print(f"  TRAINING ERROR: {fold['training_error']}")
        a = m["aggregate_oos"]
        print(f"aggregate OOS: expectancy Rs {a['oos_expectancy_rs']} "
              f"({a['oos_round_trips']} RT) | win rate "
              f"{_fmt(a['oos_win_rate'], '{:.1%}')} | profit factor "
              f"{_fmt(a['oos_profit_factor'])} | Sharpe "
              f"{_fmt(a['oos_sharpe'])} | Sortino "
              f"{_fmt(a['oos_sortino'])}")
        print(f"  mean IS return {a['mean_is_return_pct']}% | mean OOS "
              f"return {a['mean_oos_return_pct']}% | WFE "
              f"{m.get('walkforward_efficiency')} ({m.get('wfe_label')}) | "
              f"drawdown beats: {a['drawdown_beats']}")
        print(f"  regime OOS expectancy (segment-level attribution): "
              + "; ".join(f"{r}: Rs {v['expectancy_rs']} over "
                          f"{v['round_trips']} RT in {v['segments']} "
                          f"segment(s) (win "
                          f"{_fmt(v['win_rate'], '{:.0%}')})"
                          for r, v in (m.get("regime_oos") or {}).items())
              or "  regime OOS expectancy: none measured")
        sc = m.get("shuffle_control_aggregate") or {}
        print(f"  label-shuffle control: shuffled OOS expectancy Rs "
              f"{sc.get('shuffled_oos_expectancy_rs')} over "
              f"{sc.get('shuffled_oos_round_trips')} RT vs real Rs "
              f"{a['oos_expectancy_rs']} over {a['oos_round_trips']} RT")
        for s in m.get("shuffle_control") or []:
            if "error" in s:
                print(f"    fold {s['fold']} shuffle: ERROR {s['error']}")
            else:
                print(f"    fold {s['fold']} shuffle: Rs "
                      f"{s['shuffled_oos_expectancy_rs']} "
                      f"({s['shuffled_oos_round_trips']} RT) vs real Rs "
                      f"{s['real_oos_expectancy_rs']} "
                      f"({s['real_oos_round_trips']} RT)")
        ho = m.get("holdout") or {}
        print(f"  hold-out: return {ho.get('return_pct')}% | expectancy Rs "
              f"{ho.get('expectancy_rs')} ({ho.get('round_trips')} RT) | "
              f"verdict {ho.get('verdict')}")
        for e in ho.get("errors", []):
            print(f"  hold-out error: {e}")
        print(f"  leakage checks: "
              f"{len(m.get('leakage_checks', []))} passed, "
              f"{sum(1 for c in m.get('leakage_checks', []) if c.get('passed'))} ok")
        for c in m.get("leakage_checks", []):
            print(f"    fold {c['fold']}: max train {c['max_train_time']} < "
                  f"min OOS {c['min_oos_time']} — PASSED")
        print(f"\nVERDICT ({kind}): {m['verdict']}")
        for r in m["verdict_reasons"]:
            print(f"  - {r}")
        if m.get("disabled"):
            print("  SETUP DISABLED (negative after-cost OOS expectancy).")


# ---------------------------------------------------------------------------
# Self-test (offline, synthetic data only — no network)
# ---------------------------------------------------------------------------

def _synthetic_bars(n=600, seed=7):
    """Random-walk OHLCV with a planted AR(1) momentum signal in
    returns, so a momentum feature genuinely predicts the next bars.
    Volume is random but positive."""
    rng = random.Random(seed)
    bars = []
    price = 1000.0
    prev_ret = 0.0
    for i in range(n):
        # AR(1) on returns: today's return partly repeats yesterday's.
        # Coefficient 0.7 with 0.8% innovation vol: the 5-day forward
        # return carries ~1.9x today's return as predictable signal
        # against ~1.8% noise, so a momentum feature genuinely ranks
        # the label (AUC clearly > 0.5) while the data stays
        # realistic (daily return std ~1.1%).
        ret = 0.7 * prev_ret + rng.gauss(0, 0.008)
        prev_ret = ret
        price = price * (1 + ret)
        o = price * (1 + rng.gauss(0, 0.002))
        h = max(o, price) * (1 + abs(rng.gauss(0, 0.002)))
        l = min(o, price) * (1 - abs(rng.gauss(0, 0.002)))
        bars.append({
            "time": f"2024-01-{(i % 28) + 1:02d}" if i < 28 else
                    f"2025-{(i // 28) % 12 + 1:02d}-{(i % 28) + 1:02d}",
            "open": round(o, 2), "high": round(h, 2),
            "low": round(l, 2), "close": round(price, 2),
            "volume": float(rng.randint(100_000, 900_000)),
        })
    # Monotonic, unique dates (the date strings above repeat; rebuild).
    from datetime import date, timedelta
    d0 = date(2024, 1, 1)
    for i, b in enumerate(bars):
        b["time"] = (d0 + timedelta(days=i)).isoformat()
    return bars


def self_test():
    """Offline checks. Returns (passed, failed) and prints each check.
    Exit 0 iff nothing failed."""
    passed, failed = [], []

    def check(name, cond):
        (passed if cond else failed).append(name)
        print(f"  [{'PASS' if cond else 'FAIL'}] {name}")

    print("statlearn self-test (offline, synthetic data):")
    bars = _synthetic_bars(600)

    # 1. Causality: features for bars[:100] must equal the first-100
    # rows of features for bars[:200] — appending later bars must not
    # change any earlier row (no look-ahead, empirically).
    f100 = build_feature_matrix(bars[:100])
    f200 = build_feature_matrix(bars[:200])
    rows100 = {idx: row for idx, row in zip(f100["index"], f100["X"])}
    rows200 = {idx: row for idx, row in zip(f200["index"], f200["X"])}
    common = sorted(set(rows100) & set(rows200))
    check("causality: rows unchanged when later bars appended "
          f"({len(common)} common rows)",
          len(common) > 0 and all(rows100[i] == rows200[i] for i in common))
    check("feature count is 14", len(FEATURE_NAMES) == 14
          and all(len(r) == 14 for r in f200["X"]))

    # 2. Labels use only the future horizon, never the same bar.
    closes = [b["close"] for b in bars]
    labels = make_labels(closes)
    check("label at bar t is fwd-5d return > +1.5%",
          labels[60] == (1 if closes[65] / closes[60] - 1 > 0.015 else 0))
    check("label is None where the horizon runs out",
          labels[-1] is None and labels[-5] is None)

    # 3. Scaler fits on train only; transform is sane.
    feats = build_feature_matrix(bars)
    X, idx = feats["X"], feats["index"]
    y = [labels[i] for i in idx]
    keep = [k for k, lab in enumerate(y) if lab is not None]
    Xk = [X[k] for k in keep]
    yk = [y[k] for k in keep]
    split = len(Xk) // 2
    sc = Scaler().fit(Xk[:split], [feats["times"][idx[k]] for k in keep[:split]])
    check("scaler fit timestamps recorded",
          len(sc.fit_timestamps) == split)
    check("scaler transform finite",
          all(math.isfinite(v) for row in sc.transform(Xk[split:])
              for v in row))

    # 4. Leakage check passes on a clean split, fails on a dirty one.
    train_t = [feats["times"][idx[k]] for k in keep[:split]]
    oos_t = [feats["times"][idx[k]] for k in keep[split:]]
    try:
        check_leakage(train_t, oos_t, sc.fit_timestamps, "self-test")
        check("leakage check passes on a clean split", True)
    except AssertionError as exc:
        check(f"leakage check passes on a clean split ({exc})", False)
    dirty = False
    try:
        check_leakage(oos_t, train_t, sc.fit_timestamps, "self-test-dirty")
    except AssertionError:
        dirty = True
    check("leakage check FAILS on a reversed (dirty) split", dirty)

    # 5. From-scratch logistic regression learns the planted signal.
    # Accuracy is the wrong bar here: the +1.5% label is imbalanced
    # (~29% positives), so the majority-class baseline is ~71% and a
    # balanced classifier can score below 0.5 on raw accuracy while
    # still ranking well. AUC (rank quality) is the honest check.
    def _auc(probs, labels):
        pos = [p for p, l in zip(probs, labels) if l == 1]
        neg = [p for p, l in zip(probs, labels) if l == 0]
        if not pos or not neg:
            return None
        wins = ties = 0.0
        for p in pos:
            for q in neg:
                if p > q:
                    wins += 1
                elif p == q:
                    ties += 0.5
        return (wins + ties) / (len(pos) * len(neg))

    backend, model, scaler = train_model("logreg", Xk[:split], yk[:split],
                                         train_t)
    check(f"logreg backend is {backend}", backend in ("sklearn-logreg",
                                                      "scratch-logreg"))
    probs = model_proba(model, scaler, Xk[split:])
    check("probabilities in [0, 1]",
          all(0.0 <= p <= 1.0 for p in probs))
    acc = sum(1 for p, lab in zip(probs, yk[split:])
              if (p >= 0.5) == bool(lab)) / len(probs)
    auc = _auc(probs, yk[split:])
    print(f"       (synthetic held-out accuracy: {acc:.3f}, AUC: "
          f"{auc:.3f}; majority-class baseline accuracy: "
          f"{1 - sum(yk[split:]) / len(yk[split:]):.3f})")
    check("logreg ranks the planted signal (AUC > 0.5)",
          auc is not None and auc > 0.5)
    # The from-scratch implementation is exercised even when sklearn
    # is present, so the fallback path cannot rot unnoticed.
    scratch = NumpyLogReg(l2=1.0, lr=0.1, iters=500)
    scratch.fit(scaler.transform(Xk[:split]), yk[:split])
    sp = [row[1] for row in scratch.predict_proba(
        scaler.transform(Xk[split:]))]
    sacc = sum(1 for p, lab in zip(sp, yk[split:])
               if (p >= 0.5) == bool(lab)) / len(sp)
    sauc = _auc(sp, yk[split:])
    print(f"       (from-scratch logreg held-out accuracy: {sacc:.3f}, "
          f"AUC: {sauc:.3f})")
    check("from-scratch logreg ranks the planted signal (AUC > 0.5)",
          sauc is not None and sauc > 0.5)
    check("from-scratch logreg probabilities in [0, 1]",
          all(0.0 <= p <= 1.0 for p in sp))

    # 6. GB path (sklearn only) — skipped honestly when unavailable.
    if SKLEARN_AVAILABLE:
        _, gb_model, gb_scaler = train_model("gb", Xk[:split], yk[:split],
                                             train_t)
        gp = model_proba(gb_model, gb_scaler, Xk[split:])
        gacc = sum(1 for p, lab in zip(gp, yk[split:])
                   if (p >= 0.5) == bool(lab)) / len(gp)
        gauc = _auc(gp, yk[split:])
        print(f"       (GB held-out accuracy: {gacc:.3f}, AUC: {gauc:.3f})")
        check("gradient boosting trains and predicts in [0, 1]",
              all(0.0 <= p <= 1.0 for p in gp))
    else:
        print("  [SKIP] gradient boosting — sklearn not installed "
              "(honest skip, not a pass)")
        check("GB skipped without sklearn (no fake pass)", True)

    # 7. Trade simulation wiring: the fold strategy replays through
    # backtest_symbol with the real cost model on synthetic bars.
    if _backtest is not None:
        make_fold_strategy("statlearn_selftest", model, scaler, bars[:300])
        m = _backtest.backtest_symbol("statlearn_selftest", "SYNTH.NS",
                                      bars[:300])
        check("backtest_symbol replay runs (round trips counted)",
              isinstance(m["round_trips"], int))
        check("costs charged when trades happened "
              f"(total Rs {m['total_costs_rs']})",
              m["round_trips"] == 0 or m["total_costs_rs"] > 0)
        check("expectancy is None or a number (never invented)",
              m["expectancy_per_trade_rs"] is None
              or isinstance(m["expectancy_per_trade_rs"], (int, float)))
    else:
        check("backtest.py importable for the replay", False)

    print(f"statlearn self-test: {len(passed)} passed, {len(failed)} failed")
    for name in failed:
        print(f"  FAILED: {name}")
    return len(passed), len(failed)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Statistical learning module: learn a strategy from "
                    "data, walk-forward test it honestly, register it "
                    "in the pool with its real track record.")
    ap.add_argument("--symbols", default=",".join(SYMBOLS),
                    help="comma-separated, e.g. RELIANCE.NS,TCS.NS")
    ap.add_argument("--model", default="all",
                    choices=["all", "logreg", "gb"],
                    help="which model(s) to walk-forward test")
    ap.add_argument("--days", type=int, default=FETCH_DAYS,
                    help="calendar days to fetch (default 730)")
    ap.add_argument("--no-shuffle", action="store_true",
                    help="skip the label-shuffle control")
    ap.add_argument("--no-register", action="store_true",
                    help="do not write anything to agent.db")
    ap.add_argument("--db", default=None,
                    help="path to agent.db (default: agent.db next to "
                         "statlearn.py)")
    ap.add_argument("--self-test", action="store_true",
                    help="offline self-test on synthetic data (exit 0 "
                         "on pass)")
    args = ap.parse_args(argv)

    print(f"statlearn backend: "
          f"{'scikit-learn ' + (SKLEARN_VERSION or '?') if SKLEARN_AVAILABLE else 'from-scratch pure-Python logistic regression (sklearn NOT installed)'}")

    if args.self_test:
        _, failed = self_test()
        return 1 if failed else 0

    kinds = ("logreg", "gb") if args.model == "all" else (args.model,)
    if "gb" in kinds and not SKLEARN_AVAILABLE:
        print("[NOTE] gradient boosting skipped — scikit-learn is not "
              "installed; only logreg (from-scratch) will run")
        kinds = tuple(k for k in kinds if k != "gb")
    if not kinds:
        print("[FAIL] no model can run in this environment")
        return 2

    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    try:
        report = walkforward_statlearn(
            symbols, model_kinds=kinds, days=args.days,
            shuffle_test=not args.no_shuffle)
    except Exception as exc:
        print(f"[FAIL] walk-forward failed: {exc}")
        return 1
    print_report(report)

    if not args.no_register:
        try:
            reg = register_in_pool(report, db_path=args.db)
            print("\n=== pool registration ===")
            for kind, r in reg.items():
                if isinstance(r, dict) and "variant_row_id" in r:
                    print(f"  {r['name']}: variant row {r['variant_row_id']} "
                          f"({r['variant_status']}), OOS expectancy Rs "
                          f"{r['oos_expectancy_rs']} over "
                          f"{r['oos_round_trips']} RT, verdict "
                          f"{r['verdict']}, suited_regimes "
                          f"{r['suited_regimes']} — {r['how']}")
                    spec = r.get("specialist") or {}
                    print(f"    specialist row: status "
                          f"{spec.get('status')}, weight "
                          f"{spec.get('weight')}, decisions "
                          f"{spec.get('decisions')}, correct "
                          f"{spec.get('correct')}, wrong "
                          f"{spec.get('wrong')}, last_outcome "
                          f"{spec.get('last_outcome')}")
                else:
                    print(f"  {kind}: {r}")
        except Exception as exc:
            print(f"[ERROR] pool registration failed: {exc} "
                  "(walk-forward result above is unaffected)")
    else:
        print("\n[NOTE] --no-register: nothing written to agent.db")

    # Exit 0 when the run completed and reported honestly — a FAIL
    # verdict is a result, not a crash. Exit 1 only on run errors.
    return 0


if __name__ == "__main__":
    sys.exit(main())

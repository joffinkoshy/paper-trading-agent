"""Policy constants for the paper-trading-agent v2.

PAPER TRADING ONLY. Simulated cash, no broker, no real orders, no login.

This module owns every policy constant the agent runs under (ARCHITECTURE.md
section 1, ``config.py`` row): risk limits, session times, Graham allocation
rules, and the Indian equity cash-segment cost model. Nothing here is read
from the network and nothing here needs a credential or API key.

Sources / honesty (ARCHITECTURE.md section 5):
  * Risk / session / Graham values come from the project's own design docs
    (``docs/indian-day-trading-study.md`` — Gujral; ``docs/finance-economics-
    study.md`` — Graham, *The Intelligent Investor* Ch. 14) and are restated
    in ARCHITECTURE.md section 0. They are policy choices, not market data.
  * Cost rates were checked against Zerodha's published charges page
    (https://zerodha.com/charges) on 2026-12-29, corroborated by the
    NSE-rate summaries in the same search (NSE cash-market transaction
    charge 0.00307% from 1 Mar 2026, STT rates from 1 Apr 2026). Rates
    change; re-check before relying on them for anything beyond paper
    trading. Each rate carries a ``source`` / ``as_of`` note in COSTS.
  * Slippage is NOT a published rate. ``slippage_per_leg`` is a STATED
    ESTIMATE for liquid NSE names (0.05% per leg) — flagged as such in the
    code and in POLICY. Never present it as a verified rate.

The single contract is ``POLICY`` (a plain dict) plus ``load_policy()``,
which returns a deep copy so callers cannot mutate the module-level policy
by accident.
"""

import copy

# ---------------------------------------------------------------------------
# Risk limits (Gujral intraday rules; ARCHITECTURE.md section 0)
# ---------------------------------------------------------------------------
RISK_PER_TRADE = 0.005          # 0.5% of capital risked per trade
RISK_PER_TRADE_MAX = 0.01       # 1% ceiling — never risk more than this
MAX_DAILY_LOSS = 0.02           # 2% of capital: halt trading for the day
MAX_CONSECUTIVE_LOSSES = 3      # halt after 3 consecutive losing trades
MAX_TRADES_PER_DAY_INTRADAY = 2  # intraday: max 1-2 trades/day (cap is 2)
MIN_REWARD_RISK = 1.5           # >= 1.5R targets (Gujral)

# ---------------------------------------------------------------------------
# Session times (NSE, Asia/Kolkata)
# ---------------------------------------------------------------------------
TIMEZONE = "Asia/Kolkata"
SESSION_OPEN = "09:15"          # NSE cash session opens
SESSION_CLOSE = "15:30"         # NSE cash session closes
SQUARE_OFF = "15:15"            # intraday: square off all positions by now
OPENING_RANGE_START = "09:15"   # ORB range window (Gujral)
OPENING_RANGE_END = "09:30"

# ---------------------------------------------------------------------------
# Graham allocation (The Intelligent Investor, Ch. 14 / ARCHITECTURE.md s.0)
# ---------------------------------------------------------------------------
GRAHAM_EQUITY_MIN = 0.25        # never less than 25% in equities
GRAHAM_EQUITY_MAX = 0.75        # never more than 75% in equities
GRAHAM_EQUITY_TARGET = 0.50     # 50/50 default split
GRAHAM_REBALANCE_TRIGGER = 0.05  # rebalance when allocation drifts 5pp
MARGIN_OF_SAFETY_MIN = 0.20     # margin of safety: 20%-30% range
MARGIN_OF_SAFETY_DEFAULT = 0.25  # default inside that range
MARGIN_OF_SAFETY_MAX = 0.30

# ---------------------------------------------------------------------------
# Portfolio defaults carried over from v1 (portfolio.py)
# ---------------------------------------------------------------------------
STARTING_CASH = 100_000.0       # simulated INR, NOT real money
MAX_POSITION_FRACTION = 0.25    # never >25% of portfolio value in one symbol
VALUE_STOP_LOSS_FRACTION = 0.08  # value mode: sell if 8% below average cost

# ---------------------------------------------------------------------------
# Indian equity cash-segment costs.
# All rates are fractions of turnover unless noted otherwise.
# Verified 2026-12-29 against https://zerodha.com/charges (see module
# docstring). NSE rates; BSE differs slightly (0.00375% transaction
# charge) and is not modelled — the agent trades NSE (.NS) symbols.
# ---------------------------------------------------------------------------
COSTS = {
    "source": "Zerodha charges page (zerodha.com/charges), checked 2026-12-29; "
              "NSE cash-market transaction charge 0.00307% from 1 Mar 2026, "
              "STT rates from 1 Apr 2026. Rates change — re-check before use.",
    "as_of": "2026-12-29",
    "exchange": "NSE",
    "gst_rate": 0.18,  # 18% on (brokerage + exchange charges + SEBI charges);
                      # NOT on STT or stamp duty.
    "sebi_per_crore_inr": 10.0,  # SEBI turnover fee: Rs 10 per crore
    "sebi_rate": 0.000001,       # = 10 / 1e7, i.e. 0.0001% of turnover
    "exchange_charge_rate": 0.0000307,  # NSE: 0.00307% of turnover, each leg
    # Delivery (CNC): brokerage free at discount brokers; STT both legs.
    "delivery": {
        "brokerage_inr": 0.0,        # Rs 0 per order (Zerodha delivery)
        "stt_buy": 0.001,            # 0.1% on buy
        "stt_sell": 0.001,           # 0.1% on sell
        "stamp_duty_buy": 0.00015,   # 0.015% on buy side only
        "dp_charge_per_scrip_sell_inr": 15.34,  # Rs 13 + 18% GST, per scrip
        "dp_charge_ex_gst_inr": 13.0,           # sold, per day
    },
    # Intraday (MIS): brokerage lower of 0.03% / Rs 20 per executed order;
    # STT on the sell side only.
    "intraday": {
        "brokerage_rate": 0.0003,    # 0.03% per executed order
        "brokerage_cap_per_order_inr": 20.0,  # whichever is lower
        "stt_buy": 0.0,
        "stt_sell": 0.00025,         # 0.025% on sell side only
        "stamp_duty_buy": 0.00003,   # 0.003% on buy side only
        "dp_charge_per_scrip_sell_inr": 0.0,  # no DP charge intraday
    },
    # STATED ESTIMATE — not a published rate. Slippage for liquid NSE
    # names, per leg (buy leg and sell leg each). The cost model in risk.py
    # must treat this as an assumption, and backtests must report results
    # with it labelled as an estimate.
    "slippage_per_leg": 0.0005,  # 0.05% per leg — STATED ESTIMATE, unverified
    "slippage_source": "STATED ESTIMATE, not verified against any published "
                       "source. Assumes liquid NSE large-caps only.",
}

# ---------------------------------------------------------------------------
# Written investment policy (ARCHITECTURE.md s.1: the policy the agent
# cannot override intraday). Graham value mode is investing; Gujral
# intraday mode is speculation with hard guardrails. The two modes never
# share positions, and a run picks one mode by goal.
# ---------------------------------------------------------------------------
INVESTMENT_POLICY = (
    "Paper trading only: no real money, no broker, no real orders. "
    "Value mode (delivery, days-months): buy only businesses passing the "
    "Graham defensive screen with a margin of safety of 20-30% (default "
    "25%) below estimated intrinsic value; hold 25-75% of capital in "
    "equities (target 50%), rebalance on a 5 percentage-point drift; "
    "risk is permanent loss of capital, not price volatility; diversify, "
    "never put more than 25% of portfolio value in one symbol. "
    "Intraday mode (single session, cash equity only, liquid names only): "
    "risk at most 0.5% of capital per trade (1% absolute ceiling); stop "
    "trading for the day after a 2% daily loss or 3 consecutive losses; "
    "at most 2 trades per day; targets of at least 1.5R; square off all "
    "positions by 15:15 IST; never carry an intraday position overnight. "
    "Every trade and backtest charges the full Indian cost model in COSTS. "
    "A setup with negative after-cost expectancy is disabled. "
    "Beat the index net of costs, or recommend the index (Malkiel check). "
    "This policy cannot be overridden intraday by the planner."
)

POLICY = {
    "risk_per_trade": RISK_PER_TRADE,
    "risk_per_trade_max": RISK_PER_TRADE_MAX,
    "max_daily_loss": MAX_DAILY_LOSS,
    "max_consecutive_losses": MAX_CONSECUTIVE_LOSSES,
    "max_trades_per_day_intraday": MAX_TRADES_PER_DAY_INTRADAY,
    "min_reward_risk": MIN_REWARD_RISK,
    "timezone": TIMEZONE,
    "session_open": SESSION_OPEN,
    "session_close": SESSION_CLOSE,
    "square_off": SQUARE_OFF,
    "opening_range_start": OPENING_RANGE_START,
    "opening_range_end": OPENING_RANGE_END,
    "graham": {
        "equity_min": GRAHAM_EQUITY_MIN,
        "equity_max": GRAHAM_EQUITY_MAX,
        "equity_target": GRAHAM_EQUITY_TARGET,
        "rebalance_trigger": GRAHAM_REBALANCE_TRIGGER,
    },
    "margin_of_safety": {
        "min": MARGIN_OF_SAFETY_MIN,
        "default": MARGIN_OF_SAFETY_DEFAULT,
        "max": MARGIN_OF_SAFETY_MAX,
    },
    "starting_cash": STARTING_CASH,
    "max_position_fraction": MAX_POSITION_FRACTION,
    "value_stop_loss_fraction": VALUE_STOP_LOSS_FRACTION,
    "costs": COSTS,
    "investment_policy": INVESTMENT_POLICY,
}


def load_policy():
    """Return a deep copy of POLICY.

    Callers get their own copy, so mutating the returned dict can never
    change the module-level policy the agent runs under.
    """
    return copy.deepcopy(POLICY)

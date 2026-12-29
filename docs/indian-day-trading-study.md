# Indian Day-Trading Study Note — for the Lexsi Paper-Trading Agent

**Date:** 29 December 2026
**Prepared for:** Joffin Koshy — paper-trading agent project (Python)
**Status:** Study note only. Not investment advice. The agent trades with paper money only.

> **Honesty note on method:** This note is built from published summaries, chapter summaries,
> reviews and 2026 book round-ups of the chosen book — not from reading the whole book cover
> to cover. Where a principle comes from a summary rather than the book's own text, it is
> flagged as such. Before any rule is treated as tested, it must be backtested on NSE data
> in the agent itself; a book setup is a hypothesis, not a proven edge.

---

## 1. Book chosen

**_How to Make Money in Intraday Trading_ — Ashwani Gujral (Vision Books, 2018)**

Subtitle: *A Master Class by One of India's Most Famous Traders.*

### Why this one

- **It is the day-trading-specific pick, not a general chart book.** The brief is day
  trading in India. Gujral's other famous book, *How to Make Money Trading with Charts*
  (2008; 3rd ed. 2018), is a broader chart-pattern reference covering swing and positional
  trades as well. The intraday book is the one written for the single-session game this
  agent plays.
- **It tops the 2026 Indian intraday lists.** Gale.in's August 2026 round-up of intraday
  books for Indian traders lists it on the "Indian shelf" for "Indian setups and session
  rhythm — pivots, moving averages and opening-range behaviour applied to NIFTY,
  BANKNIFTY and liquid stocks, with a practitioner's feel for how Indian sessions
  actually breathe: the opening hour's violence, the midday drift, the closing ramp."
  Replete Equities (Dec 2026) calls it "one of the most popular intraday trading books
  in India" and recommends starting with Gujral "to understand how an intraday day works
  in India." NiftyTradingPro (Apr 2026) lists it among its top 10 for Nifty traders:
  "Written specifically for Indian markets with NSE examples. Covers SEBI regulations
  and Indian market timings," with key lessons "opening range breakout, VWAP, and volume
  analysis in Indian context." StockGenie (Dec 2026) likewise lists it as the
  Indian-markets intraday title.
- **Indian market context throughout.** NSE examples, Indian session timings, SEBI
  margin rules — the local facts an imported book (Aziz, Elder, Douglas) cannot supply.
- **Caveats recorded by the same sources.** Gale.in warns Gujral's "confidence is bracing
  and occasionally outruns the evidence he shows; treat the setups as hypotheses to test
  small, not truths to size up on, and cross-check anything derivative-shaped against
  the live F&O guide since contract mechanics have moved since publication." The book is
  from 2018; SEBI margin and F&O rules have changed materially since. The agent must
  encode the *rules*, and verify the *market mechanics* live.
- **Runner-up considered:** Indrazith Shantharaj's *The Subtle Art of Intraday Trading*
  is the more honest, survival-first Indian starting point (capital protection, pre-market
  routine, journal before size) and Gale.in recommends it first for a beginner. It is the
  recommended second read. Gujral wins as the primary source here because his setups
  (ORB, VWAP, pivots) are the most directly encodable as agent rules.

**Companion reads (not studied here):** Gujral, *How to Make Money Trading with Charts*
(pattern reference, incl. the "Railway-Line Theory" trend system); Andrew Aziz,
*How to Day Trade for a Living* (playbook structure); Mark Douglas, *Trading in the
Zone* (psychology — the agent encodes discipline as hard rules instead).

---

## 2. Core principles and how the agent encodes them

### 2.1 Trade with the trend — never against it
- **Book idea:** The prevailing trend (bullish, bearish, sideways) is the first thing to
  establish; trading in its direction raises the probability of success. Gujral's
  "Railway-Line Theory" (from the companion Charts book) formalises this with moving
  averages, pullbacks and a trailing stop: ride the trend, exit when it breaks.
- **Agent rule:** Regime filter on every signal. Longs only when price is above the
  20/50 EMA stack and the day's trend is up (and vice versa for shorts). No counter-trend
  entries in the first version. `indicators.py`: EMA stack + trend classification.

### 2.2 Classify the market first, then pick the tool (ADX)
- **Book idea:** Indicators fall into two families — trend-following (moving averages,
  MACD) and oscillators (RSI, momentum). Which family works depends on whether the market
  is trending or range-bound. The ADX (Welles Wilder) measures trend strength regardless
  of direction: <20–25 = weak/sideways, >25–30 = trend emerging, >40 = strong trend;
  a fall from above 40 signals the trend ending.
- **Agent rule:** Compute 14-period ADX on the 15-min chart each morning. ADX > 25 →
  trend mode (ORB / EMA-pullback setups only). ADX < 20 → range mode (VWAP-fade /
  support-resistance bounce only, or stand aside). Never apply a trend indicator in a
  range. This is the single most important regime gate in the agent.

### 2.3 Support and resistance are the map
- **Book idea:** Key levels — previous day high/low, pivot points, swing highs/lows —
  are psychological barriers where price reacts. Entries are planned near support in
  uptrends and near resistance in downtrends; breaks of a level, confirmed by volume,
  are tradeable.
- **Agent rule:** Pre-compute each morning: previous day high/low/close, classic pivot
  points (P, R1/S1, R2/S2) and the opening range. Entries only at/near a level or on a
  confirmed break-and-retest of one. No entries in the middle of nowhere.

### 2.4 The opening range breakout (ORB) — the signature intraday setup
- **Book idea:** The first 15–30 minutes (9:15–9:30/9:45 IST) digest overnight news and
  set the day's range. A 5-min candle closing above the range high on strong volume →
  long; below the range low → short. Stop at the opposite end of the range (or just
  below the breakout candle's low); target ≈ the range height projected from the
  breakout point, or a trailing exit.
- **Agent rule:** `agent.py` strategy #1. Mark OR high/low from 9:15–9:30 candles; wait
  for a 5-min close outside the range with volume > 1.5× the morning average; enter at
  next candle open; hard stop at the range's opposite end; target 1 = range height;
  target 2 = trailing exit on close below the 20-EMA (5-min). No ORB trades after
  ~11:00 IST — the setup is an opening-hours setup.

### 2.5 VWAP is the intraday fair-value line
- **Book idea:** Volume-weighted average price is the institutional benchmark for the
  day. Price above VWAP = bullish bias, below = bearish bias. In a clear uptrend, price
  often pulls back to VWAP and bounces — buy the bounce, stop just below VWAP. In
  sideways sessions price oscillates around VWAP and extended pushes fade back to it.
- **Agent rule:** Strategy #2 (VWAP pullback, trend days only) and strategy #3 (VWAP
  fade, range days only, entry only on >0.7–1.0% extension from VWAP). VWAP resets
  daily; it is computed from the 9:15 IST open. Also used as a bias filter: no longs
  while price is below VWAP.

### 2.6 Chart patterns — reversals and continuations
- **Book idea:** Reversal patterns (head & shoulders, double tops/bottoms) signal
  impending trend changes; continuation patterns (flags, pennants, ascending/descending
  and symmetrical triangles) signal the trend resuming after consolidation. Breakouts
  from continuation patterns in a trending market are among the highest-probability
  intraday moves.
- **Agent rule:** V1 encodes only the simplest, most robust pattern: the flag/pennant
  continuation (tight consolidation after a sharp move, breakout on volume in the
  trend direction). Head & shoulders / double tops are logged as *observations* in the
  journal, not traded, until backtests show they add expectancy. Pattern detection must
  be geometric and testable, never eyeballed.

### 2.7 Volume confirms everything
- **Book idea:** Volume is the evidence for a price move. A breakout or trend move on
  high volume is trustworthy; the same move on low volume is suspect. Volume and open
  interest are "the most commonly used but least understood concepts" — volume confirms
  or contradicts the trend.
- **Agent rule:** Every entry requires a volume filter (e.g. breakout candle volume ≥
  1.5× the 20-candle average). Breakouts on low volume are rejected automatically and
  logged as rejected signals. No volume confirmation = no trade.

### 2.8 Multiple timeframes before every trade
- **Book idea:** Analyse daily, weekly and intraday charts together — the higher
  timeframe sets the trend, the lower one times the entry.
- **Agent rule:** Daily trend (price vs 50-day MA, ADX) gates the intraday bias; 15-min
  chart defines setups; 5-min chart times entries. A 5-min long signal against a
  downtrending daily chart is rejected.

### 2.9 Risk per trade: 1% is the ceiling, 0.5% is the beginner rule
- **Book idea:** Capital protection is the mantra — "overleverage and over-trading kill
  traders." Never risk more than a small percentage of capital on one trade.
- **Agent rule:** Hard-coded `RISK_PER_TRADE = 0.005` (0.5% of paper capital) in the
  first version; 1% absolute ceiling. Position size is derived from risk, never chosen
  first (see 2.11). Enforced in code, not by willpower.

### 2.10 Stop-loss on every trade, placed with the order
- **Book idea:** Always use a stop-loss; cut losses quickly, let profits run. Stops go
  just beyond structure (last swing low/high), or 1–1.5× ATR from entry. A trailing
  stop locks in gains as the trade moves.
- **Agent rule:** No order is placed without a simultaneous stop-loss order (bracket
  logic in `portfolio.py`). Stop = structure-based (swing low/high) or 1.5× ATR,
  whichever is wider — never a round number, never "in the head". Trailing stop
  activates at 1R profit. The agent never moves a stop further away.

### 2.11 Position sizing = risk ÷ stop distance
- **Book idea:** Money management decides survival. Quantity follows from the stop,
  not from conviction.
- **Agent rule:** `qty = (capital × risk_per_trade) / (entry − stop)`, rounded down to
  whole shares, capped by available margin. If the computed quantity is < 1 share, the
  trade is skipped (stop too wide for the account). This formula is the only sizing
  logic in the agent.

### 2.12 Risk–reward and expectancy: at least 1:1.5–1:2, and count the costs
- **Book idea:** Targets of 1.5–2.5× the stop distance; at 1:2 you need only ~36 wins
  in 100 after costs to break even. But intraday round-trip costs (brokerage + STT +
  exchange charges + GST + slippage, typically 0.05–0.15%) eat 10–30% of a 0.5% target
  move — the edge must clear costs, and only a journal proves it.
- **Agent rule:** Reject any setup whose target is < 1.5× its stop distance. Every
  paper trade is charged realistic costs (brokerage, STT, GST, slippage estimate) in
  `backtest.py` / `market.py`. The agent reports expectancy per setup after costs, not
  gross P&L. A setup with negative after-cost expectancy is disabled automatically.

### 2.13 Intraday vs delivery — square off, every day, no exceptions
- **Book idea:** Intraday means buy and sell within the same session; no position is
  carried overnight. Overnight gaps are unmanageable risk for a day trader.
- **Agent rule:** Hard time-stop: all positions squared off by 15:15 IST (before the
  15:30 close), regardless of P&L. No overnight holds, ever. The agent also enforces a
  time-stop per setup (e.g. ORB exits by 14:30 if neither target nor stop has fired).
  NSE cash session: 9:15–15:30 IST (verify live — NSE timings were revised during
  2026, so the agent reads session times from config, not from the book).

### 2.14 NSE specifics the agent must respect
- **Session rhythm:** violent opening hour, midday drift, closing ramp — the agent
  concentrates entries in 9:30–11:00 and 14:00–15:00, and avoids the low-liquidity
  midday chop unless a range setup qualifies.
- **Universe:** NIFTY, BANKNIFTY and liquid large-cap stocks only — Gujral's examples
  are all liquid names. No illiquid stocks: the agent filters by average daily volume
  and spread before a symbol is tradeable.
- **Costs are Indian:** STT, exchange transaction charges, GST, stamp duty and SEBI
  charges are modelled per trade; SEBI peak-margin rules cap intraday leverage at ~5×
  in equities (verify live — rules have tightened since 2018).
- **F&O warning:** the book predates several SEBI F&O changes; the V1 agent trades
  **cash/equity only, no options or futures**, until the F&O mechanics are re-verified
  against current NSE circulars.

### 2.15 The daily loss limit — the circuit breaker
- **Book idea:** Discipline is a system, not a mood. Standard practice in the book's
  tradition: stop for the day after losing ~2% of capital (or 2–3 losing trades in a
  row); down 3% → shut the terminal.
- **Agent rule:** `MAX_DAILY_LOSS = 2%` of capital and max 3 consecutive losing trades:
  on breach, the agent halts all new entries for the rest of the session and logs the
  halt. It cannot override itself. Maximum 1–2 quality trades per day in V1 (the book's
  tradition: few, high-quality trades beat frequency).

### 2.16 Common beginner mistakes the agent is built to prevent
| Mistake (book tradition) | Agent countermeasure |
|---|---|
| Trading against the trend | Regime/trend filter blocks counter-trend entries |
| No stop-loss / moving the stop | Bracket orders; stops never widen |
| Over-trading / revenge trading after a loss | Daily loss cap + max-trades-per-day limit + halt |
| Risking too much on one trade | 0.5% risk cap; size from stop distance |
| Trading illiquid stocks | Liquidity filter on the universe |
| Ignoring costs | Realistic Indian cost model on every paper trade |
| Trading every pattern, no journal | One setup at a time in V1; every signal, fill and rejection logged to `memory.json` / run log |
| Holding intraday positions overnight | Hard 15:15 IST square-off |
| Sizing on conviction, not maths | Position-size formula only |
| Treating one trade as proof | Expectancy judged over ≥ 50 occurrences per setup, after costs |

### 2.17 The sobering base rate (context, not a book principle)
SEBI's research: ~7 in 10 individual intraday traders in the equity cash segment
lost money in FY23, and ~9 in 10 individual F&O traders lost money. The book's
methods do not repeal that arithmetic. For this project that is a feature, not a bug:
the agent exists to test whether Gujral's rules produce positive after-cost expectancy
on paper, over many occurrences, before anyone risks real money. If the journal says
no, the correct conclusion is "no edge found", not "trade bigger."

---

## 3. What the agent will encode first (V1 scope)

1. Regime gate: ADX + EMA trend classification (2.1, 2.2).
2. Two setups only: opening-range breakout and VWAP pullback (2.4, 2.5).
3. Support/resistance + pivot levels computed each morning (2.3).
4. Volume confirmation on every entry (2.7).
5. Risk engine: 0.5% risk/trade, size from stop distance, bracket stop-loss, 1.5R
   minimum target, 2% daily loss halt, 15:15 square-off (2.9–2.13, 2.15).
6. Indian cost model on every trade and expectancy reporting per setup (2.12, 2.14).
7. Full journal: every signal, rejection, fill and halt logged (2.16).

Explicitly **out of V1 scope:** options/futures, counter-trend reversal patterns,
VWAP fades, scalping, and any setup not yet backtested to ≥ 50 occurrences.

---

## 4. Sources

- Gale.in — "Best Intraday Trading Books for Indian Traders" (updated Aug 2026):
  https://gale.in/best-intraday-trading-books/
- NiftyTradingPro — "Best Books for Nifty Trading — Indian Authors & International
  Classics" (updated Apr 2026):
  https://niftytradingpro.com/artigos/nifty-trading-books-india
- StockGenie — "Best Trading Books: 30 Must-Read Titles by Topic (India)"
  (updated 16 Dec 2026): http://stockgenieai.app/blog/best-trading-books/
- Replete Equities — "10 Best Intraday Trading Books for Beginners" (Dec 2026):
  https://www.repleteequities.com/blog/best-intraday-trading-books
- SoBrief — summary of Gujral, *How to Make Money Trading with Charts* (trend-friend,
  ADX, Railway-Line Theory, money management):
  https://sobrief-staging.onrender.com/books/how-to-make-money-trading-with-charts
- Bookey — chapter summary of Gujral, *How to Make Money Trading with Charts*
  (ADX thresholds, trend lines, pattern chapters):
  https://www.bookey.app/book/how-to-make-money-trading-with-charts
- AnyFlip — publisher's preview of Gujral, *How to Make Money Trading with Charts*
  (contents, 175+ Indian-market charts, 3rd edition 2018):
  https://anyflip.com/uswlb/vyxs/basic
- Amuktha — "How to Make Profit in Intraday Trading" (ORB, VWAP pullback, 0.25–1%
  risk/trade, daily loss cap, review of Gujral's intraday book):
  https://amuktha.com/how-to-make-profit-in-intraday-trading
- Sahi — "Intraday Trading Strategies: Complete India Guide 2026" (NSE session,
  ORB, VWAP, 1% rule, 3% daily cap, SEBI data):
  https://www.sahi.com/blogs/intraday-trading-strategies-complete-guide
- Dhanarthi — "How to Make Money in Intraday Trading in India" (1% risk, 2% daily
  stop, 1:2 break-even maths, NSE timing changes in 2026):
  https://dhanarthi.com/blog/how-to-make-money-in-intraday-trading
- Jarviix — "Intraday Trading Strategies That Actually Work In Indian Markets"
  (detailed ORB/VWAP rules, cost drag 0.05–0.15% per round trip, SEBI loss stats):
  https://jarviix.com/finance/trading/intraday-trading-strategies

*All sources accessed 29 December 2026. SEBI margin/F&O rules and NSE session timings
have changed since the book's 2018 publication — verify against live NSE/SEBI
sources before encoding any market-mechanics constant.*

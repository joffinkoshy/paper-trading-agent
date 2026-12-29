# Finance & Economics Foundations — Study Note

**Project:** paper-trading agent in Python (lexsi-agent-demo)
**For:** Joffin Koshy (B.Tech, IIT Guwahati; Python, RAG/LLMs)
**Date:** 29 December 2026
**Status / honesty note:** This note is **not** based on reading the chosen book cover to cover. It is based on reliable summaries, reviews and comparisons of the book (listed under Sources). The principles below should be treated as a working foundation to encode and backtest — not as a substitute for reading the book, especially Chapters 1, 4, 8 and 20, which several summaries single out as the essential chapters.

---

## 1. Book chosen

**Benjamin Graham, *The Intelligent Investor* (first published 1949; revised edition 1973, with commentary by Jason Zweig in the 2003 edition).**

### Why this one — what the sources say

- It is the most frequently ranked #1 book for a beginner entering markets. Appreciate Wealth ranks it #1 for "Beginners & long-term investors" (value investing); Shoonya ranks it #1 of its 2026 list; Financial Talk Show calls it "the best overall book on the stock market, because it teaches a calm method for buying sound businesses at fair prices."
- Warren Buffett calls it "by far the best book on investing ever written" — quoted in Glen Bradford's survey and in several summaries.
- The direct comparison with the main rival is decisive for *this* project. Fizzread's head-to-head concludes *A Random Walk Down Wall Street* is the better pick for "the cautious beginner" who wants a low-maintenance, passive strategy, while *The Intelligent Investor* is the pick for "the aspiring analyst" who wants a deep, principled, framework-driven approach. This agent is being built by someone who wants to *do* analysis and encode rules — i.e. the second profile.
- Most importantly, the two books point to different agent designs. Malkiel's core prescription (see §3) is that short-term prices are unpredictable, most active managers fail to beat the market after costs, and the rational response is a low-cost, diversified index fund, held for the long term. That is a sound conclusion for a human investor — but it leaves a paper-trading agent almost nothing to do except buy and hold an index. Graham, by contrast, gives a **rule-based active discipline** — estimate value, demand a discount, set allocation bands, rebalance mechanically, refuse to trade on mood — that can actually be encoded, parameterised and backtested. That is why Graham is the primary source here, with Malkiel kept as the null hypothesis / benchmark (see Principle 10).
- Caveat recorded by the sources: Graham's prose is dense, many examples are from the 1940s–1970s, and his numerical screens are from US markets of 1949–1972. His numbers must be adapted thoughtfully for India today, not copied literally (DoLearnSomething notes this explicitly).

### The runner-up, kept as a check

**Burton G. Malkiel, *A Random Walk Down Wall Street* (1973; 13th edition 2023).** Best for "understanding why stock picking usually fails" and the evidence behind index investing (Financial Talk Show; IFA summary). Its role in this project: the benchmark and the sceptic — every active rule the agent encodes must beat a passive index benchmark net of costs in backtest, or it does not earn a place in the strategy.

---

## 2. Core principles — and how the agent will encode each

### P1. Value vs price — buy businesses, not tickers
A share is a slice of a real business. **Price** is what the crowd is feeling today; **value** (intrinsic value) is what the business is actually worth, based on earnings, assets, dividends and durability. Judge a company by those fundamentals, not by yesterday's price move.
- **Encode:** every candidate gets an intrinsic-value estimate (e.g. earnings-based: average EPS × a conservative multiple, and/or a simple DCF / Graham-formula variant) computed from fundamentals only. Price enters only as the *comparison* to that estimate, never as evidence of quality. No signal may be built from price momentum alone.

### P2. Margin of safety — the central concept
Buy only when price is **meaningfully below** a conservative estimate of intrinsic value. The gap is a cushion against error, bad luck and a future that differs from the forecast. As Graham puts it (quoted in the summaries), the margin of safety "renders unnecessary an accurate estimate of the future."
- **Encode:** `buy only if price <= intrinsic_value × (1 − margin)`, with `margin` a configurable parameter (e.g. 0.20–0.30 to start). The wider the discount, the larger the permitted position (see P8); a thin discount means no trade, however attractive the story. Log the margin at entry so backtests can show whether a larger required margin actually improved outcomes.

### P3. Mr. Market — use the market's mood, don't obey it
Imagine a business partner, Mr. Market, who offers to buy or sell every day at prices driven by his mood — euphoric one day, despairing the next. You may use his offers but must never take them as a verdict on value. Sell to him when he is euphoric, buy from him when he is fearful, ignore him the rest of the time. In the short run the market is a voting machine (popularity); in the long run a weighing machine (substance).
- **Encode:** a sharp price fall is **not** a sell signal and a sharp rise is **not** a buy signal. Re-evaluate only on a change in fundamentals (earnings, balance sheet, dividends). Add a "Mr. Market filter": a trade is triggered by a *valuation* threshold being crossed (price vs intrinsic value), not by a price move crossing a threshold. Consider a contrarian tilt — require a *larger* margin of safety after a rapid run-up, and allow entry after a fall only if the value estimate is unchanged.

### P4. Investing vs speculation — define it by process, not holding period
Graham's definition: "An investment operation is one which, upon thorough analysis, promises safety of principal and an adequate return. Operations not meeting these requirements are speculative." If you cannot explain, from facts, why the price is below value and what protects your principal, you are speculating.
- **Encode:** every trade the agent proposes must carry a machine-readable justification: intrinsic-value estimate, margin of safety, and the specific Graham screen(s) passed. A trade with no passing screen is blocked by default and logged as "speculative — rejected". A separate, small "mad-money" bucket (Zweig's commentary caps this at ~5% of funds, at a separate broker) may be the only place for non-Graham trades, and it must be labelled as such in results.

### P5. Risk is permanent loss of capital, not volatility
Real risk is losing money you cannot get back — by overpaying, or by buying a weak business — not the daily wobble of a price. A stock that falls 30–40% while its earning power is intact has not become riskier; the price swing is Mr. Market's mood, not evidence the business has worsened.
- **Encode:** do **not** use volatility (e.g. standard deviation / beta) as the primary risk measure for a single holding. Risk controls are: margin of safety at entry, balance-sheet strength (see P7), diversification (P6), and maximum drawdown / permanent-loss tracking in backtests. Volatility may be used only for position sizing / portfolio-level drawdown limits, never as a reason to sell a sound holding after a price fall.

### P6. Diversification — enough that one failure only dents you
The defensive investor holds roughly **10–30** large, conservatively financed companies, across industries, so that any one of them turning out badly dents the portfolio but never ruins it.
- **Encode:** hard cap on single-name concentration (e.g. no position > 5–10% of the equity sleeve at cost; exact cap to be tuned in backtest), a minimum number of holdings before the portfolio is considered diversified, and a sector cap. The backtest should report the worst single-name contribution to portfolio loss.

### P7. The defensive stock screen — Graham's seven tests (Ch. 14)
For a defensive (low-effort) portfolio, Graham's criteria, as summarised from Chapter 14, are:
1. **Size:** adequate — e.g. not less than $100m annual sales for an industrial company (1973 dollars; re-scale for India today).
2. **Financial condition:** current assets ≥ 2× current liabilities; long-term debt ≤ net current assets.
3. **Earnings stability:** some earnings for the common stock in each of the past 10 years.
4. **Dividend record:** uninterrupted payments for at least the past 20 years.
5. **Earnings growth:** at least one-third growth in per-share earnings over the past 10 years (using three-year averages at start and end).
6. **Price/earnings:** not more than 15× average earnings of the past 3 years.
7. **Price/assets:** not more than 1.5× book value — equivalently, P/E × P/B ≤ 22.5.
   (For the defensive investor's price limits, some summaries give the looser variant: not more than ~25× seven-year average earnings and ~20× the latest year's earnings.)
- **Encode:** implement these as a configurable screener (`screen.py`-style module): each test is a boolean with its threshold as a parameter, so the Indian-market adaptation (different sales floor, different dividend history, different multiples) can be tuned and backtested rather than hard-coded. Record which tests each candidate passes/fails. Note the data requirement: point-in-time fundamentals as known at the decision date, to avoid look-ahead bias.

### P8. Position sizing — size follows the margin of safety and the quality of the business
Graham does not give a single sizing formula, but the logic of the book is clear: size is earned by discount and by quality, and limited by diversification. A wide margin of safety on a strong balance sheet justifies a full position; a thin margin or a weaker business justifies a small one or none.
- **Encode:** position size = f(margin of safety, screen score, portfolio concentration cap). E.g. base size scaled up with the discount (price/intrinsic value) and down with the number of failed screen tests, always subject to the P6 cap. No averaging down on price alone — adding to a loser is permitted only if the value estimate is unchanged or improved and the margin of safety has *widened*.

### P9. Asset allocation and mechanical rebalancing — the 25–75 rule (Ch. 4)
The defensive investor never holds less than **25%** or more than **75%** of the portfolio in common stocks, the rest in high-grade bonds; the standard split is **50/50**. Rebalance when the mix drifts by about **5 percentage points** (e.g. stocks drifting to 55% → sell back to 50%; to 45% → buy back to 50%). Move toward 75% stocks only when prices are low after a long decline, and toward 25% only when the market looks dangerously high.
- **Encode:** a portfolio-level allocation policy with `min_equity=0.25, max_equity=0.75, target_equity=0.50, rebalance_trigger=0.05`. Rebalancing is calendar- or drift-triggered and mechanical — it forces selling high and buying low without a forecast. In the paper-trading context, the "bond" sleeve can be a cash / short-duration government-bond proxy; the key is that the equity sleeve is capped, so a bubble cannot put 100% of capital at risk.

### P10. Behavioural discipline / temperament — the investor's chief problem is himself
Graham: "The investor's chief problem — and even his worst enemy — is likely to be himself." Fear makes us sell at the bottom, greed makes us buy at the top, FOMO marches us behind the crowd. Discipline and temperament matter more than analytical brilliance. The summaries add the standard bias list the book anticipates: overconfidence, herd behaviour, loss aversion, anchoring, confirmation bias.
- **Encode:** this is the agent's main advantage over a human — it has no emotions, so encode the *absence* of emotion as rules: a written investment policy (this note + a config file) that the agent cannot override intraday; a **cooldown** after a large loss or a sharp market move (no new buys for N days unless a valuation threshold is met); no trading on news, tips, or price momentum; every decision logged with its reason, so biases can be audited after the fact. A "behavioural audit" in backtests: count trades that would have been triggered by price moves alone, and confirm the agent made none of them.

### P11. Distrust forecasts, favour policy — no market timing
Graham is sceptical of predicting growth and the market's direction, because the future is already paid for in the price when everyone expects it. Regular investing (dollar-cost averaging in Malkiel's terms) and a fixed policy beat forecasting.
- **Encode:** no forecasting module in v1 — no price-prediction model, no market-timing signal. The agent invests on a schedule / when valuation thresholds are met, and rebalances mechanically. If a prediction model is added later, it must be evaluated against the no-forecast baseline (P10's benchmark) and must clear a high bar before it can influence sizing.

### P12. Market efficiency — the Malkiel check (the null hypothesis)
Malkiel's efficient-market argument: prices already reflect all available information, short-term changes are driven by unpredictable news (a "random walk"), technical analysis fails after costs, and most active managers trail their benchmarks — in the twenty years to 2013 the S&P 500 returned 9.22% a year against 8.36% for the average equity fund, and over five years more than two-thirds of active managers trail their benchmarks. His prescription: buy the whole market through low-cost index funds, diversify across asset classes and countries, rebalance annually, keep costs and taxes down, and stay the course.
- **Encode:** (a) the agent's benchmark is a broad index (e.g. Nifty 50 / S&P 500 equivalent), reported in every backtest; (b) the agent reports returns **net of realistic costs** (brokerage, slippage, taxes) — Malkiel's point is that gross outperformance usually disappears after costs; (c) the agent's edge, if any, must come from the Graham rules (P1–P9), not from forecasting; if the Graham portfolio cannot beat the index net of costs in backtest, the honest output is to recommend the index — the agent should be able to say so.

---

## 3. What the agent will NOT do (from this study)

- No day-trading, momentum-chasing or chart-pattern signals — Graham and Malkiel both reject them, for different reasons.
- No leverage, no concentrated bets, no buying on a tip or a price move without a value case.
- No forecasting of prices or earnings growth as a core input; growth is treated conservatively and the margin of safety does the work instead.
- No copying Graham's 1973 numbers literally for Indian stocks — thresholds are parameters to be re-calibrated and backtested.

## 4. Suggested next steps for the build

1. Implement the Graham screen (P7) as a parameterised screener over Indian fundamentals data.
2. Implement the valuation + margin-of-safety entry rule (P1–P2) and the allocation/rebalance policy (P9).
3. Backtest the Graham portfolio vs the index benchmark, net of costs (P12), over multiple market regimes.
4. Add the behavioural guardrails (P10): policy file, cooldowns, decision logging, behavioural audit.
5. Read Graham Chapters 1, 4, 8 and 20 in full before finalising thresholds.

---

## Sources

Book-choice / comparison:
- Fizzread — *The Intelligent Investor vs A Random Walk Down Wall Street: Which Should You Read?* — https://www.fizzread.ai/moment/compare/a-random-walk-down-wall-street-vs-the-intelligent-investor
- Financial Talk Show — *Best Books on Stock Market Ranked by Reader* — https://www.financialtalkshow.com/blog/best-books-on-stock-market/
- Appreciate Wealth — *10 Best Stock Market Books in 2026 for Every Indian Investor* — https://appreciatewealth.com/blog/best-stock-market-books
- Shoonya — *Top 10 Stock Market Books For Beginners* — https://shoonya.com/blog/best-books-for-stock-market/
- Glen Bradford — *25 Best Value Investing Books in 2026* — https://glenbradford.com/best-value-investing-books

*The Intelligent Investor* — summaries / notes:
- Manohar Gupta — *The Intelligent Investor* (summary) — https://manohargupta.com/books/the-intelligent-investor
- Reading Ants — *The Intelligent Investor: summary* — https://readingants.com/books/the-intelligent-investor.html
- The Mdrn Urban (Faris Suhail) — *The Intelligent Investor · Book Summary* — https://farissuhail.com/the-intelligent-investor.html
- Graham Mann — *The Intelligent Investor: Summary & Key Ideas* — https://grahammann.net/book-notes/the-intelligent-investor-benjamin-graham
- StockEducation — *Intelligent Investor, Book Summary* (defensive 25–75% rule, P/E ≤ 15, P/E × P/B ≤ 22.5) — https://www.stockeducation.com/book/intelligent-investor/
- EconGlance — *Benjamin Graham's plan for ordinary investors* (50/50 plan, 10–30 companies, 5% mad-money cap) — https://econglance.com/analysis/how-benjamin-graham-invests
- Insight Books — *The Intelligent Investor Summary — Key Insights* — https://insightbooks.app/books/the-intelligent-investor

*A Random Walk Down Wall Street* — summaries (runner-up / benchmark):
- Index Fund Advisors — *A Random Walk Down Wall Street: The Time-Tested Strategy For Successful Investing* — https://www.ifa.com/book-library/2641/a_random_walk_down_wall_street__the_time_tested_strategy_for_successful_investing
- Ravi Chaudhary — *A Random Walk Down Wall Street — Malkiel* — https://www.ravichaudhary.eu/learnings/books/mind-habits-and-growth/a-random-walk-down-wall-street/

*Note on sources:* all of the above were consulted via web search on 29 December 2026. Page content was taken from search-result summaries and the linked summary pages, not from the full text of either book.

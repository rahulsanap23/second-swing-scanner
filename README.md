# second-swing-scanner

Daily NSE swing-trade screen for **stage-2 momentum leaders**, built from published research
(NSE momentum index methodology, Minervini trend template + VCP, Qullamaggie breakouts, Indian backtests).
Research notes and sources: the "Indian Swing Trading Filters" doc.

## How it runs

| When (IST) | What |
|---|---|
| 6:47 PM Mon–Fri | GitHub Action: bring NSE data up to today's close, scan every NSE stock, commit `results/` |
| 9:37 PM, 6:07 AM | Retries if NSE's files weren't available (the 6:07 AM run fails the job, and GitHub emails you, if data is still stale) |
| 7:45 AM Mon–Fri | Claude scheduled task reads `results/`, checks each shortlisted stock with the india skills (news, insider/bulk deals, results), sends the report, and republishes the Swing Pick Tracker dashboard from `results/tracker.html` |

Data: [EOD2](https://github.com/BennyThadikaran/eod2_data) (split/bonus-adjusted, updated ~weekly) plus NSE's
official daily files for the missing days (`sec_bhavdata_full`, `ind_close_all`), with Yahoo Finance as fallback.
Days appended from the daily files are not split-adjusted until EOD2 catches up; the scan flags any 15% gap.

## Files

- `fetch_data.py` – appends missing trading days to the EOD2 dataset; writes source/error details
- `screener.py` – the filters (thresholds and their sources are in the `P` dict)
- `tracker.py` – follows every stock in each day's ranked top 10 (so every stock the morning report can pick is covered): bought or not, then (DIP) close above the 10 EMA, disaster stop or Sold day 5, or (older picks) Target 1, Stop, Breakeven or Sold day 5, with scores by setup and market mood; writes `results/tracker.json` and the dashboard page `results/tracker.html` (from `tracker_template.html`). The dashboard shows the morning report's final picks by default (the morning task saves them into the dashboard as `reported.json`; days without that list fall back to GitHub's own best picks) and has an "All top 10" switch
- Tracking starts from `track_since` in `screener.py` (9 Dec 2026 scan, the first with the buy-at-the-open rule; reported from Thu 10 Dec; the 27 Nov – 8 Dec picks were cleared on 9 Dec); older scans stay in `results/history/` but aren't tracked, and the "already held" check ignores scans before `holdings_since`
- `momentum_backtest.py` – the same kind of replay for the momentum watchlist (`python3 momentum_backtest.py <eod2_dir>`)
- `backtest.py` – replays the DIP rules on every trading day since 2018 with strict fills and the tracker's exits (`python3 backtest.py <eod2_dir>`); the source of the numbers below
- `run_daily.py` – pipeline entry point (also passes the tracker's open trades to `enrich.py` so held stocks aren't picked again); skips if results are already fresh (`FORCE=1` to re-run)
- `results/status.json` – `fresh: true/false`, data date, sources used, errors
- `results/latest.json`, `results/latest.md` – today's scan (`best5`, `reserve`, `shortlist` = top 10 for the morning checks, `mood_line`); `results/history/` – one file per data date
- `results/plans/` – one plan file per shortlisted stock in the india-timemachine skill's format (entry, stop, target = the 10 EMA at the pick for DIP, 5-session time stop)

## Filters (summary)

0. Regime: Nifty 500 above its 200-day SMA and 10-day EMA above 20-day EMA → GREEN; one → YELLOW; none → RED (fewer, smaller picks).
   Breadth check (since 27 Nov 2026): breadth is WEAK when under 45% of stocks are above their 50-day average or the 10-day average of net new 52-week highs is below 0 (the index can look GREEN while most stocks fall)
1. Tradable: NSE EQ series, ≥1 year history, price ≥ ₹20, 20-day median turnover ≥ ₹2.5 cr (50× a ₹5 lakh account), circuit hits < 20% of days
2. Minervini trend template (price/50/150/200-day SMA order, 200-day rising, ≥30% above 52-week low, within 25% of high)
3. RS rating ≥ 70 (40% 3-month + 20% each 6/9/12-month return, percentile)
4. Setups: **DIP** (RSI(2) < 30 at the close: a 1–3 day dip in a trend-template leader; deepest dips ranked first), BREAKOUT (close > 21-day high on ≥1.5× volume), READY (tight base within 3% of pivot), PULLBACK (up-day bounce off a rising 20 EMA)
5. Setup types: only DIP setups are picked since 13 Nov 2026 (`setups_allowed` in `screener.py`; `None` = DIP, BREAKOUT, READY and PULLBACK, in that order). DIP stocks are ranked deepest dip first (lowest RSI(2)). Skip if results fall within 7 sessions, the stock gapped 15% in 90 days (split check), or it is already held (an open trade in the tracker)
6. Picks: 5 in GREEN, 5 at half size in YELLOW, 3 at half size in RED; at most 3 when breadth is WEAK
7. DIP plan (since 9 Dec 2026): buy at the next 9:15 OPEN if it opens no more than 1% above the signal close (`dip_entry`, `dip_open_max_gap_pct`), otherwise skip the stock that day (before 9 Dec: a LIMIT buy 2% below the close, 3% in RED, 1.25 × ATR(14) below it when breadth is WEAK); 15% disaster stop below the actual buy price placed as a GTT (`dip_stop_pct`; also sets the size: 0.5% of ₹5 lakh = ₹2,500 risk ÷ 15% ≈ ₹16.7k a position before the market-mood size cut); once the stock CLOSES above its 10-day EMA, sell at the next morning's open; if neither happens, sell at the open after day 5 (since 27 Nov 2026; before, the sale was at that close)

## Momentum watchlist (11 Dec 2026): stocks going up on heavy volume

A second, separate list in each scan (`momentum` in `latest.json`, "Momentum watchlist" in `latest.md`, top 10).
It is **watch only**: not picked, not sized, not tracked, and it does not change the DIP picks.

Rules (`mom_*` in `screener.py`): price ≥ ₹20, 20-day median turnover ≥ ₹5 cr, circuit hits < 20% of days; close above
the 20, 50 and 200-day averages with the 50 above the 200; within 5% of the 52-week high; RS rating ≥ 70 and beat the
Nifty 500 over 1 and 3 months; up today on at least 1.5× its 20-day average volume; more volume on up days than on
down days over 20 days; a staircase (each of the last three 7-session blocks made a higher high and a higher low);
not up more than 30% in a month. Ranked by RS rating + 10 × the up/down volume ratio (capped at 3).

`momentum_backtest.py` (same data, buy at the next open unless it opens > 1% above the signal close, 0.25% costs,
top 5 a day, 2018 – Dec 2026; about 2.8 stocks pass on an average day, at least one on 76% of days):

| Exit | Trades | Win | Avg / trade | 2018–22 | 2023–26 | 2025–26 | Years + |
|---|---|---|---|---|---|---|---|
| Sell at the open after day 5 | 4,270 | 47% | +0.11% | −0.03% | +0.20% | −0.08% | 4 of 9 |
| Close below 10 EMA (max 5 days) | 4,271 | 45% | +0.03% | −0.12% | +0.13% | −0.07% | 4 of 9 |
| Close below 20 EMA (max 10 days) | 4,252 | 46% | +0.17% | −0.05% | +0.32% | −0.14% | 4 of 9 |
| 7% stop (max 5 days) | 4,271 | 45% | −0.08% | −0.16% | −0.03% | −0.29% | 4 of 9 |
| Close below 20 EMA (max 20 days) | 4,228 | 38% | +0.23% | −0.15% | +0.49% | −0.58% | 5 of 9 |
| Close below 20 EMA (max 40 days) | 4,224 | 36% | +0.51% | −0.27% | +1.04% | −0.41% | 4 of 9 |
| Baseline: any uptrend stock (no volume/staircase rule), day 5 | 8,534 | 48% | −0.19% | −0.29% | −0.07% | −0.67% | 4 of 9 |

The volume and staircase rules do help (about +0.3% a trade over a plain uptrend list), but buying these for a week
is roughly break-even and lost money in 2025–26, against +0.28% a signal for the DIP rule. Same lesson as "Why DIP":
over a one-week hold, Indian stocks that just ran up on volume tend to pause. Use the list to see where the strength
is, or as a source of names to buy on a later dip (they often show up in the DIP list a few days later).

## 9 Dec 2026: buy at the open instead of a limit below the close

Live, 27 Nov – 8 Dec 2026: 1 of 47 limit orders filled. The limit sat 3–8% below the close (1.25 × ATR on
weak-breadth days, which was every day), and the dipped stocks mostly bounced the next morning, so the dashboard
showed them "up" against a price nobody could buy at. The entry is now the next 9:15 open, skipped if it opens
more than 1% above the close. The tracker replays every pick since 27 Nov with this rule.

`backtest.py`, same picks/exits/costs (strict fills, 15% stop, sell at the next open after a close above the 10 EMA
or after day 5, weak breadth = 3 picks), 2018 – Dec 2026, about 8,100–8,300 signals each:

| Entry | Fill rate | Avg / filled trade | Avg / signal | Weak-breadth days, per trade | 2025–26, per trade | Since Oct 2026, per trade | Years + (per signal) |
|---|---|---|---|---|---|---|---|
| Old: limit 2% (3% RED; weak 1.25 × ATR) | 20% | +0.98% | +0.19% | +1.50% (6% fill) | +1.05% | +1.48% | 8 of 9 |
| **New: open, skip if > 1% above the close** | 86% | +0.33% | +0.28% | +0.04% | −0.06% | −1.37% | 7 of 9 |
| Hybrid (not chosen): open ≤ 0.5% above in normal breadth, old limit in weak breadth | 38% | +0.70% | +0.27% | +1.35% | +0.56% | +0.75% | 9 of 9 |

Chosen by the user on 9 Dec 2026 knowing the trade-off: about 4× as many trades and more total profit over
2018–2026, but a much smaller edge per trade, and in weak markets like Oct–Dec 2026 the open buy has made about
nothing or lost (the deep limit was protecting against that). Watch the first 50 closed trades; to go back set
`dip_entry="limit"` in `screener.py`.

## 27 Nov 2026 fix: why the picks kept falling, and what changed

Live, 12–26 Nov 2026: 25 of 60 ideas filled; of the 13 closed, 4 won (avg −2.0%), and the 29 limit orders
that did not fill went UP (median +1.3%). Two causes, both confirmed by `backtest.py`:

1. **The limit order fills mostly on stocks that keep falling.** In the backtest too, filled stocks are a median
   −1.4% five days later while unfilled ones are +1.0%. This is the price of the discount, and the discount is
   still the edge: buying the same dips at the next open, or waiting for a bounce day, loses money (below).
2. **Weak breadth.** The Nifty 500 stayed above its 200-day average (GREEN), but only 11–47% of stocks were above
   their 50-day average through October and November, and new 52-week lows outnumbered new highs. Dips don't get
   bought back in that tape: the old rules made −1.35% a trade over Oct–Nov 2026 in the backtest, like the live result.

Strict fills (the low must trade 0.2% through the limit, or the stock opens below it), 0.25% costs, 2018 – 13 Nov 2026:

| Rules | Trades | Win | Avg / trade | 2018–22 | 2023–26 | 2025–26 | Weak breadth days | 5% worst | Years + |
|---|---|---|---|---|---|---|---|---|---|
| Old (12 Nov live): 2% limit, 12% stop | 2,777 | 57.6% | +0.23% | +0.18% | +0.30% | +0.14% | +0.02% | −12.2% | 6 of 9 |
| **New (27 Nov live)**: + breadth check (weak: 3 picks, limit 1.25 × ATR), 15% stop, skip held | 1,641 | 58.3% | **+0.66%** | +0.54% | +0.80% | +0.95% | +1.32% | −8.9% | 7 of 9 |

Orders are still placed on 93% of days (3+ a day), but fewer fill: about 0.8 trades a day instead of 1.3.

Ideas tested and rejected (avg per trade, same strict fills): buy at the next open −0.16%; wait for a close above
the prior high then buy −0.53% to −0.77%; turnover ≥ ₹10 cr 0.00%, ≥ ₹25 cr −0.14%; only the first dip day −0.04%;
limit 0.5 × ATR in all markets +0.22%; skip trading on weak days +0.47% (fewer trades than the 3-pick rule);
8% stop +0.18%; exit on a close above the prior high +0.06% better but not in both halves, so the 10 EMA exit stays.

**Sell at the next open, GTT stop, strict tracker fills (27 Nov 2026, second change).** Nobody can know the close
in time to sell at it, so the exit now happens at the 9:15 open after the signal close (or after day 5). It also
tested better: +1.01% a trade instead of +0.66% (2018–22 +0.96%, 2023–26 +1.06%), 60.6% winners, 8 of 9 years
positive. The stop is placed as a GTT (a Zerodha SL order expires at the close). The tracker now uses the same strict
fill rule as the backtest. A buy order kept open 2 or 3 days instead of 1 did worse (+0.77%, +0.68%).
Other filters tested and dropped: skip big-volume dip days (+0.05%, noise), skip stocks moving over 5–7% a day
(worse), RS 85+/90+ (worse), skip one-day drops over 6% (no change).

**Never-seen years, 2009–2017** (the rules were chosen on 2018–2026): new rules +0.57% a trade, 61% winners, 6 of 9
years positive (2010, 2011, 2015 lost); old rules +0.22%. Expect the live edge nearer +0.5% than +1.0%.

What to expect with the live rules (2018–2026 backtest, about ₹16.7k a position): about 1 in 5 limit orders fill,
roughly 14 trades a month; 61% of trades make money, 23% make over 5%, 14% lose over 5%, 2% hit the stop; about
2 months in 3 are positive; a stretch of 13 trades with 4 or fewer winners happened 8% of the time, and the longest
losing run was 13. Judge the live rules after 50 closed trades: average +0.3% or better with 55%+ winners = working.

Even with the fix, about 4 in 10 trades lose and an average loser is about −4.8%: judge the rules on 50+ closed trades,
not a week or two.

## Why DIP (13 Nov 2026 backtest, NSE daily data 2018 – Nov 2026)

The screener's rules were re-run on every trading day since 2018 (the rebuilt screen matches the live 12 Nov scan exactly) and every
trade was followed with the tracker's rules, after about 0.25% Zerodha charges a round trip:

| Rules | Trades | Win rate | Avg per trade | Years positive |
|---|---|---|---|---|
| Old: PULLBACK, buy-stop above the high, top 5 by RS, Target 1 / 7% stop / day 5 | 5,747 | 39% | −0.30% | 2 of 9 |
| New: DIP (RSI(2) < 10), limit 2% below close (3% in RED), sell on close > 10 EMA or day 5 | 2,528 | 58.5% | +0.84% | 9 of 9 |
| Live setting: same with RSI(2) < 30, top 5 by deepest dip (limit 2%) | 3,562 | 59% | +0.69% | 9 of 9 |

RSI(2) < 30 (live since 13 Nov) gives 3+ picks on about 94% of days (RSI(2) < 10: 65%) for nearly the same average: the deepest dips are still taken first and the shallower ones only fill quiet days. With it, about 35% of limit orders fill (1.6 a day), 59% of filled trades win, the middle trade ends +1.4%, an average winner +4.5% and an average loser −4.8%.
RSI(2) < 10 rules by market mood: GREEN +0.95%, YELLOW +0.89%, RED +0.21% a trade. Train 2018–22 and test 2023–26 were both positive.
About 36% of the limit orders fill (22% in RED). With the 12% disaster stop the average drops to about +0.5% a trade (a stop
costs this setup some edge, but caps the rare large loss: 1 trade in 20 lost about 10% or more without it).
Why the old rules lost: over a 1-week hold, Indian stocks that just ran up (high RSI(2), volume spikes, RS 94–99) tend to give
some of it back, while sharp dips in leaders tend to bounce. Caveats: the price data may lack delisted stocks; a limit is counted
as filled when the day's low touches it.

Note: the 13 Nov table above counted a limit as filled when the day's low touched it; `backtest.py` uses strict fills, which is why its old-rules numbers are lower.

Rules-based screen, not investment advice.

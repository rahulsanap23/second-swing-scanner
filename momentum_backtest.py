#!/usr/bin/env python3
"""Backtest the MOMENTUM watchlist (strong uptrend + heavy volume) the same way backtest.py tests DIP.

Signal at the close of day t (rules in screener.momentum_mask), buy at the next 9:15 open (skip if it opens more
than 1% above the signal close), then exit by one of the rules below. 0.25% costs a round trip. Top N a day.

Usage: python3 momentum_backtest.py <eod2_data_dir>
"""
import sys

import numpy as np
import pandas as pd

import backtest
import screener

COST = 0.25


def panels_signals(px):
    C, H, L, O, V = px["Close"], px["High"], px["Low"], px["Open"], px["Volume"]
    n500 = px["n500"]
    f = screener.momentum_frame_panel(C, H, L, V, px["EQ"], n500)
    return f


def simulate(px, sig, score, top_n=5, exit_rule="day5", max_days=5, gap_max=1.0, start="2018-01-01"):
    C, O, L = px["Close"], px["Open"], px["Low"]
    ema10 = C.ewm(span=10, adjust=False).mean()
    ema20 = C.ewm(span=20, adjust=False).mean()
    dates = C.index
    di = {d: i for i, d in enumerate(dates)}
    trades = []
    sc = score.where(sig)
    for d in dates[dates >= start]:
        i = di[d]
        if i + 1 >= len(dates):
            break
        row = sc.loc[d].dropna().sort_values(ascending=False).head(top_n)
        for s in row.index:
            c0 = C.at[d, s]
            o1 = O.iat[i + 1, C.columns.get_loc(s)]
            if not np.isfinite(o1) or o1 > c0 * (1 + gap_max / 100):
                trades.append(dict(date=d, sym=s, filled=False, ret=np.nan))
                continue
            j = C.columns.get_loc(s)
            exit_px = np.nan
            for k in range(1, max_days + 1):
                t = i + k
                if t + 1 >= len(dates):
                    break
                ck = C.iat[t, j]
                if exit_rule == "ema10" and ck < ema10.iat[t, j]:
                    exit_px = O.iat[t + 1, j]
                    break
                if exit_rule == "ema20" and ck < ema20.iat[t, j]:
                    exit_px = O.iat[t + 1, j]
                    break
                if exit_rule == "stop7" and L.iat[t, j] <= o1 * 0.93:
                    exit_px = min(o1 * 0.93, O.iat[t, j])
                    break
                if k == max_days:
                    exit_px = O.iat[t + 1, j]
            if not np.isfinite(exit_px):
                continue
            trades.append(dict(date=d, sym=s, filled=True, ret=(exit_px / o1 - 1) * 100 - COST))
    return pd.DataFrame(trades)


def summary(name, t):
    f = t[t.filled].copy()
    if f.empty:
        return f"| {name} | 0 | | | | | |"
    f["yr"] = pd.DatetimeIndex(f.date).year
    by = f.groupby("yr").ret.mean()
    sig_days = t.date.nunique()
    return (f"| {name} | {len(f):,} | {f.filled.sum() / len(t) * 100:.0f}% | {(f.ret > 0).mean() * 100:.0f}% | "
            f"{f.ret.mean():+.2f}% | {f[f.date < '2023-01-01'].ret.mean():+.2f}% | {f[f.date >= '2023-01-01'].ret.mean():+.2f}% | "
            f"{f[f.date >= '2025-01-01'].ret.mean():+.2f}% | {(by > 0).sum()} of {len(by)} | {len(f) / max(sig_days, 1):.1f} |")


if __name__ == "__main__":
    px = backtest.load_panels(sys.argv[1])
    f = panels_signals(px)
    sig, score = f["signal"], f["score"]
    print("signal days:", int((sig.sum(axis=1) > 0).sum()), "of", len(sig), "| avg signals/day",
          round(float(sig.sum(axis=1).mean()), 1))
    print("| Rules | Trades | Bought | Win | Avg/trade | 2018-22 | 2023-26 | 2025-26 | Years + | Trades/signal day |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for name, kw in [("Sell at open after day 5", dict(exit_rule="day5")),
                     ("Close below 10 EMA, max 5 days", dict(exit_rule="ema10")),
                     ("Close below 20 EMA, max 10 days", dict(exit_rule="ema20", max_days=10)),
                     ("7% stop, max 5 days", dict(exit_rule="stop7"))]:
        print(summary(name, simulate(px, sig, score, **kw)), flush=True)
    # baseline: every tradable stock in an uptrend (no volume / staircase rule), day-5 exit
    base = f["uptrend"]
    print(summary("Baseline: any uptrend stock, top 5 by RS", simulate(px, base, f["rs"], exit_rule="day5")))

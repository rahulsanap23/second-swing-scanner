#!/usr/bin/env python3
"""Daily pipeline: get NSE data up to date, run the screener, write results/.

results/status.json   did today's data arrive (fresh), which sources were used, errors
results/latest.json   full scan output (read by the Claude morning report)
results/latest.md     readable summary
results/history/      one JSON per data date
results/tracker.json  every past best-5 pick followed to Target 1 / Stop / day-5 sell (tracker.html = dashboard page)
results/plans/        one plan file per shortlisted stock, in the india-timemachine skill's plan format
Env: EOD2_DIR (default /tmp/eod2_data), FORCE=1 to re-run, FINAL_ATTEMPT=1 to fail the job if data is stale,
     TRACKER_ONLY=1 to refresh prices and rebuild only results/tracker.* (scan results untouched).
"""
import datetime as dt
import glob
import json
import os
import subprocess
import sys

import enrich
import fetch_data
import screener
import tracker

ROOT = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(ROOT, "results")
EOD2 = os.environ.get("EOD2_DIR", "/tmp/eod2_data")


def write_plans(out):
    """One india-timemachine plan file per shortlisted stock, so the morning task replays exact levels."""
    d = os.path.join(RES, "plans")
    os.makedirs(d, exist_ok=True)
    for f in glob.glob(os.path.join(d, "*.json")):
        os.remove(f)
    hold = screener.P.get("hold_sessions", 5)
    for c in out.get("shortlist") or out.get("best5") or []:
        risk = c["entry"] - c["stop"]
        if risk <= 0:
            continue
        plan = dict(symbol=c["symbol"], setup=f"second-scanner {c['setup'].lower()}", asof=out["asof"],
                    entry=round(c["entry"], 2), stop=round(c["stop"], 2), target=round(c["t1"], 2),
                    risk_per_share=round(risk, 2), risk_pct=round(risk / c["entry"] * 100, 2),
                    reward_risk=round((c["t1"] - c["entry"]) / risk, 2), max_hold_days=hold,
                    stop_rule="price:%.2f" % c["stop"], qty=int(c.get("qty") or 0))
        json.dump(plan, open(os.path.join(d, f"{c['symbol']}.json"), "w"), indent=1)


def main():
    os.makedirs(os.path.join(RES, "history"), exist_ok=True)
    status_path, latest_path = os.path.join(RES, "status.json"), os.path.join(RES, "latest.json")

    if not os.path.exists(os.path.join(EOD2, "daily")):
        subprocess.run(["git", "clone", "--depth", "1", "--quiet",
                        "https://github.com/BennyThadikaran/eod2_data.git", EOD2], check=True)

    hol, _ = fetch_data.holidays(EOD2)
    exp = fetch_data.expected_date(hol).isoformat()
    if os.environ.get("TRACKER_ONLY") == "1":    # rebuild the tracker only; scan results are left untouched
        print(json.dumps(fetch_data.update(EOD2), indent=1), flush=True)
        tr = tracker.run(EOD2)
        tracker.write(tr)
        print("Tracker:", json.dumps({k: v for k, v in tr["summary"].items() if not k.startswith("by_")}))
        return 0
    if os.path.exists(status_path) and os.environ.get("FORCE") != "1":
        st = json.load(open(status_path))
        if st.get("fresh") and st.get("data_date", "") >= exp:
            print(f"Already up to date for {exp}; nothing to do.")
            return 0

    status = fetch_data.update(EOD2)
    print(json.dumps(status, indent=1), flush=True)
    json.dump(status, open(status_path, "w"), indent=1)       # saved early so a later crash still leaves it
    prev = json.load(open(latest_path)) if os.path.exists(latest_path) else None
    out = screener.run(EOD2, prev)
    held, keep = {}, tracker.TRACK_SINCE
    try:                                       # stocks still held after today's bar: don't pick them again
        # look back 3 weeks whatever the dashboard's track_since is, so a fresh dashboard start can't hide
        # a stock bought from an earlier report
        tracker.TRACK_SINCE = max((dt.date.fromisoformat(out["asof"]) - dt.timedelta(days=21)).isoformat(),
                                  screener.P.get("holdings_since") or "0000-00-00")
        held = {t["symbol"]: t["entry_date"] for t in tracker.run(EOD2)["trades"] if t["status"] == "OPEN"}
    except Exception as e:  # noqa: BLE001
        print(f"::warning::Holdings check failed: {type(e).__name__}: {e}")
    finally:
        tracker.TRACK_SINCE = keep
    try:
        out = enrich.enrich_and_pick(out, hol, screener.P["capital"], held=held)
    except Exception as e:  # noqa: BLE001  keep the scan even if the lookups fail
        out["enrich_error"] = f"{type(e).__name__}: {e}"[:300]
        out["best5"] = [c for c in out["candidates"] if c["setup"] in enrich.SETUP_RANK][:5]
    if prev and prev.get("asof") == out["asof"]:          # same-day re-run: keep yesterday's follow-up
        out["yesterday"], out["previous_asof"] = prev.get("yesterday", []), prev.get("previous_asof")
    status["scan_asof"] = out["asof"]
    if out["asof"] < status["data_date"]:      # indices arrived but stock prices didn't
        status["fresh"] = False
        status["errors"].append(f"stock prices only up to {out['asof']}; indices up to {status['data_date']}")

    try:
        write_plans(out)
    except Exception as e:  # noqa: BLE001
        print(f"::warning::Plan files failed: {type(e).__name__}: {e}")
    json.dump(out, open(latest_path, "w"), indent=1)
    json.dump(out, open(os.path.join(RES, "history", f"{out['asof']}.json"), "w"), indent=1)
    json.dump(status, open(status_path, "w"), indent=1)
    md = screener.to_markdown(out, status)
    open(os.path.join(RES, "latest.md"), "w").write(md)
    print(md)

    try:                                       # follow every past pick to target / stop (dashboard data)
        tr = tracker.run(EOD2)
        tracker.write(tr)
        print("Tracker:", json.dumps({k: v for k, v in tr["summary"].items() if not k.startswith("by_")}))
    except Exception as e:  # noqa: BLE001  never let the tracker break the scan
        print(f"::warning::Tracker failed: {type(e).__name__}: {e}")

    if not status["fresh"] and os.environ.get("FINAL_ATTEMPT") == "1":
        print(f"::error::Data still stale: have {status['data_date']}, expected {exp}")
        return 1
    if not status["fresh"]:
        print(f"::warning::Data stale: have {status['data_date']}, expected {exp}; a later run will retry")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # record the crash so the morning report can say what went wrong
        import datetime as dt
        import traceback
        traceback.print_exc()
        os.makedirs(RES, exist_ok=True)
        path = os.path.join(RES, "status.json")
        st = json.load(open(path)) if os.path.exists(path) else {}
        st.update(fresh=False, crashed=True, crash=f"{type(e).__name__}: {e}"[:500],
                  run_at_ist=dt.datetime.now(fetch_data.IST).isoformat(timespec="minutes"))
        json.dump(st, open(path, "w"), indent=1)
        sys.exit(1)

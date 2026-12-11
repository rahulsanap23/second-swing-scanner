#!/usr/bin/env python3
"""Overnight news collector for the Top 5 Swing Picks morning task ONLY.

Independent of the Second Swing Scanner: never reads or writes results/.

Runs on GitHub Actions before 8:30 AM IST and writes one JSON file that the
morning task downloads, so paywalled or script-heavy sites don't leave gaps:

  * headlines about broker buy calls, technical picks, upgrades and targets
    (Google News search feeds plus a few outlets' own RSS feeds), last 3 days
  * promoter / insider buying and selling headlines, last 7 days
  * NSE bulk and block deals for the latest trading day (nsearchives CSVs)
  * NSE SAST Reg 29 filings, latest list (nseindia.com API; often blocked
    for data-centre IPs, then marked as failed)

Standard library only. Usage:
  python3 news-collector/collector.py --out news-collector/output   # live
  python3 news-collector/collector.py --out /tmp/x --from fixtures     # offline test
"""
import argparse, csv, email.utils, gzip, html, io, json, os, re, sys, time
import http.cookiejar, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
KEEP_DAYS = 10  # dated copies kept in history/

# (feed id, Google News query, look-back days, group)
GN_QUERIES = [
    ("gn_stocks_to_buy", '"stocks to buy" today', 3, "calls"),
    ("gn_stocks_week", '"stocks to buy" this week', 3, "calls"),
    ("gn_technical", "technical picks stocks target stop loss", 3, "calls"),
    ("gn_short_term", "short term stock picks buy target stop loss", 3, "calls"),
    ("gn_buy_target_sl", "buy target stop loss NSE", 3, "calls"),
    ("gn_brokerage_radar", "brokerage radar", 3, "calls"),
    ("gn_brokerages", "brokerages price target buy rating stock", 3, "calls"),
    ("gn_upgrade", "upgrades to buy target price brokerage India", 3, "calls"),
    ("gn_initiates", "initiates coverage buy target price India", 3, "calls"),
    ("gn_raises_target", "raises target price buy India stock", 3, "calls"),
    ("gn_motilal", "Motilal Oswal buy target price", 3, "calls"),
    ("gn_jefferies", "Jefferies buy target price India stock", 3, "calls"),
    ("gn_morgan_stanley", "Morgan Stanley overweight target India stock", 3, "calls"),
    ("gn_promoter_buy", "promoter buys shares open market", 7, "insider"),
    ("gn_promoter_stake", "promoter increases stake", 7, "insider"),
    ("gn_insider_buying", "insider buying NSE shares", 7, "insider"),
    ("gn_promoter_sell", "promoter sells stake", 7, "insider"),
    ("gn_pledge", "pledge invoked shares promoter", 7, "insider"),
    ("gn_bulk_deal", "bulk deal buys stake NSE", 3, "insider"),
]

# Outlets' own RSS feeds: best effort, failures are recorded, never fatal.
OUTLET_FEEDS = [
    ("mc_buzzing", "Moneycontrol", "https://www.moneycontrol.com/rss/buzzingstocks.xml", "calls"),
    ("mc_markets", "Moneycontrol", "https://www.moneycontrol.com/rss/marketreports.xml", "calls"),
    ("et_recos", "Economic Times", "https://economictimes.indiatimes.com/markets/stocks/recos/rssfeeds/3053611.cms", "calls"),
    ("et_markets", "Economic Times", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms", "calls"),
    ("bs_markets", "Business Standard", "https://www.business-standard.com/rss/markets-106.rss", "calls"),
    ("mint_markets", "Mint", "https://www.livemint.com/rss/markets", "calls"),
    ("cnbctv18_market", "CNBC-TV18", "https://www.cnbctv18.com/commonfeeds/v1/cne/rss/market.xml", "calls"),
]

# Words that mark a headline as relevant (outlet feeds carry everything).
RELEVANT = re.compile(
    r"\b(buy|sell|target|stop[- ]?loss|upgrade|downgrade|initiat|overweight|underweight|outperform|"
    r"accumulate|reduce|brokerages?|picks?|stocks? to (buy|watch)|technical|breakout|promoters?|insiders?|"
    r"stakes?|pledged?|bulk deals?|block deals?|ratings?)\b", re.I)

USD = re.compile(r"(\$\s?\d|\bUS\$|\bNYSE\b|\bNasdaq\b|\bS&P 500\b|\bDow\b)", re.I)

TAGS = [
    ("picks", r"\b(stocks? to (buy|watch)|picks?|buy calls?|trading ideas?|recommend\w*)\b"),
    ("technical", r"\b(technical|stop[- ]?loss|breakout|chart|support|resistance|short[- ]term|momentum|stock of the day)\b"),
    ("research", r"\b(initiat\w*|upgrade\w*|downgrade\w*|overweight|underweight|outperform|price target|target price|coverage|rating)\b"),
    ("upgrade", r"\b(upgrade\w*|initiat\w*|raises? target|hikes? target|ups target)\b"),
    ("negative", r"\b(downgrade\w*|cuts? target|sell rating|underweight|reduce rating)\b"),
    ("insider_buy", r"\b(promoters?|director|insider)\b[^.;|]{0,60}?\b(buy|buys|bought|acquir\w*|purchas\w*|increas\w*|rais\w*|hikes?|ups)\b|\binsider buying\b|\bopen[- ]market purchase\b"),
    ("insider_sell", r"\b(promoters?|director|insider)\b[^.;|]{0,60}?\b(sells?|sold|offload\w*|cuts?|trims?|pares?|dilut\w*|offers?)\b|\bstake sale\b|\boffer for sale\b|\bOFS\b|\bpledge\w*\b[^.;|]{0,20}invo\w*|\binvok\w* pledge"),
    ("deal", r"\b(bulk deal|block deal)\b"),
]
TAGS = [(t, re.compile(p, re.I)) for t, p in TAGS]

OFFLINE = None  # folder of saved responses for tests


def fetch(url, headers=None, opener=None, timeout=25, tries=2):
    if OFFLINE is not None:
        name = re.sub(r"[^A-Za-z0-9]+", "_", url)[:150]
        p = os.path.join(OFFLINE, name)
        if not os.path.exists(p):
            raise RuntimeError("offline: no fixture " + name)
        return open(p, "rb").read()
    h = {"User-Agent": UA, "Accept": "*/*", "Accept-Encoding": "gzip", "Accept-Language": "en-IN,en;q=0.9"}
    h.update(headers or {})
    err = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=h)
            r = (opener or urllib.request.build_opener()).open(req, timeout=timeout)
            data = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                data = gzip.decompress(data)
            return data
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(2 + 3 * i)
    raise RuntimeError(str(err))


def clean(s):
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    return re.sub(r"\s+", " ", s).strip()


def parse_date(s):
    if not s:
        return None
    try:
        d = email.utils.parsedate_to_datetime(s.strip())
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(IST)


def parse_rss_loose(data):
    """Regex fallback for feeds with broken XML (e.g. stray & or control characters)."""
    text = data.decode("utf-8", "replace") if isinstance(data, bytes) else data
    out = []
    for block in re.findall(r"<item\b.*?</item>", text, re.S | re.I):
        def tag(n):
            m = re.search(r"<%s\b[^>]*>(.*?)</%s>" % (n, n), block, re.S | re.I)
            v = m.group(1) if m else ""
            return re.sub(r"^\s*<!\[CDATA\[(.*)\]\]>\s*$", r"\1", v, flags=re.S)
        out.append((clean(tag("title")), clean(tag("link")), parse_date(clean(tag("pubDate"))),
                    clean(tag("source")), clean(tag("description"))[:300]))
    return out


def parse_rss(data):
    """Return [(title, link, published_dt, outlet, summary)] from RSS 2.0 or Atom."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return parse_rss_loose(data)
    out = []
    for it in root.iter():
        tag = it.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        get = lambda n: next((c for c in it if c.tag.split("}")[-1] == n), None)  # noqa: E731
        t, l = get("title"), get("link")
        link = (l.text or l.get("href") or "") if l is not None else ""
        pub = get("pubDate") if get("pubDate") is not None else (get("published") if get("published") is not None else get("updated"))
        src = get("source")
        desc = get("description") if get("description") is not None else get("summary")
        out.append((clean(t.text if t is not None else ""), link.strip(), parse_date(pub.text if pub is not None else None),
                    clean(src.text) if src is not None else "", clean(desc.text if desc is not None else "")[:300]))
    return out


def tags_for(text):
    return [t for t, rx in TAGS if rx.search(text)]


def collect_news(now, status):
    items, seen = [], {}
    def add(feed, group, title, link, pub, outlet, summary, days):
        if not title or pub is None or pub < now - timedelta(days=days) or pub > now + timedelta(hours=1):
            return
        if USD.search(title) or not (RELEVANT.search(title + " " + summary) or tags_for(title + " " + summary)):
            return
        outlet_from_title = ""
        m = re.match(r"^(.*) - ([^-]{2,60})$", title)
        if feed.startswith("gn_") and m:  # Google News titles end with " - Outlet"
            title, outlet_from_title = m.group(1).strip(), m.group(2).strip()
        outlet = outlet or outlet_from_title
        key = re.sub(r"\W+", "", title.lower())[:120]
        if key in seen:
            it = items[seen[key]]
            if feed not in it["feeds"]:
                it["feeds"].append(feed)
            return
        seen[key] = len(items)
        items.append({"title": title, "outlet": outlet, "link": link,
                      "published_ist": pub.strftime("%Y-%m-%d %H:%M"), "group": group,
                      "tags": tags_for(title + " " + summary), "summary": summary, "feeds": [feed]})

    for fid, q, days, group in GN_QUERIES:
        url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(f"{q} when:{days}d")
               + "&hl=en-IN&gl=IN&ceid=IN:en")
        try:
            rows = parse_rss(fetch(url))
            for title, link, pub, outlet, summary in rows:
                add(fid, group, title, link, pub, outlet, "", days)
            status["feeds"][fid] = {"ok": True, "items": len(rows)}
        except Exception as e:  # noqa: BLE001
            status["feeds"][fid] = {"ok": False, "error": str(e)[:200]}
        time.sleep(1.0)

    for fid, outlet, url, group in OUTLET_FEEDS:
        try:
            rows = parse_rss(fetch(url))
            kept = 0
            for title, link, pub, _src, summary in rows:
                before = len(items)
                add(fid, group, title, link, pub, outlet, summary, 3)
                kept += len(items) > before
            status["feeds"][fid] = {"ok": True, "items": len(rows), "relevant": kept}
        except Exception as e:  # noqa: BLE001
            status["feeds"][fid] = {"ok": False, "error": str(e)[:200]}

    items.sort(key=lambda x: x["published_ist"], reverse=True)
    return items


def num(s):
    try:
        return float(str(s).replace(",", "").strip())
    except ValueError:
        return None


def collect_deals(status):
    deals = []
    for kind, url in (("bulk", "https://nsearchives.nseindia.com/content/equities/bulk.csv"),
                      ("block", "https://nsearchives.nseindia.com/content/equities/block.csv")):
        try:
            text = fetch(url, {"Referer": "https://www.nseindia.com/"}).decode("utf-8", "replace")
            rows = list(csv.DictReader(io.StringIO(text)))
            for r in rows:
                r = {k.strip().lower(): (v or "").strip() for k, v in r.items() if k}
                g = lambda *ks: next((r[k] for k in r for kk in ks if kk in k), "")  # noqa: E731
                qty, price = num(g("quantity")), num(g("price"))
                deals.append({"kind": kind, "date": g("date"), "symbol": g("symbol"), "name": g("security name"),
                              "client": g("client"), "side": g("buy/sell", "buy / sell"), "qty": qty, "price": price,
                              "value_cr": round(qty * price / 1e7, 2) if qty and price else None})
            status["feeds"]["nse_" + kind] = {"ok": True, "items": len(rows)}
        except Exception as e:  # noqa: BLE001
            status["feeds"]["nse_" + kind] = {"ok": False, "error": str(e)[:200]}
    deals.sort(key=lambda d: d["value_cr"] or 0, reverse=True)
    return deals


def collect_sast(now, status):
    if OFFLINE is not None:
        opener = None
    else:
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    base = "https://www.nseindia.com"
    hdr = {"Referer": base + "/companies-listing/corporate-filings-regulation-29", "Accept": "application/json,*/*"}
    try:
        if opener is not None:
            try:
                fetch(base + "/companies-listing/corporate-filings-regulation-29", opener=opener, tries=1)
            except Exception:  # noqa: BLE001
                pass
            time.sleep(1.5)
        data = json.loads(fetch(f"{base}/api/corporate-sast-reg29?index=equities", hdr, opener=opener))
        rows = data.get("data", data) if isinstance(data, dict) else data
        out = []
        for r in rows or []:
            if not isinstance(r, dict) or not r.get("symbol"):
                continue
            kind = (r.get("acqSaleType") or "").strip()
            out.append({"symbol": str(r.get("symbol")).upper(), "company": r.get("company"), "who": r.get("acquirerName"),
                        "promoter": str(r.get("promoterType") or "").upper() == "Y", "kind": kind,
                        "mode": r.get("acquisitionMode"),
                        "shares": num(r.get("noOfShareAcq") if kind.lower().startswith("acq") else r.get("noOfShareSale")),
                        "pct": num(r.get("totAcqShare") or r.get("totAcqDiluted") or ""),
                        "period": r.get("acquirerDate"), "disclosed": r.get("timestamp") or r.get("sysTime"),
                        "link": r.get("attachement") or r.get("attachment")})
        status["feeds"]["nse_sast"] = {"ok": True, "items": len(out)}
        return out
    except Exception as e:  # noqa: BLE001
        status["feeds"]["nse_sast"] = {"ok": False, "error": str(e)[:200]}
        return []


def main():
    global OFFLINE
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--from", dest="offline")
    a = ap.parse_args()
    OFFLINE = a.offline
    now = datetime.now(IST)
    status = {"run_ist": now.strftime("%Y-%m-%d %H:%M"), "feeds": {}}
    news = collect_news(now, status)
    deals = collect_deals(status)
    sast = collect_sast(now, status)
    ok = sum(1 for f in status["feeds"].values() if f["ok"])
    status["summary"] = f"{ok}/{len(status['feeds'])} feeds ok; {len(news)} headlines; {len(deals)} deals; {len(sast)} SAST filings"
    doc = {"generated_ist": status["run_ist"], "about": "Headlines and NSE disclosures for the Top 5 Swing Picks task. "
           "Headlines are pointers: open the link for the actual levels. Deals are the latest NSE trading day.",
           "status": status, "headlines": news, "deals": deals, "sast": sast}
    os.makedirs(os.path.join(a.out, "history"), exist_ok=True)
    with open(os.path.join(a.out, "latest.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    with open(os.path.join(a.out, "history", now.strftime("%Y-%m-%d_%H%M") + ".json"), "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    hist = sorted(os.listdir(os.path.join(a.out, "history")))
    cutoff = (now - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    for h in hist:
        if h[:10] < cutoff:
            os.remove(os.path.join(a.out, "history", h))
    print(status["summary"])
    for k, v in status["feeds"].items():
        if not v["ok"]:
            print("FAILED", k, v["error"])
    # Exit 0 even when some feeds fail; fail only if nothing at all came back.
    sys.exit(0 if (news or deals) else 1)


if __name__ == "__main__":
    main()

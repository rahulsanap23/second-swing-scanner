# News collector (for the Top 5 Swing Picks task only)

Independent of the Second Swing Scanner in this repo:

- It feeds only the weekday 8:30 AM IST "Top 5 Swing Picks" Claude task.
- It never reads or writes `results/`, and the scanner and its morning report never
  read `news-collector/`.
- Its own workflow (`.github/workflows/news-collector.yml`) commits only
  `news-collector/output/`.

GitHub Actions runs `collector.py` at 6:31 AM, 7:37 AM and 8:13 PM IST (times sit
between the scanner's runs), and commits `news-collector/output/latest.json` plus
dated copies in `news-collector/output/history/` (kept 10 days).

`latest.json` holds:

- `headlines`: broker buy calls, technical picks, upgrades, new coverage, target
  changes, and promoter/insider buying or selling, from Google News search feeds and
  a few outlets' RSS feeds. Each has title, outlet, link, IST publish time and tags
  (`picks`, `technical`, `research`, `upgrade`, `negative`, `insider_buy`,
  `insider_sell`, `deal`). Headlines are pointers; the morning task opens the
  articles for the actual levels.
- `deals`: NSE bulk and block deals for the latest trading day, largest first.
- `sast`: NSE SAST Reg 29 filings (nseindia.com often blocks data-centre IPs, so
  this can be empty; `status.feeds.nse_sast` says so).
- `status`: which feeds worked on this run.

Standard library only; no secrets. Offline test with saved responses:
`python3 news-collector/collector.py --out /tmp/out --from <fixtures folder>`.
Run it by hand from the Actions tab ("news-collector" → "Run workflow").

"""Download NSE end-of-day files into data/raw/.

Files (all public, from nsearchives.nseindia.com):
  fo/      F&O bhavcopy (UDiFF format)            BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv.zip
  cm/      Cash-market bhavcopy (UDiFF format)    BhavCopy_NSE_CM_0_0_0_YYYYMMDD_F_0000.csv.zip
  deliv/   Full bhavcopy with delivery qty/%      sec_bhavdata_full_DDMMYYYY.csv
  index/   Closing values of all NSE indices      ind_close_all_DDMMYYYY.csv

Usage:
  python pipeline/fetch_nse.py                  # last 10 calendar days
  python pipeline/fetch_nse.py --days 400       # backfill ~16 months
  python pipeline/fetch_nse.py --start 2026-01-01 --end 2026-03-31

Already-downloaded days are skipped; holidays (404) are remembered so they are not retried.
"""
import argparse
import datetime as dt
import json
import sys
import time

import requests

from config import DAILY_OC, RAW, ROOT

BASE = "https://nsearchives.nseindia.com"
SOURCES = {
    "fo": lambda d: f"{BASE}/content/fo/BhavCopy_NSE_FO_0_0_0_{d:%Y%m%d}_F_0000.csv.zip",
    "cm": lambda d: f"{BASE}/content/cm/BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv.zip",
    "deliv": lambda d: f"{BASE}/products/content/sec_bhavdata_full_{d:%d%m%Y}.csv",
    "index": lambda d: f"{BASE}/content/indices/ind_close_all_{d:%d%m%Y}.csv",
}
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}
MISSING_FILE = ROOT / "data" / "missing.json"
DAILY = ROOT / "data" / "daily"


def session():
    s = requests.Session()
    s.headers.update(HEADERS)
    try:  # warm-up for cookies; harmless if it fails
        s.get("https://www.nseindia.com", timeout=10)
    except requests.RequestException:
        pass
    return s


def target_path(kind, d):
    ext = ".csv.zip" if kind in ("fo", "cm") else ".csv"
    return RAW / kind / f"{d:%Y-%m-%d}{ext}"


def fetch_day(s, d, missing):
    got = {}
    already_summarised = (DAILY / f"{d:%Y-%m-%d}.csv.gz").exists()
    chain_cached = (DAILY_OC / f"{d:%Y-%m-%d}.json.gz").exists()
    if already_summarised and chain_cached:
        return got
    for kind, url_fn in SOURCES.items():
        if already_summarised and kind != "fo":
            continue  # only the option chain cache is still missing -- just need the fo file
        path = target_path(kind, d)
        key = f"{kind}:{d:%Y-%m-%d}"
        if path.exists() or key in missing:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        url = url_fn(d)
        for attempt in range(3):
            try:
                r = s.get(url, timeout=30)
            except requests.RequestException as e:
                print(f"  {kind} {d}: network error ({e}); retry {attempt + 1}")
                time.sleep(2 + attempt * 3)
                continue
            if r.status_code == 200 and len(r.content) > 200:
                path.write_bytes(r.content)
                got[kind] = len(r.content)
                break
            if r.status_code == 404:
                missing.add(key)
                break
            print(f"  {kind} {d}: HTTP {r.status_code}; retry {attempt + 1}")
            time.sleep(2 + attempt * 3)
        time.sleep(0.4)  # be polite
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=10, help="calendar days back from today")
    ap.add_argument("--start")
    ap.add_argument("--end")
    a = ap.parse_args()

    today = dt.date.today()
    end = dt.date.fromisoformat(a.end) if a.end else today
    start = dt.date.fromisoformat(a.start) if a.start else end - dt.timedelta(days=a.days)

    missing = set(json.loads(MISSING_FILE.read_text())) if MISSING_FILE.exists() else set()
    # don't remember "missing" for the last 2 days: files may simply not be published yet
    recent = {f"{k}:{(today - dt.timedelta(days=i)):%Y-%m-%d}" for k in SOURCES for i in range(3)}
    missing -= recent

    s = session()
    d, n_ok = start, 0
    while d <= end:
        if d.weekday() < 5:
            got = fetch_day(s, d, missing)
            if got:
                n_ok += 1
                print(f"{d}: " + ", ".join(f"{k} {v // 1024} KB" for k, v in got.items()))
        d += dt.timedelta(days=1)

    MISSING_FILE.parent.mkdir(parents=True, exist_ok=True)
    MISSING_FILE.write_text(json.dumps(sorted(missing)))
    print(f"Done. New trading days downloaded: {n_ok}")
    have_fo = list((RAW / "fo").glob("*.zip")) if (RAW / "fo").exists() else []
    if not have_fo and not list(DAILY.glob("*.csv.gz")):
        print("WARNING: no F&O files present. NSE may be blocking this network.", file=sys.stderr)
        sys.exit(2)


BAN_URL = "https://nseindia.com/content/fo/fo_secban.csv"
BAN_FILE = ROOT / "data" / "banlist.json"


def fetch_ban_list(s=None):
    """Download today's F&O ban list from NSE and save to data/banlist.json.

    Returns list of banned symbols (may be empty on non-trading days).
    """
    close_session = False
    if s is None:
        s = session()
        close_session = True
    banned = []
    try:
        r = s.get(BAN_URL, timeout=15)
        if r.status_code == 200 and r.text.strip():
            # First non-empty, non-header line contains symbols comma-separated
            # Format varies: sometimes one per line, sometimes comma-separated list
            lines = [l.strip() for l in r.text.strip().splitlines() if l.strip()]
            # Skip header line if it looks like text (contains letters but not like a ticker)
            for line in lines:
                parts = [p.strip() for p in line.split(',') if p.strip()]
                for sym in parts:
                    # Skip header words
                    if sym.upper() in ('SYMBOL', 'SCRIP', 'NAME', 'SECURITY') or not sym:
                        continue
                    if re.match(r'^[A-Z0-9&\-]{2,20}$', sym.upper()):
                        banned.append(sym.upper())
            banned = list(dict.fromkeys(banned))  # deduplicate, preserve order
    except Exception as e:
        print(f"Ban list fetch failed: {e}", file=sys.stderr)
    BAN_FILE.parent.mkdir(parents=True, exist_ok=True)
    BAN_FILE.write_text(json.dumps({
        "date": dt.date.today().isoformat(),
        "banned": banned
    }))
    print(f"Ban list: {len(banned)} stocks banned today" if banned else "Ban list: none banned (or fetch failed)")
    return banned


if __name__ == "__main__":
    main()
    fetch_ban_list()

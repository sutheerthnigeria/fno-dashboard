"""Backfill long-horizon daily price history (cash-market close + Nifty 50 index close) for
every F&O stock, going back several years.

Why this exists: the day-by-day F&O panel in data/daily/ only goes back to when this
dashboard started tracking F&O (Oct 2025) -- not enough history for 1Y/5Y returns, CAGR,
beta, or indicator backtests that need hundreds of bars of warmup (e.g. a 400-day EMA).
NSE's cash-market bhavcopy and index-close files exist for every past trading day, so we
walk back day by day and extract just the one number per symbol we actually need (closing
price + volume), rather than keeping the raw files around.

Two NSE bhavcopy eras for the cash market:
  - UDiFF (29 Jul 2024 onwards): BhavCopy_NSE_CM_0_0_0_YYYYMMDD_F_0000.csv.zip
  - Legacy (before that):        content/historical/EQUITIES/YYYY/MON/cmDDMONYYYYbhav.csv.zip
Both column layouts are handled by build.read_cm() already (it maps both naming schemes), so
this script only needs to point at the right URL for the date and hand the bytes to it.
Index closing values (content/indices/ind_close_all_DDMMYYYY.csv) use one stable format
across the whole period and are handled by build.read_index().

Unlike fetch_nse.py, raw files here are parsed immediately in-memory and NOT kept or
committed -- only the compact data/price_history/*.json output is. Keeping years of daily
zips around would bloat the repo for no benefit (same files are re-derivable from NSE
archives at any time).

Usage:
  python pipeline/fetch_price_history.py --years 6     # backfill ~6 years (first run)
  python pipeline/fetch_price_history.py                # incremental: only new days since last run
  python pipeline/fetch_price_history.py --symbols RELIANCE,TCS --years 1   # subset, for testing
"""
import argparse
import datetime as dt
import io
import json
import sys
import time
import zipfile

import pandas as pd
import requests

sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
from build import read_cm, read_index                      # noqa: E402
from config import BENCHMARK, ROOT, SITE_DATA               # noqa: E402
from fetch_nse import HEADERS                                # noqa: E402

PRICE_HIST = ROOT / "data" / "price_history"
MISSING_FILE = PRICE_HIST / "_missing.json"
META_FILE = PRICE_HIST / "_meta.json"
BENCH_SYM = "NIFTY50"

UDIFF_BASE = "https://nsearchives.nseindia.com"
UDIFF_CUTOVER = dt.date(2024, 7, 29)   # NSE switched the CM bhavcopy to UDiFF on this date


def cm_url(d: dt.date) -> str:
    if d >= UDIFF_CUTOVER:
        return f"{UDIFF_BASE}/content/cm/BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"
    mon = d.strftime("%b").upper()
    return f"{UDIFF_BASE}/content/historical/EQUITIES/{d:%Y}/{mon}/cm{d:%d}{mon}{d:%Y}bhav.csv.zip"


def index_url(d: dt.date) -> str:
    return f"{UDIFF_BASE}/content/indices/ind_close_all_{d:%d%m%Y}.csv"


def session() -> requests.Session:
    s = requests.Session()
    s.headers.update(HEADERS)
    try:
        s.get("https://www.nseindia.com", timeout=10)
    except requests.RequestException:
        pass
    return s


def _get(s: requests.Session, url: str, retries=3):
    for attempt in range(retries):
        try:
            r = s.get(url, timeout=30)
        except requests.RequestException as e:
            time.sleep(1.5 + attempt * 2)
            continue
        if r.status_code == 200 and len(r.content) > 200:
            return r.content
        if r.status_code == 404:
            return None
        time.sleep(1.5 + attempt * 2)
    return None


def fetch_day(s: requests.Session, d: dt.date, symbols: set[str]):
    """Returns ({sym: (close, volume)}, nifty50_close) for one trading day, or (None, None)
    if neither file was available (e.g. a holiday the weekday check didn't catch)."""
    cm_bytes = _get(s, cm_url(d))
    rows = {}
    if cm_bytes:
        try:
            with zipfile.ZipFile(io.BytesIO(cm_bytes)) as z:
                name = [n for n in z.namelist() if n.lower().endswith(".csv")][0]
                tmp = io.BytesIO(z.read(name))
            df = read_cm(_TmpPath(tmp))
            df = df[df["sym"].isin(symbols)]
            rows = {r.sym: (r.close, r.volume) for r in df.itertuples()}
        except Exception as e:
            print(f"  {d}: cm parse failed ({e})")

    ix_bytes = _get(s, index_url(d))
    bench = None
    if ix_bytes:
        try:
            bench = read_index(_TmpPath(io.BytesIO(ix_bytes))).get(BENCHMARK)
        except Exception as e:
            print(f"  {d}: index parse failed ({e})")

    return rows, bench


class _TmpPath:
    """Lets read_cm()/read_index() (which expect a Path with .suffix and .read_bytes()) work
    directly on in-memory bytes without touching disk."""
    def __init__(self, buf: io.BytesIO):
        self._buf = buf
        self.suffix = ".csv"

    def read_bytes(self):
        return self._buf.getvalue()


def get_symbols() -> list[str]:
    latest = SITE_DATA / "latest.json"
    if not latest.exists():
        print("site/data/latest.json not found -- run pipeline/build.py first", file=sys.stderr)
        sys.exit(1)
    return sorted({r["sym"] for r in json.loads(latest.read_text())})


def load_series(sym: str) -> dict:
    p = PRICE_HIST / f"{sym}.json"
    if p.exists():
        return json.loads(p.read_text())
    return {"dates": [], "close": [], "volume": []}


def save_series(sym: str, series: dict):
    PRICE_HIST.mkdir(parents=True, exist_ok=True)
    (PRICE_HIST / f"{sym}.json").write_text(json.dumps(series, separators=(",", ":")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=float, default=None,
                     help="How many years back to backfill (first run). Default: incremental only.")
    ap.add_argument("--symbols", help="Comma-separated subset, for testing")
    a = ap.parse_args()

    symbols = [x.strip() for x in a.symbols.split(",")] if a.symbols else get_symbols()
    sym_set = set(symbols) | {BENCH_SYM}

    meta = json.loads(META_FILE.read_text()) if META_FILE.exists() else {}
    missing = set(json.loads(MISSING_FILE.read_text())) if MISSING_FILE.exists() else set()

    today = dt.date.today()
    if a.years:
        start = today - dt.timedelta(days=int(a.years * 365.25))
    elif meta.get("last_date"):
        start = dt.date.fromisoformat(meta["last_date"]) + dt.timedelta(days=1)
    else:
        start = today - dt.timedelta(days=365)  # sane default if no history and no --years given
    end = today - dt.timedelta(days=1)  # today's bhavcopy isn't out yet

    if start > end:
        print("Nothing to do (already up to date).")
        return

    print(f"Backfilling price history {start} .. {end} for {len(symbols)} symbols")

    series = {sym: load_series(sym) for sym in symbols}
    bench_series = load_series(BENCH_SYM)
    have_dates = set(series[symbols[0]]["dates"]) if symbols else set()

    s = session()
    d, n_ok, n_404 = start, 0, 0
    while d <= end:
        if d.weekday() >= 5:
            d += dt.timedelta(days=1)
            continue
        ds = d.isoformat()
        key = f"cm:{ds}"
        if ds in have_dates or key in missing:
            d += dt.timedelta(days=1)
            continue
        rows, bench = fetch_day(s, d, sym_set)
        if not rows and bench is None:
            missing.add(key)
            n_404 += 1
            d += dt.timedelta(days=1)
            continue
        for sym in symbols:
            hit = rows.get(sym)
            series[sym]["dates"].append(ds)
            series[sym]["close"].append(hit[0] if hit else None)
            series[sym]["volume"].append(hit[1] if hit else None)
        bench_series["dates"].append(ds)
        bench_series["close"].append(bench)
        n_ok += 1
        if n_ok % 50 == 0:
            print(f"  {ds}: {n_ok} days done so far")
        time.sleep(0.3)
        d += dt.timedelta(days=1)

    for sym in symbols:
        save_series(sym, series[sym])
    save_series(BENCH_SYM, bench_series)

    META_FILE.write_text(json.dumps({"last_date": end.isoformat()}))
    MISSING_FILE.write_text(json.dumps(sorted(missing)))
    print(f"Done. {n_ok} trading days fetched, {n_404} not found (holidays or not yet archived).")


if __name__ == "__main__":
    main()

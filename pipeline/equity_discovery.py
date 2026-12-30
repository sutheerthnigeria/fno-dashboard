"""Build an NSE EQ universe cache and weekly research candidates from daily bhavcopies."""
import argparse
import datetime as dt
import gzip
import io
import json
import time
import zipfile
from pathlib import Path

import pandas as pd
import requests

from build import read_cm
from config import ROOT, SITE_DATA
from fetch_nse import HEADERS
from fetch_price_history import cm_url
from weekly_discovery import update

CACHE = ROOT / "data" / "equity_discovery"
FUNDAMENTALS = ROOT / "data" / "discovery_fundamentals.csv"


class BytesPath:
    suffix = ".zip"

    def __init__(self, data):
        self.data = data

    def read_bytes(self):
        return self.data

    def namelist(self):
        return zipfile.ZipFile(io.BytesIO(self.data)).namelist()


def parse_zip(raw):
    # read_cm accepts filesystem paths. Parse the CSV inside the zip in memory.
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        class CsvBytes:
            suffix = ".csv"
            def read_bytes(self):
                return z.read(name)
        frame = read_cm(CsvBytes())
    return frame[["sym", "close", "volume"]].dropna().drop_duplicates("sym", keep="last")


def save_day(day, frame):
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / (day.isoformat() + ".csv.gz")
    tmp = path.with_suffix(".tmp")
    frame.to_csv(tmp, index=False, compression="gzip")
    tmp.replace(path)


def load_panel(as_of):
    frames = []
    for path in sorted(CACHE.glob("????-??-??.csv.gz")):
        day = path.name[:10]
        if day > as_of:
            continue
        frame = pd.read_csv(path, dtype={"sym": str})
        frame["date"] = day
        frames.append(frame)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def make_rows(panel, metadata, as_of, bench=None, fundamentals=None):
    """Calculate trailing metrics using only observations available by as_of."""
    if panel.empty:
        return []
    bench_ret = None
    if bench:
        b = bench
        series = pd.Series(b["close"], index=b["dates"], dtype=float).sort_index().loc[:as_of].dropna()
        if len(series) >= 22 and series.index[-1] == as_of:
            bench_ret = (series.iloc[-1] / series.iloc[-22] - 1) * 100
    rows = []
    for sym, group in panel.groupby("sym"):
        group = group.sort_values("date").drop_duplicates("date")
        if group.date.iloc[-1] != as_of:
            continue
        close = group.close.astype(float)
        vol = group.volume.astype(float)
        if len(close) < 50 or close.iloc[-1] <= 0:
            continue
        price = close.iloc[-1]
        delta = close.diff()
        gain = delta.clip(lower=0).rolling(14).mean().iloc[-1]
        loss = (-delta.clip(upper=0)).rolling(14).mean().iloc[-1]
        rsi = (100 if gain > 0 else 50) if loss == 0 else 100 - 100 / (1 + gain / loss)
        ret = (price / close.iloc[-22] - 1) * 100
        avgvol = vol.iloc[-21:-1].mean()
        high = (price / close.tail(252).max() - 1) * 100 if len(close) >= 252 else None
        sma200 = bool(price > close.tail(200).mean()) if len(close) >= 200 else None
        m = metadata.get(sym, {})
        fin = (fundamentals or {}).get(sym, {})
        rows.append({
            "sym": sym, "name": m.get("name", sym), "sector": m.get("sector", "Unclassified"),
            "in_fno": sym in metadata,
            "fundamentals": fin,
            "close": round(price, 2), "rsi": round(rsi, 2),
            "turnover_cr": round((close * vol).tail(20).mean() / 1e7, 2),
            "above_sma50": bool(price > close.tail(50).mean()), "above_sma200": sma200,
            "vol_mult": round(vol.iloc[-1] / avgvol, 3) if avgvol > 0 else None,
            "dist_hi52": round(high, 2) if high is not None else None,
            "rs_1m": round(ret - bench_ret, 2) if bench_ret is not None else None,
            # A calendar-year CAGR requires a deep history. Never extrapolate.
            "cagr_3y_pct": long_cagr(group, price),
        })
    return rows


def long_cagr(group, price):
    dates = pd.to_datetime(group.date)
    cutoff = dates.iloc[-1] - pd.Timedelta(days=365.25 * 3)
    older = group.loc[dates <= cutoff]
    if older.empty or older.close.iloc[-1] <= 0:
        return None
    years = (dates.iloc[-1] - pd.Timestamp(older.date.iloc[-1])).days / 365.25
    return round(((price / older.close.iloc[-1]) ** (1 / years) - 1) * 100, 2)


def load_fundamentals(as_of):
    if not FUNDAMENTALS.exists():
        return {}
    frame = pd.read_csv(FUNDAMENTALS, dtype={"symbol": str})
    result = {}
    for _, row in frame.iterrows():
        try:
            date = dt.date.fromisoformat(str(row["as_of"]))
            age = (dt.date.fromisoformat(as_of) - date).days
            if not 0 <= age <= 180:
                continue
            values = {k: float(row[k]) for k in ("roce_pct", "debt_equity", "revenue_cagr_3y_pct", "pe")}
            import math
            if not all(math.isfinite(v) for v in values.values()):
                continue
            sym = str(row["symbol"]).strip().upper()
            if sym and (sym not in result or str(date) > result[sym]["as_of"]):
                result[sym] = dict(values, as_of=str(date))
        except (ValueError, KeyError, TypeError):
            continue
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bootstrap", action="store_true", help="Initialize 400 calendar days if not yet complete")
    ap.add_argument("--backfill-days", type=int, default=10,
                    help="Calendar days to fetch; use 1200+ for 3Y price CAGR")
    args = ap.parse_args()
    market = json.loads((SITE_DATA / "market.json").read_text(encoding="utf-8"))
    if market.get("demo") or market.get("source") != "nse":
        raise SystemExit("Real NSE market data required")
    end = dt.date.fromisoformat(market["date"])
    if args.backfill_days < 0:
        raise SystemExit("backfill-days must be nonnegative")
    marker = CACHE / "_initialized"
    days = max(args.backfill_days, 400 if args.bootstrap and not marker.exists() else 0)
    start = end - dt.timedelta(days=days)
    session = requests.Session()
    session.headers.update(HEADERS)
    try:
        session.get("https://www.nseindia.com", timeout=15)
    except requests.RequestException:
        pass
    day = start
    while day <= end:
        path = CACHE / (day.isoformat() + ".csv.gz")
        rawpath = ROOT / "data" / "raw" / "cm" / (day.isoformat() + ".csv.zip")
        if day.weekday() < 5 and not path.exists():
            raw = None
            if rawpath.exists():
                raw = rawpath.read_bytes()
            else:
                response = session.get(cm_url(day), timeout=40)
                if response.status_code == 404 and day != end:
                    day += dt.timedelta(days=1)
                    continue
                response.raise_for_status()
                raw = response.content
                time.sleep(0.4)
            frame = parse_zip(raw)
            if frame.empty:
                raise RuntimeError(f"Empty EQ bhavcopy for {day}")
            save_day(day, frame)
        day += dt.timedelta(days=1)
    if args.bootstrap:
        CACHE.mkdir(parents=True, exist_ok=True)
        marker.touch()
    panel = load_panel(end.isoformat())
    if panel.empty or end.isoformat() not in set(panel.date):
        raise SystemExit("No equity data for market date")
    latest = json.loads((SITE_DATA / "latest.json").read_text(encoding="utf-8"))
    rows = make_rows(panel, {r["sym"]: r for r in latest}, end.isoformat(), market.get("bench"), load_fundamentals(end.isoformat()))
    target = SITE_DATA / "weekly.json"
    state = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {"version": 1}
    state = update(state, rows, end.isoformat())
    state["universe"] = {"type": "NSE EQ", "observed": int((panel.date == end.isoformat()).sum()),
                         "eligible": len(rows)}
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    tmp.replace(target)
    print(f"Weekly discovery: {len(rows)} eligible NSE EQ symbols")


if __name__ == "__main__":
    main()

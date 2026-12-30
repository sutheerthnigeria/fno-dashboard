"""Download only dated daily reports. No cookies or subscription scraping."""
import csv
import gzip
import io
import json
import math
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parents[1]
client = requests.Session()
client.mount("https://", HTTPAdapter(max_retries=Retry(
    total=2, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])))


def get(url, token=None):
    if not url.startswith("https://"):
        raise ValueError("HTTPS required")
    res = client.get(url, headers={"Authorization": "Bearer " + token} if token else {},
                     timeout=(5, 20), allow_redirects=False)
    if res.status_code != 200:
        raise ValueError(f"Report unavailable ({res.status_code})")
    return res.content


def records(raw):
    for r in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
        yield {k.strip().upper(): v.strip() for k,v in r.items() if k and v}


def parse(d, cash, indices, minimum=1000):
    bars = {}
    for r in records(cash):
        if r.get("SERIES") != "EQ":
            continue
        if datetime.strptime(r["DATE1"], "%d-%b-%Y").date() != d:
            raise ValueError("Cash report date mismatch")
        symbol = r["SYMBOL"]
        o,h,l,c,v,p = [float(r[k]) for k in ("OPEN_PRICE","HIGH_PRICE","LOW_PRICE",
                                               "CLOSE_PRICE","TTL_TRD_QNTY","PREV_CLOSE")]
        pct = r.get("DELIV_PER","-")
        delivery = None if pct in ("-", "") else float(pct)
        if not all(map(math.isfinite,(o,h,l,c,v,p))) or not (0<l<=min(o,c)<=max(o,c)<=h and p>0 and v>0):
            continue
        if symbol in bars or delivery is not None and not 0<=delivery<=100:
            raise ValueError("Invalid cash report")
        bars[symbol] = [o,h,l,c,v,delivery,p]
    nifty = next(r for r in records(indices) if r["INDEX NAME"].upper()=="NIFTY 50")
    close = float(nifty["CLOSING INDEX VALUE"])
    if datetime.strptime(nifty["INDEX DATE"],"%d-%m-%Y").date()!=d or not 0<close<1e7 or len(bars)<minimum:
        raise ValueError("Incomplete or stale session")
    return dict(date=str(d), bars=bars, index=close)


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(json.dumps(data,allow_nan=False,separators=(",",":")).encode(),mtime=0))
    tmp.replace(path)


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def collect(folder, end, warnings, count=150):
    base = os.getenv("REPORT_BASE","").rstrip("/")
    if not base:
        from archive import archive_days
        warnings.append("NSE F&O subset · broad EQ feed not configured")
        days = archive_days()[-count:]
        if not days or (end-datetime.fromisoformat(days[-1]["date"]).date()).days>4:
            raise RuntimeError("Stale repository archive")
        return days
    token = os.environ["REPORT_TOKEN"]
    try:
        holidays = {datetime.strptime(x["tradingDate"],"%d-%b-%Y").date()
                    for x in json.loads(get(base+"/api/holidays-master?type=trading",token))["CM"]}
    except Exception:
        holidays = set()
        warnings.append("Holiday calendar unavailable")
    days, gaps, failures = [], [], 0
    for n in range(count*2):
        d = end-timedelta(days=n)
        path = folder / f"{d}.json.gz"
        if d.weekday()>=5:
            continue
        if not path.exists():
            if d in holidays:
                continue
            try:
                cash = get(f"{base}/products/content/sec_bhavdata_full_{d:%d%m%Y}.csv", token)
                index = get(f"{base}/content/indices/ind_close_all_{d:%d%m%Y}.csv", token)
                save(path,parse(d,cash,index))
                time.sleep(.4)
                failures = 0
            except Exception:
                gaps.append(str(d))
                failures += 1
                if failures >= 4:
                    raise RuntimeError("Consecutive download failures")
                continue
        day = read(path)
        if day["date"] != str(d):
            raise ValueError("Corrupt cache")
        failures = 0
        days.append(day)
        if len(days)==count:
            break
    if not days or (end-datetime.fromisoformat(days[0]["date"]).date()).days>5 or (gaps and gaps[0]>days[0]["date"]):
        raise RuntimeError("Latest expected session missing")
    if len(days)<count:
        warnings.append("Low session coverage")
    if gaps:
        warnings.append("Unconfirmed closures or missing sessions: "+", ".join(gaps))
    return days[::-1]


def context(folder, warnings):
    base = os.getenv("REPORT_BASE","").rstrip("/")
    sectors = {}
    existing = ROOT / "data/sectors.csv"
    if existing.exists():
        sectors = {r["SYM"]:r["SECTOR"] for r in records(existing.read_bytes()) if r.get("SECTOR")}
    try:
        if not base:
            raise ValueError()
        names = {r["SYMBOL"]:r["INDUSTRY"] for r in records(get(
            base+"/IndexConstituent/ind_nifty500list.csv",os.environ["REPORT_TOKEN"]))}
        if len(names)<400:
            raise ValueError()
        save(folder/"industries.gz",names)
    except Exception:
        warnings.append("Nifty 500 mapping unavailable · using cached / repository classifications")
    if (folder/"industries.gz").exists():
        sectors.update(read(folder/"industries.gz"))
    actions = []
    try:
        if not base:
            raise ValueError()
        url = base+"/api/corporates-corporateActions?index=equities"
        for row in json.loads(get(url,os.environ["REPORT_TOKEN"])):
            if row.get("symbol") and row.get("exDate"):
                actions.append([row["symbol"],row["exDate"],row.get("subject","")])
        if not actions:
            raise ValueError()
    except Exception:
        if not os.getenv("UPSTOX_ANALYTICS_TOKEN"):
            warnings.append("Corporate action calendar unavailable")
    if os.getenv("FUND_URL"):
        try:
            filings = json.loads(get(os.environ["FUND_URL"],os.environ["FUND_TOKEN"]))
            if not isinstance(filings,list) or not filings:
                raise ValueError()
            from model import investments
            investments(filings, str(datetime.now().date()))
            save(folder/"filings.gz",filings)
        except Exception:
            warnings.append("Financial refresh failed · check feed and publication dates")
    else:
        warnings.append("Dated ranking feed not configured")
    return sectors, actions, read(folder/"filings.gz") if (folder/"filings.gz").exists() else []

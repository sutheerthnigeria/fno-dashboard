"""Personal research only. Documented read-only APIs, no broker login or orders."""
import gzip
import json
import math
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote

import requests

from feeds import get, read, save

IST = timezone(timedelta(hours=5, minutes=30))
MASTER = "https://assets.upstox.com/market-quote/instruments/exchange/"
INDEX = "NSE_INDEX|Nifty 50"


def universe(fetch=get, directory=None):
    primary, instruments = {}, {}
    for venue in ("NSE","BSE"):
        segment = venue+"_EQ"
        for r in json.loads(gzip.decompress(fetch(MASTER+venue+".json.gz"))):
            isin = r.get("isin") or ""
            if r["segment"]!=segment or not re.fullmatch(r"INE[A-Z0-9]{4}01[0-9]{3}",isin):
                continue
            key = r["instrument_key"]
            if key != segment+"|"+isin or key in instruments:
                raise ValueError("Ambiguous master")
            symbol = r["trading_symbol"]
            instruments[key] = symbol
            primary.setdefault(isin,(key,symbol if venue=="NSE" else "BSE:"+symbol))
            if directory is not None:
                item = directory.setdefault(isin,dict(isin=isin,name=r.get("name",""),symbol=primary[isin][1]))
                item[venue+"Token"] = str(r.get("exchange_token",""))
                item[venue] = symbol
                item[venue+"Series"] = r.get("instrument_type","")
    if len(set(sym for _,sym in primary.values()))!=len(primary):
        raise ValueError("Duplicate symbol")
    return primary, instruments


class API:
    def __init__(self):
        self.session = requests.Session()
        self.remaining = 1750
        self.deadline = time.monotonic()+1800

    def __call__(self, route, **params):
        for attempt in range(3):
            if not self.remaining or time.monotonic()>self.deadline:
                raise TimeoutError("Budget exhausted")
            self.remaining -= 1
            time.sleep(.15)
            try:
                r = self.session.get("https://api.upstox.com/"+route,params=params,
                    headers={"Authorization":"Bearer "+os.environ["UPSTOX_ANALYTICS_TOKEN"],
                             "Accept":"application/json"},timeout=(5,20),allow_redirects=False)
            except requests.RequestException:
                time.sleep(2**attempt)
                continue
            if r.status_code in (401,403,429):
                raise PermissionError("Check entitlement and quota")
            if r.status_code>=500:
                time.sleep(2**attempt)
                continue
            if r.status_code!=200:
                raise ValueError("Rejected instrument")
            body = r.json()
            if body["status"]!="success":
                raise ValueError("Bad response")
            return body["data"]
        raise ConnectionError("API unavailable")


def candles(api,key,start,end):
    route = f"v3/historical-candle/{quote(key,safe='')}/days/1/{end}/{start}"
    return {c[0][:10]:c[1:6] for c in api(route)["candles"]}


def valid(values):
    if len(values)!=5 or not all(isinstance(x,(int,float)) and math.isfinite(x) for x in values):
        return False
    o,h,l,c,v = values
    return 0<l<=min(o,c)<=max(o,c)<=h and v>0


def current(api,keys,session):
    result = {}
    for i in range(0,len(keys),150):
        batch = keys[i:i+150]
        payload = api("v3/market-quote/ohlc",instrument_key=",".join(batch),interval="1d")
        for row in payload.values():
            key = row["instrument_token"]
            if key not in batch:
                continue
            for part in ("live_ohlc","prev_ohlc"):
                q = row.get(part)
                if not q or not q.get("ts"):
                    continue
                d = datetime.fromtimestamp(int(q["ts"])/1000,IST).date()
                values = [q.get(k) for k in ("open","high","low","close","volume")]
                if str(d)==session and valid(values):
                    result[key] = values
                    break
    return result


def paired(primary,instruments,quotes):
    rows = []
    for isin,(key,sym) in primary.items():
        other = "BSE_EQ|"+isin
        if key==other or key not in quotes or other not in quotes:
            continue
        close,v = quotes[key][3:]
        price,b = quotes[other][3:]
        rows.append(dict(symbol=sym,bse=instruments[other],close=close,price=price,
                         spread=round((price/close-1)*100,3),volume=b,share=round(100*b/(v+b),1)))
    return sorted(rows,key=lambda r:-abs(r["spread"]))


def panel(folder,end,warnings,api,directory=None):
    primary,instruments = universe(directory=directory)
    if len(primary)<3000 or not any(k.startswith("BSE") for k in instruments):
        raise ValueError("Incomplete instrument masters")
    benchmark = candles(api,INDEX,end-timedelta(days=240),end)
    dates = sorted(d for d,c in benchmark.items() if d<=str(end) and c[3]>0)[-150:]
    if len(dates)<65:
        raise ValueError("Insufficient index history")
    last = dates[-1]
    if last!=str(end):
        closed = {r["date"] for r in api("v2/market/holidays") if "NSE" in r["closed_exchanges"]}
        age = (end-date.fromisoformat(last)).days
        if age>6 or any(d.weekday()<5 and str(d) not in closed
                        for d in (end-timedelta(days=i) for i in range(age))):
            raise ValueError("Awaiting closing data")
    quotes = current(api,list(instruments),last)
    keys = [key for key,_ in primary.values()]
    for prefix in ("NSE_EQ|","BSE_EQ|"):
        listed = [k for k in instruments if k.startswith(prefix)]
        if not listed or sum(k in quotes for k in listed)<.4*len(listed):
            raise ValueError("Missing venue coverage")
    if sum(k in quotes for k in keys)<len(keys)*.5:
        raise ValueError("Low quote coverage")
    cache = folder/"upstox"
    cache.mkdir(exist_ok=True)
    files = {d:cache/(d+".gz") for d in dates}
    data = {d:read(p) if p.exists() else {} for d,p in files.items()}
    data[last] = quotes.copy()
    ledger = cache/"coverage.gz"
    covered = read(ledger) if ledger.exists() else {}
    def priority(k):
        v = quotes.get(k,[0]*5)
        return (k in covered,covered.get(k,""),-v[3]*v[4],k)
    missing = set(dates[:-1]) - {d for d,p in files.items() if p.exists()}
    if missing:
        covered = {}
    pending = sorted((k for k in keys if k not in covered),key=priority)
    failed = 0
    try:
        for key in pending[:1350]:
            if api.remaining<310 or time.monotonic()>api.deadline-150:
                break
            try:
                history = candles(api,key,dates[0],last)
            except (KeyError,ValueError):
                failed += 1
                if failed>40:
                    break
                continue
            for d,bar in history.items():
                if d in data and d!=last and valid(bar):
                    data[d][key] = bar
            covered[key] = last
    finally:
        for d,path in files.items():
            if not path.exists() or d==last or pending:
                save(path,data[d])
        save(ledger,covered)
    complete = sum(k in covered for k in keys)
    if complete<len(keys):
        warnings.append(f"History bootstrap {complete}/{len(keys)} · partial universe")
    days = []
    previous = {}
    for d in dates:
        bars = {}
        for key,sym in primary.values():
            if key in data[d]:
                bar = data[d][key]
                bars[sym] = bar+[None,previous.get(key,bar[0])]
                previous[key] = bar[3]
        days.append(dict(date=d,index=benchmark[d][3],bars=bars))
    info = dict(listed=len(primary),nse=sum(k.startswith("NSE") for k in keys),
                bseOnly=sum(k.startswith("BSE") for k in keys),history=complete,
                quoted=sum(k in quotes for k in keys),matched=len(quotes))
    return days,primary,info,paired(primary,instruments,quotes)


if __name__=="__main__":
    entries,keys = universe()
    nse = sum(k.startswith("NSE") for k in keys)
    print(f"NSE {nse}, BSE {len(keys)-nse}, unique {len(entries)}, BSE-only {len(entries)-nse}")

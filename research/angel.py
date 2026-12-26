"""Angel One cash equities. Only session generation and getCandleData are used."""
import contextlib
import json
import logging
import os
import sys
import time
from datetime import date, datetime, timedelta

from feeds import ROOT, get, read, save
from upstox import IST, paired, universe, valid

MASTER = "https://margincalculator.angelone.in/OpenAPI_File/files/OpenAPIScripMaster.json"
SECRETS = ("SMARTAPI_KEY","SMARTAPI_CLIENT_CODE","SMARTAPI_MPIN","SMARTAPI_TOTP_SECRET")


def enabled():
    mode = os.getenv("RESEARCH_PROVIDER","").strip().lower()
    if mode not in ("","angel","upstox","archive"):
        raise ValueError("Unknown research provider")
    if mode=="angel" or (not mode and any(os.getenv(k) for k in SECRETS)):
        if not all(os.getenv(k) for k in SECRETS):
            raise ValueError("Incomplete Angel credentials")
        return True
    return False


@contextlib.contextmanager
def private_sdk():
    # This SDK may include request headers or login responses in diagnostics.
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        with open(os.devnull,"w") as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            yield
    finally:
        logging.disable(previous)


def login():
    sys.path.insert(0,str(ROOT/"pipeline"))
    with private_sdk():
        try:
            from smartapi_auth import login as shared_login
            return shared_login()
        except (Exception,SystemExit):
            raise PermissionError("SmartAPI login failed") from None


def resolve(master,directory):
    by_token = {(r["exch_seg"],str(r["token"])):r["symbol"] for r in master
                if r.get("exch_seg") in ("NSE","BSE")}
    index = next(str(r["token"]) for r in master
                 if r.get("exch_seg")=="NSE" and r.get("symbol")=="Nifty 50")
    tokens = {}
    for isin,item in directory.items():
        for v in ("NSE","BSE"):
            if v not in item:
                continue
            symbol = item[v]+("-"+item["NSESeries"] if v=="NSE" else "")
            token = item[v+"Token"]
            if token and by_token.get((v,token))==symbol:
                tokens[v+"_EQ|"+isin] = (v,token)
    return index,tokens


def history(client,venue,token,start,end):
    params = dict(exchange=venue,symboltoken=token,interval="ONE_DAY",
                  fromdate=f"{start} 09:00",todate=f"{end} 16:00")
    with private_sdk():
        response = client.getCandleData(params)
    if not isinstance(response,dict) or not response.get("status"):
        code = (response or {}).get("errorcode") if isinstance(response,dict) else ""
        if code in ("AG8001","AG8002","AG8003","AB1010"):
            raise PermissionError("Check SmartAPI session")
        raise ValueError("Candle request rejected")
    rows = response["data"]
    if not isinstance(rows,list):
        raise ValueError("No candle list")
    result = {}
    for row in rows:
        d = row[0][:10]
        if not str(start)<=d<=str(end) or d in result:
            raise ValueError("Duplicate or out-of-range candle")
        result[d] = row[1:6]
    return result


class Budget:
    """One sequential reader. Preserve a rolling hourly guard across scheduled runs."""
    def __init__(self,folder,clock=time.time,sleep=time.sleep):
        self.clock,self.sleep = clock,sleep
        self.path = folder/"requests.gz"
        self.times = read(self.path) if self.path.exists() else []
        self.stop = clock()+32*60
        self.remaining = 3700

    def acquire(self):
        now = self.clock()
        self.times = [t for t in self.times if t>now-3601]
        if not self.remaining or now>=self.stop or len(self.times)>=4600:
            return False
        if self.times:
            self.sleep(max(0,.43-(now-self.times[-1])))
        self.times.append(self.clock())
        self.remaining -= 1
        return True

    def persist(self):
        save(self.path,self.times)


def mapping(folder,end,warnings,directory):
    directory_path = folder/"angel-directory.gz"
    mapping_path = folder/"angel-mapping.gz"
    cached = read(mapping_path) if mapping_path.exists() else {}
    if cached.get("seen")==str(end):
        stored = read(directory_path)
        directory.update(stored["directory"])
        if stored["seen"]!=str(end):
            warnings.append("Cached equity directory from "+stored["seen"])
        return stored["primary"],stored["instruments"],cached["index"],cached["tokens"]
    try:
        primary, instruments = universe(directory=directory)
        if len(primary)<3000 or not any(k.startswith("BSE") for k in instruments):
            raise ValueError("Partial directory")
        save(directory_path,dict(primary=primary,instruments=instruments,directory=directory,seen=str(end)))
    except Exception:
        directory.clear()
        stored = read(directory_path)
        if (end-date.fromisoformat(stored["seen"])).days>7:
            raise RuntimeError("Stale ISIN directory")
        directory.update(stored["directory"])
        primary, instruments = stored["primary"], stored["instruments"]
        warnings.append("Cached equity directory from "+stored["seen"])
    index,tokens = resolve(json.loads(get(MASTER)),directory)
    if len(primary)<3000 or len(tokens)<.95*len(instruments):
        raise ValueError("Incomplete Angel mapping")
    if not all(any(v==venue for v,t in tokens.values()) for venue in ("NSE","BSE")):
        raise ValueError("Missing venue")
    save(mapping_path,dict(seen=str(end),index=index,tokens=tokens))
    return primary,instruments,index,tokens


def collect(folder,end,warnings,directory):
    primary,instruments,index,tokens = mapping(folder,end,warnings,directory)
    if len(tokens)<len(instruments):
        warnings.append(f"Angel master mismatch · excluded {len(instruments)-len(tokens)} listings")
    store = folder/"angel"
    store.mkdir(exist_ok=True)
    budget = Budget(store)
    if not budget.acquire():
        raise RuntimeError("Wait for next hourly window")
    try:
        client = login()
        nifty = history(client,"NSE",index,end-timedelta(days=245),end)
        dates = sorted(d for d,c in nifty.items() if len(c)==5 and c[3]>0)[-150:]
        if len(dates)<65 or (end-date.fromisoformat(dates[-1])).days>5:
            raise ValueError("Stale benchmark")
        now = datetime.now(IST)
        if dates[-1]==str(now.date()) and now.hour<16:
            raise ValueError("Wait until after the cash session")
        if dates[-1]!=str(end):
            warnings.append("Benchmark earlier than run date · check holiday or delayed close")
        return refresh(store,client,budget,dates,nifty,primary,instruments,tokens,warnings)
    finally:
        budget.persist()


def refresh(store,client,budget,dates,nifty,primary,instruments,tokens,warnings):
    last = dates[-1]
    ledger = store/"checked.gz"
    checked = read(ledger) if ledger.exists() else {}
    files = {d:store/(d+".gz") for d in dates}
    data = {d:read(p) if p.exists() else {} for d,p in files.items()}
    keys = {k for k,sym in primary.values() if k in tokens}
    # Primary listings first, then BSE duplicates for the comparison tab.
    queue = sorted((k for k in tokens if checked.get(k)!=last),
                   key=lambda k:(k not in keys,checked.get(k,""),k))
    dirty = set()
    errors = consecutive = 0
    try:
        for k in queue:
            if not budget.acquire():
                break
            previous = checked.get(k)
            start = dates[0] if previous not in dates else dates[dates.index(previous)+1]
            venue, token = tokens[k]
            try:
                bars = history(client,venue,token,start,last)
            except PermissionError:
                raise
            except Exception:
                consecutive += 1
                errors += 1
                if consecutive>=8:
                    raise RuntimeError("Consecutive SmartAPI failures") from None
                continue
            consecutive = 0
            for d,bar in bars.items():
                if d in data and valid(bar):
                    data[d][k] = bar
                    dirty.add(d)
            checked[k] = last
    finally:
        for d in sorted(dirty):
            save(files[d],data[d])
        save(ledger,checked)
    done = sum(checked.get(k)==last for k in keys)
    if done<.98*len(keys):
        if errors>50:
            raise RuntimeError("Incomplete response coverage")
        return None
    if errors or done<len(keys):
        warnings.append(f"Primary requests complete {done}/{len(keys)} · missing names excluded")
    quotes = {k:b for k,b in data[last].items() if k in tokens}
    for venue in ("NSE","BSE"):
        group = [k for k in keys if tokens[k][0]==venue]
        if not group or sum(k in quotes for k in group)<.35*len(group):
            raise RuntimeError("Insufficient daily candles")
    pairs = paired(primary,instruments,quotes)
    compared = sum(checked.get(k)==last for k in tokens)
    if compared<len(tokens):
        warnings.append("Cross-exchange check still in progress")
    days, previous = [], {}
    for d in dates:
        bars = {}
        for k,sym in primary.values():
            bar = data[d].get(k)
            if k in keys and bar:
                bars[sym] = bar+[None,previous.get(k,bar[0])]
                previous[k] = bar[3]
        days.append(dict(date=d,index=nifty[d][3],bars=bars))
    nse = sum(k.startswith("NSE") for k,sym in primary.values())
    info = dict(provider="Angel One SmartAPI",listed=len(primary),nse=nse,bseOnly=len(primary)-nse,
                mappedTokens=len(tokens),history=done,quoted=len(days[-1]["bars"]),checkedListings=compared)
    return days,info,pairs

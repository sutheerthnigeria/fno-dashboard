"""Read-only SmartAPI market snapshots. Run under the shared scan.lock.

Quotes are indicative last-trade prices, not official exchange closing prices.
Only rows traded on the current IST date are accepted.
"""
import argparse
import datetime as dt
import json
import math
import os
import sys
import time
from pathlib import Path

sys.path.insert(0,"/home/deploy/fno-dashboard/research")
import angel
from feeds import read
import requests

ROOT=Path("/home/deploy/private-research")
IST=dt.timezone(dt.timedelta(hours=5,minutes=30))


def valid_quote(row,day):
    try:
        stamp=dt.datetime.strptime(row["exchTradeTime"],"%d-%b-%Y %H:%M:%S")
        if stamp.date()!=day:
            return None
        o,h,l,c,v=map(float,(row["open"],row["high"],row["low"],row["ltp"],row["tradeVolume"]))
        if not all(math.isfinite(x) for x in (o,h,l,c,v)) or not (0<l<=min(o,c)<=max(o,c)<=h and v>0):
            return None
        return dict(open=o,high=h,low=l,ltp=c,volume=v,trade_time=stamp.replace(tzinfo=IST).isoformat(),
                    oi=float(row.get("opnInterest") or 0),change_pct=row.get("percentChange"))
    except (KeyError,TypeError,ValueError):
        return None


def main(mode):
    os.umask(0o077)
    now=dt.datetime.now(IST)
    if now.weekday()>=5:
        print("Weekend · skipped")
        return
    if mode=="equity" and now.time()<dt.time(15,45):
        print("Wait for session close")
        return
    cooldown=ROOT/"rate-cooldown"
    if cooldown.exists() and float(cooldown.read_text())>time.time():
        print("SmartAPI cooldown active")
        return
    folder=ROOT/"angel-market"
    folder.mkdir(exist_ok=True,mode=0o700)
    target=folder/(str(now.date())+".json" if mode=="equity" else "fo-latest.json")
    if mode=="equity" and target.exists():
        print("Equity snapshot already collected")
        return
    for line in Path("/home/deploy/angel.env").read_text().splitlines():
        if "=" in line:
            key,value=line.split("=",1)
            if key in angel.SECRETS:
                os.environ[key]=value.strip().strip('"').strip("'")
    desk=ROOT/"desk"
    mapping=read(desk/"angel-mapping.gz")["tokens"]
    primary=read(desk/"angel-directory.gz")["primary"]
    instruments={}
    if mode=="equity":
        for key,sym in primary.values():
            if key in mapping and mapping[key][0]=="NSE":
                token=str(mapping[key][1])
                instruments[token]=dict(symbol=sym,expected=sym+"-EQ")
    else:
        latest=json.loads(Path("/home/deploy/fo-dashboard-mirror/site/data/latest.json").read_text())
        names={r["sym"] for r in latest}|{"NIFTY","BANKNIFTY"}
        response=requests.get(angel.MASTER,timeout=45)
        response.raise_for_status()
        nearest={}
        for r in response.json():
            if r.get("exch_seg")!="NFO" or r.get("instrumenttype") not in ("FUTSTK","FUTIDX") or r.get("name") not in names:
                continue
            try:
                expiry=dt.datetime.strptime(r["expiry"],"%d%b%Y").date()
            except (ValueError,KeyError):
                continue
            if expiry<now.date():
                continue
            name=r["name"]
            if name not in nearest or expiry<nearest[name][0]:
                nearest[name]=(expiry,r)
        for name,(expiry,r) in nearest.items():
            instruments[str(r["token"])]=dict(symbol=name,expected=r["symbol"],expiry=str(expiry))
    if not instruments:
        raise ValueError("No mapped instruments")
    venue="NSE" if mode=="equity" else "NFO"
    budget=angel.Budget(desk/"angel")
    rows={}
    try:
        if not budget.acquire():
            return
        client=angel.login()
        tokens=list(instruments)
        for start in range(0,len(tokens),50):
            if not budget.acquire():
                raise RuntimeError("Request budget exhausted")
            with angel.private_sdk():
                reply=client.getMarketData("FULL",{venue:tokens[start:start+50]})
            if not isinstance(reply,dict) or not reply.get("status"):
                code=(reply or {}).get("errorcode","") if isinstance(reply,dict) else ""
                if code:
                    (ROOT/"rate-cooldown").write_text(str(time.time()+3600))
                raise RuntimeError("Quote request rejected")
            for row in (reply.get("data") or {}).get("fetched",[]):
                token=str(row.get("symbolToken"))
                item=instruments.get(token)
                if not item or row.get("tradingSymbol")!=item["expected"]:
                    continue
                quote=valid_quote(row,now.date())
                if quote:
                    rows[item["symbol"]]=dict(quote,**{k:v for k,v in item.items() if k!="symbol"})
    finally:
        budget.persist()
    minimum=.7*len(instruments) if mode=="equity" else .5*len(instruments)
    if len(rows)<minimum:
        print("Insufficient coverage",len(rows),"/",len(instruments))
        return
    snapshot=dict(date=str(now.date()),observed=dt.datetime.now(dt.timezone.utc).isoformat(),
                  source="Angel SmartAPI indicative quotes",session_closed=now.time()>=dt.time(15,45),
                  requested=len(instruments),received=len(rows),quotes=rows)
    if mode=="fo":
        previous=sorted(p for p in folder.glob("fo-????-??-??.json") if p.stem[3:]<str(now.date()))
        if previous:
            prior=json.loads(previous[-1].read_text())
            gap=(now.date()-dt.date.fromisoformat(prior["date"])).days
            if gap<=7:
                for symbol,q in rows.items():
                    old=prior["quotes"].get(symbol,{})
                    if old.get("expiry")==q.get("expiry") and old.get("oi",0)>0:
                        q["oi_change_pct"]=round(100*(q["oi"]/old["oi"]-1),2)
        if snapshot["session_closed"]:
            daily=folder/("fo-"+str(now.date())+".json")
            temp_daily=daily.with_suffix(".tmp")
            temp_daily.write_text(json.dumps(snapshot,separators=(",",":")))
            temp_daily.replace(daily)
    temp=target.with_suffix(".tmp")
    temp.write_text(json.dumps(snapshot,separators=(",",":")))
    temp.replace(target)
    print(mode,"saved",len(rows),"/",len(instruments),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("equity","fo"))
    args=parser.parse_args()
    try:
        main(args.mode)
    except Exception as exc:
        print("Quote collection failed",type(exc).__name__,flush=True)
        sys.exit(1)

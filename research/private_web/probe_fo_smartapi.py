"""Read-only SmartAPI diagnostics. Never submits orders or logs credentials."""
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

repo=Path("/home/deploy/fno-dashboard")
sys.path.insert(0,str(repo/"research"))
import angel
import requests

base=Path("/home/deploy/private-research")
for line in Path("/home/deploy/angel.env").read_text().splitlines():
    if "=" in line:
        key,value=line.split("=",1)
        if key in angel.SECRETS:
            os.environ[key]=value.strip().strip('"').strip("'")
cooldown=base/"rate-cooldown"
if cooldown.exists() and time.time()<float(cooldown.read_text()):
    sys.exit("SmartAPI cooldown active")
ist=dt.timezone(dt.timedelta(hours=5,minutes=30))
today=dt.datetime.now(ist).date()
master=requests.get(angel.MASTER,timeout=30)
master.raise_for_status()
contracts=master.json()
def nearest(kind):
    found=[]
    for r in contracts:
        if r.get("exch_seg")!="NFO" or r.get("name")!="NIFTY" or r.get("instrumenttype")!=kind:
            continue
        try:
            expiry=dt.datetime.strptime(r["expiry"],"%d%b%Y").date()
            if expiry>=today:
                found.append((expiry,r))
        except (KeyError,ValueError):
            pass
    return min(found,key=lambda x:x[0])[1] if found else None

future=nearest("FUTIDX")
option=nearest("OPTIDX")
if not future or not option:
    sys.exit("NIFTY contracts unavailable in current master")
budget=angel.Budget(base/"desk"/"angel")
try:
    if not budget.acquire():
        sys.exit("Request budget exhausted")
    client=angel.login()
    start=today-dt.timedelta(days=7)
    params=dict(exchange="NFO",symboltoken=future["token"],interval="ONE_DAY",
                fromdate=f"{start} 09:00",todate=f"{today} 16:00")
    oi=dict(params,interval="THREE_MINUTE")
    calls=[
        ("NFO daily candles",lambda:client.getCandleData(params)),
        ("NFO full quote",lambda:client.getMarketData("FULL",{"NFO":[future["token"]]})),
        ("Live-contract historical OI",lambda:client.getOIData(oi)),
        ("NSE option Greeks",lambda:client.optionGreek({"name":"NIFTY","expirydate":option["expiry"]})),
        ("Put/call ratio",lambda:client.putCallRatio()),
    ]
    for label,call in calls:
        if not budget.acquire():
            break
        try:
            with angel.private_sdk():
                reply=call()
            data=reply.get("data") if isinstance(reply,dict) else None
            ok=isinstance(reply,dict) and reply.get("status") is True
            count=len(data) if isinstance(data,(list,dict)) else 0
            if label=="NFO full quote" and isinstance(data,dict):
                count=len(data.get("fetched") or [])
            print(label,json.dumps(dict(success=ok and count>0,items=count)),flush=True)
            if not ok:
                break
        except Exception as exc:
            print(label,"failed",type(exc).__name__,flush=True)
            break
finally:
    budget.persist()

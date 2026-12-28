"""Build a private research dashboard from local data. No orders or network calls."""
import argparse
import collections
import csv
import datetime as dt
import json
import math
import os
import sqlite3
import statistics
from pathlib import Path
import pyarrow.parquet as pq


def load_prices(root):
    bars=collections.defaultdict(dict)
    def add(symbol, series, day, o,h,l,c,v,delivery):
        if (series or "").strip()!="EQ":
            return
        try:
            o,h,l,c,v=map(float,(o,h,l,c,v))
            if not all(math.isfinite(x) for x in (o,h,l,c,v)) or not (0<l<=min(o,c)<=max(o,c)<=h and v>0):
                return
            symbol=symbol.strip().upper()
            day=str(day)[:10]
            dt.date.fromisoformat(day)
            try:
                delivery=float(delivery)
                if not math.isfinite(delivery) or not 0<=delivery<=100:
                    delivery=None
            except (TypeError,ValueError):
                delivery=None
            bars[symbol][day]=[o,h,l,c,v,delivery]
        except (ValueError,TypeError,AttributeError):
            return
    files=sorted((root/"nse-archive").glob("????-??.parquet"))[-13:]
    tail=root/"nse-tail"
    files+=sorted(tail.glob("????-??.parquet"))
    columns=["SYMBOL","SERIES","DATE","OPEN","HIGH","LOW","CLOSE","VOLUME","DELIV_PER"]
    for f in files:
        for r in pq.read_table(f,columns=columns).to_pylist():
            add(*(r[k] for k in columns))
    for f in sorted(tail.glob("????-??-??.csv")):
        with f.open(encoding="utf-8-sig",newline="") as stream:
            for r in csv.DictReader(stream):
                add(*(r.get(k) for k in columns))
    snapshot=root/"angel-market"
    archive_last=max((d for series in bars.values() for d in series),default="")
    for f in sorted(snapshot.glob("????-??-??.json"))[-5:]:
        data=json.loads(f.read_text())
        if (not data.get("session_closed") or data.get("received",0)<1000
                or data["date"]<=archive_last):
            continue
        day=data["date"]
        for symbol,q in data["quotes"].items():
            # Provisional last-trade close. Delivery is unavailable.
            if day not in bars[symbol]:
                add(symbol,"EQ",day,q["open"],q["high"],q["low"],q["ltp"],q["volume"],None)
    return bars


def scan(bars):
    counts=collections.Counter(d for series in bars.values() for d in series)
    sessions=sorted(d for d,n in counts.items() if n>=1000)
    if len(sessions)<60:
        raise ValueError("Insufficient broad-market sessions")
    baseline=statistics.median(counts[d] for d in sessions[-20:])
    sessions=[d for d in sessions if counts[d]>=.7*baseline]
    day=sessions[-1]
    allowed=set(sessions[-260:])
    rows=[]
    for symbol,series in bars.items():
        dates=sorted(d for d in series if d in allowed)
        if len(dates)<60 or dates[-1]!=day:
            continue
        a=[series[d] for d in dates]
        close=[r[3] for r in a]
        # Large jumps often indicate unadjusted corporate actions or bad data.
        if any(abs(close[i]/close[i-1]-1)>.35 for i in range(max(1,len(a)-60),len(a))):
            continue
        atr=statistics.mean(max(a[i][1]-a[i][2],abs(a[i][1]-close[i-1]),
                                abs(a[i][2]-close[i-1])) for i in range(len(a)-14,len(a)))
        if atr<=0:
            continue
        ma20=statistics.mean(close[-20:])
        ma50=statistics.mean(close[-50:])
        ma200=statistics.mean(close[-200:]) if len(a)>=200 else None
        volbase=statistics.mean(r[4] for r in a[-21:-1])
        vr=a[-1][4]/volbase if volbase else 0
        prior=max(r[1] for r in a[-21:-1])
        last=close[-1]
        ret60=last/close[-61]-1 if len(a)>=61 else 0
        width10=(max(r[1] for r in a[-11:-1])-min(r[2] for r in a[-11:-1]))/last
        width40=(max(r[1] for r in a[-41:-1])-min(r[2] for r in a[-41:-1]))/last
        contraction=width10/width40 if width40 else 1
        setups=[]
        if last>=prior*.995 and vr>=1.2 and last>ma50:
            setups.append(("Momentum breakout",prior,
              ["Within 0.5% of prior 20-session high","Volume at least 1.2× its 20-session mean"]))
        if last>=prior*.97 and contraction<=.65 and last>ma50:
            setups.append(("Volatility contraction",prior,
              ["10-session range contracted versus 40 sessions","Price near 20-session high"]))
        if ma200 and last>ma50>ma200 and abs(last/ma20-1)<=.03 and last>a[-1][0]:
            setups.append(("Trend pullback",max(r[1] for r in a[-6:-1]),
              ["Price above 50- and 200-session averages","Positive candle near 20-session average"]))
        for strategy,trigger,reasons in setups:
            invalid=min(r[2] for r in a[-5:])-.2*atr
            risk=(trigger-invalid)/trigger*100 if trigger>0 else 999
            if not 0<risk<=12 or invalid<=0:
                continue
            score=round(40*min(1,max(0,(ret60+.1)/.4))+
                        30*min(1,vr/2)+20*min(1,max(0,last/ma50-1)*5)+
                        10*max(0,1-risk/12),1)
            rows.append(dict(symbol=symbol,strategy=strategy,score=score,price=round(last,2),
                trigger=round(trigger,2),invalidation=round(invalid,2),atr=round(atr,2),
                risk=round(risk,2),volume_ratio=round(vr,2),return60=round(ret60*100,1),
                delivery=a[-1][5],reasons=reasons,date=day,
                status="Triggered" if last>=trigger else "Watching"))
    rows.sort(key=lambda r:(-r["score"],r["symbol"],r["strategy"]))
    return day,counts[day],rows,sessions,bars


def investments(root):
    db=sqlite3.connect((root/"research-reference.sqlite").resolve().as_uri()+"?mode=ro",uri=True)
    grouped=collections.defaultdict(dict)
    for symbol,basis,year,field,value,flag in db.execute(
        "SELECT symbol,basis,fy_end_year,field,value_as_printed,scale_outlier FROM annual "
        "WHERE field IN ('revenue_from_operations','profit_for_year','cfo','total_assets','total_equity','current_borrowings','non_current_borrowings','interest_earned')"):
        if flag!="0":
            continue
        try:
            value=float(value)
            if math.isfinite(value):
                grouped[(symbol,basis,year)][field]=value
        except (ValueError,TypeError):
            pass
    db.close()
    result=[]
    pair_years=collections.defaultdict(list)
    for s,b,y in grouped:
        pair_years[(s,b)].append(y)
    pairs=pair_years.keys()
    for symbol,basis in pairs:
        years=sorted(pair_years[(symbol,basis)])
        if len(years)<3:
            continue
        y=years[-1]
        try:
            prev=str(int(y)-1)
        except ValueError:
            continue
        a=grouped[(symbol,basis,y)]
        p=grouped.get((symbol,basis,prev),{})
        revenue=a.get("revenue_from_operations",a.get("interest_earned"))
        old=p.get("revenue_from_operations",p.get("interest_earned"))
        profit=a.get("profit_for_year")
        equity=a.get("total_equity")
        cfo=a.get("cfo")
        if not revenue or not old or old<=0 or not profit or profit<=0:
            continue
        growth=(revenue/old-1)*100
        bank="interest_earned" in a and "revenue_from_operations" not in a
        quality=(profit/equity*100 if bank and equity and equity>0 else
                 cfo/profit*100 if not bank and cfo is not None else None)
        if quality is None or abs(quality)>1000 or abs(growth)>200:
            continue
        score=round(max(0,min(50,25+growth/2))+max(0,min(50,quality if bank else quality/2)),1)
        result.append(dict(symbol=symbol,basis=basis,year=y,score=score,
                           growth=round(growth,1),quality=round(quality,1),
                           metric="ROE proxy %" if bank else "CFO / profit %",
                           group="Financial proxy" if bank else "Operating proxy"))
    # Prefer consolidated when both are usable.
    best={}
    for r in sorted(result,key=lambda r:r["basis"]=="consolidated"):
        best[r["symbol"]]=r
    return sorted(best.values(),key=lambda r:-r["score"])


def market_context(root,day,sessions,bars):
    sector_file=root.parent/"fno-dashboard"/"data"/"sectors.csv"
    mapping={}
    if sector_file.exists():
        with sector_file.open(encoding="utf-8-sig",newline="") as stream:
            for row in csv.DictReader(stream):
                if row.get("sym") and row.get("sector"):
                    mapping[row["sym"].strip().upper()]=row["sector"].strip()
    recent=set(sessions[-21:])
    changes=[]
    sectors=collections.defaultdict(list)
    above=total=0
    for symbol,series in bars.items():
        if day not in series:
            continue
        dates=sorted(d for d in series if d<=day)
        if len(dates)>=50:
            closes=[series[d][3] for d in dates[-50:]]
            above+=closes[-1]>statistics.mean(closes)
            total+=1
        if len(recent)==21 and recent<=series.keys():
            ret=series[day][3]/series[min(recent)][3]-1
            if abs(ret)<=.35:
                changes.append(ret)
                if symbol in mapping:
                    sectors[mapping[symbol]].append(ret)
    result=[dict(sector=k,count=len(v),return20=round(statistics.median(v)*100,1))
            for k,v in sectors.items() if len(v)>=5]
    return dict(above50_pct=round(100*above/total,1) if total else None,
                breadth_count=total,median20_pct=round(statistics.median(changes)*100,1) if changes else None,
                sectors=sorted(result,key=lambda r:-r["return20"]))


def watchlist(root,day,rows,bars):
    db=sqlite3.connect(root/"watchlist.sqlite")
    db.row_factory=sqlite3.Row
    db.executescript("""
      CREATE TABLE IF NOT EXISTS setups (
        week TEXT, symbol TEXT, strategy TEXT, first_seen TEXT, original TEXT,
        status TEXT, last_seen TEXT, PRIMARY KEY(week,symbol,strategy));
      CREATE TABLE IF NOT EXISTS scores (
        week TEXT, symbol TEXT, strategy TEXT, day TEXT, score REAL,
        PRIMARY KEY(week,symbol,strategy,day));
    """)
    date=dt.date.fromisoformat(day)
    week=str(date-dt.timedelta(days=date.weekday()))
    with db:
        db.execute("UPDATE setups SET status='Expired' WHERE week<? AND status='Watching'",(week,))
        for old in db.execute("SELECT * FROM setups WHERE week=?",(week,)).fetchall():
            initial=json.loads(old["original"])
            status=old["status"]
            series=bars.get(old["symbol"],{})
            for d in sorted(d for d in series if old["last_seen"]<d<=day):
                close=series[d][3]
                if close<=initial["invalidation"]:
                    status="Invalidated"
                elif status not in ("Invalidated","Expired"):
                    if (dt.date.fromisoformat(d)-dt.date.fromisoformat(old["first_seen"])).days>10:
                        status="Expired"
                    elif close>=initial["trigger"]:
                        status="Triggered"
            db.execute("UPDATE setups SET status=?,last_seen=? WHERE week=? AND symbol=? AND strategy=?",
                       (status,day,week,old["symbol"],old["strategy"]))
        for row in rows:
            key=(week,row["symbol"],row["strategy"])
            db.execute("INSERT OR IGNORE INTO setups VALUES (?,?,?,?,?,?,?)",
                       (*key,day,json.dumps(row),row["status"],day))
            db.execute("INSERT OR REPLACE INTO scores VALUES (?,?,?,?,?)",(*key,day,row["score"]))
    allweeks=collections.defaultdict(list)
    for r in db.execute("SELECT * FROM setups ORDER BY week DESC,first_seen DESC"):
        history=[dict(x) for x in db.execute("SELECT day,score FROM scores WHERE week=? AND symbol=? AND strategy=? ORDER BY day",
                                            (r["week"],r["symbol"],r["strategy"]))]
        improving=len(history)>1 and history[-1]["score"]>history[-2]["score"]
        allweeks[r["week"]].append(dict(json.loads(r["original"]),first_seen=r["first_seen"],
                                       status=r["status"],history=history,improving=improving))
    db.close()
    return dict(allweeks)


def main(root,template):
    os.umask(0o077)
    bars=load_prices(root)
    day,coverage,rows,sessions,bars=scan(bars)
    weeks=watchlist(root,day,rows,bars)
    data=dict(built=dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
              date=day,coverage=coverage,scored=len({r["symbol"] for r in rows}),
              sessions=len(sessions),swing=rows,weeks=weeks,investing=investments(root),
              market=market_context(root,day,sessions,bars),
              note="Unadjusted NSE EQ prices. Archive data can lag. Annual financials are exploratory.")
    snapshot=root/"angel-market"/(day+".json")
    data["indicative"]=snapshot.exists() and day>max(
        [p.stem for p in (root/"nse-tail").glob("????-??-??.csv")]+
        [p.stem+"-31" for p in (root/"nse-archive").glob("????-??.parquet")]+
        [p.stem+"-31" for p in (root/"nse-tail").glob("????-??.parquet")])
    payload=json.dumps(data,allow_nan=False,separators=(",",":")).replace("<","\\u003c")
    html=template.read_text(encoding="utf8").replace("/*RESEARCH_DATA*/",payload)
    temp=root/"research-app.tmp"
    temp.write_text(html,encoding="utf8")
    temp.replace(root/"research-app.html")
    print(json.dumps(dict(date=day,coverage=coverage,setups=len(rows),
                          investment_rows=len(data["investing"]))))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("template",type=Path)
    args=parser.parse_args()
    main(args.root,args.template)


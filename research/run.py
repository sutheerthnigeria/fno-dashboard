"""Private build. No market values or provider exceptions on stdout."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import angel
from feeds import ROOT, collect, context, read, save
from model import investments, scan, update, week_for
from replay import replay
from exchange import crosscheck
from upstox import API, panel, universe
from disclosures import notices, snapshots

HERE = Path(__file__).resolve().parent
IST = timezone(timedelta(hours=5, minutes=30))


def build(days, sectors, actions, filings, state, warnings, directory=None):
    if len(days)<41:
        raise ValueError("Insufficient sessions")
    dates = [d["date"] for d in days]
    if dates != sorted(set(dates)) or state.get("last","")>dates[-1]:
        raise ValueError("Refusing stale or unordered input")
    if state and state["last"] < dates[40]:
        warnings.append("History gap before replay window")
    signals = {}
    for i in range(40,len(days)):
        day = days[i]
        funds = investments(filings, day["date"])
        funds = {k:v for k,v in funds.items() if k in day["bars"]}
        rows, market = scan(days[i-40:i+1],sectors,funds)
        signals[i] = sorted((r for r in rows.values() if r["qualifies"]),
                            key=lambda r:(-r["score"],r["symbol"]))
        if day["date"]>state.get("last",""):
            update(state,day,rows,funds)
    if len(rows)<len(day["bars"])*.5:
        warnings.append("Low usable history coverage")
    delivery = sum(b[5] is not None for b in day["bars"].values())
    if delivery<len(day["bars"])*.8:
        warnings.append("Low delivery coverage")
    if filings and not funds:
        warnings.append("No current comparable financial records")
    listings = []
    for entry in (directory or {}).values():
        sym = entry["symbol"]
        r = rows.get(sym)
        if r:
            status = "Qualified" if r["qualifies"] else "Scored"
        elif sym in day["bars"]:
            status = "History gap or price reset"
        else:
            status = "No panel bar"
        listings.append(dict(entry,status=status,score=r["score"] if r else None))
    return dict(listings=listings,date=day["date"], built=datetime.now(IST).isoformat(timespec="minutes"),
                start=dates[0], sessions=len(days), universe=len(day["bars"]), eligible=len(rows),
                mapped=len(set(sectors)&set(day["bars"])), delivery=delivery, market=market,
                today=signals[i], funds=list(funds.values()), actions=actions, state=state,
                replay=replay(days,signals), warnings=warnings)


def render(report):
    data = json.dumps(report,allow_nan=False,separators=(",",":")).replace("<","\\u003c")
    return (HERE/"desk.html").read_text(encoding="utf8").replace(
        "/*APP*/",(HERE/"app.js").read_text(encoding="utf8")).replace("/*DATA*/",data)


def main(store):
    if (store==ROOT or ROOT in store.parents) and not (store==ROOT/"vault" and (store/".git").exists()):
        raise ValueError("Use separate storage")
    folder = store/"desk"
    folder.mkdir(parents=True,exist_ok=True)
    warnings = []
    end = datetime.now(IST).date()
    use_angel = angel.enabled()
    mode = os.getenv("RESEARCH_PROVIDER","").strip().lower()
    if mode=="upstox" and not os.getenv("UPSTOX_ANALYTICS_TOKEN"):
        raise ValueError("Missing Analytics Token")
    if not use_angel and os.getenv("ANGEL_EXTRA_SLOT")=="true":
        return
    sectors, actions, records = context(folder,warnings)
    directory = {}
    if use_angel:
        result = angel.collect(folder,end,warnings,directory)
        if result is None:
            print("::warning::Angel One scan checkpointed. Previous report retained until coverage is sufficient.")
            if os.getenv("FINAL_SLOT")=="true":
                raise RuntimeError("Incomplete daily scan")
            return
        days,info,pairs = result
        extra = dict(coverage=info,pairs=pairs)
        path = folder/"angel-state.gz"
    elif mode!="archive" and os.getenv("UPSTOX_ANALYTICS_TOKEN"):
        api = API()
        days, primary, info, pairs = panel(folder,end,warnings,api,directory)
        observations = snapshots(api,folder,primary,days[-1],end,sectors,actions,warnings)
        extra = dict(coverage=info,pairs=pairs,observations=observations)
        path = folder/"broker-state.gz"
    else:
        days = collect(folder,end,warnings)
        if os.getenv("RESEARCH_DIRECTORY")=="1":
            try:
                universe(directory=directory)
            except Exception:
                directory.clear()
                warnings.append("Exchange directory unavailable")
        extra = dict(pairs=crosscheck(days[-1],warnings))
        path = folder/("state.gz" if os.getenv("REPORT_BASE") else "subset-state.gz")
    state = read(path) if path.exists() else {}
    report = build(days,sectors,actions,records,state,warnings,directory)
    if "coverage" in extra:
        warnings[:] = [w for w in warnings if w!="Low delivery coverage"]
        warnings.append("Broker OHLCV · no delivery data · present-day membership")
        if not use_angel and extra["coverage"]["history"]<extra["coverage"]["listed"]:
            warnings[:] = [w for w in warnings if w!="Low usable history coverage"]
    report.update(extra)
    report["notices"] = notices(folder,end,warnings) if os.getenv("RESEARCH_RSS")=="1" else []
    week_for(state,end)
    tmp = folder/"report.tmp"
    tmp.write_text(render(report),encoding="utf8")
    tmp.replace(folder/"report.html")
    save(path,state)
    if warnings:
        print("::warning::Partial coverage. See private report for details.")
    if any(w.startswith(("Financial refresh","Unconfirmed","Low ","BSE comparison failed")) for w in warnings):
        raise RuntimeError("Degraded data")


if __name__=="__main__":
    try:
        main(Path(sys.argv[1]).resolve())
    except PermissionError:
        sys.exit("Broker access rejected. Check API key, session, registered IP and request limits.")
    except Exception:
        sys.exit("Research incomplete. Check report date, feed access, calendar and coverage. Retry scheduled.")

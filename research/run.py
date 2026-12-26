"""Private build. No market values or provider exceptions on stdout."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from feeds import ROOT, collect, context, read, save
from model import investments, scan, update, week_for
from replay import replay
from exchange import crosscheck

HERE = Path(__file__).resolve().parent
IST = timezone(timedelta(hours=5, minutes=30))


def build(days, sectors, actions, filings, state, warnings):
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
    return dict(date=day["date"], built=datetime.now(IST).isoformat(timespec="minutes"),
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
    days = collect(folder,end,warnings)
    sectors, actions, records = context(folder,warnings)
    path = folder/("state.gz" if os.getenv("REPORT_BASE") else "subset-state.gz")
    state = read(path) if path.exists() else {}
    report = build(days,sectors,actions,records,state,warnings)
    report["pairs"] = crosscheck(days[-1],warnings)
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
    except Exception:
        sys.exit("Research incomplete. Check report date, feed access, calendar and coverage. Retry scheduled.")

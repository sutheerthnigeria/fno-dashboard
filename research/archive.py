"""Replay existing F&O summaries locally, without any network access."""
import csv
import gzip
import sys
from math import isfinite
from pathlib import Path

from feeds import ROOT, records
from run import build, render


def archive_days():
    days = []
    for path in sorted((ROOT/"data/daily").glob("*.csv.gz")):
        with gzip.open(path,"rt",encoding="utf8") as f:
            rows = list(csv.DictReader(f))
        bars = {}
        for r in rows:
            try:
                o,h,l,c,v,p = [float(r[k]) for k in ("open","high","low","close","volume","prev")]
                pct = float(r["deliv_pct"]) if r["deliv_pct"] else None
            except ValueError:
                continue
            if 0<l<=min(o,c)<=max(o,c)<=h and p>0 and v>0:
                bars[r["sym"]] = [o,h,l,c,v,pct,p]
        benchmark = float(rows[0]["bench"])
        if not isfinite(benchmark) or benchmark<=0 or len(bars)<100:
            raise ValueError(f"Incomplete archive {path.name}")
        days.append(dict(date=rows[0]["date"],index=benchmark,bars=bars))
    return days


def archive():
    days = archive_days()
    sectors = {r["SYM"]:r["SECTOR"] for r in records((ROOT/"data/sectors.csv").read_bytes())}
    return build(days,sectors,[],[],{},["Historical F&O subset only · no filings or actions · exploratory replay"])


if __name__=="__main__":
    target = Path(sys.argv[1]).resolve()
    if ROOT in target.parents or target.exists():
        sys.exit("Choose a new HTML file outside the repository")
    report = archive()
    target.write_text(render(report),encoding="utf8")
    print(report["sessions"],report["replay"]["stats"].get("Walk-forward"))

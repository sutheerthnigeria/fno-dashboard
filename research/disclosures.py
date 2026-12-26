"""Recent RSS notices and observed financial snapshots, never backdated."""
import html
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from urllib.parse import urlparse

from feeds import get, read, save

CHANNELS = {
    "NSE":"https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml",
    "BSE":"https://www.bseindia.com/data/xml/announcements.xml",
}


def parse_rss(raw, venue, observed):
    if len(raw)>5_000_000 or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("Unexpected XML")
    rows = []
    def clean(s):
        return " ".join(re.sub("<[^>]*>"," ",html.unescape(s or "")).split())
    for node in ET.fromstring(raw).iter("item"):
        title = clean(node.findtext("title"))
        if not title:
            continue
        link = (node.findtext("link") or "").strip()
        url = urlparse(link)
        host = venue.lower()+"india.com"
        if url.scheme!="https" or not ((url.hostname or "").endswith("."+host) or url.hostname==host):
            link = ""
        rows.append(dict(venue=venue,title=title[:180],detail=clean(node.findtext("description"))[:480],
                         published=clean(node.findtext("pubDate"))[:80],seen=observed,url=link))
    if not rows:
        raise ValueError("Empty feed")
    return rows


def notices(folder,end,warnings):
    path = folder/"notices.gz"
    first = str(end-timedelta(days=30))
    items = {}
    def add(row):
        if row["seen"]>=first:
            key = tuple(row[k] for k in ("venue","published","url","title","detail"))
            items.setdefault(key,row)
    if path.exists():
        for row in read(path):
            add(row)
    for venue,url in CHANNELS.items():
        try:
            for row in parse_rss(get(url),venue,str(end)):
                add(row)
        except Exception:
            warnings.append(venue+" RSS unavailable · check first-seen dates")
    result = sorted(items.values(),key=lambda r:r["seen"],reverse=True)[:1500]
    save(path,result)
    return result


def quarter(data):
    series = {}
    for group in data["income_statement"]:
        series[group["category"]] = {datetime.strptime(h["period"],"%b %Y"):h["value"]
                                      for h in group["history"] if h.get("value") is not None}
    sales, profit = series["revenue"],series["net_profit"]
    d = max(sales.keys() & profit.keys())
    before = d.replace(year=d.year-1)
    def growth(history):
        if history.get(before,0)>0:
            return round(100*(history[d]/history[before]-1),1)
    return dict(period=d.strftime("%Y-%m"),sales=sales[d],profit=profit[d],
                salesGrowth=growth(sales),profitGrowth=growth(profit))


def snapshots(api,folder,primary,day,end,sectors,actions,warnings):
    path = folder/"observations.gz"
    cache = read(path) if path.exists() else {}
    bars = day["bars"]
    def priority(isin):
        sym = primary[isin][1]
        bar = bars.get(sym,[0]*5)
        return (cache.get(isin,{}).get("checked",""), -bar[3]*bar[4],isin)
    issues = 0
    for isin in sorted(primary,key=priority):
        if api.remaining<12 or time.monotonic()>api.deadline-60:
            break
        if cache.get(isin,{}).get("checked","")>str(end-timedelta(days=5)):
            continue
        base = "v2/fundamentals/"+isin+"/"
        row = {"checked":str(end)}
        try:
            for route in ("profile","income-statement","key-ratios","corporate-actions"):
                try:
                    if route=="profile":
                        row["sector"] = api(base+route)["sector"]
                    elif route=="income-statement":
                        row.update(quarter(api(base+route,type="consolidated",time_period="quarterly")))
                    elif route=="key-ratios":
                        row["ratios"] = {r["name"]:r["company_value"] for r in api(base+route)}
                    else:
                        row["events"] = [[r["expiry_date"],r["name"]] for r in api(base+route)[:8]]
                except (ValueError,KeyError,TypeError,IndexError):
                    issues += 1
        except (PermissionError,TimeoutError,ConnectionError):
            warnings.append("Financial API interrupted · refresh pending")
            break
        if len(row)>1 or isin not in cache:
            cache[isin] = row
        if issues>60:
            break
    if issues:
        warnings.append(f"Financial fields missing or unsupported · {issues} requests")
    save(path,cache)
    result = []
    for isin,(_,sym) in primary.items():
        if isin not in cache:
            continue
        r = cache[isin]
        if r.get("sector"):
            sectors[sym] = r["sector"]
        for event in r.get("events",[]):
            actions.append([sym,*event])
        if r.get("ratios") or r.get("period"):
            result.append(dict(r,symbol=sym))
    return sorted(result,key=lambda r:r["symbol"])

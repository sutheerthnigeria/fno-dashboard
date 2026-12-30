"""Private, date-aware ticker suggestions. Never rewrites price history."""
import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import urllib.request
from pathlib import Path

REPO = "floyds1995/Auto-Index-Constituents-Tracker"
PATH = "NSE/RawData/symbolchange.csv"
API = f"https://api.github.com/repos/{REPO}/contents/{PATH}"


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent":"private-research-archive"})
    with urllib.request.urlopen(req, timeout=30) as response:
        data = response.read(2_000_001)
    if len(data)>2_000_000:
        raise ValueError("Unexpectedly large response")
    return data


def parse(raw):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if not {"Old Symbol","New Symbol","Date of change"} <= set(reader.fieldnames or []):
        raise ValueError("Unexpected CSV columns")
    result = set()
    rejected = 0
    for row in reader:
        try:
            old = row["Old Symbol"].strip().upper()
            new = row["New Symbol"].strip().upper()
            day = dt.datetime.strptime(row["Date of change"].strip(), "%d-%b-%Y").date()
            if not old or not new or old == new or None in row:
                raise ValueError()
            result.add((old,new,day.isoformat()))
        except (ValueError, AttributeError, TypeError):
            rejected += 1
    if not result:
        raise ValueError("No valid changes")
    return sorted(result, key=lambda r:r[2]), rejected


def suggest(symbol, day, as_of, changes):
    if day > as_of:
        raise ValueError("Date is after reference date")
    current = symbol.strip().upper()
    trail = []
    visited = {current}
    relevant = sorted((r for r in changes if day < r[2] <= as_of),
                      key=lambda r:r[2], reverse=True)
    for old,new,effective in relevant:
        if new != current:
            continue
        peers = {a for a,b,d in relevant if b==new and d==effective}
        if len(peers)!=1 or old in visited:
            return dict(symbol=None, status="ambiguous", trail=trail)
        trail.append(dict(old=old,new=new,effective=effective))
        current = old
        visited.add(current)
    return dict(symbol=current,status="unverified_suggestion",trail=trail)


def sync(folder):
    import os
    os.umask(0o077)
    metadata = json.loads(fetch(API))
    sha = metadata["sha"]
    # Fetch the immutable Git blob, then verify its Git object hash.
    blob = json.loads(fetch(f"https://api.github.com/repos/{REPO}/git/blobs/{sha}"))
    import base64
    raw = base64.b64decode(blob["content"])
    actual = hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
    if actual != sha:
        raise ValueError("Git blob integrity mismatch")
    changes,rejected = parse(raw)
    folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    (folder/(sha+".csv")).write_bytes(raw)
    record = dict(source=f"https://api.github.com/repos/{REPO}/git/blobs/{sha}",
                  upstream="https://nsearchives.nseindia.com/content/equities/symbolchange.csv",
                  git_blob=sha,sha256=hashlib.sha256(raw).hexdigest(),
                  observed=dt.datetime.now(dt.timezone.utc).isoformat(),
                  valid=len(changes),rejected=rejected,changes=changes)
    temp = folder/"current.tmp"
    temp.write_text(json.dumps(record,indent=2))
    temp.replace(folder/"current.json")
    return {k:record[k] for k in ("git_blob","valid","rejected","observed")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder",type=Path,required=True)
    sub = parser.add_subparsers(dest="command",required=True)
    sub.add_parser("sync")
    query = sub.add_parser("query")
    query.add_argument("symbol")
    query.add_argument("date",type=dt.date.fromisoformat)
    query.add_argument("--as-of",type=dt.date.fromisoformat,default=dt.date.today())
    args = parser.parse_args()
    if args.command == "sync":
        print(json.dumps(sync(args.folder)))
    else:
        record = json.loads((args.folder/"current.json").read_text())
        print(json.dumps(suggest(args.symbol,args.date.isoformat(),
                                 args.as_of.isoformat(),record["changes"])))

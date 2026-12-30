"""Snapshot corporate actions privately. Ex-date is not publication time."""
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import urllib.request

REPO = "floyds1995/Auto-Index-Constituents-Tracker"
PATH = "NSE/RawData/CorporateActions.csv"


def fetch(url, limit):
    req = urllib.request.Request(url, headers={"User-Agent":"private-research-archive"})
    with urllib.request.urlopen(req, timeout=45) as response:
        data = response.read(limit+1)
    if len(data)>limit:
        raise ValueError("Response too large")
    return data


def normalize(raw):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    required = {"SYMBOL","COMPANY NAME","SERIES","PURPOSE","EX-DATE"}
    if not required <= set(reader.fieldnames or []):
        raise ValueError("Unexpected corporate action columns")
    rows, rejected = [], 0
    seen = set()
    for r in reader:
        try:
            symbol = r["SYMBOL"].strip().upper()
            ex = dt.datetime.strptime(r["EX-DATE"].strip(), "%d-%b-%y").date().isoformat()
            if not symbol or None in r:
                raise ValueError()
            row = dict(symbol=symbol, company=r["COMPANY NAME"].strip(),
                       series=r["SERIES"].strip(), purpose=r["PURPOSE"].strip(),
                       ex_date=ex, record_date=(r.get("RECORD DATE") or "").strip(),
                       face_value=(r.get("FACE VALUE") or "").strip(),
                       published_at=None)
            key = tuple(row.items())
            if key not in seen:
                rows.append(row)
                seen.add(key)
        except (ValueError, TypeError, AttributeError):
            rejected += 1
    if not rows:
        raise ValueError("No valid actions")
    return rows, rejected


def sync(folder):
    os.umask(0o077)
    meta = json.loads(fetch(f"https://api.github.com/repos/{REPO}/contents/{PATH}", 100_000))
    sha = meta["sha"]
    raw = fetch(meta["download_url"], 20_000_000)
    if hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()!=sha:
        raise ValueError("Git blob integrity mismatch")
    rows,rejected = normalize(raw)
    folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    (folder/(sha+".csv")).write_bytes(raw)
    with gzip.open(folder/(sha+".jsonl.gz"),"wt",encoding="utf8") as out:
        for row in rows:
            out.write(json.dumps(row)+"\n")
    manifest = dict(git_blob=sha,sha256=hashlib.sha256(raw).hexdigest(),
                    source=f"https://api.github.com/repos/{REPO}/git/blobs/{sha}",
                    observed=dt.datetime.now(dt.timezone.utc).isoformat(),
                    rows=len(rows),rejected=rejected,
                    first_ex_date=min(r["ex_date"] for r in rows),
                    last_ex_date=max(r["ex_date"] for r in rows),
                    warning="Third-party snapshot. Publication times and adjustment factors unverified.")
    temp = folder/"current.tmp"
    temp.write_text(json.dumps(manifest,indent=2))
    temp.replace(folder/"current.json")
    return manifest


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("folder",type=Path)
    print(json.dumps(sync(parser.parse_args().folder)))

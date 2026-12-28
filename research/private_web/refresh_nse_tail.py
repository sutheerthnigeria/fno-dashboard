"""Refresh private archive tail from the existing public archive source."""
import hashlib
import json
import os
import re
import urllib.request
from pathlib import Path

ROOT=Path("/home/deploy/private-research")
REPO="floyds1995/Auto-Index-Constituents-Tracker"


def fetch(url,limit):
    req=urllib.request.Request(url,headers={"User-Agent":"private-research-archive"})
    with urllib.request.urlopen(req,timeout=45) as response:
        raw=response.read(limit+1)
    if len(raw)>limit:
        raise ValueError("Oversized response")
    return raw


def refresh():
    os.umask(0o077)
    base=sorted((ROOT/"nse-archive").glob("????-??.parquet"))
    if not base:
        raise RuntimeError("Missing base archive")
    cutoff=base[-1].stem
    tree=json.loads(fetch(f"https://api.github.com/repos/{REPO}/git/trees/main?recursive=1",15_000_000))
    if tree.get("truncated"):
        raise ValueError("Incomplete repository tree")
    folder=ROOT/"nse-tail"
    folder.mkdir(exist_ok=True,mode=0o700)
    manifest=[]
    for item in tree["tree"]:
        path=item["path"]
        monthly=re.fullmatch(r"NSE/RawDataOHLCV/parquet/(\d{4}-\d{2})\.parquet",path)
        daily=re.fullmatch(r"NSE/RawDataOHLCV/csv/(\d{4}-\d{2})/(\d{8})\.csv",path)
        if monthly and monthly[1]>cutoff:
            name=monthly[1]+".parquet"
        elif daily and daily[1]>cutoff:
            name=daily[2][:4]+"-"+daily[2][4:6]+"-"+daily[2][6:]+".csv"
        else:
            continue
        dest=folder/name
        def valid(raw):
            return hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()==item["sha"]
        raw=dest.read_bytes() if dest.exists() else b""
        if not valid(raw):
            raw=fetch(f"https://raw.githubusercontent.com/{REPO}/main/{path}",40_000_000)
            if not valid(raw):
                raise ValueError("Blob mismatch "+name)
            temp=dest.with_suffix(dest.suffix+".part")
            temp.write_bytes(raw)
            temp.replace(dest)
        manifest.append(dict(file=name,git_blob=item["sha"],path=path))
    temp=folder/"manifest.tmp"
    temp.write_text(json.dumps(manifest,indent=2))
    temp.replace(folder/"manifest.json")
    print("Verified tail files",len(manifest),flush=True)


if __name__=="__main__":
    refresh()

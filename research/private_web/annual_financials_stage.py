"""Stage attributed annual research data. Never backdate publication times."""
import collections
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import urllib.request

REPO = "PhdSatyam/Phddata"
FILE = "downloads/fin_tidy.csv.gz"


def fetch(url, limit):
    request = urllib.request.Request(url,headers={"User-Agent":"private-research-archive"})
    with urllib.request.urlopen(request,timeout=60) as response:
        data = response.read(limit+1)
    if len(data)>limit:
        raise ValueError("Response too large")
    return data


def sync(folder):
    os.umask(0o077)
    meta = json.loads(fetch(f"https://api.github.com/repos/{REPO}/contents/{FILE}",100_000))
    raw = fetch(meta["download_url"],30_000_000)
    sha = meta["sha"]
    if hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()!=sha:
        raise ValueError("Git blob integrity mismatch")
    counts = collections.Counter()
    symbols, years, bases, fields = set(), set(), set(), set()
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as compressed:
        reader = csv.DictReader(io.TextIOWrapper(compressed,encoding="utf8"))
        required = {"symbol","basis","fy_end_year","field","value_crore_or_as_printed","flagged_scale_outlier"}
        if not required <= set(reader.fieldnames or []):
            raise ValueError("Unexpected financial columns")
        for row in reader:
            counts["rows"] += 1
            symbols.add(row["symbol"])
            years.add(row["fy_end_year"])
            bases.add(row["basis"])
            fields.add(row["field"])
            if row["flagged_scale_outlier"].strip().lower() in ("true","1","yes"):
                counts["flagged"] += 1
            if not row["value_crore_or_as_printed"].strip():
                counts["empty_value"] += 1
    folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    (folder/(sha+".csv.gz")).write_bytes(raw)
    record = dict(git_blob=sha,sha256=hashlib.sha256(raw).hexdigest(),
                  source=f"https://api.github.com/repos/{REPO}/git/blobs/{sha}",
                  attribution="PhdSatyam/Phddata, NSE annual report data, CC BY 4.0",
                  license="https://creativecommons.org/licenses/by/4.0/",
                  observed=dt.datetime.now(dt.timezone.utc).isoformat(),
                  counts=dict(counts),symbols=len(symbols),years=sorted(years),
                  bases=sorted(bases),fields=sorted(fields),
                  warning="No filing timestamps in this file. Exploratory use only. Verify units, flags and source reports.")
    temp=folder/"current.tmp"
    temp.write_text(json.dumps(record,indent=2))
    temp.replace(folder/"current.json")
    return {k:record[k] for k in ("git_blob","counts","symbols","years","warning")}


if __name__ == "__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("folder",type=Path)
    print(json.dumps(sync(parser.parse_args().folder)))
